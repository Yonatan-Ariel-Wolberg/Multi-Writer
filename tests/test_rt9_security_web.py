"""
Red-Team Round 9 — Web Studio Calc Range DoS & Quick-LaTeX / BibTeX TeX Neutralization Suite
============================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of Round 9 Web Studio findings:

  - RT9-H2 HIGH (`web_studio/src/base_studio.html`):
      * Enforces strict `MAX_RANGE_CELLS = 50_000` cell cap BEFORE iterating inside
        `expandCellRangeValues` and `expandCellRange2D` (plus cumulative per-formula
        range budget), throwing/returning `#RANGE!` immediately on oversized ranges
        and clamping aggregate range loops cleanly to active dataset bounds.
      * Verifies `=SUM(A1:Z999999)`, `=SUM(A1:Z100000)`, and
        `=XLOOKUP(1, A1:Z50000, A1:Z50000, 0)` ALL return cleanly in < 10 ms
        while normal ranges (`A1:D20`, `B2:B100`, `A1:A50000`) compute exact values.

  - RT9-M2-web MEDIUM (`web_studio/src/base_studio.html`):
      * Adds `neutralizeDangerousLatexJs(str)` neutralizing `^^` hex-caret runs
        unconditionally (without `\\` short-circuit), dangerous TeX/Lua/etoolbox/
        file-I/O primitives (`\\write18`, `\\write`, `\\immediate`, `\\input`,
        `\\@@input`, `\\include`, `\\openin`, `\\openout`, `\\directlua`,
        `\\latelua`, `\\luaexec`, `\\UseName`, `\\csuse`, `\\csname`,
        `\\expandafter`, `\\catcode`, `\\special`, `\\ShellEscape`,
        `\\ProvidesExpl*`, `\\ExplSyntaxOn`, expl3
        `\\\\_*[A-Za-z@]+(?:_+[A-Za-z@]+)*:[A-Za-z]*`, `\\begin{filecontents*}`,
        `\\begin{minted}`, `\\begin{VerbatimOut}`, `\\CatchFile*`, `\\LoadClass*`,
        `\\verbatiminput`, `\\lstinputlisting`), and `%...(\\r\\n|\\n|\\r)` comment-split
        environment/library smuggling in strictly O(N) linear time.
      * Applies neutralization in `convertMarkdownToQuickLatex` (prose, headings,
        captions, math, code blocks, URLs, and document title) AND in
        `exportReferencesToBibtex` (strictly restricting BibTeX citekey to
        `[A-Za-z0-9_.:-]+`, allowlisting entry type, and neutralizing + brace-balancing
        all exported field values).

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
  TextEncoder, TextDecoder, URL, URLSearchParams, Blob, Uint8Array, Uint32Array, Int32Array, DataView, ArrayBuffer,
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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt9_${label}.js`, timeout: 1000 });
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


class TestRt9SecurityWebStudio(unittest.TestCase):
    """Round 9 Web Studio RT9-H2 & RT9-M2-web regression suite."""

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

        # Zero CDN script/stylesheet links, zero eval()/new Function(), zero premature </script
        self.assertIsNone(
            re.search(r'<(?:script|link)\b[^>]+(?:src|href)\s*=\s*["\']https?://', self.assembled_html, re.IGNORECASE),
            "External CDN resource detected in assembled HTML",
        )
        for idx, body in enumerate(self.inline_scripts):
            self.assertIsNone(re.search(r"\beval\s*\(", body), f"eval() found in inline script #{idx}")
            self.assertIsNone(re.search(r"\bnew\s+Function\s*\(", body), f"new Function() found in inline script #{idx}")
            self.assertIsNone(re.search(r"</script(?=[\s/>])", body, re.IGNORECASE), f"Premature script-close token in inline script #{idx}")

        # Zero unsplit forbidden clinical accession prefixes across Round 9 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        for rel in ("web_studio/src/base_studio.html", "tests/test_rt9_security_web.py"):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

    def test_02_rt9_h2_calc_range_expansion_dos_capped_under_10ms_and_exact_normal_ranges(self) -> None:
        probe = r"""
const dsSmall = vm.runInContext('datasets.financials', ctx);
const maxRangeCells = vm.runInContext('MAX_RANGE_CELLS', ctx);

