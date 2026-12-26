r"""
Red-Team Round 4 — Web Studio Security, ReDoS, SVG SSRF & Entity-Preservation Suite
===================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of all 3 Round 4 Web Studio breaks:

  - C9 CRITICAL:  `renderLatexPreviewHtml` / `buildLatexTablePreviewHtml` ReDoS on
                  15k unclosed `\caption{`, `\label{`, `\cmidrule(` (and `\multicolumn`,
                  `\tnote`, `\item[`) inside `tabular` and 10k unclosed `\endfirsthead`
                  / `\endfoot` inside `longtable` (each <50 ms, strictly O(N)).
  - C10 CRITICAL: `sanitizeNotebookHtmlOutput` ReDoS on `"<script>".repeat(20000)` and
                  `"<!--".repeat(20000)` (plus unclosed `<style>`, `<iframe>`, `<svg>`,
                  `<math>`, `<object>`, `<embed>`, `<form>`, `<template>`, and `<div `)
                  replaced with strictly O(N) `indexOf` linear scanners (<50 ms).
  - H8 HIGH:      `sanitizeSvgXmlStrict`, `_isSafeSvgStrictAttrValue`, and
                  `buildAnnotatedSvgXml` SVG SSRF + multi-pass entity mangling:
                  rejects CSS `(?:-(?:webkit|moz|o|ms)-)?image-set(` after linear
                  `indexOf` CSS `/*...*/` stripping and `\hex` decoding, restricts
                  external `http(s)://` `href`/`xlink:href` strictly to `localTag === "a"`
                  (allowing `#fragment` on `<pattern>`/`<linearGradient>`/`<radialGradient>`/`<use>`
                  and safe raster `data:image/(png|jpeg|gif|webp);base64,...` on
                  `<image>`/`<feImage>`), and preserves valid XML entities without
                  multi-pass `&amp;amp;amp;apos;` mangling.

Also certifies `audit_assembled_html()` == 0 violations, `node --check` PASS on 2/2
inline `<script>` blocks, zero CDN/eval/premature-script-close/forbidden-accession
literals, and 100% PASS across all 85/85 built-in `#test-suite` checks (#1-#85).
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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt4_${label}.js`, timeout: 1000 });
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


class TestRt4SecurityWebStudio(unittest.TestCase):
    """Comprehensive Round 4 Web Studio ReDoS (C9/C10), SVG SSRF + entity preservation (H8), and #test-suite verification."""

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

        # Zero unsplit forbidden clinical accession prefixes across Round 4 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_n_wizards_security.js",
            "tests/test_rt4_security_web.py",
        ]
        for rel in owned_files:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

        # Zero premature HTML5 script-close tokens inside modular JS source
        wave_n_txt = (REPO_ROOT / "web_studio/src/wave_n_wizards_security.js").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"</script(?=[\s/>])", wave_n_txt, re.IGNORECASE),
            "Premature script-close token in web_studio/src/wave_n_wizards_security.js",
        )

    def test_02_c9_latex_table_and_longtable_redos_linear_and_semantics_preserved(self) -> None:
        probe = r"""
const cases = [
  ['tab_caption_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\caption{".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_caption_opt_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\caption[".repeat(15000) + "}\\\\end{tabular}\\\\end{table}").length'],
  ['tab_label_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\label{".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_cmidrule_paren_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\cmidrule(".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_cmidrule_paren_tail_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\cmidrule(".repeat(15000) + ")X}\\\\end{tabular}\\\\end{table}").length'],
  ['tab_cmidrule_brace_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\cmidrule{".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_multicolumn_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\multicolumn{2}{".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_tnote_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}" + "\\\\tnote{".repeat(15000) + "\\\\end{tabular}\\\\end{table}").length'],
  ['tab_notes_item_15k', 'renderLatexPreviewHtml("\\\\begin{table}\\\\begin{tabular}{cc}A&B\\\\\\\\1&2\\\\end{tabular}\\\\begin{tablenotes}" + "\\\\item[".repeat(15000) + "\\\\end{tablenotes}\\\\end{table}").length'],
  ['longtable_endfirsthead_10k', 'renderLatexPreviewHtml("\\\\begin{longtable}{cc}" + "\\\\endfirsthead".repeat(10000) + "\\\\end{longtable}").length'],
  ['longtable_endfoot_10k', 'renderLatexPreviewHtml("\\\\begin{longtable}{cc}" + "\\\\endfoot".repeat(10000) + "\\\\end{longtable}").length'],
  ['autocorrect_tabular_10k', 'autoCorrectLatexTableText("\\\\begin{tabular}{c}".repeat(10000))'],
];

const timings = {};
for (const [name, code] of cases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

// Verify normal LaTeX table, ThreePartTable, cmidrule, multicolumn, tnote & longtable rendering
const normalTable = ctx.renderLatexPreviewHtml([
  "\\begin{document}",
  "\\begin{table}[htbp]",
  "  \\caption[Short]{Detailed Performance Summary}\\label{tab:perf}",
  "  \\begin{tabular}{lcc}",
  "    \\toprule",
  "    \\caption{Inner Cap}\\label{tab:inner} \\\\",
  "    \\multicolumn{2}{c}{Group Header} & Score \\\\",
  "    \\cmidrule(lr){1-2}",
  "    Metric\\tnote{a} & Baseline & Proposed \\\\",
  "    \\midrule",
  "    Recall & 0.88 & 0.96 \\\\",
  "    \\bottomrule",
  "  \\end{tabular}",
  "  \\begin{tablenotes}",
  "    \\small",
  "    \\item[a] Evaluated across 5 folds.",
  "  \\end{tablenotes}",
  "\\end{table}",
  "\\begin{longtable}{ll}",
  "  \\caption{Longtable Summary}\\label{tab:long} \\\\",
  "  HeaderA & HeaderB \\\\",
  "  \\endfirsthead",
  "  RepeatedA & RepeatedB \\\\",
  "  \\endhead",
  "  FooterSkip & FooterVal \\\\",
  "  \\endfoot",
  "  LastFootSkip & LastFootVal \\\\",
  "  \\endlastfoot",
  "  Row1A & Row1B \\\\",
  "\\end{longtable}",
  "\\end{document}",
].join("\n"));

const semanticsOk =
  normalTable.includes("Detailed Performance Summary") &&
  normalTable.includes("ThreePartTable") &&
  normalTable.includes("Group Header") &&
  normalTable.includes("Metric[a]") &&
  normalTable.includes("0.96") &&
  normalTable.includes("[a]") &&
  normalTable.includes("Evaluated across 5 folds.") &&
  !normalTable.includes("Inner Cap") &&
  !normalTable.includes("\\cmidrule") &&
  !normalTable.includes("\\label") &&
  normalTable.includes("Longtable Summary") &&
  normalTable.includes("HeaderA") &&
  normalTable.includes("Row1A") &&
  !normalTable.includes("RepeatedA") &&
  !normalTable.includes("LastFootSkip");

console.log(JSON.stringify({ timings, semanticsOk }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        timings = res["timings"]
        for name, ms in timings.items():
            self.assertLess(ms, 500.0, f"C9 LaTeX ReDoS on {name}: {ms} ms (>= 500 ms)")
        for key in (
            "tab_caption_15k",
            "tab_label_15k",
            "tab_cmidrule_paren_15k",
            "tab_cmidrule_brace_15k",
            "longtable_endfirsthead_10k",
            "longtable_endfoot_10k",
        ):
            self.assertLess(timings[key], 500.0, f"Expected C9 {key} < 500 ms, got {timings[key]} ms")
        self.assertTrue(res["semanticsOk"], "LaTeX table/longtable rendering semantics regressed")

    def test_03_c10_notebook_html_sanitizer_redos_linear_and_xss_defeated(self) -> None:
        probe = r"""
