"""
Multi-Writer — Cross-Chapter Acronym, Spelling, Hyphenation & Label Auditor
======================================================================
Module:       multi_writer.analysis.terminology_auditor
Layer:        Manuscript Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (collections, re, typing), multi_writer.core.logging_utils

Purpose:
    Scans an entire Multi-Writer project (or ordered list of chapter texts) in
    manuscript reading order to detect cross-chapter academic & editorial
    inconsistencies that single-file spellcheckers miss:
      1. Acronym lifecycle issues (undefined acronyms, used-before-definition,
         and redundant multi-chapter re-expansions), including frontmatter
         abbreviations tables, `\\nomenclature`, `\\acro`, and `\\newacronym`.
      2. Mixed UK / US spelling drift across chapters (e.g. analyse vs analyze,
         modelling vs modeling, colour vs color, paediatric vs pediatric) with
         full LaTeX command/environment stripping.
      3. Hyphenation drift (e.g. copy-number vs copy number) using single-pass
         O(N) token indexing and grammatical role matching so standard
         compound-modifier vs noun-phrase contrasts are not false-flagged.
      4. Cross-chapter LaTeX `\\label{}` duplicates and dangling `\\ref{}` /
         `\\eqref{}` / `\\autoref{}` / `\\cref{}` links.

Key Invariants & Design Notes:
    - 100% pure-Python stdlib, zero external dependencies, strictly read-only.
    - Single-pass O(N) lexical & bigram scanning (no O(H * N) regex rescans).
    - Strips Markdown fenced code blocks, LaTeX `%` comments, single-line and
      multi-line `verbatim`/`lstlisting`/`minted`/`comment`/math environments,
      and LaTeX command/styling arguments prior to lexical scanning.
"""

import math
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("analysis.terminology_auditor")

# Curated academic UK <-> US spelling pairs (en-GB stem, en-US stem)
UK_US_SPELLING_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("analyse", "analyze"),
    ("analysed", "analyzed"),
    ("analysing", "analyzing"),
    ("optimise", "optimize"),
    ("optimised", "optimized"),
    ("optimising", "optimizing"),
    ("optimisation", "optimization"),
    ("prioritise", "prioritize"),
    ("prioritised", "prioritized"),
    ("prioritisation", "prioritization"),
    ("normalise", "normalize"),
    ("normalised", "normalized"),
    ("normalisation", "normalization"),
    ("generalise", "generalize"),
    ("generalisation", "generalization"),
    ("characterise", "characterize"),
    ("characterised", "characterized"),
    ("characterisation", "characterization"),
    ("summarise", "summarize"),
    ("summarised", "summarized"),
    ("standardise", "standardize"),
    ("standardised", "standardized"),
    ("visualise", "visualize"),
    ("visualisation", "visualization"),
    ("organise", "organize"),
    ("organised", "organized"),
    ("organisation", "organization"),
    ("recognise", "recognize"),
    ("recognised", "recognized"),
    ("colour", "color"),
    ("behaviour", "behavior"),
    ("favour", "favor"),
    ("neighbour", "neighbor"),
    ("tumour", "tumor"),
    ("centre", "center"),
    ("modelling", "modeling"),
    ("modelled", "modeled"),
    ("labelling", "labeling"),
    ("labelled", "labeled"),
    ("catalogue", "catalog"),
    ("paediatric", "pediatric"),
    ("haematology", "hematology"),
    ("artefact", "artifact"),
    ("grey", "gray"),
    ("judgement", "judgment"),
    ("acknowledgement", "acknowledgment"),
)

_SPELLING_WATCH_WORDS = frozenset(w for pair in UK_US_SPELLING_PAIRS for w in pair)

# Universal acronyms/abbreviations, SI units, country codes, and Roman numerals
_UNIVERSAL_ACRONYMS = frozenset({
    "DNA", "RNA", "PCR", "PDF", "CSV", "TSV", "TXT", "DOC", "DOCX", "ODT",
    "JSON", "YAML", "XML", "HTML", "HTTP", "HTTPS", "URL", "URI", "UTF",
    "ASCII", "CPU", "GPU", "RAM", "ROM", "SSD", "HDD", "API", "CLI", "GUI",
    "IDE", "SQL", "DOI", "ISBN", "ISSN", "PMID", "USA", "UK", "US", "EUR",
    "USD", "GBP", "ZAR", "GMT", "UTC", "ISO", "IEEE", "POSIX", "UNIX",
    "LINUX", "MACOS", "MIT", "BSD", "GPL", "LGPL", "TODO", "NOTE", "WARN",
    "PASS", "FAIL", "FIG", "TAB", "EQN", "SEC", "APP", "REF", "MAX", "MIN",
    "AVG", "STD", "VAR", "MED", "MAD", "IQR", "SD", "SE", "ID", "NO", "PP",
    "KB", "MB", "GB", "TB", "PB", "BP", "HZ", "MS", "NS", "MM", "CM", "KM",
    "MG", "KG", "II", "III", "IV", "VI", "VII", "VIII", "IX", "XI", "XII",
    "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX",
    "AM", "PM", "VS", "ET", "AL", "EG", "IE", "CF", "NB", "OK",
})

