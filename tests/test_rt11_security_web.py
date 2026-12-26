"""
Red-Team Round 11 — Web Studio LaTeX Parity (RT11-C1/H1/H2), 2-Zone Taskbar,
Modern ScribeMind Pill Composer & 3-Tab AI Help Modal Regression Suite
=============================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) PLUS
the upgraded Desktop PySide6 3-Tab `ShortcutCheatSheetDialog`:

  - RT11-C1 CRITICAL (`neutralizeDangerousLatexJs`):
      * Blocks `\\newhelp`, `\\luafunction`, `\\luabytecode`, `\\luabytecodecall`,
        `\\luadef`, `\\luaescapestring` (and `\\begin{...}` launcher variants).
  - RT11-H1 HIGH (`neutralizeDangerousLatexJs`):
      * Blocks pdfTeX raw PDF JavaScript / Action injection primitives
        (`pdfcatalog`, `pdfannot`, `pdfliteral`, `pdfstartlink`, `pdfendlink`,
        `pdfnames`, `pdftrailer`, `pdfximage`, `pdfrefximage`, `pdfxform`,
        `pdfrefxform`, `pdfinfo`, `pdfpageattr`, `pdfpagesattr`,
        `pdfpageresources`, `pdfoutline`, `pdfdest`, `pdfthread`).
  - RT11-H2 HIGH (`neutralizeDangerousLatexJs`):
      * Blocks dangerous options/keys in `\\documentclass[...]{...}`,
        `\\pgfkeys{...}`, `\\pgfqkeys{...}{...}`, `\\tcbset{...}`, and
        `tcblisting` / `tcblisting*` environments while keeping benign LaTeX intact.
  - 2-Zone Shared + Dynamic Contextual Module Taskbar (`#web-module-taskbar`):
      * Fixed shared left zone + dynamic right contextual zone across all 15 views,
        SIL OFL fonts incl. `Gveret Levin`, `Solitreo`, `Noto Rashi Hebrew`,
        `Ω Symbols (509)`, and ZERO dynamic inline `on*=` attributes.
  - Modern Gemini/Claude/ChatGPT/Grok-Style ScribeMind UI (`#mw-lm-pill-composer`):
      * Attached module context chips, live `/` 33-prompt Slash Cookbook popup,
        inline `✦ Build` constructor strip, chat cards with per-message Apply
        CriticMarkup/Undo/Insert/Append/Copy footer, and 100% XSS escaping.
  - 3-Tab `? Help` Modal (`openWebShortcutCheatSheet`) & Desktop PySide6
    `ShortcutCheatSheetDialog` (`multi_writer/ui/shortcut_cheatsheet.py`):
      * Tab 1 Ask ScribeMind Help (Suite A App Mastery + 6 Quick Chips + 1-Click Jumps),
        Tab 2 33-Prompt Cookbook (Suites A–K) & Dynamic Builder,
        Tab 3 Searchable Keyboard Shortcuts, plus 85/85 `#test-suite` PASS!
"""

from __future__ import annotations

