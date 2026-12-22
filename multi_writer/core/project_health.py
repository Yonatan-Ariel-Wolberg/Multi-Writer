"""
Multi-Writer — Read-Only Project Health & Integrity Self-Check
======================================================================
Module:       multi_writer.core.project_health
Layer:        Core Storage & Diagnostics
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re, pathlib); multi_writer.core.{recovery, knowledge_graph};
              multi_writer.export.dual_engine

Purpose:
    Performs a fast, strictly read-only integrity audit of a Multi-Writer
    project workspace covering Binder backing files, orphaned files, advisory
    lock state, pending crash-recovery drafts, snapshot footprint, unresolved
    `[[Wikilinks]]`, missing BibTeX citation keys, local TeX/Typst engine
    availability, and Strict Air-Gap status.
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .knowledge_graph import KnowledgeGraphEngine
from .recovery import CrashRecoveryJournal
from ..export.dual_engine import discover_tex_engines

_CITE_KEY_RE = re.compile(
    r"\\(?:cite|parencite|textcite|autocite|footcite|citet|citep|parencites|textcites)"
    r"\*?(?:\[[^\]]*\])*\{([^}]+)\}"
)


def _compute_dir_size_bytes(root: Path) -> int:
    total = 0
    if not root.is_dir():
        return 0
    for dirpath, _dirnames, filenames in os.walk(str(root)):
        for fn in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, fn))
            except OSError:
                continue
    return total


def run_project_health_check(
    project: Any,
    *,
    ref_manager: Any = None,
    strict_airgap: bool = True,
) -> Dict[str, Any]:
    """Run a comprehensive read-only health and integrity audit on `project`."""
    if project is None:
        return {
            "status": "ISSUES",
            "issues": ["No active project loaded."],
            "warnings": [],
            "metrics": {},
        }

    root_dir = Path(getattr(project, "root_dir", "")).resolve()
    items = getattr(project, "items", {}) or {}
    docs_dir = Path(getattr(project, "docs_dir", root_dir / "docs")).resolve()
    snaps_dir = Path(getattr(project, "snapshots_dir", root_dir / "snapshots")).resolve()
    lock_file = root_dir / ".multiwriter.lock"

    issues: List[str] = []
    warnings: List[str] = []

    text_items = [it for it in items.values() if getattr(it, "type", "") == "text"]
    research_items = [it for it in items.values() if getattr(it, "type", "") == "research"]
    bible_items = [
        it for it in items.values()
        if getattr(it, "type", "") in ("character", "location", "organization")
    ]

    # 1. Backing file integrity & orphan scan (docs/<id>.md)
    missing_files: List[str] = []
    expected_doc_files = set()
    for iid, item in items.items():
        if getattr(item, "type", "") in ("folder", "trash"):
            continue
        fname_md = f"{iid}.md"
        fname_txt = f"{iid}.txt"
        expected_doc_files.add(fname_md)
        expected_doc_files.add(fname_txt)
        if docs_dir.is_dir() and not (docs_dir / fname_md).is_file() and not (docs_dir / fname_txt).is_file():
            missing_files.append(f"{getattr(item, 'title', iid)} ({fname_md})")

    orphaned_files: List[str] = []
    if docs_dir.is_dir():
        for entry in sorted(docs_dir.iterdir()):
            if entry.is_file() and entry.suffix in (".md", ".txt") and entry.name not in expected_doc_files:
                orphaned_files.append(entry.name)

    if missing_files:
        issues.append(f"{len(missing_files)} Binder document(s) missing backing .md files.")
    if orphaned_files:
        warnings.append(f"{len(orphaned_files)} orphaned document file(s) found inside {docs_dir.name}/.")

    # 2. Recovery journal & lockfile check
    pending_recovery = 0
    try:
        journal = CrashRecoveryJournal(str(root_dir))
        if journal.has_pending_recovery():
            pending_recovery = len(journal.get_recoverable_drafts())
            warnings.append(f"{pending_recovery} unrecovered crash-recovery draft(s) present.")
    except Exception:
        pass

    lock_active = lock_file.is_file()

    # 3. Snapshots & disk footprint
    snapshot_count = 0
    if snaps_dir.is_dir():
        for _dp, _dn, fns in os.walk(str(snaps_dir)):
            snapshot_count += sum(1 for f in fns if f.endswith((".md", ".txt")))
    disk_bytes = _compute_dir_size_bytes(root_dir)

    # 4. Wikilink & BibTeX citation integrity
    unresolved_wikilinks: List[str] = []
    try:
        kg = KnowledgeGraphEngine(project, ref_manager=ref_manager)
        kg.rebuild()
        unresolved_wikilinks = list(getattr(kg, "unresolved_links", []) or [])
        if unresolved_wikilinks:
            warnings.append(f"{len(unresolved_wikilinks)} unresolved [[Wikilink]](s) detected.")
    except Exception:
        pass

    missing_citekeys: List[str] = []
    if ref_manager is not None:
        known_keys = set((getattr(ref_manager, "references", {}) or {}).keys())
        cited_keys = set()
        for iid, item in items.items():
            if getattr(item, "type", "") in ("text", "research"):
                txt = project.get_text(iid) if hasattr(project, "get_text") else ""
                for m in _CITE_KEY_RE.finditer(txt):
                    for raw_k in m.group(1).split(","):
                        k = raw_k.strip()
                        if k:
                            cited_keys.add(k)
        missing_citekeys = sorted(cited_keys - known_keys)
        if missing_citekeys:
            warnings.append(
                f"{len(missing_citekeys)} cited BibTeX key(s) missing from Reference Library: "
                + ", ".join(missing_citekeys[:6])
            )

    # 5. Offline PDF engine availability
    engines = discover_tex_engines()
    total_words = project.get_manuscript_total_words() if hasattr(project, "get_manuscript_total_words") else 0

    status = "ISSUES" if issues else ("WARNINGS" if warnings else "HEALTHY")
    return {
        "status": status,
        "project_title": str(getattr(project, "title", "Untitled")),
        "project_root": str(root_dir),
        "issues": issues,
        "warnings": warnings,
        "metrics": {
            "total_words": int(total_words),
            "chapters": len(text_items),
            "research_notes": len(research_items),
            "bible_dossiers": len(bible_items),
            "missing_files": missing_files,
            "orphaned_files": orphaned_files,
            "pending_recovery_drafts": pending_recovery,
            "lockfile_active": lock_active,
            "snapshot_count": snapshot_count,
            "disk_bytes": disk_bytes,
            "unresolved_wikilinks": unresolved_wikilinks,
            "missing_citekeys": missing_citekeys,
            "recommended_pdf_engine": engines.get("recommended_mode", "builtin"),
            "has_typst": bool(engines.get("has_typst", False)),
            "strict_airgap": bool(strict_airgap),
        },
    }


def format_health_report_markdown(report: Dict[str, Any]) -> str:
    """Format a project health audit dict as concise, readable Markdown."""
    status = report.get("status", "UNKNOWN")
    badge = {"HEALTHY": "✅ HEALTHY", "WARNINGS": "⚠️ WARNINGS", "ISSUES": "❌ ISSUES"}.get(status, status)
    m = report.get("metrics") or {}
    kb = float(m.get("disk_bytes", 0)) / 1024.0
    size_str = f"{kb / 1024.0:.2f} MiB" if kb >= 1024.0 else f"{kb:.1f} KiB"

    lines = [
        f"## Project Health Check — {badge}",
        f"- **Project:** {report.get('project_title', 'Untitled')}",
        f"- **Manuscript:** {m.get('chapters', 0)} chapters · {m.get('research_notes', 0)} notes · "
        f"{m.get('bible_dossiers', 0)} bible dossiers · {m.get('total_words', 0):,} words",
        f"- **Snapshots & Storage:** {m.get('snapshot_count', 0)} version snapshot(s) · {size_str} on disk",
        f"- **Safety Controls:** Advisory Lock={'Active' if m.get('lockfile_active') else 'Inactive'} · "
        f"Strict Air-Gap={'Enabled (Offline)' if m.get('strict_airgap') else 'Unlocked'}",
        f"- **Offline PDF Engine:** `{m.get('recommended_pdf_engine', 'builtin')}` · "
        f"Typst={'Available' if m.get('has_typst') else 'Not installed'}",
    ]
    if report.get("issues"):
        lines.append("\n### Critical Issues")
        for iss in report["issues"]:
            lines.append(f"- ❌ {iss}")
    if report.get("warnings"):
        lines.append("\n### Warnings")
        for warn in report["warnings"]:
            lines.append(f"- ⚠️ {warn}")
    if not report.get("issues") and not report.get("warnings"):
        lines.append("\nAll backing files, snapshots, links, and citations passed cleanly.")
    return "\n".join(lines)
