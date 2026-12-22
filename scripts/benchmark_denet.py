#!/usr/bin/env python3
"""
Multi-Writer — Computational Performance & Memory Telemetry CLI
======================================================================
Module:       scripts/benchmark_denet.py
Layer:        Packaging & Scripts
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (subprocess, tracemalloc, json, optional resource); optional denet CLI

Purpose:
    Executes Multi-Writer's 7 core computational benchmark stages (cold import,
    readability + spellcheck, knowledge graph, multi-format export, Data Studio
    biostatistics, Harvard BibTeX disambiguation, and 15-iteration heap-growth
    check) in isolated child processes and emits JSON or GFM telemetry tables.

Key Invariants & Design Notes:
    - Isolates every benchmark stage in a fresh subprocess (`--_run-stage`) with
      `QT_QPA_PLATFORM=offscreen` and `PYTHONUTF8=1` so cold-import and peak-RSS
      measurements are never polluted by earlier stages.
    - Uses `denet` process-tree telemetry when available on PATH or `--denet-bin`,
      seamlessly falling back to cross-platform stdlib `resource`/`tracemalloc`.
"""

from __future__ import annotations

import argparse
import datetime
import gc
import json
import math
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
from typing import Any, Dict, List, Optional

try:
    import resource as _resource
except ImportError:  # Windows
    _resource = None  # type: ignore[assignment]


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

STAGES: List[str] = [
    "startup_import",
    "readability_spellcheck",
    "knowledge_graph",
    "multi_format_export",
    "data_studio_biostats",
    "bib_disambiguation",
    "memory_leak_15iter",
]


def _get_peak_rss_mb() -> float:
    """Return current process peak RSS in MiB using stdlib resource (or tracemalloc fallback)."""
    if _resource is not None:
        try:
            rss = float(_resource.getrusage(_resource.RUSAGE_SELF).ru_maxrss)
            # macOS reports ru_maxrss in bytes, whereas Linux/BSD report kibibytes
            if sys.platform == "darwin":
                return rss / (1024.0 * 1024.0)
            return rss / 1024.0
        except Exception:
            pass
    if tracemalloc.is_tracing():
        _, peak = tracemalloc.get_traced_memory()
        return peak / (1024.0 * 1024.0)
    return 0.0


def _get_cpu_ms() -> float:
    """Return process user+system CPU time in milliseconds."""
    if _resource is not None:
        try:
            ru = _resource.getrusage(_resource.RUSAGE_SELF)
            return (ru.ru_utime + ru.ru_stime) * 1000.0
        except Exception:
            pass
    return time.process_time() * 1000.0


def _build_academic_corpus(target_chars: int, thesis_dir: Optional[str] = None) -> str:
    """Load a chapter from `--thesis-dir` if available, else build deterministic technical text."""
    if thesis_dir:
        p = pathlib.Path(thesis_dir)
        if p.is_file() and p.suffix.lower() in (".tex", ".md", ".txt"):
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if len(txt) >= 1000:
                return txt[: max(target_chars, 4000)]
        elif p.is_dir():
            for ext in ("*.tex", "*.md"):
                for cand in sorted(p.rglob(ext)):
                    try:
                        txt = cand.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if len(txt) >= 2000:
                        return txt[: max(target_chars, 4000)]

    paragraph = (
        "Exome sequencing (ES) enables cost-effective clinical copy number variation (CNV) detection "
        "across paediatric cohorts when multiple orthogonal callers are combined into a calibrated "
        "ensemble workflow. In our benchmark evaluation, the multi-caller algorithm improved recall "
        "while controlling false discovery rate across target capture intervals \\parencite{smith2024a}. "
        "Several intentional technical typoes such as algorthmic, calbration, sequncing, varaint, "
        "and benchmrk are embedded alongside valid LaTeX commands $\\alpha + \\beta = 1$, URLs like "
        "https://example.org/docs, and uppercase acronyms like CNV, VCF, and ACMG.\n\n"
    )
    repeats = max(1, math.ceil(target_chars / len(paragraph)))
    return (paragraph * repeats)[:target_chars]


