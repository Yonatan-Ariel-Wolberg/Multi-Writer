"""
Multi-Writer — Cross-Chapter Acronym, Spelling, Hyphenation & Label Auditor
======================================================================
Module:       multi_writer.analysis.terminology_auditor
Layer:        Manuscript Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (collections, re, typing)

Purpose:
    Scans an entire Multi-Writer project (or ordered list of chapter texts) in
    manuscript reading order to detect cross-chapter academic & editorial
    inconsistencies that single-file spellcheckers miss:
      1. Acronym lifecycle issues (undefined acronyms, used-before-definition,
         and redundant multi-chapter re-expansions).
      2. Mixed UK / US spelling drift across chapters (e.g. analyse vs analyze,
         modelling vs modeling, colour vs color, paediatric vs pediatric).
      3. Hyphenation drift (e.g. copy-number vs copy number, real-time vs real time).
      4. Cross-chapter LaTeX `\\label{}` duplicates and dangling `\\ref{}` /
         `\\eqref{}` / `\\autoref{}` / `\\cref{}` links.

Key Invariants & Design Notes:
    - 100% pure-Python stdlib, zero external dependencies, strictly read-only.
    - Strips Markdown fenced code blocks, LaTeX `%` comments, and
      `verbatim`/`lstlisting`/`minted` environments prior to lexical scanning.
"""

import re
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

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

# Universal acronyms/abbreviations and Roman numerals that need not be expanded
_UNIVERSAL_ACRONYMS = frozenset({
    "DNA", "RNA", "PCR", "PDF", "CSV", "TSV", "TXT", "DOC", "DOCX", "ODT",
    "JSON", "YAML", "XML", "HTML", "HTTP", "HTTPS", "URL", "URI", "UTF",
    "ASCII", "CPU", "GPU", "RAM", "ROM", "SSD", "HDD", "API", "CLI", "GUI",
    "IDE", "SQL", "DOI", "ISBN", "ISSN", "PMID", "USA", "EUR", "USD", "GBP",
    "ZAR", "GMT", "UTC", "ISO", "IEEE", "POSIX", "UNIX", "LINUX", "MACOS",
    "MIT", "BSD", "GPL", "LGPL", "TODO", "NOTE", "WARN", "PASS", "FAIL",
    "FIG", "TAB", "EQN", "SEC", "APP", "REF", "MAX", "MIN", "AVG", "STD",
    "III", "VII", "VIII", "XII", "XIII", "XIV", "XVI", "XVII", "XVIII",
})

_HYPHEN_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over",
    "under", "more", "most", "very", "such", "each", "both", "than", "then",
    "have", "were", "been", "being", "will", "would", "could", "should",
    "non", "sub", "pre", "post", "anti", "self", "well", "high", "low",
})

_MD_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")
_TEX_VERB_START_RE = re.compile(r"\\begin\{(?:verbatim|lstlisting|minted|comment)\*?\}")
_TEX_VERB_END_RE = re.compile(r"\\end\{(?:verbatim|lstlisting|minted|comment)\*?\}")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_TEX_CMD_ARG_IGNORE_RE = re.compile(
    r"\\(?:cite|parencite|textcite|parencites|textcites|autocite|footcite|"
    r"label|ref|eqref|autoref|cref|Cref|pageref|includegraphics|url|href|input|include|"
    r"bibliography|addbibresource|usepackage|documentclass)\*?(?:\[[^\]]*\])*\{[^}]*\}"
)

# Acronym definitions:
# 1) "Some Full Term (ACR)" — require at least 2 capitalized/alpha words before "(ACR)"
_PAREN_DEF_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9\-']+(?:\s+[A-Za-z][A-Za-z0-9\-']+){1,7})\s*\(([A-Z][A-Z0-9]{2,5})\)")
# 2) LaTeX glossary/acronym macros: \acro{ACR}{Full} or \newacronym{id}{ACR}{Full}
_TEX_ACRO_DEF_RE = re.compile(r"\\(?:acro|newacronym)\*?\{[^}]*\}\{([A-Z][A-Z0-9]{2,5})\}(?:\{[^}]*\})?|\\acro\{([A-Z][A-Z0-9]{2,5})\}\{[^}]+\}")
# Acronym standalone occurrence (3..6 uppercase letters, optionally plural 's')
_ACRONYM_USE_RE = re.compile(r"\b([A-Z]{3,6})s?\b")
_WORD_RE = re.compile(r"\b([A-Za-z]{3,})\b")
_HYPHEN_PAIR_RE = re.compile(r"\b([a-z]{3,})-([a-z]{3,})\b")
_TEX_LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
_TEX_REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}")


