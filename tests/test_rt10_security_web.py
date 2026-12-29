"""
Red-Team Round 10 — Web Studio LaTeX/BibTeX (RT10-C1) & SVG (RT10-H1) Parity Regression Suite
=============================================================================================
Tests freshly assembled Web Studio HTML (`scripts.build_web_studio.assemble_web_studio()`)
inside Node.js `vm` with strict execution timeouts (`timeout: 1000` ms) to permanently
verify 100% Web Studio parity with Round 10 security findings:

  - RT10-C1 CRITICAL (`web_studio/src/base_studio.html` — `neutralizeDangerousLatexJs`):
      * Neutralizes ANY `\\begin{...}` / `\\end{...}` whose comment/whitespace-stripped
        environment name matches `DANGEROUS_TEX_CORE_ALTS_JS`, contains `@` or `:`, or
        is in `DANGEROUS_LATEX_ENVS_JS` (closing the universal LaTeX2e `\\csname`
        launcher: `\\begin{@@input}`, `\\begin{input}`, `\\begin{directlua}`,
        `\\begin{pdffiledump}`, `\\begin{ExplSyntaxOn}`, `\\begin{sys_shell_now:n}`,
        `\\begin{file_input:n}`, `\\begin{verbatimwrite}`, etc. — including LF/CRLF/
        bare-CR comment-split smuggling).
      * Syncs ALL 13 RT9-C2 + RT10-C1 standard-package & kernel primitives
        (`pgfplotstabletypeset`, `pgfplotstablesave`, `tcbuselibrary{...minted/all/external/shell...}`,
        `tcbinputlisting`, `embedfile`, `attachfile`, `textattachfile`, `includepdf`,
        `includepdfmerge`, `DTLloaddb`, `DTLloadrawdb`, `csvreader`, `verbatimwrite`,
        `CatchFileBetweenTags`, `includestandalone`, `externaldocument`,
        `tikzset`/`pgfplotsset` with `external`/`system call`/`shell`, `ExpandArgs`,
        `PassOptionsToPackage`/`PassOptionsToClass` dangerous opts/packages,
        `NewEnvironmentCopy`/`RenewEnvironmentCopy`/`DeclareEnvironmentCopy`,
        `pyluatex`, `perltex`, `texosquery`) across `neutralizeDangerousLatexJs`,
        `convertMarkdownToQuickLatex`, and `exportReferencesToBibtex`.

  - RT10-H1 HIGH (`web_studio/src/base_studio.html` & `web_studio/src/wave_m2_explorer.js`):
      * Unconditionally strips `xml:base` / `base`, `manifest`, `profile`, `srcset`,
        `poster`, `ping`, and raw-URL `background` attributes on ALL elements (including
        `<svg>` and `<g>`) AND strips foreign-namespace XHTML elements (`h:body`, `body`,
        `h:table`, `table`, `h:td`, `td`, `h:html`, `html`, `h:head`, `head`, `h:img`,
        `img`, `h:video`, `video`, `h:source`, `source`, `link`, `meta`, `base`, `form`,
        `input`, `frame`, `frameset`, plus explicit foreign `xmlns="..."` subtrees) in
        BOTH `sanitizeSvgXmlStrict` (`_isSafeSvgStrictAttrValue` / `sanitizeBaseSvgForEmbedding`)
        and `m2SanitizeSvgAllowlistXml` (`m2IsSafeSvgAttrValue` / `sanitizeSvgForExplorerPreview`).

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
  const out = vm.runInContext(fnSource, ctx, { filename: `rt10_${label}.js`, timeout: 1000 });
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


class TestRt10SecurityWebStudio(unittest.TestCase):
    """Round 10 Web Studio RT10-C1 (LaTeX/BibTeX) & RT10-H1 (SVG) parity regression suite."""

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

        # Zero unsplit forbidden clinical accession prefixes across Round 10 owned files
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        for rel in (
            "web_studio/src/base_studio.html",
            "web_studio/src/wave_m2_explorer.js",
            "tests/test_rt10_security_web.py",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            m = forbidden_re.search(txt)
            self.assertIsNone(m, f"Forbidden clinical accession literal in {rel}: {m.group(0) if m else ''}")

    def test_02_rt10_c1_universal_begin_end_launcher_and_std_pkg_primitives(self) -> None:
        probe = r"""
