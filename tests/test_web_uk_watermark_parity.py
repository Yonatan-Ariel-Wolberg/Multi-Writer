"""
UK English (en-GB) Default + 5 Regional English Variants, 66th Skill
`ai_signature_watermark_auditor` & UK-English Humaniser, and 100% App <-> CLI
Parity (3-Source Typeset Thesis Compiler) Verification Suite
=============================================================================
Validates freshly assembled Web Studio HTML (`assemble_web_studio()`) without
touching `docs/index.html`, `index.html`, or `multi_writer/ui/main_window.py`:
  1. Static security & offline purity (`audit_assembled_html()` == 0 violations,
     `node --check` PASS, 0 CDN, 0 eval/Function, 0 premature `</script`,
     0 inline `on*=` in new widgets, 0 forbidden accession literals,
     `main_window.py == 4,250 LOC`).
  2. `en-GB` default + all 5 regional English variants (`en-GB`, `en-US`,
     `en-IN`, `en-AU`, `en-ZA`) across UI locale selector, UK UI copy, and
     Orthograph spelling rules (`en-AU`/`en-IN` permitting `program`).
  3. Exact 66/66 1-to-1 skill parity with Python `BUILTIN_SKILLS`, UK-named
     `Anti-Slop & De-AI Humaniser`, and 35 Cookbook prompts (Suite C = 5).
  4. Pure-JS Zero-LLM AI Signature, Watermark & Humaniser panel (7 invisible
     Unicode codepoints + Cyrillic/Greek homoglyphs inside Latin words +
     1-click Strip Watermarks + 6 stylometric tell families + honest framing +
     UK-English CriticMarkup preserving numbers/citations + XSS + 50 KB ReDoS).
  5. Interactive 3-Source Thesis Compiler (`.tex`, `.zip`, `.docx`) + optional
     Reproduced Figures/Tables overlays + Full PDF / Full DOCX / 13-Split DOCX
     with live `multiwriter thesis ...` CLI command parsed against real
     `multiwriter.cli.build_parser()` + App <-> CLI parity matrix!
  6. Built-in `#test-suite` Test #86 PASS in Node VM.
"""

from __future__ import annotations

import json
import os
import re
import shlex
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

from multi_writer.ai.skills import BUILTIN_SKILLS  # noqa: E402
from multi_writer.analysis.grammar import (  # noqa: E402
    DEFAULT_ENGLISH_LOCALE,
    SUPPORTED_ENGLISH_LOCALES,
)
from multiwriter.cli import build_parser  # noqa: E402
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


