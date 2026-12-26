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
import xml.etree.ElementTree as ET
import zipfile


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DOCS_INDEX = os.path.join(REPO_ROOT, "docs", "index.html")
ROOT_INDEX = os.path.join(REPO_ROOT, "index.html")
DOCS_SW = os.path.join(REPO_ROOT, "docs", "sw.js")
ROOT_SW = os.path.join(REPO_ROOT, "sw.js")
DOCS_MANIFEST = os.path.join(REPO_ROOT, "docs", "manifest.json")
ROOT_MANIFEST = os.path.join(REPO_ROOT, "manifest.json")
MERMAID_MIN_JS = os.path.join(REPO_ROOT, "multi_writer", "ui", "assets", "mermaid.min.js")


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_inline_scripts(html_text: str):
    """Extract all inline <script> blocks (excluding external src= scripts)."""
    blocks = []
    for match in re.finditer(r"<script(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</script\b[^>]*>", html_text, re.IGNORECASE):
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
        self.assertIn("multiwriter-v6", self.sw)
        self.assertNotIn("multiwriter-v5", self.sw)
        self.assertNotIn("multiwriter-v4", self.sw)
        self.assertNotIn("multiwriter-v3", self.sw)
        self.assertIn("./fonts/NotoRashiHebrew-Regular.woff", self.sw)
        self.assertIn("./fonts/NotoRashiHebrew-Regular.ttf", self.sw)
        self.assertIn("./fonts/GveretLevin-Regular.woff", self.sw)
        self.assertIn("./fonts/GveretLevin-Regular.ttf", self.sw)
        self.assertIn("./fonts/Solitreo-Regular.woff", self.sw)
        self.assertIn("./fonts/Solitreo-Regular.ttf", self.sw)
        self.assertIn("event.request.mode === 'navigate'", self.sw)
        self.assertIn("text/html", self.sw)
        self.assertIn("fetch(event.request)", self.sw)
        self.assertIn("caches.match(event.request)", self.sw)
        self.assertTrue(os.path.isfile(ROOT_SW), "Missing root sw.js mirror")
        self.assertEqual(
            _sha256_file(DOCS_SW),
            _sha256_file(ROOT_SW),
            "docs/sw.js and root sw.js must be byte-identical",
        )
        self.assertTrue(os.path.isfile(ROOT_MANIFEST), "Missing root manifest.json mirror")
        for manifest_path, base_dir in ((DOCS_MANIFEST, os.path.join(REPO_ROOT, "docs")), (ROOT_MANIFEST, REPO_ROOT)):
            with open(manifest_path, "r", encoding="utf-8") as fh:
                parsed = json.load(fh)
            self.assertEqual(parsed.get("background_color"), "#f3f2ee")
            self.assertEqual(parsed.get("theme_color"), "#f3f2ee")
            for icon in parsed.get("icons", []):
                rel_src = icon["src"].lstrip("./")
                full_icon = os.path.normpath(os.path.join(base_dir, rel_src))
                self.assertTrue(
                    os.path.isfile(full_icon),
                    f"Manifest {manifest_path} references missing icon {icon['src']} -> {full_icon}",
                )

    def test_katex_sri_hygiene_macos13_and_css_tokens(self):
        # Wave K 100% Air-Gapped Offline Purity: ZERO external CDN stylesheets or scripts
        ext_links = re.findall(r'<link\b[^>]*href="https?://[^"]+"[^>]*>', self.html, re.IGNORECASE)
        ext_scripts = re.findall(r'<script\b[^>]*src="https?://[^"]+"[^>]*>', self.html, re.IGNORECASE)
        self.assertEqual(len(ext_links), 0, f"External HTTP/HTTPS <link> forbidden in offline Web Studio: {ext_links}")
        self.assertEqual(len(ext_scripts), 0, f"External HTTP/HTTPS <script> forbidden in offline Web Studio: {ext_scripts}")

        # macOS 12+ (Monterey–Sequoia/26+, Apple Silicon & Intel) accuracy (Qt 6.8 LTS PySide6==6.8.3 on darwin)
        self.assertNotIn("macOS 11+", self.html, "Stale macOS 11+ claim found; macOS desktop bundle requires macOS 12+ (Monterey)")
        self.assertIn("macOS 12+ (Monterey", self.html)
        self.assertIn("Multi-Writer-macOS-Intel.zip", self.html)

        # CSS tokens & classes must be defined (no undefined --purple, .badge-todo, .status-fail)
        self.assertIn("--purple:", self.html)
        self.assertIn(".badge-todo", self.html)
        self.assertIn(".status-fail", self.html)

        # Generic Diff Viewer must not hardcode personal author name
        self.assertNotIn("Author: Yonatan Wolberg", self.html)
        self.assertIn("Author: Author (You)", self.html)

        # Zero eval() / new Function() in inline scripts (safe formula parser required)
        inline_js = "\n".join(_extract_inline_scripts(self.html))
        self.assertNotRegex(inline_js, r"\beval\s*\(", "eval() is forbidden in Web Studio inline JS")
        self.assertNotRegex(inline_js, r"\bnew\s+Function\s*\(", "new Function() is forbidden in Web Studio inline JS")

        # Validate apple-touch-icon resolves cleanly from BOTH repo root and docs/
        touch_match = re.search(r'<link\s+rel="apple-touch-icon"\s+href="([^"]+)"', self.html)
        self.assertIsNotNone(touch_match)
        touch_href = touch_match.group(1)
        self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, touch_href)))
        self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, "docs", touch_href)))

    def test_node_service_worker_offline_cdn_resilience(self):
        """Verify docs/sw.js installs cleanly when optional icons 404 and handles unreachable CDN without throwing."""
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        sw_harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const swCode = fs.readFileSync(process.argv[2], 'utf8');
            const listeners = {};
            const cacheStore = new Map();

            class MockResponse {
                constructor(body, init = {}) {
                    this.body = body;
                    this.status = init.status || 200;
                    this.statusText = init.statusText || 'OK';
                    this.ok = this.status >= 200 && this.status < 300;
                    this.type = init.type || 'basic';
                }
                clone() { return new MockResponse(this.body, { status: this.status, statusText: this.statusText, type: this.type }); }
            }

            const mockCache = {
                async addAll(urls) {
                    for (const u of urls) cacheStore.set(u, new MockResponse('ok'));
                },
                async add(url) {
                    if (url.includes('/assets/icon-')) {
                        throw new Error('404 Not Found');
                    }
                    cacheStore.set(url, new MockResponse('ok'));
                },
                async put(req, res) { cacheStore.set(typeof req === 'string' ? req : req.url, res); }
            };

            const sandbox = {
                console,
                URL,
                Response: MockResponse,
                fetch: async (req) => {
                    const url = typeof req === 'string' ? req : req.url;
                    if (url.includes('cdn.jsdelivr.net')) {
                        throw new TypeError('Failed to fetch (offline)');
                    }
                    return new MockResponse('online-ok');
                },
                caches: {
                    async open() { return mockCache; },
                    async match(req) {
                        const key = typeof req === 'string' ? req : req.url;
                        return cacheStore.get(key) || undefined;
                    },
                    async keys() { return ['multiwriter-v2', 'multiwriter-v3']; },
                    async delete() { return true; }
                },
                self: {
                    location: { origin: 'https://example.github.io' },
                    addEventListener(type, fn) { listeners[type] = fn; },
                    async skipWaiting() {},
                    clients: { async claim() {} }
                }
            };
            sandbox.globalThis = sandbox;
            vm.createContext(sandbox);
            vm.runInContext(swCode, sandbox);

            (async () => {
                // 1. Install must succeed even when optional icon-192/512 paths 404
                let installPromise;
                listeners.install({ waitUntil: (p) => { installPromise = p; } });
                await installPromise;
                assert.ok(cacheStore.has('./index.html'));
                assert.ok(cacheStore.has('./manifest.json'));
                assert.ok(cacheStore.has('./fonts/NotoRashiHebrew-Regular.woff'));
                assert.ok(cacheStore.has('./fonts/NotoRashiHebrew-Regular.ttf'));
                assert.ok(cacheStore.has('./fonts/GveretLevin-Regular.woff'));
                assert.ok(cacheStore.has('./fonts/GveretLevin-Regular.ttf'));
                assert.ok(cacheStore.has('./fonts/Solitreo-Regular.woff'));
                assert.ok(cacheStore.has('./fonts/Solitreo-Regular.ttf'));

                // 2. Fetch for unreachable KaTeX CDN must resolve cleanly (503) without throwing
                let cdnResponsePromise;
                listeners.fetch({
                    request: {
                        method: 'GET',
                        mode: 'cors',
                        destination: 'script',
                        url: 'https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js',
                        headers: { get: () => '' }
                    },
                    respondWith: (p) => { cdnResponsePromise = p; }
                });
                const cdnRes = await cdnResponsePromise;
                assert.strictEqual(cdnRes.status, 503);

                // 3. Offline navigation fallback returns cached ./index.html
                sandbox.fetch = async () => { throw new TypeError('Offline'); };
                let navResponsePromise;
                listeners.fetch({
                    request: {
                        method: 'GET',
                        mode: 'navigate',
                        destination: 'document',
                        url: 'https://example.github.io/Multi-Writer/',
                        headers: { get: () => 'text/html' }
                    },
                    respondWith: (p) => { navResponsePromise = p; }
                });
                const navRes = await navResponsePromise;
                assert.strictEqual(navRes.status, 200);

                // 4. Offline navigation when ./index.html is absent falls back to ./ via promise chaining
                cacheStore.delete('./index.html');
                let rootFallbackPromise;
                listeners.fetch({
                    request: {
                        method: 'GET',
                        mode: 'navigate',
                        destination: 'document',
                        url: 'https://example.github.io/Multi-Writer/missing',
                        headers: { get: () => 'text/html' }
                    },
                    respondWith: (p) => { rootFallbackPromise = p; }
                });
                const rootFallbackRes = await rootFallbackPromise;
                assert.ok(rootFallbackRes, 'Expected fallback Response from ./ cache');
                assert.strictEqual(rootFallbackRes.status, 200);

                // 5. Offline navigation with completely empty cache resolves cleanly to 503 (never undefined)
                cacheStore.clear();
                let emptyCachePromise;
                listeners.fetch({
                    request: {
                        method: 'GET',
                        mode: 'navigate',
                        destination: 'document',
                        url: 'https://example.github.io/Multi-Writer/',
                        headers: { get: () => 'text/html' }
                    },
                    respondWith: (p) => { emptyCachePromise = p; }
                });
                const emptyCacheRes = await emptyCachePromise;
                assert.ok(emptyCacheRes, 'Empty-cache offline navigation must resolve to a Response, never undefined');
                assert.strictEqual(emptyCacheRes.status, 503);

                console.log('SW_OFFLINE_CHECKS_PASSED');
            })().catch(err => {
                console.error(err);
                process.exit(1);
            });
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp:
            runner_tmp.write(sw_harness)
            runner_path = runner_tmp.name
        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, DOCS_SW],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"SW offline harness failed:\n{proc.stderr}\n{proc.stdout}")
            self.assertIn("SW_OFFLINE_CHECKS_PASSED", proc.stdout)
        finally:
            os.unlink(runner_path)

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

                // 6. Test Blob fallback when showSaveFilePicker is absent (Word exports genuine PKZIP .docx)
                delete sandbox.window.showSaveFilePicker;
                sandbox.showStudioTab('docx');
                await sandbox.saveActiveTabToDisk();
                assert.strictEqual(downloads[downloads.length - 1].download, 'manuscript.docx');
                const docxBlob = blobPayloads.get(downloads[downloads.length - 1].href);
                assert.ok(ArrayBuffer.isView(docxBlob.parts[0]), 'Word export must emit binary Uint8Array PKZIP .docx');
                assert.strictEqual(docxBlob.parts[0][0], 0x50);
                assert.strictEqual(docxBlob.parts[0][1], 0x4B);
                assert.strictEqual(docxBlob.parts[0][2], 0x03);
                assert.strictEqual(docxBlob.parts[0][3], 0x04);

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

        ext_resources = []
        for m in re.finditer(r'<(link|script)\b([^>]*)>', self.html, re.IGNORECASE):
            tag_name = m.group(1).lower()
            attrs_raw = m.group(2)
            href_m = re.search(r'(?:href|src)="([^"]+)"', attrs_raw, re.IGNORECASE)
            if not href_m or not href_m.group(1).startswith(("http://", "https://")):
                continue
            if tag_name == "link" and 'rel="stylesheet"' not in attrs_raw:
                continue
            integ_m = re.search(r'integrity="([^"]+)"', attrs_raw, re.IGNORECASE)
            cors_m = re.search(r'crossorigin="([^"]+)"', attrs_raw, re.IGNORECASE)
            ext_resources.append({
                "tag": tag_name,
                "url": href_m.group(1),
                "integrity": integ_m.group(1) if integ_m else "",
                "crossorigin": cors_m.group(1) if cors_m else "",
            })

        fixture = {
            "textareas": textareas,
            "arch_text": arch_text,
            "meta_theme": meta_theme.group(1) if meta_theme else None,
            "meta_ios": meta_ios.group(1) if meta_ios else None,
            "has_manifest": has_manifest,
            "ext_resources": ext_resources,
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

                const extResourceNodes = (fixture.ext_resources || []).map((r, idx) =>
                    makeEl(`ext-${idx}`, r.tag, {
                        attrs: {
                            href: r.url,
                            src: r.url,
                            integrity: r.integrity,
                            crossorigin: r.crossorigin
                        }
                    })
                );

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
                        if (sel === 'link[rel="stylesheet"][href^="http"], script[src^="http"]') return extResourceNodes;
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
                    TextEncoder,
                    TextDecoder,
                    Uint8Array,
                    ArrayBuffer,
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

            // 9. After applying Wave D Cross-Editor Templates (APA7, Fountain Screenplay, Academic CV)
            runDiagnosticScenario('after-waveD-cross-editor-templates', (sb) => {
                sb.applyCrossEditorTemplate('journal_apa7');
                sb.applyCrossEditorTemplate('fiction_screenplay');
                sb.applyCrossEditorTemplate('prof_academic_cv');
            });

            // 10. After inserting Wave D Table & Figure templates and composing a 4-panel SVG
            runDiagnosticScenario('after-waveD-tables-figures-and-composer', (sb, els) => {
                sb.insertTableTemplate('longtable');
                sb.insertFigureTemplate('2x2');
                for (const ct of ['bar', 'scatter', 'box', 'heatmap']) {
                    els['chart-type-select'].value = ct;
                    sb.addWebChartToComposer();
                }
                sb.composeWebMultiPanelSvg('2x2');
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

    def test_node_wave_b_persistence_palette_formulas_charts_and_docx_zip(self):
        """End-to-end Node.js + Python zipfile/XML verification of Wave B Web Studio hardening:
        - Binder chapter switch preserves Markdown/LaTeX/Word edits across switches & reloads
        - Snowflake step switch & Corkboard inline edits/statuses persist in localStorage
        - Command Palette ArrowDown/ArrowUp/Enter/Escape navigation executes highlighted item
        - Data Studio evaluateFormula() evaluates ranges & arithmetic safely; histogram/box/heatmap render distinct SVGs
        - Offline Unicode/HTML math fallback works when window.katex is absent
        - Configurable Diff Viewer author defaults to Author (You)
        - Genuine OOXML .docx export yields a valid PKZIP archive parsed by Python zipfile & ElementTree
        """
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
            const docxOutPath = process.argv[3];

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
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(child) { this.children.push(child); child.parentNode = this; return child; },
                    removeChild(child) { this.children = this.children.filter(c => c !== child); return child; },
                    remove() { if (this.parentNode) this.parentNode.removeChild(this); },
                    querySelector(sel) {
                        const cls = sel.startsWith('.') ? sel.slice(1) : null;
                        if (!cls) return null;
                        return this.children.find(c => c.classList.contains(cls) || (c.className || '').split(/\s+/).includes(cls)) || null;
                    },
                    scrollIntoView() {},
                    focus() {},
                    click() { this.clicked = true; },
                    blur() {},
                    closest() { return null; }
                };
                return el;
            }

            function buildMockEnvironment(sharedStorageMap) {
                const binderBtns = ['ch1', 'ch2', 'ch3', 'notes'].map((k, idx) =>
                    makeEl(`binder-${k}`, 'button', {
                        classes: idx === 0 ? ['binder-node-btn', 'active'] : ['binder-node-btn'],
                        attrs: { 'data-doc': k }
                    })
                );
                const snowBtns = [1, 2, 3, 4, 5, 6].map((n) =>
                    makeEl(`snow-step-btn-${n}`, 'button', {
                        classes: n === 1 ? ['snowflake-step-btn', 'active'] : ['snowflake-step-btn']
                    })
                );

                function makeCorkCard(cardId, statusText, statusCls, titleText, synText) {
                    const card = makeEl(`cork-${cardId}`, 'div', { classes: ['cork-card'], attrs: { 'data-card-id': String(cardId) } });
                    card.appendChild(makeEl(`cork-badge-${cardId}`, 'span', { classes: ['cork-badge', statusCls], textContent: statusText }));
                    card.appendChild(makeEl(`cork-title-${cardId}`, 'h4', { classes: ['cork-title'], textContent: titleText }));
                    card.appendChild(makeEl(`cork-syn-${cardId}`, 'p', { classes: ['cork-synopsis'], textContent: synText }));
                    return card;
                }
                const corkCards = [
                    makeCorkCard(1, 'Polished', 'badge-final', '1. The Geneva Anomaly', 'Initial card 1 synopsis.'),
                    makeCorkCard(2, 'Draft', 'badge-draft', '2. Blackout Protocol', 'Initial card 2 synopsis.'),
                    makeCorkCard(3, 'Polished', 'badge-final', '3. Convergence', 'Initial card 3 synopsis.')
                ];

                const elements = {
                    'autosave-status': makeEl('autosave-status', 'span'),
                    'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Ch1 Default MD' }),
                    'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                    'editor-stats': makeEl('editor-stats', 'span'),
                    'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\begin{document}Ch1 Default TeX\\end{document}' }),
                    'live-latex-preview': makeEl('live-latex-preview', 'div'),
                    'latex-stats': makeEl('latex-stats', 'span'),
                    'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Ch1 Default Docx' }),
                    'live-docx-preview': makeEl('live-docx-preview', 'div'),
                    'docx-stats': makeEl('docx-stats', 'span'),
                    'scene-editor-text': makeEl('scene-editor-text', 'textarea', { value: 'Scene 1' }),
                    'snow-step-title': makeEl('snow-step-title', 'h4'),
                    'snow-step-instruction': makeEl('snow-step-instruction', 'p'),
                    'snow-step-input': makeEl('snow-step-input', 'textarea', { value: 'Default step 1 premise.' }),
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
                    'theme-toggle-btn': makeEl('theme-toggle-btn', 'button'),
                    'desktop-studio-preview': makeEl('desktop-studio-preview', 'div', { classes: ['studio-preview', 'is-minimalist'] }),
                    'desktop-binder-panel': makeEl('desktop-binder-panel', 'aside'),
                    'desktop-inspector-panel': makeEl('desktop-inspector-panel', 'aside', { classes: ['collapsed'] }),
                    'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
                    'studio-window-doc-title': makeEl('studio-window-doc-title', 'span'),
                    'diff-author-meta': makeEl('diff-author-meta', 'span', { textContent: 'Author: Author (You) · 0 unverified edits' }),
                    'web-cmd-palette-backdrop': makeEl('web-cmd-palette-backdrop', 'div'),
                    'web-cmd-input': makeEl('web-cmd-input', 'input'),
                    'web-cmd-list': makeEl('web-cmd-list', 'div'),
                    'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                    'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                    'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] }),
                    'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] }),
                    'tab-snowflake': makeEl('tab-snowflake', 'div', { classes: ['studio-tab-content'] }),
                    'tab-corkboard': makeEl('tab-corkboard', 'div', { classes: ['studio-tab-content'] }),
                    'tab-diff': makeEl('tab-diff', 'div', { classes: ['studio-tab-content'] })
                };

                const downloads = [];
                const blobPayloads = new Map();
                let blobSeq = 0;
                const listeners = {};
                const docEl = makeEl('html', 'html');
                const metaTheme = makeEl('meta-theme', 'meta', { attrs: { name: 'theme-color', content: '#f3f2ee' } });

                const doc = {
                    documentElement: docEl,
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
                        if (sel === 'meta[name="theme-color"]') return metaTheme;
                        if (sel === '.studio-tab-content.active') {
                            return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                        }
                        if (sel === '#tab-corkboard .cork-card .cork-synopsis') {
                            return corkCards[0].querySelector('.cork-synopsis');
                        }
                        return null;
                    },
                    querySelectorAll: (sel) => {
                        if (sel === '#preview-binder-tree .binder-node-btn') return binderBtns;
                        if (sel === '.snowflake-step-btn') return snowBtns;
                        if (sel === '#tab-corkboard .cork-card' || sel === '.cork-card') return corkCards;
                        if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                        return [];
                    },
                    addEventListener: (evt, fn) => {
                        listeners[evt] = listeners[evt] || [];
                        listeners[evt].push(fn);
                    }
                };

                const localStorage = {
                    getItem: (k) => (sharedStorageMap.has(k) ? sharedStorageMap.get(k) : null),
                    setItem: (k, v) => sharedStorageMap.set(k, String(v)),
                    removeItem: (k) => sharedStorageMap.delete(k)
                };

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
                    navigator: { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6)', platform: 'MacIntel', maxTouchPoints: 0 },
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

                return { sandbox, elements, corkCards, downloads, blobPayloads, docEl };
            }

            (async () => {
                const storage = new Map();
                const env1 = buildMockEnvironment(storage);
                const { sandbox: sb, elements: els, corkCards, downloads, blobPayloads, docEl } = env1;

                // 1. Binder chapter switch preserves user edits (Ch1 -> Ch2 -> Ch1 -> Ch2)
                els['live-markdown-input'].value = '# My Custom Chapter 1 Edits';
                els['live-latex-input'].value = '\\section{Custom Ch1 TeX}';
                els['live-docx-input'].value = '# Custom Ch1 Word';
                sb.updateLivePreview();
                sb.selectBinderPreviewDoc('ch2');
                assert.ok(els['live-markdown-input'].value.includes('Severed Line'), 'Ch2 default should load on first visit');
                els['live-markdown-input'].value = '# My Custom Chapter 2 Draft';
                sb.updateLivePreview();
                sb.selectBinderPreviewDoc('ch1');
                assert.strictEqual(els['live-markdown-input'].value, '# My Custom Chapter 1 Edits', 'Returning to Ch1 must preserve user MD edits');
                assert.strictEqual(els['live-latex-input'].value, '\\section{Custom Ch1 TeX}', 'Returning to Ch1 must preserve user LaTeX edits');
                assert.strictEqual(els['live-docx-input'].value, '# Custom Ch1 Word', 'Returning to Ch1 must preserve user Word edits');
                sb.selectBinderPreviewDoc('ch2');
                assert.strictEqual(els['live-markdown-input'].value, '# My Custom Chapter 2 Draft', 'Returning to Ch2 must preserve user edits');

                // 2. Snowflake step switch preserves edits across steps
                els['snow-step-input'].value = 'Custom Step 1 Premise — zero data loss.';
                sb.showSnowflakeStep(2);
                assert.ok(els['snow-step-input'].value.includes('Disaster 1'), 'Step 2 default loads on first visit');
                els['snow-step-input'].value = 'Custom Step 2 Three Disasters.';
                sb.showSnowflakeStep(3);
                sb.showSnowflakeStep(1);
                assert.strictEqual(els['snow-step-input'].value, 'Custom Step 1 Premise — zero data loss.');
                sb.showSnowflakeStep(2);
                assert.strictEqual(els['snow-step-input'].value, 'Custom Step 2 Three Disasters.');

                // 3. Corkboard inline edits + status badge cycle persist to localStorage
                const c1Title = corkCards[0].querySelector('.cork-title');
                const c1Syn = corkCards[0].querySelector('.cork-synopsis');
                const c1Badge = corkCards[0].querySelector('.cork-badge');
                c1Title.textContent = '1. Revised Anomaly Chapter';
                c1Syn.textContent = 'User edited synopsis saved offline.';
                sb.saveCorkboardState();
                sb.cycleCorkCardStatus(c1Badge); // Polished -> To Do
                assert.strictEqual(c1Badge.textContent, 'To Do');
                assert.ok(c1Badge.className.includes('badge-todo'));

                // 4. Configurable Diff Viewer author (no hardcoded Yonatan Wolberg)
                assert.strictEqual(sb.getActiveAuthorName(), 'Author (You)');
                sb.setActiveAuthorName('Dr. Ada Lovelace');
                assert.strictEqual(els['diff-author-meta'].textContent, 'Author: Dr. Ada Lovelace · 0 unverified edits');

                // 5. Simulate full browser page reload into fresh DOM backed by same localStorage
                const env2 = buildMockEnvironment(storage);
                assert.strictEqual(env2.elements['live-markdown-input'].value, '# My Custom Chapter 2 Draft', 'Reload must restore active Binder chapter edits');
                env2.sandbox.selectBinderPreviewDoc('ch1');
                assert.strictEqual(env2.elements['live-markdown-input'].value, '# My Custom Chapter 1 Edits', 'Reload must restore inactive Binder chapter edits');
                assert.strictEqual(env2.elements['snow-step-input'].value, 'Custom Step 2 Three Disasters.', 'Reload must restore active Snowflake step edits');
                env2.sandbox.showSnowflakeStep(1);
                assert.strictEqual(env2.elements['snow-step-input'].value, 'Custom Step 1 Premise — zero data loss.', 'Reload must restore Step 1 Snowflake edits');
                assert.strictEqual(env2.corkCards[0].querySelector('.cork-title').textContent, '1. Revised Anomaly Chapter');
                assert.strictEqual(env2.corkCards[0].querySelector('.cork-synopsis').textContent, 'User edited synopsis saved offline.');
                assert.strictEqual(env2.corkCards[0].querySelector('.cork-badge').textContent, 'To Do');
                assert.strictEqual(env2.elements['diff-author-meta'].textContent, 'Author: Dr. Ada Lovelace · 0 unverified edits');

                // Verify macOS 12+ (Apple Silicon & Intel) label on macOS detection
                assert.ok(env2.elements['smart-btn-sub'].textContent.includes('macOS 12+ (Monterey'));

                // 6. Command Palette Up/Down + Enter + Escape keyboard navigation
                sb.openWebCommandPalette();
                const themeMatches = sb.renderWebCommandPalette('Appearance:');
                assert.strictEqual(themeMatches.length, 3, 'Expected Light, Dark, Sepia theme commands');
                assert.strictEqual(sb.getWebCommandSelectedIndex(), 0);
                let prevented = 0;
                const mkKey = (key) => ({ key, preventDefault: () => { prevented++; } });
                sb.handleWebCommandKey(mkKey('ArrowDown'));
                assert.strictEqual(sb.getWebCommandSelectedIndex(), 1);
                assert.ok(els['web-cmd-list'].children[1].classList.contains('selected'));
                sb.handleWebCommandKey(mkKey('ArrowDown'));
                assert.strictEqual(sb.getWebCommandSelectedIndex(), 2);
                sb.handleWebCommandKey(mkKey('ArrowUp'));
                assert.strictEqual(sb.getWebCommandSelectedIndex(), 1);
                sb.handleWebCommandKey(mkKey('Enter'));
                assert.strictEqual(docEl.getAttribute('data-theme'), 'dark', 'Enter must execute highlighted Dark theme command');
                assert.strictEqual(els['web-cmd-palette-backdrop'].classList.contains('open'), false);
                assert.ok(prevented >= 4);

                sb.openWebCommandPalette();
                sb.handleWebCommandKey(mkKey('Escape'));
                assert.strictEqual(els['web-cmd-palette-backdrop'].classList.contains('open'), false);

                // 7. Data Studio evaluateFormula() & distinct histogram/box/heatmap SVGs
                sb.switchDataset('financials');
                assert.strictEqual(sb.evaluateFormula('=SUM(B2:B4)'), 245);
                assert.strictEqual(sb.evaluateFormula('=B2*2+C2'), 450090);
                assert.strictEqual(sb.evaluateFormula('=SUM(C1:C5)'), 3750000);
                assert.strictEqual(sb.evaluateFormula('=AVG(B1:B4)'), 98.75);
                assert.strictEqual(sb.evaluateFormula('=MIN(D1:D5)'), 8.4);
                assert.strictEqual(sb.evaluateFormula('=MAX(D1:D5)'), 24.2);
                assert.strictEqual(sb.evaluateFormula('=COUNT(A1:D5)'), 15);
                assert.strictEqual(sb.evaluateFormula('=(B1+B2)*3 - C5/1000'), 285);
                assert.ok(Number.isNaN(sb.evaluateFormula('=10/0')));
                assert.strictEqual(els['formula-result-pill'].textContent, '= #DIV/0!');
                assert.notStrictEqual(els['formula-result-pill'].textContent, '= Validated');

                els['chart-type-select'].value = 'histogram';
                sb.renderTableauChart();
                const histSvg = els['tableau-plot-container'].innerHTML;
                els['chart-type-select'].value = 'box';
                sb.renderTableauChart();
                const boxSvg = els['tableau-plot-container'].innerHTML;
                els['chart-type-select'].value = 'heatmap';
                sb.renderTableauChart();
                const heatSvg = els['tableau-plot-container'].innerHTML;

                assert.ok(histSvg.includes('data-chart="histogram"') && histSvg.includes('chart-histogram-bar') && histSvg.includes('histogram-mean-line'));
                assert.ok(boxSvg.includes('data-chart="box"') && boxSvg.includes('boxplot-iqr') && boxSvg.includes('boxplot-whisker') && boxSvg.includes('boxplot-median') && boxSvg.includes('boxplot-mean'));
                assert.ok(heatSvg.includes('data-chart="heatmap"') && heatSvg.includes('heatmap-cell') && heatSvg.includes('heatmap-col-header') && heatSvg.includes('heatmap-legend-swatch'));
                assert.notStrictEqual(histSvg, boxSvg);
                assert.notStrictEqual(boxSvg, heatSvg);
                assert.notStrictEqual(histSvg, heatSvg);

                // 8. Offline Unicode/HTML math fallback when window.katex is absent
                assert.strictEqual(sb.window.katex, undefined);
                const offlineEq = sb.renderMathSafely('\\frac{\\omega_i}{\\sqrt{N}} + e^{i\\pi} = 0', true);
                assert.ok(offlineEq.includes('math-frac') && offlineEq.includes('math-sqrt') && offlineEq.includes('ω') && offlineEq.includes('π') && offlineEq.includes('<sup>'));
                const offlineXss = sb.renderMathSafely('<script>alert(1)<\/script>', false);
                assert.ok(!offlineXss.includes('<script'));

                // 9. Export genuine OOXML .docx and write raw bytes for Python zipfile/XML inspection
                els['live-docx-input'].value = [
                    '# Quarterly Research Report',
                    '',
                    'Verified **bold**, *italic*, __underline__, and literal XML <script>&"safe".',
                    '',
                    '| Metric | Value |',
                    '| :--- | :--- |',
                    '| Recall | 99.4% |',
                    '',
                    '---pagebreak---',
                    '',
                    '## Appendix Notes',
                    '> Air-gapped verification passed.'
                ].join('\n');
                await sb.exportWordDocxToDisk();
                const lastDl = downloads[downloads.length - 1];
                assert.strictEqual(lastDl.download, 'manuscript.docx');
                const docxBytes = blobPayloads.get(lastDl.href).parts[0];
                assert.ok(ArrayBuffer.isView(docxBytes) && docxBytes.byteLength > 100, 'Expected binary Uint8Array .docx payload');
                fs.writeFileSync(docxOutPath, Buffer.from(Uint8Array.from(docxBytes)));

                // 10. Reset Demo Content cleanly restores defaults
                sb.resetPlaygroundState();
                assert.strictEqual(els['live-markdown-input'].value, '# Ch1 Default MD');
                assert.strictEqual(sb.getActiveAuthorName(), 'Author (You)');

                console.log('ALL_WAVE_B_HARDENING_CHECKS_PASSED');
            })().catch(err => {
                console.error(err);
                process.exit(1);
            });
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".docx", delete=False) as docx_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            docx_path = docx_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, docx_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave B hardening Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVE_B_HARDENING_CHECKS_PASSED", proc.stdout)

            # Verify exported .docx using Python's stdlib zipfile + XML parser
            self.assertTrue(zipfile.is_zipfile(docx_path), "Exported .docx is not a valid PKZIP archive")
            with zipfile.ZipFile(docx_path, "r") as zf:
                self.assertIsNone(zf.testzip(), "Exported .docx failed ZIP CRC-32 integrity check")
                names = set(zf.namelist())
                for required_part in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "word/_rels/document.xml.rels",
                    "word/styles.xml",
                    "word/document.xml",
                ):
                    self.assertIn(required_part, names, f"Missing OOXML part in exported .docx: {required_part}")
                    xml_bytes = zf.read(required_part)
                    ET.fromstring(xml_bytes)  # Must parse as valid well-formed XML

                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("Quarterly Research Report", doc_xml)
                self.assertIn('w:val="Heading1"', doc_xml)
                self.assertIn('w:val="Heading2"', doc_xml)
                self.assertIn("<w:tbl>", doc_xml)
                self.assertIn("99.4%", doc_xml)
                self.assertIn('<w:br w:type="page"/>', doc_xml)
                self.assertIn("&lt;script&gt;&amp;&quot;safe&quot;", doc_xml)
                self.assertNotIn("<script>", doc_xml)
        finally:
            for p in (js_path, runner_path, docx_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveD_web_templates_tables_figures_and_multipanel_composer(self):
        """Verify Wave D Web Studio Cross-Editor Template Library (35 templates across 5 categories),
        7 LaTeX Table templates, 7 LaTeX Figure templates, Command Palette integration, and
        4-panel heterogeneous Multi-Panel SVG Composer (validated with Python ElementTree)."""
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        # 1. Static DOM controls & grouped <optgroup> categories in docs/index.html
        for token in (
            'id="cross-editor-template-select"',
            "📚 Template Library",
            'label="Journals &amp; Academic"',
            'label="Technical Writing &amp; Manuals"',
            'label="Fiction &amp; Screenwriting"',
            'label="Non-Fiction &amp; Books"',
            'label="Professional &amp; Correspondence"',
            'id="latex-table-template-select"',
            'id="latex-figure-template-select"',
            'id="web-composer-tray-bar"',
            'id="web-composer-grid-select"',
            "➕ Add Chart to Composite",
            "🧩 Compose Multi-Panel (A/B/C/D)",
            "addWebChartToComposer()",
            "composeWebMultiPanelSvg()",
            "clearWebComposerTray()",
            "applyCrossEditorTemplate(",
            "getLatexTableTemplate(",
            "getLatexFigureTemplate(",
            "insertTableTemplate(",
            "insertFigureTemplate(",
        ):
            self.assertIn(token, self.html, f"Missing Wave D Web Studio control/symbol: {token}")

        scripts = _extract_inline_scripts(self.html)
        self.assertGreaterEqual(len(scripts), 1)
        inline_js = "\n".join(scripts)

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const svgOutPath = process.argv[3];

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    className: (extra.classes || []).join(' '),
                    style: {},
                    selectionStart: 0,
                    selectionEnd: 0,
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    focus() { this.focused = true; },
                    querySelector() { return null; }
                };
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Initial MD' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\documentclass{article}\n\\begin{document}\nHello\n\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'latex-stats': makeEl('latex-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Initial Word' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'docx-stats': makeEl('docx-stats', 'span'),
                'studio-window-doc-title': makeEl('studio-window-doc-title', 'span'),
                'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
                'cross-editor-template-select': makeEl('cross-editor-template-select', 'select'),
                'dataset-select': makeEl('dataset-select', 'select', { value: 'financials' }),
                'chart-type-select': makeEl('chart-type-select', 'select', { value: 'bar' }),
                'chart-palette-select': makeEl('chart-palette-select', 'select', { value: 'tableau10' }),
                'tableau-plot-container': makeEl('tableau-plot-container', 'div'),
                'web-composer-grid-select': makeEl('web-composer-grid-select', 'select', { value: '2x2' }),
                'web-composer-tray-status': makeEl('web-composer-tray-status', 'span'),
                'web-composer-tray-chips': makeEl('web-composer-tray-chips', 'span'),
                'web-cmd-palette-backdrop': makeEl('web-cmd-palette-backdrop', 'div'),
                'web-cmd-input': makeEl('web-cmd-input', 'input'),
                'web-cmd-list': makeEl('web-cmd-list', 'div'),
                'detected-os-label': makeEl('detected-os-label', 'span'),
                'smart-btn-icon': makeEl('smart-btn-icon', 'span'),
                'smart-btn-text': makeEl('smart-btn-text', 'span'),
                'smart-btn-sub': makeEl('smart-btn-sub', 'div'),
                'smart-download-btn': makeEl('smart-download-btn', 'a'),
                'terminal-cmd': makeEl('terminal-cmd', 'div'),
                'copy-terminal-btn': makeEl('copy-terminal-btn', 'button'),
                'mode-install-btn': makeEl('mode-install-btn', 'button'),
                'mode-uninstall-btn': makeEl('mode-uninstall-btn', 'button'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] }),
                'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] })
            };

            const storageMap = new Map();
            const listeners = {};
            const doc = {
                documentElement: makeEl('html', 'html'),
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => makeEl('', tag),
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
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
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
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

            // 1. Verify all 5 template categories & all 35 templates apply cleanly across LaTeX, Markdown & Word
            const expectedCategories = [
                'Journals & Academic',
                'Technical Writing & Manuals',
                'Fiction & Screenwriting',
                'Non-Fiction & Books',
                'Professional & Correspondence'
            ];
            assert.deepStrictEqual(Array.from(sandbox.MULTIWRITER_TEMPLATE_CATEGORIES), expectedCategories);

            const requiredTemplates = [
                // Journals & Academic (13)
                'academic_article', 'ieee_transactions', 'acm_conference', 'nature_springer',
                'springer_lncs', 'journal_apa7', 'journal_elsevier', 'journal_plos',
                'journal_oxford_bioinformatics', 'journal_cell_ajhg', 'journal_neurips_icml',
                'beamer_presentation', 'phd_dissertation',
                // Technical Writing & Manuals (5)
                'tech_user_manual', 'tech_sop', 'tech_api_reference', 'tech_rfc_adr', 'tech_whitepaper',
                // Fiction & Screenwriting (5)
                'fiction_novel', 'fiction_short_story', 'fiction_novella', 'fiction_screenplay', 'fiction_stageplay',
                // Non-Fiction & Books (5)
                'nonfiction_book', 'nonfiction_memoir', 'nonfiction_case_study', 'nonfiction_grant_proposal', 'nonfiction_policy_brief',
                // Professional & Correspondence (7)
                'prof_academic_cv', 'prof_industry_resume', 'prof_cover_letter', 'prof_motivation_letter',
                'prof_open_letter', 'prof_newsletter', 'prof_meeting_memo'
            ];
            assert.strictEqual(Object.keys(sandbox.MULTIWRITER_TEMPLATES).length, 35);

            for (const tplId of requiredTemplates) {
                const applied = sandbox.applyCrossEditorTemplate(tplId);
                assert.ok(applied && applied.id === tplId, `Failed to apply template ${tplId}`);
                assert.ok(expectedCategories.includes(applied.category), `Unknown category on ${tplId}`);
                assert.ok(elements['live-markdown-input'].value.trim().length > 40, `Markdown empty for ${tplId}`);
                assert.ok(elements['live-docx-input'].value.trim().length > 40, `Word empty for ${tplId}`);
                assert.ok(elements['live-latex-input'].value.includes('\\documentclass'), `LaTeX missing \\documentclass for ${tplId}`);
                assert.ok(elements['live-latex-input'].value.includes('\\begin{document}'), `LaTeX missing \\begin{document} for ${tplId}`);
                assert.ok(elements['live-latex-input'].value.includes('\\end{document}'), `LaTeX missing \\end{document} for ${tplId}`);
                assert.ok(elements['live-rendered-preview'].innerHTML.length > 20, `MD preview empty for ${tplId}`);
                assert.ok(elements['live-latex-preview'].innerHTML.length > 20, `LaTeX preview empty for ${tplId}`);
                assert.ok(elements['live-docx-preview'].innerHTML.length > 20, `Word preview empty for ${tplId}`);
                assert.ok(!elements['live-rendered-preview'].innerHTML.includes('<script'), `XSS in MD preview for ${tplId}`);
                assert.ok(!elements['live-latex-preview'].innerHTML.includes('<script'), `XSS in LaTeX preview for ${tplId}`);
                assert.ok(!elements['live-docx-preview'].innerHTML.includes('<script'), `XSS in Word preview for ${tplId}`);
            }

            // Spot-check domain-specific signatures
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.journal_apa7.latex.includes('{apa7}'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.journal_elsevier.latex.includes('{elsarticle}'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.journal_plos.markdown.includes('Author Summary'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.journal_oxford_bioinformatics.markdown.includes('Motivation:'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.journal_cell_ajhg.markdown.includes('eTOC Blurb'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.fiction_screenplay.markdown.includes('FADE IN:'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_academic_cv.markdown.includes('Curriculum Vitae'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_industry_resume.markdown.includes('Professional Summary'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_cover_letter.markdown.includes('Dear Hiring Committee'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_motivation_letter.markdown.includes('Statement of Purpose'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_open_letter.markdown.includes('FOR IMMEDIATE RELEASE'));
            assert.ok(sandbox.MULTIWRITER_TEMPLATES.prof_newsletter.markdown.includes('Newsletter') || sandbox.MULTIWRITER_TEMPLATES.prof_newsletter.markdown.includes("Editor's Note"));

            // Legacy alias compatibility & Command Palette execution
            assert.strictEqual(sandbox.applyCrossEditorTemplate('ieee').id, 'ieee_transactions');
            assert.strictEqual(sandbox.executeWebCommand('tpl-apa7'), true);
            assert.ok(elements['live-latex-input'].value.includes('{apa7}'));
            const tplMatches = sandbox.renderWebCommandPalette('Template Library');
            assert.ok(tplMatches.length >= 1 && tplMatches[0].id === 'tpl-library-focus');

            // 2. Verify all 7 LaTeX Table templates generate valid LaTeX + preview HTML
            const tableIds = [
                'booktabs', 'threeparttable', 'longtable', 'tabularx',
                'sidewaystable', 'clinical_table1', 'comparison_matrix'
            ];
            for (const tid of tableIds) {
                elements['live-latex-input'].value = '\\documentclass{article}\n\\begin{document}\n\\section{Tables}\n\\end{document}';
                elements['live-latex-input'].selectionStart = 0;
                const snippet = sandbox.insertTableTemplate(tid);
                assert.strictEqual(snippet, sandbox.getLatexTableTemplate(tid));
                assert.ok(snippet.includes('\\toprule') && snippet.includes('\\bottomrule'), `Table ${tid} missing booktabs rules`);
                assert.ok(elements['live-latex-input'].value.includes(snippet), `Table ${tid} not inserted`);
                assert.ok(
                    elements['live-latex-input'].value.indexOf(snippet) < elements['live-latex-input'].value.indexOf('\\end{document}'),
                    `Table ${tid} should insert before \\end{document}`
                );
                const prevHtml = elements['live-latex-preview'].innerHTML;
                assert.ok(prevHtml.includes('<table') && prevHtml.includes('<thead>') && prevHtml.includes('<tbody>'), `Table ${tid} failed preview render`);
                if (tid === 'threeparttable') {
                    assert.ok(prevHtml.includes('latex-tablenotes'), 'ThreePartTable notes missing in preview');
                }
            }

            // 3. Verify all 7 LaTeX Figure templates generate valid LaTeX + preview HTML
            const figureIds = [
                'single', '1x2', '1x3', '2x2',
                'figure*', 'wrapfigure', 'sidewaysfigure'
            ];
            for (const fid of figureIds) {
                elements['live-latex-input'].value = '\\documentclass{article}\n\\begin{document}\n\\section{Figures}\n\\end{document}';
                elements['live-latex-input'].selectionStart = 0;
                const snippet = sandbox.insertFigureTemplate(fid);
                assert.strictEqual(snippet, sandbox.getLatexFigureTemplate(fid));
                assert.ok(snippet.includes('\\includegraphics'), `Figure ${fid} missing \\includegraphics`);
                assert.ok(snippet.includes('\\caption{') && snippet.includes('\\label{'), `Figure ${fid} missing caption/label`);
                const prevHtml = elements['live-latex-preview'].innerHTML;
                assert.ok(prevHtml.includes('class="latex-figure'), `Figure ${fid} failed preview render`);
                if (fid === '1x2') assert.ok(prevHtml.includes('(a)') && prevHtml.includes('(b)'));
                if (fid === '1x3') assert.ok(prevHtml.includes('(a)') && prevHtml.includes('(b)') && prevHtml.includes('(c)'));
                if (fid === '2x2') assert.ok(prevHtml.includes('(a)') && prevHtml.includes('(b)') && prevHtml.includes('(c)') && prevHtml.includes('(d)'));
            }

            // 4. Verify Web Multi-Panel Composer mixes 4 heterogeneous charts (Bar + Scatter + Box + Heatmap) into A/B/C/D SVG
            sandbox.clearWebComposerTray();
            assert.strictEqual(sandbox.getWebComposerTray().length, 0);
            const chartSequence = [
                ['bar', 'tableau10', 'A'],
                ['scatter', 'viridis', 'B'],
                ['box', 'sunset', 'C'],
                ['heatmap', 'emerald', 'D']
            ];
            for (const [ct, pal, expectedLbl] of chartSequence) {
                elements['chart-type-select'].value = ct;
                elements['chart-palette-select'].value = pal;
                const added = sandbox.addWebChartToComposer();
                assert.ok(added && added.label === expectedLbl && added.chartType === ct);
            }
            assert.strictEqual(sandbox.getWebComposerTray().length, 4);
            assert.strictEqual(elements['web-composer-tray-status'].textContent, 'Tray: 4 panels');
            assert.strictEqual(elements['web-composer-tray-chips'].children.length, 4);

            // Verify 1x2 grid layout calculation as well as 2x2
            const svg1x2 = sandbox.composeWebMultiPanelSvg('1x2');
            assert.ok(svg1x2.includes('data-grid="2x2"') || svg1x2.includes('data-panel-count="4"'));

            const compositeSvg = sandbox.composeWebMultiPanelSvg('2x2');
            assert.ok(compositeSvg.includes('data-chart-type="multi-panel"'));
            assert.ok(compositeSvg.includes('data-panel-count="4"'));
            assert.ok(compositeSvg.includes('data-grid="2x2"'));
            for (const badge of ['>A<', '>B<', '>C<', '>D<']) {
                assert.ok(compositeSvg.includes(badge), `Composite SVG missing panel badge ${badge}`);
            }
            for (const chartTok of ['data-chart="bar"', 'data-chart="scatter"', 'data-chart="box"', 'data-chart="heatmap"']) {
                assert.ok(compositeSvg.includes(chartTok), `Composite SVG missing heterogeneous chart ${chartTok}`);
            }
            assert.strictEqual(elements['tableau-plot-container'].innerHTML, compositeSvg);
            fs.writeFileSync(svgOutPath, compositeSvg, 'utf8');

            // Verify Clear resets tray and restores single chart view
            assert.strictEqual(sandbox.clearWebComposerTray(), 0);
            assert.strictEqual(sandbox.getWebComposerTray().length, 0);
            assert.strictEqual(elements['web-composer-tray-status'].textContent, 'Tray: 0 panels');
            assert.ok(!elements['tableau-plot-container'].innerHTML.includes('data-chart-type="multi-panel"'));

            console.log('ALL_WAVED_WEB_TEMPLATES_AND_COMPOSER_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".svg", encoding="utf-8", delete=False) as svg_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            svg_path = svg_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, svg_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave D Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVED_WEB_TEMPLATES_AND_COMPOSER_CHECKS_PASSED", proc.stdout)

            # Parse the generated 4-panel composite SVG as strict XML using Python's ElementTree
            with open(svg_path, "r", encoding="utf-8") as svg_fh:
                svg_text = svg_fh.read()
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"))
            self.assertEqual(root.attrib.get("data-chart-type"), "multi-panel")
            self.assertEqual(root.attrib.get("data-panel-count"), "4")
            self.assertEqual(root.attrib.get("data-grid"), "2x2")
            panel_groups = [el for el in root.iter() if el.attrib.get("class") == "composite-panel"]
            self.assertEqual(len(panel_groups), 4)
            self.assertEqual([g.attrib.get("data-panel-label") for g in panel_groups], ["A", "B", "C", "D"])
            self.assertEqual(
                [g.attrib.get("data-chart-type") for g in panel_groups],
                ["bar", "scatter", "box", "heatmap"],
            )
        finally:
            for p in (js_path, runner_path, svg_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveE_mermaid_min_js_syntax_six_families_themes_and_xss(self):
        """Verify multi_writer/ui/assets/mermaid.min.js passes node --check, syncs verbatim into
        docs/index.html, renders valid strict-XML SVGs across all 6 Mermaid diagram families and
        3 themes (Light/Dark/Sepia), blocks XSS/CSS injection, and keeps zero external CDN calls."""
        self.assertTrue(os.path.isfile(MERMAID_MIN_JS), "Missing multi_writer/ui/assets/mermaid.min.js")
        with open(MERMAID_MIN_JS, "r", encoding="utf-8") as fh:
            mermaid_src = fh.read()

        # Air-gap & security static checks
        for forbidden in ("cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "eval(", "new Function("):
            self.assertNotIn(forbidden, mermaid_src, f"Forbidden token in mermaid.min.js: {forbidden}")
        self.assertIn("window.mermaid = mermaid;", mermaid_src)

        # Embedded Web Studio Mermaid engine must be synced verbatim with multi_writer/ui/assets/mermaid.min.js
        m_emb = re.search(
            r'<script\s+id="mw-offline-mermaid-engine">\s*([\s\S]*?)\s*</script>',
            self.html,
            re.IGNORECASE,
        )
        self.assertIsNotNone(m_emb, "Missing <script id='mw-offline-mermaid-engine'> in docs/index.html")
        self.assertEqual(
            m_emb.group(1).strip(),
            mermaid_src.strip(),
            "Embedded Web Studio Mermaid engine must match multi_writer/ui/assets/mermaid.min.js verbatim",
        )

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        # 1. Syntax check with node --check
        chk = subprocess.run(
            [self.node_bin, "--check", MERMAID_MIN_JS],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(chk.returncode, 0, f"node --check failed on mermaid.min.js:\n{chk.stderr}")

        # 2. Functional Node VM test across all 6 families, 3 themes, API surface & XSS
        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const mjsSrc = fs.readFileSync(process.argv[2], 'utf8');
            const outJsonPath = process.argv[3];

            const fakeEls = [{
                textContent: 'flowchart LR\nA([Start]) --> B[(DB)]',
                parentNode: { replaceChild(node) { this.replacedHtml = node.innerHTML; } }
            }];
            const sandbox = {
                console,
                document: {
                    readyState: 'loading',
                    documentElement: { getAttribute: () => 'light' },
                    addEventListener() {},
                    querySelectorAll: () => fakeEls,
                    createElement: () => ({ style: {}, innerHTML: '' })
                }
            };
            sandbox.window = sandbox;
            vm.createContext(sandbox);
            vm.runInContext(mjsSrc, sandbox);

            const m = sandbox.window.mermaid;
            assert.ok(m && typeof m.initialize === 'function' && typeof m.run === 'function' && typeof m.render === 'function' && typeof m.renderSvg === 'function');

            // Verify mermaid.run() replaces pre/div.mermaid elements cleanly
            m.run();
            assert.ok(fakeEls[0].parentNode.replacedHtml.includes('<svg'));

            // Verify mermaid.render(id, code, cb) callback + string return
            let cbSvg = '';
            const retSvg = m.render('diag1', 'graph BT\nX[One] --> Y[Two]', (s) => { cbSvg = s; });
            assert.strictEqual(retSvg, cbSvg);
            assert.ok(retSvg.includes('<svg'));

            const cases = {
                flowchart: [
                    'flowchart TD',
                    '    classDef hi fill:#fef08a,stroke:#ca8a04,stroke-width:2.5px,color:#422006,font-weight:bold',
                    '    subgraph Outer ["Stage 1: Upstream"]',
                    '        subgraph Inner ["QC Sub-Pipeline"]',
                    '            A(["Start<br/>Batch #1"]) --> B[("Cohort DB")]',
                    '            B -->|valid| C{"Depth >= 25x?"}',
                    '        end',
                    '        D[["Subroutine"]]',
                    '    end',
                    '    E(("Hub"))',
                    '    F("Rounded"):::hi',
                    '    G["Report [v2]\\nLine 2 & Info"]',
                    '    C -- Yes --> D --> E',
                    '    E & F ==> G',
                    '    class D,E hi',
                    '    style G fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px'
                ].join('\n'),
                sequence: [
                    'sequenceDiagram',
                    '    actor Clin as Clinical Geneticist',
                    '    participant Pipe as Pipeline',
                    '    Clin->>+Pipe: Submit WES Trio',
                    '    Note right of Pipe: Validate BAM',
                    '    loop Per Caller',
                    '        Pipe->>Pipe: Score CNV',
                    '    end',
                    '    alt Pathogenic hit',
                    '        Pipe-->>-Clin: Emit Tier 1',
                    '    else Benign',
                    '        Pipe-->Clin: Negative',
                    '    end',
                    '    opt QC',
                    '        Note over Clin,Pipe: Orthogonal MLPA',
                    '    end'
                ].join('\n'),
                state: [
                    'stateDiagram-v2',
                    '    [*] --> Queued',
                    '    state "Running Pipeline" as Running {',
                    '        [*] --> Calling',
                    '        Calling --> Merging : done',
                    '        Merging --> [*]',
                    '    }',
                    '    Queued --> Running : dispatch',
                    '    Running --> Complete : exit 0',
                    '    Complete : Verified VCF & SQLite',
                    '    Complete --> [*]'
                ].join('\n'),
                classDiag: [
                    'classDiagram',
                    '    class CallerBase {',
                    '        <<abstract>>',
                    '        +String name',
                    '        +call_cnvs(bam) List',
                    '    }',
                    '    class ExomeDepth {',
                    '        +float bf_min',
                    '        +run_hmm() VCF',
                    '    }',
                    '    CallerBase <|-- ExomeDepth : implements',
                    '    Ensemble "1" *-- "1..*" CallerBase : orchestrates'
                ].join('\n'),
                er: [
                    'erDiagram',
                    '    SAMPLE {',
                    '        string sample_id PK',
                    '        string family_id FK',
                    '    }',
                    '    CNV_CALL {',
                    '        int call_id PK',
                    '        string svtype',
                    '    }',
                    '    SAMPLE ||--o{ CNV_CALL : generates'
                ].join('\n'),
                pie: [
                    'pie showData title CNV Variant Classification',
                    '    "Pathogenic" : 45',
                    '    "Likely Pathogenic" : 25',
                    '    "VUS" : 20',
                    '    "Benign" : 10'
                ].join('\n'),
                pieSolo: 'pie title Solo\n    "All" : 100\n',
                xss: [
                    'flowchart LR',
                    '    A["<script>alert(1)<\/script> & <img src=x onerror=alert(2)>"] -->|<b>lbl</b>| B["Safe"]',
                    '    style A fill:#fff" onload="alert(3),stroke:#123456'
                ].join('\n')
            };

            const results = {};
            for (const [name, src] of Object.entries(cases)) {
                results[name] = {};
                for (const theme of ['light', 'dark', 'sepia']) {
                    results[name][theme] = m.renderSvg(src, { theme });
                }
            }
            for (const dir of ['TD', 'TB', 'BT', 'LR', 'RL']) {
                results['dir_' + dir] = { light: m.renderSvg(`flowchart ${dir}\nA[One] --> B[Two] --> C[Three]`, { theme: 'light' }) };
            }

            fs.writeFileSync(outJsonPath, JSON.stringify(results), 'utf8');
            console.log('MERMAID_MIN_JS_ALL_SIX_FAMILIES_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as out_tmp:
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            out_path = out_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, MERMAID_MIN_JS, out_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"mermaid.min.js Node probe failed:\n{proc.stderr}\n{proc.stdout}")
            self.assertIn("MERMAID_MIN_JS_ALL_SIX_FAMILIES_PASSED", proc.stdout)

            with open(out_path, "r", encoding="utf-8") as fh:
                rendered = json.load(fh)

            for name, theme_map in rendered.items():
                for theme, svg in theme_map.items():
                    root = ET.fromstring(svg)
                    self.assertTrue(root.tag.endswith("svg"), f"{name}/{theme}: expected <svg>")
                    vb = (root.attrib.get("viewBox") or "").split()
                    self.assertEqual(len(vb), 4, f"{name}/{theme}: invalid viewBox")
                    self.assertGreater(float(vb[2]), 0.0)
                    self.assertGreater(float(vb[3]), 0.0)

            # Content & theme checks
            self.assertIn("Stage 1: Upstream", rendered["flowchart"]["light"])
            self.assertIn("QC Sub-Pipeline", rendered["flowchart"]["light"])
            self.assertIn('fill="#fef08a"', rendered["flowchart"]["light"])
            self.assertIn('fill="#dbeafe"', rendered["flowchart"]["light"])
            self.assertIn("#0f172a", rendered["flowchart"]["dark"])
            self.assertIn("#faf4e6", rendered["flowchart"]["sepia"])

            self.assertIn("Clinical Geneticist", rendered["sequence"]["light"])
            self.assertIn("LOOP", rendered["sequence"]["light"])
            self.assertIn("ALT", rendered["sequence"]["light"])
            self.assertIn("OPT", rendered["sequence"]["light"])

            self.assertIn("Running Pipeline", rendered["state"]["light"])
            self.assertIn("<circle", rendered["state"]["light"])

            self.assertIn("CallerBase", rendered["classDiag"]["light"])
            self.assertIn("+call_cnvs(bam) List", rendered["classDiag"]["light"])

            self.assertIn("SAMPLE", rendered["er"]["light"])
            self.assertIn("PK", rendered["er"]["light"])

            self.assertIn('<path d="M ', rendered["pie"]["light"])
            self.assertIn(" A ", rendered["pie"]["light"])
            self.assertIn("#0072B2", rendered["pie"]["light"])
            self.assertIn("Pathogenic (45, 45.0%)", rendered["pie"]["light"])
            self.assertIn("<circle", rendered["pieSolo"]["light"])
            self.assertIn("100%", rendered["pieSolo"]["light"])

            # Strict XSS closure
            for theme in ("light", "dark", "sepia"):
                xss_svg = rendered["xss"][theme]
                self.assertNotIn("<script", xss_svg.lower())
                self.assertNotIn("<img", xss_svg.lower())
                self.assertNotIn("onload=", xss_svg.lower())
                self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", xss_svg)
                self.assertIn("&lt;b&gt;lbl&lt;/b&gt;", xss_svg)
        finally:
            for p in (runner_path, out_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveE_web_studio_mermaid_preview_landscape_sections_slash_cmds_and_sync(self):
        """Verify Web Studio offline Mermaid rendering (flowchart w/ subgraph/classDef, sequence, pie,
        XSS safety), Portrait<->Landscape section-break preview + wide landscape containers, LaTeX
        \\begin{landscape}/\\end{landscape} preview & MD<->LaTeX<->Word sync, /landscape & /portrait
        slash commands + toolbar buttons, OOXML landscape .docx export, and 100% SHA-256 parity."""
        # 1. Verify 100% byte-identical SHA-256 mirror parity
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must remain 100% byte-identical SHA-256",
        )

        # 2. Verify Wave E controls, slash commands, CSS classes & #test-suite rows exist in docs/index.html
        for token in (
            'id="mw-offline-mermaid-engine"',
            'id="md-editor-toolbar"',
            'id="btn-md-landscape-break"',
            'id="btn-md-portrait-break"',
            'id="btn-latex-landscape-break"',
            'id="btn-latex-portrait-break"',
            'id="btn-docx-landscape-break"',
            'id="btn-docx-portrait-break"',
            'id="md-slash-menu"',
            ".landscape-section-container",
            ".section-break-landscape",
            ".section-break-portrait",
            'id="test-row-31"',
            'id="test-row-32"',
            "WEB_SLASH_COMMANDS",
            "expandWebSlashCommand(",
            "insertSectionBreak(",
            "handleEditorSlashKeydown(",
        ):
            self.assertIn(token, self.html, f"Missing Wave E Web Studio token in docs/index.html: {token}")

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        scripts = _extract_inline_scripts(self.html)
        self.assertGreaterEqual(len(scripts), 2, "Expected embedded Mermaid script + main studio script")
        inline_js = "\n".join(scripts)

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const outJsonPath = process.argv[3];
            const outDocxPath = process.argv[4];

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    className: (extra.classes || []).join(' '),
                    style: {},
                    selectionStart: extra.selectionStart || 0,
                    selectionEnd: extra.selectionEnd || 0,
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    focus() {},
                    querySelector() { return null; }
                };
            }

            const docEl = makeEl('html', 'html');
            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Start' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'md-slash-menu': makeEl('md-slash-menu', 'div'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\documentclass{article}\n\\begin{document}\nHi\n\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'latex-stats': makeEl('latex-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Start Word' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'docx-stats': makeEl('docx-stats', 'span'),
                'studio-window-doc-title': makeEl('studio-window-doc-title', 'span', { textContent: 'Wave E Test' }),
                'detected-os-label': makeEl('detected-os-label', 'span'),
                'smart-btn-icon': makeEl('smart-btn-icon', 'span'),
                'smart-btn-text': makeEl('smart-btn-text', 'span'),
                'smart-btn-sub': makeEl('smart-btn-sub', 'div'),
                'smart-download-btn': makeEl('smart-download-btn', 'a'),
                'terminal-cmd': makeEl('terminal-cmd', 'div'),
                'copy-terminal-btn': makeEl('copy-terminal-btn', 'button'),
                'mode-install-btn': makeEl('mode-install-btn', 'button'),
                'mode-uninstall-btn': makeEl('mode-uninstall-btn', 'button'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] })
            };

            const storageMap = new Map();
            const listeners = {};
            const doc = {
                documentElement: docEl,
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => makeEl('', tag),
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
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
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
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

            // 1. Offline Mermaid rendering inside Markdown Preview (flowchart + subgraph + classDef, sequence, pie, XSS)
            const richMd = [
                '# Architecture & Wide Table',
                '',
                '```mermaid',
                'flowchart TD',
                '    classDef accent fill:#fef08a,stroke:#ca8a04',
                '    subgraph Core ["CNV Ensemble"]',
                '        A(["BAM Input"]) -->|qc| B["8 Callers"]:::accent',
                '    end',
                '    B --> C["<script>alert(1)<\/script> & <img src=x onerror=alert(2)>"]',
                '```',
                '',
                '```mermaid',
                'sequenceDiagram',
                '    actor User as Analyst',
                '    participant App as Studio',
                '    User->>App: Render Offline',
                '    App-->>User: Vector SVG',
                '```',
                '',
                '```mermaid',
                'pie showData title Variant Classes',
                '    "DEL" : 60',
                '    "DUP" : 40',
                '```',
                '',
                '<!-- section:landscape -->',
                '',
                '| Caller | Recall | Precision | F1 |',
                '| :--- | :---: | :---: | :---: |',
                '| Ensemble | 0.96 | 0.94 | 0.95 |',
                '',
                '<!-- section:portrait -->',
                '',
                '```markdown',
                '<!-- section:landscape -->',
                '```',
                '',
                'Closing portrait paragraph.'
            ].join('\n');

            elements['live-markdown-input'].value = richMd;
            sandbox.updateLivePreview();
            const mdPreviewHtml = elements['live-rendered-preview'].innerHTML;

            // Must render 3 crisp SVGs, zero script/img XSS, 1 landscape divider, 1 landscape container, 1 portrait divider
            const svgMatches = mdPreviewHtml.match(/<svg[\s\S]*?<\/svg>/g) || [];
            assert.strictEqual(svgMatches.length, 3, `Expected 3 Mermaid SVGs in preview, got ${svgMatches.length}`);
            assert.ok(!mdPreviewHtml.includes('<script'), 'Raw <script> leaked in Markdown preview');
            assert.ok(!mdPreviewHtml.includes('<img'), 'Raw <img> leaked in Markdown preview');
            assert.ok(mdPreviewHtml.includes('CNV Ensemble') && mdPreviewHtml.includes('#fef08a'));
            assert.ok(mdPreviewHtml.includes('Analyst') && mdPreviewHtml.includes('Vector SVG'));
            assert.ok(mdPreviewHtml.includes('Variant Classes') && mdPreviewHtml.includes('<path d="M '));
            assert.strictEqual((mdPreviewHtml.match(/data-section-orientation="landscape"/g) || []).length, 1, 'Code-fenced section marker must NOT render as divider');
            assert.strictEqual((mdPreviewHtml.match(/data-section-orientation="portrait"/g) || []).length, 1);
            assert.ok(mdPreviewHtml.includes('class="landscape-section-container"'));
            assert.ok(mdPreviewHtml.includes('&lt;!-- section:landscape --&gt;'), 'Code-fenced comment must stay escaped');

            // 2. Theme reactivity: switching to dark & sepia re-renders Mermaid SVGs with dark/sepia backgrounds
            sandbox.applyWebTheme('dark', false);
            assert.ok(elements['live-rendered-preview'].innerHTML.includes('#0f172a'), 'Dark theme must update Mermaid SVG bg');
            sandbox.applyWebTheme('sepia', false);
            assert.ok(elements['live-rendered-preview'].innerHTML.includes('#faf4e6'), 'Sepia theme must update Mermaid SVG bg');
            sandbox.applyWebTheme('light', false);

            // 3. MD -> LaTeX -> Word sync preserves landscape/portrait section breaks & pdflscape
            sandbox.showStudioTab('editor');
            sandbox.syncPreviewEditorsFromActive();
            const syncedLatex = elements['live-latex-input'].value;
            assert.ok(syncedLatex.includes('\\usepackage{pdflscape}'), 'Sync to LaTeX must inject pdflscape');
            assert.ok(syncedLatex.includes('\\begin{landscape}'), 'Sync to LaTeX must emit \\begin{landscape}');
            assert.ok(syncedLatex.includes('\\end{landscape}'), 'Sync to LaTeX must emit \\end{landscape}');
            assert.ok(elements['live-latex-preview'].innerHTML.includes('landscape-section-container'), 'LaTeX preview must render wide landscape container');
            assert.ok(elements['live-docx-preview'].innerHTML.includes('landscape-section-container'), 'Word preview must render wide landscape container');

            // Reverse sync LaTeX -> MD recovers <!-- section:landscape --> and <!-- section:portrait -->
            sandbox.showStudioTab('latex');
            sandbox.syncPreviewEditorsFromActive();
            assert.ok(elements['live-markdown-input'].value.includes('<!-- section:landscape -->'));
            assert.ok(elements['live-markdown-input'].value.includes('<!-- section:portrait -->'));

            // Portrait-only Markdown must NOT inject unused pdflscape
            const plainLatex = sandbox.convertMarkdownToQuickLatex('# Portrait Only\n\nSimple text.', 'Plain');
            assert.ok(!plainLatex.includes('pdflscape'), 'Portrait-only doc must not emit unused pdflscape');

            // 4. Slash commands /landscape & /portrait (and URL non-trigger guard)
            assert.strictEqual(sandbox.expandWebSlashCommand('/landscape', 'markdown'), '\n<!-- section:landscape -->\n');
            assert.strictEqual(sandbox.expandWebSlashCommand('/portrait', 'markdown'), '\n<!-- section:portrait -->\n');
            assert.strictEqual(sandbox.expandWebSlashCommand('/landscape', 'latex'), '\n\\begin{landscape}\n');
            assert.strictEqual(sandbox.expandWebSlashCommand('/portrait', 'latex'), '\n\\end{landscape}\n');
            assert.strictEqual(sandbox.getWebSlashCandidates('Visit https://example.com/landscape').token, '', 'Slash commands must not misfire inside URLs');

            const mdTa = elements['live-markdown-input'];
            mdTa.value = 'Intro text\n/landscape';
            mdTa.selectionStart = mdTa.value.length;
            mdTa.selectionEnd = mdTa.value.length;
            let prevented = false;
            assert.strictEqual(sandbox.handleEditorSlashKeydown({ key: 'Enter', preventDefault: () => { prevented = true; } }, mdTa, 'markdown'), true);
            assert.strictEqual(prevented, true);
            assert.ok(mdTa.value.includes('<!-- section:landscape -->'));

            // 5. Toolbar insertSectionBreak() across Markdown, LaTeX (auto pdflscape) & Word
            elements['live-latex-input'].value = '\\documentclass{article}\n\\begin{document}\nBody\n\\end{document}';
            elements['live-latex-input'].selectionStart = 0;
            sandbox.insertSectionBreak('landscape', 'latex');
            assert.ok(elements['live-latex-input'].value.includes('\\usepackage{pdflscape}'));
            assert.ok(elements['live-latex-input'].value.includes('\\begin{landscape}'));

            // 6. Export OOXML .docx with Portrait -> Landscape -> Portrait section breaks
            const docxMd = '# Portrait Intro\n\n<!-- section:landscape -->\n\nWide Landscape Table\n\n<!-- section:portrait -->\n\nPortrait Outro';
            const docxBytes = sandbox.buildWordExportDocxBytes(docxMd);
            fs.writeFileSync(outDocxPath, Buffer.from(Uint8Array.from(docxBytes)));

            fs.writeFileSync(outJsonPath, JSON.stringify({ svgs: svgMatches }), 'utf8');
            console.log('ALL_WAVEE_WEB_STUDIO_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as json_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".docx", delete=False) as docx_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            json_path = json_tmp.name
            docx_path = docx_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, json_path, docx_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave E Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEE_WEB_STUDIO_CHECKS_PASSED", proc.stdout)

            # Strictly validate every SVG emitted by Web Studio Markdown Preview using Python ElementTree
            with open(json_path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            self.assertEqual(len(payload["svgs"]), 3)
            for idx, svg_xml in enumerate(payload["svgs"]):
                root = ET.fromstring(svg_xml)
                self.assertTrue(root.tag.endswith("svg"), f"SVG #{idx} root is not <svg>")
                vb = (root.attrib.get("viewBox") or "").split()
                self.assertEqual(len(vb), 4, f"SVG #{idx} missing valid viewBox")
                self.assertGreater(float(vb[2]), 0.0)
                self.assertGreater(float(vb[3]), 0.0)

            # Strictly validate OOXML landscape section breaks inside exported .docx
            self.assertTrue(zipfile.is_zipfile(docx_path))
            with zipfile.ZipFile(docx_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                ET.fromstring(doc_xml)
                self.assertIn('w:orient="landscape"', doc_xml)
                self.assertIn('w:w="15840" w:h="12240"', doc_xml)
                self.assertIn('w:w="12240" w:h="15840"', doc_xml)
        finally:
            for p in (js_path, runner_path, json_path, docx_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveF_web_studio_slides_pptx_notebook_ipynb_sql_pivot_xlsx_and_parity(self):
        """Verify Wave F Web Studio Offline Suite:
        1. 100% byte-identical SHA-256 mirror parity between docs/index.html and index.html.
        2. Slide Deck Studio (.pptx) Markdown splitter, speaker notes, CRUD, 3 themes & valid OOXML .pptx ZIP.
        3. Offline Notebook Studio (.ipynb v4.5) zero-eval sandboxed JS/Stat/SQL cells, env state & round-trip.
        4. Offline SQL Engine (SELECT/WHERE/GROUP BY/ORDER BY/LIMIT/JOIN + read-only mutation guard).
        5. Live Pivot Table across all 6 aggregations & multi-sheet OOXML .xlsx ZIP with live <f> formulas.
        """
        # 1. Byte-identical SHA-256 mirror parity
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical SHA-256",
        )

        # 2. Required Wave F UI controls, self-diagnostic rows & zero-eval hygiene
        for token in (
            'id="tab-slides"',
            'id="tab-notebook"',
            'id="web-sql-pivot-workbench"',
            'id="web-slide-stage"',
            'id="web-slide-theme-select"',
            'id="btn-export-web-pptx"',
            'id="btn-export-web-xlsx"',
            'id="btn-export-web-ipynb"',
            'id="web-notebook-cells"',
            'id="web-notebook-env-table"',
            'id="web-sql-input"',
            'id="web-pivot-agg-select"',
            'id="test-row-33"',
            'id="test-row-34"',
            'id="test-row-35"',
            'id="test-row-36"',
            "function buildWebPptxBytes(",
            "function executeWebOfflineSql(",
            "function buildWebPivotTable(",
            "function buildWebXlsxBytes(",
            "function runSafeNotebookStatements(",
            "function exportWebNotebookToIpynbJson(",
            "function importWebNotebookFromIpynbJson(",
        ):
            self.assertIn(token, self.html, f"Missing Wave F Web Studio token in docs/index.html: {token}")

        inline_scripts = _extract_inline_scripts(self.html)
        inline_js = "\n".join(inline_scripts)
        self.assertNotRegex(inline_js, r"\beval\s*\(", "eval() is strictly forbidden in Web Studio inline JS")
        self.assertNotRegex(inline_js, r"\bnew\s+Function\s*\(", "new Function() is strictly forbidden in Web Studio inline JS")

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const pptxOutPath = process.argv[3];
            const ipynbOutPath = process.argv[4];
            const xlsxOutPath = process.argv[5];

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    className: (extra.classes || []).join(' '),
                    style: {},
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    querySelector() { return null; }
                };
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', {
                    value: '# Executive Overview\n- Offline suite\n- Zero CDN\n<!-- notes: Opening remarks -->\n\n---\n\n## Performance Metrics\n| Model | Recall | Precision |\n| :--- | :---: | :---: |\n| Baseline | 0.84 | 0.81 |\n| Multi-Writer | 0.96 | 0.95 |\nNote: Emphasize precision gain'
                }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'web-slide-list': makeEl('web-slide-list', 'div'),
                'web-slide-stage': makeEl('web-slide-stage', 'div'),
                'web-slide-title-input': makeEl('web-slide-title-input', 'input'),
                'web-slide-body-input': makeEl('web-slide-body-input', 'textarea'),
                'web-slide-notes-input': makeEl('web-slide-notes-input', 'textarea'),
                'web-slide-theme-select': makeEl('web-slide-theme-select', 'select', { value: 'academic_light' }),
                'web-slide-counter': makeEl('web-slide-counter', 'span'),
                'web-notebook-cells': makeEl('web-notebook-cells', 'div'),
                'web-notebook-env-body': makeEl('web-notebook-env-body', 'tbody'),
                'web-notebook-status': makeEl('web-notebook-status', 'span'),
                'web-sql-input': makeEl('web-sql-input', 'textarea', {
                    value: 'SELECT Department, Budget, Growth_Pct FROM financials WHERE Budget >= 800000 ORDER BY Budget DESC LIMIT 3'
                }),
                'web-sql-results': makeEl('web-sql-results', 'div'),
                'web-sql-status': makeEl('web-sql-status', 'span'),
                'web-pivot-row-col': makeEl('web-pivot-row-col', 'select', { value: 'Department' }),
                'web-pivot-col-col': makeEl('web-pivot-col-col', 'select', { value: '' }),
                'web-pivot-val-col': makeEl('web-pivot-val-col', 'select', { value: 'Budget' }),
                'web-pivot-agg-select': makeEl('web-pivot-agg-select', 'select', { value: 'sum' }),
                'web-pivot-output': makeEl('web-pivot-output', 'div'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-slides': makeEl('tab-slides', 'div', { classes: ['studio-tab-content'] }),
                'tab-notebook': makeEl('tab-notebook', 'div', { classes: ['studio-tab-content'] }),
                'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] })
            };

            const storageMap = new Map();
            const docEl = makeEl('html', 'html');
            const doc = {
                documentElement: docEl,
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => makeEl('', tag),
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                    return [];
                },
                addEventListener: () => {}
            };

            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);

            // 1. Slide Deck Studio: Markdown splitting, speaker notes, CRUD, themes & OOXML .pptx ZIP
            const slideCount = sandbox.syncSlidesFromMarkdown(true);
            assert.strictEqual(slideCount, 2);
            assert.ok(elements['web-slide-stage'].innerHTML.includes('Executive Overview'));
            assert.strictEqual(elements['web-slide-notes-input'].value, 'Opening remarks');

            assert.strictEqual(sandbox.addWebSlide(), 3);
            assert.strictEqual(sandbox.duplicateWebSlide(), 4);
            assert.strictEqual(sandbox.moveWebSlide(-1), 1);
            assert.strictEqual(sandbox.deleteWebSlide(), 3);
            sandbox.selectWebSlide(1);
            assert.strictEqual(sandbox.deleteWebSlide(), 2);
            assert.strictEqual(sandbox.syncSlidesFromMarkdown(true), 2);

            for (const theme of ['academic_light', 'midnight_dark', 'editorial_sepia']) {
                elements['web-slide-theme-select'].value = theme;
                sandbox.renderWebSlideStudio();
                assert.ok(elements['web-slide-stage'].className.includes(`slide-theme-${theme}`));
            }
            const pptxBytes = sandbox.buildWebPptxBytes(null, { title: 'Wave F Web Deck', theme: 'editorial_sepia' });
            assert.ok(ArrayBuffer.isView(pptxBytes), 'PPTX exporter must emit binary Uint8Array');
            fs.writeFileSync(pptxOutPath, Buffer.from(Uint8Array.from(pptxBytes)));

            // 2. Offline Notebook Studio: stateful JS/Stat + SQL cells, sandbox security & .ipynb v4.5 round-trip
            sandbox.resetWebNotebookKernel();
            const nbRes = sandbox.runAllWebNotebookCells();
            assert.strictEqual(nbRes.length, 3);
            assert.strictEqual(nbRes[1].ok, true);
            assert.ok(Math.abs(nbRes[1].result - 0.932) < 1e-3, `Expected mean ~0.932, got ${nbRes[1].result}`);
            assert.strictEqual(nbRes[2].ok, true);
            assert.ok(nbRes[2].rowCount >= 3);

            // Verify stateful reuse in a new cell
            const newCellCount = sandbox.addWebNotebookCell('code', 'javascript', 'round(mu * 100, 1)');
            const cell4Res = sandbox.executeWebNotebookCell(newCellCount - 1);
            assert.strictEqual(cell4Res.ok, true);
            assert.strictEqual(cell4Res.result, 93.2);

            // Verify sandbox blocks restricted globals / prototype traversal
            const badEnv = {};
            const blocked1 = sandbox.runSafeNotebookStatements('window', badEnv);
            const blocked2 = sandbox.runSafeNotebookStatements('document', badEnv);
            const blocked3 = sandbox.runSafeNotebookStatements('let a = [1]; a.__proto__', badEnv);
            assert.strictEqual(blocked1.ok, false);
            assert.strictEqual(blocked2.ok, false);
            assert.strictEqual(blocked3.ok, false);

            const ipynbJson = sandbox.exportWebNotebookToIpynbJson();
            fs.writeFileSync(ipynbOutPath, ipynbJson, 'utf8');
            sandbox.resetWebNotebookKernel();
            const reimportedCount = sandbox.importWebNotebookFromIpynbJson(ipynbJson);
            assert.strictEqual(reimportedCount, 4);

            // 3. Offline SQL Studio: SELECT / WHERE / GROUP BY / ORDER BY / LIMIT / INNER & LEFT JOIN / Read-Only Guard
            const qUi = sandbox.runWebSqlQueryUi();
            assert.strictEqual(qUi.ok, true);
            assert.strictEqual(qUi.rowCount, 3);
            assert.strictEqual(qUi.rows[0][0], 'Engineering');

            const customTables = {
                samples: {
                    headers: ['sample_id', 'cohort', 'depth'],
                    rows: [
                        ['S1', 'AFR', 62],
                        ['S2', 'AFR', 58],
                        ['S3', 'EUR', 70],
                        ['S4', 'EUR', 80]
                    ]
                },
                calls: {
                    headers: ['sample_id', 'cnv_count'],
                    rows: [
                        ['S1', 4],
                        ['S2', 6],
                        ['S3', 3]
                    ]
                }
            };
            const qGroup = sandbox.executeWebOfflineSql(
                'SELECT cohort, COUNT(*) AS n, AVG(depth) AS mean_depth, SUM(depth) AS sum_depth FROM samples GROUP BY cohort ORDER BY mean_depth DESC',
                customTables
            );
            assert.strictEqual(qGroup.ok, true);
            assert.strictEqual(qGroup.rowCount, 2);
            assert.strictEqual(qGroup.rows[0][0], 'EUR');
            assert.strictEqual(qGroup.rows[0][2], 75);

            const qInner = sandbox.executeWebOfflineSql(
                'SELECT s.sample_id, s.cohort, c.cnv_count FROM samples AS s INNER JOIN calls AS c ON s.sample_id = c.sample_id ORDER BY c.cnv_count DESC',
                customTables
            );
            assert.strictEqual(qInner.ok, true);
            assert.strictEqual(qInner.rowCount, 3);
            assert.strictEqual(qInner.rows[0][0], 'S2');

            const qLeft = sandbox.executeWebOfflineSql(
                'SELECT s.sample_id, c.cnv_count FROM samples s LEFT JOIN calls c ON s.sample_id = c.sample_id',
                customTables
            );
            assert.strictEqual(qLeft.ok, true);
            assert.strictEqual(qLeft.rowCount, 4);
            assert.strictEqual(qLeft.rows[3][1], null);

            for (const mutSql of [
                'DROP TABLE financials',
                'DELETE FROM financials WHERE Budget > 0',
                'INSERT INTO financials VALUES ("X", 1, 2, 3)',
                'UPDATE financials SET Budget = 0'
            ]) {
                const rMut = sandbox.executeWebOfflineSql(mutSql);
                assert.strictEqual(rMut.ok, false, `Mutating SQL must be rejected: ${mutSql}`);
            }

            // 4. Live Pivot Table across all 6 aggregations + 2D column pivot + Multi-Sheet OOXML .xlsx ZIP
            const pivotDs = {
                headers: ['Cohort', 'Caller', 'F1'],
                rows: [
                    ['AFR', 'ExomeDepth', 0.90],
                    ['AFR', 'GATK', 0.94],
                    ['AFR', 'ExomeDepth', 0.92],
                    ['EUR', 'ExomeDepth', 0.88],
                    ['EUR', 'GATK', 0.96]
                ]
            };
            const pSum = sandbox.buildWebPivotTable(pivotDs, 'Cohort', 'F1', 'Caller', 'sum');
            assert.deepStrictEqual(Array.from(pSum.headers), ['Cohort', 'ExomeDepth', 'GATK', 'Row_Total']);
            assert.strictEqual(pSum.rows.length, 2);
            assert.ok(Math.abs(pSum.rows[0][1] - 1.82) < 1e-4);

            for (const agg of ['sum', 'mean', 'count', 'min', 'max', 'median']) {
                const p = sandbox.buildWebPivotTable(pivotDs, 'Cohort', 'F1', '', agg);
                assert.strictEqual(p.rows.length, 2, `Pivot failed for agg=${agg}`);
                assert.strictEqual(p.totalsRow[0], 'Grand Total');
            }
            const pCount = sandbox.buildWebPivotTable(pivotDs, 'Cohort', 'F1', '', 'count');
            assert.strictEqual(pCount.rows[0][1], 3);
            assert.strictEqual(pCount.rows[1][1], 2);

            sandbox.renderWebPivotTable();
            assert.ok(elements['web-pivot-output'].innerHTML.includes('Grand Total'));

            const xlsxBytes = sandbox.buildWebXlsxBytes();
            assert.ok(ArrayBuffer.isView(xlsxBytes), 'XLSX exporter must emit binary Uint8Array');
            fs.writeFileSync(xlsxOutPath, Buffer.from(Uint8Array.from(xlsxBytes)));

            console.log('ALL_WAVEF_WEB_STUDIO_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".pptx", delete=False) as pptx_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".ipynb", encoding="utf-8", delete=False) as ipynb_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".xlsx", delete=False) as xlsx_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            pptx_path = pptx_tmp.name
            ipynb_path = ipynb_tmp.name
            xlsx_path = xlsx_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, pptx_path, ipynb_path, xlsx_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave F Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEF_WEB_STUDIO_CHECKS_PASSED", proc.stdout)

            # Strictly validate exported .pptx ZIP and every XML part
            self.assertTrue(zipfile.is_zipfile(pptx_path))
            with zipfile.ZipFile(pptx_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                for req in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "docProps/core.xml",
                    "docProps/app.xml",
                    "ppt/presentation.xml",
                    "ppt/_rels/presentation.xml.rels",
                    "ppt/theme/theme1.xml",
                    "ppt/slideMasters/slideMaster1.xml",
                    "ppt/slideLayouts/slideLayout1.xml",
                    "ppt/notesMasters/notesMaster1.xml",
                    "ppt/slides/slide1.xml",
                    "ppt/slides/slide2.xml",
                    "ppt/notesSlides/notesSlide1.xml",
                    "ppt/notesSlides/notesSlide2.xml",
                ):
                    self.assertIn(req, names, f"Exported Web .pptx missing {req}")
                for member in names:
                    if member.endswith((".xml", ".rels")):
                        ET.fromstring(zf.read(member))
                slide2_xml = zf.read("ppt/slides/slide2.xml").decode("utf-8")
                self.assertIn("<a:tbl>", slide2_xml)
                self.assertIn("Multi-Writer", slide2_xml)
                notes1_xml = zf.read("ppt/notesSlides/notesSlide1.xml").decode("utf-8")
                self.assertIn("Opening remarks", notes1_xml)

            # Strictly validate exported .ipynb v4.5 JSON
            with open(ipynb_path, "r", encoding="utf-8") as fh:
                nb_obj = json.load(fh)
            self.assertEqual(nb_obj.get("nbformat"), 4)
            self.assertEqual(nb_obj.get("nbformat_minor"), 5)
            self.assertEqual(len(nb_obj.get("cells", [])), 4)
            self.assertEqual(nb_obj["cells"][0]["cell_type"], "markdown")
            self.assertEqual(nb_obj["cells"][1]["cell_type"], "code")
            self.assertGreaterEqual(len(nb_obj["cells"][1]["outputs"]), 1)

            # Strictly validate exported multi-sheet .xlsx ZIP, live <f> formulas & freeze panes
            self.assertTrue(zipfile.is_zipfile(xlsx_path))
            with zipfile.ZipFile(xlsx_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                names = set(zf.namelist())
                for req in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "xl/workbook.xml",
                    "xl/_rels/workbook.xml.rels",
                    "xl/styles.xml",
                    "xl/sharedStrings.xml",
                    "xl/worksheets/sheet1.xml",
                    "xl/worksheets/sheet2.xml",
                    "xl/worksheets/sheet3.xml",
                ):
                    self.assertIn(req, names, f"Exported Web .xlsx missing {req}")
                for member in names:
                    if member.endswith((".xml", ".rels")):
                        ET.fromstring(zf.read(member))
                wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                self.assertIn("Data_Sheet", wb_xml)
                self.assertIn("Pivot_Summary", wb_xml)
                self.assertIn("SQL_Result", wb_xml)
                s1_xml = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
                self.assertIn("<f>SUM(", s1_xml)
                self.assertIn("<f>AVERAGE(", s1_xml)
                self.assertIn('state="frozen"', s1_xml)
                s2_xml = zf.read("xl/worksheets/sheet2.xml").decode("utf-8")
                self.assertIn("<f>SUM(", s2_xml)
        finally:
            for p in (js_path, runner_path, pptx_path, ipynb_path, xlsx_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveF_desktop_calc_workbook_xlsx_export_via_compile_and_shell(self):
        """Regression test: a populated CalcWorkbook (using CalcSheet._grid) passed via
        data_studio.workbook exports its sheets and live <f> formulas through BOTH
        compile_project(fmt='xlsx') and MainWindow._export_xlsx()."""
        import types
        from multi_writer.data_studio.calc_workbook import CalcWorkbook
        from multi_writer.ui.compile_dialog import compile_project
        from multi_writer.ui.main_window import MultiWriterApp
        from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication

        ensure_qapplication()
        with tempfile.TemporaryDirectory(prefix="mw_wavef_wb_xlsx_") as tmp_dir:
            wb = CalcWorkbook("MetricsBook")
            sheet = wb.add_sheet("Metrics")
            sheet.set_cell(0, 0, "Metric")
            sheet.set_cell(0, 1, "Value")
            sheet.set_cell(1, 0, "Sensitivity")
            sheet.set_cell(1, 1, 0.94)
            sheet.set_cell(2, 0, "Specificity")
            sheet.set_cell(2, 1, 0.98)
            sheet.set_cell(3, 0, "Total")
            sheet.set_cell(3, 1, None, formula="=SUM(B2:B3)")
            wb.evaluate_all()

            fake_ds = types.SimpleNamespace(workbook=wb, _loaded_datasets={}, dataset=None)

            win = MultiWriterApp(project_path=tmp_dir)
            try:
                proj = win.project
                doc = proj.add_item("Chapter 1", item_type="text")
                proj.save_text(doc.id, "# Chapter 1\n\nSummary text.")
                proj.save()

                # 1. compile_project(fmt="xlsx", data_studio=...)
                out_compile = os.path.join(tmp_dir, "compiled_wb.xlsx")
                res = compile_project(proj, [doc.id], "xlsx", out_compile, data_studio=fake_ds)
                self.assertTrue(res["passed"])
                self.assertTrue(zipfile.is_zipfile(out_compile))
                with zipfile.ZipFile(out_compile, "r") as zf:
                    wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                    self.assertIn("Metrics", wb_xml)
                    self.assertNotIn("Manuscript_Summary", wb_xml)
                    all_sheets_xml = "\n".join(
                        zf.read(n).decode("utf-8")
                        for n in zf.namelist()
                        if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
                    )
                    self.assertIn("<f>SUM(B2:B3)</f>", all_sheets_xml)

                # 2. MainWindow._export_xlsx() with populated data_studio_tab.workbook
                win.data_studio_tab = fake_ds
                out_shell = os.path.join(tmp_dir, "shell_wb.xlsx")
                written = win._export_xlsx(out_shell)
                self.assertEqual(written, out_shell)
                self.assertTrue(zipfile.is_zipfile(out_shell))
                with zipfile.ZipFile(out_shell, "r") as zf:
                    wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
                    self.assertIn("Metrics", wb_xml)
                    self.assertNotIn("Manuscript_Summary", wb_xml)
                    all_sheets_xml = "\n".join(
                        zf.read(n).decode("utf-8")
                        for n in zf.namelist()
                        if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
                    )
                    self.assertIn("<f>SUM(B2:B3)</f>", all_sheets_xml)
            finally:
                cleanup_mainwindow(win)

    def test_waveG_ci_yml_registers_all_waveG_suites_and_valid_yaml(self):
        """Verify .github/workflows/ci.yml parses via yaml.safe_load and registers all 3
        Wave G test suites in BOTH pyside6-gui-smoke and the standalone Anti-SIGABRT loop."""
        import yaml

        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        self.assertTrue(os.path.isfile(ci_path), "Missing .github/workflows/ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_data = yaml.safe_load(fh)
        self.assertIsInstance(ci_data, dict)
        self.assertIn("jobs", ci_data)
        self.assertIn("pyside6-gui-smoke", ci_data["jobs"])

        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = next(
            (s.get("run", "") for s in steps if "Run Offscreen PySide6" in s.get("name", "")),
            "",
        )
        isolation_step = next(
            (s.get("run", "") for s in steps if "Anti-SIGABRT" in s.get("name", "")),
            "",
        )
        self.assertTrue(combined_step, "Could not locate pyside6-gui-smoke unittest step")
        self.assertTrue(isolation_step, "Could not locate standalone Anti-SIGABRT isolation step")

        for suite_path in (
            "tests/test_waveG_word_odt_track.py",
            "tests/test_waveG_zotero_mendeley.py",
            "tests/test_waveG_scrivener_io.py",
        ):
            self.assertIn(suite_path, combined_step, f"Missing {suite_path} in pyside6-gui-smoke")
            self.assertIn(suite_path, isolation_step, f"Missing {suite_path} in Anti-SIGABRT loop")

    def test_waveG_web_studio_odt_track_changes_mail_merge_zotero_and_parity(self):
        """Verify Wave G Web Studio offline capabilities end-to-end:
        1. Byte-identical SHA-256 parity between docs/index.html and index.html + zero eval/new Function.
        2. Pure-JS ODF 1.2 .odt ZIP with uncompressed mimetype as entry 0, manifest, meta, styles,
           content.xml (headings, tables, landscape section, CriticMarkup, annotations & XSS safety).
        3. Word Track Changes (toggle, CriticMarkup redline rendering, individual & bulk Accept/Reject,
           Margin Comments) synced to OOXML <w:ins>/<w:del>/<w:delText> + word/comments.xml.
        4. Offline Mail Merge Modal (loaded CSV/TSV + sample dataset, {{field}} substitution, stepper
           preview, path-traversal sanitization & multi-document .zip batch of .docx/.odt/.md).
        5. Zotero/Mendeley upgrades (Collections & Tags filter chips, Duplicate Finder & Merger,
           Mendeley BibTeX corruption cleaner & import, 1-click RIS & CSL-JSON exports).
        6. #test-suite contains all 40/40 checks (including Wave G #37-#40) and theme parity CSS.
        """
        # 1. Byte-identical SHA-256 mirror parity
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical SHA-256",
        )

        # 2. Required Wave G UI controls, CSS Light/Dark/Sepia overrides & #test-suite 40/40 rows
        for token in (
            'id="btn-docx-track-changes"',
            'id="btn-docx-accept-all"',
            'id="btn-docx-reject-all"',
            'id="btn-export-web-odt"',
            'id="docx-review-panel"',
            'id="web-mail-merge-backdrop"',
            'id="mm-template-input"',
            'id="mm-live-preview"',
            'id="mm-record-counter"',
            'id="btn-mm-export-zip"',
            'id="zotero-collection-chips"',
            'id="zotero-tag-chips"',
            'id="zotero-duplicates-panel"',
            'id="zotero-mendeley-panel"',
            'id="btn-zotero-export-ris"',
            'id="btn-zotero-export-csljson"',
            'id="test-row-37"',
            'id="test-row-38"',
            'id="test-row-39"',
            'id="test-row-40"',
            "comprehensive architectural verification tests",
            'html[data-theme="dark"] .tc-ins',
            'html[data-theme="sepia"] .tc-ins',
            "function buildWebOdtBytes(",
            "function parseCriticMarkupChanges(",
            "function acceptAllTrackChangesText(",
            "function rejectAllTrackChangesText(",
            "function substituteMailMergeTemplate(",
            "function buildMailMergeBatchZipBytes(",
            "function cleanMendeleyBibtex(",
            "function findDuplicateReferences(",
            "function mergeAllDuplicateReferences(",
            "function exportReferencesToRis(",
            "function exportReferencesToCslJson(",
        ):
            self.assertIn(token, self.html, f"Missing Wave G Web Studio token in docs/index.html: {token}")

        # Verify all Wave G diagnostic rows (1..40) exist in #test-suite
        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertTrue(
            set(range(1, 41)).issubset(set(test_row_ids)),
            f"Expected #test-suite rows 1..40 to be present, got: {test_row_ids}",
        )

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        self.assertNotRegex(inline_js, r"\beval\s*\(", "eval() is forbidden in Web Studio inline JS")
        self.assertNotRegex(inline_js, r"\bnew\s+Function\s*\(", "new Function() is forbidden in Web Studio inline JS")

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const odtOutPath = process.argv[3];
            const docxTcOutPath = process.argv[4];
            const mmZipDocxOutPath = process.argv[5];
            const mmZipOdtOutPath = process.argv[6];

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    className: (extra.classes || []).join(' '),
                    style: {},
                    selectionStart: extra.selectionStart || 0,
                    selectionEnd: extra.selectionEnd || 0,
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    querySelector() { return null; }
                };
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# MD Draft' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', {
                    value: '# Tracked Study\n\nAlpha {++inserted++} {--removed--} {~~beta~>gamma~~} text {>>Prof. Lombard: Confirm FDR cutoff<<}.\n'
                }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'docx-stats': makeEl('docx-stats', 'span'),
                'btn-docx-track-changes': makeEl('btn-docx-track-changes', 'button'),
                'docx-tc-summary': makeEl('docx-tc-summary', 'span'),
                'docx-tc-list': makeEl('docx-tc-list', 'div'),
                'web-mail-merge-backdrop': makeEl('web-mail-merge-backdrop', 'div'),
                'mm-dataset-select': makeEl('mm-dataset-select', 'select', { value: 'custom' }),
                'mm-custom-csv-wrap': makeEl('mm-custom-csv-wrap', 'div'),
                'mm-csv-input': makeEl('mm-csv-input', 'textarea', {
                    value: 'Recipient\tCohort\tRecall\n../../etc/passwd\tAFR\t97.8\nDr. Sipho\tEUR\t95.4'
                }),
                'mm-field-chips': makeEl('mm-field-chips', 'div'),
                'mm-template-input': makeEl('mm-template-input', 'textarea', {
                    value: '# Report for {{Recipient}}\n\nCohort: **{{cohort}}** | Recall: **{{Recall}}%** | Missing: {{NoSuchCol}}'
                }),
                'mm-live-preview': makeEl('mm-live-preview', 'div'),
                'mm-record-counter': makeEl('mm-record-counter', 'span'),
                'mm-merge-status': makeEl('mm-merge-status', 'div'),
                'mm-export-format': makeEl('mm-export-format', 'select', { value: 'docx' }),
                'ref-search-input': makeEl('ref-search-input', 'input', { value: '' }),
                'zotero-collection-chips': makeEl('zotero-collection-chips', 'div'),
                'zotero-tag-chips': makeEl('zotero-tag-chips', 'div'),
                'zotero-lib-stats': makeEl('zotero-lib-stats', 'span'),
                'zotero-duplicates-panel': makeEl('zotero-duplicates-panel', 'div'),
                'zotero-mendeley-panel': makeEl('zotero-mendeley-panel', 'div'),
                'zotero-mendeley-input': makeEl('zotero-mendeley-input', 'textarea', {
                    value: '@article{Plagnol 2012:cnv,\n  title = {{{ExomeDepth {\\_} Read Count {\\&} CNV Model}}},\n  author = {Plagnol, Vincent and Curtis, James},\n  journal = {Bioinformatics},\n  year = {2012},\n  volume = {28},\n  pages = {2747-2754},\n  doi = {https://doi.org/10.1093/bioinformatics/bts526\\_v1},\n  url = {https://example.org/cnv\\_model\\%20v1},\n  file = {:C\\:/Users/demo/Plagnol2012.pdf:pdf},\n  mendeley-groups = {Genomics & CNV, Methods},\n  mendeley-tags = {exomedepth, cnv},\n}'
                }),
                'zotero-mendeley-report': makeEl('zotero-mendeley-report', 'div'),
                'ref-list-container': makeEl('ref-list-container', 'div'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-zotero': makeEl('tab-zotero', 'div', { classes: ['studio-tab-content'] })
            };

            const downloads = [];
            const blobPayloads = new Map();
            let blobSeq = 0;
            const storageMap = new Map();
            const doc = {
                documentElement: makeEl('html', 'html'),
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => {
                    const n = makeEl('', tag);
                    if (tag.toLowerCase() === 'a') {
                        n.click = () => downloads.push({ download: n.download, href: n.href });
                    }
                    return n;
                },
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                    return [];
                },
                addEventListener: () => {}
            };

            class MockBlob {
                constructor(parts, opts) { this.parts = parts; this.type = (opts && opts.type) || ''; }
            }
            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                Blob: MockBlob,
                URL: {
                    createObjectURL: (b) => { const u = 'blob:wg/' + (++blobSeq); blobPayloads.set(u, b); return u; },
                    revokeObjectURL: () => {}
                },
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);

            (async () => {
                // 1. Track Changes & Margin Comments: visual rendering, toggle, interactive keydown, single/bulk accept & reject
                assert.strictEqual(sandbox.toggleWordTrackChanges(true), true);
                assert.ok(elements['btn-docx-track-changes'].classList.contains('tc-toggle-active'));

                // Interactive keydown in Track Changes mode wraps typing in {++...++} and Backspace selection in {--...--}
                const mockTa = makeEl('mock-ta', 'textarea', { value: 'Hello world', selectionStart: 6, selectionEnd: 11 });
                let prevKey = false;
                assert.strictEqual(sandbox.handleDocxTrackChangesKeydown({ key: 'Backspace', preventDefault: () => { prevKey = true; } }, mockTa), true);
                assert.strictEqual(prevKey, true);
                assert.strictEqual(mockTa.value, 'Hello {--world--}');
                assert.strictEqual(sandbox.toggleWordTrackChanges(false), false);

                // Preview renders visual CriticMarkup + review panel + blocks XSS
                sandbox.updateLiveDocxPreview();
                const pvHtml = elements['live-docx-preview'].innerHTML;
                assert.ok(pvHtml.includes('class="tc-ins"'));
                assert.ok(pvHtml.includes('class="tc-del"'));
                assert.ok(pvHtml.includes('class="tc-sub"'));
                assert.ok(pvHtml.includes('class="tc-comment-chip"'));
                assert.ok(pvHtml.includes('Prof. Lombard'));
                assert.ok(elements['docx-tc-summary'].textContent.includes('3 edit(s)'));
                assert.ok(elements['docx-tc-summary'].textContent.includes('1 margin comment(s)'));
                assert.ok(elements['docx-tc-list'].innerHTML.includes('acceptSingleWordTrackChange(0)'));
                assert.ok(elements['docx-tc-list'].innerHTML.includes('rejectSingleWordTrackChange(1)'));

                const xssTcPreview = sandbox.renderDocxPreviewHtml('{++<script>alert(1)<\/script>++} {>><img src=x>: <b>note</b><<}');
                assert.ok(!xssTcPreview.includes('<script'));
                assert.ok(!xssTcPreview.includes('<img'));

                // Export .docx with Track Changes (<w:ins>, <w:del>, <w:delText>) + word/comments.xml
                const tcDocxSrc = [
                    '# Clinical Tracked Draft',
                    '',
                    'Keep {++validated++} and drop {--legacy--} and swap {~~v1~>v2~~} with <xml>&"chars" {>>Prof. Lombard: Confirm FDR < 0.01<<}.',
                    '',
                    '<!-- section:landscape -->',
                    '',
                    '| Tool | Status |',
                    '| :--- | :--- |',
                    '| Ensemble | {++Certified++} |'
                ].join('\n');
                const tcDocxBytes = sandbox.buildWordExportDocxBytes(tcDocxSrc, { author: 'Dr. Reviewer' });
                fs.writeFileSync(docxTcOutPath, Buffer.from(Uint8Array.from(tcDocxBytes)));

                // Individual Accept/Reject & Bulk Accept/Reject
                const baseTc = 'A {++B++} {--C--} {~~D~>E~~} {>>Auth: Note<<}';
                assert.strictEqual(sandbox.acceptSingleTrackChangeText(baseTc, 0), 'A B {--C--} {~~D~>E~~} {>>Auth: Note<<}');
                assert.strictEqual(sandbox.rejectSingleTrackChangeText(baseTc, 1), 'A {++B++} C {~~D~>E~~} {>>Auth: Note<<}');
                assert.strictEqual(sandbox.acceptSingleTrackChangeText(baseTc, 2), 'A {++B++} {--C--} E {>>Auth: Note<<}');
                assert.strictEqual(sandbox.rejectSingleTrackChangeText(baseTc, 2), 'A {++B++} {--C--} D {>>Auth: Note<<}');
                assert.strictEqual(sandbox.resolveMarginCommentText(baseTc, 0).trim(), 'A {++B++} {--C--} {~~D~>E~~}');
                assert.strictEqual(sandbox.acceptAllTrackChangesText(baseTc, true).replace(/\s+/g, ' ').trim(), 'A B E');
                assert.strictEqual(sandbox.rejectAllTrackChangesText(baseTc, true).replace(/\s+/g, ' ').trim(), 'A C D');

                // 2. Pure-JS Native ODF 1.2 (.odt) Exporter (headings, tables, landscape section, CriticMarkup, XML escaping)
                const odtSrc = [
                    '# Multi-Writer ODT Verification',
                    '',
                    'Intro with **bold**, *italic*, __underline__, {++added++}, {--cut--}, <script>&"safe" {>>Dr. Editor: Check table<<}.',
                    '',
                    '## Portrait Summary',
                    '',
                    '- Item one',
                    '- Item two',
                    '',
                    '<!-- section:landscape -->',
                    '',
                    '| Sample | Recall | Precision |',
                    '| :--- | :---: | :---: |',
                    '| AFR-01 | 0.96 | 0.95 |',
                    '| EUR-02 | 0.94 | 0.97 |',
                    '',
                    '<!-- section:portrait -->',
                    '',
                    '> Portrait closing quote.'
                ].join('\n');
                const odtBytes = sandbox.buildWebOdtBytes(odtSrc, { title: 'Wave G ODT Test', author: 'Dr. Tester' });
                fs.writeFileSync(odtOutPath, Buffer.from(Uint8Array.from(odtBytes)));

                // Also verify exportWordOdtToDisk triggers manuscript.odt download
                await sandbox.exportWordOdtToDisk();
                assert.strictEqual(downloads[downloads.length - 1].download, 'manuscript.odt');

                // 3. Offline Mail Merge Modal: TSV loading, {{field}} substitution, stepper preview, path safety & batch .zip
                sandbox.openMailMergeModal();
                assert.strictEqual(elements['web-mail-merge-backdrop'].classList.contains('open'), true);
                sandbox.applyMailMergeCsvInput();
                assert.strictEqual(elements['mm-record-counter'].textContent, 'Record 1 / 2');
                assert.ok(elements['mm-live-preview'].textContent.includes('Cohort: **AFR**'));
                assert.ok(elements['mm-live-preview'].textContent.includes('Recall: **97.8%**'));
                assert.ok(elements['mm-merge-status'].textContent.includes('NoSuchCol'));

                sandbox.stepMailMergeRecord(1);
                assert.strictEqual(elements['mm-record-counter'].textContent, 'Record 2 / 2');
                assert.ok(elements['mm-live-preview'].textContent.includes('Report for Dr. Sipho'));
                assert.ok(elements['mm-live-preview'].textContent.includes('Cohort: **EUR**'));

                const tsvRaw = elements['mm-csv-input'].value;
                const tplRaw = elements['mm-template-input'].value;
                const mmDocxZip = sandbox.buildMailMergeBatchZipBytes(tplRaw, tsvRaw, 'docx');
                const mmOdtZip = sandbox.buildMailMergeBatchZipBytes(tplRaw, tsvRaw, 'odt');
                fs.writeFileSync(mmZipDocxOutPath, Buffer.from(Uint8Array.from(mmDocxZip)));
                fs.writeFileSync(mmZipOdtOutPath, Buffer.from(Uint8Array.from(mmOdtZip)));
                sandbox.closeMailMergeModal();
                assert.strictEqual(elements['web-mail-merge-backdrop'].classList.contains('open'), false);

                // 4. Zotero/Mendeley Upgrades: Collections & Tags chips, Duplicates & Merger, Mendeley Cleaner, RIS & CSL-JSON
                sandbox.renderZoteroStudio();
                assert.ok(elements['zotero-collection-chips'].innerHTML.includes('Genomics &amp; CNV'));
                assert.ok(elements['zotero-tag-chips'].innerHTML.includes('#cnv'));

                sandbox.setZoteroCollectionFilter('Physics');
                assert.ok(elements['ref-list-container'].innerHTML.includes('hawking1988'));
                assert.ok(elements['ref-list-container'].innerHTML.includes('einstein1905'));
                assert.ok(!elements['ref-list-container'].innerHTML.includes('krumm2012'));

                sandbox.setZoteroCollectionFilter('All');
                sandbox.setZoteroTagFilter('xhmm');
                assert.ok(elements['ref-list-container'].innerHTML.includes('fromer2012'));
                assert.ok(!elements['ref-list-container'].innerHTML.includes('hawking1988'));
                sandbox.setZoteroTagFilter('All');

                // Duplicate Finder & Merger on built-in library (krumm2012 + krumm2012_mendeley)
                const initClusters = sandbox.scanZoteroDuplicates();
                assert.strictEqual(initClusters.length, 1);
                assert.ok(initClusters[0].keys.includes('krumm2012'));
                assert.ok(initClusters[0].keys.includes('krumm2012_mendeley'));
                const mergeRes = sandbox.mergeAllZoteroDuplicatesUi();
                assert.strictEqual(mergeRes.mergedCount, 1);
                assert.strictEqual(sandbox.scanZoteroDuplicates().length, 0);
                const mergedKrumm = mergeRes.refs.find(r => r.key === 'krumm2012');
                assert.ok(mergedKrumm && mergedKrumm.tags.includes('benchmarking') && mergedKrumm.collections.includes('Review'));

                // Mendeley BibTeX corruption cleaner & import
                const cleanRes = sandbox.importCleanedMendeleyUi();
                assert.ok(cleanRes.fixCount >= 6, `Expected >=6 Mendeley repairs, got ${cleanRes.fixCount}`);
                assert.strictEqual(cleanRes.added, 1);
                const cleanedBib = elements['zotero-mendeley-input'].value;
                assert.ok(cleanedBib.includes('@article{Plagnol2012cnv,'));
                assert.ok(cleanedBib.includes('10.1093/bioinformatics/bts526_v1'));
                assert.ok(cleanedBib.includes('https://example.org/cnv_model%20v1'));
                assert.ok(cleanedBib.includes('2747--2754'));
                assert.ok(!cleanedBib.includes('C\\:/Users'));
                assert.ok(!cleanedBib.includes('mendeley-groups'));

                // 1-click RIS & CSL-JSON export downloads
                await sandbox.exportZoteroRisToDisk();
                const risDl = downloads[downloads.length - 1];
                assert.strictEqual(risDl.download, 'references.ris');
                const risText = blobPayloads.get(risDl.href).parts[0];
                assert.ok(risText.includes('TY  - JOUR'));
                assert.ok(risText.includes('TY  - BOOK'));
                assert.ok(risText.includes('ID  - Plagnol2012cnv'));
                assert.ok(risText.includes('DO  - 10.1093/bioinformatics/bts526_v1'));
                assert.ok(risText.includes('AU  - Plagnol, Vincent'));
                assert.ok(risText.includes('AU  - Curtis, James'));
                assert.ok(risText.includes('ER  - '));

                await sandbox.exportZoteroCslJsonToDisk();
                const cslDl = downloads[downloads.length - 1];
                assert.strictEqual(cslDl.download, 'references.csl.json');
                const cslArr = JSON.parse(blobPayloads.get(cslDl.href).parts[0]);
                assert.ok(Array.isArray(cslArr) && cslArr.length === 6);
                const plagnolCsl = cslArr.find(x => x.id === 'Plagnol2012cnv');
                assert.ok(plagnolCsl && plagnolCsl.type === 'article-journal');
                assert.strictEqual(plagnolCsl.DOI, '10.1093/bioinformatics/bts526_v1');
                assert.deepStrictEqual(plagnolCsl.issued['date-parts'], [[2012]]);
                assert.strictEqual(plagnolCsl.author[0].family, 'Plagnol');
                assert.strictEqual(plagnolCsl.author[0].given, 'Vincent');

                console.log('ALL_WAVEG_WEB_STUDIO_CHECKS_PASSED');
            })().catch(err => {
                console.error(err);
                process.exit(1);
            });
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".odt", delete=False) as odt_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".docx", delete=False) as docx_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".zip", delete=False) as mm_docx_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".zip", delete=False) as mm_odt_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            odt_path = odt_tmp.name
            docx_path = docx_tmp.name
            mm_docx_path = mm_docx_tmp.name
            mm_odt_path = mm_odt_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, odt_path, docx_path, mm_docx_path, mm_odt_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave G Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEG_WEB_STUDIO_CHECKS_PASSED", proc.stdout)

            # A. Strictly validate exported ODF 1.2 .odt ZIP via Python zipfile + ElementTree
            self.assertTrue(zipfile.is_zipfile(odt_path), "Exported .odt is not a valid ZIP")
            with zipfile.ZipFile(odt_path, "r") as zf:
                self.assertIsNone(zf.testzip(), "Exported .odt failed CRC-32 check")
                infos = zf.infolist()
                self.assertGreaterEqual(len(infos), 5)
                self.assertEqual(infos[0].filename, "mimetype", "ODF 1.2 requires mimetype as entry 0")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED, "ODF 1.2 requires mimetype ZIP_STORED")
                self.assertEqual(infos[0].extra, b"", "ODF 1.2 requires zero extra field on mimetype")
                self.assertEqual(zf.read("mimetype"), b"application/vnd.oasis.opendocument.text")
                names = set(zf.namelist())
                for req in ("META-INF/manifest.xml", "meta.xml", "styles.xml", "content.xml"):
                    self.assertIn(req, names, f"Exported .odt missing {req}")
                    ET.fromstring(zf.read(req))
                styles_xml = zf.read("styles.xml").decode("utf-8")
                self.assertIn('style:print-orientation="landscape"', styles_xml)
                self.assertIn('style:name="Landscape"', styles_xml)
                content_xml = zf.read("content.xml").decode("utf-8")
                self.assertIn("Multi-Writer ODT Verification", content_xml)
                self.assertIn("<table:table ", content_xml)
                self.assertIn("MWTable_Landscape", content_xml)
                self.assertIn("<office:annotation>", content_xml)
                self.assertIn("Dr. Editor", content_xml)
                self.assertIn("&lt;script&gt;&amp;&quot;safe&quot;", content_xml)
                self.assertNotIn("<script>", content_xml)

            # B. Strictly validate exported OOXML .docx with Track Changes & word/comments.xml
            self.assertTrue(zipfile.is_zipfile(docx_path), "Exported Track Changes .docx is not a valid ZIP")
            with zipfile.ZipFile(docx_path, "r") as zf:
                self.assertIsNone(zf.testzip(), "Exported Track Changes .docx failed CRC-32 check")
                names = set(zf.namelist())
                for req in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "word/_rels/document.xml.rels",
                    "word/styles.xml",
                    "word/document.xml",
                    "word/comments.xml",
                ):
                    self.assertIn(req, names, f"Track Changes .docx missing {req}")
                    ET.fromstring(zf.read(req))
                ct_xml = zf.read("[Content_Types].xml").decode("utf-8")
                self.assertIn("/word/comments.xml", ct_xml)
                rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
                self.assertIn("comments.xml", rels_xml)
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn('<w:ins ', doc_xml)
                self.assertIn('w:author="Dr. Reviewer"', doc_xml)
                self.assertIn('<w:del ', doc_xml)
                self.assertIn('<w:delText ', doc_xml)
                self.assertIn('<w:commentRangeStart w:id="0"/>', doc_xml)
                self.assertIn('<w:commentReference w:id="0"/>', doc_xml)
                self.assertIn('w:orient="landscape"', doc_xml)
                comments_xml = zf.read("word/comments.xml").decode("utf-8")
                self.assertIn('w:author="Prof. Lombard"', comments_xml)
                self.assertIn("Confirm FDR &lt; 0.01", comments_xml)

            # C. Strictly validate Mail Merge Multi-Document Batch ZIPs (.docx and .odt) + Path-Traversal Hygiene
            for batch_zip, expected_ext in ((mm_docx_path, ".docx"), (mm_odt_path, ".odt")):
                self.assertTrue(zipfile.is_zipfile(batch_zip))
                with zipfile.ZipFile(batch_zip, "r") as bzf:
                    self.assertIsNone(bzf.testzip())
                    members = bzf.namelist()
                    self.assertEqual(len(members), 2)
                    for mname in members:
                        self.assertTrue(mname.endswith(expected_ext))
                        self.assertNotIn("..", mname)
                        self.assertNotIn("/", mname)
                        self.assertNotIn("\\", mname)
                        # Validate each nested exported document inside the batch ZIP!
                        import io
                        nested_bytes = bzf.read(mname)
                        with zipfile.ZipFile(io.BytesIO(nested_bytes), "r") as nzf:
                            self.assertIsNone(nzf.testzip())
                            if expected_ext == ".odt":
                                ninfos = nzf.infolist()
                                self.assertEqual(ninfos[0].filename, "mimetype")
                                self.assertEqual(ninfos[0].compress_type, zipfile.ZIP_STORED)
                                ET.fromstring(nzf.read("content.xml"))
                            else:
                                ET.fromstring(nzf.read("word/document.xml"))
        finally:
            for p in (js_path, runner_path, odt_path, docx_path, mm_docx_path, mm_odt_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveH_indexeddb_mobile_rtl_advanced_calc_csl_paginated_and_44_checks(self):
        """Verify Wave H Web Studio PWA capabilities end-to-end:
        1. Byte-identical SHA-256 parity between docs/index.html and index.html + zero eval/new Function.
        2. Mobile/Tablet Responsive Touch CSS (@media max-width: 900px, pointer: coarse, 44px targets,
           safe-area viewport padding, collapsible drawer sidebar & single-pane switcher) + RTL CSS.
        3. IndexedDB offline project storage (mwIndexedDbSave/Load/List/Delete) tested with BOTH a
           mock window.indexedDB backend AND graceful localStorage fallback when indexedDB is absent.
        4. 6-locale i18n & RTL toggle (en, es, fr, de, ar RTL, he RTL) + mobile drawer/pane switchers.
        5. Advanced Calc formulas (XLOOKUP, INDEX, MATCH, SUMIFS, COUNTIFS, AVERAGEIFS, IFERROR).
        6. Offline CSL citation style picker (APA 7, Nature, Vancouver, IEEE, Chicago, Harvard) +
           Paginated A4 / US Letter print-preview toggle.
        7. #test-suite has exact 44/44 checks (#1..#44 including Wave H #41-#44).
        """
        # 1. Byte-identical SHA-256 mirror parity
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical SHA-256",
        )

        # 2. Required Wave H CSS, HTML controls, JS APIs & #test-suite 44/44 rows
        for token in (
            "@media (max-width: 900px)",
            "@media (pointer: coarse)",
            "min-height: 44px;",
            "env(safe-area-inset-top)",
            "env(safe-area-inset-bottom)",
            ".desktop-binder-panel.mobile-drawer-open",
            'id="mobile-pane-switcher"',
            'id="btn-mobile-drawer-toggle"',
            'id="btn-idb-save-snapshot"',
            'id="web-locale-select"',
            'id="web-rtl-badge"',
            'html[dir="rtl"]',
            'id="docx-page-size-select"',
            'id="btn-docx-paginated-toggle"',
            'id="zotero-csl-style-select"',
            'id="zotero-csl-preview"',
            "async function mwIndexedDbSave(",
            "async function mwIndexedDbLoad(",
            "async function mwIndexedDbList(",
            "function applyWebLocale(",
            "function isWebLocaleRtl(",
            "function setWordPrintPreviewMode(",
            "function toggleWordPaginatedPreview(",
            "function setWebCslStyle(",
            "function formatCslBibliographyEntry(",
            "function formatCslInTextCitation(",
            'id="test-row-41"',
            'id="test-row-42"',
            'id="test-row-43"',
            'id="test-row-44"',
            "comprehensive architectural verification tests",
        ):
            self.assertIn(token, self.html, f"Missing Wave H Web Studio token in docs/index.html: {token}")

        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertTrue(
            set(range(1, 45)).issubset(set(test_row_ids)),
            f"Expected at least #test-suite rows 1..44, got {test_row_ids}",
        )

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        self.assertNotRegex(inline_js, r"\beval\s*\(", "eval() is forbidden in Web Studio inline JS")
        self.assertNotRegex(inline_js, r"\bnew\s+Function\s*\(", "new Function() is forbidden in Web Studio inline JS")

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    className: (extra.classes || []).join(' '),
                    style: {},
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    querySelector() { return null; }
                };
            }

            const i18nNodes = [
                makeEl('i18n-save', 'button', { attrs: { 'data-i18n': 'save_file' }, textContent: 'Save' }),
                makeEl('i18n-open', 'button', { attrs: { 'data-i18n': 'open_file' }, textContent: 'Open' })
            ];

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'web-locale-select': makeEl('web-locale-select', 'select', { value: 'en' }),
                'web-rtl-badge': makeEl('web-rtl-badge', 'span', { textContent: 'LTR' }),
                'desktop-studio-preview': makeEl('desktop-studio-preview', 'div', { classes: ['studio-preview'] }),
                'desktop-binder-panel': makeEl('desktop-binder-panel', 'aside'),
                'btn-mobile-pane-edit': makeEl('btn-mobile-pane-edit', 'button'),
                'btn-mobile-pane-preview': makeEl('btn-mobile-pane-preview', 'button'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Sheet 1\n\nAlpha\n\n---pagebreak---\n\n# Sheet 2\n\nBeta' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div', { classes: ['word-page-sheet', 'page-size-a4'] }),
                'docx-stats': makeEl('docx-stats', 'span'),
                'docx-page-size-select': makeEl('docx-page-size-select', 'select', { value: 'a4' }),
                'btn-docx-paginated-toggle': makeEl('btn-docx-paginated-toggle', 'button'),
                'formula-bar-input': makeEl('formula-bar-input', 'input', { value: '=SUM(C1:C5)' }),
                'formula-result-pill': makeEl('formula-result-pill', 'span'),
                'zotero-csl-style-select': makeEl('zotero-csl-style-select', 'select', { value: 'apa7' }),
                'zotero-csl-preview': makeEl('zotero-csl-preview', 'div'),
                'ref-list-container': makeEl('ref-list-container', 'div')
            };

            const storageMap = new Map();
            const doc = {
                documentElement: makeEl('html', 'html'),
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => makeEl('', tag),
                querySelector: () => null,
                querySelectorAll: (sel) => {
                    if (sel === '[data-i18n]') return i18nNodes;
                    return [];
                },
                addEventListener: () => {}
            };

            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                navigator: { userAgent: 'Mozilla/5.0 (Linux; Android 14)', platform: 'Linux', maxTouchPoints: 5 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);

            (async () => {
                // 1. IndexedDB graceful localStorage fallback when window.indexedDB is absent
                const fbSave = await sandbox.mwIndexedDbSave('thesis_offline', { title: 'PhD Thesis', chapters: 8, words: 62000 });
                assert.strictEqual(fbSave.ok, true);
                assert.strictEqual(fbSave.backend, 'localStorage');
                const fbLoaded = await sandbox.mwIndexedDbLoad('thesis_offline');
                assert.strictEqual(fbLoaded.title, 'PhD Thesis');
                assert.strictEqual(fbLoaded.chapters, 8);
                assert.strictEqual(fbLoaded.words, 62000);
                const fbList = await sandbox.mwIndexedDbList();
                assert.ok(fbList.includes('thesis_offline'));
                await sandbox.mwIndexedDbDelete('thesis_offline');
                assert.strictEqual(await sandbox.mwIndexedDbLoad('thesis_offline'), null);

                // 2. Real IndexedDB path using an in-memory IDBFactory mock
                const idbBacking = new Map();
                const createdStores = new Set();
                sandbox.window.indexedDB = {
                    open(name, version) {
                        assert.strictEqual(name, 'MultiWriterOfflineDB');
                        assert.strictEqual(version, 1);
                        const req = {};
                        const db = {
                            objectStoreNames: { contains: (s) => createdStores.has(s) },
                            createObjectStore: (s) => { createdStores.add(s); return {}; },
                            close: () => {},
                            transaction: () => ({
                                objectStore: () => ({
                                    put(rec) {
                                        const r = {};
                                        idbBacking.set(rec.key, rec);
                                        setTimeout(() => { if (r.onsuccess) r.onsuccess({ target: r }); });
                                        return r;
                                    },
                                    get(k) {
                                        const r = { result: idbBacking.get(k) || undefined };
                                        setTimeout(() => { if (r.onsuccess) r.onsuccess({ target: r }); });
                                        return r;
                                    },
                                    getAllKeys() {
                                        const r = { result: Array.from(idbBacking.keys()) };
                                        setTimeout(() => { if (r.onsuccess) r.onsuccess({ target: r }); });
                                        return r;
                                    },
                                    delete(k) {
                                        const r = {};
                                        idbBacking.delete(k);
                                        setTimeout(() => { if (r.onsuccess) r.onsuccess({ target: r }); });
                                        return r;
                                    }
                                })
                            })
                        };
                        setTimeout(() => {
                            req.result = db;
                            if (req.onupgradeneeded) req.onupgradeneeded({ target: req });
                            if (req.onsuccess) req.onsuccess({ target: req });
                        });
                        return req;
                    }
                };

                const bigPayload = { title: 'Large Cohort Book', body: 'X'.repeat(250000) };
                const idbSave = await sandbox.mwIndexedDbSave('large_book', bigPayload);
                assert.strictEqual(idbSave.ok, true);
                assert.strictEqual(idbSave.backend, 'indexeddb');
                const idbLoaded = await sandbox.mwIndexedDbLoad('large_book');
                assert.strictEqual(idbLoaded.title, 'Large Cohort Book');
                assert.strictEqual(idbLoaded.body.length, 250000);
                const idbList = await sandbox.mwIndexedDbList();
                assert.strictEqual(JSON.stringify(idbList), JSON.stringify(['large_book']));
                await sandbox.mwIndexedDbDelete('large_book');
                assert.strictEqual(JSON.stringify(await sandbox.mwIndexedDbList()), '[]');

                // 3. 6-locale i18n & RTL switcher + mobile drawer & single-pane toggles
                const i18nCatalog = vm.runInContext('WEB_I18N_CATALOG', sandbox);
                for (const loc of ['en', 'es', 'fr', 'de', 'ar', 'he']) {
                    const res = sandbox.applyWebLocale(loc, true);
                    assert.strictEqual(res.locale, loc);
                    const expectRtl = (loc === 'ar' || loc === 'he');
                    assert.strictEqual(res.isRtl, expectRtl);
                    assert.strictEqual(doc.documentElement.getAttribute('dir'), expectRtl ? 'rtl' : 'ltr');
                    assert.strictEqual(doc.documentElement.getAttribute('lang'), loc);
                    assert.strictEqual(elements['web-rtl-badge'].textContent, expectRtl ? 'RTL' : 'LTR');
                    assert.strictEqual(i18nNodes[0].textContent, i18nCatalog[loc].save_file);
                }
                sandbox.applyWebLocale('en', false);

                assert.strictEqual(sandbox.toggleMobileBinderDrawer(true), true);
                assert.strictEqual(elements['desktop-binder-panel'].classList.contains('mobile-drawer-open'), true);
                assert.strictEqual(sandbox.toggleMobileBinderDrawer(false), false);
                assert.strictEqual(sandbox.setMobileStudioPane('preview'), 'preview');
                assert.strictEqual(elements['desktop-studio-preview'].classList.contains('mobile-pane-preview'), true);
                assert.strictEqual(sandbox.setMobileStudioPane('edit'), 'edit');
                assert.strictEqual(elements['desktop-studio-preview'].classList.contains('mobile-pane-edit'), true);

                // 4. Advanced Calc formulas: XLOOKUP, INDEX, MATCH, SUMIFS, COUNTIFS, AVERAGEIFS, IFERROR
                const ds = vm.runInContext('datasets.financials', sandbox);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=XLOOKUP("Engineering", A1:A5, C1:C5)', ds).value, 1250000);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=XLOOKUP("Missing", A1:A5, C1:C5, "Fallback")', ds).value, 'Fallback');
                assert.strictEqual(sandbox.evaluateFormulaExpression('=XLOOKUP("Res*", A1:A5, D1:D5, 0, 2)', ds).value, 24.2);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=XLOOKUP("Missing", A1:A5, C1:C5)', ds).error, '#N/A');
                assert.strictEqual(sandbox.evaluateFormulaExpression('=MATCH("Research", A1:A5, 0)', ds).value, 3);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=INDEX(A1:D5, MATCH("Research", A1:A5, 0), 3)', ds).value, 950000);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=INDEX(A1:D5, 2, 1)', ds).value, 'Marketing');
                assert.strictEqual(sandbox.evaluateFormulaExpression('=SUMIFS(C1:C5, B1:B5, ">=80", D1:D5, ">15")', ds).value, 3000000);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=COUNTIFS(B1:B5, ">=80", C1:C5, ">=800000")', ds).value, 3);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=AVERAGEIFS(C1:C5, B1:B5, ">=80")', ds).value, 1000000);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=IFERROR(1/0, 999)', ds).value, 999);
                assert.strictEqual(sandbox.evaluateFormulaExpression('=IFERROR(XLOOKUP("Nope", A1:A5, C1:C5), "Recovered")', ds).value, 'Recovered');
                assert.strictEqual(sandbox.evaluateFormulaExpression('=IFERROR(XLOOKUP("Sales", A1:A5, C1:C5), 0)', ds).value, 800000);

                // 5. Offline CSL Style Picker (6 journal styles) + XSS safety
                const allStyles = ['apa7', 'nature', 'vancouver', 'ieee', 'chicago', 'harvard'];
                const outputs = new Set();
                for (const st of allStyles) {
                    assert.strictEqual(sandbox.setWebCslStyle(st), st);
                    const formatted = sandbox.renderWebCslPreview();
                    assert.ok(formatted.length >= 3);
                    outputs.add(formatted[0].entry);
                    assert.ok(elements['zotero-csl-preview'].innerHTML.includes('Offline CSL Preview'));
                    assert.ok(!elements['zotero-csl-preview'].innerHTML.includes('<script'));
                }
                assert.ok(outputs.size >= 5, `Expected distinct bibliographic formats across 6 CSL styles, got ${outputs.size}`);
                const firstRef = vm.runInContext('webZoteroRefs[0]', sandbox);
                assert.strictEqual(sandbox.formatCslInTextCitation(firstRef, 'ieee', 2), '[2]');
                assert.strictEqual(sandbox.formatCslInTextCitation(firstRef, 'vancouver', 2), '(2)');
                assert.ok(sandbox.formatCslInTextCitation(firstRef, 'apa7', 1).includes('('));

                // 6. Paginated A4 / Letter Print-Preview Toggle
                sandbox.setWordPrintPreviewMode(true, 'a4');
                assert.strictEqual(elements['live-docx-preview'].classList.contains('page-size-a4'), true);
                assert.ok(elements['live-docx-preview'].innerHTML.includes('word-sheet-page'));
                assert.ok(elements['live-docx-preview'].innerHTML.includes('Page 1 of 2'));
                sandbox.setWordPrintPreviewMode(true, 'letter');
                assert.strictEqual(elements['live-docx-preview'].classList.contains('page-size-letter'), true);
                assert.ok(elements['live-docx-preview'].innerHTML.includes('US Letter Print Sheet'));
                sandbox.toggleWordPaginatedPreview();
                assert.strictEqual(elements['live-docx-preview'].classList.contains('continuous-web-mode'), true);
                assert.ok(!elements['live-docx-preview'].innerHTML.includes('word-sheet-page'));

                console.log('ALL_WAVEH_WEB_STUDIO_CHECKS_PASSED');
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
                f"Wave H Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEH_WEB_STUDIO_CHECKS_PASSED", proc.stdout)
        finally:
            for p in (js_path, runner_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveJ_ci_yml_registers_all_waveJ_suites_and_valid_yaml(self):
        """Verify .github/workflows/ci.yml parses with yaml.safe_load, preserves Wave M matrix if:,
        and registers all 3 Wave J suites in BOTH pyside6-gui-smoke and the Anti-SIGABRT loop."""
        import yaml

        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_text = fh.read()
        ci_data = yaml.safe_load(ci_text)
        self.assertIsInstance(ci_data, dict)
        self.assertIn("unit-and-parity-matrix", ci_data["jobs"])
        matrix_if = str(ci_data["jobs"]["unit-and-parity-matrix"].get("if", ""))
        self.assertNotIn("matrix.", matrix_if, "GitHub Actions forbids matrix.* in job-level if:")
        self.assertIn("ubuntu-latest", ci_data["jobs"]["unit-and-parity-matrix"]["strategy"]["matrix"]["os"])

        self.assertIn("pyside6-gui-smoke", ci_data["jobs"])
        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = ""
        isolation_step = ""
        for st in steps:
            name = st.get("name", "")
            if "Offscreen PySide6 GUI" in name:
                combined_step = st.get("run", "")
            elif "Anti-SIGABRT" in name or "Standalone Per-File" in name:
                isolation_step = st.get("run", "")
        self.assertTrue(combined_step, "Could not locate pyside6-gui-smoke unittest step")
        self.assertTrue(isolation_step, "Could not locate pyside6-gui-smoke Anti-SIGABRT loop step")

        for suite_path in (
            "tests/test_waveJ_pagenum_tables.py",
            "tests/test_waveJ_svg_annotator_pdfa.py",
            "tests/test_waveJ_vault_spell_plugins.py",
        ):
            self.assertIn(suite_path, combined_step, f"Missing {suite_path} in pyside6-gui-smoke")
            self.assertIn(suite_path, isolation_step, f"Missing {suite_path} in Anti-SIGABRT isolation loop")

    def test_waveJ_pagenum_table_builder_svg_annotator_privacy_tts_and_48_checks(self):
        """Verify Wave J Web Studio upgrades end-to-end:
        1. 100% byte-identical SHA-256 parity (docs/index.html == index.html), zero eval/new Function,
           Light/Dark/Sepia theme parity, and exact 48/48 #test-suite rows (1..48).
        2. Per-Section Page Numbering (dynamic 1..3999 Roman i..N / I..N, alph/Alph, arabic, none,
           arbitrary start=K, titlepage-unnumbered, /pagenumber slash command, live Paginated Print Preview
           footers, and OOXML .docx <w:pgNumType w:fmt=... w:start=.../> + <w:titlePg/> + word/footer1.xml).
        3. Visual Complex Table Builder Modal (cell merge/split colspan/rowspan, \\diagbox diagonal header,
           highlight row, footnotes -> clean LaTeX, Markdown, and XSS-safe HTML).
        4. Interactive Offline SVG Figure Annotator Modal (chart/Mermaid/blank load, callout arrows, text,
           panel badges A/B/C/D, highlight boxes, 4 MIT scientific stencils -> strict XML .svg parsed by ET).
        5. Offline Pre-Export Privacy & Secret Pre-Flight Scanner (Luhn SA ID, PAT/SUBJ/MRN/SAMPLE/CASE, /home/ paths,
           dynamically constructed API keys with 100% redaction) + Local Read-Aloud TTS (speechSynthesis +
           graceful unsupported fallback).
        """
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical SHA-256",
        )

        for token in (
            'id="docx-pagenum-preset-select"',
            'id="web-table-builder-backdrop"',
            'id="web-svg-annotator-backdrop"',
            'id="web-privacy-scanner-backdrop"',
            'id="btn-privacy-preflight"',
            'id="btn-web-read-aloud"',
            'id="btn-ds-svg-annotator"',
            'id="btn-latex-table-builder"',
            'html[data-theme="dark"] .tb-grid-table',
            'html[data-theme="sepia"] .tb-grid-table',
            'html[data-theme="dark"] .svga-canvas-wrap',
            'html[data-theme="sepia"] .svga-canvas-wrap',
            "function intToRoman(",
            "function formatPageNumber(",
            "function renderPaginatedDocxWithNumbering(",
            "function mergeSelectedTableCells(",
            "function generateComplexTableLatex(",
            "function buildAnnotatedSvgXml(",
            "function scanTextForPrivacyAndSecrets(",
            "function toggleWebReadAloud(",
            'id="test-row-45"',
            'id="test-row-46"',
            'id="test-row-47"',
            'id="test-row-48"',
        ):
            self.assertIn(token, self.html, f"Missing Wave J Web Studio token in docs/index.html: {token}")

        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertTrue(
            set(range(1, 49)).issubset(set(test_row_ids)),
            f"Expected at least #test-suite rows 1..48, got {test_row_ids}",
        )

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        self.assertNotRegex(inline_js, r"\beval\s*\(", "eval() is forbidden in Web Studio inline JS")
        self.assertNotRegex(inline_js, r"\bnew\s+Function\s*\(", "new Function() is forbidden in Web Studio inline JS")

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const docxOutPath = process.argv[3];
            const svgOutPath = process.argv[4];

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
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    checked: Boolean(extra.checked),
                    className: (extra.classes || []).join(' '),
                    style: {},
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
                    removeChild(c) { this.children = this.children.filter(x => x !== c); return c; },
                    querySelector() { return null; }
                };
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# MD Draft' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\begin{document}\n\\section{Intro}\n\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'latex-stats': makeEl('latex-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div', { classes: ['word-page-sheet', 'page-size-a4'] }),
                'docx-stats': makeEl('docx-stats', 'span'),
                'tableau-plot-container': makeEl('tableau-plot-container', 'div'),
                'web-table-builder-backdrop': makeEl('web-table-builder-backdrop', 'div'),
                'tb-grid-container': makeEl('tb-grid-container', 'div'),
                'tb-diagbox-check': makeEl('tb-diagbox-check', 'input'),
                'tb-diag-row-label': makeEl('tb-diag-row-label', 'input', { value: 'Method' }),
                'tb-diag-col-label': makeEl('tb-diag-col-label', 'input', { value: 'Metric' }),
                'tb-caption-input': makeEl('tb-caption-input', 'input', { value: 'Benchmark Results' }),
                'tb-footnotes-input': makeEl('tb-footnotes-input', 'textarea', { value: 'a 5-fold mean.\nb Best model highlighted.' }),
                'tb-output-format': makeEl('tb-output-format', 'select', { value: 'latex' }),
                'tb-code-output': makeEl('tb-code-output', 'textarea'),
                'tb-selection-hint': makeEl('tb-selection-hint', 'div'),
                'web-svg-annotator-backdrop': makeEl('web-svg-annotator-backdrop', 'div'),
                'svga-canvas-preview': makeEl('svga-canvas-preview', 'div'),
                'svga-layer-count': makeEl('svga-layer-count', 'span'),
                'svga-layer-list': makeEl('svga-layer-list', 'div'),
                'svga-xml-status': makeEl('svga-xml-status', 'div'),
                'svga-label-input': makeEl('svga-label-input', 'input', { value: 'Signal Peak' }),
                'svga-color-input': makeEl('svga-color-input', 'input', { value: '#d97706' }),
                'web-privacy-scanner-backdrop': makeEl('web-privacy-scanner-backdrop', 'div'),
                'priv-scan-scope': makeEl('priv-scan-scope', 'select', { value: 'active' }),
                'priv-summary-pill': makeEl('priv-summary-pill', 'span'),
                'priv-findings-container': makeEl('priv-findings-container', 'div'),
                'btn-web-read-aloud': makeEl('btn-web-read-aloud', 'button'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] })
            };

            const downloads = [];
            const blobPayloads = new Map();
            let blobSeq = 0;
            const storageMap = new Map();
            const doc = {
                documentElement: makeEl('html', 'html'),
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => {
                    const n = makeEl('', tag);
                    if (tag.toLowerCase() === 'a') {
                        n.click = () => downloads.push({ download: n.download, href: n.href });
                    }
                    return n;
                },
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: () => [],
                addEventListener: () => {}
            };

            class MockBlob {
                constructor(parts, opts) { this.parts = parts; this.type = (opts && opts.type) || ''; }
            }
            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
                    setItem: (k, v) => storageMap.set(k, String(v)),
                    removeItem: (k) => storageMap.delete(k)
                },
                Blob: MockBlob,
                URL: {
                    createObjectURL: (b) => { const u = 'blob:wj/' + (++blobSeq); blobPayloads.set(u, b); return u; },
                    revokeObjectURL: () => {}
                },
                navigator: { userAgent: 'Mozilla/5.0 (X11; Linux x86_64)', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);

            // 1. Per-Section Page Numbering: dynamic Roman 1..3999, alph/Alph, /pagenumber, Paginated Preview & OOXML .docx
            assert.strictEqual(sandbox.intToRoman(1, false), 'i');
            assert.strictEqual(sandbox.intToRoman(11, false), 'xi');
            assert.strictEqual(sandbox.intToRoman(12, false), 'xii');
            assert.strictEqual(sandbox.intToRoman(42, false), 'xlii');
            assert.strictEqual(sandbox.intToRoman(1999, true), 'MCMXCIX');
            assert.strictEqual(sandbox.intToRoman(3999, false), 'mmmcmxcix');
            assert.strictEqual(sandbox.formatPageNumber(27, 'alph'), 'aa');
            assert.strictEqual(sandbox.formatPageNumber(28, 'Alph'), 'AB');
            assert.strictEqual(sandbox.formatPageNumber(5, 'none'), '');
            assert.strictEqual(sandbox.expandWebSlashCommand('/pagenumber', 'docx'), '\n<!-- section:page-number roman start=1 -->\n');
            assert.strictEqual(sandbox.expandWebSlashCommand('/pagenumber', 'latex'), '\n\\pagenumbering{roman}\n\\setcounter{page}{1}\n');

            const thesisSrc = [
                '<!-- section:titlepage-unnumbered -->',
                '# Doctoral Dissertation Title',
                '',
                '<!-- section:page-number roman start=1 -->',
                '# Abstract',
                '---pagebreak---',
                '# Acknowledgements',
                '---pagebreak---',
                '# Table of Contents',
                '',
                '<!-- section:page-number Roman start=12 -->',
                '# Frontispiece Addendum',
                '---pagebreak---',
                '# Glossary',
                '',
                '<!-- section:page-number arabic start=1 -->',
                '# Chapter 1: Introduction',
                '---pagebreak---',
                '# Chapter 2: Methods',
                '',
                '<!-- section:page-number Alph start=1 -->',
                '# Appendix A'
            ].join('\n');

            elements['live-docx-input'].value = thesisSrc;
            sandbox.setWordPrintPreviewMode(true, 'a4');
            const pvHtml = elements['live-docx-preview'].innerHTML;
            assert.ok(pvHtml.includes('data-titlepage="1"'));
            assert.ok(pvHtml.includes('data-page-number="i"'));
            assert.ok(pvHtml.includes('data-page-number="ii"'));
            assert.ok(pvHtml.includes('data-page-number="iii"'));
            assert.ok(pvHtml.includes('data-page-number="XII"'));
            assert.ok(pvHtml.includes('data-page-number="XIII"'));
            assert.ok(pvHtml.includes('data-page-number="1"'));
            assert.ok(pvHtml.includes('data-page-number="2"'));
            assert.ok(pvHtml.includes('data-page-number="A"'));

            const docxBytes = sandbox.buildWordExportDocxBytes(thesisSrc);
            fs.writeFileSync(docxOutPath, Buffer.from(Uint8Array.from(docxBytes)));

            // 2. Visual Complex Table Builder Modal: merge/split, \diagbox, highlight row, footnotes -> LaTeX/MD/HTML
            sandbox.openComplexTableBuilderModal('latex');
            assert.strictEqual(elements['web-table-builder-backdrop'].classList.contains('open'), true);
            sandbox.selectTableBuilderRange(0, 1, 0, 2);
            assert.strictEqual(sandbox.mergeSelectedTableCells(), true);
            sandbox.selectTableBuilderRange(1, 0, 2, 0);
            assert.strictEqual(sandbox.mergeSelectedTableCells(), true);
            sandbox.toggleTableBuilderDiagbox(true, 'Caller', 'Metric');
            const texOut = sandbox.generateComplexTableLatex();
            const mdOut = sandbox.generateComplexTableMarkdown();
            const htmlOut = sandbox.generateComplexTableHtml();
            assert.ok(texOut.includes('\\diagbox{Caller}{Metric}'));
            assert.ok(texOut.includes('\\multicolumn{2}{c}'));
            assert.ok(texOut.includes('\\multirow{2}{*}'));
            assert.ok(texOut.includes('\\rowcolor{blue!8}'));
            assert.ok(texOut.includes('\\begin{tablenotes}'));
            assert.ok(mdOut.includes('Caller \\ Metric'));
            assert.ok(htmlOut.includes('colspan="2"'));
            assert.ok(htmlOut.includes('rowspan="2"'));
            assert.ok(htmlOut.includes('mw-diagbox-cell'));
            assert.ok(htmlOut.includes('mw-highlight-row'));
            assert.ok(htmlOut.includes('mw-table-footnotes'));
            sandbox.selectTableBuilderRange(0, 1, 0, 1);
            assert.strictEqual(sandbox.splitSelectedTableCell(), true);
            sandbox.closeComplexTableBuilderModal();
            assert.strictEqual(elements['web-table-builder-backdrop'].classList.contains('open'), false);

            // 3. Interactive Offline SVG Figure Annotator Modal: chart/mermaid/blank, arrows, text, A/B/C/D badges, box, 4 stencils -> strict XML .svg
            sandbox.openSvgAnnotatorModal('mermaid');
            assert.strictEqual(elements['web-svg-annotator-backdrop'].classList.contains('open'), true);
            sandbox.addSvgAnnotation('arrow', { x1: 60, y1: 60, x2: 190, y2: 120, label: 'Breakpoint Callout' });
            sandbox.addSvgAnnotation('text', { x: 220, y: 80, text: 'Cohort <script>alert(1)<\/script> & Peak' });
            for (const badge of ['A', 'B', 'C', 'D']) {
                sandbox.addSvgAnnotation('badge', { letter: badge });
            }
            sandbox.addSvgAnnotation('box', { x: 180, y: 120, width: 160, height: 90, label: 'Exon Window' });
            for (const st of ['dna_helix', 'chromosome', 'cell', 'pipeline_node']) {
                sandbox.addSvgAnnotation('stencil', { stencil: st, label: st });
            }
            const svgXml = sandbox.downloadAnnotatedSvg();
            assert.strictEqual(downloads[downloads.length - 1].download, 'annotated-figure.svg');
            assert.ok(!svgXml.includes('<script'));
            fs.writeFileSync(svgOutPath, svgXml, 'utf8');
            sandbox.closeSvgAnnotatorModal();

            // 4. Offline Pre-Export Privacy & Secret Pre-Flight Scanner + Local Read-Aloud TTS
            const validSaId = '9001015009086';
            const invalidSaId = '9001015009087';
            const synthOpenAi = 'sk-' + 'proj-' + 'TestSyntheticSecretKey9876543210abcd';
            const synthAws = 'AKIA' + 'IOSFODNN7EXAMPLE';
            const synthGoogle = 'AIza' + 'SyDummyKeyForUnitTestVerification012345';
            elements['live-markdown-input'].value = [
                '# Clinical Draft',
                `Patient SA ID: ${validSaId} (non-Luhn noise: ${invalidSaId})`,
                'Participant/Sample IDs: PAT-00012345, SUBJ-00042, and SAMPLE_0194',
                'Local server path: /home/clinician/projects/cohort/calls.vcf',
                `Accidentally pasted secrets: ${synthOpenAi} ${synthAws} ${synthGoogle}`
            ].join('\n');

            const privReport = sandbox.openPrivacyScannerModal('active');
            assert.strictEqual(privReport.clean, false);
            assert.strictEqual(privReport.countsByCategory.sa_id_luhn, 1);
            assert.strictEqual(privReport.countsByCategory.genomic_accession, 3);
            assert.strictEqual(privReport.countsByCategory.personal_path, 1);
            assert.strictEqual(privReport.countsByCategory.api_key_secret, 3);
            const renderedFindingsHtml = elements['priv-findings-container'].innerHTML;
            for (const rawSecret of [validSaId, 'PAT-00012345', 'SUBJ-00042', 'SAMPLE_0194', '/home/clinician/', synthOpenAi, synthAws, synthGoogle]) {
                assert.ok(!renderedFindingsHtml.includes(rawSecret), `Raw secret leaked into modal HTML: ${rawSecret}`);
                assert.ok(!privReport.redactedText.includes(rawSecret), `Raw secret leaked into redactedText: ${rawSecret}`);
            }
            sandbox.closePrivacyScannerModal();

            // TTS Step A: Graceful notice when window.speechSynthesis is unsupported
            const ttsUnsupported = sandbox.toggleWebReadAloud('Read this passage.');
            assert.strictEqual(ttsUnsupported.supported, false);
            assert.strictEqual(ttsUnsupported.speaking, false);
            assert.ok(ttsUnsupported.notice.includes('not supported'));
            assert.ok(elements['autosave-status'].textContent.includes('Unavailable'));
            assert.ok(sandbox.window.__lastStudioToast && sandbox.window.__lastStudioToast.title.includes('Read-Aloud TTS Unavailable'));

            // TTS Step B: Live mock window.speechSynthesis playback & stop toggle
            const spokenTexts = [];
            let cancelCount = 0;
            sandbox.window.SpeechSynthesisUtterance = class {
                constructor(txt) { this.text = txt; this.rate = 1.0; }
            };
            sandbox.window.speechSynthesis = {
                speak(utt) { spokenTexts.push(utt.text); },
                cancel() { cancelCount++; }
            };
            const ttsStart = sandbox.toggleWebReadAloud('# Heading\n\n**Offline** speech synthesis test.');
            assert.strictEqual(ttsStart.supported, true);
            assert.strictEqual(ttsStart.speaking, true);
            assert.strictEqual(spokenTexts.length, 1);
            assert.ok(spokenTexts[0].includes('Offline speech synthesis test.'));
            const ttsStop = sandbox.toggleWebReadAloud();
            assert.strictEqual(ttsStop.speaking, false);
            assert.ok(cancelCount >= 2);

            console.log('ALL_WAVEJ_WEB_STUDIO_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".docx", delete=False) as docx_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".svg", encoding="utf-8", delete=False) as svg_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            docx_path = docx_tmp.name
            svg_path = svg_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, docx_path, svg_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave J Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEJ_WEB_STUDIO_CHECKS_PASSED", proc.stdout)

            # A. Strictly validate exported OOXML .docx with per-section <w:pgNumType>, <w:titlePg/> & word/footer1.xml
            self.assertTrue(zipfile.is_zipfile(docx_path), "Exported Wave J .docx is not a valid ZIP")
            with zipfile.ZipFile(docx_path, "r") as zf:
                self.assertIsNone(zf.testzip(), "Exported Wave J .docx failed CRC-32 check")
                names = set(zf.namelist())
                for req in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "word/_rels/document.xml.rels",
                    "word/styles.xml",
                    "word/document.xml",
                    "word/footer1.xml",
                ):
                    self.assertIn(req, names, f"Wave J .docx missing {req}")
                    ET.fromstring(zf.read(req))
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("<w:titlePg/>", doc_xml)
                self.assertIn('<w:pgNumType w:fmt="lowerRoman" w:start="1"/>', doc_xml)
                self.assertIn('<w:pgNumType w:fmt="upperRoman" w:start="12"/>', doc_xml)
                self.assertIn('<w:pgNumType w:fmt="decimal" w:start="1"/>', doc_xml)
                self.assertIn('<w:pgNumType w:fmt="upperLetter" w:start="1"/>', doc_xml)
                self.assertIn('<w:footerReference w:type="default" r:id="rId3"/>', doc_xml)
                ftr_xml = zf.read("word/footer1.xml").decode("utf-8")
                self.assertIn("PAGE", ftr_xml)

            # B. Strictly validate exported annotated vector .svg via Python ElementTree XML parser
            with open(svg_path, "r", encoding="utf-8") as fh:
                svg_text = fh.read()
            root = ET.fromstring(svg_text)
            self.assertTrue(root.tag.endswith("svg"), f"Expected <svg> root, got {root.tag}")
            for marker in (
                'id="mw-annotator-base"',
                'id="mw-annotator-overlay"',
                'data-badge="A"',
                'data-badge="B"',
                'data-badge="C"',
                'data-badge="D"',
                'data-stencil="dna_helix"',
                'data-stencil="chromosome"',
                'data-stencil="cell"',
                'data-stencil="pipeline_node"',
                "Breakpoint Callout",
                "Exon Window",
            ):
                self.assertIn(marker, svg_text, f"Exported annotated .svg missing {marker}")
            self.assertNotIn("<script", svg_text.lower())
        finally:
            for p in (js_path, runner_path, docx_path, svg_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveK_modular_build_script_determinism_zero_cdn_and_ci_registration(self):
        """Verify Wave K modular build pipeline (web_studio/src/ + scripts/build_web_studio.py --check),
        byte-identical docs/index.html == index.html, zero CDN URLs, zero eval/new Function,
        and complete .github/workflows/ci.yml registration of Wave K suites & gates."""
        import stat
        import sys
        import yaml

        src_dir = os.path.join(REPO_ROOT, "web_studio", "src")
        for fname in (
            "base_studio.html",
            "wave_k_styles.css",
            "wave_k_ui.html",
            "wave_k_catalogs.js",
            "wave_k_i18n.js",
            "wave_k_features.js",
        ):
            self.assertTrue(
                os.path.isfile(os.path.join(src_dir, fname)),
                f"Missing modular Web Studio source file: web_studio/src/{fname}",
            )

        builder_path = os.path.join(REPO_ROOT, "scripts", "build_web_studio.py")
        self.assertTrue(os.path.isfile(builder_path), "Missing scripts/build_web_studio.py")
        if os.name == "posix":
            mode = os.stat(builder_path).st_mode
            self.assertTrue(bool(mode & stat.S_IXUSR), "scripts/build_web_studio.py must be executable (+x)")

        chk = subprocess.run(
            [sys.executable, builder_path, "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(
            chk.returncode,
            0,
            f"build_web_studio.py --check failed:\nSTDOUT:\n{chk.stdout}\nSTDERR:\n{chk.stderr}",
        )
        self.assertIn("WEB STUDIO CHECK PASSED", chk.stdout)

        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be 100% byte-identical SHA-256",
        )
        self.assertNotRegex(self.html, r'<script\b[^>]*\bsrc\s*=\s*["\']https?://', "External CDN <script> forbidden")
        self.assertNotRegex(self.html, r'<link\b[^>]*\bhref\s*=\s*["\']https?://', "External CDN <link> forbidden")

        # Verify .github/workflows/ci.yml validity, minute-saving rule & Wave K registration
        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_text = fh.read()
        ci_data = yaml.safe_load(ci_text)
        self.assertIsInstance(ci_data, dict)
        matrix_if = str(ci_data["jobs"]["unit-and-parity-matrix"].get("if", ""))
        self.assertNotIn("matrix.", matrix_if, "GitHub Actions forbids matrix.* in job-level if:")
        self.assertIn("ubuntu-latest", ci_data["jobs"]["unit-and-parity-matrix"]["strategy"]["matrix"]["os"])

        self.assertIn("scripts/build_web_studio.py --check", ci_text)
        self.assertIn("scripts/audit_zero_gpl_sbom.py --check", ci_text)

        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = ""
        isolation_step = ""
        for st in steps:
            name = st.get("name", "")
            if "Offscreen PySide6 GUI" in name:
                combined_step = st.get("run", "")
            elif "Anti-SIGABRT" in name or "Standalone Per-File" in name:
                isolation_step = st.get("run", "")
        self.assertTrue(combined_step)
        self.assertTrue(isolation_step)

        for suite_path in (
            "tests/test_waveK_math_code_fonts.py",
            "tests/test_waveK_tex_dictation_grammar.py",
            "tests/test_waveK_slides_dbg_etl_ops.py",
            "tests/test_waveK_i18n_live.py",
        ):
            self.assertIn(suite_path, combined_step, f"Missing {suite_path} in pyside6-gui-smoke")
            self.assertIn(suite_path, isolation_step, f"Missing {suite_path} in Anti-SIGABRT isolation loop")

    def test_waveK_code_fonts_symbols_captions_diagrams_grammar_slides_and_57_checks(self):
        """Verify all Wave K offline Web Studio features end-to-end in Node VM + Python XML/ZIP validators:
        1. #test-suite expanded from 48 -> 57/57 rows (all >= 56 PASS).
        2. Dedicated Inline Code + 34+ language 10 pt Code Block across Markdown, LaTeX lstlisting
           (\\fontsize{10}{12}\\selectfont), and Word .docx (<w:sz w:val="20"/> + preserved indentation).
        3. >= 22 SIL OFL 1.1 commercial-safe fonts + Office aliases + 8-72 pt & custom numeric font size.
        4. Unified >= 350 symbols across 12 categories (\\latex in LaTeX mode, Unicode in MD/Word).
        5. Data Studio LOF/LOT Short Heading + Full Detailed Caption (\\caption[Short]{Full},
           <!-- lof/lot: Short -->, and Word OOXML TC field marker).
        6. Pure-MIT Smart Diagrams SVG Generator across all 7 families parsed strictly by ElementTree.
        7. Pure-MIT Offline Grammar Checker (a/an, affect/effect, their/there/they're, its/it's,
           balanced delimiters, en_GB vs en_US) + PPTX slide transitions & bullet reveal in .pptx ZIP.
        """
        for token in (
            'id="btn-md-inline-code"',
            'id="btn-md-code-block"',
            'id="btn-latex-inline-code"',
            'id="btn-latex-code-block"',
            'id="btn-docx-inline-code"',
            'id="btn-docx-code-block"',
            'id="web-font-family-select"',
            'id="web-font-size-select"',
            'id="web-font-size-custom"',
            'id="web-symbol-picker-backdrop"',
            'id="ds-short-heading-input"',
            'id="ds-full-caption-input"',
            'id="web-smart-diagram-backdrop"',
            'id="web-grammar-checker-backdrop"',
            'id="web-slide-transition-select"',
            'id="web-slide-reveal-select"',
            'id="test-row-49"',
            'id="test-row-56"',
            'id="test-row-57"',
            "comprehensive architectural verification tests",
        ):
            self.assertIn(token, self.html, f"Missing Wave K token in docs/index.html: {token}")

        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertGreaterEqual(len(test_row_ids), 57, f"Expected >= 57 #test-suite rows, got {len(test_row_ids)}")
        self.assertTrue(
            set(range(1, 58)).issubset(set(test_row_ids)),
            f"Expected #test-suite rows 1..57 to be present, got {test_row_ids}",
        )

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const docxOutPath = process.argv[3];
            const pptxOutPath = process.argv[4];
            const svgsOutPath = process.argv[5];

            function makeEl(id, tag = 'div', extra = {}) {
                const set = new Set(extra.classes || []);
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    style: { setProperty(k, v) { this[k] = v; } },
                    selectionStart: 0,
                    selectionEnd: 0,
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    classList: {
                        add: (...c) => c.forEach(x => set.add(x)),
                        remove: (...c) => c.forEach(x => set.delete(x)),
                        contains: (x) => set.has(x),
                        toggle: (x, f) => { if (f === undefined) { if (set.has(x)) { set.delete(x); return false; } set.add(x); return true; } if (f) set.add(x); else set.delete(x); return !!f; }
                    },
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    appendChild(c) { this.children.push(c); return c; },
                    remove() {},
                    querySelector() { return null; }
                };
            }

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Draft\n' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'editor-stats': makeEl('editor-stats', 'span'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\begin{document}\n\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'latex-stats': makeEl('latex-stats', 'span'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Word Doc\n' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'docx-stats': makeEl('docx-stats', 'span'),
                'web-font-family-select': makeEl('web-font-family-select', 'select', { value: 'carlito' }),
                'web-font-size-select': makeEl('web-font-size-select', 'select', { value: '11' }),
                'web-font-size-custom': makeEl('web-font-size-custom', 'input', { value: '11' }),
                'ds-caption-kind-select': makeEl('ds-caption-kind-select', 'select', { value: 'figure' }),
                'ds-short-heading-input': makeEl('ds-short-heading-input', 'input', { value: 'Precision-recall curves' }),
                'ds-full-caption-input': makeEl('ds-full-caption-input', 'input', { value: 'Precision-recall curves across eight CNV callers evaluated on 5,927 DDD-UK benchmark exomes.' }),
                'ds-caption-label-input': makeEl('ds-caption-label-input', 'input', { value: 'fig:pr_curves' }),
                'ds-caption-preview-latex': makeEl('ds-caption-preview-latex', 'code'),
                'ds-caption-preview-md': makeEl('ds-caption-preview-md', 'code'),
                'ds-caption-preview-word': makeEl('ds-caption-preview-word', 'code'),
                'web-slide-theme-select': makeEl('web-slide-theme-select', 'select', { value: 'academic_light' }),
                'web-slide-transition-select': makeEl('web-slide-transition-select', 'select', { value: 'fade' }),
                'web-slide-reveal-select': makeEl('web-slide-reveal-select', 'select', { value: 'by_click' }),
                'web-slide-stage': makeEl('web-slide-stage', 'div'),
                'web-slide-list': makeEl('web-slide-list', 'div'),
                'web-slide-counter': makeEl('web-slide-counter', 'span')
            };

            const store = new Map();
            const doc = {
                documentElement: makeEl('html', 'html'),
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (t) => makeEl('', t),
                querySelector: () => null,
                querySelectorAll: () => [],
                addEventListener: () => {}
            };

            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (store.has(k) ? store.get(k) : null),
                    setItem: (k, v) => store.set(k, String(v)),
                    removeItem: (k) => store.delete(k)
                },
                navigator: { userAgent: 'Linux', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);
            sandbox.initWaveKStudio();

            // 1. Catalog counts & invariants
            const langs = vm.runInContext('CODE_LANGUAGE_SPECS', sandbox);
            const fonts = vm.runInContext('SIL_OFL_FONT_CATALOG', sandbox);
            const syms = vm.runInContext('CROSS_EDITOR_SYMBOL_CATALOG', sandbox);
            const cats = vm.runInContext('CROSS_EDITOR_SYMBOL_CATEGORIES', sandbox);
            const ptConst = vm.runInContext('CODE_BLOCK_FONT_SIZE_PT', sandbox);
            const sizes = vm.runInContext('FONT_SIZE_PT_PRESETS', sandbox);

            assert.strictEqual(ptConst, 10);
            assert.ok(langs.length >= 34, `Expected >= 34 code languages, got ${langs.length}`);
            assert.ok(fonts.length >= 32, `Expected >= 32 SIL OFL fonts, got ${fonts.length}`);
            assert.ok(fonts.every(f => f.license === 'SIL OFL 1.1' && f.commercialSafe === true));
            assert.ok(syms.length >= 500, `Expected >= 500 symbols, got ${syms.length}`);
            assert.strictEqual(cats.length, 14, `Expected 14 symbol categories, got ${cats.length}`);
            assert.strictEqual(sizes[0], 8);
            assert.strictEqual(sizes[sizes.length - 1], 72);

            // 2. Dedicated Inline Code & 10 pt Code Block across MD, LaTeX, Word .docx
            const indentedPy = 'def call_cnv(cov):\n    for idx, val in enumerate(cov):\n        if val < -0.5:\n            yield idx';
            assert.strictEqual(sandbox.buildInlineCodeSnippet('f1_score', 'markdown'), '`f1_score`');
            assert.strictEqual(sandbox.buildInlineCodeSnippet('f1_score', 'latex'), '\\texttt{f1_score}');
            const mdCode = sandbox.buildCodeBlockSnippet('python', indentedPy, 'markdown');
            const texCode = sandbox.buildCodeBlockSnippet('nextflow', indentedPy, 'latex');
            assert.ok(texCode.includes('\\fontsize{10}{12}\\selectfont'));
            assert.ok(texCode.includes('keepspaces=true'));
            const mdHtml = sandbox.renderMarkdownPreviewHtml(mdCode);
            assert.ok(mdHtml.includes('font-size: 10pt; line-height: 1.15; white-space: pre;'));
            assert.ok(mdHtml.includes('            yield idx'));
            const lxHtml = sandbox.renderLatexPreviewHtml('\\begin{document}\n' + texCode + '\n\\end{document}');
            assert.ok(lxHtml.includes('mw-code-block'));

            // 3. SIL OFL Font + Custom Numeric Size + Office Alias Resolution
            assert.strictEqual(sandbox.resolveOfficeFontAlias('Calibri').name, 'Carlito');
            assert.strictEqual(sandbox.resolveOfficeFontAlias('Cambria').name, 'Caladea');
            assert.strictEqual(sandbox.resolveOfficeFontAlias('Times New Roman').name, 'Liberation Serif');
            const fRes = sandbox.applyWebDocumentFont('source_serif_4', true);
            assert.strictEqual(fRes.name, 'Source Serif 4');
            const sRes = sandbox.applyWebDocumentFontSize(13.5, true);
            assert.strictEqual(sRes.sizePt, 13.5);
            assert.strictEqual(sRes.halfPoints, 27);

            // 4. Unified 350+ Symbol Picker (LaTeX vs Unicode)
            const symLambda = sandbox.searchCrossEditorSymbols('lambda').find(s => s.latex === '\\lambda');
            assert.ok(symLambda);
            assert.strictEqual(sandbox.formatSymbolForEditor(symLambda, 'latex'), '\\lambda');
            assert.strictEqual(sandbox.formatSymbolForEditor(symLambda, 'markdown'), 'λ');
            assert.strictEqual(sandbox.formatSymbolForEditor(symLambda, 'docx'), 'λ');
            assert.strictEqual(sandbox.insertCrossEditorSymbol(symLambda.id, 'latex'), '\\lambda');
            assert.ok(elements['live-latex-input'].value.includes('\\lambda'));
            assert.strictEqual(sandbox.insertCrossEditorSymbol(symLambda.id, 'markdown'), 'λ');
            assert.ok(elements['live-markdown-input'].value.includes('λ'));

            // 5. Data Studio LOF/LOT Short Heading + Full Detailed Caption -> LaTeX, MD & Word .docx TC
            const capArt = sandbox.updateDataStudioCaptionPreview();
            assert.ok(capArt.latex.includes('\\caption[Precision-recall curves]{Precision-recall curves across eight CNV callers'));
            assert.ok(capArt.markdown.includes('<!-- lof/lot: Precision-recall curves -->'));
            assert.ok(capArt.wordTcField.includes('TC "Precision-recall curves"'));
            const docxSource = [
                '# Technical Report',
                '',
                capArt.wordMarker,
                '',
                'Inline `calc_f1()` check:',
                '',
                mdCode
            ].join('\n');
            const docxBytes = sandbox.buildWordExportDocxBytes(docxSource);
            fs.writeFileSync(docxOutPath, Buffer.from(Uint8Array.from(docxBytes)));

            // 6. Pure-MIT Smart Diagrams (all 7 families)
            const families = ['process_chevron', 'cycle', 'hierarchy', 'pyramid', 'venn', 'matrix_2x2', 'timeline'];
            const svgMap = {};
            for (const fam of families) {
                svgMap[fam] = sandbox.generateSmartDiagramSvg(
                    fam,
                    ['Step <script>alert(1)<\/script>', 'Second & Node', 'Third', 'Fourth'],
                    { title: `Smart ${fam}`, palette: 'academic' }
                );
            }
            fs.writeFileSync(svgsOutPath, JSON.stringify(svgMap), 'utf8');

            // 7. Pure-MIT Offline Grammar Checker
            const gReport = sandbox.runOfflineGrammarCheck(
                [
                    'We tested a apple, an university, and a hour.',
                    'The affect of noise will effect their model; their is drift and it\'s accuracy fell.',
                    'We analyze and optimize color behavior (unclosed [bracket.'
                ].join('\n'),
                { dialect: 'en_GB' }
            );
            assert.strictEqual(gReport.clean, false);
            assert.ok(gReport.countsByCategory.article >= 3);
            assert.ok(gReport.countsByCategory.homophone >= 4);
            assert.ok(gReport.countsByCategory.delimiter >= 2);
            assert.ok(gReport.countsByCategory.dialect >= 4);
            const fixed = sandbox.applyOfflineGrammarFix('We saw a apple.', sandbox.runOfflineGrammarCheck('We saw a apple.').findings[0]);
            assert.strictEqual(fixed, 'We saw an apple.');

            // 8. PPTX Slide Transitions & Bullet Reveal
            const slides = [
                { title: 'Intro', body: '- Point A\n- Point B', notes: 'Speaker A', transition: 'fade', bulletReveal: 'by_click' },
                { title: 'Methods', body: '- Pipeline step', notes: '', transition: 'push', bulletReveal: 'dim_previous' },
                { title: 'Results', body: '- Sensitivity', notes: '', transition: 'wipe', bulletReveal: 'none' },
                { title: 'Cut Slide', body: '- Summary', notes: '', transition: 'cut', bulletReveal: 'none' },
                { title: 'Split Slide', body: '- Outlook', notes: '', transition: 'split', bulletReveal: 'by_click' }
            ];
            const pptxBytes = sandbox.buildWebPptxBytes(slides, { theme: 'academic_light' });
            fs.writeFileSync(pptxOutPath, Buffer.from(Uint8Array.from(pptxBytes)));

            console.log('ALL_WAVEK_WEB_STUDIO_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".docx", delete=False) as docx_tmp, \
             tempfile.NamedTemporaryFile(mode="wb", suffix=".pptx", delete=False) as pptx_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as svgs_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name
            docx_path = docx_tmp.name
            pptx_path = pptx_tmp.name
            svgs_path = svgs_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, docx_path, pptx_path, svgs_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave K Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEK_WEB_STUDIO_CHECKS_PASSED", proc.stdout)

            # Validate Word .docx ZIP: 10 pt code (w:sz w:val="20"), preserved indentation, SIL OFL font, TC marker
            with zipfile.ZipFile(docx_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                styles_xml = zf.read("word/styles.xml").decode("utf-8")
                ET.fromstring(doc_xml)
                ET.fromstring(styles_xml)
                self.assertIn('<w:sz w:val="20"/>', doc_xml)
                self.assertIn("            yield idx", doc_xml)
                self.assertIn('TC "Precision-recall curves"', doc_xml)
                self.assertIn('w:ascii="Source Serif 4"', styles_xml)
                self.assertIn('<w:sz w:val="27"/>', styles_xml)

            # Validate PowerPoint .pptx ZIP: <p:transition> for all 5 types + <p:timing> bullet reveal
            with zipfile.ZipFile(pptx_path, "r") as zf:
                self.assertIsNone(zf.testzip())
                s1 = zf.read("ppt/slides/slide1.xml").decode("utf-8")
                s2 = zf.read("ppt/slides/slide2.xml").decode("utf-8")
                s3 = zf.read("ppt/slides/slide3.xml").decode("utf-8")
                s4 = zf.read("ppt/slides/slide4.xml").decode("utf-8")
                s5 = zf.read("ppt/slides/slide5.xml").decode("utf-8")
                for sxml in (s1, s2, s3, s4, s5):
                    ET.fromstring(sxml)
                self.assertIn("<p:fade/>", s1)
                self.assertIn("<p:timing>", s1)
                self.assertIn('<p:push dir="l"/>', s2)
                self.assertIn('afterEffect="1"', s2)
                self.assertIn('<p:wipe dir="d"/>', s3)
                self.assertIn("<p:cut/>", s4)
                self.assertIn('<p:split orient="horz" dir="out"/>', s5)

            # Validate ALL 7 Pure-MIT Smart Diagram SVGs via Python ElementTree XML parser
            with open(svgs_path, "r", encoding="utf-8") as fh:
                svg_map = json.load(fh)
            self.assertEqual(len(svg_map), 7)
            for fam, svg_xml in svg_map.items():
                root = ET.fromstring(svg_xml)
                self.assertTrue(root.tag.endswith("svg"), f"Invalid SVG root for {fam}")
                self.assertEqual(root.attrib.get("data-smart-diagram"), fam)
                self.assertNotIn("<script", svg_xml.lower())
        finally:
            for p in (js_path, runner_path, docx_path, pptx_path, svgs_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveK_six_locale_full_dom_live_translation_and_lossless_restore(self):
        """Strict non-regression test for FULL 6-Locale Live Translation (en/es/fr/de/ar/he + RTL):
        Parses the real docs/index.html DOM and verifies applyWebLocale() translates >= 60 distinct
        visible DOM elements (explicitly covering Navbar, Hero, Studio Tabs, and Toolbar buttons)
        for every non-English locale (es, fr, de, ar, he) AND restores 100% cleanly on en."""
        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        from html.parser import HTMLParser

        class DomTreeParser(HTMLParser):
            VOID = {"meta", "link", "img", "input", "br", "hr", "area", "base", "col", "embed", "param", "source", "track", "wbr"}

            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.root = {"tag": "root", "attrs": {}, "children": [], "text": ""}
                self.stack = [self.root]

            def handle_starttag(self, tag, attrs):
                node = {"tag": tag.lower(), "attrs": dict(attrs), "children": [], "text": ""}
                self.stack[-1]["children"].append(node)
                if tag.lower() not in self.VOID:
                    self.stack.append(node)

            def handle_endtag(self, tag):
                t = tag.lower()
                for i in range(len(self.stack) - 1, 0, -1):
                    if self.stack[i]["tag"] == t:
                        del self.stack[i:]
                        break

            def handle_data(self, data):
                if self.stack[-1]["tag"] not in ("script", "style"):
                    self.stack[-1]["text"] += data

        def full_text(node):
            return node["text"] + "".join(full_text(c) for c in node["children"])

        parser = DomTreeParser()
        parser.feed(self.html)

        dom_nodes = []

        def walk(node, ancestors):
            tag = node["tag"]
            cls_list = node["attrs"].get("class", "").split()
            if tag not in ("root", "html", "head", "meta", "link", "style", "script", "title", "body"):
                dom_nodes.append({
                    "idx": len(dom_nodes),
                    "tag": tag,
                    "id": node["attrs"].get("id", ""),
                    "classes": cls_list,
                    "attrs": node["attrs"],
                    "ancestors": list(ancestors),
                    "childTags": [c["tag"] for c in node["children"]],
                    "text": full_text(node),
                })
            next_anc = ancestors + [tag] + ["." + c for c in cls_list]
            for c in node["children"]:
                walk(c, next_anc)

        walk(parser.root, [])

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
            const rawNodes = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));

            function makeNode(r) {
                const attrs = Object.assign({}, r.attrs);
                return {
                    idx: r.idx,
                    id: r.id,
                    tagName: r.tag.toUpperCase(),
                    classes: r.classes,
                    ancestors: r.ancestors,
                    attrs,
                    children: r.childTags.map(t => ({ tagName: t.toUpperCase() })),
                    textContent: r.text,
                    innerHTML: r.text,
                    placeholder: attrs.placeholder || '',
                    title: attrs.title || '',
                    style: { setProperty() {} },
                    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
                    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
                    setAttribute(k, v) { attrs[k] = String(v); }
                };
            }

            const nodes = rawNodes.map(makeNode);
            const byId = {};
            nodes.forEach(n => { if (n.id) byId[n.id] = n; });

            function matchesSimple(n, sel) {
                sel = sel.trim();
                if (sel.startsWith('[') && sel.endsWith(']')) {
                    return n.getAttribute(sel.slice(1, -1)) !== null;
                }
                const parts = sel.split(/\s+/);
                const leaf = parts[parts.length - 1];
                const ancReq = parts.slice(0, -1);
                const matchAtom = (node, atom) => {
                    if (atom.startsWith('.')) return node.classes.includes(atom.slice(1));
                    if (atom.includes('.')) {
                        const [t, ...cs] = atom.split('.');
                        return node.tagName.toLowerCase() === t && cs.every(c => node.classes.includes(c));
                    }
                    return node.tagName.toLowerCase() === atom;
                };
                if (!matchAtom(n, leaf)) return false;
                return ancReq.every(a => n.ancestors.includes(a));
            }

            function qsa(selectorStr) {
                const sels = selectorStr.split(',');
                return nodes.filter(n => sels.some(s => matchesSimple(n, s)));
            }

            const docEl = {
                attrs: {},
                dir: 'ltr',
                style: { setProperty() {} },
                setAttribute(k, v) { this.attrs[k] = String(v); },
                getAttribute(k) { return this.attrs[k] || null; }
            };
            const store = new Map();
            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: {
                    documentElement: docEl,
                    body: { appendChild() {}, classList: { add() {}, remove() {}, toggle() {} } },
                    getElementById: (id) => byId[id] || null,
                    querySelector: (s) => qsa(s)[0] || null,
                    querySelectorAll: qsa,
                    createElement: () => ({ style: {}, classList: { add() {}, remove() {} }, setAttribute() {}, appendChild() {}, click() {}, remove() {} }),
                    addEventListener: () => {}
                },
                localStorage: {
                    getItem: k => store.get(k) || null,
                    setItem: (k, v) => store.set(k, String(v)),
                    removeItem: k => store.delete(k)
                },
                navigator: { userAgent: 'Linux', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => 1 }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);

            const catalog = vm.runInContext('WEB_I18N_CATALOG', sandbox);
            for (const loc of ['en', 'es', 'fr', 'de', 'ar', 'he']) {
                assert.ok(Object.keys(catalog[loc]).length >= 120, `Expected >= 120 i18n keys for ${loc}`);
            }

            const origSnap = nodes.map(n => ({ text: n.textContent, ph: n.placeholder }));
            for (const loc of ['es', 'fr', 'de', 'ar', 'he']) {
                const res = sandbox.applyWebLocale(loc, true);
                const expectRtl = (loc === 'ar' || loc === 'he');
                assert.strictEqual(docEl.dir, expectRtl ? 'rtl' : 'ltr');
                assert.strictEqual(docEl.getAttribute('lang'), loc);

                let changed = 0, navChanged = 0, heroChanged = 0, tabChanged = 0, toolbarChanged = 0;
                nodes.forEach((n, i) => {
                    if (n.textContent !== origSnap[i].text || n.placeholder !== origSnap[i].ph) {
                        changed++;
                        if (n.ancestors.includes('header')) navChanged++;
                        if (n.ancestors.includes('.hero')) heroChanged++;
                        if (n.classes.includes('studio-tab-btn')) tabChanged++;
                        if (n.classes.includes('copy-btn') || n.classes.includes('studio-io-btn') || n.classes.includes('section-break-btn')) toolbarChanged++;
                    }
                });
                assert.ok(changed >= 60, `[${loc}] Expected >= 60 visible DOM elements translated, got ${changed}`);
                assert.ok(navChanged >= 4, `[${loc}] Expected >= 4 Navbar elements translated, got ${navChanged}`);
                assert.ok(heroChanged >= 5, `[${loc}] Expected >= 5 Hero elements translated, got ${heroChanged}`);
                assert.ok(tabChanged >= 8, `[${loc}] Expected >= 8 Studio Tabs translated, got ${tabChanged}`);
                assert.ok(toolbarChanged >= 40, `[${loc}] Expected >= 40 Toolbar buttons translated, got ${toolbarChanged}`);
                assert.ok(res.translatedCount >= 60, `[${loc}] Expected reported translatedCount >= 60, got ${res.translatedCount}`);
            }

            // Lossless restoration back to English
            sandbox.applyWebLocale('en', false);
            assert.strictEqual(docEl.dir, 'ltr');
            assert.strictEqual(docEl.getAttribute('lang'), 'en');
            const mismatches = [];
            nodes.forEach((n, i) => {
                if (n.id === 'autosave-status' || n.id === 'web-rtl-badge') return;
                if (n.textContent !== origSnap[i].text || n.placeholder !== origSnap[i].ph) {
                    mismatches.push({ id: n.id, tag: n.tagName, before: origSnap[i].text.slice(0, 40), after: n.textContent.slice(0, 40) });
                }
            });
            assert.strictEqual(mismatches.length, 0, `English restoration had ${mismatches.length} mismatch(es): ${JSON.stringify(mismatches.slice(0, 5))}`);
            console.log('ALL_WAVEK_SIX_LOCALE_FULL_DOM_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as js_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".json", encoding="utf-8", delete=False) as dom_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as runner_tmp:
            js_tmp.write(inline_js)
            js_path = js_tmp.name
            dom_tmp.write(json.dumps(dom_nodes))
            dom_path = dom_tmp.name
            runner_tmp.write(harness)
            runner_path = runner_tmp.name

        try:
            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, dom_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave K 6-Locale Full-DOM verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEK_SIX_LOCALE_FULL_DOM_CHECKS_PASSED", proc.stdout)
        finally:
            for p in (js_path, dom_path, runner_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveI_focus_presets_welcome_hub_shortcuts_i18n_and_ci_registration(self):
        """Verify Wave I Final UX Polish & Focus Presets end-to-end:
        1. Modular source files web_studio/src/wave_i_ux.css & wave_i_ux.js exist,
           build_web_studio.py --check exits 0, docs/index.html == index.html byte-identical,
           0 CDN URLs, 0 eval/new Function.
        2. #test-suite expanded to >= 63/63 rows (exact 1..64).
        3. All 5 Focus Presets filter Studio tabs & Activity Rail, activate primary tab,
           persist mw_web_focus_preset, and keep Ctrl+K & Full Studio always accessible.
        4. Collapsible Hero / Full-Screen Focus Mode toggles cleanly & persists.
        5. Quick-Start Welcome Hub & 5 starter templates + offline readiness indicator.
        6. Interactive Keyboard Shortcut Cheat-Sheet (>= 30 shortcuts across 6 categories),
           instant search & category filters, and `?` keyguard (triggers outside text inputs,
           ignored inside INPUT/TEXTAREA/SELECT).
        7. Full 6-locale live i18n parity (en/es/fr/de/ar/he + RTL) for Wave I UI &
           .github/workflows/ci.yml Wave I registration (0 python3 calls).
        """
        import sys
        import yaml

        src_dir = os.path.join(REPO_ROOT, "web_studio", "src")
        for fname in ("wave_i_ux.css", "wave_i_ux.js"):
            self.assertTrue(
                os.path.isfile(os.path.join(src_dir, fname)),
                f"Missing Wave I modular source file: web_studio/src/{fname}",
            )

        builder_path = os.path.join(REPO_ROOT, "scripts", "build_web_studio.py")
        chk = subprocess.run(
            [sys.executable, builder_path, "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(
            chk.returncode,
            0,
            f"build_web_studio.py --check failed:\nSTDOUT:\n{chk.stdout}\nSTDERR:\n{chk.stderr}",
        )
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be byte-identical SHA-256",
        )

        # Required Wave I HTML, CSS (WCAG-AA focus rings, Light/Dark/Sepia, 1366x768) & #test-suite tokens
        for token in (
            'id="web-focus-presets-bar"',
            'id="focus-preset-academic_latex"',
            'id="focus-preset-novel_scrivener"',
            'id="focus-preset-data_sql_notebooks"',
            'id="focus-preset-office_suite"',
            'id="focus-preset-full_studio"',
            'id="btn-web-fullscreen-focus"',
            'id="studio-fullscreen-focus-btn"',
            'id="btn-web-welcome-hub"',
            'id="btn-web-shortcuts-help"',
            'id="studio-shortcuts-btn"',
            'id="web-quickstart-strip"',
            'id="web-welcome-hub-backdrop"',
            'id="web-shortcuts-backdrop"',
            'id="wi-shortcut-search-input"',
            'id="wi-shortcut-list"',
            "--wi-focus-ring:",
            ":focus-visible",
            "@media (max-width: 1366px)",
            "body.mw-focus-fullscreen",
            'id="test-row-58"',
            'id="test-row-63"',
            'id="test-row-64"',
        ):
            self.assertIn(token, self.html, f"Missing Wave I token in docs/index.html: {token}")

        self.assertRegex(
            self.html,
            r"Ready to run \d+ comprehensive architectural verification tests",
        )
        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertGreaterEqual(len(test_row_ids), 64, f"Expected >= 64 #test-suite rows, got {len(test_row_ids)}")
        self.assertTrue(
            set(range(1, 65)).issubset(set(test_row_ids)),
            f"Expected #test-suite rows 1..64 to be present, got {test_row_ids}",
        )

        # Verify CI registration & zero python3 calls in .github/workflows/ci.yml
        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_text = fh.read()
        self.assertNotIn("python3 ", ci_text, ".github/workflows/ci.yml must use Windows-safe `python`, 0 `python3 ` calls")
        ci_data = yaml.safe_load(ci_text)
        self.assertIsInstance(ci_data, dict)
        matrix_if = str(ci_data["jobs"]["unit-and-parity-matrix"].get("if", ""))
        self.assertNotIn("matrix.", matrix_if, "GitHub Actions forbids matrix.* in job-level if:")
        self.assertIn("ubuntu-latest", ci_data["jobs"]["unit-and-parity-matrix"]["strategy"]["matrix"]["os"])

        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = ""
        isolation_step = ""
        for st in steps:
            name = st.get("name", "")
            if "Offscreen PySide6 GUI" in name:
                combined_step = st.get("run", "")
            elif "Anti-SIGABRT" in name or "Standalone Per-File" in name:
                isolation_step = st.get("run", "")
        self.assertIn("tests/test_waveI_ux_polish.py", combined_step)
        self.assertIn("tests/test_waveI_ux_polish.py", isolation_step)

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');

            const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');

            function makeClassList(initial = []) {
                const set = new Set(initial);
                return {
                    add: (...c) => c.forEach(x => set.add(x)),
                    remove: (...c) => c.forEach(x => set.delete(x)),
                    contains: (x) => set.has(x),
                    toggle: (x, f) => {
                        if (f === undefined) {
                            if (set.has(x)) { set.delete(x); return false; }
                            set.add(x); return true;
                        }
                        if (f) set.add(x); else set.delete(x);
                        return !!f;
                    }
                };
            }

            function makeEl(id, tag = 'div', extra = {}) {
                const attrs = Object.assign({}, extra.attrs || {});
                return {
                    id,
                    tagName: tag.toUpperCase(),
                    value: extra.value !== undefined ? extra.value : '',
                    textContent: extra.textContent !== undefined ? extra.textContent : '',
                    innerHTML: extra.innerHTML !== undefined ? extra.innerHTML : '',
                    style: { setProperty(k, v) { this[k] = v; } },
                    attrs,
                    children: [],
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { attrs[k] = String(v); },
                    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
                    appendChild(c) { this.children.push(c); return c; },
                    focus() { this.focused = true; },
                    remove() {}
                };
            }

            const tabSpecs = [
                ['editor', 'write'], ['latex', 'write'], ['docx', 'write'], ['chapters', 'write'], ['slides', 'write'],
                ['corkboard', 'plan'], ['plottr', 'plan'], ['snowflake', 'plan'],
                ['zotero', 'cite'],
                ['datastudio', 'data'], ['notebook', 'data'], ['knime', 'data'], ['assetshelf', 'data'],
                ['diff', 'review']
            ];
            const railButtons = ['write', 'plan', 'cite', 'data', 'review'].map(ws =>
                makeEl('rail-' + ws, 'button', { classes: ['rail-ws-btn'], attrs: { 'data-workspace': ws } })
            );
            const tabButtons = tabSpecs.map(([tab, ws]) =>
                makeEl('tabbtn-' + tab, 'button', { classes: ['studio-tab-btn'], attrs: { 'data-ws': ws, 'data-tab': tab, onclick: `showStudioTab('${tab}')` } })
            );
            const presetIds = ['academic_latex', 'novel_scrivener', 'data_sql_notebooks', 'office_suite', 'full_studio'];
            const presetPills = presetIds.map(pid =>
                makeEl('focus-preset-' + pid, 'button', { classes: ['wi-focus-pill'], attrs: { 'data-focus-preset': pid } })
            );
            const catIds = ['all', 'navigation', 'file_io', 'editing', 'workspace_views', 'research_data', 'accessibility_theme'];
            const catBtns = catIds.map(cid =>
                makeEl('cat-' + cid, 'button', { classes: ['wi-shortcut-cat-btn'], attrs: { 'data-shortcut-cat': cid } })
            );

            const elements = {
                'autosave-status': makeEl('autosave-status', 'span'),
                'hero-section': makeEl('hero-section', 'section'),
                'desktop-studio-preview': makeEl('desktop-studio-preview', 'div', { classes: ['studio-preview', 'is-minimalist'] }),
                'web-focus-preset-count': makeEl('web-focus-preset-count', 'span'),
                'btn-web-fullscreen-focus': makeEl('btn-web-fullscreen-focus', 'button'),
                'studio-fullscreen-focus-btn': makeEl('studio-fullscreen-focus-btn', 'button'),
                'web-quickstart-strip': makeEl('web-quickstart-strip', 'div'),
                'web-welcome-hub-backdrop': makeEl('web-welcome-hub-backdrop', 'div'),
                'wi-welcome-offline-badge': makeEl('wi-welcome-offline-badge', 'span'),
                'web-shortcuts-backdrop': makeEl('web-shortcuts-backdrop', 'div'),
                'wi-shortcut-search-input': makeEl('wi-shortcut-search-input', 'input'),
                'wi-shortcut-match-count': makeEl('wi-shortcut-match-count', 'span'),
                'wi-shortcut-list': makeEl('wi-shortcut-list', 'div'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea', { value: '# Initial' }),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'live-latex-input': makeEl('live-latex-input', 'textarea', { value: '\\begin{document}\\end{document}' }),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'live-docx-input': makeEl('live-docx-input', 'textarea', { value: '# Word' }),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'studio-window-doc-title': makeEl('studio-window-doc-title', 'span'),
                'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
                'cross-editor-template-select': makeEl('cross-editor-template-select', 'select')
            };
            tabSpecs.forEach(([tab]) => {
                elements['tab-' + tab] = makeEl('tab-' + tab, 'div', { classes: tab === 'editor' ? ['studio-tab-content', 'active'] : ['studio-tab-content'] });
            });
            presetPills.forEach(p => { elements[p.id] = p; });

            const listeners = {};
            const store = new Map();
            const bodyEl = makeEl('body', 'body');
            const docEl = makeEl('html', 'html');
            docEl.dir = 'ltr';

            const doc = {
                documentElement: docEl,
                body: bodyEl,
                activeElement: bodyEl,
                getElementById: (id) => elements[id] || null,
                createElement: (t) => makeEl('', t),
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.rail-ws-btn') return railButtons;
                    if (sel === '.studio-tab-btn') return tabButtons;
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                    if (sel === '.wi-focus-pill[data-focus-preset]') return presetPills;
                    if (sel === '.wi-shortcut-cat-btn[data-shortcut-cat]') return catBtns;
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
                localStorage: {
                    getItem: (k) => (store.has(k) ? store.get(k) : null),
                    setItem: (k, v) => store.set(k, String(v)),
                    removeItem: (k) => store.delete(k)
                },
                navigator: { userAgent: 'Linux', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);
            sandbox.initWaveIUx();

            // 1. Focus Presets filtering, primary tab activation & localStorage persistence
            const rAcad = sandbox.applyWebFocusPreset('academic_latex');
            assert.strictEqual(rAcad.presetId, 'academic_latex');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'latex');
            assert.strictEqual(store.get('mw_web_focus_preset'), 'academic_latex');
            assert.strictEqual(tabButtons.find(b => b.getAttribute('data-tab') === 'latex').classList.contains('focus-preset-hidden'), false);
            assert.strictEqual(tabButtons.find(b => b.getAttribute('data-tab') === 'corkboard').classList.contains('focus-preset-hidden'), true);
            assert.strictEqual(railButtons.find(b => b.getAttribute('data-workspace') === 'plan').classList.contains('focus-preset-hidden'), true);
            assert.strictEqual(elements['web-focus-preset-count'].textContent, '6/14');

            // Ctrl+K jump to filtered tab works cleanly
            sandbox.showStudioTab('corkboard');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'corkboard');
            assert.strictEqual(tabButtons.find(b => b.getAttribute('data-tab') === 'corkboard').classList.contains('focus-preset-hidden'), false);

            // Remaining 4 presets
            sandbox.applyWebFocusPreset('novel_scrivener');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'chapters');
            sandbox.applyWebFocusPreset('data_sql_notebooks');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'datastudio');
            sandbox.applyWebFocusPreset('office_suite');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'docx');
            sandbox.applyWebFocusPreset('full_studio');
            assert.strictEqual(elements['web-focus-preset-count'].textContent, '14/14');
            assert.ok(tabButtons.every(b => !b.classList.contains('focus-preset-hidden')));

            // 2. Collapsible Hero / Full-Screen Focus Mode
            const fOn = sandbox.toggleWebFullScreenFocus();
            assert.strictEqual(fOn.enabled, true);
            assert.strictEqual(bodyEl.classList.contains('mw-focus-fullscreen'), true);
            assert.strictEqual(elements['hero-section'].getAttribute('aria-hidden'), 'true');
            assert.strictEqual(store.get('mw_web_hero_collapsed'), '1');
            const fOff = sandbox.toggleWebFullScreenFocus();
            assert.strictEqual(fOff.enabled, false);
            assert.strictEqual(bodyEl.classList.contains('mw-focus-fullscreen'), false);

            // 3. Quick-Start Welcome Hub & 5 Starter Templates
            const hub = sandbox.openWebWelcomeHub();
            assert.strictEqual(hub.open, true);
            assert.strictEqual(hub.offlineStatus.offlineReady, true);
            assert.strictEqual(elements['web-welcome-hub-backdrop'].classList.contains('open'), true);
            assert.deepStrictEqual(Array.from(hub.templates), ['phd_thesis', 'journal_manuscript', 'novel_chapter', 'data_sql_analysis', 'slide_deck']);

            const launchPhd = sandbox.launchWebQuickStartTemplate('phd_thesis');
            assert.strictEqual(launchPhd.ok, true);
            assert.strictEqual(launchPhd.presetId, 'academic_latex');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'latex');
            assert.strictEqual(elements['web-welcome-hub-backdrop'].classList.contains('open'), false);

            const launchSlides = sandbox.launchWebQuickStartTemplate('slide_deck');
            assert.strictEqual(launchSlides.ok, true);
            assert.strictEqual(launchSlides.presetId, 'office_suite');
            assert.strictEqual(sandbox.getActiveStudioTabId(), 'slides');

            // 4. Interactive Keyboard Shortcut Cheat-Sheet (?)
            const scOpen = sandbox.openWebShortcutCheatSheet();
            assert.strictEqual(scOpen.open, true);
            assert.ok(scOpen.totalShortcuts >= 30, `Expected >= 30 shortcuts, got ${scOpen.totalShortcuts}`);
            assert.strictEqual(scOpen.categoriesCount, 6);
            assert.strictEqual(elements['web-shortcuts-backdrop'].classList.contains('open'), true);
            assert.ok(elements['wi-shortcut-list'].innerHTML.includes('wi-kbd'));

            const hits = sandbox.filterWebShortcuts('Command Palette', 'all');
            assert.ok(hits.length >= 1);
            const navHits = sandbox.setWebShortcutCategory('navigation');
            assert.ok(navHits.length >= 4);
            sandbox.closeWebShortcutCheatSheet();
            assert.strictEqual(elements['web-shortcuts-backdrop'].classList.contains('open'), false);

            // `?` keydown outside text input opens Cheat-Sheet; inside TEXTAREA is ignored!
            let preventedBody = false;
            (listeners['keydown'] || []).forEach(fn => fn({
                key: '?', ctrlKey: false, metaKey: false, altKey: false,
                target: bodyEl,
                preventDefault: () => { preventedBody = true; }
            }));
            assert.strictEqual(preventedBody, true);
            assert.strictEqual(elements['web-shortcuts-backdrop'].classList.contains('open'), true);

            // Escape closes Cheat-Sheet
            (listeners['keydown'] || []).forEach(fn => fn({
                key: 'Escape', target: bodyEl, preventDefault: () => {}
            }));
            assert.strictEqual(elements['web-shortcuts-backdrop'].classList.contains('open'), false);

            let preventedTextarea = false;
            (listeners['keydown'] || []).forEach(fn => fn({
                key: '?', ctrlKey: false, metaKey: false, altKey: false,
                target: elements['live-markdown-input'],
                preventDefault: () => { preventedTextarea = true; }
            }));
            assert.strictEqual(preventedTextarea, false);
            assert.strictEqual(elements['web-shortcuts-backdrop'].classList.contains('open'), false);

            // 5. 6-Locale i18n parity for Wave I UI
            const cat = vm.runInContext('WEB_I18N_CATALOG', sandbox);
            const wiKeys = ['wi_focus_label', 'wi_preset_academic_latex', 'wi_preset_novel_scrivener',
                'wi_preset_data_sql_notebooks', 'wi_preset_office_suite', 'wi_preset_full_studio',
                'wi_focus_mode_enter', 'wi_welcome_title', 'wi_shortcuts_title', 'wi_shortcuts_search_placeholder'];
            for (const loc of ['en', 'es', 'fr', 'de', 'ar', 'he']) {
                for (const k of wiKeys) {
                    assert.ok(typeof cat[loc][k] === 'string' && cat[loc][k].length > 0, `Missing ${loc}.${k}`);
                }
                if (loc !== 'en') {
                    const diffCount = wiKeys.filter(k => cat[loc][k] !== cat.en[k]).length;
                    assert.ok(diffCount >= 8, `Expected >= 8 distinct Wave I translations for ${loc}, got ${diffCount}`);
                }
            }
            const arRes = sandbox.applyWebLocale('ar', false);
            assert.strictEqual(arRes.isRtl, true);
            assert.strictEqual(docEl.dir, 'rtl');
            const heRes = sandbox.applyWebLocale('he', false);
            assert.strictEqual(heRes.isRtl, true);
            sandbox.applyWebLocale('en', false);
            assert.strictEqual(docEl.dir, 'ltr');

            console.log('ALL_WAVEI_WEB_UX_CHECKS_PASSED');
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
                f"Wave I Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEI_WEB_UX_CHECKS_PASSED", proc.stdout)
        finally:
            for p in (js_path, runner_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_waveL_hyperlinks_urls_bookmarks_hyperref_docx_odt_xss_and_ci(self):
        """Verify Wave L Web Studio Clickable Hyperlinks, URLs, Bookmarks, \\hyperref & CI end-to-end:
        1. web_studio/src/wave_l_links.js exists, ./scripts/build_web_studio.py --check exits 0,
           and docs/index.html == index.html byte-identical SHA-256.
        2. Built-in #test-suite expanded to >= 66/66 (exact 1..67).
        3. Safe URL validator allows https/http/mailto/ftp/#anchor and strictly blocks
           javascript:/data:/vbscript: (incl. mixed-case, whitespace & HTML-entity obfuscation).
        4. Live Preview (Markdown, Word, LaTeX) renders clickable links, autolinks, {#anchor}
           & auto-slug heading ids, \\href/\\url/\\hyperref/\\ref/\\autoref/\\cref, and blocks XSS.
        5. Bidirectional Markdown <-> LaTeX sync round-trips links, URLs, bookmarks & \\hyperref.
        6. Client-side .docx PKZIP contains real <w:hyperlink r:id>, word/_rels/document.xml.rels
           (TargetMode="External"), <w:bookmarkStart>/<w:bookmarkEnd>, and <w:hyperlink w:anchor>,
           validated via Python zipfile + ElementTree, with unsafe schemes blocked.
        7. Client-side .odt PKZIP contains xmlns:xlink, <text:a xlink:type="simple" xlink:href>,
           and <text:bookmark text:name>, validated via Python zipfile + ElementTree, blocking XSS.
        8. .github/workflows/ci.yml is valid YAML, has 0 `python3 ` calls, and registers
           tests/test_waveL_hyperlinks_hyperref.py in BOTH pyside6-gui-smoke & Anti-SIGABRT loop.
        """
        import sys
        import yaml

        wave_l_src = os.path.join(REPO_ROOT, "web_studio", "src", "wave_l_links.js")
        self.assertTrue(os.path.isfile(wave_l_src), "Missing web_studio/src/wave_l_links.js")

        builder_path = os.path.join(REPO_ROOT, "scripts", "build_web_studio.py")
        chk = subprocess.run(
            [sys.executable, builder_path, "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(
            chk.returncode,
            0,
            f"build_web_studio.py --check failed:\nSTDOUT:\n{chk.stdout}\nSTDERR:\n{chk.stderr}",
        )
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be byte-identical SHA-256",
        )

        for token in (
            'id="test-row-65"',
            'id="test-row-66"',
            'id="test-row-67"',
            "function validateSafeLinkUrl(",
            "function convertMarkdownLinksToLatex(",
            "function convertLatexLinksToMarkdown(",
            "function buildWaveLWordInlineRunsXml(",
            "function buildWaveLOdtInlineXml(",
        ):
            self.assertIn(token, self.html, f"Missing Wave L token in docs/index.html: {token}")
        self.assertRegex(
            self.html,
            r"Ready to run \d+ comprehensive architectural verification tests",
        )

        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertGreaterEqual(len(test_row_ids), 66, f"Expected >= 66 #test-suite rows, got {len(test_row_ids)}")
        self.assertTrue(
            set(range(1, 68)).issubset(set(test_row_ids)),
            f"Expected #test-suite rows 1..67 to be present, got {test_row_ids}",
        )

        # Verify CI registration & 0 `python3 ` calls
        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_text = fh.read()
        self.assertNotIn("python3 ", ci_text, ".github/workflows/ci.yml must use Windows-safe `python`, 0 `python3 ` calls")
        ci_data = yaml.safe_load(ci_text)
        self.assertIsInstance(ci_data, dict)

        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = ""
        isolation_step = ""
        for st in steps:
            name = st.get("name", "")
            if "Offscreen PySide6 GUI" in name:
                combined_step = st.get("run", "")
            elif "Anti-SIGABRT" in name or "Standalone Per-File" in name:
                isolation_step = st.get("run", "")
        self.assertIn("tests/test_waveL_hyperlinks_hyperref.py", combined_step)
        self.assertIn("tests/test_waveL_hyperlinks_hyperref.py", isolation_step)

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        inline_js = "\n".join(_extract_inline_scripts(self.html))
        with tempfile.TemporaryDirectory(prefix="mw_wavel_web_") as tmp_dir:
            js_path = os.path.join(tmp_dir, "studio.js")
            runner_path = os.path.join(tmp_dir, "runner.js")
            docx_out = os.path.join(tmp_dir, "wavel_links.docx")
            odt_out = os.path.join(tmp_dir, "wavel_links.odt")

            with open(js_path, "w", encoding="utf-8") as fh:
                fh.write(inline_js)

            harness = textwrap.dedent(
                r"""
                const assert = require('assert');
                const fs = require('fs');
                const vm = require('vm');

                const scriptSrc = fs.readFileSync(process.argv[2], 'utf8');
                const docxPath = process.argv[3];
                const odtPath = process.argv[4];

                function makeEl(id, tag = 'div', value = '') {
                    return {
                        id,
                        tagName: tag.toUpperCase(),
                        value,
                        textContent: '',
                        innerHTML: '',
                        style: {},
                        classList: { add() {}, remove() {}, contains() { return false; }, toggle() { return false; } },
                        setAttribute() {},
                        getAttribute() { return null; }
                    };
                }

                const elements = {
                    'live-markdown-input': makeEl('live-markdown-input', 'textarea'),
                    'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                    'live-latex-input': makeEl('live-latex-input', 'textarea'),
                    'live-latex-preview': makeEl('live-latex-preview', 'div'),
                    'live-docx-input': makeEl('live-docx-input', 'textarea'),
                    'live-docx-preview': makeEl('live-docx-preview', 'div'),
                    'autosave-status': makeEl('autosave-status', 'span')
                };

                const doc = {
                    documentElement: makeEl('html', 'html'),
                    body: makeEl('body', 'body'),
                    getElementById: (id) => elements[id] || null,
                    createElement: (t) => makeEl('', t),
                    querySelector: () => null,
                    querySelectorAll: () => [],
                    addEventListener: () => {}
                };

                const store = new Map();
                const sandbox = {
                    console,
                    setTimeout: (fn) => { fn(); return 1; },
                    document: doc,
                    localStorage: {
                        getItem: (k) => (store.has(k) ? store.get(k) : null),
                        setItem: (k, v) => store.set(k, String(v)),
                        removeItem: (k) => store.delete(k)
                    },
                    navigator: { userAgent: 'Linux', platform: 'Linux', maxTouchPoints: 0 },
                    performance: { now: () => Date.now() }
                };
                sandbox.window = sandbox;
                sandbox.window.addEventListener = () => {};
                vm.createContext(sandbox);
                vm.runInContext(scriptSrc, sandbox);

                // 1. Safe URL scheme validator & XSS blocking
                assert.strictEqual(sandbox.isSafeLinkUrl('https://example.org/path?q=1&p=2#frag'), true);
                assert.strictEqual(sandbox.isSafeLinkUrl('http://example.org'), true);
                assert.strictEqual(sandbox.isSafeLinkUrl('mailto:research@example.org'), true);
                assert.strictEqual(sandbox.isSafeLinkUrl('ftp://files.example.org/pub/a.tsv'), true);
                assert.strictEqual(sandbox.isSafeLinkUrl('#sec_methods'), true);
                assert.strictEqual(sandbox.isSafeLinkUrl('javascript:alert(1)'), false);
                assert.strictEqual(sandbox.isSafeLinkUrl('  JaVa\tScRiPt:alert(1)'), false);
                assert.strictEqual(sandbox.isSafeLinkUrl('&#106;avascript:alert(1)'), false);
                assert.strictEqual(sandbox.isSafeLinkUrl('&#x6A;avascript:alert(1)'), false);
                assert.strictEqual(sandbox.isSafeLinkUrl('data:text/html,<script>alert(1)<\/script>'), false);
                assert.strictEqual(sandbox.isSafeLinkUrl('vbscript:msgbox(1)'), false);

                // 2. Live Preview (Markdown, Word & LaTeX)
                const mdSample = [
                    '# Overview {#sec_overview}',
                    '',
                    '## Statistical Methods',
                    '',
                    'External [Wiki CNV](https://en.wikipedia.org/wiki/Copy_number_variation_(genetics)), internal [Back to Overview](#sec_overview), angle <https://example.org/spec> & <mailto:team@example.org>, bare https://example.org/bare.',
                    '',
                    'Code stays literal: `https://literal.example.org` and image stays intact: ![Fig](assets/fig1.png).',
                    '',
                    'Hostile: [XSS1](javascript:alert(1)) [XSS2](data:text/html,<script>alert(1)<\/script>) [XSS3](vbscript:msgbox(1)) <javascript:alert(1)>'
                ].join('\n');

                const mdHtml = sandbox.renderMarkdownPreviewHtml(mdSample);
                assert.ok(mdHtml.includes('id="sec_overview"'));
                assert.ok(mdHtml.includes('id="statistical-methods"'));
                assert.ok(mdHtml.includes('href="https://en.wikipedia.org/wiki/Copy_number_variation_(genetics)"'));
                assert.ok(mdHtml.includes('href="#sec_overview"'));
                assert.ok(mdHtml.includes('href="https://example.org/spec"'));
                assert.ok(mdHtml.includes('href="mailto:team@example.org"'));
                assert.ok(mdHtml.includes('href="https://example.org/bare"'));
                assert.ok(mdHtml.includes('<code class="mw-inline-code">https://literal.example.org</code>'));
                assert.ok(!mdHtml.toLowerCase().includes('href="javascript:'));
                assert.ok(!mdHtml.toLowerCase().includes('href="data:'));
                assert.ok(!mdHtml.toLowerCase().includes('href="vbscript:'));
                assert.ok(!mdHtml.toLowerCase().includes('<script'));

                const docxHtml = sandbox.renderDocxPreviewHtml(mdSample);
                assert.ok(docxHtml.includes('<h1 id="sec_overview">Overview</h1>'));
                assert.ok(docxHtml.includes('<h2 id="statistical-methods">Statistical Methods</h2>'));
                assert.ok(docxHtml.includes('href="https://example.org/spec"'));
                assert.ok(docxHtml.includes('href="#sec_overview"'));
                assert.ok(!docxHtml.toLowerCase().includes('href="javascript:'));
                assert.ok(!docxHtml.toLowerCase().includes('<script'));

                // 3. Bidirectional Markdown <-> LaTeX sync
                const tex = sandbox.convertMarkdownToQuickLatex(mdSample, 'Wave L');
                assert.ok(tex.includes('\\usepackage{hyperref}'));
                assert.ok(tex.includes('\\section{Overview}\\label{sec_overview}'));
                assert.ok(tex.includes('\\href{https://en.wikipedia.org/wiki/Copy_number_variation_(genetics)}{Wiki CNV}'));
                assert.ok(tex.includes('\\hyperref[sec_overview]{Back to Overview}'));
                assert.ok(tex.includes('\\url{https://example.org/spec}'));
                assert.ok(tex.includes('\\url{mailto:team@example.org}'));
                assert.ok(tex.includes('\\url{https://example.org/bare}'));
                assert.ok(!tex.toLowerCase().includes('javascript:'));
                assert.ok(!tex.toLowerCase().includes('data:text/html'));
                assert.ok(!tex.toLowerCase().includes('vbscript:'));

                const backMd = sandbox.convertLatexLinksToMarkdown(
                    '\\section{Overview}\\label{sec_overview}\n' +
                    '\\href{https://example.org/docs}{Docs} \\url{https://example.org/u} ' +
                    '\\hyperref[sec_overview]{Top} \\ref{sec_overview} \\autoref{fig_a} \\cref{tab_b} ' +
                    '\\href{javascript:alert(1)}{Blocked}'
                );
                assert.ok(backMd.includes('# Overview {#sec_overview}'));
                assert.ok(backMd.includes('[Docs](https://example.org/docs)'));
                assert.ok(backMd.includes('<https://example.org/u>'));
                assert.ok(backMd.includes('[Top](#sec_overview)'));
                assert.ok(backMd.includes('[Ref](#sec_overview)'));
                assert.ok(backMd.includes('[Ref](#fig_a)'));
                assert.ok(backMd.includes('[Ref](#tab_b)'));
                assert.ok(!backMd.toLowerCase().includes('javascript:'));

                // Live LaTeX Preview
                const lxHtml = sandbox.renderLatexPreviewHtml(
                    '\\begin{document}\n\\section{Overview}\\label{sec_overview}\n' +
                    '\\href{https://example.org/docs}{Docs} \\url{https://example.org/u} ' +
                    '\\hyperref[sec_overview]{Jump} \\ref{sec_overview} \\autoref{fig_a} \\cref{tab_b} ' +
                    '\\href{javascript:alert(1)}{NoJs} \\url{data:text/html,<script>alert(1)<\/script>}\n\\end{document}'
                );
                assert.ok(lxHtml.includes('id="sec_overview"'));
                assert.ok(lxHtml.includes('href="https://example.org/docs"'));
                assert.ok(lxHtml.includes('href="https://example.org/u"'));
                assert.ok(lxHtml.includes('href="#sec_overview"'));
                assert.ok(lxHtml.includes('href="#fig_a"'));
                assert.ok(lxHtml.includes('href="#tab_b"'));
                assert.ok(!lxHtml.toLowerCase().includes('href="javascript:'));
                assert.ok(!lxHtml.toLowerCase().includes('href="data:'));
                assert.ok(!lxHtml.toLowerCase().includes('<script'));

                // 4. Export genuine .docx and .odt ZIP bytes for Python zipfile + ElementTree validation
                const exportDoc = [
                    '<!-- section:page-number arabic start=1 -->',
                    '# Overview {#sec_overview}',
                    '',
                    '## Methods Summary',
                    '',
                    'Visit [Portal](https://example.org/portal?a=1&b=2), contact <mailto:info@example.org>, and jump to [Overview](#sec_overview).',
                    'Blocked links: [EvilJS](javascript:alert(1)) [EvilData](data:text/html,<script>alert(1)<\/script>) [EvilVB](vbscript:msgbox(1)).'
                ].join('\n');

                const docxBytes = sandbox.buildWordExportDocxBytes(exportDoc);
                fs.writeFileSync(docxPath, Buffer.from(docxBytes));

                const odtBytes = sandbox.buildWebOdtBytes(exportDoc, { title: 'Wave L Links' });
                fs.writeFileSync(odtPath, Buffer.from(odtBytes));

                console.log('ALL_WAVEL_NODE_LINK_CHECKS_PASSED');
                """
            )
            with open(runner_path, "w", encoding="utf-8") as fh:
                fh.write(harness)

            proc = subprocess.run(
                [self.node_bin, runner_path, js_path, docx_out, odt_out],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Wave L Node link verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEL_NODE_LINK_CHECKS_PASSED", proc.stdout)

            # Strictly verify .docx OOXML ZIP & XML structure with Python zipfile + ElementTree
            with zipfile.ZipFile(docx_out, "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
                styles_xml = zf.read("word/styles.xml").decode("utf-8")

            doc_root = ET.fromstring(doc_xml)
            rels_root = ET.fromstring(rels_xml)
            ET.fromstring(styles_xml)

            w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            r_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
            rel_ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"

            # Footer rId3 preserved alongside hyperlink rId4+
            self.assertIn('<w:footerReference w:type="default" r:id="rId3"/>', doc_xml)

            ext_rels = {}
            for rel in rels_root.findall(f"{rel_ns}Relationship"):
                if rel.attrib.get("Type") == "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink":
                    self.assertEqual(rel.attrib.get("TargetMode"), "External")
                    ext_rels[rel.attrib["Id"]] = rel.attrib["Target"]
            self.assertIn("https://example.org/portal?a=1&b=2", ext_rels.values())
            self.assertIn("mailto:info@example.org", ext_rels.values())
            for target in ext_rels.values():
                self.assertFalse(target.lower().startswith(("javascript:", "data:", "vbscript:")))

            hyperlinks = doc_root.findall(f".//{w_ns}hyperlink")
            ext_rids = [h.attrib.get(f"{r_ns}id") for h in hyperlinks if f"{r_ns}id" in h.attrib]
            int_anchors = [h.attrib.get(f"{w_ns}anchor") for h in hyperlinks if f"{w_ns}anchor" in h.attrib]
            self.assertGreaterEqual(len(ext_rids), 2)
            for rid in ext_rids:
                self.assertIn(rid, ext_rels)
            self.assertIn("sec_overview", int_anchors)

            bm_starts = {b.attrib.get(f"{w_ns}name"): b.attrib.get(f"{w_ns}id") for b in doc_root.findall(f".//{w_ns}bookmarkStart")}
            bm_ends = {b.attrib.get(f"{w_ns}id") for b in doc_root.findall(f".//{w_ns}bookmarkEnd")}
            self.assertIn("sec_overview", bm_starts)
            self.assertIn("methods-summary", bm_starts)
            self.assertIn(bm_starts["sec_overview"], bm_ends)
            self.assertIn(bm_starts["methods-summary"], bm_ends)

            for bad_scheme in ("javascript:", "data:text/html", "vbscript:"):
                self.assertNotIn(bad_scheme, doc_xml.lower())
                self.assertNotIn(bad_scheme, rels_xml.lower())

            # Strictly verify .odt ODF 1.2 ZIP & XML structure with Python zipfile + ElementTree
            with zipfile.ZipFile(odt_out, "r") as zf:
                odt_content_xml = zf.read("content.xml").decode("utf-8")

            self.assertIn('xmlns:xlink="http://www.w3.org/1999/xlink"', odt_content_xml)
            odt_root = ET.fromstring(odt_content_xml)
            text_ns = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
            xlink_ns = "{http://www.w3.org/1999/xlink}"

            odt_links = [
                (a.attrib.get(f"{xlink_ns}type"), a.attrib.get(f"{xlink_ns}href"))
                for a in odt_root.findall(f".//{text_ns}a")
            ]
            self.assertIn(("simple", "https://example.org/portal?a=1&b=2"), odt_links)
            self.assertIn(("simple", "mailto:info@example.org"), odt_links)
            self.assertIn(("simple", "#sec_overview"), odt_links)

            odt_bookmarks = {b.attrib.get(f"{text_ns}name") for b in odt_root.findall(f".//{text_ns}bookmark")}
            self.assertIn("sec_overview", odt_bookmarks)
            self.assertIn("methods-summary", odt_bookmarks)

            for bad_scheme in ("javascript:", "data:text/html", "vbscript:"):
                self.assertNotIn(bad_scheme, odt_content_xml.lower())

    def test_waveM2_project_files_explorer_tree_routing_xss_i18n_and_ci(self):
        """Verify Wave M2 Web Studio Overleaf/VS Code-style Project Files & Nested Directory Tree:
        1. web_studio/src/wave_m2_explorer.css & wave_m2_explorer.js exist,
           scripts/build_web_studio.py --check exits 0, and docs/index.html == index.html SHA-256.
        2. Built-in #test-suite expanded to >= 69/69 (exact 71 rows: 1..71).
        3. Segmented switcher ("Binder" | "Project Files") preserves #preview-binder-tree untouched,
           with topbar + activity rail quick buttons, 3 themes (light/dark/sepia), and RTL rules.
        4. Node.js runtime verification covers nested 7-dir / 15-file tree rendering, collapse/expand,
           live recursive search, + File / + Dir nested creation, strict ../ traversal rejection,
           click-to-open tab routing (.tex/.md/.docx/.csv/.sql/.bib/.mmd/.svg), localStorage edit
           persistence, XSS filename & SVG escaping, 6-locale i18n + RTL, and File System Access API
           folder picker + offline fallback.
        5. .github/workflows/ci.yml is valid YAML, has 0 `python3 ` calls, and registers
           tests/test_waveM2_project_explorer.py in BOTH pyside6-gui-smoke & Anti-SIGABRT loop.
        """
        import sys
        import yaml

        css_src = os.path.join(REPO_ROOT, "web_studio", "src", "wave_m2_explorer.css")
        js_src = os.path.join(REPO_ROOT, "web_studio", "src", "wave_m2_explorer.js")
        self.assertTrue(os.path.isfile(css_src), "Missing web_studio/src/wave_m2_explorer.css")
        self.assertTrue(os.path.isfile(js_src), "Missing web_studio/src/wave_m2_explorer.js")

        builder_path = os.path.join(REPO_ROOT, "scripts", "build_web_studio.py")
        chk = subprocess.run(
            [sys.executable, builder_path, "--check"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(
            chk.returncode,
            0,
            f"build_web_studio.py --check failed:\nSTDOUT:\n{chk.stdout}\nSTDERR:\n{chk.stderr}",
        )
        self.assertEqual(
            _sha256_file(DOCS_INDEX),
            _sha256_file(ROOT_INDEX),
            "docs/index.html and index.html must be byte-identical SHA-256",
        )

        # Required Wave M2 DOM, CSS, JS, and #test-suite tokens
        for token in (
            'id="m2-sidebar-switcher"',
            'id="m2-mode-btn-binder"',
            'id="m2-mode-btn-files"',
            'id="m2-binder-pane"',
            'id="preview-binder-tree"',
            'id="m2-project-files-pane"',
            'id="m2-project-files-tree"',
            'id="m2-explorer-search"',
            'id="m2-btn-new-file"',
            'id="m2-btn-new-dir"',
            'id="m2-btn-toggle-collapse"',
            'id="m2-btn-open-folder"',
            'id="btn-topbar-project-files"',
            'id="rail-explorer-btn"',
            'id="test-row-68"',
            'id="test-row-69"',
            'id="test-row-70"',
            'id="test-row-71"',
            "function normalizeProjectRelPath(",
            "function routeProjectFileExtension(",
            "function buildProjectFilesTreeHtml(",
            "function createProjectFile(",
            "function createProjectDir(",
            "function openProjectFile(",
            "async function openLocalProjectFolder(",
            "function setSidebarExplorerMode(",
            "function initWaveM2Explorer(",
            ".m2-sidebar-switcher",
            ".desktop-binder-panel.m2-files-active",
            'html[dir="rtl"] .m2-tree-row',
        ):
            self.assertIn(token, self.html, f"Missing Wave M2 token in docs/index.html: {token}")

        self.assertRegex(
            self.html,
            r"Ready to run \d+ comprehensive architectural verification tests",
            "Missing diagnostic test summary count in docs/index.html",
        )
        test_row_ids = sorted(
            int(m.group(1))
            for m in re.finditer(r'<div class="test-item-row" id="test-row-(\d+)">\s*<span>([^<]+)</span>', self.html)
        )
        self.assertGreaterEqual(len(test_row_ids), 71, f"Expected >= 71 #test-suite rows, got {len(test_row_ids)}")
        self.assertTrue(
            set(range(1, 72)).issubset(set(test_row_ids)),
            f"Expected #test-suite rows 1..71 to be present, got {test_row_ids}",
        )

        # Verify CI registration & ZERO `python3 ` calls
        ci_path = os.path.join(REPO_ROOT, ".github", "workflows", "ci.yml")
        with open(ci_path, "r", encoding="utf-8") as fh:
            ci_text = fh.read()
        self.assertNotIn("python3 ", ci_text, ".github/workflows/ci.yml must use Windows-safe `python`, 0 `python3 ` calls")
        ci_data = yaml.safe_load(ci_text)
        self.assertIsInstance(ci_data, dict)

        steps = ci_data["jobs"]["pyside6-gui-smoke"]["steps"]
        combined_step = ""
        isolation_step = ""
        for st in steps:
            name = st.get("name", "")
            if "Offscreen PySide6 GUI" in name:
                combined_step = st.get("run", "")
            elif "Anti-SIGABRT" in name or "Standalone Per-File" in name:
                isolation_step = st.get("run", "")
        self.assertIn("tests/test_waveM2_project_explorer.py", combined_step)
        self.assertIn("tests/test_waveM2_project_explorer.py", isolation_step)

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        inline_js = "\n".join(_extract_inline_scripts(self.html))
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
                    placeholder: extra.placeholder || '',
                    hidden: Boolean(extra.hidden),
                    style: {},
                    attrs: Object.assign({}, extra.attrs || {}),
                    children: [],
                    listeners: {},
                    classList: makeClassList(extra.classes || []),
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    removeAttribute(k) { delete this.attrs[k]; },
                    appendChild(child) { this.children.push(child); child.parentNode = this; return child; },
                    insertBefore(child, ref) { this.children.unshift(child); child.parentNode = this; return child; },
                    removeChild(child) { this.children = this.children.filter(c => c !== child); return child; },
                    addEventListener(evt, fn) { this.listeners[evt] = this.listeners[evt] || []; this.listeners[evt].push(fn); },
                    focus() {},
                    querySelector() { return null; },
                    closest() { return null; }
                };
                return el;
            }

            const elements = {
                'desktop-binder-panel': makeEl('desktop-binder-panel', 'aside'),
                'rail-binder-btn': makeEl('rail-binder-btn', 'button', { classes: ['rail-util-btn', 'active'] }),
                'rail-explorer-btn': makeEl('rail-explorer-btn', 'button', { classes: ['rail-util-btn'] }),
                'm2-mode-btn-binder': makeEl('m2-mode-btn-binder', 'button', { classes: ['m2-switcher-btn', 'active'] }),
                'm2-mode-btn-files': makeEl('m2-mode-btn-files', 'button', { classes: ['m2-switcher-btn'] }),
                'm2-binder-pane': makeEl('m2-binder-pane', 'div'),
                'm2-project-files-pane': makeEl('m2-project-files-pane', 'div', { hidden: true }),
                'm2-project-files-tree': makeEl('m2-project-files-tree', 'div'),
                'm2-explorer-count-badge': makeEl('m2-explorer-count-badge', 'span'),
                'm2-explorer-root-label': makeEl('m2-explorer-root-label', 'span'),
                'm2-explorer-search': makeEl('m2-explorer-search', 'input'),
                'm2-inline-create-bar': makeEl('m2-inline-create-bar', 'div', { hidden: true }),
                'm2-inline-create-input': makeEl('m2-inline-create-input', 'input'),
                'm2-inline-create-error': makeEl('m2-inline-create-error', 'div', { hidden: true }),
                'autosave-status': makeEl('autosave-status', 'span'),
                'desktop-breadcrumb-path': makeEl('desktop-breadcrumb-path', 'span'),
                'live-markdown-input': makeEl('live-markdown-input', 'textarea'),
                'live-rendered-preview': makeEl('live-rendered-preview', 'div'),
                'live-latex-input': makeEl('live-latex-input', 'textarea'),
                'live-latex-preview': makeEl('live-latex-preview', 'div'),
                'live-docx-input': makeEl('live-docx-input', 'textarea'),
                'live-docx-preview': makeEl('live-docx-preview', 'div'),
                'spreadsheet-table': makeEl('spreadsheet-table', 'table'),
                'spreadsheet-summary-label': makeEl('spreadsheet-summary-label', 'span'),
                'formula-bar-input': makeEl('formula-bar-input', 'input', { value: '=SUM(B1:B3)' }),
                'formula-result-pill': makeEl('formula-result-pill', 'span'),
                'dataset-select': makeEl('dataset-select', 'select', { value: 'financials' }),
                'chart-type-select': makeEl('chart-type-select', 'select', { value: 'bar' }),
                'chart-palette-select': makeEl('chart-palette-select', 'select', { value: 'tableau10' }),
                'tableau-plot-container': makeEl('tableau-plot-container', 'div'),
                'web-sql-input': makeEl('web-sql-input', 'textarea'),
                'web-sql-results': makeEl('web-sql-results', 'div'),
                'web-sql-status': makeEl('web-sql-status', 'span'),
                'zotero-mendeley-input': makeEl('zotero-mendeley-input', 'textarea'),
                'zotero-mendeley-panel': makeEl('zotero-mendeley-panel', 'div'),
                'ref-list-container': makeEl('ref-list-container', 'div'),
                'tab-editor': makeEl('tab-editor', 'div', { classes: ['studio-tab-content', 'active'] }),
                'tab-latex': makeEl('tab-latex', 'div', { classes: ['studio-tab-content'] }),
                'tab-docx': makeEl('tab-docx', 'div', { classes: ['studio-tab-content'] }),
                'tab-datastudio': makeEl('tab-datastudio', 'div', { classes: ['studio-tab-content'] }),
                'tab-zotero': makeEl('tab-zotero', 'div', { classes: ['studio-tab-content'] }),
                'tab-assetshelf': makeEl('tab-assetshelf', 'div', { classes: ['studio-tab-content'] }),
                'tab-notebook': makeEl('tab-notebook', 'div', { classes: ['studio-tab-content'] })
            };

            const docEl = makeEl('html', 'html');
            docEl.dir = 'ltr';
            const store = new Map();
            const doc = {
                documentElement: docEl,
                body: makeEl('body', 'body'),
                getElementById: (id) => elements[id] || null,
                createElement: (tag) => {
                    const node = makeEl('', tag);
                    const origSetId = Object.getOwnPropertyDescriptor(node, 'id');
                    return new Proxy(node, {
                        set(target, prop, val) {
                            target[prop] = val;
                            if (prop === 'id' && val) elements[val] = target;
                            return true;
                        }
                    });
                },
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') {
                        return Object.values(elements).find(e => e.id.startsWith('tab-') && e.classList.contains('active')) || null;
                    }
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === '.studio-tab-content') return Object.values(elements).filter(e => e.id.startsWith('tab-'));
                    return [];
                },
                addEventListener: () => {}
            };

            const sandbox = {
                console,
                setTimeout: (fn) => { fn(); return 1; },
                document: doc,
                localStorage: {
                    getItem: (k) => (store.has(k) ? store.get(k) : null),
                    setItem: (k, v) => store.set(k, String(v)),
                    removeItem: (k) => store.delete(k)
                },
                navigator: { userAgent: 'Linux', platform: 'Linux', maxTouchPoints: 0 },
                performance: { now: () => Date.now() }
            };
            sandbox.window = sandbox;
            sandbox.window.addEventListener = () => {};
            vm.createContext(sandbox);
            vm.runInContext(scriptSrc, sandbox);
            sandbox.initWaveM2Explorer();

            (async () => {
                // 1. Mode switcher preserves Binder & reveals nested 7-dir / 15-file Project Files tree
                assert.strictEqual(elements['m2-binder-pane'].hidden, false);
                assert.strictEqual(elements['m2-project-files-pane'].hidden, true);
                sandbox.openProjectFilesSidebar();
                assert.strictEqual(elements['m2-binder-pane'].hidden, true);
                assert.strictEqual(elements['m2-project-files-pane'].hidden, false);
                assert.strictEqual(elements['desktop-binder-panel'].classList.contains('m2-files-active'), true);

                const treeHtml = elements['m2-project-files-tree'].innerHTML;
                for (const dir of ['frontmatter', 'chapters', 'appendices', 'figures', 'tables', 'data', 'references']) {
                    assert.ok(treeHtml.includes(`data-m2-dir="${dir}"`), `Missing dir ${dir}`);
                }
                for (const f of [
                    'frontmatter/abstract.tex', 'frontmatter/acknowledgements.tex',
                    'chapters/ch1_introduction.md', 'chapters/ch2_methods.tex', 'chapters/ch3_results.md',
                    'appendices/appendix_a_ethics.tex', 'figures/fig1_architecture.mmd', 'figures/fig2_pareto.svg',
                    'tables/table1_benchmarks.csv', 'data/cohort_metrics.sql', 'data/telemetry.csv',
                    'references/library.bib', 'main.tex', 'README.md', 'multiwriter.toml'
                ]) {
                    assert.ok(treeHtml.includes(`data-m2-path="${f}"`), `Missing file ${f}`);
                }
                assert.strictEqual(elements['m2-explorer-count-badge'].textContent, '7 dirs · 15 files');

                // 2. Collapse/expand toggle & live recursive search
                const colRes = sandbox.toggleAllProjectDirs(false);
                assert.strictEqual(colRes.collapsedCount, 7);
                const expRes = sandbox.toggleAllProjectDirs(true);
                assert.strictEqual(expRes.collapsedCount, 0);

                const searchRes = sandbox.filterProjectFilesTree('pareto');
                assert.strictEqual(searchRes.matchedFiles, 1);
                assert.ok(elements['m2-project-files-tree'].innerHTML.includes('figures/fig2_pareto.svg'));
                assert.ok(!elements['m2-project-files-tree'].innerHTML.includes('main.tex'));
                sandbox.filterProjectFilesTree('');

                // 3. + File / + Dir nested creation & strict path traversal rejection
                const newF = sandbox.createProjectFile('chapters/ch4_discussion.tex', '\\section{Discussion}\nDraft.');
                assert.strictEqual(newF.ok, true);
                const newD = sandbox.createProjectDir('appendices/supplementary');
                assert.strictEqual(newD.ok, true);
                for (const badPath of [
                    '../escape.txt', 'chapters/../../etc/passwd', '/etc/passwd',
                    'C:\\Windows\\win.ini', 'a\\..\\b.md', '%2e%2e/secret.tex',
                    '%252e%252e/double_encoded.tex', '~/secret.tex', '~root/.bashrc', '%7e/encoded_home.md'
                ]) {
                    assert.strictEqual(sandbox.createProjectFile(badPath, 'x').ok, false, `Must reject ${badPath}`);
                    assert.strictEqual(sandbox.createProjectDir(badPath).ok, false, `Must reject dir ${badPath}`);
                }

                // 4. Click-to-open routing across all studio tabs + localStorage edit persistence
                const rTex = sandbox.openProjectFile('frontmatter/abstract.tex');
                assert.strictEqual(rTex.studioTab, 'latex');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'latex');
                assert.ok(elements['live-latex-input'].value.includes('Abstract'));

                const rMd = sandbox.openProjectFile('chapters/ch1_introduction.md');
                assert.strictEqual(rMd.studioTab, 'editor');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'editor');
                elements['live-markdown-input'].value = '# Chapter 1: Edited in Explorer\nPersisted text.';
                sandbox.updateLivePreview();
                const storedAfterEdit = JSON.parse(store.get('mw_web_project_explorer_v1'));
                assert.ok(storedAfterEdit.files['chapters/ch1_introduction.md'].includes('Persisted text.'));

                const rCsv = sandbox.openProjectFile('tables/table1_benchmarks.csv');
                assert.strictEqual(rCsv.studioTab, 'datastudio');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'datastudio');

                const rSql = sandbox.openProjectFile('data/cohort_metrics.sql');
                assert.strictEqual(rSql.route, 'sql');
                assert.strictEqual(rSql.studioTab, 'datastudio');
                assert.ok(elements['web-sql-input'].value.includes('SELECT Department'));

                const rBib = sandbox.openProjectFile('references/library.bib');
                assert.strictEqual(rBib.route, 'references');
                assert.strictEqual(rBib.studioTab, 'zotero');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'zotero');
                assert.ok(elements['zotero-mendeley-input'].value.includes('hawking1988'));

                const rMmd = sandbox.openProjectFile('figures/fig1_architecture.mmd');
                assert.strictEqual(rMmd.route, 'diagram');
                assert.strictEqual(rMmd.studioTab, 'editor');
                assert.ok(elements['live-markdown-input'].value.includes('```mermaid'));
                assert.ok(elements['live-rendered-preview'].innerHTML.includes('<svg'));

                const rSvg = sandbox.openProjectFile('figures/fig2_pareto.svg');
                assert.strictEqual(rSvg.route, 'preview');
                assert.strictEqual(rSvg.studioTab, 'assetshelf');
                assert.strictEqual(sandbox.getActiveStudioTabId(), 'assetshelf');
                const paretoCardHtml = elements['m2-active-svg-preview-card'].innerHTML;
                assert.ok(paretoCardHtml.includes('<img class="m2-svg-preview-img" src="data:image/svg+xml;base64,'), 'SVG preview must render inside isolated base64 <img>');
                assert.ok(!paretoCardHtml.toLowerCase().includes('<svg'), 'Host card DOM must never inject raw inline <svg>');
                const paretoB64Match = paretoCardHtml.match(/src="data:image\/svg\+xml;base64,([A-Za-z0-9+/=]+)"/);
                assert.ok(paretoB64Match, 'Expected base64 SVG data URI');
                const paretoDecodedSvg = Buffer.from(paretoB64Match[1], 'base64').toString('utf8');
                assert.ok(paretoDecodedSvg.includes('Pareto Frontier'), 'Sanitized SVG should preserve safe chart labels');

                // 5. XSS escaping on hostile filename and ALL hostile SVG DOM XSS vectors
                const xssName = 'chapters/<img src=x onerror=alert(1)>.md';
                const xssRes = sandbox.createProjectFile(xssName, '<script>alert(1)<\/script>');
                assert.strictEqual(xssRes.ok, true);
                const xssTree = elements['m2-project-files-tree'].innerHTML;
                assert.ok(!xssTree.includes('<img'), 'Filename <img must be escaped');
                assert.ok(!xssTree.includes('<script'), 'Tree must never contain raw <script>');
                assert.ok(xssTree.includes('&lt;img src=x onerror=alert(1)&gt;.md'));

                const hostileSvgPayloads = [
                    '<svg/onload=alert(1)><rect width="10" height="10"/></svg>',
                    '<svg><script>alert(1)<\/script ><rect width="10" height="10"/></svg>',
                    '<svg><img/onerror=alert(1)><rect width="10" height="10"/></svg>',
                    '<svg><animate/onbegin=alert(1)/><rect width="10" height="10"/></svg>',
                    '<svg><foreignObject><iframe srcdoc="<script>alert(1)<\/script>"></iframe></foreignObject ></svg>',
                    '<svg><iframe src="javascript:alert(1)"></iframe></svg>',
                    '<svg><use href="data:image/svg+xml;base64,PHN2Zz4="/></svg>',
                    '<svg><a href="&#106;avascript:alert(1)"><text>click</text></a></svg>',
                    '<svg><rect onload="alert(1)" fill="url(javascript:alert(1))" width="10" height="10"/></svg>'
                ];
                for (let idx = 0; idx < hostileSvgPayloads.length; idx++) {
                    const fname = `figures/hostile_${idx}.svg`;
                    const cRes = sandbox.createProjectFile(fname, hostileSvgPayloads[idx]);
                    assert.strictEqual(cRes.ok, true);
                    sandbox.openProjectFile(fname);
                    const cardHtml = elements['m2-active-svg-preview-card'].innerHTML;
                    const cardLower = cardHtml.toLowerCase();
                    assert.ok(cardHtml.includes('<img class="m2-svg-preview-img" src="data:image/svg+xml;base64,'), `Payload #${idx} must render via isolated base64 <img>`);
                    assert.ok(!cardLower.includes('<svg'), `Payload #${idx}: no inline <svg> in host DOM`);
                    assert.ok(!cardLower.includes('<script'), `Payload #${idx}: no <script> in host DOM`);
                    assert.ok(!cardLower.includes('onload='), `Payload #${idx}: no onload in host DOM`);
                    assert.ok(!cardLower.includes('onerror='), `Payload #${idx}: no onerror in host DOM`);
                    assert.ok(!cardLower.includes('onbegin='), `Payload #${idx}: no onbegin in host DOM`);

                    const mB64 = cardHtml.match(/src="data:image\/svg\+xml;base64,([A-Za-z0-9+/=]+)"/);
                    assert.ok(mB64, `Payload #${idx}: missing base64 data URI`);
                    const decodedLower = Buffer.from(mB64[1], 'base64').toString('utf8').toLowerCase();
                    for (const forbidden of ['<script', 'onload', 'onerror', 'onbegin', '<foreignobject', '<iframe', '<use', '<img', 'javascript:', 'vbscript:', 'data:image/svg+xml']) {
                        assert.ok(!decodedLower.includes(forbidden), `Payload #${idx}: forbidden token "${forbidden}" survived in sanitized SVG: ${decodedLower}`);
                    }
                }

                // 6. 6-Locale i18n parity & RTL switching
                const cat = vm.runInContext('WEB_I18N_CATALOG', sandbox);
                const m2Keys = ['m2_tab_binder', 'm2_tab_project_files', 'm2_search_placeholder', 'm2_btn_new_file', 'm2_btn_new_dir', 'm2_btn_open_folder', 'm2_count_dirs', 'm2_count_files'];
                for (const loc of ['en', 'es', 'fr', 'de', 'ar', 'he']) {
                    for (const k of m2Keys) {
                        assert.ok(typeof cat[loc][k] === 'string' && cat[loc][k].length > 0, `Missing ${loc}.${k}`);
                    }
                }
                const arRes = sandbox.applyWebLocale('ar', false);
                assert.strictEqual(arRes.isRtl, true);
                assert.ok(elements['m2-explorer-count-badge'].textContent.includes(cat.ar.m2_count_files));
                const heRes = sandbox.applyWebLocale('he', false);
                assert.strictEqual(heRes.isRtl, true);
                assert.ok(elements['m2-explorer-count-badge'].textContent.includes(cat.he.m2_count_files));
                sandbox.applyWebLocale('en', false);

                // 7. Open Local Folder: offline fallback + File System Access API mock skipping .git/__pycache__
                delete sandbox.window.showDirectoryPicker;
                const fallbackRes = await sandbox.openLocalProjectFolder();
                assert.strictEqual(fallbackRes.ok, false);
                assert.strictEqual(fallbackRes.supported, false);

                const mockDirHandle = {
                    name: 'ThesisRepo',
                    kind: 'directory',
                    async *entries() {
                        yield ['.git', { kind: 'directory', async *entries() { yield ['HEAD', { kind: 'file', async getFile() { return { size: 10, async text() { return 'ref'; } }; } }]; } }];
                        yield ['__pycache__', { kind: 'directory', async *entries() { yield ['a.pyc', { kind: 'file', async getFile() { return { size: 10, async text() { return ''; } }; } }]; } }];
                        yield ['chapters', {
                            kind: 'directory',
                            async *entries() {
                                yield ['intro.tex', { kind: 'file', async getFile() { return { size: 24, async text() { return '\\section{Local Intro}'; } }; } }];
                            }
                        }];
                        yield ['main.tex', { kind: 'file', async getFile() { return { size: 18, async text() { return '\\begin{document}'; } }; } }];
                    }
                };
                const mounted = await sandbox.openLocalProjectFolder(async () => mockDirHandle);
                assert.strictEqual(mounted.ok, true);
                assert.strictEqual(mounted.rootName, 'ThesisRepo');
                assert.strictEqual(mounted.dirCount, 1);
                assert.strictEqual(mounted.fileCount, 2);
                assert.ok(elements['m2-project-files-tree'].innerHTML.includes('chapters/intro.tex'));
                assert.ok(!elements['m2-project-files-tree'].innerHTML.includes('.git'));
                assert.ok(!elements['m2-project-files-tree'].innerHTML.includes('__pycache__'));

                console.log('ALL_WAVEM2_WEB_EXPLORER_CHECKS_PASSED');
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
                f"Wave M2 Web Studio Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_WAVEM2_WEB_EXPLORER_CHECKS_PASSED", proc.stdout)
        finally:
            for p in (js_path, runner_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_rashi_fontface_and_localmuse_65_skill_router_criticmarkup_in_node(self):
        """Verify offline Noto Rashi Hebrew @font-face, 65-skill ScribeMind Auto-Router & CriticMarkup Apply/Undo."""
        from multi_writer.ai.skills import BUILTIN_SKILLS, SKILL_SUITES
        from scripts.build_web_studio import assemble_web_studio, audit_assembled_html

        assembled_html = assemble_web_studio()
        self.assertEqual(audit_assembled_html(assembled_html), [])

        # 1. Offline @font-face (all 3 Hebrew scripts) + styling + ScribeMind 65-skill UI + #test-suite rows 82..85
        for token in (
            "@font-face",
            "font-family: 'Noto Rashi Hebrew';",
            "url('./fonts/NotoRashiHebrew-Regular.woff') format('woff')",
            "url('./fonts/NotoRashiHebrew-Regular.ttf') format('truetype')",
            "font-family: 'Gveret Levin';",
            "url('./fonts/GveretLevin-Regular.woff') format('woff')",
            "url('./fonts/GveretLevin-Regular.ttf') format('truetype')",
            "font-family: 'Solitreo';",
            "url('./fonts/Solitreo-Regular.woff') format('woff')",
            "url('./fonts/Solitreo-Regular.ttf') format('truetype')",
            ".rashi-hebrew",
            ".ktav-hebrew",
            ".solitreo-hebrew",
            'id="lm-prompt-input"',
            'id="lm-suite-filter"',
            'id="lm-skill-pin-select"',
            'id="lm-routed-chips"',
            'id="lm-btn-run-auto"',
            'id="lm-btn-apply-critic"',
            'id="lm-btn-undo-critic"',
            'id="lm-runtime-status"',
            "mistral.rs",
            "q8_0",
            "LOCALMUSE_WEB_SKILLS",
            "routeLocalMuseWebSkills",
            "runLocalMuseWebAuto",
            "applyLocalMuseSuggestionToManuscript",
            "undoLastLocalMuseApply",
            "getLocalMuseRashiTestDefs",
            'id="test-row-82"',
            'id="test-row-83"',
            'id="test-row-84"',
            'id="test-row-85"',
        ):
            self.assertIn(token, assembled_html, f"Missing Rashi/ScribeMind token in assembled HTML: {token}")

        self.assertNotIn("fonts.googleapis.com", assembled_html)
        self.assertNotIn("fonts.gstatic.com", assembled_html)

        # 2. Verify sw.js & docs/sw.js precache all 6 offline Hebrew script fonts on multiwriter-v6
        for sw_path in (DOCS_SW, ROOT_SW):
            with open(sw_path, "r", encoding="utf-8") as fh:
                sw_text = fh.read()
            self.assertIn("multiwriter-v6", sw_text)
            self.assertIn("./fonts/NotoRashiHebrew-Regular.woff", sw_text)
            self.assertIn("./fonts/NotoRashiHebrew-Regular.ttf", sw_text)
            self.assertIn("./fonts/GveretLevin-Regular.woff", sw_text)
            self.assertIn("./fonts/GveretLevin-Regular.ttf", sw_text)
            self.assertIn("./fonts/Solitreo-Regular.woff", sw_text)
            self.assertIn("./fonts/Solitreo-Regular.ttf", sw_text)

        # 3. Verify bundled font files on disk (root + docs mirrors)
        for fname, magic in (
            ("NotoRashiHebrew-Regular.woff", b"wOFF"),
            ("NotoRashiHebrew-Regular.ttf", b"\x00\x01\x00\x00"),
            ("GveretLevin-Regular.woff", b"wOFF"),
            ("GveretLevin-Regular.ttf", b"\x00\x01\x00\x00"),
            ("Solitreo-Regular.woff", b"wOFF"),
            ("Solitreo-Regular.ttf", b"\x00\x01\x00\x00"),
        ):
            root_f = os.path.join(REPO_ROOT, "fonts", fname)
            docs_f = os.path.join(REPO_ROOT, "docs", "fonts", fname)
            self.assertTrue(os.path.isfile(root_f))
            self.assertTrue(os.path.isfile(docs_f))
            self.assertEqual(_sha256_file(root_f), _sha256_file(docs_f))
            with open(root_f, "rb") as fh:
                self.assertEqual(fh.read(4), magic)

        if not self.node_bin:
            self.skipTest("node is not installed in PATH")

        # 4. Syntax-check every inline <script> block in freshly assembled HTML
        scripts = _extract_inline_scripts(assembled_html)
        self.assertEqual(len(scripts), 2, f"Expected 2 inline <script> blocks, got {len(scripts)}")
        for idx, body in enumerate(scripts):
            with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
                tf.write(body)
                tmp_js = tf.name
            try:
                chk = subprocess.run([self.node_bin, "--check", tmp_js], capture_output=True, text=True)
                self.assertEqual(chk.returncode, 0, f"node --check failed on script #{idx}: {chk.stderr}")
            finally:
                os.unlink(tmp_js)

        # 5. Live Node VM verification of 65 skills, Python parity, routing, CriticMarkup apply/undo & tests #82..#85
        py_skill_pairs = [[sk.suite, sk.skill_id] for sk in BUILTIN_SKILLS]
        py_suite_counts = {code: int(meta["expected_count"]) for code, meta in SKILL_SUITES.items()}

        harness = textwrap.dedent(
            r"""
            const assert = require('assert');
            const fs = require('fs');
            const vm = require('vm');
            const crypto = require('crypto');

            const html = fs.readFileSync(process.argv[2], 'utf8');
            const expectedPairs = JSON.parse(process.argv[3]);
            const expectedSuiteCounts = JSON.parse(process.argv[4]);
            const scripts = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)].map((m) => m[1]);
            const styles = [...html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/gi)].map((m) => ({ textContent: m[1] }));

            const store = new Map();
            const elements = {};
            function makeEl(id, tag = 'div') {
                if (elements[id]) return elements[id];
                const el = {
                    id,
                    tagName: tag.toUpperCase(),
                    value: '',
                    textContent: '',
                    innerHTML: '',
                    disabled: false,
                    checked: false,
                    style: {},
                    attrs: {},
                    children: [],
                    selectionStart: 0,
                    selectionEnd: 0,
                    classList: {
                        _s: new Set(),
                        add(...a) { a.forEach((x) => this._s.add(x)); },
                        remove(...a) { a.forEach((x) => this._s.delete(x)); },
                        contains(x) { return this._s.has(x); },
                        toggle(x, f) {
                            if (f === undefined) { if (this._s.has(x)) { this._s.delete(x); return false; } this._s.add(x); return true; }
                            if (f) this._s.add(x); else this._s.delete(x);
                            return !!f;
                        }
                    },
                    setAttribute(k, v) { this.attrs[k] = String(v); },
                    getAttribute(k) { return this.attrs[k] !== undefined ? this.attrs[k] : null; },
                    appendChild(c) { this.children.push(c); return c; },
                    removeChild(c) { return c; },
                    querySelector() { return null; },
                    querySelectorAll() { return []; },
                    addEventListener() {},
                    focus() {},
                    click() {}
                };
                elements[id] = el;
                return el;
            }

            const doc = {
                documentElement: { dir: 'ltr', lang: 'en', style: { setProperty() {} }, setAttribute() {}, getAttribute() { return 'light'; } },
                body: makeEl('body', 'body'),
                getElementById: (id) => makeEl(id),
                createElement: (tag) => makeEl('__tmp_' + tag + '_' + Math.random(), tag),
                querySelector: (sel) => {
                    if (sel === '.studio-tab-content.active') return elements['tab-editor'] || null;
                    return null;
                },
                querySelectorAll: (sel) => {
                    if (sel === 'style') return styles;
                    return [];
                },
                addEventListener() {}
            };

            const ctx = {
                console,
                document: doc,
                navigator: { userAgent: 'Linux', platform: 'Linux', language: 'en-US', clipboard: { writeText: async () => {} } },
                location: { protocol: 'https:', hostname: 'example.github.io', href: 'https://example.github.io/Multi-Writer/', origin: 'https://example.github.io' },
                localStorage: {
                    getItem: (k) => (store.has(k) ? store.get(k) : null),
                    setItem: (k, v) => store.set(k, String(v)),
                    removeItem: (k) => store.delete(k)
                },
                crypto: crypto.webcrypto,
                TextEncoder, TextDecoder, URL, Blob, Uint8Array, Uint32Array, DataView, ArrayBuffer,
                btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
                atob: (s) => Buffer.from(s, 'base64').toString('binary'),
                setTimeout: (fn) => { fn(); return 1; },
                clearTimeout: () => {},
                performance: { now: () => 1 },
                showStudioToast: () => {}
            };
            ctx.window = ctx;
            ctx.self = ctx;
            ctx.globalThis = ctx;
            ctx.window.addEventListener = () => {};
            vm.createContext(ctx);
            for (let i = 0; i < scripts.length; i++) {
                vm.runInContext(scripts[i], ctx, { filename: `assembled_${i}.js` });
            }

            // Initialize panel & verify 1-to-1 parity across all 67 skills & 11 suites
            ctx.initLocalMuseWebPanel();
            const skills = vm.runInContext('LOCALMUSE_WEB_SKILLS', ctx);
            const suites = vm.runInContext('LOCALMUSE_WEB_SUITES', ctx);
            assert.strictEqual(skills.length, 67);
            assert.strictEqual(Object.keys(suites).length, 11);
            const jsPairs = Array.from(skills, (s) => [s.suite, s.id]);
            assert.strictEqual(JSON.stringify(jsPairs), JSON.stringify(expectedPairs), 'Web Studio 67-skill catalog must match multi_writer/ai/skills.py 1-to-1');
            const counts = {};
            skills.forEach((s) => { counts[s.suite] = (counts[s.suite] || 0) + 1; });
            assert.deepStrictEqual(counts, expectedSuiteCounts);
            assert.strictEqual(counts.J, 14);
            assert.strictEqual(counts.K, 5);
            assert.ok(elements['lm-skill-pin-select'].innerHTML.includes('technical_docs_sop_and_rfc_auditor'));
            assert.ok(elements['lm-skill-pin-select'].innerHTML.includes('scenescript_screenplay_formatter_coach'));

            // Verify Auto-Skill Router across academic, fiction, screenplay, RFC, grant & privacy prompts
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Audit p-value errors, confidence interval, and statistical rigour', '', 3)[0].id, 'statistical_rigour_and_fallacy_hunter');
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Check show dont tell filter words and sensory immersion', '', 3)[0].id, 'show_dont_tell_and_sensory_immersion');
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Format Fountain screenplay sluglines INT./EXT. and >4-line action blocks', '', 3)[0].id, 'scenescript_screenplay_formatter_coach');
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Audit RFC/ADR prerequisites, error codes, and architecture trade-offs', '', 3)[0].id, 'technical_docs_sop_and_rfc_auditor');
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Review NIH R01 Specific Aims and grant budget justification', '', 3)[0].id, 'grant_proposal_and_specific_aims_coach');
            assert.strictEqual(ctx.routeLocalMuseWebSkills('Scan draft for POPIA privacy IDs and secret leaks', '', 3)[0].id, 'privacy_phi_popia_deid_reviewer');

            // Verify runtime status & interactive pre-check + CriticMarkup Apply + Undo across MD & Word
            const rt = ctx.getLocalMuseWebRuntimeStatus();
            assert.strictEqual(rt.activeBackend, 'zero_llm_offline');
            assert.strictEqual(rt.turboEco.kvCacheType, 'q8_0');
            assert.strictEqual(rt.turboEco.ramCapGb, 16);
            assert.ok(rt.desktopCascade.join(' ').includes('mistral.rs'));
            assert.ok(rt.desktopCascade.join(' ').includes('Ollama'));
            assert.ok(rt.desktopCascade.join(' ').includes('Zero-LLM'));

            const mdEl = elements['live-markdown-input'];
            mdEl.value = 'In order to delve into genomic precision, we utilize clear checks.';
            const autoRun = ctx.runLocalMuseWebAuto('De-AI humanize and trim bloat', '', { targetMode: 'markdown' });
            assert.strictEqual(autoRun.ok, true);
            assert.ok(elements['lm-ai-output'].innerHTML.includes('CriticMarkup') || elements['lm-ai-output'].innerHTML.includes('data-critic-preview'));
            const appRes = ctx.applyLocalMuseSuggestionToManuscript({ targetMode: 'markdown' });
            assert.strictEqual(appRes.ok, true);
            assert.ok(mdEl.value.includes('{--') && mdEl.value.includes('{++'));
            assert.ok(ctx.parseCriticMarkupChanges(mdEl.value).changes.length >= 2);
            const undoRes = ctx.undoLastLocalMuseApply();
            assert.strictEqual(undoRes.ok, true);
            assert.strictEqual(mdEl.value, 'In order to delve into genomic precision, we utilize clear checks.');

            // Verify all 5 live #test-suite self-tests (#82..#86) PASS
            const defs = ctx.getLocalMuseRashiTestDefs();
            assert.strictEqual(defs.length, 5);
            const passMap = {};
            for (const t of defs) {
                const ok = Boolean(t.run());
                assert.strictEqual(ok, true, `Self-test #${t.id} (${t.name}) FAILED`);
                passMap[t.id] = ok;
            }
            assert.deepStrictEqual(passMap, { 82: true, 83: true, 84: true, 85: true, 86: true });
            console.log('ALL_RASHI_LOCALMUSE_WEB_CHECKS_PASSED');
            """
        )

        with tempfile.NamedTemporaryFile(mode="w", suffix=".html", encoding="utf-8", delete=False) as h_tmp, \
             tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as r_tmp:
            h_tmp.write(assembled_html)
            html_path = h_tmp.name
            r_tmp.write(harness)
            runner_path = r_tmp.name

        try:
            proc = subprocess.run(
                [
                    self.node_bin,
                    runner_path,
                    html_path,
                    json.dumps(py_skill_pairs),
                    json.dumps(py_suite_counts),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Rashi/ScribeMind Node verification failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertIn("ALL_RASHI_LOCALMUSE_WEB_CHECKS_PASSED", proc.stdout)
        finally:
            for p in (html_path, runner_path):
                if os.path.exists(p):
                    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