def _strip_tex_comment(line: str) -> str:
    for idx, ch in enumerate(line):
        if ch == "%":
            bs = 0
            j = idx - 1
            while j >= 0 and line[j] == "\\":
                bs += 1
                j -= 1
            if bs % 2 == 0:
                return line[:idx]
    return line


def _clean_lines_for_lexical_scan(text: str) -> List[Tuple[int, str, str]]:
    """
    Yield `(line_no, raw_no_comment, prose_only)` while skipping fenced code and
    LaTeX verbatim blocks.
    """
    out: List[Tuple[int, str, str]] = []
    in_fence = False
    in_verb = False
    for line_no, raw in enumerate(str(text or "").splitlines(), start=1):
        if _MD_FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if _TEX_VERB_START_RE.search(raw):
            in_verb = True
            continue
        if in_verb:
            if _TEX_VERB_END_RE.search(raw):
                in_verb = False
            continue
        no_cmt = _strip_tex_comment(raw)
        prose = _INLINE_CODE_RE.sub(" ", no_cmt)
        prose = _TEX_CMD_ARG_IGNORE_RE.sub(" ", prose)
        out.append((line_no, no_cmt, prose))
    return out


def _collect_documents(project_or_docs: Any) -> List[Tuple[str, str]]:
    """Normalize either a MultiWriterProject or [(title, text), ...] into ordered chapter tuples."""
    if isinstance(project_or_docs, (list, tuple)):
        return [(str(t), str(txt or "")) for t, txt in project_or_docs]

    items = getattr(project_or_docs, "items", None)
    if not isinstance(items, dict):
        return []

    trash_fn = getattr(project_or_docs, "is_in_trash", None)
    docs: List[Tuple[str, str]] = []
    for iid, item in items.items():
        if callable(trash_fn):
            try:
                if trash_fn(iid):
                    continue
            except Exception:
                pass
        if getattr(item, "type", "") in ("text", "research"):
            title = str(getattr(item, "title", iid))
            txt = project_or_docs.get_text(iid) if hasattr(project_or_docs, "get_text") else ""
            docs.append((title, txt))
    return docs