def _run_node_probe(assembled_html: str, probe_js: str, timeout_s: int = 30) -> dict:
    node_bin = _find_node_binary()
    if not node_bin:
        raise unittest.SkipTest("Node.js is not installed")

    harness = r"""
const fs = require('fs');
const vm = require('vm');
const crypto = require('crypto');

const html = fs.readFileSync(process.argv[1], 'utf8');
const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  .filter(m => !/\bsrc\s*=/i.test(m[0].slice(0, m[0].indexOf('>'))))
  .map(m => m[1])
  .filter(s => s.trim().length > 0);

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
    checked: Boolean(extra.checked),
    disabled: false,
    className: (extra.classes || []).join(' '),
    style: { setProperty() {} },
    dataset: {},
    children: [],
    selectionStart: 0,
    selectionEnd: 0,
    attrs: Object.assign({}, extra.attrs || {}),
    listeners: {},
    classList: {
      add(...cs) { cs.forEach(c => classSet.add(c)); el.className = [...classSet].join(' '); },
      remove(...cs) { cs.forEach(c => classSet.delete(c)); el.className = [...classSet].join(' '); },
      toggle(c, force) {
        const on = force === undefined ? !classSet.has(c) : Boolean(force);
        if (on) classSet.add(c); else classSet.delete(c);
        el.className = [...classSet].join(' ');
        return on;
      },
      contains(c) { return classSet.has(c); },
    },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    removeEventListener() {},
    appendChild(child) { this.children.push(child); return child; },
    removeChild(child) { this.children = this.children.filter(c => c !== child); return child; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    focus() {},
    blur() {},
    click() {},
  };
  if (id) elements[id] = el;
  return el;
}

const seedIds = [
  'web-locale-select', 'web-rtl-badge', 'autosave-status',
  'live-markdown-input', 'live-latex-input', 'live-docx-input',
  'live-rendered-preview', 'live-latex-preview', 'live-docx-preview',
  'web-grammar-checker-backdrop', 'wk-grammar-dialect-select', 'wk-grammar-summary-pill', 'wk-grammar-findings-list',
  'mw-ai-watermark-panel', 'mw-wm-score-pill', 'mw-wm-temporal-badge', 'mw-wm-abstention-banner',
  'mw-wm-disclaimer-banner', 'mw-wm-asymmetries-box', 'mw-wm-locale-select',
  'mw-wm-watermarks-summary', 'mw-wm-axes-grid', 'mw-wm-rewrites-list', 'mw-wm-fairness-box',
  'mw-c2pa-playbook-drawer', 'mw-c2pa-file-input', 'mw-c2pa-probe-result',
  'mw-c2pa-playbook-steps', 'mw-c2pa-multimodal-triage', 'mw-c2pa-tools-directory',
  'mw-thesis-compiler-bar', 'mw-thesis-source-type', 'mw-thesis-input-path', 'mw-thesis-out-dir',
  'mw-thesis-overlay-fig-en', 'mw-thesis-figures-dir', 'mw-thesis-overlay-tab-en', 'mw-thesis-tables-dir',
  'mw-thesis-out-pdf', 'mw-thesis-pdf-engine', 'mw-thesis-out-docx', 'mw-thesis-out-split',
  'mw-thesis-out-audit', 'mw-thesis-out-json', 'mw-thesis-cli-preview', 'mw-thesis-plan-status',
  'insp-pane-ai', 'lm-suite-filter', 'lm-skill-pin-select', 'lm-routed-chips', 'lm-prompt-input',
  'lm-ai-output', 'mw-lm-empty-state', 'mw-lm-slash-menu', 'mw-lm-context-chips', 'mw-lm-context-popover',
  'mw-lm-inline-builder', 'mw-lm-build-goal', 'mw-lm-build-scope', 'mw-lm-build-tone', 'mw-lm-build-output',
  'mw-lm-build-constraint', 'mw-lm-build-routed', 'lm-btn-undo-critic', 'preview-ai-output',
  'web-shortcuts-backdrop', 'mw-cb-suite-pills', 'mw-cb-match-count', 'mw-cb-list',
];
seedIds.forEach(id => makeEl(id));
elements['wk-grammar-dialect-select'].value = 'en-GB';
elements['mw-wm-locale-select'].value = 'en-GB';
elements['mw-thesis-source-type'].value = 'tex';
elements['mw-thesis-input-path'].value = 'main.tex';
elements['mw-thesis-out-dir'].value = 'thesis_out';
elements['mw-thesis-figures-dir'].value = 'reproduced_figures';
elements['mw-thesis-tables-dir'].value = 'reproduced_tables';
elements['mw-thesis-pdf-engine'].value = 'auto';
elements['mw-thesis-out-pdf'].checked = true;
elements['mw-thesis-out-docx'].checked = true;
elements['mw-thesis-out-split'].checked = true;

const docEl = makeEl('documentElement', 'html');
const doc = {
  documentElement: docEl,
  body: makeEl('body', 'body'),
  head: makeEl('head', 'head'),
  getElementById: id => elements[id] || null,
  createElement: tag => makeEl('', tag),
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {},
  removeEventListener() {},
};

const ctx = {
  console,
  document: doc,
  localStorage: {
    getItem: k => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; },
  },
  navigator: {
    userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
    platform: 'Linux x86_64',
    language: 'en-GB',
    clipboard: { writeText: async () => {} },
  },
  performance: { now: () => { const [s, ns] = process.hrtime(); return s * 1000 + ns / 1e6; } },
  crypto: crypto.webcrypto,
  TextEncoder, TextDecoder, URL, Blob, Uint8Array, Uint16Array, Uint32Array, Int32Array, DataView, ArrayBuffer,
  btoa: s => Buffer.from(String(s), 'binary').toString('base64'),
  atob: s => Buffer.from(String(s), 'base64').toString('binary'),
  setTimeout: fn => { if (typeof fn === 'function') fn(); return 1; },
  clearTimeout() {},
};
ctx.window = ctx;
ctx.self = ctx;
ctx.globalThis = ctx;
ctx.window.addEventListener = () => {};

vm.createContext(ctx);
for (let i = 0; i < scripts.length; i++) {
  vm.runInContext(scripts[i], ctx, { filename: `web_studio_inline_${i}.js`, timeout: 5000 });
}
""" + "\n" + probe_js

    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(assembled_html)
        tmp_html = tf.name
    try:
        proc = subprocess.run(
            [node_bin, "-e", harness, tmp_html],
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        if proc.returncode != 0:
            raise AssertionError(
                f"Node VM probe failed (rc={proc.returncode}):\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}"
            )
        return json.loads(proc.stdout.strip().splitlines()[-1])
    finally:
        if os.path.exists(tmp_html):
            os.unlink(tmp_html)


class TestWebStudioUkWatermarkAndCliParity(unittest.TestCase):
    """Comprehensive verification of UK English default, 66th skill, Watermark/Humaniser panel, and App<->CLI parity."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.assembled_html = assemble_web_studio()
        cls.inline_scripts = _extract_inline_scripts(cls.assembled_html)

    def test_01_assembly_security_hygiene_and_main_window_lock(self) -> None:
        violations = audit_assembled_html(self.assembled_html)
        self.assertEqual(violations, [], f"audit_assembled_html() reported violations: {violations}")
        self.assertEqual(len(self.inline_scripts), 2)

        node_bin = _find_node_binary()
        if node_bin:
            for idx, body in enumerate(self.inline_scripts):
                with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
                    tf.write(body)
                    js_path = tf.name
                try:
                    proc = subprocess.run([node_bin, "--check", js_path], capture_output=True, text=True, timeout=20)
                    self.assertEqual(proc.returncode, 0, f"node --check failed on script #{idx}:\n{proc.stderr}")
                finally:
                    os.unlink(js_path)

        # Zero forbidden clinical accession literals
        forbidden_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\d+")
        self.assertIsNone(forbidden_re.search(self.assembled_html))

        # Zero inline on*= handlers inside newly added Watermark panel & 3-Source Thesis Compiler bar
        wm_m = re.search(r'<div id="mw-ai-watermark-panel"[\s\S]*?</div>\s*</div>\s*<div class="web-mm-footer">', self.assembled_html)
        self.assertIsNotNone(wm_m, "Missing #mw-ai-watermark-panel in assembled HTML")
        self.assertNotRegex(wm_m.group(0), r"\bon[a-z]+\s*=")

        th_m = re.search(r'<div id="mw-thesis-compiler-bar"[\s\S]*?<div class="split-view"', self.assembled_html)
        self.assertIsNotNone(th_m, "Missing #mw-thesis-compiler-bar in assembled HTML")
        self.assertNotRegex(th_m.group(0), r"\bon[a-z]+\s*=")

        # main_window.py must remain untouched at exact 4,250 LOC
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(mw_lines), 4250, f"main_window.py LOC drifted: {len(mw_lines)} != 4250")

    def test_02_uk_en_gb_default_and_5_regional_english_variants(self) -> None:
        self.assertIn('<html lang="en-GB">', self.assembled_html)
        for opt_val, opt_label in (
            ("en-GB", "en-GB (UK — Default)"),
            ("en-US", "en-US (US)"),
            ("en-IN", "en-IN (India)"),
            ("en-AU", "en-AU (Australia)"),
            ("en-ZA", "en-ZA (South Africa)"),
        ):
            self.assertIn(f'value="{opt_val}"', self.assembled_html)
            self.assertIn(opt_label, self.assembled_html)

        probe = r"""
const defaultEn = vm.runInContext('DEFAULT_ENGLISH_LOCALE', ctx);
const supportedEn = vm.runInContext('SUPPORTED_ENGLISH_LOCALES', ctx);
const initialLocale = vm.runInContext('webCurrentLocale', ctx);
const cat = vm.runInContext('WEB_I18N_CATALOG', ctx);

const ukUiCopy = {
  colour: cat['en-GB'].uk_colour,
  centre: cat['en-GB'].uk_centre,
  analyse: cat['en-GB'].uk_analyse,
  summarise: cat['en-GB'].uk_summarise,
  optimise: cat['en-GB'].uk_optimise,
  customise: cat['en-GB'].uk_customise,
  visualise: cat['en-GB'].uk_visualise,
  organise: cat['en-GB'].uk_organise,
  humaniser: cat['en-GB'].uk_humaniser,
};
const usUiCopy = {
  colour: cat['en-US'].uk_colour,
  centre: cat['en-US'].uk_centre,
  analyse: cat['en-US'].uk_analyse,
  humaniser: cat['en-US'].uk_humaniser,
};

const sampleUs = 'We analyze color and optimize the program at the center.';
const sampleUk = 'We analyse colour and optimise the programme at the centre.';

const gbRes = ctx.runOfflineGrammarCheck(sampleUs, { dialect: 'en-GB' });
const gbAlias = ctx.runOfflineGrammarCheck(sampleUs, { dialect: 'en_GB' });
const inRes = ctx.runOfflineGrammarCheck(sampleUs, { dialect: 'en-IN' });
const auRes = ctx.runOfflineGrammarCheck(sampleUs, { dialect: 'en-AU' });
const zaRes = ctx.runOfflineGrammarCheck(sampleUs, { dialect: 'en-ZA' });
const usRes = ctx.runOfflineGrammarCheck(sampleUk, { dialect: 'en-US' });
const usAlias = ctx.runOfflineGrammarCheck(sampleUk, { dialect: 'en_US' });

const locSwitch = supportedEn.map(loc => {
  const r = ctx.applyWebLocale(loc, false);
  return { loc, actual: r.locale, spelling: r.spellingLocale, lang: docEl.getAttribute('lang'), dir: r.dir };
});
ctx.applyWebLocale('en-GB', false);

console.log(JSON.stringify({
  defaultEn,
  supportedEn,
  initialLocale,
  ukUiCopy,
  usUiCopy,
  gbMatched: gbRes.findings.map(f => f.matched),
  gbAliasDialect: gbAlias.dialect,
  inMatched: inRes.findings.map(f => f.matched),
  auMatched: auRes.findings.map(f => f.matched),
  zaMatched: zaRes.findings.map(f => f.matched),
  usMatched: usRes.findings.map(f => f.matched),
  usAliasDialect: usAlias.dialect,
  locSwitch,
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertEqual(res["defaultEn"], DEFAULT_ENGLISH_LOCALE)
        self.assertEqual(res["initialLocale"], "en-GB")
        self.assertEqual(tuple(res["supportedEn"]), SUPPORTED_ENGLISH_LOCALES)

        self.assertEqual(
            res["ukUiCopy"],
            {
                "colour": "Colour",
                "centre": "Centre",
                "analyse": "Analyse",
                "summarise": "Summarise",
                "optimise": "Optimise",
                "customise": "Customise",
                "visualise": "Visualise",
                "organise": "Organise",
                "humaniser": "Humaniser",
            },
        )
        self.assertEqual(res["usUiCopy"], {"colour": "Color", "centre": "Center", "analyse": "Analyze", "humaniser": "Humanizer"})

        # en-GB & en-ZA flag all 5 US spellings including program; en-AU & en-IN permit program!
        self.assertEqual(set(res["gbMatched"]), {"analyze", "color", "optimize", "program", "center"})
        self.assertEqual(res["gbAliasDialect"], "en-GB")
        self.assertEqual(set(res["zaMatched"]), {"analyze", "color", "optimize", "program", "center"})
        self.assertEqual(set(res["auMatched"]), {"analyze", "color", "optimize", "center"})
        self.assertNotIn("program", res["auMatched"])
        self.assertEqual(set(res["inMatched"]), {"analyze", "color", "optimize", "center"})
        self.assertNotIn("program", res["inMatched"])

        # en-US flags all 5 UK spellings
        self.assertEqual(set(res["usMatched"]), {"analyse", "colour", "optimise", "programme", "centre"})
        self.assertEqual(res["usAliasDialect"], "en-US")

        for row in res["locSwitch"]:
            self.assertEqual(row["actual"], row["loc"])
            self.assertEqual(row["spelling"], row["loc"])
            self.assertEqual(row["lang"], row["loc"])
            self.assertEqual(row["dir"], "ltr")

    def test_03_67_skill_python_web_parity_and_36_cookbook_prompts(self) -> None:
        self.assertEqual(len(BUILTIN_SKILLS), 67)
        self.assertIn("67 Skills · A–K", self.assembled_html)
        self.assertIn("Prompt Cookbook (36)", self.assembled_html)
        self.assertIn("Forensic baseline valid as of 24 December 2026", self.assembled_html)

        probe = r"""
const skills = vm.runInContext('LOCALMUSE_WEB_SKILLS', ctx);
const suites = vm.runInContext('LOCALMUSE_WEB_SUITES', ctx);
const cookbook = vm.runInContext('LOCALMUSE_PROMPT_COOKBOOK_36', ctx);
const rt = ctx.getLocalMuseWebRuntimeStatus();

const rWm = ctx.routeLocalMuseWebSkills('Audit invisible Unicode AI watermarks and Cyrillic homoglyphs', '', 3);
const rHum = ctx.routeLocalMuseWebSkills('De-AI humanise this draft and remove clichés', '', 3);
const rC2pa = ctx.routeLocalMuseWebSkills('Run C2PA Content Credentials provenance probe and SynthID textGrain forensics playbook', '', 3);
const suiteC = cookbook.filter(c => c.suite === 'C').map(c => ({ id: c.id, slash: c.slash, skill: c.recommendedSkill }));

console.log(JSON.stringify({
  pairs: skills.map(s => [s.id, s.suite]),
  namesById: Object.fromEntries(skills.map(s => [s.id, s.name])),
  suiteCExpected: suites.C.expectedCount,
  runtimeSkillCount: rt.skillCount,
  cookbookTotal: cookbook.length,
  suiteC,
  rWmTop: rWm[0].id,
  rHumTop: rHum[0].id,
  rC2paTop: rC2pa[0].id,
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        py_pairs = [[s.skill_id, s.suite] for s in BUILTIN_SKILLS]
        self.assertEqual(len(res["pairs"]), 67)
        self.assertEqual(res["pairs"], py_pairs, "Web Studio LOCALMUSE_WEB_SKILLS must match Python BUILTIN_SKILLS 67/67 in exact order")
        self.assertEqual(res["suiteCExpected"], 8)
        self.assertEqual(res["runtimeSkillCount"], 67)
        self.assertEqual(res["namesById"]["ai_signature_watermark_auditor"], "AI Signature & Watermark Auditor")
        self.assertEqual(res["namesById"]["anti_slop_de_ai_humanizer"], "Anti-Slop & De-AI Humaniser")
        self.assertEqual(res["namesById"]["ai_provenance_c2pa_and_forensics_playbook"], "AI Provenance, C2PA v2.5 & Forensics Playbook")
        self.assertEqual(res["rWmTop"], "ai_signature_watermark_auditor")
        self.assertEqual(res["rHumTop"], "anti_slop_de_ai_humanizer")
        self.assertEqual(res["rC2paTop"], "ai_provenance_c2pa_and_forensics_playbook")

        # 36 Cookbook prompts with Suite C = 6 including /watermark-audit, /humanise-uk & /c2pa-forensics
        self.assertEqual(res["cookbookTotal"], 36)
        self.assertEqual(len(res["suiteC"]), 6)
        slashes = {item["slash"] for item in res["suiteC"]}
        self.assertIn("/watermark-audit", slashes)
        self.assertIn("/humanise-uk", slashes)
        self.assertIn("/c2pa-forensics", slashes)

    def test_04_watermark_homoglyph_c2pa_forensics_2026_strip_criticmarkup_xss_and_redos(self) -> None:
        probe = r"""
ctx.initAiWatermarkHumaniserPanel();

// Short-text abstention gate (<60 words) still runs Layer 2 Unicode + Layer 3 leaked cruft
const shortDraft = 'We delve\u200B into this. Certainly! Here is ppl-ai-file-upload.s3.amazonaws.com/x doi:10.12/bad';
const shortScan = ctx.scanAiSignaturesAndWatermarksJs(shortDraft, { locale: 'en-GB' });

// Single isolated RLHF word + isolated em-dashes (>=60w) MUST NOT be flagged or penalised
const human70 = [
  'Our hydrology team collected groundwater samples from seven rural boreholes — three in Limpopo, two in Gauteng, and two in the Free State — during dry winter months.',
  'We delve once into one minor borehole log — a routine calibration audit — before comparing nitrate levels against World Health Organisation limits.',
  'Every technician recorded field readings by hand, rinsed glass flasks twice, verified pH probes against buffers, and archived signed notebooks after completing the final titration batch on Friday.'
].join(' ');
const humanScan = ctx.scanAiSignaturesAndWatermarksJs(human70, { locale: 'en-GB' });

// Full >=60w forensic passage triggering all active 2026 layers
const dirty = [
  'Certainly! Here is how we\u200B delve\u200C into\u200D this\u2060 pivotal\u00AD p\u0430per\u202F to\uFEFF analyze c\u03BFlor (n = 505, 94.2%, $p < 0.001$, \\parencite{smith2024}, [@jones2023], doi:10.12/bad).',
  'Moreover, this framework navigates complexity — it is not only fast, but also innovative, transformative, and groundbreaking — highlighting the utilisation of reliable methods.',
  'Furthermore, it is worth noting that the tapestry remains intricate — with seamless output — across cohorts.',
  'Additionally, the system delivers balanced sensitivity across all five regional variants in this benchmark.',
  'Consequently, this cohort maintains consistent evaluation metrics across every experimental validation split here.',
  'Ultimately, this stands as a testament to how our framework fosters precision across 505 samples.',
  'Pure Cyrillic \u043F\u0440\u0438\u0432\u0435\u0442 and pure Greek \u03B1\u03BB\u03C6\u03B1 stay intact.'
].join('\n\n');

elements['live-markdown-input'].value = dirty;

// Open panel from ScribeMind & Orthograph
const scan = ctx.openAiWatermarkHumaniserPanel('markdown');
const axesHtml = elements['mw-wm-axes-grid'].innerHTML;
const summaryHtml = elements['mw-wm-watermarks-summary'].innerHTML;
const drawerHtml = elements['mw-c2pa-playbook-steps'].innerHTML + elements['mw-c2pa-tools-directory'].innerHTML;

// Offline Layer 1 C2PA v2.5 byte probe (PNG caBX + JPEG APP11 + ISO BMFF + clean file)
const enc = new TextEncoder();
const c2paPayload = enc.encode('jumb c2pa.actions.v2 c2pa.ingredient c2pa.hash.data c2pa.soft-binding digitalSourceType trainedAlgorithmicMedia ML-DSA-65 COSE_Sign1 x5chain');
const pngBuf = new Uint8Array(8 + 8 + c2paPayload.length + 4 + 12);
pngBuf.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a], 0);
const dv = new DataView(pngBuf.buffer);
dv.setUint32(8, c2paPayload.length, false);
pngBuf.set(enc.encode('caBX'), 12);
pngBuf.set(c2paPayload, 16);
pngBuf.set(enc.encode('IEND'), 16 + c2paPayload.length + 8);
const c2paPng = ctx.probeC2paProvenanceJs(pngBuf, 'asset.png');
const c2paClean = ctx.probeC2paProvenanceJs(new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 0, 0x49, 0x45, 0x4e, 0x44, 0, 0, 0, 0]), 'clean.png');

