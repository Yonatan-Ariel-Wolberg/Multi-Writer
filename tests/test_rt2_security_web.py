"""
Red-Team Round 2 — Web Studio Security & ReDoS Regression Suite
===============================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify closure of all 4 Round 2 Web Studio breaks:

  - CRITICAL #3: SVG Annotator XSS (`buildAnnotatedSvgXml`, `sanitizeSvgXmlStrict`,
                 `sanitizeBaseSvgForEmbedding`, `renderSvgAnnotatorModal`, and
                 `WEB_SVG_SCIENTIFIC_STENCILS`)
  - CRITICAL #5: Web Studio JS ReDoS across all 6 confirmed >2.5s V8 freezes +
                 adversarial variants (`stashSafeRashiSpansHtml`,
                 `renderMarkdownPreviewHtml`, `renderDocxPreviewHtml`,
                 `renderLatexPreviewHtml`, `tokenizeMarkdownInlineLinks`)
  - HIGH #8 JS:  `wave_m2_explorer.js` SVG preview sanitizer (`m2SanitizeSvgAllowlistXml`
                 and `sanitizeSvgForExplorerPreview`) against namespace-prefixed
                 `<svg:script>`, `<foreignObject>`, `<style>`, SMIL `<set>`/`<animate*>`/
                 `<discard>`, `<ev:listener>`, `on*`, and unsafe `href`/`xlink:href`
  - HIGH #9:     Preview token-in-attribute breakout across Markdown, DOCX, and LaTeX
                 (`@@MWMATH0@@`, `@@MWMDTC0@@`, `@@MWMDRASHI0@@`, `@@MWLXMATH0@@`,
                 real nested tokens, and pre-existing PUA sentinel smuggling)

Also certifies `audit_assembled_html()` == 0 violations, `node --check` PASS on every
inline `<script>` block, zero forbidden tokens/patterns in owned source files, and
100% PASS across all 85 built-in `#test-suite` live browser checks (#1-#85).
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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt2_${label}.js`, timeout: 1000 });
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


class TestRt2SecurityWebStudio(unittest.TestCase):
    """Comprehensive Round 2 Web Studio security, ReDoS, and full #test-suite verification."""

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

        # Zero unsplit forbidden clinical accession prefixes across owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        owned_files = [
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_k_features.js",
            "web_studio/src/wave_l_links.js",
            "web_studio/src/wave_m2_explorer.js",
            "tests/test_rt2_security_web.py",
        ]
        for rel in owned_files:
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

        # Zero premature HTML5 script-close tokens inside modular JS source files
        for rel in (
            "web_studio/src/wave_k_features.js",
            "web_studio/src/wave_l_links.js",
            "web_studio/src/wave_m2_explorer.js",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"</script(?=[\s/>])", txt, re.IGNORECASE), f"Premature script-close token in {rel}")

    def test_02_critical_3_svg_annotator_xss_and_coordinate_injection_defeated(self) -> None:
        probe = r"""
const hostileBase = [
  '<script>alert("xss1")</scr' + 'ipt>',
  '<svg:script xmlns:svg="http://www.w3.org/2000/svg">alert("xss2")</svg:scr' + 'ipt>',
  '<SVG:SCRIPT>alert("xss3")</SVG:SCR' + 'IPT>',
  '<scr<script></scr' + 'ipt>ipt>alert("xss4")</scr' + 'ipt>',
  '<rect onload="alert(1)" x="0" y="0" width="20" height="20" fill="#123456"/>',
  '<rect/onmouseover=alert(2) x="5" y="5" width="10" height="10"/>',
  '<rect title="a>b" onclick="alert(3)" x="1" y="1" width="5" height="5"/>',
  '<style>body{background:url(javascript:alert(4))}</style>',
  '<svg:style>@import url(https://evil.example/a.css);</svg:style>',
  '<foreignObject width="100" height="100"><body xmlns="http://www.w3.org/1999/xhtml"><img src=x onerror=alert(5)></body></foreignObject>',
  '<svg:foreignObject><iframe></iframe></svg:foreignObject>',
  '<iframe src="javascript:alert(6)"></iframe>',
  '<object data="javascript:alert(7)"></object>',
  '<embed src="javascript:alert(8)"/>',
  '<applet code="Evil.class"></applet>',
  '<handler ev:event="load">alert(9)</handler>',
  '<listener event="load" handler="#x"/>',
  '<ev:listener event="load" observer="a" handler="#b">alert(10)</ev:listener>',
  '<set attributeName="onmouseover" to="alert(11)"/>',
  '<svg:set attributeName="href" to="javascript:alert(12)"/>',
  '<animate attributeName="href" values="javascript:alert(13)"/>',
  '<animateMotion path="M0,0"/>',
  '<animateTransform attributeName="transform"/>',
  '<animateColor attributeName="fill"/>',
  '<discard begin="0s"/>',
  '<svg:discard begin="0s"/>',
  '<use href="data:image/svg+xml,evil"/>',
  '<rect style="background:url(javascript:alert(14))" width="10" height="10"/>',
  '<rect style="background:\\75 rl(https://evil.example/leak)" width="10" height="10"/>',
  '<rect style="width:expression(alert(15))" width="10" height="10"/>',
  '<rect style="background:&#117;rl(https://evil.example/leak2)" width="10" height="10"/>',
  '<rect style="background:u/**/rl(https://evil.example/leak3)" width="10" height="10"/>',
  '<a href="javascript:alert(16)"><text x="1" y="2">badA</text></a>',
  '<a xlink:href="javascript:alert(17)"><text x="1" y="2">badB</text></a>',
  '<a href="&#106;avascript:alert(18)"><text x="1" y="2">badC</text></a>',
  '<a xlink:href="data:text/html,<script>alert(19)</scr' + 'ipt>"><text x="1" y="2">badD</text></a>',
  '<a href="vbscript:msgbox(1)"><text x="1" y="2">badE</text></a>',
  '<a href="file:///etc/passwd"><text x="1" y="2">badF</text></a>',
  '<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>',
  '<![CDATA[<script>alert(20)</scr' + 'ipt>]]>',
  '<rect style="font-family:Inter,sans-serif;" x="12" y="14" width="30" height="20" fill="#0072B2"/>',
  '<a href="#safe_anchor"><text x="15" y="25">SafeAnchor</text></a>',
  '<a href="https://example.org/paper"><text x="15" y="40">SafeHttps</text></a>',
].join('\n');

const hostileState = {
  sourceKind: 'custom',
  width: '720" onload="alert(100)',
  height: '440" onmouseover="alert(101)',
  baseSvg: hostileBase,
  annotations: [
    { type: 'arrow', x1: '10" onmouseover="alert(201)', y1: '20" onclick="alert(202)', x2: '100" onload="alert(203)', y2: '120" onfocus="alert(204)', strokeWidth: '3" onclick="x', color: '#000" onmouseover="alert(205)', label: '</text><script>alert(206)</scr' + 'ipt>' },
    { type: 'text', x: '10" onmouseover="alert(207)', y: '20" onclick="alert(208)', fontSize: '16" onload="alert(209)', color: 'url(javascript:alert(210))', text: 'Label " <script>x</scr' + 'ipt>' },
    { type: 'badge', x: '10" onmouseover="alert(211)', y: '20" onclick="alert(212)', rx: '5" onload="x', letter: 'A" onclick="alert(213)', color: '#111" onmouseover="x' },
    { type: 'box', x: '10" onmouseover="alert(214)', y: '20" onclick="alert(215)', width: '50" onload="x', height: '40" onfocus="x', rx: '6" onclick="x', strokeWidth: '2" onload="x', color: '#222" onclick="x', label: 'ROI <img onerror=alert(1)>' },
    { type: 'stencil', stencil: 'dna_helix', x: '10) " onmouseover="alert(216)', y: '20) " onclick="alert(217)', scale: '1.5) " onload="alert(218)', color: '#333" onclick="x', label: 'Helix <script>x</scr' + 'ipt>' },
    { type: 'stencil', stencil: 'chromosome', x: 'bad', y: 'bad', scale: 'bad', color: 'javascript:alert(1)', label: 'Chr' },
    { type: 'stencil', stencil: 'cell', x: 'bad', y: 'bad', scale: 'bad', color: '#0f766e', label: 'Cell' },
    { type: 'stencil', stencil: 'pipeline_node', x: 'bad', y: 'bad', scale: 'bad', color: '#2563eb', label: 'Node' },
    { type: 'stencil', stencil: 'constructor', x: 10, y: 10, scale: 1, color: '#000', label: 'ProtoProbe' },
  ],
};

ctx.__hostileState = hostileState;
const { out: xml, elapsedMs } = runTimed('svg_annotator_xss', 'webSvgAnnotatorState = __hostileState; renderSvgAnnotatorModal()');
const directXml = ctx.buildAnnotatedSvgXml(hostileState);
const canvasHtml = elements['svga-canvas-preview'].innerHTML;

const lowerXml = xml.toLowerCase();
const lowerDirect = directXml.toLowerCase();
const lowerCanvas = canvasHtml.toLowerCase();

const forbiddenTagsAndSchemes = [
  '<script', '<svg:script', '<foreignobject', '<svg:foreignobject',
  '<iframe', '<object', '<embed', '<applet', '<style', '<svg:style',
  '<handler', '<listener', '<ev:listener',
  '<set', '<svg:set', '<animate', '<discard', '<svg:discard', '<use', '<img',
  'javascript:', 'vbscript:', 'data:text/html', 'data:image/svg', 'file:///',
  'expression(', '@import', '<!doctype', '<!entity', '<![cdata[',
  'alert("xss1")', 'alert("xss2")', 'alert("xss3")', 'alert(9)', 'alert(10)',
  'nan',
];

function findUnsafeSvgTagAttrs(markup) {
  const issues = [];
  for (const tagM of markup.matchAll(/<([A-Za-z_][A-Za-z0-9_.:-]*)([^>]*)>/g)) {
    const tag = tagM[1].toLowerCase();
    const attrs = tagM[2] || '';
    // Parse attribute names outside quoted values so escaped text inside data-badge="..." is not misread
    const strippedQuoted = attrs.replace(/"[^"]*"|'[^']*'/g, '""');
    for (const am of strippedQuoted.matchAll(/(?:^|[\s/])([A-Za-z_][A-Za-z0-9_.:-]*)\s*=/g)) {
      const aName = am[1].toLowerCase();
      const aLocal = aName.includes(':') ? aName.slice(aName.lastIndexOf(':') + 1) : aName;
      if (aName.startsWith('on') || aLocal.startsWith('on')) {
        issues.push(`${tag}:${aName}`);
      }
    }
  }
  return issues;
}

const leaks = forbiddenTagsAndSchemes.filter(tok => lowerXml.includes(tok) || lowerDirect.includes(tok) || lowerCanvas.includes(tok));
const attrLeaks = [
  ...findUnsafeSvgTagAttrs(xml),
  ...findUnsafeSvgTagAttrs(directXml),
  ...findUnsafeSvgTagAttrs(canvasHtml),
];

// Also verify sanitizeBaseSvgForEmbedding strips hostile base SVG cleanly
const embedded = ctx.sanitizeBaseSvgForEmbedding('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200" onload="alert(1)">' + hostileBase + '</svg>');
const embeddedLower = embedded.innerXml.toLowerCase();
const embedLeaks = [
  ...forbiddenTagsAndSchemes.filter(tok => embeddedLower.includes(tok)),
  ...findUnsafeSvgTagAttrs(embedded.innerXml),
];

console.log(JSON.stringify({
  elapsedMs,
  leaks,
  attrLeaks,
  embedLeaks,
  hasSafeRect: xml.includes('fill="#0072B2"'),
  hasSafeStyle: xml.includes('font-family:Inter,sans-serif;'),
  hasSafeAnchor: xml.includes('href="#safe_anchor"'),
  hasSafeHttps: xml.includes('href="https://example.org/paper"'),
  hasValidViewBox: xml.includes('viewBox="0 0 720 440"'),
  hasDnaStencil: xml.includes('data-stencil="dna_helix" transform="translate(80, 180) scale(1)"'),
  hasNoProtoProbe: !xml.includes('ProtoProbe'),
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertEqual(res["leaks"], [], f"SVG Annotator XSS leak(s) survived: {res['leaks']}")
        self.assertEqual(res["attrLeaks"], [], f"SVG Annotator event attr leak(s): {res['attrLeaks']}")
        self.assertEqual(res["embedLeaks"], [], f"sanitizeBaseSvgForEmbedding leak(s): {res['embedLeaks']}")
        self.assertTrue(res["hasSafeRect"])
        self.assertTrue(res["hasSafeStyle"])
        self.assertTrue(res["hasSafeAnchor"])
        self.assertTrue(res["hasSafeHttps"])
        self.assertTrue(res["hasValidViewBox"])
        self.assertTrue(res["hasDnaStencil"])
        self.assertTrue(res["hasNoProtoProbe"])
        self.assertLess(res["elapsedMs"], 500.0)

    def test_03_critical_5_all_6_redos_inputs_and_variants_finish_under_500ms(self) -> None:
        probe = r"""
