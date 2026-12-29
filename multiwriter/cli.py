"""
Multi-Writer — Full-Suite Headless Command-Line Interface (`multiwriter`)
==============================================================================
Module:       multiwriter.cli
Layer:        Dual-Engine Compiler & Full-Suite Headless CLI
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`argparse`, `csv`, `json`, `os`, `re`, `sys`,
              `unicodedata`, `typing`); lazy-imports `multiwriter.*` and
              `multi_writer.*` engines strictly inside command handlers.

Purpose:
    Exposes the `multiwriter` rootless, headless (zero GUI/X11) CLI covering:
      - Dual-Engine Compiler & TeX Cache (9 existing subcommands/actions):
        `build`, `dual`, `audit`, `parity`, `tex-cache` (`inspect`, `verify`,
        `export`, `import`).
      - Full-Suite Headless Parity (23 engine groups / 28 top-level commands +
        aliases): `pdf`, `smartart`, `mermaid`, `templates`, `vector-scale`,
        `dpi-check`, `stats`, `sql`, `etl`, `calc`, `table`, `chart`,
        `ai-skills`, `watermark`, `c2pa-probe`, `humanise` (`humanize`), `lint`, `privacy`,
        `phishing-scan`, `gate`, `vault`, `collab`, `cite` (`bibtex`), `omml`,
        `typography`, `slides`, `screenplay`, `epub`, `typst`, `doctor`, and `thesis`
        (`compile`, `split-chapters`).

Security & Rootless Invariants:
    - Strictly rootless: enforces `enforce_rootless_unprivileged()` prior to
      executing any subcommand (skipped only for `-h` / `--help`).
    - Zero GUI / X11 required; zero silent `except: pass`; lazy imports keep
      cold startup fast and eliminate circular import hazards.
    - Every subcommand supports `--help` and `--json` and returns clean
      non-zero POSIX exit codes with structured error messages on invalid or
      hostile inputs (never raw uncaught tracebacks).

Key Exports:
    - `build_parser`, `build_command`, `dual_command`, `audit_command`,
      `parity_command`, `tex_cache_command`, `main`
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# ==============================================================================
# Shared CLI Output, Error, I/O & Rootless Enforcement Helpers
# ==============================================================================

SUPPORTED_ENGLISH_LOCALES: Tuple[str, ...] = (
    "en-GB",
    "en-US",
    "en-IN",
    "en-AU",
    "en-ZA",
)
DEFAULT_ENGLISH_LOCALE: str = "en-GB"

SUPPORTED_CITE_STYLES: Tuple[str, ...] = (
    "apa",
    "ieee",
    "nature",
    "vancouver",
    "chicago",
    "harvard",
    "mla",
)

# Invisible Unicode watermark codepoints (zero-width, formatting, bidi, tags)
_INVISIBLE_WATERMARK_CODEPOINTS: Dict[int, str] = {
    0x00AD: "SOFT HYPHEN",
    0x034F: "COMBINING GRAPHEME JOINER",
    0x180E: "MONGOLIAN VOWEL SEPARATOR",
    0x200B: "ZERO WIDTH SPACE",
    0x200C: "ZERO WIDTH NON-JOINER",
    0x200D: "ZERO WIDTH JOINER",
    0x200E: "LEFT-TO-RIGHT MARK",
    0x200F: "RIGHT-TO-LEFT MARK",
    0x202A: "LEFT-TO-RIGHT EMBEDDING",
    0x202B: "RIGHT-TO-LEFT EMBEDDING",
    0x202C: "POP DIRECTIONAL FORMATTING",
    0x202D: "LEFT-TO-RIGHT OVERRIDE",
    0x202E: "RIGHT-TO-LEFT OVERRIDE",
    0x202F: "NARROW NO-BREAK SPACE",
    0x2060: "WORD JOINER",
    0x2061: "FUNCTION APPLICATION",
    0x2062: "INVISIBLE TIMES",
    0x2063: "INVISIBLE SEPARATOR",
    0x2064: "INVISIBLE PLUS",
    0x2066: "LEFT-TO-RIGHT ISOLATE",
    0x2067: "RIGHT-TO-LEFT ISOLATE",
    0x2068: "FIRST STRONG ISOLATE",
    0x2069: "POP DIRECTIONAL ISOLATE",
    0xFEFF: "ZERO WIDTH NO-BREAK SPACE / BOM",
}

# Confusable Cyrillic / Greek homoglyphs frequently injected inside Latin words
_CONFUSABLE_TO_LATIN: Dict[str, str] = {
    "\u0410": "A",  # CYRILLIC CAPITAL LETTER A
    "\u0412": "B",  # CYRILLIC CAPITAL LETTER VE
    "\u0415": "E",  # CYRILLIC CAPITAL LETTER IE
    "\u041a": "K",  # CYRILLIC CAPITAL LETTER KA
    "\u041c": "M",  # CYRILLIC CAPITAL LETTER EM
    "\u041d": "H",  # CYRILLIC CAPITAL LETTER EN
    "\u041e": "O",  # CYRILLIC CAPITAL LETTER O
    "\u0420": "P",  # CYRILLIC CAPITAL LETTER ER
    "\u0421": "C",  # CYRILLIC CAPITAL LETTER ES
    "\u0422": "T",  # CYRILLIC CAPITAL LETTER TE
    "\u0425": "X",  # CYRILLIC CAPITAL LETTER HA
    "\u0430": "a",  # CYRILLIC SMALL LETTER A
    "\u0435": "e",  # CYRILLIC SMALL LETTER IE
    "\u043e": "o",  # CYRILLIC SMALL LETTER O
    "\u0440": "p",  # CYRILLIC SMALL LETTER ER
    "\u0441": "c",  # CYRILLIC SMALL LETTER ES
    "\u0443": "y",  # CYRILLIC SMALL LETTER U
    "\u0445": "x",  # CYRILLIC SMALL LETTER HA
    "\u0456": "i",  # CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I
    "\u0391": "A",  # GREEK CAPITAL LETTER ALPHA
    "\u0392": "B",  # GREEK CAPITAL LETTER BETA
    "\u0395": "E",  # GREEK CAPITAL LETTER EPSILON
    "\u039f": "O",  # GREEK CAPITAL LETTER OMICRON
    "\u03b1": "a",  # GREEK SMALL LETTER ALPHA
    "\u03bf": "o",  # GREEK SMALL LETTER OMICRON
}

# Deterministic UK-English humaniser replacements (preserving numbers, citations & equations)
_HUMANISER_REPLACEMENTS: Tuple[Tuple[str, str, str], ...] = (
    (r"^\s*(?:Certainly|Sure|Of\s+course|Absolutely)!\s+Here(?:'s|\s+is)\s+(?:a|an|the)?\s*", "", "leaked_workflow_cruft"),
    (r"\bAs\s+an\s+AI(?:\s+language)?\s+model,?\s*", "", "leaked_workflow_cruft"),
    (r"\bI\s+hope\s+this\s+helps!", "", "leaked_workflow_cruft"),
    (r"\bstands\s+as\s+a\s+testament\s+to\b", "provides evidence of", "grandiose_closer"),
    (r"\bbeacon\s+of\s+hope(?:\s+and\s+inspiration)?\b", "practical model", "grandiose_closer"),
    (r"\bdelve\s+into\b", "examine", "rlhf_cluster"),
    (r"\bdelving\s+into\b", "examining", "rlhf_cluster"),
    (r"\bdelves\s+into\b", "examines", "rlhf_cluster"),
    (r"\butilize\b", "use", "ai_cliche"),
    (r"\butilizes\b", "uses", "ai_cliche"),
    (r"\butilized\b", "used", "ai_cliche"),
    (r"\butilizing\b", "using", "ai_cliche"),
    (r"\butilise\b", "use", "ai_cliche"),
    (r"\bin\s+order\s+to\b", "to", "wordiness"),
    (r"\bit\s+is\s+worth\s+noting\s+that\b", "notably,", "ai_template"),
    (r"\ba\s+testament\s+to\b", "evidence of", "rlhf_cluster"),
    (r"\bplays\s+a\s+pivotal\s+role\s+in\b", "shapes", "rlhf_cluster"),
    (r"\bmultifaceted\b", "varied", "rlhf_cluster"),
    (r"\bunderscores\s+the\s+importance\s+of\b", "shows why", "rlhf_cluster"),
    (r"\bcomprehensive\s+overview\b", "overview", "wordiness"),
    (r"\butilisation\s+of\b", "using", "nominalisation_bloat"),
    (r"\butilization\s+of\b", "using", "nominalisation_bloat"),
    (r"\bimplementation\s+of\b", "implementing", "nominalisation_bloat"),
    (r"\bfacilitation\s+of\b", "supporting", "nominalisation_bloat"),
    (r"\bdemonstration\s+of\b", "showing", "nominalisation_bloat"),
)


def _as_json(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False) or getattr(args, "json_root", False))


def _emit_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, default=str))


def _emit_error(
    message: str,
    *,
    as_json: bool = False,
    code: str = "CLI_ERROR",
    exit_code: int = 1,
    details: Optional[Dict[str, Any]] = None,
) -> int:
    if as_json:
        body: Dict[str, Any] = {"ok": False, "code": str(code), "error": str(message)}
        if details:
            body["details"] = details
        _emit_json(body)
    else:
        print(f"[ERROR] {message}", file=sys.stderr)
    return exit_code


def _enforce_rootless_cli(as_json: bool = False) -> Optional[int]:
    """Enforce rootless, unprivileged user-space execution (matching HealthBeacon Doctor)."""
    from multi_writer.core.doctor import PrivilegedExecutionError, enforce_rootless_unprivileged

    try:
        enforce_rootless_unprivileged(raise_on_privileged=True)
    except PrivilegedExecutionError as exc:
        return _emit_error(
            str(exc),
            as_json=as_json,
            code="ROOTLESS_POLICY_VIOLATION",
            exit_code=1,
        )
    return None


def _read_text_input(
    path: Optional[str] = None,
    inline_text: Optional[str] = None,
    *,
    allow_stdin: bool = True,
    label: str = "input",
) -> Tuple[str, str]:
    """Read UTF-8 text from inline string, file path, or stdin (`-`)."""
    if inline_text is not None:
        return str(inline_text), "<inline>"
    if path is not None:
        if path == "-":
            return sys.stdin.read(), "<stdin>"
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{label} file not found: {path}")
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read(), os.path.abspath(path)
    if allow_stdin and not sys.stdin.isatty():
        return sys.stdin.read(), "<stdin>"
    raise ValueError(f"Missing {label}: provide a file path, --text, or pipe via stdin.")


def _write_text_file(path: str, content: str) -> str:
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(abs_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return abs_path


def _resolve_password(args: argparse.Namespace, *, required: bool = True) -> Optional[str]:
    pw = getattr(args, "password", None)
    pw_env = getattr(args, "password_env", None)
    if pw is None and pw_env:
        pw = os.environ.get(str(pw_env))
    if required and (pw is None or str(pw) == ""):
        raise ValueError("Passphrase is required (provide --password or --password-env VAR).")
    return pw


def _parse_scalar(raw: str) -> Any:
    s = str(raw).strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if s.lower() in ("null", "none"):
        return None
    if re.fullmatch(r"[+-]?\d+", s):
        return int(s)
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", s):
        return float(s)
    return s


def _load_tabular_dataset(path: str) -> Any:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Dataset file not found: {path}")
    from multi_writer.data_studio.dataset import TabularDataLoader

    return TabularDataLoader.load_file(path)


def _save_tabular_dataset(dataset: Any, output_path: str) -> str:
    abs_out = os.path.abspath(output_path)
    parent = os.path.dirname(abs_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    low = abs_out.lower()
    if low.endswith(".json"):
        records = [dict(zip(dataset.columns, row)) for row in dataset.rows]
        _write_text_file(abs_out, json.dumps(records, indent=2, ensure_ascii=False, default=str))
        return abs_out
    from multi_writer.data_studio.dataset import TabularDataLoader

    if low.endswith(".tsv"):
        TabularDataLoader.save_tsv(dataset, abs_out)
    elif low.endswith(".xlsx"):
        TabularDataLoader.save_excel(dataset, abs_out)
    else:
        TabularDataLoader.save_csv(dataset, abs_out)
    return abs_out


def _numeric_columns(dataset: Any) -> List[str]:
    cols: List[str] = []
    for col in dataset.columns:
        vals = dataset.get_numeric_values(col)
        if len(vals) >= 2:
            cols.append(col)
    return cols


def _complete_numeric_matrix(dataset: Any, cols: Sequence[str]) -> Tuple[List[List[float]], List[str]]:
    selected = list(cols) if cols else _numeric_columns(dataset)
    if not selected:
        raise ValueError("No numeric columns found in dataset.")
    missing = [c for c in selected if c not in dataset.columns]
    if missing:
        raise ValueError(f"Unknown column(s): {', '.join(missing)}. Available: {', '.join(dataset.columns)}")
    indices = [dataset.columns.index(c) for c in selected]
    matrix: List[List[float]] = []
    for row in dataset.rows:
        parsed_row: List[float] = []
        valid = True
        for idx in indices:
            raw = row[idx] if idx < len(row) else None
            if raw is None or str(raw).strip() == "":
                valid = False
                break
            try:
                parsed_row.append(float(raw))
            except (TypeError, ValueError):
                valid = False
                break
        if valid:
            matrix.append(parsed_row)
    if len(matrix) < 2:
        raise ValueError("At least 2 complete numeric rows are required.")
    return matrix, selected


def _add_json_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")


# ==============================================================================
# Existing 9 Subcommands (100% Backwards-Compatible + --json Support)
# ==============================================================================

def build_command(args: argparse.Namespace) -> int:
    """Compile Overleaf .zip, modular project directory, or .tex file into native .docx."""
    as_json = _as_json(args)
    input_path = args.input
    if not os.path.exists(input_path):
        return _emit_error(f"Input path not found: {input_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    if args.output:
        output_path = args.output
    elif os.path.isdir(input_path):
        output_path = os.path.join(input_path, "output.docx")
    else:
        output_path = os.path.splitext(input_path)[0] + ".docx"

    from multiwriter.compiler import compile_overleaf_docx

    if not as_json:
        print(f"[*] Building native Word OpenXML (.docx) from: {input_path}")
    res = compile_overleaf_docx(
        source_path=input_path,
        output_docx=output_path,
        aux_path=getattr(args, "aux", None),
        extra_bib=getattr(args, "bib", None),
        title_override=getattr(args, "title", None),
        render_dpi=getattr(args, "dpi", 300),
    )

    st = res.get("stats", {})
    if as_json:
        _emit_json({"ok": True, "output": output_path, "title": res.get("title"), "stats": st})
        return 0

    print("-" * 60)
    print(f"Document Title       : {res.get('title')}")
    print(f"Elements Parsed      : {st.get('elements_parsed', 0)}")
    print(f"Headings             : {st.get('headings', 0)}")
    print(f"Native Tables        : {st.get('tables', 0)}")
    print(f"Figures Embedded     : {st.get('embedded_images', 0)} (blocks: {st.get('figures', 0)})")
    print(f"Equations (OMML)     : {st.get('omml_equations', 0)} / {st.get('equations', 0)}")
    print(f"Callout Boxes        : {st.get('callouts', 0)}")
    print(f"Nomenclature Entries : {st.get('nomenclature_entries', 0)}")
    print(f"Unique Citations     : {st.get('unique_citations', 0)} (bib DB: {st.get('bib_entries_loaded', 0)})")
    print(f"Labels Resolved      : {st.get('labels_resolved', 0)}")
    print("-" * 60)
    print(f"[SUCCESS] Generated: {output_path}")
    return 0


def dual_command(args: argparse.Namespace) -> int:
    """Compile BOTH Overleaf LaTeX PDF and native Word DOCX from the same source and certify parity."""
    as_json = _as_json(args)
    input_path = args.input
    if not os.path.exists(input_path):
        return _emit_error(f"Input path not found: {input_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    out_dir = args.output_dir or os.path.join(os.getcwd(), "multiwriter_dual_output")
    pdf_engine = getattr(args, "pdf_engine", "auto") or "auto"

    from multiwriter.compiler import dual_compile_and_certify

    if not as_json:
        print("[*] Dual-Engine Compilation (LaTeX Overleaf PDF + Native Word DOCX)")
        print(f"    Source     : {input_path}")
        print(f"    Output Dir : {out_dir}")
        print(f"    PDF Engine : {pdf_engine}")

    summary = dual_compile_and_certify(
        source_path=input_path,
        output_dir=out_dir,
        stem=args.stem,
        render_dpi=args.dpi,
        timeout_sec=args.timeout,
        pdf_engine=pdf_engine,
    )

    if as_json:
        _emit_json({"ok": bool(summary.get("certified")), **summary})
        return 0 if summary.get("certified") else 1

    pdf_r = summary["pdf_compile"]
    ox_r = summary["openxml_audit"]
    pa_r = summary["parity_audit"]

    print("=" * 72)
    print("MULTI-WRITER DUAL-ENGINE CERTIFICATION SUMMARY")
    print("=" * 72)
    print(f"PDF Engine   : {summary.get('pdf_engine_used') or pdf_r.get('engine') or 'none'}")
    print(f"LaTeX PDF    : {'PASS' if pdf_r.get('passed') else 'FAIL'} ({pdf_r.get('pages', 0)} pp, {pdf_r.get('latex_errors', 0)} errors, {pdf_r.get('undefined_refs', 0)} undef refs)")
    print(f"Word DOCX    : {'PASS' if ox_r.get('passed') else 'FAIL'} ({ox_r.get('total_tables', 0)} tables, {ox_r.get('media_assets', 0)} media, {ox_r.get('omml_math_blocks', 0)} OMML, 0 frames={ox_r.get('floating_frames_detected', 0) == 0})")
    print(f"Body Font #38: {'PASS' if ox_r.get('body_font_consistent') else 'DRIFT'} ({ox_r.get('dominant_body_font')} @ {ox_r.get('dominant_body_size_pt')} pt)")
    print(f"PDF<->DOCX   : {'PASS' if pa_r.get('passed') else 'FAIL'} (words {pa_r.get('docx_word_count', 0):,}/{pa_r.get('pdf_word_count', 0):,} = {pa_r.get('word_count_ratio', 0):.3f}, vocab recall {pa_r.get('word_vocab_recall_pct', 0):.1f}%, figs {pa_r.get('docx_figures_matched', 0)}/{pa_r.get('pdf_figures_referenced', 0)}, tabs {pa_r.get('docx_tables_matched', 0)}/{pa_r.get('pdf_tables_referenced', 0)}, leaks={len(pa_r.get('leaked_latex_tokens', []))})")
    print(f"Report JSON  : {summary.get('report_json')}")
    print("=" * 72)

    if summary["certified"]:
        print("[CERTIFIED] Identical multi-modal output verified across LaTeX PDF and Microsoft Word DOCX.")
        return 0
    print("[ATTENTION] Review findings in parity report.", file=sys.stderr)
    return 1


def audit_command(args: argparse.Namespace) -> int:
    """Audit OpenXML ISO/IEC 29500 compliance of a .docx file."""
    as_json = _as_json(args)
    docx_path = args.docx
    if not os.path.isfile(docx_path):
        return _emit_error(f"DOCX file not found: {docx_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    from multiwriter.auditor.openxml_compliance import audit_openxml_compliance

    if not as_json:
        print(f"[*] Auditing OpenXML Compliance: {docx_path}")
    res = audit_openxml_compliance(docx_path)

    if as_json:
        _emit_json({"ok": bool(res.get("passed")), **res})
        return 0 if res.get("passed") else 1

    print("-" * 60)
    print(f"Total Paragraphs             : {res.get('total_paragraphs', 0):,}")
    print(f"Total Tables                 : {res.get('total_tables', 0)}")
    print(f"Tables with Header Repeat    : {res.get('tables_with_header_repeat', 0)}")
    print(f"Rows with CantSplit          : {res.get('rows_with_cantsplit', 0)} / {res.get('total_rows', 0)}")
    print(f"Headings with KeepNext       : {res.get('headings_with_keepnext', 0)} / {res.get('headings_total', 0)}")
    print(f"Widow Control Paragraphs     : {res.get('paragraphs_with_widow_control', 0):,}")
    print(f"Floating Frames Detected     : {res.get('floating_frames_detected', 0)}")
    print(f"Outline Levels Detected      : {res.get('outline_levels_detected', 0)}")
    print(f"OMML Math Equations          : {res.get('omml_math_blocks', 0)}")
    print(f"Embedded Media Assets        : {res.get('media_assets', 0)}")
    print(f"Body Font Consistency (#38)  : {'PASS' if res.get('body_font_consistent') else 'DRIFT'} ({res.get('dominant_body_font')} @ {res.get('dominant_body_size_pt')} pt)")
    print("-" * 60)

    if res.get("findings"):
        print("Findings / Notices:")
        for f in res["findings"]:
            print(f"  • {f}")

    if res.get("passed"):
        print("[PASSED] Document strictly conforms to native OpenXML standards.")
        return 0
    print("[FAILED] OpenXML defects detected.", file=sys.stderr)
    return 1


def parity_command(args: argparse.Namespace) -> int:
    """Verify structural, numerical, and textual parity between LaTeX PDF and Word DOCX."""
    as_json = _as_json(args)
    pdf_path = args.pdf
    docx_path = args.docx
    if not os.path.isfile(pdf_path):
        return _emit_error(f"PDF file not found: {pdf_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)
    if not os.path.isfile(docx_path):
        return _emit_error(f"DOCX file not found: {docx_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity

    if not as_json:
        print(f"[*] Auditing Parity between:\n    PDF : {pdf_path}\n    DOCX: {docx_path}")
    res = audit_pdf_docx_parity(pdf_path, docx_path)

    if as_json:
        _emit_json({"ok": bool(res.get("passed")), **res})
        return 0 if res.get("passed") else 1

    print("-" * 60)
    print(f"PDF Pages             : {res['pdf_pages']}")
    print(f"PDF Word Count        : {res['pdf_word_count']:,}")
    print(f"DOCX Word Count       : {res['docx_word_count']:,} (ratio: {res['word_count_ratio']:.3f})")
    print(f"Word Vocab Recall     : {res['word_vocab_recall_pct']:.2f}%")
    print(f"DOCX Tables           : {res['docx_tables']} (matched labels: {res['docx_tables_matched']}/{res['pdf_tables_referenced']})")
    print(f"DOCX Images           : {res['docx_images']} (matched labels: {res['docx_figures_matched']}/{res['pdf_figures_referenced']})")
    print(f"DOCX Headings         : {res['docx_headings']}")
    print(f"DOCX OMML Equations   : {res['docx_omml_blocks']}")
    print(f"Numeric Token Parity  : {res['numeric_tokens_matched']}/{res['numeric_tokens_pdf']} ({res['numeric_parity_pct']:.2f}%)")
    print(f"Leaked LaTeX Patterns : {len(res['leaked_latex_tokens'])}")
    print("-" * 60)

    if res["findings"]:
        print("Findings:")
        for f in res["findings"]:
            print(f"  • {f}")

    if res["passed"]:
        print("[PASSED] Full structural and textual parity confirmed.")
        return 0
    print("[FAILED] Discrepancies detected.", file=sys.stderr)
    return 1


def tex_cache_command(args: argparse.Namespace) -> int:
    """Air-gap offline TeX cache pack inspection, readiness verification, export, and import."""
    from multiwriter.tex_cache_manager import TexCacheManager

    action = getattr(args, "tex_cache_action", None)
    cache_dirs = getattr(args, "cache_dir", None) or []
    mgr = TexCacheManager(cache_dirs=cache_dirs)
    as_json = _as_json(args)

    if action == "inspect":
        res = mgr.inspect_environment()
        if as_json:
            _emit_json(res)
            return 0
        print("=" * 60)
        print("MULTI-WRITER OFFLINE TeX ENVIRONMENT INSPECTION")
        print("=" * 60)
        print("Engines:")
        for eng, info in res["engines"].items():
            status = info["path"] if info["available"] else "MISSING"
            print(f"  {eng:<12}: {status}")
        present = [p for p, info in res["packages"].items() if info["available"]]
        missing = [p for p, info in res["packages"].items() if not info["available"]]
        print(f"Packages Present ({len(present)}/{len(res['packages'])}): {', '.join(present) or 'none'}")
        if missing:
            print(f"Packages Missing ({len(missing)}): {', '.join(missing)}")
        return 0

    if action == "verify":
        req = getattr(args, "packages", None) or None
        res = mgr.verify_airgap_readiness(required_packages=req)
        if as_json:
            _emit_json(res)
        else:
            print("=" * 60)
            print("MULTI-WRITER AIR-GAP TeX READINESS REPORT")
            print("=" * 60)
            print(f"Air-Gap Ready    : {'YES' if res['ready'] else 'NO'}")
            avail_eng = [e for e, info in res["engines"].items() if info.get("available")]
            print(f"Available Engines: {', '.join(avail_eng) or 'none'}")
            print(f"Present Packages : {len(res['present_packages'])}")
            print(f"Missing Packages : {len(res['missing_packages'])}")
            if res["missing_packages"]:
                print(f"  Missing List   : {', '.join(res['missing_packages'])}")
            if res["recommendations"]:
                print("Recommendations:")
                for rec in res["recommendations"]:
                    print(f"  • {rec}")
        if getattr(args, "strict", False) and not res["ready"]:
            return 1
        return 0

    if action == "export":
        raw_sources = getattr(args, "source", None) or []
        flat_sources: List[str] = []
        for item in raw_sources:
            if isinstance(item, list):
                flat_sources.extend(item)
            else:
                flat_sources.append(item)
        try:
            res = mgr.export_cache_bundle(flat_sources, args.out)
        except (OSError, ValueError) as exc:
            return _emit_error(f"TeX cache export failed: {exc}", as_json=as_json, code="TEX_CACHE_EXPORT_ERROR")
        if as_json:
            _emit_json(res)
        else:
            print(
                f"[SUCCESS] Exported air-gap TeX cache bundle: {res['bundle_path']} "
                f"({res['file_count']} files, {res['total_bytes']:,} bytes, sha256={res['bundle_sha256'][:16]}...)"
            )
        return 0

    if action == "import":
        verify_sha = not bool(getattr(args, "no_verify_sha256", False))
        try:
            res = mgr.import_cache_bundle(args.bundle, args.target, verify_sha256=verify_sha)
        except (OSError, ValueError) as exc:
            return _emit_error(f"TeX cache import rejected: {exc}", as_json=as_json, code="TEX_CACHE_IMPORT_ERROR")
        if as_json:
            _emit_json(res)
        else:
            print(
                f"[SUCCESS] Imported {res['extracted_count']} verified file(s) into {res['target_dir']} "
                f"(sha256_verified={res['verified_sha256']})"
            )
        return 0

    return _emit_error("Unknown tex-cache action.", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 1. `pdf` (PaperScope -> multi_writer.references.pdf_toolkit)
# ==============================================================================

def pdf_command(args: argparse.Namespace) -> int:
    """PaperScope PDF toolkit: info, merge, split, rotate, stamp, annotate, scrub, extract-text."""
    from multi_writer.references import pdf_toolkit as pt

    as_json = _as_json(args)
    action = getattr(args, "pdf_action", None)

    try:
        if action == "info":
            if not os.path.isfile(args.input):
                raise FileNotFoundError(f"PDF file not found: {args.input}")
            with open(args.input, "rb") as fh:
                raw = fh.read()
            info = pt.get_pdf_info(raw)
            payload = {"ok": True, "path": os.path.abspath(args.input), **info}
            if as_json:
                _emit_json(payload)
            else:
                print(f"PDF File     : {payload['path']}")
                print(f"PDF Version  : {info.get('version')}")
                print(f"Pages        : {info.get('page_count')}")
                print(f"Bytes        : {info.get('byte_size'):,}")
                print(f"Rotations    : {info.get('rotations')}")
                print(f"Annotations  : {info.get('annotation_count')}")
                print(f"XMP Metadata : {info.get('has_xmp_metadata')}")
                if info.get("metadata"):
                    print(f"Metadata     : {info['metadata']}")
            return 0

        if action == "merge":
            res = pt.merge_pdf_files(
                args.inputs,
                args.output,
                preserve_metadata=not bool(args.no_preserve_metadata),
                title=args.title,
            )
            payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Merged {len(args.inputs)} PDFs -> {res.get('out_path', args.output)} ({res.get('page_count', '?')} pages)")
            return 0

        if action == "split":
            if args.chunk_size is not None:
                if not args.out_dir:
                    raise ValueError("--out-dir is required when using --chunk-size.")
                res = pt.split_pdf_file_into_chunks(
                    args.input,
                    int(args.chunk_size),
                    args.out_dir,
                    prefix=args.prefix,
                )
            else:
                if not args.pages or not args.output:
                    raise ValueError("Specify either (--pages and -o/--output) or (--chunk-size and --out-dir).")
                res = pt.split_pdf_file(args.input, args.pages, args.output)
            if isinstance(res, list):
                payload = {"ok": True, "count": len(res), "chunks": res, "files": res}
            else:
                payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Split PDF complete: {json.dumps(res, default=str)}")
            return 0

        if action == "rotate":
            if not os.path.isfile(args.input):
                raise FileNotFoundError(f"PDF file not found: {args.input}")
            with open(args.input, "rb") as fh:
                info = pt.get_pdf_info(fh.read())
            total_pages = int(info["page_count"])
            if args.order:
                page_order = [int(tok.strip()) for tok in args.order.split(",") if tok.strip()]
            else:
                page_order = list(range(1, total_pages + 1))
            rotations: Dict[int, int] = {}
            if args.angle is not None:
                target_pages = pt.parse_page_spec(args.pages, total_pages) if args.pages else page_order
                for p in target_pages:
                    rotations[int(p)] = int(args.angle)
            res = pt.reorder_delete_rotate_pdf_file(
                args.input,
                args.output,
                page_order,
                rotations=rotations or None,
                relative_rotation=bool(args.relative),
            )
            payload = {"ok": True, "page_order": page_order, "rotations": rotations, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Rotated/reordered PDF -> {res.get('out_path', args.output)}")
            return 0

        if action == "stamp":
            res = pt.stamp_pdf_file(
                args.input,
                args.output,
                watermark=args.watermark,
                header=args.header,
                footer=args.footer,
                page_numbers=bool(args.page_numbers),
                watermark_opacity=float(args.opacity),
                watermark_angle=float(args.angle),
                pages=args.pages,
            )
            payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Stamped PDF -> {res.get('out_path', args.output)}")
            return 0

        if action == "annotate":
            if args.extract:
                annots = pt.extract_pdf_annotations_from_file(args.input, include_popups=bool(args.include_popups))
                payload = {"ok": True, "count": len(annots), "annotations": annots}
                if as_json:
                    _emit_json(payload)
                else:
                    print(f"Extracted {len(annots)} annotation(s) from {args.input}")
                    for idx, ann in enumerate(annots, 1):
                        print(f"  {idx}. p.{ann.get('page')} [{ann.get('subtype')}] {ann.get('contents', '')}")
                return 0

            if not args.output:
                raise ValueError("-o/--output is required when adding PDF annotations (or pass --extract).")
            annotations: List[Any] = []
            if args.annotations_json:
                with open(args.annotations_json, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if not isinstance(loaded, list):
                    raise ValueError("--annotations-json must contain a JSON array of annotation objects.")
                annotations.extend(loaded)
            else:
                rect = None
                if args.rect:
                    parts = [float(x.strip()) for x in args.rect.split(",")]
                    if len(parts) != 4:
                        raise ValueError("--rect must have exactly 4 comma-separated floats: x1,y1,x2,y2")
                    rect = tuple(parts)
                annotations.append(
                    pt.PdfAnnotation(
                        page=int(args.page),
                        subtype=str(args.subtype),
                        contents=str(args.contents or ""),
                        author=str(args.author or ""),
                        color=str(args.color or "yellow"),
                        rect=rect,
                    )
                )
            res = pt.annotate_pdf_file(args.input, args.output, annotations)
            payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Added {len(annotations)} annotation(s) -> {res.get('out_path', args.output)}")
            return 0

        if action == "scrub":
            res = pt.scrub_pdf_file(
                args.input,
                args.output,
                scrub_annotations_authors=bool(args.scrub_authors),
                clear_piece_info=not bool(args.keep_piece_info),
            )
            payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Scrubbed metadata -> {res.get('out_path', args.output)}")
            return 0

        if action == "extract-text":
            if not os.path.isfile(args.input):
                raise FileNotFoundError(f"PDF file not found: {args.input}")
            with open(args.input, "rb") as fh:
                raw = fh.read()
            pages = pt.extract_pdf_text_pages(raw)
            if args.pages:
                selected_idx = pt.parse_page_spec(args.pages, len(pages))
                selected_pages = [{"page": p, "text": pages[p - 1]} for p in selected_idx]
            else:
                selected_pages = [{"page": i + 1, "text": t} for i, t in enumerate(pages)]
            combined = "\n\n".join(p["text"] for p in selected_pages)
            out_written = _write_text_file(args.output, combined) if args.output else None
            payload = {
                "ok": True,
                "page_count": len(pages),
                "extracted_pages": len(selected_pages),
                "pages": selected_pages,
                "text": combined,
                "output": out_written,
            }
            if as_json:
                _emit_json(payload)
            elif out_written:
                print(f"[SUCCESS] Extracted text from {len(selected_pages)} page(s) -> {out_written}")
            else:
                print(combined)
            return 0

        return _emit_error(f"Unknown pdf action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)
    except pt.PdfToolkitError as exc:
        return _emit_error(str(exc), as_json=as_json, code=getattr(exc, "code", "PDF_TOOLKIT_ERROR"), exit_code=1)


# ==============================================================================
# 2. `smartart` (Schematica -> multi_writer.export.flowsketch_smartart)
# ==============================================================================

def smartart_command(args: argparse.Namespace) -> int:
    """Schematica SmartArt: list 9 vector layouts/palettes or render SVG diagrams."""
    from multi_writer.export.flowsketch_smartart import (
        list_smartart_layouts,
        list_smartart_palettes,
        render_smartart_svg,
    )

    as_json = _as_json(args)
    if args.list:
        layouts = list_smartart_layouts()
        palettes = list_smartart_palettes()
        payload = {"ok": True, "layout_count": len(layouts), "layouts": layouts, "palettes": palettes}
        if as_json:
            _emit_json(payload)
        else:
            print(f"Schematica SmartArt Layouts ({len(layouts)}):")
            for lay in layouts:
                print(f"  - {lay['id']:<20} ({lay['category']}): {lay['name']} — {lay['description']}")
            print(f"Palettes ({len(palettes)}): {', '.join(palettes)}")
        return 0

    if args.items:
        outline_or_items: Any = "\n".join(f"- {item}" for item in args.items)
    elif args.outline is not None or args.input is not None:
        outline_or_items, _ = _read_text_input(args.input, args.outline, allow_stdin=False, label="SmartArt outline")
    elif not sys.stdin.isatty():
        outline_or_items = sys.stdin.read()
    else:
        raise ValueError("Provide --items, --outline, --input, or --list.")

    svg = render_smartart_svg(
        layout=args.layout,
        outline_or_items=outline_or_items,
        palette=args.palette,
        title=args.title or "",
        width=int(args.width),
        height=int(args.height) if args.height is not None else None,
    )
    out_written = _write_text_file(args.output, svg) if args.output else None
    pdf_written = None
    png_written = None
    if getattr(args, "pdf", None) or getattr(args, "png", None):
        import tempfile
        from multiwriter.docx_engine.svg_vector import convert_svg_to_pdf, rasterize_svg_to_png

        svg_src = out_written
        tmp_svg_ctx = None
        if not svg_src:
            tmp_svg_ctx = tempfile.TemporaryDirectory(prefix="mw_smartart_vec_")
            svg_src = os.path.join(tmp_svg_ctx.name, "smartart.svg")
            with open(svg_src, "w", encoding="utf-8") as sfh:
                sfh.write(svg)
        try:
            if getattr(args, "pdf", None):
                ok_pdf = convert_svg_to_pdf(svg_src, args.pdf, allow_native_fallback=True)
                if not ok_pdf:
                    raise RuntimeError(f"Failed rendering SmartArt vector PDF to {args.pdf}")
                pdf_written = os.path.abspath(args.pdf)
            if getattr(args, "png", None):
                ok_png = rasterize_svg_to_png(svg_src, args.png, dpi=int(getattr(args, "dpi", 600) or 600))
                if not ok_png:
                    raise RuntimeError(f"Failed rasterizing SmartArt PNG to {args.png}")
                png_written = os.path.abspath(args.png)
        finally:
            if tmp_svg_ctx is not None:
                tmp_svg_ctx.cleanup()

    payload = {
        "ok": True,
        "layout": args.layout,
        "palette": args.palette,
        "title": args.title or "",
        "svg_bytes": len(svg.encode("utf-8")),
        "output": out_written,
        "pdf_output": pdf_written,
        "png_output": png_written,
        "svg": svg,
    }
    if as_json:
        _emit_json(payload)
    elif out_written:
        print(f"[SUCCESS] Rendered SmartArt ({args.layout}) -> {out_written} ({payload['svg_bytes']:,} bytes)")
    else:
        print(svg)
    return 0


# ==============================================================================
# 3. `mermaid` (Schematica -> multi_writer.export.mermaid_renderer)
# ==============================================================================

def mermaid_command(args: argparse.Namespace) -> int:
    """Schematica Mermaid: inspect or render Mermaid diagrams to standalone SVG/PNG."""
    from multi_writer.export.mermaid_renderer import MermaidRenderer

    as_json = _as_json(args)
    code, src_label = _read_text_input(args.input, args.code, label="Mermaid diagram")
    if not code.strip():
        raise ValueError("Mermaid diagram input is empty.")

    info = MermaidRenderer.inspect_diagram(code)
    if args.inspect_only:
        payload = {"ok": True, "source": src_label, "inspection": info}
        if as_json:
            _emit_json(payload)
        else:
            print(f"Mermaid Inspection ({src_label}): {json.dumps(info, sort_keys=True)}")
        return 0

    prefer_mmdc = not bool(args.no_mmdc)
    if args.output:
        rendered_path = MermaidRenderer.render_to_file(code, args.output, theme=args.theme, prefer_mmdc=prefer_mmdc)
        out_written = os.path.abspath(rendered_path if isinstance(rendered_path, str) and os.path.isfile(rendered_path) else args.output)
        with open(out_written, "r", encoding="utf-8") as fh:
            svg = fh.read()
    else:
        svg = MermaidRenderer.render_svg(code, theme=args.theme, prefer_mmdc=prefer_mmdc)
        out_written = None

    png_written = None
    pdf_written = None
    if args.png:
        if not out_written:
            raise ValueError("--png requires -o/--output <file.svg> as the intermediate SVG path.")
        MermaidRenderer.svg_to_png(out_written, args.png, dpi=int(args.dpi))
        png_written = os.path.abspath(args.png)

    if getattr(args, "pdf", None):
        import tempfile
        from multiwriter.docx_engine.svg_vector import convert_svg_to_pdf

        svg_src = out_written
        tmp_mm_ctx = None
        if not svg_src:
            tmp_mm_ctx = tempfile.TemporaryDirectory(prefix="mw_mermaid_vec_")
            svg_src = os.path.join(tmp_mm_ctx.name, "mermaid.svg")
            with open(svg_src, "w", encoding="utf-8") as sfh:
                sfh.write(svg)
        try:
            ok_pdf = convert_svg_to_pdf(svg_src, args.pdf, allow_native_fallback=True)
            if not ok_pdf:
                raise RuntimeError(f"Failed rendering Mermaid vector PDF to {args.pdf}")
            pdf_written = os.path.abspath(args.pdf)
        finally:
            if tmp_mm_ctx is not None:
                tmp_mm_ctx.cleanup()

    payload = {
        "ok": True,
        "source": src_label,
        "theme": args.theme,
        "inspection": info,
        "svg_bytes": len(svg.encode("utf-8")),
        "output": out_written,
        "pdf_output": pdf_written,
        "png_output": png_written,
        "svg": svg,
    }
    if as_json:
        _emit_json(payload)
    elif out_written:
        print(f"[SUCCESS] Rendered Mermaid SVG -> {out_written} ({payload['svg_bytes']:,} bytes)")
    else:
        print(svg)
    return 0


# ==============================================================================
# 4. `templates` (BlueprintShelf -> template_library & docx_export.render_mail_merge)
# ==============================================================================

def templates_command(args: argparse.Namespace) -> int:
    """BlueprintShelf Template Library: list, render, and mail-merge across 50 templates."""
    from multi_writer.core.template_library import TemplateLibrary

    as_json = _as_json(args)
    action = getattr(args, "templates_action", None)

    if action == "list":
        if args.search:
            items = TemplateLibrary.search(args.search, category=args.category)
        elif args.category:
            items = TemplateLibrary.get_by_category(args.category)
        else:
            items = TemplateLibrary.get_all_templates()
        categories = TemplateLibrary.get_categories()
        serialized = [
            {
                "id": t.id,
                "name": t.name,
                "category": t.category,
                "subcategory": t.subcategory,
                "description": t.description,
                "tags": list(t.tags),
                "word_style_profile": t.word_style_profile,
            }
            for t in items
        ]
        payload = {"ok": True, "count": len(serialized), "categories": categories, "templates": serialized}
        if as_json:
            _emit_json(payload)
        else:
            print(f"BlueprintShelf Templates ({len(serialized)}):")
            for t in serialized:
                print(f"  - {t['id']:<30} [{t['category']}] {t['name']}")
        return 0

    if action == "render":
        tpl = TemplateLibrary.get_template(args.template_id)
        if tpl is None:
            return _emit_error(
                f"Template not found: {args.template_id}",
                as_json=as_json,
                code="TEMPLATE_NOT_FOUND",
                exit_code=1,
            )
        rendered = TemplateLibrary.render_for_editor(args.template_id, editor_mode=args.mode)
        out_written = _write_text_file(args.output, rendered) if args.output else None
        payload = {
            "ok": True,
            "template_id": tpl.id,
            "name": tpl.name,
            "category": tpl.category,
            "mode": args.mode,
            "output": out_written,
            "content": rendered,
        }
        if as_json:
            _emit_json(payload)
        elif out_written:
            print(f"[SUCCESS] Rendered template '{tpl.id}' ({args.mode}) -> {out_written}")
        else:
            print(rendered)
        return 0

    if action == "mail-merge":
        if args.template_id:
            tpl = TemplateLibrary.get_template(args.template_id)
            if tpl is None:
                return _emit_error(
                    f"Template not found: {args.template_id}",
                    as_json=as_json,
                    code="TEMPLATE_NOT_FOUND",
                    exit_code=1,
                )
            template_md = TemplateLibrary.render_for_editor(args.template_id, editor_mode="markdown")
        elif args.template:
            template_md, _ = _read_text_input(args.template, None, allow_stdin=False, label="mail-merge template")
        elif args.template_text is not None:
            template_md = str(args.template_text)
        else:
            raise ValueError("Provide --template, --template-id, or --template-text for mail-merge.")

        if not os.path.isfile(args.data):
            raise FileNotFoundError(f"Mail-merge data file not found: {args.data}")

        low_data = args.data.lower()
        if low_data.endswith(".json"):
            with open(args.data, "r", encoding="utf-8") as fh:
                records = json.load(fh)
            if not isinstance(records, list):
                raise ValueError("JSON mail-merge data must be a list of record objects.")
        else:
            delim = "\t" if low_data.endswith(".tsv") else ","
            with open(args.data, "r", encoding="utf-8", newline="") as fh:
                records = [dict(row) for row in csv.DictReader(fh, delimiter=delim)]

        from multi_writer.export.docx_export import render_mail_merge

        created = render_mail_merge(
            template_md=template_md,
            records=records,
            output_dir=args.output_dir,
            fmt=args.format,
            filename_field=args.filename_field,
            title=args.title,
            author=args.author,
        )
        payload = {
            "ok": True,
            "record_count": len(records),
            "created_count": len(created),
            "format": args.format,
            "output_dir": os.path.abspath(args.output_dir),
            "files": created,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"[SUCCESS] Mail-merged {len(created)} {args.format} document(s) into {payload['output_dir']}")
        return 0

    return _emit_error(f"Unknown templates action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 5. `vector-scale` & `dpi-check` (ChromaPlot -> vector_scale_presets)
# ==============================================================================

def vector_scale_command(args: argparse.Namespace) -> int:
    """ChromaPlot physical media presets (Business Card -> ISO A0) & SVG optical legibility."""
    from multi_writer.data_studio.vector_scale_presets import (
        audit_svg_optical_legibility,
        get_medium_preset,
        list_medium_presets,
        scale_svg_for_medium,
    )

    as_json = _as_json(args)
    if args.list:
        presets = [p.to_dict() for p in list_medium_presets()]
        payload = {"ok": True, "count": len(presets), "presets": presets}
        if as_json:
            _emit_json(payload)
        else:
            print(f"ChromaPlot Physical Media Presets ({len(presets)}):")
            for p in presets:
                print(
                    f"  - {p['medium_id']:<20} {p['width_mm']:>6.1f}x{p['height_mm']:<6.1f} mm  "
                    f"min_font={p['min_body_font_pt']}pt  min_dpi={p['min_effective_dpi']}  ({p['display_name']})"
                )
        return 0

    preset = get_medium_preset(args.medium)
    if args.input is None and args.svg is None:
        payload = {"ok": True, "preset": preset.to_dict()}
        if as_json:
            _emit_json(payload)
        else:
            p = payload["preset"]
            print(f"Preset: {p['medium_id']} — {p['display_name']} ({p['width_mm']}x{p['height_mm']} mm)")
        return 0

    svg_text, src_label = _read_text_input(args.input, args.svg, allow_stdin=False, label="SVG")
    scaled_svg = scale_svg_for_medium(svg_text, args.medium, include_bleed=bool(args.bleed))
    audit_report = audit_svg_optical_legibility(scaled_svg, args.medium).to_dict()
    out_written = _write_text_file(args.output, scaled_svg) if args.output else None
    passed = bool(audit_report.get("passed", True))

    payload = {
        "ok": passed or not bool(args.strict),
        "source": src_label,
        "medium": args.medium,
        "include_bleed": bool(args.bleed),
        "preset": preset.to_dict(),
        "optical_audit": audit_report,
        "output": out_written,
        "scaled_svg": scaled_svg,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(
            f"VectorScale [{args.medium}]: optical_status={audit_report['status']} "
            f"(min_font={audit_report.get('observed_min_font_pt')}pt / floor={audit_report.get('min_body_font_pt')}pt)"
        )
        if out_written:
            print(f"[SUCCESS] Scaled SVG -> {out_written}")
    if args.strict and not passed:
        return 1
    return 0


def dpi_check_command(args: argparse.Namespace) -> int:
    """ChromaPlot effective raster DPI checker against physical media floors."""
    from multi_writer.data_studio.vector_scale_presets import check_effective_raster_dpi

    as_json = _as_json(args)
    if args.dimensions:
        m = re.fullmatch(r"\s*(\d+)\s*[xX×,]\s*(\d+)\s*", args.dimensions)
        if not m:
            raise ValueError(f"Invalid --dimensions format: {args.dimensions!r} (expected WxH, e.g. 2400x1800).")
        source_obj: Any = (int(m.group(1)), int(m.group(2)))
    elif args.image:
        if not os.path.isfile(args.image):
            raise FileNotFoundError(f"Image file not found: {args.image}")
        source_obj = args.image
    else:
        raise ValueError("Provide an image file path or --dimensions WxH.")

    report = check_effective_raster_dpi(
        source_obj,
        float(args.width_mm),
        float(args.height_mm),
        args.medium,
    ).to_dict()

    passed = bool(report.get("passed"))
    payload = {"ok": passed or not bool(args.strict), **report}
    if as_json:
        _emit_json(payload)
    else:
        print(report.get("message", f"Status: {report.get('status')}"))
    if args.strict and not passed:
        return 1
    return 0


# ==============================================================================
# 6. `stats` (InferLab -> multi_writer.data_studio.stat_engine)
# ==============================================================================

def stats_command(args: argparse.Namespace) -> int:
    """InferLab: descriptive, Welch t-test, correlation, OLS, ANOVA, PCA, VIF."""
    from multi_writer.data_studio import stat_engine as se

    as_json = _as_json(args)
    action = getattr(args, "stats_action", None)
    ds = _load_tabular_dataset(args.input)

    if action == "descriptive":
        target_cols = [args.column] if args.column else _numeric_columns(ds)
        if not target_cols:
            raise ValueError("No numeric columns available for descriptive statistics.")
        summaries: Dict[str, Any] = {}
        for col in target_cols:
            if col not in ds.columns:
                raise ValueError(f"Column not found: {col}")
            vals = ds.get_numeric_values(col)
            if not vals:
                raise ValueError(f"Column '{col}' has no numeric values.")
            summaries[col] = se.StataEngine.summarize(vals, detail=True)
        payload = {"ok": True, "test": "descriptive", "columns": summaries}
        if as_json:
            _emit_json(payload)
        else:
            for col, st in summaries.items():
                print(
                    f"{col}: n={st['obs']} mean={st['mean']:.4g} sd={st['std_dev']:.4g} "
                    f"min={st['min']:.4g} median={st['p50']:.4g} max={st['max']:.4g}"
                )
        return 0

    if action in ("ttest", "t-test", "welch"):
        if args.x not in ds.columns:
            raise ValueError(f"Column not found: {args.x}")
        if args.group:
            if args.group not in ds.columns:
                raise ValueError(f"Group column not found: {args.group}")
            g_idx = ds.columns.index(args.group)
            x_idx = ds.columns.index(args.x)
            grouped: Dict[str, List[float]] = {}
            for row in ds.rows:
                g_key = str(row[g_idx])
                try:
                    grouped.setdefault(g_key, []).append(float(row[x_idx]))
                except (TypeError, ValueError):
                    continue
            if len(grouped) != 2:
                raise ValueError(f"t-test with --group requires exactly 2 groups, found {len(grouped)}: {sorted(grouped.keys())}")
            g_names = sorted(grouped.keys())
            res = se.RLibrary.t_test(grouped[g_names[0]], grouped[g_names[1]], mu=float(args.mu), paired=bool(args.paired))
            res["groups"] = g_names
        elif args.y:
            if args.y not in ds.columns:
                raise ValueError(f"Column not found: {args.y}")
            res = se.RLibrary.t_test(ds.get_numeric_values(args.x), ds.get_numeric_values(args.y), mu=float(args.mu), paired=bool(args.paired))
        else:
            res = se.RLibrary.t_test(ds.get_numeric_values(args.x), None, mu=float(args.mu), paired=False)
        payload = {"ok": True, **res}
        if as_json:
            _emit_json(payload)
        else:
            print(f"{res.get('test', 't-test')}: t={res['t_statistic']:.4f}, df={res['df']:.2f}, p={res['p_value']:.4g}")
        return 0

    if action in ("corr", "correlation"):
        if args.x not in ds.columns or args.y not in ds.columns:
            raise ValueError(f"Columns not found: {args.x}, {args.y}")
        matrix, _ = _complete_numeric_matrix(ds, [args.x, args.y])
        xs = [r[0] for r in matrix]
        ys = [r[1] for r in matrix]
        res = se.RLibrary.cor_test(xs, ys)
        payload = {"ok": True, "test": "pearson_correlation", "x": args.x, "y": args.y, **res}
        if as_json:
            _emit_json(payload)
        else:
            print(f"Pearson r({args.x}, {args.y}) = {res['r']:.4f}, t={res['t_statistic']:.4f}, p={res['p_value']:.4g}, n={res['n']}")
        return 0

    if action in ("ols", "lm"):
        if args.robust:
            rob = se.StataEngine.regress_robust(args.formula, ds)
            payload = {"ok": True, "test": "ols_robust", "formula": args.formula, "result": rob}
            if as_json:
                _emit_json(payload)
            else:
                print(json.dumps(rob, indent=2, default=str))
            return 0
        lm_res = se.RLibrary.lm(args.formula, ds)
        res_dict = {
            "formula": lm_res.formula,
            "coefficients": lm_res.coefficients,
            "std_errors": lm_res.std_errors,
            "t_values": lm_res.t_values,
            "p_values": lm_res.p_values,
            "r_squared": lm_res.r_squared,
            "adj_r_squared": lm_res.adj_r_squared,
            "f_statistic": lm_res.f_statistic,
            "f_p_value": lm_res.f_p_value,
            "residual_std_error": lm_res.residual_std_error,
            "df_residuals": lm_res.df_residuals,
            "n_obs": lm_res.n_obs,
            "summary": lm_res.summary(),
        }
        payload = {"ok": True, "test": "ols", **res_dict}
        if as_json:
            _emit_json(payload)
        else:
            print(lm_res.summary())
        return 0

    if action == "anova":
        groups: List[List[float]] = []
        group_labels: List[str] = []
        if args.columns:
            for col in args.columns:
                if col not in ds.columns:
                    raise ValueError(f"Column not found: {col}")
                vals = ds.get_numeric_values(col)
                if len(vals) < 2:
                    raise ValueError(f"Column '{col}' requires at least 2 numeric values for ANOVA.")
                groups.append(vals)
                group_labels.append(col)
        elif args.value and args.group:
            if args.value not in ds.columns or args.group not in ds.columns:
                raise ValueError(f"Columns not found: {args.value}, {args.group}")
            v_idx = ds.columns.index(args.value)
            g_idx = ds.columns.index(args.group)
            buckets: Dict[str, List[float]] = {}
            for row in ds.rows:
                try:
                    buckets.setdefault(str(row[g_idx]), []).append(float(row[v_idx]))
                except (TypeError, ValueError):
                    continue
            for g in sorted(buckets.keys()):
                group_labels.append(g)
                groups.append(buckets[g])
        else:
            raise ValueError("Provide either --columns col1 col2 ... OR --value VAL --group GRP.")
        if len(groups) < 2:
            raise ValueError("One-way ANOVA requires at least 2 groups.")
        res = se.RLibrary.anova_oneway(*groups)
        payload = {"ok": True, "test": "anova_oneway", "groups": group_labels, **res}
        if as_json:
            _emit_json(payload)
        else:
            print(f"One-way ANOVA ({', '.join(group_labels)}): F({res['df_between']}, {res['df_within']}) = {res['f_statistic']:.4f}, p={res['p_value']:.4g}")
        return 0

    if action == "pca":
        matrix, cols = _complete_numeric_matrix(ds, args.columns or [])
        res = se.StatisticaEngine.pca(matrix, var_names=cols)
        payload = {"ok": True, "test": "pca", **res}
        if as_json:
            _emit_json(payload)
        else:
            ratios = ", ".join(f"PC{i+1}={v*100:.1f}%" for i, v in enumerate(res["variance_explained_ratio"]))
            print(f"PCA ({len(cols)} vars, {res['n_obs']} obs): {ratios}")
        return 0

    if action == "vif":
        matrix, cols = _complete_numeric_matrix(ds, args.columns or [])
        if len(cols) < 2:
            raise ValueError("VIF requires at least 2 numeric predictor columns.")
        vifs = se.compute_vif(matrix, feature_names=cols)
        payload = {"ok": True, "test": "vif", "vif": vifs}
        if as_json:
            _emit_json(payload)
        else:
            for col, score in vifs.items():
                print(f"  VIF({col}) = {score:.4f}")
        return 0

    return _emit_error(f"Unknown stats action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 7. `sql` (StrataSQL -> multi_writer.data_studio.sql_studio)
# ==============================================================================

def sql_command(args: argparse.Namespace) -> int:
    """StrataSQL: strictly read-only SQL against .sqlite/.db/.csv/.tsv/.json."""
    from multi_writer.data_studio.sql_studio import OfflineSqlEngine

    as_json = _as_json(args)
    if not os.path.isfile(args.source):
        return _emit_error(f"SQL source file not found: {args.source}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    engine = OfflineSqlEngine(read_only=True, timeout_sec=float(args.timeout), max_rows=int(args.max_rows))
    try:
        low = args.source.lower()
        if low.endswith((".sqlite", ".sqlite3", ".db")):
            engine.attach_sqlite_db(args.source, read_only=True)
        else:
            ds = _load_tabular_dataset(args.source)
            stem = args.table_name or re.sub(r"[^A-Za-z0-9_]+", "_", os.path.splitext(os.path.basename(args.source))[0]).strip("_") or "data"
            engine.register_dataset(stem, ds)

        for spec in args.table or []:
            if "=" not in spec:
                raise ValueError(f"Invalid --table specification {spec!r}; expected NAME=PATH.")
            tname, tpath = spec.split("=", 1)
            engine.register_dataset(tname.strip(), _load_tabular_dataset(tpath.strip()))

        if args.schema:
            schema = engine.get_schema()
            payload = {"ok": True, "read_only": True, "schema": schema}
            if as_json:
                _emit_json(payload)
            else:
                print(json.dumps(schema, indent=2, default=str))
            return 0

        if not args.query:
            raise ValueError("Provide -q/--query 'SELECT ...' or --schema.")

        if args.explain:
            exp = engine.explain_query(args.query, timeout_sec=float(args.timeout))
            ok = bool(exp.get("ok", True)) if isinstance(exp, dict) else True
            payload = {"ok": ok, "query": args.query, "plan": exp}
            if as_json:
                _emit_json(payload)
            else:
                print(json.dumps(exp, indent=2, default=str))
            return 0 if ok else 1

        res = engine.execute_query(args.query, timeout_sec=float(args.timeout), max_rows=int(args.max_rows))
        if not res.get("ok"):
            return _emit_error(
                str(res.get("error") or "SQL query rejected."),
                as_json=as_json,
                code="SQL_QUERY_ERROR",
                exit_code=1,
            )

        out_written = None
        if args.output and res.get("dataset") is not None:
            out_written = _save_tabular_dataset(res["dataset"], args.output)

        payload = {
            "ok": True,
            "read_only": True,
            "columns": res.get("columns", []),
            "rows": res.get("rows", []),
            "row_count": res.get("row_count", 0),
            "truncated": bool(res.get("truncated", False)),
            "elapsed_ms": res.get("elapsed_ms", 0.0),
            "output": out_written,
        }
        if as_json:
            _emit_json(payload)
        else:
            cols = payload["columns"]
            if cols:
                print("\t".join(str(c) for c in cols))
            for row in payload["rows"]:
                print("\t".join("" if v is None else str(v) for v in row))
            if out_written:
                print(f"[SUCCESS] Wrote {payload['row_count']} row(s) -> {out_written}")
        return 0
    finally:
        engine.close()


# ==============================================================================
# 8. `etl` (NodeStream -> multi_writer.data_studio.knime_pipeline)
# ==============================================================================

def _parse_filter_expr(expr: str) -> Tuple[str, str, Any]:
    m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*(>=|<=|!=|==|>|<|=|contains)\s*(.+?)\s*$", expr)
    if not m:
        raise ValueError(f"Invalid --filter expression {expr!r}; expected 'COL OP VALUE' (e.g. 'score >= 80').")
    col, op, raw_val = m.group(1), m.group(2), m.group(3)
    if op == "=":
        op = "=="
    return col, op, _parse_scalar(raw_val)


def etl_command(args: argparse.Namespace) -> int:
    """NodeStream: KNIME-style CSV/TSV filter, mutate, deduplicate, select, and aggregate pipeline."""
    from multi_writer.data_studio.knime_pipeline import (
        ColumnFilterNode,
        GroupByAggregatorNode,
        KnimePipeline,
    )

    as_json = _as_json(args)
    ds = _load_tabular_dataset(args.input)
    pipe = KnimePipeline(name="CLI NodeStream Pipeline")
    pipe.set_source(ds)

    for cast_spec in args.cast or []:
        if ":" not in cast_spec:
            raise ValueError(f"Invalid --cast {cast_spec!r}; expected COL:TYPE (e.g. 'age:int').")
        col, target_type = cast_spec.split(":", 1)
        pipe.type_cast(col.strip(), target_type.strip())

    for f_expr in args.filter or []:
        col, op, val = _parse_filter_expr(f_expr)
        if col not in ds.columns:
            raise ValueError(f"Filter column not found: {col}")
        pipe.filter_rows(col, op, val)

    for m_expr in args.mutate or []:
        if "=" not in m_expr:
            raise ValueError(f"Invalid --mutate {m_expr!r}; expected 'NEW_COL=EXPRESSION'.")
        new_col, formula = m_expr.split("=", 1)
        pipe.compute_column(new_col.strip(), formula.strip())

    if args.deduplicate is not None:
        subset = list(args.deduplicate) if len(args.deduplicate) > 0 else None
        pipe.deduplicate(subset_columns=subset)

    out_ds = pipe.run()

    if args.group_by:
        if not args.agg_col:
            raise ValueError("--agg-col is required when using --group-by.")
        if args.group_by not in out_ds.columns or args.agg_col not in out_ds.columns:
            raise ValueError(f"Group/aggregate column missing from table: {args.group_by}, {args.agg_col}")
        gb_node = GroupByAggregatorNode(
            "cli_groupby",
            config={
                "group_by": args.group_by,
                "aggregate_column": args.agg_col,
                "function": args.agg_fn,
            },
        )
        out_ds = gb_node.execute([out_ds])

    if args.select:
        missing = [c for c in args.select if c not in out_ds.columns]
        if missing:
            raise ValueError(f"Selected column(s) not found: {', '.join(missing)}")
        cf_node = ColumnFilterNode("cli_colfilter", config={"include_columns": list(args.select)})
        out_ds = cf_node.execute([out_ds])

    out_written = _save_tabular_dataset(out_ds, args.output) if args.output else None
    recipe_text = None
    if args.recipe == "python":
        recipe_text = pipe.export_python_recipe()
    elif args.recipe == "sql":
        recipe_text = pipe.export_sql_recipe()

    in_rows = ds.row_count() if callable(ds.row_count) else int(ds.row_count)
    out_rows = out_ds.row_count() if callable(out_ds.row_count) else int(out_ds.row_count)
    payload = {
        "ok": True,
        "input_rows": in_rows,
        "output_rows": out_rows,
        "columns": list(out_ds.columns),
        "rows": out_ds.rows,
        "output": out_written,
        "recipe": recipe_text,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"NodeStream ETL: {in_rows} -> {out_rows} rows, columns={out_ds.columns}")
        if out_written:
            print(f"[SUCCESS] Wrote ETL output -> {out_written}")
        if recipe_text:
            print(recipe_text)
    return 0


# ==============================================================================
# 9. `calc` (CellMatrix -> calc_workbook & xlsx_export)
# ==============================================================================

def calc_command(args: argparse.Namespace) -> int:
    """CellMatrix: spreadsheet formula evaluation and .xlsx/.ods/.csv/.tsv export."""
    from multi_writer.data_studio.calc_workbook import CalcWorkbook
    from multi_writer.data_studio.xlsx_export import XlsxExporter

    as_json = _as_json(args)
    if args.input:
        if not os.path.isfile(args.input):
            raise FileNotFoundError(f"Spreadsheet input not found: {args.input}")
        if args.input.lower().endswith(".xlsx"):
            wb = CalcWorkbook.import_xlsx(args.input)
        else:
            ds = _load_tabular_dataset(args.input)
            wb = CalcWorkbook.from_dataset(ds)
    else:
        wb = CalcWorkbook("Workbook")

    sheet = wb.get_sheet(args.sheet) if args.sheet else wb.get_sheet()
    if sheet is None:
        sheet = wb.add_sheet(args.sheet or "Sheet1")

    for assignment in args.set or []:
        if "=" not in assignment:
            raise ValueError(f"Invalid --set {assignment!r}; expected REF=VALUE or REF==FORMULA.")
        ref_part, val_part = assignment.split("=", 1)
        ref_part = ref_part.strip()
        target_sheet = sheet
        if "!" in ref_part:
            sh_name, cell_ref = ref_part.split("!", 1)
            target_sheet = wb.get_sheet(sh_name.strip()) or wb.add_sheet(sh_name.strip())
        else:
            cell_ref = ref_part
        if val_part.startswith("="):
            target_sheet.set_cell_by_ref(cell_ref.upper(), None, formula=val_part)
        else:
            target_sheet.set_cell_by_ref(cell_ref.upper(), _parse_scalar(val_part))

    wb.evaluate_all()
    eval_result = wb.evaluate_formula(args.eval, sheet) if args.eval else None

    out_written = None
    if args.output:
        abs_out = os.path.abspath(args.output)
        parent = os.path.dirname(abs_out)
        if parent:
            os.makedirs(parent, exist_ok=True)
        low_out = abs_out.lower()
        if low_out.endswith(".xlsx"):
            XlsxExporter.export_workbook_to_xlsx(wb, abs_out)
        elif low_out.endswith(".ods"):
            wb.export_ods(abs_out)
        elif low_out.endswith(".tsv"):
            wb.export_tsv(abs_out, sheet_name=sheet.name)
        else:
            wb.export_csv(abs_out, sheet_name=sheet.name)
        out_written = abs_out

    matrix = sheet.to_matrix()
    payload = {
        "ok": True,
        "sheet": sheet.name,
        "rows": len(matrix),
        "cols": max((len(r) for r in matrix), default=0),
        "matrix": matrix,
        "eval_formula": args.eval,
        "eval_result": eval_result,
        "output": out_written,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"CellMatrix Sheet '{sheet.name}' ({payload['rows']}x{payload['cols']}):")
        for row in matrix:
            print("  " + "\t".join("" if v is None else str(v) for v in row))
        if args.eval:
            print(f"Evaluated {args.eval} => {eval_result}")
        if out_written:
            print(f"[SUCCESS] Exported workbook -> {out_written}")
    return 0


# ==============================================================================
# 10. `table` (Tabularium -> multi_writer.data_studio.table_exporter)
# ==============================================================================

def table_command(args: argparse.Namespace) -> int:
    """Tabularium: export CSV/TSV/JSON or `--from-tex` LaTeX tables to Booktabs LaTeX, Markdown, CSV, TSV, HTML, DOCX, XLSX."""
    from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec

    as_json = _as_json(args)
    fmt = args.format.lower()
    from_tex = getattr(args, "from_tex", None)
    all_tables_flag = bool(getattr(args, "all_tables", False))
    table_index = getattr(args, "table_index", None)

    selected_pairs: List[Tuple[Any, TableFormatSpec]] = []
    if from_tex:
        if not os.path.isfile(from_tex):
            raise FileNotFoundError(f"LaTeX table source not found: {from_tex}")
        with open(from_tex, "r", encoding="utf-8", errors="replace") as tfh:
            parsed = TableExporter.parse_latex_tables(tfh.read())
        if not parsed:
            raise ValueError(f"No LaTeX table environments found in {from_tex}")
        if all_tables_flag:
            selected_pairs = parsed
        elif table_index is not None:
            if table_index < 0 or table_index >= len(parsed):
                raise ValueError(f"--table-index {table_index} out of range (found {len(parsed)} table(s))")
            selected_pairs = [parsed[table_index]]
        else:
            selected_pairs = [parsed[0]]
    else:
        if not args.input:
            raise ValueError("Provide an input CSV/TSV/JSON path or --from-tex <file.tex>.")
        ds_in = _load_tabular_dataset(args.input)
        n_rows_in = ds_in.row_count() if callable(ds_in.row_count) else int(ds_in.row_count)
        n_cols_in = len(args.columns or ds_in.columns)
        req_env = (getattr(args, "env", None) or "").strip().lower()
        auto_lt = (req_env in ("longtable", "xltabular")) or (not req_env and n_rows_in > 35)
        auto_fit = bool(getattr(args, "fit_to_width", False)) or (not auto_lt and n_cols_in >= 6)
        spec_in = TableFormatSpec(
            caption=args.caption,
            short_caption=args.short_caption or "",
            label=args.label,
            landscape=bool(args.landscape),
            table_env=req_env or ("longtable" if auto_lt else "tabular"),
            use_longtable=auto_lt,
            use_tabularx=(req_env in ("tabularx", "xltabular")),
            fit_to_width=auto_fit,
            font_size=(getattr(args, "font_size", None) or ("scriptsize" if n_cols_in >= 9 else ("footnotesize" if n_cols_in >= 6 else ""))),
            tabcolsep_pt=(3.0 if n_cols_in >= 9 else (4.0 if n_cols_in >= 6 else None)),
        )
        selected_pairs = [(ds_in, spec_in)]

    # Apply explicit CLI overrides (only if user explicitly passed them when using --from-tex)
    for _ds, sp in selected_pairs:
        if from_tex:
            if args.caption and args.caption != "Dataset Summary":
                sp.caption = args.caption
            if args.short_caption:
                sp.short_caption = args.short_caption
            if args.label and args.label != "tab:dataset":
                sp.label = args.label
            if args.landscape:
                sp.landscape = True
            req_env = (getattr(args, "env", None) or "").strip().lower()
            if req_env:
                sp.table_env = req_env
                sp.use_longtable = req_env in ("longtable", "xltabular")
                sp.use_tabularx = req_env in ("tabularx", "xltabular")
            if getattr(args, "fit_to_width", False):
                sp.fit_to_width = True
            if getattr(args, "font_size", None):
                sp.font_size = args.font_size

    def _render_pair(ds_p: Any, sp_p: TableFormatSpec) -> Optional[str]:
        if fmt in ("latex", "booktabs"):
            return TableExporter.to_latex(
                ds_p,
                max_rows=args.max_rows,
                cols=args.columns,
                caption=sp_p.caption or args.caption,
                label=sp_p.label or args.label,
                use_booktabs=True,
                spec=sp_p,
                short_caption=sp_p.short_caption or args.short_caption,
            )
        if fmt in ("markdown", "md"):
            return TableExporter.to_markdown(
                ds_p,
                max_rows=args.max_rows,
                cols=args.columns,
                spec=sp_p,
                caption=sp_p.caption or args.caption,
                short_caption=sp_p.short_caption or args.short_caption,
            )
        if fmt == "csv":
            return TableExporter.to_csv(ds_p, cols=args.columns)
        if fmt == "tsv":
            return TableExporter.to_tsv(ds_p, cols=args.columns)
        if fmt == "html":
            return TableExporter.to_html(
                ds_p,
                max_rows=args.max_rows,
                cols=args.columns,
                caption=sp_p.caption or args.caption,
                spec=sp_p,
                standalone=bool(args.standalone),
            )
        return None

    content: Optional[str] = None
    out_written: Optional[str] = None
    ds, spec = selected_pairs[0]

    if fmt in ("latex", "booktabs", "markdown", "md", "csv", "tsv", "html"):
        rendered_chunks = [_render_pair(d_p, s_p) or "" for d_p, s_p in selected_pairs]
        content = "\n\n".join(c for c in rendered_chunks if c) if fmt != "csv" and fmt != "tsv" else rendered_chunks[0]
    elif fmt == "docx":
        if not args.output:
            raise ValueError("-o/--output <file.docx> is required for --format docx.")
        TableExporter.to_docx_table(
            ds,
            output_path=args.output,
            spec=spec,
            caption=spec.caption or args.caption,
            short_caption=spec.short_caption or args.short_caption,
            max_rows=args.max_rows,
            cols=args.columns,
        )
        out_written = os.path.abspath(args.output)
    elif fmt == "xlsx":
        if not args.output:
            raise ValueError("-o/--output <file.xlsx> is required for --format xlsx.")
        TableExporter.to_xlsx_table(
            ds,
            output_path=args.output,
            spec=spec,
            max_rows=args.max_rows,
            cols=args.columns,
        )
        out_written = os.path.abspath(args.output)
    else:
        raise ValueError(f"Unsupported table format: {args.format}")

    if content is not None and args.output:
        out_written = _write_text_file(args.output, content)

    ds_rows = ds.row_count() if callable(ds.row_count) else int(ds.row_count)
    payload = {
        "ok": True,
        "format": fmt,
        "table_count": len(selected_pairs),
        "rows": ds_rows,
        "columns": list(args.columns or ds.columns),
        "caption": spec.caption,
        "short_caption": spec.short_caption or "",
        "label": spec.label,
        "output": out_written,
        "content": content,
    }
    if as_json:
        _emit_json(payload)
    elif out_written:
        print(f"[SUCCESS] Exported {fmt} table -> {out_written}")
    elif content is not None:
        print(content)
    return 0


def _build_panel_from_json_spec(
    p_spec: Dict[str, Any],
    *,
    default_palette: str = "okabe_ito",
    default_theme: str = "light",
    medium_preset: Optional[str] = None,
    dpi: int = 600,
) -> Tuple[Any, Any]:
    """Convert a declarative chart panel JSON spec into `(TabularDataset, PublicationPlotConfig)`."""
    from multi_writer.data_studio.dataset import TabularDataset
    from multi_writer.data_studio.publication_plotter import PublicationPlotConfig

    kind_raw = str(p_spec.get("kind") or p_spec.get("chart_type") or "bar").strip().lower()
    title = str(p_spec.get("title") or "").strip()
    x_label = str(p_spec.get("x_label") or "").strip() or None
    y_label = str(p_spec.get("y_label") or "").strip() or None
    palette = str(p_spec.get("palette") or default_palette)
    theme = str(p_spec.get("theme") or default_theme)
    series_list = list(p_spec.get("series") or [])
    categories = list(p_spec.get("categories") or [])

    if kind_raw == "forest" or p_spec.get("forest_rows") or (kind_raw == "forest" and p_spec.get("rows")):
        frows = list(p_spec.get("forest_rows") or p_spec.get("rows") or [])
        rows = [
            [
                str(r.get("label", "")),
                float(r.get("estimate", 0.0)),
                float(r.get("ci_low", r.get("estimate", 0.0))),
                float(r.get("ci_high", r.get("estimate", 0.0))),
            ]
            for r in frows
        ]
        ds = TabularDataset(name=title or "forest", columns=["Label", "Estimate", "ci_low", "ci_high"], rows=rows)
        null_v = p_spec.get("null_value")
        extra = {"null_value": float(null_v)} if null_v is not None else {}
        cfg = PublicationPlotConfig(
            chart_type="forest",
            x_col="Label",
            y_col="Estimate",
            ci_low_col="ci_low",
            ci_high_col="ci_high",
            title=title,
            # _plot_forest maps cfg.y_label -> X-axis (effect size) and cfg.x_label -> Y-axis (study/label)
            x_label=y_label,
            y_label=x_label,
            palette=palette,
            theme=theme,
            medium_preset=medium_preset,
            dpi=dpi,
            extra_options=extra,
        )
        return ds, cfg

    if kind_raw in ("heatmap", "annotated_heatmap") or p_spec.get("matrix") or (p_spec.get("row_labels") and p_spec.get("values")):
        row_labels = list(p_spec.get("row_labels") or categories)
        col_labels = list(p_spec.get("col_labels") or [])
        matrix = list(p_spec.get("matrix") or p_spec.get("values") or [])
        rows = []
        for ri, r_lbl in enumerate(row_labels):
            r_vals = matrix[ri] if ri < len(matrix) else []
            for ci, c_lbl in enumerate(col_labels):
                val = float(r_vals[ci]) if ci < len(r_vals) else 0.0
                rows.append([str(r_lbl), str(c_lbl), val])
        ds = TabularDataset(name=title or "heatmap", columns=["Row", "Col", "Value"], rows=rows)
        cfg = PublicationPlotConfig(
            chart_type="annotated_heatmap",
            x_col="Row",
            y_col="Col",
            value_col="Value",
            title=title,
            x_label=x_label or "",
            y_label=y_label or "",
            palette="viridis",
            theme=theme,
            medium_preset=medium_preset,
            dpi=dpi,
        )
        return ds, cfg

    if kind_raw == "gantt" or p_spec.get("gantt_rows"):
        grows = list(p_spec.get("gantt_rows") or p_spec.get("rows") or [])
        rows = [
            [
                str(r.get("task", r.get("label", ""))),
                float(r.get("start", 0.0)),
                float(r.get("end", 1.0)),
                str(r.get("group", "Phase")),
            ]
            for r in grows
        ]
        ds = TabularDataset(name=title or "gantt", columns=["Task", "Start", "End", "Group"], rows=rows)
        cfg = PublicationPlotConfig(
            chart_type="gantt",
            x_col="Task",
            start_col="Start",
            end_col="End",
            color_col="Group",
            title=title,
            x_label=x_label,
            y_label=y_label,
            palette=palette,
            theme=theme,
            medium_preset=medium_preset,
            dpi=dpi,
        )
        return ds, cfg

    if kind_raw in ("line", "scatter") and any(("x_values" in s or "x" in s) for s in series_list):
        rows = []
        multi_s = len(series_list) > 1
        for s in series_list:
            sname = str(s.get("name") or "Series")
            xs = list(s.get("x_values") if "x_values" in s else (s.get("x") or []))
            ys = list(s.get("values") if "values" in s else (s.get("y") or []))
            for xv, yv in zip(xs, ys):
                if multi_s:
                    rows.append([float(xv), float(yv), sname])
                else:
                    rows.append([float(xv), float(yv)])
        cols = ["X", "Y", "Series"] if multi_s else ["X", "Y"]
        ds = TabularDataset(name=title or kind_raw, columns=cols, rows=rows)
        cfg = PublicationPlotConfig(
            chart_type=kind_raw,
            x_col="X",
            y_col="Y",
            color_col="Series" if multi_s else None,
            title=title,
            x_label=x_label,
            y_label=y_label,
            palette=palette,
            theme=theme,
            medium_preset=medium_preset,
            dpi=dpi,
            show_legend=multi_s,
        )
        return ds, cfg

    # Categorical bar / grouped_bar / stacked_bar / horizontal_bar / categorical line
    rows = []
    multi_s = len(series_list) > 1
    for s in series_list:
        sname = str(s.get("name") or "Value")
        vals = list(s.get("values") if "values" in s else (s.get("y") or []))
        for ci, val in enumerate(vals):
            cat = str(categories[ci]) if ci < len(categories) else f"Item {ci + 1}"
            if multi_s:
                rows.append([cat, float(val), sname])
            else:
                rows.append([cat, float(val)])
    cols = ["Category", "Value", "Series"] if multi_s else ["Category", "Value"]
    ds = TabularDataset(name=title or kind_raw, columns=cols, rows=rows)
    chart_type_mapped = {
        "bar": "bar",
        "grouped_bar": "grouped_bar",
        "stacked_bar": "stacked_bar",
        "horizontal_bar": "horizontal_bar",
        "hbar": "horizontal_bar",
        "line": "line",
        "scatter": "scatter",
    }.get(kind_raw, "bar")
    cfg = PublicationPlotConfig(
        chart_type=chart_type_mapped,
        x_col="Category",
        y_col="Value",
        color_col="Series" if multi_s else None,
        title=title,
        x_label=x_label,
        y_label=y_label,
        palette=palette,
        theme=theme,
        medium_preset=medium_preset,
        dpi=dpi,
        show_legend=multi_s,
        show_labels=(not multi_s and len(categories) <= 10 and chart_type_mapped in ("bar", "horizontal_bar")),
    )
    return ds, cfg


# ==============================================================================
# 11. `chart` (ChromaPlot -> multi_writer.data_studio.publication_plotter)
# ==============================================================================

def chart_command(args: argparse.Namespace) -> int:
    """ChromaPlot: publication-grade SVG/PDF/PNG chart generation (single CSV or rich multi-panel --spec JSON)."""
    from multi_writer.data_studio.publication_plotter import (
        PanelSpec,
        PublicationPlotConfig,
        PublicationPlotterEngine,
        format_figure_caption_markup,
    )

    as_json = _as_json(args)
    if not PublicationPlotterEngine.is_available():
        return _emit_error(
            "Matplotlib backend unavailable for ChromaPlot chart rendering.",
            as_json=as_json,
            code="PLOTTER_UNAVAILABLE",
            exit_code=1,
        )

    spec_path = getattr(args, "spec", None)
    if spec_path:
        if not os.path.isfile(spec_path):
            raise FileNotFoundError(f"Chart JSON spec not found: {spec_path}")
        with open(spec_path, "r", encoding="utf-8") as sfh:
            spec_obj = json.load(sfh)
        kind_top = str(spec_obj.get("kind") or "").strip().lower()
        targets: List[Tuple[str, str]] = []
        if getattr(args, "svg", None):
            targets.append(("svg", os.path.abspath(args.svg)))
        if getattr(args, "pdf", None):
            targets.append(("pdf", os.path.abspath(args.pdf)))
        if getattr(args, "png", None):
            targets.append(("png", os.path.abspath(args.png)))
        html_out = os.path.abspath(args.html) if getattr(args, "html", None) else None
        pgf_out = os.path.abspath(args.pgfplots) if getattr(args, "pgfplots", None) else None
        if args.output:
            ext = (args.format or os.path.splitext(args.output)[1].lstrip(".") or "svg").lower()
            targets.append((ext if ext in ("svg", "pdf", "png", "html") else "svg", os.path.abspath(args.output)))
        if not targets and not html_out and not pgf_out:
            raise ValueError("Provide -o/--output and/or --svg/--pdf/--png/--html/--pgfplots with --spec.")

        from multi_writer.data_studio.advanced_visuals import (
            is_advanced_chart_spec,
            render_advanced_chart,
            render_interactive_html,
        )

        written_outputs: Dict[str, str] = {}
        base_svg_for_html = ""
        if is_advanced_chart_spec(spec_obj):
            if args.title and args.title != "Visual Analytics":
                spec_obj = {**spec_obj, "title": args.title}
            svg_p = next((p for f, p in targets if f == "svg"), None)
            pdf_p = next((p for f, p in targets if f == "pdf"), None)
            png_p = next((p for f, p in targets if f == "png"), None)
            base_svg_for_html = render_advanced_chart(
                spec_obj,
                svg_path=svg_p,
                pdf_path=pdf_p,
                png_path=png_p,
                dpi=int(args.dpi),
            )
            if svg_p:
                written_outputs["svg"] = svg_p
            if pdf_p:
                written_outputs["pdf"] = pdf_p
            if png_p:
                written_outputs["png"] = png_p
        elif kind_top == "multipanel" and spec_obj.get("panels"):
            raw_panels = list(spec_obj.get("panels") or [])
            cols = max(1, int(spec_obj.get("cols", 2)))
            nrows = (len(raw_panels) + cols - 1) // cols
            panel_objs: List[PanelSpec] = []
            for p_idx, p_raw in enumerate(raw_panels):
                p_ds, p_cfg = _build_panel_from_json_spec(
                    p_raw,
                    default_palette=args.palette,
                    default_theme=args.theme,
                    medium_preset=args.medium,
                    dpi=int(args.dpi),
                )
                # Avoid duplicate "A. A." panel labels if panel title already starts with "A."
                p_lbl = chr(ord("A") + (p_idx % 26))
                if p_cfg.title.startswith(f"{p_lbl}.") or p_cfg.title.startswith(f"{p_lbl}:"):
                    p_cfg.title = p_cfg.title[2:].strip()
                panel_objs.append(PanelSpec(dataset=p_ds, config=p_cfg, label=p_lbl))
            suptitle = args.title if (args.title and args.title != "Visual Analytics") else str(spec_obj.get("title") or "")
            # Size multi-panel canvas proportionally to columns & rows so optical font floors never crowd panels
            w_mm = max(180.0, min(320.0, 145.0 * cols))
            h_mm = max(112.0, min(250.0, 100.0 * nrows + (16.0 if suptitle else 0.0)))
            layout_str = f"{nrows}x{cols}"
            for fmt_t, out_p in targets:
                os.makedirs(os.path.dirname(out_p), exist_ok=True)
                PublicationPlotterEngine.export_multi_panel(
                    panel_objs,
                    out_p,
                    layout=layout_str,
                    width_mm=w_mm,
                    height_mm=h_mm,
                    suptitle=suptitle,
                    theme=args.theme,
                    dpi=int(args.dpi),
                    medium_preset=args.medium,
                )
                written_outputs[fmt_t] = out_p
        else:
            p_ds, p_cfg = _build_panel_from_json_spec(
                spec_obj,
                default_palette=args.palette,
                default_theme=args.theme,
                medium_preset=args.medium,
                dpi=int(args.dpi),
            )
            if args.title and args.title != "Visual Analytics":
                p_cfg.title = args.title
            for fmt_t, out_p in targets:
                if fmt_t == "html":
                    html_out = out_p
                    continue
                os.makedirs(os.path.dirname(out_p), exist_ok=True)
                if fmt_t == "pdf":
                    PublicationPlotterEngine.export_pdf(p_ds, p_cfg, out_p, medium_preset=args.medium)
                elif fmt_t == "png":
                    PublicationPlotterEngine.export_png(p_ds, p_cfg, out_p, dpi=int(args.dpi), medium_preset=args.medium)
                else:
                    PublicationPlotterEngine.export_svg(p_ds, p_cfg, out_p, medium_preset=args.medium)
                    with open(out_p, "r", encoding="utf-8") as svf:
                        base_svg_for_html = svf.read()
                written_outputs[fmt_t] = out_p

        if html_out:
            if not base_svg_for_html:
                if "svg" in written_outputs and os.path.isfile(written_outputs["svg"]):
                    with open(written_outputs["svg"], "r", encoding="utf-8") as svf:
                        base_svg_for_html = svf.read()
                else:
                    base_svg_for_html = '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="360" viewBox="0 0 600 360"></svg>'
            frame_svgs_list: List[Tuple[str, str]] = []
            for fi, f_raw in enumerate(list(spec_obj.get("frames") or [])[:60]):
                flbl = str(f_raw.get("label") or f_raw.get("name") or f"Frame {fi + 1}")
                if is_advanced_chart_spec(f_raw):
                    f_svg = render_advanced_chart(f_raw, dpi=int(args.dpi))
                else:
                    fds, fcfg = _build_panel_from_json_spec(
                        f_raw,
                        default_palette=args.palette,
                        default_theme=args.theme,
                        medium_preset=args.medium,
                        dpi=int(args.dpi),
                    )
                    f_svg = PublicationPlotterEngine.render_svg(fds, fcfg, medium_preset=args.medium)
                frame_svgs_list.append((flbl, f_svg))
            html_doc = render_interactive_html(spec_obj, base_svg_for_html, frame_svgs=frame_svgs_list)
            os.makedirs(os.path.dirname(html_out), exist_ok=True)
            _write_text_file(html_out, html_doc)
            written_outputs["html"] = html_out

        if pgf_out:
            from multi_writer.data_studio.plotly_engine import PlotlyEngine

            pgf_kind = str(spec_obj.get("kind") or "bar").strip().lower()
            raw_vals = spec_obj.get("values")
            pgf_data: Dict[str, Any] = {
                "title": str(spec_obj.get("title") or ""),
                "x_label": str(spec_obj.get("x_label") or ""),
                "y_label": str(spec_obj.get("y_label") or ""),
                "categories": list(spec_obj.get("categories") or []),
                "labels": list(spec_obj.get("categories") or (raw_vals.keys() if isinstance(raw_vals, dict) else [])),
                "series": list(spec_obj.get("series") or []),
                "values": list(raw_vals.values()) if isinstance(raw_vals, dict) else list(raw_vals or []),
            }
            if isinstance(spec_obj.get("x"), list):
                pgf_data["x"] = list(spec_obj["x"])[:500]
            if isinstance(spec_obj.get("y"), list):
                pgf_data["y"] = list(spec_obj["y"])[:500]
            pgf_tex = PlotlyEngine.generate_latex_pgfplots(
                pgf_kind, pgf_data, caption=pgf_data["title"] or "Figure"
            )
            os.makedirs(os.path.dirname(pgf_out), exist_ok=True)
            _write_text_file(pgf_out, pgf_tex)
            written_outputs["pgfplots"] = pgf_out

        payload = {
            "ok": True,
            "mode": "spec",
            "spec": os.path.abspath(spec_path),
            "medium": args.medium,
            "dpi": int(args.dpi),
            "outputs": written_outputs,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"[SUCCESS] Rendered spec chart -> {', '.join(written_outputs.values())}")
        return 0

    if not args.input:
        raise ValueError("Provide an input CSV/TSV/JSON dataset or --spec <chart.json>.")
    ds = _load_tabular_dataset(args.input)
    if not ds.columns:
        raise ValueError("Dataset has no columns.")

    x_col = args.x or ds.columns[0]
    if x_col not in ds.columns:
        raise ValueError(f"X column not found: {x_col}")

    y_col = args.y
    if y_col is None and args.chart_type not in ("hist", "histogram"):
        num_cols = [c for c in _numeric_columns(ds) if c != x_col]
        if num_cols:
            y_col = num_cols[0]
        elif len(ds.columns) > 1:
            y_col = ds.columns[1]
    if y_col is not None and y_col not in ds.columns:
        raise ValueError(f"Y column not found: {y_col}")

    cfg = PublicationPlotConfig(
        chart_type=args.chart_type,
        x_col=x_col,
        y_col=y_col,
        color_col=args.color,
        title=args.title,
        subtitle=args.subtitle or "",
        short_caption=args.short_caption or "",
        caption=args.caption or "",
        x_label=args.x_label,
        y_label=args.y_label,
        palette=args.palette,
        theme=args.theme,
        medium_preset=args.medium,
        dpi=int(args.dpi),
    )

    fmt = (args.format or "").lower().strip()
    if not fmt and args.output:
        ext = os.path.splitext(args.output)[1].lower().lstrip(".")
        fmt = ext if ext in ("svg", "pdf", "png") else "svg"
    if not fmt:
        fmt = "svg"

    out_written = None
    byte_count = 0
    svg_preview = None
    if args.output:
        abs_out = os.path.abspath(args.output)
        parent = os.path.dirname(abs_out)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if fmt == "pdf":
            PublicationPlotterEngine.export_pdf(ds, cfg, abs_out, medium_preset=args.medium)
        elif fmt == "png":
            PublicationPlotterEngine.export_png(ds, cfg, abs_out, dpi=int(args.dpi), medium_preset=args.medium)
        else:
            PublicationPlotterEngine.export_svg(ds, cfg, abs_out, medium_preset=args.medium)
        out_written = abs_out
        byte_count = os.path.getsize(abs_out)
    else:
        if fmt == "pdf":
            raw = PublicationPlotterEngine.render_pdf_bytes(ds, cfg, medium_preset=args.medium)
            byte_count = len(raw)
        elif fmt == "png":
            raw = PublicationPlotterEngine.render_png_bytes(ds, cfg, dpi=int(args.dpi), medium_preset=args.medium)
            byte_count = len(raw)
        else:
            svg_preview = PublicationPlotterEngine.render_svg(ds, cfg, medium_preset=args.medium)
            byte_count = len(svg_preview.encode("utf-8"))

    caption_markup = None
    if args.caption or args.short_caption:
        caption_markup = format_figure_caption_markup(
            args.short_caption or args.caption,
            args.caption or args.short_caption,
            label=args.label or "",
            image_path=out_written or "",
            fmt="latex",
        )

    payload = {
        "ok": True,
        "chart_type": args.chart_type,
        "format": fmt,
        "x_col": x_col,
        "y_col": y_col,
        "palette": args.palette,
        "medium": args.medium,
        "dpi": int(args.dpi),
        "bytes": byte_count,
        "output": out_written,
        "caption_markup": caption_markup,
        "svg": svg_preview,
    }
    if as_json:
        _emit_json(payload)
    elif out_written:
        print(f"[SUCCESS] Rendered {args.chart_type} chart ({fmt}, {byte_count:,} bytes) -> {out_written}")
    elif svg_preview is not None:
        print(svg_preview)
    else:
        print(f"[SUCCESS] Rendered {args.chart_type} chart in-memory ({fmt}, {byte_count:,} bytes)")
    return 0


# ==============================================================================
# 12. `ai-skills` (ScribeMind -> multi_writer.ai.{skills,offline_ai})
# ==============================================================================

def ai_skills_command(args: argparse.Namespace) -> int:
    """ScribeMind AI Skills: list, route, run, and inspect Turbo-Eco q8_0 runtime status."""
    from multi_writer.ai import offline_ai as oa
    from multi_writer.ai import skills as sk

    as_json = _as_json(args)
    action = getattr(args, "ai_skills_action", None)

    if action == "list":
        suites = sk.list_suites()
        if args.suite:
            items = sk.list_skills_by_suite(args.suite, project_root=args.project_root)
        else:
            items = sk.list_skills(project_root=args.project_root)
        serialized = [s.to_dict() for s in items]
        payload = {"ok": True, "count": len(serialized), "suite_count": len(suites), "suites": suites, "skills": serialized}
        if as_json:
            _emit_json(payload)
        else:
            print(f"ScribeMind Skills ({len(serialized)} across {len(suites)} suites):")
            for s in serialized:
                print(f"  - [{s.get('suite', '?')}] {s['skill_id']:<42} {s.get('name', '')}")
        return 0

    if action == "route":
        doc_text = ""
        if args.input or args.text is not None:
            doc_text, _ = _read_text_input(args.input, args.text, allow_stdin=False, label="document")
        routed = sk.route_relevant_skills(
            args.prompt,
            doc_text,
            top_k=int(args.top_k),
            project_root=args.project_root,
        )
        payload = {"ok": True, "prompt": args.prompt, "top_k": int(args.top_k), "routed": routed}
        if as_json:
            _emit_json(payload)
        else:
            print(f"Top-{len(routed)} Routed ScribeMind Skills:")
            for r in routed:
                print(f"  - [{r.get('suite')}] {r['skill_id']} (score={r.get('score')}): {r.get('reason')}")
        return 0

    if action == "run":
        doc_text = ""
        src_label = "<none>"
        if args.input or args.text is not None:
            doc_text, src_label = _read_text_input(args.input, args.text, allow_stdin=False, label="document")
        if args.skill:
            found = sk.get_skill(args.skill, project_root=args.project_root)
            if found is None:
                return _emit_error(
                    f"Unknown ScribeMind skill_id: {args.skill}",
                    as_json=as_json,
                    code="SKILL_NOT_FOUND",
                    exit_code=1,
                )
        doc_title = os.path.basename(src_label) if src_label != "<none>" else "CLI Input"
        bundle = {
            "active_doc_id": "cli_doc",
            "active_text": doc_text,
            "title": doc_title,
            "binder": {
                "chapters": [
                    {"id": "cli_doc", "title": doc_title, "text": doc_text, "content": doc_text}
                ]
            },
        }
        res = sk.run_auto_routed_skills(
            bundle,
            prompt=args.prompt or "",
            top_k=int(args.top_k),
            pinned_skill_id=args.skill,
            project_root=args.project_root,
        )
        payload = {"ok": True, "source": src_label, **res}
        if as_json:
            _emit_json(payload)
        else:
            print(res.get("summary_markdown") or res.get("transparency_markdown") or "Done.")
        return 0

    if action == "runtime-status":
        turbo = oa.compute_turbo_eco_profile(
            task_scope=args.task_scope,
            available_ram_gb=args.ram_gb,
        ).to_dict()
        recs = oa.get_carekit_ai_runtime_recommendations(total_ram_gb=args.ram_gb)
        backend = (
            {
                "backend": "zero_llm_offline",
                "probed": [],
                "loopback_only": True,
                "rootless": True,
            }
            if args.no_probe
            else oa.detect_local_ai_backend(timeout=0.15, total_ram_gb=args.ram_gb)
        )
        payload = {
            "ok": True,
            "turbo_eco": turbo,
            "kv_cache_type": turbo.get("OLLAMA_KV_CACHE_TYPE", "q8_0"),
            "backend_status": backend,
            "recommendations": recs,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(
                f"ScribeMind Runtime Status: backend={backend.get('backend')} | "
                f"Turbo-Eco KV Cache={turbo.get('OLLAMA_KV_CACHE_TYPE')} | "
                f"FlashAttn={turbo.get('OLLAMA_FLASH_ATTENTION')} | "
                f"num_ctx={turbo.get('num_ctx')} | rootless={turbo.get('rootless')}"
            )
        return 0

    return _emit_error(f"Unknown ai-skills action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 13. `watermark` & `humanise` (alias `humanize`)
# ==============================================================================

def _scan_invisible_watermarks_deterministic(text: str) -> Dict[str, Any]:
    """Deterministic invisible Unicode watermark & Latin-word confusable homoglyph scanner + cleaner."""
    findings: List[Dict[str, Any]] = []
    cleaned_chars: List[str] = []
    lines = text.splitlines(keepends=True) or [text]

    for line_no, line in enumerate(lines, 1):
        n = len(line)
        for col_idx, ch in enumerate(line):
            cp = ord(ch)
            is_tag_char = 0xE0000 <= cp <= 0xE007F
            if cp in _INVISIBLE_WATERMARK_CODEPOINTS or is_tag_char:
                cname = _INVISIBLE_WATERMARK_CODEPOINTS.get(cp) or unicodedata.name(ch, f"UNICODE TAG U+{cp:04X}")
                findings.append(
                    {
                        "category": "invisible_watermark",
                        "severity": "warn",
                        "line": line_no,
                        "column": col_idx + 1,
                        "codepoint": f"U+{cp:04X}",
                        "name": cname,
                    }
                )
                if cp == 0x202F:
                    cleaned_chars.append(" ")
                continue

            if ch in _CONFUSABLE_TO_LATIN:
                prev_ascii = col_idx > 0 and line[col_idx - 1].isascii() and line[col_idx - 1].isalpha()
                next_ascii = col_idx + 1 < n and line[col_idx + 1].isascii() and line[col_idx + 1].isalpha()
                if prev_ascii or next_ascii:
                    repl = _CONFUSABLE_TO_LATIN[ch]
                    findings.append(
                        {
                            "category": "confusable_homoglyph",
                            "severity": "warn",
                            "line": line_no,
                            "column": col_idx + 1,
                            "codepoint": f"U+{cp:04X}",
                            "name": unicodedata.name(ch, f"U+{cp:04X}"),
                            "latin_equivalent": repl,
                        }
                    )
                    cleaned_chars.append(repl)
                    continue

            cleaned_chars.append(ch)

    cleaned_text = "".join(cleaned_chars)
    return {
        "watermark_findings": findings,
        "watermark_count": len(findings),
        "cleaned_text": cleaned_text,
        "watermarks_removed": len(findings),
    }


def _build_humaniser_rewrites(text: str, locale: str = DEFAULT_ENGLISH_LOCALE) -> Dict[str, Any]:
    """Generate deterministic UK-English CriticMarkup rewrite suggestions preserving numbers/citations."""
    rewrites: List[Dict[str, Any]] = []
    critic_text = text
    humanised = text

    for pattern, repl, category in _HUMANISER_REPLACEMENTS:
        rx = re.compile(pattern, re.IGNORECASE)
        for m in rx.finditer(text):
            matched = m.group(0)
            adj_repl = repl[0].upper() + repl[1:] if matched and matched[0].isupper() and repl else repl
            rewrites.append(
                {
                    "category": category,
                    "original": matched,
                    "suggestion": adj_repl,
                    "criticmarkup": f"{{--{matched}--}}{{++{adj_repl}++}}",
                    "offset": m.start(),
                }
            )
        humanised = rx.sub(lambda m, r=repl: (r[0].upper() + r[1:] if m.group(0)[0].isupper() and r else r), humanised)
        critic_text = rx.sub(
            lambda m, r=repl: f"{{--{m.group(0)}--}}{{++{(r[0].upper() + r[1:] if m.group(0)[0].isupper() and r else r)}++}}",
            critic_text,
        )

    # Apply regional spelling normalisation to UK/Commonwealth English when requested
    if locale in ("en-GB", "en-IN", "en-AU", "en-ZA"):
        from multi_writer.analysis.readability_linter import US_TO_UK_SPELLING

        for us_word, uk_word in US_TO_UK_SPELLING.items():
            if locale in ("en-AU", "en-IN") and us_word.startswith("program"):
                continue
            rx_sp = re.compile(rf"\b{re.escape(us_word)}\b", re.IGNORECASE)
            for m in rx_sp.finditer(text):
                matched = m.group(0)
                adj = uk_word.capitalize() if matched[0].isupper() else uk_word
                rewrites.append(
                    {
                        "category": "dialect_uk_normalisation",
                        "original": matched,
                        "suggestion": adj,
                        "criticmarkup": f"{{--{matched}--}}{{++{adj}++}}",
                        "offset": m.start(),
                    }
                )
            humanised = rx_sp.sub(lambda m, u=uk_word: (u.capitalize() if m.group(0)[0].isupper() else u), humanised)

    return {
        "rewrite_count": len(rewrites),
        "rewrites": rewrites,
        "criticmarkup_text": critic_text,
        "humanised_text": humanised,
    }


def _run_watermark_and_humaniser(
    text: str,
    *,
    clean: bool = False,
    locale: str = DEFAULT_ENGLISH_LOCALE,
    min_words: int = 60,
    asset_path: Optional[str] = None,
) -> Dict[str, Any]:
    from multi_writer.ai import skills as sk

    wm_det = _scan_invisible_watermarks_deterministic(text)
    native_fn = getattr(sk, "scan_ai_signatures_and_watermarks", None)
    engine_source = "skills.scan_ai_signatures_and_watermarks" if callable(native_fn) else "deterministic_localmuse_fallback"
    native_result: Optional[Dict[str, Any]] = None
    if callable(native_fn):
        try:
            raw_res = native_fn(text, locale=locale, min_words=min_words, asset_path=asset_path)
        except TypeError:
            raw_res = native_fn(text, locale=locale)
        if isinstance(raw_res, dict):
            native_result = raw_res

    base_for_prose = (
        str(native_result["cleaned_text"])
        if (native_result and isinstance(native_result.get("cleaned_text"), str))
        else wm_det["cleaned_text"]
    )
    bundle = {
        "active_doc_id": "cli_humanise",
        "active_text": base_for_prose,
        "title": "CLI Humaniser",
        "locale": locale,
        "min_words": min_words,
        "binder": {
            "chapters": [
                {"id": "cli_humanise", "title": "CLI Humaniser", "text": base_for_prose, "content": base_for_prose}
            ]
        },
    }
    skill_run = sk.run_auto_routed_skills(
        bundle,
        prompt="humanise anti-slop de-ai prose",
        top_k=1,
        pinned_skill_id="anti_slop_de_ai_humanizer",
    )
    rewrites_info = _build_humaniser_rewrites(base_for_prose, locale=locale)

    ai_findings = list(skill_run.get("findings") or [])
    if native_result and isinstance(native_result.get("findings"), list):
        for nf in native_result["findings"]:
            if nf not in ai_findings:
                ai_findings.append(nf)

    if native_result and isinstance(native_result.get("watermarks"), list) and native_result.get("watermarks"):
        watermark_findings = list(native_result["watermarks"])
    else:
        watermark_findings = list(wm_det["watermark_findings"])

    total_findings = len(watermark_findings) + len(ai_findings)
    out: Dict[str, Any] = {
        "ok": True,
        "knowledge_baseline_date": sk.FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": sk.FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "provenance_asymmetries": list(sk.PROVENANCE_ASYMMETRIES),
        "watermark_non_evasion_disclaimer": sk.HUMANISER_NON_EVASION_DISCLAIMER,
        "engine": engine_source,
        "locale": locale,
        "clean_applied": bool(clean),
        "watermark_count": len(watermark_findings),
        "watermark_findings": watermark_findings,
        "ai_signature_count": len(ai_findings),
        "ai_signature_findings": ai_findings,
        "total_findings": total_findings,
        "precheck_summary": skill_run.get("summary_markdown", ""),
        "rewrite_count": rewrites_info["rewrite_count"],
        "rewrites": rewrites_info["rewrites"],
        "cleaned_text": base_for_prose,
        "humanised_text": rewrites_info["humanised_text"],
        "criticmarkup_text": rewrites_info["criticmarkup_text"],
    }
    if native_result:
        for extra_k in (
            "word_count",
            "min_words",
            "abstained",
            "abstention_reason",
            "stylometric_ai_likelihood_score",
            "c2pa_probe",
            "fairness_and_bounds",
            "axes",
            "flagged_axes",
            "clarity_hygiene_score",
            "disclaimer",
            "watermark_codepoints",
        ):
            if extra_k in native_result:
                out[extra_k] = native_result[extra_k]
    return out


def c2pa_probe_command(args: argparse.Namespace) -> int:
    """Offline Layer 1 C2PA v2.5 Content Credentials byte & sidecar probe."""
    from multi_writer.ai import skills as sk

    as_json = _as_json(args)
    target_path = getattr(args, "input", None)
    if not target_path or not os.path.isfile(target_path):
        return _emit_error(
            f"Asset file not found: {target_path}",
            as_json=as_json,
            code="FILE_NOT_FOUND",
            exit_code=1,
        )
    max_bytes = int(getattr(args, "max_bytes", 8 * 1024 * 1024) or (8 * 1024 * 1024))
    res = sk.probe_c2pa_provenance(target_path, max_bytes=max_bytes)

    if as_json:
        _emit_json(res)
    else:
        print(
            f"ScribeMind C2PA v2.5 Provenance Probe ({res['source']}): "
            f"status={res['status']}, container={res['container_format']}, "
            f"detected={res['c2pa_detected']}, bytes={res['bytes_inspected']}"
        )
        if res["markers"]:
            print(f"  Markers: {', '.join(res['markers'])}")
        if res["assertions"]:
            print(f"  Assertions: {', '.join(res['assertions'])}")
        if res["digital_source_types"]:
            print(f"  digitalSourceType: {', '.join(res['digital_source_types'])}")
        if res["crypto_indicators"]:
            print(f"  Crypto indicators: {', '.join(res['crypto_indicators'])}")
        if res["sidecar_found"]:
            print(f"  Sidecar .c2pa: {res['sidecar_path']}")
        print(f"  Note: {res['status_note']}")
        print(f"  Baseline: {res['temporal_validity_notice']}")
        for idx, asym in enumerate(res["provenance_asymmetries"], start=1):
            print(f"  Asymmetry {idx}: {asym}")
    return 0


def watermark_command(args: argparse.Namespace) -> int:
    """ScribeMind 4-layer AI forensics, Unicode obfuscation hygiene & optional C2PA v2.5 asset probe."""
    as_json = _as_json(args)
    asset_path = getattr(args, "asset", None)
    if asset_path and not os.path.isfile(asset_path):
        return _emit_error(
            f"Asset file not found for --asset C2PA probe: {asset_path}",
            as_json=as_json,
            code="FILE_NOT_FOUND",
            exit_code=1,
        )

    if asset_path and not args.input and args.text is None:
        text, src_label = "", asset_path
    else:
        text, src_label = _read_text_input(args.input, args.text, label="text")

    min_words = int(getattr(args, "min_words", 60) or 60)
    res = _run_watermark_and_humaniser(
        text,
        clean=bool(args.clean),
        locale=args.locale,
        min_words=min_words,
        asset_path=asset_path,
    )
    res["source"] = src_label

    out_written = None
    if args.clean:
        target_text = res["cleaned_text"]
        if args.output:
            out_written = _write_text_file(args.output, target_text)
        elif args.in_place and args.input and args.input != "-":
            out_written = _write_text_file(args.input, target_text)
    elif args.output:
        out_written = _write_text_file(args.output, res["cleaned_text"])
    res["output"] = out_written

    if as_json:
        _emit_json(res)
    else:
        abstain_lbl = "ABSTAINED (<min-words)" if res.get("abstained") else f"hygiene={res.get('clarity_hygiene_score')}"
        print(
            f"ScribeMind 4-Layer AI Forensics & Unicode Hygiene Audit ({src_label}): "
            f"unicode_hygiene={res['watermark_count']}, ai_signatures={res['ai_signature_count']}, "
            f"rewrites={res['rewrite_count']}, status={abstain_lbl}"
        )
        print(f"  Baseline: {res['temporal_validity_notice']}")
        if res.get("abstained") and res.get("abstention_reason"):
            print(f"  [ABSTAIN] {res['abstention_reason']}")
        if res.get("c2pa_probe"):
            cp = res["c2pa_probe"]
            print(f"  [C2PA] {cp['status']} ({cp['container_format']}, markers={cp['markers']})")
        for wf in res["watermark_findings"][:10]:
            print(f"  [L2-UNICODE] L{wf.get('line')}:C{wf.get('column')} {wf.get('codepoint')} ({wf.get('name')})")
        for af in res["ai_signature_findings"][:10]:
            print(f"  [L3-AUDIT] [{af.get('severity', 'info')}] {af.get('message', '')}")
        if out_written:
            print(f"[SUCCESS] Wrote cleaned output -> {out_written}")
        elif args.clean:
            print(res["cleaned_text"])

    if args.strict and not args.clean and res["total_findings"] > 0:
        return 1
    return 0


def humanise_command(args: argparse.Namespace) -> int:
    """ScribeMind UK-English De-AI / Anti-Slop Humaniser & Layer 2 Unicode cleaner (clarity only)."""
    as_json = _as_json(args)
    text, src_label = _read_text_input(args.input, args.text, label="text")
    min_words = int(getattr(args, "min_words", 60) or 60)
    res = _run_watermark_and_humaniser(text, clean=bool(args.clean), locale=args.locale, min_words=min_words)
    res["source"] = src_label

    emit_text = res["humanised_text"] if args.apply_rewrites else (res["cleaned_text"] if args.clean else res["criticmarkup_text"])
    out_written = None
    if args.output:
        out_written = _write_text_file(args.output, emit_text)
    elif args.in_place and args.input and args.input != "-":
        out_written = _write_text_file(args.input, emit_text)
    res["output"] = out_written

    if as_json:
        _emit_json(res)
    else:
        print(
            f"ScribeMind Humaniser [{args.locale}] ({src_label}): "
            f"unicode_hygiene={res['watermark_count']}, ai_signatures={res['ai_signature_count']}, "
            f"rewrites={res['rewrite_count']}"
        )
        print(f"  Baseline: {res['temporal_validity_notice']}")
        print(f"  Scope: {res['watermark_non_evasion_disclaimer']}")
        if out_written:
            print(f"[SUCCESS] Wrote humanised output -> {out_written}")
        elif args.clean or args.apply_rewrites:
            print(emit_text)
        else:
            for rw in res["rewrites"][:15]:
                print(f"  • {rw['criticmarkup']} ({rw['category']})")

    if args.strict and not args.clean and res["total_findings"] > 0:
        return 1
    return 0


# ==============================================================================
# 14. `lint` (Orthograph -> readability_linter, grammar, writing_quality)
# ==============================================================================

def lint_command(args: argparse.Namespace) -> int:
    """Orthograph: spelling, grammar, readability, and writing quality audit (default en-GB)."""
    from multi_writer.analysis.grammar import OfflineGrammarChecker
    from multi_writer.analysis.readability_linter import ReadabilityStyleLinter
    from multi_writer.analysis.writing_quality import WritingQualityEngine

    as_json = _as_json(args)
    text, src_label = _read_text_input(args.input, args.text, label="text")
    locale = args.locale or DEFAULT_ENGLISH_LOCALE
    profile = args.profile or locale

    readability = ReadabilityStyleLinter(default_spelling=locale).analyze_text(text, spelling_standard=locale)
    grammar_checker = OfflineGrammarChecker(offline_only=True, language=locale)
    try:
        grammar_report = grammar_checker.generate_manuscript_report(text)
    finally:
        grammar_checker.close()

    wq_report = WritingQualityEngine().audit_document(
        text,
        style_profile=profile,
        document_title=os.path.basename(src_label) if src_label != "<inline>" else "Document",
    )

    issue_total = len(wq_report.get("issues") or [])
    payload = {
        "ok": True if (not args.strict or issue_total == 0) else False,
        "source": src_label,
        "locale": locale,
        "style_profile": wq_report.get("style_profile", profile),
        "score": wq_report.get("score"),
        "grade": wq_report.get("grade"),
        "readability": {
            "word_count": readability.get("word_count"),
            "sentence_count": readability.get("sentence_count"),
            "paragraph_count": readability.get("paragraph_count"),
            "avg_sentence_length": readability.get("avg_sentence_length"),
            "flesch_reading_ease": readability.get("flesch_reading_ease"),
            "flesch_kincaid_grade": readability.get("flesch_kincaid_grade"),
            "gunning_fog": readability.get("gunning_fog"),
            "spelling_standard": readability.get("spelling_standard"),
            "total_highlights": readability.get("total_highlights"),
            "category_counts": readability.get("category_counts"),
        },
        "grammar": {
            "clarity_score": grammar_report.get("clarity_score"),
            "total_issues": grammar_report.get("total_issues"),
            "passive_voice_count": grammar_report.get("passive_voice_count"),
            "weasel_word_count": grammar_report.get("weasel_word_count"),
            "wordiness_count": grammar_report.get("wordiness_count"),
            "cliche_count": grammar_report.get("cliche_count"),
            "category_breakdown": grammar_report.get("category_breakdown"),
        },
        "issue_counts": wq_report.get("issue_counts"),
        "issues": wq_report.get("issues"),
        "summary": wq_report.get("summary"),
    }
    if as_json:
        _emit_json(payload)
    else:
        r = payload["readability"]
        print(
            f"Orthograph [{locale} / {payload['style_profile']}] ({src_label}): "
            f"score={payload['score']} ({payload['grade']}) | words={r['word_count']} | "
            f"FRE={r['flesch_reading_ease']} | FK={r['flesch_kincaid_grade']} | issues={issue_total}"
        )
        for iss in (payload["issues"] or [])[:15]:
            print(f"  - [{iss.get('severity', 'info')}] L{iss.get('line', '?')} {iss.get('category', '')}: {iss.get('message', '')}")

    if args.strict and issue_total > 0:
        return 1
    return 0


# ==============================================================================
# 15. `privacy` (SentinelScan -> multi_writer.core.vault_privacy)
# ==============================================================================

def privacy_command(args: argparse.Namespace) -> int:
    """SentinelScan: privacy, PHI, PII, and secret preflight scanner."""
    from multi_writer.core.vault_privacy import PrivacyPreflightScanner

    as_json = _as_json(args)
    scanner = PrivacyPreflightScanner()
    include_phishing = bool(args.include_phishing)

    if args.text is not None:
        report = scanner.scan_text(args.text, source="<inline>", include_phishing=include_phishing)
    elif args.target:
        if os.path.isdir(args.target):
            report = scanner.scan_project(args.target, include_phishing=include_phishing)
        elif os.path.isfile(args.target):
            report = scanner.scan_file(args.target, include_phishing=include_phishing)
        else:
            return _emit_error(f"Target path not found: {args.target}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)
    elif not sys.stdin.isatty():
        report = scanner.scan_text(sys.stdin.read(), source="<stdin>", include_phishing=include_phishing)
    else:
        raise ValueError("Provide a file/directory target or --text for privacy scan.")

    blocked = int(report.get("blocked_count", 0))
    total = int(report.get("finding_count", 0))
    passed = (blocked == 0) and (not args.strict or total == 0)
    payload = {"ok": passed, **report}

    if as_json:
        _emit_json(payload)
    else:
        print(PrivacyPreflightScanner.format_report(report))

    return 0 if passed else 1


# ==============================================================================
# 16. `phishing-scan` (SentinelScan -> multi_writer.core.vault_privacy)
# ==============================================================================

def phishing_scan_command(args: argparse.Namespace) -> int:
    """SentinelScan: URL, link, and document scam/phishing homograph scanner."""
    from multi_writer.core.vault_privacy import scan_phishing_and_scam_links

    as_json = _as_json(args)
    findings: List[Dict[str, Any]] = []
    files_scanned = 0

    if args.url is not None or args.text is not None:
        raw_text = "\n".join(x for x in (args.url, args.text) if x is not None)
        for item in scan_phishing_and_scam_links(raw_text):
            entry = dict(item)
            entry.setdefault("source", "<inline>")
            findings.append(entry)
        files_scanned = 1
    elif args.target:
        if os.path.isfile(args.target):
            with open(args.target, "r", encoding="utf-8", errors="replace") as fh:
                content = fh.read(5 * 1024 * 1024)
            for item in scan_phishing_and_scam_links(content):
                entry = dict(item)
                entry["source"] = os.path.abspath(args.target)
                findings.append(entry)
            files_scanned = 1
        elif os.path.isdir(args.target):
            for root, dirs, files in os.walk(args.target):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "node_modules")]
                for fname in sorted(files):
                    if fname.startswith("."):
                        continue
                    fpath = os.path.join(root, fname)
                    try:
                        if os.path.getsize(fpath) > 5 * 1024 * 1024:
                            continue
                        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                            content = fh.read()
                    except OSError:
                        continue
                    files_scanned += 1
                    for item in scan_phishing_and_scam_links(content):
                        entry = dict(item)
                        entry["source"] = os.path.abspath(fpath)
                        findings.append(entry)
        else:
            return _emit_error(f"Target path not found: {args.target}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)
    elif not sys.stdin.isatty():
        for item in scan_phishing_and_scam_links(sys.stdin.read()):
            entry = dict(item)
            entry.setdefault("source", "<stdin>")
            findings.append(entry)
        files_scanned = 1
    else:
        raise ValueError("Provide a file/directory target, --url, or --text.")

    status = "CLEAN" if not findings else "ALERT"
    passed = (not args.strict) or (len(findings) == 0)
    payload = {
        "ok": passed,
        "status": status,
        "files_scanned": files_scanned,
        "finding_count": len(findings),
        "findings": findings,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"SentinelScan Phishing Audit: status={status} | files={files_scanned} | findings={len(findings)}")
        for f in findings:
            print(f"  [{f.get('severity', 'HIGH')}] {f.get('category')} ({f.get('url', '')}): {f.get('reason', '')}")
    return 0 if passed else 1


# ==============================================================================
# 17. `gate` (KeystoneLock -> multi_writer.core.vault_privacy.ProjectPasswordGate)
# ==============================================================================

def gate_command(args: argparse.Namespace) -> int:
    """KeystoneLock: passphrase gating (status, enable, unlock, lock, disable)."""
    from multi_writer.core.vault_privacy import ProjectPasswordGate, ProjectVault, VaultError

    as_json = _as_json(args)
    action = getattr(args, "gate_action", None)
    if not os.path.isdir(args.project_dir):
        return _emit_error(f"Project directory not found: {args.project_dir}", as_json=as_json, code="DIR_NOT_FOUND", exit_code=1)

    try:
        if action == "status":
            res = ProjectPasswordGate.get_gate_status(args.project_dir)
            payload = {"ok": True, "project_dir": os.path.abspath(args.project_dir), **res}
        elif action == "enable":
            pw = _resolve_password(args, required=True)
            iters = int(args.iterations) if args.iterations is not None else ProjectVault.PBKDF2_ITERATIONS
            res = ProjectPasswordGate.enable_gate(
                args.project_dir,
                pw,
                encrypt_at_rest=bool(args.encrypt_at_rest),
                idle_autolock_minutes=int(args.idle_autolock),
                iterations=iters,
            )
            payload = {"ok": True, "action": "enable", **res}
        elif action == "unlock":
            pw = _resolve_password(args, required=True)
            res = ProjectPasswordGate.verify_and_unlock(args.project_dir, pw)
            payload = {"ok": True, "action": "unlock", **res}
        elif action == "lock":
            pw = _resolve_password(args, required=False)
            res = ProjectPasswordGate.lock_gate(args.project_dir, password=pw)
            payload = {"ok": True, "action": "lock", **res}
        elif action == "disable":
            pw = _resolve_password(args, required=True)
            res = ProjectPasswordGate.disable_gate(args.project_dir, pw)
            payload = {"ok": True, "action": "disable", **res}
        else:
            return _emit_error(f"Unknown gate action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)
    except (VaultError, ValueError, OSError) as exc:
        return _emit_error(str(exc), as_json=as_json, code="CIPHERGATE_ERROR", exit_code=1)

    if as_json:
        _emit_json(payload)
    else:
        print(f"KeystoneLock [{action}] {args.project_dir}: {json.dumps(res, sort_keys=True, default=str)}")
    return 0


# ==============================================================================
# 18. `vault` (KeystoneLock -> VaultV2 MWVAULT2 AEAD + transparent v1 compatibility)
# ==============================================================================

def vault_command(args: argparse.Namespace) -> int:
    """KeystoneLock Vault: seal (v2 AEAD / v1), unseal (v1+v2), and inspect encrypted vaults."""
    from multi_writer.core.vault_privacy import ProjectVault, VaultError
    from multi_writer.security.vault_v2 import VaultV2

    as_json = _as_json(args)
    action = getattr(args, "vault_action", None)

    try:
        if action == "seal":
            if not os.path.exists(args.source):
                raise FileNotFoundError(f"Vault source path not found: {args.source}")
            pw = _resolve_password(args, required=True)
            use_v2_flag = bool(getattr(args, "v2", False))
            explicit_version = getattr(args, "version", None)
            if use_v2_flag and explicit_version == 1:
                raise ValueError("Conflicting options: --v2 cannot be combined with --version 1.")
            vault_ver = 2 if (use_v2_flag or explicit_version is None) else int(explicit_version)
            cipher = getattr(args, "cipher", "auto") or "auto"
            kdf = getattr(args, "kdf", "pbkdf2") or "pbkdf2"
            aad_raw = getattr(args, "aad", None)
            aad_bytes = str(aad_raw).encode("utf-8") if aad_raw is not None else b""

            if vault_ver == 2:
                iters = int(args.iterations) if args.iterations is not None else VaultV2.PBKDF2_ITERATIONS
                res = VaultV2.encrypt_path(
                    args.source,
                    args.output,
                    pw,
                    cipher=cipher,
                    kdf=kdf,
                    iterations=iters,
                    associated_data=aad_bytes,
                )
            else:
                if aad_bytes:
                    raise ValueError("--aad is only supported with Vault v2 (--v2 / --version 2).")
                if kdf != "pbkdf2":
                    raise ValueError("--kdf scrypt is only supported with Vault v2 (--v2 / --version 2).")
                if cipher != "auto":
                    raise ValueError("--cipher selection is only supported with Vault v2 (--v2 / --version 2).")
                iters = int(args.iterations) if args.iterations is not None else ProjectVault.PBKDF2_ITERATIONS
                res = ProjectVault.encrypt_path(args.source, args.output, pw, iterations=iters)

            payload = {
                "ok": True,
                "action": "seal",
                "vault_version": vault_ver,
                "output": os.path.abspath(args.output),
                **res,
            }
        elif action == "unseal":
            if not os.path.isfile(args.vault_path):
                raise FileNotFoundError(f"Vault file not found: {args.vault_path}")
            pw = _resolve_password(args, required=True)
            aad_raw = getattr(args, "aad", None)
            aad_bytes = str(aad_raw).encode("utf-8") if aad_raw is not None else b""
            res = VaultV2.decrypt_path(args.vault_path, args.output, pw, associated_data=aad_bytes)
            payload = {"ok": True, "action": "unseal", "output": os.path.abspath(args.output), **res}
        elif action == "inspect":
            if not os.path.isfile(args.vault_path):
                raise FileNotFoundError(f"Vault file not found: {args.vault_path}")
            with open(args.vault_path, "rb") as fh:
                hdr = VaultV2.inspect_header(fh.read())
            payload = {"ok": True, "action": "inspect", "vault_path": os.path.abspath(args.vault_path), "header": hdr}
        else:
            return _emit_error(f"Unknown vault action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)
    except (VaultError, ValueError, OSError) as exc:
        return _emit_error(str(exc), as_json=as_json, code="VAULT_ERROR", exit_code=1)

    if as_json:
        _emit_json(payload)
    else:
        print(f"[SUCCESS] KeystoneLock Vault [{action}]: {json.dumps(payload, sort_keys=True, default=str)}")
    return 0


# ==============================================================================
# 19. `collab` (MirrorLink -> multi_writer.core.collab_merge)
# ==============================================================================

def collab_command(args: argparse.Namespace) -> int:
    """MirrorLink: 3-way paragraph merge and .mwreview bundle packing/verification."""
    from multi_writer.core import collab_merge as cm

    as_json = _as_json(args)
    action = getattr(args, "collab_action", None)

    try:
        if action == "merge":
            base_text, _ = _read_text_input(args.base, None, allow_stdin=False, label="base")
            local_text, _ = _read_text_input(args.local, None, allow_stdin=False, label="local")
            remote_text, _ = _read_text_input(args.remote, None, allow_stdin=False, label="remote")
            mr = cm.three_way_merge_markdown(
                base_text,
                local_text,
                remote_text,
                local_label=args.local_label,
                remote_label=args.remote_label,
            )
            res_dict = mr.to_dict()
            out_written = _write_text_file(args.output, res_dict["merged_text"]) if args.output else None
            ok = (not args.strict) or (not res_dict["has_conflicts"])
            payload = {"ok": ok, "output": out_written, **res_dict}
            if as_json:
                _emit_json(payload)
            else:
                print(
                    f"MirrorLink 3-Way Merge: conflicts={res_dict['conflict_count']} | "
                    f"auto_local={res_dict['auto_merged_local']} | auto_remote={res_dict['auto_merged_remote']}"
                )
                if out_written:
                    print(f"[SUCCESS] Wrote merged document -> {out_written}")
                else:
                    print(res_dict["merged_text"])
            return 0 if ok else 1

        if action == "pack-review":
            manuscript_md, _ = _read_text_input(args.input, None, allow_stdin=False, label="manuscript")
            comments = []
            if args.comments:
                with open(args.comments, "r", encoding="utf-8") as fh:
                    comments = json.load(fh)
            tracked = []
            if args.tracked_changes:
                with open(args.tracked_changes, "r", encoding="utf-8") as fh:
                    tracked = json.load(fh)
            pw = _resolve_password(args, required=False)
            kwargs: Dict[str, Any] = {}
            if args.iterations is not None:
                kwargs["iterations"] = int(args.iterations)
            res = cm.export_review_bundle(
                manuscript_md,
                comments,
                tracked,
                args.reviewer,
                args.output,
                password=pw,
                **kwargs,
            )
            payload = {"ok": True, **res}
            if as_json:
                _emit_json(payload)
            else:
                print(f"[SUCCESS] Packed .mwreview bundle -> {res['out_path']} (encrypted={res['encrypted']})")
            return 0

        if action == "verify-review":
            if not os.path.isfile(args.bundle):
                raise FileNotFoundError(f"Review bundle not found: {args.bundle}")
            pw = _resolve_password(args, required=False)
            res = cm.verify_review_bundle(args.bundle, password=pw)
            payload = {"ok": bool(res.get("verified")), **res}
            if as_json:
                _emit_json(payload)
            else:
                print(
                    f"[VERIFIED] .mwreview bundle by {res.get('reviewer')} "
                    f"(encrypted={res.get('encrypted')}, comments={len(res.get('comments') or [])}, "
                    f"tracked_changes={len(res.get('tracked_changes') or [])})"
                )
            return 0 if payload["ok"] else 1

        return _emit_error(f"Unknown collab action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)
    except (cm.ReviewBundleError, ValueError, OSError) as exc:
        return _emit_error(str(exc), as_json=as_json, code=getattr(exc, "error_code", "COLLAB_ERROR"), exit_code=1)


# ==============================================================================
# 20. `cite` (alias `bibtex`) (BiblioDesk -> multi_writer.references.manager)
# ==============================================================================

def _load_references_into_manager(paths: Sequence[str], *, clean_mendeley: bool = False) -> Any:
    from multi_writer.references.manager import ReferenceManager

    mgr = ReferenceManager()
    for p in paths:
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Bibliography file not found: {p}")
        low = p.lower()
        if clean_mendeley and low.endswith(".bib"):
            mgr.import_mendeley_bibtex(p)
        elif low.endswith(".ris"):
            mgr.import_ris(p)
        elif low.endswith(".json"):
            mgr.import_csl_json(p)
        elif low.endswith(".bib"):
            mgr.import_bibtex(p)
        else:
            mgr.import_auto(p)
    return mgr


def cite_command(args: argparse.Namespace) -> int:
    """BiblioDesk: parse, deduplicate, and format .bib/.ris in 7 academic styles."""
    as_json = _as_json(args)
    action = getattr(args, "cite_action", None)

    if action == "parse":
        mgr = _load_references_into_manager([args.input], clean_mendeley=bool(args.clean_mendeley))
        items = [it.to_dict() for it in mgr.all_items()]
        payload = {"ok": True, "count": len(items), "references": items}
        if as_json:
            _emit_json(payload)
        else:
            print(f"BiblioDesk parsed {len(items)} reference(s) from {args.input}:")
            for it in items:
                print(f"  - @{it['citekey']} ({it.get('year', 'n.d.')}) {it.get('title', '')}")
        return 0

    if action in ("deduplicate", "dedup"):
        mgr = _load_references_into_manager(args.inputs, clean_mendeley=bool(args.clean_mendeley))
        before_count = len(mgr.all_items())
        clusters = mgr.find_duplicates(title_threshold=float(args.threshold))
        merged_count = 0
        if args.merge or args.output:
            for cl in clusters:
                primary = cl.get("primary_key")
                dupes = list(cl.get("duplicate_keys") or [])
                if primary and dupes:
                    mgr.merge_duplicates(primary, dupes)
                    merged_count += len(dupes)
        out_written = None
        if args.output:
            abs_out = os.path.abspath(args.output)
            parent = os.path.dirname(abs_out)
            if parent:
                os.makedirs(parent, exist_ok=True)
            if abs_out.lower().endswith(".ris"):
                mgr.export_ris(output_path=abs_out)
            elif abs_out.lower().endswith(".json"):
                mgr.export_csl_json(output_path=abs_out)
            else:
                mgr.export_bibtex(abs_out)
            out_written = abs_out

        payload = {
            "ok": True,
            "before_count": before_count,
            "after_count": len(mgr.all_items()),
            "duplicate_clusters": clusters,
            "cluster_count": len(clusters),
            "merged_count": merged_count,
            "output": out_written,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(
                f"BiblioDesk Deduplicate: {before_count} -> {payload['after_count']} refs "
                f"({len(clusters)} duplicate cluster(s), merged={merged_count})"
            )
            if out_written:
                print(f"[SUCCESS] Wrote deduplicated library -> {out_written}")
        return 0

    if action == "format":
        mgr = _load_references_into_manager([args.input], clean_mendeley=bool(args.clean_mendeley))
        keys = list(args.keys) if args.keys else [it.citekey for it in mgr.all_items()]
        bibliography = mgr.generate_bibliography(keys, style=args.style)
        in_text = {k: mgr.format_citation(k, style=args.style, citation_order=keys) for k in keys}
        out_written = _write_text_file(args.output, bibliography) if args.output else None
        payload = {
            "ok": True,
            "style": args.style,
            "count": len(keys),
            "citekeys": keys,
            "in_text": in_text,
            "bibliography": bibliography,
            "output": out_written,
        }
        if as_json:
            _emit_json(payload)
        elif out_written:
            print(f"[SUCCESS] Formatted {len(keys)} reference(s) ({args.style.upper()}) -> {out_written}")
        else:
            if args.in_text:
                for k, c in in_text.items():
                    print(f"{k}: {c}")
                print("-" * 40)
            print(bibliography)
        return 0

    return _emit_error(f"Unknown cite action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 21. `omml` (Bidirectional LaTeX <-> OMML <m:eqArr> -> omml_converter)
# ==============================================================================

def omml_command(args: argparse.Namespace) -> int:
    """Bidirectional LaTeX <-> Word OMML conversion including multiline <m:eqArr>."""
    from multiwriter.docx_engine.omml_converter import latex_to_omml_xml, omml_to_latex

    as_json = _as_json(args)
    action = getattr(args, "omml_action", None)

    if action == "to-omml":
        if args.input:
            latex_src, _ = _read_text_input(args.input, None, allow_stdin=False, label="LaTeX equation")
        elif args.expr is not None:
            latex_src = args.expr
        elif not sys.stdin.isatty():
            latex_src = sys.stdin.read()
        else:
            raise ValueError("Provide a LaTeX equation string or --input file.")
        if not latex_src.strip():
            raise ValueError("LaTeX equation input is empty.")
        display_mode = not bool(args.inline)
        omml_xml = latex_to_omml_xml(latex_src, display=display_mode)
        out_written = _write_text_file(args.output, omml_xml) if args.output else None
        payload = {
            "ok": True,
            "direction": "to-omml",
            "display": display_mode,
            "has_eqarr": "<m:eqArr" in omml_xml,
            "omml_xml": omml_xml,
            "output": out_written,
        }
        if as_json:
            _emit_json(payload)
        elif out_written:
            print(f"[SUCCESS] Converted LaTeX -> OMML XML -> {out_written}")
        else:
            print(omml_xml)
        return 0

    if action == "to-latex":
        if args.input:
            xml_src, _ = _read_text_input(args.input, None, allow_stdin=False, label="OMML XML")
        elif args.xml is not None:
            if os.path.isfile(args.xml):
                xml_src, _ = _read_text_input(args.xml, None, allow_stdin=False, label="OMML XML")
            else:
                xml_src = args.xml
        elif not sys.stdin.isatty():
            xml_src = sys.stdin.read()
        else:
            raise ValueError("Provide OMML XML string or --input file.")
        if not xml_src.strip():
            raise ValueError("OMML XML input is empty.")
        latex_out = omml_to_latex(xml_src)
        out_written = _write_text_file(args.output, latex_out) if args.output else None
        payload = {
            "ok": True,
            "direction": "to-latex",
            "has_eqarr": "<m:eqArr" in xml_src,
            "latex": latex_out,
            "output": out_written,
        }
        if as_json:
            _emit_json(payload)
        elif out_written:
            print(f"[SUCCESS] Converted OMML XML -> LaTeX -> {out_written}")
        else:
            print(latex_out)
        return 0

    return _emit_error(f"Unknown omml action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 22. `typography` (SIL OFL Fonts & 14-Category 509-Symbol Catalog)
# ==============================================================================

def typography_command(args: argparse.Namespace) -> int:
    """List commercial-safe SIL OFL fonts (incl. Hebrew/Rashi/Ktav) and 14-category symbol catalog."""
    from multi_writer.core import typography_symbols as ts

    as_json = _as_json(args)
    action = getattr(args, "typography_action", None)

    if action == "fonts":
        entries = list(ts.SIL_OFL_FONT_CATALOG)
        if args.category:
            cat_low = args.category.strip().lower()
            entries = [e for e in entries if e.category.lower() == cat_low]
        if args.search:
            q = args.search.strip().lower()
            entries = [
                e for e in entries
                if q in e.family.lower() or q in e.metric_equivalent.lower() or q in e.category.lower()
            ]
        bundled_hebrew = ts.get_bundled_hebrew_font_paths()
        serialized = [e.to_dict() for e in entries]
        payload = {
            "ok": True,
            "count": len(serialized),
            "fonts": serialized,
            "bundled_hebrew_fonts": bundled_hebrew,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"Commercial-Safe SIL OFL / Apache-2.0 Font Catalog ({len(serialized)}):")
            for f in serialized:
                print(f"  - {f['family']:<26} [{f['category']:<9}] {f['license']:<12} (eq: {f['metric_equivalent']})")
        return 0

    if action == "categories":
        cats = list(ts.SYMBOL_CATEGORIES)
        counts = {c: sum(1 for s in ts.SYMBOL_CATALOG if s.category == c) for c in cats}
        payload = {
            "ok": True,
            "category_count": len(cats),
            "total_symbols": len(ts.SYMBOL_CATALOG),
            "categories": [{"name": c, "count": counts[c]} for c in cats],
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"Symbol Categories ({len(cats)}, {len(ts.SYMBOL_CATALOG)} total symbols):")
            for c in cats:
                print(f"  - {c:<42} ({counts[c]})")
        return 0

    if action in ("symbols", "search"):
        matches = ts.search_symbols(query=args.query or "", category=args.category)
        if args.limit is not None and args.limit > 0:
            matches = matches[: int(args.limit)]
        serialized = [
            {
                "symbol": s.symbol,
                "name": s.name,
                "category": s.category,
                "latex": s.latex,
                "codepoint": s.unicode_hex or (f"U+{ord(s.symbol[0]):04X}" if s.symbol else ""),
                "formatted": ts.format_symbol_for_editor(s, mode=args.mode),
            }
            for s in matches
        ]
        payload = {
            "ok": True,
            "query": args.query or "",
            "category": args.category,
            "count": len(serialized),
            "symbols": serialized,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"Symbols matching '{args.query or '*'}' ({len(serialized)}):")
            for item in serialized:
                print(f"  {item['symbol']}  {item['codepoint']:<8} {item['name']:<32} {item['latex']:<20} [{item['category']}]")
        return 0

    return _emit_error(f"Unknown typography action: {action}", as_json=as_json, code="INVALID_ACTION", exit_code=2)


# ==============================================================================
# 23. `slides`, `screenplay`, `epub`, `doctor`
# ==============================================================================

def slides_command(args: argparse.Namespace) -> int:
    """PodiumStage: convert Markdown slide decks into native .pptx presentations."""
    from multi_writer.export.pptx_export import PptxExporter

    as_json = _as_json(args)
    md_text, src_label = _read_text_input(args.input, args.text, label="Markdown slides")
    if not md_text.strip():
        raise ValueError("Markdown slide input is empty.")

    slides = PptxExporter.markdown_to_slides(md_text)
    abs_out = os.path.abspath(args.output)
    parent = os.path.dirname(abs_out)
    if parent:
        os.makedirs(parent, exist_ok=True)
    out_path = PptxExporter.export_markdown_to_pptx(
        md_text,
        abs_out,
        title=args.title,
        author=args.author,
        theme=args.theme,
        base_dir=args.base_dir,
        aspect=args.aspect,
    )
    resolved_theme, _ = PptxExporter.resolve_theme(args.theme)
    payload = {
        "ok": True,
        "source": src_label,
        "output": os.path.abspath(out_path),
        "bytes": os.path.getsize(out_path),
        "slide_count": len(slides),
        "theme": resolved_theme,
        "aspect": args.aspect,
        "title": args.title,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"[SUCCESS] Exported {len(slides)} slide(s) ({resolved_theme}, {args.aspect}) -> {payload['output']}")
    return 0


def screenplay_command(args: argparse.Namespace) -> int:
    """CueSheet: parse Fountain screenplays and render HTML or PDF previews."""
    from multi_writer.export.epub_fountain import FountainExporter, FountainParser

    as_json = _as_json(args)
    text, src_label = _read_text_input(args.input, args.text, label="Fountain screenplay")
    if not text.strip():
        raise ValueError("Fountain screenplay input is empty.")

    doc = FountainParser.parse(text)
    est_pages = FountainExporter.estimate_page_count(doc, include_title_page=not bool(args.no_title_page))

    mode = args.format
    if mode == "auto":
        if args.output and args.output.lower().endswith(".pdf"):
            mode = "pdf"
        elif args.output and args.output.lower().endswith((".html", ".htm")):
            mode = "html"
        else:
            mode = "parse"

    out_written = None
    html_preview = None
    pdf_bytes_len = None

    if mode == "html":
        html_preview = FountainExporter.export_html(doc, dark=bool(args.dark), include_notes=bool(args.include_notes))
        if args.output:
            out_written = _write_text_file(args.output, html_preview)
    elif mode == "pdf":
        if args.output:
            abs_out = os.path.abspath(args.output)
            parent = os.path.dirname(abs_out)
            if parent:
                os.makedirs(parent, exist_ok=True)
            FountainExporter.export_screenplay_pdf(doc, abs_out, include_title_page=not bool(args.no_title_page))
            out_written = abs_out
            pdf_bytes_len = os.path.getsize(abs_out)
        else:
            pdf_bytes = FountainExporter.build_screenplay_pdf_bytes(doc, include_title_page=not bool(args.no_title_page))
            pdf_bytes_len = len(pdf_bytes)

    elements = [
        {"type": el.type, "text": el.text, "scene_number": el.scene_number, "dual": el.dual}
        for el in doc.elements
    ]
    payload = {
        "ok": True,
        "source": src_label,
        "format": mode,
        "title_page": dict(doc.title_page),
        "element_count": len(elements),
        "estimated_pages": est_pages,
        "elements": elements,
        "output": out_written,
        "pdf_bytes": pdf_bytes_len,
        "html": html_preview,
    }
    if as_json:
        _emit_json(payload)
    elif mode == "html" and not out_written and html_preview is not None:
        print(html_preview)
    elif out_written:
        print(f"[SUCCESS] CueSheet exported {mode.upper()} ({est_pages} est. pp) -> {out_written}")
    else:
        print(
            f"CueSheet Fountain Parse ({src_label}): title={doc.title_page.get('title', 'Untitled')!r}, "
            f"elements={len(elements)}, estimated_pages={est_pages}"
        )
    return 0


def epub_command(args: argparse.Namespace) -> int:
    """Bookwright: export Markdown manuscripts to validated EPUB 3 books."""
    from multi_writer.export.epub_fountain import Epub3Exporter

    as_json = _as_json(args)
    md_text, src_label = _read_text_input(args.input, args.text, label="book manuscript")
    if not md_text.strip():
        raise ValueError("EPUB manuscript input is empty.")

    abs_out = os.path.abspath(args.output)
    parent = os.path.dirname(abs_out)
    if parent:
        os.makedirs(parent, exist_ok=True)

    out_path = Epub3Exporter.export_epub(
        md_text,
        abs_out,
        title=args.title,
        subtitle=args.subtitle,
        author=args.author,
        language=args.language,
        publisher=args.publisher,
        description=args.description,
        style=args.style,
        drop_caps=not bool(args.no_drop_caps),
        scene_break=args.scene_break,
        cover_png=args.cover,
    )
    payload = {
        "ok": True,
        "source": src_label,
        "output": os.path.abspath(out_path),
        "bytes": os.path.getsize(out_path),
        "title": args.title,
        "author": args.author,
        "language": args.language,
        "style": args.style,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"[SUCCESS] Bookwright exported EPUB 3 ({payload['bytes']:,} bytes) -> {payload['output']}")
    return 0


def typst_command(args: argparse.Namespace) -> int:
    """Convert Markdown academic prose into clean Typst (.typ) source code."""
    from multi_writer.ops.bootstrap import markdown_to_typst

    as_json = _as_json(args)
    try:
        md_text, src_label = _read_text_input(
            getattr(args, "input", None),
            getattr(args, "text", None),
            label="Markdown input",
        )
        typst_src = markdown_to_typst(
            md_text,
            title=getattr(args, "title", None),
            author=getattr(args, "author", None),
            bibliography=getattr(args, "bibliography", None),
        )
        out_path = getattr(args, "output", None)
        written_path: Optional[str] = None
        if out_path:
            written_path = _write_text_file(out_path, typst_src)
    except (ValueError, OSError) as exc:
        return _emit_error(str(exc), as_json=as_json, code="TYPST_ERROR", exit_code=1)

    payload: Dict[str, Any] = {
        "ok": True,
        "source": src_label,
        "output": written_path,
        "bytes": len(typst_src.encode("utf-8")),
        "lines": len(typst_src.splitlines()),
        "typst": typst_src,
    }
    if as_json:
        _emit_json(payload)
    elif written_path:
        print(f"[SUCCESS] Converted Markdown -> Typst ({payload['bytes']:,} bytes) -> {written_path}")
    else:
        print(typst_src, end="")
    return 0


def scriv_command(args: argparse.Namespace) -> int:
    """BookSpine: import or export Scrivener 2/3 `.scriv` bundles and direct `.scrivx` manifests."""
    import tempfile

    from multi_writer.core.project import MultiWriterProject
    from multi_writer.core.scrivener_io import ScrivenerExporter, ScrivenerImporter
    from multi_writer.core.universal_import import import_any_input

    as_json = _as_json(args)
    action = getattr(args, "scriv_action", None)
    if action == "import":
        abs_in = os.path.abspath(args.input)
        doc = import_any_input(abs_in)
        if doc.detected_format != "scrivener":
            raise ValueError(
                f"Expected a Scrivener .scriv bundle or .scrivx manifest, got format {doc.detected_format!r}: {abs_in}"
            )
        out_md: Optional[str] = None
        if getattr(args, "output", None):
            out_md = _write_text_file(args.output, doc.markdown)

        out_docx: Optional[str] = None
        if getattr(args, "docx", None):
            from multiwriter.docx_engine.builder import DocxBuilder

            abs_docx = os.path.abspath(args.docx)
            parent = os.path.dirname(abs_docx)
            if parent:
                os.makedirs(parent, exist_ok=True)
            builder = DocxBuilder(title=doc.title or "Imported Scrivener Project")
            try:
                if doc.sections:
                    for sec in doc.sections:
                        stitle = str(sec.get("title") or "").strip()
                        scontent = str(sec.get("content") or "").strip()
                        if stitle:
                            builder.add_heading(stitle, level=1)
                        for para in re.split(r"\n\s*\n", scontent):
                            cleaned = para.strip()
                            if cleaned:
                                builder.add_paragraph(cleaned)
                else:
                    for para in re.split(r"\n\s*\n", doc.markdown):
                        cleaned = para.strip()
                        if cleaned:
                            builder.add_paragraph(cleaned)
                builder.save(abs_docx)
            finally:
                builder.cleanup()
            out_docx = abs_docx

        project_summary: Optional[Dict[str, Any]] = None
        out_proj: Optional[str] = None
        if getattr(args, "project_dir", None):
            abs_proj = os.path.abspath(args.project_dir)
            os.makedirs(abs_proj, exist_ok=True)
            proj = MultiWriterProject(abs_proj)
            proj.initialize_new(title=doc.title or "Imported Scrivener Project", template="empty")
            try:
                project_summary = ScrivenerImporter.import_scriv(abs_in, proj)
            finally:
                proj.release_lock()
            out_proj = abs_proj

        payload: Dict[str, Any] = {
            "ok": True,
            "action": "import",
            "source": abs_in,
            "detected_format": doc.detected_format,
            "title": doc.title,
            "sections": len(doc.sections),
            "markdown_output": out_md,
            "docx_output": out_docx,
            "project_dir": out_proj,
            "project_summary": project_summary,
            "markdown": doc.markdown if (not out_md and not out_docx and not out_proj) else None,
        }
        if as_json:
            _emit_json(payload)
        elif not out_md and not out_docx and not out_proj:
            print(doc.markdown)
        else:
            targets = [p for p in (out_md, out_docx, out_proj) if p]
            print(f"[SUCCESS] BookSpine imported Scrivener ({len(doc.sections)} sections) -> {', '.join(targets)}")
        return 0

    if action == "to-overleaf":
        from multi_writer.core.scriv_overleaf import ScrivenerOverleafMapper

        abs_in = os.path.abspath(args.input)
        abs_out = os.path.abspath(args.output)
        rep = ScrivenerOverleafMapper.scriv_to_overleaf_zip(
            abs_in,
            abs_out,
            mode=getattr(args, "mode", "auto") or "auto",
            title=getattr(args, "title", None),
        )
        payload = {"ok": True, "action": "to-overleaf", **rep}
        if as_json:
            _emit_json(payload)
        else:
            print(
                f"[SUCCESS] BookSpine -> Overleaf ({rep['mode']}): {rep['chapters']} chapter(s), "
                f"{rep['scenes']} scene(s), {rep['frontmatter_items']} frontmatter, "
                f"{rep['appendix_items']} appendices -> {abs_out}"
            )
        return 0

    if action == "from-overleaf":
        from multi_writer.core.scriv_overleaf import ScrivenerOverleafMapper

        abs_in = os.path.abspath(args.input)
        out_raw = os.path.abspath(args.output)
        out_scriv = out_raw if out_raw.lower().endswith(".scriv") else f"{out_raw}.scriv"
        rep = ScrivenerOverleafMapper.overleaf_zip_to_scriv(
            abs_in,
            out_scriv,
            mode=getattr(args, "mode", "auto") or "auto",
            title=getattr(args, "title", None),
        )
        payload = {"ok": True, "action": "from-overleaf", **rep}
        if as_json:
            _emit_json(payload)
        else:
            print(
                f"[SUCCESS] Overleaf -> BookSpine ({rep['mode']}): {rep['chapters']} chapter(s), "
                f"{rep['scenes']} scene(s), {rep['latex_build_files']} LaTeX-Build files isolated -> {out_scriv}"
            )
        return 0

    if action == "export":
        abs_in = os.path.abspath(args.input)
        out_raw = os.path.abspath(args.output)
        out_scriv = out_raw if out_raw.lower().endswith(".scriv") else f"{out_raw}.scriv"
        parent = os.path.dirname(out_scriv)
        if parent:
            os.makedirs(parent, exist_ok=True)

        # Preserve full nested hierarchy when exporting directly from an Overleaf .zip or LaTeX folder
        is_overleaf_dir = os.path.isdir(abs_in) and os.path.isfile(os.path.join(abs_in, "main.tex"))
        is_overleaf_zip = False
        if os.path.isfile(abs_in) and abs_in.lower().endswith(".zip"):
            import zipfile as _zf

            try:
                with _zf.ZipFile(abs_in, "r") as zf_chk:
                    names_low = [i.filename.lower() for i in zf_chk.infolist() if not i.is_dir()]
                    is_overleaf_zip = any(n.endswith(".tex") for n in names_low) and not any(
                        n.endswith(".scrivx") for n in names_low
                    )
            except (_zf.BadZipFile, OSError) as exc:
                import logging as _log

                _log.getLogger(__name__).debug("Overleaf ZIP sniff skipped: %s", exc)

        if is_overleaf_dir or is_overleaf_zip:
            from multi_writer.core.scriv_overleaf import ScrivenerOverleafMapper

            rep = ScrivenerOverleafMapper.overleaf_zip_to_scriv(
                abs_in,
                out_scriv,
                mode=getattr(args, "mode", "auto") or "auto",
                title=getattr(args, "title", None),
            )
            payload = {"ok": True, "action": "export", **rep}
            if as_json:
                _emit_json(payload)
            else:
                print(
                    f"[SUCCESS] BookSpine exported Overleaf hierarchy ({rep['mode']}) -> {out_scriv} "
                    f"({rep['chapters']} chapters, {rep['scenes']} scenes)"
                )
            return 0

        if os.path.isdir(abs_in) and os.path.isfile(os.path.join(abs_in, "project.json")):
            proj = MultiWriterProject(abs_in)
            proj.load()
            try:
                summary = ScrivenerExporter.export_scriv(proj, out_scriv)
            finally:
                proj.release_lock()
        else:
            doc = import_any_input(abs_in)
            title = (getattr(args, "title", None) or doc.title or "Exported Manuscript").strip()
            with tempfile.TemporaryDirectory(prefix="mw_scriv_exp_") as tmp_proj:
                proj = MultiWriterProject(tmp_proj)
                proj.initialize_new(title=title, template="empty")
                try:
                    # Split Markdown headings (`#` / `##`) into distinct binder scenes for authentic Scrivener export
                    manuscript = proj.add_item("Manuscript", item_type="folder")
                    raw_md = doc.markdown.strip()
                    chunks = re.split(r"(?m)(?=^#{1,2}\s+)", raw_md)
                    added = 0
                    for idx, chunk in enumerate(chunks):
                        part = chunk.strip()
                        if not part:
                            continue
                        lines = part.splitlines()
                        m_hdr = re.match(r"^#{1,2}\s+(.+)$", lines[0])
                        if m_hdr:
                            stitle = m_hdr.group(1).strip()
                            sbody = "\n".join(lines[1:]).strip()
                        else:
                            stitle = title if idx == 0 else f"Section {idx + 1}"
                            sbody = part
                        item = proj.add_item(stitle, item_type="text", parent_id=manuscript.id)
                        proj.save_text(item.id, sbody)
                        added += 1
                    if added == 0:
                        item = proj.add_item(title, item_type="text", parent_id=manuscript.id)
                        proj.save_text(item.id, raw_md)
                    summary = ScrivenerExporter.export_scriv(proj, out_scriv)
                finally:
                    proj.release_lock()

        payload = {
            "ok": True,
            "action": "export",
            "source": abs_in,
            "output": out_scriv,
            "summary": summary,
        }
        if as_json:
            _emit_json(payload)
        else:
            print(f"[SUCCESS] BookSpine exported Scrivener 3 bundle -> {out_scriv}")
        return 0

    return _emit_error("Missing scriv subcommand (use `import` or `export`).", as_json=as_json, code="USAGE", exit_code=2)


def doctor_command(args: argparse.Namespace) -> int:
    """HealthBeacon Doctor: rootless & environment diagnostics, project repair, runtime guide, and Wave U bootstrapper."""
    as_json = _as_json(args)
    install_tex = getattr(args, "install_tex", None)
    setup_ai = getattr(args, "setup_ai", None)
    detect_rt = bool(getattr(args, "detect_runtimes", False))

    if install_tex is not None or setup_ai is not None or detect_rt:
        from multi_writer.ops.bootstrap import (
            BootstrapError,
            BootstrapOptInError,
            BootstrapVerificationError,
            RuntimeBootstrapper,
        )

        boot = RuntimeBootstrapper()
        confirm_dl = bool(getattr(args, "confirm_download", False))
        # Strict opt-in invariant: NEVER download unless --confirm-download is explicit (and --dry-run not set).
        eff_dry_run = bool(getattr(args, "dry_run", False)) or (not confirm_dl)
        platform_ovr = getattr(args, "platform", None)
        install_root = getattr(args, "install_root", None)
        expected_sha256 = getattr(args, "sha256", None)

        try:
            detected = boot.detect_runtimes(platform_name=platform_ovr)
            tex_plan = None
            ai_plan = None
            if install_tex is not None:
                tex_plan = boot.plan_tex_bootstrap(
                    engine=install_tex,
                    platform=platform_ovr,
                    install_root=install_root,
                    dry_run=eff_dry_run,
                    confirm_download=confirm_dl and not eff_dry_run,
                    expected_sha256=expected_sha256,
                )
            if setup_ai is not None:
                ai_plan = boot.plan_ai_bootstrap(
                    backend=setup_ai,
                    model=getattr(args, "model", None) or "smollm2:1.7b",
                    platform=platform_ovr,
                    install_root=install_root,
                    dry_run=eff_dry_run,
                    confirm_download=confirm_dl and not eff_dry_run,
                    expected_sha256=expected_sha256,
                )
        except BootstrapOptInError as exc:
            return _emit_error(str(exc), as_json=as_json, code="BOOTSTRAP_OPT_IN_REQUIRED", exit_code=1)
        except BootstrapVerificationError as exc:
            return _emit_error(str(exc), as_json=as_json, code="BOOTSTRAP_VERIFICATION_ERROR", exit_code=1)
        except (BootstrapError, ValueError, OSError) as exc:
            return _emit_error(str(exc), as_json=as_json, code="BOOTSTRAP_ERROR", exit_code=1)

        if tex_plan is not None and ai_plan is not None:
            payload: Dict[str, Any] = {
                "ok": True,
                "kind": "tex_and_ai",
                "mode": "dry_run" if eff_dry_run else "executed",
                "executed": not eff_dry_run,
                "dry_run_default": True,
                "confirm_download_required": True,
                "rootless": True,
                "tex_plan": tex_plan,
                "ai_plan": ai_plan,
                "detected_runtimes": detected,
            }
        elif tex_plan is not None:
            payload = dict(tex_plan)
            payload["detected_runtimes"] = detected
        elif ai_plan is not None:
            payload = dict(ai_plan)
            payload["detected_runtimes"] = detected
        else:
            payload = detected

        if as_json:
            _emit_json(payload)
        else:
            print(f"HealthBeacon Rootless Runtime Bootstrapper [mode={payload.get('mode', 'detect')}]")
            if tex_plan is not None:
                print(
                    f"  TeX/Typst : {tex_plan['display_name']} ({tex_plan['engine']}) -> "
                    f"{tex_plan['install_dir']} (~{tex_plan['disk_footprint_mb']} MB, dry_run={not tex_plan['executed']})"
                )
                for cmd in tex_plan.get("commands", []):
                    print(f"    $ {cmd}")
            if ai_plan is not None:
                te = ai_plan.get("turbo_eco", {})
                print(
                    f"  Local AI  : {ai_plan['display_name']} ({ai_plan['backend']}, model={ai_plan['model']}) -> "
                    f"{ai_plan['install_dir']} (kv_cache={te.get('kv_cache_type')}, endpoint={ai_plan['endpoint']}, dry_run={not ai_plan['executed']})"
                )
                for cmd in ai_plan.get("commands", []):
                    print(f"    $ {cmd}")
            if tex_plan is None and ai_plan is None:
                print(f"  Available : {', '.join(detected.get('available_runtimes', [])) or 'none'}")
                print(f"  Missing   : {', '.join(detected.get('missing_runtimes', [])) or 'none'}")
        return 0

    from multi_writer.core.doctor import (
        MultiWriterDoctor,
        build_optional_runtime_guide,
        format_optional_runtime_guide,
    )

    if args.guide:
        guide = build_optional_runtime_guide()
        if as_json:
            _emit_json(guide)
        else:
            print(format_optional_runtime_guide(guide))
        return 0

    doc = MultiWriterDoctor()
    rootless_info = doc.check_rootless_unprivileged(raise_on_privileged=False)
    env_report = doc.run_environment_checks(
        project_dir=args.project_dir,
        check_ollama=not bool(args.no_ollama),
    )
    payload = {
        "ok": int(env_report.get("fail_count", 0)) == 0 and bool(rootless_info.get("rootless", True)),
        "rootless": rootless_info,
        "environment": env_report,
    }
    if args.project_dir:
        payload["project_inspection"] = doc.inspect_project(args.project_dir)
        if args.repair:
            payload["project_repair"] = doc.repair_project(args.project_dir, dry_run=bool(args.dry_run))
    if args.export_bundle:
        payload["diagnostics_bundle"] = doc.export_diagnostics_bundle(
            args.export_bundle,
            project_dir=args.project_dir,
            check_ollama=not bool(args.no_ollama),
        )

    if as_json:
        _emit_json(payload)
    else:
        print(f"HealthBeacon Doctor Overall Status: {env_report['overall_status']} (rootless={rootless_info['rootless']})")
        for chk in env_report["checks"]:
            print(f"  [{chk['status']}] {chk['name']}: {chk['summary']}")
        if "project_repair" in payload:
            print(f"Project Repair (dry_run={bool(args.dry_run)}): {json.dumps(payload['project_repair'], default=str)}")
        if "diagnostics_bundle" in payload:
            print(f"Diagnostics Bundle: {payload['diagnostics_bundle']}")
    return 0 if payload["ok"] else 1


# ==============================================================================
# 24. `thesis` (aliases `compile`, `split-chapters`) — End-to-End Thesis Pipeline
# ==============================================================================

def _slugify_chapter(title: str, index: int) -> str:
    plain = re.sub(r"\\[a-zA-Z]+\*?\{([^}]*)\}", r"\1", str(title or ""))
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", plain).strip("_").lower()
    return slug[:64] if slug else f"chapter_{index:02d}"


def _is_within_root_cli(candidate_path: str, root_dir: str) -> bool:
    """Return True iff `candidate_path` resolves inside `root_dir` without escaping."""
    if not candidate_path or not root_dir or "\x00" in candidate_path:
        return False
    try:
        real_root = os.path.realpath(os.path.abspath(root_dir))
        real_cand = os.path.realpath(os.path.abspath(candidate_path))
        return os.path.commonpath([real_root, real_cand]) == real_root
    except (ValueError, OSError):
        return False


def _validate_docx_archive_safe(
    docx_path: str,
    *,
    max_files: int = 2000,
    max_member_bytes: int = 64 * 1024 * 1024,
    max_total_bytes: int = 128 * 1024 * 1024,
    max_compression_ratio: float = 100.0,
) -> None:
    """Fail-closed pre-flight security check for OOXML `.docx` ZIP archives (Zip-Slip, symlinks, Zip-Bomb, XXE)."""
    import stat
    import zipfile

    if not os.path.isfile(docx_path) or os.path.islink(docx_path):
        raise ValueError(f"Invalid or symlinked DOCX input blocked: {docx_path}")
    try:
        zf_ctx = zipfile.ZipFile(docx_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError(f"Invalid or corrupt DOCX archive: {exc}") from exc

    total_uncompressed = 0
    file_count = 0
    ratio_min = 64 * 1024
    with zf_ctx as zf:
        for info in zf.infolist():
            name = info.filename
            if not name or name.endswith("/"):
                continue
            if (
                "\x00" in name
                or "\\" in name
                or os.path.isabs(name)
                or re.match(r"^[A-Za-z]:", name)
                or ".." in name.split("/")
            ):
                raise ValueError(f"Unsafe Zip-Slip member blocked in DOCX archive: {name}")
            mode = (info.external_attr >> 16) & 0o170000
            if stat.S_ISLNK(mode):
                raise ValueError(f"Symlink member blocked in DOCX archive: {name}")
            file_count += 1
            if file_count > max_files:
                raise ValueError(f"DOCX archive exceeds max member count ({max_files}).")
            if info.file_size > max_member_bytes:
                raise ValueError(f"DOCX member '{name}' exceeds max size ({max_member_bytes} bytes).")
            total_uncompressed += info.file_size
            if total_uncompressed > max_total_bytes:
                raise ValueError(f"DOCX archive exceeds max total uncompressed size ({max_total_bytes} bytes).")
            if info.compress_type != zipfile.ZIP_STORED:
                if info.compress_size == 0 and info.file_size > 0:
                    raise ValueError(f"Suspicious zero compressed size in DOCX member: {name}")
                if info.file_size >= ratio_min and info.compress_size > 0:
                    if (info.file_size / float(info.compress_size)) > max_compression_ratio:
                        raise ValueError(f"Zip-Bomb compression ratio blocked in DOCX member: {name}")

            # Stream-verify actual decompressed bytes & block XML XXE DOCTYPE/ENTITY declarations
            is_xml = name.lower().endswith((".xml", ".rels"))
            read_so_far = 0
            head_probe = bytearray()
            with zf.open(info, "r") as member_fh:
                while True:
                    chunk = member_fh.read(65536)
                    if not chunk:
                        break
                    read_so_far += len(chunk)
                    if is_xml and len(head_probe) < 8192:
                        head_probe.extend(chunk[: 8192 - len(head_probe)])
                    if read_so_far > max_member_bytes:
                        raise ValueError(f"DOCX member '{name}' exceeded streamed size limit.")
                    if (
                        info.compress_type != zipfile.ZIP_STORED
                        and read_so_far >= ratio_min
                        and info.compress_size > 0
                        and (read_so_far / float(info.compress_size)) > max_compression_ratio
                    ):
                        raise ValueError(f"Streamed Zip-Bomb ratio blocked in DOCX member: {name}")
            if is_xml and head_probe:
                low_head = bytes(head_probe).lower()
                if b"<!doctype" in low_head or b"<!entity" in low_head:
                    raise ValueError(f"Unsafe XML DOCTYPE/ENTITY (XXE) declaration blocked in DOCX member: {name}")


def _list_asset_dir(dir_path: Optional[str]) -> Tuple[Optional[str], List[str]]:
    if not dir_path:
        return None, []
    if os.path.islink(dir_path):
        raise ValueError(f"Symlinked asset directory blocked: {dir_path}")
    if not os.path.isdir(dir_path):
        raise FileNotFoundError(f"Asset directory not found: {dir_path}")
    abs_dir = os.path.abspath(dir_path)
    entries: List[str] = []
    for f in sorted(os.listdir(abs_dir)):
        if f.startswith("."):
            continue
        full = os.path.join(abs_dir, f)
        if os.path.islink(full):
            raise ValueError(f"Symlink blocked inside asset directory: {full}")
        if os.path.isfile(full):
            entries.append(f)
    return abs_dir, entries


def _stage_latex_thesis_source(
    input_path: str,
    input_format: str,
    stage_dir: str,
    figures_dir: Optional[str] = None,
    tables_dir: Optional[str] = None,
    texmf_dir: Optional[str] = None,
) -> str:
    """Stage `.tex`, LaTeX directory, or Overleaf `.zip` with optional figures/tables/texmf dirs (symlink-hardened)."""
    import shutil
    from multiwriter.parser.overleaf_project import safe_extract_zip

    project_root = os.path.join(stage_dir, "project")
    os.makedirs(project_root, exist_ok=True)

    if input_format == "overleaf_zip":
        if os.path.islink(input_path):
            raise ValueError(f"Symlinked Overleaf .zip input blocked: {input_path}")
        safe_extract_zip(input_path, project_root)
        # Unwrap single top-level folder inside zip if present
        top_entries = [e for e in os.listdir(project_root) if not e.startswith((".", "__MACOSX"))]
        if len(top_entries) == 1 and os.path.isdir(os.path.join(project_root, top_entries[0])):
            project_root = os.path.join(project_root, top_entries[0])
        staged_target = project_root
    elif input_format == "latex_dir":
        if os.path.islink(input_path):
            raise ValueError(f"Symlinked LaTeX project directory blocked: {input_path}")
        real_in_root = os.path.realpath(os.path.abspath(input_path))
        for root, dirs, files in os.walk(input_path, followlinks=False):
            for dname in list(dirs):
                d_full = os.path.join(root, dname)
                if os.path.islink(d_full) or not _is_within_root_cli(d_full, real_in_root):
                    raise ValueError(f"Symlink or out-of-root directory blocked in LaTeX project: {d_full}")
            rel = os.path.relpath(root, input_path)
            target_dir = project_root if rel == "." else os.path.join(project_root, rel)
            os.makedirs(target_dir, exist_ok=True)
            for fname in files:
                src_f = os.path.join(root, fname)
                if os.path.islink(src_f) or not _is_within_root_cli(src_f, real_in_root):
                    raise ValueError(f"Symlink or out-of-root file blocked in LaTeX project: {src_f}")
                shutil.copy2(src_f, os.path.join(target_dir, fname))
        staged_target = project_root
    else:
        if os.path.islink(input_path):
            raise ValueError(f"Symlinked .tex input blocked: {input_path}")
        src_dir = os.path.dirname(os.path.abspath(input_path))
        real_src_dir = os.path.realpath(src_dir)
        # Detect multi-file LaTeX projects (e.g. passing 01_latex_source/main.tex directly)
        # and stage the full sibling project directory safely so \input/\include resolve under openin_any=p.
        is_multifile_project = False
        try:
            with open(input_path, "r", encoding="utf-8", errors="ignore") as fh_tex:
                tex_head = fh_tex.read(65536)
            if re.search(r"\\(?:input|include|subfile)\s*\{", tex_head):
                is_multifile_project = any(
                    os.path.isdir(os.path.join(src_dir, d))
                    for d in ("chapters", "frontmatter", "appendices", "sections", "tables", "figures")
                ) or os.path.isfile(os.path.join(src_dir, "preamble.tex"))
        except OSError:
            is_multifile_project = False

        if is_multifile_project:
            for root, dirs, files in os.walk(src_dir, followlinks=False):
                for dname in list(dirs):
                    d_full = os.path.join(root, dname)
                    if os.path.islink(d_full) or not _is_within_root_cli(d_full, real_src_dir):
                        raise ValueError(f"Symlink or out-of-root directory blocked in LaTeX project: {d_full}")
                rel = os.path.relpath(root, src_dir)
                target_dir = project_root if rel == "." else os.path.join(project_root, rel)
                os.makedirs(target_dir, exist_ok=True)
                for fname in files:
                    src_f = os.path.join(root, fname)
                    if os.path.islink(src_f) or not _is_within_root_cli(src_f, real_src_dir):
                        raise ValueError(f"Symlink or out-of-root file blocked in LaTeX project: {src_f}")
                    shutil.copy2(src_f, os.path.join(target_dir, fname))
            staged_target = project_root
        else:
            dest_tex = os.path.join(project_root, os.path.basename(input_path))
            shutil.copy2(input_path, dest_tex)
            # Copy sibling .bib/.sty/.cls assets if present next to single .tex file (never following symlinks)
            for fname in os.listdir(src_dir):
                if fname.lower().endswith((".bib", ".sty", ".cls")):
                    src_f = os.path.join(src_dir, fname)
                    if os.path.islink(src_f) or not _is_within_root_cli(src_f, real_src_dir):
                        continue
                    if os.path.isfile(src_f):
                        shutil.copy2(src_f, os.path.join(project_root, fname))
            staged_target = dest_tex

    def _overlay_asset_dir(src_assets: Optional[str], subdir_name: str) -> None:
        if not src_assets:
            return
        if os.path.islink(src_assets):
            raise ValueError(f"Symlinked {subdir_name} directory blocked: {src_assets}")
        real_asset_root = os.path.realpath(os.path.abspath(src_assets))
        dest_sub = os.path.join(project_root, subdir_name)
        os.makedirs(dest_sub, exist_ok=True)
        for root, dirs, files in os.walk(src_assets, followlinks=False):
            for dname in list(dirs):
                d_full = os.path.join(root, dname)
                if os.path.islink(d_full) or not _is_within_root_cli(d_full, real_asset_root):
                    raise ValueError(f"Symlink or out-of-root directory blocked in {subdir_name}: {d_full}")
            rel = os.path.relpath(root, src_assets)
            target_dir = dest_sub if rel == "." else os.path.join(dest_sub, rel)
            os.makedirs(target_dir, exist_ok=True)
            for fname in files:
                if fname.startswith("."):
                    continue
                src_f = os.path.join(root, fname)
                if os.path.islink(src_f) or not _is_within_root_cli(src_f, real_asset_root):
                    raise ValueError(f"Symlink or out-of-root file blocked in {subdir_name}: {src_f}")
                shutil.copy2(src_f, os.path.join(target_dir, fname))
                # Also make top-level filename resolvable when referenced without subdir prefix
                root_dst = os.path.join(project_root, fname)
                if rel == "." and not os.path.exists(root_dst):
                    shutil.copy2(src_f, root_dst)
                # Mirror image assets into project_root/images/ so \includegraphics{images/<name>}
                # compiles cleanly under strict openin_any=p without external path traversal.
                if subdir_name == "figures" and fname.lower().endswith(
                    (".png", ".jpg", ".jpeg", ".pdf", ".svg", ".eps")
                ):
                    img_dir = os.path.join(project_root, "images")
                    os.makedirs(img_dir, exist_ok=True)
                    img_dst = os.path.join(img_dir, fname)
                    if not os.path.exists(img_dst):
                        shutil.copy2(src_f, img_dst)
                    # Also stage sibling formats (e.g. .svg / .png next to existing figures/chXX/*.pdf)
                    # so CodexPage upgrades figures to native <asvg:svgBlip> vector art cleanly!
                    fstem = os.path.splitext(fname)[0]
                    for ex_root, _ex_dirs, ex_files in os.walk(dest_sub, followlinks=False):
                        for ex_f in ex_files:
                            if os.path.splitext(ex_f)[0] == fstem and ex_f != fname:
                                sib_dst = os.path.join(ex_root, fname)
                                if not os.path.exists(sib_dst):
                                    shutil.copy2(src_f, sib_dst)

    _overlay_asset_dir(figures_dir, "figures")
    _overlay_asset_dir(tables_dir, "tables")
    if texmf_dir:
        if os.path.islink(texmf_dir):
            raise ValueError(f"Symlinked texmf directory blocked: {texmf_dir}")
        if not os.path.isdir(texmf_dir):
            raise FileNotFoundError(f"texmf directory not found: {texmf_dir}")
        real_texmf_root = os.path.realpath(os.path.abspath(texmf_dir))
        dest_texmf = os.path.join(project_root, ".texmf")
        os.makedirs(dest_texmf, exist_ok=True)
        for root, dirs, files in os.walk(texmf_dir, followlinks=False):
            for dname in list(dirs):
                d_full = os.path.join(root, dname)
                if os.path.islink(d_full) or not _is_within_root_cli(d_full, real_texmf_root):
                    raise ValueError(f"Symlink or out-of-root directory blocked in texmf: {d_full}")
            rel = os.path.relpath(root, texmf_dir)
            target_dir = dest_texmf if rel == "." else os.path.join(dest_texmf, rel)
            os.makedirs(target_dir, exist_ok=True)
            for fname in files:
                src_f = os.path.join(root, fname)
                if os.path.islink(src_f) or not _is_within_root_cli(src_f, real_texmf_root):
                    raise ValueError(f"Symlink or out-of-root file blocked in texmf: {src_f}")
                shutil.copy2(src_f, os.path.join(target_dir, fname))
    return staged_target


def _partition_frontmatter_subparts(fm_body: str, proj_title: str) -> List[Dict[str, Any]]:
    """Split LaTeX front matter into individual ordered sections:
    Title Page, each starred chapter (Declaration, Publications, Abstract, Acknowledgements, ...),
    Table of Contents, List of Figures, List of Tables, and Nomenclature.
    """
    from multi_writer.core.chapter_scene_manager import ChapterSceneManager
    from multiwriter.parser.latex_ast import clean_plain_text

    lines = (fm_body or "").splitlines()
    raw_sections: List[Dict[str, Any]] = []
    cur_title: Optional[str] = None
    cur_lines: List[str] = []
    i = 0

    def _flush() -> None:
        nonlocal cur_title, cur_lines
        if cur_title is not None:
            body_txt = "\n".join(cur_lines).strip()
            if body_txt:
                raw_sections.append(
                    {"title": cur_title, "body": body_txt, "is_titlepage": False, "is_index": False}
                )
        cur_title = None
        cur_lines = []

    while i < len(lines):
        raw_ln = lines[i]
        stripped = re.sub(r"(?<!\\)%.*$", "", raw_ln).strip()

        if stripped.startswith(r"\begin{titlepage}"):
            _flush()
            tp_lines: List[str] = []
            while i < len(lines):
                tp_lines.append(lines[i])
                if r"\end{titlepage}" in re.sub(r"(?<!\\)%.*$", "", lines[i]):
                    i += 1
                    break
                i += 1
            raw_sections.append(
                {
                    "title": "Title Page",
                    "body": "\n".join(tp_lines),
                    "is_titlepage": True,
                    "is_index": False,
                }
            )
            continue

        m_star = re.match(r"^\\chapter\*(?:\[[^\]]*\])?\s*\{", stripped)
        if m_star:
            _flush()
            raw_t, _ = ChapterSceneManager._extract_braced_arg(stripped, m_star.end() - 1)
            clean_t = clean_plain_text(raw_t or "").strip() or "Front Matter Section"
            cur_title = clean_t
            cur_lines.append(raw_ln)
            i += 1
            continue

        if stripped == r"\tableofcontents":
            _flush()
            raw_sections.append(
                {"title": "Table of Contents", "body": "\\tableofcontents\n", "is_titlepage": False, "is_index": True}
            )
            i += 1
            continue

        if stripped == r"\listoffigures":
            _flush()
            raw_sections.append(
                {"title": "List of Figures", "body": "\\listoffigures\n", "is_titlepage": False, "is_index": True}
            )
            i += 1
            continue

        if stripped == r"\listoftables":
            _flush()
            raw_sections.append(
                {"title": "List of Tables", "body": "\\listoftables\n", "is_titlepage": False, "is_index": True}
            )
            i += 1
            continue

        if stripped.startswith(r"\printnomenclature") or (
            stripped.startswith(r"\renewcommand{\nomname}") and cur_title != "Nomenclature"
        ):
            if cur_title != "Nomenclature":
                _flush()
                cur_title = "Nomenclature"
            cur_lines.append(raw_ln)
            i += 1
            continue

        if cur_title is not None:
            cur_lines.append(raw_ln)
        i += 1

    _flush()

    out_parts: List[Dict[str, Any]] = []
    for idx, sec in enumerate(raw_sections):
        letter = chr(ord("a") + (idx % 26))
        slug_tail = re.sub(r"[^a-z0-9]+", "_", sec["title"].lower()).strip("_") or f"part_{idx + 1}"
        out_parts.append(
            {
                "kind": "frontmatter_subpart",
                "index": 0,
                "file_prefix": f"00{letter}",
                "slug": slug_tail,
                "title": (proj_title or "Title Page") if sec["is_titlepage"] else sec["title"],
                "body": sec["body"],
                "chapter_num": 0,
                "is_appendix": False,
                "is_titlepage": sec["is_titlepage"],
                "is_index": sec["is_index"],
            }
        )
    return out_parts


def _split_latex_thesis_to_chapter_docxs(
    staged_source: str,
    chapters_out_dir: str,
    *,
    extra_bib: Optional[str] = None,
    aux_path: Optional[str] = None,
    render_dpi: int = 300,
    split_frontmatter: bool = False,
    full_toc_entries: Optional[List[Dict[str, Any]]] = None,
    full_lof_entries: Optional[List[Dict[str, Any]]] = None,
    full_lot_entries: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Split LaTeX/Overleaf thesis into canonical doctoral parts:
    - `00_front_matter.docx` (or individual `00a_title_page.docx` .. `00i_nomenclature.docx` when `split_frontmatter=True`)
    - `01_chapter_1_...docx` .. `08_chapter_8_...docx` (preserving Overleaf Chapter N, Figure N.k, Table N.k, Arabic page 1, per-chapter References)
    - `09_consolidated_references.docx` (complete Harvard-sorted thesis bibliography when present)
    - `10_appendix_a_...docx` .. (preserving Overleaf Appendix A/B/C, Figure A.k, Table C.k, Arabic page 1)
    """
    from multi_writer.core.chapter_scene_manager import ChapterSceneManager
    from multiwriter.compiler import compile_overleaf_docx
    from multiwriter.parser.overleaf_project import load_overleaf_project

    os.makedirs(chapters_out_dir, exist_ok=True)
    proj = load_overleaf_project(staged_source, aux_path=aux_path, extra_bib=extra_bib)
    try:
        preamble_raw = (proj.preamble or "\\documentclass[11pt,a4paper]{report}").rstrip()
        preamble = preamble_raw if "\\begin{document}" in preamble_raw else f"{preamble_raw}\n\\begin{{document}}"
        exp_body = proj.expanded_body or ""

        # If caller did not pass precomputed full-thesis TOC/LOF/LOT entries (e.g. standalone --split
        # without --docx), derive them once from the full thesis so split front matter never renders
        # empty "No figures/tables in this section" placeholders.
        eff_full_toc = full_toc_entries
        eff_full_lof = full_lof_entries
        eff_full_lot = full_lot_entries
        if eff_full_toc is None or eff_full_lof is None or eff_full_lot is None:
            with tempfile.TemporaryDirectory(prefix="mw_split_idx_") as _idx_tmp:
                _idx_res = compile_overleaf_docx(
                    source_path=staged_source,
                    output_docx=os.path.join(_idx_tmp, "_index_probe.docx"),
                    aux_path=aux_path,
                    extra_bib=extra_bib,
                    render_dpi=72,
                )
                if eff_full_toc is None:
                    eff_full_toc = _idx_res.get("toc_entries") or []
                if eff_full_lof is None:
                    eff_full_lof = _idx_res.get("lof_entries") or []
                if eff_full_lot is None:
                    eff_full_lot = _idx_res.get("lot_entries") or []

        # Collect all cited keys across the full thesis for standalone Consolidated References
        # (including single-key \parencite/\textcite/\cite AND multi-key \parencites/\textcites/\cites)
        all_thesis_cite_keys: List[str] = []
        _seen_ck = set()
        for _cm in re.finditer(
            r"\\(?:cite|parencite|textcite|autocite|citep|citet|citeauthor|citeyear|fullcite|footcite)\*?(?:\[[^\]]*\]){0,2}\{([^}]+)\}",
            exp_body,
        ):
            for _k in _cm.group(1).split(","):
                _kc = _k.strip()
                if _kc and _kc not in _seen_ck:
                    _seen_ck.add(_kc)
                    all_thesis_cite_keys.append(_kc)
        for _mc in re.finditer(
            r"\\(?:cites|parencites|textcites|autocites|footcites)\*?(?:(?:\[[^\]]*\]){0,2}\{[^}]+\})+",
            exp_body,
        ):
            for _grp in re.finditer(r"\{([^}]+)\}", _mc.group(0)):
                for _k in _grp.group(1).split(","):
                    _kc = _k.strip()
                    if _kc and _kc not in _seen_ck:
                        _seen_ck.add(_kc)
                        all_thesis_cite_keys.append(_kc)

        # Locate `\appendix` boundary (outside comments)
        app_m = re.search(r"(?m)^[^%\n]*?\\appendix(?![a-zA-Z])", exp_body)
        app_pos = app_m.start() if app_m else len(exp_body)

        # Find all numbered `\chapter{...}` headings (NOT starred front-matter `\chapter*{...}`)
        ch_matches = list(re.finditer(r"(?m)^[^%\n]*?(\\chapter(?:\[[^\]]*\])?\{)", exp_body))

        parts: List[Dict[str, Any]] = []
        if ch_matches:
            first_ch_start = ch_matches[0].start(1)
            fm_body = exp_body[:first_ch_start].strip()
            # Emit `00_front_matter.docx` whenever substantive front matter exists (titlepage, declaration, abstract, nomenclature)
            fm_plain = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?(?:\{[^}]*\})?", "", fm_body)
            has_substantive_fm = bool(
                re.search(r"\\begin\{titlepage\}|\\chapter\*\{|\\printnomenclature", fm_body)
                or len(fm_plain.strip()) >= 80
            )
            if has_substantive_fm:
                if split_frontmatter:
                    fm_subparts = _partition_frontmatter_subparts(fm_body, proj.title or "Front Matter")
                    if fm_subparts:
                        parts.extend(fm_subparts)
                    else:
                        parts.append({
                            "kind": "frontmatter",
                            "index": 0,
                            "slug": "front_matter",
                            "title": proj.title or "Front Matter",
                            "body": fm_body,
                            "chapter_num": 0,
                            "is_appendix": False,
                        })
                else:
                    parts.append({
                        "kind": "frontmatter",
                        "index": 0,
                        "slug": "front_matter",
                        "title": proj.title or "Front Matter",
                        "body": fm_body,
                        "chapter_num": 0,
                        "is_appendix": False,
                    })

            main_ch_num = 0
            app_ch_num = 0
            consolidated_bib_cmd = ""
            consolidated_bib_title = "Consolidated References"

            for ci, m in enumerate(ch_matches):
                start_pos = m.start(1)
                end_pos = ch_matches[ci + 1].start(1) if ci + 1 < len(ch_matches) else len(exp_body)
                brace_idx = m.end(1) - 1
                raw_title, _ = ChapterSceneManager._extract_braced_arg(exp_body, brace_idx)
                clean_title = re.sub(r"\s+", " ", (raw_title or "").strip())
                chunk = exp_body[start_pos:end_pos]
                is_app_ch = start_pos >= app_pos

                # Separate any top-level consolidated `\printbibliography` sitting between the last main chapter and `\appendix`
                if not is_app_ch and end_pos >= app_pos:
                    # Clip chunk at `\appendix` if `\appendix` appears at the tail of this main chapter
                    if app_m and start_pos < app_pos < end_pos:
                        chunk = exp_body[start_pos:app_pos]
                    cb_m = re.search(
                        r"\\printbibliography\[([^\]]*(?:Consolidated|Complete|Full)[^\]]*)\]",
                        chunk,
                        re.IGNORECASE,
                    )
                    if cb_m:
                        consolidated_bib_cmd = cb_m.group(0)
                        tm = re.search(r"title\s*=\s*\{([^}]+)\}", cb_m.group(1))
                        if tm:
                            consolidated_bib_title = tm.group(1).strip()
                        chunk = (chunk[: cb_m.start()] + chunk[cb_m.end() :]).strip()

                if not is_app_ch:
                    main_ch_num += 1
                    ch_title = clean_title or f"Chapter {main_ch_num}"
                    parts.append({
                        "kind": "chapter",
                        "index": main_ch_num,
                        "slug": f"chapter_{main_ch_num}_{_slugify_chapter(ch_title, main_ch_num)}",
                        "title": f"Chapter {main_ch_num}: {ch_title}",
                        "body": chunk.strip(),
                        "chapter_num": main_ch_num,
                        "is_appendix": False,
                    })
                else:
                    if consolidated_bib_cmd:
                        parts.append({
                            "kind": "consolidated_references",
                            "index": main_ch_num + 1,
                            "slug": "consolidated_references",
                            "title": consolidated_bib_title,
                            "body": consolidated_bib_cmd,
                            "chapter_num": 0,
                            "is_appendix": False,
                        })
                        consolidated_bib_cmd = ""
                    app_ch_num += 1
                    app_letter = chr(ord("A") + ((app_ch_num - 1) % 26))
                    app_title = clean_title or f"Appendix {app_letter}"
                    part_idx = (parts[-1]["index"] + 1) if parts else (main_ch_num + app_ch_num)
                    parts.append({
                        "kind": "appendix",
                        "index": part_idx,
                        "slug": f"appendix_{app_letter.lower()}_{_slugify_chapter(app_title, app_ch_num)}",
                        "title": f"Appendix {app_letter}: {app_title}",
                        "body": chunk.strip(),
                        "chapter_num": app_ch_num,
                        "is_appendix": True,
                    })

            if consolidated_bib_cmd:
                part_idx = (parts[-1]["index"] + 1) if parts else (main_ch_num + 1)
                parts.append({
                    "kind": "consolidated_references",
                    "index": part_idx,
                    "slug": "consolidated_references",
                    "title": consolidated_bib_title,
                    "body": consolidated_bib_cmd,
                    "chapter_num": 0,
                    "is_appendix": False,
                })
        else:
            # Fallback for article-class theses using top-level \section{...}
            sec_matches = list(re.finditer(r"(?m)^[^%\n]*?(\\section\*?\{)", exp_body))
            if sec_matches:
                for idx, m in enumerate(sec_matches, 1):
                    start_pos = m.start(1)
                    end_pos = sec_matches[idx].start(1) if idx < len(sec_matches) else len(exp_body)
                    brace_idx = m.end(1) - 1
                    title, _ = ChapterSceneManager._extract_braced_arg(exp_body, brace_idx)
                    ch_t = (title or "").strip() or f"Section {idx}"
                    parts.append({
                        "kind": "chapter",
                        "index": idx,
                        "slug": _slugify_chapter(ch_t, idx),
                        "title": ch_t,
                        "body": exp_body[start_pos:end_pos].strip(),
                        "chapter_num": idx,
                        "is_appendix": False,
                    })
            else:
                parts.append({
                    "kind": "chapter",
                    "index": 1,
                    "slug": _slugify_chapter(proj.title or "chapter_1", 1),
                    "title": proj.title or "Chapter 1",
                    "body": exp_body.strip(),
                    "chapter_num": 1,
                    "is_appendix": False,
                })

        work_root = proj.root_dir
        emitted: List[Dict[str, Any]] = []
        # Synthesize a shared thesis-wide `.aux` from `proj.label_map` when no external `.aux`
        # was supplied so cross-chapter \ref{} pointers inside split chapters resolve cleanly!
        shared_aux_path = aux_path
        created_shared_aux = False
        if not shared_aux_path and getattr(proj, "label_map", None):
            shared_aux_path = os.path.join(work_root, "_mw_split_shared.aux")
            aux_lines = []
            for k_lbl, v_num in proj.label_map.items():
                title_lbl = (proj.nameref_map.get(k_lbl, "") if getattr(proj, "nameref_map", None) else "")
                aux_lines.append(f"\\newlabel{{{k_lbl}}}{{{{{v_num}}}{{1}}{{{title_lbl}}}{{}}{{}}}}")
            _write_text_file(shared_aux_path, "\n".join(aux_lines) + "\n")
            created_shared_aux = True
        try:
            for part in parts:
                p_idx = int(part["index"])
                p_kind = str(part["kind"])
                p_title = str(part["title"])
                p_slug = str(part["slug"])
                p_body = str(part["body"])

                file_prefix = str(part.get("file_prefix") or f"{p_idx:02d}")
                use_full_index = False
                if p_kind == "frontmatter":
                    # Preserve Overleaf titlepage, Roman numbering, declaration, abstract, TOC/LOF/LOT, nomenclature
                    fm_clean = re.sub(r"\\pagenumbering\{arabic\}", "", p_body)
                    if "\\tableofcontents" not in fm_clean:
                        fm_clean = f"{fm_clean}\n\\tableofcontents\n\\listoffigures\n\\listoftables\n"
                    ch_tex = f"{preamble}\n{fm_clean}\n\\end{{document}}\n"
                    use_full_index = True
                elif p_kind == "frontmatter_subpart":
                    fm_clean = re.sub(r"\\pagenumbering\{arabic\}", "", p_body)
                    fm_prefix = "" if part.get("is_titlepage") else "\\pagenumbering{roman}\n"
                    ch_tex = f"{preamble}\n{fm_prefix}{fm_clean}\n\\end{{document}}\n"
                    use_full_index = bool(part.get("is_index"))
                elif p_kind == "consolidated_references":
                    nocite_line = (
                        "\\nocite{" + ",".join(all_thesis_cite_keys) + "}\n"
                        if all_thesis_cite_keys
                        else "\\nocite{*}\n"
                    )
                    ch_tex = (
                        f"{preamble}\n"
                        "\\pagenumbering{arabic}\n"
                        "\\tableofcontents\n"
                        "\\listoffigures\n"
                        "\\listoftables\n"
                        f"{nocite_line}"
                        f"{p_body}\n"
                        "\\end{document}\n"
                    )
                else:
                    cleaned_body = re.sub(r"\\(?:tableofcontents|listoffigures|listoftables)\b", "", p_body)
                    cleaned_body = re.sub(r"\\pagenumbering\{[^}]+\}", "", cleaned_body)
                    prefix_cmds = "\\pagenumbering{arabic}\n"
                    if part.get("is_appendix"):
                        prefix_cmds += "\\appendix\n"
                    ch_n = int(part.get("chapter_num") or 1)
                    if ch_n > 1:
                        prefix_cmds += f"\\setcounter{{chapter}}{{{ch_n - 1}}}\n"
                    ch_tex = (
                        f"{preamble}\n"
                        f"{prefix_cmds}"
                        "\\tableofcontents\n"
                        "\\listoffigures\n"
                        "\\listoftables\n"
                        f"{cleaned_body}\n"
                        "\\end{document}\n"
                    )

                ch_tex_path = os.path.join(work_root, f"_mw_split_{file_prefix}_{p_slug[:40]}.tex")
                _write_text_file(ch_tex_path, ch_tex)
                try:
                    out_docx = os.path.join(chapters_out_dir, f"{file_prefix}_{p_slug[:55]}.docx")
                    res = compile_overleaf_docx(
                        source_path=ch_tex_path,
                        output_docx=out_docx,
                        aux_path=shared_aux_path,
                        extra_bib=extra_bib,
                        title_override=p_title,
                        render_dpi=render_dpi,
                        toc_entries_override=(eff_full_toc if use_full_index else None),
                        lof_entries_override=(eff_full_lof if use_full_index else None),
                        lot_entries_override=(eff_full_lot if use_full_index else None),
                        nomenclature_entries_override=(
                            proj.nomenclature_entries
                            if p_kind in ("frontmatter", "frontmatter_subpart")
                            else None
                        ),
                        static_toc_entries=use_full_index,
                    )
                finally:
                    try:
                        os.remove(ch_tex_path)
                    except OSError as rm_exc:
                        import logging as _logging

                        _logging.getLogger(__name__).debug(
                            "Could not remove temporary split chapter TeX %s: %s", ch_tex_path, rm_exc
                        )
                st = res.get("stats", {})
                emitted.append(
                    {
                        "index": p_idx,
                        "kind": p_kind,
                        "title": p_title,
                        "slug": p_slug,
                        "docx_path": os.path.abspath(out_docx),
                        "bytes": os.path.getsize(out_docx),
                        "headings": int(st.get("headings", 0)),
                        "figures": int(st.get("figures", 0)),
                        "tables": int(st.get("tables", 0)),
                        "has_toc": True,
                        "has_lof": True,
                        "has_lot": True,
                    }
                )
            return emitted
        finally:
            if created_shared_aux and shared_aux_path:
                try:
                    os.remove(shared_aux_path)
                except OSError as rm_exc:
                    import logging as _logging

                    _logging.getLogger(__name__).debug(
                        "Could not remove temporary shared aux %s: %s", shared_aux_path, rm_exc
                    )
    finally:
        proj.cleanup()