def audit_project_terminology(
    project_or_docs: Any,
    *,
    spelling_standard: str = "auto",
) -> Dict[str, Any]:
    """
    Audit cross-chapter acronyms, UK/US spelling drift, hyphenation drift, and
    LaTeX `\\label`/`\\ref` integrity across a project or document list.

    Args:
        project_or_docs: `MultiWriterProject` or `Sequence[Tuple[title, text]]`.
        spelling_standard: `'auto'` (flag mixed UK+US pairs), `'en-GB'`, or `'en-US'`.
    """
    docs = _collect_documents(project_or_docs)
    std = str(spelling_standard or "auto").strip()

    # Tracking containers
    acro_defs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    acro_uses: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    word_counts: Dict[str, int] = defaultdict(int)
    word_chapters: Dict[str, List[str]] = defaultdict(list)

    hyphen_counts: Dict[Tuple[str, str], int] = defaultdict(int)
    hyphen_chapters: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    spaced_corpus_lower_by_doc: List[Tuple[str, str]] = []

    labels_defined: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    refs_used: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for doc_idx, (doc_title, raw_text) in enumerate(docs):
        cleaned = _clean_lines_for_lexical_scan(raw_text)
        doc_prose_parts: List[str] = []

        for line_no, no_cmt, prose in cleaned:
            doc_prose_parts.append(prose.lower())

            # 1. LaTeX labels & refs (from raw uncommented TeX line)
            for m in _TEX_LABEL_RE.finditer(no_cmt):
                lbl = m.group(1).strip()
                if lbl:
                    labels_defined[lbl].append({"chapter": doc_title, "line_no": line_no})
            for m in _TEX_REF_RE.finditer(no_cmt):
                for raw_r in m.group(1).split(","):
                    rk = raw_r.strip()
                    if rk:
                        refs_used[rk].append({"chapter": doc_title, "line_no": line_no})

            # 2. Acronym definitions
            for m in _PAREN_DEF_RE.finditer(prose):
                expansion = m.group(1).strip()
                acr = m.group(2).strip()
                if acr not in _UNIVERSAL_ACRONYMS:
                    acro_defs[acr].append({
                        "doc_idx": doc_idx,
                        "chapter": doc_title,
                        "line_no": line_no,
                        "expansion": expansion,
                    })
            for m in _TEX_ACRO_DEF_RE.finditer(no_cmt):
                acr = (m.group(1) or m.group(2) or "").strip()
                if acr and acr not in _UNIVERSAL_ACRONYMS:
                    acro_defs[acr].append({
                        "doc_idx": doc_idx,
                        "chapter": doc_title,
                        "line_no": line_no,
                        "expansion": "LaTeX macro",
                    })

            # 3. Acronym uses (exclude ALL-CAPS heading lines of >=3 words)
            stripped_prose = prose.strip()
            is_all_caps_heading = (
                len(stripped_prose.split()) >= 3
                and stripped_prose == stripped_prose.upper()
                and any(c.isalpha() for c in stripped_prose)
            )
            if not is_all_caps_heading:
                for m in _ACRONYM_USE_RE.finditer(prose):
                    acr = m.group(1)
                    if acr in _UNIVERSAL_ACRONYMS:
                        continue
                    acro_uses[acr].append({
                        "doc_idx": doc_idx,
                        "chapter": doc_title,
                        "line_no": line_no,
                    })

            # 4. Word frequencies for UK/US spelling checks
            for m in _WORD_RE.finditer(prose):
                w = m.group(1).lower()
                word_counts[w] += 1
                if not word_chapters[w] or word_chapters[w][-1] != doc_title:
                    word_chapters[w].append(doc_title)

            # 5. Hyphenated pairs
            for m in _HYPHEN_PAIR_RE.finditer(prose.lower()):
                w1, w2 = m.group(1), m.group(2)
                if w1 in _HYPHEN_STOPWORDS or w2 in _HYPHEN_STOPWORDS:
                    continue
                pair = (w1, w2)
                hyphen_counts[pair] += 1
                if not hyphen_chapters[pair] or hyphen_chapters[pair][-1] != doc_title:
                    hyphen_chapters[pair].append(doc_title)

        spaced_corpus_lower_by_doc.append((doc_title, "\n".join(doc_prose_parts)))

    # Evaluate acronym lifecycle
    undefined_acronyms: List[Dict[str, Any]] = []
    used_before_definition: List[Dict[str, Any]] = []
    reexpanded_acronyms: List[Dict[str, Any]] = []

    for acr in sorted(set(acro_uses.keys()) | set(acro_defs.keys())):
        uses = acro_uses.get(acr, [])
        defs = acro_defs.get(acr, [])
        if not defs and len(uses) >= 2:
            undefined_acronyms.append({
                "acronym": acr,
                "uses": len(uses),
                "first_chapter": uses[0]["chapter"],
                "first_line": uses[0]["line_no"],
            })
        elif defs and uses:
            first_def = defs[0]
            first_use = uses[0]
            if (first_use["doc_idx"], first_use["line_no"]) < (first_def["doc_idx"], first_def["line_no"]):
                used_before_definition.append({
                    "acronym": acr,
                    "first_use_chapter": first_use["chapter"],
                    "first_use_line": first_use["line_no"],
                    "defined_chapter": first_def["chapter"],
                    "defined_line": first_def["line_no"],
                })
        if len(defs) > 1:
            unique_ch = sorted({d["chapter"] for d in defs})
            reexpanded_acronyms.append({
                "acronym": acr,
                "definition_count": len(defs),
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
        elif uk_n > 0 and us_n > 0:
            spelling_conflicts.append({
                "uk": uk,
                "us": us,
                "uk_count": uk_n,
                "us_count": us_n,
                "reason": f"Mixed UK '{uk}' ({uk_n}x) and US '{us}' ({us_n}x)",
                "chapters": sorted(set(word_chapters.get(uk, []) + word_chapters.get(us, []))),
            })

    # Evaluate hyphenation drift (hyphenated form vs spaced form)
    hyphenation_conflicts: List[Dict[str, Any]] = []
    for (w1, w2), h_count in sorted(hyphen_counts.items()):
        spaced_rx = re.compile(rf"\b{re.escape(w1)}\s+{re.escape(w2)}\b")
        s_count = 0
        s_chaps: List[str] = []
        for d_title, d_low in spaced_corpus_lower_by_doc:
            hits = len(spaced_rx.findall(d_low))
            if hits:
                s_count += hits
                s_chaps.append(d_title)
        if s_count > 0:
            hyphenation_conflicts.append({
                "hyphenated": f"{w1}-{w2}",
                "spaced": f"{w1} {w2}",
                "hyphenated_count": h_count,
                "spaced_count": s_count,
                "chapters": sorted(set(hyphen_chapters[(w1, w2)] + s_chaps)),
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
        "defined_acronyms_count": len(acro_defs),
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
