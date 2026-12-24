"""
Wave H Regression Suite — Interactive Paginated Print-Layout Word Canvas,
Local LibreOffice (`soffice`) 1:1 Print Preview Bridge, and DocxEditorTab
View-Mode / Paper / Margin / Theme Integration.
"""

import ast
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.editors.docx_editor import DocxEditorTab
from multi_writer.editors.libreoffice_bridge import (
    LibreOfficeBridge,
    build_soffice_convert_command,
    detect_libreoffice,
    render_docx_to_pdf_1to1,
    render_pdf_pages_to_png,
)
from multi_writer.editors.paginated_word_canvas import (
    MARGIN_PRESETS_MM,
    PaginatedWordCanvas,
    analyze_paginated_document,
    build_paginated_word_html,
)
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _build_valid_pdf_bytes(num_pages: int = 2) -> bytes:
    """Build a syntactically exact, pypdf-clean PDF with `num_pages` blank A4 pages."""
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        (
            f"2 0 obj << /Type /Pages /Kids ["
            + " ".join(f"{i + 3} 0 R" for i in range(num_pages))
            + f"] /Count {num_pages} >> endobj\n"
        ).encode("ascii"),
    ]
    for i in range(num_pages):
        objs.append(
            f"{i + 3} 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >> endobj\n".encode("ascii")
        )
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


_MINIMAL_TWO_PAGE_PDF = _build_valid_pdf_bytes(2)


