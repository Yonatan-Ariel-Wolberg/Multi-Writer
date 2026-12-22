"""
Multi-Writer — Dual-Engine Command-Line Interface
======================================================================
Module:       multiwriter.cli
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (argparse, os, re, sys); multiwriter.compiler & auditor

Purpose:
    Exposes the `multiwriter` console script with four subcommands (`build`,
    `dual`, `audit`, `parity`) for compiling Overleaf `.zip`/directory/`.tex`
    projects into native ISO/IEC 29500 `.docx` and certifying PDF <-> DOCX parity.

Key Invariants & Design Notes:
    - Returns POSIX exit status `0` only when compilation or strict certification
      gates pass, enabling deterministic CI and Makefile integration.
    - Supports selectable `--pdf-engine` (`auto`, `latex`, `tectonic`, `docx-exact`,
      `builtin`) and configurable `--dpi` Ghostscript vector rasterization.
"""

import argparse
import os
import re
import sys
from typing import List, Optional

from multiwriter.compiler import compile_overleaf_docx, dual_compile_and_certify
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity


def build_command(args: argparse.Namespace) -> int:
    """Compile Overleaf .zip, modular project directory, or .tex file into native .docx."""
    input_path = args.input
    if not os.path.exists(input_path):
        print(f"[ERROR] Input path not found: {input_path}", file=sys.stderr)
        return 1

    if args.output:
        output_path = args.output
    elif os.path.isdir(input_path):
        output_path = os.path.join(input_path, "output.docx")
    else:
        output_path = os.path.splitext(input_path)[0] + ".docx"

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
    input_path = args.input
    if not os.path.exists(input_path):
        print(f"[ERROR] Input path not found: {input_path}", file=sys.stderr)
        return 1

    out_dir = args.output_dir or os.path.join(os.getcwd(), "multiwriter_dual_output")
    pdf_engine = getattr(args, "pdf_engine", "auto") or "auto"
    print(f"[*] Dual-Engine Compilation (LaTeX Overleaf PDF + Native Word DOCX)")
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
    docx_path = args.docx
    print(f"[*] Auditing OpenXML Compliance: {docx_path}")
    res = audit_openxml_compliance(docx_path)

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
    pdf_path = args.pdf
    docx_path = args.docx
    print(f"[*] Auditing Parity between:\n    PDF : {pdf_path}\n    DOCX: {docx_path}")
    res = audit_pdf_docx_parity(pdf_path, docx_path)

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


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="multiwriter",
        description="Multi-Writer: Dual-Engine Academic Authoring & Formatting Framework (LaTeX PDF <-> Word DOCX)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Build subparser
    build_p = subparsers.add_parser("build", help="Compile Overleaf .zip / project dir / .tex into native Word (.docx)")
    build_p.add_argument("input", help="Path to Overleaf .zip, LaTeX project directory, or .tex file")
    build_p.add_argument("-o", "--output", help="Path to output .docx file")
    build_p.add_argument("--bib", help="Optional extra .bib bibliography database")
    build_p.add_argument("--aux", help="Optional compiled LaTeX .aux file for exact label/number sync")
    build_p.add_argument("--title", help="Running header title override")
    build_p.add_argument("--dpi", type=int, default=300, help="Ghostscript PDF figure render DPI (default: 300)")
    build_p.set_defaults(func=build_command)

    # Dual subparser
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
    dual_p.set_defaults(func=dual_command)

    # Audit subparser
    audit_p = subparsers.add_parser("audit", help="Audit OpenXML schema, style, and font consistency of a .docx file")
    audit_p.add_argument("docx", help="Path to .docx file to audit")
    audit_p.set_defaults(func=audit_command)

    # Parity subparser
    parity_p = subparsers.add_parser("parity", help="Verify structural, numerical, and textual parity between PDF and DOCX")
    parity_p.add_argument("pdf", help="Path to compiled PDF")
    parity_p.add_argument("docx", help="Path to generated DOCX")
    parity_p.set_defaults(func=parity_command)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