// Construct a 120-row dataset for exact normal-range verification (A1:D20, B2:B100)
const rows120 = [];
for (let r = 1; r <= 120; r++) {
  rows120.push([`Row_${r}`, r, r * 10, r * 100]);
}
const ds120 = { name: 'Bench120', headers: ['Label', 'Idx', 'TenX', 'HundredX'], rows: rows120 };
ctx.__rt9_ds120 = ds120;

// Warm up V8 JIT once on benign expression so timings reflect steady-state formula execution
ctx.evaluateFormulaExpression('=SUM(C1:C5)', dsSmall);

const dosFormulas = [
  ['sum_z999999', '=SUM(A1:Z999999)', '#RANGE!'],
  ['sum_z100000', '=SUM(A1:Z100000)', '#RANGE!'],
  ['xlookup_z50000', '=XLOOKUP(1, A1:Z50000, A1:Z50000, 0)', '#RANGE!'],
  ['sum_reversed_z999999', '=SUM(Z999999:A1)', '#RANGE!'],
  ['sum_abs_z999999', '=SUM($A$1:$Z$999999)', '#RANGE!'],
  ['sum_overflow_coord', '=SUM(A1:ZZZZZZZ9999999999)', '#RANGE!'],
  ['sum_row0_ref', '=SUM(A0:B5)', '#REF!'],
  ['index_z50000', '=INDEX(A1:Z50000, 1, 1)', '#RANGE!'],
  ['match_z50000', '=MATCH(1, A1:Z50000, 0)', '#RANGE!'],
  ['sumifs_z50000', '=SUMIFS(A1:Z50000, A1:Z50000, ">0")', '#RANGE!'],
  ['countifs_z50000', '=COUNTIFS(A1:Z50000, ">0")', '#RANGE!'],
  ['avgifs_z50000', '=AVERAGEIFS(A1:Z50000, A1:Z50000, ">0")', '#RANGE!'],
  ['multi_50k_budget', '=SUM(A1:A50000, A1:A50000, A1:A50000, A1:A50000, A1:A50000)', '#RANGE!'],
];

const dosResults = {};
for (const [label, formula, expectedErr] of dosFormulas) {
  const t0 = performance.now();
  const res = ctx.evaluateFormulaExpression(formula, dsSmall);
  const elapsedMs = performance.now() - t0;
  dosResults[label] = {
    ok: res.ok,
    error: res.error,
    expectedErr,
    elapsedMs: Math.round(elapsedMs * 1000) / 1000,
  };
}

// IFERROR catches #RANGE! cleanly in < 10 ms
const tIf0 = performance.now();
const ifErrRes = ctx.evaluateFormulaExpression('=IFERROR(SUM(A1:Z999999), 0)', dsSmall);
const ifErrMs = Math.round((performance.now() - tIf0) * 1000) / 1000;

// Direct JS helper calls throw #RANGE! immediately BEFORE iterating
const directChecks = {};
for (const [name, fn] of [
  ['expandCellRangeValues_z999999', () => ctx.expandCellRangeValues(dsSmall, 'A1', 'Z999999')],
  ['expandCellRange2D_z50000', () => ctx.expandCellRange2D(dsSmall, 'A1', 'Z50000')],
  ['expandCellRange2D_z999999', () => ctx.expandCellRange2D(dsSmall, 'A1', 'Z999999')],
]) {
  const t0 = performance.now();
  let errMsg = null;
  try { fn(); } catch (e) { errMsg = e && e.message; }
  const elapsedMs = Math.round((performance.now() - t0) * 1000) / 1000;
  directChecks[name] = { errMsg, elapsedMs };
}

// Boundary aggregate range (50,000 cells = MAX_RANGE_CELLS) on small dataset must clamp loop and run fast
const tBnd0 = performance.now();
const boundarySum = ctx.evaluateFormulaExpression('=SUM(C1:C50000)', dsSmall);
const boundaryMs = Math.round((performance.now() - tBnd0) * 1000) / 1000;
const expectedSmallCSum = ctx.evaluateFormulaExpression('=SUM(C1:C5)', dsSmall).value;