class TestBuildPaginatedWordHtml(unittest.TestCase):
    """Verifies pure-Python paginated print-layout HTML generation, orientation swaps, redlines, and XSS safety."""

    RICH_DOC = (
        "# Chapter 4: Multi-Caller Benchmarking\n\n"
        "This portrait introduction verifies {++enhanced sensitivity++} over {--legacy heuristics--} "
        "using {~~random forest~>CatBoost~~} {>>Prof. Lombard: Confirm Table 1<<}.\n\n"
        "![Architecture Diagram](figures/pipeline.png){width=70%}\n\n"
        "<!-- section:landscape -->\n\n"
        "## Wide Benchmark Comparison\n\n"
        "| Caller | Recall | Precision | F1 |\n"
        "| --- | --- | --- | --- |\n"
        "| ExomeDepth | 0.89 | 0.84 | 0.86 |\n"
        "| Ensemble | 0.96 | 0.94 | 0.95 |\n\n"
        "<!-- section:portrait -->\n\n"
        "## Portrait Conclusion\n\n"
        "Concluding remarks returned cleanly to portrait dimensions.\n"
    )

    def test_a4_and_us_letter_sheets_ruler_headers_footers_and_portrait_landscape_portrait(self):
        # 1. A4 + Academic Thesis margins + Portrait -> Landscape -> Portrait
        html_a4 = build_paginated_word_html(
            self.RICH_DOC,
            paper="A4",
            margins_mm=(25, 25, 25, 20),
            header="{TITLE} — Draft",
            footer="Confidential",
            title="PhD Thesis",
            theme_name="light",
        )
        # Physical A4 dimensions & drop-shadow sheets
        self.assertIn("width: 210mm; min-height: 297mm;", html_a4)
        self.assertIn("width: 297mm; min-height: 210mm;", html_a4)
        self.assertIn("box-shadow:", html_a4)
        self.assertIn('data-paper="A4"', html_a4)
        self.assertIn("--mw-margin-left: 20.0mm;", html_a4)

        # Interactive top margin ruler in cm with draggable margin guides
        self.assertIn('id="mwTopRuler"', html_a4)
        self.assertIn('data-unit="cm"', html_a4)
        self.assertIn("mw-margin-handle-left", html_a4)
        self.assertIn("mw-margin-handle-right", html_a4)

        # Live editable headers & footers with Page X of Y numbering across 3 sheets
        self.assertIn('data-region="header"', html_a4)
        self.assertIn('data-region="footer"', html_a4)
        self.assertIn('contenteditable="true"', html_a4)
        self.assertIn("PhD Thesis — Draft", html_a4)
        self.assertIn("Confidential", html_a4)
        self.assertIn("Page 1 of 3", html_a4)
        self.assertIn("Page 2 of 3", html_a4)
        self.assertIn("Page 3 of 3", html_a4)

        # Genuine Portrait -> Landscape -> Portrait sheet classes & swapped dimensions
        self.assertEqual(html_a4.count('<section class="mw-page-sheet '), 3)
        self.assertEqual(html_a4.count('data-orientation="portrait"'), 2)
        self.assertEqual(html_a4.count('data-orientation="landscape"'), 1)
        self.assertIn("mw-page-portrait", html_a4)
        self.assertIn("mw-page-landscape", html_a4)
        self.assertIn('style="width:210mm;min-height:297mm;"', html_a4)
        self.assertIn('style="width:297mm;min-height:210mm;"', html_a4)
        self.assertLess(html_a4.index('data-orientation="portrait"'), html_a4.index('data-orientation="landscape"'))
        self.assertLess(
            html_a4.index('data-orientation="landscape"'),
            html_a4.rindex('data-orientation="portrait"'),
        )

        # Track Changes CriticMarkup redlines & comments
        self.assertIn("mw-track-ins", html_a4)
        self.assertIn("enhanced sensitivity", html_a4)
        self.assertIn("mw-track-del", html_a4)
        self.assertIn("legacy heuristics", html_a4)
        self.assertIn("random forest", html_a4)
        self.assertIn("CatBoost", html_a4)
        self.assertIn("mw-track-comment", html_a4)
        self.assertIn("Prof. Lombard: Confirm Table 1", html_a4)

        # Drag-resizable figure & table hooks + width sync attribute
        self.assertIn('data-resizable="image"', html_a4)
        self.assertIn('data-width-pct="70"', html_a4)
        self.assertIn('data-resizable="table"', html_a4)
        self.assertIn('data-resize-handle="e"', html_a4)
        self.assertIn('data-resize-handle="se"', html_a4)

        # 2. US Letter sheets & inch ruler
        html_letter = build_paginated_word_html(
            self.RICH_DOC,
            paper="US Letter",
            margins_mm=(12.7, 12.7, 12.7, 12.7),
            footer="Page {PAGE} of {NUMPAGES}",
            theme_name="light",
        )
        self.assertIn('data-paper="US Letter"', html_letter)
        self.assertIn('data-unit="in"', html_letter)
        self.assertIn("mw-paper-letter", html_letter)
        self.assertIn('style="width:8.5in;min-height:11in;"', html_letter)
        self.assertIn('style="width:11in;min-height:8.5in;"', html_letter)
        self.assertIn("Page 1 of 3", html_letter)
        self.assertIn("Page 3 of 3", html_letter)

    def test_theme_framing_keeps_paper_crisp_across_light_dark_and_sepia(self):
        md = "# Theme Test\n\nCrisp physical paper sheets."
        html_light = build_paginated_word_html(md, theme_name="light")
        html_dark = build_paginated_word_html(md, theme_name="dark")
        html_sepia = build_paginated_word_html(md, theme_name="sepia")

        self.assertIn('data-theme="light"', html_light)
        self.assertIn("--mw-paper-bg: #ffffff;", html_light)

        # Dark mode uses dark desk surround while keeping paper crisp white!
        self.assertIn('data-theme="dark"', html_dark)
        self.assertIn("--mw-desk-bg: #0f172a;", html_dark)
        self.assertIn("--mw-paper-bg: #ffffff;", html_dark)

        # Book Sepia uses warm archival desk and warm-sepia paper!
        self.assertIn('data-theme="sepia"', html_sepia)
        self.assertIn("--mw-paper-bg: #faf4e6;", html_sepia)
        self.assertIn("--mw-paper-fg: #2f251b;", html_sepia)

    def test_xss_sanitization_neutralizes_scripts_handlers_and_javascript_urls(self):
        hostile_md = (
            "# Safe Title <script>alert('xss_h1')</script>\n\n"
            "Prose with <img src=x onerror=alert('xss_img')> and "
            "<iframe src='https://evil.invalid'></iframe> and "
            "<svg onload=alert('xss_svg')></svg>.\n\n"
            "[Click Evil](javascript:alert('xss_link')) and "
            "![Bad Image](javascript:alert('xss_md_img'))\n\n"
            "Redline {++<script>alert('xss_ins')</script>clean++} and "
            "{--<img src=x onerror=alert('xss_del')>old--}.\n"
        )
        rendered = build_paginated_word_html(
            hostile_md,
            header="<script>alert('xss_hdr')</script>Running Header",
            footer="<img src=x onerror=alert('xss_ftr')>Footer",
            title="<script>alert('xss_title')</script>Doc",
            editable=False,
        )
        # Zero attacker script payloads or event handlers survive anywhere in rendered HTML
        for forbidden in (
            "<script",
            "alert('xss",
            "onerror=",
            "onload=",
            "javascript:",
            "<iframe",
            "<svg",
        ):
            self.assertNotIn(forbidden, rendered.lower(), f"XSS payload leaked: {forbidden}")
        self.assertIn("Running Header", rendered)
        self.assertIn("Footer", rendered)
        self.assertIn("clean", rendered)
        self.assertIn("old", rendered)

        # Also verify editable=True (default interactive mode) never leaks any attacker payload
        rendered_interactive = build_paginated_word_html(
            hostile_md,
            header="<script>alert('xss_hdr')</script>Running Header",
            footer="<img src=x onerror=alert('xss_ftr')>Footer",
            title="<script>alert('xss_title')</script>Doc",
            editable=True,
        )
        for forbidden in ("alert('xss", "onerror=", "onload=", "javascript:", "<iframe", "<svg"):
            self.assertNotIn(forbidden, rendered_interactive.lower(), f"Interactive XSS leak: {forbidden}")

    def test_explicit_and_automatic_multi_page_pagination(self):
        long_para = " ".join(["genomics"] * 260)
        md = f"# Page One\n\n{long_para}\n\n{long_para}\n\n---pagebreak---\n\n# Explicit Next Page\n\nShort text.\n"
        info = analyze_paginated_document(md, paper="A4", margins_mm=(25, 25, 25, 25))
        self.assertGreaterEqual(info["page_count"], 3)
        self.assertGreaterEqual(info["word_count"], 520)
        rendered = build_paginated_word_html(md, paper="A4")
        self.assertIn(f"Page 1 of {info['page_count']}", rendered)
        self.assertIn(f"Page {info['page_count']} of {info['page_count']}", rendered)

    def test_code_fences_do_not_trigger_false_orientation_breaks(self):
        md = (
            "# Code Example\n\n"
            "```markdown\n"
            "<!-- section:landscape -->\n"
            "```\n\n"
            "Still portrait after fenced example.\n"
        )
        info = analyze_paginated_document(md, paper="A4")
        self.assertEqual(info["page_count"], 1)
        self.assertEqual(info["page_orientations"], ["portrait"])
        self.assertEqual(len(info["orientation_sections"]), 1)