const rt10Cases = [
  // Universal \begin{<primitive>} / \end{<primitive>} LaTeX2e \csname launchers
  ['begin_atat_input', '\\begin{@@input}{/etc/passwd}\\endgroup', '\\begin{@@input}', '\\textbackslash{}begin{@@input}'],
  ['end_atat_input', '\\end{@@input}', '\\end{@@input}', '\\textbackslash{}end{@@input}'],
  ['begin_input', '\\begin{input}{/etc/passwd}\\endgroup', '\\begin{input}', '\\textbackslash{}begin{input}'],
  ['end_input', '\\end{input}', '\\end{input}', '\\textbackslash{}end{input}'],
  ['begin_input_cr_cmt', '\\begin{in%\rput}{/etc/passwd}\\endgroup', '\\begin{in', '\\textbackslash{}begin{in'],
  ['begin_atat_input_crlf_cmt', '\\begin{@@%\r\ninput}{/etc/passwd}\\endgroup', '\\begin{@@', '\\textbackslash{}begin{@@'],
  ['begin_at_macro_generic', '\\begin{foo@bar}{x}\\endgroup', '\\begin{foo@bar}', '\\textbackslash{}begin{foo@bar}'],
  ['end_at_macro_generic', '\\end{foo@bar}', '\\end{foo@bar}', '\\textbackslash{}end{foo@bar}'],
  ['begin_directlua', '\\begin{directlua}{os.execute("id")}\\endgroup', '\\begin{directlua}', '\\textbackslash{}begin{directlua}'],
  ['end_directlua', '\\end{directlua}', '\\end{directlua}', '\\textbackslash{}end{directlua}'],
  ['begin_directlua_lf_cmt', '\\begin{direct%\nlua}{os.execute("id")}\\endgroup', '\\begin{direct', '\\textbackslash{}begin{direct'],
  ['begin_pdffiledump', '\\begin{pdffiledump}offset 0 length 20 {/etc/passwd}\\endgroup', '\\begin{pdffiledump}', '\\textbackslash{}begin{pdffiledump}'],
  ['begin_explsyntaxon', '\\begin{ExplSyntaxOn}\\endgroup', '\\begin{ExplSyntaxOn}', '\\textbackslash{}begin{ExplSyntaxOn}'],
  ['end_explsyntaxon', '\\end{ExplSyntaxOn}', '\\end{ExplSyntaxOn}', '\\textbackslash{}end{ExplSyntaxOn}'],
  ['begin_sys_shell_now', '\\begin{sys_shell_now:n}{id}\\endgroup', '\\begin{sys_shell_now:n}', '\\textbackslash{}begin{sys_shell_now:n}'],
  ['end_sys_shell_now', '\\end{sys_shell_now:n}', '\\end{sys_shell_now:n}', '\\textbackslash{}end{sys_shell_now:n}'],
  ['begin_file_input_n', '\\begin{file_input:n}{/etc/passwd}\\endgroup', '\\begin{file_input:n}', '\\textbackslash{}begin{file_input:n}'],
  ['begin_iow_open', '\\begin{iow_open:Nn}\\g_tmpa_iow{pwn.txt}\\endgroup', '\\begin{iow_open:Nn}', '\\textbackslash{}begin{iow_open:Nn}'],
  ['begin_lua_now', '\\begin{lua_now:n}{tex.sprint("pwn")}\\endgroup', '\\begin{lua_now:n}', '\\textbackslash{}begin{lua_now:n}'],
  ['begin_colon_cmt', '\\begin{my_mod%\r:n}{x}\\endgroup', '\\begin{my_mod', '\\textbackslash{}begin{my_mod'],
  ['begin_verbatimwrite', '\\begin{verbatimwrite}{evil.sh}', '\\begin{verbatimwrite}', '\\textbackslash{}begin{verbatimwrite}'],
  ['begin_verbatimwrite_star', '\\begin{verbatimwrite*}{evil.sh}', '\\begin{verbatimwrite*}', '\\textbackslash{}begin{verbatimwrite*}'],
  ['end_verbatimwrite', '\\end{verbatimwrite}', '\\end{verbatimwrite}', '\\textbackslash{}end{verbatimwrite}'],
  ['begin_verbatimwrite_cr_cmt', '\\begin{verba%\rtimwrite}{evil.sh}', '\\begin{verba', '\\textbackslash{}begin{verba'],
  ['begin_write18', '\\begin{write18}{id}\\endgroup', '\\begin{write18}', '\\textbackslash{}begin{write18}'],
  ['begin_write_space_18', '\\begin{write 18}{id}\\endgroup', '\\begin{write 18}', '\\textbackslash{}begin{write 18}'],
  ['begin_write', '\\begin{write}18{id}\\endgroup', '\\begin{write}', '\\textbackslash{}begin{write}'],
  ['begin_immediate', '\\begin{immediate}\\endgroup', '\\begin{immediate}', '\\textbackslash{}begin{immediate}'],
  ['begin_openout', '\\begin{openout}1=evil.sh\\endgroup', '\\begin{openout}', '\\textbackslash{}begin{openout}'],
  ['begin_catcode', '\\begin{catcode}92=0\\endgroup', '\\begin{catcode}', '\\textbackslash{}begin{catcode}'],
  ['begin_usename', '\\begin{UseName}{input}\\endgroup', '\\begin{UseName}', '\\textbackslash{}begin{UseName}'],
  ['begin_csuse', '\\begin{csuse}{input}\\endgroup', '\\begin{csuse}', '\\textbackslash{}begin{csuse}'],
  ['begin_expandargs', '\\begin{ExpandArgs}{c}\\endgroup', '\\begin{ExpandArgs}', '\\textbackslash{}begin{ExpandArgs}'],
  ['begin_passopts_pkg', '\\begin{PassOptionsToPackage}{minted}{tcolorbox}\\endgroup', '\\begin{PassOptionsToPackage}', '\\textbackslash{}begin{PassOptionsToPackage}'],
  ['begin_passopts_cls', '\\begin{PassOptionsToClass}{shell}{article}\\endgroup', '\\begin{PassOptionsToClass}', '\\textbackslash{}begin{PassOptionsToClass}'],
  ['begin_tcbuselibrary', '\\begin{tcbuselibrary}{minted}\\endgroup', '\\begin{tcbuselibrary}', '\\textbackslash{}begin{tcbuselibrary}'],
  ['begin_tikzset', '\\begin{tikzset}{external/system call={id}}\\endgroup', '\\begin{tikzset}', '\\textbackslash{}begin{tikzset}'],
  ['begin_pgfplotsset', '\\begin{pgfplotsset}{external/system call={id}}\\endgroup', '\\begin{pgfplotsset}', '\\textbackslash{}begin{pgfplotsset}'],
  ['begin_pyluatex', '\\begin{pyluatex}', '\\begin{pyluatex}', '\\textbackslash{}begin{pyluatex}'],
  ['begin_perltex', '\\begin{perltex}', '\\begin{perltex}', '\\textbackslash{}begin{perltex}'],
  ['begin_texosquery', '\\begin{texosquery}', '\\begin{texosquery}', '\\textbackslash{}begin{texosquery}'],
  ['begin_newenvcopy', '\\begin{NewEnvironmentCopy}{a}{b}', '\\begin{NewEnvironmentCopy}', '\\textbackslash{}begin{NewEnvironmentCopy}'],

  // All 13 RT9-C2 + RT10-C1 standard-package & kernel primitives
  ['pgfplotstabletypeset', '\\pgfplotstabletypeset{/etc/passwd}', '\\pgfplotstabletypeset', '\\textbackslash{}pgfplotstabletypeset'],
  ['pgfplotstablesave', '\\pgfplotstablesave{\\tbl}{evil.sh}', '\\pgfplotstablesave', '\\textbackslash{}pgfplotstablesave'],
  ['tcbuselibrary_minted', '\\tcbuselibrary{minted}', '\\tcbuselibrary', '\\textbackslash{}tcbuselibrary'],
  ['tcbuselibrary_all', '\\tcbuselibrary{all}', '\\tcbuselibrary', '\\textbackslash{}tcbuselibrary'],
  ['tcbuselibrary_external', '\\tcbuselibrary{external}', '\\tcbuselibrary', '\\textbackslash{}tcbuselibrary'],
  ['tcbuselibrary_shell', '\\tcbuselibrary{shell}', '\\tcbuselibrary', '\\textbackslash{}tcbuselibrary'],
  ['tcbuselibrary_cr_cmt', '\\tcbuselibrary{skins, min%\rted}', '\\tcbuselibrary', '\\textbackslash{}tcbuselibrary'],
  ['tcbinputlisting', '\\tcbinputlisting{listing file=/etc/passwd}', '\\tcbinputlisting', '\\textbackslash{}tcbinputlisting'],
  ['embedfile', '\\embedfile{/etc/passwd}', '\\embedfile', '\\textbackslash{}embedfile'],
  ['attachfile', '\\attachfile{/etc/passwd}', '\\attachfile', '\\textbackslash{}attachfile'],
  ['textattachfile', '\\textattachfile{/etc/passwd}{click}', '\\textattachfile', '\\textbackslash{}textattachfile'],
  ['includepdf', '\\includepdf[pages=-]{/etc/passwd}', '\\includepdf', '\\textbackslash{}includepdf'],
  ['includepdfmerge', '\\includepdfmerge{/etc/passwd,-}', '\\includepdfmerge', '\\textbackslash{}includepdfmerge'],
  ['dtlloaddb', '\\DTLloaddb{db}{/etc/passwd}', '\\DTLloaddb', '\\textbackslash{}DTLloaddb'],
  ['dtlloadrawdb', '\\DTLloadrawdb{db}{/etc/passwd}', '\\DTLloadrawdb', '\\textbackslash{}DTLloadrawdb'],
  ['csvreader', '\\csvreader{/etc/passwd}{}{\\csvcoli}', '\\csvreader', '\\textbackslash{}csvreader'],
  ['csvautotabular', '\\csvautotabular{/etc/passwd}', '\\csvautotabular', '\\textbackslash{}csvautotabular'],
  ['csvautolongtable', '\\csvautolongtable{/etc/passwd}', '\\csvautolongtable', '\\textbackslash{}csvautolongtable'],
  ['csvloop', '\\csvloop{file=/etc/passwd}', '\\csvloop', '\\textbackslash{}csvloop'],
  ['verbatimwrite_cmd', '\\verbatimwrite{evil.sh}', '\\verbatimwrite', '\\textbackslash{}verbatimwrite'],
  ['catchfilebetweentags', '\\CatchFileBetweenTags\\x{/etc/passwd}{a}{b}', '\\CatchFileBetweenTags', '\\textbackslash{}CatchFileBetweenTags'],
  ['includestandalone', '\\includestandalone{evil}', '\\includestandalone', '\\textbackslash{}includestandalone'],
  ['externaldocument', '\\externaldocument{secret}', '\\externaldocument', '\\textbackslash{}externaldocument'],
  ['tikzset_ext_syscall', '\\tikzset{external/system call={pdflatex -shell-escape \\texsource}}', '\\tikzset', '\\textbackslash{}tikzset'],
  ['tikzset_ext_cr_cmt', '\\tikzset{ex%\rternal/force remake}', '\\tikzset', '\\textbackslash{}tikzset'],
  ['pgfplotsset_ext_syscall', '\\pgfplotsset{external/system call={id}}', '\\pgfplotsset', '\\textbackslash{}pgfplotsset'],
  ['pgfplotsset_shell', '\\pgfplotsset{shell escape=true}', '\\pgfplotsset', '\\textbackslash{}pgfplotsset'],
  ['expandargs', '\\ExpandArgs{c}\\foo', '\\ExpandArgs', '\\textbackslash{}ExpandArgs'],
  ['passopts_pkg_minted', '\\PassOptionsToPackage{minted}{tcolorbox}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_all', '\\PassOptionsToPackage{all}{tcolorbox}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_external', '\\PassOptionsToPackage{external}{tcolorbox}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_shell', '\\PassOptionsToPackage{shell-escape}{graphicx}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_write18', '\\PassOptionsToPackage{write18}{foo}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_cr_cmt', '\\PassOptionsToPackage{min%\rted}{tcolorbox}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_target_minted', '\\PassOptionsToPackage{final}{minted}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_target_pyluatex', '\\PassOptionsToPackage{opt}{pyluatex}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_target_cr_cmt', '\\PassOptionsToPackage{opt}%\r{py%\rluatex}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_target_perltex', '\\PassOptionsToPackage{opt}{perltex}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_pkg_target_texosquery', '\\PassOptionsToPackage{opt}{texosquery}', '\\PassOptionsToPackage', '\\textbackslash{}PassOptionsToPackage'],
  ['passopts_cls_shell', '\\PassOptionsToClass{shell}{article}', '\\PassOptionsToClass', '\\textbackslash{}PassOptionsToClass'],
  ['passopts_cls_minted', '\\PassOptionsToClass{minted}{book}', '\\PassOptionsToClass', '\\textbackslash{}PassOptionsToClass'],
  ['passopts_cls_all', '\\PassOptionsToClass{all}{report}', '\\PassOptionsToClass', '\\textbackslash{}PassOptionsToClass'],
  ['newenvcopy', '\\NewEnvironmentCopy{safe}{input}', '\\NewEnvironmentCopy', '\\textbackslash{}NewEnvironmentCopy'],
  ['renewenvcopy', '\\RenewEnvironmentCopy{document}{directlua}', '\\RenewEnvironmentCopy', '\\textbackslash{}RenewEnvironmentCopy'],
  ['declareenvcopy', '\\DeclareEnvironmentCopy{foo}{@@input}', '\\DeclareEnvironmentCopy', '\\textbackslash{}DeclareEnvironmentCopy'],
  ['pyluatex_cmd', '\\pyluatex{print(1)}', '\\pyluatex', '\\textbackslash{}pyluatex'],
  ['perltex_cmd', '\\perltex{system("id")}', '\\perltex', '\\textbackslash{}perltex'],
  ['texosquery_cmd', '\\texosquery\\res{-f /etc/passwd}', '\\texosquery', '\\textbackslash{}texosquery'],
  ['usepackage_pyluatex', '\\usepackage{pyluatex}', '\\usepackage', '\\textbackslash{}usepackage'],
  ['usepackage_perltex', '\\usepackage{perltex}', '\\usepackage', '\\textbackslash{}usepackage'],
  ['usepackage_texosquery', '\\usepackage{texosquery}', '\\usepackage', '\\textbackslash{}usepackage'],
];

