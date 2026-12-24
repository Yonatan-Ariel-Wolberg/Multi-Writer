"""
Multi-Writer — CiteVault & Typeset Studio: BibTeX/BibLaTeX Harvard Resolver
==============================================================================
Module:       multiwriter.parser.bib_resolver
Layer:        Dual-Engine Compiler — CiteVault Bibliographic Parser
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`collections`, `functools`, `itertools`,
              `os`, `re`)

Purpose:
    Parses `.bib` BibTeX and BibLaTeX databases (`@string` macros, `#`
    concatenation, `crossref`, LaTeX diacritics, brace-protected corporate
    authors) and formats parenthetical, narrative, natbib, and Harvard
    bibliography entries with deterministic `2020a`/`2020b` disambiguation.

Security & Rootless Invariants:
    - Pure-stdlib offline parser using precompiled regexes and a bounded LRU
      index cache (zero strong refs to `bib_db`) for O(1) peer disambiguation.

Key Exports:
    - `extract_balanced_arg`, `clean_latex_accents`,
      `assign_year_disambiguation`, `parse_bib_text`, `parse_bib_file`,
      `lookup_bib_entry`, `format_author_name`, `format_citation_short`,
      `format_citation_narrative`, `format_citation_alt`,
      `format_citation_author`, `format_citation_year`,
      `format_bibliography_entry`, `bibliography_sort_key`
"""

import collections
import functools
import itertools
import os
import re
import threading
from typing import Dict, List, Optional, Tuple


_DEFAULT_STRING_MACROS: Dict[str, str] = {
    "jan": "January", "feb": "February", "mar": "March", "apr": "April",
    "may": "May", "jun": "June", "jul": "July", "aug": "August",
    "sep": "September", "oct": "October", "nov": "November", "dec": "December",
}


_BALANCED_CACHE_TLS = threading.local()
_BALANCED_CACHE_MAX_ENTRIES = 16
_LAST_BALANCED_ENTRY: Optional[Tuple[str, str, str, Dict[int, int]]] = None


@functools.lru_cache(maxsize=32)
def _delim_scan_regex(open_ch: str, close_ch: str) -> re.Pattern:
    return re.compile(f"[{re.escape(open_ch)}{re.escape(close_ch)}\\\\]")


def _is_odd_backslashed(s: str, idx: int) -> bool:
    bs = 0
    k = idx - 1
    while k >= 0 and s[k] == "\\":
        bs += 1
        k -= 1
    return (bs % 2) == 1


def _get_balanced_match_map(s: str, open_ch: str, close_ch: str) -> Dict[int, int]:
    """Precompute an exact O(N) open->close index map for `(s, open_ch, close_ch)` cached per-thread."""
    global _LAST_BALANCED_ENTRY
    cache = getattr(_BALANCED_CACHE_TLS, "match_cache", None)
    if cache is None:
        cache = collections.OrderedDict()
        _BALANCED_CACHE_TLS.match_cache = cache

    key = (id(s), open_ch, close_ch)
    hit = cache.get(key)
    if hit is not None and hit[0] is s:
        _LAST_BALANCED_ENTRY = (s, open_ch, close_ch, hit[1])
        return hit[1]

    match_map: Dict[int, int] = {}
    if close_ch in s:
        pat = _delim_scan_regex(open_ch, close_ch)
        stack: List[int] = []
        skip_until = -1
        n = len(s)
        esc_targets = (open_ch, close_ch, "\\")
        for m in pat.finditer(s):
            idx = m.start()
            if idx < skip_until:
                continue
            ch = s[idx]
            if ch == "\\":
                if idx + 1 < n and s[idx + 1] in esc_targets:
                    skip_until = idx + 2
                continue
            if ch == open_ch:
                stack.append(idx)
            else:
                if stack:
                    match_map[stack.pop()] = idx

    cache[key] = (s, match_map)
    if len(cache) > _BALANCED_CACHE_MAX_ENTRIES:
        cache.popitem(last=False)
    _LAST_BALANCED_ENTRY = (s, open_ch, close_ch, match_map)
    return match_map


