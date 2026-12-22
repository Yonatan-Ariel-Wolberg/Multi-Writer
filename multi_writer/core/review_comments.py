"""
Multi-Writer — Margin Comments & Track Changes Review Engine
======================================================================
Module:       multi_writer.core.review_comments
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (integrates with core.recovery.atomic_write)

Purpose:
    Owns project-wide threaded margin comments (`ReviewComment`) and tracked
    insertions/deletions (`TrackChange`) persisted under `<project_root>/
    review_comments.json`. Bridges Multi-Writer's review pane with LaTeX
    (`todonotes`/`changes`) and Microsoft Word ISO/IEC 29500 OOXML exports.

Key Invariants & Design Notes:
    - Every mutation persists immediately via `atomic_write`, and deserialization
      isolates malformed individual records so one bad entry cannot drop the
      remaining review history.
    - OOXML export strips XML 1.0 illegal control characters, assigns sequential
      integer `w:id` values per `ST_DecimalNumber`, and sets `xml:space="preserve"`
      so Word and LibreOffice never reject or collapse comment whitespace.
    - LaTeX annotation export uses a single-pass character map so inserted
      `\\textbackslash{}` macros are never double-escaped.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
import re
import uuid
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

from .recovery import atomic_write


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_VALID_CHANGE_TYPES = ("ins", "del")
_VALID_CHANGE_STATUSES = ("pending", "accepted", "rejected")
# XML 1.0 forbids C0/C1 control codes (except HT/LF/CR); Word rejects comments.xml containing them
_INVALID_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")


def _utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string (compatible with OOXML w:date)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _strip_xml_ctrl(value: str) -> str:
    """Remove characters illegal in XML 1.0 documents."""
    return _INVALID_XML_CTRL_RE.sub("", str(value or ""))


def _author_initials(author: str) -> str:
    """Derive 1-4 character uppercase initials from an author name."""
    parts = [p for p in re.split(r"[\s._\-]+", (author or "").strip()) if p]
    if not parts:
        return "AU"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return "".join(p[0].upper() for p in parts[:4])


def _escape_latex(text: str) -> str:
    """Escape LaTeX special characters so exported annotations never break TeX compilation."""
    if not text:
        return ""
    replacements = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "#": r"\#",
        "$": r"\$",
        "%": r"\%",
        "&": r"\&",
        "_": r"\_",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    # Single-pass lookup prevents braces/backslashes inside replacements from being re-escaped
    return "".join(replacements.get(ch, ch) for ch in str(text))


@dataclass
class ReviewComment:
    """Represents a threaded margin comment anchored to a document line and optional quote."""

    id: str
    doc_id: str
    author: str
    text: str
    quote: str = ""
    line_no: int = 1
    created_at: str = field(default_factory=_utc_now_iso)
    resolved: bool = False
    replies: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.id = str(self.id or uuid.uuid4().hex[:12])
        self.doc_id = str(self.doc_id)
        self.author = str(self.author or "Author")
        self.text = str(self.text or "")
        self.quote = str(self.quote or "")
        try:
            self.line_no = max(1, int(self.line_no))
        except (TypeError, ValueError):
            self.line_no = 1
        self.created_at = str(self.created_at or _utc_now_iso())
        self.resolved = bool(self.resolved)
        if not isinstance(self.replies, list):
            self.replies = []

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "doc_id": self.doc_id,
            "author": self.author,
            "text": self.text,
            "quote": self.quote,
            "line_no": self.line_no,
            "created_at": self.created_at,
            "resolved": self.resolved,
            "replies": [dict(r) for r in self.replies],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReviewComment":
        if not isinstance(data, dict):
            raise ValueError("ReviewComment data must be a dictionary")
        return cls(
            id=data.get("id") or uuid.uuid4().hex[:12],
            doc_id=data.get("doc_id", ""),
            author=data.get("author", "Author"),
            text=data.get("text", ""),
            quote=data.get("quote", ""),
            line_no=data.get("line_no", 1),
            created_at=data.get("created_at") or _utc_now_iso(),
            resolved=bool(data.get("resolved", False)),
            replies=list(data.get("replies", [])),
        )


@dataclass
class TrackChange:
    """Represents a tracked insertion ('ins') or deletion ('del') with approval status."""

    id: str
    doc_id: str
    change_type: str  # "ins" | "del"
    text: str
    author: str = "Author"
    line_no: int = 1
    created_at: str = field(default_factory=_utc_now_iso)
    status: str = "pending"  # "pending" | "accepted" | "rejected"

    def __post_init__(self) -> None:
        self.id = str(self.id or uuid.uuid4().hex[:12])
        self.doc_id = str(self.doc_id)
        ctype = str(self.change_type or "").strip().lower()
        if ctype not in _VALID_CHANGE_TYPES:
            raise ValueError(
                f"Invalid change_type {self.change_type!r}; expected one of {_VALID_CHANGE_TYPES}"
            )
        self.change_type = ctype
        self.text = str(self.text or "")
        self.author = str(self.author or "Author")
        try:
            self.line_no = max(1, int(self.line_no))
        except (TypeError, ValueError):
            self.line_no = 1
        self.created_at = str(self.created_at or _utc_now_iso())
        st = str(self.status or "pending").strip().lower()
        if st not in _VALID_CHANGE_STATUSES:
            raise ValueError(
                f"Invalid status {self.status!r}; expected one of {_VALID_CHANGE_STATUSES}"
            )
        self.status = st

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "doc_id": self.doc_id,
            "change_type": self.change_type,
            "text": self.text,
            "author": self.author,
            "line_no": self.line_no,
            "created_at": self.created_at,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TrackChange":
        if not isinstance(data, dict):
            raise ValueError("TrackChange data must be a dictionary")
        return cls(
            id=data.get("id") or uuid.uuid4().hex[:12],
            doc_id=data.get("doc_id", ""),
            change_type=data.get("change_type", "ins"),
            text=data.get("text", ""),
            author=data.get("author", "Author"),
            line_no=data.get("line_no", 1),
            created_at=data.get("created_at") or _utc_now_iso(),
            status=data.get("status", "pending"),
        )


class ReviewManager:
    """
    Manages project-wide margin comments and tracked changes with atomic JSON persistence.
    Persists to `<project_root>/review_comments.json`.
    """

    FILENAME = "review_comments.json"
    SCHEMA_VERSION = 1

    def __init__(self, project_root: str):
        self.project_root = os.path.abspath(project_root)
        self.store_path = os.path.join(self.project_root, self.FILENAME)
        self._comments: Dict[str, ReviewComment] = {}
        self._changes: Dict[str, TrackChange] = {}
        self.load()

    def load(self) -> None:
        """Load comments and tracked changes from disk if present."""
        self._comments = {}
        self._changes = {}
        if not os.path.isfile(self.store_path):
            return
        try:
            with open(self.store_path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return

        if not isinstance(payload, dict):
            return

        # Skip malformed records individually so partial file drift never discards valid entries
        for raw_c in payload.get("comments", []):
            try:
                comment = ReviewComment.from_dict(raw_c)
                self._comments[comment.id] = comment
            except (ValueError, TypeError):
                continue

        for raw_ch in payload.get("track_changes", []):
            try:
                change = TrackChange.from_dict(raw_ch)
                self._changes[change.id] = change
            except (ValueError, TypeError):
                continue

    def save(self) -> None:
        """Atomically persist all comments and tracked changes to review_comments.json."""
        os.makedirs(self.project_root, exist_ok=True)
        payload = {
            "schema_version": self.SCHEMA_VERSION,
            "updated_at": _utc_now_iso(),
            "comments": [c.to_dict() for c in self._comments.values()],
            "track_changes": [ch.to_dict() for ch in self._changes.values()],
        }
        atomic_write(self.store_path, json.dumps(payload, indent=2, ensure_ascii=False))

    # ------------------------------------------------------------------
    # Margin Comments API
    # ------------------------------------------------------------------

    def add_comment(
        self,
        doc_id: str,
        author: str = "Author",
        text: str = "",
        quote: str = "",
        line_no: int = 1,
        *,
        comment_id: Optional[str] = None,
        created_at: Optional[str] = None,
    ) -> ReviewComment:
        """Create, store, and atomically persist a new margin comment."""
        cid = str(comment_id or f"cmt_{uuid.uuid4().hex[:10]}")
        comment = ReviewComment(
            id=cid,
            doc_id=doc_id,
            author=author,
            text=text,
            quote=quote,
            line_no=line_no,
            created_at=created_at or _utc_now_iso(),
            resolved=False,
            replies=[],
        )
        self._comments[comment.id] = comment
        self.save()
        return comment

    def get_comment(self, comment_id: str) -> Optional[ReviewComment]:
        return self._comments.get(comment_id)

    def resolve_comment(self, comment_id: str, resolved: bool = True) -> Optional[ReviewComment]:
        """Mark a comment resolved (or reopen with resolved=False) and persist."""
        comment = self._comments.get(comment_id)
        if comment is None:
            return None
        comment.resolved = bool(resolved)
        self.save()
        return comment

    def add_reply(
        self,
        comment_id: str,
        author: str,
        text: str,
        *,
        created_at: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Append a reply to an existing margin comment thread and persist."""
        comment = self._comments.get(comment_id)
        if comment is None:
            return None
        reply = {
            "id": f"rep_{uuid.uuid4().hex[:8]}",
            "author": str(author or "Author"),
            "text": str(text or ""),
            "created_at": str(created_at or _utc_now_iso()),
        }
        comment.replies.append(reply)
        self.save()
        return dict(reply)

    def delete_comment(self, comment_id: str) -> bool:
        if comment_id not in self._comments:
            return False
        del self._comments[comment_id]
        self.save()
        return True

    def list_comments(
        self,
        doc_id: Optional[str] = None,
        *,
        include_resolved: bool = True,
    ) -> List[ReviewComment]:
        """Return comments optionally filtered by document ID and resolved state."""
        items = list(self._comments.values())
        if doc_id is not None:
            items = [c for c in items if c.doc_id == doc_id]
        if not include_resolved:
            items = [c for c in items if not c.resolved]
        items.sort(key=lambda c: (c.doc_id, c.line_no, c.created_at, c.id))
        return items

    # ------------------------------------------------------------------
    # Track Changes API
    # ------------------------------------------------------------------

    def record_change(
        self,
        doc_id: str,
        change_type: str,
        text: str,
        author: str = "Author",
        line_no: int = 1,
        *,
        change_id: Optional[str] = None,
        created_at: Optional[str] = None,
    ) -> TrackChange:
        """Record a pending tracked insertion ('ins') or deletion ('del') and persist."""
        chid = str(change_id or f"chg_{uuid.uuid4().hex[:10]}")
        change = TrackChange(
            id=chid,
            doc_id=doc_id,
            change_type=change_type,
            text=text,
            author=author,
            line_no=line_no,
            created_at=created_at or _utc_now_iso(),
            status="pending",
        )
        self._changes[change.id] = change
        self.save()
        return change

    def get_change(self, change_id: str) -> Optional[TrackChange]:
        return self._changes.get(change_id)

    def accept_change(self, change_id: str) -> Optional[TrackChange]:
        """Mark a tracked change as accepted and persist."""
        change = self._changes.get(change_id)
        if change is None:
            return None
        change.status = "accepted"
        self.save()
        return change

    def reject_change(self, change_id: str) -> Optional[TrackChange]:
        """Mark a tracked change as rejected and persist."""
        change = self._changes.get(change_id)
        if change is None:
            return None
        change.status = "rejected"
        self.save()
        return change

    def list_changes(
        self,
        doc_id: Optional[str] = None,
        *,
        status: Optional[str] = None,
    ) -> List[TrackChange]:
        """Return tracked changes optionally filtered by document ID and status."""
        items = list(self._changes.values())
        if doc_id is not None:
            items = [ch for ch in items if ch.doc_id == doc_id]
        if status is not None:
            items = [ch for ch in items if ch.status == status]
        items.sort(key=lambda ch: (ch.doc_id, ch.line_no, ch.created_at, ch.id))
        return items

    # ------------------------------------------------------------------
    # LaTeX & OOXML Exports
    # ------------------------------------------------------------------

    def export_latex_annotations(
        self,
        doc_id: Optional[str] = None,
        *,
        include_resolved: bool = False,
        include_accepted: bool = True,
    ) -> str:
        """
        Export margin comments and tracked changes as LaTeX `todonotes` / `changes` macros:
        - Comments -> `\\todo{...}`
        - Insertions -> `\\added{...}`
        - Deletions -> `\\deleted{...}`
        Rejected tracked changes are excluded; resolved comments are excluded by default.
        """
        comments = self.list_comments(doc_id=doc_id, include_resolved=include_resolved)
        changes = self.list_changes(doc_id=doc_id)

        lines: List[str] = [
            f"% Multi-Writer Review Annotations (doc_id={doc_id or 'ALL'})",
            "% Requires: \\usepackage{todonotes} and \\usepackage{changes}",
        ]

        for c in comments:
            header_parts = [f"{_escape_latex(c.author)} (L{c.line_no})"]
            if c.resolved:
                header_parts.append("[RESOLVED]")
            body_parts = [f"{' '.join(header_parts)}: {_escape_latex(c.text)}"]
            if c.quote:
                body_parts.append(f"[Quote: {_escape_latex(c.quote)}]")
            for rep in c.replies:
                r_auth = _escape_latex(rep.get("author", "Author"))
                r_txt = _escape_latex(rep.get("text", ""))
                body_parts.append(f"Reply ({r_auth}): {r_txt}")
            lines.append(f"% comment id={c.id} line={c.line_no}")
            lines.append(f"\\todo{{{' | '.join(body_parts)}}}")

        for ch in changes:
            if ch.status == "rejected":
                continue
            if ch.status == "accepted" and not include_accepted:
                continue
            escaped = _escape_latex(ch.text)
            lines.append(
                f"% change id={ch.id} line={ch.line_no} author={ch.author} status={ch.status}"
            )
            if ch.change_type == "ins":
                lines.append(f"\\added{{{escaped}}}")
            else:
                lines.append(f"\\deleted{{{escaped}}}")

        return "\n".join(lines) + "\n"

    def export_ooxml_comments_xml(
        self,
        doc_id: Optional[str] = None,
        *,
        include_resolved: bool = True,
    ) -> str:
        """
        Export margin comments as a valid ISO/IEC 29500 `word/comments.xml` document.
        Uses sequential non-negative integer `w:id` attributes per OOXML `ST_DecimalNumber`.
        """
        comments = self.list_comments(doc_id=doc_id, include_resolved=include_resolved)

        ET.register_namespace("w", _W_NS)
        root = ET.Element(f"{{{_W_NS}}}comments")

        def _append_paragraph(parent: ET.Element, paragraph_text: str) -> None:
            p = ET.SubElement(parent, f"{{{_W_NS}}}p")
            r = ET.SubElement(p, f"{{{_W_NS}}}r")
            t = ET.SubElement(r, f"{{{_W_NS}}}t")
            # Preserve leading/trailing whitespace inside Word comment runs
            t.set(f"{{{_XML_NS}}}space", "preserve")
            t.text = _strip_xml_ctrl(paragraph_text)

        # OOXML ST_DecimalNumber requires integer w:id attributes (UUID strings fail schema validation)
        for idx, c in enumerate(comments):
            c_el = ET.SubElement(
                root,
                f"{{{_W_NS}}}comment",
                {
                    f"{{{_W_NS}}}id": str(idx),
                    f"{{{_W_NS}}}author": _strip_xml_ctrl(c.author),
                    f"{{{_W_NS}}}date": _strip_xml_ctrl(c.created_at),
                    f"{{{_W_NS}}}initials": _strip_xml_ctrl(_author_initials(c.author)),
                },
            )
            prefix = "[RESOLVED] " if c.resolved else ""
            if c.quote:
                _append_paragraph(c_el, f"Quote (L{c.line_no}): \"{c.quote}\"")
            _append_paragraph(c_el, f"{prefix}{c.text}")
            for rep in c.replies:
                r_author = rep.get("author", "Author")
                r_date = rep.get("created_at", "")
                r_text = rep.get("text", "")
                _append_paragraph(c_el, f"Reply — {r_author} ({r_date}): {r_text}")

        xml_body = ET.tostring(root, encoding="unicode")
        return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n{xml_body}\n'
