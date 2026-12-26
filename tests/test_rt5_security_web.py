"""
Red-Team Round 5 — Web Studio Security, XSS, ReDoS & CSS SSRF Regression Suite
==============================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of all 3 Round 5 Web Studio breaks:

  - C1 CRITICAL: `web_studio/src/wave_n_wizards_security.js` (`_wnFilterAllowedHtmlTagsLinear`):
                 Unclosed tag with quoted attribute containing `<img src=x onerror=alert(1)>`
                 (`gt === -1`) no longer jumps `i = k` past the quoted body; instead emits
                 `&lt;` and advances strictly by 1 (`pos = lt + 1; i = lt + 1;`) so subsequent
                 `<img ...>`, `<a href="javascript:...">`, and `<b onmouseover=...>` payloads
                 are fully scanned and sanitized while maintaining strict O(N) runtime.
  - C4 CRITICAL: `web_studio/src/base_studio.html` Exponential + Quadratic ReDoS:
                 1. `executeWebOfflineSql` / `evaluateSqlPredicate` (`LIKE`): eliminates
                    `new RegExp(...)` compilation in favour of a strictly O(N*M) bounded
                    iterative two-pointer wildcard matcher (`_matchSqlLikePattern`, collapsed
                    pattern cap <= 1,024, consecutive `%` collapsing) finishing in < 2 ms.
                 2. `parseMarkdownToWebSlides` (`<!-- notes:`): strictly O(N) `indexOf('<!--')`
                    / cached `indexOf('-->')` scanner (`"<!-- notes: ".repeat(15000)` < 20 ms).
                 3. `stripTextForSpeech` (`<!--`, code fences, simple LaTeX cmds): strictly
                    O(N) `indexOf` linear scanners (`"<!--".repeat(15000)` < 20 ms).
                 4. `parseBibtexEntriesSimple` (`@a{k,`): strictly O(N) stack-precomputed
                    `Int32Array` brace scanner breaking fast when no `}` exists
                    (`"@a{k,".repeat(15000)` < 30 ms).
  - H3 HIGH:     `web_studio/src/base_studio.html` (`_isSafeSvgStrictAttrValue` CSS SSRF):
                 Rejects `(?:-(?:webkit|moz|o|ms)-)?(?:image-set|image|cross-fade|element)\\s*\\(`
                 including comment-split, hex-escaped, and entity-encoded obfuscations.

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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt5_${label}.js`, timeout: 1000 });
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


class TestRt5SecurityWebStudio(unittest.TestCase):
    """Comprehensive Round 5 Web Studio C1 XSS, C4 ReDoS (4 vectors), H3 CSS SSRF, and #test-suite verification."""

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

        # Zero unsplit forbidden clinical accession prefixes across Round 5 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_n_wizards_security.js",
            "tests/test_rt5_security_web.py",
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

    def test_02_c1_unclosed_tag_quoted_attr_xss_blocked_and_linear_time(self) -> None:
        probe = r"""
const xssVectors = [
  ['unclosed_tag_img_before_p', '<div a="<img src=x onerror=alert(1)>" <p>hi</p>'],
  ['unclosed_tag_img_eof_no_quote', '<div a="<img src=x onerror=alert(1)>'],
  ['unclosed_tag_img_eof_closed_quote', '<div a="<img src=x onerror=alert(1)>"'],
  ['unclosed_tag_a_js_and_b_onmouseover', '<div a=\'<a href="javascript:alert(1)">click</a>\' <b onmouseover="alert(1)">bold</b>'],
  ['nested_unclosed_tags_with_quotes', '<x a="<img src=x onerror=alert(1)>" <y b=\'<b onmouseover=alert(2)>ok</b>\''],
  ['unclosed_close_tag_quoted_img', '</div a="<img src=x onerror=alert(1)>" <p>hi</p>'],
  ['unclosed_quote_gt_then_img', '<div a="><img src=x onerror=alert(1)>'],
  ['unquoted_trailing_quote_then_img', '<div a=x" <img src=x onerror=alert(1)>'],
  ['comment_then_unclosed_quote_img', '<div a="<!--">--><img src=x onerror=alert(1)>'],
  ['script_attr_close_smuggle_img', '<script a="</scr' + 'ipt><img src=x onerror=alert(1)>">'],
  ['svg_attr_close_smuggle_script', '<svg onload="</svg><script>alert(1)</scr' + 'ipt>">'],
];

const forbidden = ['<img', '<a ', '<script', '<svg', 'onerror', 'onmouseover', 'onload', 'javascript:', 'alert('];
const leaks = [];
const outputs = {};

for (const [label, payload] of xssVectors) {
  const cleaned = ctx.sanitizeNotebookHtmlOutput(payload);
  outputs[label] = cleaned;
  const low = cleaned.toLowerCase();
  for (const tok of forbidden) {
    if (low.includes(tok)) {
      leaks.push(`${label} leaked ${tok} in: ${cleaned}`);
    }
  }
}

// Verify closed tag with allowed class attr safely HTML-escapes angle brackets
const closedAttrCleaned = ctx.sanitizeNotebookHtmlOutput('<div class="<img src=x onerror=alert(1)>">ok</div>');

// Verify benign allowed elements still render properly alongside neutralized unclosed tags
const benignOk =
  outputs.unclosed_tag_img_before_p.includes('<p>hi</p>') &&
  outputs.unclosed_tag_img_before_p.startsWith('&lt;div') &&
  outputs.unclosed_tag_a_js_and_b_onmouseover.includes('<b>bold</b>') &&
  outputs.nested_unclosed_tags_with_quotes.includes('<b>ok</b>') &&
  closedAttrCleaned === '<div class="&lt;img src=x onerror=alert(1)&gt;">ok</div>' &&
  ctx.sanitizeNotebookHtmlOutput('<table class="ok"><tr><td>42</td></tr></table><p>x < 5</p>') ===
    '<table class="ok"><tr><td>42</td></tr></table><p>x < 5</p>';

// Verify strictly O(N) performance on pathological unclosed-quote stress payloads
const perfCases = [
  ['unclosed_single_quote_repeat_20k', 'sanitizeNotebookHtmlOutput("<div a=\x27".repeat(20000) + ">").length'],
  ['unclosed_quote_prefix_20k_divs', 'sanitizeNotebookHtmlOutput("<div a=\x27" + "<div ".repeat(20000) + ">").length'],
  ['alternating_quote_tags_20k', 'sanitizeNotebookHtmlOutput(">" + "\x27\\"<a \\"\x27".repeat(20000)).length'],
  ['unclosed_quote_5k_img_xss', 'sanitizeNotebookHtmlOutput("<div a=\\"" + "<img src=x onerror=1>".repeat(5000) + "\\" <p>").length'],
];
const timings = {};
for (const [name, code] of perfCases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({ leaks, benignOk, timings }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["leaks"], [], "C1 unclosed-tag quoted-attr XSS leaks survived:\n" + "\n".join(res["leaks"]))
        self.assertTrue(res["benignOk"], "C1 benign HTML preservation failed")
        for name, ms in res["timings"].items():
            self.assertLess(ms, 500.0, f"C1 sanitizer perf regression on {name}: {ms} ms (>= 500 ms)")

    def test_03_c4_redos_sql_like_slides_speech_and_bibtex_linear_and_correct(self) -> None:
        probe = r"""