const primitiveFailed = [];
const idempotencyFailed = [];
for (const [label, payload, forbiddenRaw, expectedSafe] of rt10Cases) {
  const out = ctx.neutralizeDangerousLatexJs(payload);
  if (out.includes(forbiddenRaw) || !out.includes(expectedSafe)) {
    primitiveFailed.push({ label, out });
  }
  const twice = ctx.neutralizeDangerousLatexJs(out);
  if (twice !== out) {
    idempotencyFailed.push({ label, out, twice });
  }
}

// Benign LaTeX environments & commands MUST remain 100% intact
const benignSamples = [
  '\\begin{document}\nHello\\end{document}',
  '\\begin{table}[htbp]\\begin{tabular}{lcc}a&b&c\\end{tabular}\\end{table}',
  '\\begin{tabularx}{\\textwidth}{lX}a&b\\end{tabularx}',
  '\\begin{longtable}{ll}a&b\\end{longtable}',
  '\\begin{figure}[t]\\centering\\includegraphics{fig1.pdf}\\end{figure}',
  '\\begin{equation}E = mc^2\\end{equation}',
  '\\begin{align*}a &= b + c\\end{align*}',
  '\\begin{cases}1 & x > 0 \\\\ 0 & x \\le 0\\end{cases}',
  '\\begin{bmatrix}1 & 0 \\\\ 0 & 1\\end{bmatrix}',
  '\\begin{itemize}\\item One\\end{itemize}',
  '\\begin{enumerate}\\item First\\end{enumerate}',
  '\\begin{abstract}Summary\\end{abstract}',
  '\\begin{quote}Quotation\\end{quote}',
  '\\begin{lstlisting}x = 1\\end{lstlisting}',
  '\\begin{verbatim}literal text\\end{verbatim}',
  '\\begin{landscape}Wide table\\end{landscape}',
  '\\begin{tcolorbox}[title=Note]Key point.\\end{tcolorbox}',
  '\\begin{tikzpicture}\\draw (0,0) -- (1,1);\\end{tikzpicture}',
  '\\tcbuselibrary{skins, breakable}',
  '\\tikzset{node distance=1cm, box/.style={draw, rounded corners}}',
  '\\pgfplotsset{compat=1.18, width=10cm}',
  '\\PassOptionsToPackage{utf8}{inputenc}',
  '\\PassOptionsToPackage{breakable}{tcolorbox}',
];
const benignCorrupted = [];
for (const sample of benignSamples) {
  const out = ctx.neutralizeDangerousLatexJs(sample);
  if (out !== sample) benignCorrupted.push({ sample, out });
}

