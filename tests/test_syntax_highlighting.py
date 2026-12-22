"""
Multi-Writer — Syntax Highlighting & Multi-Exporter Code Formatting Test Suite
======================================================================
Module:       tests.test_syntax_highlighting
Layer:        Verification / Unit & Integration Tests
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: unittest (stdlib), optional python-docx for python-docx path checks

Purpose:
    Verifies clean-room MIT language-specific syntax highlighting and inline-code /
    code-block formatting across Multi-Writer's syntax highlighter, Word (.docx)
    exporters (both python-docx and pure-Python OOXML), Dual-Engine Overleaf
    compiler (latex_ast + DocxBuilder), LaTeX exporter, EPUB 3 XHTML5 exporter,
    and Beamer / offline Reveal.js slide exporters.

Key Invariants & Design Notes:
    - Exact lossless tokenization invariant across all 13 supported languages + plain.
    - ReDoS / linear-time speed guard (< 0.2 s for 1,000-line Python & hostile lines).
    - Zero external CDN links in all generated HTML/XHTML outputs.
    - Strict XML well-formedness on generated EPUB 3 XHTML5 and OOXML document.xml.
"""

import os
import re
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

from multi_writer.utils.syntax_highlighter import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    TOKEN_TYPES,
    build_latex_lstset_preamble,
    escape_latex_inline_code,
    format_inline_code_html,
    highlight_to_html,
    latex_listings_language,
    latex_listings_options,
    normalize_language,
    tokenize_code,
)
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.epub_fountain import Epub3Exporter
from multi_writer.export.quarto_slides import SlideDeckExporter
from multiwriter.parser.latex_ast import (
    expand_user_macros,
    parse_latex_document,
    parse_latex_to_runs,
)
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance


W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _read_docx_document_xml(docx_path: str) -> ET.Element:
    with zipfile.ZipFile(docx_path, "r") as zf:
        return ET.fromstring(zf.read("word/document.xml"))


def _extract_run_colors(root: ET.Element) -> set:
    colors = set()
    for col in root.findall(".//w:rPr/w:color", NS):
        val = col.get(f"{W_NS}val")
        if val:
            colors.add(val.upper())
    return colors