def _split_docx_thesis_to_chapter_docxs(
    docx_path: str,
    chapters_out_dir: str,
    *,
    render_dpi: int = 300,
) -> List[Dict[str, Any]]:
    """Split a full `.docx` thesis into per-chapter `.docx` files each with scoped TOC/LOF/LOT."""
    import tempfile
    from docx import Document as PythonDocxDocument
    from multiwriter.docx_engine.builder import DocxBuilder

    os.makedirs(chapters_out_dir, exist_ok=True)
    _validate_docx_archive_safe(docx_path)
    doc = PythonDocxDocument(docx_path)

    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    m_ns = "http://schemas.openxmlformats.org/officeDocument/2006/math"
    a_ns = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    v_ns = "urn:schemas-microsoft-com:vml"

    def _p_text(p_el: Any) -> str:
        return "".join(
            el.text or ""
            for el in p_el.iter()
            if el.tag in (f"{{{w_ns}}}t", f"{{{m_ns}}}t")
        ).strip()

    def _p_has_omml(el: Any) -> bool:
        return el.find(f".//{{{m_ns}}}oMath") is not None or el.find(f".//{{{m_ns}}}oMathPara") is not None

    def _is_equation_layout_table(tbl_el: Any) -> bool:
        rows_el = tbl_el.findall(f"{{{w_ns}}}tr")
        if not rows_el or not _p_has_omml(tbl_el):
            return False
        if len(rows_el) == 1:
            return True
        return all(_p_has_omml(r) for r in rows_el)

    def _p_style_name(p_el: Any) -> str:
        pPr = p_el.find(f"{{{w_ns}}}pPr")
        if pPr is None:
            return ""
        pStyle = pPr.find(f"{{{w_ns}}}pStyle")
        if pStyle is None:
            return ""
        return str(pStyle.get(f"{{{w_ns}}}val") or "")

    def _heading_level(p_el: Any) -> Optional[int]:
        style_val = _p_style_name(p_el)
        m = re.match(r"^(?:Heading|Titre|Rubrik)\s*([1-6])$", style_val, re.IGNORECASE)
        if m:
            return int(m.group(1))
        pPr = p_el.find(f"{{{w_ns}}}pPr")
        if pPr is not None:
            ol = pPr.find(f"{{{w_ns}}}outlineLvl")
            if ol is not None:
                val = ol.get(f"{{{w_ns}}}val")
                if val is not None and str(val).isdigit():
                    return min(6, int(val) + 1)
        return None

    def _extract_image_rids(p_el: Any) -> List[str]:
        rids: List[str] = []
        for blip in p_el.iter(f"{{{a_ns}}}blip"):
            rid = blip.get(f"{{{r_ns}}}embed")
            if rid:
                rids.append(rid)
        for imd in p_el.iter(f"{{{v_ns}}}imagedata"):
            rid = imd.get(f"{{{r_ns}}}id")
            if rid:
                rids.append(rid)
        return rids

    def _extract_table_rows(tbl_el: Any) -> List[List[str]]:
        rows: List[List[str]] = []
        for tr in tbl_el.findall(f"{{{w_ns}}}tr"):
            row_cells: List[str] = []
            for tc in tr.findall(f"{{{w_ns}}}tc"):
                cell_txt = " ".join(
                    "".join(t.text or "" for t in p.iter(f"{{{w_ns}}}t")).strip()
                    for p in tc.findall(f"{{{w_ns}}}p")
                ).strip()
                row_cells.append(cell_txt)
            if row_cells:
                rows.append(row_cells)
        return rows

    _SKIP_LIST_TITLES = frozenset({"table of contents", "contents", "list of figures", "list of tables"})
    _FIG_CAP_RE = re.compile(r"^(?:Figure|Fig\.?)\s*([0-9A-Za-z.\-]+)?\s*[:.\-–—]?\s*(.*)$", re.IGNORECASE)
    _TAB_CAP_RE = re.compile(r"^(?:Table|Tab\.?)\s*([0-9A-Za-z.\-]+)?\s*[:.\-–—]?\s*(.*)$", re.IGNORECASE)

    _SAFE_DOCX_IMAGE_EXTS = frozenset({
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".svg",
    })
    _MAX_SINGLE_MEDIA_BYTES = 32 * 1024 * 1024
    _MAX_TOTAL_MEDIA_BYTES = 128 * 1024 * 1024

    with tempfile.TemporaryDirectory(prefix="mw_docx_split_media_") as media_tmp:
        rid_to_file: Dict[str, str] = {}
        media_idx = 0
        total_media_bytes = 0
        for rid, rel in doc.part.rels.items():
            if getattr(rel, "is_external", False):
                continue
            if "image" in str(getattr(rel, "reltype", "")):
                part = getattr(rel, "target_part", None)
                if part is not None and hasattr(part, "blob"):
                    blob = part.blob
                    if not isinstance(blob, (bytes, bytearray)) or len(blob) > _MAX_SINGLE_MEDIA_BYTES:
                        raise ValueError(f"Embedded DOCX image exceeds safe size limit ({_MAX_SINGLE_MEDIA_BYTES} bytes).")
                    total_media_bytes += len(blob)
                    if total_media_bytes > _MAX_TOTAL_MEDIA_BYTES:
                        raise ValueError(f"Embedded DOCX media exceeds total safe size limit ({_MAX_TOTAL_MEDIA_BYTES} bytes).")
                    raw_ext = os.path.splitext(str(getattr(part, "partname", "img.png")))[1].lower()
                    safe_ext = raw_ext if raw_ext in _SAFE_DOCX_IMAGE_EXTS else ".png"
                    media_idx += 1
                    # Never trust XML rId or partname as a filesystem path (RT12-C1 arbitrary-write guard).
                    img_file = os.path.join(media_tmp, f"media_{media_idx:05d}{safe_ext}")
                    with open(img_file, "wb") as fh:
                        fh.write(blob)
                    rid_to_file[rid] = img_file

        # Walk body children into ordered chapters (preserving Front Matter and native OMML equations!)
        import copy as _copy

        _FRONTMATTER_H1 = frozenset({
            "declaration", "declarations", "plagiarism declaration", "dedication",
            "abstract", "acknowledgements", "acknowledgments", "preface",
            "nomenclature", "nomenclature and abbreviations", "list of abbreviations",
            "abbreviations", "publications and presentations",
        })
        chapters: List[Dict[str, Any]] = []
        current: Optional[Dict[str, Any]] = None
        skip_list_section = False
        pending_table_caption: Optional[str] = None
        saw_main_chapter = False

        body_children = list(doc.element.body)
        idx_child = 0
        while idx_child < len(body_children):
            el = body_children[idx_child]
            tag = el.tag.rsplit("}", 1)[-1]

            if tag == "p":
                txt = _p_text(el)
                hlvl = _heading_level(el)
                rids = _extract_image_rids(el)
                has_omml = _p_has_omml(el)

                ppr_el = el.find(f"{{{w_ns}}}pPr")
                pstyle_el = ppr_el.find(f"{{{w_ns}}}pStyle") if ppr_el is not None else None
                pstyle_val = (pstyle_el.get(f"{{{w_ns}}}val") or "").strip().lower() if pstyle_el is not None else ""
                if (hlvl == 1 or pstyle_val in ("tocheading", "toc heading")) and txt.lower() in _SKIP_LIST_TITLES:
                    skip_list_section = True
                    idx_child += 1
                    continue

                if hlvl == 1 and txt:
                    skip_list_section = False
                    pending_table_caption = None
                    low_h = txt.strip().lower()
                    is_fm_h1 = (not saw_main_chapter) and (
                        low_h in _FRONTMATTER_H1 or low_h.startswith("nomenclature")
                    )
                    if is_fm_h1:
                        if current is None or not current.get("is_frontmatter"):
                            current = {"title": "Front Matter", "is_frontmatter": True, "items": []}
                            chapters.append(current)
                        current["items"].append({"kind": "heading", "level": 1, "text": txt})
                        idx_child += 1
                        continue
                    saw_main_chapter = True
                    current = {"title": txt, "is_frontmatter": False, "items": []}
                    chapters.append(current)
                    current["items"].append({"kind": "heading", "level": 1, "text": txt})
                    idx_child += 1
                    continue

                if skip_list_section:
                    idx_child += 1
                    continue

                if current is None and (txt or rids or has_omml):
                    # Pre-H1 content (e.g. Title Page with university crest) belongs in Front Matter
                    current = {"title": "Front Matter", "is_frontmatter": True, "items": []}
                    chapters.append(current)

                if rids and current is not None:
                    cap_txt = txt
                    # Peek next paragraph for Figure caption if current paragraph had no text
                    if not cap_txt and idx_child + 1 < len(body_children):
                        nxt = body_children[idx_child + 1]
                        if nxt.tag.rsplit("}", 1)[-1] == "p":
                            nxt_txt = _p_text(nxt)
                            if _FIG_CAP_RE.match(nxt_txt):
                                cap_txt = nxt_txt
                                idx_child += 1
                    for rid in rids:
                        if rid in rid_to_file:
                            current["items"].append({
                                "kind": "figure",
                                "path": rid_to_file[rid],
                                "caption": cap_txt.strip(),
                            })
                    idx_child += 1
                    continue

                if has_omml and current is not None:
                    # Preserve full paragraph XML (including native <m:oMath> / <m:oMathPara> runs!)
                    current["items"].append({"kind": "raw_p_xml", "el": _copy.deepcopy(el)})
                    idx_child += 1
                    continue

                if hlvl is not None and txt and current is not None:
                    pending_table_caption = None
                    current["items"].append({"kind": "heading", "level": hlvl, "text": txt})
                elif txt and current is not None:
                    # Check if this paragraph is a Table caption immediately preceding a w:tbl
                    if _TAB_CAP_RE.match(txt) and idx_child + 1 < len(body_children) and body_children[idx_child + 1].tag.rsplit("}", 1)[-1] == "tbl":
                        pending_table_caption = txt
                    else:
                        current["items"].append({"kind": "paragraph", "text": txt})

            elif tag == "tbl" and not skip_list_section:
                if _is_equation_layout_table(el):
                    if current is None:
                        current = {"title": "Chapter 1", "is_frontmatter": False, "items": [{"kind": "heading", "level": 1, "text": "Chapter 1"}]}
                        chapters.append(current)
                    current["items"].append({"kind": "raw_tbl_xml", "el": _copy.deepcopy(el)})
                    idx_child += 1
                    continue
                rows = _extract_table_rows(el)
                if rows:
                    if current is None:
                        current = {"title": "Chapter 1", "is_frontmatter": False, "items": [{"kind": "heading", "level": 1, "text": "Chapter 1"}]}
                        chapters.append(current)
                    cap = pending_table_caption
                    pending_table_caption = None
                    if not cap and idx_child + 1 < len(body_children):
                        nxt = body_children[idx_child + 1]
                        if nxt.tag.rsplit("}", 1)[-1] == "p":
                            nxt_txt = _p_text(nxt)
                            if _TAB_CAP_RE.match(nxt_txt):
                                cap = nxt_txt
                                idx_child += 1
                    current["items"].append({"kind": "table", "rows": rows, "caption": (cap or "").strip()})

            idx_child += 1

        if not chapters:
            chapters = [{"title": "Chapter 1", "is_frontmatter": False, "items": [{"kind": "heading", "level": 1, "text": "Chapter 1"}]}]

        emitted: List[Dict[str, Any]] = []
        ch_num_counter = 0
        for ch in chapters:
            is_fm = bool(ch.get("is_frontmatter"))
            if is_fm and len(chapters) > 1:
                idx = 0
                ch_title = "Front Matter"
                slug = "front_matter"
            else:
                ch_num_counter += 1
                idx = ch_num_counter
                ch_title = str(ch["title"]).strip()
                slug = _slugify_chapter(ch_title, idx)
            out_docx = os.path.join(chapters_out_dir, f"{idx:02d}_{slug}.docx")

            # Build chapter-scoped TOC, LOF, LOT entry lists
            toc_entries: List[Dict[str, Any]] = []
            lof_entries: List[Dict[str, Any]] = []
            lot_entries: List[Dict[str, Any]] = []
            fig_n = 0
            tab_n = 0
            for item in ch["items"]:
                if item["kind"] == "heading" and int(item["level"]) <= 3:
                    toc_entries.append({"level": int(item["level"]), "title": item["text"], "number": "", "page": ""})
                elif item["kind"] == "figure" and item["caption"]:
                    fig_n += 1
                    m = _FIG_CAP_RE.match(item["caption"])
                    raw_num = (m.group(1) or "").strip(" .:-") if m else ""
                    fnum = raw_num if raw_num else f"{idx}.{fig_n}"
                    full_cap = m.group(2).strip() if (m and m.group(2)) else item["caption"]
                    short_cap = re.split(r"\.(?:\s+|$)", full_cap)[0].strip()[:120]
                    lof_entries.append({"level": 1, "number": f"Figure {fnum}", "title": short_cap, "page": ""})
                elif item["kind"] == "table" and item["caption"]:
                    tab_n += 1
                    m = _TAB_CAP_RE.match(item["caption"])
                    raw_num = (m.group(1) or "").strip(" .:-") if m else ""
                    tnum = raw_num if raw_num else f"{idx}.{tab_n}"
                    full_cap = m.group(2).strip() if (m and m.group(2)) else item["caption"]
                    short_cap = re.split(r"\.(?:\s+|$)", full_cap)[0].strip()[:120]
                    lot_entries.append({"level": 1, "number": f"Table {tnum}", "title": short_cap, "page": ""})

            builder = DocxBuilder(title=ch_title, render_dpi=render_dpi)
            try:
                builder.add_toc_section("Table of Contents", toc_entries)
                builder.add_toc_section("List of Figures", lof_entries)
                builder.add_toc_section("List of Tables", lot_entries)

                fig_i = 0
                tab_i = 0
                for item in ch["items"]:
                    kind = item["kind"]
                    if kind == "heading":
                        builder.add_heading(item["text"], level=int(item["level"]))
                    elif kind == "paragraph":
                        builder.add_paragraph(item["text"])
                    elif kind in ("raw_p_xml", "raw_tbl_xml"):
                        # Clone native OMML paragraph or equation layout table directly into body
                        # (strip any inline <w:sectPr> so split chapter page geometry stays clean).
                        cloned = _copy.deepcopy(item["el"])
                        for sp in list(cloned.findall(f".//{{{w_ns}}}sectPr")):
                            parent_sp = sp.getparent()
                            if parent_sp is not None:
                                parent_sp.remove(sp)
                        body_el = builder.doc.element.body
                        sect_tail = body_el.find(f"{{{w_ns}}}sectPr")
                        if sect_tail is not None:
                            sect_tail.addprevious(cloned)
                        else:
                            body_el.append(cloned)
                        builder._has_body_content = True
                    elif kind == "figure":
                        if item["caption"]:
                            fig_i += 1
                            m = _FIG_CAP_RE.match(item["caption"])
                            raw_num = (m.group(1) or "").strip(" .:-") if m else ""
                            fnum = raw_num if raw_num else f"{idx}.{fig_i}"
                            clean_cap = m.group(2).strip() if (m and m.group(2)) else item["caption"]
                            short_cap = re.split(r"\.(?:\s+|$)", clean_cap)[0].strip()[:120]
                            builder.add_image(
                                item["path"],
                                caption=clean_cap,
                                fig_num=fnum,
                                short_caption=short_cap,
                            )
                        else:
                            builder.add_image(item["path"], caption=None)
                    elif kind == "table":
                        if item["caption"]:
                            tab_i += 1
                            m = _TAB_CAP_RE.match(item["caption"])
                            raw_num = (m.group(1) or "").strip(" .:-") if m else ""
                            tnum = raw_num if raw_num else f"{idx}.{tab_i}"
                            clean_cap = m.group(2).strip() if (m and m.group(2)) else item["caption"]
                            short_cap = re.split(r"\.(?:\s+|$)", clean_cap)[0].strip()[:120]
                            builder.add_table(
                                caption=clean_cap,
                                rows=item["rows"],
                                tab_num=tnum,
                                short_caption=short_cap,
                            )
                        else:
                            builder.add_table(caption=None, rows=item["rows"])
                builder.save(out_docx)
            finally:
                builder.cleanup()

            emitted.append(
                {
                    "index": idx,
                    "title": ch_title,
                    "slug": slug,
                    "docx_path": os.path.abspath(out_docx),
                    "bytes": os.path.getsize(out_docx),
                    "headings": len(toc_entries),
                    "figures": fig_n,
                    "tables": tab_n,
                    "has_toc": True,
                    "has_lof": True,
                    "has_lot": True,
                }
            )
        return emitted


