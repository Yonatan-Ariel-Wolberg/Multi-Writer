//! Local-first SQLite WAL + FTS5 persistence engine for Multi-Writer NextGen.
//!
//! Unifies all project domains in one atomic, crash-safe relational schema:
//!   - Scrivener hierarchical binder tree, custom EAV metadata, immutable snapshots
//!   - Plottr multi-book series swimlanes (books x chapters x plotlines x beat cards)
//!   - Unified World/Entity Bible & typed relationship graph edges
//!   - yWriter 7 scene metadata (Goal/Conflict/Outcome, POV, ratings, duration, unused)
//!   - Daily <WCLog> word-count telemetry
//!   - CSL 1.0.2 / BibLaTeX references with FTS5 full-text index
//!   - Reproducible verified figure/table Asset Shelf (SHA-256 provenance)

use chrono::Utc;
use rusqlite::{params, Connection};
use serde::{Deserialize, Serialize};
use std::path::Path;
use thiserror::Error;

pub const SCHEMA_SQL: &str = r#"
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS projects (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    subtitle        TEXT NOT NULL DEFAULT '',
    language        TEXT NOT NULL DEFAULT 'en-GB',
    word_target     INTEGER NOT NULL DEFAULT 80000,
    schema_version  TEXT NOT NULL DEFAULT '1.0.0',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- 1. Scrivener Hierarchical Binder Tree + Canonical Document IR
CREATE TABLE IF NOT EXISTS binder_nodes (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    parent_id           TEXT REFERENCES binder_nodes(id) ON DELETE CASCADE,
    sort_order          INTEGER NOT NULL DEFAULT 0,
    node_kind           TEXT NOT NULL CHECK (node_kind IN ('folder','chapter','scene','research','frontmatter','backmatter','trash')),
    title               TEXT NOT NULL,
    synopsis            TEXT NOT NULL DEFAULT '',
    ir_json             TEXT NOT NULL DEFAULT '{"schema_version":"1.0.0","id":"","title":"","authors":[],"language":"en-GB","blocks":[]}',
    plain_text          TEXT NOT NULL DEFAULT '',
    word_count          INTEGER NOT NULL DEFAULT 0,
    word_target         INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('outline','draft','revised','final')),
    include_in_compile  INTEGER NOT NULL DEFAULT 1,
    crdt_version        TEXT NOT NULL DEFAULT '',
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_binder_project_parent ON binder_nodes(project_id, parent_id, sort_order);

-- FTS5 full-text search index synchronized via SQL triggers
CREATE VIRTUAL TABLE IF NOT EXISTS binder_fts USING fts5(
    node_id UNINDEXED,
    project_id UNINDEXED,
    title,
    synopsis,
    plain_text,
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_binder_fts_insert AFTER INSERT ON binder_nodes BEGIN
    INSERT INTO binder_fts(node_id, project_id, title, synopsis, plain_text)
    VALUES (NEW.id, NEW.project_id, NEW.title, NEW.synopsis, NEW.plain_text);
END;

CREATE TRIGGER IF NOT EXISTS trg_binder_fts_delete AFTER DELETE ON binder_nodes BEGIN
    DELETE FROM binder_fts WHERE node_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_binder_fts_update AFTER UPDATE ON binder_nodes BEGIN
    DELETE FROM binder_fts WHERE node_id = OLD.id;
    INSERT INTO binder_fts(node_id, project_id, title, synopsis, plain_text)
    VALUES (NEW.id, NEW.project_id, NEW.title, NEW.synopsis, NEW.plain_text);
END;

-- 2. Scrivener Custom EAV Metadata
CREATE TABLE IF NOT EXISTS custom_metadata (
    node_id     TEXT NOT NULL REFERENCES binder_nodes(id) ON DELETE CASCADE,
    field_key   TEXT NOT NULL,
    field_type  TEXT NOT NULL DEFAULT 'text' CHECK (field_type IN ('text','number','date','checkbox','list')),
    field_value TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (node_id, field_key)
);

-- 3. Immutable Content-Addressed Snapshots (for word-level diff & safe rollback)
CREATE TABLE IF NOT EXISTS snapshots (
    id          TEXT PRIMARY KEY,
    node_id     TEXT NOT NULL REFERENCES binder_nodes(id) ON DELETE CASCADE,
    label       TEXT NOT NULL DEFAULT '',
    sha256      TEXT NOT NULL,
    ir_json     TEXT NOT NULL,
    word_count  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_node_time ON snapshots(node_id, created_at DESC);

-- 4. Plottr Multi-Book Swimlane Matrix (Books x Chapters x Plotlines x Beat Cards)
CREATE TABLE IF NOT EXISTS plottr_books (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plottr_plotlines (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL REFERENCES plottr_books(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    color_hex   TEXT NOT NULL DEFAULT '#2563EB',
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plottr_chapters (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL REFERENCES plottr_books(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plottr_beats (
    id              TEXT PRIMARY KEY,
    book_id         TEXT NOT NULL REFERENCES plottr_books(id) ON DELETE CASCADE,
    chapter_id      TEXT NOT NULL REFERENCES plottr_chapters(id) ON DELETE CASCADE,
    plotline_id     TEXT NOT NULL REFERENCES plottr_plotlines(id) ON DELETE CASCADE,
    binder_node_id  TEXT REFERENCES binder_nodes(id) ON DELETE SET NULL,
    title           TEXT NOT NULL,
    summary         TEXT NOT NULL DEFAULT '',
    sort_order      INTEGER NOT NULL DEFAULT 0,
    tags_json       TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_plottr_beats_cell ON plottr_beats(book_id, chapter_id, plotline_id, sort_order);

-- 5. Unified World / Entity Bible & Relationship Graph
CREATE TABLE IF NOT EXISTS entities (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    entity_kind     TEXT NOT NULL CHECK (entity_kind IN ('character','location','item','organization','lore','concept')),
    name            TEXT NOT NULL,
    aliases_json    TEXT NOT NULL DEFAULT '[]',
    summary         TEXT NOT NULL DEFAULT '',
    attributes_json TEXT NOT NULL DEFAULT '{}',
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entities_project_kind ON entities(project_id, entity_kind, name);

CREATE TABLE IF NOT EXISTS entity_relationships (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_id       TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    target_id       TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    relation_type   TEXT NOT NULL,
    directed        INTEGER NOT NULL DEFAULT 1,
    notes           TEXT NOT NULL DEFAULT ''
);

-- 6. yWriter 7 Scene Metadata & Scene-Entity Links
CREATE TABLE IF NOT EXISTS scene_ywriter_meta (
    node_id             TEXT PRIMARY KEY REFERENCES binder_nodes(id) ON DELETE CASCADE,
    pov_entity_id       TEXT REFERENCES entities(id) ON DELETE SET NULL,
    goal                TEXT NOT NULL DEFAULT '',
    conflict            TEXT NOT NULL DEFAULT '',
    outcome             TEXT NOT NULL DEFAULT '',
    relevance           INTEGER NOT NULL DEFAULT 5 CHECK (relevance BETWEEN 0 AND 10),
    tension             INTEGER NOT NULL DEFAULT 5 CHECK (tension BETWEEN 0 AND 10),
    humor               INTEGER NOT NULL DEFAULT 1 CHECK (humor BETWEEN 0 AND 10),
    quality             INTEGER NOT NULL DEFAULT 5 CHECK (quality BETWEEN 0 AND 10),
    duration_minutes    INTEGER NOT NULL DEFAULT 30 CHECK (duration_minutes >= 0),
    unused              INTEGER NOT NULL DEFAULT 0,
    scene_notes         TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS scene_entity_links (
    node_id     TEXT NOT NULL REFERENCES binder_nodes(id) ON DELETE CASCADE,
    entity_id   TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('character','location','item')),
    PRIMARY KEY (node_id, entity_id, role)
);

-- 7. Daily Word-Count Log (yWriter <WCLog> & Scrivener Session Targets)
CREATE TABLE IF NOT EXISTS word_count_log (
    project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    log_date        TEXT NOT NULL,
    word_count      INTEGER NOT NULL CHECK (word_count >= 0),
    delta_words     INTEGER NOT NULL DEFAULT 0,
    session_minutes INTEGER NOT NULL DEFAULT 0 CHECK (session_minutes >= 0),
    PRIMARY KEY (project_id, log_date)
);

-- 8. CSL 1.0.2 / BibLaTeX References + FTS5 Search
CREATE TABLE IF NOT EXISTS csl_references (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    citekey         TEXT NOT NULL,
    entry_type      TEXT NOT NULL DEFAULT 'article-journal',
    title           TEXT NOT NULL DEFAULT '',
    authors_text    TEXT NOT NULL DEFAULT '',
    year            INTEGER,
    csl_json        TEXT NOT NULL DEFAULT '{}',
    bibtex_raw      TEXT NOT NULL DEFAULT '',
    doi             TEXT NOT NULL DEFAULT '',
    isbn            TEXT NOT NULL DEFAULT '',
    arxiv_id        TEXT NOT NULL DEFAULT '',
    pdf_asset_path  TEXT NOT NULL DEFAULT '',
    updated_at      TEXT NOT NULL,
    UNIQUE(project_id, citekey)
);

CREATE VIRTUAL TABLE IF NOT EXISTS csl_references_fts USING fts5(
    ref_id UNINDEXED,
    project_id UNINDEXED,
    citekey,
    title,
    authors_text,
    doi,
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_csl_fts_insert AFTER INSERT ON csl_references BEGIN
    INSERT INTO csl_references_fts(ref_id, project_id, citekey, title, authors_text, doi)
    VALUES (NEW.id, NEW.project_id, NEW.citekey, NEW.title, NEW.authors_text, NEW.doi);
END;

CREATE TRIGGER IF NOT EXISTS trg_csl_fts_delete AFTER DELETE ON csl_references BEGIN
    DELETE FROM csl_references_fts WHERE ref_id = OLD.id;
END;

CREATE TRIGGER IF NOT EXISTS trg_csl_fts_update AFTER UPDATE ON csl_references BEGIN
    DELETE FROM csl_references_fts WHERE ref_id = OLD.id;
    INSERT INTO csl_references_fts(ref_id, project_id, citekey, title, authors_text, doi)
    VALUES (NEW.id, NEW.project_id, NEW.citekey, NEW.title, NEW.authors_text, NEW.doi);
END;

-- 9. Verified Reproducible Data & Figure Asset Shelf
CREATE TABLE IF NOT EXISTS verified_assets (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    label               TEXT NOT NULL,
    asset_kind          TEXT NOT NULL CHECK (asset_kind IN ('figure','table','dataset','script')),
    source_path         TEXT NOT NULL,
    svg_path            TEXT NOT NULL DEFAULT '',
    png_fallback_path   TEXT NOT NULL DEFAULT '',
    sha256              TEXT NOT NULL,
    generator_script    TEXT NOT NULL DEFAULT '',
    caption             TEXT NOT NULL DEFAULT '',
    alt_text            TEXT NOT NULL DEFAULT '',
    verified_at         TEXT NOT NULL,
    UNIQUE(project_id, label)
);
"#;

#[derive(Debug, Error)]
pub enum StorageError {
    #[error("SQLite error: {0}")]
    Sqlite(#[from] rusqlite::Error),
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BinderNodeRecord {
    pub id: String,
    pub project_id: String,
    pub parent_id: Option<String>,
    pub sort_order: i64,
    pub node_kind: String,
    pub title: String,
    pub synopsis: String,
    pub ir_json: String,
    pub plain_text: String,
    pub word_count: i64,
    pub word_target: i64,
    pub status: String,
    pub include_in_compile: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SearchHit {
    pub node_id: String,
    pub title: String,
    pub snippet: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SnapshotRecord {
    pub id: String,
    pub node_id: String,
    pub label: String,
    pub sha256: String,
    pub word_count: i64,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CslReferenceRecord {
    pub id: String,
    pub project_id: String,
    pub citekey: String,
    pub entry_type: String,
    pub title: String,
    pub authors_text: String,
    pub year: Option<i64>,
    pub csl_json: String,
    pub bibtex_raw: String,
    pub doi: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PlottrBeatRecord {
    pub id: String,
    pub book_id: String,
    pub chapter_id: String,
    pub plotline_id: String,
    pub binder_node_id: Option<String>,
    pub title: String,
    pub summary: String,
    pub sort_order: i64,
}

pub struct StorageEngine {
    conn: Connection,
}

impl StorageEngine {
    pub fn open<P: AsRef<Path>>(path: P) -> Result<Self, StorageError> {
        let conn = Connection::open(path)?;
        conn.execute_batch(SCHEMA_SQL)?;
        Ok(Self { conn })
    }

    pub fn open_in_memory() -> Result<Self, StorageError> {
        let conn = Connection::open_in_memory()?;
        conn.execute_batch(SCHEMA_SQL)?;
        Ok(Self { conn })
    }

    pub fn ensure_project(
        &self,
        id: &str,
        title: &str,
        language: &str,
    ) -> Result<(), StorageError> {
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "INSERT INTO projects (id, title, language, created_at, updated_at)
             VALUES (?1, ?2, ?3, ?4, ?4)
             ON CONFLICT(id) DO UPDATE SET title = excluded.title, updated_at = excluded.updated_at",
            params![id, title, language, now],
        )?;
        Ok(())
    }

    pub fn upsert_binder_node(&self, node: &BinderNodeRecord) -> Result<(), StorageError> {
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "INSERT INTO binder_nodes (
                id, project_id, parent_id, sort_order, node_kind, title, synopsis,
                ir_json, plain_text, word_count, word_target, status, include_in_compile, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14)
             ON CONFLICT(id) DO UPDATE SET
                parent_id = excluded.parent_id,
                sort_order = excluded.sort_order,
                node_kind = excluded.node_kind,
                title = excluded.title,
                synopsis = excluded.synopsis,
                ir_json = excluded.ir_json,
                plain_text = excluded.plain_text,
                word_count = excluded.word_count,
                word_target = excluded.word_target,
                status = excluded.status,
                include_in_compile = excluded.include_in_compile,
                updated_at = excluded.updated_at",
            params![
                node.id,
                node.project_id,
                node.parent_id,
                node.sort_order,
                node.node_kind,
                node.title,
                node.synopsis,
                node.ir_json,
                node.plain_text,
                node.word_count,
                node.word_target,
                node.status,
                i32::from(node.include_in_compile),
                now
            ],
        )?;
        Ok(())
    }

    pub fn search_binder_fts(
        &self,
        project_id: &str,
        query: &str,
        limit: i64,
    ) -> Result<Vec<SearchHit>, StorageError> {
        let mut stmt = self.conn.prepare(
            "SELECT node_id, title, snippet(binder_fts, 4, '[', ']', '...', 12)
             FROM binder_fts
             WHERE project_id = ?1 AND binder_fts MATCH ?2
             ORDER BY rank
             LIMIT ?3",
        )?;
        let rows = stmt.query_map(params![project_id, query, limit], |row| {
            Ok(SearchHit {
                node_id: row.get(0)?,
                title: row.get(1)?,
                snippet: row.get(2)?,
            })
        })?;
        rows.collect::<Result<Vec<_>, _>>().map_err(StorageError::from)
    }

    pub fn create_snapshot(
        &self,
        snapshot_id: &str,
        node_id: &str,
        label: &str,
        sha256: &str,
        ir_json: &str,
        word_count: i64,
    ) -> Result<SnapshotRecord, StorageError> {
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "INSERT INTO snapshots (id, node_id, label, sha256, ir_json, word_count, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![snapshot_id, node_id, label, sha256, ir_json, word_count, now],
        )?;
        Ok(SnapshotRecord {
            id: snapshot_id.to_string(),
            node_id: node_id.to_string(),
            label: label.to_string(),
            sha256: sha256.to_string(),
            word_count,
            created_at: now,
        })
    }

    pub fn record_daily_word_count(
        &self,
        project_id: &str,
        log_date: &str,
        word_count: i64,
        delta_words: i64,
        session_minutes: i64,
    ) -> Result<(), StorageError> {
        self.conn.execute(
            "INSERT INTO word_count_log (project_id, log_date, word_count, delta_words, session_minutes)
             VALUES (?1, ?2, ?3, ?4, ?5)
             ON CONFLICT(project_id, log_date) DO UPDATE SET
                word_count = excluded.word_count,
                delta_words = word_count_log.delta_words + excluded.delta_words,
                session_minutes = word_count_log.session_minutes + excluded.session_minutes",
            params![project_id, log_date, word_count, delta_words, session_minutes],
        )?;
        Ok(())
    }

    pub fn upsert_csl_reference(&self, r: &CslReferenceRecord) -> Result<(), StorageError> {
        let now = Utc::now().to_rfc3339();
        self.conn.execute(
            "INSERT INTO csl_references (
                id, project_id, citekey, entry_type, title, authors_text, year,
                csl_json, bibtex_raw, doi, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)
             ON CONFLICT(project_id, citekey) DO UPDATE SET
                entry_type = excluded.entry_type,
                title = excluded.title,
                authors_text = excluded.authors_text,
                year = excluded.year,
                csl_json = excluded.csl_json,
                bibtex_raw = excluded.bibtex_raw,
                doi = excluded.doi,
                updated_at = excluded.updated_at",
            params![
                r.id,
                r.project_id,
                r.citekey,
                r.entry_type,
                r.title,
                r.authors_text,
                r.year,
                r.csl_json,
                r.bibtex_raw,
                r.doi,
                now
            ],
        )?;
        Ok(())
    }

    pub fn list_plottr_beats(&self, book_id: &str) -> Result<Vec<PlottrBeatRecord>, StorageError> {
        let mut stmt = self.conn.prepare(
            "SELECT id, book_id, chapter_id, plotline_id, binder_node_id, title, summary, sort_order
             FROM plottr_beats
             WHERE book_id = ?1
             ORDER BY chapter_id, plotline_id, sort_order",
        )?;
        let rows = stmt.query_map(params![book_id], |row| {
            Ok(PlottrBeatRecord {
                id: row.get(0)?,
                book_id: row.get(1)?,
                chapter_id: row.get(2)?,
                plotline_id: row.get(3)?,
                binder_node_id: row.get(4)?,
                title: row.get(5)?,
                summary: row.get(6)?,
                sort_order: row.get(7)?,
            })
        })?;
        rows.collect::<Result<Vec<_>, _>>().map_err(StorageError::from)
    }
}