class TestSyntaxHighlighterCore(unittest.TestCase):
    """Tests language normalization, lossless tokenization, palettes, HTML, and ReDoS bounds."""

    def test_normalize_language_aliases(self):
        cases = {
            "py": "python",
            "Python3": "python",
            "{python, echo=FALSE}": "python",
            "language-py": "python",
            "r": "r",
            "R": "r",
            "{r}": "r",
            "sh": "bash",
            "shell": "bash",
            "zsh": "bash",
            "bash": "bash",
            "nf": "nextflow",
            "nextflow": "nextflow",
            "groovy": "nextflow",
            "tex": "latex",
            "LaTeX": "latex",
            "js": "javascript",
            "ts": "javascript",
            "typescript": "javascript",
            "c": "cpp",
            "cpp": "cpp",
            "c++": "cpp",
            "h": "cpp",
            "java": "java",
            "sql": "sql",
            "SQLite": "sql",
            "json": "json",
            "yaml": "yaml",
            "yml": "yaml",
            "html": "xml",
            "xml": "xml",
            "svg": "xml",
            "md": "markdown",
            "markdown": "markdown",
            "": "plain",
            "unknown_lang_xyz": "plain",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_language(raw), expected)

    def test_palettes_cover_all_token_types(self):
        hex_re = re.compile(r"^[0-9A-F]{6}$")
        for pal_name, pal in (("LIGHT_PALETTE", LIGHT_PALETTE), ("DARK_PALETTE", DARK_PALETTE)):
            for tok in TOKEN_TYPES:
                self.assertIn(tok, pal, f"{tok} missing from {pal_name}")
                hex_rgb, bold, italic = pal[tok]
                self.assertRegex(hex_rgb, hex_re)
                self.assertIsInstance(bold, bool)
                self.assertIsInstance(italic, bool)

    def test_lossless_tokenization_across_all_languages(self):
        samples = {
            "python": (
                "@dataclass\n"
                "def score_cnv(depth: float, label='DEL') -> float:\n"
                '    """Compute normalized CNV depth ratio."""\n'
                "    # Apply baseline guard\n"
                "    val = len([1, 2, 3]) + 0.42\n"
                "    return val * depth\n"
            ),
            "r": (
                "# R genomic summary\n"
                "library(ggplot2)\n"
                "df <- data.frame(gene = c('BRCA1', 'TP53'), z = c(2.5, -3.1))\n"
                "res <- df %>% summary()\n"
            ),
            "bash": (
                "#!/usr/bin/env bash\n"
                "# Run samtools QC\n"
                'export THREADS=8\n'
                'for bam in "$INPUT_DIR"/*.bam; do\n'
                '  samtools flagstat --threads ${THREADS} "$bam" > "${bam}.stats"\n'
                "done\n"
            ),
            "nextflow": (
                "// Nextflow DSL2 process\n"
                "nextflow.enable.dsl = 2\n"
                "process CALL_CNV {\n"
                "  cpus 4\n"
                "  input:\n"
                "    tuple val(sample_id), path(bam)\n"
                "  script:\n"
                '    """echo ${sample_id}"""\n'
                "}\n"
            ),
            "latex": (
                "% Display equation\n"
                "\\section{Methods}\n"
                "\\begin{equation}\n"
                "  F_1 = \\frac{2 \\cdot TP}{2 \\cdot TP + FP + FN}\n"
                "\\end{equation}\n"
            ),
            "sql": (
                "-- Benchmark query\n"
                "SELECT caller, COUNT(*) AS n_calls, AVG(f1_score)\n"
                "FROM cnv_benchmarks\n"
                "WHERE cohort = 'DDD-UK' AND f1_score >= 0.85\n"
                "GROUP BY caller;\n"
            ),
            "javascript": (
                "// Async fetch helper\n"
                "export async function loadCohort(id) {\n"
                "  const msg = `Loaded ${id}`;\n"
                "  return Math.max(1, 42);\n"
                "}\n"
            ),
            "cpp": (
                "#include <vector>\n"
                "/* Fast interval merge */\n"
                "int main() {\n"
                '  std::vector<int> bins = {1, 2, 3};\n'
                "  return bins.size();\n"
                "}\n"
            ),
            "java": (
                "@Override\n"
                "public class VariantCall {\n"
                '  // Java sample\n'
                '  private final String chrom = "chr17";\n'
                "  public int length() { return 1024; }\n"
                "}\n"
            ),
            "json": (
                '{\n'
                '  "cohort": "DDD-Africa",\n'
                '  "samples": 505,\n'
                '  "validated": true,\n'
                '  "notes": null\n'
                '}\n'
            ),
            "yaml": (
                "---\n"
                "# Pipeline configuration\n"
                "pipeline:\n"
                "  name: CNV-Caller-Combiner\n"
                "  threads: 16\n"
                "  strict_mode: true\n"
                '  profile: "slurm"\n'
            ),
            "xml": (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                "<!-- Exome targets -->\n"
                '<cohort name="DDD-UK" build="GRCh38">\n'
                '  <sample id="S001">passed</sample>\n'
                "</cohort>\n"
            ),
            "markdown": (
                "# Results Summary\n\n"
                "- **Precision** improved with `CatBoost` (*p* < 0.001)\n"
                "> See [methods](methods.md)\n"
            ),
            "plain": "Plain unhighlighted text 123\n  indented line\n",
        }

        expected_non_plain_types = {
            "python": {"decorator", "keyword", "function", "string", "comment", "builtin", "number"},
            "r": {"comment", "keyword", "builtin", "string", "number", "operator"},
            "bash": {"comment", "keyword", "builtin", "decorator", "key", "string", "number"},
            "nextflow": {"comment", "keyword", "builtin", "string", "number"},
            "latex": {"comment", "keyword", "tag", "function", "number"},
            "sql": {"comment", "keyword", "builtin", "string", "number"},
            "javascript": {"comment", "keyword", "function", "string", "builtin", "number"},
            "cpp": {"decorator", "comment", "keyword", "builtin", "number"},
            "java": {"decorator", "keyword", "builtin", "string", "comment", "number"},
            "json": {"key", "string", "number", "keyword"},
            "yaml": {"comment", "key", "number", "keyword", "string", "operator"},
            "xml": {"decorator", "comment", "tag", "key", "string", "operator"},
            "markdown": {"keyword", "operator", "string", "comment", "function"},
        }

        for lang, code in samples.items():
            with self.subTest(language=lang):
                tokens = tokenize_code(code, lang)
                reconstructed = "".join(txt for _, txt in tokens)
                self.assertEqual(reconstructed, code, f"Lossy tokenization for {lang}")
                found_types = {t for t, _ in tokens}
                self.assertTrue(found_types.issubset(set(TOKEN_TYPES)))
                if lang in expected_non_plain_types:
                    for req_type in expected_non_plain_types[lang]:
                        self.assertIn(req_type, found_types, f"{lang} missing expected token type {req_type}")

    def test_highlight_to_html_strict_xhtml_escaping_and_zero_cdn(self):
        code = 'def check(x):\n    return "<script>alert(1)</script>" & x\n'
        light_html = highlight_to_html(code, "python", dark=False, include_language_badge=True)
        dark_html = highlight_to_html(code, "python", dark=True, include_language_badge=False)

        # Must parse as strictly well-formed XML (EPUB 3 XHTML5 guarantee)
        ET.fromstring(light_html)
        ET.fromstring(dark_html)

        # Escaping & zero CDNs
        self.assertNotIn("<script>", light_html)
        self.assertIn("&lt;script&gt;", light_html)
        self.assertNotIn("http://", light_html)
        self.assertNotIn("https://", light_html)
        self.assertIn("PYTHON", light_html)
        self.assertNotIn("mw-code-lang", dark_html)
        self.assertIn(f"#{LIGHT_PALETTE['keyword'][0]}", light_html)
        self.assertIn(f"#{DARK_PALETTE['keyword'][0]}", dark_html)

        # Inline code pill strict XML
        pill = format_inline_code_html("foo_bar <baz> & qux", dark=False)
        ET.fromstring(pill)
        self.assertIn("&lt;baz&gt;", pill)

    def test_redos_and_speed_guard_1000_lines_and_hostile_inputs(self):
        # 1. 1,000-line Python file must tokenize in well under 0.2 s
        py_block = (
            "@staticmethod\n"
            "def compute_metric(alpha=0.05, label='CNV_DEL'):\n"
            "    # Calculate precision and recall across exome bins\n"
            "    items = [i * 2.5 for i in range(100) if i % 3 == 0]\n"
            "    return sum(items) / max(1, len(items))\n"
        )
        thousand_lines = py_block * 200  # 1,000 lines
        t0 = time.perf_counter()
        tokens = tokenize_code(thousand_lines, "python")
        elapsed = time.perf_counter() - t0
        self.assertEqual("".join(t for _, t in tokens), thousand_lines)
        self.assertLess(elapsed, 0.2, f"1,000-line Python tokenization too slow: {elapsed:.4f}s")

        # 2. Hostile ReDoS patterns: unterminated long strings, repeated escapes, long comments
        hostile_cases = [
            ("python", '"' + ('a' * 20000) + ('\\"' * 2000)),
            ("python", "'''" + ("x" * 25000)),
            ("javascript", "/*" + ("*" * 20000) + "unterminated"),
            ("xml", "<div " + ('a="1" ' * 3000) + ">text</div>"),
            ("yaml", "key: " + ('"' + ("v" * 10000)) + "\n"),
            ("sql", "SELECT '" + ("''" * 5000) + "unterminated"),
        ]
        for lang, payload in hostile_cases:
            with self.subTest(hostile_lang=lang):
                ts = time.perf_counter()
                toks = tokenize_code(payload, lang)
                dt = time.perf_counter() - ts
                self.assertEqual("".join(t for _, t in toks), payload)
                self.assertLess(dt, 0.2, f"ReDoS / slowdown detected for {lang}: {dt:.4f}s")


