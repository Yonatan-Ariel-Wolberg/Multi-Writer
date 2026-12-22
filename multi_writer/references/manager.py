"""
Multi-Writer — Offline Reference Manager, Citation Audit & PDF Extractor
======================================================================
Module:       multi_writer.references.manager
Layer:        References
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (os, re, json, sqlite3, urllib, xml.etree) +
              optional pybtex & pypdf; multi_writer.core.recovery

Purpose:
    Owns the headless bibliographic engine: ReferenceItem & ReferenceManager
    CRUD, inverted token search, BibTeX/RIS/CSL-JSON/Zotero/Mendeley import,
    7-style citation & bibliography formatting, manuscript-wide Pandoc and
    LaTeX/BibLaTeX citation auditing, pypdf annotation extraction, and opt-in
    DOI/PMID/arXiv/ISBN metadata and retraction lookup.

Key Invariants & Design Notes:
    - Strict air-gap default: `fetch_identifier_metadata` raises
      PermissionError unless `allow_network=True` is explicitly passed, and
      `_http_get_text` refuses non-HTTPS URLs.
    - All JSON and BibTeX exports use atomic_write; Zotero/Mendeley SQLite
      imports open strictly via `?mode=ro` (never read-write); citekey
      collisions use bijective base-26 suffixes (a..z, aa..zz) so existing
      entries are never silently overwritten.
"""

import os
import re
import json
import logging
from typing import Dict, List, Optional, Any, Tuple
from ..core.recovery import atomic_write

logger = logging.getLogger(__name__)