def thesis_command(args: argparse.Namespace) -> int:
    """Unified PhD thesis pipeline supporting .tex/LaTeX dir, Overleaf .zip, and full .docx."""
    import shutil
    import tempfile

    as_json = _as_json(args)
    input_path = args.input
    if not os.path.exists(input_path):
        return _emit_error(f"Thesis input not found: {input_path}", as_json=as_json, code="FILE_NOT_FOUND", exit_code=1)

    if os.path.isdir(input_path):
        input_format = "latex_dir"
    elif input_path.lower().endswith(".zip"):
        input_format = "overleaf_zip"
    elif input_path.lower().endswith(".docx"):
        input_format = "docx"
    elif input_path.lower().endswith(".tex"):
        input_format = "latex_file"
    else:
        return _emit_error(
            f"Unsupported thesis input format: {input_path} (expected .tex, LaTeX directory, Overleaf .zip, or .docx).",
            as_json=as_json,
            code="UNSUPPORTED_THESIS_INPUT",
            exit_code=1,
        )

    fig_dir, fig_files = _list_asset_dir(getattr(args, "figures_dir", None))
    tab_dir, tab_files = _list_asset_dir(getattr(args, "tables_dir", None))

    out_dir = os.path.abspath(args.out_dir or os.path.join(os.getcwd(), "multiwriter_thesis_output"))
    os.makedirs(out_dir, exist_ok=True)
    raw_stem = args.stem or os.path.splitext(os.path.basename(os.path.normpath(input_path)))[0] or "thesis"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_stem).strip("._") or "thesis"

    do_docx = bool(getattr(args, "docx", False))
    do_split_frontmatter = bool(getattr(args, "split_frontmatter", False))
    do_split = bool(getattr(args, "split", False)) or do_split_frontmatter
    do_pdf = bool(getattr(args, "pdf", False))
    if not (do_docx or do_split or do_pdf):
        if getattr(args, "command", "") == "split-chapters" or input_format == "docx":
            do_split = True
        else:
            do_docx = True

    full_docx_path: Optional[str] = None
    full_pdf_path: Optional[str] = None
    pdf_info: Optional[Dict[str, Any]] = None
    chapters_info: List[Dict[str, Any]] = []
    audit_info: Optional[Dict[str, Any]] = None
    parity_info: Optional[Dict[str, Any]] = None

    from multiwriter.compiler import (
        compile_overleaf_docx,
        compile_overleaf_pdf,
        convert_docx_to_pdf_libreoffice,
        render_docx_to_builtin_pdf,
    )

    if input_format == "docx":
        _validate_docx_archive_safe(input_path)
        if do_docx:
            full_docx_path = os.path.join(out_dir, f"{stem}.docx")
            if os.path.abspath(input_path) != os.path.abspath(full_docx_path):
                shutil.copy2(input_path, full_docx_path)
        if do_split:
            chapters_dir = os.path.join(out_dir, "chapters")
            chapters_info = _split_docx_thesis_to_chapter_docxs(
                input_path,
                chapters_dir,
                render_dpi=int(args.dpi),
            )
        if do_pdf:
            full_pdf_path = os.path.join(out_dir, f"{stem}.pdf")
            engine_req = getattr(args, "pdf_engine", "auto") or "auto"
            used_engine = "builtin"
            if engine_req in ("auto", "docx-exact"):
                lo_res = convert_docx_to_pdf_libreoffice(input_path, full_pdf_path, timeout_sec=int(args.timeout))
                if lo_res.get("passed"):
                    used_engine = "libreoffice"
                    pdf_info = lo_res
            if pdf_info is None:
                render_docx_to_builtin_pdf(input_path, full_pdf_path)
                pdf_info = {"passed": True, "engine": used_engine, "output_pdf": full_pdf_path}
    else:
        with tempfile.TemporaryDirectory(prefix="mw_thesis_stage_") as stage_dir:
            staged_source = _stage_latex_thesis_source(
                input_path,
                input_format,
                stage_dir,
                figures_dir=fig_dir,
                tables_dir=tab_dir,
                texmf_dir=getattr(args, "texmf_dir", None),
            )
            full_docx_res: Optional[Dict[str, Any]] = None
            if do_docx or (do_pdf and (args.pdf_engine in ("docx-exact", "builtin"))):
                target_docx = os.path.join(out_dir, f"{stem}.docx")
                full_docx_res = compile_overleaf_docx(
                    source_path=staged_source,
                    output_docx=target_docx,
                    aux_path=getattr(args, "aux", None),
                    extra_bib=getattr(args, "bib", None),
                    title_override=getattr(args, "title", None),
                    render_dpi=int(args.dpi),
                )
                if do_docx:
                    full_docx_path = target_docx
                docx_for_pdf = target_docx
            else:
                docx_for_pdf = None

            if do_pdf:
                full_pdf_path = os.path.join(out_dir, f"{stem}.pdf")
                pdf_info = compile_overleaf_pdf(
                    source_path=staged_source,
                    output_pdf=full_pdf_path,
                    timeout_sec=int(args.timeout),
                    pdf_engine=getattr(args, "pdf_engine", "auto") or "auto",
                    docx_path=docx_for_pdf,
                )

            if do_split:
                chapters_dir = os.path.join(out_dir, "chapters")
                chapters_info = _split_latex_thesis_to_chapter_docxs(
                    staged_source,
                    chapters_dir,
                    extra_bib=getattr(args, "bib", None),
                    aux_path=getattr(args, "aux", None),
                    render_dpi=int(args.dpi),
                    split_frontmatter=do_split_frontmatter,
                    full_toc_entries=(full_docx_res.get("toc_entries") if full_docx_res else None),
                    full_lof_entries=(full_docx_res.get("lof_entries") if full_docx_res else None),
                    full_lot_entries=(full_docx_res.get("lot_entries") if full_docx_res else None),
                )

    if getattr(args, "audit", False):
        if full_docx_path and os.path.isfile(full_docx_path):
            from multiwriter.auditor.openxml_compliance import audit_openxml_compliance

            audit_info = audit_openxml_compliance(full_docx_path)
        if full_pdf_path and full_docx_path and os.path.isfile(full_pdf_path) and os.path.isfile(full_docx_path):
            from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity

            parity_info = audit_pdf_docx_parity(full_pdf_path, full_docx_path)

    pdf_ok = True if pdf_info is None else bool(pdf_info.get("passed", os.path.isfile(full_pdf_path or "")))
    payload = {
        "ok": pdf_ok,
        "input": os.path.abspath(input_path),
        "input_format": input_format,
        "out_dir": out_dir,
        "stem": stem,
        "figures_dir": fig_dir,
        "figures_count": len(fig_files),
        "tables_dir": tab_dir,
        "tables_count": len(tab_files),
        "full_docx": os.path.abspath(full_docx_path) if full_docx_path and os.path.isfile(full_docx_path) else None,
        "full_pdf": os.path.abspath(full_pdf_path) if full_pdf_path and os.path.isfile(full_pdf_path) else None,
        "pdf_compile": pdf_info,
        "chapter_count": len(chapters_info),
        "chapters": chapters_info,
        "openxml_audit": audit_info,
        "parity_audit": parity_info,
    }
    if as_json:
        _emit_json(payload)
    else:
        print(f"Multi-Writer Thesis Pipeline [{input_format}] -> {out_dir}")
        if payload["full_docx"]:
            print(f"  Full DOCX : {payload['full_docx']}")
        if payload["full_pdf"]:
            print(f"  Full PDF  : {payload['full_pdf']}")
        if chapters_info:
            print(f"  Chapters  : {len(chapters_info)} split .docx file(s) with scoped TOC/LOF/LOT")
            for ch in chapters_info:
                print(
                    f"    {ch['index']:02d}. {ch['title']} -> {ch['docx_path']} "
                    f"(headings={ch['headings']}, figs={ch['figures']}, tabs={ch['tables']})"
                )
    return 0 if payload["ok"] else 1