class TestDocxAndDualEngineSyntaxHighlighting(unittest.TestCase):
    """Tests Word (.docx) python-docx, pure-Python OOXML, and Dual-Engine Overleaf builder."""

    SAMPLE_MD = (
        "# Bioinformatics Pipeline\n\n"
        "Run `samtools_depth --min-bq 20` before merging calls.\n\n"
        "```python\n"
        "# Score CNV calls\n"
        "def score_cnv(depth):\n"
        '    return "PATHOGENIC" if depth > 2.5 else "BENIGN"\n'
        "```\n\n"
        "```r\n"
        "# R stats\n"
        "vals <- c(1, 2, 3)\n"
        "mean(vals)\n"
        "```\n\n"
        "```bash\n"
        "# Shell execution\n"
        'export COHORT="DDD-Africa"\n'
        'echo "$COHORT" --verbose\n'
        "```\n"
    )

    def _assert_docx_has_syntax_highlighting(self, docx_path: str):
        root = _read_docx_document_xml(docx_path)
        colors = _extract_run_colors(root)

        # Must contain multiple distinct LIGHT_PALETTE colors (keyword, string, comment, number/builtin)
        expected_hits = {
            LIGHT_PALETTE["keyword"][0],
            LIGHT_PALETTE["string"][0],
            LIGHT_PALETTE["comment"][0],
        }
        self.assertTrue(
            expected_hits.issubset(colors),
            f"Expected syntax colors {expected_hits} in DOCX, got {colors}",
        )

        # Verify code box shading #F1F5F9, blue left border #0284C7, <w:cantSplit/>, and language badges
        xml_text = ET.tostring(root, encoding="unicode")
        self.assertIn("F1F5F9", xml_text)
        self.assertIn("0284C7", xml_text)
        self.assertIn("cantSplit", xml_text)
        self.assertIn("Consolas", xml_text)
        self.assertIn("PYTHON", xml_text)
        self.assertIn("BASH", xml_text)
        self.assertIn("1E293B", xml_text)

        # Verify inline code run has Consolas + inline shading F1F5F9
        inline_shaded = False
        for r in root.findall(".//w:r", NS):
            t = r.find("w:t", NS)
            if t is not None and t.text and "samtools_depth" in t.text:
                rpr = r.find("w:rPr", NS)
                self.assertIsNotNone(rpr)
                rfonts = rpr.find("w:rFonts", NS)
                shd = rpr.find("w:shd", NS)
                self.assertIsNotNone(rfonts)
                self.assertEqual(rfonts.get(f"{W_NS}ascii"), "Consolas")
                self.assertIsNotNone(shd)
                self.assertEqual(shd.get(f"{W_NS}fill"), "F1F5F9")
                inline_shaded = True
        self.assertTrue(inline_shaded, "Inline code run missing Consolas + F1F5F9 shading")

        # Verify xml:space="preserve" preserves leading 4-space indentation
        has_indented = False
        for t in root.findall(".//w:t", NS):
            if t.text and t.text.startswith("    "):
                self.assertEqual(
                    t.get("{http://www.w3.org/XML/1998/namespace}space"),
                    "preserve",
                )
                has_indented = True
        self.assertTrue(has_indented, "Indented code run missing xml:space='preserve'")

    def test_docx_pure_python_ooxml_syntax_highlighting(self):
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "pure_highlighted.docx")
            DocxEngine._export_via_pure_docx(
                self.SAMPLE_MD, out_docx, title="Syntax Test", author="Tester", bibliography=None
            )
            self._assert_docx_has_syntax_highlighting(out_docx)

    def test_docx_python_docx_syntax_highlighting(self):
        if not DocxEngine.is_available():
            self.skipTest("python-docx not installed")
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "pydocx_highlighted.docx")
            DocxEngine._export_via_docx(
                self.SAMPLE_MD, out_docx, title="Syntax Test", author="Tester", bibliography=None
            )
            self._assert_docx_has_syntax_highlighting(out_docx)

    def test_dual_engine_minted_ast_macro_protection_and_builder_highlighting(self):
        tex_src = (
            r"\newcommand{\myval}{EXPANDED_OUTSIDE_ONLY}" + "\n"
            r"\section{Code Listings}" + "\n"
            r"Macro outside: \myval. Use \texttt{cnv\_caller} or \verb|raw_flag=1| here." + "\n\n"
            r"\begin{minted}[linenos]{python}" + "\n"
            r"# Macro \myval must stay literal" + "\n"
            r"def call_cnv(x):" + "\n"
            r"    return 'DEL' if x < 0.5 else 'DUP'" + "\n"
            r"\end{minted}" + "\n\n"
            r"\begin{lstlisting}[language=R, caption={R Analysis}, label={lst:r_code}]" + "\n"
            r"# Compute mean" + "\n"
            r"df <- data.frame(a = c(1, 2, 3))" + "\n"
            r"mean(df$a)" + "\n"
            r"\end{lstlisting}" + "\n"
        )

        # 1. Macro expansion must expand outside minted, yet NOT corrupt \begin{minted}
        expanded = expand_user_macros(tex_src)
        self.assertIn("Macro outside: EXPANDED_OUTSIDE_ONLY.", expanded)
        self.assertIn(r"# Macro \myval must stay literal", expanded)

        # 2. AST must classify both minted and lstlisting as code_block
        elements = parse_latex_document(expanded)
        code_els = [el for el in elements if el["type"] == "code_block"]
        self.assertEqual(len(code_els), 2)
        self.assertIn(r"\begin{minted}", code_els[0]["content"])
        self.assertNotIn("EXPANDED_OUTSIDE_ONLY", code_els[0]["content"])
        self.assertIn(r"\begin{lstlisting}", code_els[1]["content"])

        # 3. Inline \verb|...| and \texttt{...} parsed as mono runs
        runs = parse_latex_to_runs(r"Use \texttt{cnv\_caller} or \verb|raw_flag=1| here.")
        mono_texts = [r["text"] for r in runs if r.get("mono")]
        self.assertEqual(mono_texts, ["cnv_caller", "raw_flag=1"])

        # 4. DocxBuilder renders syntax colors, captions, bookmarks, inline shading, and passes OpenXML audit
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "dual_engine.docx")
            builder = DocxBuilder(title="Dual Engine Syntax")
            try:
                builder.add_heading("Code Listings", level=1)
                builder.add_paragraph(r"Use \texttt{cnv\_caller} or \verb|raw_flag=1| here.")
                for el in code_els:
                    builder.add_code_block(el["content"])
                builder.save(out_docx)
            finally:
                builder.cleanup()

            root = _read_docx_document_xml(out_docx)
            colors = _extract_run_colors(root)
            self.assertIn(LIGHT_PALETTE["keyword"][0], colors)
            self.assertIn(LIGHT_PALETTE["string"][0], colors)
            self.assertIn(LIGHT_PALETTE["comment"][0], colors)
            self.assertIn(LIGHT_PALETTE["builtin"][0], colors)

            xml_str = ET.tostring(root, encoding="unicode")
            self.assertIn("F1F5F9", xml_str)
            self.assertIn("0284C7", xml_str)
            self.assertIn("cantSplit", xml_str)
            self.assertIn("ref_lst_r_code", xml_str)
            self.assertIn("R Analysis", xml_str)

            # Inline \texttt and \verb runs have Consolas + F1F5F9 shading
            shaded_inlines = set()
            for r in root.findall(".//w:r", NS):
                t = r.find("w:t", NS)
                rpr = r.find("w:rPr", NS)
                if t is not None and t.text in ("cnv_caller", "raw_flag=1") and rpr is not None:
                    shd = rpr.find("w:shd", NS)
                    if shd is not None and shd.get(f"{W_NS}fill") == "F1F5F9":
                        shaded_inlines.add(t.text)
            self.assertEqual(shaded_inlines, {"cnv_caller", "raw_flag=1"})

            # OpenXML compliance gate must pass cleanly
            audit = audit_openxml_compliance(out_docx)
            self.assertTrue(audit["passed"], f"OpenXML compliance failed: {audit.get('findings')}")