def extract_balanced_arg(s: str, start_idx: int, open_ch: str = "{", close_ch: str = "}") -> Tuple[Optional[str], int]:
    """Extract balanced delimited content starting at `start_idx` (must point to `open_ch`).

    Returns `(inner_text, next_index_after_close)` or `(None, start_idx)` if unbalanced.
    Escaped delimiters (`\\{`, `\\}`) do not alter nesting depth.
    Uses an O(N)-precomputed match table on large strings so repeated calls on
    unclosed `{` / `{++` / `[` never rescan past EOF (strictly O(N) total instead of O(N^2)).
    """
    n = len(s)
    if start_idx < 0 or start_idx >= n or s[start_idx] != open_ch:
        return None, start_idx

    if n >= 256 and open_ch != close_ch and (start_idx == 0 or s[start_idx - 1] != "\\" or not _is_odd_backslashed(s, start_idx)):
        last = _LAST_BALANCED_ENTRY
        if last is not None and last[0] is s and last[1] == open_ch and last[2] == close_ch:
            match_map = last[3]
        else:
            match_map = _get_balanced_match_map(s, open_ch, close_ch)
        if not match_map:
            return None, start_idx
        close_idx = match_map.get(start_idx)
        if close_idx is None:
            return None, start_idx
        return s[start_idx + 1 : close_idx], close_idx + 1

    depth = 1
    pos = start_idx + 1
    while pos < n and depth > 0:
        ch = s[pos]
        if ch == "\\" and pos + 1 < n and s[pos + 1] in (open_ch, close_ch, "\\"):
            pos += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
        pos += 1
    if depth != 0:
        return None, start_idx
    return s[start_idx + 1 : pos - 1], pos


_LATEX_ACCENT_PATTERNS = [
    (r"\\'\s*\{\\i\}", "í"), (r"\\'\s*\\i\b", "í"),
    (r"\\'\s*\{e\}", "é"), (r"\\'e", "é"), (r"\\'\s*\{E\}", "É"), (r"\\'E", "É"),
    (r"\\'\s*\{a\}", "á"), (r"\\'a", "á"), (r"\\'\s*\{A\}", "Á"), (r"\\'A", "Á"),
    (r"\\'\s*\{i\}", "í"), (r"\\'i", "í"), (r"\\'\s*\{I\}", "Í"), (r"\\'I", "Í"),
    (r"\\'\s*\{o\}", "ó"), (r"\\'o", "ó"), (r"\\'\s*\{O\}", "Ó"), (r"\\'O", "Ó"),
    (r"\\'\s*\{u\}", "ú"), (r"\\'u", "ú"), (r"\\'\s*\{U\}", "Ú"), (r"\\'U", "Ú"),
    (r"\\'\s*\{y\}", "ý"), (r"\\'y", "ý"), (r"\\'\s*\{c\}", "ć"), (r"\\'c", "ć"),
    (r"\\'\s*\{n\}", "ń"), (r"\\'n", "ń"), (r"\\'\s*\{s\}", "ś"), (r"\\'s", "ś"),
    (r"\\'\s*\{z\}", "ź"), (r"\\'z", "ź"),
    (r'\\"\s*\{a\}', "ä"), (r'\\"a', "ä"), (r'\\"\s*\{A\}', "Ä"), (r'\\"A', "Ä"),
    (r'\\"\s*\{e\}', "ë"), (r'\\"e', "ë"), (r'\\"\s*\{E\}', "Ë"), (r'\\"E', "Ë"),
    (r'\\"\s*\{i\}', "ï"), (r'\\"i', "ï"), (r'\\"\s*\{\\i\}', "ï"),
    (r'\\"\s*\{o\}', "ö"), (r'\\"o', "ö"), (r'\\"\s*\{O\}', "Ö"), (r'\\"O', "Ö"),
    (r'\\"\s*\{u\}', "ü"), (r'\\"u', "ü"), (r'\\"\s*\{U\}', "Ü"), (r'\\"U', "Ü"),
    (r'\\"\s*\{y\}', "ÿ"), (r'\\"y', "ÿ"),
    (r"\\`\s*\{a\}", "à"), (r"\\`a", "à"), (r"\\`\s*\{A\}", "À"), (r"\\`A", "À"),
    (r"\\`\s*\{e\}", "è"), (r"\\`e", "è"), (r"\\`\s*\{E\}", "È"), (r"\\`E", "È"),
    (r"\\`\s*\{i\}", "ì"), (r"\\`i", "ì"), (r"\\`\s*\{o\}", "ò"), (r"\\`o", "ò"),
    (r"\\`\s*\{u\}", "ù"), (r"\\`u", "ù"),
    (r"\\\^\s*\{a\}", "â"), (r"\\\^a", "â"), (r"\\\^\s*\{e\}", "ê"), (r"\\\^e", "ê"),
    (r"\\\^\s*\{i\}", "î"), (r"\\\^i", "î"), (r"\\\^\s*\{o\}", "ô"), (r"\\\^o", "ô"),
    (r"\\\^\s*\{u\}", "û"), (r"\\\^u", "û"),
    (r"\\~\s*\{n\}", "ñ"), (r"\\~n", "ñ"), (r"\\~\s*\{N\}", "Ñ"), (r"\\~N", "Ñ"),
    (r"\\~\s*\{a\}", "ã"), (r"\\~a", "ã"), (r"\\~\s*\{o\}", "õ"), (r"\\~o", "õ"),
    (r"\\c\s*\{c\}", "ç"), (r"\\c\s*\{C\}", "Ç"),
    (r"\\c\s*\{s\}", "ş"), (r"\\c\s*\{S\}", "Ş"),
    (r"\\v\s*\{c\}", "č"), (r"\\v\s*\{C\}", "Č"),
    (r"\\v\s*\{s\}", "š"), (r"\\v\s*\{S\}", "Š"),
    (r"\\v\s*\{z\}", "ž"), (r"\\v\s*\{Z\}", "Ž"),
    (r"\\v\s*\{r\}", "ř"), (r"\\v\s*\{n\}", "ň"),
    (r"\\u\s*\{g\}", "ğ"), (r"\\u\s*\{G\}", "Ğ"),
    (r"\\H\s*\{o\}", "ő"), (r"\\H\s*\{u\}", "ű"),
    (r"\\k\s*\{a\}", "ą"), (r"\\k\s*\{e\}", "ę"),
    (r"\\l(?![a-zA-Z])", "ł"), (r"\\L(?![a-zA-Z])", "Ł"),
    (r"\\o(?![a-zA-Z])", "ø"), (r"\\O(?![a-zA-Z])", "Ø"),
    (r"\\aa(?![a-zA-Z])", "å"), (r"\\AA(?![a-zA-Z])", "Å"),
    (r"\\ae(?![a-zA-Z])", "æ"), (r"\\AE(?![a-zA-Z])", "Æ"),
    (r"\\oe(?![a-zA-Z])", "œ"), (r"\\OE(?![a-zA-Z])", "Œ"),
    (r"\\ss(?![a-zA-Z])", "ß"),
]


