"""
Red-Team Round 7 — Web Studio SVG Presentation-Attr CSS Escape/Comment SSRF Regression Suite
============================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of Round 7 Web Studio breaks:

  - RT7-H1 HIGH:
      1. `web_studio/src/base_studio.html` (`_isSafeSvgStrictAttrValue`,
         `sanitizeSvgXmlStrict`, `sanitizeBaseSvgForEmbedding`): Always applies linear
         CSS `/*...*/` comment stripping (`_stripCssCommentsLinear`) and CSS `\\hex`
         escape decoding (`_decodeCssEscapesLinear`) across ALL SVG presentation /
         URL-bearing attributes (`fill`, `stroke`, `filter`, `clip-path`, `mask`,
         `marker*`, `cursor`, `shape-inside`, `shape-subtract`, `offset-path`,
         `background*`, plus ANY attribute value containing `\\` or `/*` or `url(`/`image`),
         blocking CSS escape/comment-obfuscated `url(...)`, `image(...)`, `image-set(...)`,
         `cross-fade(...)`, `element(...)`, and `src(...)` SSRF vectors while preserving
         benign `fill="url(#grad1)"` and `fill="#1b4332"` in strictly O(N) linear time.
      2. `web_studio/src/wave_m2_explorer.js` (`m2IsSafeSvgAttrValue`,
         `m2SanitizeSvgAllowlistXml`, `sanitizeSvgForExplorerPreview`): Applies the exact
         same linear CSS comment stripping + CSS `\\hex` escape decoding across ALL
         presentation/style/generic SVG attributes and blocks vendor-prefixed/standard
         `image-set(`, `image(`, `cross-fade(`, `element(` and non-`#` `url(...)`.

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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt7_${label}.js`, timeout: 1000 });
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


class TestRt7SecurityWebStudio(unittest.TestCase):
    """Round 7 Web Studio RT7-H1 SVG presentation-attribute CSS escape/comment SSRF regression suite."""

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
        m2_txt = (REPO_ROOT / "web_studio/src/wave_m2_explorer.js").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"</script(?=[\s/>])", m2_txt, re.IGNORECASE),
            "Premature script-close token in web_studio/src/wave_m2_explorer.js",
        )

        # Zero unsplit forbidden clinical accession prefixes across Round 7 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_m2_explorer.js",
            "tests/test_rt6_security_web.py",
            "tests/test_rt7_security_web.py",
        ]
        for rel in owned_files:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

    def test_02_rt7_h1_base_studio_svg_presentation_attr_css_escape_comment_ssrf(self) -> None:
        probe = r"""
