"""
Automated Computational Performance & Memory Regression Tests for Multi-Writer v1.3.0.

Guards against performance and memory regressions across:
1. Lazy import isolation of `multi_writer.data_studio.dataset` (zero eager `plotly`/`scipy`).
2. `OfflineSpellChecker.check_text(..., include_suggestions=True)` throughput & cache speedup.
3. `TabularDataLoader` + `_infer_column_types` + data wrangling throughput on 10,000 rows.
4. `bib_resolver` citation disambiguation speed over 200 citations x 150 BibTeX entries.
5. 15-iteration parse/lint/graph/save memory-leak bound (`< 150 KB/iter` net `tracemalloc` growth).
6. `scripts/bundle_offline_ollama.py` `.tar.zst` fallback handling Python stdlib `compression.zstd` / `zstandard`.
7. `scripts/benchmark_denet.py --quick --markdown-summary` end-to-end execution.
"""

import gc
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import tracemalloc
import types
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.analysis.readability_linter import ReadabilityStyleLinter
from multi_writer.core.knowledge_graph import KnowledgeGraphEngine
from multi_writer.core.project import MultiWriterProject
from multi_writer.data_studio.dataset import TabularDataLoader
from multi_writer.editors.spellcheck import OfflineSpellChecker
from multiwriter.parser.bib_resolver import (
    format_citation_narrative,
    format_citation_short,
    parse_bib_text,
)
from multiwriter.parser.latex_ast import parse_latex_document