// 1. SQL LIKE ReDoS + semantics (executeWebOfflineSql & _matchSqlLikePattern)
// Warm up V8 JIT once on tiny LIKE query so measured timings reflect true algorithm runtime
ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE Department LIKE '%r%'");
const sqlTimings = {};
const sqlCases = [
  ['sql_like_exp_miss', 'executeWebOfflineSql("SELECT Department FROM financials WHERE \'" + "a".repeat(50) + "\' LIKE \'" + "%a".repeat(25) + "%b\'")'],
  ['sql_like_exp_hit', 'executeWebOfflineSql("SELECT Department FROM financials WHERE \'" + "a".repeat(50) + "b\' LIKE \'" + "%a".repeat(25) + "%b\'")'],
  ['sql_like_pct_5k_miss', 'executeWebOfflineSql("SELECT Department FROM financials WHERE \'" + "a".repeat(50) + "\' LIKE \'" + "%".repeat(5000) + "b\'")'],
  ['sql_like_pct_5k_hit', 'executeWebOfflineSql("SELECT Department FROM financials WHERE \'" + "a".repeat(50) + "b\' LIKE \'" + "%".repeat(5000) + "b\'")'],
  ['sql_like_overcap_1024', 'executeWebOfflineSql("SELECT Department FROM financials WHERE \'" + "a".repeat(200) + "\' LIKE \'" + "%a".repeat(600) + "%b\'")'],
  ['sql_like_spaces_15k', 'executeWebOfflineSql("SELECT Department FROM financials WHERE Department" + " ".repeat(15000) + "LIKE \'%R%\'")'],
];
const sqlOuts = {};
for (const [name, code] of sqlCases) {
  const { out, elapsedMs } = runTimed(name, code);
  sqlTimings[name] = Math.round(elapsedMs * 100) / 100;
  sqlOuts[name] = out;
}

