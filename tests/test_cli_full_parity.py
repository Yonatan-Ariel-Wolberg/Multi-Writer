"""
Full-Suite Headless CLI Parity & Hardening End-to-End Test Suite (`multiwriter`)
================================================================================
Verifies 100% headless (zero GUI/X11) parity across:
  - All 9 existing Dual-Engine & TeX-Cache subcommands/actions (`build`, `dual`,
    `audit`, `parity`, `tex-cache` [`inspect`, `verify`, `export`, `import`])
  - All 23 full-suite engine groups (28 top-level commands + 2 aliases):
    1.  `pdf` (`info`, `merge`, `split`, `rotate`, `stamp`, `annotate`, `scrub`, `extract-text`)
    2.  `smartart` (all 9 layouts + palettes)
    3.  `mermaid` (inspect + SVG render)
    4.  `templates` (`list`, `render`, `mail-merge` across 50 templates)
    5.  `vector-scale` & `dpi-check` (7 physical media presets Business Card -> ISO A0)
    6.  `stats` (`descriptive`, `ttest`/`welch`, `corr`, `ols`, `anova`, `pca`, `vif`)
    7.  `sql` (read-only SQL against `.sqlite` & `.csv` + write rejection)
    8.  `etl` (NodeStream KNIME-style filter, mutate, deduplicate, aggregate, recipe)
    9.  `calc` (CellMatrix formula evaluation + `.xlsx`/`.ods`/`.csv` export)
    10. `table` (Tabularium Booktabs LaTeX w/ LOF/LOT short caption, Markdown, CSV, HTML)
    11. `chart` (ChromaPlot SVG/PDF/PNG publication charts)
    12. `ai-skills` (`list`, `route`, `run`, `runtime-status` w/ Turbo-Eco `q8_0`)
    13. `watermark` & `humanise` (alias `humanize`) w/ `--clean` watermark stripping
    14. `lint` (Orthograph across `en-GB` default, `en-US`, `en-IN`, `en-AU`, `en-ZA`)
    15. `privacy` (SentinelScan clean, WARN, and BLOCK exit codes)
    16. `phishing-scan` (SentinelScan clean vs IP-literal/scam URL detection)
    17. `gate` (`status`, `enable`, `unlock`, `lock`, `disable` lifecycle)
    18. `vault` (`seal`, `inspect`, `unseal` round-trip + wrong-passphrase rejection)
    19. `collab` (`merge`, `pack-review`, `verify-review` + tamper rejection)
    20. `cite` (alias `bibtex`: `parse`, `deduplicate`, `format` across all 7 styles)
    21. `omml` (`to-omml` / `to-latex` multiline `<m:eqArr>` round-trip)
    22. `typography` (`fonts` incl. Hebrew/Ktav/Rashi, `categories`, `symbols`)
    23. `slides`, `screenplay`, `epub`, `doctor`
  - Security & Rootless Invariants: `enforce_rootless_unprivileged()`, zero X11,
    structured JSON errors with zero raw tracebacks, and static hygiene checks.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multiwriter.cli import build_parser, main as cli_main


@contextlib.contextmanager
def _unprivileged_cli_ctx():
    """On elevated Windows CI runners (runneradmin), simulate an unprivileged Windows
    user strictly for in-process functional subcommand tests without weakening production
    `enforce_rootless_unprivileged()`.
    """
    if os.name == "nt":
        from multi_writer.core import doctor as _doctor_mod

        if _doctor_mod._is_windows_admin_default():
            with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False):
                yield
            return
    yield


def _run_cli(argv: List[str]) -> Tuple[int, str, str]:
    """Invoke `multiwriter.cli.main` in-process, capturing stdout & stderr cleanly."""
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with _unprivileged_cli_ctx(), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _run_cli_json(argv: List[str]) -> Tuple[int, Dict[str, Any], str]:
    """Invoke `multiwriter.cli.main` with `--json` and parse structured JSON stdout."""
    full_argv = list(argv) if "--json" in argv else list(argv) + ["--json"]
    rc, out, err = _run_cli(full_argv)
    try:
        parsed = json.loads(out)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"Expected valid JSON for {full_argv}, got stdout={out!r}, stderr={err!r}") from exc
    return rc, parsed, err


def _run_subprocess(argv: List[str], *, extra_env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
    """Invoke `python3 -B -m multiwriter ...` headlessly with DISPLAY/WAYLAND unset."""
    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-B", "-m", "multiwriter", *argv],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )


def _make_sample_pdf(path: str, title: str = "Sample PDF", body: str = "INT. LAB - DAY\n\nALICE\nHello PaperScope.\n") -> str:
    """Create a valid pure-Python PDF on disk with zero external dependencies."""
    from multi_writer.export.epub_fountain import FountainExporter

    fountain = f"Title: {title}\nAuthor: Test Author\n\n{body}"
    FountainExporter.export_screenplay_pdf(fountain, path, include_title_page=True)
    return path


class TestCliGlobalAndSecurityContracts(unittest.TestCase):
    """Verifies --help everywhere, headless zero-X11 startup, rootless gate, and static hygiene."""

    def test_help_for_root_and_every_subcommand_headless(self):
        proc = _run_subprocess(["--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for core_cmd in ("thesis", "dual", "table", "chart", "audit", "doctor", "--help-all"):
            self.assertIn(core_cmd, proc.stdout, f"Concise root --help missing core command: {core_cmd}")

        proc_all = _run_subprocess(["--help-all"])
        self.assertEqual(proc_all.returncode, 0, proc_all.stderr)
        expected_cmds = [
            "build", "dual", "audit", "parity", "tex-cache",
            "pdf", "smartart", "mermaid", "templates", "vector-scale", "dpi-check",
            "stats", "sql", "etl", "calc", "table", "chart", "ai-skills",
            "watermark", "c2pa-probe", "humanise", "humanize", "lint", "privacy", "phishing-scan",
            "gate", "vault", "collab", "cite", "bibtex", "omml", "typography",
            "slides", "screenplay", "epub", "typst", "doctor",
            "thesis", "compile", "split-chapters",
        ]
        for cmd in expected_cmds:
            self.assertIn(cmd, proc_all.stdout, f"Root --help-all missing command: {cmd}")

        # Verify --help exits 0 for every top-level command and key nested sub-actions
        parser = build_parser()
        nested_help_targets = [
            ["tex-cache", "inspect"], ["tex-cache", "verify"], ["tex-cache", "export"], ["tex-cache", "import"],
            ["pdf", "info"], ["pdf", "merge"], ["pdf", "split"], ["pdf", "rotate"],
            ["pdf", "stamp"], ["pdf", "annotate"], ["pdf", "scrub"], ["pdf", "extract-text"],
            ["templates", "list"], ["templates", "render"], ["templates", "mail-merge"],
            ["stats", "descriptive"], ["stats", "ttest"], ["stats", "corr"], ["stats", "ols"],
            ["stats", "anova"], ["stats", "pca"], ["stats", "vif"],
            ["ai-skills", "list"], ["ai-skills", "route"], ["ai-skills", "run"], ["ai-skills", "runtime-status"],
            ["gate", "status"], ["gate", "enable"], ["gate", "unlock"], ["gate", "lock"], ["gate", "disable"],
            ["vault", "seal"], ["vault", "unseal"], ["vault", "inspect"],
            ["collab", "merge"], ["collab", "pack-review"], ["collab", "verify-review"],
            ["cite", "parse"], ["cite", "deduplicate"], ["cite", "format"],
            ["omml", "to-omml"], ["omml", "to-latex"],
            ["typography", "fonts"], ["typography", "categories"], ["typography", "symbols"],
        ]
        for cmd in expected_cmds:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                with self.assertRaises(SystemExit) as cm:
                    parser.parse_args([cmd, "--help"])
            self.assertEqual(cm.exception.code, 0, f"{cmd} --help failed")
        for sub in nested_help_targets:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                with self.assertRaises(SystemExit) as cm:
                    parser.parse_args([*sub, "--help"])
            self.assertEqual(cm.exception.code, 0, f"{' '.join(sub)} --help failed")

    def test_cold_startup_lazy_imports_zero_gui_modules(self):
        forbidden_qt = "Py" + "Qt6"
        code = (
            "import sys; import multiwriter.cli as c; c.build_parser(); "
            "heavy = [m for m in sys.modules if m.startswith(('multi_writer.', 'PySide6', "
            f"{forbidden_qt!r}))]; print(heavy)"
        )
        env = os.environ.copy()
        env.pop("DISPLAY", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "[]", f"Cold CLI startup eagerly imported heavy modules: {proc.stdout}")

    def test_rootless_enforcement_rejects_privileged_env_but_permits_help(self):
        # 1. --help MUST still work even when SUDO_UID is set (and under elevated Windows CI)
        p_help = _run_subprocess(["--help"], extra_env={"SUDO_UID": "1000"})
        self.assertEqual(p_help.returncode, 0, p_help.stderr)

        # 2. Executing any subcommand under privileged context MUST fail closed with structured JSON
        if os.name == "nt":
            from multi_writer.core.doctor import (
                _is_windows_admin_default,
                enforce_rootless_unprivileged,
            )

            if _is_windows_admin_default():
                p_doc = _run_subprocess(["doctor", "--no-ollama", "--json"])
                self.assertNotEqual(p_doc.returncode, 0)
                self.assertNotIn("Traceback (most recent call last)", p_doc.stdout + p_doc.stderr)
                data = json.loads(p_doc.stdout)
                self.assertFalse(data["ok"])
                self.assertEqual(data["code"], "ROOTLESS_POLICY_VIOLATION")
                self.assertIn("Administrator", data["error"])
            # Also verify Unix SUDO_UID policy directly on Windows
            unix_chk = enforce_rootless_unprivileged(
                platform_name="linux",
                env={"SUDO_UID": "1000"},
                geteuid_fn=lambda: 1000,
                getuid_fn=lambda: 1000,
            )
            self.assertFalse(unix_chk["rootless"])
            self.assertTrue(any("SUDO_UID" in r for r in unix_chk["reasons"]))
        else:
            p_doc = _run_subprocess(["doctor", "--no-ollama", "--json"], extra_env={"SUDO_UID": "1000"})
            self.assertNotEqual(p_doc.returncode, 0)
            self.assertNotIn("Traceback (most recent call last)", p_doc.stdout + p_doc.stderr)
            data = json.loads(p_doc.stdout)
            self.assertFalse(data["ok"])
            self.assertEqual(data["code"], "ROOTLESS_POLICY_VIOLATION")
            self.assertIn("SUDO_UID", data["error"])

    def test_static_hygiene_contracts_cli_and_tests(self):
        forbidden_tokens = [
            "Py" + "Qt6",
            "G" + "PL",
            "EG" + "AF",
            "EG" + "AN",
            "D3" + "S",
        ]
        targets = [
            os.path.join(REPO_ROOT, "multiwriter", "cli.py"),
            os.path.abspath(__file__),
        ]
        for path in targets:
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            for tok in forbidden_tokens:
                self.assertNotIn(tok, src, f"Forbidden token {tok!r} detected in {path}")
            # AST check: ZERO silent `except ...: pass` blocks
            tree = ast.parse(src, filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_silent_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                    self.assertFalse(
                        is_silent_pass,
                        f"Silent `except: pass` detected in {path}:{node.lineno}",
                    )

    def test_hostile_and_invalid_inputs_never_emit_raw_tracebacks(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_hostile_") as tmp:
            bad_pdf = os.path.join(tmp, "corrupt.pdf")
            with open(bad_pdf, "wb") as fh:
                fh.write(b"NOT A REAL PDF %%%%")

            cases = [
                ["build", os.path.join(tmp, "missing.tex")],
                ["audit", os.path.join(tmp, "missing.docx")],
                ["parity", os.path.join(tmp, "missing.pdf"), os.path.join(tmp, "missing.docx")],
                ["pdf", "info", bad_pdf],
                ["templates", "render", "nonexistent_template_xyz"],
                ["ai-skills", "run", "--skill", "nonexistent_skill_xyz"],
                ["stats", "descriptive", os.path.join(tmp, "missing.csv")],
                ["sql", os.path.join(tmp, "missing.sqlite"), "-q", "SELECT 1"],
                ["gate", "status", os.path.join(tmp, "no_such_dir")],
                ["vault", "unseal", os.path.join(tmp, "missing.mwvault"), "-o", os.path.join(tmp, "out"), "--password", "pw"],
                ["collab", "verify-review", os.path.join(tmp, "missing.mwreview")],
                ["cite", "parse", os.path.join(tmp, "missing.bib")],
                ["dpi-check", "--dimensions", "bad_dims", "--width-mm", "100", "--height-mm", "100"],
            ]
            for argv in cases:
                rc, data, err = _run_cli_json(argv)
                self.assertNotEqual(rc, 0, f"Expected non-zero exit for invalid input {argv}")
                self.assertFalse(data.get("ok"), f"Expected ok=False for {argv}: {data}")
                self.assertTrue(data.get("error"), f"Expected structured error message for {argv}")
                self.assertNotIn("Traceback (most recent call last)", err)


class TestExistingDualEngineCliParity(unittest.TestCase):
    """Verifies backwards compatibility of all 9 existing CLI subcommands + --json."""

    def test_build_audit_dual_parity_and_tex_cache(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_existing_") as tmp:
            tex_path = os.path.join(tmp, "sample.tex")
            prose = " ".join(f"Observation {i} confirms deterministic compilation parity." for i in range(1, 35))
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass[11pt, a4paper]{article}\n"
                    "\\title{Headless CLI Verification}\n"
                    "\\begin{document}\n"
                    "\\section{Introduction}\n"
                    f"{prose}\n"
                    "\\end{document}\n"
                )
            docx_path = os.path.join(tmp, "sample.docx")

            # 1. build --json
            rc, data, _ = _run_cli_json(["build", tex_path, "-o", docx_path])
            self.assertEqual(rc, 0, data)
            self.assertTrue(data["ok"])
            self.assertTrue(os.path.isfile(docx_path))

            # 2. audit --json
            rc, data, _ = _run_cli_json(["audit", docx_path])
            self.assertEqual(rc, 0, data)
            self.assertTrue(data["passed"])

            # 3. dual --pdf-engine builtin --json
            dual_dir = os.path.join(tmp, "dual_out")
            rc, data, _ = _run_cli_json(["dual", tex_path, "-o", dual_dir, "--stem", "demo", "--pdf-engine", "builtin"])
            self.assertEqual(rc, 0, data)
            self.assertTrue(data["certified"])
            pdf_out = os.path.join(dual_dir, "demo.pdf")
            docx_out = os.path.join(dual_dir, "demo.docx")

            # 4. parity --json
            rc, data, _ = _run_cli_json(["parity", pdf_out, docx_out])
            self.assertEqual(rc, 0, data)
            self.assertTrue(data["passed"])

            # 5-8. tex-cache inspect / verify / export / import
            rc, insp, _ = _run_cli_json(["tex-cache", "inspect"])
            self.assertEqual(rc, 0)
            self.assertIn("engines", insp)

            rc, ver, _ = _run_cli_json(["tex-cache", "verify"])
            self.assertEqual(rc, 0)
            self.assertIn("ready", ver)

            src_cache = os.path.join(tmp, "texmf")
            os.makedirs(src_cache, exist_ok=True)
            with open(os.path.join(src_cache, "custom.sty"), "w", encoding="utf-8") as fh:
                fh.write("% custom style\n")
            bundle = os.path.join(tmp, "pack.tar.gz")
            dest_cache = os.path.join(tmp, "imported_texmf")

            rc, exp, _ = _run_cli_json(["tex-cache", "export", "--source", src_cache, "--out", bundle])
            self.assertEqual(rc, 0, exp)
            self.assertTrue(exp["ok"])

            rc, imp, _ = _run_cli_json(["tex-cache", "import", "--bundle", bundle, "--target", dest_cache])
            self.assertEqual(rc, 0, imp)
            self.assertTrue(imp["ok"])
            self.assertEqual(imp["extracted_count"], 1)


class TestPdfCli(unittest.TestCase):
    """Tests all 8 PaperScope `pdf` CLI sub-actions end-to-end."""

    def test_all_eight_pdf_actions(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_pdf_") as tmp:
            p1 = _make_sample_pdf(os.path.join(tmp, "doc1.pdf"), title="Document One")
            p2 = _make_sample_pdf(os.path.join(tmp, "doc2.pdf"), title="Document Two")

            # 1. info
            rc, info, _ = _run_cli_json(["pdf", "info", p1])
            self.assertEqual(rc, 0, info)
            self.assertTrue(info["ok"])
            self.assertGreaterEqual(info["page_count"], 2)

            # 2. merge
            merged = os.path.join(tmp, "merged.pdf")
            rc, mres, _ = _run_cli_json(["pdf", "merge", p1, p2, "-o", merged, "--title", "Combined"])
            self.assertEqual(rc, 0, mres)
            rc, minfo, _ = _run_cli_json(["pdf", "info", merged])
            self.assertEqual(minfo["page_count"], info["page_count"] * 2)

            # 3. split (selected pages & chunk split)
            split_p = os.path.join(tmp, "split.pdf")
            rc, sres, _ = _run_cli_json(["pdf", "split", merged, "--pages", "1-2", "-o", split_p])
            self.assertEqual(rc, 0, sres)
            rc, sinfo, _ = _run_cli_json(["pdf", "info", split_p])
            self.assertEqual(sinfo["page_count"], 2)

            chunks_dir = os.path.join(tmp, "chunks")
            rc, cres, _ = _run_cli_json(["pdf", "split", split_p, "--chunk-size", "1", "--out-dir", chunks_dir])
            self.assertEqual(rc, 0, cres)
            self.assertEqual(len(cres.get("outputs", cres.get("files", []))), 2)

            # 4. rotate
            rot_p = os.path.join(tmp, "rotated.pdf")
            rc, rres, _ = _run_cli_json(["pdf", "rotate", split_p, "-o", rot_p, "--angle", "90", "--pages", "1"])
            self.assertEqual(rc, 0, rres)
            rc, rinfo, _ = _run_cli_json(["pdf", "info", rot_p])
            self.assertEqual(rinfo["rotations"][0], 90)

            # 5. stamp
            stamp_p = os.path.join(tmp, "stamped.pdf")
            rc, st_res, _ = _run_cli_json([
                "pdf", "stamp", split_p, "-o", stamp_p,
                "--watermark", "CONFIDENTIAL", "--header", "Header", "--footer", "Footer", "--page-numbers",
            ])
            self.assertEqual(rc, 0, st_res)
            self.assertTrue(os.path.isfile(stamp_p))

            # 6. annotate (add + extract)
            ann_p = os.path.join(tmp, "annotated.pdf")
            rc, ares, _ = _run_cli_json([
                "pdf", "annotate", split_p, "-o", ann_p,
                "--page", "1", "--contents", "Verify Figure 1", "--author", "Dr Reviewer",
            ])
            self.assertEqual(rc, 0, ares)
            rc, ext_ann, _ = _run_cli_json(["pdf", "annotate", ann_p, "--extract"])
            self.assertEqual(rc, 0, ext_ann)
            self.assertEqual(ext_ann["count"], 1)
            self.assertIn("Verify Figure 1", ext_ann["annotations"][0]["contents"])

            # 7. scrub
            scrub_p = os.path.join(tmp, "scrubbed.pdf")
            rc, sc_res, _ = _run_cli_json(["pdf", "scrub", ann_p, "-o", scrub_p, "--scrub-authors"])
            self.assertEqual(rc, 0, sc_res)
            self.assertTrue(os.path.isfile(scrub_p))

            # 8. extract-text
            rc, txt_res, _ = _run_cli_json(["pdf", "extract-text", split_p])
            self.assertEqual(rc, 0, txt_res)
            self.assertEqual(txt_res["page_count"], 2)
            self.assertIn("PaperScope", txt_res["text"])


class TestFlowSketchAndTemplatesAndVectorScaleCli(unittest.TestCase):
    """Tests Schematica (`smartart`, `mermaid`), BlueprintShelf (`templates`), and ChromaPlot (`vector-scale`, `dpi-check`)."""

    def test_smartart_list_and_all_nine_layouts(self):
        rc, listing, _ = _run_cli_json(["smartart", "--list"])
        self.assertEqual(rc, 0, listing)
        self.assertEqual(listing["layout_count"], 9)
        self.assertGreaterEqual(len(listing["palettes"]), 4)

        with tempfile.TemporaryDirectory(prefix="mw_cli_sa_") as tmp:
            for lay in listing["layouts"]:
                lid = lay["id"]
                out_svg = os.path.join(tmp, f"{lid}.svg")
                rc, res, _ = _run_cli_json([
                    "smartart", "--layout", lid, "--items", "Alpha", "Beta", "Gamma", "Delta",
                    "--title", f"Layout {lid}", "-o", out_svg,
                ])
                self.assertEqual(rc, 0, f"SmartArt layout {lid} failed: {res}")
                self.assertIn("<svg", res["svg"])
                self.assertTrue(os.path.isfile(out_svg))

    def test_mermaid_inspect_and_render(self):
        code = "flowchart TD\n  A[Start] --> B[Process]\n  B --> C[Publish]\n"
        rc, insp, _ = _run_cli_json(["mermaid", "--code", code, "--inspect-only"])
        self.assertEqual(rc, 0, insp)
        self.assertTrue(insp["ok"])

        with tempfile.TemporaryDirectory(prefix="mw_cli_mm_") as tmp:
            out_svg = os.path.join(tmp, "flow.svg")
            rc, res, _ = _run_cli_json(["mermaid", "--code", code, "--no-mmdc", "-o", out_svg])
            self.assertEqual(rc, 0, res)
            self.assertIn("<svg", res["svg"])
            self.assertTrue(os.path.isfile(out_svg))

    def test_templates_list_render_and_mail_merge(self):
        rc, listing, _ = _run_cli_json(["templates", "list"])
        self.assertEqual(rc, 0, listing)
        self.assertEqual(listing["count"], 50)

        first_id = listing["templates"][0]["id"]
        rc, ren_md, _ = _run_cli_json(["templates", "render", first_id, "--mode", "markdown"])
        self.assertEqual(rc, 0, ren_md)
        self.assertTrue(ren_md["content"].strip())

        rc, ren_tex, _ = _run_cli_json(["templates", "render", first_id, "--mode", "latex"])
        self.assertEqual(rc, 0, ren_tex)
        self.assertTrue(ren_tex["content"].strip())

        with tempfile.TemporaryDirectory(prefix="mw_cli_mmrg_") as tmp:
            csv_path = os.path.join(tmp, "recipients.csv")
            with open(csv_path, "w", encoding="utf-8") as fh:
                fh.write("name,score\nAlice,95\nBob,88\n")
            out_md_dir = os.path.join(tmp, "merged_md")
            rc, mm_res, _ = _run_cli_json([
                "templates", "mail-merge",
                "--template-text", "# Report for {{name}}\n\nFinal score: {{score}}.\n",
                "--data", csv_path, "-o", out_md_dir, "--format", "md", "--filename-field", "name",
            ])
            self.assertEqual(rc, 0, mm_res)
            self.assertEqual(mm_res["created_count"], 2)
            with open(os.path.join(out_md_dir, "Alice.md"), "r", encoding="utf-8") as fh:
                self.assertIn("Final score: 95.", fh.read())

            out_docx_dir = os.path.join(tmp, "merged_docx")
            rc, mm_docx, _ = _run_cli_json([
                "templates", "mail-merge",
                "--template-text", "Dear {{name}}, score={{score}}.",
                "--data", csv_path, "-o", out_docx_dir, "--format", "docx", "--filename-field", "name",
            ])
            self.assertEqual(rc, 0, mm_docx)
            self.assertEqual(mm_docx["created_count"], 2)
            self.assertTrue(os.path.isfile(os.path.join(out_docx_dir, "Alice.docx")))

    def test_vector_scale_and_dpi_check(self):
        rc, presets, _ = _run_cli_json(["vector-scale", "--list"])
        self.assertEqual(rc, 0, presets)
        self.assertEqual(presets["count"], 7)
        preset_ids = {p["medium_id"] for p in presets["presets"]}
        self.assertIn("business_card", preset_ids)
        self.assertIn("iso_a0_poster", preset_ids)

        with tempfile.TemporaryDirectory(prefix="mw_cli_vs_") as tmp:
            svg_in = os.path.join(tmp, "fig.svg")
            svg_out = os.path.join(tmp, "fig_a0.svg")
            with open(svg_in, "w", encoding="utf-8") as fh:
                fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" viewBox="0 0 210 297"><text font-size="2pt">Tiny</text></svg>')

            rc, res, _ = _run_cli_json(["vector-scale", svg_in, "--medium", "iso_a0_poster", "-o", svg_out])
            self.assertEqual(rc, 0, res)
            self.assertIn("841.00mm", res["scaled_svg"])
            self.assertTrue(os.path.isfile(svg_out))

            # Strict mode catches tiny font violation on A4 thesis
            rc_strict, res_strict, _ = _run_cli_json(["vector-scale", svg_in, "--medium", "a4_thesis", "--strict"])
            self.assertEqual(rc_strict, 1)
            self.assertFalse(res_strict["optical_audit"]["passed"])

        # dpi-check PASS & FAIL (--strict)
        rc, dpi_ok, _ = _run_cli_json([
            "dpi-check", "--dimensions", "2400x1800", "--width-mm", "100", "--height-mm", "75", "--medium", "a4_thesis",
        ])
        self.assertEqual(rc, 0, dpi_ok)
        self.assertTrue(dpi_ok["passed"])
        self.assertGreater(dpi_ok["effective_dpi"], 600.0)

        rc_bad, dpi_bad, _ = _run_cli_json([
            "dpi-check", "--dimensions", "200x150", "--width-mm", "100", "--height-mm", "75", "--medium", "a4_thesis", "--strict",
        ])
        self.assertEqual(rc_bad, 1)
        self.assertFalse(dpi_bad["passed"])


class TestDataStudioEnginesCli(unittest.TestCase):
    """Tests InferLab (`stats`), StrataSQL (`sql`), NodeStream (`etl`), CellMatrix (`calc`), Tabularium (`table`), ChromaPlot (`chart`)."""

    def _write_sample_csv(self, path: str) -> str:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(
                "grp,x,x2,y\n"
                "A,1,1.5,3.2\n"
                "A,2,3.1,5.1\n"
                "A,3,4.2,7.0\n"
                "A,4,5.9,9.3\n"
                "B,5,8.0,15.2\n"
                "B,6,9.2,17.4\n"
                "B,7,11.1,19.1\n"
                "B,8,12.5,21.5\n"
            )
        return path

    def test_stats_all_seven_analyses(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_stats_") as tmp:
            csv_p = self._write_sample_csv(os.path.join(tmp, "cohort.csv"))

            rc, desc, _ = _run_cli_json(["stats", "descriptive", csv_p])
            self.assertEqual(rc, 0, desc)
            self.assertIn("y", desc["columns"])
            self.assertEqual(desc["columns"]["y"]["obs"], 8)

            rc, tt, _ = _run_cli_json(["stats", "ttest", csv_p, "--x", "y", "--group", "grp"])
            self.assertEqual(rc, 0, tt)
            self.assertLess(tt["p_value"], 0.01)

            rc, corr, _ = _run_cli_json(["stats", "corr", csv_p, "--x", "x", "--y", "y"])
            self.assertEqual(rc, 0, corr)
            self.assertGreater(corr["r"], 0.95)

            rc, ols, _ = _run_cli_json(["stats", "ols", csv_p, "--formula", "y ~ x + x2"])
            self.assertEqual(rc, 0, ols)
            self.assertGreater(ols["r_squared"], 0.95)

            rc, anova, _ = _run_cli_json(["stats", "anova", csv_p, "--value", "y", "--group", "grp"])
            self.assertEqual(rc, 0, anova)
            self.assertGreater(anova["f_statistic"], 10.0)

            rc, pca, _ = _run_cli_json(["stats", "pca", csv_p, "--columns", "x", "x2", "y"])
            self.assertEqual(rc, 0, pca)
            self.assertEqual(pca["n_obs"], 8)
            self.assertEqual(len(pca["eigenvalues"]), 3)

            rc, vif, _ = _run_cli_json(["stats", "vif", csv_p, "--columns", "x", "x2"])
            self.assertEqual(rc, 0, vif)
            self.assertIn("x", vif["vif"])
            self.assertGreater(vif["vif"]["x"], 1.0)

    def test_sql_read_only_sqlite_and_csv_and_write_block(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_sql_") as tmp:
            csv_p = self._write_sample_csv(os.path.join(tmp, "cohort.csv"))
            rc, qres, _ = _run_cli_json(["sql", csv_p, "-q", "SELECT grp, COUNT(*) AS n FROM cohort GROUP BY grp ORDER BY grp"])
            self.assertEqual(rc, 0, qres)
            self.assertEqual(qres["rows"], [["A", 4], ["B", 4]])

            db_p = os.path.join(tmp, "bench.sqlite")
            conn = sqlite3.connect(db_p)
            conn.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, score REAL)")
            conn.executemany("INSERT INTO runs VALUES (?, ?)", [(1, 0.91), (2, 0.96)])
            conn.commit()
            conn.close()

            rc, sq_res, _ = _run_cli_json(["sql", db_p, "-q", "SELECT COUNT(*), MAX(score) FROM runs"])
            self.assertEqual(rc, 0, sq_res)
            self.assertEqual(sq_res["rows"][0][0], 2)

            rc, schema, _ = _run_cli_json(["sql", db_p, "--schema"])
            self.assertEqual(rc, 0, schema)
            self.assertTrue(schema["read_only"])

            # Write SQL MUST be rejected fail-closed with exit code 1
            rc_drop, drop_res, _ = _run_cli_json(["sql", db_p, "-q", "DROP TABLE runs"])
            self.assertEqual(rc_drop, 1)
            self.assertFalse(drop_res["ok"])

    def test_etl_and_calc_and_table_and_chart(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_ds_") as tmp:
            csv_p = os.path.join(tmp, "scores.csv")
            with open(csv_p, "w", encoding="utf-8") as fh:
                fh.write("grp,score,bonus\nA,90,5\nA,70,2\nA,90,5\nB,85,4\n")

            # etl: filter + deduplicate + mutate + group-by aggregate + recipe
            etl_out = os.path.join(tmp, "etl_out.csv")
            rc, etl, _ = _run_cli_json([
                "etl", csv_p,
                "--filter", "score >= 80",
                "--deduplicate",
                "--mutate", "total=score + bonus",
                "--group-by", "grp",
                "--agg-col", "total",
                "--agg-fn", "sum",
                "--recipe", "sql",
                "-o", etl_out,
            ])
            self.assertEqual(rc, 0, etl)
            self.assertEqual(etl["output_rows"], 2)
            self.assertTrue(os.path.isfile(etl_out))
            self.assertIn("SELECT", etl["recipe"])

            # calc: evaluate formulas & export .xlsx, .ods, .csv
            xlsx_p = os.path.join(tmp, "sheet.xlsx")
            ods_p = os.path.join(tmp, "sheet.ods")
            csv_calc_p = os.path.join(tmp, "sheet.csv")
            rc, calc_res, _ = _run_cli_json([
                "calc", "--set", "A1=12", "--set", "A2=18", "--set", "A3==SUM(A1:A2)",
                "--eval", "=AVERAGE(A1:A2)", "-o", xlsx_p,
            ])
            self.assertEqual(rc, 0, calc_res)
            self.assertEqual(calc_res["eval_result"], 15.0)
            self.assertEqual(calc_res["matrix"][2][0], 30.0)
            self.assertTrue(os.path.isfile(xlsx_p))

            rc, ods_res, _ = _run_cli_json(["calc", xlsx_p, "-o", ods_p])
            self.assertEqual(rc, 0, ods_res)
            self.assertTrue(os.path.isfile(ods_p))

            rc, csv_res, _ = _run_cli_json(["calc", xlsx_p, "-o", csv_calc_p])
            self.assertEqual(rc, 0, csv_res)
            self.assertTrue(os.path.isfile(csv_calc_p))

            # table: Booktabs LaTeX with LOT short caption, Markdown, CSV, HTML
            rc, tab_tex, _ = _run_cli_json([
                "table", csv_p, "--format", "latex",
                "--caption", "Full Cohort Performance Table",
                "--short-caption", "Cohort Performance",
                "--label", "tab:cohort",
            ])
            self.assertEqual(rc, 0, tab_tex)
            self.assertIn(r"\toprule", tab_tex["content"])
            self.assertIn(r"\caption[Cohort Performance]{Full Cohort Performance Table}", tab_tex["content"])

            for fmt in ("markdown", "csv", "html"):
                rc, tab_other, _ = _run_cli_json(["table", csv_p, "--format", fmt])
                self.assertEqual(rc, 0, f"table --format {fmt} failed: {tab_other}")
                self.assertTrue(tab_other["content"].strip())

            # chart: SVG, PDF, PNG exports
            for ext in ("svg", "pdf", "png"):
                fig_p = os.path.join(tmp, f"plot.{ext}")
                rc, ch_res, _ = _run_cli_json([
                    "chart", csv_p, "--type", "bar", "--x", "grp", "--y", "score",
                    "--title", "Scores by Group", "--medium", "journal_single_col",
                    "--caption", "Bar chart of scores.", "--short-caption", "Scores bar chart",
                    "-o", fig_p,
                ])
                self.assertEqual(rc, 0, f"chart {ext} failed: {ch_res}")
                self.assertTrue(os.path.isfile(fig_p))
                self.assertGreater(os.path.getsize(fig_p), 100)
                self.assertIn(r"\caption[Scores bar chart]{Bar chart of scores.}", ch_res["caption_markup"])


class TestLocalMuseAndStyleGuardCli(unittest.TestCase):
    """Tests `ai-skills`, `watermark`, `humanise`/`humanize`, and `lint` (5 English locales)."""

    def test_ai_skills_list_route_run_runtime_status(self):
        rc, listing, _ = _run_cli_json(["ai-skills", "list"])
        self.assertEqual(rc, 0, listing)
        self.assertEqual(listing["count"], 67)
        self.assertEqual(listing["suite_count"], 11)

        rc, routed, _ = _run_cli_json(["ai-skills", "route", "humanise my thesis chapter", "--top-k", "3"])
        self.assertEqual(rc, 0, routed)
        self.assertEqual(len(routed["routed"]), 3)

        rc, run_res, _ = _run_cli_json([
            "ai-skills", "run", "--skill", "anti_slop_de_ai_humanizer",
            "--text", "Moreover, it is worth noting that we delve into a pivotal tapestry of results.",
        ])
        self.assertEqual(rc, 0, run_res)
        self.assertGreaterEqual(len(run_res["findings"]), 1)

        rc, rt, _ = _run_cli_json(["ai-skills", "runtime-status", "--no-probe"])
        self.assertEqual(rc, 0, rt)
        self.assertEqual(rt["kv_cache_type"], "q8_0")
        self.assertEqual(rt["turbo_eco"]["OLLAMA_KV_CACHE_TYPE"], "q8_0")
        self.assertTrue(rt["turbo_eco"]["rootless"])

    def test_watermark_c2pa_probe_and_humanise_alias_with_clean(self):
        import struct

        # Embed U+200B (ZWSP), U+202F (NNBSP), Cyrillic 'о' (U+043E) in Latin 'world', AI cliché + US spelling
        dirty = "Hello\u200b w\u043erld\u202f! Moreover, we delve into color analysis and utilize metrics."
        with tempfile.TemporaryDirectory(prefix="mw_cli_wm_") as tmp:
            cleaned_out = os.path.join(tmp, "cleaned.txt")
            # Create synthetic PNG carrying a C2PA v2.5 caBX JUMBF chunk
            c2pa_payload = b"jumb c2pa.actions.v2 c2pa.hash.data c2pa.soft-binding trainedAlgorithmicMedia ML-DSA-65 COSE x5chain"
            png_path = os.path.join(tmp, "sample_c2pa.png")
            with open(png_path, "wb") as pf:
                pf.write(
                    b"\x89PNG\r\n\x1a\n"
                    + struct.pack(">I", len(c2pa_payload))
                    + b"caBX"
                    + c2pa_payload
                    + b"\x00\x00\x00\x00"
                    + struct.pack(">I", 0)
                    + b"IEND\x00\x00\x00\x00"
                )

            # 1. Direct `multiwriter c2pa-probe <file> --json`
            rc, c2pa_res, _ = _run_cli_json(["c2pa-probe", png_path])
            self.assertEqual(rc, 0, c2pa_res)
            self.assertEqual(c2pa_res["knowledge_baseline_date"], "2026-12-24")
            self.assertIn("24 December 2026", c2pa_res["temporal_validity_notice"])
            self.assertTrue(c2pa_res["c2pa_detected"])
            self.assertIn("png:caBX", c2pa_res["markers"])
            self.assertIn("c2pa.actions", c2pa_res["assertions"])
            self.assertIn("trainedAlgorithmicMedia", c2pa_res["digital_source_types"])
            self.assertIn("ML-DSA", c2pa_res["crypto_indicators"])
            self.assertEqual(len(c2pa_res["provenance_asymmetries"]), 3)

            # 2. `multiwriter watermark --asset <file>` + `--text` + `--clean`
            rc, wm, _ = _run_cli_json(["watermark", "--text", dirty, "--asset", png_path, "--clean", "-o", cleaned_out])
            self.assertEqual(rc, 0, wm)
            self.assertEqual(wm["knowledge_baseline_date"], "2026-12-24")
            self.assertTrue(wm["abstained"])
            self.assertIsNone(wm["stylometric_ai_likelihood_score"])
            self.assertTrue(wm["c2pa_probe"]["c2pa_detected"])
            self.assertEqual(len(wm["provenance_asymmetries"]), 3)
            self.assertGreaterEqual(wm["watermark_count"], 3)
            self.assertNotIn("\u200b", wm["cleaned_text"])
            self.assertNotIn("\u202f", wm["cleaned_text"])
            self.assertIn("world", wm["cleaned_text"])
            self.assertTrue(os.path.isfile(cleaned_out))

            # 3. Test both UK spelling `humanise` and alias `humanize`
            for cmd in ("humanise", "humanize"):
                rc, hu, _ = _run_cli_json([cmd, "--text", dirty, "--clean", "--apply-rewrites", "--locale", "en-GB"])
                self.assertEqual(rc, 0, hu)
                self.assertEqual(hu["knowledge_baseline_date"], "2026-12-24")
                self.assertIn("NEVER claims to defeat", hu["watermark_non_evasion_disclaimer"])
                self.assertGreaterEqual(hu["rewrite_count"], 2)
                self.assertIn("examine", hu["humanised_text"])
                self.assertIn("colour", hu["humanised_text"])
                self.assertIn("{--", hu["criticmarkup_text"])

    def test_lint_default_en_gb_and_all_five_locales(self):
        sample = (
            "The color of the program was analyzed carefully by the researchers. "
            "Clear writing helps readers interpret quantitative benchmarks."
        )
        # Default locale MUST be en-GB
        rc, def_res, _ = _run_cli_json(["lint", "--text", sample])
        self.assertEqual(rc, 0, def_res)
        self.assertEqual(def_res["locale"], "en-GB")
        self.assertEqual(def_res["style_profile"], "academic_gb")
        self.assertIn("flesch_reading_ease", def_res["readability"])
        self.assertIn("clarity_score", def_res["grammar"])

        for loc in ("en-GB", "en-US", "en-IN", "en-AU", "en-ZA"):
            rc, res, _ = _run_cli_json(["lint", "--text", sample, "--locale", loc])
            self.assertEqual(rc, 0, f"lint failed for locale {loc}: {res}")
            self.assertEqual(res["locale"], loc)


class TestPrivacySecurityGateVaultCli(unittest.TestCase):
    """Tests SentinelScan (`privacy`, `phishing-scan`) and KeystoneLock (`gate`, `vault`)."""

    def test_privacy_and_phishing_scan(self):
        rc, clean, _ = _run_cli_json(["privacy", "--text", "This abstract reports aggregate cohort metrics."])
        self.assertEqual(rc, 0, clean)
        self.assertEqual(clean["finding_count"], 0)

        rc, warn_res, _ = _run_cli_json(["privacy", "--text", "Contact researcher@example.org for protocol."])
        self.assertEqual(rc, 0, warn_res)
        self.assertGreaterEqual(warn_res["warn_count"], 1)

        # Synthetic PEM header triggers hard BLOCK -> non-zero exit
        pem_block = "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----"
        rc_blk, blk_res, _ = _run_cli_json(["privacy", "--text", pem_block])
        self.assertEqual(rc_blk, 1)
        self.assertGreaterEqual(blk_res["blocked_count"], 1)

        rc, ph_clean, _ = _run_cli_json(["phishing-scan", "--url", "https://www.wits.ac.za/research"])
        self.assertEqual(rc, 0, ph_clean)
        self.assertEqual(ph_clean["status"], "CLEAN")

        rc_ph, ph_hit, _ = _run_cli_json(["phishing-scan", "--url", "http://192.168.1.1/login", "--strict"])
        self.assertEqual(rc_ph, 1)
        self.assertEqual(ph_hit["status"], "ALERT")
        self.assertGreaterEqual(ph_hit["finding_count"], 1)

    def test_gate_lifecycle_and_vault_seal_unseal(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_sec_") as tmp:
            proj = os.path.join(tmp, "proj")
            os.makedirs(proj, exist_ok=True)
            note = os.path.join(proj, "chapter1.md")
            with open(note, "w", encoding="utf-8") as fh:
                fh.write("# Chapter 1\nConfidential draft content.\n")

            pw = "Correct-Horse-Battery-42!"
            # gate status -> enable -> status -> wrong unlock -> unlock -> lock -> disable -> status
            rc, st0, _ = _run_cli_json(["gate", "status", proj])
            self.assertEqual(rc, 0)
            self.assertFalse(st0["gated"])

            rc, en, _ = _run_cli_json(["gate", "enable", proj, "--password", pw, "--iterations", "10000"])
            self.assertEqual(rc, 0, en)

            rc, st1, _ = _run_cli_json(["gate", "status", proj])
            self.assertEqual(rc, 0)
            self.assertTrue(st1["gated"])

            rc_bad, bad_un, _ = _run_cli_json(["gate", "unlock", proj, "--password", "WrongPassphrase!"])
            self.assertEqual(rc_bad, 1)
            self.assertFalse(bad_un["ok"])

            rc, un, _ = _run_cli_json(["gate", "unlock", proj, "--password", pw])
            self.assertEqual(rc, 0, un)

            rc, lk, _ = _run_cli_json(["gate", "lock", proj])
            self.assertEqual(rc, 0, lk)

            rc, dis, _ = _run_cli_json(["gate", "disable", proj, "--password", pw])
            self.assertEqual(rc, 0, dis)

            rc, st2, _ = _run_cli_json(["gate", "status", proj])
            self.assertEqual(rc, 0)
            self.assertFalse(st2["gated"])

            # vault seal -> inspect -> wrong unseal -> unseal
            vault_p = os.path.join(tmp, "proj.mwvault")
            rc, sealed, _ = _run_cli_json(["vault", "seal", proj, "-o", vault_p, "--password", pw, "--iterations", "10000"])
            self.assertEqual(rc, 0, sealed)
            self.assertTrue(os.path.isfile(vault_p))

            rc, insp, _ = _run_cli_json(["vault", "inspect", vault_p])
            self.assertEqual(rc, 0, insp)
            self.assertIn("header", insp)

            unsealed_dir = os.path.join(tmp, "restored")
            rc_wrong, _, _ = _run_cli_json(["vault", "unseal", vault_p, "-o", unsealed_dir, "--password", "Wrong!"])
            self.assertEqual(rc_wrong, 1)

            rc, unsealed, _ = _run_cli_json(["vault", "unseal", vault_p, "-o", unsealed_dir, "--password", pw])
            self.assertEqual(rc, 0, unsealed)
            with open(os.path.join(unsealed_dir, "chapter1.md"), "r", encoding="utf-8") as fh:
                self.assertIn("Confidential draft content.", fh.read())


class TestCollabCiteOmmlTypographyAndExportCli(unittest.TestCase):
    """Tests `collab`, `cite`/`bibtex`, `omml`, `typography`, `slides`, `screenplay`, `epub`, `doctor`."""

    def test_collab_merge_and_review_bundle(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_collab_") as tmp:
            base_p = os.path.join(tmp, "base.md")
            local_p = os.path.join(tmp, "local.md")
            remote_p = os.path.join(tmp, "remote.md")
            merged_p = os.path.join(tmp, "merged.md")
            for p, txt in (
                (base_p, "Para 1.\n\nPara 2.\n"),
                (local_p, "Para 1 edited locally.\n\nPara 2.\n"),
                (remote_p, "Para 1.\n\nPara 2 edited remotely.\n"),
            ):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(txt)

            rc, mr, _ = _run_cli_json(["collab", "merge", "--base", base_p, "--local", local_p, "--remote", remote_p, "-o", merged_p, "--strict"])
            self.assertEqual(rc, 0, mr)
            self.assertFalse(mr["has_conflicts"])
            self.assertIn("Para 1 edited locally.", mr["merged_text"])
            self.assertIn("Para 2 edited remotely.", mr["merged_text"])

            bundle_p = os.path.join(tmp, "review.mwreview")
            rc, pk, _ = _run_cli_json(["collab", "pack-review", merged_p, "-o", bundle_p, "--reviewer", "Prof Lombard"])
            self.assertEqual(rc, 0, pk)
            self.assertTrue(os.path.isfile(bundle_p))

            rc, vr, _ = _run_cli_json(["collab", "verify-review", bundle_p])
            self.assertEqual(rc, 0, vr)
            self.assertTrue(vr["verified"])

            # Tamper with manuscript member inside bundle ZIP -> verify-review MUST fail cleanly
            tampered_p = os.path.join(tmp, "tampered.mwreview")
            with zipfile.ZipFile(bundle_p, "r") as zin, zipfile.ZipFile(tampered_p, "w") as zout:
                for info in zin.infolist():
                    payload = zin.read(info.filename)
                    if info.filename == "manuscript.md":
                        payload = payload + b"\nTAMPERED LINE\n"
                    zout.writestr(info, payload)
            rc_tamp, tamp_res, _ = _run_cli_json(["collab", "verify-review", tampered_p])
            self.assertEqual(rc_tamp, 1)
            self.assertFalse(tamp_res["ok"])

    def test_cite_and_bibtex_alias_parse_dedup_format_all_seven_styles(self):
        bib_content = (
            "@article{smith2024,\n"
            "  author = {Smith, Jane and Doe, John},\n"
            "  title = {Exome Copy Number Variant Discovery},\n"
            "  journal = {Bioinformatics},\n"
            "  year = {2024},\n"
            "  volume = {40},\n"
            "  pages = {100--110},\n"
            "  doi = {10.1093/bioinformatics/bt001}\n"
            "}\n"
            "@article{smith2024_dup,\n"
            "  author = {Smith, Jane and Doe, John},\n"
            "  title = {Exome Copy Number Variant Discovery},\n"
            "  journal = {Bioinformatics},\n"
            "  year = {2024},\n"
            "  doi = {10.1093/bioinformatics/bt001}\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_cli_cite_") as tmp:
            bib_p = os.path.join(tmp, "refs.bib")
            with open(bib_p, "w", encoding="utf-8") as fh:
                fh.write(bib_content)

            rc, parsed, _ = _run_cli_json(["cite", "parse", bib_p])
            self.assertEqual(rc, 0, parsed)
            self.assertEqual(parsed["count"], 2)

            dedup_p = os.path.join(tmp, "dedup.bib")
            rc, ded, _ = _run_cli_json(["bibtex", "deduplicate", bib_p, "--merge", "-o", dedup_p])
            self.assertEqual(rc, 0, ded)
            self.assertEqual(ded["cluster_count"], 1)
            self.assertEqual(ded["after_count"], 1)

            for style in ("apa", "ieee", "nature", "vancouver", "chicago", "harvard", "mla"):
                rc, fmt_res, _ = _run_cli_json(["cite", "format", dedup_p, "--style", style])
                self.assertEqual(rc, 0, f"cite format {style} failed: {fmt_res}")
                self.assertIn("Smith", fmt_res["bibliography"])

    def test_omml_bidirectional_multiline_eqarr_roundtrip(self):
        eq = r"a &= b + c \\ d &= e + f"
        rc, to_omml, _ = _run_cli_json(["omml", "to-omml", eq])
        self.assertEqual(rc, 0, to_omml)
        self.assertTrue(to_omml["has_eqarr"])
        self.assertIn("<m:eqArr", to_omml["omml_xml"])

        rc, back, _ = _run_cli_json(["omml", "to-latex", to_omml["omml_xml"]])
        self.assertEqual(rc, 0, back)
        self.assertIn(r"\begin{aligned}", back["latex"])
        self.assertIn(r"\\", back["latex"])

    def test_typography_fonts_hebrew_and_14_categories_symbols(self):
        rc, fonts, _ = _run_cli_json(["typography", "fonts"])
        self.assertEqual(rc, 0, fonts)
        fams = {f["family"] for f in fonts["fonts"]}
        for required_font in ("Gveret Levin", "Solitreo", "Noto Rashi Hebrew"):
            self.assertIn(required_font, fams, f"Missing bundled Hebrew SIL OFL font: {required_font}")

        rc, cats, _ = _run_cli_json(["typography", "categories"])
        self.assertEqual(rc, 0, cats)
        self.assertEqual(cats["category_count"], 14)
        self.assertGreaterEqual(cats["total_symbols"], 500)

        rc, syms, _ = _run_cli_json(["typography", "symbols", "alpha", "--limit", "10"])
        self.assertEqual(rc, 0, syms)
        self.assertGreaterEqual(syms["count"], 1)

    def test_slides_screenplay_epub_and_doctor(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_pub_") as tmp:
            # slides -> .pptx
            md_slides = os.path.join(tmp, "deck.md")
            pptx_out = os.path.join(tmp, "deck.pptx")
            with open(md_slides, "w", encoding="utf-8") as fh:
                fh.write("# Slide 1\n\n- Point A\n- Point B\n\n---\n\n# Slide 2\n\nConclusion.\n")
            rc, sl_res, _ = _run_cli_json(["slides", md_slides, "-o", pptx_out, "--theme", "academic_light"])
            self.assertEqual(rc, 0, sl_res)
            self.assertEqual(sl_res["slide_count"], 2)
            self.assertTrue(zipfile.is_zipfile(pptx_out))

            # screenplay -> parse, html, pdf
            fountain_p = os.path.join(tmp, "scene.fountain")
            html_out = os.path.join(tmp, "scene.html")
            pdf_out = os.path.join(tmp, "scene.pdf")
            with open(fountain_p, "w", encoding="utf-8") as fh:
                fh.write("Title: Night Lab\n\nINT. GENOMICS LAB - NIGHT\n\nALICE\nThe pipeline passed.\n")
            rc, sp_parse, _ = _run_cli_json(["screenplay", fountain_p, "--format", "parse"])
            self.assertEqual(rc, 0, sp_parse)
            self.assertGreaterEqual(sp_parse["element_count"], 3)

            rc, sp_html, _ = _run_cli_json(["screenplay", fountain_p, "--format", "html", "-o", html_out])
            self.assertEqual(rc, 0, sp_html)
            self.assertTrue(os.path.isfile(html_out))

            rc, sp_pdf, _ = _run_cli_json(["screenplay", fountain_p, "--format", "pdf", "-o", pdf_out])
            self.assertEqual(rc, 0, sp_pdf)
            self.assertTrue(os.path.isfile(pdf_out))

            # epub -> validated EPUB 3
            book_md = os.path.join(tmp, "book.md")
            epub_out = os.path.join(tmp, "book.epub")
            with open(book_md, "w", encoding="utf-8") as fh:
                fh.write("# Chapter 1\n\nFirst chapter prose.\n\n# Chapter 2\n\nSecond chapter prose.\n")
            rc, ep_res, _ = _run_cli_json([
                "epub", book_md, "-o", epub_out,
                "--title", "Monograph", "--author", "Author", "--language", "en-GB", "--style", "academic",
            ])
            self.assertEqual(rc, 0, ep_res)
            self.assertTrue(zipfile.is_zipfile(epub_out))

            # doctor -> environment + --guide + --project-dir
            rc, doc_res, _ = _run_cli_json(["doctor", "--no-ollama", "--project-dir", tmp])
            self.assertEqual(rc, 0, doc_res)
            self.assertTrue(doc_res["rootless"]["rootless"])
            self.assertIn("environment", doc_res)
            self.assertIn("project_inspection", doc_res)

            rc, guide_res, _ = _run_cli_json(["doctor", "--guide"])
            self.assertEqual(rc, 0, guide_res)
            self.assertTrue(guide_res["rootless_only"])


class TestThesisPipelineCli(unittest.TestCase):
    """Tests `multiwriter thesis` (aliases `compile`, `split-chapters`) across all 3 input formats."""

    @staticmethod
    def _read_docx_xml(docx_path: str) -> str:
        with zipfile.ZipFile(docx_path, "r") as zf:
            return zf.read("word/document.xml").decode("utf-8", errors="replace")

    def test_end_to_end_phd_thesis_pipeline_tex_zip_and_docx_inputs(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_thesis_") as tmp:
            # Step 1: Produce empirical data, chart figure, and Booktabs table 100% via `multiwriter` CLI
            db_path = os.path.join(tmp, "results.sqlite")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE cohort_metrics (caller TEXT, recall REAL, precision REAL)")
            conn.executemany(
                "INSERT INTO cohort_metrics VALUES (?, ?, ?)",
                [("ExomeDepth", 0.91, 0.88), ("GATK-gCNV", 0.94, 0.92), ("Consensus", 0.97, 0.95)],
            )
            conn.commit()
            conn.close()

            csv_out = os.path.join(tmp, "metrics.csv")
            rc, sql_res, _ = _run_cli_json([
                "sql", db_path, "-q", "SELECT caller, recall, precision FROM cohort_metrics ORDER BY recall",
                "-o", csv_out,
            ])
            self.assertEqual(rc, 0, sql_res)
            self.assertEqual(sql_res["row_count"], 3)

            figs_dir = os.path.join(tmp, "figures")
            tabs_dir = os.path.join(tmp, "tables")
            os.makedirs(figs_dir, exist_ok=True)
            os.makedirs(tabs_dir, exist_ok=True)

            fig_png = os.path.join(figs_dir, "caller_recall.png")
            rc, ch_res, _ = _run_cli_json([
                "chart", csv_out, "--type", "bar", "--x", "caller", "--y", "recall",
                "--title", "Caller Recall", "-o", fig_png,
            ])
            self.assertEqual(rc, 0, ch_res)
            self.assertTrue(os.path.isfile(fig_png))

            tab_tex = os.path.join(tabs_dir, "caller_table.tex")
            rc, tb_res, _ = _run_cli_json([
                "table", csv_out, "--format", "latex",
                "--caption", "Benchmark Caller Recall and Precision",
                "--short-caption", "Caller Benchmark Metrics",
                "--label", "tab:callers",
                "-o", tab_tex,
            ])
            self.assertEqual(rc, 0, tb_res)
            self.assertTrue(os.path.isfile(tab_tex))

            # Step 2: Build a multi-chapter LaTeX thesis referencing figures/ and tables/
            tex_dir = os.path.join(tmp, "thesis_src")
            os.makedirs(tex_dir, exist_ok=True)
            main_tex = os.path.join(tex_dir, "main.tex")
            with open(main_tex, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass[11pt,a4paper]{report}\n"
                    "\\usepackage{graphicx}\n"
                    "\\usepackage{booktabs}\n"
                    "\\title{End-to-End Headless Thesis Pipeline}\n"
                    "\\begin{document}\n"
                    "\\tableofcontents\n"
                    "\\listoffigures\n"
                    "\\listoftables\n"
                    "\\chapter{Introduction and Methods}\n"
                    "\\section{Background}\n"
                    "This chapter introduces the multi-caller copy number variation benchmarking framework.\n"
                    "\\begin{figure}[htbp]\n"
                    "  \\centering\n"
                    "  \\includegraphics[width=0.7\\textwidth]{figures/caller_recall.png}\n"
                    "  \\caption[Recall Comparison]{Caller recall benchmark across exome cohorts.}\n"
                    "  \\label{fig:recall}\n"
                    "\\end{figure}\n"
                    "\\chapter{Empirical Benchmark Results}\n"
                    "\\section{Quantitative Summary}\n"
                    "This chapter presents the consolidated benchmark performance table.\n"
                    "\\input{tables/caller_table.tex}\n"
                    "\\end{document}\n"
                )

            # Format 1: `.tex` / LaTeX directory with --figures-dir, --tables-dir, --docx, --split, --pdf, --audit
            out_dir_1 = os.path.join(tmp, "out_latex")
            rc, th1, _ = _run_cli_json([
                "thesis", tex_dir,
                "--out-dir", out_dir_1,
                "--figures-dir", figs_dir,
                "--tables-dir", tabs_dir,
                "--docx", "--split", "--pdf", "--pdf-engine", "builtin", "--audit",
            ])
            self.assertEqual(rc, 0, th1)
            self.assertEqual(th1["input_format"], "latex_dir")
            self.assertEqual(th1["figures_count"], 1)
            self.assertEqual(th1["tables_count"], 1)
            self.assertTrue(th1["full_docx"] and os.path.isfile(th1["full_docx"]))
            self.assertTrue(th1["full_pdf"] and os.path.isfile(th1["full_pdf"]))
            self.assertTrue(th1["openxml_audit"]["passed"])
            self.assertEqual(th1["chapter_count"], 2)

            ch1_xml = self._read_docx_xml(th1["chapters"][0]["docx_path"])
            ch2_xml = self._read_docx_xml(th1["chapters"][1]["docx_path"])
            # Each chapter has scoped TOC, LOF, LOT fields and strict chapter isolation
            for ch_info, xml_txt in ((th1["chapters"][0], ch1_xml), (th1["chapters"][1], ch2_xml)):
                self.assertTrue(ch_info["has_toc"] and ch_info["has_lof"] and ch_info["has_lot"])
                self.assertIn("Table of Contents", xml_txt)
                self.assertIn("List of Figures", xml_txt)
                self.assertIn("List of Tables", xml_txt)
                self.assertIn("TOC \\o", xml_txt)
                rc_aud, aud_ch, _ = _run_cli_json(["audit", ch_info["docx_path"]])
                self.assertEqual(rc_aud, 0, aud_ch)
            self.assertIn("Introduction and Methods", ch1_xml)
            self.assertNotIn("Empirical Benchmark Results", ch1_xml)
            self.assertIn("Empirical Benchmark Results", ch2_xml)
            self.assertNotIn("Introduction and Methods", ch2_xml)
            self.assertEqual(th1["chapters"][0]["figures"], 1)
            self.assertEqual(th1["chapters"][1]["tables"], 1)

            # Format 2: Overleaf `.zip` via `compile` alias
            zip_path = os.path.join(tmp, "overleaf_thesis.zip")
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.write(main_tex, "main.tex")
                zf.write(fig_png, "figures/caller_recall.png")
                zf.write(tab_tex, "tables/caller_table.tex")

            out_dir_2 = os.path.join(tmp, "out_zip")
            rc, th2, _ = _run_cli_json([
                "compile", zip_path, "--out-dir", out_dir_2,
                "--docx", "--split", "--pdf", "--pdf-engine", "builtin",
            ])
            self.assertEqual(rc, 0, th2)
            self.assertEqual(th2["input_format"], "overleaf_zip")
            self.assertEqual(th2["chapter_count"], 2)
            self.assertTrue(th2["full_docx"] and os.path.isfile(th2["full_docx"]))
            self.assertTrue(th2["full_pdf"] and os.path.isfile(th2["full_pdf"]))

            # Format 3: Full `.docx` via `split-chapters` alias (emitting scoped TOC/LOF/LOT + PDF)
            out_dir_3 = os.path.join(tmp, "out_docx")
            rc, th3, _ = _run_cli_json([
                "split-chapters", th1["full_docx"], "--out-dir", out_dir_3,
                "--docx", "--split", "--pdf", "--pdf-engine", "builtin", "--audit",
            ])
            self.assertEqual(rc, 0, th3)
            self.assertEqual(th3["input_format"], "docx")
            self.assertEqual(th3["chapter_count"], 2)
            self.assertTrue(th3["full_docx"] and os.path.isfile(th3["full_docx"]))
            self.assertTrue(th3["full_pdf"] and os.path.isfile(th3["full_pdf"]))

            d_ch1_xml = self._read_docx_xml(th3["chapters"][0]["docx_path"])
            d_ch2_xml = self._read_docx_xml(th3["chapters"][1]["docx_path"])
            self.assertIn("Table of Contents", d_ch1_xml)
            self.assertIn("List of Figures", d_ch1_xml)
            self.assertIn("List of Tables", d_ch1_xml)
            self.assertIn("Introduction and Methods", d_ch1_xml)
            self.assertNotIn("Empirical Benchmark Results", d_ch1_xml)
            self.assertIn("Empirical Benchmark Results", d_ch2_xml)
            self.assertNotIn("Introduction and Methods", d_ch2_xml)
            self.assertGreaterEqual(th3["chapters"][0]["figures"], 1)
            self.assertGreaterEqual(th3["chapters"][1]["tables"], 1)
            for ch_info in th3["chapters"]:
                rc_aud, aud_ch, _ = _run_cli_json(["audit", ch_info["docx_path"]])
                self.assertEqual(rc_aud, 0, aud_ch)

            # Error handling on unsupported extension & missing figures dir
            bad_txt = os.path.join(tmp, "notes.txt")
            with open(bad_txt, "w", encoding="utf-8") as fh:
                fh.write("plain text")
            rc_bad, err_bad, _ = _run_cli_json(["thesis", bad_txt, "--out-dir", os.path.join(tmp, "bad_out")])
            self.assertEqual(rc_bad, 1)
            self.assertFalse(err_bad["ok"])
            self.assertEqual(err_bad["code"], "UNSUPPORTED_THESIS_INPUT")

            rc_mf, err_mf, _ = _run_cli_json(["thesis", main_tex, "--figures-dir", os.path.join(tmp, "no_figs")])
            self.assertEqual(rc_mf, 1)
            self.assertFalse(err_mf["ok"])


class TestWaveUBootstrapperTypstAndVaultV2Cli(unittest.TestCase):
    """Tests Wave U CLI wiring: `doctor --install-tex`, `doctor --setup-ai`, `typst`, and `vault seal --v2`."""

    def test_doctor_install_tex_and_setup_ai_dry_run_default(self):
        # 1. --install-tex across all 3 engines (strictly dry-run by default; zero downloads)
        for engine in ("tectonic", "tinytex", "typst"):
            rc, plan, _ = _run_cli_json(["doctor", "--install-tex", engine])
            self.assertEqual(rc, 0, plan)
            self.assertTrue(plan["ok"])
            self.assertEqual(plan["kind"], "tex")
            self.assertEqual(plan["engine"], engine)
            self.assertEqual(plan["mode"], "dry_run")
            self.assertFalse(plan["executed"])
            self.assertTrue(plan["dry_run_default"])
            self.assertTrue(plan["rootless"])
            self.assertFalse(plan["requires_sudo"])
            self.assertIn("detected_runtimes", plan)

        # Bare --install-tex defaults to tectonic
        rc, def_tex, _ = _run_cli_json(["doctor", "--install-tex"])
        self.assertEqual(rc, 0, def_tex)
        self.assertEqual(def_tex["engine"], "tectonic")
        self.assertFalse(def_tex["executed"])

        # 2. --setup-ai across mistralrs and ollama with Turbo-Eco q8_0 defaults
        for backend in ("mistralrs", "ollama"):
            rc, ai_plan, _ = _run_cli_json([
                "doctor", "--setup-ai", backend, "--model", "smollm2:1.7b",
            ])
            self.assertEqual(rc, 0, ai_plan)
            self.assertTrue(ai_plan["ok"])
            self.assertEqual(ai_plan["kind"], "ai")
            self.assertEqual(ai_plan["backend"], backend)
            self.assertEqual(ai_plan["mode"], "dry_run")
            self.assertFalse(ai_plan["executed"])
            self.assertTrue(ai_plan["loopback_only"])
            self.assertEqual(ai_plan["turbo_eco"]["kv_cache_type"], "q8_0")
            self.assertTrue(ai_plan["turbo_eco"]["flash_attention"])
            self.assertEqual(ai_plan["turbo_eco"]["max_loaded_models"], 1)
            self.assertEqual(ai_plan["turbo_eco"]["keep_alive"], "3m")

        # 3. --confirm-download WITHOUT --sha256 MUST fail closed (zero silent unverified downloads)
        rc_unver, err_unver, _ = _run_cli_json(["doctor", "--install-tex", "typst", "--confirm-download"])
        self.assertEqual(rc_unver, 1)
        self.assertFalse(err_unver["ok"])
        self.assertEqual(err_unver["code"], "BOOTSTRAP_VERIFICATION_ERROR")

        # 4. Unsafe shell metacharacters in --model MUST fail closed cleanly
        rc_bad_m, err_bad_m, _ = _run_cli_json(["doctor", "--setup-ai", "mistralrs", "--model", "smollm2; rm -rf /"])
        self.assertEqual(rc_bad_m, 1)
        self.assertFalse(err_bad_m["ok"])

        # 5. --detect-runtimes read-only offline probe
        rc_det, det, _ = _run_cli_json(["doctor", "--detect-runtimes"])
        self.assertEqual(rc_det, 0, det)
        self.assertTrue(det["read_only"])
        self.assertTrue(det["offline_probe"])
        self.assertIn("python3", det["checked_runtimes"])

    def test_typst_subcommand_converts_markdown_to_typst(self):
        md_content = (
            "---\n"
            "title: Cohort Variant Benchmarking\n"
            "author: Y. Author\n"
            "---\n\n"
            "# Introduction\n\n"
            "We benchmark exome CNV callers with precision $\\alpha = 0.95$ [@smith2024].\n\n"
            "$$\\frac{TP}{TP + FP}$$\n\n"
            "| Caller | Recall |\n"
            "| --- | --- |\n"
            "| Consensus | 0.97 |\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_cli_typst_") as tmp:
            md_path = os.path.join(tmp, "paper.md")
            typ_path = os.path.join(tmp, "paper.typ")
            with open(md_path, "w", encoding="utf-8") as fh:
                fh.write(md_content)

            rc, res, _ = _run_cli_json(["typst", md_path, "--out", typ_path])
            self.assertEqual(rc, 0, res)
            self.assertTrue(res["ok"])
            self.assertTrue(os.path.isfile(typ_path))
            with open(typ_path, "r", encoding="utf-8") as fh:
                typ_text = fh.read()
            self.assertIn('#set document(title: "Cohort Variant Benchmarking", author: "Y. Author")', typ_text)
            self.assertIn("= Introduction", typ_text)
            self.assertIn("@smith2024", typ_text)
            self.assertIn("(TP)/(TP + FP)", typ_text)
            self.assertIn("#table(", typ_text)

    def test_vault_seal_v2_and_transparent_v1_v2_unseal_inspect(self):
        with tempfile.TemporaryDirectory(prefix="mw_cli_vault_v2_") as tmp:
            src_file = os.path.join(tmp, "manuscript.md")
            with open(src_file, "w", encoding="utf-8") as fh:
                fh.write("# Secret Draft\nVault v2 AEAD + v1 transparent compatibility test.\n")

            pw = "Correct-Horse-Battery-42!"

            # 1. Explicit --v2 with pure-stdlib RFC 8439 ChaCha20-Poly1305 + AAD
            v2_path = os.path.join(tmp, "draft_v2.mwvault")
            rc, s2, _ = _run_cli_json([
                "vault", "seal", src_file, "-o", v2_path,
                "--password", pw, "--iterations", "10000",
                "--v2", "--cipher", "chacha20-poly1305", "--aad", "thesis-2027",
            ])
            self.assertEqual(rc, 0, s2)
            self.assertEqual(s2["vault_version"], 2)
            self.assertEqual(s2["cipher"], "chacha20-poly1305")

            rc, i2, _ = _run_cli_json(["vault", "inspect", v2_path])
            self.assertEqual(rc, 0, i2)
            self.assertEqual(i2["header"]["magic"], "MWVAULT2")
            self.assertEqual(i2["header"]["version"], 2)
            self.assertEqual(i2["header"]["cipher_name"], "chacha20-poly1305")

            # Wrong AAD MUST fail closed
            out_bad_aad = os.path.join(tmp, "out_bad_aad.md")
            rc_aad, _, _ = _run_cli_json([
                "vault", "unseal", v2_path, "-o", out_bad_aad,
                "--password", pw, "--aad", "wrong-aad",
            ])
            self.assertEqual(rc_aad, 1)

            # Matching AAD succeeds cleanly
            out_v2 = os.path.join(tmp, "restored_v2.md")
            rc, u2, _ = _run_cli_json([
                "vault", "unseal", v2_path, "-o", out_v2,
                "--password", pw, "--aad", "thesis-2027",
            ])
            self.assertEqual(rc, 0, u2)
            with open(out_v2, "r", encoding="utf-8") as fh:
                self.assertIn("Vault v2 AEAD + v1 transparent compatibility test.", fh.read())

            # 2. Explicit --version 1 sealed archive -> transparently inspected & unsealed
            v1_path = os.path.join(tmp, "draft_v1.mwvault")
            rc, s1, _ = _run_cli_json([
                "vault", "seal", src_file, "-o", v1_path,
                "--password", pw, "--iterations", "10000", "--version", "1",
            ])
            self.assertEqual(rc, 0, s1)
            self.assertEqual(s1["vault_version"], 1)

            rc, i1, _ = _run_cli_json(["vault", "inspect", v1_path])
            self.assertEqual(rc, 0, i1)
            self.assertEqual(i1["header"]["magic"], "MWVAULT1")

            out_v1 = os.path.join(tmp, "restored_v1.md")
            rc, u1, _ = _run_cli_json(["vault", "unseal", v1_path, "-o", out_v1, "--password", pw])
            self.assertEqual(rc, 0, u1)
            with open(out_v1, "r", encoding="utf-8") as fh:
                self.assertIn("Vault v2 AEAD + v1 transparent compatibility test.", fh.read())

            # 3. Conflicting --v2 and --version 1 MUST fail cleanly
            rc_conf, err_conf, _ = _run_cli_json([
                "vault", "seal", src_file, "-o", os.path.join(tmp, "conflict.mwvault"),
                "--password", pw, "--v2", "--version", "1",
            ])
            self.assertEqual(rc_conf, 1)
            self.assertFalse(err_conf["ok"])

    def test_scriv_and_direct_scrivx_cli_and_universal_import_roundtrip(self):
        from multi_writer.core.universal_import import UniversalImportError, detect_input_format, import_any_input

        with tempfile.TemporaryDirectory(prefix="mw_cli_scriv_") as tmp:
            src_md = os.path.join(tmp, "thesis_draft.md")
            with open(src_md, "w", encoding="utf-8") as fh:
                fh.write("# Chapter One\n\nOpening with **bold** evidence.\n\n## Methods\n\nCohort N = 505.\n")

            scriv_out = os.path.join(tmp, "manuscript.scriv")
            rc, exp, _ = _run_cli_json(["scriv", "export", src_md, "-o", scriv_out, "--title", "Thesis Draft"])
            self.assertEqual(rc, 0, exp)
            self.assertTrue(os.path.isdir(scriv_out))
            scrivx_files = [fn for fn in os.listdir(scriv_out) if fn.lower().endswith(".scrivx")]
            self.assertEqual(len(scrivx_files), 1)
            scrivx_path = os.path.join(scriv_out, scrivx_files[0])

            # Universal importer detects and reads BOTH `.scriv` dir and direct `.scrivx` file
            self.assertEqual(detect_input_format(scriv_out), "scrivener")
            self.assertEqual(detect_input_format(scrivx_path), "scrivener")
            u_dir = import_any_input(scriv_out)
            u_file = import_any_input(scrivx_path)
            self.assertEqual(u_dir.detected_format, "scrivener")
            self.assertEqual(u_file.detected_format, "scrivener")
            self.assertIn("Cohort N = 505", u_file.markdown)

            # CLI `scriv import` accepts direct `.scrivx` and emits Markdown, DOCX, and full project dir
            out_md = os.path.join(tmp, "reimported.md")
            out_docx = os.path.join(tmp, "reimported.docx")
            out_proj = os.path.join(tmp, "reimported_project")
            rc, imp, _ = _run_cli_json([
                "scriv", "import", scrivx_path, "-o", out_md, "--docx", out_docx, "--project-dir", out_proj,
            ])
            self.assertEqual(rc, 0, imp)
            self.assertTrue(os.path.isfile(out_md))
            self.assertTrue(os.path.isfile(out_docx))
            self.assertTrue(os.path.isfile(os.path.join(out_proj, "project.json")))
            with open(out_md, "r", encoding="utf-8") as fh:
                self.assertIn("Cohort N = 505", fh.read())

            # Export directly from an existing Multi-Writer project directory
            scriv_from_proj = os.path.join(tmp, "from_proj.scriv")
            rc, exp2, _ = _run_cli_json(["scriv", "export", out_proj, "-o", scriv_from_proj])
            self.assertEqual(rc, 0, exp2)
            self.assertTrue(os.path.isdir(scriv_from_proj))

            # Zipped `.scriv.zip` archive detection and full RTF body import
            scriv_zip = os.path.join(tmp, "manuscript.scriv.zip")
            with zipfile.ZipFile(scriv_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for root_d, _dirs, fns in os.walk(scriv_out):
                    for fn in fns:
                        fp = os.path.join(root_d, fn)
                        rel = os.path.relpath(fp, tmp).replace("\\", "/")
                        zf.write(fp, rel)
            self.assertEqual(detect_input_format(scriv_zip), "scrivener")
            u_zip = import_any_input(scriv_zip)
            self.assertEqual(u_zip.detected_format, "scrivener")
            self.assertIn("Cohort N = 505", u_zip.markdown)
            rc, imp_zip, _ = _run_cli_json(["scriv", "import", scriv_zip])
            self.assertEqual(rc, 0, imp_zip)
            self.assertIn("Cohort N = 505", imp_zip["markdown"])

            # Standalone `.scrivx` without sibling Files/ recovers binder outline cleanly
            alone_dir = os.path.join(tmp, "alone")
            os.makedirs(alone_dir, exist_ok=True)
            alone_scrivx = os.path.join(alone_dir, "outline.scrivx")
            with open(scrivx_path, "rb") as rf, open(alone_scrivx, "wb") as wf:
                wf.write(rf.read())
            u_alone = import_any_input(alone_scrivx)
            self.assertEqual(u_alone.detected_format, "scrivener")
            self.assertIn("Methods", u_alone.markdown)

            # Direct `.scrivx` XXE payload MUST fail closed
            evil_dir = os.path.join(tmp, "evil.scriv")
            os.makedirs(evil_dir, exist_ok=True)
            evil_scrivx = os.path.join(evil_dir, "evil.scrivx")
            with open(evil_scrivx, "w", encoding="utf-8") as fh:
                fh.write('<?xml version="1.0"?><!DOCTYPE ScrivenerProject [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><ScrivenerProject/>')
            with self.assertRaises((UniversalImportError, ValueError)):
                import_any_input(evil_scrivx)


if __name__ == "__main__":
    unittest.main()
