"""
Red-Team Round 3 — Web Studio Security, ReDoS, SVG Overflow & PUA Leak Regression Suite
=======================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of all 3 Round 3 Web Studio breaks:

  - CRITICAL #3: Remaining JS ReDoS across CriticMarkup parsers/transformers
                 (`parseCriticMarkupChanges`, `acceptAllTrackChangesText`,
                 `rejectAllTrackChangesText`, `buildWordRunsXml`,
                 `buildWaveLOdtInlineXml`), quadratic LaTeX heading regexes in
                 `convertLatexLinksToMarkdown`, and `subfigRegex` / figure / table
                 environment regexes in `renderLatexPreviewHtml`.
  - HIGH #8:     `fmtSvgNum(1e307)` Infinity overflow in SVG Annotator
                 (`fmtSvgNum`, `buildAnnotatedSvgXml`, `sanitizeBaseSvgForEmbedding`).
  - MEDIUM #13:  PUA sentinel leak (`\uE000MW..._0\uE001`) into link `title="..."`
                 and `<a>` label HTML across Markdown, DOCX, and LaTeX previews
                 while safely rendering inline math inside `<a>` labels with zero
                 attribute-quote breakout or XSS.

Also certifies `audit_assembled_html()` == 0 violations, `node --check` PASS on both
inline `<script>` blocks, zero CDN/eval/premature-script-close/forbidden-accession
literals, and 100% PASS across all 85 built-in `#test-suite` checks (#1-#85).
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.build_web_studio import assemble_web_studio, audit_assembled_html  # noqa: E402


def _find_node_binary() -> str | None:
    node = shutil.which("node")
    if node:
        return node
    nvm_dir = Path.home() / ".nvm" / "versions" / "node"
    if nvm_dir.is_dir():
        candidates = sorted(nvm_dir.glob("*/bin/node"), reverse=True)
        if candidates:
            return str(candidates[0])
    return None


def _extract_inline_scripts(html_text: str) -> List[str]:
    scripts: List[str] = []
    for m in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</script\b[^>]*>", html_text, re.IGNORECASE):
        attrs = m.group("attrs") or ""
        if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE):
            continue
        body = m.group("body") or ""
        if body.strip():
            scripts.append(body)
    return scripts


def _run_node_probe(assembled_html: str, probe_body_js: str, extra_fixture: dict | None = None, timeout_s: int = 30) -> dict:
    node_bin = _find_node_binary()
    if not node_bin:
        raise unittest.SkipTest("Node.js is not installed")

    harness = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');

const html = fs.readFileSync(process.argv[1], 'utf8');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  .filter(m => !/\bsrc\s*=/i.test(m[0].slice(0, m[0].indexOf('>'))))
  .map(m => m[1])
  .filter(s => s.trim().length > 0);

if (scripts.length < 2) {
  throw new Error('Expected at least 2 inline <script> blocks, got ' + scripts.length);
}

const store = {};
const elements = {};
function makeEl(id, tag = 'div', extra = {}) {
  if (id && elements[id]) return elements[id];
  const classSet = new Set(extra.classes || []);
  const el = {
    id: id || '',
    tagName: String(tag || 'div').toUpperCase(),
    value: extra.value !== undefined ? extra.value : '',
    textContent: extra.textContent !== undefined ? extra.textContent : '',
    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
    checked: false,
    disabled: false,
    className: (extra.classes || []).join(' '),
    style: { setProperty() {} },
    dataset: {},
    files: [],
    attrs: Object.assign({}, extra.attrs || {}),
    children: [],
    classList: {
      add(...a) { a.forEach(x => classSet.add(x)); },
      remove(...a) { a.forEach(x => classSet.delete(x)); },
      toggle(x, f) {
        if (f === undefined) {
          if (classSet.has(x)) { classSet.delete(x); return false; }
          classSet.add(x); return true;
        }
        if (f) classSet.add(x); else classSet.delete(x);
        return Boolean(f);
      },
      contains(x) { return classSet.has(x); },
    },
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'content') this.content = String(v); },
    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener() {},
    removeEventListener() {},
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
    remove() { if (this.parentNode) this.parentNode.removeChild(this); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    focus() {},
    select() {},
    click() {},
    blur() {},
    closest() { return null; },
    selectionStart: 0,
    selectionEnd: 0,
  };
  if (el.attrs.content !== undefined) el.content = el.attrs.content;
  if (id) elements[id] = el;
  return el;
}

const listeners = {};
const doc = {
  documentElement: makeEl('__html__', 'html'),
  body: makeEl('__body__', 'body'),
  head: makeEl('__head__', 'head'),
  getElementById(id) { return makeEl(id); },
  querySelector() { return null; },
  querySelectorAll() { return []; },
  createElement(tag) { return makeEl('', tag); },
  addEventListener(evt, fn) { (listeners[evt] = listeners[evt] || []).push(fn); },
  removeEventListener() {},
  execCommand() { return true; },
};

const ctx = {
  window: null,
  self: null,
  globalThis: null,
  document: doc,
  navigator: {
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
    platform: 'Linux x86_64',
    language: 'en-US',
    maxTouchPoints: 0,
    clipboard: { writeText: async () => {} },
    serviceWorker: { register: () => Promise.resolve() },
  },
  location: { protocol: 'https:', hostname: 'example.github.io', href: 'https://example.github.io/Multi-Writer/', origin: 'https://example.github.io' },
  localStorage: {
    getItem: k => Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null,
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; },
    key: i => Object.keys(store)[i] ?? null,
    get length() { return Object.keys(store).length; },
  },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {}, clear() {} },
  crypto: crypto.webcrypto,
  performance: { now: () => performance.now() },
  TextEncoder, TextDecoder, URL, URLSearchParams, Blob, Uint8Array, Uint32Array, DataView, ArrayBuffer,
  btoa: s => Buffer.from(s, 'binary').toString('base64'),
  atob: s => Buffer.from(s, 'base64').toString('binary'),
  console, setTimeout: (fn) => { fn(); return 1; }, clearTimeout() {}, setInterval: () => 0, clearInterval() {},
  requestAnimationFrame: fn => fn(),
  addEventListener(evt, fn) { (listeners['win:' + evt] = listeners['win:' + evt] || []).push(fn); },
  removeEventListener() {},
  matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
  innerWidth: 1440, innerHeight: 900,
  Promise, JSON, Math, Date, RegExp, Map, Set, Object, Array, String, Number, Boolean, Error, TypeError,
  encodeURIComponent, decodeURIComponent, parseInt, parseFloat, isNaN, isFinite,
  showStudioToast: () => {},
};
ctx.window = ctx;
ctx.self = ctx;
ctx.globalThis = ctx;
vm.createContext(ctx);

for (let i = 0; i < scripts.length; i++) {
  vm.runInContext(scripts[i], ctx, { filename: `inline_${i}.js`, timeout: 5000 });
}

function runTimed(label, fnSource) {
  const t0 = performance.now();
  const out = vm.runInContext(fnSource, ctx, { filename: `rt3_${label}.js`, timeout: 1000 });
  const elapsedMs = performance.now() - t0;
  return { out, elapsedMs };
}

""" + probe_body_js

    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf_html, \
         tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as tf_fix:
        tf_html.write(assembled_html)
        tf_fix.write(json.dumps(extra_fixture or {}))
        tmp_html = tf_html.name
        tmp_fix = tf_fix.name
    try:
        proc = subprocess.run(
            [node_bin, "-e", harness, tmp_html, tmp_fix],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        if proc.returncode != 0:
            raise AssertionError(f"Node VM probe failed (rc={proc.returncode}):\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        return json.loads(lines[-1])
    finally:
        for p in (tmp_html, tmp_fix):
            if os.path.exists(p):
                os.unlink(p)


class TestRt3SecurityWebStudio(unittest.TestCase):
    """Comprehensive Round 3 Web Studio ReDoS, SVG Infinity overflow, and PUA sentinel leak verification."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.assembled_html = assemble_web_studio()
        cls.inline_scripts = _extract_inline_scripts(cls.assembled_html)

    def test_01_assembly_audit_node_syntax_and_static_invariants(self) -> None:
        violations = audit_assembled_html(self.assembled_html)
        self.assertEqual(violations, [], f"audit_assembled_html() reported violations: {violations}")
        self.assertEqual(len(self.inline_scripts), 2, "Expected exactly 2 inline <script> blocks")

        node_bin = _find_node_binary()
        if not node_bin:
            self.skipTest("Node.js not installed")

        for idx, body in enumerate(self.inline_scripts):
            with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
                tf.write(body)
                tmp_js = tf.name
            try:
                proc = subprocess.run([node_bin, "--check", tmp_js], capture_output=True, text=True, timeout=15)
                self.assertEqual(proc.returncode, 0, f"node --check failed on inline script #{idx}:\n{proc.stderr}")
            finally:
                if os.path.exists(tmp_js):
                    os.unlink(tmp_js)

        # Zero unsplit forbidden clinical accession prefixes across Round 3 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_l_links.js",
            "tests/test_rt3_security_web.py",
        ]
        for rel in owned_files:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

        # Zero premature HTML5 script-close tokens inside modular JS file
        wave_l_txt = (REPO_ROOT / "web_studio/src/wave_l_links.js").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"</script(?=[\s/>])", wave_l_txt, re.IGNORECASE),
            "Premature script-close token in web_studio/src/wave_l_links.js",
        )

    def test_02_critical_3_criticmarkup_redos_linear_and_semantics_preserved(self) -> None:
        probe = r"""
const cases = [
  ['parse_ins_50k', 'parseCriticMarkupChanges("{++".repeat(50000)).changes.length'],
  ['parse_del_50k', 'parseCriticMarkupChanges("{--".repeat(50000)).changes.length'],
  ['parse_sub_30k', 'parseCriticMarkupChanges("{~~a~>".repeat(30000)).changes.length'],
  ['parse_sub_end_30k', 'parseCriticMarkupChanges("{~~a~~}".repeat(30000) + "~>").changes.length'],
  ['parse_com_50k', 'parseCriticMarkupChanges("{>>".repeat(50000)).comments.length'],
  ['accept_ins_50k', 'acceptAllTrackChangesText("{++".repeat(50000), true).length'],
  ['accept_sub_30k', 'acceptAllTrackChangesText("{~~a~>".repeat(30000), true).length'],
  ['accept_com_50k', 'acceptAllTrackChangesText("{>>".repeat(50000), true).length'],
  ['reject_ins_50k', 'rejectAllTrackChangesText("{++".repeat(50000), true).length'],
  ['reject_sub_30k', 'rejectAllTrackChangesText("{~~a~>".repeat(30000), true).length'],
  ['reject_com_50k', 'rejectAllTrackChangesText("{>>".repeat(50000), true).length'],
  ['docx_runs_ins_50k', 'buildWordRunsXml("{++".repeat(50000)).length'],
  ['docx_runs_sub_30k', 'buildWordRunsXml("{~~a~>".repeat(30000)).length'],
  ['odt_inline_ins_50k', 'buildWaveLOdtInlineXml("{++".repeat(50000), "2026-01-01T00:00:00Z").length'],
  ['odt_inline_sub_30k', 'buildWaveLOdtInlineXml("{~~a~>".repeat(30000), "2026-01-01T00:00:00Z").length'],
];

const timings = {};
for (const [name, code] of cases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

// Verify exact functional semantics on real CriticMarkup sample
const sample = "Start {++added++} {--removed--} {~~old~>new~~} {>>Dr. Lin: verify<<} end.";
const parsed = ctx.parseCriticMarkupChanges(sample);
const accKeep = ctx.acceptAllTrackChangesText(sample, false);
const accStrip = ctx.acceptAllTrackChangesText(sample, true);
const rejKeep = ctx.rejectAllTrackChangesText(sample, false);
const rejStrip = ctx.rejectAllTrackChangesText(sample, true);
const accOne = ctx.acceptSingleTrackChangeText(sample, 2);
const rejOne = ctx.rejectSingleTrackChangeText(sample, 2);
const resCom = ctx.resolveMarginCommentText(sample, 0);

const semanticsOk =
  parsed.changes.length === 3 &&
  parsed.changes[0].type === 'ins' && parsed.changes[0].newText === 'added' &&
  parsed.changes[1].type === 'del' && parsed.changes[1].oldText === 'removed' &&
  parsed.changes[2].type === 'sub' && parsed.changes[2].oldText === 'old' && parsed.changes[2].newText === 'new' &&
  parsed.comments.length === 1 && parsed.comments[0].author === 'Dr. Lin' && parsed.comments[0].text === 'verify' &&
  sample.slice(parsed.changes[0].start, parsed.changes[0].end) === '{++added++}' &&
  sample.slice(parsed.changes[2].start, parsed.changes[2].end) === '{~~old~>new~~}' &&
  sample.slice(parsed.comments[0].start, parsed.comments[0].end) === '{>>Dr. Lin: verify<<}' &&
  accKeep === "Start added  new {>>Dr. Lin: verify<<} end." &&
  accStrip === "Start added  new  end." &&
  rejKeep === "Start  removed old {>>Dr. Lin: verify<<} end." &&
  rejStrip === "Start  removed old  end." &&
  accOne.includes(" new ") && accOne.includes("{++added++}") &&
  rejOne.includes(" old ") && rejOne.includes("{--removed--}") &&
  !resCom.includes("Dr. Lin");

console.log(JSON.stringify({ timings, semanticsOk }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        timings = res["timings"]
        for name, ms in timings.items():
            self.assertLess(ms, 500.0, f"CriticMarkup ReDoS on {name}: {ms} ms (>= 500 ms)")
        for key in (
            "parse_ins_50k", "parse_del_50k", "parse_sub_30k", "parse_com_50k",
            "accept_ins_50k", "accept_sub_30k", "accept_com_50k",
            "reject_ins_50k", "reject_sub_30k", "reject_com_50k",
        ):
            self.assertLess(timings[key], 500.0, f"Expected {key} < 500 ms, got {timings[key]} ms")
        self.assertTrue(res["semanticsOk"], "CriticMarkup functional semantics regressed")

    def test_03_critical_3_latex_headings_and_subfigures_redos_linear_and_correct(self) -> None:
        probe = r"""
const cases = [
  ['conv_sec_30k', 'convertLatexLinksToMarkdown("\\\\section{a}" + "\\\\section{".repeat(30000)).length'],
  ['conv_subsec_30k', 'convertLatexLinksToMarkdown("\\\\subsection{a}" + "\\\\subsection{".repeat(30000)).length'],
  ['conv_subsubsec_30k', 'convertLatexLinksToMarkdown("\\\\subsubsection{a}" + "\\\\subsubsection{".repeat(30000)).length'],
  ['conv_chap_30k', 'convertLatexLinksToMarkdown("\\\\chapter{a}" + "\\\\chapter{".repeat(30000)).length'],
  ['conv_lst_10k', 'convertLatexLinksToMarkdown("\\\\begin{lstlisting}".repeat(10000) + "\\\\end{verbatim}").length'],
  ['subfig_5k', 'renderLatexPreviewHtml("\\\\begin{figure}" + "\\\\begin{subfigure}{0.5}".repeat(5000) + "\\\\end{figure}").length'],
  ['subfig_5k_star', 'renderLatexPreviewHtml("\\\\begin{figure}" + "\\\\begin{subfigure}{0.5}".repeat(5000) + "\\\\end{subfigure*}\\\\end{figure}").length'],
  ['fig_caption_5k', 'renderLatexPreviewHtml("\\\\begin{figure}" + "\\\\caption{".repeat(5000) + "\\\\end{figure}").length'],
  ['table_tab_5k', 'renderLatexPreviewHtml("\\\\begin{table}" + "\\\\begin{tabular}{cc}".repeat(5000) + "\\\\end{table}").length'],
];

const timings = {};
for (const [name, code] of cases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

// Verify normal LaTeX heading conversion and composite subfigure rendering still work cleanly
const mdConv = ctx.convertLatexLinksToMarkdown(
  "\\chapter{Overview}\\label{ch_1}\n\\section*{Intro}\n\\subsection{Methods}\\label{sec_m}\n\\subsubsection{QC}\n\\begin{verbatim}\n\\section{KeepVerbatim}\n\\end{verbatim}"
);
const convOk =
  mdConv.includes("# Overview {#ch_1}") &&
  mdConv.includes("# Intro") &&
  mdConv.includes("## Methods {#sec_m}") &&
  mdConv.includes("### QC") &&
  mdConv.includes("\\section{KeepVerbatim}");

const subfigHtml = ctx.renderLatexPreviewHtml(
  "\\begin{document}\n" +
  "\\begin{figure}[htbp]\n" +
  "  \\begin{subfigure}[b]{0.48\\linewidth}\\includegraphics{left.png}\\caption{Left Panel}\\label{fig:left}\\end{subfigure}\n" +
  "  \\begin{subfigure*}{0.48\\linewidth}\\includegraphics{right.png}\\caption{Right Panel}\\label{fig:right}\\end{subfigure*}\n" +
  "  \\caption{Composite Figure}\\label{fig:comp}\n" +
  "\\end{figure}\n" +
  "\\end{document}"
);
const subfigOk =
  subfigHtml.includes("latex-subfigure-grid") &&
  subfigHtml.includes("left.png") &&
  subfigHtml.includes("right.png") &&
  subfigHtml.includes("Left Panel") &&
  subfigHtml.includes("Right Panel") &&
  subfigHtml.includes("Composite Figure") &&
  subfigHtml.includes("fig:comp") &&
  !subfigHtml.includes("\uE000") && !subfigHtml.includes("\uE001");

console.log(JSON.stringify({ timings, convOk, subfigOk }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        timings = res["timings"]
        for name, ms in timings.items():
            self.assertLess(ms, 500.0, f"LaTeX ReDoS on {name}: {ms} ms (>= 500 ms)")
        for key in ("conv_sec_30k", "conv_subsec_30k", "conv_subsubsec_30k", "conv_chap_30k", "conv_lst_10k"):
            self.assertLess(timings[key], 500.0, f"Expected {key} < 500 ms, got {timings[key]} ms")
        for key in ("subfig_5k", "subfig_5k_star", "fig_caption_5k", "table_tab_5k"):
            self.assertLess(timings[key], 500.0, f"Expected {key} < 500 ms, got {timings[key]} ms")
        self.assertTrue(res["convOk"], "convertLatexLinksToMarkdown heading/verbatim preservation regressed")
        self.assertTrue(res["subfigOk"], "renderLatexPreviewHtml subfigure rendering regressed")

    def test_04_high_8_fmt_svg_num_infinity_overflow_defeated(self) -> None:
        probe = r"""
const unitChecks = {
  pos_1e307: ctx.fmtSvgNum(1e307, 720) === '720',
  neg_1e307: ctx.fmtSvgNum(-1e307, 440) === '440',
  max_val: ctx.fmtSvgNum(Number.MAX_VALUE, 100) === '100',
  neg_max_val: ctx.fmtSvgNum(-Number.MAX_VALUE, 100) === '100',
  gt_1e7: ctx.fmtSvgNum(1e7 + 1, 50) === '50',
  lt_neg_1e7: ctx.fmtSvgNum(-(1e7 + 1), 50) === '50',
  pos_inf: ctx.fmtSvgNum(Infinity, 10) === '10',
  neg_inf: ctx.fmtSvgNum(-Infinity, 10) === '10',
  nan_val: ctx.fmtSvgNum(NaN, 10) === '10',
  bad_fallback: ctx.fmtSvgNum(1e307, 1e307) === '0',
  boundary_pos: ctx.fmtSvgNum(1e7, 0) === '10000000',
  boundary_neg: ctx.fmtSvgNum(-1e7, 0) === '-10000000',
  normal_round: ctx.fmtSvgNum(12.3456, 0) === '12.346',
};

const extremeState = {
  sourceKind: 'custom',
  width: 1e307,
  height: -1e307,
  baseSvg: '<rect x="0" y="0" width="100" height="80" fill="#ffffff"/>',
  annotations: [
    { type: 'arrow', x1: 1e307, y1: -1e307, x2: Number.MAX_VALUE, y2: 1e307, strokeWidth: 1e307, color: '#d97706', label: 'A' },
    { type: 'text', x: 1e307, y: 1e307, fontSize: 1e307, color: '#1d4ed8', text: 'T' },
    { type: 'badge', x: 1e307, y: -1e307, rx: 1e307, letter: 'B', color: '#0f172a' },
    { type: 'box', x: 1e307, y: 1e307, width: 1e307, height: 1e307, rx: 1e307, strokeWidth: 1e307, color: '#d97706', label: 'ROI' },
    { type: 'stencil', stencil: 'dna_helix', x: 1e307, y: -1e307, scale: 1e307, color: '#0072B2', label: 'Helix' },
    { type: 'stencil', stencil: 'chromosome', x: 1e307, y: 1e307, scale: 1e307, color: '#7c3aed', label: 'Chr' },
    { type: 'stencil', stencil: 'cell', x: 1e307, y: 1e307, scale: 1e307, color: '#0f766e', label: 'Cell' },
    { type: 'stencil', stencil: 'pipeline_node', x: 1e307, y: 1e307, scale: 1e307, color: '#2563eb', label: 'Node' },
  ],
};

const xml = ctx.buildAnnotatedSvgXml(extremeState);
const embedded = ctx.sanitizeBaseSvgForEmbedding('<svg viewBox="0 0 1e307 1e307"><rect width="10" height="10"/></svg>', 1e307, 1e307);

console.log(JSON.stringify({
  unitChecks,
  hasInfinity: xml.includes('Infinity'),
  hasNaN: /\bNaN\b/.test(xml),
  hasSciOverflow: /e\+\d+/i.test(xml),
  hasFallbackViewBox: xml.includes('viewBox="0 0 720 440"'),
  embeddedSafe: embedded.width === 720 && embedded.height === 440 && !embedded.innerXml.includes('Infinity'),
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        for name, ok in res["unitChecks"].items():
            self.assertTrue(ok, f"fmtSvgNum unit check failed: {name}")
        self.assertFalse(res["hasInfinity"], "buildAnnotatedSvgXml emitted literal Infinity!")
        self.assertFalse(res["hasNaN"], "buildAnnotatedSvgXml emitted literal NaN!")
        self.assertFalse(res["hasSciOverflow"], "buildAnnotatedSvgXml emitted overflow scientific notation!")
        self.assertTrue(res["hasFallbackViewBox"], "buildAnnotatedSvgXml did not fall back to viewBox='0 0 720 440'")
        self.assertTrue(res["embeddedSafe"], "sanitizeBaseSvgForEmbedding overflow guard failed")

    def test_05_medium_13_pua_sentinel_leak_defeated_and_inline_math_safe_in_links(self) -> None:
        probe = r"""
function findSecurityOrPuaViolations(htmlOut, tag) {
  const issues = [];
  if (htmlOut.includes('\uE000') || htmlOut.includes('\uE001')) {
    issues.push(`${tag}: leaked raw PUA sentinel`);
  }
  for (const attrM of htmlOut.matchAll(/\b(?:title|href|data-width|id)="([^"]*)"/gi)) {
    const val = attrM[1];
    if (val.includes('<span') || val.includes('<ins') || val.includes('<del') || val.includes('<a ') || val.includes('<div') || val.includes('\uE000') || val.includes('\uE001')) {
      issues.push(`${tag}: HTML/PUA leaked in attribute ${attrM[0]}`);
    }
  }
  for (const tagM of htmlOut.matchAll(/<[A-Za-z][^>]*>/g)) {
    const t = tagM[0];
    if (/\bon(?:mouseover|load|error|focus)\s*=/i.test(t)) {
      issues.push(`${tag}: injected event attribute in ${t}`);
    }
    if (/\bonclick\s*=\s*"[^"]*alert/i.test(t)) {
      issues.push(`${tag}: injected onclick alert in ${t}`);
    }
  }
  return issues;
}

const failures = [];

// 1. Markdown cases
const mdTitleMath = ctx.renderMarkdownPreviewHtml("[click](https://example.org 'a $x$')");
failures.push(...findSecurityOrPuaViolations(mdTitleMath, 'md_title_math'));
if (!mdTitleMath.includes('href="https://example.org"') || !mdTitleMath.includes('title="a"')) {
  failures.push('md_title_math: unexpected link/title output: ' + mdTitleMath);
}

const mdTitleCritic = ctx.renderMarkdownPreviewHtml("[click](https://example.org 'a {++x++}')");
failures.push(...findSecurityOrPuaViolations(mdTitleCritic, 'md_title_critic'));
if (!mdTitleCritic.includes('href="https://example.org"')) {
  failures.push('md_title_critic: missing href');
}

const mdLabelMath = ctx.renderMarkdownPreviewHtml("[click $x$](https://example.org)");
failures.push(...findSecurityOrPuaViolations(mdLabelMath, 'md_label_math'));
if (!mdLabelMath.includes('href="https://example.org"') || !mdLabelMath.includes('class="math-inline"') || !mdLabelMath.includes('>click <span class="math-inline">')) {
  failures.push('md_label_math: inline math did not render safely inside <a>: ' + mdLabelMath);
}

const mdHostileBoth = ctx.renderMarkdownPreviewHtml("[click $x\" onmouseover=\"alert(1)$](https://example.org 'a $y\" onclick=\"alert(2)$')");
failures.push(...findSecurityOrPuaViolations(mdHostileBoth, 'md_hostile_both'));
if (!mdHostileBoth.includes('href="https://example.org"') || !mdHostileBoth.includes('title="a"')) {
  failures.push('md_hostile_both: unexpected output: ' + mdHostileBoth);
}

const mdBlockInLabel = ctx.renderMarkdownPreviewHtml("[click $$x$$](https://example.org)");
failures.push(...findSecurityOrPuaViolations(mdBlockInLabel, 'md_block_in_label'));
if (mdBlockInLabel.includes('<div class="math-block"')) {
  failures.push('md_block_in_label: block-level <div> leaked inside <a>');
}

const mdBlockedMath = ctx.renderMarkdownPreviewHtml("[click $x$](javascript:alert(1))");
failures.push(...findSecurityOrPuaViolations(mdBlockedMath, 'md_blocked_math'));
if (!mdBlockedMath.includes('data-blocked-link="true"') || !mdBlockedMath.includes('class="math-inline"')) {
  failures.push('md_blocked_math: blocked link with math label failed');
}

const mdRashiMath = ctx.renderMarkdownPreviewHtml('<span class="rashi-hebrew">$x$</span>');
failures.push(...findSecurityOrPuaViolations(mdRashiMath, 'md_rashi_math'));

// 2. DOCX cases
const dxTitleCritic = ctx.renderDocxPreviewHtml("[click](https://example.org 'a {++x++}')");
failures.push(...findSecurityOrPuaViolations(dxTitleCritic, 'dx_title_critic'));
if (!dxTitleCritic.includes('href="https://example.org"') || !dxTitleCritic.includes('title="a"')) {
  failures.push('dx_title_critic: unexpected output: ' + dxTitleCritic);
}

const dxTitleHostile = ctx.renderDocxPreviewHtml("[click](https://example.org 'a {++x\" onmouseover=\"alert(1)++}')");
failures.push(...findSecurityOrPuaViolations(dxTitleHostile, 'dx_title_hostile'));

const dxLabelCritic = ctx.renderDocxPreviewHtml("[click {++added++}](https://example.org)");
failures.push(...findSecurityOrPuaViolations(dxLabelCritic, 'dx_label_critic'));
if (!dxLabelCritic.includes('href="https://example.org"') || !dxLabelCritic.includes('class="tc-ins"')) {
  failures.push('dx_label_critic: CriticMarkup inside <a> label failed: ' + dxLabelCritic);
}

const dxLabelHostile = ctx.renderDocxPreviewHtml('[click {++x" onmouseover="alert(1)++}](https://example.org)');
failures.push(...findSecurityOrPuaViolations(dxLabelHostile, 'dx_label_hostile'));

// 3. LaTeX cases
const lxHrefMath = ctx.renderLatexPreviewHtml('\\begin{document}\\href{https://example.org}{click $x$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxHrefMath, 'lx_href_math'));
if (!lxHrefMath.includes('href="https://example.org"') || !lxHrefMath.includes('>click <span class="math-inline">')) {
  failures.push('lx_href_math: inline math did not render safely inside \\href <a>: ' + lxHrefMath);
}

const lxHrefHostile = ctx.renderLatexPreviewHtml('\\begin{document}\\href{https://example.org}{click $x" onmouseover="alert(1)$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxHrefHostile, 'lx_href_hostile'));

const lxHyperrefMath = ctx.renderLatexPreviewHtml('\\begin{document}\\hyperref[sec_a]{see $E=mc^2$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxHyperrefMath, 'lx_hyperref_math'));
if (!lxHyperrefMath.includes('href="#sec_a"') || !lxHyperrefMath.includes('class="math-inline"')) {
  failures.push('lx_hyperref_math: failed: ' + lxHyperrefMath);
}

const lxHyperlinkMath = ctx.renderLatexPreviewHtml('\\begin{document}\\hyperlink{sec_a}{jump $\\alpha$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxHyperlinkMath, 'lx_hyperlink_math'));
if (!lxHyperlinkMath.includes('href="#sec_a"') || !lxHyperlinkMath.includes('class="math-inline"')) {
  failures.push('lx_hyperlink_math: failed: ' + lxHyperlinkMath);
}

const lxHypertargetMath = ctx.renderLatexPreviewHtml('\\begin{document}\\hypertarget{sec_a}{target $\\beta$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxHypertargetMath, 'lx_hypertarget_math'));
if (!lxHypertargetMath.includes('id="sec_a"') || !lxHypertargetMath.includes('class="math-inline"')) {
  failures.push('lx_hypertarget_math: failed: ' + lxHypertargetMath);
}

const lxBlockedMath = ctx.renderLatexPreviewHtml('\\begin{document}\\href{javascript:alert(1)}{bad $x$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxBlockedMath, 'lx_blocked_math'));
if (!lxBlockedMath.includes('data-blocked-link="true"') || !lxBlockedMath.includes('class="math-inline"')) {
  failures.push('lx_blocked_math: failed: ' + lxBlockedMath);
}

const lxRefMath = ctx.renderLatexPreviewHtml('\\begin{document}\\ref{$x$}\\end{document}');
failures.push(...findSecurityOrPuaViolations(lxRefMath, 'lx_ref_math'));
if (/MW\d+_/.test(lxRefMath)) {
  failures.push('lx_ref_math: leaked internal sentinel ID in \\ref output: ' + lxRefMath);
}

console.log(JSON.stringify({ failures }));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertEqual(res["failures"], [], "PUA sentinel / link XSS failures:\n" + "\n".join(res["failures"]))

    def test_06_all_85_builtin_test_suite_checks_pass(self) -> None:
        node_bin = _find_node_binary()
        if not node_bin:
            self.skipTest("Node.js not installed")

        html_text = self.assembled_html
        textareas = {
            m.group(1): html_lib.unescape(m.group(2))
            for m in re.finditer(r'<textarea[^>]*id="([^"]+)"[^>]*>([\s\S]*?)</textarea>', html_text)
        }
        arch_match = re.search(r'<section[^>]*id="architecture"[^>]*>([\s\S]*?)</section>', html_text)
        arch_text = html_lib.unescape(re.sub(r"<[^>]+>", " ", arch_match.group(1))) if arch_match else ""
        meta_theme = re.search(r'<meta\s+name="theme-color"\s+content="([^"]+)"', html_text)
        meta_ios = re.search(r'<meta\s+name="apple-mobile-web-app-capable"\s+content="([^"]+)"', html_text)
        has_manifest = bool(re.search(r'<link\s+rel="manifest"', html_text))
        class_counts = {
            ".cork-card": len(re.findall(r'class="[^"]*\bcork-card\b[^"]*"', html_text)),
            ".ref-item": len(re.findall(r'class="[^"]*\bref-item\b[^"]*"', html_text)),
            ".matrix-cell": len(re.findall(r'class="[^"]*\bmatrix-cell\b[^"]*"', html_text)),
            ".tree-scene-item": len(re.findall(r'class="[^"]*\btree-scene-item\b[^"]*"', html_text)),
        }
        test_rows = {}
        for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', html_text):
            test_rows[int(m.group(1))] = html_lib.unescape(m.group(2).strip())

        self.assertEqual(len(test_rows), 86, f"Expected 86 built-in #test-suite checks, found {len(test_rows)}")

        fixture = {
            "textareas": textareas,
            "arch_text": arch_text,
            "meta_theme": meta_theme.group(1) if meta_theme else None,
            "meta_ios": meta_ios.group(1) if meta_ios else None,
            "has_manifest": has_manifest,
            "counts": class_counts,
            "test_ids": sorted(test_rows.keys()),
            "test_names": {str(k): v for k, v in test_rows.items()},
        }

        harness = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');

const html = fs.readFileSync(process.argv[1], 'utf8');
const fixture = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  .filter(m => !/\bsrc\s*=/i.test(m[0].slice(0, m[0].indexOf('>'))))
  .map(m => m[1])
  .filter(s => s.trim().length > 0);

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...cls) => cls.forEach(c => set.add(c)),
    remove: (...cls) => cls.forEach(c => set.delete(c)),
    contains: c => set.has(c),
    toggle: (c, force) => {
      if (force === undefined) {
        if (set.has(c)) { set.delete(c); return false; }
        set.add(c); return true;
      }
      if (force) set.add(c); else set.delete(c);
      return Boolean(force);
    },
  };
}

function makeEl(id, tag = 'div', extra = {}) {
  const el = {
    id,
    tagName: tag.toUpperCase(),
    value: extra.value !== undefined ? extra.value : '',
    textContent: extra.textContent !== undefined ? extra.textContent : '',
    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
    className: (extra.classes || []).join(' '),
    style: { setProperty() {} },
    disabled: false,
    selectionStart: 0,
    selectionEnd: 0,
    attrs: Object.assign({}, extra.attrs || {}),
    children: [],
    classList: makeClassList(extra.classes || []),
    setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'content') this.content = String(v); },
    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
    remove() { if (this.parentNode) this.parentNode.removeChild(this); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    click() {},
    blur() {},
    focus() {},
    closest() { return null; },
  };
  if (el.attrs.content !== undefined) el.content = el.attrs.content;
  return el;
}

const elements = {
  'btn-run-suite': makeEl('btn-run-suite', 'button'),
  'test-progress': makeEl('test-progress', 'div'),
  'test-summary-text': makeEl('test-summary-text', 'p'),
  'autosave-status': makeEl('autosave-status', 'span'),
  'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: fixture.textareas['live-markdown-input'] || '' }),
  'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
  'editor-stats': makeEl('editor-stats', 'span'),
  'live-latex-input': makeEl('live-latex-input', 'textarea', { value: fixture.textareas['live-latex-input'] || '' }),
  'live-latex-preview': makeEl('live-latex-preview', 'div'),
  'latex-stats': makeEl('latex-stats', 'span'),
  'live-docx-input': makeEl('live-docx-input', 'textarea', { value: fixture.textareas['live-docx-input'] || '' }),
  'live-docx-preview': makeEl('live-docx-preview', 'div'),
  'docx-stats': makeEl('docx-stats', 'span'),
  'scene-editor-text': makeEl('scene-editor-text', 'textarea', { value: fixture.textareas['scene-editor-text'] || '' }),
  'snow-step-input': makeEl('snow-step-input', 'textarea', { value: fixture.textareas['snow-step-input'] || '' }),
  'spreadsheet-table': makeEl('spreadsheet-table', 'table'),
  'spreadsheet-summary-label': makeEl('spreadsheet-summary-label', 'span'),
  'formula-bar-input': makeEl('formula-bar-input', 'input', { value: '=SUM(C1:C5)' }),
  'formula-result-pill': makeEl('formula-result-pill', 'span'),
  'dataset-select': makeEl('dataset-select', 'select', { value: 'financials' }),
  'chart-type-select': makeEl('chart-type-select', 'select', { value: 'bar' }),
  'chart-palette-select': makeEl('chart-palette-select', 'select', { value: 'tableau10' }),
  'tableau-plot-container': makeEl('tableau-plot-container', 'div'),
  'detected-os-label': makeEl('detected-os-label', 'span'),
  'smart-btn-icon': makeEl('smart-btn-icon', 'span'),
  'smart-btn-text': makeEl('smart-btn-text', 'span'),
  'smart-btn-sub': makeEl('smart-btn-sub', 'div'),
  'smart-download-btn': makeEl('smart-download-btn', 'a'),
  'terminal-cmd': makeEl('terminal-cmd', 'div'),
  'copy-terminal-btn': makeEl('copy-terminal-btn', 'button'),
  'mode-install-btn': makeEl('mode-install-btn', 'button'),
  'mode-uninstall-btn': makeEl('mode-uninstall-btn', 'button'),
  'architecture': makeEl('architecture', 'section', { textContent: fixture.arch_text }),
  'desktop-studio-preview': makeEl('desktop-studio-preview', 'div', { classes: ['studio-preview', 'is-minimalist'] }),
  'desktop-binder-panel': makeEl('desktop-binder-panel', 'aside'),
  'desktop-inspector-panel': makeEl('desktop-inspector-panel', 'aside', { classes: ['collapsed'] }),
  'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
  'studio-window-doc-title': makeEl('studio-window-doc-title', 'span'),
  'preview-ai-output': makeEl('preview-ai-output', 'div'),
  'insp-pane-ai': makeEl('insp-pane-ai', 'div', { classes: ['inspector-pane'] }),
  'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
  'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
  'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] }),
  'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] }),
};

for (const id of fixture.test_ids) {
  elements[`badge-${id}`] = makeEl(`badge-${id}`, 'span', { textContent: 'PENDING' });
}

const metaTheme = fixture.meta_theme ? makeEl('', 'meta', { attrs: { name: 'theme-color', content: fixture.meta_theme } }) : null;
const metaIos = fixture.meta_ios ? makeEl('', 'meta', { attrs: { name: 'apple-mobile-web-app-capable', content: fixture.meta_ios } }) : null;
const linkManifest = fixture.has_manifest ? makeEl('', 'link', { attrs: { rel: 'manifest', href: 'manifest.json' } }) : null;
const classNodes = {};
for (const [sel, cnt] of Object.entries(fixture.counts)) {
  classNodes[sel] = Array.from({ length: cnt }, (_, idx) => makeEl(`${sel}-${idx}`, 'div'));
}

const storageMap = new Map();
const listeners = {};
const doc = {
  documentElement: makeEl('html', 'html'),
  body: makeEl('body', 'body'),
  getElementById: id => elements[id] || null,
  createElement: tag => makeEl('', tag),
  querySelector: sel => {
    if (sel === 'meta[name="theme-color"]') return metaTheme;
    if (sel === 'meta[name="apple-mobile-web-app-capable"]') return metaIos;
    if (sel === 'link[rel="manifest"]') return linkManifest;
    if (sel === '.studio-tab-content.active') {
      return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
    }
    return null;
  },
  querySelectorAll: sel => {
    if (classNodes[sel]) return classNodes[sel];
    if (sel === 'link[rel="stylesheet"][href^="http"], script[src^="http"]') return [];
    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
    if (sel === '.inspector-pane') return [elements['insp-pane-ai']];
    return [];
  },
  addEventListener: (evt, fn) => { (listeners[evt] = listeners[evt] || []).push(fn); },
};

const sandbox = {
  console,
  setTimeout: fn => { fn(); return 1; },
  document: doc,
  localStorage: {
    getItem: k => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: k => storageMap.delete(k),
  },
  crypto: crypto.webcrypto,
  TextEncoder, TextDecoder, URL, Blob, Uint8Array, Uint32Array, DataView, ArrayBuffer,
  btoa: s => Buffer.from(s, 'binary').toString('base64'),
  atob: s => Buffer.from(s, 'base64').toString('binary'),
  navigator: {
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
    platform: 'Linux',
    maxTouchPoints: 0,
    serviceWorker: { register: () => Promise.resolve() },
  },
  performance: { now: () => Date.now() },
};
sandbox.window = sandbox;
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
sandbox.window.addEventListener = (evt, fn) => {
  (listeners['win:' + evt] = listeners['win:' + evt] || []).push(fn);
};

vm.createContext(sandbox);
for (let i = 0; i < scripts.length; i++) {
  vm.runInContext(scripts[i], sandbox, { filename: `suite_${i}.js`, timeout: 5000 });
}
(listeners['win:DOMContentLoaded'] || []).forEach(fn => fn());

sandbox.runTestSuite();

const failures = [];
let passed = 0;
for (const id of fixture.test_ids) {
  const badge = elements[`badge-${id}`];
  if (badge && badge.textContent.startsWith('PASS (')) {
    passed++;
  } else {
    failures.push(`#${id} ${fixture.test_names[String(id)]}: ${badge ? badge.textContent : 'MISSING'}`);
  }
}

console.log(JSON.stringify({
  total: fixture.test_ids.length,
  passed,
  failures,
  summary: elements['test-summary-text'].innerHTML,
}));
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf_html, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as tf_fix:
            tf_html.write(html_text)
            tf_fix.write(json.dumps(fixture))
            tmp_html = tf_html.name
            tmp_fix = tf_fix.name
        try:
            proc = subprocess.run(
                [node_bin, "-e", harness, tmp_html, tmp_fix],
                capture_output=True,
                text=True,
                timeout=45,
            )
            self.assertEqual(proc.returncode, 0, f"Built-in #test-suite runner crashed:\n{proc.stderr}\n{proc.stdout}")
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(data["failures"], [], "Built-in #test-suite failures:\n" + "\n".join(data["failures"]))
            self.assertEqual(data["passed"], 86)
            self.assertEqual(data["total"], 86)
        finally:
            for p in (tmp_html, tmp_fix):
                if os.path.exists(p):
                    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