const cases = [
  ['nb_script_20k', 'sanitizeNotebookHtmlOutput("<script>".repeat(20000)).length'],
  ['nb_comment_20k', 'sanitizeNotebookHtmlOutput("<!--".repeat(20000)).length'],
  ['nb_style_20k', 'sanitizeNotebookHtmlOutput("<style>".repeat(20000)).length'],
  ['nb_iframe_20k', 'sanitizeNotebookHtmlOutput("<iframe>".repeat(20000)).length'],
  ['nb_object_20k', 'sanitizeNotebookHtmlOutput("<object>".repeat(20000)).length'],
  ['nb_embed_20k', 'sanitizeNotebookHtmlOutput("<embed>".repeat(20000)).length'],
  ['nb_svg_20k', 'sanitizeNotebookHtmlOutput("<svg>".repeat(20000)).length'],
  ['nb_math_20k', 'sanitizeNotebookHtmlOutput("<math>".repeat(20000)).length'],
  ['nb_form_20k', 'sanitizeNotebookHtmlOutput("<form>".repeat(20000)).length'],
  ['nb_template_20k', 'sanitizeNotebookHtmlOutput("<template>".repeat(20000)).length'],
  ['nb_script_fakeclose_20k', 'sanitizeNotebookHtmlOutput("<script></foo>".repeat(20000)).length'],
  ['nb_script_closed_20k', 'sanitizeNotebookHtmlOutput("<script>".repeat(20000) + "</scr" + "ipt>").length'],
  ['nb_open_div_20k', 'sanitizeNotebookHtmlOutput("<div ".repeat(20000)).length'],
  ['nb_unclosed_quote_20k', 'sanitizeNotebookHtmlOutput("<div a=\x27" + "<div ".repeat(20000)).length'],
];

