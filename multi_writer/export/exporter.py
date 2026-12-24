r"""
Multi-Writer — OmniSync & Typeset Studio: Unified Manuscript Export Bridge
==============================================================================
Module:       multi_writer.export.exporter
Layer:        Exporters — InkFlow / Typeset Studio / Folio Canvas Round-Trip
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `re`, `shutil`, `tempfile`, `zipfile`,
              `subprocess`); `DocxEngine`, `multi_writer.utils.syntax_highlighter`

Purpose:
    Provides the top-level manuscript export and import facade across InkFlow
    Markdown (`.md`), Typeset Studio LaTeX (`.tex`/`.zip` with BibTeX), Folio
    Canvas `.docx`, and optional local Quarto CLI rendering, preserving math,
    citations, figures, tables, and syntax-highlighted code listings cleanly.

Security & Rootless Invariants:
    - Protects code fences and LaTeX math with ordered sentinel placeholders
      before Markdown regex transforms so equations and code are never altered.
    - Enforces Zip-Bomb decompression limits (50 MiB/member, 250 MiB total),
      depth-capped `\input`/`\include` expansion, and Quarto `--no-execute`
      with an output-format allowlist to prevent arbitrary code execution.

Key Exports:
    - `ManuscriptExporter`
"""

import functools
import json
import os
import posixpath
import re
import secrets
import shutil
import tempfile
import zipfile
import zlib
import subprocess
from typing import Optional, List, Dict, Any, Tuple, FrozenSet, Callable, Set
from ..core.logging_utils import get_logger, log_suppressed
from .docx_export import DocxEngine
from .mermaid_renderer import MermaidRenderer
from ..utils.syntax_highlighter import (
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    latex_listings_options,
    normalize_language,
)

_logger = get_logger("export.exporter")