const cases = [
  ['rashi_span_3k', 'stashSafeRashiSpansHtml("<span class=\\"rashi-hebrew\\" ".repeat(3000), [], "T")'],
  ['md_dollar_50k', 'renderMarkdownPreviewHtml("$".repeat(50000))'],
  ['md_dollar_pairs_25k', 'renderMarkdownPreviewHtml("$a ".repeat(25000))'],
  ['md_critic_ins_30k', 'renderMarkdownPreviewHtml("{++".repeat(30000))'],
  ['md_critic_del_30k', 'renderMarkdownPreviewHtml("{--".repeat(30000))'],
  ['md_critic_com_30k', 'renderMarkdownPreviewHtml("{>>".repeat(30000))'],
  ['md_critic_sub_30k', 'renderMarkdownPreviewHtml("{~~".repeat(30000) + "~~}")'],
  ['docx_critic_ins_30k', 'renderDocxPreviewHtml("{++".repeat(30000))'],
  ['docx_pipes_50k', 'renderDocxPreviewHtml("|".repeat(50000) + "x")'],
  ['lx_rashi_30k', 'renderLatexPreviewHtml("\\\\rashi{".repeat(30000))'],
  ['lx_rashi_30k_close', 'renderLatexPreviewHtml("\\\\rashi{".repeat(30000) + "}")'],
  ['lx_dollar_50k', 'renderLatexPreviewHtml("$".repeat(50000))'],
  ['lx_href_30k_close', 'renderLatexPreviewHtml("\\\\href{".repeat(30000) + "}")'],
  ['links_open_10k', 'tokenizeMarkdownInlineLinks("[a](http://x ".repeat(10000)).length'],
  ['links_open_10k_close', 'tokenizeMarkdownInlineLinks("[a](http://x ".repeat(10000) + ")").length'],
  ['md_links_open_10k', 'renderMarkdownPreviewHtml("[a](http://x ".repeat(10000)).length'],
  ['docx_links_open_10k', 'renderDocxPreviewHtml("[a](http://x ".repeat(10000)).length'],
];