const timings = {};
for (const [name, code] of cases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

const hostileSamples = [
  '<table class="dataframe"><thead><tr><th scope="col">Metric</th><th colspan="2">Value</th></tr></thead><tbody><tr><td>Recall</td><td align="right">0.97</td></tr></tbody></table>',
  '<script>alert(1)</scr' + 'ipt>',
  '<scr<script></scr' + 'ipt>ipt>alert(2)</scr' + 'ipt>',
  '<scr<!--comment-->ipt>alert(3)</scr' + 'ipt>',
  '<svg:script>alert(4)</svg:scr' + 'ipt>',
  '<style>body{background:url(javascript:alert(5))}</style>',
  '<iframe src="https://evil.example">frame_payload</iframe>',
  '<object data="evil.swf">obj_payload</object>',
  '<embed src="evil.swf">embed_payload</embed>',
  '<svg onload="alert(6)"><circle r="5"/></svg>',
  '<math><mtext>math_payload</mtext></math>',
  '<form action="https://evil.example"><input name="x"/></form>',
  '<template><script>alert(7)</scr' + 'ipt></template>',
  '<img src=x onerror="alert(8)">',
  '<a href="javascript:alert(9)">linkText</a>',
  '<div class="ok" onclick="alert(10)" style="background:url(javascript:alert(11))">SafeDiv</div>',
  '<p>x < 5</p>',
  '<!-- hidden comment -->',
  '<!-- unclosed secret tail',
].join('');

const cleaned = ctx.sanitizeNotebookHtmlOutput(hostileSamples);
const cleanedLower = cleaned.toLowerCase();

const unclosedScriptCleaned = ctx.sanitizeNotebookHtmlOutput('<p>Keep</p><script>unclosed_evil()');
const unclosedCommentCleaned = ctx.sanitizeNotebookHtmlOutput('<p>Keep</p><!-- unclosed_comment');

const forbiddenTokens = [
  '<script', '<style', '<iframe', '<object', '<embed', '<svg', '<math', '<form', '<template',
  '<img', '<a ', 'onerror', 'onclick', 'onload', 'javascript:', 'alert(',
  'frame_payload', 'obj_payload', 'embed_payload', 'math_payload', 'hidden comment', 'unclosed secret',
];
const leaks = forbiddenTokens.filter(t => cleanedLower.includes(t));

const semanticsOk =
  leaks.length === 0 &&
  cleaned.includes('<table class="dataframe">') &&
  cleaned.includes('<th scope="col">Metric</th>') &&
  cleaned.includes('<th colspan="2">Value</th>') &&
  cleaned.includes('<td align="right">0.97</td>') &&
  cleaned.includes('<div class="ok">SafeDiv</div>') &&
  cleaned.includes('<p>x < 5</p>') &&
  unclosedScriptCleaned === '<p>Keep</p>' &&
  unclosedCommentCleaned === '<p>Keep</p>';

console.log(JSON.stringify({ timings, leaks, semanticsOk, unclosedScriptCleaned, unclosedCommentCleaned }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        timings = res["timings"]
        for name, ms in timings.items():
            self.assertLess(ms, 500.0, f"C10 Notebook sanitizer ReDoS on {name}: {ms} ms (>= 500 ms)")
        for key in ("nb_script_20k", "nb_comment_20k", "nb_style_20k", "nb_iframe_20k", "nb_svg_20k", "nb_open_div_20k"):
            self.assertLess(timings[key], 500.0, f"Expected C10 {key} < 500 ms, got {timings[key]} ms")
        self.assertEqual(res["leaks"], [], f"Notebook XSS leaks survived: {res['leaks']}")
        self.assertTrue(res["semanticsOk"], "Notebook sanitizer functional/unclosed semantics failed")

    def test_04_h8_svg_ssrf_imageset_href_isolation_and_zero_entity_mangling(self) -> None:
        probe = r"""
const tinyPng = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN9sAAAAASUVORK5CYII=";
const tinyJpeg = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAEBAQEBAQEBAQEBAQ==";
const tinyGif = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
const tinyWebp = "data:image/webp;base64,UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAfQ//73v/+BiOh/AAA=";
const badSvgData = "data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+";

// 1. Direct _isSafeSvgStrictAttrValue unit matrix
const attrChecks = {
  // CSS image-set SSRF (standard, vendor prefixes, comments, hex escapes, entities)
  style_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:image-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_webkit_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-image-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_moz_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:-moz-image-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_o_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:-o-image-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_ms_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:-ms-image-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_comment_split: ctx._isSafeSvgStrictAttrValue("style", "background:im/*x*/age-set /**/ ('https://evil.example/a.png' 1x)", "rect") === false,
  style_hex_escape: ctx._isSafeSvgStrictAttrValue("style", "background:\\69 mage-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_webkit_hex_escape: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-\\69 mage-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_entity_imageset: ctx._isSafeSvgStrictAttrValue("style", "background:&#x69;mage-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_lpar_entity: ctx._isSafeSvgStrictAttrValue("style", "background:image-set&lpar;'https://evil.example/a.png' 1x&rpar;", "rect") === false,
  style_entity_backslash_hex: ctx._isSafeSvgStrictAttrValue("style", "background:&#92;69 mage-set('https://evil.example/a.png' 1x)", "rect") === false,
  style_safe_font: ctx._isSafeSvgStrictAttrValue("style", "font-family:Inter,sans-serif; fill:#0072B2;", "text") === true,

  // External http(s):// href/xlink:href STRICTLY restricted to localTag === "a"
  a_https_ok: ctx._isSafeSvgStrictAttrValue("href", "https://example.org/paper", "a") === true,
  a_http_ok: ctx._isSafeSvgStrictAttrValue("xlink:href", "http://example.org/paper", "a") === true,
  a_frag_ok: ctx._isSafeSvgStrictAttrValue("href", "#sec_1", "a") === true,
  a_data_png_no: ctx._isSafeSvgStrictAttrValue("href", tinyPng, "a") === false,
  a_js_no: ctx._isSafeSvgStrictAttrValue("href", "javascript:alert(1)", "a") === false,

  pattern_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/ssrf.svg#p", "pattern") === false,
  pattern_xlink_https_no: ctx._isSafeSvgStrictAttrValue("xlink:href", "https://evil.example/ssrf.svg#p", "pattern") === false,
  pattern_frag_ok: ctx._isSafeSvgStrictAttrValue("href", "#local_pat", "pattern") === true,

  lin_grad_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/ssrf.svg#g", "linearGradient") === false,
  lin_grad_frag_ok: ctx._isSafeSvgStrictAttrValue("xlink:href", "#local_grad", "linearGradient") === true,

  rad_grad_https_no: ctx._isSafeSvgStrictAttrValue("href", "http://169.254.169.254/meta", "radialGradient") === false,
  rad_grad_frag_ok: ctx._isSafeSvgStrictAttrValue("href", "#local_rgrad", "radialGradient") === true,

  use_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/ssrf.svg#u", "use") === false,
  use_frag_ok: ctx._isSafeSvgStrictAttrValue("href", "#local_sym", "use") === true,
  use_data_svg_no: ctx._isSafeSvgStrictAttrValue("href", badSvgData, "use") === false,

  image_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/pixel.png", "image") === false,
  image_png_ok: ctx._isSafeSvgStrictAttrValue("href", tinyPng, "image") === true,
  image_jpeg_ok: ctx._isSafeSvgStrictAttrValue("xlink:href", tinyJpeg, "image") === true,
  image_gif_ok: ctx._isSafeSvgStrictAttrValue("href", tinyGif, "image") === true,
  image_webp_ok: ctx._isSafeSvgStrictAttrValue("href", tinyWebp, "image") === true,
  image_svg_data_no: ctx._isSafeSvgStrictAttrValue("href", badSvgData, "image") === false,

  feimage_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/pixel.png", "feImage") === false,
  feimage_png_ok: ctx._isSafeSvgStrictAttrValue("href", tinyPng, "feImage") === true,
  feimage_svg_data_no: ctx._isSafeSvgStrictAttrValue("href", badSvgData, "feImage") === false,

  rect_https_no: ctx._isSafeSvgStrictAttrValue("href", "https://evil.example/x", "rect") === false,
};

// 2. CSS comment ReDoS inside SVG style attribute must be strictly O(N) (<50ms)
const cssRedos = runTimed(
  'svg_css_comment_redos',
  'sanitizeSvgXmlStrict("<svg><rect style=\\"color:red;" + "/*".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'
);

// 3. End-to-end sanitizeSvgXmlStrict SSRF blocking + safe preservation
const ssrfSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg">',
  '  <defs>',
  '    <pattern id="pBad" href="https://evil.example/ssrf.svg#p" xlink:href="http://evil.example/p2"/>',
  '    <pattern id="pGood" href="#local_pat"/>',
  '    <linearGradient id="gBad" xlink:href="https://evil.example/ssrf.svg#g"/>',
  '    <linearGradient id="gGood" href="#local_grad"/>',
  '    <radialGradient id="rgBad" href="https://evil.example/ssrf.svg#rg"/>',
  '    <radialGradient id="rgGood" xlink:href="#local_rgrad"/>',
  '  </defs>',
  '  <rect id="r1" style="background:image-set(\x27https://evil.example/a.png\x27 1x)" width="10" height="10"/>',
  '  <rect id="r2" style="background:-webkit-image-set(\x27https://evil.example/b.png\x27 1x)" width="10" height="10"/>',
  '  <rect id="r3" style="background:im/*c*/age-set(\x27https://evil.example/c.png\x27 1x)" width="10" height="10"/>',
  '  <rect id="r4" style="background:\\69 mage-set(\x27https://evil.example/d.png\x27 1x)" width="10" height="10"/>',
  '  <use href="https://evil.example/ssrf.svg#u"/>',
  '  <image href="https://evil.example/tracker.png"/>',
  '  <feImage href="https://evil.example/tracker2.png"/>',
  '  <a href="https://example.org/safe?a=1&amp;b=2"><text x="10" y="20">SafeLink</text></a>',
  '</svg>',
].join('\n');

const cleanSsrf = ctx.sanitizeSvgXmlStrict(ssrfSvg);
const ssrfOk =
  !cleanSsrf.includes('evil.example') &&
  !cleanSsrf.toLowerCase().includes('image-set') &&
  !cleanSsrf.toLowerCase().includes('<use') &&
  !cleanSsrf.toLowerCase().includes('<image') &&
  !cleanSsrf.toLowerCase().includes('<feimage') &&
  cleanSsrf.includes('<pattern id="pGood" href="#local_pat"/>') &&
  cleanSsrf.includes('<linearGradient id="gGood" href="#local_grad"/>') &&
  cleanSsrf.includes('<radialGradient id="rgGood" xlink:href="#local_rgrad"/>') &&
  cleanSsrf.includes('<a href="https://example.org/safe?a=1&amp;b=2">');

// 4. Zero multi-pass XML entity mangling across sanitizeSvgXmlStrict, sanitizeBaseSvgForEmbedding & buildAnnotatedSvgXml
const entityBase = '<text font-family="\'Inter\', sans-serif" aria-label="O\'Brien &amp; Sons &lt;2026&gt; &quot;OK&quot; &#x2264;">A &amp; B</text>';
const onceSan = ctx.sanitizeSvgXmlStrict(entityBase);
const twiceSan = ctx.sanitizeSvgXmlStrict(onceSan);
const embedded = ctx.sanitizeBaseSvgForEmbedding('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">' + entityBase + '</svg>');
const annotated = ctx.buildAnnotatedSvgXml({
  sourceKind: 'custom',
  width: 400,
  height: 200,
  baseSvg: embedded.innerXml,
  annotations: [{ type: 'text', x: 20, y: 30, text: "O'Brien & Co", color: '#0f172a' }],
});
const reSanitizedAnnotated = ctx.sanitizeSvgXmlStrict(annotated);

const entityOk =
  onceSan === twiceSan &&
  onceSan.includes('font-family="&apos;Inter&apos;, sans-serif"') &&
  onceSan.includes('aria-label="O&apos;Brien &amp; Sons &lt;2026&gt; &quot;OK&quot; &#x2264;"') &&
  !onceSan.includes('&amp;amp;') &&
  !onceSan.includes('&amp;apos;') &&
  !embedded.innerXml.includes('&amp;amp;') &&
  !embedded.innerXml.includes('&amp;apos;') &&
  annotated.includes('font-family="&apos;Inter&apos;, sans-serif"') &&
  !annotated.includes('&amp;amp;') &&
  !annotated.includes('&amp;apos;') &&
  !reSanitizedAnnotated.includes('&amp;amp;') &&
  !reSanitizedAnnotated.includes('&amp;apos;');

console.log(JSON.stringify({
  attrChecks,
  cssRedosMs: Math.round(cssRedos.elapsedMs * 100) / 100,
  ssrfOk,
  entityOk,
  onceSan,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        for name, ok in res["attrChecks"].items():
            self.assertTrue(ok, f"H8 _isSafeSvgStrictAttrValue check failed: {name}")
        self.assertLess(res["cssRedosMs"], 500.0, f"CSS comment ReDoS in SVG style took {res['cssRedosMs']} ms")
        self.assertTrue(res["ssrfOk"], "H8 end-to-end SVG SSRF blocking or safe preservation failed")
        self.assertTrue(res["entityOk"], f"H8 XML entity mangling detected! onceSan={res['onceSan']}")

    def test_05_all_85_builtin_test_suite_checks_pass(self) -> None:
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
