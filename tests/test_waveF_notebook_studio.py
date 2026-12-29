"""
Wave F Comprehensive Regression Suite — Offline Jupyter (.ipynb v4.5) & RStudio Notebook Studio.

Covers:
1. ``NotebookCell`` and ``NotebookDocument`` nbformat 4.5 JSON schema round-trip
   (JupyterLab / VS Code / Quarto compatibility) and Markdown / Quarto fenced-chunk
   round-trip preserving non-executable blocks (e.g. ``mermaid``, ``json``).
2. ``PersistentPythonKernel``:
   - Persistent variable/import/function state across 3 cells on one worker PID
   - Accurate ``get_variables()`` introspection (Name / Type / Size / Preview)
   - Rich output capture: ``stdout``/``stderr``, dict/list HTML tables, custom
     ``_repr_html_()`` / ``_repr_svg_()``, raw ``<svg>`` strings, and automatic
     non-interactive Matplotlib SVG + base64 PNG flushing
   - Exception & SyntaxError recovery preserving prior namespace variables
   - Wall-time timeout guard terminating runaway infinite loops cleanly without
     orphan processes and allowing clean ``restart()``
   - ``%%sql [db_path]`` read-only SQLite mode (``?mode=ro`` + ``PRAGMA query_only=ON``)
     returning HTML table + JSON rows while strictly rejecting ``CREATE TABLE`` /
     ``INSERT`` / ``DROP`` and preserving bit-identical DB SHA-256, plus ``:memory:`` SQL
3. ``PersistentRKernel``:
   - Graceful non-crashing fallback when ``Rscript`` is absent
   - Full ``.RData`` persistence across cells, ``ls()`` variable inspection with
     zero internal wrapper leakage, error recovery, ``restart()``, and ``stop()``
     temp-dir cleanup when ``Rscript`` is installed
4. ``NotebookStudioTab`` Qt UI:
   - Lazy startup (zero subprocess spawned on ``__init__``)
   - Cell creation, reordering, deletion, execution (``run_cell`` / ``run_all_cells``)
   - RStudio-style Variable / Environment Explorer table auto-population & clear
   - ``.ipynb`` & Markdown load/save/export & ``insert_into_document`` / ``status_message`` signals
   - Light, Dark, and Book Sepia 3-theme parity
   - ``closeEvent`` / ``shutdown_kernels`` zero orphan process verification
5. AST Hygiene & Security Gates:
   - Zero silent ``except ...: pass`` across all 3 owned files
   - Zero in-process ``eval()`` / ``exec()`` or ``shell=True`` calls in ``data_studio`` modules
"""

from __future__ import annotations