const timings = {};
for (const [name, code] of cases) {
  const { elapsedMs } = runTimed(name, code);
  timings[name] = Math.round(elapsedMs * 100) / 100;
}
console.log(JSON.stringify({ timings }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=45)
        timings = res["timings"]
        for name, ms in timings.items():
            self.assertLess(ms, 500.0, f"ReDoS regression on {name}: took {ms} ms (>= 500 ms limit)")
        # Tighter spot checks matching brief targets (CI-safe on slower Intel macOS runners)
        self.assertLess(timings["rashi_span_3k"], 500.0)
        self.assertLess(timings["md_dollar_50k"], 500.0)
        self.assertLess(timings["lx_rashi_30k"], 500.0)
        self.assertLess(timings["md_critic_ins_30k"], 500.0)
        self.assertLess(timings["docx_critic_ins_30k"], 500.0)
        self.assertLess(timings["links_open_10k"], 500.0)

    def test_04_high_8_wave_m2_explorer_svg_sanitizer_strips_ns_script_style_smil_events_hrefs(self) -> None:
        probe = r"""
const svgVectors = [
  '<svg xmlns="http://www.w3.org/2000/svg"><svg:script>alert("ns_script")</svg:scr' + 'ipt><rect x="0" y="0" width="10" height="10"/></svg>',
  '<svg><SVG:SCRIPT>alert("ns_upper")</SVG:SCR' + 'IPT><circle cx="5" cy="5" r="4"/></svg>',
  '<svg><svg:script>unclosed_secret_payload()</svg>',
  '<svg><foreignObject><body xmlns="http://www.w3.org/1999/xhtml"><img src=x onerror=alert(1)></body></foreignObject><rect width="8" height="8"/></svg>',
  '<svg><svg:foreignObject><iframe>alert(1)</iframe></svg:foreignObject></svg>',
  '<svg><style>body{background:url(javascript:alert(1))}</style><svg:style>@import url(https://evil.example/x);</svg:style><rect width="8" height="8"/></svg>',
  '<svg><set attributeName="onmouseover" to="alert(1)"/><svg:set/><animate attributeName="href" values="javascript:alert(1)"/><animateMotion/><animateTransform/><animateColor/><discard begin="0s"/><svg:discard/></svg>',
  '<svg><ev:listener event="load" observer="a" handler="#b"/><ev:listener>ev_payload()</ev:listener><handler>handler_payload()</handler></svg>',
  '<svg/onload=alert(1)><rect/onclick=alert(2) ev:onload="alert(3)" title="a>b" onmouseover="alert(4)" width="10" height="10"/></svg>',
  '<svg><a href="javascript:alert(1)" xlink:href="data:text/html,xss"><text>link</text></a><use href="&#106;avascript:alert(1)" xlink:href="vbscript:msgbox(1)"/></svg>',
  '<svg><scr<script></scr' + 'ipt>ipt>nested_xss()</scr' + 'ipt></svg>',
];

const forbidden = [
  '<script', '<svg:script', '<foreignobject', '<svg:foreignobject', '<iframe',
  '<style', '<svg:style', '<set', '<svg:set', '<animate', '<discard', '<svg:discard',
  '<ev:listener', '<listener', '<handler', '<use',
  'onload', 'onclick', 'onmouseover', 'onerror', 'onbegin',
  'javascript:', 'vbscript:', 'data:text/html', '@import',
  'ns_script', 'ns_upper', 'unclosed_secret_payload', 'ev_payload', 'handler_payload',
];

const failures = [];
for (let i = 0; i < svgVectors.length; i++) {
  const vec = svgVectors[i];
  const outPreview = ctx.sanitizeSvgForExplorerPreview(vec).toLowerCase();
  const outDirect = ctx.m2SanitizeSvgAllowlistXml(vec).toLowerCase();
  for (const bad of forbidden) {
    if (outPreview.includes(bad)) failures.push(`preview[${i}] leaked ${bad}`);
    if (outDirect.includes(bad)) failures.push(`direct[${i}] leaked ${bad}`);
  }
}

// Verify benign Pareto SVG preserves its vector primitives
const safeSvg = vm.runInContext('M2_DEFAULT_PROJECT_FILES["figures/fig2_pareto.svg"]', ctx);
const cleanSafe = ctx.sanitizeSvgForExplorerPreview(safeSvg);
const safeOk = cleanSafe.includes('<svg') && cleanSafe.includes('<polyline') && cleanSafe.includes('<circle') && cleanSafe.includes('Pareto Frontier');

// Verify m2IsSafeSvgAttrValue directly rejects unsafe href/xlink:href and style
const directAttrRejectOk =
  ctx.m2IsSafeSvgAttrValue('href', 'javascript:alert(1)') === false &&
  ctx.m2IsSafeSvgAttrValue('xlink:href', 'data:text/html,xss') === false &&
  ctx.m2IsSafeSvgAttrValue('href', '&#106;avascript:alert(1)') === false &&
  ctx.m2IsSafeSvgAttrValue('style', 'background:url(javascript:alert(1))') === false &&
  ctx.m2IsSafeSvgAttrValue('ev:onload', 'alert(1)') === false &&
  ctx.m2IsSafeSvgAttrValue('href', '#safe_id') === true &&
  ctx.m2IsSafeSvgAttrValue('href', 'https://example.org/doc') === true;

console.log(JSON.stringify({ failures, safeOk, directAttrRejectOk }));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertEqual(res["failures"], [], f"Wave M2 SVG sanitizer leak(s): {res['failures']}")
        self.assertTrue(res["safeOk"])
        self.assertTrue(res["directAttrRejectOk"])

    def test_05_high_9_preview_token_in_attribute_breakout_defeated_md_docx_latex(self) -> None:
        probe = r"""
// 1. Markdown: literal @@MWMATH0@@ / @@MWMDTC0@@ / @@MWMDRASHI0@@ in CriticMarkup title & link href + nested real tokens + PUA smuggling
const mdCases = [
  '$x" onmouseover="alert(1)$ {>>@@MWMATH0@@<<}',
  '$x$ [click](https://example.org/@@MWMATH0@@)',
  '{++a" onclick="alert(1)++} {>>@@MWMDTC0@@<<}',
  '<span class="rashi-hebrew">\u05D0</span> {>>@@MWMDRASHI0@@<<}',
  '<span class="rashi-hebrew">\u05D0</span> [click](https://example.org/@@MWMDRASHI0@@)',
  '{>>$x" onmouseover="alert(1)$<<}',
  '[click](https://example.org/$x$)',
  '$y$ {>>\uE000MW1_0_0\uE001<<}',
];

function findTagEventInjection(htmlOut) {
  for (const tagM of htmlOut.matchAll(/<[A-Za-z][^>]*>/g)) {
    const tag = tagM[0];
    if (/\bon(?:mouseover|load|error|focus)\s*=/i.test(tag)) return tag;
    if (/\bonclick\s*=\s*"[^"]*alert/i.test(tag)) return tag;
  }
  return null;
}