class ManuscriptExporter:
    ALLOWED_QUARTO_FORMATS = frozenset({"pdf", "docx", "html", "epub", "odt", "rtf"})
    MAX_ZIP_MEMBER_BYTES = 50 * 1024 * 1024  # 50 MB per member
    MAX_ZIP_TOTAL_BYTES = 250 * 1024 * 1024  # 250 MB total
    MAX_ZIP_MEMBERS = 10000

    # Protected LaTeX commands whose brace arguments are identifiers, paths, keys, or URLs
    # NOTE: \input and \include are deliberately EXCLUDED because they are file-inclusion primitives!
    _PROTECTED_LATEX_CMD_NAMES = frozenset({
        "label", "ref", "eqref", "cref", "Cref", "autoref", "pageref", "nameref",
        "url", "bibliography", "bibliographystyle",
        "addbibresource", "begin", "end",
    })

    # Dangerous TeX / Lua / expl3 / etoolbox / file-I/O / macro-escape primitives neutralized across all exported LaTeX
    _DANGEROUS_TEX_CORE_ALTS = (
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
        r"def|edef|xdef|gdef|let|futurelet|RequirePackageWithOptions|RequirePackage"
    )
    _DANGEROUS_TEX_ENV_ALTS = (
        r"luacode|filecontentsdef|filecontentsoverwrite|filecontents|minted|VerbatimOut|verbatimwrite|"
        r"tcbverbatimwrite|tcboutputlisting|tcbwritetemp|tcblisting|"
        r"pycode|bashful|gnuplot|asy|sageblock|sagesilent|pyconsole|pyverbatim"
    )
    _DANGEROUS_TEX_ENV_NAME_RE = re.compile(
        r"^(?:"
        + _DANGEROUS_TEX_CORE_ALTS
        + r"|usepackage|documentclass|PassOptionsToPackage|PassOptionsToClass"
        + r"|usetikzlibrary|usepgfplotslibrary|tcbuselibrary|tikzset|pgfplotsset|"
        + r"pgfkeysalso|pgfqkeysalso|pgfkeys|pgfqkeys|tcbsetforeverylayer|tcbset)\*?$",
        re.IGNORECASE,
    )
    _DANGEROUS_TEX_PRIMITIVES_RE = re.compile(
        r"\\((?:" + _DANGEROUS_TEX_CORE_ALTS + r"|usepackage)(?![A-Za-z])"
        r"|begin\s*\{\s*(?:" + _DANGEROUS_TEX_ENV_ALTS + r")\*?\s*\})",
        re.IGNORECASE,
    )
    _DANGEROUS_TEX_PREAMBLE_RE = re.compile(
        r"\\((?:" + _DANGEROUS_TEX_CORE_ALTS + r")(?![A-Za-z])"
        r"|begin\s*\{\s*(?:" + _DANGEROUS_TEX_ENV_ALTS + r")\*?\s*\})",
        re.IGNORECASE,
    )
    _DANGEROUS_USEPACKAGE_RE = re.compile(
        r"\\(usepackage(?:\s*\[[^\]]*\])?\s*\{[^}]*(?<![A-Za-z0-9_-])(?:shellesc|luacode|luatexbase|bashful|"
        r"pythontex|pyluatex|perltex|texosquery|newfile|filecontents|catchfile|verbatim|epstopdf|minted|"
        r"svg|gnuplottex|asymptote|sagetex|auto-pst-pdf|pst-pdf|pdftricks|tikzexternalize)(?![A-Za-z0-9_-])[^}]*\}"
        r"|usepackage\s*\[[^\]]*(?<![A-Za-z0-9_-])(?:minted|shell[A-Za-z0-9_-]*)(?![A-Za-z0-9_-])[^\]]*\]\s*\{[^}]*\})",
        re.IGNORECASE,
    )
    _DANGEROUS_LATEX_PACKAGES = frozenset({
        "shellesc", "luacode", "luatexbase", "bashful", "pythontex", "pyluatex",
        "perltex", "texosquery", "newfile", "filecontents", "catchfile",
        "verbatim", "epstopdf", "minted", "svg", "gnuplottex", "asymptote",
        "sagetex", "auto-pst-pdf", "pst-pdf", "pdftricks", "tikzexternalize",
    })
    _DANGEROUS_LATEX_ENVS = frozenset({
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
    _TEX_ENV_PKG_CALL_RE = re.compile(
        r"\\(begin|end|usepackage|documentclass|PassOptionsToPackage|PassOptionsToClass|"
        r"usetikzlibrary|usepgfplotslibrary|tcbuselibrary|tikzset|pgfplotsset|"
        r"pgfkeysalso|pgfqkeysalso|pgfkeys|pgfqkeys|tcbsetforeverylayer|tcbset)(?![A-Za-z])",
        re.IGNORECASE,
    )

    _TEX_WS_RE = re.compile(r"\s+")
    _TEX_WS_BRACE_RE = re.compile(r"[\s{}]+")

    @staticmethod
    @functools.lru_cache(maxsize=512)
    def _is_dangerous_latex_env_name_cached(env_compact: str) -> bool:
        """Cached lookup for comment/ws-stripped ``\\begin``/``\\end`` env names."""
        if not env_compact:
            return False
        # Close ALL LaTeX2e internal @-macros, ALL expl3 colon-signature commands, and backslash macro-expansion smuggling
        if "@" in env_compact or ":" in env_compact or "\\" in env_compact:
            return True
        if env_compact.lower() in ManuscriptExporter._DANGEROUS_LATEX_ENVS:
            return True
        return bool(ManuscriptExporter._DANGEROUS_TEX_ENV_NAME_RE.fullmatch(env_compact))

    @classmethod
    def _is_dangerous_latex_env_name(cls, env_compact: str) -> bool:
        """Return True if a comment/ws-stripped ``\\begin``/``\\end`` env name can launch any dangerous TeX/Lua/expl3 primitive or env."""
        return cls._is_dangerous_latex_env_name_cached(env_compact)

    @staticmethod
    def _advance_past_tex_eol(text: str, pos: int) -> int:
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

    @classmethod
    def _strip_tex_comments(cls, text: str) -> str:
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
                nxt = cls._advance_past_tex_eol(text, i + 1)
                if nxt >= n:
                    break
                i = nxt
                while i < n and text[i] in " \t":
                    i += 1
                continue
            out.append(ch)
            i += 1
        return "".join(out)

    @classmethod
    def _skip_tex_ws_and_comments(cls, text: str, pos: int) -> int:
        """Advance past TeX whitespace and unescaped ``%...(\\r\\n|\\n|\\r)`` comments."""
        n = len(text)
        while pos < n:
            ch = text[pos]
            if ch in " \t\r\n":
                pos += 1
                continue
            if ch == "%":
                pos = cls._advance_past_tex_eol(text, pos + 1)
                continue
            break
        return pos

    @classmethod
    def _scan_tex_balanced_arg(
        cls,
        text: str,
        open_idx: int,
        open_ch: str,
        close_ch: str,
        no_close_after: List[int],
    ) -> int:
        """Scan balanced ``{...}`` or ``[...]`` (respecting nested ``{...}`` inside ``[...]`` and ``%`` comments with ``\\n``/bare ``\\r``) in O(N)."""
        n = len(text)
        if open_idx >= n or text[open_idx] != open_ch:
            return -1
        if open_idx >= no_close_after[0]:
            return -1
        i = open_idx + 1
        if open_ch == "{":
            # Fast C-speed path for simple brace arguments with no nested '{', '\', or '%'
            close_idx = text.find("}", i)
            if close_idx != -1:
                chunk = text[i:close_idx]
                if "{" not in chunk and "\\" not in chunk and "%" not in chunk:
                    return close_idx
            depth = 1
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == "%":
                    i = cls._advance_past_tex_eol(text, i + 1)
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
        # Optional [...] argument: a ']' inside nested {...} does NOT close [...]
        brace_depth = 0
        while i < n:
            ch = text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "%":
                i = cls._advance_past_tex_eol(text, i + 1)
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

    @classmethod
    def _neutralize_comment_and_bracket_smuggled_tex(
        cls,
        text: str,
        *,
        allow_safe_usepackage: bool = False,
    ) -> str:
        """Neutralize comment-split / nested-bracket ``\\usepackage``, ``\\begin``, ``\\usetikzlibrary{external}``, and ``\\usepgfplotslibrary{external}``."""
        if "\\" not in text:
            return text
        n = len(text)
        no_rbrace_after = [n]
        no_rbracket_after = [n]
        out: List[str] = []
        last = 0
        for m in cls._TEX_ENV_PKG_CALL_RE.finditer(text):
            start = m.start()
            # Skip already-escaped backslashes (odd preceding '\')
            bs = 0
            k = start - 1
            while k >= 0 and text[k] == "\\":
                bs += 1
                k -= 1
            if bs % 2 == 1:
                continue
            cmd = m.group(1).lower()
            cur = cls._skip_tex_ws_and_comments(text, m.end())
            should_neutralize = False

            if cmd == "usepackage":
                if not allow_safe_usepackage:
                    should_neutralize = True
                else:
                    # Inspect optional [...] (supporting nested {]} inside [...] and % comments)
                    opt_tokens: List[str] = []
                    if cur < n and text[cur] == "[":
                        end_opt = cls._scan_tex_balanced_arg(text, cur, "[", "]", no_rbracket_after)
                        raw_opt = text[cur + 1 : (end_opt if end_opt != -1 else n)]
                        opt_joined = cls._strip_tex_comments(raw_opt)
                        opt_tokens = [re.sub(r"[\s{}]+", "", t).lower() for t in opt_joined.split(",") if t.strip()]
                        for tok in opt_tokens:
                            if "minted" in tok or "shell" in tok or "write18" in tok:
                                should_neutralize = True
                                break
                        if end_opt == -1:
                            if not should_neutralize:
                                continue
                        else:
                            cur = cls._skip_tex_ws_and_comments(text, end_opt + 1)
                    if not should_neutralize and cur < n and text[cur] == "{":
                        end_pkg = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                        raw_arg = text[cur + 1 : (end_pkg if end_pkg != -1 else n)]
                        joined_arg = cls._strip_tex_comments(raw_arg)
                        for pkg in joined_arg.split(","):
                            pkg_norm = re.sub(r"[\s{}]+", "", pkg).lower()
                            if pkg_norm in cls._DANGEROUS_LATEX_PACKAGES:
                                should_neutralize = True
                                break
                            # tcolorbox[all] automatically loads the minted + external libraries
                            if pkg_norm == "tcolorbox" and any(
                                t == "all" or t.startswith("all=") or "external" in t for t in opt_tokens
                            ):
                                should_neutralize = True
                                break
            elif cmd == "documentclass":
                # RT11-H2 / RT12-H1: Block dangerous global class options (minted, all, shell, external, write18)
                # including starred \documentclass*[...]{...} and dangerous/traversal class targets while keeping normal \documentclass[12pt,a4paper]{report} intact.
                if cur < n and text[cur] == "*":
                    cur = cls._skip_tex_ws_and_comments(text, cur + 1)
                if cur < n and text[cur] == "[":
                    end_opt = cls._scan_tex_balanced_arg(text, cur, "[", "]", no_rbracket_after)
                    raw_opt = text[cur + 1 : (end_opt if end_opt != -1 else n)]
                    opt_joined = cls._strip_tex_comments(raw_opt)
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
                            should_neutralize = True
                            break
                    if end_opt != -1:
                        cur = cls._skip_tex_ws_and_comments(text, end_opt + 1)
                    else:
                        cur = n
                if not should_neutralize and cur < n and text[cur] == "{":
                    end_cls = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_cls = text[cur + 1 : (end_cls if end_cls != -1 else n)]
                    cls_norm = re.sub(r"[\s{}]+", "", cls._strip_tex_comments(raw_cls)).lower()
                    if (
                        cls_norm in cls._DANGEROUS_LATEX_PACKAGES
                        or "/" in cls_norm
                        or ".." in cls_norm
                        or "\\" in cls_norm
                    ):
                        should_neutralize = True
            elif cmd in ("begin", "end"):
                if cur < n and text[cur] == "{":
                    end_env = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_env = text[cur + 1 : (end_env if end_env != -1 else n)]
                    stripped_env = cls._strip_tex_comments(raw_env) if "%" in raw_env else raw_env
                    if " " in stripped_env or "\t" in stripped_env or "\n" in stripped_env or "\r" in stripped_env:
                        env_compact = cls._TEX_WS_RE.sub("", stripped_env)
                    else:
                        env_compact = stripped_env
                    if cls._is_dangerous_latex_env_name_cached(env_compact):
                        should_neutralize = True
            elif cmd in ("passoptionstopackage", "passoptionstoclass"):
                if not allow_safe_usepackage:
                    should_neutralize = True
                else:
                    if cur >= n or text[cur] != "{":
                        should_neutralize = True
                    else:
                        end_opt = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                        if end_opt == -1:
                            should_neutralize = True
                        else:
                            opt_joined = cls._strip_tex_comments(text[cur + 1 : end_opt])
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
                                    should_neutralize = True
                                    break
                            if not should_neutralize:
                                cur2 = cls._skip_tex_ws_and_comments(text, end_opt + 1)
                                if cur2 >= n or text[cur2] != "{":
                                    should_neutralize = True
                                else:
                                    end_pkg = cls._scan_tex_balanced_arg(text, cur2, "{", "}", no_rbrace_after)
                                    raw_pkg = text[cur2 + 1 : (end_pkg if end_pkg != -1 else n)]
                                    pkg_joined = cls._strip_tex_comments(raw_pkg)
                                    for pkg in pkg_joined.split(","):
                                        pkg_norm = re.sub(r"[\s{}]+", "", pkg).lower()
                                        if pkg_norm == "tcolorbox" or pkg_norm in cls._DANGEROUS_LATEX_PACKAGES:
                                            should_neutralize = True
                                            break
            elif cmd in ("usetikzlibrary", "usepgfplotslibrary"):
                if cur < n and text[cur] == "{":
                    end_lib = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_lib = text[cur + 1 : (end_lib if end_lib != -1 else n)]
                    joined_lib = cls._strip_tex_comments(raw_lib)
                    for lib in joined_lib.split(","):
                        if "external" in re.sub(r"[\s{}]+", "", lib).lower():
                            should_neutralize = True
                            break
            elif cmd == "tcbuselibrary":
                if cur < n and text[cur] == "{":
                    end_lib = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_lib = text[cur + 1 : (end_lib if end_lib != -1 else n)]
                    joined_lib = cls._strip_tex_comments(raw_lib)
                    for lib in joined_lib.split(","):
                        lib_norm = re.sub(r"[\s{}]+", "", lib).lower()
                        if (
                            lib_norm == "all"
                            or "minted" in lib_norm
                            or "external" in lib_norm
                            or "shell" in lib_norm
                            or "write18" in lib_norm
                        ):
                            should_neutralize = True
                            break
            elif cmd in ("tikzset", "pgfplotsset", "pgfkeys", "pgfkeysalso", "tcbset", "tcbsetforeverylayer"):
                if cur < n and text[cur] == "{":
                    end_set = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_set = text[cur + 1 : (end_set if end_set != -1 else n)]
                    compact_set = re.sub(r"[\s{}]+", "", cls._strip_tex_comments(raw_set)).lower()
                    if any(
                        kw in compact_set
                        for kw in ("external", "systemcall", "shell", "listingfile", "minted", "write18")
                    ):
                        should_neutralize = True
            elif cmd in ("pgfqkeys", "pgfqkeysalso"):
                if cur < n and text[cur] == "{":
                    end_set1 = cls._scan_tex_balanced_arg(text, cur, "{", "}", no_rbrace_after)
                    raw_set1 = text[cur + 1 : (end_set1 if end_set1 != -1 else n)]
                    raw_set2 = ""
                    if end_set1 != -1:
                        cur2 = cls._skip_tex_ws_and_comments(text, end_set1 + 1)
                        if cur2 < n and text[cur2] == "{":
                            end_set2 = cls._scan_tex_balanced_arg(text, cur2, "{", "}", no_rbrace_after)
                            raw_set2 = text[cur2 + 1 : (end_set2 if end_set2 != -1 else n)]
                    compact_set = re.sub(
                        r"[\s{}]+", "", cls._strip_tex_comments(raw_set1) + cls._strip_tex_comments(raw_set2)
                    ).lower()
                    if any(
                        kw in compact_set
                        for kw in ("external", "systemcall", "shell", "listingfile", "minted", "write18")
                    ):
                        should_neutralize = True

            if should_neutralize:
                out.append(text[last:start])
                out.append(r"\textbackslash{}" + m.group(1))
                last = m.end()

        if not out:
            return text
        out.append(text[last:])
        return "".join(out)
    _SAFE_MW_TABLE_WIDTH_RE = re.compile(
        r"^(?:\d+(?:\.\d+)?(?:\\textwidth|\\linewidth|cm|mm|in|pt|em|ex)|\\(?:textwidth|linewidth|columnwidth))$"
    )
    _LATEX_META_CHAR_MAP = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "%": r"\%",
        "&": r"\&",
        "#": r"\#",
        "_": r"\_",
        "$": r"\$",
        "^": r"\textasciicircum{}",
        "~": r"\textasciitilde{}",
    }
    _LATEX_META_CHAR_RE = re.compile(r"[\\{}%&#_$^~]")

    _SAFE_RELATIVE_TEX_INPUT_RE = re.compile(
        r"\\input\{([A-Za-z0-9_][A-Za-z0-9_/-]*(?:/[A-Za-z0-9_][A-Za-z0-9_/-]*)*\.tex)\}"
    )

    @classmethod
    def _neutralize_dangerous_latex(
        cls,
        text: str,
        *,
        allow_safe_usepackage: bool = False,
        allow_safe_relative_input: bool = False,
    ) -> str:
        """Neutralize dangerous TeX/Lua/expl3 primitives and ``^^`` caret/hex sequences unconditionally."""
        if not text:
            return text
        res = text
        # Unconditionally neutralize TeX ^^ caret/hex notation (e.g. ^^5cwrite18) without short-circuiting on '\'
        if "^^" in res:
            res = res.replace("^^", r"\textasciicircum{}\textasciicircum{}")
        safe_inputs: List[str] = []
        safe_nonce = ""
        if allow_safe_relative_input and r"\input{" in res:
            safe_nonce = secrets.token_hex(6)
            def _stash_safe_input(m: re.Match) -> str:
                rel_p = m.group(1)
                if ".." in rel_p or rel_p.startswith("/"):
                    return m.group(0)
                idx = len(safe_inputs)
                safe_inputs.append(m.group(0))
                return f"\uE002SAFETEXINP_{safe_nonce}_{idx}\uE003"
            res = cls._SAFE_RELATIVE_TEX_INPUT_RE.sub(_stash_safe_input, res)
        if "\\" in res:
            pat = cls._DANGEROUS_TEX_PREAMBLE_RE if allow_safe_usepackage else cls._DANGEROUS_TEX_PRIMITIVES_RE
            res = pat.sub(lambda m: r"\textbackslash{}" + m.group(1), res)
            res = cls._neutralize_comment_and_bracket_smuggled_tex(
                res, allow_safe_usepackage=allow_safe_usepackage
            )
            if allow_safe_usepackage:
                res = cls._DANGEROUS_USEPACKAGE_RE.sub(
                    lambda m: r"\textbackslash{}" + m.group(1),
                    res,
                )
        if safe_inputs:
            for idx, orig in enumerate(safe_inputs):
                res = res.replace(f"\uE002SAFETEXINP_{safe_nonce}_{idx}\uE003", orig)
        return res

    _MATH_ENV_OPEN_RE = re.compile(
        r"\\begin\{(equation\*?|align\*?|aligned\*?|gather\*?|gathered\*?|multline\*?|"
        r"matrix|pmatrix|bmatrix|vmatrix|Bmatrix|Vmatrix|cases|split)\}"
    )

    @classmethod
    def _replace_math_spans_linear(cls, text: str, save_fn: Callable[[str], str]) -> str:
        """Strictly O(N) linear scanner replacing math environments, $$, \\[, \\(, and inline $...$."""
        if not text:
            return text
        # 1. Math environments (\begin{env}...\end{env}) with failed-env tracking
        if "\\begin{" in text:
            out_env: List[str] = []
            failed_envs: Set[str] = set()
            pos = 0
            n = len(text)
            while pos < n:
                m = cls._MATH_ENV_OPEN_RE.search(text, pos)
                if not m:
                    out_env.append(text[pos:])
                    break
                env = m.group(1)
                if env in failed_envs:
                    out_env.append(text[pos : m.end()])
                    pos = m.end()
                    continue
                end_tag = f"\\end{{{env}}}"
                end_idx = text.find(end_tag, m.end())
                if end_idx == -1:
                    failed_envs.add(env)
                    out_env.append(text[pos : m.end()])
                    pos = m.end()
                    continue
                out_env.append(text[pos : m.start()])
                out_env.append(save_fn(text[m.start() : end_idx + len(end_tag)]))
                pos = end_idx + len(end_tag)
            text = "".join(out_env)

        # 2. Paired display/inline delimiters ($$...$$, \[...\], \(...\)) — single linear pass each
        for open_d, close_d in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)")):
            if open_d not in text:
                continue
            out_d: List[str] = []
            pos = 0
            n = len(text)
            olen = len(open_d)
            clen = len(close_d)
            while pos < n:
                start = text.find(open_d, pos)
                if start == -1:
                    out_d.append(text[pos:])
                    break
                end = text.find(close_d, start + olen)
                if end == -1:
                    out_d.append(text[pos:])
                    break
                out_d.append(text[pos:start])
                out_d.append(save_fn(text[start : end + clen]))
                pos = end + clen
            text = "".join(out_d)

        # 3. Single-line inline math ($...$) with per-line failed-delimiter tracking — strictly O(N)
        if "$" in text:
            out_s: List[str] = []
            pos = 0
            n = len(text)
            no_close_before = -1
            while pos < n:
                idx = text.find("$", pos)
                if idx == -1:
                    out_s.append(text[pos:])
                    break
                if (idx > 0 and text[idx - 1] in ("\\", "$")) or (idx + 1 < n and text[idx + 1] == "$"):
                    out_s.append(text[pos : idx + 1])
                    pos = idx + 1
                    continue
                if idx < no_close_before:
                    out_s.append(text[pos : idx + 1])
                    pos = idx + 1
                    continue
                line_end = text.find("\n", idx + 1)
                if line_end == -1:
                    line_end = n
                j = idx + 1
                found_close = -1
                hit_eof_line = False
                while j < line_end:
                    c_idx = text.find("$", j, line_end)
                    if c_idx == -1:
                        hit_eof_line = True
                        break
                    if text[c_idx - 1] == "\\":
                        j = c_idx + 1
                        continue
                    if c_idx + 1 < n and text[c_idx + 1] == "$":
                        break
                    if c_idx > idx + 1:
                        found_close = c_idx
                        break
                    j = c_idx + 1
                if found_close == -1:
                    if hit_eof_line:
                        no_close_before = line_end
                    out_s.append(text[pos : idx + 1])
                    pos = idx + 1
                    continue
                out_s.append(text[pos:idx])
                out_s.append(save_fn(text[idx : found_close + 1]))
                pos = found_close + 1
            text = "".join(out_s)
        return text

    @staticmethod
    def _replace_inline_code_linear(text: str, save_fn: Callable[[str], str]) -> str:
        """Strictly O(N) linear scanner replacing single-line `` `...` `` spans."""
        if "`" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        no_close_before = -1
        while pos < n:
            idx = text.find("`", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            if idx < no_close_before:
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            line_end = text.find("\n", idx + 1)
            if line_end == -1:
                line_end = n
            close_idx = text.find("`", idx + 1, line_end)
            if close_idx == -1:
                no_close_before = line_end
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            if close_idx == idx + 1:
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            out.append(text[pos:idx])
            out.append(save_fn(text[idx + 1 : close_idx]))
            pos = close_idx + 1
        return "".join(out)

    @staticmethod
    def _replace_md_images_linear(
        text: str,
        callback: Callable[[str, str, str], str],
    ) -> str:
        """Strictly O(N) scanner for ``![alt](path){attrs?}`` tracking failed closing delimiters."""
        if "![" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        no_close_paren = False
        no_close_brace = False
        while pos < n:
            idx = text.find("![", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            close_br = text.find("]", idx + 2)
            if close_br == -1:
                out.append(text[pos:])
                break
            if close_br + 1 >= n or text[close_br + 1] != "(":
                out.append(text[pos : idx + 2])
                pos = idx + 2
                continue
            if no_close_paren:
                out.append(text[pos:])
                break
            close_p = text.find(")", close_br + 2)
            if close_p == -1:
                no_close_paren = True
                out.append(text[pos:])
                break
            if close_p == close_br + 2:
                out.append(text[pos : idx + 2])
                pos = idx + 2
                continue
            alt = text[idx + 2 : close_br]
            path = text[close_br + 2 : close_p]
            attrs = ""
            end_pos = close_p + 1
            if end_pos < n and text[end_pos] == "{" and not no_close_brace:
                close_b = text.find("}", end_pos + 1)
                if close_b == -1:
                    no_close_brace = True
                elif close_b > end_pos + 1:
                    attrs = text[end_pos + 1 : close_b]
                    end_pos = close_b + 1
            out.append(text[pos:idx])
            out.append(callback(alt, path, attrs))
            pos = end_pos
        return "".join(out)

    @staticmethod
    def _replace_md_links_linear(
        text: str,
        callback: Callable[[str, str], str],
    ) -> str:
        """Strictly O(N) scanner for ``(?<!\\!)[label](url)`` tracking failed closing delimiters."""
        if "[" not in text or "](" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        no_close_paren = False
        while pos < n:
            idx = text.find("[", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            if idx > 0 and text[idx - 1] == "!":
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            close_br = text.find("]", idx + 1)
            if close_br == -1:
                out.append(text[pos:])
                break
            if close_br == idx + 1 or close_br + 1 >= n or text[close_br + 1] != "(":
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            if no_close_paren:
                out.append(text[pos:])
                break
            close_p = text.find(")", close_br + 2)
            if close_p == -1:
                no_close_paren = True
                out.append(text[pos:])
                break
            if close_p == close_br + 2:
                out.append(text[pos : idx + 1])
                pos = idx + 1
                continue
            label = text[idx + 1 : close_br]
            url = text[close_br + 2 : close_p]
            out.append(text[pos:idx])
            out.append(callback(label, url))
            pos = close_p + 1
        return "".join(out)

    @staticmethod
    def _replace_rich_citations_linear(text: str, callback: Callable[[str], str]) -> str:
        """Strictly O(N) scanner for ``[...@citekey...]`` rich citation brackets."""
        if "[" not in text or "@" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        cite_key_re = re.compile(r"@[a-zA-Z0-9_\-]+")
        while pos < n:
            idx = text.find("[", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            close_br = text.find("]", idx + 1)
            if close_br == -1:
                out.append(text[pos:])
                break
            # Disallow nested '[' inside citation bracket (matching r'\[([^\[\]]*@[a-zA-Z0-9_\-]+[^\[\]]*)\]')
            inner_open = text.rfind("[", idx + 1, close_br)
            if inner_open != -1:
                out.append(text[pos:inner_open])
                pos = inner_open
                continue
            inner = text[idx + 1 : close_br]
            if cite_key_re.search(inner):
                out.append(text[pos:idx])
                out.append(callback(inner))
                pos = close_br + 1
            else:
                out.append(text[pos : close_br + 1])
                pos = close_br + 1
        return "".join(out)

    @staticmethod
    def _replace_bold_italic_linear(text: str) -> str:
        """Strictly O(N) linear replacement for Markdown **bold** and *italic* within a fragment."""
        if "*" not in text:
            return text
        # 1. **bold**
        if "**" in text:
            out_b: List[str] = []
            pos = 0
            n = len(text)
            while pos < n:
                s_idx = text.find("**", pos)
                if s_idx == -1:
                    out_b.append(text[pos:])
                    break
                e_idx = text.find("**", s_idx + 2)
                if e_idx == -1:
                    out_b.append(text[pos:])
                    break
                if e_idx == s_idx + 2:
                    out_b.append(text[pos : s_idx + 2])
                    pos = s_idx + 2
                    continue
                out_b.append(text[pos:s_idx])
                out_b.append(f"\\textbf{{{text[s_idx + 2 : e_idx]}}}")
                pos = e_idx + 2
            text = "".join(out_b)
        # 2. *italic* (single-line, non-space-bounded)
        if "*" in text:
            out_i: List[str] = []
            pos = 0
            n = len(text)
            no_close_before = -1
            while pos < n:
                s_idx = text.find("*", pos)
                if s_idx == -1:
                    out_i.append(text[pos:])
                    break
                if (
                    (s_idx > 0 and text[s_idx - 1] == "*")
                    or (s_idx + 1 >= n)
                    or text[s_idx + 1] == "*"
                    or text[s_idx + 1].isspace()
                    or s_idx < no_close_before
                ):
                    out_i.append(text[pos : s_idx + 1])
                    pos = s_idx + 1
                    continue
                line_end = text.find("\n", s_idx + 1)
                if line_end == -1:
                    line_end = n
                j = s_idx + 1
                found_close = -1
                hit_eof_line = False
                while j < line_end:
                    c_idx = text.find("*", j, line_end)
                    if c_idx == -1:
                        hit_eof_line = True
                        break
                    if c_idx + 1 < n and text[c_idx + 1] == "*":
                        j = c_idx + 2
                        continue
                    if not text[c_idx - 1].isspace():
                        found_close = c_idx
                        break
                    j = c_idx + 1
                if found_close == -1:
                    if hit_eof_line:
                        no_close_before = line_end
                    out_i.append(text[pos : s_idx + 1])
                    pos = s_idx + 1
                    continue
                out_i.append(text[pos:s_idx])
                out_i.append(f"\\textit{{{text[s_idx + 1 : found_close]}}}")
                pos = found_close + 1
            text = "".join(out_i)
        return text

    @classmethod
    def _escape_latex_metadata(cls, text: str) -> str:
        """Escape ALL LaTeX metacharacters in untrusted metadata fields (title, author, etc.)."""
        s = str(text or "")
        if not s:
            return ""
        return cls._LATEX_META_CHAR_RE.sub(lambda m: cls._LATEX_META_CHAR_MAP[m.group(0)], s)

    @classmethod
    def _sanitize_latex_url(cls, url: str) -> str:
        """Neutralize TeX breakout characters and dangerous primitives in \\href{URL} arguments."""
        s = cls._neutralize_dangerous_latex(str(url or "").strip())
        # Percent-encode braces/backslashes so URL can never close \\href{...} or invoke TeX commands
        s = s.replace("\\", "%5C").replace("{", "%7B").replace("}", "%7D")
        s = s.replace("%", r"\%").replace("#", r"\#")
        return s

    @staticmethod
    def _find_matching_brace(text: str, open_idx: int) -> int:
        """Finds matching '}' for '{' at open_idx respecting nested braces and backslash escapes."""
        if open_idx < 0 or open_idx >= len(text) or text[open_idx] != "{":
            return -1
        depth = 0
        i = open_idx
        n = len(text)
        while i < n:
            ch = text[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return -1

    @classmethod
    def _extract_cmd_1arg(cls, text: str, cmd: str) -> Optional[str]:
        """Extracts balanced brace content of the first \\<cmd>{...} occurrence."""
        pat = re.compile(rf"\\{re.escape(cmd)}\s*\{{")
        m = pat.search(text)
        if not m:
            return None
        open_idx = m.end() - 1
        close_idx = cls._find_matching_brace(text, open_idx)
        if close_idx == -1:
            return None
        return text[open_idx + 1 : close_idx]

    _BRACE_TOKEN_RE = re.compile(r"\\.|[{}]", re.DOTALL)

    @classmethod
    def _build_brace_match_map(cls, text: str) -> Dict[int, int]:
        """Precompute matching '}' index for every balanced '{' in strictly O(N) time (C-accelerated token scan)."""
        matches: Dict[int, int] = {}
        if "{" not in text or "}" not in text:
            return matches
        stack: List[int] = []
        for m in cls._BRACE_TOKEN_RE.finditer(text):
            tok = m.group(0)
            if tok == "{":
                stack.append(m.start())
            elif tok == "}":
                if stack:
                    matches[stack.pop()] = m.start()
        return matches

    @classmethod
    def _replace_cmd_1arg(cls, text: str, cmds: Tuple[str, ...], repl_fn, allow_star: bool = False) -> str:
        """Replaces \\<cmd>*?{balanced} occurrences across text in O(N) time respecting nested braces."""
        if "{" not in text or "}" not in text:
            return text
        star_part = r"\*?" if allow_star else ""
        cmd_alt = "|".join(re.escape(c) for c in cmds)
        pat = re.compile(rf"\\({cmd_alt}){star_part}\s*\{{")
        first_m = pat.search(text)
        if not first_m:
            return text
        brace_map = cls._build_brace_match_map(text)
        if not brace_map:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        m: Optional[re.Match] = first_m
        while m is not None:
            open_idx = m.end() - 1
            close_idx = brace_map.get(open_idx, -1)
            if close_idx == -1:
                out.append(text[pos : m.end()])
                pos = m.end()
            else:
                out.append(text[pos : m.start()])
                inner = text[open_idx + 1 : close_idx]
                out.append(repl_fn(m.group(1), inner))
                pos = close_idx + 1
            m = pat.search(text, pos) if pos < n else None
        out.append(text[pos:])
        return "".join(out)

    @classmethod
    def _replace_href(cls, text: str) -> str:
        """Converts \\href{url}{label} to Markdown [label](url) in O(N) time respecting nested braces."""
        if "\\href" not in text or "{" not in text or "}" not in text:
            return text
        pat = re.compile(r"\\href\s*\{")
        first_m = pat.search(text)
        if not first_m:
            return text
        brace_map = cls._build_brace_match_map(text)
        if not brace_map:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        m: Optional[re.Match] = first_m
        while m is not None:
            open1 = m.end() - 1
            close1 = brace_map.get(open1, -1)
            if close1 == -1:
                out.append(text[pos : m.end()])
                pos = m.end()
            else:
                j = close1 + 1
                while j < n and text[j] in " \t\n":
                    j += 1
                if j >= n or text[j] != "{":
                    out.append(text[pos : close1 + 1])
                    pos = close1 + 1
                else:
                    close2 = brace_map.get(j, -1)
                    if close2 == -1:
                        out.append(text[pos : j + 1])
                        pos = j + 1
                    else:
                        out.append(text[pos : m.start()])
                        url = text[open1 + 1 : close1]
                        label = text[j + 1 : close2]
                        out.append(f"[{label}]({url})")
                        pos = close2 + 1
            m = pat.search(text, pos) if pos < n else None
        out.append(text[pos:])
        return "".join(out)

    @staticmethod
    def _unescape_latex_inline_code(code: str) -> str:
        """Inverse of escape_latex_inline_code for lossless \\texttt{...} -> `...` round-tripping."""
        if not code:
            return ""
        token_map = {
            r"\textbackslash{}": "\\",
            r"\textbackslash ": "\\",
            r"\textasciicircum{}": "^",
            r"\textasciitilde{}": "~",
            r"\_": "_",
            r"\%": "%",
            r"\#": "#",
            r"\&": "&",
            r"\$": "$",
            r"\{": "{",
            r"\}": "}",
        }
        pat = re.compile(
            r"\\textbackslash\{\}|\\textbackslash |\\textasciicircum\{\}|\\textasciitilde\{\}|\\[_%#&${}]"
        )
        return pat.sub(lambda m: token_map.get(m.group(0), m.group(0)), code)

    @staticmethod
    def _split_latex_table_row(row: str) -> List[str]:
        """Splits a LaTeX table row strictly on unescaped '&' (even preceding backslashes)."""
        cells: List[str] = []
        buf: List[str] = []
        i = 0
        n = len(row)
        while i < n:
            if row[i] == "&":
                bs = 0
                k = i - 1
                while k >= 0 and row[k] == "\\":
                    bs += 1
                    k -= 1
                if bs % 2 == 0:
                    cells.append("".join(buf).strip())
                    buf = []
                    i += 1
                    continue
            buf.append(row[i])
            i += 1
        cells.append("".join(buf).strip())
        # Unescape \& -> & inside Markdown pipe cells so re-exporting escapes cleanly without duplication
        return [re.sub(r"(?<!\\)\\&", "&", c) for c in cells]

    _CITE_PREFIX_RE = re.compile(r"\\(?:paren|text|auto)?cites?\*?")
    _PROTECTED_ID_CMD_PREFIX_RE = re.compile(
        r"\\(?:href|" + "|".join(sorted(_PROTECTED_LATEX_CMD_NAMES)) + r")\*?"
    )
    _RAW_LATEX_OPEN_RE = re.compile(r"\\begin\{(table\*?|figure\*?|longtable|sidewaystable)\}")
    _MW_TABLE_OPEN_RE = re.compile(r"<!--\s*mw-table:\s*\{")

    @staticmethod
    def _stash_verb_linear(text: str, stash_fn: Callable[[str], str]) -> str:
        """Strictly O(N) scanner protecting single-line ``\\verb*?<delim>...<delim>``."""
        if "\\verb" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        wm: Dict[str, int] = {}
        line_end = -1
        while pos < n:
            idx = text.find("\\verb", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + 5
            if cur < n and text[cur] == "*":
                cur += 1
            if cur >= n:
                out.append(text[pos:])
                break
            delim = text[cur]
            if delim.isalpha() or delim.isspace():
                out.append(text[pos : idx + 5])
                pos = idx + 5
                continue
            if cur >= line_end:
                nl = text.find("\n", cur + 1)
                line_end = n if nl == -1 else nl
            cached = wm.get(delim, -2)
            if cached != -1 and cached < cur + 1:
                cached = text.find(delim, cur + 1)
                wm[delim] = cached
            if cached == -1 or cached >= line_end:
                out.append(text[pos : idx + 5])
                pos = idx + 5
                continue
            out.append(text[pos:idx])
            out.append(stash_fn(text[idx : cached + 1]))
            pos = cached + 1
        return "".join(out)

    @staticmethod
    def _stash_includegraphics_linear(text: str, stash_fn: Callable[[str], str]) -> str:
        """Strictly O(N) monotonic close-watermark scanner protecting ``\\includegraphics[opts?]{path}``."""
        if "\\includegraphics" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_cb = -2
        next_ce = -2
        while pos < n:
            idx = text.find("\\includegraphics", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + 16
            if cur < n and text[cur] == "[":
                if next_cb != -1 and next_cb < cur + 1:
                    next_cb = text.find("]", cur + 1)
                if next_cb == -1:
                    out.append(text[pos:cur])
                    pos = cur
                    continue
                cur = next_cb + 1
            while cur < n and text[cur].isspace():
                cur += 1
            if cur < n and text[cur] == "{":
                if next_ce != -1 and next_ce < cur + 1:
                    next_ce = text.find("}", cur + 1)
                if next_ce == -1:
                    out.append(text[pos:])
                    break
                out.append(text[pos:idx])
                out.append(stash_fn(text[idx : next_ce + 1]))
                pos = next_ce + 1
            else:
                out.append(text[pos : idx + 16])
                pos = idx + 16
        return "".join(out)

    @classmethod
    def _stash_citations_linear(cls, text: str, stash_fn: Callable[[str], str]) -> str:
        """Strictly O(N) monotonic close-watermark scanner protecting ``\\(paren|text|auto)?cites?`` commands."""
        if "cite" not in text or "\\" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_cp = -2
        next_cb = -2
        next_ce = -2
        while pos < n:
            if next_ce == -1:
                out.append(text[pos:])
                break
            m = cls._CITE_PREFIX_RE.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            cur = m.end()
            # Up to 2 optional parenthesized pre/post note groups: (?:\s*\([^)]*\)){0,2}
            for _ in range(2):
                c0 = cur
                while cur < n and text[cur].isspace():
                    cur += 1
                if cur < n and text[cur] == "(":
                    if next_cp != -1 and next_cp < cur + 1:
                        next_cp = text.find(")", cur + 1)
                    if next_cp == -1:
                        cur = c0
                        break
                    cur = next_cp + 1
                else:
                    cur = c0
                    break
            # One or more citation argument groups: (?:(?:\s*\[[^\]]*\]){0,2}\s*\{[^}]*\})+
            groups = 0
            while cur < n:
                g0 = cur
                for _ in range(2):
                    b0 = cur
                    while cur < n and text[cur].isspace():
                        cur += 1
                    if cur < n and text[cur] == "[":
                        if next_cb != -1 and next_cb < cur + 1:
                            next_cb = text.find("]", cur + 1)
                        if next_cb == -1:
                            cur = b0
                            break
                        cur = next_cb + 1
                    else:
                        cur = b0
                        break
                while cur < n and text[cur].isspace():
                    cur += 1
                if cur < n and text[cur] == "{":
                    if next_ce != -1 and next_ce < cur + 1:
                        next_ce = text.find("}", cur + 1)
                    if next_ce == -1:
                        cur = g0
                        break
                    cur = next_ce + 1
                    groups += 1
                else:
                    cur = g0
                    break
            if groups > 0:
                out.append(text[pos : m.start()])
                out.append(stash_fn(text[m.start() : cur]))
                pos = cur
            else:
                if next_ce == -1:
                    out.append(text[pos:])
                    break
                out.append(text[pos : m.end()])
                pos = m.end()
        return "".join(out)

    @classmethod
    def _stash_protected_id_cmds_linear(cls, text: str, stash_fn: Callable[[str], str]) -> str:
        """Strictly O(N) monotonic close-watermark scanner protecting ``\\href{...}`` and ``\\(ref|label|...)*?{...}``."""
        if "\\" not in text or "{" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_ce = -2
        while pos < n:
            if next_ce == -1:
                out.append(text[pos:])
                break
            m = cls._PROTECTED_ID_CMD_PREFIX_RE.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            cur = m.end()
            while cur < n and text[cur].isspace():
                cur += 1
            if cur < n and text[cur] == "{":
                if next_ce != -1 and next_ce < cur + 1:
                    next_ce = text.find("}", cur + 1)
                if next_ce == -1:
                    out.append(text[pos:])
                    break
                out.append(text[pos : m.start()])
                out.append(stash_fn(text[m.start() : next_ce + 1]))
                pos = next_ce + 1
            else:
                out.append(text[pos : m.end()])
                pos = m.end()
        return "".join(out)

    @classmethod
    def _escape_latex_prose(cls, text: str) -> str:
        """
        Escapes bare %, &, #, _ in prose/headings/captions outside protected math, code,
        placeholders, already-escaped tokens, and identifier/path/URL LaTeX commands.
        """
        if not text:
            return text

        protected: List[str] = []
        esc_nonce = secrets.token_hex(6)
        esc_prefix = f"\uE000MW{esc_nonce}ESC"

        def _stash(val: str) -> str:
            idx = len(protected)
            protected.append(val)
            return f"{esc_prefix}{idx}\uE001"

        work = cls._neutralize_dangerous_latex(text)

        # Fast-path: if none of the 4 escapable metacharacters exist, skip stashing completely
        if "%" not in work and "&" not in work and "#" not in work and "_" not in work:
            return work

        # 1. Protect \verb*?<delim>...<delim> (strictly O(N))
        work = cls._stash_verb_linear(work, _stash)

        # 2. Protect \includegraphics[opts]{path} (strictly O(N))
        work = cls._stash_includegraphics_linear(work, _stash)

        # 3. Protect citation commands including underscores in citekeys (strictly O(N))
        work = cls._stash_citations_linear(work, _stash)

        # 4 & 5. Protect \href{URL} prefix and identifier/path/env commands (\label, \ref, \url, \begin, \end, etc.) (strictly O(N))
        work = cls._stash_protected_id_cmds_linear(work, _stash)

        # 6. Escape bare %, &, #, _ when preceded by an EVEN number of backslashes (never double-escape)
        def _esc_special(m: re.Match) -> str:
            bs = m.group(1)
            ch = m.group(2)
            if len(bs) % 2 == 1:
                return m.group(0)
            return f"{bs}\\{ch}"

        work = re.sub(r"(\\*)(%|&|#|_)", _esc_special, work)

        # Restore stashed commands in a single O(N) pass
        if protected:
            esc_pat = re.compile(rf"{re.escape(esc_prefix)}(\d+)\uE001")
            work = esc_pat.sub(lambda m: protected[int(m.group(1))], work)
        return cls._neutralize_dangerous_latex(work)

    @staticmethod
    def export_markdown(content: str, output_path: str):
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(content)

    @staticmethod
    def extract_latex_envelope(latex_content: str) -> Dict[str, Any]:
        """Extract lossless LaTeX preamble, chapter-mode flag, and bibliography tail in O(N) time."""
        src = (latex_content or "").replace("\r\n", "\n")
        doc_open = src.find("\\begin{document}")
        if doc_open == -1:
            return {}
        body_start = doc_open + len("\\begin{document}")
        doc_close = src.find("\\end{document}", body_start)
        if doc_close == -1:
            return {}
        preamble = src[:doc_open].rstrip()
        raw_body = src[body_start:doc_close]
        has_maketitle = bool(re.search(r'\\maketitle\b', raw_body))
        uses_chapters = bool(re.search(r'\\chapter\*?\{', raw_body))
        bib_lines_raw = re.findall(
            r'^[ \t]*\\(?:bibliographystyle|bibliography|printbibliography|addbibresource)(?:\[[^\]\n]*\])?(?:\{[^}\n]*\})?[ \t]*$',
            raw_body,
            flags=re.MULTILINE,
        )
        # Deduplicate identical bibliography directives preserving order
        seen_bib = set()
        bib_lines: List[str] = []
        for bl in bib_lines_raw:
            norm_bl = bl.strip()
            if norm_bl and norm_bl not in seen_bib:
                seen_bib.add(norm_bl)
                bib_lines.append(norm_bl)
        return {
            "preamble": preamble,
            "has_maketitle": has_maketitle,
            "uses_chapters": uses_chapters,
            "bib_block": "\n".join(bib_lines).strip(),
        }

    @classmethod
    def export_latex(cls, content: str, output_path: Optional[str] = None,
                     title: str = "Manuscript", author: str = "Author",
                     ref_manager=None, bib_filename: str = "references.bib",
                     latex_envelope: Optional[Dict[str, Any]] = None,
                     asset_dir: Optional[str] = None,
                     render_mermaid: bool = True,
                     mermaid_theme: str = "light",
                     mermaid_prefix: str = "mermaid_fig") -> str:
        """
        Generates clean Overleaf-compatible LaTeX document.
        Converts Markdown headings, pipe tables (booktabs), figures with {#label opts},
        bold/italics, lists, Portrait <-> Landscape section breaks (`<!-- section:landscape -->`
        / `<!-- section:portrait -->` -> `\\begin{landscape}`/`\\end{landscape}` with
        `\\usepackage{pdflscape}`), and citations ([@key] -> \\cite{key}; [pre @k1, post; @k2]
        -> \\parencites[pre][post]{k1}{k2}). When `render_mermaid=True` and an asset directory
        (`asset_dir` or `output_path` parent directory) is available, renders ```mermaid```
        blocks into `.svg` (+ 600-DPI `.png` companion) figures with `\\includegraphics`.
        Preserves language-tagged fenced code blocks as syntax-highlighted
        \\begin{lstlisting}[language=...] with xcolor/listings preamble, untagged fences as
        \\begin{verbatim}...\\end{verbatim}, properly escapes inline code in \\texttt{...},
        preserves LaTeX math environments, and reattaches an optional `latex_envelope`
        for lossless LaTeX <-> Markdown <-> Word round-tripping.
        """
        envelope = dict(latex_envelope or {})
        uses_chapters = bool(envelope.get("uses_chapters", False))

        # Strip user-supplied PUA sentinel delimiters AND bind all internal sentinels
        # to a per-call random nonce so crafted input can never forge duplicate blocks.
        normalized_input = (
            content.replace("\r\n", "\n")
            .replace("\uE000", "")
            .replace("\uE001", "")
        )
        sentinel_nonce = secrets.token_hex(8)
        s_pref = f"\uE000MW{sentinel_nonce}"

        # 0. When asset_dir or output_path is provided and render_mermaid=True, convert
        #    ```mermaid ... ``` fences into rendered .svg (+ 600-DPI .png companion) LaTeX figures.
        target_mermaid_dir: Optional[str] = None
        mermaid_rel_dir = ""
        if render_mermaid and "```mermaid" in normalized_input:
            if asset_dir:
                target_mermaid_dir = os.path.abspath(asset_dir)
                if output_path:
                    out_parent = os.path.dirname(os.path.abspath(output_path))
                    try:
                        rel_cand = os.path.relpath(target_mermaid_dir, out_parent).replace("\\", "/")
                        if not rel_cand.startswith("..") and not os.path.isabs(rel_cand):
                            mermaid_rel_dir = "" if rel_cand == "." else rel_cand
                    except ValueError as exc:
                        log_suppressed(_logger, "Could not compute relative Mermaid asset path", exc)
            elif output_path:
                target_mermaid_dir = os.path.dirname(os.path.abspath(output_path))

        if target_mermaid_dir:
            normalized_input, _mermaid_assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                normalized_input,
                asset_dir=target_mermaid_dir,
                prefix=mermaid_prefix,
                fmt="latex",
                theme=mermaid_theme,
                emit_png_companion=True,
                rel_dir=mermaid_rel_dir,
            )

        # 1. Protect fenced code blocks FIRST (strictly O(N) line scanner with precomputed close fences)
        # Use Unicode PUA sentinels (\uE000...\uE001) so placeholders contain ZERO %, _, *, &, #
        # and can never be corrupted by LaTeX escaping or Markdown regexes.
        code_placeholders: List[Tuple[str, str, str]] = []

        def _parse_fence_info(info: str) -> Tuple[str, str]:
            info_s = (info or "").strip()
            if not info_s:
                return "", ""
            caption = ""
            if "=" in info_s:
                m_cap = re.search(r'(?:caption|title)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')', info_s)
                if m_cap:
                    caption = (m_cap.group(1) if m_cap.group(1) is not None else m_cap.group(2)).strip()
                    info_s = (info_s[: m_cap.start()] + " " + info_s[m_cap.end() :]).strip()
            return info_s, caption

        def _replace_fenced_code_linear(src_text: str) -> str:
            if "```" not in src_text:
                return src_text
            lines_in = src_text.split("\n")
            n_lines = len(lines_in)
            close_lines = [idx_l for idx_l, ln in enumerate(lines_in) if ln.strip(" \t") == "```"]
            if not close_lines:
                return src_text
            out_lines: List[str] = []
            c_ptr = 0
            n_close = len(close_lines)
            i = 0
            while i < n_lines:
                lstrip_ln = lines_in[i].lstrip(" \t")
                if lstrip_ln.startswith("```") and i + 1 < n_lines:
                    while c_ptr < n_close and close_lines[c_ptr] <= i:
                        c_ptr += 1
                    if c_ptr >= n_close:
                        out_lines.extend(lines_in[i:])
                        break
                    close_i = close_lines[c_ptr]
                    raw_lang, caption = _parse_fence_info(lstrip_ln[3:])
                    code_body = "\n".join(lines_in[i + 1 : close_i])
                    idx = len(code_placeholders)
                    code_placeholders.append((raw_lang, caption, code_body))
                    out_lines.append(f"\n{s_pref}CODEEXP{idx}\uE001\n")
                    i = close_i + 1
                    continue
                out_lines.append(lines_in[i])
                i += 1
            return "\n".join(out_lines)

        content_safe = _replace_fenced_code_linear(normalized_input)

        # 1b. Protect raw preserved LaTeX float/table environments (strictly O(N) monotonic close-watermark scanner)
        raw_latex_placeholders: List[str] = []

        def _replace_raw_latex_linear(src_text: str) -> str:
            if "\\begin{" not in src_text or "\\end{" not in src_text:
                return src_text
            out_r: List[str] = []
            pos = 0
            n_len = len(src_text)
            next_end_map: Dict[str, int] = {}
            next_cb = -2
            while pos < n_len:
                m = cls._RAW_LATEX_OPEN_RE.search(src_text, pos)
                if not m:
                    out_r.append(src_text[pos:])
                    break
                env = m.group(1)
                cur = m.end()
                if cur < n_len and src_text[cur] == "[":
                    if next_cb != -1 and next_cb < cur + 1:
                        next_cb = src_text.find("]", cur + 1)
                    if next_cb != -1:
                        cur = next_cb + 1
                end_tag = f"\\end{{{env}}}"
                end_idx = next_end_map.get(env, -2)
                if end_idx != -1 and end_idx < cur:
                    end_idx = src_text.find(end_tag, cur)
                    next_end_map[env] = end_idx
                if end_idx == -1:
                    out_r.append(src_text[pos : m.end()])
                    pos = m.end()
                    continue
                idx = len(raw_latex_placeholders)
                raw_latex_placeholders.append(
                    cls._neutralize_dangerous_latex(
                        src_text[m.start() : end_idx + len(end_tag)],
                        allow_safe_relative_input=bool(envelope),
                    )
                )
                out_r.append(src_text[pos : m.start()])
                out_r.append(f"\n{s_pref}RAWLATEX{idx}\uE001\n")
                pos = end_idx + len(end_tag)
            return "".join(out_r)

        content_safe = _replace_raw_latex_linear(content_safe)

        # 1c. Protect mid-document Portrait <-> Landscape & Per-Section Page Numbering markers
        content_safe = re.sub(
            r'<!--\s*section\s*:\s*landscape\s*-->',
            f"\n{s_pref}SECLANDSCAPE\uE001\n",
            content_safe,
            flags=re.IGNORECASE,
        )
        content_safe = re.sub(
            r'<!--\s*section\s*:\s*portrait\s*-->',
            f"\n{s_pref}SECPORTRAIT\uE001\n",
            content_safe,
            flags=re.IGNORECASE,
        )

        pagenum_placeholders: List[Dict[str, Any]] = []

        def _save_titlepage_marker(_m: re.Match) -> str:
            idx = len(pagenum_placeholders)
            pagenum_placeholders.append({"kind": "titlepage"})
            return f"\n{s_pref}SECPGNUM{idx}\uE001\n"

        def _save_pagenum_marker(m: re.Match) -> str:
            idx = len(pagenum_placeholders)
            raw_fmt = m.group(1).strip()
            if raw_fmt in ("roman", "Roman", "alph", "Alph"):
                norm_fmt = raw_fmt
            elif raw_fmt.lower() in ("none", "gobble"):
                norm_fmt = "none"
            else:
                norm_fmt = "arabic"
            start_v = int(m.group(2)) if m.group(2) else None
            pagenum_placeholders.append({"kind": "page_number", "fmt": norm_fmt, "start": start_v})
            return f"\n{s_pref}SECPGNUM{idx}\uE001\n"

        content_safe = re.sub(
            r'<!--\s*section\s*:\s*titlepage-unnumbered\s*-->',
            _save_titlepage_marker,
            content_safe,
            flags=re.IGNORECASE,
        )
        content_safe = re.sub(
            r'<!--\s*[Ss][Ee][Cc][Tt][Ii][Oo][Nn]\s*:\s*[Pp][Aa][Gg][Ee]-[Nn][Uu][Mm][Bb][Ee][Rr]\s+'
            r'(roman|Roman|arabic|Arabic|alph|Alph|none|None|gobble|Gobble)'
            r'(?:\s+[Ss][Tt][Aa][Rr][Tt]\s*=\s*(\d+))?\s*-->',
            _save_pagenum_marker,
            content_safe,
        )

        # 2. Protect inline `code` BEFORE math and Markdown bold/italic scanners (strictly O(N))
        inline_code_placeholders: List[str] = []

        def _save_inline_code_str(code_span: str) -> str:
            idx = len(inline_code_placeholders)
            inline_code_placeholders.append(code_span)
            return f"{s_pref}INLCODEEXP{idx}\uE001"

        content_safe = cls._replace_inline_code_linear(content_safe, _save_inline_code_str)

        # 3. Protect math blocks from markdown alterations (strictly O(N) linear scanners)
        math_placeholders: List[str] = []

        def _save_math_str(math_text: str) -> str:
            idx = len(math_placeholders)
            math_placeholders.append(math_text)
            return f"{s_pref}MATHEXP{idx}\uE001"

        content_safe = cls._replace_math_spans_linear(content_safe, _save_math_str)

        # 4. Protect lossless table metadata comments (<!-- mw-table: {...} -->) in strictly O(N) time
        table_meta_placeholders: List[Dict[str, Any]] = []

        def _replace_table_meta_linear(src_text: str) -> str:
            if "mw-table:" not in src_text:
                return src_text
            out_m: List[str] = []
            pos = 0
            n_len = len(src_text)
            next_end = -2
            end_last_non_ws = -1
            while pos < n_len:
                m = cls._MW_TABLE_OPEN_RE.search(src_text, pos)
                if not m:
                    out_m.append(src_text[pos:])
                    break
                brace_start = m.end() - 1
                if next_end != -1 and next_end < brace_start + 1:
                    next_end = src_text.find("-->", brace_start + 1)
                    if next_end != -1:
                        k = next_end - 1
                        while k >= 0 and src_text[k].isspace():
                            k -= 1
                        end_last_non_ws = k
                if next_end == -1:
                    out_m.append(src_text[pos:])
                    break
                if end_last_non_ws > brace_start and src_text[end_last_non_ws] == "}":
                    raw_json = src_text[brace_start : end_last_non_ws + 1]
                    try:
                        parsed_meta = json.loads(raw_json)
                        if not isinstance(parsed_meta, dict):
                            parsed_meta = {}
                    except Exception as exc:
                        log_suppressed(_logger, "Invalid mw-table JSON metadata comment; ignoring metadata", exc)
                        parsed_meta = {}
                    idx = len(table_meta_placeholders)
                    table_meta_placeholders.append(parsed_meta)
                    out_m.append(src_text[pos : m.start()])
                    out_m.append(f"{s_pref}TABMETA{idx}\uE001")
                    pos = next_end + 3
                else:
                    out_m.append(src_text[pos : m.end()])
                    pos = m.end()
            return "".join(out_m)

        content_safe = _replace_table_meta_linear(content_safe)

        # 5. Per-line / per-cell inline Markdown -> LaTeX helper.
        # Runs AFTER block-level parsing (so '* First item\n* Second item' bullet lists are NEVER
        # misparsed as *italic* across lines!), and escapes bare %, &, #, _ outside protected spans.
        inline_protected_blocks: List[str] = []

        def _stash_inline_block(tex_frag: str) -> str:
            idx = len(inline_protected_blocks)
            inline_protected_blocks.append(tex_frag)
            return f"{s_pref}INLBLK{idx}\uE001"

        def _convert_rich_citations_str(raw_inner: str) -> str:
            inner = raw_inner.strip()
            # Plain [@key] or [@key1; @key2] handled by simple converter for 100% backward compatibility
            if re.fullmatch(r'@[a-zA-Z0-9_\-]+(?:\s*[;,]\s*@?[a-zA-Z0-9_\-]+)*', inner):
                keys = [k.strip().lstrip('@') for k in re.split(r'[;,]', inner) if k.strip()]
                return _stash_inline_block(f"\\cite{{{', '.join(keys)}}}")
            segments = [s.strip() for s in inner.split(';') if s.strip()]
            parsed_segs: List[Tuple[str, str, str]] = []
            for seg in segments:
                m_seg = re.match(r'^(.*?)@([a-zA-Z0-9_\-]+)(?:\s*,\s*(.*))?$', seg)
                if not m_seg:
                    return f"[{raw_inner}]"
                pre = m_seg.group(1).strip()
                key = m_seg.group(2).strip()
                post = (m_seg.group(3) or "").strip()
                parsed_segs.append((pre, key, post))
            if not parsed_segs:
                return f"[{raw_inner}]"
            if len(parsed_segs) == 1:
                pre, key, post = parsed_segs[0]
                if pre and post:
                    return _stash_inline_block(f"\\parencite[{pre}][{post}]{{{key}}}")
                if post:
                    return _stash_inline_block(f"\\parencite[{post}]{{{key}}}")
                if pre:
                    return _stash_inline_block(f"\\parencite[{pre}][]{{{key}}}")
                return _stash_inline_block(f"\\cite{{{key}}}")
            parts = []
            for pre, key, post in parsed_segs:
                if pre and post:
                    parts.append(f"[{pre}][{post}]{{{key}}}")
                elif post:
                    parts.append(f"[{post}]{{{key}}}")
                elif pre:
                    parts.append(f"[{pre}][]{{{key}}}")
                else:
                    parts.append(f"{{{key}}}")
            return _stash_inline_block("\\parencites" + "".join(parts))

        def md_img_to_latex(raw_alt: str, raw_path: str, raw_attrs: str = "") -> str:
            alt = raw_alt.strip()
            path = raw_path.strip()
            attrs = (raw_attrs or "").strip()
            cap = cls._escape_latex_prose(alt) if alt else "Figure"
            stem = os.path.splitext(os.path.basename(path))[0]
            clean_lbl = f"fig:{re.sub(r'[^a-zA-Z0-9_]', '', stem.lower()) or 'fig'}"
            safe_path_raw = path.replace("{", " ").replace("}", " ").replace("[", " ").replace("]", " ")
            safe_path = cls._neutralize_dangerous_latex(safe_path_raw).replace("%", r"\%").replace("#", r"\#").strip()
            img_opts = "width=0.8\\linewidth"
            if attrs:
                m_id = re.search(r'#([a-zA-Z0-9_:\-]+)', attrs)
                if m_id:
                    clean_lbl = m_id.group(1)
                    attrs = (attrs[:m_id.start()] + " " + attrs[m_id.end():]).strip()
                if attrs:
                    # Strip '[' / ']' and '{' / '}' BEFORE neutralizing dangerous TeX primitives so option breakout is impossible
                    cleaned_opts = (
                        attrs.replace("[", " ")
                        .replace("]", " ")
                        .replace("{", " ")
                        .replace("}", " ")
                    )
                    cleaned_opts = re.sub(r"\s+", " ", cls._neutralize_dangerous_latex(cleaned_opts)).strip()
                    if cleaned_opts:
                        img_opts = cleaned_opts
            return _stash_inline_block(
                f"\n\\begin{{figure}}[htbp]\n"
                f"  \\centering\n"
                f"  \\includegraphics[{img_opts}]{{{safe_path}}}\n"
                f"  \\caption{{{cap}}}\n"
                f"  \\label{{{clean_lbl}}}\n"
                f"\\end{{figure}}\n"
            )

        def _convert_inline_md(fragment: str) -> str:
            if not fragment:
                return ""
            s = cls._neutralize_dangerous_latex(fragment)
            s = cls._replace_rich_citations_linear(s, _convert_rich_citations_str)
            s = cls._replace_md_images_linear(s, md_img_to_latex)
            # Hyperlinks: strictly O(N) linear scanner; sanitize URL against TeX breakout/primitives
            s = cls._replace_md_links_linear(
                s,
                lambda lbl, url: _stash_inline_block(
                    f"\\href{{{cls._sanitize_latex_url(url)}}}{{{cls._escape_latex_prose(lbl)}}}"
                ),
            )
            # Bold & italic strictly within the current line/cell via O(N) linear scanner
            s = cls._replace_bold_italic_linear(s)
            # Escape bare %, &, #, _ outside protected commands/math/code
            s = cls._escape_latex_prose(s)
            return s

        # Build body lines BEFORE assembling the preamble so \usepackage{listings}/\usepackage{xcolor}
        # and \usepackage{pdflscape} are emitted only when actually used.
        body_lines: List[str] = []
        has_code_blocks = bool(code_placeholders)
        uses_landscape = False
        uses_diagbox = False
        in_landscape = False
        in_code = False
        in_code_env = "verbatim"
        in_itemize = False
        in_enumerate = False
        pending_table_meta: Optional[Dict[str, Any]] = None

        s_pref_re = re.escape(s_pref)
        pgnum_line_re = re.compile(rf"{s_pref_re}SECPGNUM(\d+)\uE001")
        tmeta_line_re = re.compile(rf"{s_pref_re}TABMETA(\d+)\uE001")
        raw_line_re = re.compile(rf"{s_pref_re}RAWLATEX(\d+)\uE001")
        code_line_re = re.compile(rf"{s_pref_re}CODEEXP(\d+)\uE001")
        end_code_env_re = re.compile(r"\\end\s*\{\s*(verbatim|lstlisting)\s*\}", re.IGNORECASE)

        def _sanitize_code_payload(raw_code: str) -> str:
            if "\\" not in raw_code and "^^" not in raw_code:
                return raw_code
            neutral = end_code_env_re.sub(r"\\textbackslash{}end{\1}", raw_code) if "\\end" in raw_code.lower() else raw_code
            return cls._neutralize_dangerous_latex(neutral)

        def _sanitize_code_caption(raw_cap: str) -> str:
            if not raw_cap:
                return raw_cap
            return (
                cls._neutralize_dangerous_latex(cls._escape_latex_metadata(raw_cap))
                .replace("[", "{[}")
                .replace("]", "{]}")
            )

        raw_lines = content_safe.split("\n")
        line_idx = 0
        while line_idx < len(raw_lines):
            line = raw_lines[line_idx]
            stripped = line.strip()
            line_idx += 1

            if s_pref in stripped:
                if stripped == f"{s_pref}SECLANDSCAPE\uE001":
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    if not in_landscape:
                        body_lines.append("\\begin{landscape}")
                        in_landscape = True
                        uses_landscape = True
                    continue

                if stripped == f"{s_pref}SECPORTRAIT\uE001":
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    if in_landscape:
                        body_lines.append("\\end{landscape}")
                        in_landscape = False
                    continue

                m_pgnum = pgnum_line_re.fullmatch(stripped)
                if m_pgnum:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    pg_spec = pagenum_placeholders[int(m_pgnum.group(1))]
                    if pg_spec["kind"] == "titlepage":
                        body_lines.append("\\thispagestyle{empty}")
                    else:
                        fmt = pg_spec["fmt"]
                        latex_fmt = "gobble" if fmt == "none" else fmt
                        body_lines.append(f"\\pagenumbering{{{latex_fmt}}}")
                        if pg_spec.get("start") is not None:
                            body_lines.append(f"\\setcounter{{page}}{{{max(1, int(pg_spec['start']))}}}")
                    continue

                m_tmeta = tmeta_line_re.fullmatch(stripped)
                if m_tmeta:
                    pending_table_meta = table_meta_placeholders[int(m_tmeta.group(1))]
                    continue

                m_raw = raw_line_re.fullmatch(stripped)
                if m_raw:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    body_lines.append(raw_latex_placeholders[int(m_raw.group(1))])
                    continue

                m_code = code_line_re.fullmatch(stripped)
                if m_code:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    code_idx = int(m_code.group(1))
                    raw_lang, caption, code_body = code_placeholders[code_idx]
                    safe_code_body = _sanitize_code_payload(code_body)
                    safe_code_caption = _sanitize_code_caption(caption)
                    if raw_lang:
                        opts = latex_listings_options(raw_lang, caption=safe_code_caption)
                        begin_lst = f"\\begin{{lstlisting}}[{opts}]" if opts else "\\begin{lstlisting}"
                        body_lines.append(begin_lst)
                        body_lines.append(safe_code_body)
                        body_lines.append("\\end{lstlisting}")
                    else:
                        body_lines.append("\\begin{verbatim}")
                        body_lines.append(safe_code_body)
                        body_lines.append("\\end{verbatim}")
                    continue

            if stripped.startswith("```"):
                has_code_blocks = True
                if in_code:
                    body_lines.append(f"\\end{{{in_code_env}}}")
                    in_code = False
                    in_code_env = "verbatim"
                else:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    raw_lang, caption = _parse_fence_info(stripped[3:])
                    safe_code_caption = _sanitize_code_caption(caption)
                    if raw_lang:
                        opts = latex_listings_options(raw_lang, caption=safe_code_caption)
                        begin_lst = f"\\begin{{lstlisting}}[{opts}]" if opts else "\\begin{lstlisting}"
                        body_lines.append(begin_lst)
                        in_code_env = "lstlisting"
                    else:
                        body_lines.append("\\begin{verbatim}")
                        in_code_env = "verbatim"
                    in_code = True
                continue

            if in_code:
                body_lines.append(_sanitize_code_payload(line))
                continue

            # Detect Markdown pipe tables (header row + separator row + optional data rows)
            if (
                stripped.startswith("|")
                and stripped.endswith("|")
                and line_idx < len(raw_lines)
                and re.fullmatch(r'\|[\s:\-|]+\|', raw_lines[line_idx].strip())
                and "-" in raw_lines[line_idx]
            ):
                if in_itemize:
                    body_lines.append("\\end{itemize}")
                    in_itemize = False
                if in_enumerate:
                    body_lines.append("\\end{enumerate}")
                    in_enumerate = False

                def _split_md_row(row_s: str) -> List[str]:
                    inner_row = row_s.strip()
                    if inner_row.startswith("|"):
                        inner_row = inner_row[1:]
                    if inner_row.endswith("|"):
                        inner_row = inner_row[:-1]
                    cells_out: List[str] = []
                    buf: List[str] = []
                    b_depth = 0
                    c_depth = 0
                    i_pos = 0
                    n_len = len(inner_row)
                    while i_pos < n_len:
                        ch = inner_row[i_pos]
                        if ch == "\\" and i_pos + 1 < n_len and inner_row[i_pos + 1] == "|":
                            buf.append("|")
                            i_pos += 2
                            continue
                        if ch == "[":
                            b_depth += 1
                            buf.append(ch)
                        elif ch == "]" and b_depth > 0:
                            b_depth -= 1
                            buf.append(ch)
                        elif ch == "{":
                            c_depth += 1
                            buf.append(ch)
                        elif ch == "}" and c_depth > 0:
                            c_depth -= 1
                            buf.append(ch)
                        elif ch == "|" and b_depth == 0 and c_depth == 0:
                            cells_out.append("".join(buf).strip())
                            buf = []
                        else:
                            buf.append(ch)
                        i_pos += 1
                    cells_out.append("".join(buf).strip())
                    return cells_out

                header_cells = _split_md_row(stripped)
                sep_cells = _split_md_row(raw_lines[line_idx].strip())
                line_idx += 1  # consume separator line
                data_rows: List[List[str]] = []
                while line_idx < len(raw_lines):
                    nxt = raw_lines[line_idx].strip()
                    if nxt.startswith("|") and nxt.endswith("|") and len(nxt) > 2:
                        data_rows.append(_split_md_row(nxt))
                        line_idx += 1
                    else:
                        break

                ncols = max(len(header_cells), max((len(r) for r in data_rows), default=0), 1)
                meta = pending_table_meta or {}
                pending_table_meta = None
                inferred = []
                for ci in range(ncols):
                    sc = sep_cells[ci] if ci < len(sep_cells) else "---"
                    if sc.startswith(":") and sc.endswith(":"):
                        inferred.append("c")
                    elif sc.endswith(":"):
                        inferred.append("r")
                    else:
                        inferred.append("l")
                inferred_col_spec = "".join(inferred)
                raw_col_spec = str(meta.get("cols") or "").strip()
                if raw_col_spec:
                    from ..data_studio.table_exporter import TableExporter

                    try:
                        col_spec = TableExporter._sanitize_col_spec(raw_col_spec) or inferred_col_spec
                    except ValueError as exc:
                        log_suppressed(_logger, f"Rejected unsafe mw-table cols spec {raw_col_spec!r}; falling back", exc)
                        col_spec = inferred_col_spec
                else:
                    col_spec = inferred_col_spec

                def _convert_table_cell(raw_cell: str) -> str:
                    nonlocal uses_diagbox
                    m_diag = re.fullmatch(
                        r"\[\[\s*diag\s*:\s*([^|\]]+)\|\s*([^\]]+)\s*\]\]",
                        raw_cell.strip(),
                        flags=re.IGNORECASE,
                    )
                    if m_diag:
                        uses_diagbox = True
                        return f"\\diagbox{{{_convert_inline_md(m_diag.group(1).strip())}}}{{{_convert_inline_md(m_diag.group(2).strip())}}}"
                    if "\\diagbox" in raw_cell:
                        uses_diagbox = True
                        return cls._neutralize_dangerous_latex(raw_cell.strip())
                    return _convert_inline_md(raw_cell)

                def _pad_row(cells: List[str]) -> str:
                    padded = list(cells) + [""] * max(0, ncols - len(cells))
                    converted = [_convert_table_cell(c) for c in padded[:ncols]]
                    return " & ".join(converted) + " \\\\"

                tab_outer = "table*" if meta.get("starred") else "table"
                tab_inner = str(meta.get("env") or "tabular").strip()
                if tab_inner not in ("tabular", "tabularx", "tabulary", "tabular*"):
                    tab_inner = "tabular"
                raw_tab_width = str(meta.get("width") or "").strip()
                if raw_tab_width:
                    if cls._SAFE_MW_TABLE_WIDTH_RE.fullmatch(raw_tab_width):
                        tab_width = raw_tab_width
                    else:
                        _logger.warning(
                            "Rejected unsafe mw-table width %r; falling back to \\textwidth",
                            raw_tab_width,
                        )
                        tab_width = r"\textwidth"
                elif tab_inner in ("tabularx", "tabulary", "tabular*"):
                    tab_width = r"\textwidth"
                else:
                    tab_width = ""

                body_lines.append(f"\\begin{{{tab_outer}}}[htbp]")
                body_lines.append("  \\centering")
                if meta.get("caption"):
                    body_lines.append(f"  \\caption{{{cls._escape_latex_prose(str(meta['caption']))}}}")
                if meta.get("label"):
                    safe_tab_lbl = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(meta["label"]).strip()) or "tab:table"
                    body_lines.append(f"  \\label{{{safe_tab_lbl}}}")
                if tab_inner in ("tabularx", "tabulary", "tabular*") and tab_width:
                    body_lines.append(f"  \\begin{{{tab_inner}}}{{{tab_width}}}{{{col_spec}}}")
                else:
                    body_lines.append(f"  \\begin{{{tab_inner}}}{{{col_spec}}}")
                body_lines.append("    \\toprule")
                body_lines.append(f"    {_pad_row(header_cells)}")
                body_lines.append("    \\midrule")
                for dr in data_rows:
                    body_lines.append(f"    {_pad_row(dr)}")
                body_lines.append("    \\bottomrule")
                body_lines.append(f"  \\end{{{tab_inner}}}")
                body_lines.append(f"\\end{{{tab_outer}}}")
                continue

            # Parse unordered bullet lists ('- ' or '* ') BEFORE inline italic conversion!
            if stripped.startswith("- ") or stripped.startswith("* "):
                if not in_itemize:
                    if in_enumerate:
                        body_lines.append("\\end{enumerate}")
                        in_enumerate = False
                    body_lines.append("\\begin{itemize}")
                    in_itemize = True
                body_lines.append(f"  \\item {_convert_inline_md(stripped[2:])}")
                continue
            elif in_itemize and not stripped.startswith("- ") and not stripped.startswith("* ") and stripped:
                body_lines.append("\\end{itemize}")
                in_itemize = False

            if re.match(r'^\d+\.\s+', stripped):
                if not in_enumerate:
                    if in_itemize:
                        body_lines.append("\\end{itemize}")
                        in_itemize = False
                    body_lines.append("\\begin{enumerate}")
                    in_enumerate = True
                item_text = re.sub(r'^\d+\.\s+', '', stripped)
                body_lines.append(f"  \\item {_convert_inline_md(item_text)}")
                continue
            elif in_enumerate and stripped:
                body_lines.append("\\end{enumerate}")
                in_enumerate = False

            if uses_chapters:
                if stripped.startswith("##### "):
                    body_lines.append(f"\\paragraph{{{_convert_inline_md(stripped[6:])}}}")
                elif stripped.startswith("#### "):
                    body_lines.append(f"\\subsubsection{{{_convert_inline_md(stripped[5:])}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsection{{{_convert_inline_md(stripped[4:])}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\section{{{_convert_inline_md(stripped[3:])}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\chapter{{{_convert_inline_md(stripped[2:])}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{_convert_inline_md(stripped[2:])}\n\\end{{quote}}")
                elif stripped.startswith("%") and envelope:
                    body_lines.append(cls._neutralize_dangerous_latex(stripped))
                else:
                    body_lines.append(_convert_inline_md(stripped))
            else:
                if stripped.startswith("#### "):
                    body_lines.append(f"\\paragraph{{{_convert_inline_md(stripped[5:])}}}")
                elif stripped.startswith("### "):
                    body_lines.append(f"\\subsubsection{{{_convert_inline_md(stripped[4:])}}}")
                elif stripped.startswith("## "):
                    body_lines.append(f"\\subsection{{{_convert_inline_md(stripped[3:])}}}")
                elif stripped.startswith("# "):
                    body_lines.append(f"\\section{{{_convert_inline_md(stripped[2:])}}}")
                elif stripped.startswith("> "):
                    body_lines.append(f"\\begin{{quote}}\n{_convert_inline_md(stripped[2:])}\n\\end{{quote}}")
                elif stripped.startswith("%") and envelope:
                    body_lines.append(cls._neutralize_dangerous_latex(stripped))
                else:
                    body_lines.append(_convert_inline_md(stripped))

        if in_itemize:
            body_lines.append("\\end{itemize}")
        if in_enumerate:
            body_lines.append("\\end{enumerate}")
        if in_code:
            body_lines.append(f"\\end{{{in_code_env}}}")
        if in_landscape:
            body_lines.append("\\end{landscape}")
            in_landscape = False

        preserved_preamble = cls._neutralize_dangerous_latex(
            str(envelope.get("preamble") or "").strip(),
            allow_safe_usepackage=True,
        )
        if preserved_preamble:
            tex_lines = [preserved_preamble]
            if uses_landscape and "\\usepackage{pdflscape}" not in preserved_preamble and "\\usepackage{lscape}" not in preserved_preamble:
                tex_lines.append("\\usepackage{pdflscape}")
            if uses_diagbox and "\\usepackage{diagbox}" not in preserved_preamble:
                tex_lines.append("\\usepackage{diagbox}")
            if has_code_blocks and "\\usepackage{listings}" not in preserved_preamble:
                tex_lines.append("\\usepackage{listings}")
                if "\\usepackage{xcolor}" not in preserved_preamble:
                    tex_lines.append("\\usepackage{xcolor}")
                tex_lines.append(build_latex_lstset_preamble())
            tex_lines.append("\\begin{document}")
            if envelope.get("has_maketitle", False):
                tex_lines.append("\\maketitle")
            tex_lines.append("")
        else:
            tex_lines = [
                "\\documentclass[11pt,a4paper]{article}",
                "\\usepackage[utf8]{inputenc}",
                "\\usepackage{amsmath,amsfonts,amssymb}",
                "\\usepackage{graphicx}",
                "\\usepackage{hyperref}",
                "\\usepackage{booktabs}",
                "\\usepackage{cite}",
            ]
            if uses_landscape:
                tex_lines.append("\\usepackage{pdflscape}")
            if uses_diagbox:
                tex_lines.append("\\usepackage{diagbox}")
            if has_code_blocks:
                tex_lines.append("\\usepackage{listings}")
                tex_lines.append("\\usepackage{xcolor}")
                tex_lines.append(build_latex_lstset_preamble())
            tex_lines.extend([
                f"\\title{{{cls._escape_latex_metadata(title)}}}",
                f"\\author{{{cls._escape_latex_metadata(author)}}}",
                "\\date{\\today}",
                "\\begin{document}",
                "\\maketitle",
                "",
            ])
        tex_lines.extend(body_lines)

        # Bibliography support (deduplicated against body so \printbibliography never multiplies!)
        body_joined = "\n".join(body_lines)
        inl_blk_re = re.compile(rf"{s_pref_re}INLBLK(\d+)\uE001")
        if inline_protected_blocks:
            body_joined = inl_blk_re.sub(
                lambda m: inline_protected_blocks[int(m.group(1))],
                body_joined,
            )
        has_citations = bool(re.search(r'\\(?:paren|text|auto)?cites?\b', body_joined))
        preserved_bib = cls._neutralize_dangerous_latex(str(envelope.get("bib_block") or "").strip())
        if preserved_bib:
            dedup_bib = [
                bl.strip()
                for bl in preserved_bib.splitlines()
                if bl.strip() and bl.strip() not in body_joined
            ]
            if dedup_bib:
                tex_lines.append("")
                tex_lines.extend(dedup_bib)
        elif has_citations or ref_manager is not None:
            if "\\bibliography{" not in body_joined and "\\printbibliography" not in body_joined:
                bib_basename = re.sub(r"[^A-Za-z0-9_.:-]+", "_", os.path.splitext(os.path.basename(bib_filename))[0]) or "references"
                tex_lines.append("")
                tex_lines.append("\\bibliographystyle{plain}")
                tex_lines.append(f"\\bibliography{{{bib_basename}}}")

        tex_lines.append("")
        tex_lines.append("\\end{document}")

        raw_tex = "\n".join(tex_lines)

        # Single-pass O(N) restoration of protected inline blocks (up to 2 passes if nested inside href/figure)
        if inline_protected_blocks:
            safe_inlblks = [cls._neutralize_dangerous_latex(b) for b in inline_protected_blocks]
            for _ in range(2):
                if f"{s_pref}INLBLK" not in raw_tex:
                    break
                raw_tex = inl_blk_re.sub(lambda m: safe_inlblks[int(m.group(1))], raw_tex)

        # Single-pass O(N) restoration of inline code, math blocks, and raw LaTeX blocks
        if inline_code_placeholders or math_placeholders or raw_latex_placeholders:
            escaped_codes = [f"\\texttt{{{escape_latex_inline_code(cs)}}}" for cs in inline_code_placeholders]
            norm_maths: List[str] = []
            for math_code in math_placeholders:
                normalized_math = cls._neutralize_dangerous_latex(math_code)
                if normalized_math.startswith("$$") and normalized_math.endswith("$$"):
                    inner = normalized_math[2:-2].strip()
                    normalized_math = f"\\[\n{inner}\n\\]"
                norm_maths.append(normalized_math)
            safe_raws = [
                cls._neutralize_dangerous_latex(rb, allow_safe_relative_input=bool(envelope))
                for rb in raw_latex_placeholders
            ]

            restore_re = re.compile(rf"{s_pref_re}(INLCODEEXP|MATHEXP|RAWLATEX)(\d+)\uE001")

            def _restore_tok(m: re.Match) -> str:
                kind = m.group(1)
                idx_v = int(m.group(2))
                if kind == "INLCODEEXP":
                    return escaped_codes[idx_v]
                if kind == "MATHEXP":
                    return norm_maths[idx_v]
                return safe_raws[idx_v]

            raw_tex = restore_re.sub(_restore_tok, raw_tex)

        if output_path:
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(raw_tex)

            # Export companion .bib if ref_manager provided
            if ref_manager is not None:
                out_dir = os.path.dirname(output_path)
                target_bib = os.path.join(out_dir, bib_filename)
                try:
                    ref_manager.export_bibtex(target_bib)
                except Exception as exc:
                    log_suppressed(_logger, f"Could not export companion BibTeX to {target_bib}", exc)

        return raw_tex

    @classmethod
    def export_latex_with_mermaid_assets(
        cls,
        content: str,
        output_dir: str,
        *,
        tex_filename: str = "manuscript.tex",
        title: str = "Manuscript",
        author: str = "Author",
        ref_manager=None,
        bib_filename: str = "references.bib",
        latex_envelope: Optional[Dict[str, Any]] = None,
        mermaid_theme: str = "light",
        mermaid_prefix: str = "mermaid_fig",
    ) -> Dict[str, Any]:
        """
        Export Markdown to Overleaf-ready LaTeX inside `output_dir`, rendering every
        ```` ```mermaid ... ``` ```` diagram to vector `.svg` + 600-DPI `.png` companion
        assets and returning the generated `.tex` path, TeX source, and asset lists.
        """
        os.makedirs(output_dir, exist_ok=True)
        processed_md, assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
            content,
            asset_dir=output_dir,
            prefix=mermaid_prefix,
            fmt="latex",
            theme=mermaid_theme,
            emit_png_companion=True,
            rel_dir="",
        )
        tex_path = os.path.join(output_dir, tex_filename)
        tex_content = cls.export_latex(
            processed_md,
            output_path=tex_path,
            title=title,
            author=author,
            ref_manager=ref_manager,
            bib_filename=bib_filename,
            latex_envelope=latex_envelope,
            render_mermaid=False,  # already rendered above so assets are not double-generated
        )
        return {
            "tex_path": tex_path,
            "tex_content": tex_content,
            "assets": assets,
            "svg_assets": [p for p in assets if p.lower().endswith(".svg")],
            "png_assets": [p for p in assets if p.lower().endswith(".png")],
        }

    @classmethod
    def export_overleaf_package(cls, content: str, output_zip_path: str,
                                title: str = "Manuscript", author: str = "Author",
                                ref_manager=None) -> str:
        """
        Creates a complete Overleaf-ready project .zip package containing main.tex,
        references.bib, and any rendered Mermaid `.svg`/600-DPI `.png` figures.
        Uploadable directly into Overleaf via 'Upload Project'.
        If `content` is already a complete LaTeX document (contains \\documentclass and
        \\begin{document}), writes it directly without double-wrapping.
        """
        bundled_figures: List[Tuple[str, bytes]] = []
        # Pass complete standalone LaTeX sources through verbatim to avoid double \documentclass wrapping
        if r"\documentclass" in content and r"\begin{document}" in content:
            tex_content = content
        elif "```mermaid" in content:
            with tempfile.TemporaryDirectory(prefix="mw_overleaf_mmd_") as tmp_fig_dir:
                fig_dir = os.path.join(tmp_fig_dir, "figures")
                processed_md, assets = MermaidRenderer.extract_and_replace_mermaid_blocks(
                    content,
                    asset_dir=fig_dir,
                    prefix="mermaid_fig",
                    fmt="latex",
                    emit_png_companion=True,
                    rel_dir="figures",
                )
                for apath in assets:
                    if os.path.isfile(apath):
                        with open(apath, "rb") as fh:
                            bundled_figures.append((f"figures/{os.path.basename(apath)}", fh.read()))
                tex_content = cls.export_latex(
                    processed_md,
                    None,
                    title=title,
                    author=author,
                    ref_manager=ref_manager,
                    bib_filename="references.bib",
                    render_mermaid=False,
                )
        else:
            tex_content = cls.export_latex(content, None, title=title, author=author,
                                           ref_manager=ref_manager, bib_filename="references.bib")

        with zipfile.ZipFile(output_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("main.tex", tex_content)

            for arc_name, raw_bytes in bundled_figures:
                zf.writestr(arc_name, raw_bytes)

            if ref_manager is not None:
                import io
                buf = io.StringIO()
                for item in ref_manager.references.values():
                    buf.write(item.to_bibtex() + "\n\n")
                zf.writestr("references.bib", buf.getvalue())
            else:
                zf.writestr("references.bib", "% Empty references bibliography for Overleaf\n")

        return output_zip_path

    @classmethod
    def _replace_latex_env_linear(
        cls,
        text: str,
        env_names: Tuple[str, ...],
        callback: Callable[[str, str, str, str, str], str],
        *,
        allow_opt_bracket: bool = False,
        allow_req_brace: bool = False,
    ) -> str:
        """
        Strictly O(N) monotonic-watermark scanner replacing ``\\begin{env}[opt]{req}...\\end{env}``.
        Callback receives ``(full_match, env_name, opt_arg, req_arg, inner_body)``.
        """
        if not text or "\\begin{" not in text or "\\end{" not in text:
            return text
        open_re = re.compile(
            r"\\begin\{(" + "|".join(re.escape(e) for e in env_names) + r")\}"
        )
        out: List[str] = []
        pos = 0
        n = len(text)
        next_end_map: Dict[str, int] = {}
        next_cb = -2
        next_cr = -2
        while pos < n:
            m = open_re.search(text, pos)
            if not m:
                out.append(text[pos:])
                break
            env = m.group(1)
            cur = m.end()
            opt_arg = ""
            req_arg = ""
            if allow_opt_bracket and cur < n and text[cur] == "[":
                if next_cb != -1 and next_cb < cur + 1:
                    next_cb = text.find("]", cur + 1)
                if next_cb != -1:
                    opt_arg = text[cur + 1 : next_cb]
                    cur = next_cb + 1
            if allow_req_brace:
                if cur >= n or text[cur] != "{":
                    out.append(text[pos : m.end()])
                    pos = m.end()
                    continue
                if next_cr != -1 and next_cr < cur + 1:
                    next_cr = text.find("}", cur + 1)
                if next_cr == -1 or next_cr == cur + 1:
                    out.append(text[pos : m.end()])
                    pos = m.end()
                    continue
                req_arg = text[cur + 1 : next_cr]
                cur = next_cr + 1
            end_tag = f"\\end{{{env}}}"
            end_idx = next_end_map.get(env, -2)
            if end_idx != -1 and end_idx < cur:
                end_idx = text.find(end_tag, cur)
                next_end_map[env] = end_idx
            if end_idx == -1:
                out.append(text[pos : m.end()])
                pos = m.end()
                continue
            full_end = end_idx + len(end_tag)
            full_match = text[m.start() : full_end]
            inner_body = text[cur:end_idx]
            out.append(text[pos : m.start()])
            out.append(callback(full_match, env, opt_arg, req_arg, inner_body))
            pos = full_end
        return "".join(out)

    @staticmethod
    def _replace_verb_linear(text: str, callback: Callable[[str], str]) -> str:
        """Strictly O(N) replacement for LaTeX ``\\verb*?<delim><body><delim>``."""
        if "\\verb" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_delim: Dict[str, int] = {}
        while pos < n:
            idx = text.find("\\verb", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + 5
            if cur < n and text[cur] == "*":
                cur += 1
            if cur >= n:
                out.append(text[pos:])
                break
            delim = text[cur]
            if delim.isalpha() or delim.isspace():
                out.append(text[pos : cur])
                pos = cur
                continue
            end_d = next_delim.get(delim, -2)
            if end_d != -1 and end_d < cur + 1:
                end_d = text.find(delim, cur + 1)
                next_delim[delim] = end_d
            if end_d == -1:
                out.append(text[pos : cur + 1])
                pos = cur + 1
                continue
            out.append(text[pos:idx])
            out.append(callback(text[cur + 1 : end_d]))
            pos = end_d + 1
        return "".join(out)

    @staticmethod
    def _replace_latex_item_linear(text: str, repl_fn: Callable[[], str]) -> str:
        """Strictly O(N) replacement for ``\\item(?:\\[[^\\]]*\\])?\\s+``."""
        if "\\item" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_cb = -2
        while pos < n:
            idx = text.find("\\item", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + 5
            if cur < n and text[cur].isalpha():
                out.append(text[pos:cur])
                pos = cur
                continue
            if cur < n and text[cur] == "[":
                if next_cb != -1 and next_cb < cur + 1:
                    next_cb = text.find("]", cur + 1)
                if next_cb != -1:
                    cur = next_cb + 1
            ws_start = cur
            while cur < n and text[cur].isspace():
                cur += 1
            if cur == ws_start:
                out.append(text[pos : idx + 5])
                pos = idx + 5
                continue
            out.append(text[pos:idx])
            out.append(repl_fn())
            pos = cur
        return "".join(out)

    @staticmethod
    def _strip_list_env_tags_linear(text: str) -> str:
        """Strictly O(N) removal of remaining ``\\begin{itemize|enumerate}[opt]`` and ``\\end{itemize|enumerate}``."""
        if "\\begin{" in text:
            open_re = re.compile(r"\\begin\{(?:itemize|enumerate)\}")
            out: List[str] = []
            pos = 0
            n = len(text)
            next_cb = -2
            while pos < n:
                m = open_re.search(text, pos)
                if not m:
                    out.append(text[pos:])
                    break
                cur = m.end()
                if cur < n and text[cur] == "[":
                    if next_cb != -1 and next_cb < cur + 1:
                        next_cb = text.find("]", cur + 1)
                    if next_cb != -1:
                        cur = next_cb + 1
                while cur < n and text[cur].isspace():
                    cur += 1
                out.append(text[pos : m.start()])
                pos = cur
            text = "".join(out)
        if "\\end{" in text:
            text = re.sub(r"\\end\{(?:itemize|enumerate)\}\s*", "", text)
        return text

    @staticmethod
    def _replace_includegraphics_linear(text: str) -> str:
        """Strictly O(N) replacement of standalone ``\\includegraphics[opt]{path}`` -> ``![](path)``."""
        if "\\includegraphics" not in text or "{" not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_cb = -2
        next_cr = -2
        while pos < n:
            idx = text.find("\\includegraphics", pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + len("\\includegraphics")
            if cur < n and text[cur] == "[":
                if next_cb != -1 and next_cb < cur + 1:
                    next_cb = text.find("]", cur + 1)
                if next_cb != -1:
                    cur = next_cb + 1
            if cur >= n or text[cur] != "{":
                out.append(text[pos : idx + len("\\includegraphics")])
                pos = idx + len("\\includegraphics")
                continue
            if next_cr != -1 and next_cr < cur + 1:
                next_cr = text.find("}", cur + 1)
            if next_cr == -1 or next_cr == cur + 1:
                out.append(text[pos : cur + 1])
                pos = cur + 1
                continue
            out.append(text[pos:idx])
            out.append(f"![]({text[cur + 1 : next_cr]})")
            pos = next_cr + 1
        return "".join(out)

    _PLURAL_CITE_CMD_RE = re.compile(r"\\(?:parencites|textcites|autocites|cites)\*?", re.IGNORECASE)
    _SINGLE_CITE_CMD_RE = re.compile(r"\\(?:parencite|textcite|autocite|citep|citet|cite)\*?", re.IGNORECASE)

    @classmethod
    def _replace_plural_cites_linear(
        cls,
        text: str,
        format_cite_segment: Callable[[str, str, str], List[str]],
    ) -> str:
        """Strictly O(N) replacement for BibLaTeX plural cite commands (\\parencites/\\textcites/\\autocites/\\cites)."""
        if "{" not in text or "}" not in text or "cite" not in text.lower():
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_rp = -2
        next_rb = -2
        next_rc = -2
        ws_cache: Dict[int, int] = {}

        def _skip_ws(idx: int) -> int:
            if idx >= n or not text[idx].isspace():
                return idx
            cached = ws_cache.get(idx)
            if cached is not None:
                return cached
            j = idx + 1
            while j < n and text[j].isspace():
                j += 1
            ws_cache[idx] = j
            return j

        for m in cls._PLURAL_CITE_CMD_RE.finditer(text):
            m_start = m.start()
            if m_start < pos:
                continue
            m_end = m.end()
            cur = m_end
            if cur < n and text[cur - 1] != "*" and text[cur].isalpha():
                continue
            for _ in range(2):
                ws_pos = _skip_ws(cur) if (cur < n and text[cur].isspace()) else cur
                if ws_pos < n and text[ws_pos] == "(":
                    if next_rp != -1 and next_rp < ws_pos + 1:
                        next_rp = text.find(")", ws_pos + 1)
                    if next_rp != -1:
                        cur = next_rp + 1
                        continue
                break
            ws_first = _skip_ws(cur) if (cur < n and text[cur].isspace()) else cur
            if ws_first >= n or text[ws_first] not in "[{":
                continue
            segs: List[str] = []
            has_notes = False
            matched_groups = 0
            last_group_end = cur
            while cur < n:
                probe = cur
                opts: List[str] = []
                opt_ok = True
                for _ in range(2):
                    ws_p = _skip_ws(probe) if (probe < n and text[probe].isspace()) else probe
                    if ws_p < n and text[ws_p] == "[":
                        if next_rb != -1 and next_rb < ws_p + 1:
                            next_rb = text.find("]", ws_p + 1)
                        if next_rb == -1:
                            opt_ok = False
                            break
                        opts.append(text[ws_p + 1 : next_rb])
                        probe = next_rb + 1
                    else:
                        break
                if not opt_ok:
                    break
                ws_p = _skip_ws(probe) if (probe < n and text[probe].isspace()) else probe
                if ws_p >= n or text[ws_p] != "{":
                    break
                if next_rc != -1 and next_rc < ws_p + 1:
                    next_rc = text.find("}", ws_p + 1)
                if next_rc == -1 or next_rc == ws_p + 1:
                    break
                keys_raw = text[ws_p + 1 : next_rc]
                if len(opts) == 2:
                    pre, post = opts[0].strip(), opts[1].strip()
                elif len(opts) == 1:
                    pre, post = "", opts[0].strip()
                else:
                    pre, post = "", ""
                if pre or post:
                    has_notes = True
                segs.extend(format_cite_segment(pre, keys_raw, post))
                matched_groups += 1
                cur = next_rc + 1
                last_group_end = cur
            if matched_groups == 0:
                continue
            out.append(text[pos:m_start])
            if segs:
                if has_notes:
                    out.append("[" + "; ".join(segs) + "]")
                else:
                    out.append(" ".join(f"[{s}]" for s in segs))
            pos = last_group_end
        if not out:
            return text
        out.append(text[pos:])
        return "".join(out)

    @classmethod
    def _replace_single_cites_linear(
        cls,
        text: str,
        format_cite_segment: Callable[[str, str, str], List[str]],
    ) -> str:
        """Strictly O(N) replacement for single cite commands (\\cite/\\citep/\\citet/\\parencite/\\textcite/\\autocite)."""
        if "{" not in text or "}" not in text or "cite" not in text.lower():
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        next_rb = -2
        next_rc = -2
        ws_cache: Dict[int, int] = {}

        def _skip_ws(idx: int) -> int:
            if idx >= n or not text[idx].isspace():
                return idx
            cached = ws_cache.get(idx)
            if cached is not None:
                return cached
            j = idx + 1
            while j < n and text[j].isspace():
                j += 1
            ws_cache[idx] = j
            return j

        for m in cls._SINGLE_CITE_CMD_RE.finditer(text):
            m_start = m.start()
            if m_start < pos:
                continue
            m_end = m.end()
            cur = m_end
            if cur < n and text[cur - 1] != "*" and text[cur].isalpha():
                continue
            opts: List[str] = []
            opt_ok = True
            for _ in range(2):
                ws_p = _skip_ws(cur) if (cur < n and text[cur].isspace()) else cur
                if ws_p < n and text[ws_p] == "[":
                    if next_rb != -1 and next_rb < ws_p + 1:
                        next_rb = text.find("]", ws_p + 1)
                    if next_rb == -1:
                        opt_ok = False
                        break
                    opts.append(text[ws_p + 1 : next_rb])
                    cur = next_rb + 1
                else:
                    break
            if not opt_ok:
                continue
            ws_p = _skip_ws(cur) if (cur < n and text[cur].isspace()) else cur
            if ws_p >= n or text[ws_p] != "{":
                continue
            if next_rc != -1 and next_rc < ws_p + 1:
                next_rc = text.find("}", ws_p + 1)
            if next_rc == -1:
                break
            if next_rc == ws_p + 1:
                continue
            keys_raw = text[ws_p + 1 : next_rc]
            if len(opts) == 2:
                pre, post = opts[0].strip(), opts[1].strip()
            elif len(opts) == 1:
                pre, post = "", opts[0].strip()
            else:
                pre, post = "", ""
            segs = format_cite_segment(pre, keys_raw, post)
            out.append(text[pos:m_start])
            if segs:
                if pre or post:
                    out.append("[" + "; ".join(segs) + "]")
                else:
                    out.append(" ".join(f"[{s}]" for s in segs))
            pos = next_rc + 1
        if not out:
            return text
        out.append(text[pos:])
        return "".join(out)

    @staticmethod
    def _strip_latex_cmd_linear(
        text: str,
        cmd_name: str,
        *,
        opt_bracket: bool = False,
        req_brace: bool = True,
    ) -> str:
        """Strictly O(N) monotonic-watermark stripper for ``\\cmd([opt])?({arg})`` directives."""
        needle = "\\" + cmd_name
        if needle not in text:
            return text
        if req_brace and ("{" not in text or "}" not in text):
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        nlen = len(needle)
        next_rb = -2
        next_rc = -2
        while pos < n:
            idx = text.find(needle, pos)
            if idx == -1:
                out.append(text[pos:])
                break
            cur = idx + nlen
            if cur < n and text[cur].isalpha():
                out.append(text[pos:cur])
                pos = cur
                continue
            if opt_bracket and cur < n and text[cur] == "[":
                if next_rb != -1 and next_rb < cur + 1:
                    next_rb = text.find("]", cur + 1)
                if next_rb != -1:
                    cur = next_rb + 1
            if req_brace:
                if cur >= n or text[cur] != "{":
                    out.append(text[pos : idx + nlen])
                    pos = idx + nlen
                    continue
                if next_rc != -1 and next_rc < cur + 1:
                    next_rc = text.find("}", cur + 1)
                if next_rc == -1:
                    out.append(text[pos:])
                    break
                if next_rc == cur + 1:
                    out.append(text[pos : idx + nlen])
                    pos = idx + nlen
                    continue
                cur = next_rc + 1
            out.append(text[pos:idx])
            pos = cur
        return "".join(out)

    @classmethod
    def import_latex(cls, latex_content: str) -> Dict[str, Any]:
        """
        Parses an Overleaf or standard LaTeX document into Multi-Writer format.
        Preserves all LaTeX code listings, equations, tables (tabular/tabularx/tabulary/tabular*/raw),
        figures/subfigures, sections, citations, and formatting without silent deletion.
        """
        # Title and author extraction (respecting nested braces)
        raw_title = cls._extract_cmd_1arg(latex_content, "title")
        title = raw_title.strip() if raw_title is not None else "Imported Manuscript"

        raw_author = cls._extract_cmd_1arg(latex_content, "author")
        author = raw_author.strip() if raw_author is not None else ""

        # Extract lossless envelope (preamble, chapter hierarchy, bibliography block)
        envelope = cls.extract_latex_envelope(latex_content)
        uses_chapters = bool(envelope.get("uses_chapters", False))

        # Extract document body in O(N) time
        doc_open = latex_content.find("\\begin{document}")
        if doc_open != -1:
            doc_body_start = doc_open + len("\\begin{document}")
            doc_close = latex_content.find("\\end{document}", doc_body_start)
            body = latex_content[doc_body_start:doc_close] if doc_close != -1 else latex_content
        else:
            body = latex_content

        # Strip maketitle
        body = re.sub(r'\\maketitle\s*', '', body)

        # STEP 1: Protect fenced/verbatim/lstlisting/minted blocks and \verb|...| FIRST
        # BEFORE math, citations, figures, tables, sections, or formatting regexes run!
        code_blocks: List[str] = []
        inl_code_blocks: List[str] = []
        raw_blocks: List[str] = []

        def _stash_code(md_fence: str) -> str:
            idx = len(code_blocks)
            code_blocks.append(md_fence)
            return f"\n\uE000MWLATEXCODE{idx}\uE001\n"

        def _stash_inl_code(md_code: str) -> str:
            idx = len(inl_code_blocks)
            inl_code_blocks.append(md_code)
            return f"\uE000MWLATEXINL{idx}\uE001"

        def _stash_raw(raw_tex: str) -> str:
            idx = len(raw_blocks)
            raw_blocks.append(raw_tex)
            return f"\n\uE000MWLATEXRAW{idx}\uE001\n"

        def _lst_to_md(_full: str, _env: str, opts: str, _req: str, inner: str) -> str:
            code_body = inner.strip("\n")
            lm = re.search(r"language\s*=\s*\{?([^},\]]+)\}?", opts, re.IGNORECASE)
            lang = normalize_language(lm.group(1)) if lm else ""
            fence_tag = "" if lang in ("", "plain") else lang
            return _stash_code(f"```{fence_tag}\n{code_body}\n```")

        body = cls._replace_latex_env_linear(
            body, ("lstlisting",), _lst_to_md, allow_opt_bracket=True
        )
        body = cls._replace_latex_env_linear(
            body,
            ("minted",),
            lambda _full, _env, _opt, lang_raw, inner: _stash_code(
                f"```{'' if normalize_language(lang_raw) == 'plain' else normalize_language(lang_raw)}\n"
                f"{inner.strip(chr(10))}\n```"
            ),
            allow_opt_bracket=True,
            allow_req_brace=True,
        )
        body = cls._replace_latex_env_linear(
            body,
            ("verbatim*", "verbatim", "Verbatim"),
            lambda _full, _env, _opt, _req, inner: _stash_code(f"```\n{inner.strip(chr(10))}\n```"),
            allow_opt_bracket=True,
        )

        # Protect inline \verb|...| BEFORE math/formatting regexes (strictly O(N))
        body = cls._replace_verb_linear(
            body,
            lambda val: _stash_inl_code(f"`` {val} ``" if "`" in val else f"`{val}`"),
        )

        # STEP 2: Protect math equations from markdown conversion (strictly O(N) linear scanners)
        math_blocks: List[str] = []

        def _save_latex_math_str(math_text: str) -> str:
            idx = len(math_blocks)
            math_blocks.append(math_text)
            return f"\uE000MWLATEXMATH{idx}\uE001"

        body = cls._replace_math_spans_linear(body, _save_latex_math_str)

        # Abstract (strictly O(N))
        body = cls._replace_latex_env_linear(
            body,
            ("abstract",),
            lambda _full, _env, _opt, _req, inner: f"> **Abstract:** {inner}\n\n",
        )

        # Landscape section breaks & Per-Section Page Numbering directives:
        # map \begin{landscape}/\end{landscape}, \thispagestyle{empty}, \frontmatter/\mainmatter/\backmatter,
        # and \pagenumbering{...} (+ optional \setcounter{page}{N}) to lossless Markdown comments!
        body = re.sub(r'\\begin\{landscape\}', '\n\n\uE000MWLATEXLANDSCAPE\uE001\n\n', body)
        body = re.sub(r'\\end\{landscape\}', '\n\n\uE000MWLATEXPORTRAIT\uE001\n\n', body)

        latex_pagenum_tokens: List[str] = []

        def _stash_pg_md(marker: str) -> str:
            idx = len(latex_pagenum_tokens)
            latex_pagenum_tokens.append(marker)
            return f"\n\n\uE000MWLATEXPGNUM{idx}\uE001\n\n"

        # 1. \pagenumbering{...} optionally followed by \setcounter{page}{N}
        def _pagenum_tex_to_md(m: re.Match) -> str:
            raw_fmt = m.group(1).strip()
            if raw_fmt in ("roman", "Roman", "alph", "Alph"):
                norm_fmt = raw_fmt
            elif raw_fmt.lower() in ("gobble", "none"):
                norm_fmt = "none"
            else:
                norm_fmt = "arabic"
            start_s = m.group(2)
            if start_s is not None:
                return _stash_pg_md(f"<!-- section:page-number {norm_fmt} start={max(1, int(start_s))} -->")
            if norm_fmt == "none":
                return _stash_pg_md("<!-- section:page-number none -->")
            return _stash_pg_md(f"<!-- section:page-number {norm_fmt} start=1 -->")

        body = re.sub(
            r'\\pagenumbering\s*\{\s*(roman|Roman|arabic|Arabic|alph|Alph|gobble|none)\s*\}'
            r'(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            _pagenum_tex_to_md,
            body,
        )
        # 2. \frontmatter / \mainmatter / \backmatter (with optional immediately following \setcounter{page}{N})
        body = re.sub(
            r'\\frontmatter(?![a-zA-Z])(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            lambda m: _stash_pg_md(
                f"<!-- section:page-number roman start={max(1, int(m.group(1))) if m.group(1) else 1} -->"
            ),
            body,
        )
        body = re.sub(
            r'\\mainmatter(?![a-zA-Z])(?:\s*\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\})?',
            lambda m: _stash_pg_md(
                f"<!-- section:page-number arabic start={max(1, int(m.group(1))) if m.group(1) else 1} -->"
            ),
            body,
        )
        body = re.sub(
            r'\\backmatter(?![a-zA-Z])',
            lambda _m: _stash_pg_md("<!-- section:page-number arabic -->"),
            body,
        )
        # 3. \thispagestyle{empty}
        body = re.sub(
            r'\\thispagestyle\s*\{\s*empty\s*\}',
            lambda _m: _stash_pg_md("<!-- section:titlepage-unnumbered -->"),
            body,
        )
        # 4. Any remaining standalone \setcounter{page}{N}
        body = re.sub(
            r'\\setcounter\s*\{\s*page\s*\}\s*\{\s*(\d+)\s*\}',
            lambda m: _stash_pg_md(f"<!-- section:page-number arabic start={max(1, int(m.group(1)))} -->"),
            body,
        )

        # Citations: \cite, Natbib \citep/\citet, and BibLaTeX \parencite(s)/\textcite(s)/\autocite(s)
        # Preserve optional [pre][post] arguments via Pandoc citation syntax while keeping plain keys as [@key]
        def _format_cite_segment(pre: str, keys_raw: str, post: str) -> List[str]:
            keys = [k.strip() for k in keys_raw.split(',') if k.strip()]
            out = []
            for idx_k, k in enumerate(keys):
                if idx_k == 0 and (pre or post):
                    seg = ""
                    if pre:
                        seg += f"{pre} "
                    seg += f"@{k}"
                    if post:
                        seg += f", {post}"
                    out.append(seg)
                else:
                    out.append(f"@{k}")
            return out

        body = cls._replace_plural_cites_linear(body, _format_cite_segment)
        body = cls._replace_single_cites_linear(body, _format_cite_segment)

        # Figures: handle figure and figure*; preserve multi-image / subfigure floats verbatim (strictly O(N))
        def fig_to_markdown(full_match: str, fig_env: str, _opt: str, _req: str, fig_text: str) -> str:
            imgs = list(re.finditer(r'\\includegraphics(?:\[([^\]]*)\])?\{([^}]+)\}', fig_text))
            has_subfig = bool(re.search(r'\\begin\{subfigure\}|\\subfloat|\\subcaption|\\begin\{minipage\}', fig_text))
            if fig_env == "figure*" or has_subfig or len(imgs) != 1:
                return _stash_raw(full_match)
            m_img = imgs[0]
            raw_cap = cls._extract_cmd_1arg(fig_text, "caption")
            raw_lbl = cls._extract_cmd_1arg(fig_text, "label")
            opts = m_img.group(1).strip() if m_img.group(1) else ""
            fn = m_img.group(2).strip()
            cap = raw_cap.strip() if raw_cap is not None else ""
            lbl = raw_lbl.strip() if raw_lbl is not None else ""
            attr_parts = []
            if lbl:
                attr_parts.append(f"#{lbl}")
            if opts:
                attr_parts.append(opts)
            attr_str = f"{{{ ' '.join(attr_parts) }}}" if attr_parts else ""
            return f"\n![{cap}]({fn}){attr_str}\n"

        body = cls._replace_latex_env_linear(
            body, ("figure*", "figure"), fig_to_markdown, allow_opt_bracket=True
        )
        body = cls._replace_includegraphics_linear(body)

        # Tables: parse tabular, tabularx, tabulary, tabular* (handling balanced braces and escaped \&).
        # NEVER silently return "" for array, \input{...}, or complex tables — preserve raw TeX verbatim!
        def _parse_inner_tabular(tab_block: str) -> Optional[Tuple[str, str, str, str]]:
            """Returns (env_name, width_arg, col_spec, inner_body) or None if unparseable."""
            m_start = re.search(r'\\begin\{(tabularx|tabulary|tabular\*|tabular)\}', tab_block)
            if not m_start:
                return None
            env_name = m_start.group(1)
            end_tag = f"\\end{{{env_name}}}"
            end_idx = tab_block.find(end_tag, m_start.end())
            if end_idx == -1:
                return None
            # Abort conversion (preserve raw TeX) if nested tabular or multiple tabulars exist inside the float
            cursor = m_start.end()
            n_b = len(tab_block)

            def _skip_ws(idx: int) -> int:
                while idx < n_b and tab_block[idx] in " \t\n\r":
                    idx += 1
                return idx

            def _skip_opt_bracket(idx: int) -> int:
                idx = _skip_ws(idx)
                if idx < n_b and tab_block[idx] == "[":
                    close_b = tab_block.find("]", idx + 1)
                    if close_b != -1:
                        return close_b + 1
                return idx

            cursor = _skip_opt_bracket(cursor)
            width_arg = ""
            if env_name in ("tabularx", "tabulary", "tabular*"):
                cursor = _skip_ws(cursor)
                if cursor >= n_b or tab_block[cursor] != "{":
                    return None
                close_w = cls._find_matching_brace(tab_block, cursor)
                if close_w == -1:
                    return None
                width_arg = tab_block[cursor + 1 : close_w].strip()
                cursor = close_w + 1
                cursor = _skip_opt_bracket(cursor)

            cursor = _skip_ws(cursor)
            if cursor >= n_b or tab_block[cursor] != "{":
                return None
            close_c = cls._find_matching_brace(tab_block, cursor)
            if close_c == -1 or close_c >= end_idx:
                return None
            col_spec = tab_block[cursor + 1 : close_c].strip()
            inner_body = tab_block[close_c + 1 : end_idx]

            # If inner body contains nested tabular, array, \input, or spanning macros, preserve raw TeX
            if re.search(r'\\begin\{(?:tabular|array)|\\(?:input|include|multicolumn|multirow)\b', inner_body):
                return None
            return env_name, width_arg, col_spec, inner_body

        def _tabular_body_to_md(env_name: str, width_arg: str, col_spec: str, inner_body: str,
                                caption: Optional[str], label: Optional[str], starred: bool) -> Optional[str]:
            # Strip rule directives cleanly (including \cmidrule(...){...} and \cline{...})
            cleaned = re.sub(r'\\(?:toprule|midrule|bottomrule|hline)\b(?:\[[^\]]*\])?\s*', '', inner_body)
            cleaned = re.sub(r'\\(?:cmidrule(?:\([^)]*\))?|cline)\{[^}]*\}\s*', '', cleaned)
            # Split rows on LaTeX row break '\\' (with optional vertical spacing like '\\[4pt]')
            raw_rows = [r.strip() for r in re.split(r'\\\\(?:\s*\[[^\]]*\])?', cleaned) if r.strip()]
            if not raw_rows:
                return None
            parsed_rows = [cls._split_latex_table_row(r) for r in raw_rows]
            max_c = max(len(r) for r in parsed_rows)
            if max_c == 0:
                return None
            for r in parsed_rows:
                while len(r) < max_c:
                    r.append("")

            meta: Dict[str, Any] = {}
            if caption:
                meta["caption"] = caption.strip()
            if label:
                meta["label"] = label.strip()
            if col_spec:
                meta["cols"] = col_spec
            if env_name != "tabular":
                meta["env"] = env_name
            if width_arg:
                meta["width"] = width_arg
            if starred:
                meta["starred"] = True

            res: List[str] = []
            if meta:
                res.append(f"<!-- mw-table: {json.dumps(meta, ensure_ascii=False)} -->")
            res.append("| " + " | ".join(parsed_rows[0]) + " |")
            res.append("| " + " | ".join(["---"] * max_c) + " |")
            for r in parsed_rows[1:]:
                res.append("| " + " | ".join(r) + " |")
            return "\n" + "\n".join(res) + "\n"

        def table_to_markdown(full_match: str, outer_env: str, _opt: str, _req: str, tab_block: str) -> str:
            # Preserve tables referencing external \input / \include files or array verbatim
            if re.search(r'\\(?:input|include)\s*\{|\\begin\{array\}', tab_block):
                return _stash_raw(full_match)
            parsed_tab = _parse_inner_tabular(tab_block)
            if parsed_tab is None:
                return _stash_raw(full_match)
            env_name, width_arg, col_spec, inner_body = parsed_tab
            raw_cap = cls._extract_cmd_1arg(tab_block, "caption")
            raw_lbl = cls._extract_cmd_1arg(tab_block, "label")
            md_tbl = _tabular_body_to_md(
                env_name, width_arg, col_spec, inner_body,
                caption=raw_cap, label=raw_lbl, starred=(outer_env == "table*"),
            )
            if md_tbl is None:
                return _stash_raw(full_match)
            return md_tbl

        body = cls._replace_latex_env_linear(
            body, ("table*", "table"), table_to_markdown, allow_opt_bracket=True
        )
        # Preserve standalone array / longtable / sidewaystable blocks verbatim (strictly O(N))
        body = cls._replace_latex_env_linear(
            body,
            ("longtable", "sidewaystable"),
            lambda full_match, _env, _opt, _req, _inner: _stash_raw(full_match),
            allow_opt_bracket=True,
        )

        # Handle standalone tabularx/tabulary/tabular*/tabular outside \begin{table} (strictly O(N))
        def _standalone_tab_to_md(full_match: str, _env: str, _opt: str, _req: str, _inner: str) -> str:
            parsed_tab = _parse_inner_tabular(full_match)
            if parsed_tab is None:
                return _stash_raw(full_match)
            env_name, width_arg, col_spec, inner_body = parsed_tab
            md_tbl = _tabular_body_to_md(
                env_name, width_arg, col_spec, inner_body,
                caption=None, label=None, starred=False,
            )
            return md_tbl if md_tbl is not None else _stash_raw(full_match)

        body = cls._replace_latex_env_linear(
            body,
            ("tabularx", "tabulary", "tabular*", "tabular"),
            _standalone_tab_to_md,
        )

        # Sections & chapters (respecting nested braces and preserving hierarchy when \chapter is present)
        if uses_chapters:
            body = cls._replace_cmd_1arg(body, ("paragraph",), lambda _, x: f"##### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsubsection",), lambda _, x: f"#### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsection",), lambda _, x: f"### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("section",), lambda _, x: f"## {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("chapter",), lambda _, x: f"# {x}", allow_star=True)
        else:
            body = cls._replace_cmd_1arg(body, ("chapter", "section"), lambda _, x: f"# {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsection",), lambda _, x: f"## {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("subsubsection",), lambda _, x: f"### {x}", allow_star=True)
            body = cls._replace_cmd_1arg(body, ("paragraph",), lambda _, x: f"#### {x}", allow_star=True)

        # Text formatting (balanced braces; unescape \texttt{...} and protect as inline code FIRST)
        def _texttt_to_md(_, inner: str) -> str:
            unesc = cls._unescape_latex_inline_code(inner)
            return _stash_inl_code(f"`` {unesc} ``" if "`" in unesc else f"`{unesc}`")

        body = cls._replace_cmd_1arg(body, ("texttt",), _texttt_to_md)
        body = cls._replace_cmd_1arg(body, ("textbf",), lambda _, x: f"**{x}**")
        body = cls._replace_cmd_1arg(body, ("textit", "emph"), lambda _, x: f"*{x}*")
        body = cls._replace_href(body)

        # Quotes (strictly O(N))
        body = cls._replace_latex_env_linear(
            body,
            ("quote",),
            lambda _full, _env, _opt, _req, inner: f"> {inner}",
        )

        # Lists: preserve numbered enumerate items as '1. ', '2. ', ... and itemize as '- ' (strictly O(N))
        def _enum_to_md(_full: str, _env: str, _opt: str, _req: str, inner: str) -> str:
            counter = [0]

            def _num_item() -> str:
                counter[0] += 1
                return f"{counter[0]}. "

            return cls._replace_latex_item_linear(inner, _num_item)

        body = cls._replace_latex_env_linear(
            body, ("enumerate",), _enum_to_md, allow_opt_bracket=True
        )
        body = cls._replace_latex_item_linear(body, lambda: "- ")
        body = cls._strip_list_env_tags_linear(body)

        # Clean bibliography commands (already captured cleanly in envelope["bib_block"],
        # preventing \printbibliography / \bibliography duplication across round-trips!) — strictly O(N)
        body = cls._strip_latex_cmd_linear(body, "bibliographystyle", opt_bracket=False, req_brace=True)
        body = cls._strip_latex_cmd_linear(body, "bibliography", opt_bracket=False, req_brace=True)
        body = cls._strip_latex_cmd_linear(body, "printbibliography", opt_bracket=True, req_brace=False)
        body = cls._strip_latex_cmd_linear(body, "addbibresource", opt_bracket=True, req_brace=True)

        # Clean common LaTeX commands — strictly O(N)
        body = cls._strip_latex_cmd_linear(body, "date", opt_bracket=False, req_brace=True)
        body = re.sub(r'\\clearpage|\\newpage|\\noindent', '', body)

        # Restore protected blocks in strict reverse order of extraction via single-pass O(N) regexes
        if raw_blocks:
            body = re.sub(r"\uE000MWLATEXRAW(\d+)\uE001", lambda m: raw_blocks[int(m.group(1))], body)
        if inl_code_blocks:
            body = re.sub(r"\uE000MWLATEXINL(\d+)\uE001", lambda m: inl_code_blocks[int(m.group(1))], body)
        if math_blocks:
            body = re.sub(r"\uE000MWLATEXMATH(\d+)\uE001", lambda m: math_blocks[int(m.group(1))], body)
        if code_blocks:
            body = re.sub(r"\uE000MWLATEXCODE(\d+)\uE001", lambda m: code_blocks[int(m.group(1))], body)
        body = body.replace("\uE000MWLATEXLANDSCAPE\uE001", "<!-- section:landscape -->")
        body = body.replace("\uE000MWLATEXPORTRAIT\uE001", "<!-- section:portrait -->")
        if latex_pagenum_tokens:
            body = re.sub(r"\uE000MWLATEXPGNUM(\d+)\uE001", lambda m: latex_pagenum_tokens[int(m.group(1))], body)

        # Normalize extra blank lines
        body = re.sub(r'\n{3,}', '\n\n', body).strip()

        return {
            "title": title,
            "author": author,
            "content": body,
            "envelope": envelope,
        }

    @classmethod
    def _read_zip_member_streaming(
        cls,
        zf: zipfile.ZipFile,
        info: zipfile.ZipInfo,
        max_member_bytes: int,
        remaining_total_bytes: int,
        *,
        keep_bytes: bool = True,
    ) -> Tuple[bytes, int]:
        """
        Stream-decompresses a ZIP member in 64 KiB chunks enforcing hard per-member and
        aggregate decompressed byte caps so spoofed ZIP file_size headers cannot cause zip-bomb OOM.
        """
        if info.file_size > max_member_bytes:
            raise ValueError(f"Archive member exceeds size limit: {info.filename}")
        if info.file_size > remaining_total_bytes:
            raise ValueError("Archive uncompressed size exceeds safety limit.")
        chunks: List[bytes] = []
        read_total = 0
        limit = min(max_member_bytes, remaining_total_bytes)
        try:
            with zf.open(info, "r") as stream:
                while True:
                    to_read = min(65536, max(1, (limit - read_total) + 1))
                    buf = stream.read(to_read)
                    if not buf:
                        break
                    read_total += len(buf)
                    if read_total > max_member_bytes:
                        raise ValueError(f"Archive member exceeded streaming size limit: {info.filename}")
                    if read_total > remaining_total_bytes:
                        raise ValueError("Archive streaming uncompressed size exceeds safety limit.")
                    if keep_bytes:
                        chunks.append(buf)
        except UnicodeDecodeError as exc:
            raise ValueError(f"Corrupt or unreadable ZIP member {info.filename!r}: {exc}") from exc
        except ValueError:
            raise
        except (zlib.error, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, RuntimeError) as exc:
            raise ValueError(f"Corrupt or unreadable ZIP member {info.filename!r}: {exc}") from exc
        return (b"".join(chunks) if keep_bytes else b""), read_total

    @staticmethod
    def _normalize_zip_member_path(raw_name: str) -> str:
        """Normalizes a ZIP member path using POSIX rules and rejects Zip-Slip traversal or absolute paths."""
        cleaned = raw_name.replace("\\", "/")
        if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
            raise ValueError(f"Unsafe absolute archive path: {raw_name!r}")
        parts = [p for p in cleaned.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise ValueError(f"Unsafe Zip-Slip path traversal in archive: {raw_name!r}")
        return "/".join(parts)

    @classmethod
    def import_overleaf_package(cls, zip_path: str, ref_manager=None) -> Dict[str, Any]:
        """
        Imports an Overleaf project archive (.zip).
        Enforces streaming zip-bomb byte caps and Zip-Slip containment, resolves
        \\input{...} / \\include{...} relative to the .tex project root (including
        subdirectories), parses the manuscript, and loads companion .bib references.
        """
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f"Project zip not found: {zip_path}")

        tex_files: Dict[str, str] = {}
        bib_files: Dict[str, str] = {}

        # Enforce member-count, symlink, Zip-Slip, and streaming byte-cap decompression ceilings
        total_bytes = 0
        try:
            zf_ctx = zipfile.ZipFile(zip_path, "r")
        except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Corrupt or unreadable Overleaf ZIP archive {os.path.basename(zip_path)!r}: {exc}") from exc
        with zf_ctx as zf:
            try:
                infos = zf.infolist()
            except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
                raise ValueError(f"Corrupt Overleaf ZIP directory in {os.path.basename(zip_path)!r}: {exc}") from exc
            if len(infos) > cls.MAX_ZIP_MEMBERS:
                raise ValueError(f"Archive contains too many entries ({len(infos)} > {cls.MAX_ZIP_MEMBERS}).")
            for info in infos:
                raw_name = info.filename
                if raw_name.startswith("__MACOSX") or raw_name.endswith("/"):
                    continue
                # Reject POSIX symlink entries inside ZIP archives
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ValueError(f"Symlink member forbidden in Overleaf archive: {raw_name!r}")
                norm_name = cls._normalize_zip_member_path(raw_name)
                if not norm_name:
                    continue

                lower = norm_name.lower()
                need_content = lower.endswith(".tex") or lower.endswith(".bib")
                remaining = cls.MAX_ZIP_TOTAL_BYTES - total_bytes
                raw_bytes, actual_len = cls._read_zip_member_streaming(
                    zf,
                    info,
                    cls.MAX_ZIP_MEMBER_BYTES,
                    remaining,
                    keep_bytes=need_content,
                )
                total_bytes += actual_len

                if lower.endswith(".tex"):
                    tex_files[norm_name] = raw_bytes.decode("utf-8", errors="replace")
                elif lower.endswith(".bib"):
                    bib_files[norm_name] = raw_bytes.decode("utf-8", errors="replace")

        if not tex_files:
            raise ValueError("No .tex files found inside Overleaf zip archive.")

        # Determine main .tex file (ignore .texmf internals; prefer root or subdir main.tex with \begin{document})
        user_tex_files = {
            k: v for k, v in tex_files.items() if not k.startswith(".texmf/") and "/.texmf/" not in k
        } or tex_files
        chosen_tex = None
        if "main.tex" in user_tex_files:
            chosen_tex = "main.tex"
        else:
            for name, content in user_tex_files.items():
                if posixpath.basename(name).lower() == "main.tex" and r"\begin{document}" in content:
                    chosen_tex = name
                    break
            if not chosen_tex:
                for name, content in user_tex_files.items():
                    if r"\begin{document}" in content:
                        chosen_tex = name
                        break
            if not chosen_tex:
                chosen_tex = next(iter(user_tex_files.keys()))

        project_root = posixpath.dirname(chosen_tex)

        def _resolve_contained(base_dir: str, rel_raw: str) -> Optional[str]:
            rel = rel_raw.strip().replace("\\", "/")
            if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
                return None
            joined = posixpath.join(base_dir, rel) if base_dir else rel
            normalized = posixpath.normpath(joined)
            if normalized in (".", "..") or normalized.startswith("../") or normalized.startswith("/"):
                return None
            # Enforce strict containment inside project_root when main.tex lives in a subdirectory
            if project_root and not (normalized == project_root or normalized.startswith(project_root + "/")):
                return None
            return normalized

        def _is_traversal_attempt(rel_raw: str) -> bool:
            rel = rel_raw.strip().replace("\\", "/")
            if not rel:
                return False
            if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
                return True
            if _resolve_contained(project_root, rel) is None:
                return True
            return False

        # Recursively expand \input{...} and \include{...} relative to project_root (and current file dir)
        # with Zip-Slip containment and cycle protection (depth <= 10 + ancestor set)
        def _expand_zip_inputs(
            tex_str: str,
            current_file: str,
            depth: int = 0,
            ancestors: FrozenSet[str] = frozenset(),
        ) -> str:
            if depth > 10:
                return tex_str
            cur_dir = posixpath.dirname(current_file)
            out_lines: List[str] = []
            for ln in tex_str.splitlines(keepends=True):
                # Do not expand commented-out \input / \include directives
                if ln.lstrip().startswith("%"):
                    out_lines.append(ln)
                    continue

                def _sub(match):
                    rel = match.group(2).strip()
                    if _is_traversal_attempt(rel):
                        return ""
                    # Standard TeX resolves relative to project root first, then current file directory
                    search_bases = [project_root] if cur_dir == project_root else [project_root, cur_dir]
                    for base in search_bases:
                        for cand_rel in (rel, f"{rel}.tex"):
                            resolved = _resolve_contained(base, cand_rel)
                            if resolved and resolved in user_tex_files:
                                if resolved in ancestors:
                                    return ""
                                return (
                                    "\n"
                                    + _expand_zip_inputs(
                                        user_tex_files[resolved],
                                        resolved,
                                        depth + 1,
                                        ancestors | {resolved},
                                    )
                                    + "\n"
                                )
                    # Preserve non-traversal unresolved \input{...} instead of silently deleting it
                    return match.group(0)

                out_lines.append(re.sub(r"\\(input|include)\s*\{([^}]+)\}", _sub, ln))
            return "".join(out_lines)

        expanded_tex = _expand_zip_inputs(
            user_tex_files[chosen_tex],
            chosen_tex,
            depth=0,
            ancestors=frozenset({chosen_tex}),
        )
        parsed = cls.import_latex(expanded_tex)

        # Import references if manager provided
        refs_count = 0
        if ref_manager is not None and bib_files:
            for bib_name, bib_text in bib_files.items():
                before = len(ref_manager.references)
                ref_manager.import_bibtex(bib_text)
                refs_count += (len(ref_manager.references) - before)
            ref_manager.save()

        parsed["references_imported"] = refs_count
        parsed["main_file"] = chosen_tex
        return parsed

    @classmethod
    def export_docx(cls, content: str, output_path: str, title: str = "Manuscript",
                    author: str = "Author", bibliography: Optional[str] = None) -> str:
        return DocxEngine.export_docx(content, output_path, title, author, bibliography)

    @classmethod
    def export_quarto(cls, content: str, output_path: str) -> bool:
        """Invokes Quarto CLI safely with --no-execute and format allowlist."""
        _, raw_ext = os.path.splitext(output_path)
        ext = raw_ext.lstrip(".").lower()
        if ext not in cls.ALLOWED_QUARTO_FORMATS:
            raise ValueError(f"Unsupported Quarto output format: {ext!r}")

        # Hardened subprocess invocation: --no-execute blocks untrusted chunk execution,
        # ALLOWED_QUARTO_FORMATS constrains --to, and '--' stops leading-dash filename flag injection.
        safe_out_name = re.sub(r'[^a-zA-Z0-9._\-]', '_', os.path.basename(output_path)).lstrip("-") or f"output.{ext}"

        with tempfile.TemporaryDirectory(prefix="multiwriter_quarto_") as tmp_dir:
            temp_qmd = os.path.join(tmp_dir, "manuscript.qmd")
            with open(temp_qmd, "w", encoding="utf-8") as f:
                f.write(content)

            try:
                subprocess.run(
                    [
                        "quarto", "render",
                        "--no-execute",
                        "--to", ext,
                        "--output", safe_out_name,
                        "--",
                        temp_qmd,
                    ],
                    cwd=tmp_dir,
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                rendered = os.path.join(tmp_dir, safe_out_name)
                if os.path.isfile(rendered):
                    shutil.copy2(rendered, output_path)
                return True
            except Exception as exc:
                log_suppressed(_logger, f"Quarto export failed for {output_path}", exc)
                return False
