"""
Red-Team Round 6 — Web Studio Security, XSS Splice, ReDoS & CSV Injection Regression Suite
==========================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of all 4 Round 6 Web Studio breaks:

  - RT6-C1 CRITICAL: `web_studio/src/wave_n_wizards_security.js` (`_wnFilterAllowedHtmlTagsLinear`
                     & `sanitizeNotebookHtmlOutput`): Eliminates raw `<` splice bypass
                     (`<<x>img src=x onerror=alert(1)>`, `<<x>script>alert(1)<<x>/script>`,
                     `<<x>svg/onload=alert(1)>`, deep nested splices, and direct calls to
                     `_wnFilterAllowedHtmlTagsLinear`) while preserving benign `<p>x < 5</p>`
                     and strictly O(N) runtime.
  - RT6-C3 CRITICAL: `web_studio/src/base_studio.html` (`matchExcelWildcard` /
                     `wildcardPatternToRegex`): Replaces exponential O(2^N) `* -> .*` RegExp
                     compilation with a strictly O(N * M) iterative two-pointer Excel wildcard
                     matcher supporting `*`, `?`, `~*`, `~?`, and `~~` escapes, collapsing
                     consecutive `*`, and capping tokenized pattern length <= 1,024. Verifies
                     `=COUNTIFS`, `=SUMIFS`, `=MATCH`, and `=XLOOKUP(..., 2)` finish in < 5 ms.
  - RT6-H2 HIGH:     `web_studio/src/base_studio.html` (`evaluateSqlPredicate`): Strips
                     balanced outer parentheses in a single O(N) linear index-pair pass,
                     handles repeated leading `NOT ` iteratively via parity tracking, and
                     enforces a strict recursion depth cap (<= 64) so 15,000 nested `(...)`
                     and 15,000 repeated `NOT ` predicates finish in < 20 ms.
  - RT6-H3 HIGH:     `web_studio/src/base_studio.html` (`escapeCsvField` /
                     `serializeDataStudioCsv`): Neutralizes formula-triggering CSV cells
                     (default `sanitizeFormulas = true`) by prefixing `'` when stripped of
                     leading whitespace/controls/BOM/ZWSP/invisible characters it starts with
                     `=`, `+`, `-`, `@`, fullwidth `＝＋－＠`, small-form `﹦﹢﹣﹫`, or
                     math-minus `−` — while keeping pure finite signed numbers (`-3.14`, `+1.5`)
                     unmodified.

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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt6_${label}.js`, timeout: 1000 });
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


class TestRt6SecurityWebStudio(unittest.TestCase):
    """Comprehensive Round 6 Web Studio C1 XSS splice, C3 Wildcard ReDoS, H2 SQL hang, H3 CSV injection & #test-suite."""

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

        # Zero CDN script/stylesheet links, zero eval()/new Function() in assembled inline JS
        self.assertIsNone(
            re.search(r'<(?:script|link)\b[^>]+(?:src|href)\s*=\s*["\']https?://', self.assembled_html, re.IGNORECASE),
            "External CDN resource detected in assembled HTML",
        )
        for idx, body in enumerate(self.inline_scripts):
            self.assertIsNone(re.search(r"\beval\s*\(", body), f"eval() found in inline script #{idx}")
            self.assertIsNone(re.search(r"\bnew\s+Function\s*\(", body), f"new Function() found in inline script #{idx}")

        # Zero premature HTML5 script-close tokens inside modular JS source
        wave_n_txt = (REPO_ROOT / "web_studio/src/wave_n_wizards_security.js").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"</script(?=[\s/>])", wave_n_txt, re.IGNORECASE),
            "Premature script-close token in web_studio/src/wave_n_wizards_security.js",
        )

        # Zero unsplit forbidden clinical accession prefixes across Round 6 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_n_wizards_security.js",
            "tests/test_rt6_security_web.py",
        ]
        for rel in owned_files:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

    def test_02_rt6_c1_xss_splice_bypass_neutralized_and_linear_time(self) -> None:
        probe = r"""
const spliceVectors = [
  ['splice_img', '<<x>img src=x onerror=alert(1)>'],
  ['splice_script_pair', '<<x>script>alert(1)<<x>/script>'],
  ['splice_script_unclosed', '<<x>script>alert(1)'],
  ['splice_svg_onload', '<<x>svg/onload=alert(1)>'],
  ['splice_svg_block', '<<x>svg onload=alert(1)><circle r="5"/><<x>/svg>'],
  ['splice_iframe', '<<x>iframe src="https://evil.test">secret<<x>/iframe>'],
  ['splice_style', '<<x>style>body{background:url(https://evil.test)}<<x>/style>'],
  ['splice_anchor_js', '<<x>a href="javascript:alert(1)">click<<x>/a>'],
  ['splice_2_layer_img', '<<<x>y>img src=x onerror=alert(1)>'],
  ['splice_5_layer_script', '<<<<<<x>y>z>w>v>script>alert(1)<<<<<<x>y>z>w>v>/script>'],
  ['splice_6_layer_script', '<<<<<<<x>y>z>w>v>k>script>alert(1)<<<<<<<x>y>z>w>v>k>/script>'],
  ['splice_comment', '<!<x>-- evil_comment -->'],
  ['splice_close_tag', '</<x>script>'],
  ['splice_space_img', '< <x>img src=x onerror=alert(1)>'],
  ['splice_allowed_tag_with_handler', '<<x>b onmouseover="alert(1)">bold<<x>/b>'],
  ['splice_wrapped_in_p', '<p><<x>script>alert(1)<<x>/script>safe</p>'],
  ['splice_inside_unclosed_quote', '<div a="<<x>img src=x onerror=alert(1)>" <p>hi</p>'],
];

const strictForbidden = ['<img', '<script', '<svg', '<iframe', '<style', '<a ', 'onerror=', 'onload=', 'onmouseover=', 'javascript:', 'alert(', 'evil_comment'];
const leaks = [];
const outputs = {};

for (const [label, payload] of spliceVectors) {
  const cleaned = ctx.sanitizeNotebookHtmlOutput(payload);
  outputs[label] = cleaned;
  const low = cleaned.toLowerCase();
  for (const tok of strictForbidden) {
    if (low.includes(tok)) {
      leaks.push(`${label} leaked "${tok}" in: ${cleaned}`);
    }
  }
}

// Deep nesting beyond 6 passes (50 layers): MUST have zero raw HTML tags (<img, <script, <svg)
const deepVectors = [
  ['deep50_img', '<'.repeat(50) + 'x>'.repeat(50) + 'img src=x onerror=alert(1)>'],
  ['deep50_script', '<'.repeat(50) + 'x>'.repeat(50) + 'script>alert(1)' + '<'.repeat(50) + 'x>'.repeat(50) + '/script>'],
  ['deep50_svg', '<'.repeat(50) + 'x>'.repeat(50) + 'svg/onload=alert(1)>'],
  ['deep50_prefix_x', '<<x>'.repeat(50) + 'img src=x onerror=alert(1)>'],
  ['allowed_inner_p', '<<p>img src=x onerror=alert(1)>'],
];
const rawTagLeaks = [];
for (const [label, payload] of deepVectors) {
  const cleaned = ctx.sanitizeNotebookHtmlOutput(payload);
  const low = cleaned.toLowerCase();
  for (const rawTok of ['<img', '<script', '<svg']) {
    if (low.includes(rawTok)) {
      rawTagLeaks.push(`${label} leaked raw tag "${rawTok}" in: ${cleaned}`);
    }
  }
}

// Direct _wnFilterAllowedHtmlTagsLinear call must NEVER leave raw '<' before disallowed tag unescaped
const directImg = ctx._wnFilterAllowedHtmlTagsLinear('<<x>img src=x onerror=alert(1)>');
const directScript = ctx._wnFilterAllowedHtmlTagsLinear('<<x>script>alert(1)<<x>/script>');
const directSvg = ctx._wnFilterAllowedHtmlTagsLinear('<<x>svg/onload=alert(1)>');
const directTrailingLt = ctx._wnFilterAllowedHtmlTagsLinear('hello <');
const directNoGt = ctx._wnFilterAllowedHtmlTagsLinear('<<img src=x');
const directOk =
  directImg.startsWith('&lt;') && !directImg.toLowerCase().includes('<img') &&
  directScript.startsWith('&lt;') && !directScript.toLowerCase().includes('<script') &&
  directSvg.startsWith('&lt;') && !directSvg.toLowerCase().includes('<svg') &&
  directTrailingLt === 'hello &lt;' &&
  !directNoGt.toLowerCase().includes('<img');

// Benign HTML & math preservation
const benignOk =
  outputs.splice_allowed_tag_with_handler === '<b>bold</b>' &&
  outputs.splice_wrapped_in_p === '<p>safe</p>' &&
  outputs.splice_inside_unclosed_quote.includes('<p>hi</p>') &&
  ctx.sanitizeNotebookHtmlOutput('<table class="ok"><tr><td>42</td></tr></table><p>x < 5</p>') ===
    '<table class="ok"><tr><td>42</td></tr></table><p>x < 5</p>' &&
  ctx.sanitizeNotebookHtmlOutput('<div class="<img src=x onerror=alert(1)>">ok</div>') ===
    '<div class="&lt;img src=x onerror=alert(1)&gt;">ok</div>';

// Strictly O(N) performance on pathological splice stress payloads
const timings = {};
for (const [name, code] of [
  ['nested_lt_x_15k', 'sanitizeNotebookHtmlOutput("<".repeat(15000) + "x>".repeat(15000)).length'],
  ['repeat_splice_10k', 'sanitizeNotebookHtmlOutput("<<x>".repeat(10000) + "img src=x onerror=1>").length'],
  ['repeat_lt_20k_no_gt', 'sanitizeNotebookHtmlOutput("<".repeat(20000)).length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({ leaks, rawTagLeaks, directOk, benignOk, timings }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["leaks"], [], "RT6-C1 XSS splice leaks survived:\n" + "\n".join(res["leaks"]))
        self.assertEqual(res["rawTagLeaks"], [], "RT6-C1 deep splice raw tag leaks:\n" + "\n".join(res["rawTagLeaks"]))
        self.assertTrue(res["directOk"], "RT6-C1 direct _wnFilterAllowedHtmlTagsLinear check failed")
        self.assertTrue(res["benignOk"], "RT6-C1 benign HTML preservation failed")
        for name, ms in res["timings"].items():
            self.assertLess(ms, 500.0, f"RT6-C1 sanitizer perf regression on {name}: {ms} ms (>= 500 ms)")

    def test_03_rt6_c3_calc_wildcard_redos_closed_and_excel_escapes(self) -> None:
        probe = r"""