# Common English words that may appear in ALL-CAPS (e.g., emphasis, badges, headings,
# table headers, or VCF/SQL keywords) and must not be flagged as undefined acronyms.
_COMMON_UPPERCASE_WORDS = frozenset({
    # 2-letter common English words
    "AN", "AS", "AT", "BE", "BY", "DO", "GO", "HE", "HI", "IF", "IN", "IS",
    "IT", "ME", "MY", "OF", "OH", "ON", "OR", "OX", "SO", "TO", "UP", "WE",
    # 3+ letter common English words
    "ACTIVE", "ADD", "ADDED", "AFTER", "AGAIN", "ALL", "ALLOW", "ALSO",
    "AND", "ANY", "APPENDIX", "ARE", "AUTHOR", "AUTO", "BACK", "BASE",
    "BATCH", "BEEN", "BEFORE", "BEGIN", "BEING", "BELOW", "BEST", "BIG",
    "BINARY", "BLANK", "BLOCK", "BLUE", "BOTH", "BOX", "BUILD", "BUT",
    "CALL", "CALLED", "CALLS", "CAN", "CASE", "CASES", "CELL", "CHAPTER",
    "CHART", "CHECK", "CLASS", "CLEAN", "CLEAR", "CLOSE", "CLOUD", "CODE",
    "COHORT", "COL", "COLOR", "COMMON", "COND", "COPY", "CORE", "COST",
    "COUNT", "COVER", "CROSS", "DARK", "DATA", "DATE", "DAY", "DEBUG",
    "DEEP", "DIRECT", "DOC", "DOCS", "DONE", "DOUBLE", "DOWN", "DRAFT",
    "DRAW", "DRIFT", "DROP", "DYNAMIC", "EACH", "EARLY", "EAST", "EDGE", "EDIT",
    "ELSE", "EMPTY", "END", "ERROR", "EVEN", "EVER", "EVERY", "EXACT",
    "EXOME", "EXON", "EXONS", "EXIT", "EXTRA", "FALSE", "FAST", "FEW",
    "FIELD", "FIGURE", "FILE", "FILES", "FILL", "FILTER", "FINAL", "FIND",
    "FINISH", "FIRST", "FIVE", "FIXED", "FLAT", "FOR", "FORCE", "FORM",
    "FORMAT", "FOUND", "FOUR", "FRAME", "FREE", "FRESH", "FROM", "FRONT",
    "FULL", "GAIN", "GENE", "GENES", "GENOME", "GIVEN", "GLOBAL", "GOLD",
    "GOOD", "GRADE", "GRAPH", "GRAY", "GREEN", "GREY", "GROSS", "GROUP",
    "GUARD", "HALF", "HARD", "HAS", "HAVE", "HEAD", "HEALTH", "HELP",
    "HERE", "HIDE", "HIGH", "HOLD", "HOME", "HOST", "HOW", "HUMAN",
    "HYPER", "IMAGE", "INDEX", "INFO", "INNER", "INPUT", "INTER", "INTO",
    "INTRA", "ISSUE", "ITEM", "ITEMS", "JOIN", "JUST", "KEEP", "KEY",
    "KEYS", "KNOWN", "LABEL", "LARGE", "LAST", "LATE", "LATEX", "LAYER",
    "LEAST", "LEFT", "LESS", "LEVEL", "LEVELS", "LIGHT", "LIMIT", "LINE", "LINES",
    "LINEAR", "LINK", "LIST", "LIVE", "LOAD", "LOCAL", "LOCK", "LOG",
    "LOGS", "LONG", "LOSS", "LOW", "LOWER", "MACRO", "MADE", "MAIN",
    "MAJOR", "MAKE", "MANY", "MAP", "MATCH", "MAY", "MEAN", "MERGE",
    "METHOD", "MICRO", "MINOR", "MIXED", "MODE", "MODEL", "MORE", "MOST",
    "MOVE", "MUCH", "MULTI", "NAME", "NAMED", "NET", "NEVER", "NEW",
    "NEXT", "NODE", "NOISE", "NON", "NONE", "NOR", "NORM", "NORMAL",
    "NORTH", "NOT", "NOVEL", "NULL", "NUM", "OFTEN", "OLD", "ONE", "ONLY",
    "OPEN", "ORDER", "OTHER", "OUR", "OUT", "OUTER", "OUTPUT", "OVER",
    "PAGE", "PAGES", "PAIR", "PAIRS", "PANEL", "PAPER", "PART", "PARTS",
    "PAST", "PATH", "PER", "PHASE", "PLACE", "PLAN", "PLOT", "POINT",
    "POOR", "PORT", "POST", "PRE", "PRIME", "PRINT", "PRIOR", "PROBE",
    "PROOF", "PUBLIC", "PULL", "PURE", "PUSH", "QUAL", "QUIT", "QUOTE",
    "RANDOM", "RANGE", "RANK", "RARE", "RATE", "RATES", "RATIO", "RAW",
    "READ", "READS", "READY", "REAL", "RED", "REFS", "RESET", "RESULT",
    "RETRY", "RIGHT", "ROLE", "ROOT", "ROUND", "ROW", "ROWS", "RULE",
    "RULES", "RUN", "RUNS", "SAFE", "SAME", "SAMPLE", "SAVE", "SCALE",
    "SCORE", "SECOND", "SECTION", "SEE", "SELF", "SEMI", "SET", "SEVEN",
    "SHARED", "SHIFT", "SHORT", "SHOW", "SHOWN", "SIDE", "SIGNAL",
    "SIMPLE", "SINCE", "SINGLE", "SITE", "SITES", "SIX", "SIZE", "SKIP",
    "SLEEP", "SLIDE", "SLOW", "SMALL", "SOFT", "SOME", "SORT", "SOUTH",
    "SPACE", "SPEC", "SPLIT", "STAGE", "START", "STATE", "STATIC", "STATS",
    "STEP", "STEPS", "STILL", "STOP", "STRICT", "STUDY", "STYLE", "SUB",
    "SUCH", "SUITE", "SUM", "SUPER", "SYNC", "TABLE", "TABLES", "TAG",
    "TAGS", "TAKEN", "TASK", "TEAM", "TEMP", "TEN", "TERM", "TERMS",
    "TEST", "TESTS", "TEXT", "THAN", "THAT", "THE", "THEIR", "THEM",
    "THEME", "THEN", "THERE", "THESE", "THESIS", "THEY", "THIRD", "THIS",
    "THOSE", "THREE", "TIER", "TIME", "TIMES", "TITLE", "TOOL", "TOP",
    "TOTAL", "TRACK", "TRAIN", "TRANS", "TREE", "TRIM", "TRUE", "TRUTH",
    "TWO", "TYPE", "TYPES", "ULTRA", "UNDER", "UNIQUE", "UNIT", "UNTIL",
    "UPPER", "USE", "USED", "USER", "USING", "VALID", "VALUE", "VERY",
    "VIA", "VIEW", "VOID", "WAIT", "WELL", "WERE", "WEST", "WHAT", "WHEN",
    "WHERE", "WHICH", "WHILE", "WHITE", "WHOLE", "WHOSE", "WIDE", "WIDTH",
    "WILL", "WITH", "WORD", "WORDS", "WORK", "WORLD", "WOULD", "WRAP",
    "WRITE", "YEAR", "YES", "YET", "ZERO",
})

_HYPHEN_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over",
    "under", "more", "most", "very", "such", "each", "both", "than", "then",
    "have", "were", "been", "being", "will", "would", "could", "should",
    "non", "sub", "pre", "post", "anti", "self", "well", "high", "low",
})

# Words that typically follow a standalone noun phrase (rather than acting as a
# head noun modified by a preceding attributive compound modifier).
_POST_NP_FUNCTION_WORDS = frozenset({
    # Prepositions
    "in", "of", "to", "for", "with", "on", "at", "by", "from", "as", "into",
    "onto", "upon", "over", "under", "through", "between", "among", "across",
    "against", "around", "during", "before", "after", "above", "below",
    "within", "without", "about", "per", "via", "than", "versus", "vs",
    "toward", "towards", "beyond", "behind", "beside", "inside", "outside",
    # Conjunctions
    "and", "or", "but", "nor", "yet", "so", "while", "whereas", "although",
    "though", "because", "since", "unless", "until", "if", "whether",
    # Auxiliaries / copulas / common finite verbs
    "is", "are", "was", "were", "be", "been", "being", "has", "have", "had",
    "do", "does", "did", "can", "could", "will", "would", "shall", "should",
    "may", "might", "must", "becomes", "became", "remains", "remained",
    "shows", "showed", "varies", "varied", "changes", "changed", "increases",
    "decreases", "drops", "rises", "falls", "differs", "depends", "causes",
    "leads", "occurs", "appears", "exists", "allows", "enables", "helps",
    "makes", "provides", "requires", "uses", "using", "used", "shifts",
    "shifted", "reduces", "improves", "exceeds", "reflects", "tracks",
    # Determiners / pronouns / relatives / adverbs
    "that", "which", "who", "whom", "whose", "where", "when", "this", "these",
    "those", "the", "a", "an", "its", "their", "our", "his", "her", "it",
    "they", "we", "not", "only", "also", "even", "still", "then", "here",
    "there", "rather", "instead", "however", "therefore", "thus", "more",
    "less", "most", "very", "often", "always", "never",
})

# Stopwords ignored at the start of candidate acronym expansions
_EXPANSION_LEAD_STOPWORDS = frozenset({
    "the", "a", "an", "in", "of", "for", "with", "using", "and", "or", "by",
    "to", "on", "as", "from", "that", "this", "these", "those", "we", "our",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "can",
    "may", "will", "studied", "show", "shows", "define", "defined", "use",
    "used", "uses", "called", "termed", "known", "such", "like", "via",
    "across", "between", "within", "including", "especially", "typically",
    "compare", "comparing", "evaluate", "evaluating", "standard", "both",
    "all", "each", "other", "another", "their", "its", "into", "over",
})