class TestLatexEpubAndRevealExporters(unittest.TestCase):
    """Tests LaTeX, EPUB 3, Beamer, and offline Reveal.js syntax highlighting exporters."""

    def test_latex_exporter_listings_preamble_and_inline_code_escaping(self):
        md = (
            "# Implementation\n\n"
            "Call `foo_bar` with `100% #1 & $HOME {a^2}~\\path`.\n\n"
            "```python\n"
            "def run():\n"
            '    return "ok"\n'
            "```\n\n"
            "```nextflow\n"
            "// DSL2 channel\n"
            "workflow { main: println 'hi' }\n"
            "```\n\n"
            "```\n"
            "plain untagged block\n"
            "```\n"
        )
        tex = ManuscriptExporter.export_latex(md, title="Paper", author="Author")

        self.assertIn(r"\usepackage{listings}", tex)
        self.assertIn(r"\usepackage{xcolor}", tex)
        self.assertIn(r"\lstset{", tex)
        self.assertIn(r"\definecolor{mwCodeKeyword}", tex)
        self.assertIn(r"\begin{lstlisting}[language=Python]", tex)
        self.assertIn("morecomment=[l]{//}", tex)
        self.assertIn(r"\begin{verbatim}" + "\nplain untagged block\n" + r"\end{verbatim}", tex)

        # Exact single-pass inline code escaping
        self.assertIn(r"\texttt{foo\_bar}", tex)
        self.assertIn(
            r"\texttt{100\% \#1 \& \$HOME \{a\textasciicircum{}2\}\textasciitilde{}\textbackslash{}path}",
            tex,
        )

        # Document without any code blocks should NOT bloat preamble with listings
        plain_tex = ManuscriptExporter.export_latex("# Intro\n\nNo code here.\n")
        self.assertNotIn(r"\usepackage{listings}", plain_tex)

        # LaTeX language mapping helper check
        self.assertEqual(latex_listings_language("py"), "Python")
        self.assertEqual(latex_listings_language("R"), "R")
        self.assertEqual(latex_listings_language("zsh"), "bash")
        self.assertEqual(latex_listings_language("c++"), "C++")
        self.assertEqual(latex_listings_language("tex"), "TeX")
        self.assertEqual(latex_listings_language("html"), "XML")
        self.assertIn("language=SQL", latex_listings_options("sql"))
        self.assertIn(r"\lstset{", build_latex_lstset_preamble())
        self.assertEqual(escape_latex_inline_code("a_b"), r"a\_b")

    def test_epub3_xhtml_syntax_highlighting_and_inline_pills(self):
        chapters = [
            {
                "title": "Pipeline Code",
                "content": (
                    "First inspect `sample_id_01` before launching.\n\n"
                    "```python\n"
                    "# Check depth\n"
                    "def is_del(ratio):\n"
                    "    return ratio < 0.65\n"
                    "```\n"
                ),
            }
        ]
        with tempfile.TemporaryDirectory() as td:
            epub_path = os.path.join(td, "code_book.epub")
            Epub3Exporter.export_epub(chapters, epub_path, title="Code Book", author="Author")
            with zipfile.ZipFile(epub_path, "r") as zf:
                ch1 = zf.read("OEBPS/chapter_001.xhtml").decode("utf-8")
                # Strict XML well-formedness check
                ET.fromstring(ch1.encode("utf-8"))
                self.assertIn('class="mw-code-block"', ch1)
                self.assertIn('data-language="python"', ch1)
                self.assertIn('class="mw-tok-keyword"', ch1)
                self.assertIn('class="mw-tok-comment"', ch1)
                self.assertIn('class="mw-inline-code"', ch1)
                self.assertIn("sample_id_01", ch1)
                # Zero external CDN links inside chapter body (exclude standard XML xmlns URIs on <html>)
                body_only = ch1.split("<body", 1)[1]
                self.assertNotIn("http://", body_only)
                self.assertNotIn("https://", body_only)
                self.assertNotIn("<script", ch1.lower())

    def test_reveal_html_and_beamer_syntax_highlighting(self):
        deck_md = (
            "---\n"
            "title: CNV Talk\n"
            "author: Researcher\n"
            "---\n\n"
            "## Python Demo\n"
            "Inspect `cnv_calls_v2` using:\n\n"
            "```python\n"
            "# Filter calls\n"
            "def keep_rare(iaf):\n"
            "    return iaf < 0.01\n"
            "```\n\n"
            "## Raw Output\n"
            "```\n"
            "PASS 100%\n"
            "```\n"
        )
        # 1. Reveal.js offline HTML (dark theme)
        reveal_html = SlideDeckExporter.export_reveal_html(deck_md, theme="dark")
        self.assertIn('class="mw-code-block"', reveal_html)
        self.assertIn('class="mw-tok-keyword"', reveal_html)
        self.assertIn('class="mw-tok-comment"', reveal_html)
        self.assertIn(f"#{DARK_PALETTE['keyword'][0]}", reveal_html)
        self.assertIn('class="mw-inline-code"', reveal_html)
        self.assertIn("cnv_calls_v2", reveal_html)
        self.assertNotIn("http://", reveal_html)
        self.assertNotIn("https://", reveal_html)

        # 2. Beamer LaTeX
        beamer_tex = SlideDeckExporter.export_beamer(deck_md)
        self.assertIn(r"\usepackage{listings}", beamer_tex)
        self.assertIn(r"\lstset{", beamer_tex)
        self.assertIn(r"\begin{frame}[fragile]{Python Demo}", beamer_tex)
        self.assertIn(r"\begin{lstlisting}[language=Python]", beamer_tex)
        self.assertIn(r"\texttt{cnv\_calls\_v2}", beamer_tex)
        self.assertIn(r"\begin{frame}[fragile]{Raw Output}", beamer_tex)
        self.assertIn(r"\begin{verbatim}", beamer_tex)


if __name__ == "__main__":
    unittest.main()
