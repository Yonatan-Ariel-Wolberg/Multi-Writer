"""
Multi-Writer — MirrorLink & DeltaTrace: Zero-Cloud Multi-Author Collaboration
==============================================================================
Module:       multi_writer.core.collab_merge
Layer:        Core — MirrorLink / DeltaTrace / KeystoneLock
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (dataclasses, datetime, difflib, hashlib, hmac, io,
              json, os, re, secrets, time, typing, zipfile);
              multi_writer.core.{logging_utils,recovery,vault_privacy}

Purpose:
    Provides three 100% offline, zero-cloud co-authoring primitives for VellumMark,
    MirrorLink, and DeltaTrace:
      1. `three_way_merge_markdown(...)`: paragraph-level diff3 merge that
         automatically combines non-overlapping and convergent edits cleanly
         while emitting explicit CriticMarkup conflict blocks
         (`{>>CONFLICT ...<<}`) only when both sides alter the same region
         differently.
      2. Signed & optionally encrypted offline review bundles (`.mwreview`):
         `export_review_bundle(...)`, `verify_review_bundle(...)`, and
         `import_and_merge_review_bundle(...)` package `manifest.json`
         (HashReceipt SHA-256 digests + canonical bundle seal), `manuscript.md`,
         and `review_notes.json` inside a ZIP archive optionally wrapped by
         KeystoneLock (`ProjectVault` `.mwvault` / `MWVAULT1`).
      3. `LanPairingSession`: PIN-paired local LAN co-authoring session with
         CSPRNG 6-digit pairing PIN, PBKDF2-HMAC-SHA256 ephemeral key
         derivation, domain-separated HMAC subkeys, replay/skew guards, and
         authenticated 3-way Markdown merging.

Security & Rootless Invariants:
    - Strictly offline and rootless: zero cloud relays, zero external network
      calls, zero telemetry, and atomic user-space file writes (`0o600`).
    - Any 1-bit tamper or unsigned member injection in `.mwreview` bundles
      fails closed with `ReviewBundleTamperError` / `ReviewBundleError` prior
      to merge; Zip-Slip, symlink entries, and Zip-Bombs are rejected.
    - All digest and MAC checks use constant-time `hmac.compare_digest`.
    - All recoverable exceptions log explicitly via `log_suppressed`.

Key Exports:
    - `ReviewBundleError`, `ReviewBundleTamperError`
    - `MergeConflict`, `MergeResult`, `ReviewBundleMergeResult`
    - `three_way_merge_markdown`, `export_review_bundle`,
      `verify_review_bundle`, `import_and_merge_review_bundle`
    - `LanPairingSession`
"""

from __future__ import annotations

import bisect
import datetime
import difflib
import hashlib
import hmac
import io
import json
import os
import posixpath
import re
import secrets
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write_bytes
from .vault_privacy import ProjectVault, VaultError

_logger = get_logger("core.collab_merge")

REVIEW_BUNDLE_FORMAT = "mwreview"
REVIEW_BUNDLE_SCHEMA_VERSION = 1
MAX_REVIEW_BUNDLE_BYTES: int = 50 * 1024 * 1024   # 50 MiB defensive cap
MAX_REVIEW_MEMBER_BYTES: int = 32 * 1024 * 1024   # 32 MiB per member
DEFAULT_PIN_KDF_ITERATIONS: int = 100_000
MIN_PIN_KDF_ITERATIONS: int = 10_000
MAX_PIN_KDF_ITERATIONS: int = 2_000_000
DEFAULT_MAX_SKEW_SECONDS: float = 300.0
MAX_SEEN_NONCES: int = 4_096

_DIFF_DIRECT_THRESHOLD: int = 512
_DIFF_CHUNK_SIZE: int = 256
_DIFF_LOOKAHEAD_WINDOW: int = 64


class ReviewBundleError(ValueError):
    """Fail-closed error for invalid, encrypted-without-password, or corrupt `.mwreview` bundles."""

    def __init__(self, message: str, *, error_code: str = "MW-E007") -> None:
        super().__init__(message)
        self.error_code = error_code


class ReviewBundleTamperError(ReviewBundleError):
    """Raised when a `.mwreview` HashReceipt SHA-256 integrity verification fails."""


# ---------------------------------------------------------------------------
# 1. Paragraph-Level 3-Way Merge (DeltaTrace)
# ---------------------------------------------------------------------------


@dataclass
class MergeConflict:
    """Structured record of a single true 3-way paragraph merge conflict."""

    index: int
    base_text: str
    local_text: str
    remote_text: str
    local_label: str
    remote_label: str
    base_span: Tuple[int, int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "base_text": self.base_text,
            "local_text": self.local_text,
            "remote_text": self.remote_text,
            "local_label": self.local_label,
            "remote_label": self.remote_label,
            "base_span": list(self.base_span),
        }


@dataclass
class MergeResult:
    """Result of `three_way_merge_markdown()`."""

    merged_text: str
    has_conflicts: bool
    conflict_count: int
    conflicts: List[MergeConflict] = field(default_factory=list)
    auto_merged_local: int = 0
    auto_merged_remote: int = 0
    convergent_edits: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "merged_text": self.merged_text,
            "has_conflicts": self.has_conflicts,
            "conflict_count": self.conflict_count,
            "conflicts": [c.to_dict() for c in self.conflicts],
            "auto_merged_local": self.auto_merged_local,
            "auto_merged_remote": self.auto_merged_remote,
            "convergent_edits": self.convergent_edits,
        }


def _normalize_md(text: str) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n")


def _split_paragraphs(text: str) -> List[str]:
    """Split Markdown into paragraph blocks separated by one or more blank lines."""
    norm = _normalize_md(text).strip()
    if not norm:
        return []
    return [p.strip() for p in re.split(r"\n[ \t]*\n+", norm) if p.strip()]