_EXPANSION_CONNECTOR_WORDS = frozenset({
    "of", "and", "for", "in", "the", "on", "to", "a", "an", "by", "with",
    "from", "at", "per", "de", "la", "du", "van", "von", "or", "vs",
})

_ABBR_TABLE_HEADER_WORDS = frozenset({
    "abbreviation", "abbreviations", "acronym", "acronyms", "symbol",
    "symbols", "term", "terms", "short", "full", "meaning", "definition",
    "expansion", "description", "nomenclature",
})

_MD_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_SKIP_ENV_NAMES = (
    "verbatim", "lstlisting", "minted", "comment",
    "terminalcode", "pythoncode", "bashcode", "nextflowcode", "codebox",
    "equation", "align", "gather", "multline", "eqnarray", "flalign",
    "alignat", "displaymath", "math",
)
_SKIP_ENV_PATTERN = "|".join(_SKIP_ENV_NAMES)
_TEX_SKIP_INLINE_RE = re.compile(
    rf"\\begin\{{({_SKIP_ENV_PATTERN})\*?\}}.*?\\end\{{\1\*?\}}"
)
_TEX_SKIP_START_RE = re.compile(rf"\\begin\{{({_SKIP_ENV_PATTERN})\*?\}}")
_TEX_SKIP_END_RE = re.compile(rf"\\end\{{({_SKIP_ENV_PATTERN})\*?\}}")

_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_TEX_VERB_INLINE_RE = re.compile(r"\\verb\*?([^\sA-Za-z]).*?\1")
_TEX_LSTINLINE_RE = re.compile(r"\\lstinline(?:\[[^\]]*\])?([^\sA-Za-z{]).*?\1")
_TEX_DISCRETIONARY_RE = re.compile(r"\\allowbreak(?:\{\})?|\\-|\\discretionary\{[^}]*\}\{[^}]*\}\{[^}]*\}")
_TEX_INLINE_MATH_RE = re.compile(r"\$\$[^$\n]+\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$|\\\[.*?\\\]|\\\(.*?\\\)")

# Commands whose braced arguments are ALL non-prose (argument count -> names)
_TEX_DROP_3ARGS = frozenset({"definecolor", "addcontentsline"})
_TEX_DROP_2ARGS = frozenset({
    "colorlet", "setcounter", "addtocounter", "setlength", "addtolength",
    "newtheorem", "DeclareMathOperator",
})
_TEX_DROP_1ARG = frozenset({
    "color", "rowcolor", "cellcolor", "pagecolor", "columncolor",
    "cite", "parencite", "textcite", "parencites", "textcites", "autocite",
    "autocites", "footcite", "footcites", "fullcite", "citeauthor", "citeyear",
    "citealp", "citealt", "citep", "citet", "nocite", "cites",
    "label", "ref", "eqref", "autoref", "cref", "Cref", "pageref", "nameref",
    "includegraphics", "url", "nolinkurl", "path", "input", "include",
    "includeonly", "bibliography", "addbibresource", "bibliographystyle",
    "usepackage", "documentclass", "usetheme", "usecolortheme", "usefonttheme",
    "vspace", "hspace", "phantom", "hphantom", "vphantom", "pagenumbering",
    "pagestyle", "thispagestyle", "hypersetup", "lstset", "tcbset", "tikzset",
    "pgfplotsset", "geometry", "captionsetup", "sisetup", "graphicspath",
    "ltcontfoot", "cmidrule", "cline", "rule", "fontsize", "selectfont",
    "bibliographystyle", "printbibliography", "newrefsegment",
    "lstinputlisting", "inputminted",
})
# Commands with N non-prose leading args followed by a prose arg we KEEP
_TEX_KEEP_AFTER_ARGS: Dict[str, int] = {
    "textcolor": 1,
    "colorbox": 1,
    "href": 1,
    "fcolorbox": 2,
    "multicolumn": 2,
    "multirow": 2,
}
# Macro-definition commands to drop completely (name + optional [n][default] + body)
_TEX_MACRODEF_CMDS = frozenset({
    "newcommand", "renewcommand", "providecommand", "DeclareRobustCommand",
})
# Environments whose \begin{env} takes extra width/colspec {...} arguments
_TEX_ENV_EXTRA_ARGS: Dict[str, int] = {
    "tabular": 1,
    "tabular*": 2,
    "tabularx": 2,
    "tabulary": 2,
    "longtable": 1,
    "xltabular": 2,
    "portraitlongtable": 1,
    "landscapelongtable": 1,
    "array": 1,
    "minipage": 1,
    "multicols": 1,
}

# Unified acronym token pattern:
#   - 2..10 uppercase letters (e.g. ES, ML, SV, QC, CNV, GWAS, ANNOTSV)
#   - Alphanumeric acronyms with >=2 uppercase letters & short version/build digits
#     (e.g. GRCh38, 1KGP, DSL2, L2R, ICAv2; excludes long accession/year IDs like EGAD00001002748, FY2025)
#   - Optional hyphenated compound acronym (e.g. AU-ROC, PR-AUC, DDD-UK, 1KGP-AFR)
_ACR_SINGLE = (
    r"(?:"
    r"[1-9][A-Z]{2,}[A-Z0-9]{0,3}"
    r"|[A-Z]{2,}[a-z]{0,2}[0-9]{1,2}[A-Z]?"
    r"|[A-Z][0-9][A-Z][A-Z0-9]{0,2}"
    r"|[A-Z]{2,10}"
    r")"
)
_ACR_COMPOUND = rf"{_ACR_SINGLE}(?:-[A-Za-z0-9]{{2,10}})?"

# Standalone acronym occurrence (never slices mixed-case tool names like SvABA)
_ACRONYM_USE_RE = re.compile(
    rf"(?<![A-Za-z0-9_])({_ACR_SINGLE}(?:-[A-Z]{{2,10}})*)s?(?![A-Za-z0-9_])"
)
_TEX_KV_STYLE_RE = re.compile(
    r"\b(?:color|backgroundcolor|rulecolor|colback|colframe|coltitle|"
    r"linkcolor|citecolor|urlcolor|filecolor|labelfont|textfont|fonttitle|"
    r"basicstyle|commentstyle|keywordstyle|stringstyle|numberstyle)\s*="
)
# Parenthetical definition candidate: preceding phrase + "(ACR)"
_PAREN_DEF_RE = re.compile(
    rf"([A-Za-z0-9][A-Za-z0-9\-'\s]{{1,100}}?)\s*\(({_ACR_COMPOUND})\)"
)
# LaTeX acronym/nomenclature macros (strictly separated alternation order!)
_TEX_NEWACRONYM_RE = re.compile(
    r"\\newacronym\*?(?:\[[^\]]*\])?\{[^}]*\}\{([^}]+)\}\{([^}]+)\}"
)
_TEX_ACRO_RE = re.compile(
    r"\\(?:acro|acrodef|acroindefinite)\*?\{([^}]+)\}(?:\[[^\]]*\])?\{([^}]+)\}"
)
_TEX_NOMENCLATURE_RE = re.compile(
    r"\\nomenclature(?:\[[^\]]*\])?\{([^}]+)\}\{([^}]+)\}"
)
_TEX_ABBR_HEADER_RE = re.compile(
    r"\\(?:chapter|section|subsection)\*?\{[^}]*(?:abbreviation|acronym|nomenclature|glossary)[^}]*\}",
    re.IGNORECASE,
)
_TEX_TABLE_ROW_RE = re.compile(r"^\s*(.+?)\s*(?<!\\)&\s*(.+?)\s*(?:\\\\(?:\[[^\]]*\])?|\s*$)")