const blockedCases = [
  // Exact RT7-H1 PoC vectors
  ['fill_hex_url', 'fill', '\\75 rl(https://evil.test/hex.svg#g)', 'rect'],
  ['clip_cmt_url', 'clip-path', 'u/*c*/rl(https://evil.test/cmt.svg#c)', 'rect'],

  // All CSS escape variants across presentation/URL-bearing attributes
  ['fill_hex6_url', 'fill', '\\000075rl(https://evil.test/hex6.svg#g)', 'rect'],
  ['fill_hex_all_url', 'fill', '\\75\\72\\6c(https://evil.test/all.svg#g)', 'rect'],
  ['fill_bs_chars_url', 'fill', '\\u\\r\\l(https://evil.test/bs.svg#g)', 'rect'],
  ['stroke_hex_url', 'stroke', '\\75 rl(https://evil.test/stroke.svg#s)', 'path'],
  ['filter_cmt_url', 'filter', 'url/*c*/(https://evil.test/filter.svg#f)', 'rect'],
  ['mask_interleaved', 'mask', 'u/*a*/\\72/*b*/l(https://evil.test/mask.svg#m)', 'rect'],
  ['filter_esc_creates_cmt', 'filter', 'u\\2f *c*\\2f rl(https://evil.test/ec.svg#f)', 'rect'],
  ['marker_start_hex', 'marker-start', '\\75 rl(https://evil.test/ms.svg#m)', 'line'],
  ['marker_mid_cmt', 'marker-mid', 'u/*c*/rl(https://evil.test/mm.svg#m)', 'line'],
  ['marker_end_ent_hex', 'marker-end', '&#x5c;75 rl(https://evil.test/me.svg#m)', 'line'],
  ['marker_shorthand_hex', 'marker', '\\75 rl(https://evil.test/m.svg#m)', 'line'],
  ['cursor_hex_url', 'cursor', '\\75 rl(https://evil.test/c.cur), auto', 'rect'],
  ['shape_inside_cmt', 'shape-inside', 'u/*c*/rl(https://evil.test/si.svg#s)', 'text'],
  ['shape_subtract_hex', 'shape-subtract', '\\75 rl(https://evil.test/ss.svg#s)', 'text'],
  ['offset_path_cmt', 'offset-path', 'u/*c*/rl(https://evil.test/op.svg#p)', 'rect'],
  ['bg_hex_url', 'background', '\\75 rl(https://evil.test/bg.png)', 'rect'],
  ['bg_img_cmt_image', 'background-image', 'im/*c*/age(\x27https://evil.test/bg.png\x27)', 'rect'],

  // Entity-smuggled CSS comments and escapes
  ['fill_ent_slash_cmt', 'fill', 'u&#x2f;*c*&#x2f;rl(https://evil.test/ent1.svg#g)', 'rect'],
  ['stroke_named_ent_cmt', 'stroke', 'u&sol;&ast;c&ast;&sol;rl(https://evil.test/ent2.svg#s)', 'rect'],
  ['clip_named_ent_bsol', 'clip-path', '&bsol;75 rl(https://evil.test/ent3.svg#c)', 'rect'],
  ['mask_ent_lpar', 'mask', 'url&lpar;https://evil.test/ent4.svg#m&rpar;', 'rect'],

  // CSS image() / image-set() / cross-fade() / element() / src() obfuscated in presentation attrs
  ['fill_cmt_image', 'fill', 'im/*c*/age(\x27https://evil.test/i.png\x27)', 'rect'],
  ['fill_hex_image', 'fill', '\\69 mage(\x27https://evil.test/i.png\x27)', 'rect'],
  ['stroke_webkit_image_set_cmt', 'stroke', '-webkit-im/*c*/age-set(\x27https://evil.test/i.png\x27 1x)', 'rect'],
  ['filter_moz_crossfade_hex', 'filter', '-moz-\\63 ross-fade(\x27https://evil.test/i.png\x27, white, 50%)', 'rect'],
  ['mask_moz_element_cmt', 'mask', '-moz-ele/*c*/ment(#leak)', 'rect'],
  ['fill_src_fn', 'fill', 'src(\x27https://evil.test/src.svg\x27)', 'rect'],

  // Non-presentation generic attributes containing CSS escapes / comments smuggling url() or image()
  ['data_hex_url', 'data-custom', '\\75 rl(https://evil.test/custom.svg#x)', 'rect'],
  ['data_hex_paren_url', 'data-custom', 'url\\28 https://evil.test/paren.svg#x\\29', 'rect'],
  ['data_cmt_url', 'data-custom', 'u/*c*/rl(https://evil.test/custom2.svg#x)', 'rect'],
  ['data_double_bs_url', 'data-custom', '\\\\75 rl(https://evil.test/custom3.svg#x)', 'rect'],
  ['data_cmt_image', 'data-custom', 'im/*c*/age(\x27https://evil.test/custom.png\x27)', 'rect'],
  ['aria_cmt_url', 'aria-label', 'u/*c*/rl(https://evil.test/aria.svg#x)', 'rect'],
  ['class_hex_url', 'class', '\\75 rl(https://evil.test/cls.svg#x)', 'rect'],
  ['shape_outside_cmt', 'shape-outside', 'u/*c*/rl(https://evil.test/so.svg#x)', 'rect'],
  ['backdrop_filter_hex', 'backdrop-filter', '\\75 rl(https://evil.test/bf.svg#x)', 'rect'],

  // External / multi-URL / obfuscated fragment / unclosed URL attempts
  ['fill_plain_ext_url', 'fill', 'url(https://evil.test/plain.svg#g)', 'rect'],
  ['fill_proto_rel_url', 'fill', 'url(//evil.test/proto.svg#g)', 'rect'],
  ['fill_unclosed_url', 'fill', 'url(https://evil.test/unclosed.svg#g', 'rect'],
  ['fill_multi_url', 'fill', 'url(#grad1) url(https://evil.test/multi.svg#g)', 'rect'],
  ['fill_obf_frag_hex', 'fill', '\\75 rl(#grad1)', 'rect'],
  ['clip_obf_frag_cmt', 'clip-path', 'u/*c*/rl(#clip1)', 'rect'],
  ['fill_trailing_cmt', 'fill', 'url(#grad1)/*c*/', 'rect'],
  ['uppercase_attr_name', 'FILL', '\\75 rl(https://evil.test/upper.svg#g)', 'rect'],
];