def _emit_replace_or_split(
    b_lo: int,
    b_hi: int,
    side_slice: List[str],
    hunks: List[Tuple[int, int, List[str]]],
) -> None:
    """Emit a hunk, decomposing equal-cardinality multi-paragraph replacements 1-to-1."""
    b_len = b_hi - b_lo
    s_len = len(side_slice)
    if b_len == 0 and s_len == 0:
        return
    if b_len == s_len and b_len > 1:
        for offset in range(b_len):
            hunks.append((b_lo + offset, b_lo + offset + 1, [side_slice[offset]]))
    else:
        hunks.append((b_lo, b_hi, side_slice))


def _diff_small_slice(
    base_paras: List[str],
    b_lo: int,
    b_hi: int,
    side_paras: List[str],
    s_lo: int,
    s_hi: int,
    hunks: List[Tuple[int, int, List[str]]],
) -> None:
    """Run exact `SequenceMatcher(..., autojunk=False)` on a bounded slice `[b_lo:b_hi]` vs `[s_lo:s_hi]`."""
    matcher = difflib.SequenceMatcher(
        None, base_paras[b_lo:b_hi], side_paras[s_lo:s_hi], autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        _emit_replace_or_split(b_lo + i1, b_lo + i2, side_paras[s_lo + j1 : s_lo + j2], hunks)


def _patience_unique_anchors(
    base_paras: List[str],
    b_lo: int,
    b_hi: int,
    side_paras: List[str],
    s_lo: int,
    s_hi: int,
) -> List[Tuple[int, int]]:
    """Find Longest Increasing Subsequence of paragraphs unique to both slices in O(N log N)."""
    b_pos: Dict[str, int] = {}
    for bi in range(b_lo, b_hi):
        p = base_paras[bi]
        b_pos[p] = -1 if p in b_pos else bi

    s_pos: Dict[str, int] = {}
    for si in range(s_lo, s_hi):
        p = side_paras[si]
        if p in b_pos and b_pos[p] >= 0:
            s_pos[p] = -1 if p in s_pos else si

    pairs: List[Tuple[int, int]] = []
    for bi in range(b_lo, b_hi):
        p = base_paras[bi]
        if b_pos.get(p, -1) == bi:
            si = s_pos.get(p, -1)
            if si >= 0:
                pairs.append((bi, si))

    if not pairs:
        return []

    # Standard O(K log K) patience LIS over `si`
    tails_si: List[int] = []
    tails_idx: List[int] = []
    prev_idx: List[int] = [-1] * len(pairs)
    for idx, (_bi, si) in enumerate(pairs):
        pos = bisect.bisect_left(tails_si, si)
        if pos == len(tails_si):
            tails_si.append(si)
            tails_idx.append(idx)
        else:
            tails_si[pos] = si
            tails_idx[pos] = idx
        if pos > 0:
            prev_idx[idx] = tails_idx[pos - 1]

    anchors: List[Tuple[int, int]] = []
    cur = tails_idx[-1]
    while cur >= 0:
        anchors.append(pairs[cur])
        cur = prev_idx[cur]
    anchors.reverse()
    return anchors


def _diff_large_gap_bounded(
    base_paras: List[str],
    b_lo: int,
    b_hi: int,
    side_paras: List[str],
    s_lo: int,
    s_hi: int,
    hunks: List[Tuple[int, int, List[str]]],
) -> None:
    """Resolve a large (> _DIFF_DIRECT_THRESHOLD) gap without unique anchors in O(N) time."""
    # Trim common prefix/suffix on this gap first
    while b_lo < b_hi and s_lo < s_hi and base_paras[b_lo] == side_paras[s_lo]:
        b_lo += 1
        s_lo += 1
    while b_lo < b_hi and s_lo < s_hi and base_paras[b_hi - 1] == side_paras[s_hi - 1]:
        b_hi -= 1
        s_hi -= 1

    b_len = b_hi - b_lo
    s_len = s_hi - s_lo
    if b_len == 0 and s_len == 0:
        return
    if b_len == 0 or s_len == 0 or (b_len == 1 and s_len == 1):
        _emit_replace_or_split(b_lo, b_hi, side_paras[s_lo:s_hi], hunks)
        return
    if max(b_len, s_len) <= _DIFF_DIRECT_THRESHOLD:
        _diff_small_slice(base_paras, b_lo, b_hi, side_paras, s_lo, s_hi, hunks)
        return

    # Fast disjoint check: zero common paragraphs -> emit immediately in O(N)
    if set(base_paras[b_lo:b_hi]).isdisjoint(side_paras[s_lo:s_hi]):
        _emit_replace_or_split(b_lo, b_hi, side_paras[s_lo:s_hi], hunks)
        return

    # Linear sliding-window resync (handles repeated/duplicate alternating paragraphs in O(N))
    bi = b_lo
    si = s_lo
    while bi < b_hi or si < s_hi:
        if bi < b_hi and si < s_hi and base_paras[bi] == side_paras[si]:
            bi += 1
            si += 1
            continue
        # Search for nearest local resynchronization point within _DIFF_LOOKAHEAD_WINDOW
        found_b = -1
        found_s = -1
        max_d = min(_DIFF_LOOKAHEAD_WINDOW, max(b_hi - bi, s_hi - si))
        for d in range(1, max_d + 1):
            if bi + d < b_hi and si + d < s_hi and base_paras[bi + d] == side_paras[si + d]:
                found_b, found_s = bi + d, si + d
                break
            if bi + d < b_hi and si < s_hi and base_paras[bi + d] == side_paras[si]:
                found_b, found_s = bi + d, si
                break
            if bi < b_hi and si + d < s_hi and base_paras[bi] == side_paras[si + d]:
                found_b, found_s = bi, si + d
                break
        if found_b >= 0:
            _emit_replace_or_split(bi, found_b, side_paras[si:found_s], hunks)
            bi = found_b
            si = found_s
        else:
            # Advance by a bounded chunk and run exact SequenceMatcher on that bounded window
            nb = min(b_hi, bi + _DIFF_CHUNK_SIZE)
            ns = min(s_hi, si + _DIFF_CHUNK_SIZE)
            _diff_small_slice(base_paras, bi, nb, side_paras, si, ns, hunks)
            bi = nb
            si = ns


def _extract_edit_hunks(
    base_paras: List[str], side_paras: List[str]
) -> List[Tuple[int, int, List[str]]]:
    """Extract sorted non-equal diff hunks `(base_i1, base_i2, replacement_paras)`.

    Uses O(N) prefix/suffix stripping and O(N log N) Patience unique-anchor splitting
    for large manuscripts (>512 paragraphs) so 5,000+ alternating paragraph edits
    merge accurately without quadratic SequenceMatcher degradation.
    """
    n_b = len(base_paras)
    n_s = len(side_paras)

    # 1. Strip exact common prefix and suffix in O(N)
    prefix = 0
    min_len = min(n_b, n_s)
    while prefix < min_len and base_paras[prefix] == side_paras[prefix]:
        prefix += 1
    if prefix == n_b and prefix == n_s:
        return []

    suffix = 0
    max_suffix = min_len - prefix
    while suffix < max_suffix and base_paras[n_b - 1 - suffix] == side_paras[n_s - 1 - suffix]:
        suffix += 1

    b_lo = prefix
    b_hi = n_b - suffix
    s_lo = prefix
    s_hi = n_s - suffix

    hunks: List[Tuple[int, int, List[str]]] = []
    if b_lo == b_hi or s_lo == s_hi or (b_hi - b_lo == 1 and s_hi - s_lo == 1):
        _emit_replace_or_split(b_lo, b_hi, side_paras[s_lo:s_hi], hunks)
        return hunks

    # 2. Small/medium slice: exact SequenceMatcher(..., autojunk=False)
    if max(b_hi - b_lo, s_hi - s_lo) <= _DIFF_DIRECT_THRESHOLD:
        _diff_small_slice(base_paras, b_lo, b_hi, side_paras, s_lo, s_hi, hunks)
        return hunks

    # 3. Large slice: Patience unique-anchor LIS splitting in O(N log N)
    anchors = _patience_unique_anchors(base_paras, b_lo, b_hi, side_paras, s_lo, s_hi)
    if not anchors:
        _diff_large_gap_bounded(base_paras, b_lo, b_hi, side_paras, s_lo, s_hi, hunks)
        return hunks

    cur_b = b_lo
    cur_s = s_lo
    for anc_b, anc_s in anchors:
        if cur_b < anc_b or cur_s < anc_s:
            _diff_large_gap_bounded(base_paras, cur_b, anc_b, side_paras, cur_s, anc_s, hunks)
        cur_b = anc_b + 1
        cur_s = anc_s + 1

    if cur_b < b_hi or cur_s < s_hi:
        _diff_large_gap_bounded(base_paras, cur_b, b_hi, side_paras, cur_s, s_hi, hunks)

    return hunks


def _spans_overlap(a1: int, a2: int, b1: int, b2: int) -> bool:
    """Standard diff3 overlap predicate over half-open base spans (including point insertions)."""
    # Two pure insertions conflict only when anchored at the exact same gap.
    if a1 == a2 and b1 == b2:
        return a1 == b1
    # A pure insertion conflicts with a modification/deletion only if strictly inside it
    # (boundary insertions before/after a modified paragraph remain independent).
    if a1 == a2:
        return b1 < a1 < b2
    if b1 == b2:
        return a1 < b1 < a2
    # Standard half-open interval intersection [a1, a2) ∩ [b1, b2) != ∅.
    return a1 < b2 and b1 < a2


def _apply_hunks_in_span(
    base_paras: List[str],
    span_start: int,
    span_end: int,
    hunks: List[Tuple[int, int, List[str]]],
) -> List[str]:
    out: List[str] = []
    pos = span_start
    for h1, h2, rep in hunks:
        if h1 > pos:
            out.extend(base_paras[pos:h1])
        out.extend(rep)
        pos = h2
    if pos < span_end:
        out.extend(base_paras[pos:span_end])
    return out


def _sanitize_label(label: str, fallback: str) -> str:
    cleaned = re.sub(r"[\r\n\x00-\x1f]+", " ", str(label or "")).strip()
    cleaned = cleaned.replace("<<}", "").replace("{>>", "")
    return cleaned or fallback


def _format_conflict_block(
    conflict_idx: int,
    local_paras: List[str],
    remote_paras: List[str],
    local_label: str,
    remote_label: str,
) -> str:
    loc_body = "\n\n".join(local_paras) if local_paras else "(deleted)"
    rem_body = "\n\n".join(remote_paras) if remote_paras else "(deleted)"
    return (
        f"{{>>CONFLICT #{conflict_idx}: {local_label} vs {remote_label}<<}}\n"
        f"<<<<<<< {local_label}\n"
        f"{loc_body}\n"
        f"=======\n"
        f"{rem_body}\n"
        f">>>>>>> {remote_label}\n"
        f"{{>>END CONFLICT #{conflict_idx}<<}}"
    )


def three_way_merge_markdown(
    base: str,
    local: str,
    remote: str,
    local_label: str = "Local",
    remote_label: str = "Co-Author",
) -> MergeResult:
    """
    Paragraph-level 3-way Markdown merge (diff3).

    - Automatically combines non-overlapping edits from `local` and `remote` cleanly.
    - Deduplicates identical (convergent) edits made by both sides without conflict.
    - Emits explicit CriticMarkup conflict blocks (`{>>CONFLICT ...<<}`) ONLY when
      both sides modified the same paragraph/region differently.
    """
    loc_lbl = _sanitize_label(local_label, "Local")
    rem_lbl = _sanitize_label(remote_label, "Co-Author")

    base_p = _split_paragraphs(base)
    local_p = _split_paragraphs(local)
    remote_p = _split_paragraphs(remote)

    local_hunks = _extract_edit_hunks(base_p, local_p)
    remote_hunks = _extract_edit_hunks(base_p, remote_p)

    merged_paras: List[str] = []
    conflicts: List[MergeConflict] = []
    auto_local = 0
    auto_remote = 0
    convergent = 0

    il = 0
    ir = 0
    b_pos = 0
    nl = len(local_hunks)
    nr = len(remote_hunks)

    while il < nl or ir < nr:
        # Pick whichever next hunk starts earliest in base
        if il < nl and (
            ir >= nr
            or (local_hunks[il][0], local_hunks[il][1]) <= (remote_hunks[ir][0], remote_hunks[ir][1])
        ):
            s1, s2, _ = local_hunks[il]
            group_l = [local_hunks[il]]
            group_r: List[Tuple[int, int, List[str]]] = []
            il += 1
        else:
            s1, s2, _ = remote_hunks[ir]
            group_l = []
            group_r = [remote_hunks[ir]]
            ir += 1

        # Emit clean unchanged base paragraphs before this changed region
        if s1 > b_pos:
            merged_paras.extend(base_p[b_pos:s1])
            b_pos = s1

        # Greedily cluster all overlapping hunks from either side into a unified diff3 region
        span_start, span_end = s1, s2
        expanded = True
        while expanded:
            expanded = False
            while il < nl and _spans_overlap(span_start, span_end, local_hunks[il][0], local_hunks[il][1]):
                h = local_hunks[il]
                group_l.append(h)
                span_start = min(span_start, h[0])
                span_end = max(span_end, h[1])
                il += 1
                expanded = True
            while ir < nr and _spans_overlap(span_start, span_end, remote_hunks[ir][0], remote_hunks[ir][1]):
                h = remote_hunks[ir]
                group_r.append(h)
                span_start = min(span_start, h[0])
                span_end = max(span_end, h[1])
                ir += 1
                expanded = True

        # Diff3 resolution matrix over the unified base span [span_start, span_end):
        #   - loc == rem: convergent edit (or both unchanged) -> emit once cleanly
        #   - loc == base: only remote changed -> auto-merge remote
        #   - rem == base: only local changed -> auto-merge local
        #   - otherwise: true divergent conflict -> wrap in CriticMarkup markers
        base_slice = base_p[span_start:span_end]
        loc_slice = _apply_hunks_in_span(base_p, span_start, span_end, group_l)
        rem_slice = _apply_hunks_in_span(base_p, span_start, span_end, group_r)

        if loc_slice == rem_slice:
            merged_paras.extend(loc_slice)
            if loc_slice != base_slice:
                convergent += 1
        elif loc_slice == base_slice:
            merged_paras.extend(rem_slice)
            auto_remote += 1
        elif rem_slice == base_slice:
            merged_paras.extend(loc_slice)
            auto_local += 1
        else:
            c_idx = len(conflicts) + 1
            conflicts.append(
                MergeConflict(
                    index=c_idx,
                    base_text="\n\n".join(base_slice),
                    local_text="\n\n".join(loc_slice),
                    remote_text="\n\n".join(rem_slice),
                    local_label=loc_lbl,
                    remote_label=rem_lbl,
                    base_span=(span_start, span_end),
                )
            )
            merged_paras.append(
                _format_conflict_block(c_idx, loc_slice, rem_slice, loc_lbl, rem_lbl)
            )

        b_pos = span_end

    if b_pos < len(base_p):
        merged_paras.extend(base_p[b_pos:])

    merged_text = "\n\n".join(merged_paras)
    if merged_text:
        merged_text += "\n"

    return MergeResult(
        merged_text=merged_text,
        has_conflicts=bool(conflicts),
        conflict_count=len(conflicts),
        conflicts=conflicts,
        auto_merged_local=auto_local,
        auto_merged_remote=auto_remote,
        convergent_edits=convergent,
    )


# ---------------------------------------------------------------------------
# 2. Signed & Encrypted Offline Review Bundles (.mwreview)
# ---------------------------------------------------------------------------


@dataclass
class ReviewBundleMergeResult:
    """Verified import + 3-way merge output of a `.mwreview` bundle."""

    merge: MergeResult
    merged_markdown: str
    reviewer: str
    created_at: str
    comments: List[Dict[str, Any]]
    tracked_changes: List[Dict[str, Any]]
    verified: bool
    encrypted: bool
    manifest: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "merge": self.merge.to_dict(),
            "merged_markdown": self.merged_markdown,
            "reviewer": self.reviewer,
            "created_at": self.created_at,
            "comments": list(self.comments),
            "tracked_changes": list(self.tracked_changes),
            "verified": self.verified,
            "encrypted": self.encrypted,
            "manifest": dict(self.manifest),
        }


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_records(records: Optional[Sequence[Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not records:
        return out
    for rec in records:
        if hasattr(rec, "to_dict") and callable(rec.to_dict):
            d = rec.to_dict()
            if isinstance(d, dict):
                out.append(d)
        elif isinstance(rec, dict):
            out.append(dict(rec))
        else:
            out.append({"value": str(rec)})
    return out


def _compute_bundle_seal(reviewer: str, created_at: str, digests: Dict[str, str]) -> str:
    canonical = json.dumps(
        {
            "format": REVIEW_BUNDLE_FORMAT,
            "schema_version": REVIEW_BUNDLE_SCHEMA_VERSION,
            "reviewer": reviewer,
            "created_at": created_at,
            "digests": {k: digests[k] for k in sorted(digests.keys())},
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return _sha256_hex(canonical)


def _is_encrypted_vault_blob(raw: bytes) -> bool:
    return raw.startswith((ProjectVault.MAGIC, b"MWV1", b"MWFB"))


def _read_safe_review_zip_bytes(zip_bytes: bytes) -> Dict[str, bytes]:
    if not zipfile.is_zipfile(io.BytesIO(zip_bytes)):
        raise ReviewBundleError("Invalid `.mwreview` archive: not a valid ZIP container.", error_code="MW-E009")

    members: Dict[str, bytes] = {}
    total_read = 0
    seen_lower: Set[str] = set()

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
        raise ReviewBundleError(
            f"Corrupt or unreadable `.mwreview` ZIP archive: {exc}",
            error_code="MW-E009",
        ) from exc

    with zf_ctx as zf:
        try:
            infos = zf.infolist()
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ReviewBundleError(
                f"Corrupt `.mwreview` ZIP directory: {exc}",
                error_code="MW-E009",
            ) from exc
        if len(infos) > 64:
            raise ReviewBundleError(
                f"Review bundle contains too many archive entries ({len(infos)} > 64).",
                error_code="MW-E008",
            )
        for info in infos:
            raw_name = info.filename
            # Reject POSIX symlink archive entries (S_IFLNK = 0o120000 in upper 16 bits)
            # to prevent symlink-escape attacks during inspection or extraction.
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ReviewBundleError(f"Symlink entry {raw_name!r} rejected.", error_code="MW-E008")
            # Normalize path separators and block Zip-Slip traversal, drive prefixes, and NUL bytes.
            norm = raw_name.replace("\\", "/")
            if (
                "\x00" in norm
                or norm.startswith("/")
                or (len(norm) >= 2 and norm[1] == ":")
                or any(seg == ".." for seg in norm.split("/"))
            ):
                raise ReviewBundleError(f"Unsafe archive entry path {raw_name!r} rejected.", error_code="MW-E008")
            if info.is_dir():
                continue
            # Reject normalized case-insensitive duplicate names (e.g. manifest.json vs ./manifest.json)
            low = posixpath.normpath(norm).lstrip("/").lower()
            if low in seen_lower:
                raise ReviewBundleError(f"Duplicate archive entry {raw_name!r} rejected.", error_code="MW-E008")
            seen_lower.add(low)

            # Stream in 64 KiB chunks so a Zip-Bomb aborts mid-stream before exhausting RAM.
            chunks: List[bytes] = []
            member_read = 0
            try:
                with zf.open(info, "r") as src:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        member_read += len(chunk)
                        total_read += len(chunk)
                        if member_read > MAX_REVIEW_MEMBER_BYTES or total_read > MAX_REVIEW_BUNDLE_BYTES:
                            raise ReviewBundleError(
                                "Review bundle exceeds safe uncompressed memory budget.",
                                error_code="MW-E008",
                            )
                        chunks.append(chunk)
            except ReviewBundleError:
                raise
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
                raise ReviewBundleError(
                    f"Corrupt or unreadable `.mwreview` member {raw_name!r}: {exc}",
                    error_code="MW-E009",
                ) from exc
            members[norm] = b"".join(chunks)

    return members


def export_review_bundle(
    manuscript_md: str,
    comments: Optional[Sequence[Any]],
    tracked_changes: Optional[Sequence[Any]],
    reviewer: str,
    out_path: Union[str, os.PathLike],
    password: Optional[str] = None,
    *,
    iterations: int = ProjectVault.PBKDF2_ITERATIONS,
) -> Dict[str, Any]:
    """
    Create a HashReceipt SHA-256 signed (and optionally `.mwvault`-encrypted) `.mwreview` bundle.

    ZIP members:
      - `manifest.json`     : HashReceipt SHA-256 digests, reviewer metadata, UTC timestamp, bundle seal
      - `manuscript.md`     : Reviewer's edited Markdown text
      - `review_notes.json` : Structured margin comments & tracked changes
    """
    if password is not None and (not isinstance(password, str) or not password):
        raise ReviewBundleError("Encryption password must be a non-empty string or None.", error_code="MW-E007")

    clean_reviewer = _sanitize_label(reviewer, "Reviewer")
    created_at = _utc_now_iso()
    norm_comments = _normalize_records(comments)
    norm_changes = _normalize_records(tracked_changes)

    manuscript_bytes = _normalize_md(manuscript_md).encode("utf-8")
    notes_payload = {
        "reviewer": clean_reviewer,
        "created_at": created_at,
        "comments": norm_comments,
        "tracked_changes": norm_changes,
    }
    notes_bytes = json.dumps(notes_payload, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8")

    digests = {
        "manuscript.md": _sha256_hex(manuscript_bytes),
        "review_notes.json": _sha256_hex(notes_bytes),
    }
    bundle_digest = _compute_bundle_seal(clean_reviewer, created_at, digests)

    manifest = {
        "format": REVIEW_BUNDLE_FORMAT,
        "schema_version": REVIEW_BUNDLE_SCHEMA_VERSION,
        "seal_algorithm": "ProofSeal-SHA256",
        "reviewer": clean_reviewer,
        "created_at": created_at,
        "comment_count": len(norm_comments),
        "tracked_change_count": len(norm_changes),
        "digests": digests,
        "bundle_digest": bundle_digest,
    }
    manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest_bytes)
        zf.writestr("manuscript.md", manuscript_bytes)
        zf.writestr("review_notes.json", notes_bytes)
    payload_bytes = buf.getvalue()

    encrypted = password is not None
    if encrypted:
        try:
            payload_bytes = ProjectVault.encrypt_bytes(
                payload_bytes, str(password), iterations=int(iterations)
            )
        except VaultError as exc:
            raise ReviewBundleError(f"Failed to encrypt review bundle: {exc}", error_code="MW-E007") from exc

    abs_out = os.path.abspath(os.fspath(out_path))
    parent_dir = os.path.dirname(abs_out)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    atomic_write_bytes(abs_out, payload_bytes, mode=0o600)

    return {
        "out_path": abs_out,
        "encrypted": encrypted,
        "reviewer": clean_reviewer,
        "created_at": created_at,
        "digests": dict(digests),
        "bundle_digest": bundle_digest,
        "comment_count": len(norm_comments),
        "tracked_change_count": len(norm_changes),
    }


def verify_review_bundle(
    bundle_path: Union[str, os.PathLike],
    password: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Decrypt (if needed) and strictly verify every HashReceipt SHA-256 digest in a `.mwreview` bundle.

    Raises `ReviewBundleTamperError` or `ReviewBundleError` fail-closed on any mismatch.
    """
    abs_path = os.path.abspath(os.fspath(bundle_path))
    if not os.path.isfile(abs_path):
        raise FileNotFoundError(f"Review bundle not found: {bundle_path}")

    with open(abs_path, "rb") as fh:
        raw = fh.read(MAX_REVIEW_BUNDLE_BYTES + 1)
    if len(raw) > MAX_REVIEW_BUNDLE_BYTES:
        raise ReviewBundleError(
            f"Review bundle exceeds maximum allowed size ({MAX_REVIEW_BUNDLE_BYTES} bytes).",
            error_code="MW-E008",
        )

    encrypted = _is_encrypted_vault_blob(raw)
    if encrypted:
        if password is None:
            raise ReviewBundleError(
                "Encrypted `.mwreview` bundle requires a valid password.",
                error_code="MW-E007",
            )
        try:
            zip_bytes = ProjectVault.decrypt_bytes(raw, password)
        except VaultError as exc:
            raise ReviewBundleTamperError(
                f"Review bundle decryption or authentication failed: {exc}",
                error_code="MW-E007",
            ) from exc
    else:
        zip_bytes = raw

    members = _read_safe_review_zip_bytes(zip_bytes)
    required = {"manifest.json", "manuscript.md", "review_notes.json"}
    missing = sorted(required - set(members.keys()))
    if missing:
        raise ReviewBundleTamperError(
            f"Review bundle missing required members: {', '.join(missing)}.",
            error_code="MW-E007",
        )

    try:
        manifest = json.loads(members["manifest.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReviewBundleTamperError(f"Corrupt `manifest.json`: {exc}", error_code="MW-E007") from exc

    if not isinstance(manifest, dict) or manifest.get("format") != REVIEW_BUNDLE_FORMAT:
        raise ReviewBundleTamperError("Invalid review bundle manifest header.", error_code="MW-E007")

    digests = manifest.get("digests")
    if not isinstance(digests, dict):
        raise ReviewBundleTamperError("Missing HashReceipt `digests` table in manifest.", error_code="MW-E007")

    # Reject any extra unsigned archive members AND verify every signed member via constant-time compare
    non_manifest_members = {k for k in members.keys() if k != "manifest.json"}
    if set(digests.keys()) != non_manifest_members:
        raise ReviewBundleTamperError(
            "HashReceipt member mismatch: bundle archive entries do not match signed manifest.",
            error_code="MW-E007",
        )

    for member_name, expected_hex in digests.items():
        if not isinstance(expected_hex, str) or len(expected_hex) != 64:
            raise ReviewBundleTamperError(
                f"Malformed SHA-256 digest for {member_name!r}.",
                error_code="MW-E007",
            )
        actual_hex = _sha256_hex(members[member_name])
        if not hmac.compare_digest(actual_hex, expected_hex.lower()):
            raise ReviewBundleTamperError(
                f"HashReceipt SHA-256 mismatch on {member_name!r}: bundle has been tampered with.",
                error_code="MW-E007",
            )

    reviewer = str(manifest.get("reviewer") or "Reviewer")
    created_at = str(manifest.get("created_at") or "")
    expected_seal = str(manifest.get("bundle_digest") or "").lower()
    computed_seal = _compute_bundle_seal(reviewer, created_at, {k: str(v).lower() for k, v in digests.items()})
    if not expected_seal or not hmac.compare_digest(computed_seal, expected_seal):
        raise ReviewBundleTamperError(
            "HashReceipt bundle digest verification failed: manifest metadata was altered.",
            error_code="MW-E007",
        )

    try:
        manuscript_md = members["manuscript.md"].decode("utf-8")
        notes_obj = json.loads(members["review_notes.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReviewBundleTamperError(f"Corrupt payload inside verified bundle: {exc}", error_code="MW-E007") from exc

    if not isinstance(notes_obj, dict):
        raise ReviewBundleTamperError("`review_notes.json` must be a JSON object.", error_code="MW-E007")

    return {
        "verified": True,
        "encrypted": encrypted,
        "manifest": manifest,
        "manuscript_md": manuscript_md,
        "reviewer": reviewer,
        "created_at": created_at,
        "comments": list(notes_obj.get("comments") or []),
        "tracked_changes": list(notes_obj.get("tracked_changes") or []),
    }


def import_and_merge_review_bundle(
    bundle_path: Union[str, os.PathLike],
    base_md: str,
    current_md: str,
    password: Optional[str] = None,
    *,
    local_label: str = "Local",
    remote_label: Optional[str] = None,
) -> ReviewBundleMergeResult:
    """
    Verify every HashReceipt SHA-256 hash inside `bundle_path` (decrypting if needed)
    and execute a paragraph-level 3-way merge against `base_md` and `current_md`.
    """
    verified = verify_review_bundle(bundle_path, password=password)
    reviewer = verified["reviewer"]
    merge_res = three_way_merge_markdown(
        base_md,
        current_md,
        verified["manuscript_md"],
        local_label=local_label,
        remote_label=remote_label or reviewer,
    )
    return ReviewBundleMergeResult(
        merge=merge_res,
        merged_markdown=merge_res.merged_text,
        reviewer=reviewer,
        created_at=verified["created_at"],
        comments=verified["comments"],
        tracked_changes=verified["tracked_changes"],
        verified=True,
        encrypted=verified["encrypted"],
        manifest=verified["manifest"],
    )


# ---------------------------------------------------------------------------
# 3. PIN-Paired Local LAN Co-Authoring Helper (`LanPairingSession`)
# ---------------------------------------------------------------------------


class LanPairingSession:
    """
    Zero-cloud PIN-paired local LAN co-authoring session helper.

    - Generates a CSPRNG 6-digit numeric PIN (`secrets.randbelow(1_000_000)`).
    - Derives an ephemeral 256-bit HMAC session key via PBKDF2-HMAC-SHA256.
    - Verifies peer handshakes in constant time (`hmac.compare_digest`) with
      replay-nonce and timestamp-skew guards.
    - Signs and authenticates incoming Markdown sync payloads and runs
      `three_way_merge_markdown()` cleanly.
    """

    def __init__(
        self,
        *,
        peer_id: str = "Author",
        pin: Optional[str] = None,
        salt: Optional[bytes] = None,
        session_id: Optional[str] = None,
        iterations: int = DEFAULT_PIN_KDF_ITERATIONS,
    ) -> None:
        if isinstance(iterations, bool) or not isinstance(iterations, int):
            raise ValueError("PBKDF2 iterations must be an integer.")
        if iterations < MIN_PIN_KDF_ITERATIONS or iterations > MAX_PIN_KDF_ITERATIONS:
            raise ValueError(
                f"PBKDF2 iterations must be between {MIN_PIN_KDF_ITERATIONS} and {MAX_PIN_KDF_ITERATIONS}."
            )
        self.peer_id: str = _sanitize_label(peer_id, "Author")
        if pin is None:
            self.pin: str = f"{secrets.randbelow(1_000_000):06d}"
        else:
            pin_str = str(pin).strip()
            if not re.fullmatch(r"\d{6}", pin_str):
                raise ValueError("Pairing PIN must be exactly 6 numeric digits.")
            self.pin = pin_str

        self.salt: bytes = bytes(salt) if salt is not None else secrets.token_bytes(16)
        if len(self.salt) < 16:
            raise ValueError("Session salt must be at least 16 bytes.")
        self.session_id: str = str(session_id or secrets.token_hex(8))
        self.iterations: int = int(iterations)

        self._session_key: bytes = self._derive_key(self.pin, self.salt, self.iterations)
        self._paired_peers: Dict[str, bytes] = {}
        self._seen_nonces: Dict[str, float] = {}

    @property
    def salt_hex(self) -> str:
        return self.salt.hex()

    @property
    def session_key_fingerprint(self) -> str:
        """Public non-secret fingerprint of the derived ephemeral HMAC session key."""
        return hashlib.sha256(b"MW-LAN-FP:" + self._session_key).hexdigest()[:16]

    @property
    def paired_peers(self) -> List[str]:
        return sorted(self._paired_peers.keys())

    @staticmethod
    def _derive_key(pin: str, salt: bytes, iterations: int) -> bytes:
        # Domain-prefix the PBKDF2 salt so LAN pairing keys cannot collide with
        # KeystoneLock vault keys even if an author reuses a secret across subsystems.
        return hashlib.pbkdf2_hmac(
            "sha256",
            pin.encode("utf-8"),
            b"MultiWriter-LAN-Pair-v1:" + salt,
            int(iterations),
            dklen=32,
        )

    @staticmethod
    def _subkey(master_key: bytes, domain: bytes) -> bytes:
        # HMAC-based subkey domain separation ensures handshake-auth proofs
        # are cryptographically disjoint from sync-payload MAC keys.
        return hmac.new(master_key, domain, hashlib.sha256).digest()

    def _record_and_check_nonce(self, nonce_hex: str, now_ts: float) -> bool:
        if not isinstance(nonce_hex, str) or len(nonce_hex) < 16:
            return False
        # Prune expired entries if cache grows
        if len(self._seen_nonces) >= MAX_SEEN_NONCES:
            cutoff = now_ts - DEFAULT_MAX_SKEW_SECONDS * 2.0
            self._seen_nonces = {k: v for k, v in self._seen_nonces.items() if v >= cutoff}
            if len(self._seen_nonces) >= MAX_SEEN_NONCES:
                # Drop oldest half deterministically
                keep = sorted(self._seen_nonces.items(), key=lambda kv: kv[1])[MAX_SEEN_NONCES // 2 :]
                self._seen_nonces = dict(keep)
        if nonce_hex in self._seen_nonces:
            return False
        self._seen_nonces[nonce_hex] = now_ts
        return True

    @staticmethod
    def _handshake_signing_bytes(
        session_id: str, peer_id: str, salt_hex: str, nonce_hex: str, timestamp: float
    ) -> bytes:
        return json.dumps(
            {
                "type": "lan_handshake_v1",
                "session_id": session_id,
                "peer_id": peer_id,
                "salt_hex": salt_hex,
                "nonce_hex": nonce_hex,
                "timestamp": round(float(timestamp), 3),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")

    def create_handshake(self, *, now: Optional[float] = None) -> Dict[str, Any]:
        """Generate an HMAC-authenticated peer handshake packet bound to the 6-digit PIN."""
        ts = round(float(now if now is not None else time.time()), 3)
        nonce_hex = secrets.token_hex(16)
        auth_key = self._subkey(self._session_key, b"handshake-auth-v1")
        msg = self._handshake_signing_bytes(self.session_id, self.peer_id, self.salt_hex, nonce_hex, ts)
        proof_hex = hmac.new(auth_key, msg, hashlib.sha256).hexdigest()
        return {
            "type": "lan_handshake_v1",
            "session_id": self.session_id,
            "peer_id": self.peer_id,
            "salt_hex": self.salt_hex,
            "iterations": self.iterations,
            "nonce_hex": nonce_hex,
            "timestamp": ts,
            "proof_hex": proof_hex,
        }

    def verify_peer_handshake(
        self,
        handshake: Dict[str, Any],
        *,
        max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
        now: Optional[float] = None,
    ) -> bool:
        """
        Verify a peer handshake in constant time using the shared 6-digit PIN.

        Returns `True` and registers the peer's derived session key when valid;
        returns `False` on wrong PIN, tampered proof, replay nonce, or stale timestamp.
        """
        if not isinstance(handshake, dict) or handshake.get("type") != "lan_handshake_v1":
            return False

        peer_id = str(handshake.get("peer_id") or "").strip()
        session_id = str(handshake.get("session_id") or "").strip()
        salt_hex = str(handshake.get("salt_hex") or "").strip()
        nonce_hex = str(handshake.get("nonce_hex") or "").strip()
        proof_hex = str(handshake.get("proof_hex") or "").strip().lower()
        iters_raw = handshake.get("iterations", self.iterations)

        if not (peer_id and session_id and salt_hex and nonce_hex and len(proof_hex) == 64):
            return False

        if isinstance(iters_raw, bool):
            return False

        try:
            ts = float(handshake.get("timestamp", 0.0))
            iters = int(iters_raw)
            peer_salt = bytes.fromhex(salt_hex)
        except (TypeError, ValueError) as exc:
            log_suppressed(_logger, "Malformed LAN handshake fields", exc)
            return False

        if len(peer_salt) < 16 or not (MIN_PIN_KDF_ITERATIONS <= iters <= MAX_PIN_KDF_ITERATIONS):
            return False

        now_ts = float(now if now is not None else time.time())
        if abs(now_ts - ts) > float(max_skew_seconds):
            return False

        # Derive key from our 6-digit PIN + peer's salt (fast path if identical salt & iters)
        if peer_salt == self.salt and iters == self.iterations:
            derived_key = self._session_key
        else:
            derived_key = self._derive_key(self.pin, peer_salt, iters)

        auth_key = self._subkey(derived_key, b"handshake-auth-v1")
        msg = self._handshake_signing_bytes(session_id, peer_id, salt_hex, nonce_hex, ts)
        expected_proof = hmac.new(auth_key, msg, hashlib.sha256).hexdigest()

        if not hmac.compare_digest(proof_hex, expected_proof):
            return False

        if not self._record_and_check_nonce(f"hs:{nonce_hex}", now_ts):
            return False

        self._paired_peers[peer_id] = derived_key
        return True

    @staticmethod
    def _sync_signing_bytes(
        session_id: str,
        sender_id: str,
        doc_id: str,
        nonce_hex: str,
        timestamp: float,
        content_sha256: str,
    ) -> bytes:
        return json.dumps(
            {
                "type": "lan_sync_payload_v1",
                "session_id": session_id,
                "sender_id": sender_id,
                "doc_id": doc_id,
                "nonce_hex": nonce_hex,
                "timestamp": round(float(timestamp), 3),
                "content_sha256": content_sha256,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")

    def create_sync_payload(
        self,
        manuscript_md: str,
        *,
        doc_id: str = "manuscript",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Package and HMAC-sign a Markdown sync payload using the derived ephemeral session key."""
        ts = round(float(now if now is not None else time.time()), 3)
        nonce_hex = secrets.token_hex(16)
        norm_md = _normalize_md(manuscript_md)
        content_sha = _sha256_hex(norm_md.encode("utf-8"))
        sync_key = self._subkey(self._session_key, b"sync-payload-v1")
        msg = self._sync_signing_bytes(self.session_id, self.peer_id, doc_id, nonce_hex, ts, content_sha)
        mac_hex = hmac.new(sync_key, msg, hashlib.sha256).hexdigest()
        return {
            "type": "lan_sync_payload_v1",
            "session_id": self.session_id,
            "sender_id": self.peer_id,
            "doc_id": str(doc_id or "manuscript"),
            "salt_hex": self.salt_hex,
            "nonce_hex": nonce_hex,
            "timestamp": ts,
            "content_sha256": content_sha,
            "manuscript_md": norm_md,
            "hmac_hex": mac_hex,
        }

    def receive_and_merge_sync_payload(
        self,
        payload: Dict[str, Any],
        base_md: str,
        local_md: str,
        *,
        local_label: Optional[str] = None,
        require_paired: bool = True,
        max_skew_seconds: float = DEFAULT_MAX_SKEW_SECONDS,
        now: Optional[float] = None,
    ) -> MergeResult:
        """
        Authenticate an incoming LAN sync payload in constant time (rejecting replays,
        unpaired peers, or tampered Markdown) and run `three_way_merge_markdown()`.
        """
        if not isinstance(payload, dict) or payload.get("type") != "lan_sync_payload_v1":
            raise PermissionError("Invalid LAN sync payload envelope.")

        sender_id = str(payload.get("sender_id") or "").strip()
        session_id = str(payload.get("session_id") or "").strip()
        doc_id = str(payload.get("doc_id") or "").strip()
        nonce_hex = str(payload.get("nonce_hex") or "").strip()
        mac_hex = str(payload.get("hmac_hex") or "").strip().lower()
        claimed_sha = str(payload.get("content_sha256") or "").strip().lower()
        remote_md = payload.get("manuscript_md")

        if not (sender_id and session_id and doc_id and nonce_hex and len(mac_hex) == 64 and isinstance(remote_md, str)):
            raise PermissionError("Incomplete LAN sync payload fields.")

        try:
            ts = float(payload.get("timestamp", 0.0))
        except (TypeError, ValueError) as exc:
            raise PermissionError("Invalid LAN sync payload timestamp.") from exc

        now_ts = float(now if now is not None else time.time())
        if abs(now_ts - ts) > float(max_skew_seconds):
            raise PermissionError("LAN sync payload timestamp outside allowed skew window.")

        if sender_id in self._paired_peers:
            peer_key = self._paired_peers[sender_id]
        elif not require_paired:
            peer_salt_hex = str(payload.get("salt_hex") or "")
            try:
                peer_salt = bytes.fromhex(peer_salt_hex)
            except ValueError as exc:
                raise PermissionError("Invalid salt in unpaired LAN sync payload.") from exc
            peer_key = self._derive_key(self.pin, peer_salt, self.iterations)
        else:
            raise PermissionError(f"Peer {sender_id!r} has not completed PIN handshake verification.")

        actual_sha = _sha256_hex(remote_md.encode("utf-8"))
        if not hmac.compare_digest(actual_sha, claimed_sha):
            raise PermissionError("LAN sync payload SHA-256 content digest mismatch.")

        sync_key = self._subkey(peer_key, b"sync-payload-v1")
        msg = self._sync_signing_bytes(session_id, sender_id, doc_id, nonce_hex, ts, actual_sha)
        expected_mac = hmac.new(sync_key, msg, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac_hex, expected_mac):
            raise PermissionError("LAN sync payload HMAC authentication failed.")

        if not self._record_and_check_nonce(f"sync:{nonce_hex}", now_ts):
            raise PermissionError("Replayed LAN sync payload nonce rejected.")

        return three_way_merge_markdown(
            base_md,
            local_md,
            remote_md,
            local_label=local_label or self.peer_id,
            remote_label=sender_id,
        )


__all__ = [
    "REVIEW_BUNDLE_FORMAT",
    "REVIEW_BUNDLE_SCHEMA_VERSION",
    "ReviewBundleError",
    "ReviewBundleTamperError",
    "MergeConflict",
    "MergeResult",
    "ReviewBundleMergeResult",
    "three_way_merge_markdown",
    "export_review_bundle",
    "verify_review_bundle",
    "import_and_merge_review_bundle",
    "LanPairingSession",
]