_WORD_RE = re.compile(r"\b([A-Za-z]{3,})\b")
_TOKEN_SCAN_RE = re.compile(r"([a-z]{3,}-[a-z]{3,}|[a-z]{2,}|[.,;:!?()\[\]{}/&]|---?|—|–)")
_TEX_LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
_TEX_REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}")


def _strip_tex_comment(line: str) -> str:
    if "%" not in line:
        return line
    idx = line.find("%")
    while idx >= 0:
        bs = 0
        j = idx - 1
        while j >= 0 and line[j] == "\\":
            bs += 1
            j -= 1
        if bs % 2 == 0:
            return line[:idx]
        idx = line.find("%", idx + 1)
    return line


def _consume_balanced_group(s: str, pos: int, open_ch: str, close_ch: str) -> Optional[Tuple[str, int]]:
    """Consume a balanced `{...}` or `[...]` group starting at `pos`."""
    n = len(s)
    if pos >= n or s[pos] != open_ch:
        return None
    depth = 1
    i = pos + 1
    while i < n and depth > 0:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
        i += 1
    if depth != 0:
        return s[pos + 1:], n
    return s[pos + 1:i - 1], i


def _skip_optional_brackets(s: str, pos: int, max_opts: int = 2) -> int:
    n = len(s)
    for _ in range(max_opts):
        while pos < n and s[pos] in " \t":
            pos += 1
        if pos < n and s[pos] == "[":
            res = _consume_balanced_group(s, pos, "[", "]")
            if res is not None:
                pos = res[1]
                continue
        break
    return pos


def _strip_latex_commands_for_prose(text: str) -> str:
    """
    Strip LaTeX commands, styling/color arguments, environments, math, and inline code
    while preserving genuine prose inside formatting wrappers (`\\textbf`, `\\textcolor`, `\\href`, etc.).
    """
    if not text:
        return ""

    s = text
    has_bs = "\\" in s
    if has_bs:
        # 1. Collapse discretionary line-break macros BEFORE splitting tokens so `Sv\allowbreak{}ABA` stays `SvABA`
        if "\\allowbreak" in s or "\\-" in s or "\\discretionary" in s:
            s = _TEX_DISCRETIONARY_RE.sub("", s)
        if "\\verb" in s:
            s = _TEX_VERB_INLINE_RE.sub(" ", s)
        if "\\lstinline" in s:
            s = _TEX_LSTINLINE_RE.sub(" ", s)
    if "`" in s:
        s = _INLINE_CODE_RE.sub(" ", s)
    if "$" in s or (has_bs and ("\\[" in s or "\\(" in s)):
        s = _TEX_INLINE_MATH_RE.sub(" ", s)
    if "=" in s:
        s = _TEX_KV_STYLE_RE.sub(" ", s)

    if "\\" not in s:
        return s

    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        bs_pos = s.find("\\", i)
        if bs_pos < 0:
            seg = s[i:]
            if "{" in seg or "}" in seg or "~" in seg:
                seg = seg.replace("{", " ").replace("}", " ").replace("~", " ")
            out.append(seg)
            break
        if bs_pos > i:
            seg = s[i:bs_pos]
            if "{" in seg or "}" in seg or "~" in seg:
                seg = seg.replace("{", " ").replace("}", " ").replace("~", " ")
            out.append(seg)
            i = bs_pos

        # Backslash escape
        if i + 1 >= n:
            break
        nxt = s[i + 1]
        if nxt in "&%$#_{}":
            out.append(" " if nxt in "{}" else nxt)
            i += 2
            continue
        if nxt == "\\":
            # Line break `\\` with optional `[3pt]`
            j = i + 2
            j = _skip_optional_brackets(s, j, max_opts=1)
            out.append(" ")
            i = j
            continue
        if not (nxt.isalpha() or nxt == "@"):
            out.append(" ")
            i += 2
            continue

        # Read LaTeX command name `\cmd*`
        j = i + 1
        while j < n and (s[j].isalpha() or s[j] == "@"):
            j += 1
        cmd = s[i + 1:j]
        if j < n and s[j] == "*":
            j += 1

        if cmd == "begin":
            j_arg = j
            while j_arg < n and s[j_arg] in " \t":
                j_arg += 1
            res = _consume_balanced_group(s, j_arg, "{", "}")
            if res is not None:
                env_name, j = res
                env_key = env_name.strip()
                j = _skip_optional_brackets(s, j, max_opts=2)
                extra = _TEX_ENV_EXTRA_ARGS.get(env_key, 0)
                for _ in range(extra):
                    while j < n and s[j] in " \t":
                        j += 1
                    r2 = _consume_balanced_group(s, j, "{", "}")
                    if r2 is not None:
                        j = r2[1]
                    else:
                        break
            out.append(" ")
            i = j
            continue

        if cmd == "end":
            j_arg = j
            while j_arg < n and s[j_arg] in " \t":
                j_arg += 1
            res = _consume_balanced_group(s, j_arg, "{", "}")
            if res is not None:
                j = res[1]
            out.append(" ")
            i = j
            continue

        if cmd in _TEX_MACRODEF_CMDS:
            # Skip \newcommand{\foo}[1][def]{body}
            while j < n and s[j] in " \t":
                j += 1
            if j < n and s[j] == "{":
                r1 = _consume_balanced_group(s, j, "{", "}")
                if r1 is not None:
                    j = r1[1]
            elif j < n and s[j] == "\\":
                j += 1
                while j < n and (s[j].isalpha() or s[j] == "@"):
                    j += 1
            j = _skip_optional_brackets(s, j, max_opts=2)
            while j < n and s[j] in " \t":
                j += 1
            if j < n and s[j] == "{":
                r2 = _consume_balanced_group(s, j, "{", "}")
                if r2 is not None:
                    j = r2[1]
            out.append(" ")
            i = j
            continue

        if cmd in _TEX_DROP_3ARGS:
            j = _skip_optional_brackets(s, j, max_opts=2)
            for _ in range(3):
                while j < n and s[j] in " \t":
                    j += 1
                r = _consume_balanced_group(s, j, "{", "}")
                if r is not None:
                    j = r[1]
            out.append(" ")
            i = j
            continue

        if cmd in _TEX_DROP_2ARGS:
            j = _skip_optional_brackets(s, j, max_opts=2)
            for _ in range(2):
                while j < n and s[j] in " \t":
                    j += 1
                r = _consume_balanced_group(s, j, "{", "}")
                if r is not None:
                    j = r[1]
            out.append(" ")
            i = j
            continue

        if cmd in _TEX_DROP_1ARG:
            j = _skip_optional_brackets(s, j, max_opts=2)
            while j < n and s[j] in " \t":
                j += 1
            r = _consume_balanced_group(s, j, "{", "}")
            if r is not None:
                j = r[1]
            out.append(" ")
            i = j
            continue

        if cmd in _TEX_KEEP_AFTER_ARGS:
            drop_n = _TEX_KEEP_AFTER_ARGS[cmd]
            j = _skip_optional_brackets(s, j, max_opts=2)
            for _ in range(drop_n):
                while j < n and s[j] in " \t":
                    j += 1
                r = _consume_balanced_group(s, j, "{", "}")
                if r is not None:
                    j = r[1]
            out.append(" ")
            i = j
            continue

        # All other LaTeX commands (e.g. \textbf, \textit, \section, \item, \ttfamily, \footnotesize):
        # drop the command name (and any immediate optional `[...]` layout argument) while keeping braced prose.
        j = _skip_optional_brackets(s, j, max_opts=1)
        out.append(" ")
        i = j

    return "".join(out)


