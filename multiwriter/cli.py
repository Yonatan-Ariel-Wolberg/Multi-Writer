"""
Multi-Writer Command-Line Interface (CLI).
Provides unified commands to build, audit, and certify academic manuscripts.
"""

import sys
import os
import argparse
from typing import List, Optional

from multiwriter.parser.latex_ast import parse_latex_document, parse_latex_table_block
from multiwriter.parser.bib_resolver import parse_bib_file
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity


def build_command(args: argparse.Namespace) -> int:
    """Compile LaTeX document into native Microsoft Word (.docx)."""
    input_path = args.input
    output_path = args.output or os.path.splitext(input_path)[0] + ".docx"

    if not os.path.exists(input_path):
        print(f"[ERROR] Input file not found: {input_path}", file=sys.stderr)
        return 1

    print(f"[*] Parsing LaTeX: {input_path}")
    with open(input_path, "r", encoding="utf-8", errors="ignore") as fh:
        content = fh.read()

    bib_db = {}
    if args.bib and os.path.exists(args.bib):
        print(f"[*] Loading BibTeX database: {args.bib}")
        bib_db = parse_bib_file(args.bib)

    elements = parse_latex_document(content)
    print(f"[*] Extracted {len(elements)} structural elements.")

    builder = DocxBuilder(title=args.title or os.path.basename(input_path))
    cited_keys = []

    for el in elements:
        t = el["type"]
        c = el.get("content", "")

        if t == "landscape_start":
            builder.start_landscape()
        elif t == "landscape_end":
            builder.end_landscape()
        elif t == "pagebreak":
            builder.add_page_break()
        elif t == "heading":
            # Determine level
            lvl = 1
            if c.startswith(r"\section"):
                lvl = 2
            elif c.startswith(r"\subsection"):
                lvl = 3
            elif c.startswith(r"\subsubsection"):
                lvl = 4
            # Extract heading text
            clean_head = c
            m = re.search(r"\\(?:chapter|section|subsection|subsubsection)\*?\{([^}]+)\}", c)
            if m:
                clean_head = m.group(1)
            builder.add_heading(clean_head, level=lvl, bib_db=bib_db, cited_keys=cited_keys)
        elif t == "text":
            paras = [p.strip() for p in c.split("\n\n") if p.strip()]
            for p in paras:
                builder.add_paragraph(p, bib_db=bib_db, cited_keys=cited_keys)
        elif t == "table":
            cap, rows = parse_latex_table_block(c, bib_db=bib_db, cited_keys=cited_keys)
            builder.add_table(cap, rows, bib_db=bib_db, cited_keys=cited_keys)
        elif t == "code_block":
            builder.add_code_block(c)

    print(f"[*] Saving Word OpenXML document: {output_path}")
    builder.save(output_path)
    print(f"[SUCCESS] Generated: {output_path}")
    return 0


def audit_command(args: argparse.Namespace) -> int:
    """Audit OpenXML ISO/IEC 29500 compliance of a .docx file."""
    docx_path = args.docx
    print(f"[*] Auditing OpenXML Compliance: {docx_path}")
    res = audit_openxml_compliance(docx_path)

    print("-" * 60)
    print(f"Total Paragraphs             : {res['total_paragraphs']}")
    print(f"Total Tables                 : {res['total_tables']}")
    print(f"Tables with Header Repeat    : {res['tables_with_header_repeat']}")
    print(f"Rows with CantSplit          : {res['rows_with_cantsplit']}")
    print(f"Headings with KeepNext       : {res['headings_with_keepnext']}")
    print(f"Widow Control Paragraphs     : {res['paragraphs_with_widow_control']}")
    print(f"Floating Frames Detected     : {res['floating_frames_detected']}")
    print(f"Outline Levels Detected      : {res['outline_levels_detected']}")
    print("-" * 60)

    if res["findings"]:
        print("Findings / Notices:")
        for f in res["findings"]:
            print(f"  • {f}")

    if res["passed"]:
        print("[PASSED] Document strictly conforms to native OpenXML standards.")
        return 0
    else:
        print("[FAILED] OpenXML defects detected.", file=sys.stderr)
        return 1


def parity_command(args: argparse.Namespace) -> int:
    """Verify structural parity between LaTeX PDF and Word DOCX."""
    pdf_path = args.pdf
    docx_path = args.docx
    print(f"[*] Auditing Parity between:\n    PDF : {pdf_path}\n    DOCX: {docx_path}")
    res = audit_pdf_docx_parity(pdf_path, docx_path)

    print("-" * 60)
    print(f"PDF Pages          : {res['pdf_pages']}")
    print(f"PDF Word Count     : {res['pdf_word_count']}")
    print(f"DOCX Word Count    : {res['docx_word_count']}")
    print(f"DOCX Tables        : {res['docx_tables']}")
    print(f"DOCX Headings      : {res['docx_headings']}")
    print("-" * 60)

    if res["findings"]:
        print("Findings:")
        for f in res["findings"]:
            print(f"  • {f}")

    if res["passed"]:
        print("[PASSED] Full structural and textual parity confirmed.")
        return 0
    else:
        print("[FAILED] Discrepancies detected.", file=sys.stderr)
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="multiwriter",
        description="Multi-Writer: Dual-Engine Academic Authoring & Formatting Framework (LaTeX PDF <-> Word DOCX)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Build subparser
    build_p = subparsers.add_parser("build", help="Compile LaTeX into native Microsoft Word (.docx)")
    build_p.add_argument("input", help="Path to input .tex file")
    build_p.add_argument("-o", "--output", help="Path to output .docx file")
    build_p.add_argument("--bib", help="Path to .bib bibliography database")
    build_p.add_argument("--title", help="Running header title")
    build_p.set_defaults(func=build_command)

    # Audit subparser
    audit_p = subparsers.add_parser("audit", help="Audit OpenXML schema and style compliance of a .docx file")
    audit_p.add_argument("docx", help="Path to .docx file to audit")
    audit_p.set_defaults(func=audit_command)

    # Parity subparser
    parity_p = subparsers.add_parser("parity", help="Verify structural parity between PDF and DOCX")
    parity_p.add_argument("pdf", help="Path to compiled PDF")
    parity_p.add_argument("docx", help="Path to generated DOCX")
    parity_p.set_defaults(func=parity_command)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    import re
    sys.exit(main())