_COMPILED_LATEX_ACCENT_PATTERNS = [
    (re.compile(pat), rep) for pat, rep in _LATEX_ACCENT_PATTERNS
]
_FALLBACK_LATEX_ACCENT_RE = re.compile(r"\\[\"'^`~=.uvHck]\{([a-zA-Z])\}")
_WHITESPACE_RE = re.compile(r"\s+")
_AND_SPLIT_RE = re.compile(r"\s+and\s+", flags=re.IGNORECASE)
_BIB_TOK_END_RE = re.compile(r"[#,\n\r}\)]")
_YEAR_4_RE = re.compile(r"\d{4}")
_BIB_HEAD_RE = re.compile(r"@([a-zA-Z]+)\s*([\{\(])", re.IGNORECASE)
_BIB_STRING_RE = re.compile(r"\s*([a-zA-Z0-9_\-:]+)\s*=\s*")
_BIB_FIELD_RE = re.compile(r"([a-zA-Z0-9_\-]+)\s*=\s*")
_SUFFIX_RE = re.compile(r",\s*(Jr\.?|Sr\.?|II|III|IV)\b", flags=re.IGNORECASE)
_INITIAL_SPLIT_RE = re.compile(r"[\s\.]+")
_DOI_PREFIX_RE = re.compile(r"^https?://(?:dx\.)?doi\.org/")
_NOBILIARY_RE = re.compile(
    r"^(?:de\s+la|de|del|van\s+der|van\s+den|van|von|la|le)\s+",
    flags=re.IGNORECASE,
)


@functools.lru_cache(maxsize=8192)
def _clean_latex_accents_cached(txt: str) -> str:
    # Fast-path guard: skip all ~85 accent regexes when no LaTeX escape exists
    if "\\" not in txt:
        return txt
    out = txt
    for pat, rep in _COMPILED_LATEX_ACCENT_PATTERNS:
        out = pat.sub(rep, out)
    out = _FALLBACK_LATEX_ACCENT_RE.sub(r"\1", out)
    return out


def clean_latex_accents(txt: str) -> str:
    """Decode LaTeX accent sequences into crisp Unicode characters."""
    if not txt:
        return ""
    if isinstance(txt, str):
        return _clean_latex_accents_cached(txt)
    return _clean_latex_accents_cached(str(txt))