def _build_synthetic_bib(num_entries: int = 150) -> str:
    """Generate a realistic BibTeX database with same-author/same-year disambiguation collisions."""
    authors = [
        "Smith, John and Doe, Jane",
        "Lombard, Zan\\'e and Hazelhurst, Scott",
        "van der Merwe, Pieter and Mokoena, Thabo",
        "Naidoo, Priya and Patel, Rakesh",
        "Khumalo, Sipho and Botha, Annelize",
        "{Wellcome Trust Case Control Consortium}",
        "O'Connor, Liam and M\\\"uller, Hans",
        "Chen, Wei and Garcia, Maria and Nkosi, Zanele",
    ]
    blocks: List[str] = []
    for idx in range(num_entries):
        auth = authors[idx % len(authors)]
        year = 2018 + (idx % 8)
        key = f"ref_{idx:03d}"
        blocks.append(
            f"@article{{{key},\n"
            f"  author = {{{auth}}},\n"
            f"  title = {{Clinical Exome CNV Study Number {idx:03d} on Diagnostic Accuracy}},\n"
            f"  journal = {{Journal of Computational Genomics}},\n"
            f"  year = {{{year}}},\n"
            f"  volume = {{{10 + (idx % 20)}}},\n"
            f"  pages = {{{idx * 2 + 1}--{idx * 2 + 12}}},\n"
            f"  doi = {{10.1000/jcg.{year}.{idx:04d}}}\n"
            f"}}\n"
        )
    return "\n".join(blocks)