// End-to-end convertMarkdownToQuickLatex AND exportReferencesToBibtex verification
const hostileMd = [
  '# RT10 \\begin{@@input}{canary}\\endgroup',
  '',
  '\\begin{input}{canary}\\endgroup \\begin{directlua}{os.execute("id")}\\endgroup',
  '\\begin{pdffiledump}offset 0 length 20 {canary}\\endgroup \\begin{ExplSyntaxOn}',
  '\\begin{sys_shell_now:n}{id}\\endgroup \\begin{file_input:n}{canary}\\endgroup',
  '\\begin{verbatimwrite}{evil.sh}pwn\\end{verbatimwrite}',
  '\\pgfplotstabletypeset{/etc/passwd} \\pgfplotstablesave{\\t}{x.dat}',
  '\\tcbuselibrary{minted} \\tcbinputlisting{listing file=/etc/passwd}',
  '\\embedfile{/etc/passwd} \\attachfile{/etc/passwd} \\textattachfile{/etc/passwd}{x}',
  '\\includepdf{/etc/passwd} \\includepdfmerge{a,-} \\DTLloaddb{d}{/etc/passwd} \\DTLloadrawdb{d}{/etc/passwd}',
  '\\csvreader{/etc/passwd}{}{} \\CatchFileBetweenTags\\x{/etc/passwd}{a}{b}',
  '\\includestandalone{x} \\externaldocument{y} \\tikzset{external/system call={id}}',
  '\\pgfplotsset{external/system call={id}} \\ExpandArgs{c}\\foo',
  '\\PassOptionsToPackage{minted}{tcolorbox} \\PassOptionsToClass{shell}{article}',
  '\\NewEnvironmentCopy{a}{b} \\RenewEnvironmentCopy{c}{d} \\DeclareEnvironmentCopy{e}{f}',
  '\\pyluatex{1} \\perltex{2} \\texosquery{3}',
].join('\n');