class TestLibreOfficeBridge(unittest.TestCase):
    """Tests LibreOffice detection, isolated UserInstallation profile command, timeouts, errors, and PNG rasterizer."""

    def test_detect_libreoffice_path_standard_and_absent(self):
        with mock.patch("multi_writer.editors.libreoffice_bridge.shutil.which", side_effect=["/usr/bin/soffice"]):
            self.assertEqual(detect_libreoffice(), "/usr/bin/soffice")

        with mock.patch("multi_writer.editors.libreoffice_bridge.shutil.which", return_value=None), \
             mock.patch("multi_writer.editors.libreoffice_bridge.os.path.isfile", side_effect=lambda p: p == "/opt/libreoffice/program/soffice"):
            self.assertEqual(
                detect_libreoffice(extra_candidates=["/opt/libreoffice/program/soffice"]),
                "/opt/libreoffice/program/soffice",
            )

        with mock.patch("multi_writer.editors.libreoffice_bridge.shutil.which", return_value=None), \
             mock.patch("multi_writer.editors.libreoffice_bridge.os.path.isfile", return_value=False):
            self.assertIsNone(detect_libreoffice())
            self.assertFalse(LibreOfficeBridge.is_available())

    def test_render_docx_to_pdf_isolated_profile_success_and_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="mw_wh_lo_ok_") as td:
            docx_fp = os.path.join(td, "thesis.docx")
            out_dir = os.path.join(td, "out_pdf")
            with open(docx_fp, "wb") as fh:
                fh.write(b"PK\x03\x04dummy-docx")

            captured_cmd = []
            observed_profile_dirs = []

            def fake_run(cmd, **kwargs):
                captured_cmd.extend(cmd)
                # Verify isolated -env:UserInstallation profile exists during run!
                env_args = [a for a in cmd if a.startswith("-env:UserInstallation=")]
                self.assertEqual(len(env_args), 1)
                uri = env_args[0].split("=", 1)[1]
                self.assertTrue(uri.startswith("file://"))
                from urllib.parse import urlparse
                from urllib.request import url2pathname
                prof_path = url2pathname(urlparse(uri).path)
                observed_profile_dirs.append(prof_path)
                self.assertTrue(os.path.isdir(prof_path))

                # Produce expected 2-page PDF inside --outdir
                outdir_idx = cmd.index("--outdir")
                target_pdf = os.path.join(cmd[outdir_idx + 1], "thesis.pdf")
                with open(target_pdf, "wb") as pdf_fh:
                    pdf_fh.write(_MINIMAL_TWO_PAGE_PDF)
                return subprocess.CompletedProcess(cmd, 0, stdout="convert OK", stderr="")

            with mock.patch("multi_writer.editors.libreoffice_bridge.detect_libreoffice", return_value="/usr/bin/soffice"), \
                 mock.patch("multi_writer.editors.libreoffice_bridge.subprocess.run", side_effect=fake_run):
                res = render_docx_to_pdf_1to1(docx_fp, out_dir, timeout_sec=30)

            self.assertTrue(res["ok"])
            self.assertEqual(res["engine"], "libreoffice")
            self.assertEqual(res["page_count"], 2)
            self.assertIsNone(res["error"])
            self.assertTrue(os.path.isfile(res["pdf_path"]))

            # Verify mandatory LibreOffice isolation flags
            for flag in ("--headless", "--norestore", "--nolockcheck", "--convert-to", "pdf"):
                self.assertIn(flag, captured_cmd)

            # Verify temp UserInstallation profile was cleaned up after exit
            self.assertEqual(len(observed_profile_dirs), 1)
            self.assertFalse(os.path.exists(observed_profile_dirs[0]))

    def test_render_docx_to_pdf_unavailable_timeout_and_error_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="mw_wh_lo_err_") as td:
            docx_fp = os.path.join(td, "draft.docx")
            out_dir = os.path.join(td, "out")
            with open(docx_fp, "wb") as fh:
                fh.write(b"PK\x03\x04dummy")

            # 1. Unavailable soffice -> graceful notice without spawning subprocess
            with mock.patch("multi_writer.editors.libreoffice_bridge.detect_libreoffice", return_value=None), \
                 mock.patch("multi_writer.editors.libreoffice_bridge.subprocess.run") as m_run:
                res_unavail = LibreOfficeBridge.render_docx_to_pdf_1to1(docx_fp, out_dir)
                self.assertFalse(res_unavail["ok"])
                self.assertFalse(res_unavail["available"])
                self.assertIsNone(res_unavail["pdf_path"])
                self.assertIn("not detected", res_unavail["error"].lower())
                m_run.assert_not_called()

            # 2. Timeout -> graceful error + temp profile cleaned up
            timeout_profiles = []

            def fake_timeout(cmd, **kwargs):
                uri = [a for a in cmd if a.startswith("-env:UserInstallation=")][0].split("=", 1)[1]
                timeout_profiles.append(uri[len("file://"):])
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=5)

            with mock.patch("multi_writer.editors.libreoffice_bridge.detect_libreoffice", return_value="/usr/bin/soffice"), \
                 mock.patch("multi_writer.editors.libreoffice_bridge.subprocess.run", side_effect=fake_timeout):
                res_to = render_docx_to_pdf_1to1(docx_fp, out_dir, timeout_sec=5)
            self.assertFalse(res_to["ok"])
            self.assertIn("timed out", res_to["error"].lower())
            self.assertEqual(len(timeout_profiles), 1)
            self.assertFalse(os.path.exists(timeout_profiles[0]))

            # 3. Non-zero exit -> graceful error + temp profile cleaned up
            fail_profiles = []

            def fake_fail(cmd, **kwargs):
                uri = [a for a in cmd if a.startswith("-env:UserInstallation=")][0].split("=", 1)[1]
                fail_profiles.append(uri[len("file://"):])
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="soffice conversion failed")

            with mock.patch("multi_writer.editors.libreoffice_bridge.detect_libreoffice", return_value="/usr/bin/soffice"), \
                 mock.patch("multi_writer.editors.libreoffice_bridge.subprocess.run", side_effect=fake_fail):
                res_fail = render_docx_to_pdf_1to1(docx_fp, out_dir)
            self.assertFalse(res_fail["ok"])
            self.assertIn("soffice conversion failed", res_fail["error"])
            self.assertEqual(len(fail_profiles), 1)
            self.assertFalse(os.path.exists(fail_profiles[0]))

            # 4. Command builder helper sanity
            cmd = build_soffice_convert_command("/usr/bin/soffice", docx_fp, out_dir, td)
            self.assertTrue(any(arg.startswith("-env:UserInstallation=file://") for arg in cmd))

    def test_render_pdf_pages_to_png_gs_pdftoppm_and_missing(self):
        with tempfile.TemporaryDirectory(prefix="mw_wh_png_") as td:
            pdf_fp = os.path.join(td, "sample.pdf")
            png_dir = os.path.join(td, "pngs")
            with open(pdf_fp, "wb") as fh:
                fh.write(_MINIMAL_TWO_PAGE_PDF)

            # 1. Mocked Ghostscript (-dSAFER) path producing 2 ordered PNGs
            seen_gs_cmd = []

            def fake_gs(cmd, **kwargs):
                seen_gs_cmd.extend(cmd)
                os.makedirs(png_dir, exist_ok=True)
                for idx in (2, 1):
                    with open(os.path.join(png_dir, f"sample_p_{idx:03d}.png"), "wb") as out_fh:
                        out_fh.write(b"\x89PNG\r\n\x1a\n")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch(
                "multi_writer.editors.libreoffice_bridge.shutil.which",
                side_effect=lambda name: "/usr/bin/gs" if name == "gs" else None,
            ), mock.patch("multi_writer.editors.libreoffice_bridge.subprocess.run", side_effect=fake_gs):
                pngs = render_pdf_pages_to_png(pdf_fp, png_dir, dpi=150, max_pages=10)

            self.assertEqual(len(pngs), 2)
            self.assertTrue(pngs[0].endswith("sample_p_001.png"))
            self.assertTrue(pngs[1].endswith("sample_p_002.png"))
            self.assertIn("-dSAFER", seen_gs_cmd)
            self.assertIn("-r150", seen_gs_cmd)

            # 2. Neither pdftoppm nor gs installed -> clean empty list
            with mock.patch("multi_writer.editors.libreoffice_bridge.shutil.which", return_value=None):
                self.assertEqual(render_pdf_pages_to_png(pdf_fp, png_dir), [])