def _stage_startup_import(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    import multi_writer.data_studio.dataset as _ds  # noqa: F401
    wall_ms = (time.perf_counter() - t0) * 1000.0
    eager = [m for m in ("plotly", "scipy") if m in sys.modules]
    return {
        "stage": "startup_import",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": f"eager_heavy={eager or 'none'}",
        "metrics": {"eager_heavy_imports": eager},
    }


def _stage_readability_spellcheck(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multi_writer.analysis.readability_linter import ReadabilityStyleLinter
    from multi_writer.editors.spellcheck import OfflineSpellChecker

    target_chars = 15000 if quick else 35000
    text = _build_academic_corpus(target_chars, thesis_dir=thesis_dir)

    t0 = time.perf_counter()
    linter = ReadabilityStyleLinter()
    lint_res = linter.analyze_text(text, spelling_standard="en-GB")
    lint_ms = (time.perf_counter() - t0) * 1000.0

    checker = OfflineSpellChecker()
    t1 = time.perf_counter()
    issues_cold = checker.check_text(text, include_suggestions=True)
    cold_ms = (time.perf_counter() - t1) * 1000.0

    t2 = time.perf_counter()
    issues_warm = checker.check_text(text, include_suggestions=True)
    warm_ms = (time.perf_counter() - t2) * 1000.0

    wall_ms = lint_ms + cold_ms + warm_ms
    return {
        "stage": "readability_spellcheck",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": (
            f"chars={len(text)}, lint={lint_ms:.1f}ms, "
            f"spell_cold={cold_ms:.1f}ms, spell_warm={warm_ms:.1f}ms, issues={len(issues_cold)}"
        ),
        "metrics": {
            "chars": len(text),
            "lint_ms": round(lint_ms, 2),
            "spell_cold_ms": round(cold_ms, 2),
            "spell_warm_ms": round(warm_ms, 2),
            "lint_highlights": len(lint_res.get("highlights", [])),
            "spell_issues_cold": len(issues_cold),
            "spell_issues_warm": len(issues_warm),
        },
    }


def _stage_knowledge_graph(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multi_writer.core.knowledge_graph import KnowledgeGraphEngine
    from multi_writer.core.project import MultiWriterProject

    n_chapters = 10 if quick else 24
    with tempfile.TemporaryDirectory(prefix="mw_bench_kg_") as tmp_dir:
        proj = MultiWriterProject(tmp_dir)
        proj.initialize_new(title="Benchmark Graph Project", template="empty")
        ms = proj.add_item("Manuscript", item_type="folder")
        bible = proj.add_item("Bible", item_type="folder")

        char_names = [f"Researcher {i}" for i in range(1, 7)]
        char_ids = []
        for cname in char_names:
            citem = proj.add_item(cname, item_type="character", parent_id=bible.id)
            proj.save_text(citem.id, f"Biography and notes for {cname} working on [[Chapter 1]].")
            char_ids.append(citem.id)

        ch_ids = []
        for i in range(1, n_chapters + 1):
            nxt = (i % n_chapters) + 1
            cname = char_names[i % len(char_names)]
            unlinked = char_names[(i + 1) % len(char_names)]
            item = proj.add_item(f"Chapter {i}", item_type="text", parent_id=ms.id)
            proj.save_text(
                item.id,
                f"# Chapter {i}\n\n"
                f"See [[Chapter {nxt}|Next Section]] and [[{cname}]]. "
                f"Earlier experiments by {unlinked} confirmed cohort calibration across 505 exomes.\n",
            )
            ch_ids.append(item.id)
        proj.save(force=True)

        t0 = time.perf_counter()
        kg = KnowledgeGraphEngine(proj)
        kg.rebuild()
        layout = kg.compute_graph_layout(iterations=40 if quick else 80)
        backlinks = kg.get_backlinks(ch_ids[0])
        mentions = kg.get_unlinked_mentions(char_ids[0])
        html = kg.render_graph_html(dark=True)
        kg.populate_canvas_from_graph()
        canvas_file = kg.save_canvas()
        nodes, edges = kg.load_canvas(canvas_file)
        wall_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "stage": "knowledge_graph",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": f"nodes={len(layout)}, backlinks={len(backlinks)}, unlinked={len(mentions)}, canvas={len(nodes)}n/{len(edges)}e",
        "metrics": {
            "layout_nodes": len(layout),
            "backlinks": len(backlinks),
            "unlinked_mentions": len(mentions),
            "graph_html_bytes": len(html.encode("utf-8")),
            "canvas_nodes": len(nodes),
            "canvas_edges": len(edges),
        },
    }


def _stage_multi_format_export(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multi_writer.export.docx_export import DocxEngine
    from multi_writer.export.epub_fountain import Epub3Exporter, FountainExporter, FountainParser
    from multi_writer.export.quarto_slides import SlideDeckExporter, TypstExporter

    n_ch = 4 if quick else 10
    chapters = [
        (
            f"Chapter {i}: Genomic Ensemble Architecture",
            f"## Section {i}.1\n\n"
            f"Multi-caller CNV consensus combines read-depth and split-read evidence across {500 + i} samples.\n\n"
            f"- Precision remains above 96%.\n- Memory stays bounded under air-gapped execution.\n",
        )
        for i in range(1, n_ch + 1)
    ]
    md_doc = "\n\n---\n\n".join(f"## {title}\n\n{body}" for title, body in chapters)
    screenplay = (
        "Title: THE BENCHMARK\nCredit: Written by\nAuthor: Multi-Writer\n\n"
        + "\n\n".join(
            f"INT. COMPUTE LAB - DAY {i}\n\n"
            f"ELENA\n(focused)\nThe exome pipeline finished chapter {i} in record time.\n"
            for i in range(1, n_ch + 1)
        )
    )

    with tempfile.TemporaryDirectory(prefix="mw_bench_exp_") as tmp_dir:
        t0 = time.perf_counter()

        epub_path = os.path.join(tmp_dir, "book.epub")
        Epub3Exporter.export_epub(chapters, epub_path, title="Benchmark Book", author="Multi-Writer")

        fdoc = FountainParser.parse(screenplay)
        pdf_bytes, page_cnt = FountainExporter.build_screenplay_pdf_bytes(fdoc)

        typ_path = os.path.join(tmp_dir, "manuscript.typ")
        TypstExporter.export_typst(md_doc, output_path=typ_path, title="Benchmark Typst", author="Multi-Writer")

        beamer_path = os.path.join(tmp_dir, "slides.tex")
        SlideDeckExporter.export_beamer(md_doc, output_path=beamer_path, title="Benchmark Slides")

        reveal_path = os.path.join(tmp_dir, "slides.html")
        SlideDeckExporter.export_reveal_html(md_doc, output_path=reveal_path, title="Benchmark Slides")

        docx_path = os.path.join(tmp_dir, "manuscript.docx")
        docx_bytes = 0
        if DocxEngine.is_available():
            DocxEngine.export_docx(md_doc, docx_path, title="Benchmark DOCX", author="Multi-Writer")
            docx_bytes = os.path.getsize(docx_path)

        wall_ms = (time.perf_counter() - t0) * 1000.0
        epub_bytes = os.path.getsize(epub_path)
        typ_bytes = os.path.getsize(typ_path)
        beamer_bytes = os.path.getsize(beamer_path)
        reveal_bytes = os.path.getsize(reveal_path)

    total_kb = (epub_bytes + len(pdf_bytes) + typ_bytes + beamer_bytes + reveal_bytes + docx_bytes) / 1024.0
    return {
        "stage": "multi_format_export",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": f"6 formats (EPUB/Fountain/Typst/Beamer/Reveal/DOCX), pages={page_cnt}, total={total_kb:.1f}KB",
        "metrics": {
            "epub_bytes": epub_bytes,
            "fountain_pdf_bytes": len(pdf_bytes),
            "fountain_pages": page_cnt,
            "typst_bytes": typ_bytes,
            "beamer_bytes": beamer_bytes,
            "reveal_bytes": reveal_bytes,
            "docx_bytes": docx_bytes,
        },
    }


def _stage_data_studio_biostats(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
    from multi_writer.data_studio.stat_engine import (
        adjust_pvalues,
        clopper_pearson_ci,
        kaplan_meier,
        kruskal_wallis,
        logistic_regression_irls,
        mann_whitney_u,
        roc_pr_calibration_metrics,
    )

    n_rows = 4000 if quick else 15000
    groups = ("Control", "CohortA", "CohortB", "CohortC")
    lines = ["sample_id,group,score,depth,assay_date,passed"]
    for i in range(n_rows):
        grp = groups[i % 4]
        score = "" if (i % 50 == 0) else f"{(50.0 + (i % 37) * 1.15):.2f}"
        depth = f"{(30.0 + (i % 25) * 2.4):.1f}"
        day = 1 + (i % 28)
        passed = "true" if (i % 3 != 0) else "false"
        lines.append(f"S{i:05d},{grp},{score},{depth},2026-01-{day:02d},{passed}")
    csv_text = "\n".join(lines)

    lookup = TabularDataset(
        name="group_meta",
        columns=["group", "weight"],
        rows=[["Control", 1.0], ["CohortA", 1.2], ["CohortB", 1.4], ["CohortC", 1.6]],
    )

    t0 = time.perf_counter()
    ds = TabularDataLoader.load_csv_string(csv_text, name="bench_cohort.csv")
    ds.impute_missing("score", strategy="mean")
    ds.add_calculated_column("weighted_metric", "score * 0.5 + depth * 0.25")
    agg = ds.group_by_agg("group", {"score": "mean", "depth": "mean"})
    joined = agg.join(lookup, on="group", how="inner")
    melted = joined.melt(id_vars=["group"], value_vars=["score_mean", "depth_mean"])

    # Biostatistics battery
    g1 = [float(i % 19) + 1.0 for i in range(120)]
    g2 = [float(i % 19) + 4.5 for i in range(120)]
    g3 = [float(i % 19) + 7.2 for i in range(120)]
    mwu = mann_whitney_u(g1, g2)
    kw = kruskal_wallis(g1, g2, g3)
    fdr = adjust_pvalues([0.001, 0.012, 0.04, 0.22, 0.65], method="bh")
    cp = clopper_pearson_ci(42, 50)
    X_log = [[float(i) / 40.0, float(i % 5) / 5.0] for i in range(80)]
    y_log = [1 if i >= 40 else 0 for i in range(80)]
    logit = logistic_regression_irls(X_log, y_log)
    km = kaplan_meier([1, 2, 3, 4, 6, 8, 10, 12], [1, 0, 1, 1, 0, 1, 0, 1])
    cal = roc_pr_calibration_metrics(y_log, [0.15 + 0.7 * (i / 79.0) for i in range(80)])

    wall_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "stage": "data_studio_biostats",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": (
            f"rows={ds.row_count}, joined={joined.row_count}, melted={melted.row_count}, "
            f"auc={cal['roc_auc']:.3f}, mwu_p={mwu['p_value']:.2e}"
        ),
        "metrics": {
            "rows": ds.row_count,
            "col_types": dict(ds.col_types),
            "mwu_p": mwu["p_value"],
            "kw_h": kw["h_statistic"],
            "fdr_len": len(fdr),
            "cp_low": cp["lower"],
            "logit_converged": bool(logit.get("converged", True)),
            "km_steps": len(km.get("times", [])),
            "roc_auc": cal["roc_auc"],
        },
    }


def _stage_bib_disambiguation(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multiwriter.parser.bib_resolver import (
        format_bibliography_entry,
        format_citation_narrative,
        format_citation_short,
        parse_bib_text,
    )

    n_entries = 150
    n_cites = 200 if quick else 600
    bib_text = _build_synthetic_bib(n_entries)

    t0 = time.perf_counter()
    bib_db = parse_bib_text(bib_text)
    keys = list(bib_db.keys())
    shorts = [format_citation_short(keys[i % len(keys)], bib_db) for i in range(n_cites)]
    narrs = [format_citation_narrative(keys[i % len(keys)], bib_db) for i in range(n_cites)]
    refs = [format_bibliography_entry(k, bib_db) for k in keys[:50]]
    wall_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "stage": "bib_disambiguation",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": f"entries={len(bib_db)}, citations={len(shorts) + len(narrs)}, refs={len(refs)}",
        "metrics": {
            "entries": len(bib_db),
            "citations_formatted": len(shorts) + len(narrs),
            "refs_formatted": len(refs),
        },
    }


def _stage_memory_leak_15iter(quick: bool, thesis_dir: Optional[str]) -> Dict[str, Any]:
    from multi_writer.analysis.readability_linter import ReadabilityStyleLinter
    from multi_writer.core.knowledge_graph import KnowledgeGraphEngine
    from multi_writer.core.project import MultiWriterProject
    from multiwriter.parser.latex_ast import parse_latex_document

    sample_tex = (
        "\\section{Introduction}\n"
        "Exome sequencing (ES) enables clinical CNV detection across cohorts. "
        "See [[Methods]] and equation $F_1 = \\frac{2PR}{P+R}$.\n\n"
        "\\section{Methods}\n"
        "The workflow combines multiple callers and validates recall across 505 samples.\n"
    )
    iterations = 15

    with tempfile.TemporaryDirectory(prefix="mw_bench_mem_") as tmp_dir:
        proj = MultiWriterProject(tmp_dir)
        proj.initialize_new(title="Memory Leak Probe", template="empty")
        ms = proj.add_item("Manuscript", item_type="folder")
        doc = proj.add_item("Chapter 1", item_type="text", parent_id=ms.id)
        linter = ReadabilityStyleLinter()

        def _one_cycle(idx: int) -> None:
            txt = f"% iter {idx}\n" + sample_tex
            _ = parse_latex_document(txt)
            _ = linter.analyze_text(txt, spelling_standard="en-GB")
            proj.save_text(doc.id, txt)
            kg = KnowledgeGraphEngine(proj)
            kg.rebuild()
            proj.save(force=True)

        # Warmup to populate regex & module caches before measuring net growth
        for w in range(2):
            _one_cycle(w)
        gc.collect()

        tracemalloc.start()
        t0 = time.perf_counter()
        cur_before, _ = tracemalloc.get_traced_memory()
        for it in range(iterations):
            _one_cycle(it + 10)
        gc.collect()
        cur_after, peak_traced = tracemalloc.get_traced_memory()
        wall_ms = (time.perf_counter() - t0) * 1000.0
        tracemalloc.stop()

    delta_kb = max(0.0, (cur_after - cur_before) / 1024.0)
    kb_per_iter = delta_kb / float(iterations)
    return {
        "stage": "memory_leak_15iter",
        "status": "pass",
        "wall_ms": round(wall_ms, 2),
        "cpu_ms": round(_get_cpu_ms(), 2),
        "peak_rss_mb": round(_get_peak_rss_mb(), 2),
        "details": f"iters={iterations}, net_delta={delta_kb:.1f}KB ({kb_per_iter:.2f}KB/iter), traced_peak={peak_traced/1024.0:.1f}KB",
        "metrics": {
            "iterations": iterations,
            "net_heap_delta_kb": round(delta_kb, 2),
            "kb_per_iter": round(kb_per_iter, 2),
            "traced_peak_kb": round(peak_traced / 1024.0, 2),
        },
    }


STAGE_DISPATCH = {
    "startup_import": _stage_startup_import,
    "readability_spellcheck": _stage_readability_spellcheck,
    "knowledge_graph": _stage_knowledge_graph,
    "multi_format_export": _stage_multi_format_export,
    "data_studio_biostats": _stage_data_studio_biostats,
    "bib_disambiguation": _stage_bib_disambiguation,
    "memory_leak_15iter": _stage_memory_leak_15iter,
}


def _resolve_denet_binary(requested: Optional[str]) -> Optional[str]:
    if requested:
        if os.path.isfile(requested) and os.access(requested, os.X_OK):
            return requested
        found = shutil.which(requested)
        if found:
            return found
        return None
    return shutil.which("denet")


def _run_stage_subprocess(
    stage: str,
    *,
    quick: bool,
    thesis_dir: Optional[str],
    denet_bin: Optional[str],
) -> Dict[str, Any]:
    cmd = [sys.executable, os.path.abspath(__file__), "--_run-stage", stage]
    if quick:
        cmd.append("--quick")
    if thesis_dir:
        cmd.extend(["--thesis-dir", thesis_dir])

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["QT_QPA_PLATFORM"] = "offscreen"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = REPO_ROOT if not existing_pp else f"{REPO_ROOT}{os.pathsep}{existing_pp}"

    collector = "stdlib_resource"
    denet_rss_mb: Optional[float] = None

    if denet_bin:
        # Stream process-tree samples from `denet run` into a temp JSONL and take peak RSS
        with tempfile.NamedTemporaryFile(suffix=".jsonl", delete=False) as tf:
            denet_log = tf.name
        try:
            dcmd = [denet_bin, "run", "--out", denet_log, "--", *cmd]
            t0 = time.perf_counter()
            proc = subprocess.run(dcmd, capture_output=True, text=True, env=env, timeout=180, check=False)
            outer_wall_ms = (time.perf_counter() - t0) * 1000.0
            if proc.returncode == 0 and proc.stdout.strip():
                collector = "denet"
                try:
                    samples = [
                        json.loads(ln)
                        for ln in pathlib.Path(denet_log).read_text(encoding="utf-8", errors="ignore").splitlines()
                        if ln.strip().startswith("{")
                    ]
                    rss_vals = []
                    for s in samples:
                        for k in ("rss_mb", "mem_rss_mb", "peak_rss_mb"):
                            if k in s and isinstance(s[k], (int, float)):
                                rss_vals.append(float(s[k]))
                        for k in ("rss_kb", "mem_rss_kb"):
                            if k in s and isinstance(s[k], (int, float)):
                                rss_vals.append(float(s[k]) / 1024.0)
                    if rss_vals:
                        denet_rss_mb = max(rss_vals)
                except Exception:
                    pass
                payload = _extract_last_json_line(proc.stdout)
                if payload is not None:
                    payload["collector"] = collector
                    if denet_rss_mb is not None:
                        payload["peak_rss_mb"] = round(max(float(payload.get("peak_rss_mb", 0.0)), denet_rss_mb), 2)
                    payload["outer_wall_ms"] = round(outer_wall_ms, 2)
                    return payload
        except Exception:
            pass
        finally:
            try:
                os.unlink(denet_log)
            except OSError:
                pass

    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180, check=False)
    outer_wall_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0:
        return {
            "stage": stage,
            "status": "fail",
            "collector": "stdlib_resource",
            "wall_ms": round(outer_wall_ms, 2),
            "cpu_ms": 0.0,
            "peak_rss_mb": 0.0,
            "details": (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip().splitlines()[-1][:160],
        }
    payload = _extract_last_json_line(proc.stdout)
    if payload is None:
        return {
            "stage": stage,
            "status": "fail",
            "collector": "stdlib_resource",
            "wall_ms": round(outer_wall_ms, 2),
            "cpu_ms": 0.0,
            "peak_rss_mb": 0.0,
            "details": "No JSON telemetry returned by stage subprocess",
        }
    payload["collector"] = "stdlib_resource"
    payload["outer_wall_ms"] = round(outer_wall_ms, 2)
    return payload


def _extract_last_json_line(stdout_text: str) -> Optional[Dict[str, Any]]:
    for line in reversed(stdout_text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                obj = json.loads(stripped)
                if isinstance(obj, dict) and "stage" in obj:
                    return obj
            except json.JSONDecodeError:
                continue
    return None


def format_markdown_summary(report: Dict[str, Any]) -> str:
    """Format a GitHub-Flavored Markdown benchmark summary table."""
    lines = [
        f"**Collector:** `{report['collector']}` | "
        f"**Mode:** `{'quick' if report['quick'] else 'full'}` | "
        f"**Python:** `{report['python_version']}` | "
        f"**Platform:** `{report['platform']}`",
        "",
        "| Benchmark Stage | Status | Wall (ms) | CPU (ms) | Peak RSS (MiB) | Telemetry Details |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for row in report["benchmarks"]:
        icon = "PASS" if row.get("status") == "pass" else "FAIL"
        details = str(row.get("details", "")).replace("|", "/")
        lines.append(
            f"| `{row['stage']}` | **{icon}** | {row.get('wall_ms', 0.0):.2f} | "
            f"{row.get('cpu_ms', 0.0):.2f} | {row.get('peak_rss_mb', 0.0):.2f} | {details} |"
        )
    summary = report["summary"]
    lines.extend(
        [
            "",
            f"**Total Wall:** `{summary['total_wall_ms']:.2f} ms` | "
            f"**Max Peak RSS:** `{summary['max_peak_rss_mb']:.2f} MiB` | "
            f"**Passed:** `{summary['passed']}/{summary['total']}`",
        ]
    )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Multi-Writer Computational Performance & Memory Benchmark Telemetry CLI"
    )
    parser.add_argument("--denet-bin", default=None, help="Optional path to denet binary (auto-detected if on PATH)")
    parser.add_argument("--thesis-dir", default=None, help="Optional real LaTeX thesis directory/file for corpus benchmarks")
    parser.add_argument("--quick", action="store_true", help="Run compact CI-fast benchmark sizing")
    parser.add_argument("--out-json", default=None, help="Optional output path for full JSON telemetry report")
    parser.add_argument("--markdown-summary", action="store_true", help="Print a Markdown telemetry table to stdout")
    parser.add_argument("--_run-stage", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args._run_stage:
        fn = STAGE_DISPATCH.get(args._run_stage)
        if fn is None:
            sys.stderr.write(f"Unknown benchmark stage: {args._run_stage}\n")
            return 2
        result = fn(quick=args.quick, thesis_dir=args.thesis_dir)
        print(json.dumps(result))
        return 0 if result.get("status") == "pass" else 1

    denet_bin = _resolve_denet_binary(args.denet_bin)
    benchmarks: List[Dict[str, Any]] = []
    for stage in STAGES:
        benchmarks.append(
            _run_stage_subprocess(
                stage,
                quick=args.quick,
                thesis_dir=args.thesis_dir,
                denet_bin=denet_bin,
            )
        )

    passed = sum(1 for b in benchmarks if b.get("status") == "pass")
    collectors_used = sorted({str(b.get("collector", "stdlib_resource")) for b in benchmarks})
    report: Dict[str, Any] = {
        "schema_version": 1,
        "timestamp_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "collector": "+".join(collectors_used),
        "denet_bin": denet_bin,
        "quick": bool(args.quick),
        "benchmarks": benchmarks,
        "summary": {
            "total": len(benchmarks),
            "passed": passed,
            "failed": len(benchmarks) - passed,
            "total_wall_ms": round(sum(float(b.get("wall_ms", 0.0)) for b in benchmarks), 2),
            "max_peak_rss_mb": round(max((float(b.get("peak_rss_mb", 0.0)) for b in benchmarks), default=0.0), 2),
        },
    }

    if args.out_json:
        out_p = pathlib.Path(args.out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.markdown_summary or not args.out_json:
        print(format_markdown_summary(report))

    return 0 if passed == len(benchmarks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