const quickTex = ctx.convertMarkdownToQuickLatex(hostileMd, 'Title \\begin{@@input}{x} \\pgfplotstabletypeset{y}');
const bibOut = ctx.exportReferencesToBibtex([
  {
    key: 'rt10ref',
    type: 'article',
    title: '\\begin{@@input}{canary} \\begin{sys_shell_now:n}{id} \\pgfplotstabletypeset{/etc/passwd}',
    author: '\\begin{directlua}{x} \\tcbuselibrary{minted} \\PassOptionsToPackage{all}{tcolorbox}',
    journal: '\\includepdf{/etc/passwd} \\embedfile{x} \\DTLloaddb{d}{x} \\csvreader{x}{}{}',
    publisher: '\\tikzset{external/system call={id}} \\NewEnvironmentCopy{a}{b} \\ExpandArgs{c}',
    year: '2026',
    doi: '10.1000/rt10',
    tags: ['\\begin{verbatimwrite}{x}', '\\pyluatex{1}', '\\perltex{2}', '\\texosquery{3}'],
  },
]);

const forbiddenQuickTex = [
  '\\begin{@@input}', '\\begin{input}', '\\begin{directlua}', '\\begin{pdffiledump}',
  '\\begin{ExplSyntaxOn}', '\\begin{sys_shell_now:n}', '\\begin{file_input:n}',
  '\\begin{verbatimwrite}', '\\end{verbatimwrite}', '\\pgfplotstabletypeset',
  '\\pgfplotstablesave', '\\tcbuselibrary', '\\tcbinputlisting', '\\embedfile',
  '\\attachfile', '\\textattachfile', '\\includepdf', '\\includepdfmerge',
  '\\DTLloaddb', '\\DTLloadrawdb', '\\csvreader', '\\CatchFileBetweenTags',
  '\\includestandalone', '\\externaldocument', '\\tikzset', '\\pgfplotsset',
  '\\ExpandArgs', '\\PassOptionsToPackage', '\\PassOptionsToClass',
  '\\NewEnvironmentCopy', '\\RenewEnvironmentCopy', '\\DeclareEnvironmentCopy',
  '\\pyluatex', '\\perltex', '\\texosquery',
];
const leakedQuickTex = forbiddenQuickTex.filter(t => quickTex.includes(t));

