"""
Unit tests for Web Studio PWA direct local disk Save/Open, Data Studio persistence,
Service Worker v3 network-first refresh, version badges, and mirror parity.
"""

import hashlib
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_INDEX = os.path.join(REPO_ROOT, "docs", "index.html")
ROOT_INDEX = os.path.join(REPO_ROOT, "index.html")
DOCS_SW = os.path.join(REPO_ROOT, "docs", "sw.js")


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_inline_scripts(html_text: str):
    """Extract all inline <script> blocks (excluding external src= scripts)."""
    blocks = []
    for match in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</script>", html_text, re.IGNORECASE):
        attrs = match.group("attrs") or ""
        if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE):
            continue
        body = match.group("body") or ""
        if body.strip():
            blocks.append(body)
    return blocks


class TestWebDiskIO(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DOCS_INDEX, "r", encoding="utf-8") as fh:
            cls.html = fh.read()
        with open(DOCS_SW, "r", encoding="utf-8") as fh:
            cls.sw = fh.read()
        cls.node_bin = shutil.which("node")

    def test_root_and_docs_index_byte_identical_sha256(self):
        self.assertTrue(os.path.isfile(DOCS_INDEX), "Missing docs/index.html")
        self.assertTrue(os.path.isfile(ROOT_INDEX), "Missing index.html")
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical",
        )

    def test_required_disk_io_symbols_and_controls_present(self):
        required_tokens = [
            "openLocalDiskFile",
            "saveActiveTabToDisk",
            "saveFullWorkspaceJson",
            'id="local-file-open-input"',
            'accept=".md,.tex,.txt,.csv,.tsv,.json,.mwproj.json"',
            "showSaveFilePicker",
            "showOpenFilePicker",
            "mw_playground_datastudio_v1",
            "multi-writer-workspace.mwproj.json",
            "Multi-Writer Web Studio",
            "schema_version",
            ".studio-preview",
        ]
        for token in required_tokens:
            self.assertIn(token, self.html, f"Missing required token in docs/index.html: {token}")

        # Verify titlebar buttons invoke the exact handlers
        self.assertIn('onclick="openLocalDiskFile()"', self.html)
        self.assertIn('onclick="saveActiveTabToDisk()"', self.html)
        self.assertIn('onclick="saveFullWorkspaceJson()"', self.html)

        # Verify autosave-status never receives innerHTML assignments (XSS hygiene)
        self.assertNotRegex(
            self.html,
            r'getElementById\(["\']autosave-status["\']\)\.innerHTML',
            "autosave-status must use textContent, never innerHTML",
        )

        # Wave 1 honesty & UX gate: ZERO blocking window.alert() popups in the Web Studio
        non_xss_alerts = [
            ln for ln in self.html.splitlines()
            if "alert(" in ln and "onerror=alert(1)" not in ln and "<script>alert(1)" not in ln
        ]
        self.assertEqual(
            non_xss_alerts,
            [],
            f"Web Studio must not use fake blocking alert() popups; found: {non_xss_alerts[:5]}",
        )
        self.assertIn("function computeLiveReadability(", self.html)
        self.assertIn("function showStudioToast(", self.html)

    def test_version_badges_bumped_to_v1_3_1(self):
        self.assertNotIn("v1.1.0", self.html, "Stale v1.1.0 version badge found in docs/index.html")
        self.assertNotIn("v1.1.3", self.html, "Stale v1.1.3 version badge found in docs/index.html")
        self.assertNotIn("v1.2.0", self.html, "Stale v1.2.0 version badge found in docs/index.html")
        self.assertNotIn("v1.3.0", self.html, "Stale v1.3.0 version badge found in docs/index.html")
        self.assertEqual(
            self.html.count("v1.4.0"),
            4,
            "Expected all 4 version strings in docs/index.html to be updated to v1.4.0",
        )
        for offline_asset in (
            "Multi-Writer-Windows-OfflineAI.zip",
            "Multi-Writer-macOS-OfflineAI.zip",
            "Multi-Writer-Linux-OfflineAI.tar.gz",
            "gemma3:1b",
        ):
            self.assertIn(offline_asset, self.html, f"Missing Offline-AI download reference: {offline_asset}")

    def test_default_warm_paper_light_theme_and_manifest(self):
        manifest_path = os.path.join(REPO_ROOT, "docs", "manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as fh:
            manifest_text = fh.read()
        self.assertIn('"background_color": "#f3f2ee"', manifest_text)
        self.assertIn('"theme_color": "#f3f2ee"', manifest_text)

        for token in (
            '<meta name="theme-color" content="#f3f2ee">',
            "--bg-body: #f3f2ee;",
            "--bg-surface: #f9f8f4;",
            "--bg-canvas: #fdfcf9;",
            'html[data-theme="dark"]',
            'html[data-theme="sepia"]',
            'id="theme-toggle-btn"',
            'onclick="cycleWebTheme()"',
            "function applyWebTheme(",
            "function cycleWebTheme()",
            "Full Interactive Desktop UI Preview",
            'id="desktop-studio-preview"',
            "desktop-activity-rail",
            "desktop-binder-panel",
            "desktop-inspector-panel",
            "openWebCommandPalette",
            "setPreviewMinimalist",
            "selectBinderPreviewDoc",
            "syncPreviewEditorsFromActive",
            'id="tab-diff"',
        ):
            self.assertIn(token, self.html, f"Missing light-default/preview token in docs/index.html: {token}")

    def test_service_worker_v3_and_network_first_html(self):
        self.assertIn("multiwriter-v3", self.sw)
        self.assertNotIn("multiwriter-v2", self.sw)
        self.assertIn("event.request.mode === 'navigate'", self.sw)
        self.assertIn("text/html", self.sw)
        self.assertIn("fetch(event.request)", self.sw)
        self.assertIn("caches.match(event.request)", self.sw)

    def test_node_syntax_check_inline_js_and_sw(self):
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        # Validate docs/sw.js
        sw_proc = subprocess.run(
            [self.node_bin, "--check", DOCS_SW],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(
            sw_proc.returncode,
            0,
            f"node --check failed on docs/sw.js:\n{sw_proc.stderr}",
        )

        # Validate every inline <script> block in docs/index.html
        scripts = _extract_inline_scripts(self.html)
        self.assertGreaterEqual(len(scripts), 1, "No inline <script> blocks found in docs/index.html")
        for idx, script_body in enumerate(scripts):
            with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tmp:
                tmp.write(script_body)
                tmp_path = tmp.name
            try:
                proc = subprocess.run(
                    [self.node_bin, "--check", tmp_path],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"node --check failed on inline script #{idx} in docs/index.html:\n{proc.stderr}",
                )
            finally:
                os.unlink(tmp_path)

    def test_node_runtime_disk_io_and_datastudio_roundtrip(self):
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        scripts = _extract_inline_scripts(self.html)
        self.assertGreaterEqual(len(scripts), 1)
        inline_js = "\n".join(scripts)

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');

            function makeClassList(initial = []) {
                const set = new Set(initial);
                return {
                    add: (...cls) => cls.forEach(c => set.add(c)),
                    remove: (...cls) => cls.forEach(c => set.delete(c)),
                    contains: (c) => set.has(c),
                    toggle: (c, force) => {
                        if (force === undefined) {
                            if (set.has(c)) { set.delete(c); return false; }
                            set.add(c); return true;
                        }
                        if (force) set.add(c); else set.delete(c);
                        return !!force;
                    }
                };
            }

            function makeEl(id, tag = 'div', extra = {}) {
                const el = {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value || '',
                    textContent: extra.textContent || '',
                    innerHTML: extra.innerHTML || '',
                    style: {},
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    appendChild(child) { this.children.push(child); child.parentNode = this; return child; },
                    removeChild(child) { this.children = this.children.filter(c => c !== child); return child; },
                    remove() { if (this.parentNode) this.parentNode.removeChild(this); },
                    querySelector(sel) {
                        if (sel === 'option[value="imported"]') {
                            return this.children.find(c => c.value === 'imported') || null;
                        }
                        return null;
                    },
                    click() { this.clicked = true; },
                    blur() { this.blurred = true; },
                    closest() { return null; }
                };
                return el;
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Initial MD' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\begin{document}Hi\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'latex-stats': makeEl('latex-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Initial Docx' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'docx-stats': makeEl('docx-stats', 'span'),
                'scene-editor-text': makeEl('scene-editor-text', 'textarea', { value: 'Scene 1 text' }),
                'snow-step-input': makeEl('snow-step-input', 'textarea', { value: 'Premise 1' }),
                'spreadsheet-table': makeEl('spreadsheet-table', 'table'),
                'spreadsheet-summary-label': makeEl('spreadsheet-summary-label', 'span'),
                'formula-bar-input': makeEl('formula-bar-input', 'input', { value: '=SUM(C1:C5)' }),
                'formula-result-pill': makeEl('formula-result-pill', 'span'),
                'dataset-select': makeEl('dataset-select', 'select', { value: 'financials' }),
                'chart-type-select': makeEl('chart-type-select', 'select', { value: 'bar' }),
                'chart-palette-select': makeEl('chart-palette-select', 'select', { value: 'tableau10' }),
                'tableau-plot-container': makeEl('tableau-plot-container', 'div'),
                'local-file-open-input': makeEl('local-file-open-input', 'input'),
                'detected-os-label': makeEl('detected-os-label', 'span'),
                'smart-btn-icon': makeEl('smart-btn-icon', 'span'),
                'smart-btn-text': makeEl('smart-btn-text', 'span'),
                'smart-btn-sub': makeEl('smart-btn-sub', 'div'),
                'smart-download-btn': makeEl('smart-download-btn', 'a'),
                'terminal-cmd': makeEl('terminal-cmd', 'div'),
                'copy-terminal-btn': makeEl('copy-terminal-btn', 'button'),
                'mode-install-btn': makeEl('mode-install-btn', 'button'),
                'mode-uninstall-btn': makeEl('mode-uninstall-btn', 'button'),
                'active-scene-title': makeEl('active-scene-title', 'span', { textContent: 'Scene 1.1' }),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] }),
                'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] }),
                'tab-knime': makeEl('tab-knime', 'div', { classes: ['studio-tab-content'] }),
                'tab-plottr': makeEl('tab-plottr', 'div', { classes: ['studio-tab-content'] }),
                'tab-chapters': makeEl('tab-chapters', 'div', { classes: ['studio-tab-content'] }),
                'tab-snowflake': makeEl('tab-snowflake', 'div', { classes: ['studio-tab-content'] }),
                'tab-corkboard': makeEl('tab-corkboard', 'div', { classes: ['studio-tab-content'] }),
                'tab-diff': makeEl('tab-diff', 'div', { classes: ['studio-tab-content'] }),
                'tab-zotero': makeEl('tab-zotero', 'div', { classes: ['studio-tab-content'] }),
                'tab-assetshelf': makeEl('tab-assetshelf', 'div', { classes: ['studio-tab-content'] }),
                'desktop-studio-preview': makeEl('desktop-studio-preview', 'div', { classes: ['studio-preview', 'is-minimalist'] }),
                'desktop-binder-panel': makeEl('desktop-binder-panel', 'aside'),
                'desktop-inspector-panel': makeEl('desktop-inspector-panel', 'aside', { classes: ['collapsed'] }),
                'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
                'studio-window-doc-title': makeEl('studio-window-doc-title', 'span'),
                'studio-zoom-label': makeEl('studio-zoom-label', 'button', { textContent: '100%' }),
                'web-cmd-palette-backdrop': makeEl('web-cmd-palette-backdrop', 'div'),
                'web-cmd-input': makeEl('web-cmd-input', 'input'),
                'web-cmd-list': makeEl('web-cmd-list', 'div'),
                'preview-ai-output': makeEl('preview-ai-output', 'div')
            };

            const tabButtons = ['editor', 'latex', 'docx', 'datastudio', 'knime', 'plottr', 'chapters', 'snowflake', 'corkboard', 'diff', 'zotero', 'assetshelf'].map(
                t => makeEl('btn-' + t, 'button', { classes: ['studio-tab-btn'], attrs: { onclick: `showStudioTab('${t}')` } })
            );

            const studioPreview = makeEl('studio-preview', 'div', { classes: ['studio-preview'] });
            studioPreview.contains = (el) => el === elements['live-markdown-input'] || el === elements['live-latex-input'];

            const storageMap = new Map();
            const localStorage = {
                getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                setItem: (k, v) => storageMap.set(k, String(v)),
                removeItem: (k) => storageMap.delete(k)
            };

            const listeners = {};
            const downloads = [];
            const doc = {
                activeElement: null,
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => {
                    const node = makeEl('', tag);
                    if (tag.toLowerCase() === 'a') {
                        node.click = () => downloads.push({ download: node.download, href: node.href });
                    }
                    return node;
                },
                querySelector: (sel) => {
                    if (sel === '.studio-preview') return studioPreview;
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-btn') return tabButtons;
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                    return [];
                },
                addEventListener: (evt, fn) => {
                    listeners[evt] = listeners[evt] || [];
                    listeners[evt].push(fn);
                }
            };

            const blobPayloads = new Map();
            let blobSeq = 0;
            class MockBlob {
                constructor(parts, opts) { this.parts = parts; this.type = (opts && opts.type) || ''; }
            }
            const MockURL = {
                createObjectURL: (b) => { const u = 'blob:mock/' + (++blobSeq); blobPayloads.set(u, b); return u; },
                revokeObjectURL: () => {}
            };

            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage,
                Blob: MockBlob,
                URL: MockURL,
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
                alert: () => {},
                performance: { now: () => 1 }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = (evt, fn) => {
                listeners['win:' + evt] = listeners['win:' + evt] || [];
                listeners['win:' + evt].push(fn);
            };

            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);
            (listeners['win:DOMContentLoaded'] || []).forEach(fn => fn());

            (async () => {
                // 1. Test CSV & TSV parsing + Data Studio persistence
                const csvText = '\uFEFFName,Region,Revenue\r\n"Acme, Inc.","North ""A"" Hub",1250.5\r\nBeta Corp,South,750\r\n';
                assert.strictEqual(sandbox.processOpenedLocalFile('sales.csv', csvText, null), true);
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'datastudio');
                assert.strictEqual(elements['autosave-status'].textContent, '● Opened sales.csv');
                const persistedDs = JSON.parse(storageMap.get('mw_playground_datastudio_v1'));
                assert.strictEqual(persistedDs.active_dataset, 'imported');
                assert.deepStrictEqual(persistedDs.headers, ['Name', 'Region', 'Revenue']);
                assert.deepStrictEqual(persistedDs.rows[0], ['Acme, Inc.', 'North "A" Hub', 1250.5]);
                assert.ok(persistedDs.csv.includes('"Acme, Inc."'));

                // 2. Test TSV loading
                assert.strictEqual(sandbox.processOpenedLocalFile('metrics.tsv', 'Gene\tCount\nBRCA1\t42\nTP53\t99\n', null), true);
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'datastudio');
                assert.strictEqual(elements['autosave-status'].textContent, '● Opened metrics.tsv');

                // 3. Test XSS filename safety (must only write textContent, never innerHTML)
                const xssFile = '<img src=x onerror=alert(1)>.md';
                assert.strictEqual(sandbox.processOpenedLocalFile(xssFile, '# Safe Heading', null), true);
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'editor');
                assert.strictEqual(elements['autosave-status'].textContent, '● Opened ' + xssFile);
                assert.strictEqual(elements['autosave-status'].innerHTML, '');

                // 4. Test .tex loading
                assert.strictEqual(sandbox.processOpenedLocalFile('paper.tex', '\\documentclass{article}\\begin{document}\\section{Hello}\\end{document}', null), true);
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'latex');
                assert.strictEqual(elements['autosave-status'].textContent, '● Opened paper.tex');

                // 5. Test Save File with showSaveFilePicker + remembered handle overwrite
                let pickerCalls = 0;
                const writtenChunks = [];
                sandbox.window.showSaveFilePicker = async (opts) => {
                    pickerCalls++;
                    assert.strictEqual(opts.suggestedName, 'manuscript.tex');
                    return {
                        name: 'thesis_ch1.tex',
                        async createWritable() {
                            return {
                                async write(data) { writtenChunks.push(data); },
                                async close() {}
                            };
                        }
                    };
                };
                await sandbox.saveActiveTabToDisk();
                assert.strictEqual(pickerCalls, 1);
                assert.strictEqual(elements['autosave-status'].textContent, '● Saved thesis_ch1.tex to Disk');
                elements['live-latex-input'].value = '\\section{Updated}';
                await sandbox.saveActiveTabToDisk();
                assert.strictEqual(pickerCalls, 1, 'Second save should reuse remembered file handle');
                assert.strictEqual(writtenChunks.length, 2);
                assert.strictEqual(writtenChunks[1], '\\section{Updated}');

                // 6. Test Blob fallback when showSaveFilePicker is absent
                delete sandbox.window.showSaveFilePicker;
                sandbox.showStudioTab('docx');
                await sandbox.saveActiveTabToDisk();
                assert.strictEqual(downloads[downloads.length - 1].download, 'manuscript.html');
                const htmlBlob = blobPayloads.get(downloads[downloads.length - 1].href);
                assert.ok(htmlBlob.parts[0].includes('<!DOCTYPE html>'));

                sandbox.showStudioTab('datastudio');
                await sandbox.saveActiveTabToDisk();
                assert.ok(downloads[downloads.length - 1].download.endsWith('.csv'));

                sandbox.showStudioTab('knime');
                await sandbox.saveActiveTabToDisk();
                assert.strictEqual(downloads[downloads.length - 1].download, 'knime-pipeline.json');

                // 7. Test full workspace .mwproj.json export + reset + restore round-trip
                sandbox.showStudioTab('editor');
                await sandbox.saveFullWorkspaceJson();
                const projDl = downloads[downloads.length - 1];
                assert.strictEqual(projDl.download, 'multi-writer-workspace.mwproj.json');
                assert.strictEqual(elements['autosave-status'].textContent, '● Saved multi-writer-workspace.mwproj.json');
                const exportedJson = blobPayloads.get(projDl.href).parts[0];
                const parsedProj = JSON.parse(exportedJson);
                assert.strictEqual(parsedProj.schema_version, 1);
                assert.strictEqual(parsedProj.app, 'Multi-Writer Web Studio');
                assert.strictEqual(parsedProj.active_tab, 'editor');
                assert.strictEqual(parsedProj.markdown, '# Safe Heading');
                assert.ok(parsedProj.datastudio && parsedProj.datastudio.csv.includes('BRCA1'));

                // Reset clears mw_playground_datastudio_v1 and defaults restore
                sandbox.resetPlaygroundState();
                assert.strictEqual(storageMap.has('mw_playground_datastudio_v1'), false);
                assert.strictEqual(elements['live-markdown-input'].value, '# Initial MD');

                // Invalid JSON is rejected safely without throwing
                assert.strictEqual(sandbox.processOpenedLocalFile('broken.mwproj.json', '{bad json', null), false);
                assert.ok(elements['autosave-status'].textContent.includes('Invalid JSON'));

                // Valid .mwproj.json restores everything including datastudio and active_tab
                assert.strictEqual(sandbox.processOpenedLocalFile('backup.mwproj.json', exportedJson, null), true);
                assert.strictEqual(elements['live-markdown-input'].value, '# Safe Heading');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'editor');
                assert.ok(storageMap.has('mw_playground_datastudio_v1'));

                // 8. Test onCellEdited persistence to mw_playground_datastudio_v1 and reload restore
                sandbox.switchDataset('financials');
                sandbox.onCellEdited(0, 2, { textContent: '2000000' });
                const afterEdit = JSON.parse(storageMap.get('mw_playground_datastudio_v1'));
                assert.strictEqual(afterEdit.datasets.financials.rows[0][2], 2000000);
                // Reset in-memory dataset, then restore from localStorage
                sandbox.applyDataStudioState(afterEdit);
                assert.strictEqual(sandbox.getActiveDataset().rows[0][2], 2000000);

                // 9. Test openLocalDiskFile() with showOpenFilePicker AND <input> fallback
                sandbox.window.showOpenFilePicker = async () => [{
                    name: 'chapter2.md',
                    async getFile() {
                        return {
                            name: 'chapter2.md',
                            async text() { return '# Chapter Two'; }
                        };
                    }
                }];
                assert.strictEqual(await sandbox.openLocalDiskFile(), true);
                assert.strictEqual(elements['live-markdown-input'].value, '# Chapter Two');
                assert.strictEqual(elements['autosave-status'].textContent, '● Opened chapter2.md');

                delete sandbox.window.showOpenFilePicker;
                elements['local-file-open-input'].clicked = false;
                assert.strictEqual(await sandbox.openLocalDiskFile(), true);
                assert.strictEqual(elements['local-file-open-input'].clicked, true);

                // 10. Test Ctrl+S scoping strictly to .studio-preview
                let preventedOutside = false;
                doc.activeElement = makeEl('hero-outside', 'div');
                (listeners['keydown'] || []).forEach(fn => fn({
                    ctrlKey: true, metaKey: false, altKey: false, key: 's',
                    preventDefault: () => { preventedOutside = true; }
                }));
                assert.strictEqual(preventedOutside, false, 'Ctrl+S outside .studio-preview must NOT intercept browser save');

                let preventedInside = false;
                doc.activeElement = elements['live-markdown-input'];
                (listeners['keydown'] || []).forEach(fn => fn({
                    ctrlKey: true, metaKey: false, altKey: false, key: 's',
                    preventDefault: () => { preventedInside = true; }
                }));
                assert.strictEqual(preventedInside, true, 'Ctrl+S inside .studio-preview MUST preventDefault and save');

                // 11. Test Full Interactive Desktop UI Preview: Minimalist toggle, Binder/Inspector, Sync, Zoom & Ctrl+K Palette
                assert.strictEqual(elements['desktop-studio-preview'].classList.contains('is-minimalist'), true);
                sandbox.togglePreviewMinimalist();
                assert.strictEqual(elements['desktop-studio-preview'].classList.contains('is-minimalist'), false);
                assert.strictEqual(storageMap.get('mw_web_minimalist'), '0');
                sandbox.setPreviewMinimalist(true);
                assert.strictEqual(elements['desktop-studio-preview'].classList.contains('is-minimalist'), true);

                sandbox.togglePreviewBinder();
                assert.strictEqual(elements['desktop-binder-panel'].classList.contains('collapsed'), true);
                sandbox.togglePreviewBinder();
                assert.strictEqual(elements['desktop-binder-panel'].classList.contains('collapsed'), false);

                assert.strictEqual(elements['desktop-inspector-panel'].classList.contains('collapsed'), true);
                sandbox.togglePreviewInspector();
                assert.strictEqual(elements['desktop-inspector-panel'].classList.contains('collapsed'), false);

                sandbox.selectBinderPreviewDoc('ch2');
                assert.ok(elements['desktop-breadcrumb-path'].textContent.includes('Ch 2: Severed Line'));
                assert.ok(elements['live-markdown-input'].value.includes('Severed Line'));
                assert.ok(elements['live-latex-input'].value.includes('\\section{Chapter 2: The Severed Line}'));
                assert.ok(elements['live-docx-input'].value.includes('Severed Line'));

                sandbox.adjustPreviewZoom(10);
                assert.strictEqual(elements['studio-zoom-label'].textContent, '110%');
                sandbox.adjustPreviewZoom(0);
                assert.strictEqual(elements['studio-zoom-label'].textContent, '100%');

                sandbox.runPreviewOfflineAi('clarity');
                assert.ok(elements['preview-ai-output'].textContent.includes('SmolLM2'));

                sandbox.openWebCommandPalette();
                assert.strictEqual(elements['web-cmd-palette-backdrop'].classList.contains('open'), true);
                const matches = sandbox.renderWebCommandPalette('diff');
                assert.ok(matches.length >= 1 && matches[0].id === 'ws-diff');
                assert.strictEqual(sandbox.executeWebCommand('ws-diff'), true);
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'diff');
                assert.strictEqual(elements['web-cmd-palette-backdrop'].classList.contains('open'), false);

                // 12. Wave 1: verify live dynamic Readability, Pivot, Goal Seek & LaTeX Decomposition (zero hardcoded fake numbers)
                elements['live-docx-input'].value = 'Cat sat on mat. Dog ran fast.';
                const easyMetrics = sandbox.inspectReadabilityScores();
                elements['live-docx-input'].value = 'Electroencephalographical characterization of multifactorial neurodevelopmental heterozygosity necessitates comprehensive epistemological operationalization.';
                const hardMetrics = sandbox.inspectReadabilityScores();
                assert.ok(easyMetrics.fkGrade < hardMetrics.fkGrade, 'Flesch-Kincaid grade must dynamically respond to prose complexity');
                assert.ok(easyMetrics.fre > hardMetrics.fre, 'Flesch Reading Ease must dynamically decrease on dense prose');

                const piv = sandbox.generatePivotTableDemo();
                assert.ok(piv && piv.grandTotal > 0);
                const gs = sandbox.runGoalSeekSolverDemo();
                assert.ok(gs && Math.abs(gs.factor - 1.25) < 1e-4, 'Secant Goal Seek must converge dynamically to 1.25 for +25% target');

                elements['live-latex-input'].value = '\\chapter{Intro}\n\\section{Methods}\n\\section{Results}';
                const decomp = sandbox.decomposeLatexChaptersDemo();
                assert.strictEqual(decomp.length, 3);
                assert.ok(decomp[0].includes('ch01_intro.tex'));

                console.log('ALL_NODE_RUNTIME_CHECKS_PASSED');
            })().catch(err => {
                console.error(err);
                process.exit(1);
            });
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Node runtime verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_NODE_RUNTIME_CHECKS_PASSED", proc.stdout)
        finally:
            os.unlink(js_path)
            os.unlink(runner_path)

    def test_node_live_diagnostic_suite_all_30_checks_pass(self):
        """Execute every live browser #test-suite diagnostic check inside Node.js
        across fresh load and mutated/persisted workspace states."""
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        scripts = _extract_inline_scripts(self.html)
        self.assertGreaterEqual(len(scripts), 1)
        inline_js = "\n".join(scripts)

        # Parse live DOM fixtures directly from docs/index.html so DOM regressions are caught too
        textareas = {
            m.group(1): html_lib.unescape(m.group(2))
            for m in re.finditer(r'<textarea[^>]*id="([^"]+)"[^>]*>([\s\S]*?)</textarea>', self.html)
        }
        arch_match = re.search(r'<section[^>]*id="architecture"[^>]*>([\s\S]*?)</section>', self.html)
        arch_text = html_lib.unescape(re.sub(r"<[^>]+>", " ", arch_match.group(1))) if arch_match else ""
        meta_theme = re.search(r'<meta\s+name="theme-color"\s+content="([^"]+)"', self.html)
        meta_ios = re.search(r'<meta\s+name="apple-mobile-web-app-capable"\s+content="([^"]+)"', self.html)
        has_manifest = bool(re.search(r'<link\s+rel="manifest"', self.html))
        class_counts = {
            ".cork-card": len(re.findall(r'class="[^"]*\bcork-card\b[^"]*"', self.html)),
            ".ref-item": len(re.findall(r'class="[^"]*\bref-item\b[^"]*"', self.html)),
            ".matrix-cell": len(re.findall(r'class="[^"]*\bmatrix-cell\b[^"]*"', self.html)),
            ".tree-scene-item": len(re.findall(r'class="[^"]*\btree-scene-item\b[^"]*"', self.html)),
        }
        test_rows = {}
        for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html):
            test_rows[int(m.group(1))] = html_lib.unescape(m.group(2).strip())

        self.assertGreaterEqual(len(test_rows), 30, "Expected at least 30 diagnostic rows in #test-suite")
        self.assertIn(18, test_rows)
        self.assertIn("test_figure_generator_subfigures", test_rows[18])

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

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const crypto = require('crypto');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const fixture = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));

            function runDiagnosticScenario(label, mutateFn) {
                function makeClassList(initial = []) {
                    const set = new Set(initial);
                    return {
                        add: (...cls) => cls.forEach(c => set.add(c)),
                        remove: (...cls) => cls.forEach(c => set.delete(c)),
                        contains: (c) => set.has(c),
                        toggle: (c, force) => {
                            if (force === undefined) {
                                if (set.has(c)) { set.delete(c); return false; }
                                set.add(c); return true;
                            }
                            if (force) set.add(c); else set.delete(c);
                            return !!force;
                        }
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
                        style: {},
                        disabled: false,
                        selectionStart: 0,
                        selectionEnd: 0,
                        attrs: Object.assign({}, extra.attrs || {}),
                        children: [],
                        classList: makeClassList(extra.classes || []),
                        setAttribute(k, v) {
                            this.attrs[k] = String(v);
                            if (k === 'content') this.content = String(v);
                        },
                        getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                        removeAttribute(k) { delete this.attrs[k]; },
                        appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                        removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                        remove() { if (this.parentNode) this.parentNode.removeChild(this); },
                        querySelector() { return null; },
                        click() {},
                        blur() {},
                        closest() { return null; }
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
                    'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] })
                };

                for (const id of fixture.test_ids) {
                    elements[`badge-${id}`] = makeEl(`badge-${id}`, 'span', { textContent: 'PENDING' });
                }

                const metaTheme = fixture.meta_theme
                    ? makeEl('', 'meta', { attrs: { name: 'theme-color', content: fixture.meta_theme } })
                    : null;
                const metaIos = fixture.meta_ios
                    ? makeEl('', 'meta', { attrs: { name: 'apple-mobile-web-app-capable', content: fixture.meta_ios } })
                    : null;
                const linkManifest = fixture.has_manifest
                    ? makeEl('', 'link', { attrs: { rel: 'manifest', href: 'manifest.json' } })
                    : null;

                const classNodes = {};
                for (const [sel, cnt] of Object.entries(fixture.counts)) {
                    classNodes[sel] = Array.from({ length: cnt }, (_, idx) => makeEl(`${sel}-${idx}`, 'div'));
                }

                const storageMap = new Map();
                const localStorage = {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                };

                const listeners = {};
                const doc = {
                    documentElement: makeEl('html', 'html'),
                    body: makeEl('body', 'body'),
                    getElementById: (id) => elements[id] || null,
                    createElement: (tag) => makeEl('', tag),
                    querySelector: (sel) => {
                        if (sel === 'meta[name="theme-color"]') return metaTheme;
                        if (sel === 'meta[name="apple-mobile-web-app-capable"]') return metaIos;
                        if (sel === 'link[rel="manifest"]') return linkManifest;
                        if (sel === '.studio-tab-content.active') {
                            return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                        }
                        return null;
                    },
                    querySelectorAll: (sel) => {
                        if (classNodes[sel]) return classNodes[sel];
                        if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                        if (sel === '.inspector-pane') return [elements['insp-pane-ai']];
                        return [];
                    },
                    addEventListener: (evt, fn) => {
                        listeners[evt] = listeners[evt] || [];
                        listeners[evt].push(fn);
                    }
                };

                const sandbox = {
                    console,
                    setTimeout: (fn) => { fn(); return 1; },
                    document: doc,
                    localStorage,
                    crypto: crypto.webcrypto,
                    navigator: {
                        userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
                        platform: 'Linux',
                        maxTouchPoints: 0,
                        serviceWorker: { register: () => Promise.resolve() }
                    },
                    performance: { now: () => Date.now() }
                };
                sandbox.window = sandbox;
                sandbox.window.addEventListener = (evt, fn) => {
                    listeners['win:' + evt] = listeners['win:' + evt] || [];
                    listeners['win:' + evt].push(fn);
                };

                vm.createContext(sandbox);
                vm.runInContext(scriptSrc, sandbox);
                (listeners['win:DOMContentLoaded'] || []).forEach(fn => fn());

                if (mutateFn) mutateFn(sandbox, elements, storageMap);

                sandbox.runTestSuite();

                const failures = [];
                for (const id of fixture.test_ids) {
                    const badge = elements[`badge-${id}`];
                    if (!badge || !badge.textContent.startsWith('PASS (')) {
                        failures.push(`#${id} ${fixture.test_names[String(id)]}: ${badge ? badge.textContent : 'MISSING'}`);
                    }
                }
                assert.strictEqual(
                    failures.length,
                    0,
                    `Scenario "${label}" had ${failures.length} failing live diagnostic test(s):\n  ${failures.join('\n  ')}`
                );
                assert.ok(
                    elements['test-summary-text'].innerHTML.includes(`${fixture.test_ids.length}/${fixture.test_ids.length} live browser checks passed`),
                    `Scenario "${label}" summary did not report ${fixture.test_ids.length}/${fixture.test_ids.length} passed: ${elements['test-summary-text'].innerHTML}`
                );
                return { sandbox, elements };
            }

            // 1. Fresh default page load
            const fresh = runDiagnosticScenario('fresh-default', null);

            // 2. After clicking a Binder chapter (previously broke #18 test_figure_generator_subfigures)
            runDiagnosticScenario('after-binder-switch', (sb) => sb.selectBinderPreviewDoc('ch2'));

            // 3. After clicking Sync All Editors (previously broke #18)
            runDiagnosticScenario('after-sync-all-editors', (sb) => sb.syncPreviewEditorsFromActive());

            // 4. After switching LaTeX template to IEEE (previously broke #18)
            runDiagnosticScenario('after-latex-template-ieee', (sb) => sb.loadLatexTemplate('ieee'));

            // 5. After switching chart type to Line / Pie (previously broke #6)
            runDiagnosticScenario('after-chart-line', (sb, els) => { els['chart-type-select'].value = 'line'; sb.renderTableauChart(); });
            runDiagnosticScenario('after-chart-pie', (sb, els) => { els['chart-type-select'].value = 'pie'; sb.renderTableauChart(); });

            // 6. After editing Data Studio budget cell (previously broke #5)
            runDiagnosticScenario('after-datastudio-cell-edit', (sb) => sb.onCellEdited(0, 2, { textContent: '2000000' }));

            // 7. After editing Markdown without citations and clearing Word editor (previously broke #9 and #3)
            runDiagnosticScenario('after-custom-md-and-empty-docx', (sb, els) => {
                els['live-markdown-input'].value = '# Plain Draft\nNo citations here.';
                sb.updateLivePreview();
                els['live-docx-input'].value = '';
                sb.updateLiveDocxPreview();
            });

            // 8. Verify live composite subfigure insertion, parent/child caption isolation, XSS safety & command palette
            runDiagnosticScenario('after-subfigure-insert-and-xss', (sb, els) => {
                els['live-latex-input'].value = '\\begin{document}\n\\section{Figures}\n\\end{document}';
                els['live-latex-input'].selectionStart = els['live-latex-input'].value.indexOf('\\end{document}');
                sb.insertLatexSubfiguresSnippet();
                assert.ok(els['live-latex-preview'].innerHTML.includes('latex-subfigure-grid'));
                assert.ok(els['live-latex-preview'].innerHTML.includes('(a)'));
                assert.ok(els['live-latex-preview'].innerHTML.includes('(b)'));
                assert.ok(els['live-latex-preview'].innerHTML.includes('Figure: Stereo Vision Setup'));

                const hostileSubfig = sb.generateLatexSubfigures(
                    [
                        { file: 'dir/<img src=x onerror=alert(1)>.png', caption: '<script>alert(1)<\/script>', label: 'fig:xss', width: '0.48\\linewidth' },
                        { file: 'dir/clean.png', caption: 'Right Panel', label: 'fig:clean', width: '0.48\\linewidth' }
                    ],
                    'Parent Caption <b>Safe</b>',
                    'fig:parent'
                );
                const rendered = sb.renderLatexPreviewHtml(`\\begin{document}\n${hostileSubfig}\n\\end{document}`);
                assert.ok(!rendered.includes('<script'), 'Subfigure caption must escape raw <script>');
                assert.ok(!rendered.includes('<img'), 'Subfigure filename must escape raw <img>');
                assert.ok(rendered.includes('Figure: Parent Caption &lt;b&gt;Safe&lt;/b&gt;'), 'Parent caption must stay isolated from child captions and be escaped');

                // Verify Ctrl+K ai-terminology command runs cleanly without ReferenceError
                assert.strictEqual(sb.executeWebCommand('ai-terminology'), true);
                assert.ok(els['preview-ai-output'].textContent.includes('[Terminology Audit]'));
            });

            console.log(`ALL_${fixture.test_ids.length}_LIVE_DIAGNOSTIC_CHECKS_PASSED_ACROSS_ALL_SCENARIOS`);
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as fix_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            fix_tmp.write(json.dumps(fixture))
            fix_path = fix_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, fix_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Live #test-suite Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn(
                f"ALL_{len(test_rows)}_LIVE_DIAGNOSTIC_CHECKS_PASSED_ACROSS_ALL_SCENARIOS",
                proc.stdout,
            )
        finally:
            os.unlink(js_path)
            os.unlink(fix_path)
            os.unlink(runner_path)


if __name__ == "__main__":
    unittest.main()