def _clean_lines_for_lexical_scan(text: str) -> List[Tuple[int, str, str]]:
    """
    Yield `(line_no, raw_no_comment, prose_only)` while skipping fenced code blocks,
    display math blocks, and single-line or multi-line LaTeX verbatim/comment environments.
    """
    out: List[Tuple[int, str, str]] = []
    in_fence = False
    in_skip_env: Optional[str] = None
    in_display_math = False

    for line_no, raw in enumerate(str(text or "").splitlines(), start=1):
        if _MD_FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        # Handle multi-line skipped LaTeX environments cleanly
        if in_skip_env is not None:
            m_end = _TEX_SKIP_END_RE.search(raw)
            if m_end and m_end.group(1) == in_skip_env:
                in_skip_env = None
                raw = raw[m_end.end():]
                if not raw.strip():
                    continue
            else:
                continue

        # Handle multi-line $$ ... $$ display math
        stripped_raw = raw.strip()
        if in_display_math:
            if "$$" in stripped_raw or r"\]" in stripped_raw:
                in_display_math = False
            continue
        if stripped_raw == "$$" or stripped_raw == r"\[":
            in_display_math = True
            continue

        no_cmt = _strip_tex_comment(raw)

        # Strip any single-line `\begin{verbatim}...\end{verbatim}` (never swallow the rest of the file!)
        no_cmt_clean = _TEX_SKIP_INLINE_RE.sub(" ", no_cmt)

        # Check for multi-line skip environment starting on this line
        m_start = _TEX_SKIP_START_RE.search(no_cmt_clean)
        if m_start:
            before = no_cmt_clean[:m_start.start()]
            in_skip_env = m_start.group(1)
            if before.strip():
                prose = _strip_latex_commands_for_prose(before)
                out.append((line_no, before, prose))
            continue

        prose = _strip_latex_commands_for_prose(no_cmt_clean)
        out.append((line_no, no_cmt_clean, prose))

    return out


def _is_valid_acronym_expansion(preceding_text: str, acronym: str) -> Optional[str]:
    """
    Validate that the trailing words of `preceding_text` genuinely expand `acronym`
    by checking first-letter alignment and ordered initial/subword matching.
    Returns the matched expansion phrase if valid, else `None`.
    """
    acr_clean = re.sub(r"[^A-Za-z0-9]", "", acronym or "")
    if len(acr_clean) < 2:
        return None
    letters = acr_clean.lower()

    # Trim at the nearest sentence/clause boundary before `(ACR)`
    seg = re.split(r"[.!?;:,()\[\]{}\n]", preceding_text or "")[-1].strip()
    if not seg:
        return None
    raw_words = [w.strip("'\"") for w in seg.split() if w.strip("'\"")]
    if not raw_words:
        return None

    max_window = min(len(raw_words), len(letters) + 5, 10)
    # Try candidate suffix windows from shortest plausible to longest
    for win_len in range(1, max_window + 1):
        cand_words = raw_words[-win_len:]
        # Do not start an expansion on a pure lead stopword (e.g. "the copy number variation")
        first_low = cand_words[0].lower().split("-")[0]
        if first_low in _EXPANSION_LEAD_STOPWORDS:
            continue

        # Expand hyphenated words into sub-tokens (`field-programmable` -> `field`, `programmable`)
        subwords: List[str] = []
        for w in cand_words:
            parts = [p for p in re.split(r"[-/]", w) if p]
            subwords.extend(parts)
        if not subwords:
            continue

        # Single-word expansions are only valid when the acronym is an abbreviation of
        # a single compound/long word (>= len(letters)+2 chars) and NOT identical to it
        if len(subwords) == 1:
            sw0 = re.sub(r"[^a-z0-9]", "", subwords[0].lower())
            if len(sw0) < len(letters) + 2 or sw0 == letters:
                continue

        # Check first-character alignment (`1KGP` allows `1` to match `1000` or `one`)
        first_sw = re.sub(r"[^a-z0-9]", "", subwords[0].lower())
        if not first_sw:
            continue
        if letters[0] == "1":
            if not (first_sw.startswith("1") or first_sw == "one"):
                continue
        elif first_sw[0] != letters[0]:
            continue

        # Walk acronym letters greedily across subwords, tracking initial matches & coverage
        li = 0
        initial_hits = 0
        matched_subwords = 0
        total_content_subwords = 0

        for sw_idx, sw in enumerate(subwords):
            sw_clean = re.sub(r"[^a-z0-9]", "", sw.lower())
            if not sw_clean:
                continue
            is_connector = sw_clean in _EXPANSION_CONNECTOR_WORDS and sw_idx > 0
            if not is_connector:
                total_content_subwords += 1

            if li >= len(letters):
                continue

            # Special handling for numeric tokens like `1000` matching `1k` in `1KGP`
            if sw_clean == "1000" and letters[li:li + 2] == "1k":
                li += 2
                initial_hits += 2
                matched_subwords += 1
                continue

            # Match initial of this subword first
            pos = 0
            sw_matched = False
            if sw_clean[0] == letters[li]:
                li += 1
                initial_hits += 1
                pos = 1
                sw_matched = True

            # Allow subsequent letters of acronym to match inside the same subword
            # (e.g. `microarray` -> `MA`, `Toolkit` -> `TK`, `GENomics` -> `GEN`, `GRCh38` -> `h38`)
            if sw_matched:
                matched_subwords += 1
                # Look ahead: stop consuming inside current subword if remaining letters
                # match the initials of remaining subwords better.
                rem_subwords = subwords[sw_idx + 1:]
                while li < len(letters):
                    # If the next remaining subword starts with letters[li], let it take that letter
                    next_non_conn = next(
                        (re.sub(r"[^a-z0-9]", "", rw.lower()) for rw in rem_subwords
                         if re.sub(r"[^a-z0-9]", "", rw.lower()) not in _EXPANSION_CONNECTOR_WORDS),
                        "",
                    )
                    if next_non_conn and next_non_conn.startswith(letters[li]):
                        break
                    found_at = sw_clean.find(letters[li], pos)
                    if found_at >= 0:
                        pos = found_at + 1
                        li += 1
                    else:
                        break
            elif not is_connector and sw_idx > 0:
                # Allow trailing descriptor words (e.g. "curve" in AUROC, "system") only if few
                continue

        if li != len(letters):
            continue

        # Require strong initial correspondence so arbitrary prose never passes
        min_initials = len(letters) if len(letters) == 2 else max(2, math.ceil(len(letters) * 0.5))
        if initial_hits < min_initials:
            continue
        if total_content_subwords > 0 and matched_subwords < max(1, total_content_subwords - 2):
            continue
        return " ".join(cand_words)

    return None