@functools.lru_cache(maxsize=8192)
def _clean_author_text_cached(txt: str) -> str:
    out = _clean_latex_accents_cached(txt)
    if "{" in out or "}" in out or "\\" in out:
        out = out.replace("{", "").replace("}", "").replace("\\", "")
    out = out.strip()
    return _WHITESPACE_RE.sub(" ", out)


def _clean_author_text(txt: str) -> str:
    if not txt:
        return ""
    if isinstance(txt, str):
        return _clean_author_text_cached(txt)
    return _clean_author_text_cached(str(txt))


def _extract_corporate_braced_author(raw_author: str) -> Optional[str]:
    """Return inner text if `raw_author` is a brace-protected corporate author."""
    s = (raw_author or "").strip()
    if len(s) >= 2 and s[0] == "{":
        inner, end_pos = extract_balanced_arg(s, 0)
        if inner is not None and end_pos == len(s):
            inner_clean = _clean_author_text(inner)
            if inner_clean and inner_clean.lower() != "others":
                return inner_clean
    return None


@functools.lru_cache(maxsize=4096)
def _split_authors_cached(raw_author: str) -> Tuple[str, ...]:
    if not raw_author:
        return ()
    if "{" not in raw_author and "}" not in raw_author:
        return tuple(p.strip() for p in _AND_SPLIT_RE.split(raw_author) if p.strip())
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    i = 0
    n = len(raw_author)
    while i < n:
        ch = raw_author[i]
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
        elif depth == 0 and ch.isspace():
            m = _AND_SPLIT_RE.match(raw_author, i)
            if m:
                part = "".join(buf).strip()
                if part:
                    parts.append(part)
                buf = []
                i = m.end()
                continue
            buf.append(ch)
            i += 1
        else:
            buf.append(ch)
            i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return tuple(parts)


def _split_authors(raw_author: str) -> List[str]:
    """Split BibTeX author list on top-level ` and ` outside braces."""
    if not raw_author:
        return []
    return list(_split_authors_cached(raw_author))


def _parse_bib_value(
    body: str,
    start_idx: int,
    string_macros: Dict[str, str],
    strip_result: bool = True,
) -> Tuple[str, int]:
    """Parse a BibTeX value expression supporting `{...}`, `"..."`, bare tokens, and `#` concatenation."""
    blen = len(body)
    pos = start_idx
    parts: List[str] = []

    while pos < blen:
        while pos < blen and body[pos].isspace():
            pos += 1
        if pos >= blen:
            break
        ch = body[pos]
        if ch == "{":
            val, pos = extract_balanced_arg(body, pos, "{", "}")
            if val is None:
                val = ""
                pos += 1
            parts.append(val)
        elif ch == '"':
            cur = pos + 1
            depth = 0
            while cur < blen:
                if body[cur] == "\\" and cur + 1 < blen:
                    cur += 2
                    continue
                if body[cur] == "{":
                    depth += 1
                elif body[cur] == "}":
                    depth = max(0, depth - 1)
                elif body[cur] == '"' and depth == 0:
                    break
                cur += 1
            parts.append(body[pos + 1 : cur])
            pos = cur + 1
        else:
            end_m = _BIB_TOK_END_RE.search(body, pos)
            end_v = end_m.start() if end_m else blen
            tok = body[pos:end_v].strip()
            if tok:
                if tok.isdigit():
                    parts.append(tok)
                else:
                    parts.append(string_macros.get(tok.lower(), tok))
            pos = end_v

        while pos < blen and body[pos].isspace():
            pos += 1
        if pos < blen and body[pos] == "#":
            pos += 1
            continue
        if pos < blen and body[pos] == ",":
            pos += 1
        break

    joined = _WHITESPACE_RE.sub(" ", "".join(parts))
    return (joined.strip() if strip_result else joined), pos


def _index_to_alpha_suffix(idx: int) -> str:
    """Convert 0 -> 'a', 1 -> 'b', ..., 25 -> 'z', 26 -> 'aa', etc."""
    out = []
    n = idx
    while True:
        out.append(chr(ord("a") + (n % 26)))
        n = n // 26 - 1
        if n < 0:
            break
    return "".join(reversed(out))


def _extract_base_year(entry: Dict[str, str]) -> str:
    raw = (entry.get("year") or entry.get("date") or "").strip()
    m = _YEAR_4_RE.search(raw)
    return m.group(0) if m else (raw[:4] if raw else "n.d.")