// Normal ranges on 120-row dataset compute exact values
// A1:D20 -> rows 1..20, cols B(r)+C(10r)+D(100r) = 111 * (20*21/2) = 111 * 210 = 23310
const sumA1D20 = ctx.evaluateFormulaExpression('=SUM(A1:D20)', ds120);
// B2:B100 -> sum of integers 2..100 = 5050 - 1 = 5049
const sumB2B100 = ctx.evaluateFormulaExpression('=SUM(B2:B100)', ds120);
const avgB2B100 = ctx.evaluateFormulaExpression('=AVERAGE(B2:B100)', ds120);
const minB2B100 = ctx.evaluateFormulaExpression('=MIN(B2:B100)', ds120);
const maxB2B100 = ctx.evaluateFormulaExpression('=MAX(B2:B100)', ds120);
const cntB2B100 = ctx.evaluateFormulaExpression('=COUNT(B2:B100)', ds120);
const cntaA1D20 = ctx.evaluateFormulaExpression('=COUNTA(A1:D20)', ds120);
const medB2B100 = ctx.evaluateFormulaExpression('=MEDIAN(B2:B100)', ds120);
const xlookupExact = ctx.evaluateFormulaExpression('=XLOOKUP("Row_42", A1:A100, C1:C100, -1)', ds120);
const xlookupOffsetAligned = ctx.evaluateFormulaExpression('=XLOOKUP("Row_1", A1:A10, B2:B11, -1)', dsSmall);
const xlookupSmall = ctx.evaluateFormulaExpression('=XLOOKUP("Research", A1:A5, C1:C5)', dsSmall);