def _extract_table_abbreviation_defs(
    no_cmt: str,
    *,
    in_abbr_section: bool,
) -> List[Tuple[str, str]]:
    """
    Extract `(acronym, expansion)` definitions from LaTeX abbreviation/nomenclature
    table rows such as `\\textbf{ACMG} & American College of Medical Genetics \\\\`
    or `\\textbf{FN / FP} & False negative / false positive \\\\`.
    """
    if "&" not in no_cmt:
        return []
    m = _TEX_TABLE_ROW_RE.match(no_cmt)
    if not m:
        return []
    col1_raw, col2_raw = m.group(1), m.group(2)
    col1 = _strip_latex_commands_for_prose(col1_raw).strip()
    col2 = _strip_latex_commands_for_prose(col2_raw).strip()
    if not col1 or not col2:
        return []

    # Skip table header rows (e.g. "Abbreviation & Full Term")
    col1_words_low = {w.lower() for w in re.findall(r"[A-Za-z]+", col1)}
    col2_words_low = {w.lower() for w in re.findall(r"[A-Za-z]+", col2)}
    if col1_words_low and col1_words_low.issubset(_ABBR_TABLE_HEADER_WORDS):
        return []
    if col2_words_low and col2_words_low.issubset(_ABBR_TABLE_HEADER_WORDS):
        return []

    # Expansion column must look like prose (at least 2 alphabetic words, or >=1 word in abbr section)
    alpha_words_col2 = re.findall(r"[A-Za-z]{2,}", col2)
    if len(alpha_words_col2) < (1 if in_abbr_section else 2):
        return []

    # Split slash-separated entries like "FN / FP" or "RD / RP / SR"
    candidates = [part.strip() for part in col1.split("/") if part.strip()]
    if not candidates or len(candidates) > 4:
        return []

    defs: List[Tuple[str, str]] = []
    exp_parts = [p.strip() for p in col2.split("/")]
    for idx, cand in enumerate(candidates):
        if " " in cand or len(cand) < 2 or len(cand) > 16:
            continue
        if not any(c.isupper() for c in cand):
            continue
        exp_for_cand = exp_parts[idx] if idx < len(exp_parts) else col2
        if in_abbr_section:
            defs.append((cand, exp_for_cand))
        else:
            # Outside an explicit abbreviations file/section, require strict acronym shape + initials check
            if re.fullmatch(_ACR_COMPOUND, cand) and _is_valid_acronym_expansion(exp_for_cand, cand):
                defs.append((cand, exp_for_cand))
    return defs


def _normalize_spelling_standard(spelling_standard: Any) -> str:
    raw = str(spelling_standard or "auto").strip().lower()
    if raw in ("en-gb", "en_gb", "gb", "uk", "british"):
        return "en-GB"
    if raw in ("en-us", "en_us", "us", "american"):
        return "en-US"
    return "auto"


def _collect_documents(
    project_or_docs: Any,
    *,
    include_research: bool = False,
) -> List[Tuple[str, str]]:
    """
    Normalize either a `MultiWriterProject` or `[(title, text), ...]` into
    manuscript reading order.

    For `MultiWriterProject`, walks `root_item_ids` depth-first in Binder order,
    skipping Trash items and excluding `research` notes by default unless
    `include_research=True`.
    """
    if isinstance(project_or_docs, (list, tuple)):
        return [(str(t), str(txt or "")) for t, txt in project_or_docs]

    items = getattr(project_or_docs, "items", None)
    if not isinstance(items, dict):
        return []

    trash_fn = getattr(project_or_docs, "is_in_trash", None)
    allowed_types = ("text", "research") if include_research else ("text",)

    def _is_trashed(iid: str, item: Any) -> bool:
        if getattr(item, "type", "") == "trash":
            return True
        if callable(trash_fn):
            try:
                return bool(trash_fn(iid))
            except Exception as exc:
                log_suppressed(_logger, f"Trash check failed for binder item {iid!r}", exc)
        return False

    ordered_ids: List[str] = []
    seen: Set[str] = set()

    def _walk(ids: Sequence[str]) -> None:
        for iid in ids:
            if iid in seen or iid not in items:
                continue
            seen.add(iid)
            item = items[iid]
            if _is_trashed(iid, item):
                continue
            ordered_ids.append(iid)
            children = getattr(item, "children", None) or []
            if children:
                _walk(children)

    roots = getattr(project_or_docs, "root_item_ids", None)
    if roots:
        _walk(list(roots))
    # Append any unreferenced non-trash items in deterministic fallback order
    for iid, item in items.items():
        if iid not in seen and not _is_trashed(iid, item):
            seen.add(iid)
            ordered_ids.append(iid)

    docs: List[Tuple[str, str]] = []
    for iid in ordered_ids:
        item = items[iid]
        if getattr(item, "type", "") in allowed_types:
            title = str(getattr(item, "title", iid))
            txt = project_or_docs.get_text(iid) if hasattr(project_or_docs, "get_text") else ""
            docs.append((title, txt))
    return docs


def _classify_following_role(tokens: List[str], next_idx: int) -> str:
    """
    Classify whether a compound at `tokens[... : next_idx]` acts as an attributive
    pre-nominal `'modifier'` (followed by a content noun) or a standalone `'noun_phrase'`
    (followed by punctuation, end of line, or a function/verb word).
    """
    if next_idx >= len(tokens):
        return "noun_phrase"
    nxt = tokens[next_idx]
    if not nxt or not nxt[0].isalpha():
        return "noun_phrase"
    if nxt in _POST_NP_FUNCTION_WORDS:
        return "noun_phrase"
    return "modifier"