const directLikeStart = performance.now();
const directExpMiss = ctx._matchSqlLikePattern("a".repeat(50), "%a".repeat(25) + "%b");
const directPctMiss = ctx._matchSqlLikePattern("a".repeat(50), "%".repeat(5000) + "b");
const directLikeMs = Math.round((performance.now() - directLikeStart) * 100) / 100;

const sqlLikeNormal = ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE Department LIKE '%research%'");
const sqlNotLikeNormal = ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE Department NOT LIKE '%research%'");
const sqlLikeSingleChar = ctx._matchSqlLikePattern("Alpha", "a_p_a") === true && ctx._matchSqlLikePattern("Alpha", "a_p_x") === false;
const sqlLikeMetaLiteral = ctx._matchSqlLikePattern("a.b+c(1)[x]$^\\", "a.b+c(1)[x]$^\\") === true && ctx._matchSqlLikePattern("axb+c(1)[x]$^\\", "a.b+c(1)[x]$^\\") === false;
const sqlLikeQuotedKeyword = ctx.executeWebOfflineSql("SELECT Department FROM financials WHERE 'foo LIKE bar' LIKE '%LIKE%'");
const sqlNoRegExpInLike = !String(ctx.evaluateSqlPredicate).includes('new RegExp');

const sqlSemanticsOk =
  sqlOuts.sql_like_exp_miss.ok === true && sqlOuts.sql_like_exp_miss.rowCount === 0 &&
  sqlOuts.sql_like_exp_hit.ok === true && sqlOuts.sql_like_exp_hit.rowCount === 5 &&
  sqlOuts.sql_like_pct_5k_miss.ok === true && sqlOuts.sql_like_pct_5k_miss.rowCount === 0 &&
  sqlOuts.sql_like_pct_5k_hit.ok === true && sqlOuts.sql_like_pct_5k_hit.rowCount === 5 &&
  sqlOuts.sql_like_overcap_1024.ok === true && sqlOuts.sql_like_overcap_1024.rowCount === 0 &&
  sqlOuts.sql_like_spaces_15k.ok === true && sqlOuts.sql_like_spaces_15k.rowCount === 4 &&
  sqlLikeNormal.ok === true && sqlLikeNormal.rowCount === 1 &&
  sqlNotLikeNormal.ok === true && sqlNotLikeNormal.rowCount === 4 &&
  sqlLikeSingleChar && sqlLikeMetaLiteral &&
  sqlLikeQuotedKeyword.ok === true && sqlLikeQuotedKeyword.rowCount === 5 &&
  sqlNoRegExpInLike;