def _extract_surname(raw_author: str) -> str:
    corp = _extract_corporate_braced_author(raw_author)
    if corp:
        return corp
    clean = _clean_author_text(raw_author)
    if not clean:
        return ""
    if "," in clean:
        return clean.split(",", 1)[0].strip()
    parts = clean.split()
    if len(parts) >= 2 and parts[-2].lower() in ("de", "van", "von", "del", "la", "le"):
        if len(parts) >= 3 and parts[-3].lower() in ("van", "de"):
            return " ".join(parts[-3:])
        return " ".join(parts[-2:])
    return parts[-1].strip() if parts else clean


@functools.lru_cache(maxsize=4096)
def _format_citation_authors_cached(raw_author: str, title: str, conjunction: str) -> str:
    if not raw_author:
        clean_title = _clean_author_text(title)
        words = clean_title.split()[:3]
        return " ".join(words) if words else "Anon."

    authors = _split_authors_cached(raw_author)
    has_others = False
    if authors and authors[-1].strip().lower() in ("others", "{others}"):
        has_others = True
        authors = authors[:-1]

    surnames = []
    for a in authors:
        sn = _extract_surname(a)
        if sn:
            surnames.append(sn)
    if not surnames:
        return "Anon."
    if len(surnames) == 1 and not has_others:
        return surnames[0]
    if len(surnames) == 2 and not has_others:
        return f"{surnames[0]} {conjunction} {surnames[1]}"
    return f"{surnames[0]} et al."


def _format_citation_authors(entry: Dict[str, str], conjunction: str = "and") -> str:
    raw_author = (entry.get("author") or entry.get("editor") or "").strip()
    title = "" if raw_author else (entry.get("title") or "")
    return _format_citation_authors_cached(raw_author, title, conjunction)


# Bounded per-bib_db index cache (holds ZERO strong refs to bib_db or entries).
# Maps id(bib_db) -> (fingerprint, index_dict) with LRU eviction at _BIB_CACHE_MAX.
_BIB_CACHE_MAX = 32
_BIB_DB_INDEX_CACHE: "collections.OrderedDict[int, Tuple[Tuple, Dict[str, object]]]" = collections.OrderedDict()


def _bib_db_fingerprint(bib_db: Dict[str, Dict[str, str]]) -> Tuple:
    n = len(bib_db)
    if n <= 32:
        # Exact lightweight value fingerprint for small/unit-test dicts so in-place edits auto-invalidate
        return (
            n,
            tuple(
                (
                    k,
                    e.get("author", ""),
                    e.get("editor", ""),
                    e.get("year", ""),
                    e.get("date", ""),
                    e.get("title", ""),
                )
                for k, e in bib_db.items()
            ),
        )
    # Large dicts use an O(1) boundary key + object-identity fingerprint to avoid O(B) hashing per lookup
    first_keys = tuple(itertools.islice(bib_db, 4))
    last_keys = tuple(itertools.islice(reversed(bib_db), 4))
    first_val_id = id(bib_db[first_keys[0]]) if first_keys else 0
    last_val_id = id(bib_db[last_keys[0]]) if last_keys else 0
    return (n, first_keys, last_keys, first_val_id, last_val_id)