class TestComputationalPerformance(unittest.TestCase):
    """CI-safe computational speed, lazy-import, and memory-growth regression guards."""

    def test_01_dataset_lazy_import_does_not_eagerly_pull_plotly_or_scipy(self):
        """Importing multi_writer.data_studio.dataset must NOT eagerly load plotly or scipy."""
        code = (
            "import json, sys, time\n"
            "t0 = time.perf_counter()\n"
            "import multi_writer.data_studio.dataset as ds\n"
            "elapsed = time.perf_counter() - t0\n"
            "print(json.dumps({\n"
            "    'elapsed': elapsed,\n"
            "    'has_plotly': 'plotly' in sys.modules,\n"
            "    'has_scipy': 'scipy' in sys.modules,\n"
            "    'has_dataset_cls': hasattr(ds, 'TabularDataset'),\n"
            "}))\n"
        )
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = REPO_ROOT if not existing_pp else f"{REPO_ROOT}{os.pathsep}{existing_pp}"
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Subprocess failed: {proc.stderr}")
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload["has_dataset_cls"])
        self.assertFalse(payload["has_plotly"], "multi_writer.data_studio.dataset eagerly imported plotly!")
        self.assertFalse(payload["has_scipy"], "multi_writer.data_studio.dataset eagerly imported scipy!")
        self.assertLess(payload["elapsed"], 2.5, f"Cold dataset import too slow: {payload['elapsed']:.3f}s")

    def test_02_spellcheck_15000_chars_with_suggestions_and_cache_speedup(self):
        """OfflineSpellChecker.check_text(..., include_suggestions=True) on 15k chars finishes < 2.0s with repeat speedup."""
        para = (
            "Exome sequencing enables comprehensive clinical copy number variation detection across "
            "paediatric developmental cohorts using calibrated consensus pipelines \\parencite{smith2024}. "
            "Repeated technical misspellings such as algorthmic, calbration, sequncing, benchmrk, "
            "varaint, and prioritisation appear alongside math $F_1 = 2PR/(P+R)$ and acronyms CNV VCF.\n\n"
        )
        text = (para * 55)[:15500]
        self.assertGreaterEqual(len(text), 15000)

        checker = OfflineSpellChecker()

        t0 = time.perf_counter()
        issues_cold = checker.check_text(text, include_suggestions=True, max_suggestions=5)
        cold_s = time.perf_counter() - t0

        t1 = time.perf_counter()
        issues_warm = checker.check_text(text, include_suggestions=True, max_suggestions=5)
        warm_s = time.perf_counter() - t1

        self.assertGreater(len(issues_cold), 20, "Expected misspelled technical words to be detected")
        self.assertEqual(len(issues_cold), len(issues_warm))
        # Verify suggestions are genuinely populated for misspelled tokens
        self.assertTrue(any(it["suggestions"] for it in issues_cold), "Expected non-empty suggestions")
        self.assertLess(cold_s, 2.0, f"Cold 15k-char spellcheck exceeded 2.0s budget: {cold_s:.3f}s")
        self.assertLess(warm_s, 1.5, f"Warm 15k-char spellcheck exceeded budget: {warm_s:.3f}s")
        # Repeat pass should benefit from caching (or both be sub-100ms fast)
        self.assertTrue(
            warm_s <= cold_s * 1.05 or warm_s < 0.10,
            f"Expected repeat spellcheck to be cached/fast (cold={cold_s:.4f}s, warm={warm_s:.4f}s)",
        )

    def test_03_tabular_loader_type_inference_and_wrangling_10000_rows(self):
        """TabularDataLoader + _infer_column_types + wrangling on 10,000 rows finishes < 2.5s."""
        n_rows = 10000
        groups = ("Control", "CaseA", "CaseB", "CaseC")
        lines = ["sample_id,group,score,coverage,assay_date,qc_pass"]
        for i in range(n_rows):
            grp = groups[i % 4]
            score = "" if (i % 100 == 0) else f"{(40.0 + (i % 60) * 0.85):.2f}"
            cov = f"{(25.0 + (i % 40) * 1.5):.1f}"
            day = 1 + (i % 28)
            qc = "true" if (i % 4 != 0) else "false"
            lines.append(f"SMP{i:05d},{grp},{score},{cov},2026-03-{day:02d},{qc}")
        csv_text = "\n".join(lines)

        t0 = time.perf_counter()
        ds = TabularDataLoader.load_csv_string(csv_text, name="cohort_10k.csv")
        ds.impute_missing("score", strategy="mean")
        ds.add_calculated_column("composite", "score * 0.6 + coverage * 0.4")
        agg = ds.group_by_agg("group", {"score": "mean", "coverage": "mean"})
        filtered = ds.filter_rows(lambda r: r.get("group") == "CaseA")
        elapsed_s = time.perf_counter() - t0

        self.assertEqual(ds.row_count, n_rows)
        self.assertEqual(ds.col_types.get("score"), "numeric")
        self.assertEqual(ds.col_types.get("coverage"), "numeric")
        self.assertEqual(ds.col_types.get("assay_date"), "date")
        self.assertEqual(ds.col_types.get("qc_pass"), "boolean")
        self.assertEqual(agg.row_count, 4)
        self.assertEqual(filtered.row_count, n_rows // 4)
        self.assertLess(elapsed_s, 2.5, f"10k-row load + type inference + wrangling took {elapsed_s:.3f}s (> 2.5s)")

    def test_04_bib_resolver_200_citations_over_150_entries(self):
        """BibTeX parsing & citation disambiguation over 200 citations x 150 entries finishes < 1.0s."""
        authors = [
            "Smith, John and Doe, Jane",
            "Lombard, Zan\\'e and Hazelhurst, Scott",
            "van der Merwe, Pieter",
            "Naidoo, Priya and Patel, Rakesh",
            "{DDD-Africa Consortium}",
            "M\\\"uller, Hans and O'Connor, Liam",
        ]
        blocks = []
        for idx in range(150):
            auth = authors[idx % len(authors)]
            year = 2020 + (idx % 5)
            blocks.append(
                f"@article{{key_{idx:03d},\n"
                f"  author = {{{auth}}},\n"
                f"  title = {{Exome Copy Number Variant Discovery Study {idx:03d}}},\n"
                f"  journal = {{Human Genetics}},\n"
                f"  year = {{{year}}}\n"
                f"}}\n"
            )
        bib_text = "\n".join(blocks)

        t0 = time.perf_counter()
        bib_db = parse_bib_text(bib_text)
        keys = list(bib_db.keys())
        # Verify disambiguation works cleanly both with parsed cache and when entries lack _disambig_year
        short_out = [format_citation_short(keys[i % len(keys)], bib_db) for i in range(100)]
        narr_out = [format_citation_narrative(keys[i % len(keys)], bib_db) for i in range(100)]
        elapsed_s = time.perf_counter() - t0

        self.assertEqual(len(bib_db), 150)
        # Same author + same year entries must receive deterministic a/b disambiguation
        self.assertTrue(any("2020a" in c for c in short_out), f"Expected 2020a disambiguation in {short_out[:12]}")
        self.assertTrue(any("2020b" in c for c in short_out), f"Expected 2020b disambiguation in {short_out[:36]}")
        self.assertEqual(len(narr_out), 100)
        self.assertLess(elapsed_s, 1.0, f"bib_resolver 200x150 disambiguation took {elapsed_s:.3f}s (> 1.0s)")

    def test_05_memory_leak_15_iteration_parse_lint_graph_save_loop(self):
        """15-iteration parse/lint/graph/save loop keeps net tracemalloc heap growth < 150 KB/iter."""
        sample_tex = (
            "\\section{Introduction}\n"
            "Exome sequencing (ES) improves CNV sensitivity across clinical cohorts. "
            "See [[Methods]] and $F_1 = \\frac{2PR}{P+R}$.\n\n"
            "\\section{Methods}\n"
            "Consensus merging reconciles read-depth and split-read breakpoints across 505 exomes.\n"
        )
        iterations = 15

        with tempfile.TemporaryDirectory(prefix="mw_perf_mem_") as tmp_dir:
            proj = MultiWriterProject(tmp_dir)
            proj.initialize_new(title="Memory Regression Test", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            doc = proj.add_item("Chapter 1", item_type="text", parent_id=ms.id)
            linter = ReadabilityStyleLinter()

            def _cycle(step: int) -> None:
                txt = f"% iteration {step}\n" + sample_tex
                _ = parse_latex_document(txt)
                _ = linter.analyze_text(txt, spelling_standard="en-GB")
                proj.save_text(doc.id, txt)
                kg = KnowledgeGraphEngine(proj)
                kg.rebuild()
                proj.save(force=True)

            # Warm up caches before sampling
            for w in range(2):
                _cycle(w)
            gc.collect()

            was_tracing = tracemalloc.is_tracing()
            if not was_tracing:
                tracemalloc.start()
            try:
                cur_before, _ = tracemalloc.get_traced_memory()
                for it in range(iterations):
                    _cycle(it + 10)
                gc.collect()
                cur_after, _ = tracemalloc.get_traced_memory()
            finally:
                if not was_tracing:
                    tracemalloc.stop()

        growth_kb_per_iter = max(0.0, (cur_after - cur_before) / 1024.0 / float(iterations))
        self.assertLess(
            growth_kb_per_iter,
            150.0,
            f"Memory growth {growth_kb_per_iter:.2f} KB/iter exceeded 150 KB/iter ceiling",
        )

    def test_06_bundle_offline_ollama_tar_zst_python_fallback_clean(self):
        """bundle_offline_ollama.py .tar.zst fallback handles stdlib compression.zstd and zstandard cleanly."""
        scripts_dir = os.path.join(REPO_ROOT, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import bundle_offline_ollama as bundle_mod

        def _make_raw_tar_bytes(entries):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:") as tf:
                for name, data in entries:
                    info = tarfile.TarInfo(name=name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
            return buf.getvalue()

        good_tar = _make_raw_tar_bytes(
            [
                ("bin/ollama", b"#!/bin/sh\necho ok\n"),
                ("lib/ollama/libggml-base.so", b"cpu-base"),
                ("lib/ollama/cuda_v12/libggml-cuda.so", b"gpu-strip-me"),
            ]
        )
        evil_tar = _make_raw_tar_bytes([("../escape.sh", b"pwned")])

        with tempfile.TemporaryDirectory(prefix="mw_zst_fb_") as tmp_dir:
            fake_zst = os.path.join(tmp_dir, "ollama-linux-amd64.tar.zst")
            with open(fake_zst, "wb") as fh:
                fh.write(good_tar)

            # Path A: Python 3.14+ stdlib compression.zstd fallback when `zstd` binary is absent
            fake_comp_pkg = types.ModuleType("compression")
            fake_comp_zstd = types.ModuleType("compression.zstd")
            fake_comp_zstd.open = lambda path, mode="rb": io.BytesIO(good_tar)
            fake_comp_pkg.zstd = fake_comp_zstd

            out_stdlib = os.path.join(tmp_dir, "out_stdlib")
            with mock.patch.object(bundle_mod.shutil, "which", return_value=None), \
                 mock.patch.dict(sys.modules, {"compression": fake_comp_pkg, "compression.zstd": fake_comp_zstd}):
                stats_a = bundle_mod.extract_ollama_archive_safe(fake_zst, out_stdlib, "linux", cpu_only_eco=True)

            self.assertEqual(stats_a["stripped_count"], 1)
            self.assertTrue(os.path.isfile(os.path.join(out_stdlib, "bin", "ollama")))
            self.assertFalse(os.path.exists(os.path.join(out_stdlib, "lib", "ollama", "cuda_v12")))

            # Path B: Third-party `zstandard` fallback when `zstd` binary and `compression.zstd` are absent
            class _FakeZstdDecompressor:
                def stream_reader(self, raw_fh):
                    return io.BytesIO(good_tar)

            fake_zstandard = types.ModuleType("zstandard")
            fake_zstandard.ZstdDecompressor = _FakeZstdDecompressor

            out_zstd_pkg = os.path.join(tmp_dir, "out_zstandard")
            with mock.patch.object(bundle_mod.shutil, "which", return_value=None), \
                 mock.patch.dict(sys.modules, {"compression": None, "compression.zstd": None, "zstandard": fake_zstandard}):
                stats_b = bundle_mod.extract_ollama_archive_safe(fake_zst, out_zstd_pkg, "linux", cpu_only_eco=True)

            self.assertEqual(stats_b["stripped_count"], 1)
            self.assertTrue(os.path.isfile(os.path.join(out_zstd_pkg, "bin", "ollama")))
            self.assertFalse(os.path.exists(os.path.join(out_zstd_pkg, "lib", "ollama", "cuda_v12")))

            # Path C: Traversal payload inside Python zstd fallback MUST still raise ValueError
            fake_comp_zstd.open = lambda path, mode="rb": io.BytesIO(evil_tar)
            with mock.patch.object(bundle_mod.shutil, "which", return_value=None), \
                 mock.patch.dict(sys.modules, {"compression": fake_comp_pkg, "compression.zstd": fake_comp_zstd}):
                with self.assertRaises(ValueError):
                    bundle_mod.extract_ollama_archive_safe(fake_zst, os.path.join(tmp_dir, "out_evil"), "linux")

    def test_07_benchmark_denet_cli_quick_exits_zero(self):
        """scripts/benchmark_denet.py --quick --markdown-summary executes cleanly and exits 0."""
        script_path = os.path.join(REPO_ROOT, "scripts", "benchmark_denet.py")
        self.assertTrue(os.path.isfile(script_path), "Missing scripts/benchmark_denet.py")

        with tempfile.TemporaryDirectory(prefix="mw_bench_cli_") as tmp_dir:
            out_json = os.path.join(tmp_dir, "telemetry.json")
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            proc = subprocess.run(
                [
                    sys.executable,
                    script_path,
                    "--quick",
                    "--markdown-summary",
                    "--out-json",
                    out_json,
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=120,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"benchmark_denet.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            self.assertIn("| Benchmark Stage |", proc.stdout)
            self.assertIn("`startup_import`", proc.stdout)
            self.assertIn("`memory_leak_15iter`", proc.stdout)
            self.assertTrue(os.path.isfile(out_json))
            with open(out_json, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["summary"]["failed"], 0)
            self.assertEqual(data["summary"]["passed"], len(data["benchmarks"]))
            self.assertGreaterEqual(data["summary"]["passed"], 7)

    def test_08_cold_import_startup_latency_and_rss_budget(self):
        """Fresh-process cold import of core/data/export/scrivener/ai modules stays < 3.5s and < 180 MB RSS."""
        modules = [
            "multi_writer.core.project",
            "multi_writer.data_studio.dataset",
            "multi_writer.export.docx_export",
            "multi_writer.export.pptx_export",
            "multi_writer.export.odt_export",
            "multi_writer.core.scrivener_io",
            "multi_writer.ai.offline_ai",
        ]
        probe_code = (
            "import importlib, json, os, sys, time\n"
            f"mods = {modules!r}\n"
            "t0 = time.perf_counter()\n"
            "for name in mods:\n"
            "    importlib.import_module(name)\n"
            "elapsed_s = time.perf_counter() - t0\n"
            "rss_bytes = 0\n"
            "if sys.platform.startswith('linux'):\n"
            "    try:\n"
            "        with open('/proc/self/status', 'r', encoding='utf-8') as fh:\n"
            "            for line in fh:\n"
            "                if line.startswith('VmRSS:'):\n"
            "                    rss_bytes = int(line.split()[1]) * 1024\n"
            "                    break\n"
            "    except OSError:\n"
            "        rss_bytes = 0\n"
            "if rss_bytes <= 0:\n"
            "    if sys.platform == 'win32':\n"
            "        import ctypes\n"
            "        from ctypes import wintypes\n"
            "        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):\n"
            "            _fields_ = [\n"
            "                ('cb', wintypes.DWORD),\n"
            "                ('PageFaultCount', wintypes.DWORD),\n"
            "                ('PeakWorkingSetSize', ctypes.c_size_t),\n"
            "                ('WorkingSetSize', ctypes.c_size_t),\n"
            "                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),\n"
            "                ('PagefileUsage', ctypes.c_size_t),\n"
            "                ('PeakPagefileUsage', ctypes.c_size_t),\n"
            "            ]\n"
            "        pmc = PROCESS_MEMORY_COUNTERS()\n"
            "        pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)\n"
            "        k32 = ctypes.windll.kernel32\n"
            "        k32.GetCurrentProcess.restype = wintypes.HANDLE\n"
            "        psapi = ctypes.windll.psapi\n"
            "        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]\n"
            "        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL\n"
            "        hproc = k32.GetCurrentProcess()\n"
            "        if psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):\n"
            "            rss_bytes = int(pmc.WorkingSetSize)\n"
            "    else:\n"
            "        import resource\n"
            "        ru = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
            "        rss_bytes = int(ru) if sys.platform == 'darwin' else int(ru) * 1024\n"
            "print(json.dumps({\n"
            "    'elapsed_s': elapsed_s,\n"
            "    'rss_mb': rss_bytes / (1024.0 * 1024.0),\n"
            "    'loaded': [m for m in mods if m in sys.modules],\n"
            "}))\n"
        )
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = REPO_ROOT if not existing_pp else f"{REPO_ROOT}{os.pathsep}{existing_pp}"
        proc = subprocess.run(
            [sys.executable, "-B", "-c", probe_code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Cold startup probe failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["loaded"], modules)
        self.assertGreater(payload["rss_mb"], 0.0, "Expected positive process RSS measurement")
        latency_budget_s = 6.0 if sys.platform == "win32" else 3.5
        self.assertLess(
            payload["elapsed_s"],
            latency_budget_s,
            f"Cold import startup latency {payload['elapsed_s']:.3f}s exceeded {latency_budget_s}s CI budget",
        )
        self.assertLess(
            payload["rss_mb"],
            180.0,
            f"Cold import process RSS {payload['rss_mb']:.2f} MB exceeded 180 MB ceiling",
        )


if __name__ == "__main__":
    unittest.main()