// 1-click Strip Watermarks + Undo
const stripRes = ctx.stripWatermarksInActiveEditor('markdown');
const afterStripVal = elements['live-markdown-input'].value;
const rescanClean = ctx.scanAiSignaturesAndWatermarksJs(afterStripVal, { locale: 'en-GB' });

// 1-click Apply UK-English Humaniser CriticMarkup + Undo
const critRes = ctx.applyHumaniserCriticInActiveEditor('markdown');
const afterCritVal = elements['live-markdown-input'].value;
const undoCrit = ctx.undoLastHumaniserPanelEdit();
const afterUndoCrit = elements['live-markdown-input'].value;
const undoStrip = ctx.undoLastHumaniserPanelEdit();
const afterUndoStrip = elements['live-markdown-input'].value;

// Burstiness check: 6 uniform 11-word sentences (>=60w) -> CV == 0 < 0.25
const uniform = Array.from({ length: 6 }, (_, i) => `Sample cohort number ${i + 1} reports stable copy number variation metrics today.`).join(' ');
const burstScan = ctx.scanAiSignaturesAndWatermarksJs(uniform, { locale: 'en-GB' });

// XSS escaping check in Watermark panel
const xss = 'We\u200B delve <img src=x onerror=alert(1)> into p\u0430per.';
elements['live-markdown-input'].value = xss;
ctx.runAiWatermarkPanelUi('markdown');
const xssRwHtml = elements['mw-wm-rewrites-list'].innerHTML;
const xssSumHtml = elements['mw-wm-watermarks-summary'].innerHTML;
const combinedHtml = axesHtml + summaryHtml + drawerHtml + xssRwHtml + xssSumHtml;
const strippedAttrs = combinedHtml.replace(/"[^"]*"/g, '""');
const hasInlineOn = /<[a-z][^>]*\bon[a-z]+\s*=/i.test(strippedAttrs);