def _get_bib_db_index(bib_db: Dict[str, Dict[str, str]]) -> Dict[str, object]:
    """Build or retrieve cached O(1) lookup + peer-disambiguation maps for `bib_db`."""
    db_id = id(bib_db)
    sig = _bib_db_fingerprint(bib_db)
    cached = _BIB_DB_INDEX_CACHE.get(db_id)
    if cached is not None and cached[0] == sig:
        _BIB_DB_INDEX_CACHE.move_to_end(db_id)
        return cached[1]

    lower_key_map: Dict[str, str] = {}
    groups: Dict[Tuple[str, str], List[str]] = collections.defaultdict(list)
    base_years_by_id: Dict[int, str] = {}
    for key, entry in bib_db.items():
        kl = key.lower()
        if kl not in lower_key_map:
            lower_key_map[kl] = key
        base_yr = _extract_base_year(entry)
        base_years_by_id[id(entry)] = base_yr
        if base_yr and base_yr != "n.d.":
            auth_sig = _format_citation_authors(entry, conjunction="and").lower()
            groups[(auth_sig, base_yr)].append(key)

    year_by_id: Dict[int, str] = dict(base_years_by_id)
    year_by_key_lower: Dict[str, str] = {}
    peer_groups: Dict[Tuple[str, str], List[str]] = {}
    for (auth_sig, base_yr), keys in groups.items():
        if len(keys) <= 1:
            k0 = keys[0]
            year_by_key_lower[k0.lower()] = base_yr
            continue
        sorted_keys = sorted(
            keys,
            key=lambda k: (
                _clean_author_text(bib_db[k].get("title", "")).lower(),
                k.lower(),
            ),
        )
        peer_groups[(auth_sig, base_yr)] = sorted_keys
        for idx, k in enumerate(sorted_keys):
            disambig = f"{base_yr}{_index_to_alpha_suffix(idx)}"
            year_by_id[id(bib_db[k])] = disambig
            year_by_key_lower[k.lower()] = disambig

    index: Dict[str, object] = {
        "lower_key_map": lower_key_map,
        "year_by_id": year_by_id,
        "year_by_key_lower": year_by_key_lower,
        "peer_groups": peer_groups,
    }
    _BIB_DB_INDEX_CACHE[db_id] = (sig, index)
    _BIB_DB_INDEX_CACHE.move_to_end(db_id)
    while len(_BIB_DB_INDEX_CACHE) > _BIB_CACHE_MAX:
        _BIB_DB_INDEX_CACHE.popitem(last=False)
    return index


def assign_year_disambiguation(bib_db: Dict[str, Dict[str, str]]) -> Dict[str, str]:
    """Assign deterministic `2020a`/`2020b` disambiguation suffixes for same-author same-year entries."""
    _BIB_DB_INDEX_CACHE.pop(id(bib_db), None)
    groups: Dict[Tuple[str, str], List[str]] = collections.defaultdict(list)
    for key, entry in bib_db.items():
        entry.pop("_disambig_year", None)
        base_yr = _extract_base_year(entry)
        if not base_yr or base_yr == "n.d.":
            continue
        auth_sig = _format_citation_authors(entry, conjunction="and").lower()
        groups[(auth_sig, base_yr)].append(key)

    assigned: Dict[str, str] = {}
    for (_, base_yr), keys in groups.items():
        if len(keys) <= 1:
            continue
        # Sort deterministically by title then citekey so order matches bibliography
        sorted_keys = sorted(
            keys,
            key=lambda k: (
                _clean_author_text(bib_db[k].get("title", "")).lower(),
                k.lower(),
            ),
        )
        for idx, k in enumerate(sorted_keys):
            disambig = f"{base_yr}{_index_to_alpha_suffix(idx)}"
            bib_db[k]["_disambig_year"] = disambig
            assigned[k] = disambig
    return assigned


def parse_bib_text(text: str) -> Dict[str, Dict[str, str]]:
    """Parse raw BibTeX / BibLaTeX text into a dictionary keyed by entry citekey."""
    entries: Dict[str, Dict[str, str]] = {}
    if not text:
        return entries

    string_macros: Dict[str, str] = dict(_DEFAULT_STRING_MACROS)
    head_pat = _BIB_HEAD_RE
    pos = 0
    n = len(text)

    while pos < n:
        m = head_pat.search(text, pos)
        if not m:
            break
        entry_type = m.group(1).lower().strip()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        open_idx = m.end() - 1

        inner, end_pos = extract_balanced_arg(text, open_idx, open_ch, close_ch)
        if inner is None:
            pos = m.end()
            continue
        pos = end_pos

        if entry_type in ("comment", "preamble"):
            continue

        if entry_type == "string":
            sm = _BIB_STRING_RE.match(inner)
            if sm:
                mname = sm.group(1).lower().strip()
                mval, _ = _parse_bib_value(inner, sm.end(), string_macros, strip_result=False)
                string_macros[mname] = mval
            continue

        comma_idx = inner.find(",")
        if comma_idx == -1:
            continue
        key = inner[:comma_idx].strip()
        if not key:
            continue
        body = inner[comma_idx + 1 :]

        fields: Dict[str, str] = {"_type": entry_type, "_key": key}
        idx = 0
        blen = len(body)
        while idx < blen:
            fm = _BIB_FIELD_RE.search(body, idx)
            if not fm:
                break
            fname = fm.group(1).lower().strip()
            v_start = fm.end()
            if v_start >= blen:
                break
            val, next_idx = _parse_bib_value(body, v_start, string_macros)
            fields[fname] = val
            idx = next_idx

        entries[key] = fields

    # Resolve crossref inheritance cleanly
    for key, fields in entries.items():
        xref = fields.get("crossref")
        if xref:
            parent = lookup_bib_entry(xref, entries)
            if parent and parent is not fields:
                for pfield, pval in parent.items():
                    if not pfield.startswith("_") and pfield not in fields:
                        fields[pfield] = pval

    assign_year_disambiguation(entries)
    return entries