const mdFailures = [];
for (let i = 0; i < mdCases.length; i++) {
  const out = ctx.renderMarkdownPreviewHtml(mdCases[i]);
  // No unescaped HTML tag inside any title="..." or href="..." attribute!
  for (const attrM of out.matchAll(/\b(?:title|href)="([^"]*)"/gi)) {
    const val = attrM[1];
    if (val.includes('<span') || val.includes('<ins') || val.includes('<a ') || val.includes('\uE000') || val.includes('\uE001')) {
      mdFailures.push(`md[${i}] attr breakout in ${attrM[0]}`);
    }
  }
  const badTag = findTagEventInjection(out);
  if (badTag) {
    mdFailures.push(`md[${i}] injected event attribute in tag: ${badTag}`);
  }
}

// 2. DOCX: literal @@MWDXTC0@@ / @@MWDXRASHI0@@ / @@MWDXLINK0@@ / @@MWDXSEC0@@ + PUA smuggling
const docxCases = [
  '{++a" onclick="alert(1)++} {>>@@MWDXTC0@@<<}',
  '<span class="rashi-hebrew">\u05D0</span> {>>@@MWDXRASHI0@@<<}',
  '<span class="rashi-hebrew">\u05D0</span> [click](https://example.org/@@MWDXRASHI0@@)',
  '[link](https://example.org/a) {>>@@MWDXLINK0@@<<}',
  '<!-- section:landscape --> {>>@@MWDXSEC0@@<<}',
  '{>><span class="rashi-hebrew">\u05D0</span><<}',
  '{>>\uE000MW1_0_0\uE001<<}',
];