def audit_project_terminology(
    project_or_docs: Any,
    *,
    spelling_standard: str = "auto",
    include_research: bool = False,
) -> Dict[str, Any]:
    """
    Audit cross-chapter acronyms, UK/US spelling drift, hyphenation drift, and
    LaTeX `\\label`/`\\ref` integrity across a project or document list.

    Args:
        project_or_docs: `MultiWriterProject` or `Sequence[Tuple[title, text]]`.
        spelling_standard: `'auto'` (flag mixed UK+US pairs), `'en-GB'`, or `'en-US'`
            (case-insensitive).
        include_research: Whether to include Binder `'research'` notes when auditing
            a `MultiWriterProject` (default `False` — manuscript chapters only).
    """
    docs = _collect_documents(project_or_docs, include_research=include_research)
    std = _normalize_spelling_standard(spelling_standard)

    # Acronym tracking containers
    prose_defs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    glossary_defs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    acro_uses: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    # Word frequency containers for UK/US spelling checks
    word_counts: Dict[str, int] = defaultdict(int)
    word_chapters: Dict[str, List[str]] = defaultdict(list)

    # Single-pass O(N) hyphenation containers
    # Maps (w1, w2) -> {"modifier": int, "noun_phrase": int}
    hyphen_roles: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(lambda: {"modifier": 0, "noun_phrase": 0})
    hyphen_chapters: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    # Tokenized lines retained once for O(N) spaced-bigram lookup
    doc_token_lines: List[Tuple[str, List[List[str]]]] = []

    # LaTeX label / cross-reference containers
    labels_defined: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    refs_used: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for doc_idx, (doc_title, raw_text) in enumerate(docs):
        cleaned = _clean_lines_for_lexical_scan(raw_text)
        title_low = doc_title.lower()
        in_abbr_section = any(
            kw in title_low for kw in ("abbreviation", "acronym", "nomenclature", "glossary")
        )
        token_lines_for_doc: List[List[str]] = []

        for line_no, no_cmt, prose in cleaned:
            has_bs_cmt = "\\" in no_cmt
            if has_bs_cmt and _TEX_ABBR_HEADER_RE.search(no_cmt):
                in_abbr_section = True

            # 1. LaTeX labels & refs (from uncommented TeX line)
            if has_bs_cmt:
                if "\\label{" in no_cmt:
                    for m in _TEX_LABEL_RE.finditer(no_cmt):
                        lbl = m.group(1).strip()
                        if lbl:
                            labels_defined[lbl].append({"chapter": doc_title, "line_no": line_no})
                if "ref{" in no_cmt:
                    for m in _TEX_REF_RE.finditer(no_cmt):
                        for raw_r in m.group(1).split(","):
                            rk = raw_r.strip()
                            if rk:
                                refs_used[rk].append({"chapter": doc_title, "line_no": line_no})

            # 2a. LaTeX glossary/acronym macros (\newacronym, \acro, \nomenclature)
            is_glossary_line = False
            if has_bs_cmt:
                if "\\newacronym" in no_cmt:
                    for m in _TEX_NEWACRONYM_RE.finditer(no_cmt):
                        acr = _strip_latex_commands_for_prose(m.group(1)).strip()
                        exp = _strip_latex_commands_for_prose(m.group(2)).strip()
                        if acr and acr not in _UNIVERSAL_ACRONYMS:
                            glossary_defs[acr].append({
                                "doc_idx": doc_idx,
                                "chapter": doc_title,
                                "line_no": line_no,
                                "expansion": exp or "LaTeX \\newacronym",
                            })
                            is_glossary_line = True
                if "\\acro" in no_cmt:
                    for m in _TEX_ACRO_RE.finditer(no_cmt):
                        acr = _strip_latex_commands_for_prose(m.group(1)).strip()
                        exp = _strip_latex_commands_for_prose(m.group(2)).strip()
                        if acr and acr not in _UNIVERSAL_ACRONYMS:
                            glossary_defs[acr].append({
                                "doc_idx": doc_idx,
                                "chapter": doc_title,
                                "line_no": line_no,
                                "expansion": exp or "LaTeX \\acro",
                            })
                            is_glossary_line = True
                if "\\nomenclature" in no_cmt:
                    for m in _TEX_NOMENCLATURE_RE.finditer(no_cmt):
                        acr = _strip_latex_commands_for_prose(m.group(1)).strip()
                        exp = _strip_latex_commands_for_prose(m.group(2)).strip()
                        if acr and acr not in _UNIVERSAL_ACRONYMS:
                            glossary_defs[acr].append({
                                "doc_idx": doc_idx,
                                "chapter": doc_title,
                                "line_no": line_no,
                                "expansion": exp or "LaTeX \\nomenclature",
                            })
                            is_glossary_line = True

            # 2b. Frontmatter / glossary abbreviation table rows (`\textbf{ACR} & Expansion \\`)
            if "&" in no_cmt:
                tbl_defs = _extract_table_abbreviation_defs(no_cmt, in_abbr_section=in_abbr_section)
                if tbl_defs:
                    is_glossary_line = True
                    for acr, exp in tbl_defs:
                        if acr not in _UNIVERSAL_ACRONYMS:
                            glossary_defs[acr].append({
                                "doc_idx": doc_idx,
                                "chapter": doc_title,
                                "line_no": line_no,
                                "expansion": exp,
                            })

            # 2c. Prose parenthetical definitions ("Copy Number Variation (CNV)")
            if not is_glossary_line and "(" in prose:
                for m in _PAREN_DEF_RE.finditer(prose):
                    preceding = m.group(1)
                    acr = m.group(2).strip()
                    if acr in _UNIVERSAL_ACRONYMS or acr in _COMMON_UPPERCASE_WORDS:
                        continue
                    matched_exp = _is_valid_acronym_expansion(preceding, acr)
                    if matched_exp is not None:
                        prose_defs[acr].append({
                            "doc_idx": doc_idx,
                            "chapter": doc_title,
                            "line_no": line_no,
                            "expansion": matched_exp,
                        })

            # 3. Acronym uses (exclude ALL-CAPS heading lines of >=3 words & glossary rows)
            stripped_prose = prose.strip()
            if not stripped_prose:
                continue
            is_all_caps_heading = (
                stripped_prose.isupper()
                and len(stripped_prose.split()) >= 3
            )
            if not is_all_caps_heading and not is_glossary_line:
                for m in _ACRONYM_USE_RE.finditer(prose):
                    acr = m.group(1)
                    if acr in _UNIVERSAL_ACRONYMS or acr in _COMMON_UPPERCASE_WORDS:
                        continue
                    acro_uses[acr].append({
                        "doc_idx": doc_idx,
                        "chapter": doc_title,
                        "line_no": line_no,
                    })

            prose_low = prose.lower()

            # 4. Word frequencies for UK/US spelling checks (track only watched UK/US words)
            for w in _WORD_RE.findall(prose_low):
                if w in _SPELLING_WATCH_WORDS:
                    word_counts[w] += 1
                    if not word_chapters[w] or word_chapters[w][-1] != doc_title:
                        word_chapters[w].append(doc_title)

            # 5. Single-pass tokenization for hyphenation drift (O(N))
            tokens = _TOKEN_SCAN_RE.findall(prose_low)
            if tokens:
                token_lines_for_doc.append(tokens)
                if "-" in prose_low:
                    for ti, tok in enumerate(tokens):
                        if "-" in tok and tok[0].isalpha() and tok[-1].isalpha():
                            parts = tok.split("-")
                            if len(parts) == 2 and len(parts[0]) >= 3 and len(parts[1]) >= 3:
                                w1, w2 = parts[0], parts[1]
                                if w1 not in _HYPHEN_STOPWORDS and w2 not in _HYPHEN_STOPWORDS:
                                    pair = (w1, w2)
                                    role = _classify_following_role(tokens, ti + 1)
                                    hyphen_roles[pair][role] += 1
                                    if not hyphen_chapters[pair] or hyphen_chapters[pair][-1] != doc_title:
                                        hyphen_chapters[pair].append(doc_title)

        doc_token_lines.append((doc_title, token_lines_for_doc))

    # Build combined defined-acronyms index (prose + glossary)
    all_defined_acronyms: Set[str] = set(prose_defs.keys()) | set(glossary_defs.keys())

    def _is_acronym_defined(acr: str) -> bool:
        if acr in all_defined_acronyms:
            return True
        # Compound hyphenated acronyms (e.g. `1KGP-AFR`) count as defined when every
        # component is itself defined or universal/common
        if "-" in acr:
            parts = [p for p in acr.split("-") if p]
            if parts and all(
                p in all_defined_acronyms
                or p in _UNIVERSAL_ACRONYMS
                or p in _COMMON_UPPERCASE_WORDS
                for p in parts
            ):
                return True
        return False

    # Evaluate acronym lifecycle
    undefined_acronyms: List[Dict[str, Any]] = []
    used_before_definition: List[Dict[str, Any]] = []
    reexpanded_acronyms: List[Dict[str, Any]] = []

    for acr in sorted(set(acro_uses.keys()) | all_defined_acronyms):
        uses = acro_uses.get(acr, [])
        p_defs = prose_defs.get(acr, [])
        g_defs = glossary_defs.get(acr, [])
        defined = _is_acronym_defined(acr)

        if not defined and len(uses) >= 2:
            undefined_acronyms.append({
                "acronym": acr,
                "uses": len(uses),
                "first_chapter": uses[0]["chapter"],
                "first_line": uses[0]["line_no"],
            })
        elif p_defs and not g_defs and uses:
            # Acronym defined only in prose: verify first use is not before first definition
            first_def = p_defs[0]
            first_use = uses[0]
            if (first_use["doc_idx"], first_use["line_no"]) < (first_def["doc_idx"], first_def["line_no"]):
                used_before_definition.append({
                    "acronym": acr,
                    "first_use_chapter": first_use["chapter"],
                    "first_use_line": first_use["line_no"],
                    "defined_chapter": first_def["chapter"],
                    "defined_line": first_def["line_no"],
                })
        if len(p_defs) > 1:
            unique_ch = sorted({d["chapter"] for d in p_defs})
            reexpanded_acronyms.append({
                "acronym": acr,
                "definition_count": len(p_defs),
                "chapters": unique_ch,
            })

    # Evaluate UK/US spelling consistency
    spelling_conflicts: List[Dict[str, Any]] = []
    for uk, us in UK_US_SPELLING_PAIRS:
        uk_n = word_counts.get(uk, 0)
        us_n = word_counts.get(us, 0)
        if std == "en-GB" and us_n > 0:
            spelling_conflicts.append({
                "uk": uk,
                "us": us,
                "uk_count": uk_n,
                "us_count": us_n,
                "reason": f"en-GB lock violated by '{us}' ({us_n}x)",
                "chapters": sorted(set(word_chapters.get(us, []))),
            })
        elif std == "en-US" and uk_n > 0:
            spelling_conflicts.append({
                "uk": uk,
                "us": us,
                "uk_count": uk_n,
                "us_count": us_n,
                "reason": f"en-US lock violated by '{uk}' ({uk_n}x)",
                "chapters": sorted(set(word_chapters.get(uk, []))),
            })
        elif std == "auto" and uk_n > 0 and us_n > 0:
            spelling_conflicts.append({
                "uk": uk,
                "us": us,
                "uk_count": uk_n,
                "us_count": us_n,
                "reason": f"Mixed UK '{uk}' ({uk_n}x) and US '{us}' ({us_n}x)",
                "chapters": sorted(set(word_chapters.get(uk, []) + word_chapters.get(us, []))),
            })

    # Single-pass O(N) spaced-bigram lookup against collected hyphen_roles keys
    spaced_roles: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(lambda: {"modifier": 0, "noun_phrase": 0})
    spaced_chapters: Dict[Tuple[str, str], List[str]] = defaultdict(list)

    if hyphen_roles:
        for d_title, tok_lines in doc_token_lines:
            for tokens in tok_lines:
                tlen = len(tokens)
                for ti in range(tlen - 1):
                    pair = (tokens[ti], tokens[ti + 1])
                    if pair in hyphen_roles:
                        role = _classify_following_role(tokens, ti + 2)
                        spaced_roles[pair][role] += 1
                        if not spaced_chapters[pair] or spaced_chapters[pair][-1] != d_title:
                            spaced_chapters[pair].append(d_title)

    # Evaluate hyphenation drift: flag ONLY when both hyphenated and spaced forms occur
    # in the same grammatical role (avoiding false positives on compound-modifier vs noun-phrase)
    hyphenation_conflicts: List[Dict[str, Any]] = []
    for pair, h_r in sorted(hyphen_roles.items()):
        w1, w2 = pair
        s_r = spaced_roles.get(pair)
        if not s_r:
            continue
        same_role_conflict = (
            (h_r["modifier"] > 0 and s_r["modifier"] > 0)
            or (h_r["noun_phrase"] > 0 and s_r["noun_phrase"] > 0)
        )
        if not same_role_conflict:
            continue
        h_count = h_r["modifier"] + h_r["noun_phrase"]
        s_count = s_r["modifier"] + s_r["noun_phrase"]
        hyphenation_conflicts.append({
            "hyphenated": f"{w1}-{w2}",
            "spaced": f"{w1} {w2}",
            "hyphenated_count": h_count,
            "spaced_count": s_count,
            "chapters": sorted(set(hyphen_chapters[pair] + spaced_chapters[pair])),
        })

    # Evaluate LaTeX labels & cross-references
    duplicate_labels = [
        {"label": lbl, "locations": locs}
        for lbl, locs in sorted(labels_defined.items())
        if len(locs) > 1
    ]
    dangling_refs = [
        {"ref": rk, "locations": locs}
        for rk, locs in sorted(refs_used.items())
        if rk not in labels_defined
    ]

    total_findings = (
        len(undefined_acronyms)
        + len(used_before_definition)
        + len(reexpanded_acronyms)
        + len(spelling_conflicts)
        + len(hyphenation_conflicts)
        + len(duplicate_labels)
        + len(dangling_refs)
    )

    return {
        "documents_scanned": len(docs),
        "spelling_standard": std,
        "total_findings": total_findings,
        "undefined_acronyms": undefined_acronyms,
        "used_before_definition": used_before_definition,
        "reexpanded_acronyms": reexpanded_acronyms,
        "spelling_conflicts": spelling_conflicts,
        "hyphenation_conflicts": hyphenation_conflicts,
        "duplicate_labels": duplicate_labels,
        "dangling_refs": dangling_refs,
        "defined_acronyms_count": len(all_defined_acronyms),
        "labels_count": len(labels_defined),
    }