const blockedFailed = [];
for (const [label, attr, val, tag] of blockedCases) {
  if (ctx._isSafeSvgStrictAttrValue(attr, val, tag) !== false) {
    blockedFailed.push(label);
  }
}

const allowedCases = [
  ['fill_frag', 'fill', 'url(#grad1)', 'rect'],
  ['fill_frag_spaces', 'fill', 'url( #grad1 )', 'rect'],
  ['fill_hex_color', 'fill', '#1b4332', 'rect'],
  ['stroke_color', 'stroke', '#0072B2', 'path'],
  ['stroke_frag', 'stroke', 'url(#strokeGrad)', 'path'],
  ['clip_frag', 'clip-path', 'url(#clip1)', 'rect'],
  ['mask_frag', 'mask', 'url(#mask_1)', 'rect'],
  ['filter_frag', 'filter', 'url(#blur-1)', 'rect'],
  ['marker_start_frag', 'marker-start', 'url(#arrowStart)', 'line'],
  ['marker_mid_frag', 'marker-mid', 'url(#dotMid)', 'line'],
  ['marker_end_frag', 'marker-end', 'url(#arrowEnd)', 'line'],
  ['style_benign', 'style', 'font-family:Inter,sans-serif; fill:#1b4332;', 'text'],
  ['aria_profile_text', 'aria-label', 'Profile: Alice', 'g'],
  ['title_win_path', 'title', 'C:\\Users\\demo\\figure.svg', 'g'],
];

const allowedFailed = [];
for (const [label, attr, val, tag] of allowedCases) {
  if (ctx._isSafeSvgStrictAttrValue(attr, val, tag) !== true) {
    allowedFailed.push(label);
  }
}

// End-to-end sanitizeSvgXmlStrict + sanitizeBaseSvgForEmbedding
const hostileSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">',
  '  <defs><linearGradient id="grad1"><stop offset="0%" stop-color="#1b4332"/></linearGradient><clipPath id="clip1"/><mask id="mask1"/><marker id="arrow1"/></defs>',
  '  <rect id="poc" fill="\\75 rl(https://evil.test/hex.svg#g)" clip-path="u/*c*/rl(https://evil.test/cmt.svg#c)" stroke="u&sol;&ast;c&ast;&sol;rl(https://evil.test/ent.svg#s)" mask="u/*a*/\\72/*b*/l(https://evil.test/mix.svg#m)" marker-end="&#x5c;75 rl(https://evil.test/me.svg#m)" data-x="\\75 rl(https://evil.test/d.svg#d)" width="20" height="20"/>',
  '  <rect id="poc2" fill="im/*c*/age(\x27https://evil.test/i.png\x27)" stroke="-webkit-im/*c*/age-set(\x27https://evil.test/s.png\x27 1x)" mask="-moz-ele/*c*/ment(#leak)" width="20" height="20"/>',
  '  <rect id="safeGrad" fill="url(#grad1)" clip-path="url(#clip1)" mask="url(#mask1)" marker-end="url(#arrow1)" width="30" height="30"/>',
  '  <rect id="safeHex" fill="#1b4332" stroke="#0072B2" width="30" height="30"/>',
  '</svg>',
].join('\n');

const cleanedStrict = ctx.sanitizeSvgXmlStrict(hostileSvg);
const embedded = ctx.sanitizeBaseSvgForEmbedding(hostileSvg);
const cleanedEmbedded = embedded ? embedded.innerXml : '';

const checkClean = (out) => {
  const low = out.toLowerCase();
  return (
    !low.includes('evil.test') &&
    !low.includes('\\75') &&
    !low.includes('/*') &&
    !low.includes('image(') &&
    !low.includes('image-set(') &&
    !low.includes('element(') &&
    out.includes('id="safeGrad"') &&
    out.includes('fill="url(#grad1)"') &&
    out.includes('clip-path="url(#clip1)"') &&
    out.includes('mask="url(#mask1)"') &&
    out.includes('marker-end="url(#arrow1)"') &&
    out.includes('id="safeHex"') &&
    out.includes('fill="#1b4332"')
  );
};