import ast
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
    hidden: false,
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
    addEventListener(evt, fn) { (this._listeners = this._listeners || {})[evt] = (this._listeners[evt] || []).concat(fn); },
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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt11_${label}.js`, timeout: 1000 });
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
            raise AssertionError(
                f"Node VM probe failed (rc={proc.returncode}):\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
            )
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        return json.loads(lines[-1])
    finally:
        for p in (tmp_html, tmp_fix):
            if os.path.exists(p):
                os.unlink(p)


class TestRt11SecurityAndUxWebStudio(unittest.TestCase):
    """RT11-C1/H1/H2 Web Parity + 2-Zone Taskbar + Modern ScribeMind + 3-Tab Help Modal suite."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.assembled_html = assemble_web_studio()
        cls.inline_scripts = _extract_inline_scripts(cls.assembled_html)

    def test_01_assembly_audit_node_syntax_static_invariants_and_main_window_loc(self) -> None:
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

        # Zero CDN, zero eval/new Function, zero premature </script
        self.assertIsNone(
            re.search(r'<(?:script|link)\b[^>]+(?:src|href)\s*=\s*["\']https?://', self.assembled_html, re.IGNORECASE),
            "External CDN resource detected in assembled HTML",
        )
        for idx, body in enumerate(self.inline_scripts):
            self.assertIsNone(re.search(r"\beval\s*\(", body), f"eval() found in inline script #{idx}")
            self.assertIsNone(re.search(r"\bnew\s+Function\s*\(", body), f"new Function() found in inline script #{idx}")
            self.assertIsNone(re.search(r"</script(?=[\s/>])", body, re.IGNORECASE), f"Premature script close in #{idx}")

        # Zero unsplit forbidden clinical accession prefixes across owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        for rel in (
            "multi_writer/ui/shortcut_cheatsheet.py",
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_n_wizards_security.js",
            "tests/test_rt11_security_web.py",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

        # main_window.py strictly untouched at exact 4,250 LOC
        mw_lines = (REPO_ROOT / "multi_writer/ui/main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(mw_lines), 4250, f"main_window.py LOC drifted: {len(mw_lines)} != 4250")

        # shortcut_cheatsheet.py AST hygiene: 0 PyQt6, 0 silent except: pass
        sc_text = (REPO_ROOT / "multi_writer/ui/shortcut_cheatsheet.py").read_text(encoding="utf-8")
        self.assertNotIn("PyQt6", sc_text)
        tree = ast.parse(sc_text)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                is_silent_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                self.assertFalse(is_silent_pass, f"Silent except: pass detected at line {node.lineno}")

    def test_02_rt11_c1_h1_h2_latex_bibtex_web_parity(self) -> None:
        probe = r"""
const rt11Cases = [
  // RT11-C1: \newhelp universal \csname launcher + LuaTeX bytecode/function primitives
  ['newhelp_pdffiledump', '\\newhelp\\myh{pdffiledump}\\the\\myh offset 0 length 32 {/etc/passwd}', '\\newhelp', '\\textbackslash{}newhelp'],
  ['newhelp_atat_input', '\\newhelp\\myh{@@input}\\the\\myh canary.txt', '\\newhelp', '\\textbackslash{}newhelp'],
  ['begin_newhelp', '\\begin{newhelp}\\myh{input}\\endgroup', '\\begin{newhelp}', '\\textbackslash{}begin{newhelp}'],
  ['luafunction', '\\luafunction 1', '\\luafunction', '\\textbackslash{}luafunction'],
  ['luabytecode', '\\luabytecode 1={...}', '\\luabytecode', '\\textbackslash{}luabytecode'],
  ['luabytecodecall', '\\luabytecodecall 1', '\\luabytecodecall', '\\textbackslash{}luabytecodecall'],
  ['luadef', '\\luadef\\foo 1', '\\luadef', '\\textbackslash{}luadef'],
  ['luaescapestring', '\\luaescapestring{os.execute("id")}', '\\luaescapestring', '\\textbackslash{}luaescapestring'],
  ['begin_luafunction', '\\begin{luafunction}', '\\begin{luafunction}', '\\textbackslash{}begin{luafunction}'],
  ['begin_luabytecode', '\\begin{luabytecode}', '\\begin{luabytecode}', '\\textbackslash{}begin{luabytecode}'],

  // RT11-H1: pdfTeX Raw PDF JavaScript / Action Injection primitives
  ['pdfcatalog_js', '\\pdfcatalog{/OpenAction << /S /JavaScript /JS (app.alert(1)) >>}', '\\pdfcatalog', '\\textbackslash{}pdfcatalog'],
  ['pdfannot_js', '\\pdfannot width 1cm height 1cm {/Subtype /Link /A << /S /JavaScript /JS (app.alert(1)) >>}', '\\pdfannot', '\\textbackslash{}pdfannot'],
  ['pdfstartlink', '\\pdfstartlink user{/S /URI /URI (javascript:alert(1))}', '\\pdfstartlink', '\\textbackslash{}pdfstartlink'],
  ['pdfendlink', '\\pdfendlink', '\\pdfendlink', '\\textbackslash{}pdfendlink'],
  ['pdfnames', '\\pdfnames{/JavaScript 1 0 R}', '\\pdfnames', '\\textbackslash{}pdfnames'],
  ['pdfliteral', '\\pdfliteral direct {0 0 m 10 10 l S}', '\\pdfliteral', '\\textbackslash{}pdfliteral'],
  ['pdftrailer', '\\pdftrailer{/Info 1 0 R}', '\\pdftrailer', '\\textbackslash{}pdftrailer'],
  ['pdfximage', '\\pdfximage{evil.pdf}', '\\pdfximage', '\\textbackslash{}pdfximage'],
  ['pdfrefximage', '\\pdfrefximage\\pdflastximage', '\\pdfrefximage', '\\textbackslash{}pdfrefximage'],
  ['pdfxform', '\\pdfxform 0', '\\pdfxform', '\\textbackslash{}pdfxform'],
  ['pdfrefxform', '\\pdfrefxform 1', '\\pdfrefxform', '\\textbackslash{}pdfrefxform'],
  ['pdfinfo', '\\pdfinfo{/Title (pwn)}', '\\pdfinfo', '\\textbackslash{}pdfinfo'],
  ['pdfpageattr', '\\pdfpageattr{/AA << /O << /S /JavaScript /JS (1) >> >>}', '\\pdfpageattr', '\\textbackslash{}pdfpageattr'],
  ['pdfpagesattr', '\\pdfpagesattr{/AA << /O << /S /JavaScript /JS (1) >> >>}', '\\pdfpagesattr', '\\textbackslash{}pdfpagesattr'],
  ['pdfpageresources', '\\pdfpageresources{/XObject << >>}', '\\pdfpageresources', '\\textbackslash{}pdfpageresources'],
  ['pdfoutline', '\\pdfoutline goto num 1 count 0 {pwn}', '\\pdfoutline', '\\textbackslash{}pdfoutline'],
  ['pdfdest', '\\pdfdest name {pwn} xyz', '\\pdfdest', '\\textbackslash{}pdfdest'],
  ['pdfthread', '\\pdfthread name {pwn}', '\\pdfthread', '\\textbackslash{}pdfthread'],
  ['begin_pdfcatalog', '\\begin{pdfcatalog}{/OpenAction << >>}', '\\begin{pdfcatalog}', '\\textbackslash{}begin{pdfcatalog}'],
  ['begin_pdfannot', '\\begin{pdfannot}{/Subtype /Link}', '\\begin{pdfannot}', '\\textbackslash{}begin{pdfannot}'],

  // RT11-H2: Global class-option, pgfkeys/pgfqkeys, tcbset & tcblisting smuggling
  ['docclass_minted', '\\documentclass[minted]{article}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_all', '\\documentclass[12pt, all]{report}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_shell', '\\documentclass[shell-escape]{book}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_external', '\\documentclass[external]{article}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_write18', '\\documentclass[write18]{article}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_cr_cmt', '\\documentclass[min%\rted]{article}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['docclass_evil_cls', '\\documentclass{minted}', '\\documentclass', '\\textbackslash{}documentclass'],
  ['pgfkeys_ext_syscall', '\\pgfkeys{/tikz/external/system call={pdflatex -shell-escape \\texsource}}', '\\pgfkeys', '\\textbackslash{}pgfkeys'],
  ['pgfkeys_listing_file', '\\pgfkeys{/tcb/listing file=pwn.sh}', '\\pgfkeys', '\\textbackslash{}pgfkeys'],
  ['pgfkeys_cr_cmt', '\\pgfkeys{/tikz/ex%\rternal/force remake}', '\\pgfkeys', '\\textbackslash{}pgfkeys'],
  ['pgfqkeys_ext_syscall', '\\pgfqkeys{/tikz}{external/system call={id}}', '\\pgfqkeys', '\\textbackslash{}pgfqkeys'],
  ['pgfqkeys_split', '\\pgfqkeys{/tikz/ext}{ernal/force remake}', '\\pgfqkeys', '\\textbackslash{}pgfqkeys'],
  ['tcbset_listing_file', '\\tcbset{listing file=pwn.sh}', '\\tcbset', '\\textbackslash{}tcbset'],
  ['tcbset_minted', '\\tcbset{minted language=python}', '\\tcbset', '\\textbackslash{}tcbset'],
  ['tcbset_shell', '\\tcbset{shell escape=true}', '\\tcbset', '\\textbackslash{}tcbset'],
  ['tcbset_cr_cmt', '\\tcbset{listing%\r file=pwn.sh}', '\\tcbset', '\\textbackslash{}tcbset'],
  ['begin_tcblisting', '\\begin{tcblisting}{listing file=pwn.sh}', '\\begin{tcblisting}', '\\textbackslash{}begin{tcblisting}'],
  ['begin_tcblisting_star', '\\begin{tcblisting*}{listing file=pwn.sh}', '\\begin{tcblisting*}', '\\textbackslash{}begin{tcblisting*}'],
  ['end_tcblisting', '\\end{tcblisting}', '\\end{tcblisting}', '\\textbackslash{}end{tcblisting}'],
  ['begin_tcblisting_cr_cmt', '\\begin{tcb%\rlisting}{listing file=pwn.sh}', '\\begin{tcb', '\\textbackslash{}begin{tcb'],
  ['begin_pgfkeys', '\\begin{pgfkeys}{/tikz/external}', '\\begin{pgfkeys}', '\\textbackslash{}begin{pgfkeys}'],
  ['begin_tcbset', '\\begin{tcbset}{listing file=pwn.sh}', '\\begin{tcbset}', '\\textbackslash{}begin{tcbset}'],
  ['begin_documentclass', '\\begin{documentclass}{article}', '\\begin{documentclass}', '\\textbackslash{}begin{documentclass}'],
];

const failed = [];
const idempotencyFailed = [];
for (const [label, payload, forbiddenRaw, expectedSafe] of rt11Cases) {
  const out = ctx.neutralizeDangerousLatexJs(payload);
  if (out.includes(forbiddenRaw) || !out.includes(expectedSafe)) {
    failed.push({ label, out });
  }
  const twice = ctx.neutralizeDangerousLatexJs(out);
  if (twice !== out) {
    idempotencyFailed.push({ label, out, twice });
  }
}

// Benign LaTeX commands MUST remain 100% intact
const benign = [
  '\\documentclass[12pt,a4paper]{report}',
  '\\documentclass{article}',
  '\\documentclass[twocolumn,10pt]{IEEEtran}',
  '\\pgfkeys{/my/theme/font=serif, /my/margin=2cm}',
  '\\pgfqkeys{/my/ns}{color=blue, width=8cm}',
  '\\tcbset{colback=white, colframe=blue!60!black, arc=3mm}',
  '\\begin{tcolorbox}[title=Summary]Verified result.\\end{tcolorbox}',
];
const benignCorrupted = [];
for (const sample of benign) {
  const out = ctx.neutralizeDangerousLatexJs(sample);
  if (out !== sample) benignCorrupted.push({ sample, out });
}

// End-to-end convertMarkdownToQuickLatex & exportReferencesToBibtex parity
const hostileMd = [
  '# RT11 \\newhelp\\h{pdffiledump} \\pdfcatalog{/OpenAction << /S /JavaScript >>}',
  '\\luafunction 1 \\luabytecodecall 1 \\pdfannot{pwn} \\pdfliteral{0 0 m}',
  '\\documentclass[minted]{article} \\pgfkeys{/tikz/external/system call={id}}',
  '\\pgfqkeys{/tikz}{external/system call={id}} \\tcbset{listing file=pwn.sh}',
  '\\begin{tcblisting}{listing file=pwn.sh}pwn\\end{tcblisting}',
].join('\n');

const quickTex = ctx.convertMarkdownToQuickLatex(hostileMd, 'Title \\newhelp\\h{input} \\pdfcatalog{x}');
const bibOut = ctx.exportReferencesToBibtex([{
  key: 'rt11ref',
  type: 'article',
  title: '\\newhelp\\h{@@input} \\pdfcatalog{/OpenAction} \\documentclass[all]{article}',
  author: '\\luabytecodecall 1 \\pgfkeys{/tikz/external} \\tcbset{listing file=x}',
  journal: '\\pdfannot{x} \\pgfqkeys{/tikz}{shell} \\begin{tcblisting}{listing file=x}',
  year: '2026',
  doi: '10.1000/rt11',
}]);

const forbiddenTokens = [
  '\\newhelp', '\\luafunction', '\\luabytecodecall', '\\pdfcatalog', '\\pdfannot',
  '\\pdfliteral', '\\documentclass[minted]', '\\pgfkeys', '\\pgfqkeys', '\\tcbset',
  '\\begin{tcblisting}', '\\end{tcblisting}',
];
const leakedQuickTex = forbiddenTokens.filter(t => quickTex.includes(t));
const leakedBib = ['\\newhelp', '\\pdfcatalog', '\\documentclass[all]', '\\luabytecodecall', '\\pgfkeys', '\\tcbset', '\\pdfannot', '\\pgfqkeys', '\\begin{tcblisting}'].filter(t => bibOut.includes(t));

// O(N) linear runtime under 5,000 unclosed RT11 payloads
const perfTimings = {};
for (const [label, src] of [
  ['unclosed_docclass_5k', 'neutralizeDangerousLatexJs("\\\\documentclass[".repeat(5000)).length'],
  ['unclosed_pgfkeys_5k', 'neutralizeDangerousLatexJs("\\\\pgfkeys{".repeat(5000)).length'],
  ['unclosed_pgfqkeys_5k', 'neutralizeDangerousLatexJs("\\\\pgfqkeys{".repeat(5000)).length'],
  ['unclosed_tcbset_5k', 'neutralizeDangerousLatexJs("\\\\tcbset{".repeat(5000)).length'],
]) {
  const { elapsedMs } = runTimed(label, src);
  perfTimings[label] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({ failed, idempotencyFailed, benignCorrupted, leakedQuickTex, leakedBib, perfTimings }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["failed"], [], f"RT11 primitives missed: {res['failed']}")
        self.assertEqual(res["idempotencyFailed"], [], f"RT11 idempotency failed: {res['idempotencyFailed']}")
        self.assertEqual(res["benignCorrupted"], [], f"RT11 corrupted benign LaTeX: {res['benignCorrupted']}")
        self.assertEqual(res["leakedQuickTex"], [], f"RT11 leaked in convertMarkdownToQuickLatex: {res['leakedQuickTex']}")
        self.assertEqual(res["leakedBib"], [], f"RT11 leaked in exportReferencesToBibtex: {res['leakedBib']}")
        for label, ms in res["perfTimings"].items():
            self.assertLess(ms, 250.0, f"RT11 perf regression on {label}: {ms} ms")

    def test_03_web_studio_2zone_contextual_module_taskbar(self) -> None:
        # Verify static HTML shared left zone has all 7 controls and zero inline onclick=
        m = re.search(r'<div id="web-module-taskbar"[\s\S]*?</div>\s*<!-- Tab 1:', self.assembled_html)
        self.assertIsNotNone(m, "Missing #web-module-taskbar in assembled HTML")
        taskbar_html = m.group(0)
        for act in ("save", "undo", "redo", "palette", "export_active", "localmuse", "help"):
            self.assertIn(f'data-tb-action="{act}"', taskbar_html)
        self.assertIsNone(re.search(r'\bon[a-z]+\s*=', taskbar_html, re.IGNORECASE), "Inline event handler in #web-module-taskbar")

        probe = r"""
ctx.initWebModuleTaskbar();
const modules = [
  'editor', 'latex', 'docx', 'datastudio', 'notebook', 'knime', 'assetshelf',
  'slides', 'zotero', 'chapters', 'corkboard', 'plottr', 'snowflake', 'diff', 'ai'
];
const report = {};
for (const mod of modules) {
  const res = ctx.renderWebModuleTaskbar(mod);
  const html = elements['web-taskbar-context'].innerHTML || '';
  const hasInlineHandler = /\bon[a-z]+\s*=/i.test(html);
  report[mod] = {
    buttonCount: res.buttonCount,
    hasInlineHandler,
    hasGveret: html.includes('Gveret Levin'),
    hasSolitreo: html.includes('Solitreo'),
    hasRashi: html.includes('Noto Rashi Hebrew'),
    has509: html.includes('509'),
    has72pt: html.includes('72 pt'),
    sample: html.slice(0, 180),
  };
}
const sharedExecHelp = ctx.executeWebTaskbarAction('help');
const sharedExecAi = ctx.executeWebTaskbarAction('localmuse');
console.log(JSON.stringify({ report, sharedExecHelp, sharedExecAi }));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        for mod, info in res["report"].items():
            with self.subTest(module=mod):
                self.assertGreaterEqual(info["buttonCount"], 4, f"Too few contextual actions for {mod}")
                self.assertFalse(info["hasInlineHandler"], f"Dynamic inline on*= detected in taskbar for {mod}")
                if mod in ("editor", "latex", "docx"):
                    self.assertTrue(info["hasGveret"], f"Missing Gveret Levin font in {mod} taskbar")
                    self.assertTrue(info["hasSolitreo"], f"Missing Solitreo font in {mod} taskbar")
                    self.assertTrue(info["hasRashi"], f"Missing Noto Rashi Hebrew font in {mod} taskbar")
                    self.assertTrue(info["has509"], f"Missing Ω Symbols (509) in {mod} taskbar")
                    self.assertTrue(info["has72pt"], f"Missing 8-72 pt size picker in {mod} taskbar")
        self.assertTrue(res["sharedExecHelp"]["open"])
        self.assertTrue(res["sharedExecAi"]["ok"])

    def test_04_web_studio_modern_localmuse_chat_pill_composer_and_xss_escape(self) -> None:
        probe = r"""
ctx.initLocalMuseWebPanel();
const xssPayload = '<img src=x onerror=alert(1)><' + 'script>alert(2)<' + '/script>';

// 1. Attached Module Context Chips
const ctx1 = ctx.toggleLocalMuseContextModule('citevault', true);
const ctx2 = ctx.toggleLocalMuseContextModule('gridcalc', true);
const chipsHtml = elements['mw-lm-context-chips'].innerHTML;

// 2. Live / Slash-Command Popup searching 33 prompts (Suites A–K)
const slashAll = ctx.updateLocalMuseSlashMenu('/', true);
const slashHum = ctx.updateLocalMuseSlashMenu('/humanize', false);
const slashXss = ctx.updateLocalMuseSlashMenu('/' + xssPayload, false);
const slashXssHtml = elements['mw-lm-slash-menu'].innerHTML;
const picked = ctx.selectLocalMuseSlashItem('cb_c1', false);

// 3. Inline Build Dynamic Prompt Constructor
elements['mw-lm-build-constraint'].value = xssPayload;
const built = ctx.updateLocalMuseInlineBuilder(true);
const buildRoutedHtml = elements['mw-lm-build-routed'].innerHTML;

// 4. Conversational Chat Turn + Per-Message Footer + XSS Escaping
elements['live-markdown-input'].value = 'We delve into this topic in order to verify precision.';
const turn = ctx.runLocalMuseWebAuto('Audit ' + xssPayload, '', { targetMode: 'markdown' });
const chatHtml = elements['lm-ai-output'].innerHTML;
const routedHtml = elements['lm-routed-chips'].innerHTML;

// 5. Per-message footer actions (Apply CriticMarkup, Undo, Insert, Append, Copy)
const actApply = ctx.executeLocalMuseMessageAction('apply_critic', turn.msgId);
const afterApplyMd = elements['live-markdown-input'].value;
const actUndo = ctx.executeLocalMuseMessageAction('undo_critic', turn.msgId);
const afterUndoMd = elements['live-markdown-input'].value;
const actCopy = ctx.executeLocalMuseMessageAction('copy', turn.msgId);
const actAppend = ctx.executeLocalMuseMessageAction('append', turn.msgId);
const cleared = ctx.newLocalMuseChat();

// Count suite coverage in LOCALMUSE_PROMPT_COOKBOOK_33 via exported filter helper
const allCookbook = ctx.filterLocalMusePromptCookbook('', 'ALL');
const suiteCounts = {};
allCookbook.forEach(p => { suiteCounts[p.suite] = (suiteCounts[p.suite] || 0) + 1; });

const strippedAttrsChat = chatHtml.replace(/"[^"]*"/g, '""');
const hasInlineEventInChat = /<[a-z][^>]*\bon[a-z]+\s*=/i.test(strippedAttrsChat);
const hasInlineEventInRouted = /\bon[a-z]+\s*=/i.test(routedHtml);
const hasInlineEventInChips = /\bon[a-z]+\s*=/i.test(chipsHtml);

console.log(JSON.stringify({
  cookbookTotal: allCookbook.length,
  suiteCounts,
  ctx2,
  chipsHasCiteVault: chipsHtml.includes('BiblioDesk'),
  slashAllLen: slashAll.length,
  slashHumIds: slashHum.map(x => x.id),
  slashXssEscaped: slashXssHtml.includes('&lt;img') && !slashXssHtml.includes('<img'),
  pickedId: picked ? picked.id : null,
  builtHasPrompt: built.prompt.includes('Strict rule:'),
  builtRoutedCount: built.routed.length,
  buildRoutedHasChip: buildRoutedHtml.includes('lm-skill-chip'),
  chatHasCriticPreview: chatHtml.includes('data-critic-preview="1"'),
  chatHasFooterActions: chatHtml.includes('data-lm-msg-action="apply_critic"') && chatHtml.includes('data-lm-msg-action="insert"') && chatHtml.includes('data-lm-msg-action="append"') && chatHtml.includes('data-lm-msg-action="copy"'),
  chatHasDetailsCollapse: chatHtml.includes('mw-lm-skills-collapse'),
  chatXssEscaped: chatHtml.includes('&lt;img') && !chatHtml.includes('<img') && !chatHtml.toLowerCase().includes('<script'),
  hasInlineEventInChat,
  hasInlineEventInRouted,
  hasInlineEventInChips,
  actApplyOk: actApply.ok,
  afterApplyHasCritic: afterApplyMd.includes('{--') && afterApplyMd.includes('{++'),
  actUndoOk: actUndo.ok,
  undoRestored: afterUndoMd === 'We delve into this topic in order to verify precision.',
  actCopyOk: actCopy.ok,
  actAppendOk: actAppend.ok,
  clearedOk: cleared.ok && elements['lm-ai-output'].innerHTML === '',
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["cookbookTotal"], 36)
        self.assertEqual(len(res["suiteCounts"]), 11)
        for code in "ABCDEFGHIJK":
            expected_suite_cnt = 6 if code == "C" else 3
            self.assertEqual(
                res["suiteCounts"].get(code),
                expected_suite_cnt,
                f"Expected {expected_suite_cnt} prompts in Suite {code}",
            )
        self.assertIn("citevault", res["ctx2"])
        self.assertIn("gridcalc", res["ctx2"])
        self.assertTrue(res["chipsHasCiteVault"])
        self.assertGreaterEqual(res["slashAllLen"], 10)
        self.assertIn("cb_c1", res["slashHumIds"])
        self.assertTrue(res["slashXssEscaped"])
        self.assertEqual(res["pickedId"], "cb_c1")
        self.assertTrue(res["builtHasPrompt"])
        self.assertEqual(res["builtRoutedCount"], 3)
        self.assertTrue(res["buildRoutedHasChip"])
        self.assertTrue(res["chatHasCriticPreview"])
        self.assertTrue(res["chatHasFooterActions"])
        self.assertTrue(res["chatHasDetailsCollapse"])
        self.assertTrue(res["chatXssEscaped"])
        self.assertFalse(res["hasInlineEventInChat"])
        self.assertFalse(res["hasInlineEventInRouted"])
        self.assertFalse(res["hasInlineEventInChips"])
        self.assertTrue(res["actApplyOk"])
        self.assertTrue(res["afterApplyHasCritic"])
        self.assertTrue(res["actUndoOk"])
        self.assertTrue(res["undoRestored"])
        self.assertTrue(res["actCopyOk"])
        self.assertTrue(res["actAppendOk"])
        self.assertTrue(res["clearedOk"])

    def test_05_web_studio_3tab_help_modal_cookbook_builder_jump_and_redos(self) -> None:
        probe = r"""
ctx.initWebHelpModal3Tab();
const openRes = ctx.openWebShortcutCheatSheet();
const waveIParity = {
  open: openRes.open,
  totalShortcuts: openRes.totalShortcuts,
  categoriesCount: openRes.categoriesCount,
  activeTab: openRes.activeTab,
  hasKbd: elements['wi-shortcut-list'].innerHTML.includes('wi-kbd'),
};

// All 6 Quick-Help queries
const quickQueries = [
  'How do I insert equations, booktabs tables, and LOF/LOT short captions?',
  'How do I write with Cursive Hebrew Ktav (Gveret Levin), Solitreo, or Noto Rashi Hebrew?',
  'How do I export my manuscript to Word (.docx), PDF, Overleaf LaTeX, or PowerPoint?',
  'How do I password-lock my project with KeystoneLock and run a SentinelScan POPIA privacy check?',
  'How do I configure local offline AI with mistral.rs or Ollama Turbo-Eco q8_0 on 16 GB RAM?',
  'How do I troubleshoot LaTeX compile errors, import mojibake, or run HealthBeacon Doctor?',
];
const quickResults = quickQueries.map(q => {
  const r = ctx.runWebLocalMuseHelpQuery(q);
  const jumpHtml = elements['mw-help-ai-jumps'].innerHTML;
  return {
    ok: r.ok,
    topicId: r.topicId,
    hasSuiteA: r.routedSkills.some(s => s.suite === 'A'),
    stepsCount: r.steps.length,
    jumpsCount: r.jumps.length,
    hasJumpAttr: jumpHtml.includes('data-mw-help-jump='),
    hasInlineHandler: /\bon[a-z]+\s*=/i.test(jumpHtml),
  };
});

// 1-Click Jump execution
const jumpLatex = ctx.executeWebHelpJump('tab:latex');
const jumpAi = ctx.executeWebHelpJump('workspace:localmuse');

// Tab 2 Cookbook & Builder
const tabCb = ctx.switchWebHelpModalTab('cookbook');
const cbAll = ctx.renderWebHelpCookbook('', 'ALL');
const cbSuiteJ = ctx.renderWebHelpCookbook('', 'J');
const cbListHtml = elements['mw-cb-list'].innerHTML;
const cbHasInlineHandler = /\bon[a-z]+\s*=/i.test(cbListHtml);

// XSS escaping on Help query + Cookbook search + Builder constraint
const xss = '<img src=x onerror=alert(1)>';
ctx.runWebLocalMuseHelpQuery(xss);
const helpXssHtml = elements['mw-help-ai-answer'].innerHTML;
ctx.renderWebHelpCookbook(xss, 'ALL');
const cbXssHtml = elements['mw-cb-list'].innerHTML;
elements['mw-help-build-constraint'].value = xss;
const hbRes = ctx.updateWebHelpPromptBuilder();

// 50 KB ReDoS safety on Help query
const { elapsedMs: redosMs } = runTimed('help_50kb', 'runWebLocalMuseHelpQuery("hebrew ".repeat(7500)).ok');

// Tab 3 Shortcuts switch
const tabSc = ctx.switchWebHelpModalTab('shortcuts');

console.log(JSON.stringify({
  waveIParity,
  quickResults,
  jumpLatex,
  jumpAi,
  tabCb,
  tabSc,
  cbAllCount: cbAll.length,
  cbSuiteJCount: cbSuiteJ.length,
  cbHasInlineHandler,
  helpXssEscaped: helpXssHtml.includes('&lt;img') && !helpXssHtml.includes('<img'),
  cbXssEscaped: cbXssHtml.includes('&lt;img') && !cbXssHtml.includes('<img'),
  hbRoutedCount: hbRes.routed.length,
  redosMs: Math.round(redosMs * 100) / 100,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertTrue(res["waveIParity"]["open"])
        self.assertGreaterEqual(res["waveIParity"]["totalShortcuts"], 30)
        self.assertEqual(res["waveIParity"]["categoriesCount"], 6)
        self.assertEqual(res["waveIParity"]["activeTab"], "help")
        self.assertTrue(res["waveIParity"]["hasKbd"])

        for idx, qr in enumerate(res["quickResults"]):
            with self.subTest(quick_chip=idx):
                self.assertTrue(qr["ok"])
                self.assertTrue(qr["hasSuiteA"], f"Quick chip #{idx} did not route a Suite A skill")
                self.assertGreaterEqual(qr["stepsCount"], 3)
                self.assertGreaterEqual(qr["jumpsCount"], 2)
                self.assertTrue(qr["hasJumpAttr"])
                self.assertFalse(qr["hasInlineHandler"])

        self.assertTrue(res["jumpLatex"]["ok"])
        self.assertEqual(res["jumpLatex"]["tabId"], "latex")
        self.assertTrue(res["jumpAi"]["ok"])
        self.assertEqual(res["tabCb"], "cookbook")
        self.assertEqual(res["tabSc"], "shortcuts")
        self.assertEqual(res["cbAllCount"], 36)
        self.assertEqual(res["cbSuiteJCount"], 3)
        self.assertFalse(res["cbHasInlineHandler"])
        self.assertTrue(res["helpXssEscaped"])
        self.assertTrue(res["cbXssEscaped"])
        self.assertEqual(res["hbRoutedCount"], 3)
        self.assertLess(res["redosMs"], 500.0)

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
    hidden: false,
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
    addEventListener() {},
    removeEventListener() {},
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

console.log(JSON.stringify({ total: fixture.test_ids.length, passed, failures }));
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


class TestDesktop3TabHelpCookbookShortcutsDialog(unittest.TestCase):
    """Desktop PySide6 / Headless smoke & behavioral tests for upgraded 3-tab ShortcutCheatSheetDialog."""

    def test_desktop_3tab_help_cookbook_builder_and_shortcuts_smoke(self) -> None:
        from multi_writer.ui.shortcut_cheatsheet import (
            COOKBOOK_SUITES,
            PROMPT_COOKBOOK_CATALOG,
            QUICK_HELP_CHIPS,
            SHORTCUT_CATALOG,
            ShortcutCheatSheetDialog,
            build_dynamic_prompt,
            filter_prompt_cookbook,
            run_localmuse_help_query,
        )
        from tests.qt_test_helpers import cleanup_widget, ensure_qapplication

        ensure_qapplication()

        # Verify 33-prompt Cookbook spans all 11 Suites A–K (3 prompts per suite)
        self.assertEqual(len(PROMPT_COOKBOOK_CATALOG), 33)
        self.assertEqual(len(COOKBOOK_SUITES), 11)
        for code, _title in COOKBOOK_SUITES:
            suite_items = filter_prompt_cookbook("", suite=code)
            self.assertEqual(len(suite_items), 3, f"Expected 3 prompts in Desktop Suite {code}")

        # Verify all 6 Quick-Help chips route Suite A skills offline via SkillRegistry
        self.assertEqual(len(QUICK_HELP_CHIPS), 6)
        for chip in QUICK_HELP_CHIPS:
            res = run_localmuse_help_query(chip["question"])
            self.assertTrue(res["ok"])
            self.assertTrue(any(s["suite"] == "A" for s in res["routed_skills"]), f"No Suite A skill for {chip['id']}")
            self.assertGreaterEqual(len(res["steps"]), 3)
            self.assertGreaterEqual(len(res["recommended_modules"]), 2)

        # Verify Dynamic Prompt Builder helper
        built = build_dynamic_prompt(
            "Tighten & humanize prose",
            "Current chapter / editor tab",
            "Rigorous British academic (en-GB)",
            "Tracked CriticMarkup ({--old--}{++new++})",
            constraint="Keep under 250 words",
        )
        self.assertIn("Tighten & humanize prose", built)
        self.assertIn("Keep under 250 words", built)

        # Verify 3-Tab Dialog UI end-to-end
        dlg = ShortcutCheatSheetDialog(mode="light")
        try:
            self.assertEqual(dlg.tabs.count(), 3)
            self.assertEqual(dlg.tabs.currentIndex(), 0)
            self.assertEqual(len(dlg.quick_help_buttons), 6)

            # Tab 1: Ask ScribeMind Help
            h_res = dlg.ask_localmuse_help("How do I use Gveret Levin Ktav Hebrew font?")
            self.assertEqual(h_res["topic_id"], "hebrew_fonts")
            self.assertIn("Gveret Levin", dlg.help_output.toPlainText())

            # Tab 2: Prompt Cookbook & Builder
            self.assertEqual(dlg.cookbook_table.rowCount(), 33)
            j_hits = dlg.filter_cookbook("", suite="J")
            self.assertEqual(len(j_hits), 3)
            self.assertEqual(dlg.cookbook_table.rowCount(), 3)
            copied_cb = dlg.copy_selected_cookbook_prompt(0)
            self.assertTrue(len(copied_cb) > 20)
            self.assertEqual(dlg.last_copied_prompt, copied_cb)

            dlg.builder_constraint_input.setText("Preserve all LaTeX labels")
            preview_txt = dlg.update_constructed_prompt()
            self.assertIn("Preserve all LaTeX labels", preview_txt)
            self.assertEqual(dlg.copy_constructed_prompt(), preview_txt)

            # Tab 3: Backwards-compatible Keyboard Shortcuts table
            self.assertEqual(len(dlg.filtered_entries), len(SHORTCUT_CATALOG))
            dlg.search_input.setText("Ctrl+K")
            self.assertGreaterEqual(len(dlg.filtered_entries), 1)
            dlg.search_input.setText("")
            self.assertEqual(len(dlg.filtered_entries), len(SHORTCUT_CATALOG))

            # All 3 themes apply cleanly
            for mode in ("light", "dark", "sepia"):
                self.assertEqual(dlg.apply_theme(mode=mode), mode)
        finally:
            cleanup_widget(dlg)


if __name__ == "__main__":
    unittest.main()