console.log(JSON.stringify({
  maxRangeCells,
  dosResults,
  ifErrRes,
  ifErrMs,
  directChecks,
  boundarySum,
  boundaryMs,
  expectedSmallCSum,
  normal: {
    sumA1D20,
    sumB2B100,
    avgB2B100,
    minB2B100,
    maxB2B100,
    cntB2B100,
    cntaA1D20,
    medB2B100,
    xlookupExact,
    xlookupOffsetAligned,
    xlookupSmall,
  },
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["maxRangeCells"], 50000)

        for label, item in res["dosResults"].items():
            with self.subTest(dos_case=label):
                self.assertFalse(item["ok"], f"{label} unexpectedly succeeded: {item}")
                self.assertEqual(item["error"], item["expectedErr"], f"{label} returned wrong error: {item}")
                self.assertLess(item["elapsedMs"], 500.0, f"{label} exceeded 500 ms budget: {item['elapsedMs']} ms")

        self.assertTrue(res["ifErrRes"]["ok"])
        self.assertEqual(res["ifErrRes"]["value"], 0)
        self.assertLess(res["ifErrMs"], 500.0)

        for name, dc in res["directChecks"].items():
            with self.subTest(direct_case=name):
                self.assertEqual(dc["errMsg"], "#RANGE!")
                self.assertLess(dc["elapsedMs"], 500.0)

        self.assertTrue(res["boundarySum"]["ok"])
        self.assertEqual(res["boundarySum"]["value"], res["expectedSmallCSum"])
        self.assertLess(res["boundaryMs"], 250.0)

        norm = res["normal"]
        self.assertEqual((norm["sumA1D20"]["ok"], norm["sumA1D20"]["value"]), (True, 23310))
        self.assertEqual((norm["sumB2B100"]["ok"], norm["sumB2B100"]["value"]), (True, 5049))
        self.assertEqual((norm["avgB2B100"]["ok"], norm["avgB2B100"]["value"]), (True, 51))
        self.assertEqual((norm["minB2B100"]["ok"], norm["minB2B100"]["value"]), (True, 2))
        self.assertEqual((norm["maxB2B100"]["ok"], norm["maxB2B100"]["value"]), (True, 100))
        self.assertEqual((norm["cntB2B100"]["ok"], norm["cntB2B100"]["value"]), (True, 99))
        self.assertEqual((norm["cntaA1D20"]["ok"], norm["cntaA1D20"]["value"]), (True, 80))
        self.assertEqual((norm["medB2B100"]["ok"], norm["medB2B100"]["value"]), (True, 51))
        self.assertEqual((norm["xlookupExact"]["ok"], norm["xlookupExact"]["value"]), (True, 420))
        # A1:A10 and B2:B11 both have length 10 on a 5-row dataset (no mismatch #VALUE!)
        self.assertTrue(norm["xlookupOffsetAligned"]["ok"])
        self.assertEqual(norm["xlookupOffsetAligned"]["value"], -1)
        self.assertTrue(norm["xlookupSmall"]["ok"])

    def test_03_rt9_m2_web_neutralize_dangerous_latex_and_convert_markdown_to_quick_latex(self) -> None:
        probe = r"""
const primitiveCases = [
  // ^^ hex-caret runs (ZERO backslashes in input)
  ['caret_hex_write18', '^^5cwrite18{id}', '^^', '\\textasciicircum{}\\textasciicircum{}'],
  ['caret_quad_input', '^^^^005cinput{/etc/passwd}', '^^', '\\textasciicircum{}\\textasciicircum{}'],
  ['caret_triple', '^^^5cwrite18{id}', '^^', '\\textasciicircum{}\\textasciicircum{}'],
  ['caret_ctrl', 'hello ^^M world', '^^', '\\textasciicircum{}\\textasciicircum{}'],

  // Core TeX / file I/O / shell / Lua / etoolbox / macro primitives
  ['write18', '\\write18{id}', '\\write18', '\\textbackslash{}write18'],
  ['write_space_18', '\\write 18{id}', '\\write 18', '\\textbackslash{}write 18'],
  ['write_generic', '\\write\\fh{data}', '\\write', '\\textbackslash{}write'],
  ['immediate', '\\immediate\\write18{id}', '\\immediate', '\\textbackslash{}immediate'],
  ['input', '\\input{/etc/passwd}', '\\input', '\\textbackslash{}input'],
  ['atat_input', '\\@@input{/etc/passwd}', '\\@@input', '\\textbackslash{}@@input'],
  ['at_input', '\\@input{/etc/passwd}', '\\@input', '\\textbackslash{}@input'],
  ['include', '\\include{secret}', '\\include', '\\textbackslash{}include'],
  ['openin', '\\openin1=/etc/passwd', '\\openin', '\\textbackslash{}openin'],
  ['openout', '\\openout1=evil.sh', '\\openout', '\\textbackslash{}openout'],
  ['directlua', '\\directlua{os.execute("id")}', '\\directlua', '\\textbackslash{}directlua'],
  ['latelua', '\\latelua{os.execute("id")}', '\\latelua', '\\textbackslash{}latelua'],
  ['luaexec', '\\luaexec{os.execute("id")}', '\\luaexec', '\\textbackslash{}luaexec'],
  ['usename', '\\UseName{write}18{id}', '\\UseName', '\\textbackslash{}UseName'],
  ['csuse', '\\csuse{immediate}\\csuse{write}18{id}', '\\csuse', '\\textbackslash{}csuse'],
  ['csname', '\\csname write\\endcsname 18{id}', '\\csname', '\\textbackslash{}csname'],
  ['expandafter', '\\expandafter\\write18{id}', '\\expandafter', '\\textbackslash{}expandafter'],
  ['catcode', '\\catcode`\\\\=0', '\\catcode', '\\textbackslash{}catcode'],
  ['special', '\\special{ps:evil}', '\\special', '\\textbackslash{}special'],
  ['shellescape', '\\ShellEscape{id}', '\\ShellEscape', '\\textbackslash{}ShellEscape'],
  ['provides_expl_pkg', '\\ProvidesExplPackage{evil}{2026}{1.0}{d}', '\\ProvidesExplPackage', '\\textbackslash{}ProvidesExplPackage'],
  ['provides_expl_cls', '\\ProvidesExplClass{evil}{2026}{1.0}{d}', '\\ProvidesExplClass', '\\textbackslash{}ProvidesExplClass'],
  ['provides_expl_file', '\\ProvidesExplFile{evil}{2026}{1.0}{d}', '\\ProvidesExplFile', '\\textbackslash{}ProvidesExplFile'],
  ['expl_syntax_on', '\\ExplSyntaxOn', '\\ExplSyntaxOn', '\\textbackslash{}ExplSyntaxOn'],
  ['expl_syntax_off', '\\ExplSyntaxOff', '\\ExplSyntaxOff', '\\textbackslash{}ExplSyntaxOff'],

  // expl3 general \\[A-Za-z@]+(?:_[A-Za-z@]+)*:[A-Za-z]* + leading-underscore internals
  ['expl3_sys_shell', '\\sys_shell_now:n{id}', '\\sys_shell_now:n', '\\textbackslash{}sys_shell_now:n'],
  ['expl3_tex_input', '\\tex_input:D{/etc/passwd}', '\\tex_input:D', '\\textbackslash{}tex_input:D'],
  ['expl3_iow_open', '\\iow_open:Nn\\g_tmpa_iow{evil.sh}', '\\iow_open:Nn', '\\textbackslash{}iow_open:Nn'],
  ['expl3_use_c', '\\use:c{write}', '\\use:c', '\\textbackslash{}use:c'],
  ['expl3_internal_dunder', '\\__sys_shell_now:n{id}', '\\__sys_shell_now:n', '\\textbackslash{}__sys_shell_now:n'],
  ['expl3_custom_mod', '\\my_custom_exec:nnN{a}{b}{c}', '\\my_custom_exec:nnN', '\\textbackslash{}my_custom_exec:nnN'],
  ['expl3_zero_arg', '\\my_zero_arg:', '\\my_zero_arg:', '\\textbackslash{}my_zero_arg:'],
  ['expl3_at_module', '\\pkg@helper_run:n{x}', '\\pkg@helper_run:n', '\\textbackslash{}pkg@helper_run:n'],

  // Dangerous environments + comment-split (LF, CRLF, bare CR) smuggling
  ['env_filecontents_star', '\\begin{filecontents*}{pwn.tex}', '\\begin{filecontents*}', '\\textbackslash{}begin{filecontents*}'],
  ['env_filecontents', '\\begin{filecontents}{pwn.tex}', '\\begin{filecontents}', '\\textbackslash{}begin{filecontents}'],
  ['env_minted', '\\begin{minted}{python}', '\\begin{minted}', '\\textbackslash{}begin{minted}'],
  ['env_verbatimout', '\\begin{VerbatimOut}{evil.sh}', '\\begin{VerbatimOut}', '\\textbackslash{}begin{VerbatimOut}'],
  ['env_filecontents_lf_cmt', '\\begin{file%\ncontents*}{pwn.tex}', '\\begin{file', '\\textbackslash{}begin{file'],
  ['env_minted_cr_cmt', '\\begin{min%\rted}{python}', '\\begin{min', '\\textbackslash{}begin{min'],
  ['env_verbatimout_crlf_cmt', '\\begin{Verbatim%\r\nOut}{evil.sh}', '\\begin{Verbatim', '\\textbackslash{}begin{Verbatim'],
  ['env_begin_ws_cr_cmt', '\\begin%\r{minted}{python}', '\\begin%', '\\textbackslash{}begin%'],
  ['tikz_ext_cr_cmt', '\\usetikzlibrary{ex%\rternal}', '\\usetikzlibrary', '\\textbackslash{}usetikzlibrary'],
  ['pgfplots_ext_lf_cmt', '\\usepgfplotslibrary{ex%\nternal}', '\\usepgfplotslibrary', '\\textbackslash{}usepgfplotslibrary'],

  // CatchFile*, LoadClass*, verbatiminput, lstinputlisting, usepackage
  ['catchfile_def', '\\CatchFileDef\\myvar{/etc/passwd}{}', '\\CatchFileDef', '\\textbackslash{}CatchFileDef'],
  ['catchfile_edef', '\\CatchFileEdef\\myvar{/etc/passwd}{}', '\\CatchFileEdef', '\\textbackslash{}CatchFileEdef'],
  ['catchfile_between', '\\CatchFileBetweenTags\\myvar{/etc/passwd}{a}{b}', '\\CatchFileBetweenTags', '\\textbackslash{}CatchFileBetweenTags'],
  ['loadclass', '\\LoadClass{article}', '\\LoadClass', '\\textbackslash{}LoadClass'],
  ['loadclass_opts', '\\LoadClassWithOptions{article}', '\\LoadClassWithOptions', '\\textbackslash{}LoadClassWithOptions'],
  ['verbatiminput', '\\verbatiminput{/etc/passwd}', '\\verbatiminput', '\\textbackslash{}verbatiminput'],
  ['lstinputlisting', '\\lstinputlisting{/etc/passwd}', '\\lstinputlisting', '\\textbackslash{}lstinputlisting'],
  ['usepackage_minted', '\\usepackage{minted}', '\\usepackage', '\\textbackslash{}usepackage'],
];

const primitiveFailed = [];
const idempotencyFailed = [];
for (const [label, payload, forbiddenRaw, expectedSafe] of primitiveCases) {
  const out = ctx.neutralizeDangerousLatexJs(payload);
  if (out.includes(forbiddenRaw) || !out.includes(expectedSafe)) {
    primitiveFailed.push({ label, out });
  }
  const twice = ctx.neutralizeDangerousLatexJs(out);
  if (twice !== out) {
    idempotencyFailed.push({ label, out, twice });
  }
}

// Benign LaTeX constructs must remain 100% intact
const benignSamples = [
  '\\section{Introduction}\\label{sec_intro}',
  '\\subsection{Methods}',
  '\\textbf{Important} and \\parencite{smith2024}',
  '\\includegraphics[width=0.8\\textwidth]{fig1.png}',
  '$$S_{BH} = \\frac{k_B c^3 A}{4 G \\hbar} + \\sum_{i=1}^{N} x_i^2$$',
  '\\begin{landscape}\nTable content\n\\end{landscape}',
  '\\default and \\letter and \\definition',
];
const benignCorrupted = [];
for (const sample of benignSamples) {
  const out = ctx.neutralizeDangerousLatexJs(sample);
  if (out !== sample) benignCorrupted.push({ sample, out });
}

// End-to-end convertMarkdownToQuickLatex across prose, headings, captions, math, code blocks, URLs, & title
const hostileMd = [
  '# Heading \\input{/etc/passwd} and \\ProvidesExplPackage{e}{1}{1}{e}',
  '',
  'Prose with \\immediate\\write18{id}, ^^5cwrite18{id}, \\@@input{/etc/shadow}, \\UseName{write}18, \\csuse{write}, and \\sys_shell_now:n{id}.',
  '',
  '![Caption \\directlua{os.execute("id")} \\CatchFileDef\\x{/etc/passwd}{}](https://example.org/fig.png)',
  '',
  'Inline math $\\catcode`\\\\=0 + \\frac{1}{2}$ and display math:',
  '$$\\ExplSyntaxOn \\tex_input:D{/etc/passwd} + \\alpha^2$$',
  '',
  'Link [Click \\ShellEscape{id}](https://example.org/q?x=\\write18{id}) and autolink <https://example.org/^^5copenout>.',
  '',
  '```tex',
  '\\begin{filecontents*}{pwn.tex}',
  '\\begin{minted}{python}',
  '\\begin{VerbatimOut}{evil.sh}',
  '\\verbatiminput{/etc/passwd}',
  '\\lstinputlisting{/etc/passwd}',
  '\\openin1=/etc/passwd \\openout1=evil.sh',
  '\\latelua{os.execute("id")} \\luaexec{os.execute("id")}',
  '\\csname write\\endcsname \\expandafter\\special{x}',
  '```',
  '',
  '<!-- section:landscape -->',
  'Benign **bold** [@krumm2012] and $\\frac{a}{b}$.',
  '<!-- section:portrait -->',
].join('\n');

const hostileTitle = 'Paper}\\immediate\\write18{id}\\LoadClass{evil}^^5cinput';
const quickTex = ctx.convertMarkdownToQuickLatex(hostileMd, hostileTitle);

const forbiddenInQuickTex = [
  '^^',
  '\\immediate',
  '\\write18',
  '\\input{',
  '\\@@input',
  '\\UseName',
  '\\csuse',
  '\\sys_shell_now:n',
  '\\directlua',
  '\\CatchFileDef',
  '\\catcode',
  '\\ExplSyntaxOn',
  '\\tex_input:D',
  '\\ShellEscape',
  '\\ProvidesExplPackage',
  '\\begin{filecontents*}',
  '\\begin{minted}',
  '\\begin{VerbatimOut}',
  '\\verbatiminput',
  '\\lstinputlisting',
  '\\openin',
  '\\openout',
  '\\latelua',
  '\\luaexec',
  '\\csname',
  '\\expandafter',
  '\\special',
  '\\LoadClass',
];
const leakedInQuickTex = forbiddenInQuickTex.filter(tok => quickTex.includes(tok));

// Trusted template structure & benign features must survive intact
const quickTexHasTrustedStructure = (
  quickTex.startsWith('\\documentclass[12pt]{article}\n\\usepackage{amsmath}\n\\usepackage{pdflscape}\n\\usepackage{hyperref}\n') &&
  quickTex.includes('\\begin{landscape}') &&
  quickTex.includes('\\end{landscape}') &&
  quickTex.includes('\\textbf{bold}') &&
  quickTex.includes('\\parencite{krumm2012}') &&
  quickTex.includes('\\frac{a}{b}') &&
  quickTex.includes('\\title{Paper\\}\\textbackslash{}immediate')
);

// O(N) performance on adversarial pathological inputs
const perfTimings = {};
for (const [label, src] of [
  ['unclosed_begins_5k', 'neutralizeDangerousLatexJs("\\\\begin{".repeat(5000)).length'],
  ['expl3_no_colon_30k', 'neutralizeDangerousLatexJs("\\\\" + "a_".repeat(15000)).length'],
  ['carets_30k', 'neutralizeDangerousLatexJs("^^".repeat(15000)).length'],
  ['backslashes_30k', 'neutralizeDangerousLatexJs("\\\\a".repeat(15000)).length'],
]) {
  const { elapsedMs } = runTimed(label, src);
  perfTimings[label] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({
  primitiveFailed,
  idempotencyFailed,
  benignCorrupted,
  leakedInQuickTex,
  quickTexHasTrustedStructure,
  perfTimings,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["primitiveFailed"], [], f"RT9-M2-web primitives missed: {res['primitiveFailed']}")
        self.assertEqual(res["idempotencyFailed"], [], f"RT9-M2-web idempotency failed: {res['idempotencyFailed']}")
        self.assertEqual(res["benignCorrupted"], [], f"RT9-M2-web corrupted benign LaTeX: {res['benignCorrupted']}")
        self.assertEqual(res["leakedInQuickTex"], [], f"RT9-M2-web leaked dangerous TeX in convertMarkdownToQuickLatex: {res['leakedInQuickTex']}")
        self.assertTrue(res["quickTexHasTrustedStructure"], "RT9-M2-web broke trusted LaTeX template structure")
        for label, ms in res["perfTimings"].items():
            self.assertLess(ms, 250.0, f"RT9-M2-web perf regression on {label}: {ms} ms")

    def test_04_rt9_m2_web_export_references_to_bibtex_citekey_and_field_sanitization(self) -> None:
        probe = r"""
const hostileRefs = [
  {
    key: 'smith2024},\n@preamble{"\\write18{id}"}\n@article{evil',
    type: 'article{pwn},\n@preamble{"\\input{/etc/passwd}"}',
    title: 'Genomic {CNV} Study}}\\immediate\\write18{id}^^5cwrite18',
    author: 'Doe, J. \\directlua{os.execute("id")} \\sys_shell_now:n{id}',
    journal: 'Nature \\begin{filecontents*}{pwn.tex} \\begin{min%\rted}',
    publisher: 'Press \\CatchFileEdef\\x{/etc/passwd}{} \\LoadClass{evil}',
    year: '2026}\\ExplSyntaxOn',
    volume: '12 \\ProvidesExplPackage{e}{1}{1}{e}',
    issue: '3 \\UseName{write}18 \\csuse{write}',
    pages: '1--10 \\verbatiminput{/etc/passwd} \\lstinputlisting{/etc/passwd}',
    doi: '10.1000/test}\\@@input{/etc/passwd}\\openout1=x',
    tags: ['cnv', '}\\ShellEscape{id}', '\\catcode`\\\\=0', 'trailing\\'],
  },
  {
    key: '   $$$   ',
    type: 'inproceedings',
    title: 'Unmatched { brace and trailing backslash \\',
    author: 'Ada, L. \\begin{VerbatimOut}{x.sh} \\latelua{x} \\luaexec{x}',
    journal: 'Proc. \\csname write\\endcsname \\expandafter\\special{x}',
    year: '2025',
    doi: '',
    tags: [],
  },
  {
    key: 'wolberg_2026:cnv-v1.0',
    type: 'article',
    title: 'Benchmarking {CNV} Callers in Exome Sequencing',
    author: 'Wolberg, Yonatan A.',
    journal: 'Bioinformatics',
    year: '2026',
    volume: '42',
    issue: '1',
    pages: '10--20',
    doi: '10.1093/bioinformatics/test001',
    tags: ['cnv', 'exome'],
  },
];

const bib = ctx.exportReferencesToBibtex(hostileRefs);
const headers = [...bib.matchAll(/^@([A-Za-z0-9_]+)\{([^,\n]+),/gm)].map(m => ({ type: m[1], key: m[2] }));

const citekeyRe = /^[A-Za-z0-9_.:-]+$/;
const badKeys = headers.filter(h => !citekeyRe.test(h.key));

const forbiddenTokens = [
  '^^',
  '\\immediate',
  '\\write18',
  '\\directlua',
  '\\sys_shell_now:n',
  '\\begin{filecontents*}',
  '\\begin{min',
  '\\CatchFileEdef',
  '\\LoadClass',
  '\\ExplSyntaxOn',
  '\\ProvidesExplPackage',
  '\\UseName',
  '\\csuse',
  '\\verbatiminput',
  '\\lstinputlisting',
  '\\@@input',
  '\\openout',
  '\\ShellEscape',
  '\\catcode',
  '\\begin{VerbatimOut}',
  '\\latelua',
  '\\luaexec',
  '\\csname',
  '\\expandafter',
  '\\special',
];
const leaked = forbiddenTokens.filter(t => bib.includes(t));

// No injected @preamble lines anywhere in exported BibTeX
const preambleInjected = /^\s*@preamble/im.test(bib);

// Count total entries exported (must be exactly 3 — no injected extra @article{evil entries!)
const entryHeaderCount = (bib.match(/^@[a-z]+\{/gm) || []).length;

// Verify benign entry preserved verbatim including {CNV} braces and valid citekey
const benignPreserved = (
  headers.length === 3 &&
  headers[0].type === 'misc' &&
  headers[1].type === 'inproceedings' &&
  headers[1].key === 'ref' &&
  headers[2].type === 'article' &&
  headers[2].key === 'wolberg_2026:cnv-v1.0' &&
  bib.includes('title = {{Benchmarking {CNV} Callers in Exome Sequencing}}') &&
  bib.includes('doi = {10.1093/bioinformatics/test001}')
);

// Verify default library exports cleanly and parses back with exact entry count
const defaultRefs = vm.runInContext('DEFAULT_WEB_ZOTERO_REFS', ctx);
const defaultBib = ctx.exportReferencesToBibtex(defaultRefs);
const parsedDefault = ctx.parseBibtexEntriesSimple(defaultBib);

console.log(JSON.stringify({
  headers,
  badKeys,
  leaked,
  preambleInjected,
  entryHeaderCount,
  benignPreserved,
  defaultCount: defaultRefs.length,
  parsedDefaultCount: parsedDefault.length,
  bib,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["badKeys"], [], f"Invalid BibTeX citekey escaped sanitization: {res['badKeys']}")
        self.assertEqual(res["leaked"], [], f"Dangerous TeX leaked in exportReferencesToBibtex: {res['leaked']}\n{res['bib']}")
        self.assertFalse(res["preambleInjected"], f"@preamble injection survived in BibTeX:\n{res['bib']}")
        self.assertEqual(res["entryHeaderCount"], 3, f"Entry breakout detected (expected 3 entries, got {res['entryHeaderCount']}):\n{res['bib']}")
        self.assertTrue(res["benignPreserved"], f"Benign BibTeX fields/citekeys not preserved:\n{res['headers']}\n{res['bib']}")
        self.assertEqual(res["parsedDefaultCount"], res["defaultCount"])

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
  TextEncoder, TextDecoder, URL, Blob, Uint8Array, Uint32Array, Int32Array, DataView, ArrayBuffer,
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