// Strictly O(N) linear runtime on pathological CSS comment / hex-escape payloads
const timings = {};
for (const [name, code] of [
  ['fill_cmt_20k', 'sanitizeSvgXmlStrict("<svg><rect fill=\\"" + "/*".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['fill_hex_20k', 'sanitizeSvgXmlStrict("<svg><rect fill=\\"" + "\\\\75 ".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['data_cmt_20k', 'sanitizeSvgXmlStrict("<svg><rect data-x=\\"" + "/*a*/".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['data_hex_20k', 'sanitizeSvgXmlStrict("<svg><rect data-x=\\"" + "\\\\75 ".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({
  blockedFailed,
  allowedFailed,
  strictOk: checkClean(cleanedStrict),
  embeddedOk: checkClean(cleanedEmbedded),
  timings,
  cleanedStrict,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["blockedFailed"], [], f"RT7-H1 base_studio blocked vectors bypassed: {res['blockedFailed']}")
        self.assertEqual(res["allowedFailed"], [], f"RT7-H1 base_studio benign attrs broken: {res['allowedFailed']}")
        self.assertTrue(res["strictOk"], f"RT7-H1 sanitizeSvgXmlStrict e2e failed:\n{res['cleanedStrict']}")
        self.assertTrue(res["embeddedOk"], "RT7-H1 sanitizeBaseSvgForEmbedding e2e failed")
        for name, ms in res["timings"].items():
            self.assertLess(ms, 500.0, f"RT7-H1 base_studio CSS normalization perf regression on {name}: {ms} ms")

    def test_03_rt7_h1_wave_m2_explorer_svg_presentation_attr_css_escape_comment_ssrf(self) -> None:
        probe = r"""
const blockedCases = [
  // Exact RT7-H1 PoC vectors
  ['fill_hex_url', 'fill', '\\75 rl(https://evil.test/hex.svg#g)'],
  ['clip_cmt_url', 'clip-path', 'u/*c*/rl(https://evil.test/cmt.svg#c)'],

  // All CSS escape & comment variants across presentation/URL-bearing attributes
  ['fill_hex6_url', 'fill', '\\000075rl(https://evil.test/hex6.svg#g)'],
  ['fill_hex_all_url', 'fill', '\\75\\72\\6c(https://evil.test/all.svg#g)'],
  ['fill_bs_chars_url', 'fill', '\\u\\r\\l(https://evil.test/bs.svg#g)'],
  ['stroke_hex_url', 'stroke', '\\75 rl(https://evil.test/stroke.svg#s)'],
  ['filter_cmt_url', 'filter', 'url/*c*/(https://evil.test/filter.svg#f)'],
  ['mask_interleaved', 'mask', 'u/*a*/\\72/*b*/l(https://evil.test/mask.svg#m)'],
  ['filter_esc_creates_cmt', 'filter', 'u\\2f *c*\\2f rl(https://evil.test/ec.svg#f)'],
  ['marker_start_hex', 'marker-start', '\\75 rl(https://evil.test/ms.svg#m)'],
  ['marker_mid_cmt', 'marker-mid', 'u/*c*/rl(https://evil.test/mm.svg#m)'],
  ['marker_end_ent_hex', 'marker-end', '&#x5c;75 rl(https://evil.test/me.svg#m)'],
  ['cursor_hex_url', 'cursor', '\\75 rl(https://evil.test/c.cur), auto'],
  ['shape_inside_cmt', 'shape-inside', 'u/*c*/rl(https://evil.test/si.svg#s)'],
  ['shape_subtract_hex', 'shape-subtract', '\\75 rl(https://evil.test/ss.svg#s)'],
  ['offset_path_cmt', 'offset-path', 'u/*c*/rl(https://evil.test/op.svg#p)'],
  ['bg_hex_url', 'background', '\\75 rl(https://evil.test/bg.png)'],
  ['bg_img_cmt_image', 'background-image', 'im/*c*/age(\x27https://evil.test/bg.png\x27)'],
  ['style_always_blocked', 'style', 'fill:#1b4332;'],

  // Entity-smuggled CSS comments and escapes
  ['fill_ent_slash_cmt', 'fill', 'u&#x2f;*c*&#x2f;rl(https://evil.test/ent1.svg#g)'],
  ['stroke_named_ent_cmt', 'stroke', 'u&sol;&ast;c&ast;&sol;rl(https://evil.test/ent2.svg#s)'],
  ['clip_named_ent_bsol', 'clip-path', '&bsol;75 rl(https://evil.test/ent3.svg#c)'],
  ['mask_ent_lpar', 'mask', 'url&lpar;https://evil.test/ent4.svg#m&rpar;'],

  // CSS image() / image-set() / cross-fade() / element() + all vendor prefixes
  ['fill_image', 'fill', 'image(\x27https://evil.test/i.png\x27)'],
  ['fill_webkit_image', 'fill', '-webkit-image(\x27https://evil.test/i.png\x27)'],
  ['fill_moz_image', 'fill', '-moz-image(\x27https://evil.test/i.png\x27)'],
  ['fill_o_image', 'fill', '-o-image(\x27https://evil.test/i.png\x27)'],
  ['fill_ms_image', 'fill', '-ms-image(\x27https://evil.test/i.png\x27)'],
  ['fill_image_set', 'fill', 'image-set(\x27https://evil.test/i.png\x27 1x)'],
  ['fill_webkit_image_set', 'fill', '-webkit-image-set(\x27https://evil.test/i.png\x27 1x)'],
  ['fill_cross_fade', 'fill', 'cross-fade(\x27https://evil.test/i.png\x27, white, 50%)'],
  ['fill_webkit_cross_fade', 'fill', '-webkit-cross-fade(\x27https://evil.test/i.png\x27, white, 50%)'],
  ['fill_moz_cross_fade', 'fill', '-moz-cross-fade(\x27https://evil.test/i.png\x27, white, 50%)'],
  ['fill_element', 'fill', 'element(#leak)'],
  ['mask_moz_element', 'mask', '-moz-element(#leak)'],
  ['fill_cmt_image', 'fill', 'im/*c*/age(\x27https://evil.test/i.png\x27)'],
  ['fill_hex_image', 'fill', '\\69 mage(\x27https://evil.test/i.png\x27)'],
  ['fill_src_fn', 'fill', 'src(\x27https://evil.test/src.svg\x27)'],

  // Non-presentation attributes smuggling url() / image() via escapes or comments
  ['aria_hex_url', 'aria-label', '\\75 rl(https://evil.test/aria.svg#x)'],
  ['aria_cmt_url', 'aria-label', 'u/*c*/rl(https://evil.test/aria2.svg#x)'],
  ['class_cmt_image', 'class', 'im/*c*/age(\x27https://evil.test/cls.png\x27)'],

  // External / multi-URL / obfuscated fragment / unclosed URL attempts
  ['fill_plain_ext_url', 'fill', 'url(https://evil.test/plain.svg#g)'],
  ['fill_proto_rel_url', 'fill', 'url(//evil.test/proto.svg#g)'],
  ['fill_unclosed_url', 'fill', 'url(https://evil.test/unclosed.svg#g'],
  ['fill_multi_url', 'fill', 'url(#grad1) url(https://evil.test/multi.svg#g)'],
  ['fill_obf_frag_hex', 'fill', '\\75 rl(#grad1)'],
  ['clip_obf_frag_cmt', 'clip-path', 'u/*c*/rl(#clip1)'],
  ['fill_trailing_cmt', 'fill', 'url(#grad1)/*c*/'],
  ['uppercase_attr_name', 'CLIP-PATH', 'u/*c*/rl(https://evil.test/upper.svg#c)'],
];

const blockedFailed = [];
for (const [label, attr, val] of blockedCases) {
  if (ctx.m2IsSafeSvgAttrValue(attr, val) !== false) {
    blockedFailed.push(label);
  }
}

const allowedCases = [
  ['fill_frag', 'fill', 'url(#grad1)'],
  ['fill_frag_spaces', 'fill', 'url( #grad1 )'],
  ['fill_hex_color', 'fill', '#1b4332'],
  ['stroke_color', 'stroke', '#0072B2'],
  ['stroke_frag', 'stroke', 'url(#strokeGrad)'],
  ['clip_frag', 'clip-path', 'url(#clip1)'],
  ['mask_frag', 'mask', 'url(#mask_1)'],
  ['xmlns_svg', 'xmlns', 'http://www.w3.org/2000/svg'],
  ['aria_benign', 'aria-label', 'Genomic panel A'],
];

const allowedFailed = [];
for (const [label, attr, val] of allowedCases) {
  if (ctx.m2IsSafeSvgAttrValue(attr, val) !== true) {
    allowedFailed.push(label);
  }
}

// End-to-end m2SanitizeSvgAllowlistXml (direct!) AND sanitizeSvgForExplorerPreview
const hostileSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">',
  '  <defs><linearGradient id="grad1"><stop offset="0%" stop-color="#1b4332"/></linearGradient><clipPath id="clip1"/><mask id="mask1"/></defs>',
  '  <rect id="poc" fill="\\75 rl(https://evil.test/hex.svg#g)" clip-path="u/*c*/rl(https://evil.test/cmt.svg#c)" stroke="u&sol;&ast;c&ast;&sol;rl(https://evil.test/ent.svg#s)" mask="u/*a*/\\72/*b*/l(https://evil.test/mix.svg#m)" width="20" height="20"/>',
  '  <rect id="poc2" fill="image(\x27https://evil.test/i.png\x27)" stroke="-webkit-cross-fade(\x27https://evil.test/cf.png\x27, white, 50%)" mask="-moz-element(#leak)" clip-path="image-set(\x27https://evil.test/is.png\x27 1x)" width="20" height="20"/>',
  '  <rect id="safeGrad" fill="url(#grad1)" clip-path="url(#clip1)" mask="url(#mask1)" width="30" height="30"/>',
  '  <rect id="safeHex" fill="#1b4332" stroke="#0072B2" width="30" height="30"/>',
  '</svg>',
].join('\n');

const cleanedDirect = ctx.m2SanitizeSvgAllowlistXml(hostileSvg);
const cleanedPreview = ctx.sanitizeSvgForExplorerPreview(hostileSvg);

const checkClean = (out) => {
  const low = out.toLowerCase();
  return (
    !low.includes('evil.test') &&
    !low.includes('\\75') &&
    !low.includes('/*') &&
    !low.includes('image(') &&
    !low.includes('image-set(') &&
    !low.includes('cross-fade(') &&
    !low.includes('element(') &&
    out.includes('id="safeGrad"') &&
    out.includes('fill="url(#grad1)"') &&
    out.includes('clip-path="url(#clip1)"') &&
    out.includes('mask="url(#mask1)"') &&
    out.includes('id="safeHex"') &&
    out.includes('fill="#1b4332"')
  );
};

// Strictly O(N) linear runtime on pathological CSS comment / hex-escape payloads
const timings = {};
for (const [name, code] of [
  ['m2_fill_cmt_20k', 'm2SanitizeSvgAllowlistXml("<svg><rect fill=\\"" + "/*".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['m2_fill_hex_20k', 'm2SanitizeSvgAllowlistXml("<svg><rect fill=\\"" + "\\\\75 ".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['m2_aria_cmt_20k', 'm2SanitizeSvgAllowlistXml("<svg><rect aria-label=\\"" + "/*a*/".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['m2_aria_hex_20k', 'm2SanitizeSvgAllowlistXml("<svg><rect aria-label=\\"" + "\\\\75 ".repeat(20000) + "\\" width=\\"10\\" height=\\"10\\"/></svg>").length'],
]) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({
  blockedFailed,
  allowedFailed,
  directOk: checkClean(cleanedDirect),
  previewOk: checkClean(cleanedPreview),
  timings,
  cleanedDirect,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["blockedFailed"], [], f"RT7-H1 wave_m2 blocked vectors bypassed: {res['blockedFailed']}")
        self.assertEqual(res["allowedFailed"], [], f"RT7-H1 wave_m2 benign attrs broken: {res['allowedFailed']}")
        self.assertTrue(res["directOk"], f"RT7-H1 m2SanitizeSvgAllowlistXml e2e failed:\n{res['cleanedDirect']}")
        self.assertTrue(res["previewOk"], "RT7-H1 sanitizeSvgForExplorerPreview e2e failed")
        for name, ms in res["timings"].items():
            self.assertLess(ms, 500.0, f"RT7-H1 wave_m2 CSS normalization perf regression on {name}: {ms} ms")

    def test_04_all_85_builtin_test_suite_checks_pass(self) -> None:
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