import ast
import base64
import hashlib
import importlib.util
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.data_studio.notebook_kernel import (
    NotebookCell,
    NotebookDocument,
    PersistentPythonKernel,
    PersistentRKernel,
)
from multi_writer.data_studio.notebook_tab import NotebookStudioTab
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication, make_close_event


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _pid_is_alive(pid: int) -> bool:
    """POSIX/cross-platform check whether a spawned child OS PID is still running."""
    if pid is None or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class TestNotebookDocumentAndIpynbSchema(unittest.TestCase):
    """Validates nbformat 4.5 .ipynb serialization and Markdown/Quarto conversion."""

    def test_ipynb_v45_roundtrip_schema_compliance(self):
        doc = NotebookDocument(
            cells=[
                NotebookCell(
                    cell_id="intro_md",
                    cell_type="markdown",
                    source="# Cohort Analysis\n\nSummary of **CNV** metrics.",
                ),
                NotebookCell(
                    cell_id="py_step_1",
                    cell_type="code",
                    language="python",
                    source="x = 42\nprint(x)",
                    execution_count=1,
                    outputs=[
                        {"output_type": "stream", "name": "stdout", "text": "42\n"},
                        {
                            "output_type": "execute_result",
                            "execution_count": 1,
                            "data": {
                                "text/plain": "42",
                                "text/html": "<table><tr><td>42</td></tr></table>",
                            },
                            "metadata": {},
                        },
                    ],
                ),
                NotebookCell(
                    cell_id="sql_step_2",
                    cell_type="code",
                    language="sql",
                    source="%%sql\nSELECT 1 AS ok;",
                    execution_count=2,
                    outputs=[
                        {
                            "output_type": "execute_result",
                            "execution_count": 2,
                            "data": {
                                "application/json": {"columns": ["ok"], "rows": [{"ok": 1}]},
                                "text/plain": "ok\n--\n1",
                            },
                            "metadata": {},
                        }
                    ],
                ),
                NotebookCell(
                    cell_id="r_step_3",
                    cell_type="code",
                    language="r",
                    source="mean(c(1, 2, 3))",
                ),
                NotebookCell(
                    cell_id="raw_note",
                    cell_type="raw",
                    source="Raw LaTeX passthrough",
                ),
            ]
        )

        with tempfile.TemporaryDirectory(prefix="mw_nb_ipynb_") as td:
            out_path = os.path.join(td, "analysis.ipynb")
            saved = doc.save_ipynb(out_path)
            self.assertEqual(saved, os.path.abspath(out_path))
            self.assertTrue(os.path.isfile(saved))

            raw = json.loads(pathlib.Path(saved).read_text(encoding="utf-8"))
            self.assertEqual(raw["nbformat"], 4)
            self.assertEqual(raw["nbformat_minor"], 5)
            self.assertIn("kernelspec", raw["metadata"])
            self.assertIn("language_info", raw["metadata"])
            self.assertEqual(len(raw["cells"]), 5)

            # Strict nbformat 4.5 schema checks per cell type
            seen_ids = set()
            for raw_cell in raw["cells"]:
                self.assertIn("id", raw_cell)
                self.assertNotIn(raw_cell["id"], seen_ids)
                seen_ids.add(raw_cell["id"])
                self.assertIsInstance(raw_cell["source"], list)
                self.assertIsInstance(raw_cell["metadata"], dict)
                if raw_cell["cell_type"] == "code":
                    self.assertIn("execution_count", raw_cell)
                    self.assertIn("outputs", raw_cell)
                    self.assertIsInstance(raw_cell["outputs"], list)
                else:
                    self.assertNotIn("outputs", raw_cell)
                    self.assertNotIn("execution_count", raw_cell)

            # Round-trip reload
            reloaded = NotebookDocument.load_ipynb(saved)
            self.assertEqual(reloaded.nbformat, 4)
            self.assertEqual(reloaded.nbformat_minor, 5)
            self.assertEqual(len(reloaded.cells), 5)
            self.assertEqual(reloaded.cells[0].cell_type, "markdown")
            self.assertIn("Cohort Analysis", reloaded.cells[0].source)
            self.assertEqual(reloaded.cells[1].language, "python")
            self.assertEqual(reloaded.cells[1].execution_count, 1)
            self.assertEqual(reloaded.cells[1].outputs[0]["text"], "42\n")
            self.assertEqual(reloaded.cells[2].language, "sql")
            self.assertEqual(reloaded.cells[2].outputs[0]["data"]["application/json"]["rows"], [{"ok": 1}])
            self.assertEqual(reloaded.cells[3].language, "r")
            self.assertEqual(reloaded.cells[4].cell_type, "raw")
            self.assertEqual(reloaded.cells[4].source, "Raw LaTeX passthrough")

    def test_markdown_quarto_roundtrip_preserves_non_executable_fences(self):
        md_input = (
            "# Methods\n\n"
            "Pipeline overview diagram:\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "    A --> B\n"
            "```\n\n"
            "```python\n"
            "x = 10\n"
            "y = x * 2\n"
            "```\n\n"
            "Statistical test in R:\n\n"
            "```{r, echo=TRUE}\n"
            "vals <- c(1, 2, 3)\n"
            "mean(vals)\n"
            "```\n\n"
            "```sql\n"
            "SELECT 42 AS answer;\n"
            "```\n"
        )
        doc = NotebookDocument.from_markdown(md_input)
        self.assertEqual(len(doc.cells), 5)
        self.assertEqual(doc.cells[0].cell_type, "markdown")
        self.assertIn("```mermaid", doc.cells[0].source)
        self.assertEqual((doc.cells[1].cell_type, doc.cells[1].language), ("code", "python"))
        self.assertEqual(doc.cells[1].source, "x = 10\ny = x * 2")
        self.assertEqual(doc.cells[2].cell_type, "markdown")
        self.assertEqual((doc.cells[3].cell_type, doc.cells[3].language), ("code", "r"))
        self.assertEqual((doc.cells[4].cell_type, doc.cells[4].language), ("code", "sql"))

        exported = doc.to_markdown()
        self.assertIn("```mermaid", exported)
        self.assertIn("```python\nx = 10\ny = x * 2\n```", exported)
        self.assertIn("```r\nvals <- c(1, 2, 3)\nmean(vals)\n```", exported)
        self.assertIn("```sql\nSELECT 42 AS answer;\n```", exported)

        reparsed = NotebookDocument.from_markdown(exported)
        self.assertEqual(len(reparsed.cells), len(doc.cells))
        self.assertEqual([c.language for c in reparsed.cells], [c.language for c in doc.cells])