# ==============================================================================
# Argument Parser Construction (All 9 Existing + 29 Full-Suite Commands)
# ==============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="multiwriter",
        description=(
            "Multi-Writer: Full-Suite Headless Academic & Publishing CLI "
            "(Dual-Engine LaTeX PDF <-> Word DOCX + 23 Offline Studio Engines)"
        ),
    )
    parser.add_argument(
        "--json",
        dest="json_root",
        action="store_true",
        help="Emit machine-readable JSON output for any subcommand",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # ------------------------------------------------------------------
    # Existing 9 subcommands (5 top-level + 4 tex-cache actions)
    # ------------------------------------------------------------------
    build_p = subparsers.add_parser("build", help="Compile Overleaf .zip / project dir / .tex into native Word (.docx)")
    build_p.add_argument("input", help="Path to Overleaf .zip, LaTeX project directory, or .tex file")
    build_p.add_argument("-o", "--output", help="Path to output .docx file")
    build_p.add_argument("--bib", help="Optional extra .bib bibliography database")
    build_p.add_argument("--aux", help="Optional compiled LaTeX .aux file for exact label/number sync")
    build_p.add_argument("--title", help="Running header title override")
    build_p.add_argument("--dpi", type=int, default=300, help="Ghostscript PDF figure render DPI (default: 300)")
    _add_json_flag(build_p)
    build_p.set_defaults(func=build_command)

    dual_p = subparsers.add_parser("dual", help="Compile BOTH Overleaf PDF and native Word DOCX and certify parity")
    dual_p.add_argument("input", help="Path to Overleaf .zip, LaTeX project directory, or .tex file")
    dual_p.add_argument("-o", "--output-dir", help="Output directory for PDF, DOCX, and parity JSON report")
    dual_p.add_argument("--stem", help="Output filename stem (default: input filename stem)")
    dual_p.add_argument("--dpi", type=int, default=300, help="Ghostscript PDF figure render DPI (default: 300)")
    dual_p.add_argument("--timeout", type=int, default=300, help="LaTeX compilation timeout in seconds (default: 300)")
    dual_p.add_argument(
        "--pdf-engine",
        choices=["auto", "latex", "tectonic", "docx-exact", "builtin"],
        default="auto",
        help="PDF compilation engine (auto, latex, tectonic, docx-exact, builtin; default: auto)",
    )
    _add_json_flag(dual_p)
    dual_p.set_defaults(func=dual_command)

    audit_p = subparsers.add_parser("audit", help="Audit OpenXML schema, style, and font consistency of a .docx file")
    audit_p.add_argument("docx", help="Path to .docx file to audit")
    _add_json_flag(audit_p)
    audit_p.set_defaults(func=audit_command)

    parity_p = subparsers.add_parser("parity", help="Verify structural, numerical, and textual parity between PDF and DOCX")
    parity_p.add_argument("pdf", help="Path to compiled PDF")
    parity_p.add_argument("docx", help="Path to generated DOCX")
    _add_json_flag(parity_p)
    parity_p.set_defaults(func=parity_command)

    tex_cache_p = subparsers.add_parser(
        "tex-cache",
        help="Inspect, verify, export, or import air-gapped offline TeX/CTAN cache bundles",
    )
    tex_cache_sub = tex_cache_p.add_subparsers(dest="tex_cache_action", required=True)

    tc_inspect = tex_cache_sub.add_parser("inspect", help="Inspect local TeX/Typst binaries and critical CTAN packages")
    tc_inspect.add_argument("--cache-dir", action="append", default=[], help="Optional local TeX cache directory to include")
    _add_json_flag(tc_inspect)
    tc_inspect.set_defaults(func=tex_cache_command)

    tc_verify = tex_cache_sub.add_parser("verify", help="Verify 100%% offline air-gap TeX compilation readiness")
    tc_verify.add_argument("--packages", nargs="+", help="Optional explicit list of required CTAN packages")
    tc_verify.add_argument("--cache-dir", action="append", default=[], help="Optional local TeX cache directory to include")
    tc_verify.add_argument("--strict", action="store_true", help="Exit non-zero if air-gap readiness is incomplete")
    _add_json_flag(tc_verify)
    tc_verify.set_defaults(func=tex_cache_command)

    tc_export = tex_cache_sub.add_parser("export", help="Export local TeX/Tectonic/CTAN cache dirs to SHA-256 .tar.gz bundle")
    tc_export.add_argument("--source", action="append", nargs="+", required=True, help="Source cache directory(ies) to bundle")
    tc_export.add_argument("--out", required=True, help="Output .tar.gz cache bundle path")
    _add_json_flag(tc_export)
    tc_export.set_defaults(func=tex_cache_command)

    tc_import = tex_cache_sub.add_parser("import", help="Verify and import a TeX cache .tar.gz bundle safely into target dir")
    tc_import.add_argument("--bundle", required=True, help="Input .tar.gz cache bundle path")
    tc_import.add_argument("--target", required=True, help="Target extraction directory")
    tc_import.add_argument("--no-verify-sha256", action="store_true", help="Skip MANIFEST.json SHA-256 verification")
    _add_json_flag(tc_import)
    tc_import.set_defaults(func=tex_cache_command)

    # ------------------------------------------------------------------
    # 1. `pdf` (PaperScope)
    # ------------------------------------------------------------------
    pdf_p = subparsers.add_parser("pdf", help="PaperScope PDF toolkit (info, merge, split, rotate, stamp, annotate, scrub, extract-text)")
    pdf_sub = pdf_p.add_subparsers(dest="pdf_action", required=True)

    p_info = pdf_sub.add_parser("info", help="Inspect PDF structure, page count, rotations, and metadata")
    p_info.add_argument("input", help="Input PDF path")
    _add_json_flag(p_info)
    p_info.set_defaults(func=pdf_command)

    p_merge = pdf_sub.add_parser("merge", help="Merge 2+ PDF files atomically")
    p_merge.add_argument("inputs", nargs="+", help="Two or more input PDF paths")
    p_merge.add_argument("-o", "--output", required=True, help="Output merged PDF path")
    p_merge.add_argument("--title", help="Optional output PDF title")
    p_merge.add_argument("--no-preserve-metadata", action="store_true", help="Do not copy source metadata")
    _add_json_flag(p_merge)
    p_merge.set_defaults(func=pdf_command)

    p_split = pdf_sub.add_parser("split", help="Extract selected pages or split PDF into chunks")
    p_split.add_argument("input", help="Input PDF path")
    p_split.add_argument("--pages", help="1-based page specification (e.g. '1-2,4')")
    p_split.add_argument("-o", "--output", help="Output extracted PDF path (with --pages)")
    p_split.add_argument("--chunk-size", type=int, help="Pages per chunk (with --out-dir)")
    p_split.add_argument("--out-dir", help="Output directory for chunked PDFs")
    p_split.add_argument("--prefix", default="chunk", help="Chunk filename prefix (default: chunk)")
    _add_json_flag(p_split)
    p_split.set_defaults(func=pdf_command)

    p_rot = pdf_sub.add_parser("rotate", help="Rotate and/or reorder PDF pages")
    p_rot.add_argument("input", help="Input PDF path")
    p_rot.add_argument("-o", "--output", required=True, help="Output PDF path")
    p_rot.add_argument("--angle", type=int, default=90, help="Rotation angle in degrees (multiple of 90, default: 90)")
    p_rot.add_argument("--pages", help="1-based page specification to rotate (default: all)")
    p_rot.add_argument("--order", help="Optional comma-separated 1-based page order (e.g. '2,1')")
    p_rot.add_argument("--relative", action="store_true", help="Apply rotation relative to current page /Rotate")
    _add_json_flag(p_rot)
    p_rot.set_defaults(func=pdf_command)

    p_stamp = pdf_sub.add_parser("stamp", help="Stamp watermark, running header/footer, or page numbers onto PDF")
    p_stamp.add_argument("input", help="Input PDF path")
    p_stamp.add_argument("-o", "--output", required=True, help="Output stamped PDF path")
    p_stamp.add_argument("--watermark", help="Diagonal watermark text")
    p_stamp.add_argument("--header", help="Running header text")
    p_stamp.add_argument("--footer", help="Running footer text")
    p_stamp.add_argument("--page-numbers", action="store_true", help="Overlay 'Page X of Y' footer numbers")
    p_stamp.add_argument("--opacity", type=float, default=0.22, help="Watermark opacity (default: 0.22)")
    p_stamp.add_argument("--angle", type=float, default=45.0, help="Watermark angle in degrees (default: 45.0)")
    p_stamp.add_argument("--pages", help="Optional 1-based page spec to stamp")
    _add_json_flag(p_stamp)
    p_stamp.set_defaults(func=pdf_command)

    p_ann = pdf_sub.add_parser("annotate", help="Add or extract ISO 32000 PDF annotations")
    p_ann.add_argument("input", help="Input PDF path")
    p_ann.add_argument("-o", "--output", help="Output annotated PDF path")
    p_ann.add_argument("--extract", action="store_true", help="Extract existing annotations instead of writing")
    p_ann.add_argument("--include-popups", action="store_true", help="Include /Popup annotations when extracting")
    p_ann.add_argument("--page", type=int, default=1, help="1-based target page (default: 1)")
    p_ann.add_argument("--subtype", default="Text", help="Annotation subtype (Text, Highlight, FreeText, etc.)")
    p_ann.add_argument("--contents", "--text", dest="contents", default="", help="Annotation text content")
    p_ann.add_argument("--author", default="", help="Annotation author")
    p_ann.add_argument("--color", default="yellow", help="Annotation colour name or hex")
    p_ann.add_argument("--rect", help="Optional bounding rectangle 'x1,y1,x2,y2'")
    p_ann.add_argument("--annotations-json", help="Optional JSON file containing an array of annotations")
    _add_json_flag(p_ann)
    p_ann.set_defaults(func=pdf_command)

    p_scrub = pdf_sub.add_parser("scrub", help="Scrub PDF /Info, XMP metadata, and /PieceInfo for blind review")
    p_scrub.add_argument("input", help="Input PDF path")
    p_scrub.add_argument("-o", "--output", required=True, help="Output scrubbed PDF path")
    p_scrub.add_argument("--scrub-authors", action="store_true", help="Also anonymise annotation author names")
    p_scrub.add_argument("--keep-piece-info", action="store_true", help="Preserve /PieceInfo private app data")
    _add_json_flag(p_scrub)
    p_scrub.set_defaults(func=pdf_command)

    p_txt = pdf_sub.add_parser("extract-text", help="Extract per-page plain text from a PDF")
    p_txt.add_argument("input", help="Input PDF path")
    p_txt.add_argument("--pages", help="Optional 1-based page specification")
    p_txt.add_argument("-o", "--output", help="Optional output plain-text file")
    _add_json_flag(p_txt)
    p_txt.set_defaults(func=pdf_command)

    # ------------------------------------------------------------------
    # 2. `smartart` (Schematica)
    # ------------------------------------------------------------------
    sa_p = subparsers.add_parser("smartart", help="Schematica SmartArt: 9 pure-SVG vector layouts")
    sa_p.add_argument("--list", action="store_true", help="List all 9 SmartArt layouts and palettes")
    sa_p.add_argument("--layout", default="chevron_process", help="SmartArt layout ID (default: chevron_process)")
    sa_p.add_argument("--palette", default="okabe_ito", help="Colour palette (default: okabe_ito)")
    sa_p.add_argument("--title", default="", help="Optional diagram title")
    sa_p.add_argument("--outline", help="Inline bulleted outline string")
    sa_p.add_argument("--input", help="Path to outline text/Markdown file")
    sa_p.add_argument("--items", nargs="+", help="List of node labels (shorthand for bullet outline)")
    sa_p.add_argument("--width", type=int, default=960, help="SVG width in px (default: 960)")
    sa_p.add_argument("--height", type=int, default=None, help="Optional SVG height in px")
    sa_p.add_argument("-o", "--output", help="Optional output .svg path")
    sa_p.add_argument("--pdf", help="Optional companion 0-Type-3 vector .pdf output path")
    sa_p.add_argument("--png", help="Optional companion raster .png output path")
    sa_p.add_argument("--dpi", type=int, default=600, help="Companion PNG DPI (default: 600)")
    _add_json_flag(sa_p)
    sa_p.set_defaults(func=smartart_command)

    # ------------------------------------------------------------------
    # 3. `mermaid` (Schematica)
    # ------------------------------------------------------------------
    mm_p = subparsers.add_parser("mermaid", help="Schematica Mermaid: offline SVG/PNG diagram renderer")
    mm_p.add_argument("input", nargs="?", help="Input .mmd/.txt Mermaid diagram file")
    mm_p.add_argument("--code", help="Inline Mermaid diagram source")
    mm_p.add_argument("--theme", default="light", help="Diagram theme (light, dark, sepia, neutral; default: light)")
    mm_p.add_argument("--no-mmdc", action="store_true", help="Force built-in pure-Python SVG compiler")
    mm_p.add_argument("--inspect-only", action="store_true", help="Only inspect diagram family and metrics")
    mm_p.add_argument("-o", "--output", help="Optional output .svg file path")
    mm_p.add_argument("--pdf", help="Optional companion 0-Type-3 vector .pdf output path")
    mm_p.add_argument("--png", help="Optional companion raster .png output path (requires -o)")
    mm_p.add_argument("--dpi", type=int, default=600, help="Companion PNG DPI (default: 600)")
    _add_json_flag(mm_p)
    mm_p.set_defaults(func=mermaid_command)

    # ------------------------------------------------------------------
    # 4. `templates` (BlueprintShelf)
    # ------------------------------------------------------------------
    tpl_p = subparsers.add_parser("templates", help="BlueprintShelf: list, render, and mail-merge across 50 templates")
    tpl_sub = tpl_p.add_subparsers(dest="templates_action", required=True)

    t_list = tpl_sub.add_parser("list", help="List available BlueprintShelf document templates")
    t_list.add_argument("--category", help="Filter by category")
    t_list.add_argument("--search", help="Filter by search query")
    _add_json_flag(t_list)
    t_list.set_defaults(func=templates_command)

    t_render = tpl_sub.add_parser("render", help="Render a BlueprintShelf template for Markdown, LaTeX, or Word")
    t_render.add_argument("template_id", help="Template ID (use 'templates list' to inspect)")
    t_render.add_argument("--mode", choices=["markdown", "latex", "word"], default="markdown", help="Editor mode (default: markdown)")
    t_render.add_argument("-o", "--output", help="Optional output file path")
    _add_json_flag(t_render)
    t_render.set_defaults(func=templates_command)

    t_mm = tpl_sub.add_parser("mail-merge", help="Batch mail-merge template with CSV/TSV/JSON records")
    t_mm.add_argument("--template", help="Path to Markdown mail-merge template file")
    t_mm.add_argument("--template-id", help="BlueprintShelf template ID to use as base template")
    t_mm.add_argument("--template-text", help="Inline Markdown template text with {{field}} placeholders")
    t_mm.add_argument("--data", required=True, help="Path to .csv, .tsv, or .json records file")
    t_mm.add_argument("-o", "--output-dir", required=True, help="Output directory for merged files")
    t_mm.add_argument("--format", choices=["md", "docx", "odt"], default="md", help="Output format (default: md)")
    t_mm.add_argument("--filename-field", help="Optional record field name for output filenames")
    t_mm.add_argument("--title", default="Document", help="Document title metadata")
    t_mm.add_argument("--author", default="", help="Document author metadata")
    _add_json_flag(t_mm)
    t_mm.set_defaults(func=templates_command)

    # ------------------------------------------------------------------
    # 5. `vector-scale` & `dpi-check` (ChromaPlot)
    # ------------------------------------------------------------------
    vs_p = subparsers.add_parser("vector-scale", help="ChromaPlot physical media presets (Business Card -> ISO A0) & SVG optical audit")
    vs_p.add_argument("input", nargs="?", help="Optional input .svg file path")
    vs_p.add_argument("--svg", help="Optional inline SVG string")
    vs_p.add_argument("--list", action="store_true", help="List all 7 physical media presets")
    vs_p.add_argument("--medium", "--preset", dest="medium", default="a4_thesis", help="Physical medium preset ID (default: a4_thesis)")
    vs_p.add_argument("--bleed", "--include-bleed", dest="bleed", action="store_true", help="Include print trim bleed margins")
    vs_p.add_argument("--strict", action="store_true", help="Exit non-zero if SVG optical legibility audit fails")
    vs_p.add_argument("-o", "--output", help="Optional scaled output .svg path")
    _add_json_flag(vs_p)
    vs_p.set_defaults(func=vector_scale_command)

    dpi_p = subparsers.add_parser("dpi-check", help="ChromaPlot effective raster DPI verifier for physical print media")
    dpi_p.add_argument("image", nargs="?", help="Path to raster image (.png, .jpg, .webp, .bmp, .gif)")
    dpi_p.add_argument("--dimensions", help="Explicit pixel dimensions 'WxH' (e.g. '2400x1800')")
    dpi_p.add_argument("--width-mm", type=float, required=True, help="Placed physical width in millimetres")
    dpi_p.add_argument("--height-mm", type=float, required=True, help="Placed physical height in millimetres")
    dpi_p.add_argument("--medium", "--preset", dest="medium", default="a4_thesis", help="Target medium preset (default: a4_thesis)")
    dpi_p.add_argument("--strict", action="store_true", help="Exit non-zero if effective DPI fails minimum floor")
    _add_json_flag(dpi_p)
    dpi_p.set_defaults(func=dpi_check_command)

    # ------------------------------------------------------------------
    # 6. `stats` (InferLab)
    # ------------------------------------------------------------------
    st_p = subparsers.add_parser("stats", help="InferLab: descriptive, Welch t-test, correlation, OLS, ANOVA, PCA, VIF")
    st_sub = st_p.add_subparsers(dest="stats_action", required=True)

    st_desc = st_sub.add_parser("descriptive", help="Detailed descriptive statistics for numeric columns")
    st_desc.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_desc.add_argument("-c", "--column", help="Optional specific column (default: all numeric columns)")
    _add_json_flag(st_desc)
    st_desc.set_defaults(func=stats_command)

    st_tt = st_sub.add_parser("ttest", aliases=["t-test", "welch"], help="One-sample, paired, or Welch two-sample t-test")
    st_tt.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_tt.add_argument("--x", required=True, help="Primary numeric column")
    st_tt.add_argument("--y", help="Optional second numeric column")
    st_tt.add_argument("--group", help="Optional 2-level grouping column for --x")
    st_tt.add_argument("--mu", type=float, default=0.0, help="Null hypothesis mean (default: 0.0)")
    st_tt.add_argument("--paired", action="store_true", help="Run paired t-test")
    _add_json_flag(st_tt)
    st_tt.set_defaults(func=stats_command)

    st_cor = st_sub.add_parser("corr", aliases=["correlation"], help="Pearson correlation significance test")
    st_cor.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_cor.add_argument("--x", required=True, help="First numeric column")
    st_cor.add_argument("--y", required=True, help="Second numeric column")
    _add_json_flag(st_cor)
    st_cor.set_defaults(func=stats_command)

    st_ols = st_sub.add_parser("ols", aliases=["lm"], help="Ordinary Least Squares (or HC-robust) linear regression")
    st_ols.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_ols.add_argument("--formula", required=True, help="Model formula (e.g. 'y ~ x1 + x2')")
    st_ols.add_argument("--robust", action="store_true", help="Compute heteroskedasticity-robust standard errors")
    _add_json_flag(st_ols)
    st_ols.set_defaults(func=stats_command)

    st_an = st_sub.add_parser("anova", help="One-way ANOVA across groups or numeric columns")
    st_an.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_an.add_argument("--value", help="Numeric value column (paired with --group)")
    st_an.add_argument("--group", help="Categorical grouping column (paired with --value)")
    st_an.add_argument("--columns", nargs="+", help="Alternative: 2+ numeric columns treated as groups")
    _add_json_flag(st_an)
    st_an.set_defaults(func=stats_command)

    st_pca = st_sub.add_parser("pca", help="Principal Component Analysis (eigenvalues, variance, loadings)")
    st_pca.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_pca.add_argument("--columns", nargs="+", help="Numeric columns (default: all numeric columns)")
    _add_json_flag(st_pca)
    st_pca.set_defaults(func=stats_command)

    st_vif = st_sub.add_parser("vif", help="Variance Inflation Factors for multicollinearity diagnosis")
    st_vif.add_argument("input", help="Input .csv/.tsv/.json dataset")
    st_vif.add_argument("--columns", nargs="+", help="Numeric predictor columns (default: all numeric columns)")
    _add_json_flag(st_vif)
    st_vif.set_defaults(func=stats_command)

    # ------------------------------------------------------------------
    # 7. `sql` (StrataSQL)
    # ------------------------------------------------------------------
    sql_p = subparsers.add_parser("sql", help="StrataSQL: strictly read-only SQL against .sqlite/.db/.csv/.tsv")
    sql_p.add_argument("source", help="Primary .sqlite/.db/.csv/.tsv/.json data source")
    sql_p.add_argument("-q", "--query", help="Read-only SQL SELECT/WITH query")
    sql_p.add_argument("--table-name", help="Table name when loading CSV/TSV/JSON source")
    sql_p.add_argument("--table", action="append", default=[], help="Extra CSV/TSV dataset as NAME=PATH (repeatable)")
    sql_p.add_argument("--schema", action="store_true", help="Inspect attached database/table schema")
    sql_p.add_argument("--explain", action="store_true", help="Explain SQL query execution plan")
    sql_p.add_argument("--max-rows", type=int, default=10000, help="Maximum returned rows (default: 10000)")
    sql_p.add_argument("--timeout", type=float, default=10.0, help="Query timeout in seconds (default: 10.0)")
    sql_p.add_argument("-o", "--output", help="Optional output .csv/.tsv/.json/.xlsx file")
    _add_json_flag(sql_p)
    sql_p.set_defaults(func=sql_command)

    # ------------------------------------------------------------------
    # 8. `etl` (NodeStream)
    # ------------------------------------------------------------------
    etl_p = subparsers.add_parser("etl", help="NodeStream: KNIME-style CSV/TSV filter, mutate, deduplicate, aggregate ETL")
    etl_p.add_argument("input", help="Input .csv/.tsv/.json file")
    etl_p.add_argument("--cast", action="append", default=[], help="Type-cast column as 'COL:int|float|str' (repeatable)")
    etl_p.add_argument("--filter", action="append", default=[], help="Row filter expression 'COL OP VALUE' (repeatable)")
    etl_p.add_argument("--mutate", "--compute", dest="mutate", action="append", default=[], help="Compute column 'NEW=EXPR' (repeatable)")
    etl_p.add_argument("--deduplicate", nargs="*", default=None, help="Remove duplicate rows (optionally specify subset columns)")
    etl_p.add_argument("--group-by", help="Grouping column for aggregation")
    etl_p.add_argument("--agg-col", help="Numeric column to aggregate (with --group-by)")
    etl_p.add_argument("--agg-fn", choices=["sum", "mean", "count"], default="sum", help="Aggregation function (default: sum)")
    etl_p.add_argument("--select", "--columns", dest="select", nargs="+", help="Subset of columns to keep")
    etl_p.add_argument("--recipe", choices=["python", "sql"], help="Also export reproducible Python or SQL recipe")
    etl_p.add_argument("-o", "--output", help="Optional output .csv/.tsv/.json/.xlsx path")
    _add_json_flag(etl_p)
    etl_p.set_defaults(func=etl_command)

    # ------------------------------------------------------------------
    # 9. `calc` (CellMatrix)
    # ------------------------------------------------------------------
    calc_p = subparsers.add_parser("calc", help="CellMatrix: spreadsheet formula evaluation & .xlsx/.ods/.csv export")
    calc_p.add_argument("input", nargs="?", help="Optional input .xlsx/.csv/.tsv spreadsheet")
    calc_p.add_argument("--sheet", help="Target sheet name (default: active/first sheet)")
    calc_p.add_argument("--set", action="append", default=[], help="Set cell 'A1=10' or formula 'A3==SUM(A1:A2)' (repeatable)")
    calc_p.add_argument("--eval", help="Evaluate an Excel formula expression against the workbook")
    calc_p.add_argument("-o", "--output", help="Optional output .xlsx, .ods, .csv, or .tsv path")
    _add_json_flag(calc_p)
    calc_p.set_defaults(func=calc_command)

    # ------------------------------------------------------------------
    # 10. `table` (Tabularium)
    # ------------------------------------------------------------------
    tab_p = subparsers.add_parser("table", help="Tabularium: .csv/.tsv or --from-tex -> Booktabs LaTeX, Markdown, CSV, HTML with LOF/LOT caption")
    tab_p.add_argument("input", nargs="?", help="Input .csv/.tsv/.json file (omit when using --from-tex)")
    tab_p.add_argument("--from-tex", dest="from_tex", help="Parse authoritative table(s) directly from a LaTeX .tex file")
    tab_p.add_argument("--table-index", dest="table_index", type=int, default=None, help="0-based table index inside --from-tex")
    tab_p.add_argument("--all-tables", dest="all_tables", action="store_true", help="Export all tables found inside --from-tex")
    tab_p.add_argument("--env", choices=["tabular", "tabularx", "longtable", "xltabular"], help="Explicit LaTeX table environment")
    tab_p.add_argument("--fit-to-width", dest="fit_to_width", action="store_true", help="Fit wide tabular cleanly inside \\linewidth")
    tab_p.add_argument("--font-size", dest="font_size", help="Optional LaTeX font size (tiny, scriptsize, footnotesize, small, normalsize)")
    tab_p.add_argument("-f", "--format", choices=["latex", "booktabs", "markdown", "md", "csv", "tsv", "html", "docx", "xlsx"], default="latex", help="Output format (default: latex)")
    tab_p.add_argument("--caption", default="Dataset Summary", help="Full table caption")
    tab_p.add_argument("--short-caption", default="", help="Short LOT/LOF caption for \\caption[short]{full}")
    tab_p.add_argument("--label", default="tab:dataset", help="LaTeX \\label{...} (default: tab:dataset)")
    tab_p.add_argument("--columns", nargs="+", help="Optional column subset")
    tab_p.add_argument("--max-rows", type=int, default=None, help="Optional maximum rows to include")
    tab_p.add_argument("--landscape", action="store_true", help="Emit sidewaystable/landscape layout")
    tab_p.add_argument("--standalone", action="store_true", help="Emit standalone HTML document (with --format html)")
    tab_p.add_argument("-o", "--output", help="Optional output file path")
    _add_json_flag(tab_p)
    tab_p.set_defaults(func=table_command)

    # ------------------------------------------------------------------
    # 11. `chart` (ChromaPlot)
    # ------------------------------------------------------------------
    ch_p = subparsers.add_parser("chart", help="ChromaPlot: publication SVG/PDF/PNG chart generator (CSV or multi-panel --spec JSON)")
    ch_p.add_argument("input", nargs="?", help="Input .csv/.tsv/.json dataset (omit when using --spec)")
    ch_p.add_argument("--spec", help="Rich declarative single- or multi-panel chart JSON specification")
    ch_p.add_argument("-o", "--output", help="Output .svg, .pdf, or .png file path")
    ch_p.add_argument("--svg", help="Companion vector .svg output path (with --spec)")
    ch_p.add_argument("--pdf", help="Companion Type-42 vector .pdf output path (with --spec)")
    ch_p.add_argument("--png", help="Companion lossless .png output path (with --spec)")
    ch_p.add_argument("--html", help="Companion zero-CDN interactive HTML5 output path (with --spec)")
    ch_p.add_argument("--pgfplots", help="Companion LaTeX TikZ/PGFPlots .tex output path (with --spec)")
    ch_p.add_argument("--format", choices=["svg", "pdf", "png", "html"], help="Output format (auto-detected from -o extension)")
    ch_p.add_argument("--type", "--chart-type", dest="chart_type", default="bar", help="Chart type (bar, line, scatter, hist, box, violin, etc.)")
    ch_p.add_argument("--x", help="X-axis column name")
    ch_p.add_argument("--y", help="Y-axis column name")
    ch_p.add_argument("--color", help="Optional colour/group column")
    ch_p.add_argument("--title", default="Visual Analytics", help="Chart title")
    ch_p.add_argument("--subtitle", default="", help="Optional chart subtitle")
    ch_p.add_argument("--x-label", help="Custom X-axis label")
    ch_p.add_argument("--y-label", help="Custom Y-axis label")
    ch_p.add_argument("--caption", default="", help="Optional full figure caption")
    ch_p.add_argument("--short-caption", default="", help="Optional LOF short figure caption")
    ch_p.add_argument("--label", default="", help="Optional LaTeX figure label")
    ch_p.add_argument("--palette", default="okabe_ito", help="Palette name (default: okabe_ito)")
    ch_p.add_argument("--theme", choices=["light", "dark"], default="light", help="Chart theme (default: light)")
    ch_p.add_argument("--medium", "--medium-preset", dest="medium", help="Optional physical medium preset ID")
    ch_p.add_argument("--dpi", type=int, default=600, help="Raster DPI for PNG output (default: 600)")
    _add_json_flag(ch_p)
    ch_p.set_defaults(func=chart_command)

    # ------------------------------------------------------------------
    # 12. `ai-skills` (ScribeMind)
    # ------------------------------------------------------------------
    ai_p = subparsers.add_parser("ai-skills", help="ScribeMind: list, route, run built-in skills & check Turbo-Eco q8_0 runtime status")
    ai_sub = ai_p.add_subparsers(dest="ai_skills_action", required=True)

    ai_list = ai_sub.add_parser("list", help="List all built-in (and optional project custom) ScribeMind skills")
    ai_list.add_argument("--suite", help="Optional suite code (A..K) or suite title")
    ai_list.add_argument("--project-root", help="Optional project directory to include custom skills")
    _add_json_flag(ai_list)
    ai_list.set_defaults(func=ai_skills_command)

    ai_route = ai_sub.add_parser("route", help="Auto-route a prompt/document to the most relevant ScribeMind skills")
    ai_route.add_argument("prompt", help="User editorial or technical task prompt")
    ai_route.add_argument("--input", help="Optional document file for context")
    ai_route.add_argument("--text", help="Optional inline document text")
    ai_route.add_argument("--top-k", type=int, default=3, help="Number of top skills to select (default: 3)")
    ai_route.add_argument("--project-root", help="Optional project directory")
    _add_json_flag(ai_route)
    ai_route.set_defaults(func=ai_skills_command)

    ai_run = ai_sub.add_parser("run", help="Execute offline deterministic ScribeMind skill prechecks")
    ai_run.add_argument("--skill", help="Optional explicit skill_id (auto-routes if omitted)")
    ai_run.add_argument("--prompt", default="", help="Editorial prompt guiding routing and focus")
    ai_run.add_argument("--input", help="Optional document file path")
    ai_run.add_argument("--text", help="Optional inline document text")
    ai_run.add_argument("--top-k", type=int, default=3, help="Number of auto-routed skills (default: 3)")
    ai_run.add_argument("--project-root", help="Optional project directory")
    _add_json_flag(ai_run)
    ai_run.set_defaults(func=ai_skills_command)

    ai_rt = ai_sub.add_parser("runtime-status", help="Inspect ScribeMind Turbo-Eco q8_0 profile & loopback backend status")
    ai_rt.add_argument("--task-scope", default="chapter", help="Task scope (selection, paragraph, chapter, multi_chapter, book)")
    ai_rt.add_argument("--ram-gb", type=float, default=None, help="Optional system RAM override in GB")
    ai_rt.add_argument("--no-probe", action="store_true", help="Skip loopback socket probe")
    _add_json_flag(ai_rt)
    ai_rt.set_defaults(func=ai_skills_command)

    # ------------------------------------------------------------------
    # 13. `watermark`, `c2pa-probe` & `humanise` (alias `humanize`) (ScribeMind)
    # ------------------------------------------------------------------
    wm_p = subparsers.add_parser("watermark", help="ScribeMind 4-layer AI forensics, Unicode obfuscation hygiene & optional C2PA v2.5 probe")
    wm_p.add_argument("input", nargs="?", help="Optional input text/Markdown/LaTeX file")
    wm_p.add_argument("--text", help="Optional inline text to scan")
    wm_p.add_argument("--asset", help="Optional media/document asset file to run offline Layer 1 C2PA v2.5 Content Credentials probe")
    wm_p.add_argument("--min-words", type=int, default=60, help="Short-text abstention threshold in words (default: 60)")
    wm_p.add_argument("--clean", action="store_true", help="Strip invisible Unicode obfuscation characters & Latin-word confusable homoglyphs")
    wm_p.add_argument("--in-place", action="store_true", help="Overwrite input file when --clean is set")
    wm_p.add_argument("--locale", choices=list(SUPPORTED_ENGLISH_LOCALES), default=DEFAULT_ENGLISH_LOCALE, help="English locale (default: en-GB)")
    wm_p.add_argument("--strict", action="store_true", help="Exit non-zero if Unicode hygiene or AI forensic findings are detected")
    wm_p.add_argument("-o", "--output", help="Optional output file for cleaned text")
    _add_json_flag(wm_p)
    wm_p.set_defaults(func=watermark_command)

    c2pa_p = subparsers.add_parser("c2pa-probe", help="Offline Layer 1 C2PA v2.5 Content Credentials byte & sidecar probe (zero dependencies)")
    c2pa_p.add_argument("input", help="Path to PNG/JPEG/MP4/MOV/PDF/HTML/Markdown/YAML or .c2pa file to inspect")
    c2pa_p.add_argument("--max-bytes", type=int, default=8 * 1024 * 1024, help="Maximum bytes to inspect (default: 8 MiB)")
    _add_json_flag(c2pa_p)
    c2pa_p.set_defaults(func=c2pa_probe_command)

    hu_p = subparsers.add_parser("humanise", aliases=["humanize"], help="ScribeMind UK-English De-AI / Anti-Slop Humaniser & Layer 2 Unicode cleaner (clarity only)")
    hu_p.add_argument("input", nargs="?", help="Optional input text/Markdown/LaTeX file")
    hu_p.add_argument("--text", help="Optional inline text to humanise")
    hu_p.add_argument("--min-words", type=int, default=60, help="Short-text abstention threshold in words (default: 60)")
    hu_p.add_argument("--clean", action="store_true", help="Strip invisible Unicode obfuscation characters & homoglyphs")
    hu_p.add_argument("--apply-rewrites", action="store_true", help="Apply deterministic humaniser rewrites instead of CriticMarkup")
    hu_p.add_argument("--in-place", action="store_true", help="Overwrite input file with cleaned/humanised text")
    hu_p.add_argument("--locale", choices=list(SUPPORTED_ENGLISH_LOCALES), default=DEFAULT_ENGLISH_LOCALE, help="English locale (default: en-GB)")
    hu_p.add_argument("--strict", action="store_true", help="Exit non-zero if Unicode hygiene or AI signature findings are detected")
    hu_p.add_argument("-o", "--output", help="Optional output file path")
    _add_json_flag(hu_p)
    hu_p.set_defaults(func=humanise_command)

    # ------------------------------------------------------------------
    # 14. `lint` (Orthograph)
    # ------------------------------------------------------------------
    lint_p = subparsers.add_parser("lint", help="Orthograph: spelling, grammar & readability audit (default --locale en-GB)")
    lint_p.add_argument("input", nargs="?", help="Optional input text/Markdown/LaTeX file")
    lint_p.add_argument("--text", help="Optional inline text to lint")
    lint_p.add_argument(
        "--locale",
        choices=list(SUPPORTED_ENGLISH_LOCALES),
        default=DEFAULT_ENGLISH_LOCALE,
        help="Regional English locale: en-GB (default), en-US, en-IN, en-AU, en-ZA",
    )
    lint_p.add_argument("--profile", help="Optional style profile override (academic_gb, academic_us, academic_in, academic_au, academic_za, creative)")
    lint_p.add_argument("--strict", action="store_true", help="Exit non-zero if any style/spelling/grammar issues are detected")
    _add_json_flag(lint_p)
    lint_p.set_defaults(func=lint_command)

    # ------------------------------------------------------------------
    # 15. `privacy` (SentinelScan)
    # ------------------------------------------------------------------
    priv_p = subparsers.add_parser("privacy", help="SentinelScan: privacy, PHI, PII, and secret preflight scanner")
    priv_p.add_argument("target", nargs="?", help="File or project directory to scan")
    priv_p.add_argument("--text", help="Optional inline text to scan")
    priv_p.add_argument("--include-phishing", action="store_true", help="Also scan for deceptive/phishing URLs")
    priv_p.add_argument("--strict", action="store_true", help="Fail non-zero on WARN findings as well as BLOCK")
    _add_json_flag(priv_p)
    priv_p.set_defaults(func=privacy_command)

    # ------------------------------------------------------------------
    # 16. `phishing-scan` (SentinelScan)
    # ------------------------------------------------------------------
    ph_p = subparsers.add_parser("phishing-scan", help="SentinelScan: URL, link, and document scam/phishing homograph scanner")
    ph_p.add_argument("target", nargs="?", help="File or directory to scan")
    ph_p.add_argument("--url", help="Inline URL to scan")
    ph_p.add_argument("--text", help="Inline document text to scan")
    ph_p.add_argument("--strict", action="store_true", help="Exit non-zero if phishing/scam links are detected")
    _add_json_flag(ph_p)
    ph_p.set_defaults(func=phishing_scan_command)

    # ------------------------------------------------------------------
    # 17. `gate` (KeystoneLock)
    # ------------------------------------------------------------------
    gate_p = subparsers.add_parser("gate", help="KeystoneLock: project passphrase gating (status, enable, unlock, lock, disable)")
    gate_sub = gate_p.add_subparsers(dest="gate_action", required=True)

    g_st = gate_sub.add_parser("status", help="Inspect project password gate status read-only")
    g_st.add_argument("project_dir", help="Target project directory")
    _add_json_flag(g_st)
    g_st.set_defaults(func=gate_command)

    g_en = gate_sub.add_parser("enable", help="Enable PBKDF2 passphrase gating on a project directory")
    g_en.add_argument("project_dir", help="Target project directory")
    g_en.add_argument("--password", help="Passphrase (prefer --password-env in production)")
    g_en.add_argument("--password-env", help="Environment variable name holding passphrase")
    g_en.add_argument("--encrypt-at-rest", action="store_true", help="Encrypt project files at rest when locked")
    g_en.add_argument("--idle-autolock", type=int, default=0, help="Idle auto-lock minutes (default: 0)")
    g_en.add_argument("--iterations", type=int, default=None, help="Optional PBKDF2 iteration count")
    _add_json_flag(g_en)
    g_en.set_defaults(func=gate_command)

    g_un = gate_sub.add_parser("unlock", help="Verify passphrase and unlock gated project")
    g_un.add_argument("project_dir", help="Target project directory")
    g_un.add_argument("--password", help="Passphrase")
    g_un.add_argument("--password-env", help="Environment variable name holding passphrase")
    _add_json_flag(g_un)
    g_un.set_defaults(func=gate_command)

    g_lk = gate_sub.add_parser("lock", help="Lock gated project")
    g_lk.add_argument("project_dir", help="Target project directory")
    g_lk.add_argument("--password", help="Optional passphrase (required if encrypt-at-rest)")
    g_lk.add_argument("--password-env", help="Environment variable name holding passphrase")
    _add_json_flag(g_lk)
    g_lk.set_defaults(func=gate_command)

    g_dis = gate_sub.add_parser("disable", help="Verify passphrase and remove project gate")
    g_dis.add_argument("project_dir", help="Target project directory")
    g_dis.add_argument("--password", help="Passphrase")
    g_dis.add_argument("--password-env", help="Environment variable name holding passphrase")
    _add_json_flag(g_dis)
    g_dis.set_defaults(func=gate_command)

    # ------------------------------------------------------------------
    # 18. `vault` (KeystoneLock)
    # ------------------------------------------------------------------
    v_p = subparsers.add_parser("vault", help="KeystoneLock: seal, unseal, and inspect encrypted project vaults")
    v_sub = v_p.add_subparsers(dest="vault_action", required=True)

    v_seal = v_sub.add_parser("seal", help="Encrypt a file or directory into a .mwvault archive (Vault v2 AEAD default)")
    v_seal.add_argument("source", help="Input file or project directory")
    v_seal.add_argument("-o", "--output", required=True, help="Output .mwvault file path")
    v_seal.add_argument("--password", help="Passphrase")
    v_seal.add_argument("--password-env", help="Environment variable name holding passphrase")
    v_seal.add_argument("--iterations", type=int, default=None, help="Optional PBKDF2 iteration count")
    v_seal.add_argument("--v2", action="store_true", help="Explicitly seal using KeystoneLock Vault v2 (MWVAULT2 AEAD)")
    v_seal.add_argument("--version", type=int, choices=[1, 2], default=None, help="Vault format version: 2 (MWVAULT2 AEAD, default) or 1 (legacy MWVAULT1)")
    v_seal.add_argument("--cipher", choices=["auto", "aes-256-gcm", "chacha20-poly1305"], default="auto", help="Vault v2 AEAD cipher (default: auto)")
    v_seal.add_argument("--kdf", choices=["pbkdf2", "scrypt"], default="pbkdf2", help="Vault v2 key derivation function (default: pbkdf2)")
    v_seal.add_argument("--aad", default=None, help="Optional UTF-8 external associated authenticated data (Vault v2)")
    _add_json_flag(v_seal)
    v_seal.set_defaults(func=vault_command)

    v_unseal = v_sub.add_parser("unseal", help="Decrypt a Vault v2 or v1 .mwvault archive to a target file or directory")
    v_unseal.add_argument("vault_path", help="Input .mwvault file path")
    v_unseal.add_argument("-o", "--output", required=True, help="Output file or directory path")
    v_unseal.add_argument("--password", help="Passphrase")
    v_unseal.add_argument("--password-env", help="Environment variable name holding passphrase")
    v_unseal.add_argument("--aad", default=None, help="Optional UTF-8 external associated authenticated data (Vault v2)")
    _add_json_flag(v_unseal)
    v_unseal.set_defaults(func=vault_command)

    v_insp = v_sub.add_parser("inspect", help="Inspect authenticated Vault v2 or v1 header metadata without decrypting")
    v_insp.add_argument("vault_path", help="Input .mwvault file path")
    _add_json_flag(v_insp)
    v_insp.set_defaults(func=vault_command)

    # ------------------------------------------------------------------
    # 19. `collab` (MirrorLink)
    # ------------------------------------------------------------------
    co_p = subparsers.add_parser("collab", help="MirrorLink: 3-way paragraph merge & .mwreview bundle verification")
    co_sub = co_p.add_subparsers(dest="collab_action", required=True)

    co_merge = co_sub.add_parser("merge", help="3-way paragraph merge (base, local, remote)")
    co_merge.add_argument("--base", required=True, help="Base Markdown file")
    co_merge.add_argument("--local", required=True, help="Local Markdown file")
    co_merge.add_argument("--remote", required=True, help="Remote co-author Markdown file")
    co_merge.add_argument("--local-label", default="Local", help="Local conflict marker label")
    co_merge.add_argument("--remote-label", default="Co-Author", help="Remote conflict marker label")
    co_merge.add_argument("-o", "--output", help="Optional output merged file path")
    co_merge.add_argument("--strict", action="store_true", help="Exit non-zero if merge conflicts occur")
    _add_json_flag(co_merge)
    co_merge.set_defaults(func=collab_command)

    co_pack = co_sub.add_parser("pack-review", help="Pack manuscript, comments & tracked changes into a .mwreview bundle")
    co_pack.add_argument("input", help="Input Markdown manuscript path")
    co_pack.add_argument("-o", "--output", required=True, help="Output .mwreview bundle path")
    co_pack.add_argument("--reviewer", default="Reviewer", help="Reviewer display name")
    co_pack.add_argument("--comments", help="Optional JSON file with review comments list")
    co_pack.add_argument("--tracked-changes", help="Optional JSON file with tracked changes list")
    co_pack.add_argument("--password", help="Optional passphrase to encrypt bundle")
    co_pack.add_argument("--password-env", help="Optional env var holding passphrase")
    co_pack.add_argument("--iterations", type=int, default=None, help="Optional PBKDF2 iterations")
    _add_json_flag(co_pack)
    co_pack.set_defaults(func=collab_command)

    co_ver = co_sub.add_parser("verify-review", help="Verify cryptographic integrity and manifest of a .mwreview bundle")
    co_ver.add_argument("bundle", help="Input .mwreview bundle path")
    co_ver.add_argument("--password", help="Optional passphrase if bundle is encrypted")
    co_ver.add_argument("--password-env", help="Optional env var holding passphrase")
    _add_json_flag(co_ver)
    co_ver.set_defaults(func=collab_command)

    # ------------------------------------------------------------------
    # 20. `cite` (alias `bibtex`) (BiblioDesk)
    # ------------------------------------------------------------------
    ci_p = subparsers.add_parser("cite", aliases=["bibtex"], help="BiblioDesk: parse, deduplicate & format .bib/.ris in 7 academic styles")
    ci_sub = ci_p.add_subparsers(dest="cite_action", required=True)

    ci_parse = ci_sub.add_parser("parse", help="Parse .bib, .ris, or CSL-JSON bibliography")
    ci_parse.add_argument("input", help="Input .bib/.ris/.json path")
    ci_parse.add_argument("--clean-mendeley", action="store_true", help="Clean Mendeley BibTeX export quirks")
    _add_json_flag(ci_parse)
    ci_parse.set_defaults(func=cite_command)

    ci_dedup = ci_sub.add_parser("deduplicate", aliases=["dedup"], help="Detect and optionally merge duplicate references across 1+ files")
    ci_dedup.add_argument("inputs", nargs="+", help="One or more .bib/.ris/.json bibliography files")
    ci_dedup.add_argument("--threshold", type=float, default=0.88, help="Title similarity threshold (default: 0.88)")
    ci_dedup.add_argument("--merge", action="store_true", help="Auto-merge detected duplicate clusters")
    ci_dedup.add_argument("--clean-mendeley", action="store_true", help="Clean Mendeley BibTeX quirks")
    ci_dedup.add_argument("-o", "--output", help="Optional output deduplicated .bib/.ris/.json file")
    _add_json_flag(ci_dedup)
    ci_dedup.set_defaults(func=cite_command)

    ci_fmt = ci_sub.add_parser("format", help="Format citations & bibliography in APA, IEEE, Nature, Vancouver, Chicago, Harvard, MLA")
    ci_fmt.add_argument("input", help="Input .bib/.ris/.json bibliography file")
    ci_fmt.add_argument("--style", choices=list(SUPPORTED_CITE_STYLES), default="apa", help="Citation style (default: apa)")
    ci_fmt.add_argument("--keys", nargs="+", help="Optional subset of citekeys (default: all)")
    ci_fmt.add_argument("--in-text", action="store_true", help="Include in-text citations in text output")
    ci_fmt.add_argument("--clean-mendeley", action="store_true", help="Clean Mendeley BibTeX quirks")
    ci_fmt.add_argument("-o", "--output", help="Optional output formatted bibliography file")
    _add_json_flag(ci_fmt)
    ci_fmt.set_defaults(func=cite_command)

    # ------------------------------------------------------------------
    # 21. `omml` (Bidirectional LaTeX <-> OMML <m:eqArr>)
    # ------------------------------------------------------------------
    om_p = subparsers.add_parser("omml", help="Bidirectional LaTeX <-> Word OMML conversion incl. multiline <m:eqArr>")
    om_sub = om_p.add_subparsers(dest="omml_action", required=True)

    om_to = om_sub.add_parser("to-omml", help="Convert LaTeX math (single or multiline aligned/gather) to Word OMML XML")
    om_to.add_argument("expr", nargs="?", help="LaTeX equation string")
    om_to.add_argument("--input", help="Optional file containing LaTeX math")
    om_to.add_argument("--inline", action="store_true", help="Emit inline <m:oMath> instead of display <m:oMathPara>")
    om_to.add_argument("-o", "--output", help="Optional output .xml path")
    _add_json_flag(om_to)
    om_to.set_defaults(func=omml_command)

    om_from = om_sub.add_parser("to-latex", help="Convert Word OMML XML (incl. <m:eqArr>) back to LaTeX")
    om_from.add_argument("xml", nargs="?", help="OMML XML string or path to XML file")
    om_from.add_argument("--input", help="Optional file containing OMML XML")
    om_from.add_argument("-o", "--output", help="Optional output .tex/.txt path")
    _add_json_flag(om_from)
    om_from.set_defaults(func=omml_command)

    # ------------------------------------------------------------------
    # 22. `typography` (SIL OFL Fonts & 14-Category Symbols)
    # ------------------------------------------------------------------
    ty_p = subparsers.add_parser("typography", help="Commercial-safe SIL OFL fonts (incl. Hebrew/Rashi/Ktav) & 14-category symbols")
    ty_sub = ty_p.add_subparsers(dest="typography_action", required=True)

    ty_fonts = ty_sub.add_parser("fonts", help="List commercial-safe SIL OFL / Apache-2.0 fonts")
    ty_fonts.add_argument("--category", help="Filter by category (Serif, Sans, Monospace, Math, Cursive)")
    ty_fonts.add_argument("--search", help="Filter fonts by name or metric equivalent")
    _add_json_flag(ty_fonts)
    ty_fonts.set_defaults(func=typography_command)

    ty_cats = ty_sub.add_parser("categories", help="List all 14 symbol categories and counts")
    _add_json_flag(ty_cats)
    ty_cats.set_defaults(func=typography_command)

    ty_sym = ty_sub.add_parser("symbols", aliases=["search"], help="Search the 14-category 509-symbol catalog")
    ty_sym.add_argument("query", nargs="?", default="", help="Search keyword, symbol name, or LaTeX macro")
    ty_sym.add_argument("--category", help="Filter by symbol category")
    ty_sym.add_argument("--mode", choices=["markdown", "latex", "docx", "plain"], default="markdown", help="Formatted output mode")
    ty_sym.add_argument("--limit", type=int, default=None, help="Maximum symbols to return")
    _add_json_flag(ty_sym)
    ty_sym.set_defaults(func=typography_command)

    # ------------------------------------------------------------------
    # 23. `slides`, `screenplay`, `epub`, `doctor`
    # ------------------------------------------------------------------
    sl_p = subparsers.add_parser("slides", help="PodiumStage: export Markdown slide deck to native .pptx")
    sl_p.add_argument("input", nargs="?", help="Input Markdown slide deck file")
    sl_p.add_argument("--text", help="Optional inline Markdown slides")
    sl_p.add_argument("-o", "--output", required=True, help="Output .pptx file path")
    sl_p.add_argument("--title", default="Presentation", help="Presentation title")
    sl_p.add_argument("--author", default="", help="Presentation author")
    sl_p.add_argument("--theme", default="academic_light", help="Slide theme (academic_light, midnight_dark, editorial_sepia)")
    sl_p.add_argument("--aspect", choices=["16:9", "4:3", "16:10"], default="16:9", help="Slide aspect ratio (default: 16:9)")
    sl_p.add_argument("--base-dir", help="Optional base directory for relative slide images")
    _add_json_flag(sl_p)
    sl_p.set_defaults(func=slides_command)

    sp_p = subparsers.add_parser("screenplay", help="CueSheet: parse Fountain screenplay and render HTML/PDF preview")
    sp_p.add_argument("input", nargs="?", help="Input .fountain/.txt screenplay file")
    sp_p.add_argument("--text", help="Optional inline Fountain screenplay text")
    sp_p.add_argument("--format", choices=["auto", "parse", "html", "pdf"], default="auto", help="Output mode (default: auto)")
    sp_p.add_argument("-o", "--output", help="Optional output .html or .pdf file path")
    sp_p.add_argument("--dark", action="store_true", help="Dark HTML preview theme")
    sp_p.add_argument("--include-notes", action="store_true", help="Include Fountain [[notes]] in HTML preview")
    sp_p.add_argument("--no-title-page", action="store_true", help="Omit title page from PDF/page estimate")
    _add_json_flag(sp_p)
    sp_p.set_defaults(func=screenplay_command)

    ep_p = subparsers.add_parser("epub", help="Bookwright: export Markdown manuscript to validated EPUB 3")
    ep_p.add_argument("input", nargs="?", help="Input Markdown manuscript file")
    ep_p.add_argument("--text", help="Optional inline Markdown manuscript")
    ep_p.add_argument("-o", "--output", required=True, help="Output .epub file path")
    ep_p.add_argument("--title", default="Untitled Book", help="Book title")
    ep_p.add_argument("--subtitle", default="", help="Book subtitle")
    ep_p.add_argument("--author", default="Author", help="Author name")
    ep_p.add_argument("--language", default=DEFAULT_ENGLISH_LOCALE, help="BCP-47 book language (default: en-GB)")
    ep_p.add_argument("--publisher", default="Multi-Writer Press", help="Publisher name")
    ep_p.add_argument("--description", default="", help="Book description")
    ep_p.add_argument("--style", choices=["classic", "modern", "minimal", "academic"], default="classic", help="EPUB typography style")
    ep_p.add_argument("--no-drop-caps", action="store_true", help="Disable literary drop caps")
    ep_p.add_argument("--scene-break", default="* * *", help="Scene break ornament")
    ep_p.add_argument("--cover", help="Optional PNG cover image path")
    _add_json_flag(ep_p)
    ep_p.set_defaults(func=epub_command)

    typ_p = subparsers.add_parser("typst", help="Convert Markdown (.md) manuscript into modern Typst (.typ) source")
    typ_p.add_argument("input", nargs="?", help="Input Markdown (.md) file path (or '-' for stdin)")
    typ_p.add_argument("--text", help="Optional inline Markdown text")
    typ_p.add_argument("-o", "--out", "--output", dest="output", default=None, help="Output Typst (.typ) file path")
    typ_p.add_argument("--title", default=None, help="Optional document title override")
    typ_p.add_argument("--author", default=None, help="Optional document author override")
    typ_p.add_argument("--bibliography", default=None, help="Optional .bib bibliography file path")
    _add_json_flag(typ_p)
    typ_p.set_defaults(func=typst_command)

    scriv_p = subparsers.add_parser("scriv", help="BookSpine: import/export Scrivener 2/3 .scriv bundles and .scrivx manifests")
    scriv_sub = scriv_p.add_subparsers(dest="scriv_action", required=True)
    scriv_imp = scriv_sub.add_parser("import", help="Import a .scriv bundle or direct .scrivx file to Markdown, DOCX, or Multi-Writer project")
    scriv_imp.add_argument("input", help="Path to .scriv bundle directory, .scrivx manifest file, or zipped .scriv")
    scriv_imp.add_argument("-o", "--out", "--output", dest="output", default=None, help="Optional output Markdown (.md) file path")
    scriv_imp.add_argument("--docx", default=None, help="Optional output native Word (.docx) file path")
    scriv_imp.add_argument("--project-dir", dest="project_dir", default=None, help="Optional Multi-Writer project output directory (full binder import)")
    _add_json_flag(scriv_imp)
    scriv_imp.set_defaults(func=scriv_command)

    scriv_exp = scriv_sub.add_parser("export", help="Export a Multi-Writer project, Overleaf .zip, or Markdown/document file to a Scrivener 3 .scriv bundle")
    scriv_exp.add_argument("input", help="Path to Multi-Writer project directory, Overleaf .zip, or supported document (.md, .docx, .tex, .rtf, etc.)")
    scriv_exp.add_argument("-o", "--out", "--output", dest="output", required=True, help="Output .scriv bundle directory path")
    scriv_exp.add_argument("--title", default=None, help="Optional Scrivener project title override")
    scriv_exp.add_argument("--mode", default="auto", choices=["auto", "academic", "fiction"], help="Overleaf-to-Scrivener mapping mode (auto, academic, or fiction)")
    _add_json_flag(scriv_exp)
    scriv_exp.set_defaults(func=scriv_command)

    scriv_to_ol = scriv_sub.add_parser("to-overleaf", help="Convert a .scriv/.scrivx/.scriv.zip binder hierarchy losslessly to a modular Overleaf .zip")
    scriv_to_ol.add_argument("input", help="Path to .scriv directory, .scrivx manifest, or .scriv.zip archive")
    scriv_to_ol.add_argument("-o", "--out", "--output", dest="output", required=True, help="Output Overleaf .zip path")
    scriv_to_ol.add_argument("--mode", default="auto", choices=["auto", "academic", "fiction"], help="Academic (\\section) or Fiction (\\scenebreak) mapping profile")
    scriv_to_ol.add_argument("--title", default=None, help="Optional project title override")
    _add_json_flag(scriv_to_ol)
    scriv_to_ol.set_defaults(func=scriv_command)

    scriv_from_ol = scriv_sub.add_parser("from-overleaf", help="Convert an Overleaf .zip or LaTeX folder into a hierarchical Scrivener 3 .scriv bundle")
    scriv_from_ol.add_argument("input", help="Path to Overleaf .zip archive or modular LaTeX directory")
    scriv_from_ol.add_argument("-o", "--out", "--output", dest="output", required=True, help="Output .scriv bundle directory path")
    scriv_from_ol.add_argument("--mode", default="auto", choices=["auto", "academic", "fiction"], help="Academic or Fiction mapping profile")
    scriv_from_ol.add_argument("--title", default=None, help="Optional project title override")
    _add_json_flag(scriv_from_ol)
    scriv_from_ol.set_defaults(func=scriv_command)

    doc_p = subparsers.add_parser("doctor", help="HealthBeacon: rootless & environment diagnostics, project repair, and optional TeX/AI bootstrapper")
    doc_p.add_argument("--project-dir", help="Optional project directory to inspect read-only")
    doc_p.add_argument("--repair", action="store_true", help="Safely repair stale locks, orphaned temps, and WAL journals")
    doc_p.add_argument("--dry-run", action="store_true", help="Preview repairs or bootstrap plans without modifying disk")
    doc_p.add_argument("--guide", action="store_true", help="Emit zero-sudo user-space setup guide for optional runtimes")
    doc_p.add_argument("--no-ollama", action="store_true", help="Skip local Ollama loopback probe")
    doc_p.add_argument("--export-bundle", help="Export privacy-redacted diagnostics bundle to path")
    doc_p.add_argument(
        "--install-tex",
        nargs="?",
        const="tectonic",
        default=None,
        choices=["tectonic", "tinytex", "typst"],
        help="Preview (dry-run default) or install a rootless TeX/Typst engine (tectonic, tinytex, typst)",
    )
    doc_p.add_argument(
        "--setup-ai",
        nargs="?",
        const="mistralrs",
        default=None,
        choices=["mistralrs", "ollama"],
        help="Preview (dry-run default) or install a rootless Turbo-Eco q8_0 Local AI runtime (mistralrs, ollama)",
    )
    doc_p.add_argument(
        "--model",
        default="smollm2:1.7b",
        help="Model identifier for --setup-ai (default: smollm2:1.7b)",
    )
    doc_p.add_argument(
        "--confirm-download",
        action="store_true",
        default=False,
        help="Explicitly opt in to executing a verified runtime download (NEVER downloads without this flag)",
    )
    doc_p.add_argument("--sha256", default=None, help="Expected 64-hex SHA-256 checksum for verified --confirm-download execution")
    doc_p.add_argument("--platform", choices=["linux", "darwin", "windows"], default=None, help="Optional target OS platform for bootstrap plan preview")
    doc_p.add_argument("--install-root", default=None, help="Optional user-space install root override for bootstrap planning")
    doc_p.add_argument("--detect-runtimes", action="store_true", help="Run read-only offline probe of PATH and user-space TeX/AI runtimes")
    _add_json_flag(doc_p)
    doc_p.set_defaults(func=doctor_command)

    # ------------------------------------------------------------------
    # 24. `thesis` (aliases `compile`, `split-chapters`)
    # ------------------------------------------------------------------
    th_p = subparsers.add_parser(
        "thesis",
        aliases=["compile", "split-chapters"],
        help="End-to-end thesis pipeline (.tex/dir, Overleaf .zip, or full .docx) with --docx, --split (scoped TOC/LOF/LOT), and --pdf",
    )
    th_p.add_argument("input", help="Path to .tex file, LaTeX project directory, Overleaf .zip, or full .docx thesis")
    th_p.add_argument("-o", "--out-dir", dest="out_dir", help="Output directory for compiled thesis and split chapter .docx files")
    th_p.add_argument("--stem", help="Output filename stem (default: derived from input)")
    th_p.add_argument("--figures-dir", dest="figures_dir", help="Optional directory of external figures to stage for compilation")
    th_p.add_argument("--tables-dir", dest="tables_dir", help="Optional directory of external tables to stage for compilation")
    th_p.add_argument("--texmf-dir", dest="texmf_dir", help="Optional local .texmf style/package tree to stage inside project_root/.texmf")
    th_p.add_argument("--docx", action="store_true", help="Emit full native ISO/IEC 29500 Word (.docx)")
    th_p.add_argument("--split", action="store_true", help="Emit per-chapter .docx files each with scoped TOC, LOF, and LOT")
    th_p.add_argument(
        "--split-frontmatter",
        "--split-front-matter",
        dest="split_frontmatter",
        action="store_true",
        help="Additionally split Front Matter into individual replicated .docx files (Title Page, Declaration, Abstract, TOC, LOF, LOT, Nomenclature)",
    )
    th_p.add_argument("--pdf", action="store_true", help="Emit compiled PDF output")
    th_p.add_argument(
        "--pdf-engine",
        choices=["auto", "latex", "tectonic", "docx-exact", "builtin"],
        default="auto",
        help="PDF compilation engine (default: auto)",
    )
    th_p.add_argument("--dpi", type=int, default=300, help="Figure rasterization DPI (default: 300)")
    th_p.add_argument("--timeout", type=int, default=300, help="Compilation timeout in seconds (default: 300)")
    th_p.add_argument("--bib", help="Optional extra .bib bibliography file")
    th_p.add_argument("--aux", help="Optional LaTeX .aux file")
    th_p.add_argument("--title", help="Optional running header title override")
    th_p.add_argument("--audit", action="store_true", help="Also run OpenXML compliance & PDF<->DOCX parity audits")
    _add_json_flag(th_p)
    th_p.set_defaults(func=thesis_command)

    return parser


def format_cli_help_summary() -> str:
    """Return a concise, uncluttered help summary covering the 6 core daily workflows."""
    return (
        "Multi-Writer CLI -- Offline Academic & Publishing Suite (All Rights Reserved | 32 Unique Modules)\n\n"
        "CORE DAILY COMMANDS (6 Essential Workflows):\n"
        "  multiwriter thesis <input-dir|zip|tex|docx> --out-dir <dir> [--pdf] [--docx] [--split] [--figures-dir <d>] [--tables-dir <d>] [--texmf-dir <d>]\n"
        "      Compile LaTeX, Overleaf .zip, or .docx into PDF + Word DOCX + split chapters (TeXAtelier)\n\n"
        "  multiwriter dual <input> -o <out-dir> [--pdf-engine auto|latex|tectonic|builtin]\n"
        "      Compile PDF and Word DOCX side-by-side with automated numerical parity certification (TeXAtelier | CodexPage)\n\n"
        "  multiwriter table <input> --formats tex,csv,md --out <stem>\n"
        "      Export publication Booktabs .tex, .csv, .md, and native Word tables (Tabularium)\n\n"
        "  multiwriter chart <input> --kind <kind> -o <out.svg> [--pdf <out.pdf>] [--png <out.png>]\n"
        "      Render Okabe-Ito publication SVG, 0-Type-3 vector PDF, and 600-DPI PNG figures (ChromaPlot)\n\n"
        "  multiwriter audit <file.docx> [--json]\n"
        "      Verify OpenXML schema, headings, tables, equations, and typography (CodexPage)\n\n"
        "  multiwriter doctor [--repair] [--guide] [--json]\n"
        "      Check rootless environment, repair WAL journals, and inspect optional TeX/AI runtimes (HealthBeacon)\n\n"
        "Tip: Run `multiwriter --help-all` to list all 34 subcommands across all 32 unique modules.\n"
        "     Run `multiwriter <command> --help` for full options on any individual command.\n"
    )


def main(argv: Optional[List[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if not raw_argv or raw_argv in (["-h"], ["--help"], ["help"]):
        print(format_cli_help_summary(), end="")
        return 0
    if raw_argv in (["--help-all"], ["help", "--all"], ["help-all"]):
        build_parser().print_help()
        return 0

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    as_json = _as_json(args)

    rc_root = _enforce_rootless_cli(as_json=as_json)
    if rc_root is not None:
        return rc_root

    try:
        return int(args.func(args))
    except SystemExit:
        raise
    except Exception as exc:
        err_code = getattr(exc, "code", getattr(exc, "error_code", type(exc).__name__.upper()))
        return _emit_error(f"{type(exc).__name__}: {exc}", as_json=as_json, code=str(err_code), exit_code=1)


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "SUPPORTED_CITE_STYLES",
    "build_parser",
    "build_command",
    "dual_command",
    "audit_command",
    "parity_command",
    "tex_cache_command",
    "pdf_command",
    "smartart_command",
    "mermaid_command",
    "templates_command",
    "vector_scale_command",
    "dpi_check_command",
    "stats_command",
    "sql_command",
    "etl_command",
    "calc_command",
    "table_command",
    "chart_command",
    "ai_skills_command",
    "watermark_command",
    "c2pa_probe_command",
    "humanise_command",
    "lint_command",
    "privacy_command",
    "phishing_scan_command",
    "gate_command",
    "vault_command",
    "collab_command",
    "cite_command",
    "omml_command",
    "typography_command",
    "slides_command",
    "screenplay_command",
    "epub_command",
    "typst_command",
    "scriv_command",
    "doctor_command",
    "thesis_command",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