class ReferenceItem:
    def __init__(self, citekey: str, entry_type: str = "article",
                 title: str = "", authors: Optional[List[str]] = None,
                 year: str = "", journal: str = "", booktitle: str = "",
                 publisher: str = "", volume: str = "", number: str = "",
                 pages: str = "", doi: str = "", url: str = "",
                 abstract: str = "", tags: Optional[List[str]] = None,
                 pdf_path: str = "", notes: str = ""):
        self.citekey = citekey
        self.entry_type = entry_type.lower()
        self.title = title
        self.authors = list(authors) if authors else []
        self.year = str(year)
        self.journal = journal
        self.booktitle = booktitle
        self.publisher = publisher
        self.volume = volume
        self.number = number
        self.pages = pages
        self.doi = doi
        self.url = url
        self.abstract = abstract
        self.tags = list(tags) if tags else []
        self.pdf_path = pdf_path
        self.notes = notes

    @property
    def authors_display(self) -> str:
        if not self.authors:
            return "Unknown"
        if len(self.authors) == 1:
            return self.authors[0]
        if len(self.authors) == 2:
            return f"{self.authors[0]} and {self.authors[1]}"
        return f"{self.authors[0]} et al."

    def to_dict(self) -> Dict[str, Any]:
        return {
            "citekey": self.citekey,
            "entry_type": self.entry_type,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "journal": self.journal,
            "booktitle": self.booktitle,
            "publisher": self.publisher,
            "volume": self.volume,
            "number": self.number,
            "pages": self.pages,
            "doi": self.doi,
            "url": self.url,
            "abstract": self.abstract,
            "tags": self.tags,
            "pdf_path": self.pdf_path,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReferenceItem":
        return cls(
            citekey=data.get("citekey", ""),
            entry_type=data.get("entry_type", "article"),
            title=data.get("title", ""),
            authors=data.get("authors", []),
            year=str(data.get("year", "")),
            journal=data.get("journal", ""),
            booktitle=data.get("booktitle", ""),
            publisher=data.get("publisher", ""),
            volume=data.get("volume", ""),
            number=data.get("number", ""),
            pages=data.get("pages", ""),
            doi=data.get("doi", ""),
            url=data.get("url", ""),
            abstract=data.get("abstract", ""),
            tags=data.get("tags", []),
            pdf_path=data.get("pdf_path", ""),
            notes=data.get("notes", ""),
        )

    def to_bibtex(self) -> str:
        """Converts item to BibTeX entry string."""
        lines = [f"@{self.entry_type}{{{self.citekey},"]
        if self.title:
            lines.append(f"  title = {{{self.title}}},")
        if self.authors:
            lines.append(f"  author = {{{' and '.join(self.authors)}}},")
        if self.year:
            lines.append(f"  year = {{{self.year}}},")
        if self.journal:
            lines.append(f"  journal = {{{self.journal}}},")
        if self.booktitle:
            lines.append(f"  booktitle = {{{self.booktitle}}},")
        if self.publisher:
            lines.append(f"  publisher = {{{self.publisher}}},")
        if self.volume:
            lines.append(f"  volume = {{{self.volume}}},")
        if self.number:
            lines.append(f"  number = {{{self.number}}},")
        if self.pages:
            lines.append(f"  pages = {{{self.pages}}},")
        if self.doi:
            lines.append(f"  doi = {{{self.doi}}},")
        if self.url:
            lines.append(f"  url = {{{self.url}}},")
        lines.append("}")
        return "\n".join(lines)


class ReferenceManager:
    """Offline reference library manager supporting search, BibTeX/RIS/CSL-JSON/Zotero import, and citation formatting."""

    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.references: Dict[str, ReferenceItem] = {}
        self._token_index: Dict[str, set] = {}
        if filepath and os.path.exists(filepath):
            self.load()

    @staticmethod
    def _alpha_suffix(n: int) -> str:
        """Bijective base-26 suffix for citekey collisions: 1->'a', 26->'z', 27->'aa', 52->'az', 702->'zz'."""
        if n <= 0:
            return ""
        chars = []
        while n > 0:
            # Subtract 1 before divmod so 1..26 map cleanly to 'a'..'z' without a zero digit
            n, rem = divmod(n - 1, 26)
            chars.append(chr(ord('a') + rem))
        return "".join(reversed(chars))

    def _make_unique_citekey(self, base_key: str) -> str:
        """Returns a collision-free BibTeX-safe citekey using a..z, aa..zz suffixes beyond 26."""
        clean_base = re.sub(r'[^a-zA-Z0-9_\-:.]+', '', (base_key or "").strip()) or "ref"
        if clean_base not in self.references:
            return clean_base
        idx = 1
        while True:
            candidate = f"{clean_base}{self._alpha_suffix(idx)}"
            if candidate not in self.references:
                return candidate
            idx += 1

    @staticmethod
    def _clean_doi(doi: str) -> str:
        """Strips redundant URL/doi: prefixes to obtain bare DOI identifier."""
        clean = (doi or "").strip()
        if not clean:
            return ""
        # Normalize http(s)://(dx.)doi.org/ and doi: prefixes so formatters never emit double-prefixed URLs
        return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', clean, flags=re.IGNORECASE).strip()

    @classmethod
    def _format_doi_url(cls, doi: str) -> str:
        """Formats DOI as a single canonical https://doi.org/... URL without double-prefixing."""
        bare = cls._clean_doi(doi)
        return f"https://doi.org/{bare}" if bare else ""

    @staticmethod
    def _author_surname(author: str) -> str:
        """Extracts surname for sorting ('Last, First' -> 'Last'; 'First Last' -> 'Last')."""
        a = (author or "").strip()
        if not a:
            return ""
        if "," in a:
            return a.split(",", 1)[0].strip()
        parts = a.split()
        return parts[-1].strip() if parts else a

    @staticmethod
    def _format_authors_apa(authors: List[str]) -> str:
        if not authors:
            return "Unknown Author"
        if len(authors) == 1:
            return authors[0]
        if len(authors) == 2:
            return f"{authors[0]}, & {authors[1]}"
        return ", ".join(authors[:-1]) + f", & {authors[-1]}"

    @staticmethod
    def _format_authors_ieee(authors: List[str]) -> str:
        if not authors:
            return "Unknown Author"
        if len(authors) == 1:
            return authors[0]
        if len(authors) == 2:
            return f"{authors[0]} and {authors[1]}"
        return ", ".join(authors[:-1]) + f", and {authors[-1]}"

    def _tokenize(self, text: str) -> List[str]:
        return [t.lower() for t in re.findall(r'[a-zA-Z0-9_\-]+', text or "") if len(t) > 1]

    def _index_item(self, item: ReferenceItem):
        if not hasattr(self, "_token_index"):
            self._token_index = {}
        tokens = set()
        tokens.update(self._tokenize(item.citekey))
        tokens.update(self._tokenize(item.title))
        tokens.update(self._tokenize(" ".join(item.authors)))
        tokens.update(self._tokenize(item.year))
        tokens.update(self._tokenize(item.journal or item.booktitle or item.publisher))
        tokens.update(self._tokenize(" ".join(item.tags)))
        for tok in tokens:
            if tok not in self._token_index:
                self._token_index[tok] = set()
            self._token_index[tok].add(item.citekey)

    def _build_index(self):
        self._token_index = {}
        for item in self.references.values():
            self._index_item(item)

    def add(self, item: ReferenceItem):
        if item.citekey in self.references:
            # Remove stale tokens for overwritten key before re-indexing
            for s in self._token_index.values():
                s.discard(item.citekey)
        self.references[item.citekey] = item
        self._index_item(item)

    def remove(self, citekey: str):
        if citekey in self.references:
            del self.references[citekey]
            if hasattr(self, "_token_index"):
                for s in self._token_index.values():
                    s.discard(citekey)

    def get(self, citekey: str) -> Optional[ReferenceItem]:
        return self.references.get(citekey)

    def all_items(self) -> List[ReferenceItem]:
        return list(self.references.values())

    def search(self, query: str) -> List[ReferenceItem]:
        query = (query or "").lower().strip()
        if not query:
            return self.all_items()

        if not hasattr(self, "_token_index") or (self.references and not self._token_index):
            self._build_index()

        q_tokens = self._tokenize(query)
        if not q_tokens:
            return self.all_items()

        matching_keys = None
        for q_tok in q_tokens:
            tok_keys = set()
            if q_tok in self._token_index:
                tok_keys.update(self._token_index[q_tok])
            # Prefix scan supports live type-ahead queries without full corpus scans
            for indexed_tok, keys in self._token_index.items():
                if indexed_tok.startswith(q_tok):
                    tok_keys.update(keys)

            if matching_keys is None:
                matching_keys = tok_keys
            else:
                matching_keys = matching_keys & tok_keys

        if not matching_keys:
            # Substring fallback handles mid-word fragments or punctuation not captured by token indexing
            results = []
            for ref in self.references.values():
                corpus = f"{ref.citekey} {ref.title} {' '.join(ref.authors)} {ref.year} {ref.journal}".lower()
                if query in corpus:
                    results.append(ref)
            return results

        return [self.references[k] for k in matching_keys if k in self.references]

    @staticmethod
    def _parse_bibtex_fallback(content: str) -> List[Tuple[str, str, Dict[str, str]]]:
        """
        Pure-Python balanced-brace BibTeX parser supporting nested braces (`{DNA}`),
        quoted strings, and unquoted numeric values (`year = 2023`).
        """
        parsed: List[Tuple[str, str, Dict[str, str]]] = []
        i = 0
        n = len(content)
        while i < n:
            at_idx = content.find("@", i)
            if at_idx < 0:
                break
            m_hdr = re.match(r'@([A-Za-z]+)\s*([{(])', content[at_idx:])
            if not m_hdr:
                i = at_idx + 1
                continue
            etype = m_hdr.group(1).lower()
            open_ch = m_hdr.group(2)
            close_ch = "}" if open_ch == "{" else ")"
            body_start = at_idx + m_hdr.end()

            # Walk balanced braces/parens (respecting escapes) because BibTeX titles often nest braces like {DNA}
            depth = 1
            j = body_start
            while j < n and depth > 0:
                ch = content[j]
                if ch == "\\" and j + 1 < n:
                    j += 2
                    continue
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                j += 1

            raw_entry = content[body_start:j - 1] if depth == 0 else content[body_start:]
            i = j

            if etype in ("comment", "preamble", "string"):
                continue

            comma_idx = raw_entry.find(",")
            if comma_idx < 0:
                continue
            key = raw_entry[:comma_idx].strip()
            body = raw_entry[comma_idx + 1:]

            fields: Dict[str, str] = {}
            k = 0
            blen = len(body)
            while k < blen:
                while k < blen and body[k] in " \t\r\n,":
                    k += 1
                if k >= blen:
                    break
                m_fld = re.match(r'([A-Za-z0-9_\-]+)\s*=\s*', body[k:])
                if not m_fld:
                    k += 1
                    continue
                fname = m_fld.group(1).lower()
                k += m_fld.end()
                if k >= blen:
                    break

                if body[k] == "{":
                    fdepth = 1
                    k += 1
                    val_start = k
                    while k < blen and fdepth > 0:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == "{":
                            fdepth += 1
                        elif body[k] == "}":
                            fdepth -= 1
                        k += 1
                    val = body[val_start:k - 1] if fdepth == 0 else body[val_start:]
                elif body[k] == '"':
                    k += 1
                    val_start = k
                    while k < blen:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == '"':
                            break
                        k += 1
                    val = body[val_start:k]
                    k += 1
                else:
                    val_start = k
                    while k < blen and body[k] not in ",\r\n}":
                        k += 1
                    val = body[val_start:k]

                fields[fname] = val.strip()

            parsed.append((etype, key, fields))
        return parsed

    def import_bibtex(self, filepath_or_content: str):
        """Imports BibTeX file or raw string content."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        try:
            # Prefer pybtex for full LaTeX accent/person parsing; fall back transparently if absent or non-strict
            from pybtex.database import parse_string
            bib_data = parse_string(content, "bibtex")
            for key, entry in bib_data.entries.items():
                fields = entry.fields
                authors = [str(person) for person in entry.persons.get("author", [])]
                self.add(ReferenceItem(
                    citekey=key,
                    entry_type=entry.type,
                    title=fields.get("title", ""),
                    authors=authors,
                    year=fields.get("year", fields.get("date", "")),
                    journal=fields.get("journal", fields.get("journaltitle", "")),
                    booktitle=fields.get("booktitle", ""),
                    publisher=fields.get("publisher", ""),
                    volume=fields.get("volume", ""),
                    number=fields.get("number", ""),
                    pages=fields.get("pages", ""),
                    doi=fields.get("doi", ""),
                    url=fields.get("url", ""),
                    abstract=fields.get("abstract", "")
                ))
            return
        except Exception:
            pass

        for etype, key, fields in self._parse_bibtex_fallback(content):
            authors_str = fields.get("author", "")
            authors = [a.strip() for a in re.split(r'\s+and\s+', authors_str) if a.strip()] if authors_str else []
            self.add(ReferenceItem(
                citekey=key,
                entry_type=etype,
                title=fields.get("title", ""),
                authors=authors,
                year=fields.get("year", fields.get("date", "")),
                journal=fields.get("journal", fields.get("journaltitle", "")),
                booktitle=fields.get("booktitle", ""),
                publisher=fields.get("publisher", ""),
                volume=fields.get("volume", ""),
                number=fields.get("number", ""),
                pages=fields.get("pages", ""),
                doi=fields.get("doi", ""),
                url=fields.get("url", ""),
                abstract=fields.get("abstract", "")
            ))

    def import_ris(self, filepath_or_content: str) -> int:
        """Imports RIS reference files exported by Zotero, Mendeley, or EndNote."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        records = content.split("ER  -")
        count = 0
        for rec in records:
            if not rec.strip():
                continue
            fields = {}
            authors = []
            tags = []
            for line in rec.splitlines():
                line = line.strip()
                if len(line) >= 6 and line[2:6] == "  - ":
                    tag = line[:2]
                    val = line[6:].strip()
                    if tag in {"AU", "A1", "A2"}:
                        authors.append(val)
                    elif tag == "KW":
                        tags.append(val)
                    elif tag not in fields:
                        fields[tag] = val

            title = fields.get("TI") or fields.get("T1", "")
            if not title and not authors:
                continue

            year = fields.get("PY") or fields.get("Y1", "")
            m_year = re.search(r'\b(19\d\d|20\d\d)\b', year)
            year_clean = m_year.group(1) if m_year else year

            first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower() or "item"
            base_key = f"{first_author}{year_clean}" if year_clean else f"{first_author}_{count + 1}"
            citekey = self._make_unique_citekey(base_key)

            journal = fields.get("JO") or fields.get("JF") or fields.get("T2", "")
            item = ReferenceItem(
                citekey=citekey,
                entry_type="article" if fields.get("TY") in {"JOUR", "ELEC"} else "book",
                title=title,
                authors=authors,
                year=year_clean,
                journal=journal,
                volume=fields.get("VL", ""),
                number=fields.get("IS", ""),
                pages=f"{fields.get('SP', '')}-{fields.get('EP', '')}".strip("-"),
                doi=fields.get("DO", ""),
                url=fields.get("UR", ""),
                abstract=fields.get("AB") or fields.get("N2", ""),
                tags=tags
            )
            self.add(item)
            count += 1
        return count

    def import_csl_json(self, filepath_or_content: str) -> int:
        """Imports CSL-JSON reference files with collision-safe citekey disambiguation."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        try:
            data = json.loads(content)
        except Exception:
            return 0

        if isinstance(data, dict):
            data = [data]

        count = 0
        for entry in data:
            if not isinstance(entry, dict):
                continue
            authors = []
            for author in entry.get("author", []):
                if isinstance(author, dict):
                    given = author.get("given", "")
                    family = author.get("family", "")
                    if family and given:
                        authors.append(f"{family}, {given}")
                    elif family:
                        authors.append(family)
                    elif author.get("literal"):
                        authors.append(author["literal"])
                elif isinstance(author, str):
                    authors.append(author)

            year = ""
            issued = entry.get("issued", {})
            if isinstance(issued, dict):
                date_parts = issued.get("date-parts", [[]])
                if date_parts and date_parts[0]:
                    year = str(date_parts[0][0])
            elif isinstance(issued, (str, int)):
                year = str(issued)

            raw_id = str(entry.get("id", "")).strip()
            if not raw_id:
                first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower() or "item"
                raw_id = f"{first_author}{year}" if year else f"{first_author}_{count + 1}"

            # Always disambiguate collisions so existing references are never silently overwritten
            citekey = self._make_unique_citekey(raw_id)

            item = ReferenceItem(
                citekey=citekey,
                entry_type=str(entry.get("type", "article")),
                title=str(entry.get("title", "")),
                authors=authors,
                year=year,
                journal=str(entry.get("container-title", "")),
                publisher=str(entry.get("publisher", "")),
                volume=str(entry.get("volume", "")),
                number=str(entry.get("issue", "")),
                pages=str(entry.get("page", "")),
                doi=str(entry.get("DOI", "")),
                url=str(entry.get("URL", "")),
                abstract=str(entry.get("abstract", ""))
            )
            self.add(item)
            count += 1
        return count

    @staticmethod
    def _connect_sqlite_ro(sqlite_path: str):
        """Opens SQLite database strictly in read-only URI mode (never falls back to read-write)."""
        import sqlite3
        import pathlib
        base_uri = pathlib.Path(os.path.abspath(sqlite_path)).as_uri()
        try:
            # Never open Zotero/Mendeley DBs read-write; immutable=1 handles active WAL locks from a running app
            return sqlite3.connect(base_uri + "?mode=ro", uri=True)
        except sqlite3.Error:
            return sqlite3.connect(base_uri + "?mode=ro&immutable=1", uri=True)

    def import_zotero_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Zotero local sqlite database in read-only mode, excluding deletedItems."""
        if not os.path.isfile(sqlite_path):
            return 0
        conn = self._connect_sqlite_ro(sqlite_path)
        cursor = conn.cursor()
        count = 0
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            if "items" not in tables:
                return 0

            deleted_clause = (
                "AND i.itemID NOT IN (SELECT itemID FROM deletedItems)"
                if "deletedItems" in tables else ""
            )
            cursor.execute(f"""
                SELECT i.itemID, i.key, it.typeName
                FROM items i
                JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
                WHERE it.typeName NOT IN ('attachment', 'note', 'annotation')
                {deleted_clause}
            """)
            items_meta = cursor.fetchall()

            for item_id, item_key, type_name in items_meta:
                fields_dict = {}
                if "itemData" in tables and "fields" in tables and "itemDataValues" in tables:
                    cursor.execute("""
                        SELECT f.fieldName, v.value
                        FROM itemData d
                        JOIN fields f ON d.fieldID = f.fieldID
                        JOIN itemDataValues v ON d.valueID = v.valueID
                        WHERE d.itemID = ?
                    """, (item_id,))
                    for f_name, f_val in cursor.fetchall():
                        fields_dict[f_name] = f_val

                authors = []
                if "itemCreators" in tables and "creatorData" in tables:
                    cursor.execute("""
                        SELECT c.lastName, c.firstName
                        FROM itemCreators ic
                        JOIN creatorData c ON ic.creatorID = c.creatorID
                        WHERE ic.itemID = ?
                        ORDER BY ic.orderIndex
                    """, (item_id,))
                    for last, first in cursor.fetchall():
                        if last and first:
                            authors.append(f"{last}, {first}")
                        elif last:
                            authors.append(last)

                title = fields_dict.get("title", "")
                if not title and not authors:
                    continue

                year_raw = fields_dict.get("date", "")
                m_year = re.search(r'\b(19\d\d|20\d\d)\b', year_raw)
                year = m_year.group(1) if m_year else year_raw

                base_key = fields_dict.get("citationKey", "")
                if not base_key:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "zotero").lower() or "zotero"
                    base_key = f"{first_author}{year}" if year else f"{first_author}_{item_key}"

                citekey = self._make_unique_citekey(base_key)

                ref_item = ReferenceItem(
                    citekey=citekey,
                    entry_type=type_name,
                    title=title,
                    authors=authors,
                    year=year,
                    journal=fields_dict.get("publicationTitle", ""),
                    volume=fields_dict.get("volume", ""),
                    number=fields_dict.get("issue", ""),
                    pages=fields_dict.get("pages", ""),
                    doi=fields_dict.get("DOI", ""),
                    url=fields_dict.get("url", ""),
                    abstract=fields_dict.get("abstractNote", "")
                )
                self.add(ref_item)
                count += 1
        except Exception as exc:
            logger.warning("Zotero SQLite import encountered error: %s", exc)
        finally:
            conn.close()
        return count

    def import_mendeley_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Mendeley Desktop sqlite database in read-only mode."""
        if not os.path.isfile(sqlite_path):
            return 0
        conn = self._connect_sqlite_ro(sqlite_path)
        cursor = conn.cursor()
        count = 0
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            if "Documents" not in tables:
                return 0

            cursor.execute("""
                SELECT id, title, type, publication, year, volume, issue, pages, doi, url, abstract, citationKey
                FROM Documents
                WHERE deletionPending = 'false' OR deletionPending IS NULL
            """)
            docs = cursor.fetchall()

            for doc in docs:
                doc_id, title, dtype, pub, year, vol, iss, pgs, doi, url, abs_txt, raw_key = doc
                authors = []
                if "DocumentContributors" in tables:
                    cursor.execute("""
                        SELECT lastName, firstNames
                        FROM DocumentContributors
                        WHERE documentId = ?
                        ORDER BY id
                    """, (doc_id,))
                    for last, first in cursor.fetchall():
                        if last and first:
                            authors.append(f"{last}, {first}")
                        elif last:
                            authors.append(last)

                if not title and not authors:
                    continue

                base_key = raw_key
                if not base_key:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "mendeley").lower() or "mendeley"
                    base_key = f"{first_author}{year}" if year else f"{first_author}_{doc_id}"

                citekey = self._make_unique_citekey(base_key)

                self.add(ReferenceItem(
                    citekey=citekey,
                    entry_type=dtype or "article",
                    title=title or "",
                    authors=authors,
                    year=str(year) if year else "",
                    journal=pub or "",
                    volume=str(vol) if vol else "",
                    number=str(iss) if iss else "",
                    pages=str(pgs) if pgs else "",
                    doi=doi or "",
                    url=url or "",
                    abstract=abs_txt or ""
                ))
                count += 1
        except Exception as exc:
            logger.warning("Mendeley SQLite import encountered error: %s", exc)
        finally:
            conn.close()
        return count

    @classmethod
    def auto_detect_zotero_sqlite(cls) -> Optional[str]:
        """Auto-detects default local Zotero SQLite database path across OSes."""
        import platform
        import glob
        home = os.path.expanduser("~")
        candidates = [
            os.path.join(home, "Zotero", "zotero.sqlite"),
        ]
        sys_name = platform.system()
        if sys_name == "Windows":
            appdata = os.environ.get("APPDATA", "")
            if appdata:
                candidates.extend(glob.glob(os.path.join(appdata, "Zotero", "Zotero", "Profiles", "*", "zotero", "zotero.sqlite")))
        elif sys_name == "Darwin":
            candidates.extend(glob.glob(os.path.join(home, "Library", "Application Support", "Zotero", "Profiles", "*", "zotero", "zotero.sqlite")))
        else:
            candidates.extend(glob.glob(os.path.join(home, ".zotero", "zotero", "*", "zotero.sqlite")))

        for p in candidates:
            if os.path.isfile(p):
                return p
        return None

    def import_auto(self, filepath: str) -> int:
        """Automatically detects format (.bib, .ris, .json, .sqlite) and imports."""
        if not os.path.isfile(filepath):
            return 0
        ext = os.path.splitext(filepath)[1].lower()
        if ext == ".bib":
            before = len(self.references)
            self.import_bibtex(filepath)
            return len(self.references) - before
        elif ext == ".ris":
            return self.import_ris(filepath)
        elif ext == ".json":
            return self.import_csl_json(filepath)
        elif ext == ".sqlite":
            c = self.import_zotero_sqlite(filepath)
            if c == 0:
                c = self.import_mendeley_sqlite(filepath)
            return c
        return 0

    def export_bibtex(self, filepath: str):
        content = "".join(item.to_bibtex() + "\n\n" for item in self.references.values())
        atomic_write(filepath, content)

    def format_citation(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[@{citekey}]"

        first_author = ref.authors[0].split(",")[0] if ref.authors else "Anonymous"
        year = ref.year or "n.d."
        s = style.lower()

        if s == "apa":
            if len(ref.authors) > 2:
                return f"({first_author} et al., {year})"
            elif len(ref.authors) == 2:
                second = ref.authors[1].split(",")[0]
                return f"({first_author} & {second}, {year})"
            return f"({first_author}, {year})"
        elif s == "ieee":
            return f"[{citekey}]"
        elif s in ("chicago", "chicago-author-date"):
            return f"({first_author} {year})"
        elif s == "harvard":
            if len(ref.authors) > 2:
                return f"({first_author} et al. {year})"
            return f"({first_author}, {year})"
        elif s in ("nature", "vancouver"):
            return f"[{citekey}]"
        elif s == "mla":
            return f"({first_author})"
        return f"[@{citekey}]"

    def format_bibliography_entry(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[{citekey}] (Reference missing)"

        authors_comma = ", ".join(ref.authors) if ref.authors else "Unknown Author"
        authors_apa = self._format_authors_apa(ref.authors)
        authors_ieee = self._format_authors_ieee(ref.authors)
        year = ref.year or "n.d."
        title = (ref.title or "").strip()
        title_clean = title.rstrip(".")
        journal = (ref.journal or ref.booktitle or ref.publisher or "").strip()
        pages = f", pp. {ref.pages}" if ref.pages else ""
        doi_url = self._format_doi_url(ref.doi)
        bare_doi = self._clean_doi(ref.doi)
        doi_suffix = f" {doi_url}" if doi_url else ""

        s = style.lower()
        if s == "apa":
            is_book = ref.entry_type in ("book", "inbook", "thesis", "phdthesis", "mastersthesis")
            title_part = f"*{title_clean}*." if is_book else f"{title_clean}."
            out = f"{authors_apa} ({year}). {title_part}"
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f", *{ref.volume}*"
                    if ref.number:
                        out += f"({ref.number})"
                if ref.pages:
                    out += f", {ref.pages}"
                out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "ieee":
            out = f"[{citekey}] {authors_ieee}, \"{title_clean},\""
            if journal:
                out += f" *{journal}*,"
            if ref.volume:
                out += f" vol. {ref.volume},"
            if ref.number:
                out += f" no. {ref.number},"
            if ref.pages:
                out += f" pp. {ref.pages},"
            out += f" {year}."
            if bare_doi:
                out += f" doi: {bare_doi}."
            return out

        elif s in ("chicago", "chicago-author-date"):
            out = f"{authors_comma}. {year}. \"{title_clean}.\""
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f" {ref.volume}"
                    if ref.number:
                        out += f" ({ref.number})"
                if ref.pages:
                    out += f": {ref.pages}"
                out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "harvard":
            out = f"{authors_comma} ({year}) '{title_clean}', *{journal}*"
            if ref.volume:
                out += f", {ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f", pp. {ref.pages}"
            out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "nature":
            out = f"{authors_comma}. {title_clean}. *{journal}*"
            if ref.volume:
                out += f" **{ref.volume}**"
            if ref.pages:
                out += f", {ref.pages}"
            out += f" ({year})."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "vancouver":
            j_clean = journal.rstrip(".")
            out = f"{authors_comma}. {title_clean}. {j_clean}. {year}"
            if ref.volume:
                out += f";{ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f":{ref.pages}"
            out += "."
            if doi_url:
                out += f" doi:{bare_doi}"
            return out

        elif s == "mla":
            out = f"{authors_comma}. \"{title_clean}.\" *{journal}*"
            if ref.volume:
                out += f", vol. {ref.volume}"
            if ref.number:
                out += f", no. {ref.number}"
            out += f", {year}{pages}."
            if doi_url:
                out += f" {doi_url}"
            return out

        return f"- **{authors_comma}** ({year}). {title_clean}. *{journal}*.{doi_suffix}"

    def generate_bibliography(self, citekeys: List[str], style: str = "apa") -> str:
        """
        Generates a formatted bibliography.
        Author-date styles (APA, Harvard, Chicago, MLA) are sorted alphabetically by
        first-author surname, then year, then title.
        Numbered styles (IEEE, Vancouver, Nature) preserve citation appearance order.
        """
        s = style.lower()
        # Preserve first-appearance order while deduplicating for numbered styles (IEEE/Vancouver/Nature)
        unique_keys = list(dict.fromkeys(citekeys))

        if s in ("ieee", "vancouver", "nature"):
            ordered_keys = unique_keys
        else:
            def _author_sort_key(k: str):
                ref = self.get(k)
                if not ref:
                    return ("zzzz", "", "", k.lower())
                surname = self._author_surname(ref.authors[0]).lower() if ref.authors else "zzzz"
                return (surname, ref.year or "", (ref.title or "").lower(), k.lower())

            ordered_keys = sorted(unique_keys, key=_author_sort_key)

        entries = [self.format_bibliography_entry(k, style) for k in ordered_keys]
        return "\n\n".join(entries)

    def save(self):
        if not self.filepath:
            return
        data = {k: v.to_dict() for k, v in self.references.items()}
        atomic_write(self.filepath, json.dumps(data, indent=2))

    def load(self):
        self.references = {}
        self._token_index = {}
        if not self.filepath or not os.path.exists(self.filepath):
            return
        # Short-circuit empty placeholder files so json.load does not raise on newly initialized projects
        if os.path.getsize(self.filepath) == 0:
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.references = {k: ReferenceItem.from_dict(v) for k, v in data.items()}
            self._build_index()
        except Exception as exc:
            logger.warning("Failed to load references from %s: %s", self.filepath, exc)
            self._build_index()

    def update_from_bibtex(self, old_citekey: Optional[str], raw_bibtex: str) -> Optional[ReferenceItem]:
        """Parses a raw BibTeX entry and updates/replaces the target reference in-place."""
        parsed = self._parse_bibtex_fallback(raw_bibtex or "")
        if not parsed:
            raise ValueError("Could not parse a valid BibTeX entry.")
        etype, new_key, fields = parsed[0]
        if not new_key:
            raise ValueError("BibTeX entry is missing a citekey.")
        authors_str = fields.get("author", "")
        authors = [a.strip() for a in re.split(r'\s+and\s+', authors_str) if a.strip()] if authors_str else []
        # Preserve non-BibTeX library metadata (tags, pdf_path, notes) across raw BibTeX source edits
        existing = self.get(old_citekey) if old_citekey else None
        item = ReferenceItem(
            citekey=new_key,
            entry_type=etype,
            title=fields.get("title", ""),
            authors=authors,
            year=fields.get("year", fields.get("date", "")),
            journal=fields.get("journal", fields.get("journaltitle", "")),
            booktitle=fields.get("booktitle", ""),
            publisher=fields.get("publisher", ""),
            volume=fields.get("volume", ""),
            number=fields.get("number", ""),
            pages=fields.get("pages", ""),
            doi=fields.get("doi", ""),
            url=fields.get("url", ""),
            abstract=fields.get("abstract", existing.abstract if existing else ""),
            tags=list(existing.tags) if existing else [],
            pdf_path=existing.pdf_path if existing else "",
            notes=existing.notes if existing else "",
        )
        if old_citekey and old_citekey != new_key:
            self.remove(old_citekey)
        self.add(item)
        return item

    def audit_project_citations(self, project: Any) -> Dict[str, Any]:
        """Convenience wrapper around module-level ``audit_project_citations``."""
        return audit_project_citations(project, self)

    @staticmethod
    def extract_pdf_annotations(pdf_path: str) -> List[Dict[str, Any]]:
        """Convenience wrapper around module-level ``extract_pdf_annotations``."""
        return extract_pdf_annotations(pdf_path)

    def fetch_identifier_metadata(
        self,
        identifier: str,
        *,
        allow_network: bool = False,
        timeout: int = 10,
        add_to_library: bool = False,
    ) -> Dict[str, Any]:
        """Opt-in DOI/PMID/arXiv/ISBN lookup (strictly blocked unless allow_network=True)."""
        result = fetch_identifier_metadata(identifier, allow_network=allow_network, timeout=timeout)
        if add_to_library and isinstance(result.get("item"), ReferenceItem):
            item = result["item"]
            item.citekey = self._make_unique_citekey(item.citekey)
            result["citekey"] = item.citekey
            self.add(item)
        return result


# ==============================================================================
# JabRef / Zotero Pro: Citation Audit, PDF Annotation Extractor, Opt-In Metadata
# ==============================================================================

_CODE_FENCE_MASK_RE = re.compile(r"(?m)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.DOTALL)
_INLINE_CODE_MASK_RE = re.compile(r"(`+)([^`\n]+?)\1")
_LATEX_COMMENT_LINE_RE = re.compile(r"(?m)^[ \t]*%[^\n]*$")

_PANDOC_CITE_BRACKET_RE = re.compile(r"\[([^\[\]\r\n]*@[A-Za-z0-9_][^\[\]\r\n]*)\]")
_PANDOC_CITE_KEY_RE = re.compile(r"(?<![A-Za-z0-9_.])@([A-Za-z0-9_][A-Za-z0-9_:\-.]*)")

# Multi-cite BibLaTeX commands (\parencites, \textcites, \autocites, \cites, \footcites)
_MULTI_CITE_START_RE = re.compile(
    r"\\(?:parencites|textcites|autocites|footcites|cites)\*?"
)
# Single-group LaTeX/Natbib/BibLaTeX citation commands
_SINGLE_CITE_RE = re.compile(
    r"\\(?:parencite|textcite|autocite|footcite|fullcite|citeauthor|citeyear|citealp|citealt|citep|citet|nocite|cite)\*?"
    r"(?:\s*\[[^\]]*\]){0,2}\s*\{([^}]+)\}"
)


def _strip_non_citation_regions(text: str) -> str:
    """Masks fenced code, inline code, and full-line LaTeX comments before citation scanning."""
    if not text:
        return ""
    # Replace code blocks/comments with spaces first so code examples or commented-out drafts never trigger false audits
    out = _CODE_FENCE_MASK_RE.sub(" ", text)
    out = _INLINE_CODE_MASK_RE.sub(" ", out)
    out = _LATEX_COMMENT_LINE_RE.sub("", out)
    return out


def _consume_balanced(text: str, pos: int, open_ch: str, close_ch: str) -> Optional[Tuple[str, int]]:
    """Consumes balanced delimiters starting at ``pos``; returns (inner, end_pos) or None."""
    n = len(text)
    if pos >= n or text[pos] != open_ch:
        return None
    depth = 1
    i = pos + 1
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
        i += 1
    if depth != 0:
        return None
    return text[pos + 1:i - 1], i


def extract_citation_keys_from_text(text: str) -> List[str]:
    """
    Extracts all citation keys (preserving multiplicity) from Markdown/Pandoc and
    LaTeX/BibLaTeX/Natbib text:
    ``[@key]``, ``[@k1; @k2]``, ``\\cite``, ``\\parencite``, ``\\parencites``,
    ``\\textcite``, ``\\textcites``, ``\\autocite``, ``\\autocites``, ``\\citep``, ``\\citet``.
    """
    cleaned = _strip_non_citation_regions(text)
    if not cleaned:
        return []

    keys: List[str] = []

    # 1. Pandoc bracketed citations [@key] / [see @key1, p. 4; @key2]
    for bm in _PANDOC_CITE_BRACKET_RE.finditer(cleaned):
        inner = bm.group(1)
        for km in _PANDOC_CITE_KEY_RE.finditer(inner):
            k = km.group(1).rstrip(".,;:")
            if k:
                keys.append(k)

    # 2. Multi-cite BibLaTeX commands (\parencites, \textcites, \autocites, \cites, \footcites)
    #    Mask matched multi-cite spans so the single-cite regex never double-counts them.
    masked_chars = list(cleaned)
    n = len(cleaned)
    for mm in _MULTI_CITE_START_RE.finditer(cleaned):
        pos = mm.end()
        # Optional global (pre)(post) parentheses
        for _ in range(2):
            while pos < n and cleaned[pos].isspace():
                pos += 1
            if pos < n and cleaned[pos] == "(":
                res = _consume_balanced(cleaned, pos, "(", ")")
                if res is not None:
                    pos = res[1]
        # Repeated [pre][post]{key1, key2} groups
        any_group = False
        while pos < n:
            saved = pos
            while pos < n and cleaned[pos].isspace():
                pos += 1
            # Up to 2 optional bracket args before each brace group
            for _ in range(2):
                while pos < n and cleaned[pos].isspace():
                    pos += 1
                if pos < n and cleaned[pos] == "[":
                    res = _consume_balanced(cleaned, pos, "[", "]")
                    if res is not None:
                        pos = res[1]
            while pos < n and cleaned[pos].isspace():
                pos += 1
            if pos < n and cleaned[pos] == "{":
                res = _consume_balanced(cleaned, pos, "{", "}")
                if res is not None:
                    brace_inner, pos = res
                    any_group = True
                    for raw_k in brace_inner.split(","):
                        ck = raw_k.strip()
                        # Ignore \nocite{*} wildcard markers when collecting explicit reference keys
                        if ck and ck != "*":
                            keys.append(ck)
                    continue
            pos = saved
            break

        if any_group:
            # Blank out consumed multi-cite spans so _SINGLE_CITE_RE cannot double-count their citekeys
            for idx in range(mm.start(), pos):
                masked_chars[idx] = " "

    cleaned_after_multi = "".join(masked_chars)

    # 3. Single-group LaTeX citation commands
    for sm in _SINGLE_CITE_RE.finditer(cleaned_after_multi):
        for raw_k in sm.group(1).split(","):
            ck = raw_k.strip()
            if ck and ck != "*":
                keys.append(ck)

    return keys


def audit_project_citations(project: Any, ref_manager: Optional[ReferenceManager]) -> Dict[str, Any]:
    """
    Scans ALL non-trash chapters/documents in ``project`` for Pandoc and LaTeX/BibLaTeX
    citations (``[@key]``, ``\\cite``, ``\\parencite``, ``\\parencites``, ``\\textcite``,
    ``\\textcites``, ``\\autocite``, ``\\autocites``, ``\\citep``, ``\\citet``) and compares
    them against ``ref_manager``.

    Returns:
        ``{
            "cited_keys": [...],
            "missing_keys": [...],
            "uncited_library_keys": [...],
            "per_chapter_counts": {chapter_title: {key: count, ...}, ...},
            "total_citations": int,
            "chapter_details": [...],
        }``
    """
    library_keys = set(ref_manager.references.keys()) if ref_manager is not None else set()

    docs_to_scan: List[Tuple[str, str, str]] = []  # (item_id, title, text)
    if isinstance(project, dict):
        for title, txt in project.items():
            docs_to_scan.append((str(title), str(title), str(txt or "")))
    elif project is not None:
        items_map = getattr(project, "items", {}) or {}
        trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None

        def _in_trash(iid: str, it: Any) -> bool:
            if getattr(it, "type", "") == "trash":
                return True
            if hasattr(project, "is_in_trash"):
                try:
                    return bool(project.is_in_trash(iid))
                except Exception:
                    pass
            if trash_id and hasattr(project, "is_descendant"):
                try:
                    return bool(project.is_descendant(trash_id, iid))
                except Exception:
                    pass
            return False

        # Walk binder in deterministic hierarchy order if available
        ordered_ids: List[str] = []
        seen_ids: set = set()

        def _walk(ids: List[str]) -> None:
            for iid in ids:
                if iid in seen_ids or iid not in items_map:
                    continue
                seen_ids.add(iid)
                it = items_map[iid]
                if _in_trash(iid, it):
                    continue
                ordered_ids.append(iid)
                _walk(getattr(it, "children", []) or [])

        roots = getattr(project, "root_item_ids", None)
        if roots:
            _walk(list(roots))
        for iid in items_map:
            if iid not in seen_ids and not _in_trash(iid, items_map[iid]):
                ordered_ids.append(iid)

        for iid in ordered_ids:
            it = items_map[iid]
            if getattr(it, "type", "") == "folder":
                continue
            txt = project.get_text(iid) if hasattr(project, "get_text") else ""
            docs_to_scan.append((str(iid), str(getattr(it, "title", iid)), str(txt or "")))

    cited_set: set = set()
    per_chapter_counts: Dict[str, Dict[str, int]] = {}
    chapter_details: List[Dict[str, Any]] = []
    total_citations = 0

    for item_id, title, text in docs_to_scan:
        found = extract_citation_keys_from_text(text)
        counts: Dict[str, int] = {}
        for k in found:
            counts[k] = counts.get(k, 0) + 1
            cited_set.add(k)
            total_citations += 1

        # Disambiguate duplicate chapter titles safely
        ch_label = title
        if ch_label in per_chapter_counts:
            ch_label = f"{title} ({item_id[:6]})"
        per_chapter_counts[ch_label] = counts
        chapter_details.append(
            {
                "item_id": item_id,
                "title": title,
                "counts": counts,
                "missing_keys": sorted(k for k in counts if k not in library_keys),
            }
        )

    cited_keys = sorted(cited_set)
    missing_keys = sorted(cited_set - library_keys)
    uncited_library_keys = sorted(library_keys - cited_set)

    return {
        "cited_keys": cited_keys,
        "missing_keys": missing_keys,
        "uncited_library_keys": uncited_library_keys,
        "per_chapter_counts": per_chapter_counts,
        "total_citations": total_citations,
        "chapter_details": chapter_details,
    }


def _rect_from_annotation(annot_obj: Any) -> Optional[Tuple[float, float, float, float]]:
    """Extracts bounding box (x0, y0, x1, y1) from /QuadPoints or /Rect."""
    try:
        # Prefer /QuadPoints over /Rect because highlight quads wrap actual glyph baselines more tightly
        qp = annot_obj.get("/QuadPoints")
        if qp is not None:
            qp_obj = qp.get_object() if hasattr(qp, "get_object") else qp
            nums = [float(v) for v in qp_obj]
            if len(nums) >= 8:
                xs = nums[0::2]
                ys = nums[1::2]
                return (min(xs), min(ys), max(xs), max(ys))
    except Exception:
        pass
    try:
        rect = annot_obj.get("/Rect")
        if rect is not None:
            rect_obj = rect.get_object() if hasattr(rect, "get_object") else rect
            nums = [float(v) for v in rect_obj]
            if len(nums) >= 4:
                return (min(nums[0], nums[2]), min(nums[1], nums[3]), max(nums[0], nums[2]), max(nums[1], nums[3]))
    except Exception:
        pass
    return None


def extract_pdf_annotations(pdf_path: str) -> List[Dict[str, Any]]:
    """
    Uses ``pypdf`` to extract PDF ``/Highlight``, ``/Text`` (sticky notes), ``/Underline``,
    ``/Squiggly``, ``/StrikeOut``, and ``/FreeText`` annotations along with 1-indexed page
    numbers, surrounding page text, and clean Markdown quote notes ready for Research Notes.
    """
    if not pdf_path or not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    from pypdf import PdfReader

    reader = PdfReader(pdf_path)
    annotations: List[Dict[str, Any]] = []
    target_subtypes = {"/Highlight", "/Text", "/Underline", "/Squiggly", "/StrikeOut", "/FreeText"}

    for page_idx, page in enumerate(reader.pages, start=1):
        raw_annots = page.get("/Annots")
        if not raw_annots:
            continue
        annots_list = raw_annots.get_object() if hasattr(raw_annots, "get_object") else raw_annots
        if not annots_list:
            continue

        # Extract full page text once per annotated page + coordinate-tagged fragments via PDF text matrix (tm[4], tm[5])
        positioned_frags: List[Tuple[float, float, str]] = []
        full_page_text = ""
        try:
            def _visitor(text_chunk: str, _cm: Any, tm: Any, _font_dict: Any, _font_size: Any) -> None:
                if text_chunk and text_chunk.strip():
                    try:
                        tx = float(tm[4])
                        ty = float(tm[5])
                    except Exception:
                        tx, ty = 0.0, 0.0
                    positioned_frags.append((tx, ty, text_chunk))

            full_page_text = page.extract_text(visitor_text=_visitor) or ""
        except Exception:
            try:
                full_page_text = page.extract_text() or ""
            except Exception:
                full_page_text = ""

        clean_page_excerpt = " ".join(full_page_text.split())[:280]

        for ref in annots_list:
            try:
                annot = ref.get_object() if hasattr(ref, "get_object") else ref
            except Exception:
                continue
            if not hasattr(annot, "get"):
                continue

            subtype = str(annot.get("/Subtype", ""))
            if subtype not in target_subtypes:
                continue

            contents = str(annot.get("/Contents", "") or "").strip()
            author = str(annot.get("/T", "") or "").strip()
            rect = _rect_from_annotation(annot)

            surrounding_text = ""
            if rect is not None and positioned_frags:
                x0, y0, x1, y1 = rect
                # Match fragments whose baseline falls near the annotation rectangle (+/- 18 pt)
                nearby = [
                    frag_txt.strip()
                    for fx, fy, frag_txt in positioned_frags
                    if (y0 - 18.0 <= fy <= y1 + 18.0) and (x0 - 40.0 <= fx <= x1 + 120.0 or x1 - x0 < 30.0)
                ]
                surrounding_text = " ".join(nearby).strip()

            if not surrounding_text:
                surrounding_text = clean_page_excerpt

            subtype_clean = subtype.lstrip("/")
            quote_lines = []
            if surrounding_text:
                quote_lines.append(f'> "{surrounding_text}" (p. {page_idx}, {subtype_clean})')
            else:
                quote_lines.append(f"> [PDF {subtype_clean}, p. {page_idx}]")
            if contents:
                note_prefix = f"Note ({author}): " if author else "Note: "
                quote_lines.append(f"> — *{note_prefix}{contents}*")

            annotations.append(
                {
                    "page": page_idx,
                    "subtype": subtype_clean,
                    "contents": contents,
                    "author": author,
                    "rect": list(rect) if rect is not None else None,
                    "surrounding_text": surrounding_text,
                    "quote_markdown": "\n".join(quote_lines),
                }
            )

    return annotations


def format_pdf_annotations_markdown(annotations: List[Dict[str, Any]], source_title: str = "") -> str:
    """Formats extracted PDF annotations as a clean Markdown Research Note."""
    header = f"## PDF Reading Notes: {source_title}\n\n" if source_title else "## PDF Reading Notes\n\n"
    if not annotations:
        return header + "*No highlights or text annotations found in PDF.*\n"
    blocks = [ann.get("quote_markdown", "") for ann in annotations if ann.get("quote_markdown")]
    return header + "\n\n".join(blocks) + "\n"


def classify_identifier(identifier: str) -> Tuple[str, str]:
    """Classifies a scholarly identifier string into ('doi'|'pmid'|'arxiv'|'isbn', normalized_value)."""
    raw = (identifier or "").strip()
    if not raw:
        raise ValueError("Identifier cannot be empty.")

    # Match DOI -> arXiv -> prefixed PMID -> ISBN before bare 6-9 digit PMID so 13-digit 978/979 ISBNs never collide
    # DOI
    bare_doi = ReferenceManager._clean_doi(raw)
    if re.match(r"^10\.\d{4,9}/\S+$", bare_doi):
        return "doi", bare_doi

    # arXiv
    m_arxiv = re.match(r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", raw, flags=re.IGNORECASE)
    if m_arxiv:
        return "arxiv", m_arxiv.group(1)

    # PMID
    m_pmid = re.match(r"^(?:pmid\s*[:#]?\s*)(\d{5,10})$", raw, flags=re.IGNORECASE)
    if m_pmid:
        return "pmid", m_pmid.group(1)

    # ISBN (10 or 13 digits with optional hyphens/spaces)
    m_isbn_prefix = re.match(r"^isbn(?:[- ]?1[03])?\s*[:#]?\s*([0-9Xx\- ]+)$", raw, flags=re.IGNORECASE)
    if m_isbn_prefix:
        clean_isbn = re.sub(r"[^0-9Xx]", "", m_isbn_prefix.group(1)).upper()
        if len(clean_isbn) in (10, 13):
            return "isbn", clean_isbn

    digits_only = re.sub(r"[^0-9Xx]", "", raw).upper()
    if len(digits_only) == 13 and digits_only.startswith(("978", "979")) and digits_only.isdigit():
        return "isbn", digits_only
    if len(digits_only) == 10 and ("-" in raw or digits_only.endswith("X")):
        return "isbn", digits_only
    if re.fullmatch(r"\d{6,9}", raw):
        return "pmid", raw

    raise ValueError(f"Unrecognized identifier format (expected DOI, PMID, arXiv ID, or ISBN): {identifier!r}")


def _http_get_text(url: str, timeout: int = 10) -> str:
    """Performs a strictly HTTPS GET request with polite User-Agent, timeout, and StrictAirGapPolicy gate."""
    from ..core.security import StrictAirGapPolicy

    StrictAirGapPolicy.assert_network_allowed(f"HTTPS metadata fetch ({url})")

    import urllib.request

    if not url.startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS URL: {url!r}")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Multi-Writer/1.3 (mailto:offline-research@local)",
            "Accept": "application/json, application/atom+xml, text/xml;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=max(1, int(timeout))) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _make_default_citekey(authors: List[str], year: str, fallback: str) -> str:
    surname = ReferenceManager._author_surname(authors[0]) if authors else fallback
    clean_sur = re.sub(r"[^a-zA-Z0-9]", "", surname).lower() or "ref"
    clean_yr = re.sub(r"[^0-9]", "", str(year or ""))[:4]
    return f"{clean_sur}{clean_yr}" if clean_yr else clean_sur


def fetch_identifier_metadata(
    identifier: str,
    *,
    allow_network: bool = False,
    timeout: int = 10,
) -> Dict[str, Any]:
    """
    Opt-in live metadata & retraction lookup for DOI (CrossRef), PMID (Europe PMC),
    arXiv (arXiv Atom API), and ISBN (Open Library).

    STRICT AIR-GAP DEFAULT: Raises ``PermissionError`` unless ``allow_network=True``
    is explicitly passed! Zero network calls ever occur when ``allow_network=False``.
    """
    if not allow_network:
        # Enforce strict air-gap boundary BEFORE importing network XML/URL libs or opening any socket
        raise PermissionError(
            "Live identifier lookup is disabled by default (air-gap safety). "
            "Pass allow_network=True explicitly to query CrossRef/Europe PMC/arXiv."
        )

    import urllib.parse
    import xml.etree.ElementTree as ET

    id_type, norm_id = classify_identifier(identifier)
    retracted = False
    retraction_notice = ""
    source = ""
    title = ""
    authors: List[str] = []
    year = ""
    journal = ""
    publisher = ""
    volume = ""
    number = ""
    pages = ""
    doi = ""
    url = ""
    abstract = ""
    entry_type = "article"

    if id_type == "doi":
        source = "CrossRef"
        encoded = urllib.parse.quote(norm_id, safe="")
        raw = _http_get_text(f"https://api.crossref.org/works/{encoded}", timeout=timeout)
        msg = (json.loads(raw) or {}).get("message", {})
        titles = msg.get("title") or []
        title = str(titles[0]) if titles else ""
        for a in msg.get("author", []) or []:
            fam = str(a.get("family", "")).strip()
            giv = str(a.get("given", "")).strip()
            if fam and giv:
                authors.append(f"{fam}, {giv}")
            elif fam:
                authors.append(fam)
            elif a.get("name"):
                authors.append(str(a["name"]))
        for date_key in ("published-print", "published-online", "issued", "created"):
            parts = ((msg.get(date_key) or {}).get("date-parts") or [[]])[0]
            if parts:
                year = str(parts[0])
                break
        containers = msg.get("container-title") or []
        journal = str(containers[0]) if containers else ""
        publisher = str(msg.get("publisher", "") or "")
        volume = str(msg.get("volume", "") or "")
        number = str(msg.get("issue", "") or "")
        pages = str(msg.get("page", "") or "")
        doi = str(msg.get("DOI", norm_id) or norm_id)
        url = str(msg.get("URL", f"https://doi.org/{doi}") or "")
        abstract = re.sub(r"<[^>]+>", "", str(msg.get("abstract", "") or "")).strip()

        # Retraction checks inspect multiple CrossRef signals because publishers populate them inconsistently
        for upd in msg.get("update-to", []) or []:
            u_type = str(upd.get("type", "")).lower()
            if "retract" in u_type:
                retracted = True
                retraction_notice = f"CrossRef update-to: {upd.get('label') or u_type}"
        rel = msg.get("relation") or {}
        if "is-retracted-by" in rel or "retracted-by" in rel:
            retracted = True
            retraction_notice = retraction_notice or "CrossRef relation: is-retracted-by"
        if re.search(r"\bretracted\b", title, flags=re.IGNORECASE):
            retracted = True
            retraction_notice = retraction_notice or "Title indicates retraction"

    elif id_type == "pmid":
        source = "Europe PMC"
        query = urllib.parse.quote(f"EXT_ID:{norm_id} AND SRC:MED", safe="")
        raw = _http_get_text(
            f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query={query}&format=json&resultType=core",
            timeout=timeout,
        )
        results = ((json.loads(raw) or {}).get("resultList") or {}).get("result") or []
        if not results:
            raise LookupError(f"PMID {norm_id} not found in Europe PMC.")
        rec = results[0]
        title = str(rec.get("title", "") or "").rstrip(".")
        for a in ((rec.get("authorList") or {}).get("author") or []):
            full = str(a.get("fullName") or "").strip()
            last = str(a.get("lastName") or "").strip()
            first = str(a.get("firstName") or "").strip()
            if last and first:
                authors.append(f"{last}, {first}")
            elif full:
                authors.append(full)
        year = str(rec.get("pubYear", "") or "")
        journal = str(((rec.get("journalInfo") or {}).get("journal") or {}).get("title") or rec.get("journalTitle") or "")
        volume = str((rec.get("journalInfo") or {}).get("volume") or rec.get("journalVolume") or "")
        number = str((rec.get("journalInfo") or {}).get("issue") or rec.get("issue") or "")
        pages = str(rec.get("pageInfo", "") or "")
        doi = str(rec.get("doi", "") or "")
        url = f"https://europepmc.org/article/MED/{norm_id}"
        abstract = str(rec.get("abstractText", "") or "")

        pub_types = [str(pt).lower() for pt in ((rec.get("pubTypeList") or {}).get("pubType") or [])]
        if str(rec.get("isRetracted", "")).upper() in ("Y", "YES", "TRUE") or any("retract" in pt for pt in pub_types):
            retracted = True
            retraction_notice = "Europe PMC flagged publication as retracted."

    elif id_type == "arxiv":
        source = "arXiv"
        encoded = urllib.parse.quote(norm_id, safe="/")
        raw = _http_get_text(f"https://export.arxiv.org/api/query?id_list={encoded}", timeout=timeout)
        root = ET.fromstring(raw)
        ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
        entry = root.find("atom:entry", ns)
        if entry is None:
            raise LookupError(f"arXiv ID {norm_id} not found.")
        title = " ".join((entry.findtext("atom:title", default="", namespaces=ns) or "").split())
        authors = [
            (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
            for a in entry.findall("atom:author", ns)
            if (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
        ]
        published = entry.findtext("atom:published", default="", namespaces=ns) or ""
        year = published[:4] if len(published) >= 4 else ""
        journal = "arXiv preprint"
        url = (entry.findtext("atom:id", default="", namespaces=ns) or f"https://arxiv.org/abs/{norm_id}").strip()
        abstract = " ".join((entry.findtext("atom:summary", default="", namespaces=ns) or "").split())
        comment = (entry.findtext("arxiv:comment", default="", namespaces=ns) or "").lower()
        if "withdrawn" in comment or "retracted" in comment or "withdrawn" in title.lower():
            retracted = True
            retraction_notice = "arXiv submission marked withdrawn/retracted."

    elif id_type == "isbn":
        source = "Open Library"
        entry_type = "book"
        raw = _http_get_text(
            f"https://openlibrary.org/api/books?bibkeys=ISBN:{norm_id}&format=json&jscmd=data",
            timeout=timeout,
        )
        book = (json.loads(raw) or {}).get(f"ISBN:{norm_id}")
        if not book:
            raise LookupError(f"ISBN {norm_id} not found in Open Library.")
        title = str(book.get("title", "") or "")
        authors = [str(a.get("name", "")).strip() for a in (book.get("authors") or []) if a.get("name")]
        pub_date = str(book.get("publish_date", "") or "")
        m_yr = re.search(r"\b(19\d\d|20\d\d)\b", pub_date)
        year = m_yr.group(1) if m_yr else pub_date
        pubs = book.get("publishers") or []
        publisher = str(pubs[0].get("name", "")) if pubs and isinstance(pubs[0], dict) else ""
        url = str(book.get("url", "") or "")

    citekey = _make_default_citekey(authors, year, norm_id)
    item = ReferenceItem(
        citekey=citekey,
        entry_type=entry_type,
        title=title,
        authors=authors,
        year=year,
        journal=journal,
        publisher=publisher,
        volume=volume,
        number=number,
        pages=pages,
        doi=doi,
        url=url,
        abstract=abstract,
        tags=["RETRACTED"] if retracted else [],
        notes=retraction_notice,
    )

    return {
        "identifier_type": id_type,
        "identifier": norm_id,
        "source": source,
        "citekey": citekey,
        "title": title,
        "authors": authors,
        "year": year,
        "journal": journal,
        "publisher": publisher,
        "volume": volume,
        "number": number,
        "pages": pages,
        "doi": doi,
        "url": url,
        "abstract": abstract,
        "retracted": retracted,
        "retraction_notice": retraction_notice,
        "bibtex": item.to_bibtex(),
        "item": item,
    }