def parse_bib_file(bib_path: str) -> Dict[str, Dict[str, str]]:
    """Parse a `.bib` file into a dictionary of entry records."""
    if not bib_path or not os.path.exists(bib_path):
        return {}
    with open(bib_path, "r", encoding="utf-8", errors="ignore") as fh:
        return parse_bib_text(fh.read())


def lookup_bib_entry(key: str, bib_db: Dict[str, Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Lookup a citation key with O(1) cached case-insensitive fallback."""
    if not key or not bib_db:
        return None
    if key in bib_db:
        return bib_db[key]
    kl = key.lower()
    if kl in bib_db:
        return bib_db[kl]
    index = _get_bib_db_index(bib_db)
    lower_key_map: Dict[str, str] = index["lower_key_map"]  # type: ignore[assignment]
    real_key = lower_key_map.get(kl)
    if real_key is not None:
        return bib_db.get(real_key)
    return None


def _extract_year(entry: Dict[str, str], bib_db: Optional[Dict[str, Dict[str, str]]] = None) -> str:
    # Prefer explicit pre-assigned suffix; otherwise resolve peer collisions in O(1) via cached index
    if entry.get("_disambig_year"):
        return entry["_disambig_year"]
    if bib_db:
        index = _get_bib_db_index(bib_db)
        year_by_id: Dict[int, str] = index["year_by_id"]  # type: ignore[assignment]
        cached_yr = year_by_id.get(id(entry))
        if cached_yr is not None:
            return cached_yr
        base_yr = _extract_base_year(entry)
        if base_yr and base_yr != "n.d.":
            ekey = entry.get("_key")
            if ekey:
                year_by_key_lower: Dict[str, str] = index["year_by_key_lower"]  # type: ignore[assignment]
                by_key = year_by_key_lower.get(ekey.lower())
                if by_key is not None:
                    return by_key
            auth_sig = _format_citation_authors(entry, conjunction="and").lower()
            peer_groups: Dict[Tuple[str, str], List[str]] = index["peer_groups"]  # type: ignore[assignment]
            sorted_peers = peer_groups.get((auth_sig, base_yr))
            if sorted_peers and ekey:
                ekey_l = ekey.lower()
                for idx, pk in enumerate(sorted_peers):
                    if pk.lower() == ekey_l:
                        return f"{base_yr}{_index_to_alpha_suffix(idx)}"
        return base_yr
    return _extract_base_year(entry)


def format_author_name(author_str: str) -> str:
    """Format a single author as Harvard `Surname, Initials` preserving corporate names."""
    raw = (author_str or "").strip()
    if not raw or raw.lower() in ("others", "{others}"):
        return ""
    corp = _extract_corporate_braced_author(raw)
    if corp:
        return corp
    cleaned = _clean_author_text(raw)
    if not cleaned or cleaned.lower() in ("others", "{others}"):
        return ""

    suffix = ""
    m_sfx = _SUFFIX_RE.search(cleaned)
    if m_sfx:
        suffix = " " + m_sfx.group(1).strip()
        cleaned = _SUFFIX_RE.sub("", cleaned)

    if "," in cleaned:
        surname, given = [p.strip() for p in cleaned.split(",", 1)]
    else:
        parts = cleaned.split()
        if len(parts) == 1:
            return parts[0] + suffix
        if len(parts) >= 3 and parts[-2].lower() in ("de", "van", "von", "del", "la", "le"):
            surname = " ".join(parts[-2:])
            given = " ".join(parts[:-2])
        else:
            surname = parts[-1]
            given = " ".join(parts[:-1])

    initials = []
    for w in _INITIAL_SPLIT_RE.split(given):
        w = w.strip()
        if w:
            if "-" in w:
                initials.append("-".join(f"{seg[0].upper()}." for seg in w.split("-") if seg))
            else:
                initials.append(f"{w[0].upper()}.")
    init_str = "".join(initials)
    return f"{surname}, {init_str}{suffix}" if init_str else f"{surname}{suffix}"


def format_citation_short(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key for parenthetical Harvard citations: `Smith et al., 2020`."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}]"
    authors_str = _format_citation_authors(entry, conjunction="and")
    year = _extract_year(entry, bib_db)
    return f"{authors_str}, {year}"


def format_citation_narrative(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key for narrative `\\textcite{key}` / `\\citet{key}`: `Smith et al. (2020)`."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}]"
    authors_str = _format_citation_authors(entry, conjunction="and")
    year = _extract_year(entry, bib_db)
    return f"{authors_str} ({year})"


def format_citation_alt(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key for `\\citealt{key}`: `Smith et al. 2020`."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}]"
    authors_str = _format_citation_authors(entry, conjunction="and")
    year = _extract_year(entry, bib_db)
    return f"{authors_str} {year}"


def format_citation_author(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key for `\\citeauthor{key}`: `Smith et al.`."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}]"
    return _format_citation_authors(entry, conjunction="and")


def format_citation_year(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key for `\\citeyear{key}`: `2020` or `2020a`."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}]"
    return _extract_year(entry, bib_db)


def format_bibliography_entry(key: str, bib_db: Dict[str, Dict[str, str]], max_authors: int = 8) -> str:
    """Format a full Harvard / BibLaTeX reference entry matching `authoryear` style."""
    entry = lookup_bib_entry(key, bib_db)
    if not entry:
        return f"[{key}] Reference entry not found in bibliography database."

    raw_author = (entry.get("author") or entry.get("editor") or "").strip()
    authors = _split_authors(raw_author)
    has_others = False
    if authors and authors[-1].strip().lower() in ("others", "{others}"):
        has_others = True
        authors = authors[:-1]

    if len(authors) > max_authors or has_others:
        formatted = [format_author_name(a) for a in authors[:max_authors]]
        formatted = [a for a in formatted if a]
        authors_str = ", ".join(formatted) + ", et al."
    else:
        formatted = [format_author_name(a) for a in authors]
        formatted = [a for a in formatted if a]
        authors_str = ", ".join(formatted) if formatted else "Unknown Author"

    def _clean_val(val: str) -> str:
        s = clean_latex_accents(val or "")
        s = s.replace("---", "—").replace("--", "–")
        s = s.replace(r"\&", "&").replace(r"\%", "%").replace(r"\_", "_").replace(r"\#", "#")
        s = s.replace("{", "").replace("}", "")
        return _WHITESPACE_RE.sub(" ", s).strip()

    year = _extract_year(entry, bib_db)
    title = _clean_val(entry.get("title", "Untitled")).rstrip(".")
    journal = _clean_val(entry.get("journal") or entry.get("journaltitle") or "").rstrip(".")
    booktitle = _clean_val(entry.get("booktitle", "")).rstrip(".")
    publisher = _clean_val(entry.get("publisher", "")).rstrip(".")
    vol = _clean_val(entry.get("volume", ""))
    number = _clean_val(entry.get("number") or entry.get("issue") or "")
    pages = _clean_val(entry.get("pages", "")).rstrip(".")
    doi = (entry.get("doi") or "").strip()
    url = (entry.get("url") or "").strip()
    entry_type = entry.get("_type", "article")

    ref = f"{authors_str} {year}. {title}."

    if journal:
        ref += f" {journal}."
        if vol and number and pages:
            ref += f" {vol}({number}):{pages}."
        elif vol and pages:
            ref += f" {vol}:{pages}."
        elif vol and number:
            ref += f" {vol}({number})."
        elif vol:
            ref += f" {vol}."
        elif pages:
            ref += f" {pages}."
    elif booktitle:
        ref += f" {booktitle}."
        if vol and pages:
            ref += f" Vol. {vol}, pp. {pages}."
        elif vol:
            ref += f" Vol. {vol}."
        elif pages:
            ref += f" pp. {pages}."
        if publisher:
            ref += f" {publisher}."
    elif publisher:
        ref += f" {publisher}."

    if doi:
        clean_doi = _DOI_PREFIX_RE.sub("", doi).strip().rstrip(".")
        ref += f" DOI: {clean_doi.lower()}."
    elif url and entry_type != "article":
        ref += f" URL: {url.rstrip('.')}."

    return _WHITESPACE_RE.sub(" ", ref).strip()


def bibliography_sort_key(ref_str: str) -> Tuple[str, str]:
    """Case-insensitive Harvard surname sort ignoring nobiliary particles (useprefix=false)."""
    s = (ref_str or "").strip()
    s_norm = _NOBILIARY_RE.sub("", s)
    return (s_norm.lower(), s.lower())