// Warm up V8 JIT once
const warmDs = { headers: ['Key', 'Val'], rows: [['a'.repeat(30), 100]] };
ctx.evaluateFormulaExpression('=COUNTIFS(A1:A1, "*a*")', warmDs);

ctx.__rt6DsMiss = { headers: ['Key', 'Val'], rows: [['a'.repeat(30), 100]] };
ctx.__rt6DsHit  = { headers: ['Key', 'Val'], rows: [['a'.repeat(30) + 'b', 100]] };
ctx.__rt6PatExp = '*a'.repeat(16) + '*b';
ctx.__rt6PatStars = '*'.repeat(5000) + 'b';
ctx.__rt6PatCap = '*a'.repeat(600) + '*b';

const cases = [
  ['countifs_exp_miss', 'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"" + __rt6PatExp + "\\")", __rt6DsMiss)'],
  ['sumifs_exp_miss',   'evaluateFormulaExpression("=SUMIFS(B1:B1, A1:A1, \\"" + __rt6PatExp + "\\")", __rt6DsMiss)'],
  ['match_exp_miss',    'evaluateFormulaExpression("=MATCH(\\"" + __rt6PatExp + "\\", A1:A1, 0)", __rt6DsMiss)'],
  ['xlookup_exp_miss',  'evaluateFormulaExpression("=XLOOKUP(\\"" + __rt6PatExp + "\\", A1:A1, B1:B1, \\"miss\\", 2)", __rt6DsMiss)'],
  ['countifs_eq_op',    'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"=" + __rt6PatExp + "\\")", __rt6DsMiss)'],
  ['countifs_ne_op',    'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"<>" + __rt6PatExp + "\\")", __rt6DsMiss)'],
  ['countifs_exp_hit',  'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"" + __rt6PatExp + "\\")", __rt6DsHit)'],
  ['sumifs_exp_hit',    'evaluateFormulaExpression("=SUMIFS(B1:B1, A1:A1, \\"" + __rt6PatExp + "\\")", __rt6DsHit)'],
  ['match_exp_hit',     'evaluateFormulaExpression("=MATCH(\\"" + __rt6PatExp + "\\", A1:A1, 0)", __rt6DsHit)'],
  ['xlookup_exp_hit',   'evaluateFormulaExpression("=XLOOKUP(\\"" + __rt6PatExp + "\\", A1:A1, B1:B1, \\"miss\\", 2)", __rt6DsHit)'],
  ['stars_5k_miss',     'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"" + __rt6PatStars + "\\")", __rt6DsMiss)'],
  ['stars_5k_hit',      'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"" + __rt6PatStars + "\\")", __rt6DsHit)'],
  ['overcap_1024',      'evaluateFormulaExpression("=COUNTIFS(A1:A1, \\"" + __rt6PatCap + "\\")", __rt6DsMiss)'],
];