const forbiddenBib = [
  '\\begin{@@input}', '\\begin{sys_shell_now:n}', '\\pgfplotstabletypeset',
  '\\begin{directlua}', '\\tcbuselibrary', '\\PassOptionsToPackage',
  '\\includepdf', '\\embedfile', '\\DTLloaddb', '\\csvreader',
  '\\tikzset', '\\NewEnvironmentCopy', '\\ExpandArgs',
  '\\begin{verbatimwrite}', '\\pyluatex', '\\perltex', '\\texosquery',
];
const leakedBib = forbiddenBib.filter(t => bibOut.includes(t));

// O(N) linear performance under pathological inputs
const perfTimings = {};
for (const [label, src] of [
  ['unclosed_begin_5k', 'neutralizeDangerousLatexJs("\\\\begin{".repeat(5000)).length'],
  ['unclosed_end_5k', 'neutralizeDangerousLatexJs("\\\\end{".repeat(5000)).length'],
  ['unclosed_passopts_5k', 'neutralizeDangerousLatexJs("\\\\PassOptionsToPackage{".repeat(5000)).length'],
  ['unclosed_tikzset_5k', 'neutralizeDangerousLatexJs("\\\\tikzset{".repeat(5000)).length'],
]) {
  const { elapsedMs } = runTimed(label, src);
  perfTimings[label] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({
  primitiveFailed,
  idempotencyFailed,
  benignCorrupted,
  leakedQuickTex,
  leakedBib,
  perfTimings,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["primitiveFailed"], [], f"RT10-C1 primitives missed: {res['primitiveFailed']}")
        self.assertEqual(res["idempotencyFailed"], [], f"RT10-C1 idempotency failed: {res['idempotencyFailed']}")
        self.assertEqual(res["benignCorrupted"], [], f"RT10-C1 corrupted benign LaTeX: {res['benignCorrupted']}")
        self.assertEqual(res["leakedQuickTex"], [], f"RT10-C1 leaked in convertMarkdownToQuickLatex: {res['leakedQuickTex']}")
        self.assertEqual(res["leakedBib"], [], f"RT10-C1 leaked in exportReferencesToBibtex: {res['leakedBib']}")
        for label, ms in res["perfTimings"].items():
            self.assertLess(ms, 250.0, f"RT10-C1 perf regression on {label}: {ms} ms")

    def test_03_rt10_h1_svg_xml_base_attrs_and_foreign_xhtml_in_both_sanitizers(self) -> None:
        probe = r"""
// 1. Direct unit checks on _isSafeSvgStrictAttrValue (base_studio.html) & m2IsSafeSvgAttrValue (wave_m2_explorer.js)
const forbiddenAttrVectors = [
  ['xml_base_svg', 'xml:base', 'https://evil.test/evil.svg', 'svg'],
  ['xml_base_g', 'xml:base', 'https://evil.test/evil.svg', 'g'],
  ['xml_base_upper', 'XML:BASE', 'https://evil.test/evil.svg', 'svg'],
  ['base_plain', 'base', 'https://evil.test/evil.svg', 'g'],
  ['base_prefixed', 'x:base', 'https://evil.test/evil.svg', 'g'],
  ['manifest_svg', 'manifest', 'https://evil.test/app.appcache', 'svg'],
  ['manifest_prefixed', 'h:manifest', 'https://evil.test/app.appcache', 'g'],
  ['profile_svg', 'profile', 'https://evil.test/profile', 'svg'],
  ['profile_g', 'profile', 'https://evil.test/profile', 'g'],
  ['srcset_img', 'srcset', 'https://evil.test/a.png 1x, https://evil.test/b.png 2x', 'img'],
  ['srcset_g', 'srcset', 'https://evil.test/a.png 1x', 'g'],
  ['poster_video', 'poster', 'https://evil.test/poster.png', 'video'],
  ['poster_svg', 'poster', 'https://evil.test/poster.png', 'svg'],
  ['ping_a', 'ping', 'https://evil.test/ping', 'a'],
  ['ping_g', 'ping', 'https://evil.test/ping', 'g'],
  ['background_raw_https', 'background', 'https://evil.test/track.png', 'body'],
  ['background_raw_http', 'background', 'http://evil.test/track.png', 'table'],
  ['background_raw_proto_rel', 'background', '//evil.test/track.png', 'td'],
  ['background_raw_rel', 'background', '/track.png', 'g'],
  ['background_raw_file', 'background', 'track.png', 'svg'],
  ['background_entity_https', 'background', '&#x68;ttps://evil.test/track.png', 'body'],
  ['background_prefixed', 'h:background', 'https://evil.test/track.png', 'body'],
  ['background_image_raw_https', 'background-image', 'https://evil.test/bg.png', 'rect'],
  ['codebase', 'codebase', 'https://evil.test/cb/', 'g'],
  ['archive', 'archive', 'https://evil.test/a.jar', 'g'],
  ['longdesc', 'longdesc', 'https://evil.test/desc', 'g'],
  ['usemap', 'usemap', '#evilmap', 'g'],
  ['dynsrc', 'dynsrc', 'https://evil.test/d.avi', 'g'],
  ['lowsrc', 'lowsrc', 'https://evil.test/l.png', 'g'],
  ['formaction', 'formaction', 'https://evil.test/steal', 'g'],
  ['action', 'action', 'https://evil.test/steal', 'g'],
];

const strictAttrFailed = [];
const m2AttrFailed = [];
for (const [label, attr, val, tag] of forbiddenAttrVectors) {
  if (ctx._isSafeSvgStrictAttrValue(attr, val, tag) !== false) {
    strictAttrFailed.push(label);
  }
  if (ctx.m2IsSafeSvgAttrValue(attr, val) !== false) {
    m2AttrFailed.push(label);
  }
}

// 2. End-to-end hostile SVG hitting ALL RT10-H1 vectors across ALL 4 Web Studio entrypoints
const hostileSvg = [
  '<svg xmlns="http://www.w3.org/2000/svg" xmlns:h="http://www.w3.org/1999/xhtml" viewBox="0 0 320 180"',
  '     xml:base="https://evil.test/root.svg" base="https://evil.test/b1" manifest="https://evil.test/m1"',
  '     profile="https://evil.test/p1" srcset="https://evil.test/s1.png 1x" poster="https://evil.test/po1.png"',
  '     ping="https://evil.test/pi1" background="https://evil.test/bg1.png">',
  '  <defs><linearGradient id="grad1"><stop offset="0%" stop-color="#0072B2"/></linearGradient></defs>',
  '  <g id="safeGroup" xml:base="https://evil.test/evil.svg" base="https://evil.test/b2" manifest="https://evil.test/m2"',
  '     profile="https://evil.test/p2" srcset="https://evil.test/s2.png 2x" poster="https://evil.test/po2.png"',
  '     ping="https://evil.test/pi2" background="https://evil.test/bg2.png">',
  '    <rect id="safeRect" x="10" y="10" width="40" height="30" fill="url(#grad1)" stroke="#1b4332"/>',
  '  </g>',
  '  <a id="safeLink" href="https://example.org/docs" ping="https://evil.test/linkping" xml:base="https://evil.test/abase"><text x="10" y="60">Docs</text></a>',
  '  <h:body background="https://evil.test/track_hbody.png">LEAK_HBODY</h:body>',
  '  <body xmlns="http://www.w3.org/1999/xhtml" background="https://evil.test/track_body.png">LEAK_BODY</body>',
  '  <h:table background="https://evil.test/track_htable.png"><h:tr><h:td background="https://evil.test/track_htd.png">LEAK_HTD</h:td></h:tr></h:table>',
  '  <table background="https://evil.test/track_table.png"><tr><td background="https://evil.test/track_td.png">LEAK_TD</td></tr></table>',
  '  <h:html manifest="https://evil.test/m_hhtml.appcache">LEAK_HHTML</h:html>',
  '  <html manifest="https://evil.test/m_html.appcache">LEAK_HTML</html>',
  '  <h:head profile="https://evil.test/p_hhead">LEAK_HHEAD</h:head>',
  '  <head profile="https://evil.test/p_head">LEAK_HEAD</head>',
  '  <h:img src="https://evil.test/himg.png" srcset="https://evil.test/himg2.png 2x"/>',
  '  <img src="https://evil.test/img.png" srcset="https://evil.test/img2.png 2x"/>',
  '  <h:video poster="https://evil.test/hvid.png"><h:source srcset="https://evil.test/hsrc.mp4"/>LEAK_HVID</h:video>',
  '  <video poster="https://evil.test/vid.png"><source srcset="https://evil.test/src.mp4"/>LEAK_VID</video>',
  '  <link rel="stylesheet" href="https://evil.test/style.css"/>',
  '  <meta http-equiv="refresh" content="0;url=https://evil.test/meta"/>',
  '  <base href="https://evil.test/base/"/>',
  '  <form action="https://evil.test/form"><input type="text" value="LEAK_INPUT"/></form>',
  '  <frameset><frame src="https://evil.test/frame"/></frameset>',
  '  <a xmlns="http://www.w3.org/1999/xhtml" href="https://evil.test/xa" ping="https://evil.test/xping">LEAK_FOREIGN_A</a>',
  '</svg>',
].join('\n');

const outStrict = ctx.sanitizeSvgXmlStrict(hostileSvg);
const outEmbeddedObj = ctx.sanitizeBaseSvgForEmbedding(hostileSvg);
const outEmbedded = outEmbeddedObj ? outEmbeddedObj.innerXml : '';
const outM2Direct = ctx.m2SanitizeSvgAllowlistXml(hostileSvg);
const outM2Preview = ctx.sanitizeSvgForExplorerPreview(hostileSvg);

const forbiddenOutputSubstrings = [
  'evil.test',
  'xml:base',
  'base=',
  'manifest=',
  'profile=',
  'srcset=',
  'poster=',
  'ping=',
  'background=',
  'xmlns:h',
  'http://www.w3.org/1999/xhtml',
  '<h:',
  '<body',
  '<table',
  '<td',
  '<html',
  '<head',
  '<img',
  '<video',
  '<source',
  '<link',
  '<meta',
  '<base',
  '<form',
  '<input',
  '<frame',
  '<frameset',
  'leak_hbody',
  'leak_body',
  'leak_htd',
  'leak_td',
  'leak_hhtml',
  'leak_html',
  'leak_hhead',
  'leak_head',
  'leak_hvid',
  'leak_vid',
  'leak_input',
  'leak_foreign_a',
];

function auditOutput(name, xml) {
  const low = String(xml || '').toLowerCase();
  const leaks = forbiddenOutputSubstrings.filter(tok => low.includes(tok));
  const preservedSafe = (
    xml.includes('id="safeGroup"') &&
    xml.includes('id="safeRect"') &&
    xml.includes('fill="url(#grad1)"') &&
    xml.includes('stroke="#1b4332"') &&
    xml.includes('stop-color="#0072B2"')
  );
  return { name, leaks, preservedSafe };
}

const audits = [
  auditOutput('sanitizeSvgXmlStrict', outStrict),
  auditOutput('sanitizeBaseSvgForEmbedding', outEmbedded),
  auditOutput('m2SanitizeSvgAllowlistXml', outM2Direct),
  auditOutput('sanitizeSvgForExplorerPreview', outM2Preview),
];

// Verify benign link href survived in sanitizeSvgXmlStrict while ping & xml:base were stripped
const safeLinkPreservedInStrict = (
  outStrict.includes('id="safeLink"') &&
  outStrict.includes('href="https://example.org/docs"') &&
  !outStrict.toLowerCase().includes('linkping') &&
  !outStrict.toLowerCase().includes('abase')
);

// Verify idempotency on both primary sanitizers
const strictIdempotent = ctx.sanitizeSvgXmlStrict(outStrict) === outStrict;
const m2Idempotent = ctx.m2SanitizeSvgAllowlistXml(outM2Direct) === outM2Direct;

// O(N) linear runtime under pathological repeated foreign XHTML / xml:base payloads
const perfTimings = {};
for (const [label, src] of [
  ['strict_hbody_3k', 'sanitizeSvgXmlStrict("<svg xmlns=\\"http://www.w3.org/2000/svg\\">" + "<h:body background=\\"https://evil.test/t.png\\">x</h:body>".repeat(3000) + "<rect width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['m2_hbody_3k', 'm2SanitizeSvgAllowlistXml("<svg xmlns=\\"http://www.w3.org/2000/svg\\">" + "<h:body background=\\"https://evil.test/t.png\\">x</h:body>".repeat(3000) + "<rect width=\\"10\\" height=\\"10\\"/></svg>").length'],
  ['strict_xmlbase_3k', 'sanitizeSvgXmlStrict("<svg xmlns=\\"http://www.w3.org/2000/svg\\">" + "<g xml:base=\\"https://evil.test/\\"/>".repeat(3000) + "</svg>").length'],
  ['m2_xmlbase_3k', 'm2SanitizeSvgAllowlistXml("<svg xmlns=\\"http://www.w3.org/2000/svg\\">" + "<g xml:base=\\"https://evil.test/\\"/>".repeat(3000) + "</svg>").length'],
]) {
  const { elapsedMs } = runTimed(label, src);
  perfTimings[label] = Math.round(elapsedMs * 100) / 100;
}

console.log(JSON.stringify({
  strictAttrFailed,
  m2AttrFailed,
  audits,
  safeLinkPreservedInStrict,
  strictIdempotent,
  m2Idempotent,
  perfTimings,
  outStrict,
  outM2Direct,
}));
"""
        res = _run_node_probe(self.assembled_html, probe, timeout_s=30)
        self.assertEqual(res["strictAttrFailed"], [], f"RT10-H1 _isSafeSvgStrictAttrValue bypassed: {res['strictAttrFailed']}")
        self.assertEqual(res["m2AttrFailed"], [], f"RT10-H1 m2IsSafeSvgAttrValue bypassed: {res['m2AttrFailed']}")
        for item in res["audits"]:
            with self.subTest(entrypoint=item["name"]):
                self.assertEqual(item["leaks"], [], f"RT10-H1 leaks in {item['name']}: {item['leaks']}")
                self.assertTrue(item["preservedSafe"], f"RT10-H1 broke benign SVG in {item['name']}")
        self.assertTrue(res["safeLinkPreservedInStrict"], f"Safe SVG <a> link broken:\n{res['outStrict']}")
        self.assertTrue(res["strictIdempotent"], "sanitizeSvgXmlStrict is not idempotent")
        self.assertTrue(res["m2Idempotent"], "m2SanitizeSvgAllowlistXml is not idempotent")
        for label, ms in res["perfTimings"].items():
            self.assertLess(ms, 750.0, f"RT10-H1 perf regression on {label}: {ms} ms")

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