class TestPersistentPythonKernel(unittest.TestCase):
    """Tests stateful execution, rich outputs, recovery, timeout, and %%sql read-only safety."""

    def setUp(self) -> None:
        self.kernel = PersistentPythonKernel()

    def tearDown(self) -> None:
        self.kernel.stop()

    def test_persistent_state_across_three_cells_and_variables(self):
        self.assertFalse(self.kernel.is_alive())
        self.kernel.start()
        self.assertTrue(self.kernel.is_alive())
        pid1 = self.kernel.worker_pid
        self.assertIsNotNone(pid1)

        r1 = self.kernel.execute("x = 42\nlabel = 'DDD-Africa'\nscores = [0.91, 0.94, 0.96]")
        self.assertTrue(r1["ok"], r1.get("error"))
        self.assertEqual(r1["execution_count"], 1)

        r2 = self.kernel.execute("import math\ndef f(a):\n    return round(math.sqrt(a) + a, 4)")
        self.assertTrue(r2["ok"], r2.get("error"))
        self.assertEqual(r2["execution_count"], 2)

        r3 = self.kernel.execute("out = f(x)\nprint(f'computed={out}')\nout")
        self.assertTrue(r3["ok"], r3.get("error"))
        self.assertEqual(r3["execution_count"], 3)
        self.assertEqual(self.kernel.worker_pid, pid1)

        stream_texts = [o["text"] for o in r3["outputs"] if o["output_type"] == "stream"]
        self.assertTrue(any("computed=48.4807" in t for t in stream_texts))
        exec_results = [o for o in r3["outputs"] if o["output_type"] == "execute_result"]
        self.assertEqual(len(exec_results), 1)
        self.assertIn("48.4807", exec_results[0]["data"]["text/plain"])

        vars_list = self.kernel.get_variables()
        by_name = {v["name"]: v for v in vars_list}
        self.assertIn("x", by_name)
        self.assertEqual(by_name["x"]["type"], "int")
        self.assertEqual(by_name["x"]["preview"], "42")
        self.assertIn("label", by_name)
        self.assertEqual(by_name["label"]["size"], "10 chars")
        self.assertIn("scores", by_name)
        self.assertEqual(by_name["scores"]["size"], "3 items")
        self.assertIn("f", by_name)
        self.assertEqual(by_name["f"]["type"], "function")
        self.assertIn("out", by_name)
        # Imported module 'math' must NOT clutter the variable explorer
        self.assertNotIn("math", by_name)

        self.kernel.stop()
        self.assertFalse(self.kernel.is_alive())
        time.sleep(0.05)
        self.assertFalse(_pid_is_alive(pid1))

    def test_rich_html_svg_and_matplotlib_outputs(self):
        # 1. Dict and list-of-dicts automatic HTML table capture
        r_tbl = self.kernel.execute(
            "[{'caller': 'CANOES', 'f1': 0.86}, {'caller': 'GATK-gCNV', 'f1': 0.94}]"
        )
        self.assertTrue(r_tbl["ok"])
        er = [o for o in r_tbl["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertIn("text/html", er["data"])
        self.assertIn("<table", er["data"]["text/html"])
        self.assertIn("GATK-gCNV", er["data"]["text/html"])

        # 2. Custom object with _repr_html_() and _repr_svg_()
        r_custom = self.kernel.execute(
            "class RichCard:\n"
            "    def _repr_html_(self): return '<div class=\"card\">CNV Card</div>'\n"
            "    def _repr_svg_(self): return '<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"20\" height=\"20\"><rect width=\"20\" height=\"20\"/></svg>'\n"
            "RichCard()"
        )
        self.assertTrue(r_custom["ok"])
        er_c = [o for o in r_custom["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertIn("CNV Card", er_c["data"]["text/html"])
        self.assertIn("<svg", er_c["data"]["image/svg+xml"])

        # 3. Raw inline <svg> string expression
        r_svg = self.kernel.execute(
            "'<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 100 50\"><circle cx=\"50\" cy=\"25\" r=\"20\"/></svg>'"
        )
        self.assertTrue(r_svg["ok"])
        er_s = [o for o in r_svg["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertIn("<circle", er_s["data"]["image/svg+xml"])

        # 4. Matplotlib auto-capture when matplotlib is installed in this environment
        if importlib.util.find_spec("matplotlib") is not None:
            r_mpl = self.kernel.execute(
                "import matplotlib.pyplot as plt\n"
                "fig, ax = plt.subplots(figsize=(4, 2.5))\n"
                "ax.plot([1, 2, 3], [2, 5, 4])\n"
                "ax.set_title('CNV Sensitivity')\n",
                timeout_sec=90.0,
            )
            self.assertTrue(r_mpl["ok"], r_mpl.get("error"))
            disp = [o for o in r_mpl["outputs"] if o["output_type"] == "display_data"]
            self.assertEqual(len(disp), 1)
            self.assertIn("<svg", disp[0]["data"]["image/svg+xml"])
            png_bytes = base64.b64decode(disp[0]["data"]["image/png"])
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

            # Subsequent non-plotting cell must NOT re-emit closed figures
            r_next = self.kernel.execute("1 + 1")
            self.assertTrue(r_next["ok"])
            self.assertEqual([o for o in r_next["outputs"] if o["output_type"] == "display_data"], [])

        # 5. Pandas DataFrame _repr_html_() and rows x cols size when pandas is installed
        if importlib.util.find_spec("pandas") is not None:
            r_df = self.kernel.execute(
                "import pandas as pd\n"
                "df_bench = pd.DataFrame({'caller': ['CANOES', 'XHMM'], 'recall': [0.88, 0.84]})\n"
                "df_bench"
            )
            self.assertTrue(r_df["ok"], r_df.get("error"))
            er_df = [o for o in r_df["outputs"] if o["output_type"] == "execute_result"][0]
            self.assertIn("<table", er_df["data"]["text/html"])
            self.assertIn("CANOES", er_df["data"]["text/html"])
            by_name = {v["name"]: v for v in r_df["variables"]}
            self.assertIn("df_bench", by_name)
            self.assertEqual(by_name["df_bench"]["size"], "2 rows x 2 cols")

    def test_exception_and_syntax_error_recovery_preserves_prior_state(self):
        r1 = self.kernel.execute("keep_me = {'cohort': 'DDD-UK', 'n': 5927}")
        self.assertTrue(r1["ok"])

        r_err = self.kernel.execute("broken = 1 / 0")
        self.assertFalse(r_err["ok"])
        self.assertIn("ZeroDivisionError", r_err["error"])
        self.assertTrue(self.kernel.is_alive())
        err_outs = [o for o in r_err["outputs"] if o["output_type"] == "error"]
        self.assertEqual(err_outs[0]["ename"], "ZeroDivisionError")

        r_syn = self.kernel.execute("def invalid syntax(:")
        self.assertFalse(r_syn["ok"])
        self.assertIn("SyntaxError", r_syn["error"])
        self.assertTrue(self.kernel.is_alive())

        r_after = self.kernel.execute("keep_me['n']")
        self.assertTrue(r_after["ok"])
        er = [o for o in r_after["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertEqual(er["data"]["text/plain"], "5927")

        # sys.exit(1) inside a user cell must NOT kill the persistent worker
        r_sysexit = self.kernel.execute("import sys\nsys.exit(1)")
        self.assertFalse(r_sysexit["ok"])
        self.assertIn("SystemExit", r_sysexit["error"])
        self.assertTrue(self.kernel.is_alive())
        r_still = self.kernel.execute("keep_me['cohort']")
        self.assertTrue(r_still["ok"])
        er_still = [o for o in r_still["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertEqual(er_still["data"]["text/plain"], "'DDD-UK'")

    def test_timeout_guard_terminates_infinite_loop_and_restarts_cleanly(self):
        r_init = self.kernel.execute("before_hang = 99")
        self.assertTrue(r_init["ok"])
        old_pid = self.kernel.worker_pid
        self.assertIsNotNone(old_pid)

        t0 = time.monotonic()
        r_timeout = self.kernel.execute("while True:\n    pass", timeout_sec=0.8)
        elapsed = time.monotonic() - t0
        self.assertFalse(r_timeout["ok"])
        self.assertIn("TimeoutError", r_timeout["error"])
        self.assertLess(elapsed, 6.0)
        self.assertFalse(self.kernel.is_alive())
        time.sleep(0.05)
        self.assertFalse(_pid_is_alive(old_pid))

        # Clean restart brings up a brand-new responsive worker without old state
        self.kernel.restart()
        self.assertTrue(self.kernel.is_alive())
        r_fresh = self.kernel.execute("21 * 2")
        self.assertTrue(r_fresh["ok"])
        er = [o for o in r_fresh["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertEqual(er["data"]["text/plain"], "42")

    def test_sql_magic_readonly_sqlite_and_memory_session(self):
        with tempfile.TemporaryDirectory(prefix="mw_nb_sql_") as td:
            db_path = os.path.join(td, "cohort bench.sqlite")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE variants (id INTEGER PRIMARY KEY, gene TEXT, f1 REAL)")
            conn.executemany(
                "INSERT INTO variants (id, gene, f1) VALUES (?, ?, ?)",
                [(1, "SHANK3", 0.94), (2, "MECP2", 0.91), (3, "NRXN1", 0.89)],
            )
            conn.commit()
            conn.close()
            orig_sha = _sha256_file(db_path)

            # 1. Read-only SELECT succeeds and returns HTML table + JSON rows
            r_sel = self.kernel.execute(
                f'%%sql "{db_path}"\n'
                "SELECT id, gene, f1 FROM variants ORDER BY f1 DESC;"
            )
            self.assertTrue(r_sel["ok"], r_sel.get("error"))
            er = [o for o in r_sel["outputs"] if o["output_type"] == "execute_result"][0]
            self.assertIn("<table", er["data"]["text/html"])
            self.assertIn("SHANK3", er["data"]["text/html"])
            jdata = er["data"]["application/json"]
            self.assertTrue(jdata["read_only"])
            self.assertEqual(jdata["columns"], ["id", "gene", "f1"])
            self.assertEqual(jdata["row_count"], 3)
            self.assertEqual(jdata["rows"][0]["gene"], "SHANK3")

            # 2. DDL / DML writes MUST be strictly rejected on ?mode=ro + PRAGMA query_only=ON
            r_create = self.kernel.execute(
                f'%%sql "{db_path}"\n'
                "CREATE TABLE malicious (x INT);"
            )
            self.assertFalse(r_create["ok"])
            self.assertIn("OperationalError", r_create["error"])

            r_insert = self.kernel.execute(
                f'%%sql "{db_path}"\n'
                "INSERT INTO variants VALUES (99, 'TAMPER', 0.0);"
            )
            self.assertFalse(r_insert["ok"])
            self.assertIn("OperationalError", r_insert["error"])

            # Database file MUST remain 100% bit-identical
            self.assertEqual(_sha256_file(db_path), orig_sha)

        # 3. Bare %%sql uses session-persistent :memory: SQLite
        r_mem1 = self.kernel.execute(
            "%%sql\n"
            "CREATE TABLE scores (sample TEXT, val INTEGER);\n"
            "INSERT INTO scores VALUES ('S1', 10), ('S2', 25);\n"
            "SELECT sample, val FROM scores ORDER BY val DESC;"
        )
        self.assertTrue(r_mem1["ok"], r_mem1.get("error"))
        er_m1 = [o for o in r_mem1["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertEqual(er_m1["data"]["application/json"]["rows"][0], {"sample": "S2", "val": 25})

        r_mem2 = self.kernel.execute("%%sql\nSELECT SUM(val) AS total FROM scores;")
        self.assertTrue(r_mem2["ok"], r_mem2.get("error"))
        er_m2 = [o for o in r_mem2["outputs"] if o["output_type"] == "execute_result"][0]
        self.assertEqual(er_m2["data"]["application/json"]["rows"], [{"total": 35}])


class TestPersistentRKernel(unittest.TestCase):
    """Tests graceful missing-Rscript handling and live .RData persistence when R is installed."""

    def setUp(self) -> None:
        self.r_kernel = PersistentRKernel()

    def tearDown(self) -> None:
        self.r_kernel.stop()

    def test_missing_rscript_graceful_non_crashing_fallback(self):
        with mock.patch("multi_writer.data_studio.notebook_kernel.shutil.which", return_value=None):
            rk = PersistentRKernel()
            try:
                self.assertFalse(rk.is_available())
                res = rk.execute("x <- 42")
                self.assertFalse(res["ok"])
                self.assertIn("Rscript", res["error"])
                self.assertEqual(res["outputs"][0]["output_type"], "error")
                self.assertEqual(res["variables"], [])
            finally:
                rk.stop()

    def test_r_kernel_persistence_and_variables_when_available(self):
        if not self.r_kernel.is_available():
            # Verified graceful path above; confirm execute stays clean when unavailable
            res = self.r_kernel.execute("1 + 1")
            self.assertFalse(res["ok"])
            return

        r1 = self.r_kernel.execute("a <- 12\nb <- c(2, 4, 6)")
        self.assertTrue(r1["ok"], r1.get("error"))
        var_names_1 = {v["name"] for v in r1["variables"]}
        self.assertEqual(var_names_1, {"a", "b"})

        r2 = self.r_kernel.execute('total <- a + sum(b)\ncat("R_TOTAL=", total, "\\n", sep="")')
        self.assertTrue(r2["ok"], r2.get("error"))
        stdout_2 = "".join(o["text"] for o in r2["outputs"] if o["output_type"] == "stream")
        self.assertIn("R_TOTAL=24", stdout_2)
        var_names_2 = {v["name"] for v in r2["variables"]}
        self.assertEqual(var_names_2, {"a", "b", "total"})

        # Error recovery must preserve previously saved workspace objects
        r_err = self.r_kernel.execute('stop("expected R boom")')
        self.assertFalse(r_err["ok"])
        self.assertIn("expected R boom", r_err["error"])

        r3 = self.r_kernel.execute('cat("STILL=", a, "\\n", sep="")')
        self.assertTrue(r3["ok"], r3.get("error"))
        stdout_3 = "".join(o["text"] for o in r3["outputs"] if o["output_type"] == "stream")
        self.assertIn("STILL=12", stdout_3)

        # Inline R SVG plot capture (when Cairo SVG capability is present)
        r_plot = self.r_kernel.execute("plot(1:5, (1:5)^2, main='R Curve')")
        self.assertTrue(r_plot["ok"], r_plot.get("error"))
        disp = [o for o in r_plot["outputs"] if o["output_type"] == "display_data"]
        if disp:
            self.assertIn("<svg", disp[0]["data"]["image/svg+xml"].lower())

        # Restart wipes .RData workspace cleanly
        self.r_kernel.restart()
        r4 = self.r_kernel.execute("fresh <- 7")
        self.assertTrue(r4["ok"])
        self.assertEqual({v["name"] for v in r4["variables"]}, {"fresh"})

        sdir = self.r_kernel._session_dir
        self.assertTrue(sdir and os.path.isdir(sdir))
        self.r_kernel.stop()
        self.assertFalse(os.path.exists(sdir))


class TestNotebookStudioTabUI(unittest.TestCase):
    """Tests NotebookStudioTab lazy startup, execution, Environment Explorer, I/O, and 3 themes."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_qapplication()

    def setUp(self) -> None:
        self.tab = NotebookStudioTab()

    def tearDown(self) -> None:
        self.tab.shutdown_kernels()
        cleanup_widget(self.tab)

    def test_lazy_startup_no_subprocess_until_execution(self):
        self.assertFalse(self.tab._py_kernel.is_alive())
        self.assertIsNone(self.tab._py_kernel.worker_pid)
        self.assertEqual(len(self.tab.document.cells), 0)
        self.assertEqual(self.tab.env_table.columnCount(), 4)

    def test_cell_workbench_execution_and_rstudio_env_explorer(self):
        statuses = []
        self.tab.status_message.connect(statuses.append)

        i0 = self.tab.add_cell("markdown", "python", "# Notebook Title\nAnalysis notes.")
        i1 = self.tab.add_cell("code", "python", "alpha = 15\nmetrics = {'auc': 0.97, 'f1': 0.92}")
        i2 = self.tab.add_cell("code", "python", "beta = alpha * 3\nprint(f'beta={beta}')\nmetrics")
        i3 = self.tab.add_cell("code", "sql", "SELECT 100 AS samples, 'DDD-Africa' AS cohort;")
        self.assertEqual((i0, i1, i2, i3), (0, 1, 2, 3))

        results = self.tab.run_all_cells()
        self.assertEqual(len(results), 4)
        self.assertTrue(all(r["ok"] for r in results))
        self.assertTrue(self.tab._py_kernel.is_alive())
        self.assertTrue(len(statuses) >= 4)

        # Inline outputs rendered on cell cards
        self.assertRegex(
            self.tab._cell_cards[0].output_view.toHtml(),
            r"(?s)<h1\b[^>]*>.*?Notebook Title.*?</h1>",
        )
        self.assertIn("beta=45", self.tab._cell_cards[2].output_view.toHtml())
        self.assertIn("<table", self.tab._cell_cards[2].output_view.toHtml())
        self.assertIn("DDD-Africa", self.tab._cell_cards[3].output_view.toHtml())

        # RStudio Environment Explorer table populated with Name / Type / Size / Preview
        self.assertGreaterEqual(self.tab.env_table.rowCount(), 3)
        table_rows = {}
        for r in range(self.tab.env_table.rowCount()):
            name = self.tab.env_table.item(r, 0).text()
            table_rows[name] = (
                self.tab.env_table.item(r, 1).text(),
                self.tab.env_table.item(r, 2).text(),
                self.tab.env_table.item(r, 3).text(),
            )
        self.assertIn("alpha", table_rows)
        self.assertEqual(table_rows["alpha"][0], "int")
        self.assertIn("beta", table_rows)
        self.assertEqual(table_rows["beta"][2], "45")
        self.assertIn("metrics", table_rows)
        self.assertEqual(table_rows["metrics"][0], "dict")

        # Reorder and delete cells cleanly
        new_pos = self.tab.move_cell_up(2)
        self.assertEqual(new_pos, 1)
        new_pos2 = self.tab.move_cell_down(1)
        self.assertEqual(new_pos2, 2)
        remaining = self.tab.delete_cell(3)
        self.assertEqual(remaining, 3)

        # Restart clears Variable Explorer
        self.tab.restart_kernel()
        self.assertEqual(self.tab.env_table.rowCount(), 0)

    def test_ipynb_markdown_and_export_to_manuscript_signal(self):
        exported_payloads = []
        self.tab.insert_into_document.connect(exported_payloads.append)

        count = self.tab.load_from_markdown(
            "## Findings\n\n```python\nval = 7 * 6\nprint(val)\n```\n"
        )
        self.assertEqual(count, 2)
        res = self.tab.run_cell(1)
        self.assertTrue(res["ok"])

        with tempfile.TemporaryDirectory(prefix="mw_nb_tab_io_") as td:
            nb_path = os.path.join(td, "roundtrip.ipynb")
            saved_path = self.tab.save_ipynb(nb_path)
            self.assertTrue(os.path.isfile(saved_path))

            tab2 = NotebookStudioTab()
            try:
                loaded_n = tab2.load_ipynb(saved_path)
                self.assertEqual(loaded_n, 2)
                self.assertIn("val = 7 * 6", tab2.to_markdown())
            finally:
                tab2.shutdown_kernels()
                cleanup_widget(tab2)

        emitted = self.tab.export_to_manuscript()
        self.assertEqual(len(exported_payloads), 1)
        self.assertEqual(exported_payloads[0], emitted)
        self.assertIn("42", emitted)

    def test_three_theme_parity_light_dark_sepia_and_close_event_cleanup(self):
        self.tab.add_cell("code", "python", "z = 123\nz")
        self.tab.run_cell(0)
        pid = self.tab._py_kernel.worker_pid
        self.assertIsNotNone(pid)

        for mode in ("light", "dark", "sepia"):
            tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
            self.tab.apply_theme(mode)
            self.assertIn(tokens["bg"], self.tab.styleSheet())
            self.assertIn(tokens["surface"], self.tab.toolbar_frame.styleSheet())
            self.assertIn(tokens["surface"], self.tab.env_panel.styleSheet())
            self.assertIn(tokens["input_bg"], self.tab.env_table.styleSheet())
            self.assertIn(tokens["card_bg"], self.tab._cell_cards[0].styleSheet())
            if mode == "sepia":
                self.assertIn("#faf4e6", self.tab._cell_cards[0].styleSheet().lower())
                self.assertIn("#f5eedf", self.tab.env_panel.styleSheet().lower())

        # closeEvent MUST shut down kernel subprocess with zero orphan leak
        self.tab.closeEvent(make_close_event())
        self.assertFalse(self.tab._py_kernel.is_alive())
        time.sleep(0.05)
        self.assertFalse(_pid_is_alive(pid))


class TestWaveFNotebookStudioAstAndSecurity(unittest.TestCase):
    """Enforces zero silent except: pass and zero in-process eval/exec or shell=True."""

    OWNED_FILES = (
        "multi_writer/data_studio/notebook_kernel.py",
        "multi_writer/data_studio/notebook_tab.py",
        "tests/test_waveF_notebook_studio.py",
    )

    def test_zero_silent_except_pass_in_owned_files(self):
        for rel in self.OWNED_FILES:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent `except ...: pass` found in {rel} at lines {hits}")

    def test_zero_eval_exec_or_shell_true_in_notebook_modules(self):
        for rel in (
            "multi_writer/data_studio/notebook_kernel.py",
            "multi_writer/data_studio/notebook_tab.py",
        ):
            src = (pathlib.Path(REPO_ROOT) / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        ("eval", "exec"),
                        f"Forbidden in-process {node.func.id}() found in {rel}:{node.lineno}",
                    )
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            self.fail(f"Forbidden shell=True found in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