def format_terminology_report_markdown(report: Dict[str, Any]) -> str:
    """Render a concise Markdown summary of a terminology consistency audit."""
    total = int(report.get("total_findings", 0))
    badge = "✅ CLEAN" if total == 0 else f"⚠️ {total} FINDING(S)"
    lines = [
        f"## Cross-Chapter Terminology & Reference Audit — {badge}",
        f"- **Documents Scanned:** {report.get('documents_scanned', 0)} · "
        f"**Defined Acronyms:** {report.get('defined_acronyms_count', 0)} · "
        f"**LaTeX Labels:** {report.get('labels_count', 0)}",
    ]

    if report.get("dangling_refs"):
        lines.append("\n### Dangling LaTeX Cross-References")
        for item in report["dangling_refs"][:15]:
            loc = item["locations"][0]
            lines.append(f"- ❌ `\\ref{{{item['ref']}}}` undefined (first seen in *{loc['chapter']}* L{loc['line_no']})")

    if report.get("duplicate_labels"):
        lines.append("\n### Duplicate LaTeX Labels")
        for item in report["duplicate_labels"][:15]:
            chaps = ", ".join(f"{l['chapter']}:L{l['line_no']}" for l in item["locations"])
            lines.append(f"- ❌ `\\label{{{item['label']}}}` duplicated at {chaps}")

    if report.get("spelling_conflicts"):
        lines.append("\n### UK / US Spelling Drift")
        for item in report["spelling_conflicts"][:15]:
            lines.append(f"- ⚠️ {item['reason']} ({', '.join(item['chapters'][:4])})")

    if report.get("used_before_definition"):
        lines.append("\n### Acronyms Used Before First Definition")
        for item in report["used_before_definition"][:15]:
            lines.append(
                f"- ⚠️ **{item['acronym']}** used in *{item['first_use_chapter']}* L{item['first_use_line']} "
                f"before definition in *{item['defined_chapter']}* L{item['defined_line']}"
            )

    if report.get("reexpanded_acronyms"):
        lines.append("\n### Redundant Acronym Re-Expansions")
        for item in report["reexpanded_acronyms"][:15]:
            chaps = ", ".join(item.get("chapters", [])[:4])
            lines.append(
                f"- ⚠️ **{item['acronym']}** re-expanded {item['definition_count']}x"
                + (f" ({chaps})" if chaps else "")
            )

    if report.get("undefined_acronyms"):
        lines.append("\n### Undefined Acronyms (≥2 uses)")
        for item in report["undefined_acronyms"][:15]:
            lines.append(
                f"- ⚠️ **{item['acronym']}** ({item['uses']}x, first seen in *{item['first_chapter']}* L{item['first_line']})"
            )

    if report.get("hyphenation_conflicts"):
        lines.append("\n### Hyphenation Drift")
        for item in report["hyphenation_conflicts"][:15]:
            lines.append(
                f"- ⚠️ `{item['hyphenated']}` ({item['hyphenated_count']}x) vs `{item['spaced']}` ({item['spaced_count']}x)"
            )

    if total == 0:
        lines.append("\nAll acronyms, spelling variants, hyphenations, and LaTeX cross-references are consistent.")
    return "\n".join(lines)