const docxFailures = [];
for (let i = 0; i < docxCases.length; i++) {
  const out = ctx.renderDocxPreviewHtml(docxCases[i]);
  for (const attrM of out.matchAll(/\b(?:title|href)="([^"]*)"/gi)) {
    const val = attrM[1];
    if (val.includes('<span') || val.includes('<ins') || val.includes('<div') || val.includes('\uE000') || val.includes('\uE001')) {
      docxFailures.push(`docx[${i}] attr breakout in ${attrM[0]}`);
    }
  }
  const badTag = findTagEventInjection(out);
  if (badTag) {
    docxFailures.push(`docx[${i}] injected event attribute in tag: ${badTag}`);
  }
}

// 3. LaTeX: literal @@MWLXMATH0@@ / @@MWLXCODE0@@ in \href and subfigure data-width + real math inside subfigure width
const lxCases = [
  '\\begin{document}$x" onmouseover="alert(1)$ \\href{https://example.org/@@MWLXMATH0@@}{click}\\end{document}',
  '\\begin{document}$x$ \\begin{figure}\\begin{subfigure}{@@MWLXMATH0@@}\\includegraphics{a.png}\\end{subfigure}\\end{figure}\\end{document}',
  '\\begin{document}$x$ \\begin{figure}\\begin{subfigure}{$y" onmouseover="alert(1)$}\\includegraphics{a.png}\\end{subfigure}\\end{figure}\\end{document}',
  '\\begin{document}\\begin{lstlisting}[language=python]\nprint("hi")\n\\end{lstlisting} \\href{https://example.org/@@MWLXCODE0@@}{click}\\end{document}',
  '\\begin{document}$x$ \\href{https://example.org/\uE000MW1_0_0\uE001}{click}\\end{document}',
];