class TestPaginatedWordCanvasAndDocxEditorIntegration(unittest.TestCase):
    """Tests PaginatedWordCanvas widget and DocxEditorTab view switching, presets, LibreOffice fallback, and 3 themes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_paginated_word_canvas_widget_signals_and_themes(self):
        canvas = PaginatedWordCanvas()
        try:
            # Under offscreen/headless QPA, QWebEngineView is safely bypassed
            self.assertFalse(canvas.is_using_webengine())

            metrics_events = []
            edit_events = []
            canvas.page_metrics_changed.connect(lambda m: metrics_events.append(m))
            canvas.markdown_edited.connect(lambda txt: edit_events.append(txt))

            sample = (
                "# Canvas Doc\n\nPortrait intro.\n\n"
                "<!-- section:landscape -->\n\nWide table.\n\n"
                "<!-- section:portrait -->\n\nBack to portrait.\n"
            )
            metrics = canvas.set_markdown(
                sample,
                paper="A4",
                margins_mm=(25, 25, 25, 20),
                header="Thesis Header",
                footer="Page {PAGE} of {NUMPAGES}",
            )
            self.assertEqual(metrics["page_count"], 3)
            self.assertEqual(metrics["paper_size"], "A4")
            self.assertEqual(len(metrics["orientation_sections"]), 3)
            self.assertGreater(metrics["word_count"], 5)
            self.assertEqual(canvas.get_page_metrics()["page_count"], 3)
            self.assertGreaterEqual(len(metrics_events), 1)

            # Simulated interactive edit emits markdown_edited & refreshes metrics
            canvas.notify_markdown_edited("# Updated Canvas\n\nShort edit.")
            self.assertEqual(len(edit_events), 1)
            self.assertIn("# Updated Canvas", edit_events[0])
            self.assertEqual(canvas.get_page_metrics()["page_count"], 1)

            # All 3 themes apply cleanly
            for theme_name, expected_paper_bg in (
                ("light", "#ffffff"),
                ("dark", "#ffffff"),
                ("sepia", "#faf4e6"),
            ):
                applied = canvas.apply_theme(theme_name)
                self.assertEqual(applied, theme_name)
                self.assertIn(f'data-theme="{theme_name}"', canvas.get_html())
                self.assertIn(f"--mw-paper-bg: {expected_paper_bg};", canvas.get_html())
        finally:
            cleanup_widget(canvas)

    def test_docx_editor_tab_view_modes_paper_margins_libreoffice_fallback_and_three_themes(self):
        tab = DocxEditorTab()
        try:
            doc_md = (
                "# Wave H Word Canvas Test\n\n"
                "Introduction with {++tracked addition++} and {--tracked deletion--}.\n\n"
                "<!-- section:landscape -->\n\n"
                "| Metric | Value |\n| --- | --- |\n| Precision | 0.98 |\n\n"
                "<!-- section:portrait -->\n\n"
                "Summary paragraph.\n"
            )
            tab.set_text(doc_md)

            # 1. Default view mode is Edit Flow (preserving all Wave E & Wave G behavior)
            self.assertEqual(tab.get_view_mode(), "Edit Flow")
            self.assertEqual(tab.workspace_stack.currentIndex(), 0)

            # 2. Switch across all 3 view modes via combo and API
            tab.cb_view_mode.setCurrentText("Paginated Print Layout")
            self.assertEqual(tab.get_view_mode(), "Paginated Print Layout")
            self.assertEqual(tab.workspace_stack.currentIndex(), 1)
            metrics = tab.paginated_canvas.get_page_metrics()
            self.assertEqual(metrics["page_count"], 3)
            self.assertEqual(metrics["paper_size"], "A4")

            # 3. Paper size selector switches A4 <-> US Letter cleanly
            tab.cb_paper_size.setCurrentText("US Letter")
            self.assertEqual(tab.get_paper_size(), "US Letter")
            self.assertEqual(tab.paginated_canvas.get_page_metrics()["paper_size"], "US Letter")
            self.assertIn('data-paper="US Letter"', tab.paginated_canvas.get_html())

            tab.set_paper_size("A4")
            self.assertEqual(tab.get_paper_size(), "A4")
            self.assertIn('data-paper="A4"', tab.paginated_canvas.get_html())

            # 4. Margin presets update both mm and inch margins + Paginated Canvas HTML
            for preset_name, expected_mm in MARGIN_PRESETS_MM.items():
                tab.cb_bar_margins.setCurrentText(preset_name)
                self.assertEqual(tab.get_page_margins_mm(), expected_mm)
                self.assertIn(f"--mw-margin-left: {expected_mm[3]}mm;", tab.paginated_canvas.get_html())
                self.assertAlmostEqual(tab.get_page_margins()["left"], expected_mm[3] / 25.4, places=3)

            # 5. Live Header & Footer fields propagate to PaginatedWordCanvas
            tab.set_header_text("Running Thesis Header")
            tab.set_footer_text("Page {PAGE} of {NUMPAGES}")
            canvas_html = tab.paginated_canvas.get_html()
            self.assertIn("Running Thesis Header", canvas_html)
            self.assertIn("Page 1 of 3", canvas_html)
            self.assertIn("Page 3 of 3", canvas_html)

            # 6. Switch to LibreOffice 1:1 Print Preview & click Render when soffice is absent -> graceful notice!
            with mock.patch("multi_writer.editors.libreoffice_bridge.detect_libreoffice", return_value=None):
                tab.cb_view_mode.setCurrentText("LibreOffice 1:1 Print Preview")
                self.assertEqual(tab.get_view_mode(), "LibreOffice 1:1 Print Preview")
                self.assertEqual(tab.workspace_stack.currentIndex(), 2)
                res_missing = tab.render_libreoffice_1to1()
                self.assertFalse(res_missing["ok"])
                self.assertFalse(res_missing["available"])
                self.assertIn("not installed", tab.lbl_libreoffice_status.text().lower())

            # 6b. Trigger btn_libreoffice_render with mocked soffice success -> renders 2-page PDF preview!
            with tempfile.TemporaryDirectory(prefix="mw_wh_tab_lo_") as lo_td:
                fake_pdf = os.path.join(lo_td, "preview.pdf")
                fake_png = os.path.join(lo_td, "preview_p_001.png")
                with open(fake_pdf, "wb") as pf:
                    pf.write(_MINIMAL_TWO_PAGE_PDF)
                with open(fake_png, "wb") as imgf:
                    imgf.write(b"\x89PNG\r\n\x1a\n")
                with mock.patch.object(
                    LibreOfficeBridge,
                    "render_docx_to_pdf_1to1",
                    return_value={
                        "ok": True,
                        "pdf_path": fake_pdf,
                        "page_count": 2,
                        "engine": "libreoffice",
                        "available": True,
                        "error": None,
                    },
                ), mock.patch.object(
                    LibreOfficeBridge,
                    "render_pdf_pages_to_png",
                    return_value=[fake_png],
                ):
                    tab.set_view_mode("Edit Flow")
                    tab.btn_libreoffice_render.click()
                    self.assertEqual(tab.get_view_mode(), "LibreOffice 1:1 Print Preview")
                    self.assertIn("2 page(s)", tab.lbl_libreoffice_status.text())
                    self.assertTrue((tab._last_libreoffice_result or {}).get("ok"))

            # 6c. Live canvas edits sync back cleanly into DocxEditorTab
            tab.paginated_canvas.notify_markdown_edited("# Synced From Canvas\n\nUpdated text.")
            self.assertIn("# Synced From Canvas", tab.get_text())

            # 7. Switch back to Edit Flow cleanly
            tab.set_view_mode("Edit Flow")
            self.assertEqual(tab.get_view_mode(), "Edit Flow")
            self.assertEqual(tab.workspace_stack.currentIndex(), 0)

            # 8. All 3 themes (Light, Dark, Book Sepia) propagate across DocxEditorTab & PaginatedWordCanvas
            for dark_flag, mode_name, paper_hex in (
                (False, "light", "#ffffff"),
                (True, "dark", "#ffffff"),
                (False, "sepia", "#faf4e6"),
            ):
                tab.apply_theme(dark_flag, mode=mode_name)
                self.assertEqual(tab._theme_mode, mode_name)
                self.assertIn(f'data-theme="{mode_name}"', tab.paginated_canvas.get_html())
                self.assertIn(f"--mw-paper-bg: {paper_hex};", tab.paginated_canvas.get_html())
        finally:
            cleanup_widget(tab)


class TestWaveHWordCanvasHygiene(unittest.TestCase):
    """AST hygiene: 0 silent `except ...: pass`, 0 direct PyQt imports, 0 `eval`/`exec` across owned files."""

    OWNED_FILES = (
        "multi_writer/editors/paginated_word_canvas.py",
        "multi_writer/editors/libreoffice_bridge.py",
        "multi_writer/editors/docx_editor.py",
        "tests/test_waveH_word_canvas.py",
    )

    def test_zero_silent_except_pass_direct_pyqt_or_eval_exec(self):
        silent_excepts = []
        pyqt_imports = []
        eval_exec_calls = []

        for rel in self.OWNED_FILES:
            fpath = REPO_ROOT / rel
            src = fpath.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1:
                        stmt = node.body[0]
                        if isinstance(stmt, ast.Pass):
                            silent_excepts.append(f"{rel}:{node.lineno}")
                        elif (
                            isinstance(stmt, ast.Expr)
                            and isinstance(stmt.value, ast.Constant)
                            and stmt.value.value is Ellipsis
                        ):
                            silent_excepts.append(f"{rel}:{node.lineno}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("PyQt"):
                            pyqt_imports.append(f"{rel}:{node.lineno}:{alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod.startswith("PyQt"):
                        pyqt_imports.append(f"{rel}:{node.lineno}:{mod}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in ("eval", "exec"):
                        eval_exec_calls.append(f"{rel}:{node.lineno}:{node.func.id}")

        self.assertEqual(silent_excepts, [], f"Silent except ...: pass found: {silent_excepts}")
        self.assertEqual(pyqt_imports, [], f"Direct PyQt imports found: {pyqt_imports}")
        self.assertEqual(eval_exec_calls, [], f"Forbidden eval/exec calls found: {eval_exec_calls}")


if __name__ == "__main__":
    unittest.main()
