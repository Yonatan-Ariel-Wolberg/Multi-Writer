"""
Multi-Writer — BiblioDesk: Offline Reference Manager, Audit & PDF Extractor
==============================================================================
Module:       multi_writer.references.manager
Layer:        References — BiblioDesk (`.bib`/`.ris`/`.sqlite` Compatibility)
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `re`, `json`, `sqlite3`, `urllib`,
              `xml.etree`); `multi_writer.core.recovery`; optional `pybtex`,
              `pypdf`

Purpose:
    Owns BiblioDesk's headless bibliographic engine: `ReferenceItem` &
    `ReferenceManager` CRUD, inverted token search, `.bib`/`.ris`/CSL-JSON and
    read-only local SQLite library imports, 7-style citation formatting,
    project-wide citation auditing, PDF annotation extraction, and strictly
    opt-in DOI/PMID/arXiv/ISBN lookup.

Security & Rootless Invariants:
    - Strict air-gap default: `fetch_identifier_metadata` raises
      `PermissionError` unless `allow_network=True` is explicit, and refuses
      non-HTTPS URLs.
    - All JSON/BibTeX writes use AnchorWAL `atomic_write`; local SQLite
      imports open strictly via `?mode=ro`; citekey collisions disambiguate
      losslessly via bijective base-26 suffixes.

Key Exports:
    - `CollectionNode`, `clean_mendeley_bibtex`, `ReferenceItem`,
      `ReferenceManager`, `extract_citation_keys_from_text`,
      `audit_project_citations`, `extract_pdf_annotations`,
      `format_pdf_annotations_markdown`, `classify_identifier`,
      `fetch_identifier_metadata`
"""

import difflib
import os
import re
import json
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Sequence, Tuple
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write

logger = get_logger("references.manager")

# Valid BibTeX entry types and normalization mapping from CSL-JSON / Zotero / Mendeley / RIS
_STANDARD_BIBTEX_TYPES = frozenset({
    "article", "book", "booklet", "conference", "inbook", "incollection",
    "inproceedings", "manual", "mastersthesis", "misc", "phdthesis",
    "proceedings", "techreport", "unpublished",
})

_BIBTEX_TYPE_MAP: Dict[str, str] = {
    "article-journal": "article",
    "article-magazine": "article",
    "article-newspaper": "article",
    "journalarticle": "article",
    "journal-article": "article",
    "journal": "article",
    "jour": "article",
    "ejour": "article",
    "magazinearticle": "article",
    "newspaperarticle": "article",
    "paper-conference": "inproceedings",
    "conferencepaper": "inproceedings",
    "conference-paper": "inproceedings",
    "conf": "inproceedings",
    "cpaper": "inproceedings",
    "chapter": "incollection",
    "booksection": "incollection",
    "book-chapter": "incollection",
    "book_section": "incollection",
    "chap": "incollection",
    "echap": "incollection",
    "monograph": "book",
    "edited-book": "book",
    "reference-book": "book",
    "ebook": "book",
    "edbook": "book",
    "thesis": "phdthesis",
    "dissertation": "phdthesis",
    "thes": "phdthesis",
    "report": "techreport",
    "technicalreport": "techreport",
    "technical-report": "techreport",
    "working-paper": "techreport",
    "rprt": "techreport",
    "std": "techreport",
    "manuscript": "unpublished",
    "preprint": "unpublished",
    "unpb": "unpublished",
    "manscpt": "unpublished",
    "webpage": "misc",
    "website": "misc",
    "blogpost": "misc",
    "software": "misc",
    "computerprogram": "misc",
    "dataset": "misc",
    "patent": "misc",
    "statute": "misc",
    "document": "misc",
    "generic": "misc",
    "gen": "misc",
    "elec": "misc",
    "web": "misc",
    "comp": "misc",
    "data": "misc",
}

_RIS_TYPE_MAP: Dict[str, str] = {
    "JOUR": "article",
    "EJOUR": "article",
    "JFULL": "article",
    "MGZN": "article",
    "NEWS": "article",
    "CONF": "inproceedings",
    "CPAPER": "inproceedings",
    "CHAP": "incollection",
    "ECHAP": "incollection",
    "BOOK": "book",
    "EBOOK": "book",
    "EDBOOK": "book",
    "THES": "phdthesis",
    "RPRT": "techreport",
    "STD": "techreport",
    "UNPB": "unpublished",
    "MANSCPT": "unpublished",
    "ELEC": "misc",
    "WEB": "misc",
    "COMP": "misc",
    "DATA": "misc",
    "GEN": "misc",
    "PAT": "misc",
    "STAT": "misc",
}

_BIBTEX_TO_RIS_TYPE: Dict[str, str] = {
    "article": "JOUR",
    "inproceedings": "CONF",
    "conference": "CONF",
    "incollection": "CHAP",
    "inbook": "CHAP",
    "book": "BOOK",
    "booklet": "BOOK",
    "proceedings": "BOOK",
    "phdthesis": "THES",
    "mastersthesis": "THES",
    "techreport": "RPRT",
    "manual": "RPRT",
    "unpublished": "UNPB",
    "misc": "GEN",
}

_BIBTEX_TO_CSL_TYPE: Dict[str, str] = {
    "article": "article-journal",
    "inproceedings": "paper-conference",
    "conference": "paper-conference",
    "incollection": "chapter",
    "inbook": "chapter",
    "book": "book",
    "booklet": "book",
    "proceedings": "book",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "techreport": "report",
    "manual": "report",
    "unpublished": "manuscript",
    "misc": "document",
}

_MENDELEY_ESCAPED_RE = re.compile(r"\{\\?\\([_&%$#~])\}|\\\\([_&%$#~])")
_MENDELEY_UNWRAP_FIELDS = frozenset({
    "year", "pages", "volume", "number", "month", "doi", "url", "issn", "isbn", "pmid", "arxiv",
})

_STANDARD_BIBTEX_MONTHS: Dict[str, str] = {
    "jan": "January", "feb": "February", "mar": "March", "apr": "April",
    "may": "May", "jun": "June", "jul": "July", "aug": "August",
    "sep": "September", "oct": "October", "nov": "November", "dec": "December",
}

_CORPORATE_AUTHOR_KEYWORDS = frozenset({
    "institute", "organization", "organisation", "consortium", "committee",
    "association", "ministry", "department", "university", "commission",
    "council", "agency", "center", "centre", "foundation", "society",
    "group", "collaboration", "project", "team", "network", "authority",
    "board", "bureau", "hospital", "clinic", "laboratory", "laboratories",
    "academy", "college", "school", "federation", "alliance", "initiative",
    "working", "panel", "taskforce", "program", "programme",
})


def _normalize_bibtex_entry_type(entry_type: str) -> str:
    """Maps CSL-JSON, Zotero, Mendeley, or RIS item types to valid BibTeX entry types."""
    raw = re.sub(r"\s+", "", (entry_type or "article").strip().lower())
    if raw in _STANDARD_BIBTEX_TYPES:
        return raw
    if raw in _BIBTEX_TYPE_MAP:
        return _BIBTEX_TYPE_MAP[raw]
    # Compact alphanumeric fallback (e.g. 'journal_article' -> 'journalarticle')
    compact = re.sub(r"[^a-z]", "", raw)
    if compact in _STANDARD_BIBTEX_TYPES:
        return compact
    if compact in _BIBTEX_TYPE_MAP:
        return _BIBTEX_TYPE_MAP[compact]
    return "misc"


_DANGEROUS_BIBTEX_CORE_ALTS = (
    r"write\s*18|write|immediate|openin|openout|closein|closeout|newwrite|newread|newhelp|"
    r"@@input|@input|@nameuse|@namedef|@iffileexists|@@end|makeatletter|makeatother|UseName|ExpandArgs|"
    r"NewEnvironmentCopy|RenewEnvironmentCopy|DeclareEnvironmentCopy|"
    r"csuse|csdef|csgdef|csedef|csxdef|csletcs|cslet|letcs|csundef|undef|"
    r"csappto|cseappto|csgappto|csxappto|cspreto|csepreto|csgpreto|csxpreto|"
    r"IfFileExists|InputIfFileExists|inputminted|inputfrom|subinputfrom|input|"
    r"includepdfmerge|includepdf|includestandalone|includeonly|includefrom|subincludefrom|include|"
    r"import|subimport|subfileinclude|subfile|externaldocument|"
    r"pgfplotstabletypeset|pgfplotstableread|pgfplotstablesave|tcbinputlisting|tcbverbatimwrite|tcboutputlisting|tcbwritetemp|"
    r"embedfile|textattachfile|attachfile|"
    r"DTLloadrawdb|DTLloaddb|csvreader|csvautotabular|csvautolongtable|csvloop|"
    r"ExecuteMetaData|CatchFileBetweenTags|CatchFileEdef|CatchFileDef|"
    r"lstinputlisting|BVerbatimInput|LVerbatimInput|verbatimtabinput|verbatiminput|verbatimwrite|listinginput|VerbatimOut|"
    r"LoadClassWithOptions|LoadClass|filecontentsdef\*?|filecontentsoverwrite\*?|filecontents\*?|"
    r"directlua|luadirect|latelua|luaexec|luacode|luafunction|luabytecodecall|luabytecode|luadef|luaescapestring|"
    r"catcode|special|readline|read|ShellEscape|tikzexternalize|"
    r"csname|endcsname|expandafter|scantokens|"
    r"pdfprimitive|pdffilesize|pdffiledump|pdfmdfivesum|pdffilemoddate|pdfextension|pdffeedback|pdfobj|"
    r"pdf(?:annot|catalog|startlink|endlink|names|literal|trailer|ximage|refximage|xform|refxform|info|pageattr|pagesattr|pageresources|outline|dest|thread)|"
    r"ProvidesExplFile|ProvidesExplPackage|ProvidesExplClass|ExplSyntaxOn|ExplSyntaxOff|"
    r"_*(?:[A-Za-z@]+)(?:_+[A-Za-z@]+)*:[A-Za-z]*|"
    r"cs_[A-Za-z0-9_:]*|tex_[A-Za-z0-9_:]*|luatex_[A-Za-z0-9_:]*|sys_[A-Za-z0-9_:]*|"
    r"iow_[A-Za-z0-9_:]*|ior_[A-Za-z0-9_:]*|file_[A-Za-z0-9_:]*|"
    r"lua_now[A-Za-z0-9_:]*|lua_shipout[A-Za-z0-9_:]*|"
    r"def|edef|xdef|gdef|let|futurelet|usepackage|PassOptionsToPackage|PassOptionsToClass|"
    r"RequirePackageWithOptions|RequirePackage"
)
_DANGEROUS_BIBTEX_TEX_RE = re.compile(
    r"\\((?:" + _DANGEROUS_BIBTEX_CORE_ALTS + r")(?![A-Za-z])"
    r"|begin\s*\{\s*(?:luacode|filecontentsdef|filecontentsoverwrite|filecontents|minted|VerbatimOut|verbatimwrite|"
    r"tcbverbatimwrite|tcboutputlisting|tcbwritetemp|tcblisting|"
    r"pycode|bashful|gnuplot|asy|sageblock|sagesilent|pyconsole|pyverbatim)\*?\s*\})",
    re.IGNORECASE,
)
_BIBTEX_DANGEROUS_ENV_NAME_RE = re.compile(
    r"^(?:"
    + _DANGEROUS_BIBTEX_CORE_ALTS
    + r"|documentclass|usetikzlibrary|usepgfplotslibrary|tcbuselibrary|tikzset|pgfplotsset|"
    + r"pgfkeysalso|pgfqkeysalso|pgfkeys|pgfqkeys|tcbsetforeverylayer|tcbset)\*?$",
    re.IGNORECASE,
)
_BIBTEX_DANGEROUS_PACKAGES = frozenset({
    "shellesc", "luacode", "luatexbase", "bashful", "pythontex", "pyluatex",
    "perltex", "texosquery", "newfile", "filecontents", "catchfile",
    "verbatim", "epstopdf", "minted", "svg", "gnuplottex", "asymptote",
    "sagetex", "auto-pst-pdf", "pst-pdf", "pdftricks", "tikzexternalize",
})
_BIBTEX_DANGEROUS_ENVS = frozenset({
    "luacode", "luacode*", "filecontentsdef", "filecontentsdef*",
    "filecontentsoverwrite", "filecontentsoverwrite*", "filecontents",
    "filecontents*", "minted", "minted*", "verbatimout", "verbatimout*",
    "verbatimwrite", "verbatimwrite*",
    "tcbverbatimwrite", "tcbverbatimwrite*", "tcboutputlisting", "tcboutputlisting*",
    "tcbwritetemp", "tcbwritetemp*", "tcblisting", "tcblisting*",
    "pycode", "pycode*", "bashful", "bashful*", "gnuplot", "gnuplot*",
    "asy", "asy*", "sageblock", "sageblock*", "sagesilent", "sagesilent*",
    "pyconsole", "pyconsole*", "pyverbatim", "pyverbatim*",
})
_BIBTEX_ENV_OR_TIKZ_RE = re.compile(
    r"\\(begin|end|documentclass|usetikzlibrary|usepgfplotslibrary|tcbuselibrary|"
    r"tikzset|pgfplotsset|pgfkeysalso|pgfqkeysalso|pgfkeys|pgfqkeys|tcbsetforeverylayer|tcbset)(?![A-Za-z])",
    re.IGNORECASE,
)


def _is_dangerous_bibtex_env_name(env_compact: str) -> bool:
    """Return True if a comment/ws-stripped ``\\begin``/``\\end`` env name can launch any dangerous TeX/Lua/expl3 primitive or env."""
    if not env_compact:
        return False
    if "@" in env_compact or ":" in env_compact or "\\" in env_compact:
        return True
    if env_compact.lower() in _BIBTEX_DANGEROUS_ENVS:
        return True
    return bool(_BIBTEX_DANGEROUS_ENV_NAME_RE.fullmatch(env_compact))