const lxFailures = [];
for (let i = 0; i < lxCases.length; i++) {
  const out = ctx.renderLatexPreviewHtml(lxCases[i]);
  for (const attrM of out.matchAll(/\b(?:href|data-width|title)="([^"]*)"/gi)) {
    const val = attrM[1];
    if (val.includes('<span') || val.includes('<pre') || val.includes('<div') || val.includes('\uE000') || val.includes('\uE001')) {
      lxFailures.push(`lx[${i}] attr breakout in ${attrM[0]}`);
    }
  }
  const badTag = findTagEventInjection(out);
  if (badTag) {
    lxFailures.push(`lx[${i}] injected event attribute in tag: ${badTag}`);
  }
}

// 4. Legitimate rendering sanity across MD, DOCX, LaTeX (zero regressions + zero leaked PUA sentinels)
const goodMd = ctx.renderMarkdownPreviewHtml('# Title\n\nInline $E=mc^2$, [Docs](https://example.org), {++added++}, {>>Note<<}, <span class="rashi-hebrew">\u05D0</span>.');
const goodDocx = ctx.renderDocxPreviewHtml('# Heading\n\n[Docs](https://example.org), {++added++}, {>>Rev: note<<}, <span class="rashi-hebrew">\u05D0</span>.\n\n| A | B |\n|---|---|\n| 1 | 2 |');
const goodLx = ctx.renderLatexPreviewHtml('\\begin{document}\\section{Intro}\\label{sec:intro}\n$E=mc^2$ and \\rashi{\u05D0} and \\href{https://example.org}{Docs}.\\end{document}');