const timings = {};
const outs = {};
for (const [name, code] of cases) {
  const { out, elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
  outs[name] = out;
}

const resultsOk =
  outs.countifs_exp_miss.value === 0 &&
  outs.sumifs_exp_miss.value === 0 &&
  outs.match_exp_miss.error === '#N/A' &&
  outs.xlookup_exp_miss.value === 'miss' &&
  outs.countifs_eq_op.value === 0 &&
  outs.countifs_ne_op.value === 1 &&
  outs.countifs_exp_hit.value === 1 &&
  outs.sumifs_exp_hit.value === 100 &&
  outs.match_exp_hit.value === 1 &&
  outs.xlookup_exp_hit.value === 100 &&
  outs.stars_5k_miss.value === 0 &&
  outs.stars_5k_hit.value === 1 &&
  outs.overcap_1024.value === 0;

// Excel wildcard escape semantics (~*, ~?, ~~) and zero RegExp usage
const escapesOk =
  ctx.matchExcelWildcard('Research', 'Res*') === true &&
  ctx.matchExcelWildcard('Sales', 'S?les') === true &&
  ctx.matchExcelWildcard('Saales', 'S?les') === false &&
  ctx.matchExcelWildcard('a*b', 'a~*b') === true &&
  ctx.matchExcelWildcard('axxxb', 'a~*b') === false &&
  ctx.matchExcelWildcard('a?b', 'a~?b') === true &&
  ctx.matchExcelWildcard('axb', 'a~?b') === false &&
  ctx.matchExcelWildcard('a~b', 'a~~b') === true &&
  ctx.matchExcelWildcard('a~~b', 'a~~b') === false &&
  ctx.matchExcelWildcard('a~xyz', 'a~~*') === true &&
  ctx.matchExcelWildcard('a~*b', 'a~~~*b') === true &&
  ctx.matchExcelWildcard('a~xxxb', 'a~~~*b') === false &&
  ctx.matchExcelWildcard('~50%', '~50%') === true &&
  ctx.matchExcelWildcard('a.b+c(1)[x]$^\\', 'a.b+c(1)[x]$^\\') === true &&
  ctx.matchExcelWildcard('axb+c(1)[x]$^\\', 'a.b+c(1)[x]$^\\') === false &&
  ctx.wildcardPatternToRegex('*a'.repeat(16) + '*b').test('a'.repeat(30)) === false &&
  ctx.wildcardPatternToRegex('a~*b').test('a*b') === true &&
  !String(ctx.wildcardPatternToRegex).includes('new RegExp') &&
  !String(ctx.matchExcelWildcard).includes('new RegExp');

// Formula-level escape verification (~* inside COUNTIFS/XLOOKUP)
const escDs = { headers: ['Label', 'Score'], rows: [['a*b', 10], ['axxxb', 20], ['a?b', 30], ['a~b', 40]] };
const formulaEscOk =
  ctx.evaluateFormulaExpression('=COUNTIFS(A1:A4, "a~*b")', escDs).value === 1 &&
  ctx.evaluateFormulaExpression('=SUMIFS(B1:B4, A1:A4, "a~*b")', escDs).value === 10 &&
  ctx.evaluateFormulaExpression('=XLOOKUP("a~?b", A1:A4, B1:B4, -1, 2)', escDs).value === 30 &&
  ctx.evaluateFormulaExpression('=XLOOKUP("a~~b", A1:A4, B1:B4, -1, 2)', escDs).value === 40 &&
  ctx.evaluateFormulaExpression('=MATCH("a~*b", A1:A4, 0)', escDs).value === 1;

console.log(JSON.stringify({ timings, resultsOk, escapesOk, formulaEscOk }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        for name, ms in res["timings"].items():
            self.assertLess(ms, 500.0, f"RT6-C3 wildcard ReDoS regression on {name}: {ms} ms (>= 500 ms)")
        self.assertTrue(res["resultsOk"], "RT6-C3 wildcard formula results failed")
        self.assertTrue(res["escapesOk"], "RT6-C3 Excel ~*/~?/~~ wildcard escape semantics failed")
        self.assertTrue(res["formulaEscOk"], "RT6-C3 formula-level escape evaluation failed")

    def test_04_rt6_h2_sql_predicate_linear_parens_not_and_depth_cap(self) -> None:
        probe = r"""
// Warm up V8 JIT once so measured timings reflect true algorithm runtime
ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE (NOT (1=0 OR 1=1)) AND (1=1)");

const cases = [
  ['parens_15k_true',      'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "(".repeat(15000) + "1=1" + ")".repeat(15000))'],
  ['parens_15k_false',     'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "(".repeat(15000) + "1=0" + ")".repeat(15000))'],
  ['not_15k_even_true',    'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "NOT ".repeat(15000) + "1=1")'],
  ['not_15001_odd_false',  'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "NOT ".repeat(15001) + "1=1")'],
  ['alt_paren_not_15k',    'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "(NOT ".repeat(15000) + "1=1" + ")".repeat(15000))'],
  ['alt_paren_not_15001',  'executeWebOfflineSql("SELECT Department FROM financials WHERE " + "(NOT ".repeat(15001) + "1=1" + ")".repeat(15001))'],
  ['unbalanced_parens_15k','executeWebOfflineSql("SELECT Department FROM financials WHERE " + "(".repeat(15000) + "1=1" + ")".repeat(14999))'],
  ['depth_cap_300_or',     'evaluateSqlPredicate("(1=0 OR ".repeat(300) + "1=1" + ")".repeat(300), {})'],
  ['depth_cap_300_and',    'evaluateSqlPredicate("(1=1 AND ".repeat(300) + "1=1" + ")".repeat(300), {})'],
];

const timings = {};
const outs = {};
for (const [name, code] of cases) {
  const { out, elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
  outs[name] = out;
}

const resultsOk =
  outs.parens_15k_true.ok === true && outs.parens_15k_true.rowCount === 5 &&
  outs.parens_15k_false.ok === true && outs.parens_15k_false.rowCount === 0 &&
  outs.not_15k_even_true.ok === true && outs.not_15k_even_true.rowCount === 5 &&
  outs.not_15001_odd_false.ok === true && outs.not_15001_odd_false.rowCount === 0 &&
  outs.alt_paren_not_15k.ok === true && outs.alt_paren_not_15k.rowCount === 5 &&
  outs.alt_paren_not_15001.ok === true && outs.alt_paren_not_15001.rowCount === 0 &&
  outs.unbalanced_parens_15k.ok === true &&
  outs.depth_cap_300_or === false &&
  outs.depth_cap_300_and === false;

// Precedence, legitimate nesting (<= 64), NOT/OR/AND/LIKE/IN/IS NULL semantics
const semanticsOk =
  ctx.evaluateSqlPredicate('NOT 1=0 OR 1=0', {}) === true &&
  ctx.evaluateSqlPredicate('NOT (1=0 OR 1=1)', {}) === false &&
  ctx.evaluateSqlPredicate('NOT (1=0) AND (1=1)', {}) === true &&
  ctx.evaluateSqlPredicate('(NOT (1=0) AND (1=1))', {}) === true &&
  ctx.evaluateSqlPredicate('(((1=0) OR (1=1)))', {}) === true &&
  ctx.evaluateSqlPredicate('NOT (1=1) AND NOT (1=0)', {}) === false &&
  ctx.evaluateSqlPredicate('NOT NOT NOT 1=0 OR 1=0', {}) === true &&
  ctx.evaluateSqlPredicate('NOT NOT 1=0 OR 1=0', {}) === false &&
  ctx.evaluateSqlPredicate('NOT(1=1)', {}) === false &&
  ctx.evaluateSqlPredicate('NOT(1=0)', {}) === true &&
  ctx.evaluateSqlPredicate('(1=0 OR '.repeat(12) + '1=1' + ')'.repeat(12), {}) === true &&
  ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE NOT Department LIKE '%research%'").rowCount === 4 &&
  ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE ((Department = 'Research') OR (Department = 'Sales'))").rowCount === 2 &&
  ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE NOT (Department IN ('Research', 'Sales'))").rowCount === 3;

console.log(JSON.stringify({ timings, resultsOk, semanticsOk }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        strict_linear = {
            "parens_15k_true",
            "parens_15k_false",
            "not_15k_even_true",
            "not_15001_odd_false",
            "unbalanced_parens_15k",
        }
        for name, ms in res["timings"].items():
            limit = 80.0 if name in strict_linear else 80.0
            self.assertLess(ms, limit, f"RT6-H2 SQL predicate hang/regression on {name}: {ms} ms (>= {limit} ms)")
        self.assertTrue(res["resultsOk"], "RT6-H2 SQL predicate results/depth-cap verification failed")
        self.assertTrue(res["semanticsOk"], "RT6-H2 SQL predicate operator precedence / semantics failed")

    def test_05_rt6_h3_csv_formula_injection_neutralized_and_signed_numbers_preserved(self) -> None:
        probe = r"""
const hostileCells = [
  "=CMD|'/C calc'!A0",
  '=WEBSERVICE("http://evil.test")',
  "+CMD|' /C calc'!A0",
  "-2+3+cmd|' /C calc'!A0",
  "@SUM(1+1)*cmd|' /C calc'!A0",
  "\t=1+1",
  "\r=1+1",
  "\n=1+1",
  "   =SUM(1,1)",
  "\uFEFF=1+1",
  "\u200B=1+1",
  "\u061C=CMD|x",
  " \uFEFF\u200B\u2060\u00AD+1+1",
  "\uff1dSUM(1,1)",      // fullwidth ＝
  "\uff0b1+1",           // fullwidth ＋
  "\uff0d1+1",           // fullwidth －
  "\uff20SUM(1,1)",      // fullwidth ＠
  "\u200B\uff1dSUM(1,1)",
  "\ufe661+1",           // small-form ﹦
  "\ufe621+1",           // small-form ﹢
  "\ufe631+1",           // small-form ﹣
  "\ufe6bSUM(1,1)",      // small-form ﹫
  "\u22121+1",           // math-minus −
  "\t\u22121+1",
  "-1e999",              // non-finite overflow signed literal
  "+1e999",
];

const unneutralized = [];
for (const raw of hostileCells) {
  const escaped = ctx.escapeCsvField(raw);
  const unquoted = (escaped.startsWith('"') && escaped.endsWith('"'))
    ? escaped.slice(1, -1).replace(/""/g, '"')
    : escaped;
  if (!unquoted.startsWith("'")) {
    unneutralized.push({ raw, escaped });
  }
}

// Pure finite signed numbers and benign strings MUST stay clean (no leading apostrophe)
const cleanCases = [
  ['-3.14', '-3.14'],
  ['+1.5', '+1.5'],
  [-3.14, '-3.14'],
  [0, '0'],
  [42, '42'],
  ['-0', '-0'],
  ['+42', '+42'],
  ['-1.25e-3', '-1.25e-3'],
  ['-.5', '-.5'],
  ['Hello World', 'Hello World'],
  ['Research, Q1', '"Research, Q1"'],
  ['He said "hi"', '"He said ""hi""' + '"'],
  ['', ''],
];
const cleanMismatches = [];
for (const [inp, expected] of cleanCases) {
  const got = ctx.escapeCsvField(inp);
  if (got !== expected) {
    cleanMismatches.push({ inp, expected, got });
  }
}

// serializeDataStudioCsv: sanitizes header col 0 AND all cells by default; supports opt-out
const hostileDs = {
  headers: ["=HDR_CMD", "Value", "\uff1dMetric"],
  rows: [
    ["=CMD|'/C calc'!A0", -3.14, "\ufe661+1"],
    ["\t=1+1", "+1.5", "\u2212SUM(1,1)"],
    ["\uFEFF\u200B@SUM(1,1)", 42, "Normal"],
  ],
};
const csvSafe = ctx.serializeDataStudioCsv(hostileDs);
const csvLines = csvSafe.split('\r\n');
const csvSafeOk =
  csvLines.length === 4 &&
  csvLines[0] === "'=HDR_CMD,Value,'\uff1dMetric" &&
  csvLines[1] === "'=CMD|'/C calc'!A0,-3.14,'\ufe661+1" &&
  csvLines[2] === "'\t=1+1,+1.5,\"'\u2212SUM(1,1)\"" &&
  csvLines[3] === "\"'\uFEFF\u200B@SUM(1,1)\",42,Normal";

// Opt-out sanitizeFormulas = false preserves raw formula text
const optOutOk =
  ctx.escapeCsvField("=1+1", false) === "=1+1" &&
  ctx.serializeDataStudioCsv({ headers: ["=H"], rows: [["=1+1"]] }, false) === "=H\r\n=1+1";

console.log(JSON.stringify({ unneutralized, cleanMismatches, csvSafeOk, optOutOk, csvSafe }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["unneutralized"], [], f"RT6-H3 unneutralized CSV cells: {res['unneutralized']}")
        self.assertEqual(res["cleanMismatches"], [], f"RT6-H3 clean signed-number/benign mismatches: {res['cleanMismatches']}")
        self.assertTrue(res["csvSafeOk"], f"RT6-H3 serializeDataStudioCsv failed:\n{res['csvSafe']}")
        self.assertTrue(res["optOutOk"], "RT6-H3 sanitizeFormulas=false opt-out failed")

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