_BIBTEX_CITEKEY_DISALLOWED_RE = re.compile(r"[^A-Za-z0-9_.:-]+")


def _advance_past_bibtex_tex_eol(text: str, pos: int) -> int:
    """Advance immediately past the next TeX EOL (``\\r\\n``, ``\\n``, or bare ``\\r``), or return ``len(text)``."""
    n = len(text)
    nl = text.find("\n", pos)
    cr = text.find("\r", pos)
    if nl == -1 and cr == -1:
        return n
    if cr == -1:
        return nl + 1
    if nl == -1:
        return cr + 1
    if cr < nl:
        return (cr + 2) if (cr + 1 == nl) else (cr + 1)
    return nl + 1


def _strip_bibtex_tex_comments(text: str) -> str:
    """Strip unescaped TeX ``%...(\\r\\n|\\n|\\r)[ \\t]*`` comment joins to defeat comment-split smuggling."""
    if "%" not in text:
        return text
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
            continue
        if ch == "%":
            nxt = _advance_past_bibtex_tex_eol(text, i + 1)
            if nxt >= n:
                break
            i = nxt
            while i < n and text[i] in " \t":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _skip_bibtex_tex_ws_and_comments(text: str, pos: int) -> int:
    """Advance past TeX whitespace and unescaped ``%...(\\r\\n|\\n|\\r)`` comments."""
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch in " \t\r\n":
            pos += 1
            continue
        if ch == "%":
            pos = _advance_past_bibtex_tex_eol(text, pos + 1)
            continue
        break
    return pos


def _scan_bibtex_tex_balanced_arg(
    text: str,
    open_idx: int,
    open_ch: str,
    close_ch: str,
    no_close_after: List[int],
) -> int:
    """Scan balanced ``{...}`` or ``[...]`` (respecting nested ``{...}`` inside ``[...]`` and ``%`` comments) in O(N)."""
    n = len(text)
    if open_idx >= n or text[open_idx] != open_ch or open_idx >= no_close_after[0]:
        return -1
    i = open_idx + 1
    if open_ch == "{":
        depth = 1
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "%":
                i = _advance_past_bibtex_tex_eol(text, i + 1)
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        no_close_after[0] = min(no_close_after[0], open_idx)
        return -1
    brace_depth = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "%":
            i = _advance_past_bibtex_tex_eol(text, i + 1)
            continue
        if ch == "{":
            brace_depth += 1
        elif ch == "}" and brace_depth > 0:
            brace_depth -= 1
        elif ch == close_ch and brace_depth == 0:
            return i
        i += 1
    no_close_after[0] = min(no_close_after[0], open_idx)
    return -1


def _neutralize_bibtex_smuggled_calls(text: str) -> str:
    """Neutralize comment-split ``\\begin{min%\\nted}``, ``\\documentclass[minted]{...}``, key-setters, and library loaders in BibTeX."""
    if "\\" not in text:
        return text
    n = len(text)
    no_rbrace_after = [n]
    no_rbracket_after = [n]
    out: List[str] = []
    last = 0
    for m in _BIBTEX_ENV_OR_TIKZ_RE.finditer(text):
        start = m.start()
        bs = 0
        k = start - 1
        while k >= 0 and text[k] == "\\":
            bs += 1
            k -= 1
        if bs % 2 == 1:
            continue
        cur = _skip_bibtex_tex_ws_and_comments(text, m.end())
        cmd = m.group(1).lower()
        hit = False
        if cmd == "documentclass":
            if cur < n and text[cur] == "*":
                cur = _skip_bibtex_tex_ws_and_comments(text, cur + 1)
            if cur < n and text[cur] == "[":
                end_opt = _scan_bibtex_tex_balanced_arg(text, cur, "[", "]", no_rbracket_after)
                raw_opt = text[cur + 1 : (end_opt if end_opt != -1 else n)]
                opt_joined = _strip_bibtex_tex_comments(raw_opt)
                opt_tokens = [
                    re.sub(r"[\s{}]+", "", t).lower()
                    for t in opt_joined.split(",")
                    if t.strip()
                ]
                for tok in opt_tokens:
                    if (
                        tok == "all"
                        or tok.startswith("all=")
                        or tok.endswith("=all")
                        or "minted" in tok
                        or "shell" in tok
                        or "external" in tok
                        or "write18" in tok
                    ):
                        hit = True
                        break
                cur = _skip_bibtex_tex_ws_and_comments(text, end_opt + 1) if end_opt != -1 else n
            if not hit and cur < n and text[cur] == "{":
                end_cls = _scan_bibtex_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                raw_cls = text[cur + 1 : (end_cls if end_cls != -1 else n)]
                cls_norm = re.sub(r"[\s{}]+", "", _strip_bibtex_tex_comments(raw_cls)).lower()
                if (
                    cls_norm in _BIBTEX_DANGEROUS_PACKAGES
                    or "/" in cls_norm
                    or ".." in cls_norm
                    or "\\" in cls_norm
                ):
                    hit = True
        elif cmd in ("pgfqkeys", "pgfqkeysalso"):
            if cur < n and text[cur] == "{":
                end_b1 = _scan_bibtex_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                raw_b1 = text[cur + 1 : (end_b1 if end_b1 != -1 else n)]
                raw_b2 = ""
                if end_b1 != -1:
                    cur2 = _skip_bibtex_tex_ws_and_comments(text, end_b1 + 1)
                    if cur2 < n and text[cur2] == "{":
                        end_b2 = _scan_bibtex_tex_balanced_arg(text, cur2, "{", "}", no_rbrace_after)
                        raw_b2 = text[cur2 + 1 : (end_b2 if end_b2 != -1 else n)]
                compact = re.sub(
                    r"[\s{}]+", "", _strip_bibtex_tex_comments(raw_b1) + _strip_bibtex_tex_comments(raw_b2)
                ).lower()
                hit = any(
                    kw in compact
                    for kw in ("external", "systemcall", "shell", "listingfile", "minted", "write18")
                )
        else:
            if cur >= n or text[cur] != "{":
                continue
            end_brace = _scan_bibtex_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
            joined = _strip_bibtex_tex_comments(text[cur + 1 : (end_brace if end_brace != -1 else n)])
            if cmd in ("begin", "end"):
                hit = _is_dangerous_bibtex_env_name(re.sub(r"\s+", "", joined))
            elif cmd in ("usetikzlibrary", "usepgfplotslibrary"):
                hit = any("external" in re.sub(r"[\s{}]+", "", p).lower() for p in joined.split(","))
            elif cmd == "tcbuselibrary":
                hit = any(
                    (t == "all" or "minted" in t or "external" in t or "shell" in t or "write18" in t)
                    for t in (re.sub(r"[\s{}]+", "", p).lower() for p in joined.split(","))
                )
            elif cmd in ("tikzset", "pgfplotsset", "pgfkeys", "pgfkeysalso", "tcbset", "tcbsetforeverylayer"):
                compact = re.sub(r"[\s{}]+", "", joined).lower()
                hit = any(
                    kw in compact
                    for kw in ("external", "systemcall", "shell", "listingfile", "minted", "write18")
                )
        if hit:
            out.append(text[last:start])
            out.append(r"\textbackslash{}" + m.group(1))
            last = m.end()
    if not out:
        return text
    out.append(text[last:])
    return "".join(out)


def _sanitize_bibtex_citekey(citekey: str) -> str:
    """Strictly restrict BibTeX citekey to `[A-Za-z0-9_.:-]+` (defeating `}`, `,`, `\\`, whitespace breakouts)."""
    cleaned = _BIBTEX_CITEKEY_DISALLOWED_RE.sub("_", str(citekey or "").strip()).strip("_")
    return cleaned or "ref"