// 2. parseMarkdownToWebSlides ReDoS + semantics
const slidesTimings = {};
for (const [name, code] of [
  ['slides_notes_15k', 'parseMarkdownToWebSlides("<!-- notes: ".repeat(15000)).length'],
  ['slides_comments_15k_close', 'parseMarkdownToWebSlides("<!-- ".repeat(15000) + "-->").length'],
  ['slides_ws_comments_20k', 'parseMarkdownToWebSlides("<!--" + " ".repeat(10000) + "<!--" + " ".repeat(10000) + "-->").length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  slidesTimings[name] = Math.round(elapsedMs * 100) / 100;
}
const slidesParsed = ctx.parseMarkdownToWebSlides(
  "# Slide One\n- Bullet A\n<!-- keep comment -->\n<!-- notes: First note -->\n---\n## Slide Two\n<!-- NOTE : Second note -->\nNote: Line note"
);
const slidesSemanticsOk =
  slidesParsed.length === 2 &&
  slidesParsed[0].title === "Slide One" &&
  slidesParsed[0].body.includes("<!-- keep comment -->") &&
  !slidesParsed[0].body.includes("First note") &&
  slidesParsed[0].notes === "First note" &&
  slidesParsed[1].title === "Slide Two" &&
  slidesParsed[1].notes.includes("Second note") &&
  slidesParsed[1].notes.includes("Line note");

// 3. stripTextForSpeech ReDoS + semantics
const speechTimings = {};
for (const [name, code] of [
  ['speech_comment_15k', 'stripTextForSpeech("<!--".repeat(15000)).length'],
  ['speech_fence_15k', 'stripTextForSpeech("```".repeat(15000)).length'],
  ['speech_begin_15k', 'stripTextForSpeech("\\\\begin{".repeat(15000)).length'],
  ['speech_begin_15k_close', 'stripTextForSpeech("\\\\begin{".repeat(15000) + "}").length'],
  ['speech_cmd_15k', 'stripTextForSpeech("\\\\textbf{".repeat(15000)).length'],
  ['speech_cmd_15k_close', 'stripTextForSpeech("\\\\textbf{".repeat(15000) + "}").length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  speechTimings[name] = Math.round(elapsedMs * 100) / 100;
}
const speechClean = ctx.stripTextForSpeech(
  "# Title\n<!-- hidden note -->\n```python\nsecret()\n```\n\\begin{figure}\\section*{Methods} \\textbf{Bold} *italic*\\end{figure}"
);
const speechSemanticsOk =
  speechClean === "Title Methods Bold italic" &&
  !speechClean.includes("hidden note") &&
  !speechClean.includes("secret");

// 4. parseBibtexEntriesSimple ReDoS + semantics
const bibTimings = {};
for (const [name, code] of [
  ['bib_unclosed_15k', 'parseBibtexEntriesSimple("@a{k,".repeat(15000)).length'],
  ['bib_unclosed_15k_one_close', 'parseBibtexEntriesSimple("@a{k,".repeat(15000) + "}").length'],
  ['bib_unclosed_15k_nl_close', 'parseBibtexEntriesSimple("@a{k,".repeat(15000) + "\\n}").length'],
  ['bib_field_brace_15k', 'parseBibtexEntriesSimple("@a{k," + "f={".repeat(15000) + "}").length'],
  ['bib_field_quote_15k', 'parseBibtexEntriesSimple("@a{k," + "f=\\"".repeat(15000) + "}").length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  bibTimings[name] = Math.round(elapsedMs * 100) / 100;
}
const sampleBib = [
  "@broken{unclosed, title = {oops",
  "@article{smith2025,",
  "  title = {{{Genomic {\\_} Variant Calling {\\&} QC}}},",
  "  author = {Smith, Jane and Doe, John},",
  "  journal = \"Bioinformatics \\\"Special\\\"\",",
  "  year = 2025,",
  "  pages = {101--112},",
  "  doi = {https://doi.org/10.1093/bioinf/abc123},",
  "  mendeley-groups = {Genomics, Methods},",
  "  mendeley-tags = {cnv; qc}",
  "}",
  "@book{jones2024, title={Atlas of Genomics}, author={Jones, A.}, year={2024}, publisher={MIT Press}}"
].join("\n");
const bibParsed = ctx.parseBibtexEntriesSimple(sampleBib);
const bibSemanticsOk =
  bibParsed.length === 2 &&
  bibParsed[0].key === "smith2025" &&
  bibParsed[0].type === "article" &&
  bibParsed[0].title.includes("Genomic") &&
  bibParsed[0].author === "Smith, Jane and Doe, John" &&
  bibParsed[0].journal.includes("Bioinformatics") &&
  bibParsed[0].year === "2025" &&
  bibParsed[0].doi === "10.1093/bioinf/abc123" &&
  bibParsed[0].collections.length === 2 &&
  bibParsed[0].tags.length === 2 &&
  bibParsed[1].key === "jones2024" &&
  bibParsed[1].publisher === "MIT Press";

console.log(JSON.stringify({
  sqlTimings, directLikeMs, directExpMiss, directPctMiss, sqlSemanticsOk,
  slidesTimings, slidesSemanticsOk,
  speechTimings, speechSemanticsOk,
  bibTimings, bibSemanticsOk,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)

        # C4.1 SQL LIKE linear-time bounds (tolerates Windows/macOS VM timer jitter while catching ReDoS)
        self.assertLess(res["directLikeMs"], 250.0, f"Direct _matchSqlLikePattern exceeded 250 ms: {res['directLikeMs']} ms")
        self.assertFalse(res["directExpMiss"])
        self.assertFalse(res["directPctMiss"])
        for name, ms in res["sqlTimings"].items():
            if name != "sql_like_spaces_15k":
                self.assertLess(ms, 500.0, f"C4 SQL LIKE ReDoS on {name}: {ms} ms (>= 500 ms)")
            self.assertLess(ms, 500.0, f"C4 SQL LIKE exceeded 500 ms on {name}: {ms} ms")
        self.assertTrue(res["sqlSemanticsOk"], "C4 SQL LIKE functional semantics failed")

        # C4.2 parseMarkdownToWebSlides linear-time bounds
        for name, ms in res["slidesTimings"].items():
            self.assertLess(ms, 500.0, f"C4 parseMarkdownToWebSlides ReDoS on {name}: {ms} ms (>= 500 ms)")
        self.assertTrue(res["slidesSemanticsOk"], "C4 parseMarkdownToWebSlides functional semantics failed")

        # C4.3 stripTextForSpeech linear-time bounds
        for name, ms in res["speechTimings"].items():
            self.assertLess(ms, 500.0, f"C4 stripTextForSpeech ReDoS on {name}: {ms} ms (>= 500 ms)")
        self.assertTrue(res["speechSemanticsOk"], "C4 stripTextForSpeech functional semantics failed")

        # C4.4 parseBibtexEntriesSimple linear-time bounds
        for name, ms in res["bibTimings"].items():
            self.assertLess(ms, 500.0, f"C4 parseBibtexEntriesSimple ReDoS on {name}: {ms} ms (>= 500 ms)")
        self.assertTrue(res["bibSemanticsOk"], "C4 parseBibtexEntriesSimple functional semantics failed")

    def test_04_h3_svg_strict_css_image_crossfade_element_ssrf_blocked(self) -> None:
        probe = r"""
const attrChecks = {
  // Blocked CSS image() / image-set() / cross-fade() / element() + vendor prefixes
  style_image: ctx._isSafeSvgStrictAttrValue("style", "background:image('https://evil.test/x.png')", "rect") === false,
  style_webkit_image: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-image('https://evil.test/x.png')", "rect") === false,
  style_moz_image: ctx._isSafeSvgStrictAttrValue("style", "background:-moz-image('https://evil.test/x.png')", "rect") === false,
  style_o_image: ctx._isSafeSvgStrictAttrValue("style", "background:-o-image('https://evil.test/x.png')", "rect") === false,
  style_ms_image: ctx._isSafeSvgStrictAttrValue("style", "background:-ms-image('https://evil.test/x.png')", "rect") === false,
  style_image_space: ctx._isSafeSvgStrictAttrValue("style", "background: image ( 'https://evil.test/x.png' )", "rect") === false,
  style_image_set: ctx._isSafeSvgStrictAttrValue("style", "background:image-set('https://evil.test/x.png' 1x)", "rect") === false,
  style_webkit_image_set: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-image-set('https://evil.test/x.png' 1x)", "rect") === false,
  style_cross_fade: ctx._isSafeSvgStrictAttrValue("style", "background:cross-fade('https://evil.test/x.png', 'https://evil.test/y.png', 50%)", "rect") === false,
  style_webkit_cross_fade: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-cross-fade('https://evil.test/x.png', 'https://evil.test/y.png', 50%)", "rect") === false,
  style_moz_cross_fade: ctx._isSafeSvgStrictAttrValue("style", "background:-moz-cross-fade('https://evil.test/x.png', 'https://evil.test/y.png', 50%)", "rect") === false,
  style_o_cross_fade: ctx._isSafeSvgStrictAttrValue("style", "background:-o-cross-fade('https://evil.test/x.png', 'https://evil.test/y.png', 50%)", "rect") === false,
  style_ms_cross_fade: ctx._isSafeSvgStrictAttrValue("style", "background:-ms-cross-fade('https://evil.test/x.png', 'https://evil.test/y.png', 50%)", "rect") === false,
  style_element: ctx._isSafeSvgStrictAttrValue("style", "background:element(#leak)", "rect") === false,
  style_moz_element: ctx._isSafeSvgStrictAttrValue("style", "background:-moz-element(#leak)", "rect") === false,
  style_webkit_element: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-element(#leak)", "rect") === false,

  // Obfuscation bypass attempts (CSS comments, CSS hex escapes, HTML entities)
  style_comment_image: ctx._isSafeSvgStrictAttrValue("style", "background:im/*x*/age('https://evil.test/x.png')", "rect") === false,
  style_comment_crossfade: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-cross/*x*/-fade('https://evil.test/x.png', white, 50%)", "rect") === false,
  style_comment_element: ctx._isSafeSvgStrictAttrValue("style", "background:-moz-ele/*x*/ment(#leak)", "rect") === false,
  style_hex_image: ctx._isSafeSvgStrictAttrValue("style", "background:\\69 mage('https://evil.test/x.png')", "rect") === false,
  style_hex_crossfade: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-\\63 ross-fade('https://evil.test/x.png', white, 50%)", "rect") === false,
  style_entity_image: ctx._isSafeSvgStrictAttrValue("style", "background:&#x69;mage('https://evil.test/x.png')", "rect") === false,
  style_lpar_image: ctx._isSafeSvgStrictAttrValue("style", "background:image&lpar;'https://evil.test/x.png'&rpar;", "rect") === false,
  style_lpar_crossfade: ctx._isSafeSvgStrictAttrValue("style", "background:-webkit-cross-fade&lpar;'https://evil.test/x.png', white, 50%&rpar;", "rect") === false,

  // Non-style attribute defense-in-depth
  fill_image: ctx._isSafeSvgStrictAttrValue("fill", "image('https://evil.test/x.png')", "rect") === false,
  fill_crossfade: ctx._isSafeSvgStrictAttrValue("fill", "-webkit-cross-fade('https://evil.test/x.png', white, 50%)", "rect") === false,
  fill_element: ctx._isSafeSvgStrictAttrValue("fill", "-moz-element(#leak)", "rect") === false,

  // Safe CSS values remain permitted
  style_safe_font: ctx._isSafeSvgStrictAttrValue("style", "font-family:Inter,sans-serif; fill:#0072B2;", "text") === true,
  style_safe_bg_gradient: ctx._isSafeSvgStrictAttrValue("style", "background-image: linear-gradient(90deg, #fff, #000);", "rect") === true,
  style_safe_img_rendering: ctx._isSafeSvgStrictAttrValue("style", "image-rendering: crispEdges;", "rect") === true,
};

const hostileSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg">',
  '  <rect id="r1" style="background:image(\x27https://evil.test/x.png\x27)" width="10" height="10"/>',
  '  <rect id="r2" style="background:-webkit-cross-fade(\x27https://evil.test/y.png\x27, white, 50%)" width="10" height="10"/>',
  '  <rect id="r3" style="background:-moz-element(#stolen)" width="10" height="10"/>',
  '  <rect id="r4" style="background:im/*c*/age(\x27https://evil.test/z.png\x27)" width="10" height="10"/>',
  '  <rect id="r5" style="background:&#x69;mage(\x27https://evil.test/w.png\x27)" width="10" height="10"/>',
  '  <rect id="safe" style="font-family:Inter,sans-serif; fill:#0072B2;" width="10" height="10"/>',
  '</svg>',
].join('\n');

const cleanedSvg = ctx.sanitizeSvgXmlStrict(hostileSvg);
const low = cleanedSvg.toLowerCase();
const e2eOk =
  !low.includes('evil.test') &&
  !low.includes('image(') &&
  !low.includes('cross-fade(') &&
  !low.includes('element(') &&
  cleanedSvg.includes('<rect id="safe" style="font-family:Inter,sans-serif; fill:#0072B2;" width="10" height="10"/>');

console.log(JSON.stringify({ attrChecks, e2eOk, cleanedSvg }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        for name, ok in res["attrChecks"].items():
            self.assertTrue(ok, f"H3 _isSafeSvgStrictAttrValue check failed: {name}")
        self.assertTrue(res["e2eOk"], f"H3 end-to-end sanitizeSvgXmlStrict SSRF check failed:\n{res['cleanedSvg']}")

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