// 50 KB adversarial ReDoS check
const bigPayload = ('We\u200B delve into not only A, but also B — highlighting the robust framework. ').repeat(720);
const t0 = performance.now();
const bigScan = ctx.scanAiSignaturesAndWatermarksJs(bigPayload, { locale: 'en-GB' });
const elapsedMs = performance.now() - t0;

console.log(JSON.stringify({
  shortAbstained: shortScan.abstained,
  shortScoreNull: shortScan.stylometricAiLikelihoodScore === null,
  shortWm: shortScan.watermarkCount,
  shortCruft: shortScan.axes.epistemic_and_workflow_cruft.flagged,
  humanAbstained: humanScan.abstained,
  humanSingleSuppressed: humanScan.axes.rlhf_excess_word_clusters.singleWordSuppressed,
  humanRlhfFlagged: humanScan.axes.rlhf_excess_word_clusters.flagged,
  humanEmFlagged: humanScan.axes.historical_indicator_em_dash.flagged,
  humanEmWeight: humanScan.axes.historical_indicator_em_dash.weight,
  humanScore: humanScan.stylometricAiLikelihoodScore,
  baselineDate: scan.knowledgeBaselineDate,
  invisibleCharCount: scan.invisibleCharCount,
  homoglyphCount: scan.homoglyphCount,
  watermarkCount: scan.watermarkCount,
  codepoints: scan.watermarkCodepoints,
  flaggedAxes: scan.flaggedAxes,
  emHistWeight: scan.axes.historical_indicator_em_dash.weight,
  emHistFlagged: scan.axes.historical_indicator_em_dash.flagged,
  disclaimer: scan.disclaimer,
  c2paPngDetected: c2paPng.c2paDetected,
  c2paPngMarkers: c2paPng.markers,
  c2paPngAssertions: c2paPng.assertions,
  c2paPngDst: c2paPng.digitalSourceTypes,
  c2paPngCrypto: c2paPng.cryptoIndicators,
  c2paCleanStatus: c2paClean.status,
  c2paCleanAsymLen: c2paClean.provenanceAsymmetries.length,
  drawerHasTruForWarning: drawerHtml.includes('TruFor') && drawerHtml.includes('NON-COMMERCIAL'),
  stripRemoved: stripRes.removedCount,
  rescanWm: rescanClean.watermarkCount,
  preservedNonLatin: afterStripVal.includes('\u043F\u0440\u0438\u0432\u0435\u0442') && afterStripVal.includes('\u03B1\u03BB\u03C6\u03B1'),
  critApplied: critRes.appliedCount,
  critHasMarkup: afterCritVal.includes('{--') && afterCritVal.includes('{++'),
  critPreservesInvariants: afterCritVal.includes('505') && afterCritVal.includes('94.2%') && afterCritVal.includes('$p < 0.001$') && afterCritVal.includes('\\parencite{smith2024}') && afterCritVal.includes('[@jones2023]'),
  critConvertsUk: afterCritVal.includes('analyse') && afterCritVal.includes('colour'),
  undoCritOk: undoCrit.ok && afterUndoCrit === afterStripVal,
  undoStripOk: undoStrip.ok && afterUndoStrip === dirty,
  burstFlagged: burstScan.axes.grammatical_compression_and_register.burstinessFlagged,
  burstCv: burstScan.axes.grammatical_compression_and_register.burstinessCv,
  xssEscaped: xssRwHtml.includes('&lt;img') && !xssRwHtml.includes('<img'),
  hasInlineOn,
  bigBytes: bigPayload.length,
  bigWmCount: bigScan.watermarkCount,
  elapsedMs: Math.round(elapsedMs * 100) / 100,
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertTrue(res["shortAbstained"])
        self.assertTrue(res["shortScoreNull"])
        self.assertEqual(res["shortWm"], 1)
        self.assertTrue(res["shortCruft"])
        self.assertFalse(res["humanAbstained"])
        self.assertTrue(res["humanSingleSuppressed"])
        self.assertFalse(res["humanRlhfFlagged"])
        self.assertFalse(res["humanEmFlagged"])
        self.assertEqual(res["humanEmWeight"], 0.0)
        self.assertEqual(res["humanScore"], 0.0)

        self.assertEqual(res["baselineDate"], "2026-12-24")
        self.assertEqual(res["invisibleCharCount"], 7)
        self.assertEqual(res["homoglyphCount"], 2)
        self.assertEqual(res["watermarkCount"], 9)
        for cp in ("U+200B", "U+200C", "U+200D", "U+2060", "U+00AD", "U+202F", "U+FEFF", "U+0430", "U+03BF"):
            self.assertEqual(res["codepoints"].get(cp), 1, f"Missing expected codepoint {cp}")

        for ax in (
            "unicode_obfuscation_hygiene",
            "epistemic_and_workflow_cruft",
            "rlhf_excess_word_clusters",
            "rhetorical_templates_and_sycophancy",
        ):
            self.assertIn(ax, res["flaggedAxes"])
        self.assertNotIn("historical_indicator_em_dash", res["flaggedAxes"])
        self.assertFalse(res["emHistFlagged"])
        self.assertEqual(res["emHistWeight"], 0.0)
        self.assertTrue(res["burstFlagged"])
        self.assertLess(res["burstCv"], 0.25)

        self.assertTrue(res["c2paPngDetected"])
        self.assertIn("png:caBX", res["c2paPngMarkers"])
        self.assertTrue({"c2pa.actions", "c2pa.ingredient", "c2pa.hash.data", "c2pa.soft-binding"}.issubset(set(res["c2paPngAssertions"])))
        self.assertIn("trainedAlgorithmicMedia", res["c2paPngDst"])
        self.assertTrue({"ML-DSA", "COSE", "X.509"}.issubset(set(res["c2paPngCrypto"])))
        self.assertEqual(res["c2paCleanStatus"], "no_provenance_signal_found")
        self.assertEqual(res["c2paCleanAsymLen"], 3)
        self.assertTrue(res["drawerHasTruForWarning"])

        self.assertIn("not constitute a definitive ai authorship detector", res["disclaimer"].lower())
        self.assertEqual(res["stripRemoved"], 9)
        self.assertEqual(res["rescanWm"], 0)
        self.assertTrue(res["preservedNonLatin"])
        self.assertGreaterEqual(res["critApplied"], 3)
        self.assertTrue(res["critHasMarkup"])
        self.assertTrue(res["critPreservesInvariants"])
        self.assertTrue(res["critConvertsUk"])
        self.assertTrue(res["undoCritOk"])
        self.assertTrue(res["undoStripOk"])
        self.assertTrue(res["xssEscaped"])
        self.assertFalse(res["hasInlineOn"])
        self.assertGreater(res["bigBytes"], 50000)
        self.assertEqual(res["bigWmCount"], 720)
        self.assertLess(res["elapsedMs"], 500.0, f"50 KB scan too slow: {res['elapsedMs']} ms")

    def test_05_typeset_3source_thesis_compiler_and_app_cli_parity(self) -> None:
        probe = r"""
ctx.initTypesetThesisCompilerBar();
const cmdTex = ctx.buildMultiwriterThesisCliCommand({
  sourceType: 'tex', inputPath: '01_latex_source/main.tex', outDir: 'out_tex',
  overlayFigures: true, figuresDir: 'reproduced_figures',
  overlayTables: true, tablesDir: 'reproduced_tables',
  pdf: true, pdfEngine: 'auto', docx: true, split: true, audit: true, json: true,
});
const cmdZip = ctx.buildMultiwriterThesisCliCommand({
  sourceType: 'zip', inputPath: 'Overleaf_Thesis.zip', outDir: 'out_zip',
  overlayFigures: true, figuresDir: 'figs dir/v1',
  pdf: true, pdfEngine: 'tectonic', docx: false, split: true,
});
const cmdDocx = ctx.buildMultiwriterThesisCliCommand({
  sourceType: 'docx', inputPath: 'Full_Thesis.docx', outDir: 'out_docx',
  pdf: true, pdfEngine: 'builtin', docx: true, split: true, json: true,
});
const cmdHostile = ctx.buildMultiwriterThesisCliCommand({
  sourceType: 'tex', inputPath: "thesis; rm -rf /\nmain.tex", outDir: 'out', docx: true,
});

// UI state -> preview -> validate
elements['mw-thesis-source-type'].value = 'docx';
elements['mw-thesis-input-path'].value = 'Full_Thesis.docx';
elements['mw-thesis-overlay-fig-en'].checked = true;
elements['mw-thesis-overlay-tab-en'].checked = true;
const uiPlan = ctx.validateTypesetThesisPlan();
const previewText = elements['mw-thesis-cli-preview'].textContent;
const parityMatrix = ctx.getWebAppCliParityMatrix();

console.log(JSON.stringify({
  cmdTex,
  cmdZip,
  cmdDocx,
  cmdHostile,
  uiPlanOk: uiPlan.ok,
  previewText,
  parityCliCommands: parityMatrix.map(r => r.cli),
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertTrue(res["uiPlanOk"])
        self.assertIn("Full_Thesis.docx", res["previewText"])
        self.assertIn("--figures-dir", res["previewText"])
        self.assertIn("--tables-dir", res["previewText"])
        self.assertIn("--split", res["previewText"])
        self.assertNotIn("\n", res["cmdHostile"])

        # Parse EVERY generated CLI command using the REAL multiwriter CLI argparse parser!
        parser = build_parser()
        for key, expected_input, expect_split in (
            ("cmdTex", "01_latex_source/main.tex", True),
            ("cmdZip", "Overleaf_Thesis.zip", True),
            ("cmdDocx", "Full_Thesis.docx", True),
        ):
            tokens = shlex.split(res[key])
            self.assertEqual(tokens[0], "multiwriter")
            parsed = parser.parse_args(tokens[1:])
            self.assertEqual(parsed.command, "thesis")
            self.assertEqual(parsed.input, expected_input)
            self.assertEqual(bool(parsed.split), expect_split)

        # Verify every CLI subcommand advertised in Web Studio's App <-> CLI parity matrix exists in multiwriter CLI
        subparsers_actions = [a for a in parser._actions if getattr(a, "choices", None)]
        cli_subcommands = set()
        for act in subparsers_actions:
            cli_subcommands.update(act.choices.keys())
        self.assertGreaterEqual(len(res["parityCliCommands"]), 25)
        for cmd_name in res["parityCliCommands"]:
            self.assertIn(cmd_name, cli_subcommands, f"Parity matrix CLI subcommand {cmd_name!r} missing from multiwriter.cli")

    def test_06_builtin_test_suite_check_86_passes(self) -> None:
        probe = r"""
const tests = ctx.getLocalMuseRashiTestDefs();
const t86 = tests.find(t => t.id === 86);
const t83 = tests.find(t => t.id === 83);
console.log(JSON.stringify({
  has83: Boolean(t83),
  pass83: t83 ? Boolean(t83.run()) : false,
  has86: Boolean(t86),
  name86: t86 ? t86.name : null,
  pass86: t86 ? Boolean(t86.run()) : false,
}));
"""
        res = _run_node_probe(self.assembled_html, probe)
        self.assertTrue(res["has83"])
        self.assertTrue(res["pass83"])
        self.assertTrue(res["has86"])
        self.assertEqual(res["name86"], "test_uk_en_5_variants_67_skills_c2pa_forensics_2026_and_3source_thesis_cli_parity")
        self.assertTrue(res["pass86"])


if __name__ == "__main__":
    unittest.main()