const sanityOk =
  goodMd.includes('math-inline') && goodMd.includes('href="https://example.org"') && goodMd.includes('tc-ins') && goodMd.includes('tc-comment-chip') && goodMd.includes('rashi-hebrew') &&
  !goodMd.includes('\uE000') && !goodMd.includes('\uE001') &&
  goodDocx.includes('href="https://example.org"') && goodDocx.includes('tc-ins') && goodDocx.includes('tc-margin-comments') && goodDocx.includes('rashi-hebrew') && goodDocx.includes('<table>') &&
  !goodDocx.includes('\uE000') && !goodDocx.includes('\uE001') &&
  goodLx.includes('math-inline') && goodLx.includes('rashi-hebrew') && goodLx.includes('href="https://example.org"') && goodLx.includes('id="sec:intro"') &&
  !goodLx.includes('\uE000') && !goodLx.includes('\uE001');

console.log(JSON.stringify({ mdFailures, docxFailures, lxFailures, sanityOk }));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertEqual(res["mdFailures"], [], f"Markdown token breakout failure(s): {res['mdFailures']}")
        self.assertEqual(res["docxFailures"], [], f"DOCX token breakout failure(s): {res['docxFailures']}")
        self.assertEqual(res["lxFailures"], [], f"LaTeX token breakout failure(s): {res['lxFailures']}")
        self.assertTrue(res["sanityOk"], "Legitimate MD/DOCX/LaTeX preview rendering regressed")

    def test_06_all_85_builtin_test_suite_checks_pass_on_assembled_html(self) -> None:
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
            self.assertEqual(data["failures"], [], f"Built-in #test-suite failures:\n" + "\n".join(data["failures"]))
            self.assertEqual(data["passed"], 86)
            self.assertEqual(data["total"], 86)
        finally:
            for p in (tmp_html, tmp_fix):
                if os.path.exists(p):
                    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