def _sanitize_bibtex_value(val: str) -> str:
    """Neutralize dangerous TeX primitives, ``^^`` caret/hex sequences, and unbalanced `{` or `}` inside a BibTeX field value."""
    text = str(val or "")
    # Unconditionally neutralize TeX ^^ caret/hex notation without short-circuiting on '\'
    if "^^" in text:
        text = text.replace("^^", r"\textasciicircum{}\textasciicircum{}")
    if "\\" in text:
        text = _DANGEROUS_BIBTEX_TEX_RE.sub(lambda m: r"\textbackslash{}" + m.group(1), text)
        text = _neutralize_bibtex_smuggled_calls(text)
    if "{" not in text and "}" not in text:
        return text
    chars = list(text)
    open_stack: List[int] = []
    unmatched_close: set = set()
    i = 0
    n = len(chars)
    while i < n:
        if chars[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if chars[i] == "{":
            open_stack.append(i)
        elif chars[i] == "}":
            if open_stack:
                open_stack.pop()
            else:
                unmatched_close.add(i)
        i += 1
    unmatched_open = set(open_stack)
    if not unmatched_open and not unmatched_close:
        return text
    out: List[str] = []
    for idx, ch in enumerate(chars):
        if idx in unmatched_open or idx in unmatched_close:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _strip_bibtex_braces(text: str) -> str:
    """Strips unescaped BibTeX protective braces (`{DNA}` -> `DNA`) for clean rendered citations."""
    s = str(text or "")
    if "{" not in s and "}" not in s:
        return s.strip()
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] in "{}":
            out.append(s[i + 1])
            i += 2
            continue
        if ch in "{}":
            i += 1
            continue
        out.append(ch)
        i += 1
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _split_bibtex_authors(authors_str: str) -> List[str]:
    """
    Splits a BibTeX `author` / `editor` field on top-level `and` separators only,
    keeping braced corporate authors like `{National Institute of Health and Welfare}` intact.
    """
    s = (authors_str or "").strip()
    if not s:
        return []
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            buf.append(s[i:i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if depth == 0 and ch.isspace():
            # Look ahead for whitespace + `and` + whitespace (case-insensitive)
            m_and = re.match(r"\s+and\s+", s[i:], flags=re.IGNORECASE)
            if m_and:
                chunk = "".join(buf).strip()
                if chunk:
                    parts.append(chunk)
                buf = []
                i += m_and.end()
                continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)

    cleaned: List[str] = []
    for p in parts:
        # Strip single outer protective brace wrapper around corporate author while keeping name intact
        if len(p) >= 2 and p[0] == "{" and p[-1] == "}":
            # Verify the outer braces actually match each other (not `{A} {B}`)
            d = 0
            wraps_all = True
            for idx, ch in enumerate(p):
                if ch == "{":
                    d += 1
                elif ch == "}":
                    d -= 1
                    if d == 0 and idx < len(p) - 1:
                        wraps_all = False
                        break
            if wraps_all and d == 0:
                p = p[1:-1].strip()
        if p:
            cleaned.append(p)
    return cleaned


@dataclass
class CollectionNode:
    """Represents a Zotero/Mendeley-style nested reference library collection."""
    id: str
    name: str
    parent_id: Optional[str] = None
    item_keys: List[str] = field(default_factory=list)
    children: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "parent_id": self.parent_id,
            "item_keys": list(self.item_keys),
            "children": list(self.children),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CollectionNode":
        raw_parent = data.get("parent_id")
        return cls(
            id=str(data.get("id", "")).strip(),
            name=str(data.get("name", "")).strip(),
            parent_id=str(raw_parent).strip() if raw_parent else None,
            item_keys=list(dict.fromkeys(str(k).strip() for k in (data.get("item_keys") or []) if str(k).strip())),
            children=list(dict.fromkeys(str(c).strip() for c in (data.get("children") or []) if str(c).strip())),
        )


def _strip_outer_balanced_braces(text: str) -> Tuple[str, int]:
    """Strips redundant outer `{...}` wrappers that span the entire string; returns (unwrapped, layers_removed)."""
    s = (text or "").strip()
    removed = 0
    while len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        depth = 0
        wraps_all = True
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and i < n - 1:
                    wraps_all = False
                    break
            i += 1
        if wraps_all and depth == 0:
            s = s[1:-1].strip()
            removed += 1
        else:
            break
    return s, removed


def clean_mendeley_bibtex(raw_bib: str) -> Tuple[str, Dict[str, int]]:
    """
    Repairs Mendeley's classic BibTeX export corruptions while preserving `@string` macros:
      - Double-escaped specials (`{\\_}`, `{\\&}`, `{\\%}`, `{\\_}` / `{\\&}` / `{\\%}`)
      - Mangled DOI prefixes (`http://dx.doi.org/`, `https://doi.org/`, `doi:`, stray spaces)
      - Double-braced broken numeric/identifier fields (`year = {{2023}}`, `pages = {{10--20}}`)
      - Empty fields (`annote = {}`, `file = {}`) and duplicate fields inside an entry
      - Duplicate citekeys across entries (disambiguated via bijective base-26 suffixes)

    Returns ``(cleaned_bibtex_str, repair_counts_dict)``.
    """
    content = (raw_bib or "").lstrip("\ufeff")
    stats: Dict[str, int] = {
        "escaped_chars_fixed": 0,
        "mangled_dois_fixed": 0,
        "double_braced_fields_fixed": 0,
        "empty_fields_removed": 0,
        "duplicate_fields_removed": 0,
        "duplicate_citekeys_fixed": 0,
        "total_repairs": 0,
    }
    if not content.strip():
        return "", stats

    out_blocks: List[str] = []
    seen_keys_lower: set = set()
    i = 0
    n = len(content)

    while i < n:
        at_idx = content.find("@", i)
        if at_idx < 0:
            break
        m_hdr = re.match(r"@([A-Za-z]+)\s*([{(])", content[at_idx:])
        if not m_hdr:
            i = at_idx + 1
            continue
        etype = m_hdr.group(1).lower()
        open_ch = m_hdr.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        body_start = at_idx + m_hdr.end()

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
        full_entry = content[at_idx:j]
        i = j

        if etype in ("string", "preamble", "comment"):
            out_blocks.append(full_entry.strip())
            continue

        comma_idx = raw_entry.find(",")
        if comma_idx < 0:
            continue
        raw_key = raw_entry[:comma_idx].strip()
        body = raw_entry[comma_idx + 1:]

        clean_key = re.sub(r"[^a-zA-Z0-9_\-:.]+", "", raw_key) or "ref"
        if clean_key.lower() in seen_keys_lower:
            idx = 1
            while True:
                cand = f"{clean_key}{ReferenceManager._alpha_suffix(idx)}"
                if cand.lower() not in seen_keys_lower:
                    clean_key = cand
                    break
                idx += 1
            stats["duplicate_citekeys_fixed"] += 1
        seen_keys_lower.add(clean_key.lower())

        # Parse every field occurrence sequentially so empty & duplicate fields are cleanly detected
        entry_fields: Dict[str, Tuple[str, bool]] = {}
        field_order: List[str] = []
        k = 0
        blen = len(body)
        while k < blen:
            while k < blen and body[k] in " \t\r\n,":
                k += 1
            if k >= blen:
                break
            m_fld = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", body[k:])
            if not m_fld:
                k += 1
                continue
            fname = m_fld.group(1).lower()
            k += m_fld.end()
            if k >= blen:
                break

            val_start_pos = k
            is_bare_macro = False
            raw_val = ""
            if body[k] == "{":
                fdepth = 1
                k += 1
                inner_start = k
                while k < blen and fdepth > 0:
                    if body[k] == "\\" and k + 1 < blen:
                        k += 2
                        continue
                    if body[k] == "{":
                        fdepth += 1
                    elif body[k] == "}":
                        fdepth -= 1
                    k += 1
                raw_val = body[inner_start:k - 1] if fdepth == 0 else body[inner_start:]
            elif body[k] == '"':
                k += 1
                inner_start = k
                qdepth = 0
                while k < blen:
                    if body[k] == "\\" and k + 1 < blen:
                        k += 2
                        continue
                    if body[k] == "{":
                        qdepth += 1
                    elif body[k] == "}":
                        qdepth = max(0, qdepth - 1)
                    elif body[k] == '"' and qdepth == 0:
                        break
                    k += 1
                raw_val = body[inner_start:k]
                if k < blen and body[k] == '"':
                    k += 1
            else:
                inner_start = k
                while k < blen and body[k] not in ",\r\n}":
                    k += 1
                raw_val = body[inner_start:k].strip()
                is_bare_macro = bool(raw_val) and not raw_val.isdigit() and "#" not in raw_val

            val = raw_val.strip()

            # 1. Unwrap broken double-braced numeric/identifier fields (year = {{2023}}, pages = {{10--20}})
            if not is_bare_macro and fname in _MENDELEY_UNWRAP_FIELDS:
                unwrapped, layers = _strip_outer_balanced_braces(val)
                if layers > 0:
                    val = unwrapped
                    stats["double_braced_fields_fixed"] += 1
                if fname == "pages" and val:
                    norm_pages = re.sub(r"\s*[\u2013\u2014]\s*", "--", val)
                    norm_pages = re.sub(r"(\d)\s*-\s*(\d)", r"\1--\2", norm_pages)
                    if norm_pages != val:
                        val = norm_pages
                        stats["double_braced_fields_fixed"] += 1

            # 2. Remove empty fields (including `{}` or whitespace-only)
            empty_check, _ = _strip_outer_balanced_braces(val)
            if not empty_check.strip():
                stats["empty_fields_removed"] += 1
                continue

            # 3. Repair double-escaped / braced Mendeley specials ({\\_}, {\\&}, {\\%}, {\_}, {\&}, {\%})
            if not is_bare_macro:
                val, n_esc = _MENDELEY_ESCAPED_RE.subn(lambda m: m.group(1) or m.group(2) or "", val)
                if n_esc:
                    stats["escaped_chars_fixed"] += n_esc

            # 4. Repair mangled DOIs & URLs
            if fname == "doi" and not is_bare_macro:
                orig_doi = val
                cleaned_doi = re.sub(r"\\([_&%$#~])", r"\1", val)
                cleaned_doi = re.sub(
                    r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
                    "",
                    cleaned_doi.strip(),
                    flags=re.IGNORECASE,
                )
                cleaned_doi = re.sub(r"\s+", "", cleaned_doi)
                if cleaned_doi != orig_doi:
                    val = cleaned_doi
                    stats["mangled_dois_fixed"] += 1
            elif fname == "url" and not is_bare_macro:
                orig_url = val
                cleaned_url = re.sub(r"\\([_&%$#~])", r"\1", val).strip()
                cleaned_url = re.sub(r"\s+", "", cleaned_url)
                if cleaned_url != orig_url:
                    val = cleaned_url
                    stats["escaped_chars_fixed"] += 1

            # 5. Drop duplicate fields inside the same entry (keep first non-empty value)
            if fname in entry_fields:
                stats["duplicate_fields_removed"] += 1
                continue

            entry_fields[fname] = (val, is_bare_macro)
            field_order.append(fname)

        lines = [f"@{_normalize_bibtex_entry_type(etype)}{{{clean_key},"]
        for fname in field_order:
            val, is_bare_macro = entry_fields[fname]
            if is_bare_macro:
                lines.append(f"  {fname} = {val},")
            else:
                lines.append(f"  {fname} = {{{_sanitize_bibtex_value(val)}}},")
        lines.append("}")
        out_blocks.append("\n".join(lines))

    stats["total_repairs"] = sum(v for k_name, v in stats.items() if k_name != "total_repairs")
    return ("\n\n".join(out_blocks) + ("\n" if out_blocks else "")), stats


class ReferenceItem:
    def __init__(self, citekey: str, entry_type: str = "article",
                 title: str = "", authors: Optional[List[str]] = None,
                 year: str = "", journal: str = "", booktitle: str = "",
                 publisher: str = "", volume: str = "", number: str = "",
                 pages: str = "", doi: str = "", url: str = "",
                 abstract: str = "", tags: Optional[List[str]] = None,
                 pdf_path: str = "", notes: str = "",
                 editors: Optional[List[str]] = None,
                 collections: Optional[List[str]] = None,
                 highlights: Optional[List[Dict[str, Any]]] = None):
        self.citekey = citekey
        self.entry_type = entry_type.lower()
        self.title = title
        self.authors = list(authors) if authors else []
        self.editors = list(editors) if editors else []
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
        self.collections: List[str] = list(dict.fromkeys(str(c) for c in (collections or []) if c))
        self.tags: List[str] = list(dict.fromkeys(str(t) for t in (tags or []) if t))
        self.pdf_path: str = str(pdf_path or "")
        self.notes = notes
        self.highlights: List[Dict[str, Any]] = [
            dict(h) for h in (highlights or []) if isinstance(h, dict)
        ]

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
        data = {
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
            "collections": list(self.collections),
            "tags": list(self.tags),
            "pdf_path": self.pdf_path,
            "notes": self.notes,
            "highlights": [dict(h) for h in self.highlights],
        }
        if self.editors:
            data["editors"] = self.editors
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReferenceItem":
        raw_collections = data.get("collections", [])
        raw_tags = data.get("tags", [])
        raw_highlights = data.get("highlights", [])
        return cls(
            citekey=data.get("citekey", ""),
            entry_type=data.get("entry_type", "article"),
            title=data.get("title", ""),
            authors=data.get("authors", []),
            editors=data.get("editors", []),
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
            tags=raw_tags if isinstance(raw_tags, list) else [],
            pdf_path=str(data.get("pdf_path", "") or ""),
            notes=data.get("notes", ""),
            collections=raw_collections if isinstance(raw_collections, list) else [],
            highlights=raw_highlights if isinstance(raw_highlights, list) else [],
        )

    def to_bibtex(self) -> str:
        """Converts item to syntactically valid BibTeX entry string (sanitized citekey, normalized type, balanced braces, safe TeX)."""
        bib_type = _normalize_bibtex_entry_type(self.entry_type)
        safe_key = _sanitize_bibtex_citekey(self.citekey)
        lines = [f"@{bib_type}{{{safe_key},"]
        if self.title:
            lines.append(f"  title = {{{_sanitize_bibtex_value(self.title)}}},")
        if self.authors:
            formatted_authors = [
                f"{{{_sanitize_bibtex_value(a)}}}" if re.search(r"\band\b", a, flags=re.IGNORECASE) and "," not in a
                else _sanitize_bibtex_value(a)
                for a in self.authors
            ]
            lines.append(f"  author = {{{' and '.join(formatted_authors)}}},")
        if self.editors:
            formatted_editors = [_sanitize_bibtex_value(e) for e in self.editors]
            lines.append(f"  editor = {{{' and '.join(formatted_editors)}}},")
        if self.year:
            lines.append(f"  year = {{{_sanitize_bibtex_value(self.year)}}},")
        if self.journal:
            lines.append(f"  journal = {{{_sanitize_bibtex_value(self.journal)}}},")
        if self.booktitle:
            lines.append(f"  booktitle = {{{_sanitize_bibtex_value(self.booktitle)}}},")
        if self.publisher:
            lines.append(f"  publisher = {{{_sanitize_bibtex_value(self.publisher)}}},")
        if self.volume:
            lines.append(f"  volume = {{{_sanitize_bibtex_value(self.volume)}}},")
        if self.number:
            lines.append(f"  number = {{{_sanitize_bibtex_value(self.number)}}},")
        if self.pages:
            lines.append(f"  pages = {{{_sanitize_bibtex_value(self.pages)}}},")
        if self.doi:
            lines.append(f"  doi = {{{_sanitize_bibtex_value(self.doi)}}},")
        if self.url:
            lines.append(f"  url = {{{_sanitize_bibtex_value(self.url)}}},")
        if self.abstract:
            lines.append(f"  abstract = {{{_sanitize_bibtex_value(self.abstract)}}},")
        lines.append("}")
        return "\n".join(lines)


class ReferenceManager:
    """Offline reference library manager supporting search, BibTeX/RIS/CSL-JSON/Zotero import, and citation formatting."""

    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.references: Dict[str, ReferenceItem] = {}
        self.collections_tree: Dict[str, CollectionNode] = {}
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
        """
        Extracts surname for author-date citations and sorting:
        'Last, First' -> 'Last'; 'First Middle Last' -> 'Last';
        corporate authors like 'National Institute of Health and Welfare' stay intact.
        """
        raw = (author or "").strip()
        if not raw:
            return ""
        # Explicitly braced corporate author `{Org Name}` -> preserve full name
        if len(raw) >= 2 and raw[0] == "{" and raw[-1] == "}":
            return _strip_bibtex_braces(raw)
        a = _strip_bibtex_braces(raw)
        if not a:
            return ""
        if "," in a:
            return a.split(",", 1)[0].strip()
        parts = a.split()
        if len(parts) <= 1:
            return a
        lower_tokens = {p.lower().strip(".,;:") for p in parts}
        if (
            len(parts) >= 3
            and (
                bool(lower_tokens & _CORPORATE_AUTHOR_KEYWORDS)
                or bool(lower_tokens & {"of", "and", "for"})
            )
        ):
            return a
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
            for node in self.collections_tree.values():
                if citekey in node.item_keys:
                    node.item_keys = [k for k in node.item_keys if k != citekey]

    # ------------------------------------------------------------------
    # Nested Collections & Tags CRUD
    # ------------------------------------------------------------------

    def create_collection(
        self,
        name: str,
        parent_id: Optional[str] = None,
        collection_id: Optional[str] = None,
    ) -> CollectionNode:
        """Creates a new collection (root or nested child under `parent_id`)."""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Collection name cannot be empty.")
        if parent_id is not None and parent_id not in self.collections_tree:
            raise ValueError(f"Parent collection not found: {parent_id!r}")

        cid = str(collection_id).strip() if collection_id else f"col_{uuid.uuid4().hex[:10]}"
        while cid in self.collections_tree:
            cid = f"col_{uuid.uuid4().hex[:10]}"

        node = CollectionNode(id=cid, name=clean_name, parent_id=parent_id)
        self.collections_tree[cid] = node
        if parent_id is not None:
            parent_node = self.collections_tree[parent_id]
            if cid not in parent_node.children:
                parent_node.children.append(cid)
        return node

    def rename_collection(self, cid: str, new_name: str) -> Optional[CollectionNode]:
        """Renames an existing collection node."""
        clean_name = str(new_name or "").strip()
        if not clean_name:
            raise ValueError("Collection name cannot be empty.")
        node = self.collections_tree.get(cid)
        if node is None:
            return None
        node.name = clean_name
        return node

    def delete_collection(self, cid: str, recursive: bool = True) -> bool:
        """Deletes a collection (and descendants when `recursive=True`), unlinking items safely."""
        node = self.collections_tree.get(cid)
        if node is None:
            return False

        to_delete: List[str] = []
        if recursive:
            stack = [cid]
            visited: set = set()
            while stack:
                cur_id = stack.pop()
                if cur_id in visited or cur_id not in self.collections_tree:
                    continue
                visited.add(cur_id)
                to_delete.append(cur_id)
                stack.extend(self.collections_tree[cur_id].children)
        else:
            to_delete = [cid]
            for child_id in list(node.children):
                child = self.collections_tree.get(child_id)
                if child is not None:
                    child.parent_id = node.parent_id
                    if node.parent_id and node.parent_id in self.collections_tree:
                        p_children = self.collections_tree[node.parent_id].children
                        if child_id not in p_children:
                            p_children.append(child_id)

        if node.parent_id and node.parent_id in self.collections_tree:
            parent = self.collections_tree[node.parent_id]
            parent.children = [c for c in parent.children if c != cid]

        deleted_set = set(to_delete)
        for del_id in deleted_set:
            self.collections_tree.pop(del_id, None)

        for ref in self.references.values():
            if ref.collections:
                ref.collections = [c for c in ref.collections if c not in deleted_set]
        return True

    def assign_to_collection(self, citekey: str, cid: str) -> bool:
        """Assigns a reference item to a collection node (keeping both sides in sync)."""
        ref = self.references.get(citekey)
        node = self.collections_tree.get(cid)
        if ref is None or node is None:
            return False
        if cid not in ref.collections:
            ref.collections.append(cid)
        if citekey not in node.item_keys:
            node.item_keys.append(citekey)
        return True

    def remove_from_collection(self, citekey: str, cid: str) -> bool:
        """Unassigns a reference item from a collection node."""
        ref = self.references.get(citekey)
        node = self.collections_tree.get(cid)
        if ref is None or node is None:
            return False
        ref.collections = [c for c in ref.collections if c != cid]
        node.item_keys = [k for k in node.item_keys if k != citekey]
        return True

    def get_collection_items(self, cid: str, recursive: bool = True) -> List[ReferenceItem]:
        """Returns all references belonging to `cid` (and all nested child collections when `recursive=True`)."""
        if cid not in self.collections_tree:
            return []
        target_ids: List[str] = []
        visited: set = set()
        stack = [cid]
        while stack:
            cur_id = stack.pop(0)
            if cur_id in visited or cur_id not in self.collections_tree:
                continue
            visited.add(cur_id)
            target_ids.append(cur_id)
            if recursive:
                stack.extend(self.collections_tree[cur_id].children)

        target_set = set(target_ids)
        matched_keys: List[str] = []
        seen_keys: set = set()
        for tid in target_ids:
            for key in self.collections_tree[tid].item_keys:
                if key in self.references and key not in seen_keys:
                    seen_keys.add(key)
                    matched_keys.append(key)
        for key, ref in self.references.items():
            if key not in seen_keys and any(c in target_set for c in ref.collections):
                seen_keys.add(key)
                matched_keys.append(key)
        return [self.references[k] for k in matched_keys]

    def get_unfiled_items(self) -> List[ReferenceItem]:
        """Returns references that do not belong to any active collection."""
        valid_cids = set(self.collections_tree.keys())
        filed_keys: set = set()
        for node in self.collections_tree.values():
            filed_keys.update(node.item_keys)
        out: List[ReferenceItem] = []
        for key, ref in self.references.items():
            has_valid_col = any(c in valid_cids for c in ref.collections)
            if not has_valid_col and key not in filed_keys:
                out.append(ref)
        return out

    def list_all_tags(self) -> List[str]:
        """Returns sorted unique tags across the entire reference library."""
        tags_map: Dict[str, str] = {}
        for ref in self.references.values():
            for raw_tag in ref.tags:
                t = str(raw_tag or "").strip()
                if t and t.lower() not in tags_map:
                    tags_map[t.lower()] = t
        return sorted(tags_map.values(), key=lambda s: s.lower())

    def filter_by_tag(self, tag: str) -> List[ReferenceItem]:
        """Returns all references carrying `tag` (case-insensitive match)."""
        needle = str(tag or "").strip().lower()
        if not needle:
            return []
        return [
            ref
            for ref in self.references.values()
            if any(str(t or "").strip().lower() == needle for t in ref.tags)
        ]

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
    def _parse_bibtex_value_expr(body: str, start: int, macros: Dict[str, str]) -> Tuple[str, int]:
        """
        Parses a single BibTeX field value expression starting at `start`, supporting
        nested `{...}` values, quoted `"..."` values, `@string` macro identifiers,
        numeric literals, and `#` string concatenation.
        """
        blen = len(body)
        k = start
        val_parts: List[str] = []

        while k < blen:
            while k < blen and body[k] in " \t\r\n":
                k += 1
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
                part = body[val_start:k - 1] if fdepth == 0 else body[val_start:]
                val_parts.append(part)
            elif body[k] == '"':
                k += 1
                val_start = k
                qdepth = 0
                while k < blen:
                    if body[k] == "\\" and k + 1 < blen:
                        k += 2
                        continue
                    if body[k] == "{":
                        qdepth += 1
                    elif body[k] == "}":
                        qdepth = max(0, qdepth - 1)
                    elif body[k] == '"' and qdepth == 0:
                        break
                    k += 1
                val_parts.append(body[val_start:k])
                if k < blen and body[k] == '"':
                    k += 1
            else:
                val_start = k
                while k < blen and body[k] not in ",\r\n}#":
                    k += 1
                tok = body[val_start:k].strip()
                if tok:
                    macro_val = macros.get(tok.lower())
                    val_parts.append(macro_val if macro_val is not None else tok)

            # Support BibTeX `#` string concatenation
            peek = k
            while peek < blen and body[peek] in " \t\r\n":
                peek += 1
            if peek < blen and body[peek] == "#":
                k = peek + 1
                continue
            break

        return "".join(val_parts).strip(), k

    @classmethod
    def _parse_bibtex_fallback(cls, content: str) -> List[Tuple[str, str, Dict[str, str]]]:
        """
        Pure-Python balanced-brace BibTeX parser supporting `@string` macro expansion,
        `#` string concatenation, nested braces (`{DNA}`), quoted strings, and unquoted
        numeric values (`year = 2023`).
        """
        parsed: List[Tuple[str, str, Dict[str, str]]] = []
        macros: Dict[str, str] = dict(_STANDARD_BIBTEX_MONTHS)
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

            if etype == "string":
                m_str = re.match(r"\s*([A-Za-z0-9_\-]+)\s*=\s*", raw_entry)
                if m_str:
                    m_key = m_str.group(1).strip().lower()
                    m_val, _end_pos = cls._parse_bibtex_value_expr(raw_entry, m_str.end(), macros)
                    macros[m_key] = m_val
                continue

            if etype in ("comment", "preamble"):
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

                val, k = cls._parse_bibtex_value_expr(body, k, macros)
                fields[fname] = val

            parsed.append((etype, key, fields))
        return parsed

    def _add_imported_item_preserving_annotations(self, item: ReferenceItem) -> ReferenceItem:
        """
        Safely adds an imported reference without ever silently wiping user annotations
        (`notes`, `tags`, `pdf_path`).
        - If `citekey` collides with the SAME work (matching non-empty DOI or normalized title),
          updates bibliographic fields while preserving existing `notes`, `tags`, `pdf_path`.
        - If `citekey` collides with a DIFFERENT work, allocates a unique citekey via
          `_make_unique_citekey()` so both records coexist losslessly.
        """
        existing = self.get(item.citekey)
        if existing is None:
            self.add(item)
            return item

        ex_doi = self._clean_doi(existing.doi).lower()
        in_doi = self._clean_doi(item.doi).lower()
        ex_title = re.sub(r"[^a-z0-9]+", "", _strip_bibtex_braces(existing.title).lower())
        in_title = re.sub(r"[^a-z0-9]+", "", _strip_bibtex_braces(item.title).lower())

        same_work = (bool(ex_doi) and ex_doi == in_doi) or (bool(ex_title) and ex_title == in_title)
        if same_work:
            merged_tags = list(dict.fromkeys(list(existing.tags) + list(item.tags)))
            merged_collections = list(dict.fromkeys(list(existing.collections) + list(item.collections)))
            merged_highlights = self._merge_highlight_lists(existing.highlights, item.highlights, item.citekey)
            item.tags = merged_tags
            item.collections = merged_collections
            item.highlights = merged_highlights
            item.notes = existing.notes or item.notes
            item.pdf_path = existing.pdf_path or item.pdf_path
            if not item.abstract and existing.abstract:
                item.abstract = existing.abstract
            self.add(item)
            return item

        item.citekey = self._make_unique_citekey(item.citekey)
        self.add(item)
        return item

    def import_bibtex(self, filepath_or_content: str):
        """Imports BibTeX file or raw string content without overwriting existing user annotations."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        content = (content or "").lstrip("\ufeff")

        try:
            # Prefer pybtex for full LaTeX accent/person parsing; fall back transparently if absent or non-strict
            from pybtex.database import parse_string
            bib_data = parse_string(content, "bibtex")
            for key, entry in bib_data.entries.items():
                fields = entry.fields
                authors = [_strip_bibtex_braces(str(person)) for person in entry.persons.get("author", [])]
                editors = [_strip_bibtex_braces(str(person)) for person in entry.persons.get("editor", [])]
                self._add_imported_item_preserving_annotations(ReferenceItem(
                    citekey=key,
                    entry_type=_normalize_bibtex_entry_type(entry.type),
                    title=fields.get("title", ""),
                    authors=authors,
                    editors=editors,
                    year=fields.get("year", fields.get("date", "")),
                    journal=fields.get("journal", fields.get("journaltitle", "")),
                    booktitle=fields.get("booktitle", ""),
                    publisher=fields.get("publisher", ""),
                    volume=fields.get("volume", ""),
                    number=fields.get("number", ""),
                    pages=fields.get("pages", ""),
                    doi=fields.get("doi", ""),
                    url=fields.get("url", ""),
                    abstract=fields.get("abstract", ""),
                ))
            return
        except Exception as exc:
            log_suppressed(logger, "pybtex parse unavailable or failed; using pure-Python BibTeX parser", exc)

        for etype, key, fields in self._parse_bibtex_fallback(content):
            authors = _split_bibtex_authors(fields.get("author", ""))
            editors = _split_bibtex_authors(fields.get("editor", ""))
            self._add_imported_item_preserving_annotations(ReferenceItem(
                citekey=key,
                entry_type=_normalize_bibtex_entry_type(etype),
                title=fields.get("title", ""),
                authors=authors,
                editors=editors,
                year=fields.get("year", fields.get("date", "")),
                journal=fields.get("journal", fields.get("journaltitle", "")),
                booktitle=fields.get("booktitle", ""),
                publisher=fields.get("publisher", ""),
                volume=fields.get("volume", ""),
                number=fields.get("number", ""),
                pages=fields.get("pages", ""),
                doi=fields.get("doi", ""),
                url=fields.get("url", ""),
                abstract=fields.get("abstract", ""),
            ))

    def import_ris(self, filepath_or_content: str) -> int:
        """
        Imports RIS reference files exported by Zotero, Mendeley, or EndNote.
        Handles UTF-8 BOM, multi-line continuation lines (AB/TI/etc.), accurate
        RIS type mapping (JOUR/CONF/THES/RPRT/BOOK/CHAP/etc.), and separates
        `A2`/`ED` editors from `authors`.
        """
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        # Strip UTF-8 BOM and normalize line endings
        content = (content or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

        records = re.split(r"(?m)^[ \t]*ER  -.*$", content)
        count = 0
        tag_line_re = re.compile(r"^([A-Z0-9]{2})  -\s?(.*)$")

        for rec in records:
            if not rec.strip():
                continue
            fields: Dict[str, str] = {}
            authors: List[str] = []
            editors: List[str] = []
            tags: List[str] = []
            last_target: Optional[Tuple[str, Any]] = None

            for raw_line in rec.splitlines():
                line = raw_line.lstrip("\ufeff")
                stripped = line.strip()
                if not stripped:
                    continue
                m_tag = tag_line_re.match(stripped)
                if m_tag:
                    tag = m_tag.group(1)
                    val = m_tag.group(2).strip()
                    if tag in {"AU", "A1"}:
                        if val:
                            authors.append(val)
                            last_target = ("list", authors)
                    elif tag in {"A2", "ED", "A3", "A4"}:
                        if val:
                            editors.append(val)
                            last_target = ("list", editors)
                    elif tag == "KW":
                        if val:
                            tags.append(val)
                            last_target = ("list", tags)
                    else:
                        if tag not in fields:
                            fields[tag] = val
                        elif tag in {"AB", "N2", "TI", "T1"} and val:
                            fields[tag] = (fields[tag] + " " + val).strip()
                        last_target = ("field", tag)
                elif last_target is not None:
                    # Multi-line continuation for previous RIS tag (e.g. wrapped AB or TI)
                    kind, ref_obj = last_target
                    if kind == "field":
                        prev_val = fields.get(ref_obj, "")
                        fields[ref_obj] = f"{prev_val} {stripped}".strip() if prev_val else stripped
                    elif kind == "list" and ref_obj:
                        ref_obj[-1] = f"{ref_obj[-1]} {stripped}".strip()

            title = fields.get("TI") or fields.get("T1", "")
            if not title and not authors and not editors:
                continue

            year = fields.get("PY") or fields.get("Y1") or fields.get("DA", "")
            m_year = re.search(r'\b(19\d\d|20\d\d)\b', year)
            year_clean = m_year.group(1) if m_year else year

            lead_name = authors[0] if authors else (editors[0] if editors else "item")
            first_author = re.sub(r'[^a-zA-Z]', '', lead_name.split(",")[0]).lower() or "item"
            base_key = f"{first_author}{year_clean}" if year_clean else f"{first_author}_{count + 1}"
            citekey = self._make_unique_citekey(base_key)

            ris_ty = fields.get("TY", "").strip().upper()
            entry_type = _RIS_TYPE_MAP.get(ris_ty, "misc")
            if entry_type in ("inproceedings", "incollection"):
                booktitle = fields.get("T2") or fields.get("BT") or fields.get("JO") or ""
                journal = ""
            else:
                journal = fields.get("JO") or fields.get("JF") or fields.get("T2", "")
                booktitle = fields.get("BT", "")

            pages = f"{fields.get('SP', '')}-{fields.get('EP', '')}".strip("-")
            item = ReferenceItem(
                citekey=citekey,
                entry_type=entry_type,
                title=title,
                authors=authors,
                editors=editors,
                year=year_clean,
                journal=journal,
                booktitle=booktitle,
                publisher=fields.get("PB", ""),
                volume=fields.get("VL", ""),
                number=fields.get("IS", ""),
                pages=pages,
                doi=fields.get("DO", ""),
                url=fields.get("UR", ""),
                abstract=fields.get("AB") or fields.get("N2", ""),
                tags=tags,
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

            editors = []
            for editor in entry.get("editor", []):
                if isinstance(editor, dict):
                    given = editor.get("given", "")
                    family = editor.get("family", "")
                    if family and given:
                        editors.append(f"{family}, {given}")
                    elif family:
                        editors.append(family)
                    elif editor.get("literal"):
                        editors.append(editor["literal"])
                elif isinstance(editor, str):
                    editors.append(editor)

            year = ""
            issued = entry.get("issued", {})
            if isinstance(issued, dict):
                date_parts = issued.get("date-parts", [[]])
                if date_parts and date_parts[0]:
                    year = str(date_parts[0][0])
                elif issued.get("raw"):
                    year = str(issued.get("raw"))
            elif isinstance(issued, (str, int)):
                year = str(issued)

            raw_id = str(entry.get("id", "")).strip()
            if not raw_id:
                first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower() or "item"
                raw_id = f"{first_author}{year}" if year else f"{first_author}_{count + 1}"

            # Always disambiguate collisions so existing references are never silently overwritten
            citekey = self._make_unique_citekey(raw_id)
            norm_type = _normalize_bibtex_entry_type(str(entry.get("type", "article")))
            container = str(entry.get("container-title", ""))
            if norm_type in ("inproceedings", "incollection", "inbook"):
                journal = ""
                booktitle = container
            else:
                journal = container
                booktitle = ""

            item = ReferenceItem(
                citekey=citekey,
                entry_type=norm_type,
                title=str(entry.get("title", "")),
                authors=authors,
                editors=editors,
                year=year,
                journal=journal,
                booktitle=booktitle,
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

    @staticmethod
    def _open_sqlite_ro_snapshot(sqlite_path: str):
        """
        Safely copies a potentially locked live Zotero/Mendeley SQLite database
        (plus any sibling ``-wal`` / ``-shm`` files) into a private 0o700 temp
        directory and opens the snapshot strictly read-only. Detects SQLCipher
        encrypted headers cleanly before opening.
        """
        import contextlib
        import shutil
        import sqlite3
        import pathlib
        import tempfile

        @contextlib.contextmanager
        def _ctx():
            abs_src = os.path.abspath(sqlite_path)
            with open(abs_src, "rb") as fh:
                hdr = fh.read(16)
            if hdr and hdr != b"SQLite format 3\x00":
                raise ValueError(
                    f"Database {os.path.basename(abs_src)!r} is not a plaintext SQLite 3 database "
                    "(may be SQLCipher-encrypted Mendeley Desktop v1.19+); export to BibTeX/RIS instead."
                )

            tmp_dir = tempfile.mkdtemp(prefix="mw_ref_sqlite_")
            try:
                try:
                    os.chmod(tmp_dir, 0o700)
                except OSError as ch_exc:
                    log_suppressed(logger, "Could not chmod temp SQLite snapshot dir", ch_exc)
                dst_db = os.path.join(tmp_dir, "snapshot.sqlite")
                shutil.copyfile(abs_src, dst_db)
                for suffix in ("-wal", "-shm"):
                    sidecar = abs_src + suffix
                    if os.path.isfile(sidecar):
                        try:
                            shutil.copyfile(sidecar, dst_db + suffix)
                        except OSError as sc_exc:
                            log_suppressed(logger, f"Optional SQLite {suffix} copy skipped", sc_exc)
                uri = pathlib.Path(dst_db).as_uri() + "?mode=ro"
                conn = sqlite3.connect(uri, uri=True, timeout=2.0)
                try:
                    yield conn
                finally:
                    conn.close()
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        return _ctx()

    @staticmethod
    def _resolve_zotero_pdf_attachment(zotero_dir: str, att_key: str, raw_path: str) -> str:
        """
        Safely resolves a Zotero ``storage:<filename>`` PDF attachment inside
        ``<zotero_dir>/storage/<att_key>/<filename>`` using strict ``os.path.realpath``
        containment to prevent LFI / path traversal / symlink escape attacks.
        """
        if not raw_path or not att_key or not zotero_dir:
            return ""
        path_str = str(raw_path).strip()
        if not path_str.lower().startswith("storage:"):
            return ""
        rel_name = path_str[len("storage:"):].strip()
        if not rel_name or "\x00" in rel_name or "\x00" in att_key:
            return ""
        if "/" in att_key or "\\" in att_key or att_key in (".", "..") or ".." in att_key:
            return ""
        norm_rel = rel_name.replace("\\", "/")
        if norm_rel.startswith("/") or any(part in ("", ".", "..") for part in norm_rel.split("/")):
            return ""
        if not norm_rel.lower().endswith(".pdf"):
            return ""

        storage_root = os.path.realpath(os.path.join(zotero_dir, "storage"))
        if not os.path.isdir(storage_root):
            return ""
        candidate = os.path.realpath(os.path.join(storage_root, att_key, *norm_rel.split("/")))
        try:
            if os.path.commonpath([storage_root, candidate]) != storage_root or candidate == storage_root:
                return ""
        except ValueError as exc:
            log_suppressed(logger, f"Blocked Zotero attachment outside storage root: {raw_path!r}", exc)
            return ""
        if not os.path.isfile(candidate):
            return ""
        return candidate

    def import_zotero_sqlite(self, sqlite_path: str) -> int:
        """
        Directly imports libraries from a local Zotero SQLite database strictly in
        read-only mode (`?mode=ro` / `?mode=ro&immutable=1`), excluding `deletedItems`,
        and importing nested `collections` + `collectionItems`, `tags` + `itemTags`,
        and safely contained `itemAttachments` local PDFs.
        """
        if not os.path.isfile(sqlite_path):
            return 0
        zotero_dir = os.path.dirname(os.path.abspath(sqlite_path))
        count = 0
        try:
            with self._open_sqlite_ro_snapshot(sqlite_path) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = {row[0] for row in cursor.fetchall()}
                if "items" not in tables:
                    return 0

                # 1. Import nested Zotero collections (if table exists)
                zot_col_to_cid: Dict[int, str] = {}
                if "collections" in tables:
                    del_col_clause = (
                        "WHERE collectionID NOT IN (SELECT collectionID FROM deletedCollections)"
                        if "deletedCollections" in tables else ""
                    )
                    cursor.execute(f"""
                        SELECT collectionID, collectionName, parentCollectionID
                        FROM collections
                        {del_col_clause}
                    """)
                    raw_cols = cursor.fetchall()
                    pending = {
                        int(cid): (str(cname or "").strip(), int(pid) if pid is not None else None)
                        for cid, cname, pid in raw_cols
                        if str(cname or "").strip()
                    }
                    # Resolve parent collections before children (handles arbitrary row order safely)
                    progressed = True
                    while pending and progressed:
                        progressed = False
                        for z_cid in list(pending.keys()):
                            cname, z_pid = pending[z_cid]
                            if z_pid is None or z_pid in zot_col_to_cid or z_pid not in pending:
                                parent_local_id = zot_col_to_cid.get(z_pid) if z_pid is not None else None
                                # Reuse existing collection with same (name, parent_id) to stay idempotent
                                existing_cid = None
                                for ex_cid, ex_node in self.collections_tree.items():
                                    if ex_node.name == cname and ex_node.parent_id == parent_local_id:
                                        existing_cid = ex_cid
                                        break
                                if existing_cid is not None:
                                    zot_col_to_cid[z_cid] = existing_cid
                                else:
                                    created = self.create_collection(cname, parent_id=parent_local_id)
                                    zot_col_to_cid[z_cid] = created.id
                                pending.pop(z_cid)
                                progressed = True

                # Preload collection membership map: itemID -> [local_cid, ...]
                item_to_cids: Dict[int, List[str]] = {}
                if "collectionItems" in tables and zot_col_to_cid:
                    cursor.execute("SELECT collectionID, itemID FROM collectionItems")
                    for z_cid, z_iid in cursor.fetchall():
                        local_cid = zot_col_to_cid.get(int(z_cid))
                        if local_cid:
                            item_to_cids.setdefault(int(z_iid), []).append(local_cid)

                # Preload item tags map: itemID -> [tag_name, ...]
                item_to_tags: Dict[int, List[str]] = {}
                if "tags" in tables and "itemTags" in tables:
                    cursor.execute("""
                        SELECT it.itemID, t.name
                        FROM itemTags it
                        JOIN tags t ON it.tagID = t.tagID
                    """)
                    for z_iid, tag_name in cursor.fetchall():
                        t_clean = str(tag_name or "").strip()
                        if t_clean:
                            bucket = item_to_tags.setdefault(int(z_iid), [])
                            if t_clean not in bucket:
                                bucket.append(t_clean)

                # Preload local PDF attachments map: parentItemID -> resolved local PDF path
                item_to_pdf: Dict[int, str] = {}
                if "itemAttachments" in tables:
                    del_att_clause = (
                        "AND ia.itemID NOT IN (SELECT itemID FROM deletedItems)"
                        if "deletedItems" in tables else ""
                    )
                    cursor.execute(f"""
                        SELECT ia.parentItemID, att_i.key, ia.contentType, ia.path
                        FROM itemAttachments ia
                        JOIN items att_i ON ia.itemID = att_i.itemID
                        WHERE ia.parentItemID IS NOT NULL
                        {del_att_clause}
                    """)
                    for parent_iid, att_key, content_type, raw_path in cursor.fetchall():
                        if parent_iid is None or int(parent_iid) in item_to_pdf:
                            continue
                        ct_low = str(content_type or "").lower()
                        rp_str = str(raw_path or "")
                        if ("pdf" not in ct_low) and (not rp_str.lower().endswith(".pdf")):
                            continue
                        resolved = self._resolve_zotero_pdf_attachment(zotero_dir, str(att_key or ""), rp_str)
                        if resolved:
                            item_to_pdf[int(parent_iid)] = resolved

                # Detect Zotero creator schema once (supports Zotero 5/6/7/8 `creators` AND legacy v4 `creatorData`)
                creator_query_mode = "none"
                creator_has_field_mode = False
                has_creator_types = False
                if "itemCreators" in tables:
                    cursor.execute("PRAGMA table_info(itemCreators)")
                    ic_cols = {row[1] for row in cursor.fetchall()}
                    has_creator_types = "creatorTypes" in tables and "creatorTypeID" in ic_cols
                    if "creators" in tables:
                        cursor.execute("PRAGMA table_info(creators)")
                        cr_cols = {row[1] for row in cursor.fetchall()}
                        if {"lastName", "firstName"}.issubset(cr_cols):
                            creator_query_mode = "zotero_v5_v8"
                            creator_has_field_mode = "fieldMode" in cr_cols
                        elif "creatorDataID" in cr_cols and "creatorData" in tables:
                            creator_query_mode = "zotero_v4_join"
                            cursor.execute("PRAGMA table_info(creatorData)")
                            cd_cols = {row[1] for row in cursor.fetchall()}
                            creator_has_field_mode = "fieldMode" in cd_cols
                    if creator_query_mode == "none" and "creatorData" in tables:
                        creator_query_mode = "legacy_creatordata"
                        cursor.execute("PRAGMA table_info(creatorData)")
                        cd_cols = {row[1] for row in cursor.fetchall()}
                        creator_has_field_mode = "fieldMode" in cd_cols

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

                    authors: List[str] = []
                    editors: List[str] = []
                    if creator_query_mode != "none":
                        fm_expr = "c.fieldMode" if creator_has_field_mode else "0"
                        ct_expr = "ct.creatorType" if has_creator_types else "'author'"
                        ct_join = "LEFT JOIN creatorTypes ct ON ic.creatorTypeID = ct.creatorTypeID" if has_creator_types else ""
                        if creator_query_mode == "zotero_v5_v8":
                            from_join = f"FROM itemCreators ic JOIN creators c ON ic.creatorID = c.creatorID {ct_join}"
                        elif creator_query_mode == "zotero_v4_join":
                            from_join = (
                                "FROM itemCreators ic JOIN creators cr ON ic.creatorID = cr.creatorID "
                                f"JOIN creatorData c ON cr.creatorDataID = c.creatorDataID {ct_join}"
                            )
                        else:
                            from_join = f"FROM itemCreators ic JOIN creatorData c ON ic.creatorID = c.creatorID {ct_join}"

                        cursor.execute(
                            f"SELECT c.lastName, c.firstName, {fm_expr}, {ct_expr} "
                            f"{from_join} WHERE ic.itemID = ? ORDER BY ic.orderIndex",
                            (item_id,),
                        )
                        for last, first, field_mode, ctype in cursor.fetchall():
                            last_s = str(last or "").strip()
                            first_s = str(first or "").strip()
                            if field_mode == 1 or str(field_mode) == "1":
                                name = last_s or first_s
                            else:
                                name = f"{last_s}, {first_s}" if (last_s and first_s) else (last_s or first_s)
                            if not name:
                                continue
                            ct_low = str(ctype or "author").strip().lower()
                            if ct_low in ("editor", "serieseditor"):
                                editors.append(name)
                            elif ct_low in ("translator", "contributor", "reviewedauthor", "recipient", "interviewer"):
                                continue
                            else:
                                authors.append(name)

                    title = fields_dict.get("title", "")
                    if not title and not authors and not editors:
                        continue

                    year_raw = str(fields_dict.get("date", "") or "")
                    m_year = re.search(r'\b([12]\d{3})\b', year_raw)
                    year = m_year.group(1) if m_year else year_raw

                    base_key = fields_dict.get("citationKey", "")
                    if not base_key and fields_dict.get("extra"):
                        m_bbt = re.search(
                            r"(?im)^\s*Citation\s+Key\s*:\s*([A-Za-z0-9_.:/\-]+)\s*$",
                            str(fields_dict.get("extra") or ""),
                        )
                        if m_bbt:
                            base_key = m_bbt.group(1)
                    if not base_key:
                        lead = authors[0] if authors else (editors[0] if editors else "zotero")
                        first_author = re.sub(r'[^a-zA-Z]', '', lead.split(",")[0]).lower() or "zotero"
                        base_key = f"{first_author}{year}" if year else f"{first_author}_{item_key}"

                    citekey = self._make_unique_citekey(base_key)

                    booktitle = (
                        fields_dict.get("bookTitle")
                        or fields_dict.get("proceedingsTitle")
                        or fields_dict.get("conferenceName")
                        or ""
                    )
                    publisher = (
                        fields_dict.get("publisher")
                        or fields_dict.get("institution")
                        or fields_dict.get("university")
                        or ""
                    )

                    iid_int = int(item_id)
                    ref_item = ReferenceItem(
                        citekey=citekey,
                        entry_type=_normalize_bibtex_entry_type(type_name),
                        title=title,
                        authors=authors,
                        editors=editors,
                        year=year,
                        journal=fields_dict.get("publicationTitle", ""),
                        booktitle=booktitle,
                        publisher=publisher,
                        volume=fields_dict.get("volume", ""),
                        number=fields_dict.get("issue", ""),
                        pages=fields_dict.get("pages", ""),
                        doi=fields_dict.get("DOI", ""),
                        url=fields_dict.get("url", ""),
                        abstract=fields_dict.get("abstractNote", ""),
                        tags=item_to_tags.get(iid_int, []),
                        pdf_path=item_to_pdf.get(iid_int, ""),
                    )
                    self.add(ref_item)
                    for cid in item_to_cids.get(iid_int, []):
                        self.assign_to_collection(ref_item.citekey, cid)
                    count += 1
        except Exception as exc:
            logger.warning("Zotero SQLite import encountered error: %s", exc)
        return count

    def import_mendeley_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Mendeley Desktop sqlite database via read-only snapshot."""
        if not os.path.isfile(sqlite_path):
            return 0
        count = 0
        try:
            with self._open_sqlite_ro_snapshot(sqlite_path) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                tables = {row[0] for row in cursor.fetchall()}
                if "Documents" not in tables:
                    return 0

                cursor.execute("PRAGMA table_info(Documents)")
                doc_cols = {row[1] for row in cursor.fetchall()}
                wanted = [
                    "id", "title", "type", "publication", "year", "volume",
                    "issue", "pages", "doi", "url", "abstract", "citationKey",
                ]
                select_exprs = [c if c in doc_cols else f"NULL AS {c}" for c in wanted]
                where_clause = (
                    "WHERE COALESCE(LOWER(CAST(deletionPending AS TEXT)), '0') NOT IN ('1', 'true')"
                    if "deletionPending" in doc_cols
                    else ""
                )
                cursor.execute(f"SELECT {', '.join(select_exprs)} FROM Documents {where_clause}")
                docs = cursor.fetchall()

                contrib_order = "rowid"
                if "DocumentContributors" in tables:
                    cursor.execute("PRAGMA table_info(DocumentContributors)")
                    contrib_cols = {row[1] for row in cursor.fetchall()}
                    if "id" in contrib_cols:
                        contrib_order = "id"

                for doc in docs:
                    doc_id, title, dtype, pub, year, vol, iss, pgs, doi, url, abs_txt, raw_key = doc
                    authors = []
                    if "DocumentContributors" in tables:
                        cursor.execute(f"""
                            SELECT lastName, firstNames
                            FROM DocumentContributors
                            WHERE documentId = ?
                            ORDER BY {contrib_order}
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
                        entry_type=_normalize_bibtex_entry_type(dtype or "article"),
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

    def _resolve_citation_number(
        self,
        citekey: str,
        *,
        citation_order: Optional[Sequence[str]] = None,
        number: Optional[int] = None,
    ) -> int:
        """Assigns a deterministic 1-based sequential citation number for IEEE/Nature/Vancouver."""
        if number is not None and int(number) >= 1:
            return int(number)
        if citation_order is not None:
            ordered = list(dict.fromkeys(citation_order))
            if citekey in ordered:
                return ordered.index(citekey) + 1
            return len(ordered) + 1
        keys = list(self.references.keys())
        if citekey in keys:
            return keys.index(citekey) + 1
        return 1

    def format_citation(
        self,
        citekey: str,
        style: str = "apa",
        *,
        citation_order: Optional[Sequence[str]] = None,
        number: Optional[int] = None,
    ) -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[@{citekey}]"

        surnames = [self._author_surname(a) for a in ref.authors if a and a.strip()]
        if not surnames and ref.editors:
            surnames = [self._author_surname(e) for e in ref.editors if e and e.strip()]
        first_author = surnames[0] if surnames else "Anonymous"
        n_auth = len(surnames)
        year = ref.year or "n.d."
        s = (style or "apa").strip().lower()

        if s == "apa":
            if n_auth > 2:
                return f"({first_author} et al., {year})"
            if n_auth == 2:
                return f"({first_author} & {surnames[1]}, {year})"
            return f"({first_author}, {year})"
        elif s in ("ieee", "nature", "vancouver"):
            num = self._resolve_citation_number(citekey, citation_order=citation_order, number=number)
            return f"[{num}]"
        elif s in ("chicago", "chicago-author-date"):
            if n_auth > 2:
                return f"({first_author} et al. {year})"
            if n_auth == 2:
                return f"({first_author} and {surnames[1]} {year})"
            return f"({first_author} {year})"
        elif s == "harvard":
            if n_auth > 2:
                return f"({first_author} et al., {year})"
            if n_auth == 2:
                return f"({first_author} and {surnames[1]}, {year})"
            return f"({first_author}, {year})"
        elif s == "mla":
            if n_auth > 2:
                return f"({first_author} et al.)"
            if n_auth == 2:
                return f"({first_author} and {surnames[1]})"
            return f"({first_author})"
        return f"[@{citekey}]"

    def format_bibliography_entry(
        self,
        citekey: str,
        style: str = "apa",
        *,
        number: Optional[int] = None,
        citation_order: Optional[Sequence[str]] = None,
    ) -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[{citekey}] (Reference missing)"

        clean_authors = [_strip_bibtex_braces(a) for a in ref.authors if a and a.strip()]
        if not clean_authors and ref.editors:
            clean_authors = [_strip_bibtex_braces(e) for e in ref.editors if e and e.strip()]
        authors_comma = ", ".join(clean_authors) if clean_authors else "Unknown Author"
        authors_apa = self._format_authors_apa(clean_authors)
        authors_ieee = self._format_authors_ieee(clean_authors)
        year = _strip_bibtex_braces(ref.year) or "n.d."
        title = _strip_bibtex_braces(ref.title)
        title_clean = title.rstrip(".")
        journal = _strip_bibtex_braces(ref.journal or ref.booktitle or ref.publisher)
        pages = f", pp. {ref.pages}" if ref.pages else ""
        doi_url = self._format_doi_url(ref.doi)
        bare_doi = self._clean_doi(ref.doi)
        clean_url = (ref.url or "").strip()
        # Avoid duplicating the DOI URL when url is identical to doi_url
        url_fallback = clean_url if (clean_url and not doi_url) else ""
        access_suffix = f" {doi_url}" if doi_url else (f" {url_fallback}" if url_fallback else "")

        s = (style or "apa").strip().lower()
        if s == "apa":
            is_book = _normalize_bibtex_entry_type(ref.entry_type) in ("book", "inbook", "phdthesis", "mastersthesis")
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
            out += access_suffix
            return out

        elif s == "ieee":
            num = self._resolve_citation_number(citekey, citation_order=citation_order, number=number)
            out = f'[{num}] {authors_ieee}, "{title_clean},"'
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
            elif url_fallback:
                out += f" Available: {url_fallback}."
            return out

        elif s in ("chicago", "chicago-author-date"):
            out = f'{authors_comma.rstrip(".")}. {year}. "{title_clean}."'
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f" {ref.volume}"
                    if ref.number:
                        out += f" ({ref.number})"
                if ref.pages:
                    out += f": {ref.pages}"
                out += "."
            out += access_suffix
            return out

        elif s == "harvard":
            out = f"{authors_comma} ({year}) '{title_clean}'"
            if journal:
                out += f", *{journal}*"
                if ref.volume:
                    out += f", {ref.volume}"
                    if ref.number:
                        out += f"({ref.number})"
                if ref.pages:
                    out += f", pp. {ref.pages}"
            elif ref.pages:
                out += f", pp. {ref.pages}"
            out += "."
            if doi_url:
                out += f" {doi_url}"
            elif url_fallback:
                out += f" Available at: {url_fallback}"
            return out

        elif s == "nature":
            num = self._resolve_citation_number(citekey, citation_order=citation_order, number=number)
            out = f"{num}. {authors_comma.rstrip('.')}. {title_clean}."
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f" **{ref.volume}**"
                if ref.pages:
                    out += f", {ref.pages}"
            elif ref.volume:
                out += f" **{ref.volume}**"
                if ref.pages:
                    out += f", {ref.pages}"
            out += f" ({year})."
            out += access_suffix
            return out

        elif s == "vancouver":
            num = self._resolve_citation_number(citekey, citation_order=citation_order, number=number)
            out = f"{num}. {authors_comma.rstrip('.')}. {title_clean}."
            if journal:
                out += f" {journal.rstrip('.')}."
            out += f" {year}"
            if ref.volume:
                out += f";{ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f":{ref.pages}"
            out += "."
            if bare_doi:
                out += f" doi:{bare_doi}"
            elif url_fallback:
                out += f" Available from: {url_fallback}"
            return out

        elif s == "mla":
            out = f'{authors_comma.rstrip(".")}. "{title_clean}."'
            meta_parts: List[str] = []
            if journal:
                meta_parts.append(f"*{journal}*")
            if ref.volume:
                meta_parts.append(f"vol. {ref.volume}")
            if ref.number:
                meta_parts.append(f"no. {ref.number}")
            meta_parts.append(year)
            if ref.pages:
                meta_parts.append(f"pp. {ref.pages}")
            out += " " + ", ".join(meta_parts) + "."
            out += access_suffix
            return out

        venue_str = f" *{journal}*." if journal else ""
        return f"- **{authors_comma}** ({year}). {title_clean}.{venue_str}{access_suffix}"

    def generate_bibliography(self, citekeys: List[str], style: str = "apa") -> str:
        """
        Generates a formatted bibliography.
        Author-date styles (APA, Harvard, Chicago, MLA) are sorted alphabetically by
        first-author surname, then year, then title.
        Numbered styles (IEEE, Vancouver, Nature) preserve citation appearance order
        and assign sequential 1-based numbers (`[1] ...`, `1. ...`).
        """
        s = (style or "apa").strip().lower()
        # Preserve first-appearance order while deduplicating for numbered styles (IEEE/Vancouver/Nature)
        unique_keys = list(dict.fromkeys(citekeys))

        if s in ("ieee", "vancouver", "nature"):
            ordered_keys = unique_keys
            entries = [
                self.format_bibliography_entry(k, style, number=idx, citation_order=ordered_keys)
                for idx, k in enumerate(ordered_keys, start=1)
            ]
        else:
            def _author_sort_key(k: str):
                ref = self.get(k)
                if not ref:
                    return ("zzzz", "", "", k.lower())
                surname = self._author_surname(ref.authors[0]).lower() if ref.authors else "zzzz"
                return (surname, ref.year or "", _strip_bibtex_braces(ref.title or "").lower(), k.lower())

            ordered_keys = sorted(unique_keys, key=_author_sort_key)
            entries = [self.format_bibliography_entry(k, style) for k in ordered_keys]

        return "\n\n".join(entries)

    def _collections_filepath(self) -> Optional[str]:
        if not self.filepath:
            return None
        stem, _ext = os.path.splitext(self.filepath)
        return f"{stem}_collections.json"

    def save(self):
        if not self.filepath:
            return
        data = {k: v.to_dict() for k, v in self.references.items()}
        atomic_write(self.filepath, json.dumps(data, indent=2))
        col_path = self._collections_filepath()
        if col_path and (self.collections_tree or os.path.exists(col_path)):
            col_payload = {
                "version": 1,
                "collections": {cid: node.to_dict() for cid, node in self.collections_tree.items()},
            }
            atomic_write(col_path, json.dumps(col_payload, indent=2))

    def load(self):
        self.references = {}
        self.collections_tree = {}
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
                self.references = {k: ReferenceItem.from_dict(v) for k, v in data.items() if isinstance(v, dict)}
            self._build_index()
        except Exception as exc:
            logger.warning("Failed to load references from %s: %s", self.filepath, exc)
            self._build_index()

        col_path = self._collections_filepath()
        if col_path and os.path.isfile(col_path) and os.path.getsize(col_path) > 0:
            try:
                with open(col_path, "r", encoding="utf-8") as cf:
                    raw_col = json.load(cf)
                cols_map = raw_col.get("collections", {}) if isinstance(raw_col, dict) else {}
                if isinstance(cols_map, dict):
                    for cid, cdict in cols_map.items():
                        if isinstance(cdict, dict):
                            node = CollectionNode.from_dict(cdict)
                            if not node.id:
                                node.id = str(cid)
                            self.collections_tree[node.id] = node
                    # Reconcile parent -> children and item_keys <-> ref.collections links
                    for cid, node in self.collections_tree.items():
                        node.children = [c for c in node.children if c in self.collections_tree]
                        node.item_keys = [k for k in node.item_keys if k in self.references]
                        if node.parent_id and node.parent_id in self.collections_tree:
                            p_children = self.collections_tree[node.parent_id].children
                            if cid not in p_children:
                                p_children.append(cid)
                        elif node.parent_id and node.parent_id not in self.collections_tree:
                            node.parent_id = None
                    for key, ref in self.references.items():
                        for cid in list(ref.collections):
                            if cid in self.collections_tree and key not in self.collections_tree[cid].item_keys:
                                self.collections_tree[cid].item_keys.append(key)
                    for cid, node in self.collections_tree.items():
                        for key in node.item_keys:
                            ref = self.references.get(key)
                            if ref is not None and cid not in ref.collections:
                                ref.collections.append(cid)
            except Exception as exc:
                logger.warning("Failed to load reference collections from %s: %s", col_path, exc)

    # ------------------------------------------------------------------
    # Mendeley BibTeX Cleaner, Duplicate Finder/Merger & RIS/CSL Exports
    # ------------------------------------------------------------------

    @staticmethod
    def clean_mendeley_bibtex(raw_bib: str) -> Tuple[str, Dict[str, int]]:
        """Repairs Mendeley BibTeX export corruptions and returns `(cleaned_bib, repair_counts)`."""
        return clean_mendeley_bibtex(raw_bib)

    def import_mendeley_bibtex(self, filepath_or_content: str) -> Tuple[int, Dict[str, int]]:
        """
        Cleans Mendeley BibTeX export corruptions automatically and imports the
        repaired entries into the library. Returns `(imported_count, repair_counts)`.
        """
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read()
        cleaned_bib, stats = clean_mendeley_bibtex(content)
        parsed = self._parse_bibtex_fallback(cleaned_bib)
        self.import_bibtex(cleaned_bib)
        return len(parsed), stats

    @staticmethod
    def _normalize_title_for_dedup(title: str) -> str:
        plain = _strip_bibtex_braces(title or "").lower()
        return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", plain)).strip()

    @staticmethod
    def _metadata_completeness_score(ref: ReferenceItem) -> int:
        score = 0
        for val in (
            ref.title, ref.year, ref.journal, ref.booktitle, ref.publisher,
            ref.volume, ref.number, ref.pages, ref.doi, ref.url, ref.abstract,
        ):
            if str(val or "").strip():
                score += 1
        if ref.authors:
            score += 2
        if ref.pdf_path:
            score += 3
        if ref.notes:
            score += 2
        if ref.highlights:
            score += 2
        if ref.tags:
            score += 1
        return score

    @staticmethod
    def _merge_highlight_lists(
        primary_hl: List[Dict[str, Any]],
        dup_hl: List[Dict[str, Any]],
        target_citekey: str,
    ) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen_ids: set = set()
        seen_sigs: set = set()
        for raw in list(primary_hl or []) + list(dup_hl or []):
            if not isinstance(raw, dict):
                continue
            hl = dict(raw)
            hl_id = str(hl.get("id") or "").strip()
            sig = (int(hl.get("page") or 1), str(hl.get("quote") or "").strip().lower())
            if (hl_id and hl_id in seen_ids) or (sig[1] and sig in seen_sigs):
                continue
            if hl_id:
                seen_ids.add(hl_id)
            if sig[1]:
                seen_sigs.add(sig)
            hl["citekey"] = target_citekey
            merged.append(hl)
        return merged

    def find_duplicates(self, title_threshold: float = 0.88) -> List[Dict[str, Any]]:
        """
        Clusters candidate duplicate references by:
          1. Exact normalized DOI match (`reason="exact_doi"`, `confidence=1.0`), OR
          2. High-similarity normalized title (`>= title_threshold`) + matching year
             (`reason="title_year_similarity"`).
        """
        keys = list(self.references.keys())
        n = len(keys)
        if n < 2:
            return []

        parent = list(range(n))

        def _find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: int, b: int) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        norm_dois = [self._clean_doi(self.references[k].doi).lower() for k in keys]
        norm_titles = [self._normalize_title_for_dedup(self.references[k].title) for k in keys]
        years = [str(self.references[k].year or "").strip() for k in keys]

        edge_info: Dict[Tuple[int, int], Tuple[str, float]] = {}

        # Fast O(N) pass for exact DOI collisions
        doi_buckets: Dict[str, List[int]] = {}
        for idx, d in enumerate(norm_dois):
            if d:
                doi_buckets.setdefault(d, []).append(idx)
        for bucket in doi_buckets.values():
            if len(bucket) > 1:
                head = bucket[0]
                for other in bucket[1:]:
                    _union(head, other)
                    edge_info[(min(head, other), max(head, other))] = ("exact_doi", 1.0)

        # Pairwise normalized title + matching year comparison (bucketed by year for speed)
        year_buckets: Dict[str, List[int]] = {}
        for idx, yr in enumerate(years):
            if yr and len(norm_titles[idx]) >= 6:
                year_buckets.setdefault(yr, []).append(idx)

        for bucket in year_buckets.values():
            blen = len(bucket)
            for bi in range(blen):
                idx_a = bucket[bi]
                ta = norm_titles[idx_a]
                for bj in range(bi + 1, blen):
                    idx_b = bucket[bj]
                    pair_key = (min(idx_a, idx_b), max(idx_a, idx_b))
                    if pair_key in edge_info:
                        continue
                    tb = norm_titles[idx_b]
                    sim = 1.0 if ta == tb else difflib.SequenceMatcher(None, ta, tb).ratio()
                    if sim >= title_threshold:
                        _union(idx_a, idx_b)
                        edge_info[pair_key] = ("title_year_similarity", round(float(sim), 4))

        clusters: Dict[int, List[int]] = {}
        for idx in range(n):
            root = _find(idx)
            clusters.setdefault(root, []).append(idx)

        groups: List[Dict[str, Any]] = []
        for member_idxs in clusters.values():
            if len(member_idxs) < 2:
                continue
            # Rank members by metadata completeness (tie-break by original insertion order)
            ranked = sorted(
                member_idxs,
                key=lambda idx: (-self._metadata_completeness_score(self.references[keys[idx]]), idx),
            )
            best_reason = "title_year_similarity"
            best_conf = 0.0
            member_set = set(member_idxs)
            for (ea, eb), (r_name, conf) in edge_info.items():
                if ea in member_set and eb in member_set:
                    if r_name == "exact_doi":
                        best_reason = "exact_doi"
                        best_conf = 1.0
                    elif best_reason != "exact_doi" and conf > best_conf:
                        best_conf = conf

            ordered_keys = [keys[idx] for idx in ranked]
            groups.append(
                {
                    "primary_key": ordered_keys[0],
                    "duplicate_keys": ordered_keys[1:],
                    "keys": ordered_keys,
                    "reason": best_reason,
                    "confidence": best_conf,
                }
            )
        return groups

    def merge_duplicates(self, primary_key: str, duplicate_keys: List[str]) -> Optional[ReferenceItem]:
        """
        Merges `duplicate_keys` into `primary_key`, filling missing metadata fields,
        unioning collections/tags/highlights, preserving `pdf_path` and `notes`,
        removing merged duplicates, and persisting atomically.
        """
        primary = self.get(primary_key)
        if primary is None:
            return None

        scalar_fields = (
            "title", "year", "journal", "booktitle", "publisher",
            "volume", "number", "pages", "doi", "url", "abstract", "pdf_path",
        )
        valid_dups = [k for k in duplicate_keys if k != primary_key and k in self.references]
        if not valid_dups:
            return primary

        for dup_key in valid_dups:
            dup = self.references[dup_key]
            if primary.entry_type == "misc" and dup.entry_type and dup.entry_type != "misc":
                primary.entry_type = dup.entry_type
            for fld in scalar_fields:
                if not str(getattr(primary, fld, "") or "").strip():
                    dup_val = str(getattr(dup, fld, "") or "").strip()
                    if dup_val:
                        setattr(primary, fld, dup_val)
            if not primary.authors and dup.authors:
                primary.authors = list(dup.authors)
            if not primary.editors and dup.editors:
                primary.editors = list(dup.editors)

            dup_notes = str(dup.notes or "").strip()
            if dup_notes:
                if not str(primary.notes or "").strip():
                    primary.notes = dup_notes
                elif dup_notes not in primary.notes:
                    primary.notes = f"{primary.notes.rstrip()}\n\n{dup_notes}"

            primary.tags = list(dict.fromkeys(list(primary.tags) + list(dup.tags)))
            primary.collections = list(dict.fromkeys(list(primary.collections) + list(dup.collections)))
            primary.highlights = self._merge_highlight_lists(primary.highlights, dup.highlights, primary_key)

            # Re-link collection nodes from dup_key -> primary_key before deleting dup_key
            for cid, node in self.collections_tree.items():
                if dup_key in node.item_keys or cid in dup.collections:
                    if primary_key not in node.item_keys:
                        node.item_keys.append(primary_key)
                    if cid not in primary.collections:
                        primary.collections.append(cid)

            self.remove(dup_key)

        for cid in primary.collections:
            node = self.collections_tree.get(cid)
            if node is not None and primary_key not in node.item_keys:
                node.item_keys.append(primary_key)

        self.add(primary)
        self.save()
        return primary

    def export_ris(
        self,
        keys: Optional[Sequence[str]] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """
        Exports references to standard RIS format (`TY`, `TI`, `AU`, `A2`, `JO`/`T2`,
        `PB`, `PY`, `VL`, `IS`, `SP`, `EP`, `DO`, `UR`, `AB`, `KW`, `ER`).
        Writes atomically when `output_path` is provided.
        """
        items = (
            list(self.references.values())
            if keys is None
            else [self.references[k] for k in keys if k in self.references]
        )

        def _ris_line(tag: str, val: str) -> str:
            clean = re.sub(r"[\r\n]+", " ", str(val or "")).strip()
            return f"{tag}  - {clean}"

        records: List[str] = []
        for ref in items:
            norm_type = _normalize_bibtex_entry_type(ref.entry_type)
            ris_ty = _BIBTEX_TO_RIS_TYPE.get(norm_type, "GEN")
            lines = [_ris_line("TY", ris_ty)]
            if ref.title:
                lines.append(_ris_line("TI", _strip_bibtex_braces(ref.title)))
            for author in ref.authors:
                if author and author.strip():
                    lines.append(_ris_line("AU", _strip_bibtex_braces(author)))
            for editor in ref.editors:
                if editor and editor.strip():
                    lines.append(_ris_line("A2", _strip_bibtex_braces(editor)))
            if ris_ty in ("CONF", "CHAP"):
                venue = ref.booktitle or ref.journal
                if venue:
                    lines.append(_ris_line("T2", _strip_bibtex_braces(venue)))
            else:
                if ref.journal:
                    lines.append(_ris_line("JO", _strip_bibtex_braces(ref.journal)))
                elif ref.booktitle:
                    lines.append(_ris_line("T2", _strip_bibtex_braces(ref.booktitle)))
            if ref.publisher:
                lines.append(_ris_line("PB", _strip_bibtex_braces(ref.publisher)))
            if ref.year:
                lines.append(_ris_line("PY", str(ref.year).strip()))
            if ref.volume:
                lines.append(_ris_line("VL", str(ref.volume).strip()))
            if ref.number:
                lines.append(_ris_line("IS", str(ref.number).strip()))
            if ref.pages:
                pg = str(ref.pages).strip()
                parts = re.split(r"\s*(?:--|\u2013|\u2014|-)\s*", pg, maxsplit=1)
                if parts and parts[0]:
                    lines.append(_ris_line("SP", parts[0]))
                if len(parts) > 1 and parts[1]:
                    lines.append(_ris_line("EP", parts[1]))
            bare_doi = self._clean_doi(ref.doi)
            if bare_doi:
                lines.append(_ris_line("DO", bare_doi))
            if ref.url:
                lines.append(_ris_line("UR", str(ref.url).strip()))
            if ref.abstract:
                lines.append(_ris_line("AB", _strip_bibtex_braces(ref.abstract)))
            for kw in ref.tags:
                if kw and str(kw).strip():
                    lines.append(_ris_line("KW", str(kw).strip()))
            lines.append("ER  -")
            records.append("\n".join(lines))

        content = "\n\n".join(records) + ("\n" if records else "")
        if output_path:
            atomic_write(output_path, content)
        return content

    @classmethod
    def _author_to_csl_object(cls, author: str) -> Dict[str, str]:
        clean = _strip_bibtex_braces(author or "").strip()
        if not clean:
            return {"literal": "Unknown"}
        if "," in clean:
            fam, giv = [p.strip() for p in clean.split(",", 1)]
            obj: Dict[str, str] = {"family": fam}
            if giv:
                obj["given"] = giv
            return obj
        parts = clean.split()
        if len(parts) == 1:
            return {"family": clean}
        lower_tokens = {p.lower().strip(".,;:") for p in parts}
        if len(parts) >= 3 and (
            bool(lower_tokens & _CORPORATE_AUTHOR_KEYWORDS)
            or bool(lower_tokens & {"of", "and", "for"})
        ):
            return {"literal": clean}
        return {"family": parts[-1], "given": " ".join(parts[:-1])}

    def export_csl_json(
        self,
        keys: Optional[Sequence[str]] = None,
        output_path: Optional[str] = None,
    ) -> str:
        """
        Exports references as a valid CSL-JSON array with `id`, `type`, `title`,
        `author` (`family`/`given` objects), `issued.date-parts`, `container-title`,
        `DOI`, `URL`, and `abstract`. Writes atomically when `output_path` is provided.
        """
        items = (
            list(self.references.values())
            if keys is None
            else [self.references[k] for k in keys if k in self.references]
        )

        csl_entries: List[Dict[str, Any]] = []
        for ref in items:
            norm_type = _normalize_bibtex_entry_type(ref.entry_type)
            entry: Dict[str, Any] = {
                "id": ref.citekey,
                "type": _BIBTEX_TO_CSL_TYPE.get(norm_type, "document"),
                "title": _strip_bibtex_braces(ref.title),
            }
            if ref.authors:
                entry["author"] = [self._author_to_csl_object(a) for a in ref.authors if a and a.strip()]
            if ref.editors:
                entry["editor"] = [self._author_to_csl_object(e) for e in ref.editors if e and e.strip()]
            if ref.year:
                m_yr = re.search(r"\b(\d{4})\b", str(ref.year))
                if m_yr:
                    entry["issued"] = {"date-parts": [[int(m_yr.group(1))]]}
                else:
                    entry["issued"] = {"raw": str(ref.year).strip()}
            container = _strip_bibtex_braces(ref.journal or ref.booktitle)
            if container:
                entry["container-title"] = container
            if ref.publisher:
                entry["publisher"] = _strip_bibtex_braces(ref.publisher)
            if ref.volume:
                entry["volume"] = str(ref.volume).strip()
            if ref.number:
                entry["issue"] = str(ref.number).strip()
            if ref.pages:
                entry["page"] = str(ref.pages).strip()
            bare_doi = self._clean_doi(ref.doi)
            if bare_doi:
                entry["DOI"] = bare_doi
            if ref.url:
                entry["URL"] = str(ref.url).strip()
            if ref.abstract:
                entry["abstract"] = _strip_bibtex_braces(ref.abstract)
            csl_entries.append(entry)

        content = json.dumps(csl_entries, indent=2, ensure_ascii=False)
        if output_path:
            atomic_write(output_path, content)
        return content

    def update_from_bibtex(self, old_citekey: Optional[str], raw_bibtex: str) -> Optional[ReferenceItem]:
        """Parses a raw BibTeX entry and updates/replaces the target reference in-place."""
        parsed = self._parse_bibtex_fallback(raw_bibtex or "")
        if not parsed:
            raise ValueError("Could not parse a valid BibTeX entry.")
        etype, new_key, fields = parsed[0]
        if not new_key:
            raise ValueError("BibTeX entry is missing a citekey.")
        authors = _split_bibtex_authors(fields.get("author", ""))
        editors = _split_bibtex_authors(fields.get("editor", ""))
        # Preserve non-BibTeX library metadata (collections, tags, pdf_path, notes, highlights) across raw BibTeX edits
        existing = self.get(old_citekey) if old_citekey else None
        preserved_collections = list(existing.collections) if existing else []
        preserved_highlights = [
            dict(h, citekey=new_key) for h in (existing.highlights if existing else []) if isinstance(h, dict)
        ]
        item = ReferenceItem(
            citekey=new_key,
            entry_type=_normalize_bibtex_entry_type(etype),
            title=fields.get("title", ""),
            authors=authors,
            editors=editors,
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
            collections=preserved_collections,
            highlights=preserved_highlights,
        )
        if old_citekey and old_citekey != new_key:
            self.remove(old_citekey)
        self.add(item)
        for cid in preserved_collections:
            if cid in self.collections_tree and new_key not in self.collections_tree[cid].item_keys:
                self.collections_tree[cid].item_keys.append(new_key)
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
_LATEX_VERBATIM_BLOCK_RE = re.compile(
    r"\\begin\{(verbatim|lstlisting|minted|comment)\*?\}.*?\\end\{\1\*?\}",
    re.DOTALL,
)
_LATEX_VERB_INLINE_RE = re.compile(r"\\verb\*?([^\sA-Za-z]).*?\1")
_LATEX_LSTINLINE_RE = re.compile(r"\\lstinline(?:\[[^\]]*\])?([^\sA-Za-z{]).*?\1")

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


def _strip_inline_latex_comments(text: str) -> str:
    """Strips both full-line and inline unescaped `% ...` LaTeX comments (preserving `\\%` and `\\%` parity)."""
    out_lines: List[str] = []
    for line in text.splitlines():
        cut = len(line)
        for idx, ch in enumerate(line):
            if ch == "%":
                bs = 0
                j = idx - 1
                while j >= 0 and line[j] == "\\":
                    bs += 1
                    j -= 1
                if bs % 2 == 0:
                    cut = idx
                    break
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _strip_fenced_code_blocks_linear(text: str, replacement: str = " ") -> str:
    """Strictly O(N) line-by-line Markdown fenced code block stripper (zero regex backtracking)."""
    if "```" not in text and "~~~" not in text:
        return text
    lines = text.splitlines(keepends=True)
    out: List[str] = []
    fence_char = ""
    fence_len = 0
    buf: List[str] = []
    for ln in lines:
        stripped = ln.lstrip(" \t")
        if not fence_char:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                ch = stripped[0]
                cnt = 0
                while cnt < len(stripped) and stripped[cnt] == ch:
                    cnt += 1
                if cnt >= 3:
                    fence_char = ch
                    fence_len = cnt
                    buf = [ln]
                    continue
            out.append(ln)
        else:
            buf.append(ln)
            s_end = stripped.rstrip(" \t\r\n")
            if len(s_end) >= fence_len and set(s_end) == {fence_char}:
                out.append(replacement + ("\n" if ln.endswith("\n") else ""))
                fence_char = ""
                fence_len = 0
                buf = []
    if buf:
        out.extend(buf)
    return "".join(out)


def _strip_inline_backtick_spans_linear(text: str, replacement: str = " ") -> str:
    """Strictly O(N) linear scanner replacing Markdown inline backtick spans without catastrophic backtracking."""
    if "`" not in text:
        return text
    out: List[str] = []
    n = len(text)
    i = 0
    while i < n:
        line_end = text.find("\n", i)
        if line_end == -1:
            line_end = n
        line = text[i:line_end]
        if "`" not in line:
            out.append(line)
        else:
            runs: List[Tuple[int, int]] = []
            p = 0
            ln = len(line)
            while p < ln:
                idx = line.find("`", p)
                if idx == -1:
                    break
                end = idx + 1
                while end < ln and line[end] == "`":
                    end += 1
                runs.append((idx, end - idx))
                p = end
            next_same: Dict[int, int] = {}
            last_seen: Dict[int, int] = {}
            for r_idx in range(len(runs) - 1, -1, -1):
                r_len = runs[r_idx][1]
                if r_len in last_seen:
                    next_same[r_idx] = last_seen[r_len]
                last_seen[r_len] = r_idx
            cur_pos = 0
            r_idx = 0
            line_parts: List[str] = []
            while r_idx < len(runs):
                r_start, r_len = runs[r_idx]
                if r_start < cur_pos:
                    r_idx += 1
                    continue
                match_idx = next_same.get(r_idx)
                if match_idx is not None:
                    m_start, m_len = runs[match_idx]
                    if m_start > r_start + r_len:
                        line_parts.append(line[cur_pos:r_start])
                        line_parts.append(replacement)
                        cur_pos = m_start + m_len
                        r_idx = match_idx + 1
                        continue
                r_idx += 1
            line_parts.append(line[cur_pos:])
            out.append("".join(line_parts))
        if line_end < n:
            out.append("\n")
            i = line_end + 1
        else:
            break
    return "".join(out)


def _strip_non_citation_regions(text: str) -> str:
    """Masks fenced code, inline code, LaTeX verbatim/lstlisting/minted blocks, and inline `%` comments in linear time."""
    if not text:
        return ""
    # Replace code blocks, verbatim/lstlisting environments, and comments so examples never trigger false audits
    out = _strip_fenced_code_blocks_linear(text, " ")
    if "\\end{" in out:
        out = _LATEX_VERBATIM_BLOCK_RE.sub(" ", out)
    if "\\verb" in out:
        out = _LATEX_VERB_INLINE_RE.sub(" ", out)
    if "\\lstinline" in out:
        out = _LATEX_LSTINLINE_RE.sub(" ", out)
    out = _strip_inline_backtick_spans_linear(out, " ")
    out = _strip_inline_latex_comments(out)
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
                except Exception as exc:
                    log_suppressed(logger, f"is_in_trash check failed for item {iid!r}", exc)
            if trash_id and hasattr(project, "is_descendant"):
                try:
                    return bool(project.is_descendant(trash_id, iid))
                except Exception as exc:
                    log_suppressed(logger, f"is_descendant trash check failed for item {iid!r}", exc)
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
    except Exception as exc:
        log_suppressed(logger, "Could not parse PDF /QuadPoints annotation box", exc)
    try:
        rect = annot_obj.get("/Rect")
        if rect is not None:
            rect_obj = rect.get_object() if hasattr(rect, "get_object") else rect
            nums = [float(v) for v in rect_obj]
            if len(nums) >= 4:
                return (min(nums[0], nums[2]), min(nums[1], nums[3]), max(nums[0], nums[2]), max(nums[1], nums[3]))
    except Exception as exc:
        log_suppressed(logger, "Could not parse PDF /Rect annotation box", exc)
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
                    except Exception as exc:
                        log_suppressed(logger, "PDF text-matrix coordinate parse failed", exc)
                        tx, ty = 0.0, 0.0
                    positioned_frags.append((tx, ty, text_chunk))

            full_page_text = page.extract_text(visitor_text=_visitor) or ""
        except Exception as exc:
            log_suppressed(logger, f"PDF visitor_text extraction failed on page {page_idx}", exc)
            try:
                full_page_text = page.extract_text() or ""
            except Exception as exc2:
                log_suppressed(logger, f"PDF fallback extract_text failed on page {page_idx}", exc2)
                full_page_text = ""

        clean_page_excerpt = " ".join(full_page_text.split())[:280]

        for ref in annots_list:
            try:
                annot = ref.get_object() if hasattr(ref, "get_object") else ref
            except Exception as exc:
                log_suppressed(logger, f"Could not dereference PDF annotation on page {page_idx}", exc)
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


def _is_valid_isbn10(code: str) -> bool:
    """Validates a 10-character ISBN-10 string using the official weighted mod-11 checksum."""
    if len(code) != 10 or not code[:9].isdigit() or code[9] not in "0123456789X":
        return False
    total = sum((10 - idx) * int(ch) for idx, ch in enumerate(code[:9]))
    check = 10 if code[9] == "X" else int(code[9])
    return (total + check) % 11 == 0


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
    if len(digits_only) == 10 and (_is_valid_isbn10(digits_only) or "-" in raw or digits_only.endswith("X")):
        return "isbn", digits_only
    if re.fullmatch(r"\d{6,9}", raw):
        return "pmid", raw

    raise ValueError(f"Unrecognized identifier format (expected DOI, PMID, arXiv ID, or ISBN): {identifier!r}")


_MAX_HTTP_RESPONSE_BYTES = 5 * 1024 * 1024  # 5 MiB


def _validate_public_https_url(url: str) -> str:
    """Strictly validates HTTPS-only public host URLs, blocking file://, HTTP downgrade, and loopback/private SSRF."""
    import ipaddress
    import socket
    import urllib.parse

    raw_url = str(url or "").strip()
    if not raw_url or any(ch in raw_url for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Unsafe or malformed URL: {url!r}")
    parsed = urllib.parse.urlsplit(raw_url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Refusing non-HTTPS URL: {url!r}")
    if parsed.username or parsed.password:
        raise ValueError(f"Refusing URL with embedded credentials: {url!r}")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise ValueError(f"Refusing loopback/local SSRF target: {url!r}")

    # Direct IP literal check
    try:
        ip_obj = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if (
            ip_obj.is_loopback
            or ip_obj.is_private
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError(f"Refusing private/loopback/link-local SSRF IP: {url!r}")
    else:
        # Resolve DNS when available to block private/metadata IP rebinding
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            for info in infos:
                addr_str = info[4][0]
                addr_ip = ipaddress.ip_address(addr_str.split("%")[0])
                if (
                    addr_ip.is_loopback
                    or addr_ip.is_private
                    or addr_ip.is_link_local
                    or addr_ip.is_multicast
                    or addr_ip.is_reserved
                    or addr_ip.is_unspecified
                ):
                    raise ValueError(f"Refusing host {host!r} resolving to restricted IP {addr_ip}")
        except socket.gaierror as dns_exc:
            log_suppressed(logger, f"DNS pre-check skipped/unresolved for {host!r}", dns_exc)

    return raw_url


def _http_get_text(url: str, timeout: int = 10) -> str:
    """Performs a strictly HTTPS GET request with SSRF/redirect/size/timeout guards and StrictAirGapPolicy gate."""
    from ..core.security import StrictAirGapPolicy

    StrictAirGapPolicy.assert_network_allowed(f"HTTPS metadata fetch ({url})")

    import math
    import urllib.parse
    import urllib.request

    if isinstance(timeout, bool) or timeout is None:
        raise ValueError(f"timeout must be a finite positive number, got {timeout!r}")
    try:
        t_val = float(timeout)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"timeout must be a finite positive number, got {timeout!r}") from exc
    if not math.isfinite(t_val) or t_val <= 0:
        raise ValueError(f"timeout must be finite and positive, got {timeout!r}")
    eff_timeout = max(1.0, min(60.0, t_val))

    clean_url = _validate_public_https_url(url)

    class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            resolved_next = urllib.parse.urljoin(req.full_url, str(newurl))
            _validate_public_https_url(resolved_next)
            return super().redirect_request(req, fp, code, msg, headers, resolved_next)

    opener = urllib.request.build_opener(_SafeHttpsRedirectHandler())
    req = urllib.request.Request(
        clean_url,
        headers={
            "User-Agent": "Multi-Writer/1.3 (mailto:offline-research@local)",
            "Accept": "application/json, application/atom+xml, text/xml;q=0.9",
        },
    )
    with opener.open(req, timeout=eff_timeout) as resp:
        data = resp.read(_MAX_HTTP_RESPONSE_BYTES + 1)
        if len(data) > _MAX_HTTP_RESPONSE_BYTES:
            raise ValueError(f"HTTP response exceeded {_MAX_HTTP_RESPONSE_BYTES} byte limit")
        return data.decode("utf-8", errors="replace")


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
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", raw, flags=re.IGNORECASE):
            raise ValueError("Refused unsafe XML DTD/ENTITY declaration in arXiv API response.")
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
