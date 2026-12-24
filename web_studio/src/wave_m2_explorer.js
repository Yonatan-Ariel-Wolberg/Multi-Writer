/* ============================================================================
 * Multi-Writer Web Studio — Atlas Explorer: Nested Project Files & SVG Sandbox
 * ============================================================================
 * Module:       web_studio/src/wave_m2_explorer.js
 * Layer / Role: Web Studio (Atlas Explorer & ShieldScan SVG Preview Sandbox)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+, `localStorage`, optional File System Access API
 *               (zero external CDNs)
 *
 * Purpose:
 *   Implements the offline nested project directory tree side panel (`Atlas
 *   Explorer`) supporting in-memory / `localStorage` workspaces and optional
 *   local directory mounting via the browser File System Access API, file
 *   extension routing to studio tabs, and sandboxed SVG preview rendering.
 *
 * Security & Rootless Invariants:
 *   - Bounded filesystem traversal (`M2_MAX_FS_DEPTH = 8`, `M2_MAX_FS_FILES = 400`,
 *     `M2_MAX_FS_FILE_BYTES = 512 KiB`) with hidden/build directory exclusion.
 *   - Strict path normalization (`normalizeProjectRelPath`) blocks `..` traversal,
 *     absolute roots, NUL bytes, and Windows drive prefixes.
 *   - Strict XML allowlist SVG sanitizer (`m2SanitizeSvgAllowlistXml`) strips
 *     active-content elements, event handlers, and unsafe URI attributes before
 *     previewing SVGs; zero dynamic code evaluation and zero premature HTML
 *     script-close tokens.
 *
 * Key Exports (Studio Scope):
 *   - `M2_EXPLORER_STORAGE_KEY`, `M2_SKIP_DIRS`, `M2_DEFAULT_PROJECT_FILES`,
 *     `M2_ALLOWED_SVG_TAGS`, `M2_ALLOWED_SVG_ATTRS`
 *   - `normalizeProjectRelPath`, `routeProjectFileExtension`,
 *     `m2SanitizeSvgAllowlistXml`, `sanitizeSvgForExplorerPreview`,
 *     `buildNestedProjectTreeModel`, `buildProjectFilesTreeHtml`,
 *     `setSidebarExplorerMode`, `getProjectFilesStats`
 * ============================================================================ */
/* @PART:WAVE_M2_TEST_DEFS */
                ,
                { id: 68, run: () => {
                    const snap = snapshotWaveM2ExplorerState();
                    try {
                        const modeFiles = setSidebarExplorerMode("files", { persist: false });
                        const stats = getProjectFilesStats();
                        const html = buildProjectFilesTreeHtml({ query: "" });
                        const requiredDirs = ["frontmatter", "chapters", "appendices", "figures", "tables", "data", "references"];
                        const requiredFiles = [
                            "frontmatter/abstract.tex",
                            "frontmatter/acknowledgements.tex",
                            "chapters/ch1_introduction.md",
                            "chapters/ch2_methods.tex",
                            "chapters/ch3_results.md",
                            "appendices/appendix_a_ethics.tex",
                            "figures/fig1_architecture.mmd",
                            "figures/fig2_pareto.svg",
                            "tables/table1_benchmarks.csv",
                            "data/cohort_metrics.sql",
                            "data/telemetry.csv",
                            "references/library.bib",
                            "main.tex",
                            "README.md",
                            "multiwriter.toml"
                        ];
                        const dirsOk = requiredDirs.every((d) => html.includes(`data-m2-dir="${d}"`));
                        const filesOk = requiredFiles.every((f) => html.includes(`data-m2-path="${f}"`));
                        const collapsed = toggleProjectDir("chapters");
                        const expanded = toggleProjectDir("chapters");
                        const modeBinder = setSidebarExplorerMode("binder", { persist: false });
                        return modeFiles.mode === "files" &&
                            modeBinder.mode === "binder" &&
                            stats.dirCount >= 7 &&
                            stats.fileCount >= 15 &&
                            dirsOk &&
                            filesOk &&
                            collapsed.collapsed === true &&
                            expanded.collapsed === false;
                    } finally {
                        restoreWaveM2ExplorerState(snap);
                    }
                }},
                { id: 69, run: () => {
                    const snap = snapshotWaveM2ExplorerState();
                    try {
                        const filtered = filterProjectFilesTree("methods");
                        const filteredHtml = buildProjectFilesTreeHtml({ query: "methods" });
                        const createdFile = createProjectFile("chapters/ch4_discussion.tex", "\\section{Discussion}\nKey insights.");
                        const createdDir = createProjectDir("appendices/supplementary");
                        const bad1 = createProjectFile("../escape.txt", "blocked");
                        const bad2 = createProjectFile("chapters/../../etc/passwd", "blocked");
                        const bad3 = createProjectFile("/etc/shadow", "blocked");
                        const bad4 = createProjectDir("../outside_dir");
                        const bad5 = createProjectFile("chapters\\..\\..\\evil.tex", "blocked");
                        const bad6 = createProjectFile("%2e%2e/encoded_escape.md", "blocked");
                        const bad7 = createProjectFile("%252e%252e/double_encoded.md", "blocked");
                        const bad8 = createProjectFile("~/home_escape.tex", "blocked");
                        const bad9 = createProjectDir("~/outside_home_dir");
                        const persistedRaw = typeof safeStorageGet === "function" ? safeStorageGet(M2_EXPLORER_STORAGE_KEY) : null;
                        const persistedOk = Boolean(persistedRaw && persistedRaw.includes("chapters/ch4_discussion.tex") && persistedRaw.includes("appendices/supplementary"));
                        return filtered.matchedFiles >= 1 &&
                            filteredHtml.includes("chapters/ch2_methods.tex") &&
                            !filteredHtml.includes("tables/table1_benchmarks.csv") &&
                            createdFile.ok === true &&
                            createdFile.path === "chapters/ch4_discussion.tex" &&
                            createdDir.ok === true &&
                            createdDir.path === "appendices/supplementary" &&
                            bad1.ok === false &&
                            bad2.ok === false &&
                            bad3.ok === false &&
                            bad4.ok === false &&
                            bad5.ok === false &&
                            bad6.ok === false &&
                            bad7.ok === false &&
                            bad8.ok === false &&
                            bad9.ok === false &&
                            persistedOk;
                    } finally {
                        restoreWaveM2ExplorerState(snap);
                    }
                }},
                { id: 70, run: () => {
                    const snap = snapshotWaveM2ExplorerState();
                    try {
                        const rTex = openProjectFile("frontmatter/abstract.tex");
                        const lxEl = document.getElementById("live-latex-input");
                        const texLoaded = !lxEl || lxEl.value.includes("Abstract");

                        const rMd = openProjectFile("chapters/ch1_introduction.md");
                        const mdEl = document.getElementById("live-markdown-input");
                        const mdLoaded = !mdEl || mdEl.value.includes("Introduction");
                        if (mdEl) {
                            mdEl.value = "# Chapter 1: Updated Introduction\nPersisted edit check.";
                            syncActiveProjectFileFromEditor("editor");
                        }
                        const savedRaw = typeof safeStorageGet === "function" ? safeStorageGet(M2_EXPLORER_STORAGE_KEY) : "";
                        const editPersisted = !mdEl || ((m2ProjectFiles["chapters/ch1_introduction.md"] || "").includes("Persisted edit check.") &&
                            String(savedRaw || "").includes("Persisted edit check."));

                        const rCsv = openProjectFile("tables/table1_benchmarks.csv");
                        const rSql = openProjectFile("data/cohort_metrics.sql");
                        const rBib = openProjectFile("references/library.bib");
                        const rMmd = openProjectFile("figures/fig1_architecture.mmd");
                        const rSvg = openProjectFile("figures/fig2_pareto.svg");
                        const rDocxMeta = routeProjectFileExtension("chapters/manuscript.docx");

                        const xssPath = "chapters/<img src=x onerror=alert(1)>.md";
                        const xssCreate = createProjectFile(xssPath, "<script>alert(1)<" + "/script>\nSafe body");
                        const xssHtml = buildProjectFilesTreeHtml({ query: "" });
                        const svgProbes = [
                            "<svg/onload=void(0)><rect width=\"10\" height=\"10\"/></svg>",
                            "<svg><script>void(0)<" + "/script ><rect width=\"10\" height=\"10\"/></svg>",
                            "<svg><img/onerror=void(0)><animate/onbegin=void(0)><foreignObject><iframe></iframe></foreignObject ><use href=\"data:image/svg+xml,x\"/><a href=\"&#106;avascript:void(0)\"><text>bad</text></a></svg>"
                        ];
                        const svgSanitizedOk = svgProbes.every((probe) => {
                            const clean = sanitizeSvgForExplorerPreview(probe).toLowerCase();
                            return !clean.includes("<script") &&
                                !clean.includes("onload") &&
                                !clean.includes("onerror") &&
                                !clean.includes("onbegin") &&
                                !clean.includes("<foreignobject") &&
                                !clean.includes("<iframe") &&
                                !clean.includes("<use") &&
                                !clean.includes("javascript:") &&
                                !clean.includes("data:image/svg+xml");
                        });
                        const xssSafe = xssCreate.ok === true &&
                            !xssHtml.includes("<img") &&
                            !xssHtml.includes("<script") &&
                            xssHtml.includes("&lt;img src=x onerror=alert(1)&gt;.md") &&
                            svgSanitizedOk;

                        return rTex.ok && rTex.route === "latex" && rTex.studioTab === "latex" && texLoaded &&
                            rMd.ok && rMd.route === "markdown" && rMd.studioTab === "editor" && mdLoaded && editPersisted &&
                            rCsv.ok && rCsv.route === "datastudio" && rCsv.studioTab === "datastudio" &&
                            rSql.ok && rSql.route === "sql" && rSql.studioTab === "datastudio" &&
                            rBib.ok && rBib.route === "references" && rBib.studioTab === "zotero" &&
                            rMmd.ok && rMmd.route === "diagram" && rMmd.studioTab === "editor" &&
                            rSvg.ok && rSvg.route === "preview" && rSvg.studioTab === "assetshelf" &&
                            rDocxMeta.route === "word" && rDocxMeta.studioTab === "docx" &&
                            xssSafe;
                    } finally {
                        restoreWaveM2ExplorerState(snap);
                    }
                }},
                { id: 71, run: () => {
                    const locales = ["en", "es", "fr", "de", "ar", "he"];
                    const m2Keys = [
                        "m2_tab_binder",
                        "m2_tab_project_files",
                        "m2_topbar_files",
                        "m2_explorer_heading",
                        "m2_search_placeholder",
                        "m2_btn_new_file",
                        "m2_btn_new_dir",
                        "m2_btn_open_folder",
                        "m2_count_dirs",
                        "m2_count_files"
                    ];
                    const allPresent = locales.every((loc) =>
                        WEB_I18N_CATALOG[loc] && m2Keys.every((k) => typeof WEB_I18N_CATALOG[loc][k] === "string" && WEB_I18N_CATALOG[loc][k].length > 0)
                    );
                    const nonEnDistinct = ["es", "fr", "de", "ar", "he"].every((loc) => {
                        const diff = m2Keys.filter((k) => WEB_I18N_CATALOG[loc][k] !== WEB_I18N_CATALOG.en[k]);
                        return diff.length >= 8;
                    });
                    const prevLoc = webCurrentLocale;
                    const arRes = applyWebLocale("ar", false);
                    const heRes = applyWebLocale("he", false);
                    const enRes = applyWebLocale("en", false);
                    if (prevLoc && prevLoc !== "en") applyWebLocale(prevLoc, false);
                    const hasFolderApi = typeof openLocalProjectFolder === "function";
                    return allPresent && nonEnDistinct && arRes.isRtl === true && heRes.isRtl === true && enRes.isRtl === false && hasFolderApi;
                }}
/* @END:WAVE_M2_TEST_DEFS */

        // =====================================================================
        // Wave M2: Overleaf / VS Code-Style Physical Project Files & Nested
        // Directory Tree Side Panel (Offline + localStorage + File System Access)
        // =====================================================================

        const M2_EXPLORER_STORAGE_KEY = "mw_web_project_explorer_v1";
        const M2_SKIP_DIRS = new Set([
            ".git", "__pycache__", ".venv", "venv", "node_modules",
            ".pytest_cache", ".mypy_cache", ".ruff_cache",
            "dist", "build", ".tox", ".eggs"
        ]);
        const M2_MAX_FS_DEPTH = 8;
        const M2_MAX_FS_FILES = 400;
        const M2_MAX_FS_FILE_BYTES = 512 * 1024;

        const M2_DEFAULT_PROJECT_FILES = Object.freeze({
            "frontmatter/abstract.tex": [
                "\\chapter*{Abstract}",
                "\\addcontentsline{toc}{chapter}{Abstract}",
                "",
                "This monograph presents an offline-first multi-modal authoring workflow uniting",
                "structured LaTeX typesetting, Markdown drafting, tabular data analysis, and",
                "reproducible citation management inside a single air-gapped studio.",
                "",
                "\\begin{equation}",
                "F_1 = \\frac{2 \\cdot \\text{Precision} \\cdot \\text{Recall}}{\\text{Precision} + \\text{Recall}}",
                "\\end{equation}"
            ].join("\n"),

            "frontmatter/acknowledgements.tex": [
                "\\chapter*{Acknowledgements}",
                "\\addcontentsline{toc}{chapter}{Acknowledgements}",
                "",
                "We gratefully acknowledge the research colleagues, open-source maintainers,",
                "and peer reviewers whose constructive feedback strengthened this methodology."
            ].join("\n"),

            "chapters/ch1_introduction.md": [
                "# Chapter 1: Introduction {#sec_intro}",
                "",
                "Modern scientific and technical authors frequently split manuscripts across",
                "LaTeX chapters, Markdown drafts, statistical tables, SQL queries, and vector",
                "diagrams [@hawking1988].",
                "",
                "## Research Objectives",
                "",
                "1. Unify multi-file academic project navigation in a collapsible nested directory tree.",
                "2. Preserve strict offline reproducibility with zero external CDN dependencies.",
                "3. Maintain full bidirectional fidelity across LaTeX, Markdown, Word, CSV, SQL, and BibTeX."
            ].join("\n"),

            "chapters/ch2_methods.tex": [
                "\\documentclass[12pt,a4paper]{article}",
                "\\usepackage{amsmath,booktabs,hyperref}",
                "\\begin{document}",
                "\\section{Chapter 2: Methodology}\\label{sec_methods}",
                "All analyses were executed offline using deterministic workflows.",
                "The composite evaluation metric combines precision and recall via:",
                "\\begin{equation}",
                "S_{\\text{composite}} = \\alpha \\cdot F_1 + (1 - \\alpha) \\cdot \\text{MCC}",
                "\\end{equation}",
                "\\begin{table}[htbp]",
                "\\centering",
                "\\caption{Summary of experimental benchmark settings.}",
                "\\begin{tabular}{lcc}",
                "\\toprule",
                "Pipeline & Precision & Recall \\\\",
                "\\midrule",
                "Baseline A & 0.820 & 0.790 \\\\",
                "Ensemble B & 0.910 & 0.890 \\\\",
                "Multi-Writer Core & 0.960 & 0.940 \\\\",
                "\\bottomrule",
                "\\end{tabular}",
                "\\end{table}",
                "\\end{document}"
            ].join("\n"),

            "chapters/ch3_results.md": [
                "# Chapter 3: Empirical Results {#sec_results}",
                "",
                "Benchmark evaluations across the validation corpus demonstrate consistent",
                "gains in both sensitivity and precision.",
                "",
                "| Pipeline | Precision | Recall | F1 Score |",
                "| :--- | :---: | :---: | :---: |",
                "| Baseline A | 0.820 | 0.790 | 0.805 |",
                "| Ensemble B | 0.910 | 0.890 | 0.900 |",
                "| Multi-Writer Core | 0.960 | 0.940 | 0.950 |",
                "",
                "See `tables/table1_benchmarks.csv` and `figures/fig2_pareto.svg` for full metrics."
            ].join("\n"),

            "appendices/appendix_a_ethics.tex": [
                "\\documentclass[12pt,a4paper]{article}",
                "\\begin{document}",
                "\\section*{Appendix A: Governance \\& Reproducibility Protocol}",
                "All datasets processed within this workspace remain strictly local and",
                "de-identified prior to export. Pre-flight privacy screening verifies zero",
                "sensitive identifiers or credentials before manuscript distribution.",
                "\\end{document}"
            ].join("\n"),

            "figures/fig1_architecture.mmd": [
                "flowchart LR",
                "    A[Project Directory Tree] --> B[Extension Router]",
                "    B --> C[LaTeX & Markdown Editors]",
                "    B --> D[Data Studio & Offline SQL]",
                "    B --> E[BibTeX & Vector Preview]"
            ].join("\n"),

            "figures/fig2_pareto.svg": [
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 220" width="420" height="220" role="img" aria-label="Pareto Frontier Benchmark">',
                '  <rect x="0" y="0" width="420" height="220" rx="8" fill="#fdfcf9" stroke="#dad6cc"/>',
                '  <text x="210" y="24" text-anchor="middle" font-family="sans-serif" font-size="13" font-weight="700" fill="#171a20">Precision-Recall Pareto Frontier</text>',
                '  <line x1="56" y1="184" x2="388" y2="184" stroke="#5b626e" stroke-width="1.5"/>',
                '  <line x1="56" y1="42" x2="56" y2="184" stroke="#5b626e" stroke-width="1.5"/>',
                '  <polyline points="96,152 210,104 342,60" fill="none" stroke="#2b64a8" stroke-width="2.5"/>',
                '  <circle cx="96" cy="152" r="5" fill="#b57415"/>',
                '  <circle cx="210" cy="104" r="5" fill="#0e7490"/>',
                '  <circle cx="342" cy="60" r="6" fill="#1f845a"/>',
                '  <text x="96" y="170" text-anchor="middle" font-family="sans-serif" font-size="10" fill="#23262c">Baseline A</text>',
                '  <text x="210" y="122" text-anchor="middle" font-family="sans-serif" font-size="10" fill="#23262c">Ensemble B</text>',
                '  <text x="336" y="50" text-anchor="middle" font-family="sans-serif" font-size="10" font-weight="700" fill="#166544">Multi-Writer (0.95 F1)</text>',
                '  <text x="222" y="206" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#5b626e">Recall</text>',
                '</svg>'
            ].join("\n"),

            "tables/table1_benchmarks.csv": [
                "Pipeline,Precision,Recall,F1_Score,Latency_ms",
                "Baseline_A,0.820,0.790,0.805,48.2",
                "Ensemble_B,0.910,0.890,0.900,31.5",
                "MultiWriter_Core,0.960,0.940,0.950,12.4"
            ].join("\n"),

            "data/cohort_metrics.sql": [
                "SELECT Department, Employees, Budget, Growth_Pct",
                "FROM financials",
                "WHERE Budget >= 450000",
                "ORDER BY Budget DESC",
                "LIMIT 5"
            ].join("\n"),

            "data/telemetry.csv": [
                "Sector,Latency_ms,Throughput_ops,Efficiency_Pct",
                "Alpha,12.4,4800,96.2",
                "Beta,15.1,4250,93.8",
                "Gamma,10.8,5120,97.5",
                "Delta,14.2,4410,94.9"
            ].join("\n"),

            "references/library.bib": [
                "@book{hawking1988,",
                "  title = {{A Brief History of Time}},",
                "  author = {Hawking, Stephen W.},",
                "  publisher = {Bantam Books},",
                "  year = {1988}",
                "}",
                "",
                "@article{shannon1948,",
                "  title = {{A Mathematical Theory of Communication}},",
                "  author = {Shannon, Claude E.},",
                "  journal = {Bell System Technical Journal},",
                "  year = {1948},",
                "  volume = {27},",
                "  pages = {379-423}",
                "}"
            ].join("\n"),

            "main.tex": [
                "\\documentclass[12pt,a4paper]{report}",
                "\\usepackage{amsmath,booktabs,graphicx,hyperref}",
                "\\title{Offline Multi-Modal Scientific Authoring}",
                "\\author{Research Author}",
                "\\date{\\today}",
                "\\begin{document}",
                "\\maketitle",
                "\\include{frontmatter/abstract}",
                "\\include{frontmatter/acknowledgements}",
                "\\tableofcontents",
                "\\include{chapters/ch2_methods}",
                "\\include{appendices/appendix_a_ethics}",
                "\\bibliographystyle{plain}",
                "\\bibliography{references/library}",
                "\\end{document}"
            ].join("\n"),

            "README.md": [
                "# Multi-Writer Project Workspace",
                "",
                "Structured offline academic project layout:",
                "",
                "- `frontmatter/` — Abstract and acknowledgements (`abstract.tex`, `acknowledgements.tex`)",
                "- `chapters/` — Manuscript chapters (`ch1_introduction.md`, `ch2_methods.tex`, `ch3_results.md`)",
                "- `appendices/` — Supplementary ethics & governance appendices",
                "- `figures/` — Mermaid diagrams (`.mmd`) and vector graphics (`.svg`)",
                "- `tables/` — Structured benchmark tables (`.csv`)",
                "- `data/` — Read-only SQL queries and telemetry datasets",
                "- `references/` — BibTeX citation database (`library.bib`)"
            ].join("\n"),

            "multiwriter.toml": [
                "[project]",
                'name = "Multi-Writer Research Project"',
                'version = "1.0.0"',
                'main = "main.tex"',
                "",
                "[directories]",
                'frontmatter = "frontmatter"',
                'chapters = "chapters"',
                'appendices = "appendices"',
                'figures = "figures"',
                'tables = "tables"',
                'data = "data"',
                'references = "references"'
            ].join("\n")
        });

        const M2_DEFAULT_EMPTY_DIRS = Object.freeze([]);

        // Runtime State
        let m2SidebarMode = "binder"; // "binder" | "files"
        let m2ProjectFiles = Object.assign({}, M2_DEFAULT_PROJECT_FILES);
        let m2ProjectDirs = new Set(M2_DEFAULT_EMPTY_DIRS);
        let m2CollapsedDirs = new Set();
        let m2ActiveFilePath = null;
        let m2ActiveFileWrappedMermaid = false;
        let m2SearchQuery = "";
        let m2InlineCreateKind = null; // "file" | "dir" | null
        let m2LocalRootName = null;
        let m2LocalRootHandle = null;
        let m2LocalFileHandles = {};
        let m2ExplorerInitialized = false;
        let m2SuppressEditorSync = false;

        function m2EscapeHtml(raw) {
            return String(raw == null ? "" : raw)
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        }

        function m2T(key, fallback) {
            try {
                const loc = typeof webCurrentLocale === "string" && WEB_I18N_CATALOG && WEB_I18N_CATALOG[webCurrentLocale]
                    ? webCurrentLocale
                    : "en";
                const dict = WEB_I18N_CATALOG && WEB_I18N_CATALOG[loc];
                if (dict && typeof dict[key] === "string" && dict[key].length > 0) {
                    return dict[key];
                }
            } catch (_) {}
            return fallback;
        }

        function normalizeProjectRelPath(rawPath, opts = {}) {
            const isDir = Boolean(opts && opts.isDir);
            const raw = String(rawPath == null ? "" : rawPath).trim();
            if (!raw) {
                return { ok: false, path: "", segments: [], error: "Path cannot be empty." };
            }
            if (/[\u0000-\u001F\u007F]/.test(raw)) {
                return { ok: false, path: "", segments: [], error: "Control characters are not permitted in paths." };
            }
            // Iteratively decode percent-encoded sequences (catches %2e%2e, %252e%252e, %7e/, etc.)
            let decodedProbe = raw;
            for (let pass = 0; pass < 4; pass++) {
                const next = decodedProbe.replace(/%([0-9a-fA-F]{2})/g, (_m, hex) => {
                    const code = parseInt(hex, 16);
                    return Number.isFinite(code) ? String.fromCharCode(code) : _m;
                });
                if (next === decodedProbe) break;
                decodedProbe = next;
            }
            if (/%2e/i.test(raw) || /%2f/i.test(raw) || /%5c/i.test(raw) || /%2e/i.test(decodedProbe) || /%2f/i.test(decodedProbe) || /%5c/i.test(decodedProbe)) {
                return { ok: false, path: "", segments: [], error: "Encoded path traversal sequences are rejected." };
            }
            if (/[\u0000-\u001F\u007F]/.test(decodedProbe)) {
                return { ok: false, path: "", segments: [], error: "Encoded control characters are rejected." };
            }
            const unifiedRaw = raw.replace(/\\/g, "/");
            const unifiedDecoded = decodedProbe.replace(/\\/g, "/");
            for (const cand of [unifiedRaw, unifiedDecoded]) {
                if (cand.startsWith("/") || cand.startsWith("~") || /^[A-Za-z]:/.test(cand)) {
                    return { ok: false, path: "", segments: [], error: "Absolute or home-prefixed paths are rejected; use a project-relative path." };
                }
                const probeParts = cand.split("/");
                for (let j = 0; j < probeParts.length; j++) {
                    const pseg = probeParts[j].trim();
                    if (pseg === "." || pseg === "..") {
                        return { ok: false, path: "", segments: [], error: "Path traversal ('..' or '.') is strictly rejected." };
                    }
                }
            }
            const stripped = isDir ? unifiedRaw.replace(/\/+$/, "") : unifiedRaw;
            if (!stripped || stripped.endsWith("/")) {
                return { ok: false, path: "", segments: [], error: isDir ? "Directory path cannot be empty." : "File path must include a filename." };
            }
            const parts = stripped.split("/");
            const cleanSegments = [];
            for (let i = 0; i < parts.length; i++) {
                const seg = parts[i].trim();
                if (!seg) {
                    return { ok: false, path: "", segments: [], error: "Empty path segment is not allowed." };
                }
                if (seg === "." || seg === "..") {
                    return { ok: false, path: "", segments: [], error: "Path traversal ('..' or '.') is strictly rejected." };
                }
                cleanSegments.push(seg);
            }
            return { ok: true, path: cleanSegments.join("/"), segments: cleanSegments, error: "" };
        }

        function getFileExtension(pathStr) {
            const base = String(pathStr || "").split("/").pop() || "";
            const dotIdx = base.lastIndexOf(".");
            if (dotIdx <= 0 || dotIdx === base.length - 1) return "";
            return base.slice(dotIdx).toLowerCase();
        }

        function routeProjectFileExtension(pathStr) {
            const ext = getFileExtension(pathStr);
            if ([".tex", ".sty", ".cls", ".ltx"].includes(ext)) {
                return { route: "latex", studioTab: "latex", badge: ext.slice(1).toUpperCase(), badgeClass: "m2-badge-tex", icon: "📐" };
            }
            if ([".md", ".markdown", ".txt", ".rst"].includes(ext)) {
                return { route: "markdown", studioTab: "editor", badge: ext === ".markdown" ? "MD" : ext.slice(1).toUpperCase(), badgeClass: "m2-badge-md", icon: "📝" };
            }
            if ([".docx", ".odt", ".rtf"].includes(ext)) {
                return { route: "word", studioTab: "docx", badge: ext.slice(1).toUpperCase(), badgeClass: "m2-badge-word", icon: "📄" };
            }
            if ([".csv", ".tsv", ".xlsx", ".xls", ".parquet"].includes(ext)) {
                return { route: "datastudio", studioTab: "datastudio", badge: ext.slice(1).toUpperCase(), badgeClass: "m2-badge-data", icon: "📊" };
            }
            if ([".sql", ".sqlite", ".sqlite3", ".db"].includes(ext)) {
                return { route: "sql", studioTab: "datastudio", badge: "SQL", badgeClass: "m2-badge-sql", icon: "🗄️" };
            }
            if ([".bib", ".ris", ".csl"].includes(ext)) {
                return { route: "references", studioTab: "zotero", badge: ext.slice(1).toUpperCase(), badgeClass: "m2-badge-bib", icon: "📚" };
            }
            if ([".mmd", ".mermaid"].includes(ext)) {
                return { route: "diagram", studioTab: "editor", badge: "MMD", badgeClass: "m2-badge-vis", icon: "🔀" };
            }
            if ([".svg", ".png", ".jpg", ".jpeg"].includes(ext)) {
                return { route: "preview", studioTab: "assetshelf", badge: ext.slice(1).toUpperCase(), badgeClass: "m2-badge-vis", icon: "🖼" };
            }
            if (ext === ".ipynb") {
                return { route: "notebook", studioTab: "notebook", badge: "IPYNB", badgeClass: "m2-badge-data", icon: "📓" };
            }
            if (ext === ".pptx") {
                return { route: "slides", studioTab: "slides", badge: "PPTX", badgeClass: "m2-badge-vis", icon: "🎞" };
            }
            const label = ext ? ext.slice(1).toUpperCase().slice(0, 5) : "FILE";
            return { route: "code", studioTab: "editor", badge: label, badgeClass: "m2-badge-cfg", icon: "⚙" };
        }

        const M2_ALLOWED_SVG_TAGS = new Set([
            "svg", "g", "defs", "title", "desc",
            "rect", "circle", "ellipse", "line", "polyline", "polygon", "path",
            "text", "tspan",
            "lineargradient", "radialgradient", "stop",
            "clippath", "mask", "pattern", "marker", "symbol", "switch"
        ]);

        const M2_ALLOWED_SVG_ATTRS = new Set([
            "xmlns", "viewbox", "width", "height",
            "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
            "d", "points", "fill", "fill-opacity", "fill-rule",
            "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin", "stroke-dasharray",
            "opacity", "transform",
            "font-family", "font-size", "font-weight", "font-style", "text-anchor", "dominant-baseline", "dx", "dy",
            "offset", "stop-color", "stop-opacity", "gradientunits", "gradienttransform",
            "role", "aria-label", "id", "class", "preserveaspectratio",
            "markerwidth", "markerheight", "refx", "refy", "orient", "clip-path", "mask"
        ]);

        const M2_RAW_DROP_TO_EOF_TAGS = new Set(["script", "style"]);
        const M2_FORBIDDEN_SVG_ATTRS = new Set([
            "base", "xml:base", "manifest", "profile", "srcset", "poster", "ping",
            "background", "codebase", "archive", "longdesc", "usemap", "dynsrc", "lowsrc",
            "formaction", "action"
        ]);
        const M2_FORBIDDEN_SVG_TAGS = new Set([
            "script", "foreignobject", "iframe", "frame", "frameset",
            "object", "embed", "applet", "style", "handler", "listener",
            "set", "animate", "animatemotion", "animatetransform", "animatecolor", "discard",
            "audio", "video", "canvas", "form", "input", "button", "textarea", "select",
            "meta", "link", "base", "template", "noscript", "use", "image", "feimage", "mpath", "img",
            "html", "head", "body", "table", "thead", "tbody", "tfoot", "tr", "td", "th",
            "source", "track", "picture", "area", "param", "bgsound", "marquee", "isindex", "portal"
        ]);

        const M2_SVG_CSS_IMAGE_SET_RE = /(?:-(?:webkit|moz|o|ms)-)?(?:image-set|image|cross-fade|element)\s*\(/i;
        const M2_SVG_CSS_SRC_RE = /(?:^|[^a-z0-9_-])src\s*\(/i;
        const M2_SVG_CSS_PRESENTATION_ATTRS = new Set([
            "fill", "stroke", "filter", "backdrop-filter", "clip-path", "mask",
            "marker", "marker-start", "marker-mid", "marker-end",
            "cursor", "shape-inside", "shape-subtract", "shape-outside", "offset-path",
            "background", "background-image", "background-color",
            "list-style", "list-style-image", "content", "border-image", "border-image-source",
            "mask-image", "color-profile", "stop-color", "flood-color", "lighting-color", "color"
        ]);

        function _m2DecodeEntitiesRaw(val) {
            return String(val == null ? "" : val)
                .replace(/&#x([0-9a-f]+);?/gi, (_m, hex) => {
                    const cp = parseInt(hex, 16);
                    return Number.isFinite(cp) && cp >= 0 && cp <= 0x10FFFF ? String.fromCodePoint(cp) : "";
                })
                .replace(/&#([0-9]+);?/g, (_m, dec) => {
                    const cp = parseInt(dec, 10);
                    return Number.isFinite(cp) && cp >= 0 && cp <= 0x10FFFF ? String.fromCodePoint(cp) : "";
                })
                .replace(/&colon;/gi, ":")
                .replace(/&tab;/gi, "\t")
                .replace(/&newline;/gi, "\n")
                .replace(/&lpar;/gi, "(")
                .replace(/&rpar;/gi, ")")
                .replace(/&bsol;/gi, "\\")
                .replace(/&sol;/gi, "/")
                .replace(/&ast;/gi, "*")
                .replace(/&num;/gi, "#")
                .replace(/&commat;/gi, "@");
        }

        function m2DecodeEntitiesForProbe(val) {
            return _m2DecodeEntitiesRaw(val)
                .replace(/[\u0000-\u0020\u007F]+/g, "")
                .toLowerCase();
        }

        function _m2StripCssCommentsLinear(str) {
            const s = String(str == null ? "" : str);
            let idx = s.indexOf("/*");
            if (idx === -1) return s;
            const out = [];
            const len = s.length;
            let pos = 0;
            while (idx !== -1) {
                if (idx > pos) out.push(s.slice(pos, idx));
                const endIdx = s.indexOf("*/", idx + 2);
                if (endIdx === -1) {
                    pos = len;
                    break;
                }
                pos = endIdx + 2;
                idx = s.indexOf("/*", pos);
            }
            if (pos < len) out.push(s.slice(pos));
            return out.join("");
        }

        function _m2DecodeCssEscapesLinear(str) {
            const s = String(str == null ? "" : str);
            if (!s.includes("\\")) return s;
            const len = s.length;
            const out = [];
            let i = 0;
            while (i < len) {
                const bs = s.indexOf("\\", i);
                if (bs === -1) {
                    out.push(s.slice(i));
                    break;
                }
                if (bs > i) out.push(s.slice(i, bs));
                const k = bs + 1;
                if (k >= len) break;
                let hexEnd = k;
                while (hexEnd < len && hexEnd - k < 6) {
                    const ch = s.charCodeAt(hexEnd);
                    const isHex = (ch >= 48 && ch <= 57) || (ch >= 65 && ch <= 70) || (ch >= 97 && ch <= 102);
                    if (!isHex) break;
                    hexEnd++;
                }
                if (hexEnd > k) {
                    const cp = parseInt(s.slice(k, hexEnd), 16);
                    if (Number.isFinite(cp) && cp > 0 && cp <= 0x10FFFF) {
                        out.push(String.fromCodePoint(cp));
                    }
                    i = hexEnd;
                    if (i < len) {
                        if (s[i] === "\r" && i + 1 < len && s[i + 1] === "\n") i += 2;
                        else if (s[i] === " " || s[i] === "\t" || s[i] === "\n" || s[i] === "\r" || s[i] === "\f") i += 1;
                    }
                } else {
                    out.push(s[k]);
                    i = k + 1;
                }
            }
            return out.join("");
        }

        function _m2BuildCssNormalizedProbes(decoded) {
            const baseCompact = decoded.replace(/[\u0000-\u0020\u007F]+/g, "").toLowerCase();
            if (!decoded.includes("/*") && !decoded.includes("\\")) {
                return [{ raw: decoded, compact: baseCompact }];
            }
            const s1 = _m2StripCssCommentsLinear(decoded);
            const d1 = _m2DecodeCssEscapesLinear(s1);
            const s1b = _m2StripCssCommentsLinear(d1);
            const d1b = _m2DecodeCssEscapesLinear(s1b);
            const d2 = _m2DecodeCssEscapesLinear(decoded);
            const s2 = _m2StripCssCommentsLinear(d2);
            const d2b = _m2DecodeCssEscapesLinear(s2);
            const s2b = _m2StripCssCommentsLinear(d2b);
            const seen = new Set([decoded]);
            const variants = [{ raw: decoded, compact: baseCompact }];
            for (const v of [s1, d1, s1b, d1b, d2, s2, d2b, s2b]) {
                if (!seen.has(v)) {
                    seen.add(v);
                    variants.push({ raw: v, compact: v.replace(/[\u0000-\u0020\u007F]+/g, "").toLowerCase() });
                }
            }
            return variants;
        }

        function _m2IsSvgCssPresentationAttr(attrNorm, attrLocal) {
            return (
                M2_SVG_CSS_PRESENTATION_ATTRS.has(attrNorm) ||
                M2_SVG_CSS_PRESENTATION_ATTRS.has(attrLocal) ||
                attrLocal.startsWith("marker") ||
                attrLocal.startsWith("background") ||
                attrLocal.startsWith("mask-") ||
                attrLocal.startsWith("shape-")
            );
        }

        function m2IsSafeSvgAttrValue(attrLower, rawVal) {
            const val = String(rawVal == null ? "" : rawVal);
            const attrNorm = String(attrLower == null ? "" : attrLower).toLowerCase();
            const attrLocal = attrNorm.includes(":") ? attrNorm.slice(attrNorm.lastIndexOf(":") + 1) : attrNorm;
            if (attrNorm.startsWith("on") || attrLocal.startsWith("on")) {
                return false;
            }
            if (M2_FORBIDDEN_SVG_ATTRS.has(attrNorm) || M2_FORBIDDEN_SVG_ATTRS.has(attrLocal)) {
                return false;
            }
            if (attrNorm === "xmlns") {
                return val.trim() === "http://www.w3.org/2000/svg";
            }
            if (attrNorm === "style") {
                return false;
            }
            const decoded = _m2DecodeEntitiesRaw(val);
            const probe = decoded.replace(/[\u0000-\u0020\u007F]+/g, "").toLowerCase();
            if (
                probe.includes("javascript:") ||
                probe.includes("vbscript:") ||
                probe.includes("data:") ||
                probe.includes("blob:") ||
                probe.includes("file:") ||
                probe.includes("expression(") ||
                probe.includes("@import")
            ) {
                return false;
            }
            if (attrNorm === "href" || attrNorm === "xlink:href" || attrLocal === "href" || attrLocal === "src") {
                if (/[\u0000-\u001F\u007F]/.test(val)) return false;
                const trimmed = val.trim();
                const isSafeFragment = /^#[A-Za-z_][A-Za-z0-9_.:-]*$/.test(trimmed) && /^#[a-z_][a-z0-9_.:-]*$/.test(probe);
                const isSafeHttp = /^https?:\/\/[^\s<>"'`\\]+$/i.test(trimmed) && (probe.startsWith("http://") || probe.startsWith("https://"));
                return isSafeFragment || isSafeHttp;
            }

            const isPresentationAttr = _m2IsSvgCssPresentationAttr(attrNorm, attrLocal);
            const hasCssObfuscation =
                val.includes("\\") ||
                decoded.includes("\\") ||
                val.includes("/*") ||
                decoded.includes("/*");
            if (isPresentationAttr && hasCssObfuscation) {
                return false;
            }

            const cssProbes = _m2BuildCssNormalizedProbes(decoded);
            let sawUrl = false;
            for (let p = 0; p < cssProbes.length; p++) {
                const { raw, compact } = cssProbes[p];
                if (
                    compact.includes("javascript:") ||
                    compact.includes("vbscript:") ||
                    compact.includes("data:") ||
                    compact.includes("blob:") ||
                    compact.includes("file:") ||
                    compact.includes("expression(") ||
                    compact.includes("image-set(") ||
                    M2_SVG_CSS_IMAGE_SET_RE.test(compact) ||
                    M2_SVG_CSS_IMAGE_SET_RE.test(raw) ||
                    compact.includes("@import") ||
                    compact.includes("behavior:") ||
                    compact.includes("binding:") ||
                    (isPresentationAttr && (
                        compact.includes("http://") ||
                        compact.includes("https://") ||
                        compact.startsWith("//") ||
                        M2_SVG_CSS_SRC_RE.test(raw) ||
                        M2_SVG_CSS_SRC_RE.test(compact)
                    ))
                ) {
                    return false;
                }
                if (compact.includes("url(")) {
                    sawUrl = true;
                    if (!/^url\(#[a-z_][a-z0-9_.:-]*\)$/i.test(compact)) {
                        return false;
                    }
                }
            }
            if (sawUrl && !/^url\(#[a-z_][a-z0-9_.:-]*\)$/i.test(probe)) {
                return false;
            }
            return true;
        }

        function _m2FindRawBlockCloseEnd(lower, startIdx, localTag) {
            const len = lower.length;
            let scan = startIdx;
            while (scan < len) {
                const closePos = lower.indexOf("</", scan);
                if (closePos === -1) return len;
                let k = closePos + 2;
                while (k < len && (lower[k] === " " || lower[k] === "\t" || lower[k] === "\n" || lower[k] === "\r")) k++;
                const nameStart = k;
                while (k < len && /[a-z0-9_.:-]/.test(lower[k])) k++;
                const fullName = lower.slice(nameStart, k);
                const localName = fullName.includes(":") ? fullName.slice(fullName.lastIndexOf(":") + 1) : fullName;
                if (localName === localTag) {
                    const gt = lower.indexOf(">", k);
                    return gt === -1 ? len : gt + 1;
                }
                scan = closePos + 2;
            }
            return len;
        }

        function _m2ParseTagAttrs(src, attrStart, attrEnd) {
            const attrs = [];
            let i = attrStart;
            let selfClose = false;
            while (i < attrEnd) {
                while (i < attrEnd && (src[i] === " " || src[i] === "\t" || src[i] === "\n" || src[i] === "\r" || src[i] === "/")) {
                    if (src[i] === "/" && i === attrEnd - 1) selfClose = true;
                    i++;
                }
                if (i >= attrEnd) break;
                const nStart = i;
                while (i < attrEnd && !/[\s=/>"'<]/.test(src[i])) i++;
                const name = src.slice(nStart, i);
                if (!name) {
                    i++;
                    continue;
                }
                while (i < attrEnd && /\s/.test(src[i])) i++;
                let value = "";
                if (i < attrEnd && src[i] === "=") {
                    i++;
                    while (i < attrEnd && /\s/.test(src[i])) i++;
                    if (i < attrEnd && (src[i] === '"' || src[i] === "'")) {
                        const q = src[i++];
                        const vStart = i;
                        while (i < attrEnd && src[i] !== q) i++;
                        value = src.slice(vStart, i);
                        if (i < attrEnd && src[i] === q) i++;
                    } else {
                        const vStart = i;
                        while (i < attrEnd && !/[\s>"'<]/.test(src[i])) {
                            if (src[i] === "/" && i === attrEnd - 1) break;
                            i++;
                        }
                        value = src.slice(vStart, i);
                    }
                }
                attrs.push({ name, value });
            }
            // Check trailing '/' outside quotes at end of tag
            let t = attrEnd - 1;
            while (t >= attrStart && /\s/.test(src[t])) t--;
            if (t >= attrStart && src[t] === "/") {
                let inQ = "";
                for (let k = attrStart; k < t; k++) {
                    const c = src[k];
                    if (inQ) { if (c === inQ) inQ = ""; }
                    else if (c === '"' || c === "'") inQ = c;
                }
                if (!inQ) selfClose = true;
            }
            return { attrs, selfClose };
        }

        function _m2SanitizeSvgSinglePass(rawXml) {
            const src = String(rawXml == null ? "" : rawXml);
            const lower = src.toLowerCase();
            const len = src.length;
            const tokens = [];
            const lastCloseIdx = new Map();
            let i = 0;

            while (i < len) {
                const lt = src.indexOf("<", i);
                if (lt === -1) {
                    tokens.push({ kind: "text", text: src.slice(i) });
                    break;
                }
                if (lt > i) {
                    tokens.push({ kind: "text", text: src.slice(i, lt) });
                }
                if (src.startsWith("<!--", lt)) {
                    const endC = src.indexOf("-->", lt + 4);
                    i = endC === -1 ? len : endC + 3;
                    continue;
                }
                if (src.startsWith("<![CDATA[", lt)) {
                    const endCd = src.indexOf("]]>", lt + 9);
                    i = endCd === -1 ? len : endCd + 3;
                    continue;
                }
                if (src[lt + 1] === "?") {
                    const endPi = src.indexOf("?>", lt + 2);
                    i = endPi === -1 ? len : endPi + 2;
                    continue;
                }
                if (src[lt + 1] === "!") {
                    let k = lt + 2;
                    let bracketDepth = 0;
                    while (k < len) {
                        if (src[k] === "[") bracketDepth++;
                        else if (src[k] === "]" && bracketDepth > 0) bracketDepth--;
                        else if (src[k] === ">" && bracketDepth === 0) { k++; break; }
                        k++;
                    }
                    i = k;
                    continue;
                }

                const isClose = src[lt + 1] === "/";
                let k = isClose ? lt + 2 : lt + 1;
                while (k < len && /\s/.test(src[k])) k++;
                const nameStart = k;
                if (k < len && /[A-Za-z_]/.test(src[k])) {
                    while (k < len && /[A-Za-z0-9_.:-]/.test(src[k])) k++;
                }
                const rawTag = src.slice(nameStart, k);
                if (!rawTag) {
                    tokens.push({ kind: "text", text: "&lt;" });
                    i = lt + 1;
                    continue;
                }

                // Scan to unquoted '>' (aborting if unquoted '<' appears before attributes start)
                const attrStart = k;
                let inQ = "";
                let gt = -1;
                while (k < len) {
                    const c = src[k];
                    if (inQ) {
                        if (c === inQ) inQ = "";
                    } else if (c === '"' || c === "'") {
                        inQ = c;
                    } else if (c === ">") {
                        gt = k;
                        break;
                    } else if (c === "<") {
                        break;
                    }
                    k++;
                }
                if (gt === -1) {
                    tokens.push({ kind: "text", text: "&lt;" });
                    i = lt + 1;
                    continue;
                }

                const tagLower = rawTag.toLowerCase();
                const localTag = tagLower.includes(":") ? tagLower.slice(tagLower.lastIndexOf(":") + 1) : tagLower;

                if (isClose) {
                    const tokIdx = tokens.length;
                    tokens.push({ kind: "close", rawTag, tagLower, localTag });
                    lastCloseIdx.set(localTag, tokIdx);
                    i = gt + 1;
                    continue;
                }

                const parsed = _m2ParseTagAttrs(src, attrStart, gt);
                if (M2_RAW_DROP_TO_EOF_TAGS.has(localTag)) {
                    i = parsed.selfClose ? gt + 1 : _m2FindRawBlockCloseEnd(lower, gt + 1, localTag);
                    continue;
                }
                tokens.push({
                    kind: "open",
                    rawTag,
                    tagLower,
                    localTag,
                    attrs: parsed.attrs,
                    selfClose: parsed.selfClose
                });
                i = gt + 1;
            }

            const _m2HasForeignSvgXmlns = (attrs) => {
                if (!Array.isArray(attrs)) return false;
                for (let a = 0; a < attrs.length; a++) {
                    if (attrs[a].name.toLowerCase() === "xmlns") {
                        const ns = _m2DecodeEntitiesRaw(attrs[a].value).trim().toLowerCase();
                        if (ns && ns !== "http://www.w3.org/2000/svg") return true;
                    }
                }
                return false;
            };

            const out = [];
            for (let t = 0; t < tokens.length; t++) {
                const tok = tokens[t];
                if (tok.kind === "text") {
                    out.push(tok.text);
                    continue;
                }
                if (M2_FORBIDDEN_SVG_TAGS.has(tok.localTag) || (tok.kind === "open" && _m2HasForeignSvgXmlns(tok.attrs))) {
                    if (tok.kind === "open" && !tok.selfClose) {
                        const lastC = lastCloseIdx.get(tok.localTag);
                        if (lastC !== undefined && lastC > t) {
                            let depth = 1;
                            while (t + 1 < tokens.length && depth > 0) {
                                t++;
                                if (tokens[t].localTag === tok.localTag) {
                                    if (tokens[t].kind === "open" && !tokens[t].selfClose) depth++;
                                    else if (tokens[t].kind === "close") depth--;
                                }
                            }
                        }
                    }
                    continue;
                }
                // Only unprefixed tags explicitly allowlisted in M2_ALLOWED_SVG_TAGS may survive
                if (!M2_ALLOWED_SVG_TAGS.has(tok.tagLower)) {
                    continue;
                }
                if (tok.kind === "close") {
                    out.push(`</${tok.rawTag}>`);
                    continue;
                }
                const safeAttrs = [];
                for (let a = 0; a < tok.attrs.length; a++) {
                    const attrName = tok.attrs[a].name;
                    const attrLower = attrName.toLowerCase();
                    const attrLocal = attrLower.includes(":") ? attrLower.slice(attrLower.lastIndexOf(":") + 1) : attrLower;
                    if (attrLower.startsWith("on") || attrLocal.startsWith("on")) continue;
                    if (M2_FORBIDDEN_SVG_ATTRS.has(attrLower) || M2_FORBIDDEN_SVG_ATTRS.has(attrLocal)) continue;
                    if (!M2_ALLOWED_SVG_ATTRS.has(attrLower)) continue;
                    if (attrLower === "xmlns" && tok.tagLower !== "svg") continue;
                    const attrVal = tok.attrs[a].value;
                    if (!m2IsSafeSvgAttrValue(attrLower, attrVal)) continue;
                    safeAttrs.push(`${attrName}="${m2EscapeHtml(attrVal)}"`);
                }
                const attrStr = safeAttrs.length ? " " + safeAttrs.join(" ") : "";
                out.push(tok.selfClose ? `<${tok.rawTag}${attrStr}/>` : `<${tok.rawTag}${attrStr}>`);
            }
            return out.join("");
        }

        function m2SanitizeSvgAllowlistXml(rawXml) {
            let xml = String(rawXml == null ? "" : rawXml);
            for (let pass = 0; pass < 4; pass++) {
                const next = _m2SanitizeSvgSinglePass(xml);
                if (next === xml) break;
                xml = next;
            }
            return xml;
        }

        function m2EncodeUtf8Base64(str) {
            const utf8 = encodeURIComponent(String(str == null ? "" : str))
                .replace(/%([0-9A-F]{2})/g, (_m, hex) => String.fromCharCode(parseInt(hex, 16)));
            const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
            let out = "";
            for (let i = 0; i < utf8.length; i += 3) {
                const b0 = utf8.charCodeAt(i) & 0xFF;
                const has1 = i + 1 < utf8.length;
                const has2 = i + 2 < utf8.length;
                const b1 = has1 ? (utf8.charCodeAt(i + 1) & 0xFF) : 0;
                const b2 = has2 ? (utf8.charCodeAt(i + 2) & 0xFF) : 0;
                const trip = (b0 << 16) | (b1 << 8) | b2;
                out += alphabet[(trip >> 18) & 63];
                out += alphabet[(trip >> 12) & 63];
                out += has1 ? alphabet[(trip >> 6) & 63] : "=";
                out += has2 ? alphabet[trip & 63] : "=";
            }
            return out;
        }

        function sanitizeSvgForExplorerPreview(rawSvg) {
            const str = String(rawSvg || "");
            if (!/<svg[\s/>]/i.test(str)) {
                return `<pre style="margin:0; font-size:0.78rem; color:var(--text-main);">${m2EscapeHtml(str)}</pre>`;
            }
            let width = 420;
            let height = 220;
            let innerXml = "";
            if (typeof sanitizeBaseSvgForEmbedding === "function") {
                const safeInfo = sanitizeBaseSvgForEmbedding(str, 420, 220);
                if (safeInfo && typeof safeInfo.innerXml === "string") {
                    width = Math.max(120, Number(safeInfo.width) || 420);
                    height = Math.max(80, Number(safeInfo.height) || 220);
                    innerXml = m2SanitizeSvgAllowlistXml(safeInfo.innerXml);
                    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">${innerXml}</svg>`;
                }
            }
            const sanitizedWhole = m2SanitizeSvgAllowlistXml(str);
            if (!/<svg\b/i.test(sanitizedWhole)) {
                return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}"></svg>`;
            }
            if (!/\bxmlns\s*=/i.test(sanitizedWhole)) {
                return sanitizedWhole.replace(/<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"');
            }
            return sanitizedWhole;
        }

        function collectAllProjectDirectories() {
            const dirs = new Set();
            m2ProjectDirs.forEach((d) => {
                const segs = String(d || "").split("/").filter(Boolean);
                let acc = "";
                for (let i = 0; i < segs.length; i++) {
                    acc = acc ? `${acc}/${segs[i]}` : segs[i];
                    dirs.add(acc);
                }
            });
            Object.keys(m2ProjectFiles).forEach((fp) => {
                const segs = fp.split("/");
                let acc = "";
                for (let i = 0; i < segs.length - 1; i++) {
                    acc = acc ? `${acc}/${segs[i]}` : segs[i];
                    dirs.add(acc);
                }
            });
            return dirs;
        }

        function getProjectFilesStats() {
            const dirs = collectAllProjectDirectories();
            const fileCount = Object.keys(m2ProjectFiles).length;
            return { dirCount: dirs.size, fileCount };
        }

        function buildNestedProjectTreeModel() {
            const root = { name: "", path: "", dirs: new Map(), files: [] };

            function ensureDirNode(dirPath) {
                const segs = String(dirPath || "").split("/").filter(Boolean);
                let cur = root;
                let acc = "";
                for (let i = 0; i < segs.length; i++) {
                    acc = acc ? `${acc}/${segs[i]}` : segs[i];
                    if (!cur.dirs.has(segs[i])) {
                        cur.dirs.set(segs[i], { name: segs[i], path: acc, dirs: new Map(), files: [] });
                    }
                    cur = cur.dirs.get(segs[i]);
                }
                return cur;
            }

            collectAllProjectDirectories().forEach((d) => ensureDirNode(d));

            Object.keys(m2ProjectFiles).sort((a, b) => a.localeCompare(b)).forEach((fp) => {
                const segs = fp.split("/");
                const fileName = segs.pop();
                const parentNode = segs.length ? ensureDirNode(segs.join("/")) : root;
                parentNode.files.push({ name: fileName, path: fp });
            });

            function countSubtreeFiles(node) {
                let total = node.files.length;
                node.dirs.forEach((child) => {
                    total += countSubtreeFiles(child);
                });
                node.totalFiles = total;
                return total;
            }
            countSubtreeFiles(root);
            return root;
        }

        function buildProjectFilesTreeHtml(opts = {}) {
            const queryRaw = opts.query !== undefined ? opts.query : m2SearchQuery;
            const query = String(queryRaw || "").trim().toLowerCase();
            const root = buildNestedProjectTreeModel();
            const isRtl = typeof isWebLocaleRtl === "function" && typeof webCurrentLocale === "string"
                ? isWebLocaleRtl(webCurrentLocale)
                : false;
            const collapsedGlyph = isRtl ? "◂" : "▸";

            function filterNode(node) {
                const matchedDirs = [];
                const sortedDirs = Array.from(node.dirs.values()).sort((a, b) => a.name.localeCompare(b.name));
                sortedDirs.forEach((child) => {
                    const sub = filterNode(child);
                    const dirNameHit = query && child.path.toLowerCase().includes(query);
                    if (!query || sub.hasMatch || dirNameHit) {
                        matchedDirs.push({
                            node: child,
                            sub,
                            forceShowAll: Boolean(dirNameHit && !sub.hasMatch)
                        });
                    }
                });
                const matchedFiles = node.files
                    .slice()
                    .sort((a, b) => a.name.localeCompare(b.name))
                    .filter((f) => !query || f.path.toLowerCase().includes(query) || f.name.toLowerCase().includes(query));

                return {
                    dirs: matchedDirs,
                    files: matchedFiles,
                    hasMatch: matchedDirs.length > 0 || matchedFiles.length > 0
                };
            }

            function renderNode(node, filtered, depth, showAllOverride) {
                let out = "";
                const padPx = 8 + depth * 13;

                const dirEntries = showAllOverride
                    ? Array.from(node.dirs.values())
                        .sort((a, b) => a.name.localeCompare(b.name))
                        .map((d) => ({ node: d, sub: null, forceShowAll: true }))
                    : filtered.dirs;

                dirEntries.forEach((entry) => {
                    const d = entry.node;
                    const isCollapsed = !query && m2CollapsedDirs.has(d.path);
                    const chev = isCollapsed ? collapsedGlyph : "▾";
                    const folderIcon = isCollapsed ? "📁" : "📂";
                    const safePath = m2EscapeHtml(d.path);
                    const safeName = m2EscapeHtml(d.name);
                    const childCount = d.totalFiles;

                    out += `<div class="m2-dir-group" data-m2-dir-group="${safePath}">`;
                    out += `<button type="button" class="m2-tree-row m2-dir-row" role="treeitem" aria-expanded="${isCollapsed ? "false" : "true"}" data-m2-action="toggle-dir" data-m2-dir="${safePath}" title="${safePath}/" style="padding-inline-start:${padPx}px;">` +
                        `<span class="m2-chevron" aria-hidden="true">${chev}</span>` +
                        `<span class="m2-node-icon" aria-hidden="true">${folderIcon}</span>` +
                        `<span class="m2-node-name">${safeName}/</span>` +
                        `<span class="m2-dir-count">${childCount}</span>` +
                        `</button>`;
                    out += `<div class="m2-dir-children${isCollapsed ? " is-collapsed" : ""}" role="group">`;
                    out += renderNode(d, entry.sub, depth + 1, entry.forceShowAll);
                    out += `</div></div>`;
                });

                const fileEntries = showAllOverride
                    ? node.files.slice().sort((a, b) => a.name.localeCompare(b.name))
                    : filtered.files;

                fileEntries.forEach((f) => {
                    const meta = routeProjectFileExtension(f.path);
                    const isActive = m2ActiveFilePath === f.path;
                    const safePath = m2EscapeHtml(f.path);
                    const safeName = m2EscapeHtml(f.name);
                    out += `<button type="button" class="m2-tree-row m2-file-row${isActive ? " active" : ""}" role="treeitem" aria-selected="${isActive ? "true" : "false"}" data-m2-action="open-file" data-m2-path="${safePath}" data-m2-route="${m2EscapeHtml(meta.route)}" title="${safePath}" style="padding-inline-start:${padPx + 10}px;">` +
                        `<span class="m2-node-icon" aria-hidden="true">${meta.icon}</span>` +
                        `<span class="m2-node-name">${safeName}</span>` +
                        `<span class="m2-ext-badge ${meta.badgeClass}">${m2EscapeHtml(meta.badge)}</span>` +
                        `</button>`;
                });

                return out;
            }

            const filteredRoot = filterNode(root);
            if (!filteredRoot.hasMatch) {
                return `<div class="m2-tree-empty">${m2EscapeHtml(m2T("m2_no_matches", "No matching project files."))}</div>`;
            }
            return renderNode(root, filteredRoot, 0, false);
        }

        function updateProjectExplorerCountsUi() {
            const stats = getProjectFilesStats();
            const badge = document.getElementById("m2-explorer-count-badge");
            if (badge) {
                const dirsLbl = m2T("m2_count_dirs", "dirs");
                const filesLbl = m2T("m2_count_files", "files");
                badge.textContent = `${stats.dirCount} ${dirsLbl} · ${stats.fileCount} ${filesLbl}`;
            }
            const rootLbl = document.getElementById("m2-explorer-root-label");
            if (rootLbl) {
                if (m2LocalRootName) {
                    rootLbl.textContent = `${m2T("m2_root_local", "Local Folder")}: ${m2LocalRootName}`;
                } else {
                    rootLbl.textContent = m2T("m2_root_virtual", "Virtual Project (LocalStorage)");
                }
            }
            return stats;
        }

        function renderProjectFilesTree() {
            const container = document.getElementById("m2-project-files-tree");
            const html = buildProjectFilesTreeHtml({ query: m2SearchQuery });
            if (container) {
                container.innerHTML = html;
            }
            const stats = updateProjectExplorerCountsUi();
            return { html, dirCount: stats.dirCount, fileCount: stats.fileCount };
        }

        function saveProjectExplorerState() {
            const payload = {
                schema_version: 1,
                mode: m2SidebarMode,
                activeFilePath: m2ActiveFilePath,
                files: m2ProjectFiles,
                dirs: Array.from(m2ProjectDirs).sort(),
                collapsedDirs: Array.from(m2CollapsedDirs).sort()
            };
            if (typeof safeStorageSet === "function") {
                safeStorageSet(M2_EXPLORER_STORAGE_KEY, JSON.stringify(payload));
            } else {
                try { localStorage.setItem(M2_EXPLORER_STORAGE_KEY, JSON.stringify(payload)); } catch (_) {}
            }
            return payload;
        }

        function restoreProjectExplorerState() {
            let raw = null;
            if (typeof safeStorageGet === "function") {
                raw = safeStorageGet(M2_EXPLORER_STORAGE_KEY);
            } else {
                try { raw = localStorage.getItem(M2_EXPLORER_STORAGE_KEY); } catch (_) {}
            }
            if (!raw) return false;
            try {
                const parsed = JSON.parse(raw);
                if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return false;
                if (parsed.files && typeof parsed.files === "object" && !Array.isArray(parsed.files)) {
                    const restoredFiles = {};
                    Object.keys(parsed.files).forEach((k) => {
                        const norm = normalizeProjectRelPath(k, { isDir: false });
                        if (norm.ok && typeof parsed.files[k] === "string") {
                            restoredFiles[norm.path] = parsed.files[k];
                        }
                    });
                    if (Object.keys(restoredFiles).length > 0) {
                        m2ProjectFiles = restoredFiles;
                    }
                }
                if (Array.isArray(parsed.dirs)) {
                    m2ProjectDirs = new Set();
                    parsed.dirs.forEach((d) => {
                        const norm = normalizeProjectRelPath(d, { isDir: true });
                        if (norm.ok) m2ProjectDirs.add(norm.path);
                    });
                }
                if (Array.isArray(parsed.collapsedDirs)) {
                    m2CollapsedDirs = new Set(parsed.collapsedDirs.map((d) => String(d)));
                }
                if (parsed.mode === "files" || parsed.mode === "binder") {
                    m2SidebarMode = parsed.mode;
                }
                if (typeof parsed.activeFilePath === "string" && Object.prototype.hasOwnProperty.call(m2ProjectFiles, parsed.activeFilePath)) {
                    m2ActiveFilePath = parsed.activeFilePath;
                }
                return true;
            } catch (_) {
                return false;
            }
        }

        function setSidebarExplorerMode(mode, opts = {}) {
            const safeMode = mode === "files" ? "files" : "binder";
            const persist = opts.persist !== false;
            m2SidebarMode = safeMode;

            const panel = document.getElementById("desktop-binder-panel");
            const binderPane = document.getElementById("m2-binder-pane");
            const filesPane = document.getElementById("m2-project-files-pane");
            const btnBinder = document.getElementById("m2-mode-btn-binder");
            const btnFiles = document.getElementById("m2-mode-btn-files");
            const railExplorer = document.getElementById("rail-explorer-btn");
            const railBinder = document.getElementById("rail-binder-btn");

            const isFiles = safeMode === "files";
            if (binderPane) {
                binderPane.hidden = isFiles;
                if (typeof binderPane.setAttribute === "function") {
                    if (isFiles) binderPane.setAttribute("hidden", "");
                    else if (typeof binderPane.removeAttribute === "function") binderPane.removeAttribute("hidden");
                }
            }
            if (filesPane) {
                filesPane.hidden = !isFiles;
                if (typeof filesPane.setAttribute === "function") {
                    if (!isFiles) filesPane.setAttribute("hidden", "");
                    else if (typeof filesPane.removeAttribute === "function") filesPane.removeAttribute("hidden");
                }
            }
            if (btnBinder && btnBinder.classList) {
                btnBinder.classList.toggle("active", !isFiles);
                if (btnBinder.setAttribute) btnBinder.setAttribute("aria-selected", !isFiles ? "true" : "false");
            }
            if (btnFiles && btnFiles.classList) {
                btnFiles.classList.toggle("active", isFiles);
                if (btnFiles.setAttribute) btnFiles.setAttribute("aria-selected", isFiles ? "true" : "false");
            }
            if (panel && panel.classList) {
                panel.classList.toggle("m2-files-active", isFiles);
                if (opts.ensureOpen) {
                    panel.classList.remove("collapsed");
                }
            }
            const panelOpen = !panel || !panel.classList || !panel.classList.contains("collapsed");
            if (railExplorer && railExplorer.classList) {
                railExplorer.classList.toggle("active", panelOpen && isFiles);
            }
            if (railBinder && railBinder.classList) {
                railBinder.classList.toggle("active", panelOpen && !isFiles);
            }
            if (isFiles) {
                renderProjectFilesTree();
            }
            if (persist) {
                saveProjectExplorerState();
            }
            return { mode: safeMode, open: panelOpen };
        }

        function openProjectFilesSidebar() {
            const panel = document.getElementById("desktop-binder-panel");
            if (panel && panel.classList) {
                panel.classList.remove("collapsed");
                if (typeof window !== "undefined" && window.innerWidth && window.innerWidth <= 900) {
                    panel.classList.add("mobile-drawer-open");
                }
            }
            return setSidebarExplorerMode("files", { persist: true, ensureOpen: true });
        }

        function toggleProjectFilesExplorer() {
            const panel = document.getElementById("desktop-binder-panel");
            const isCollapsed = Boolean(panel && panel.classList && panel.classList.contains("collapsed"));
            if (isCollapsed || m2SidebarMode !== "files") {
                return openProjectFilesSidebar();
            }
            if (panel && panel.classList) {
                panel.classList.add("collapsed");
            }
            const railExplorer = document.getElementById("rail-explorer-btn");
            if (railExplorer && railExplorer.classList) railExplorer.classList.remove("active");
            const railBinder = document.getElementById("rail-binder-btn");
            if (railBinder && railBinder.classList) railBinder.classList.remove("active");
            return { mode: m2SidebarMode, open: false };
        }

        function toggleProjectDir(dirPath) {
            const norm = normalizeProjectRelPath(dirPath, { isDir: true });
            if (!norm.ok) return { ok: false, collapsed: false };
            const collapsed = !m2CollapsedDirs.has(norm.path);
            if (collapsed) m2CollapsedDirs.add(norm.path);
            else m2CollapsedDirs.delete(norm.path);
            renderProjectFilesTree();
            saveProjectExplorerState();
            return { ok: true, dir: norm.path, collapsed };
        }

        function toggleAllProjectDirs(forceExpand) {
            const allDirs = collectAllProjectDirectories();
            const shouldExpand = forceExpand !== undefined
                ? Boolean(forceExpand)
                : m2CollapsedDirs.size >= Math.ceil(allDirs.size / 2) && m2CollapsedDirs.size > 0;
            if (shouldExpand) {
                m2CollapsedDirs.clear();
            } else {
                allDirs.forEach((d) => m2CollapsedDirs.add(d));
            }
            renderProjectFilesTree();
            saveProjectExplorerState();
            return { expanded: shouldExpand, collapsedCount: m2CollapsedDirs.size, totalDirs: allDirs.size };
        }

        function filterProjectFilesTree(query) {
            m2SearchQuery = String(query == null ? "" : query);
            const q = m2SearchQuery.trim().toLowerCase();
            const matchedFiles = Object.keys(m2ProjectFiles).filter((fp) => !q || fp.toLowerCase().includes(q));
            const res = renderProjectFilesTree();
            return { query: m2SearchQuery, matchedFiles: matchedFiles.length, html: res.html };
        }

        function getStarterContentForNewFile(relPath) {
            const meta = routeProjectFileExtension(relPath);
            const base = relPath.split("/").pop() || relPath;
            const stem = base.replace(/\.[^.]+$/, "");
            if (meta.route === "latex") {
                return `\\section{${stem}}\n% Created in Multi-Writer Project Files Explorer\n`;
            }
            if (meta.route === "markdown") {
                return `# ${stem}\n\nStart writing here.\n`;
            }
            if (meta.route === "word") {
                return `# ${stem}\n\nDocument draft created in Project Files Explorer.\n`;
            }
            if (meta.route === "datastudio") {
                return "Metric,Baseline,Candidate\nScore,0.85,0.94\n";
            }
            if (meta.route === "sql") {
                return "SELECT Department, Employees, Budget FROM financials LIMIT 5;\n";
            }
            if (meta.route === "references") {
                const key = stem.replace(/[^A-Za-z0-9_]/g, "") || "ref2026";
                return `@article{${key},\n  title = {{Untitled Reference}},\n  author = {Author, A.},\n  year = {2026}\n}\n`;
            }
            if (meta.route === "diagram") {
                return "flowchart TD\n    A[Start] --> B[End]\n";
            }
            if (meta.route === "preview") {
                return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 120" width="240" height="120"><rect width="240" height="120" fill="#fdfcf9" stroke="#dad6cc"/><text x="120" y="65" text-anchor="middle" font-family="sans-serif" font-size="13" fill="#2b64a8">Vector Figure</text></svg>\n';
            }
            return `# ${base}\n`;
        }

        function createProjectFile(rawPath, initialContent) {
            const norm = normalizeProjectRelPath(rawPath, { isDir: false });
            if (!norm.ok) {
                return { ok: false, path: "", error: norm.error };
            }
            const existed = Object.prototype.hasOwnProperty.call(m2ProjectFiles, norm.path);
            const content = typeof initialContent === "string"
                ? initialContent
                : (existed ? m2ProjectFiles[norm.path] : getStarterContentForNewFile(norm.path));
            m2ProjectFiles[norm.path] = content;

            // Ensure parent directories are expanded so the newly created file is visible immediately
            let acc = "";
            for (let i = 0; i < norm.segments.length - 1; i++) {
                acc = acc ? `${acc}/${norm.segments[i]}` : norm.segments[i];
                m2CollapsedDirs.delete(acc);
            }
            renderProjectFilesTree();
            saveProjectExplorerState();
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Created ${norm.path}`);
            }
            return { ok: true, path: norm.path, existed, error: "" };
        }

        function createProjectDir(rawPath) {
            const norm = normalizeProjectRelPath(rawPath, { isDir: true });
            if (!norm.ok) {
                return { ok: false, path: "", error: norm.error };
            }
            m2ProjectDirs.add(norm.path);
            let acc = "";
            for (let i = 0; i < norm.segments.length; i++) {
                acc = acc ? `${acc}/${norm.segments[i]}` : norm.segments[i];
                m2CollapsedDirs.delete(acc);
            }
            renderProjectFilesTree();
            saveProjectExplorerState();
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Created directory ${norm.path}/`);
            }
            return { ok: true, path: norm.path, error: "" };
        }

        function promptCreateProjectFile() {
            m2InlineCreateKind = "file";
            const bar = document.getElementById("m2-inline-create-bar");
            const input = document.getElementById("m2-inline-create-input");
            const errEl = document.getElementById("m2-inline-create-error");
            if (errEl) { errEl.hidden = true; errEl.textContent = ""; }
            if (bar) {
                bar.hidden = false;
                if (bar.removeAttribute) bar.removeAttribute("hidden");
            }
            if (input) {
                input.placeholder = "chapters/ch4_discussion.tex";
                input.value = "";
                if (typeof input.focus === "function") input.focus();
            }
            return { open: true, kind: "file" };
        }

        function promptCreateProjectDir() {
            m2InlineCreateKind = "dir";
            const bar = document.getElementById("m2-inline-create-bar");
            const input = document.getElementById("m2-inline-create-input");
            const errEl = document.getElementById("m2-inline-create-error");
            if (errEl) { errEl.hidden = true; errEl.textContent = ""; }
            if (bar) {
                bar.hidden = false;
                if (bar.removeAttribute) bar.removeAttribute("hidden");
            }
            if (input) {
                input.placeholder = "appendices/supplementary";
                input.value = "";
                if (typeof input.focus === "function") input.focus();
            }
            return { open: true, kind: "dir" };
        }

        function cancelInlineProjectCreate() {
            m2InlineCreateKind = null;
            const bar = document.getElementById("m2-inline-create-bar");
            const errEl = document.getElementById("m2-inline-create-error");
            if (bar) {
                bar.hidden = true;
                if (bar.setAttribute) bar.setAttribute("hidden", "");
            }
            if (errEl) { errEl.hidden = true; errEl.textContent = ""; }
            return { open: false };
        }

        function confirmInlineProjectCreate() {
            const input = document.getElementById("m2-inline-create-input");
            const errEl = document.getElementById("m2-inline-create-error");
            const rawVal = input ? input.value : "";
            const createdKind = m2InlineCreateKind === "dir" ? "dir" : "file";
            const res = createdKind === "dir"
                ? createProjectDir(rawVal)
                : createProjectFile(rawVal);
            if (!res.ok) {
                if (errEl) {
                    errEl.textContent = res.error;
                    errEl.hidden = false;
                    if (errEl.removeAttribute) errEl.removeAttribute("hidden");
                }
                return res;
            }
            cancelInlineProjectCreate();
            if (createdKind === "file" && res.path && Object.prototype.hasOwnProperty.call(m2ProjectFiles, res.path)) {
                openProjectFile(res.path);
            }
            return res;
        }

        function handleProjectExplorerCreateKey(event) {
            if (!event) return;
            if (event.key === "Enter") {
                if (typeof event.preventDefault === "function") event.preventDefault();
                confirmInlineProjectCreate();
            } else if (event.key === "Escape") {
                if (typeof event.preventDefault === "function") event.preventDefault();
                cancelInlineProjectCreate();
            }
        }

        function renderExplorerSvgIntoAssetShelf(relPath, svgContent) {
            const tabAssets = document.getElementById("tab-assetshelf");
            if (!tabAssets) return;
            let card = document.getElementById("m2-active-svg-preview-card");
            if (!card && typeof document.createElement === "function") {
                card = document.createElement("div");
                card.id = "m2-active-svg-preview-card";
                card.className = "m2-svg-preview-card";
                if (typeof tabAssets.insertBefore === "function" && tabAssets.firstChild) {
                    tabAssets.insertBefore(card, tabAssets.firstChild);
                } else if (typeof tabAssets.appendChild === "function") {
                    tabAssets.appendChild(card);
                }
            }
            if (!card) return;
            const sanitized = sanitizeSvgForExplorerPreview(svgContent);
            const canvasBody = /^<svg\b/i.test(sanitized.trim())
                ? `<img class="m2-svg-preview-img" src="data:image/svg+xml;base64,${m2EncodeUtf8Base64(sanitized)}" alt="${m2EscapeHtml(relPath)}" decoding="async">`
                : sanitized;
            card.innerHTML =
                `<div class="m2-svg-preview-head">` +
                `<strong style="color:var(--text-strong); font-size:0.86rem;">🖼 ${m2EscapeHtml(relPath)}</strong>` +
                `<span style="font-size:0.74rem; color:var(--emerald); font-weight:600;">● Active Project Figure</span>` +
                `</div>` +
                `<div class="m2-svg-preview-canvas">${canvasBody}</div>`;
        }

        function syncActiveProjectFileFromEditor(editorKind) {
            if (m2SuppressEditorSync || !m2ActiveFilePath) return false;
            if (!Object.prototype.hasOwnProperty.call(m2ProjectFiles, m2ActiveFilePath)) return false;
            const meta = routeProjectFileExtension(m2ActiveFilePath);

            if (editorKind === "latex" && meta.route === "latex") {
                const el = document.getElementById("live-latex-input");
                if (el) {
                    m2ProjectFiles[m2ActiveFilePath] = el.value;
                    saveProjectExplorerState();
                    return true;
                }
            } else if (editorKind === "editor" && (meta.route === "markdown" || meta.route === "code" || meta.route === "diagram")) {
                const el = document.getElementById("live-markdown-input");
                if (el) {
                    let val = el.value;
                    if (meta.route === "diagram" && m2ActiveFileWrappedMermaid) {
                        const stripped = val.match(/^```mermaid\s*\n([\s\S]*?)\n```\s*$/);
                        if (stripped) val = stripped[1];
                    }
                    m2ProjectFiles[m2ActiveFilePath] = val;
                    saveProjectExplorerState();
                    return true;
                }
            } else if (editorKind === "docx" && meta.route === "word") {
                const el = document.getElementById("live-docx-input");
                if (el) {
                    m2ProjectFiles[m2ActiveFilePath] = el.value;
                    saveProjectExplorerState();
                    return true;
                }
            } else if (editorKind === "sql" && meta.route === "sql") {
                const el = document.getElementById("web-sql-input");
                if (el) {
                    m2ProjectFiles[m2ActiveFilePath] = el.value;
                    saveProjectExplorerState();
                    return true;
                }
            } else if (editorKind === "bib" && meta.route === "references") {
                const el = document.getElementById("zotero-mendeley-input");
                if (el) {
                    m2ProjectFiles[m2ActiveFilePath] = el.value;
                    saveProjectExplorerState();
                    return true;
                }
            } else if (editorKind === "datastudio" && meta.route === "datastudio") {
                if (typeof getActiveDataset === "function" && typeof serializeDataStudioCsv === "function") {
                    const ds = getActiveDataset();
                    if (ds) {
                        m2ProjectFiles[m2ActiveFilePath] = serializeDataStudioCsv(ds);
                        saveProjectExplorerState();
                        return true;
                    }
                }
            }
            return false;
        }

        function openProjectFile(rawPath) {
            const norm = normalizeProjectRelPath(rawPath, { isDir: false });
            if (!norm.ok || !Object.prototype.hasOwnProperty.call(m2ProjectFiles, norm.path)) {
                return { ok: false, path: norm.path || "", route: "", studioTab: "", loaded: false };
            }

            // Persist any edits in the previously open file before switching
            if (m2ActiveFilePath && m2ActiveFilePath !== norm.path) {
                const prevMeta = routeProjectFileExtension(m2ActiveFilePath);
                if (prevMeta.route === "latex") syncActiveProjectFileFromEditor("latex");
                else if (prevMeta.route === "word") syncActiveProjectFileFromEditor("docx");
                else if (prevMeta.route === "sql") syncActiveProjectFileFromEditor("sql");
                else if (prevMeta.route === "references") syncActiveProjectFileFromEditor("bib");
                else if (prevMeta.route === "datastudio") syncActiveProjectFileFromEditor("datastudio");
                else syncActiveProjectFileFromEditor("editor");
            }

            const relPath = norm.path;
            const content = m2ProjectFiles[relPath];
            const meta = routeProjectFileExtension(relPath);
            m2ActiveFilePath = relPath;
            m2ActiveFileWrappedMermaid = false;
            let loaded = false;

            m2SuppressEditorSync = true;
            try {
                if (meta.route === "latex") {
                    const lx = document.getElementById("live-latex-input");
                    if (lx) {
                        lx.value = content;
                        if (typeof updateLiveLatexPreview === "function") updateLiveLatexPreview();
                        loaded = true;
                    }
                    if (typeof showStudioTab === "function") showStudioTab("latex");
                } else if (meta.route === "word") {
                    const dx = document.getElementById("live-docx-input");
                    if (dx) {
                        dx.value = content;
                        if (typeof updateLiveDocxPreview === "function") updateLiveDocxPreview();
                        loaded = true;
                    }
                    if (typeof showStudioTab === "function") showStudioTab("docx");
                } else if (meta.route === "datastudio") {
                    const delim = getFileExtension(relPath) === ".tsv" ? "\t" : ",";
                    if (typeof loadDelimitedIntoDataStudio === "function") {
                        loaded = Boolean(loadDelimitedIntoDataStudio(content, relPath.split("/").pop(), delim));
                    } else if (typeof showStudioTab === "function") {
                        showStudioTab("datastudio");
                        loaded = true;
                    }
                } else if (meta.route === "sql") {
                    if (typeof showStudioTab === "function") showStudioTab("datastudio");
                    const sqlEl = document.getElementById("web-sql-input");
                    if (sqlEl) {
                        sqlEl.value = content;
                        if (typeof runWebSqlQueryUi === "function") runWebSqlQueryUi();
                        loaded = true;
                    } else {
                        loaded = true;
                    }
                } else if (meta.route === "references") {
                    if (typeof showStudioTab === "function") showStudioTab("zotero");
                    const bibEl = document.getElementById("zotero-mendeley-input");
                    const bibPanel = document.getElementById("zotero-mendeley-panel");
                    if (bibPanel && bibPanel.style) bibPanel.style.display = "block";
                    if (bibEl) {
                        bibEl.value = content;
                        loaded = true;
                    }
                    if (typeof cleanMendeleyBibtex === "function" && typeof webZoteroRefs !== "undefined" && Array.isArray(webZoteroRefs)) {
                        try {
                            const parsed = cleanMendeleyBibtex(content);
                            if (parsed && Array.isArray(parsed.entries)) {
                                parsed.entries.forEach((entry) => {
                                    if (entry && entry.key && !webZoteroRefs.some((r) => r.key === entry.key)) {
                                        webZoteroRefs.push(entry);
                                    }
                                });
                            }
                            if (typeof renderZoteroStudio === "function") renderZoteroStudio();
                        } catch (_) {}
                    }
                    loaded = true;
                } else if (meta.route === "diagram") {
                    const md = document.getElementById("live-markdown-input");
                    if (md) {
                        const trimmed = String(content || "").trim();
                        if (trimmed.startsWith("```")) {
                            md.value = content;
                            m2ActiveFileWrappedMermaid = false;
                        } else {
                            md.value = "```mermaid\n" + content + "\n```";
                            m2ActiveFileWrappedMermaid = true;
                        }
                        if (typeof updateLivePreview === "function") updateLivePreview();
                        loaded = true;
                    }
                    if (typeof showStudioTab === "function") showStudioTab("editor");
                } else if (meta.route === "preview") {
                    if (typeof showStudioTab === "function") showStudioTab("assetshelf");
                    renderExplorerSvgIntoAssetShelf(relPath, content);
                    loaded = true;
                } else if (meta.route === "notebook") {
                    if (typeof importWebNotebookFromIpynbJson === "function") {
                        importWebNotebookFromIpynbJson(content);
                    }
                    if (typeof showStudioTab === "function") showStudioTab("notebook");
                    loaded = true;
                } else {
                    const md = document.getElementById("live-markdown-input");
                    if (md) {
                        md.value = content;
                        if (typeof updateLivePreview === "function") updateLivePreview();
                        loaded = true;
                    }
                    if (typeof showStudioTab === "function") showStudioTab("editor");
                }
            } finally {
                m2SuppressEditorSync = false;
            }

            // Update breadcrumb and status strictly via textContent (XSS-safe)
            const crumb = document.getElementById("desktop-breadcrumb-path");
            if (crumb) {
                const rootPrefix = m2LocalRootName || "Project Files";
                crumb.textContent = `${rootPrefix} › ${relPath.split("/").join(" › ")}`;
            }
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Opened ${relPath}`);
            }

            renderProjectFilesTree();
            saveProjectExplorerState();
            return { ok: true, path: relPath, route: meta.route, studioTab: meta.studioTab, loaded };
        }

        function isReadableTextExtension(fileName) {
            const ext = getFileExtension(fileName);
            const allowed = new Set([
                ".tex", ".sty", ".cls", ".ltx", ".md", ".markdown", ".txt", ".rst",
                ".csv", ".tsv", ".sql", ".bib", ".ris", ".csl", ".mmd", ".mermaid",
                ".svg", ".json", ".toml", ".yaml", ".yml", ".py", ".js", ".ts",
                ".css", ".html", ".ipynb", ".xml", ".ini", ".cfg", ".sh"
            ]);
            return allowed.has(ext);
        }

        async function openLocalProjectFolder(dirPickerOverride) {
            const picker = typeof dirPickerOverride === "function"
                ? dirPickerOverride
                : (typeof window !== "undefined" && typeof window.showDirectoryPicker === "function"
                    ? window.showDirectoryPicker.bind(window)
                    : null);

            if (!picker) {
                const msg = "Folder picker (File System Access API) is unavailable in this browser. Virtual Project Files with offline localStorage remain active.";
                if (typeof setAutosaveStatus === "function") {
                    setAutosaveStatus("● Open Folder requires Chromium File System Access API (offline virtual tree active)");
                }
                if (typeof showStudioToast === "function") {
                    showStudioToast("Offline Virtual Project Mode", msg);
                }
                return { ok: false, supported: false, reason: "unsupported", message: msg };
            }

            let rootHandle;
            try {
                rootHandle = await picker({ mode: "read" });
            } catch (err) {
                if (err && err.name === "AbortError") {
                    return { ok: false, supported: true, cancelled: true, reason: "cancelled" };
                }
                const errMsg = String(err && err.message || err || "Unable to open folder");
                if (typeof showStudioToast === "function") {
                    showStudioToast("Folder Open Cancelled", errMsg);
                }
                return { ok: false, supported: true, reason: "error", message: errMsg };
            }

            if (!rootHandle || typeof rootHandle.entries !== "function") {
                return { ok: false, supported: true, reason: "invalid_handle" };
            }

            const scannedFiles = {};
            const scannedDirs = new Set();
            const handlesMap = {};
            let fileCounter = 0;

            async function walkDir(handle, prefix, depth) {
                if (depth > M2_MAX_FS_DEPTH || fileCounter >= M2_MAX_FS_FILES) return;
                for await (const [entryName, entryHandle] of handle.entries()) {
                    if (fileCounter >= M2_MAX_FS_FILES) break;
                    if (!entryName || entryName === "." || entryName === "..") continue;
                    const relCandidate = prefix ? `${prefix}/${entryName}` : entryName;
                    if (entryHandle && entryHandle.kind === "directory") {
                        if (M2_SKIP_DIRS.has(entryName)) continue;
                        const normDir = normalizeProjectRelPath(relCandidate, { isDir: true });
                        if (!normDir.ok) continue;
                        scannedDirs.add(normDir.path);
                        await walkDir(entryHandle, normDir.path, depth + 1);
                    } else if (entryHandle && entryHandle.kind === "file") {
                        const normFile = normalizeProjectRelPath(relCandidate, { isDir: false });
                        if (!normFile.ok) continue;
                        let content = "";
                        try {
                            const fileObj = await entryHandle.getFile();
                            if (fileObj && fileObj.size <= M2_MAX_FS_FILE_BYTES && isReadableTextExtension(entryName)) {
                                content = await fileObj.text();
                            } else {
                                content = `[Binary or large local file: ${normFile.path} (${fileObj ? fileObj.size : 0} bytes)]`;
                            }
                        } catch (_) {
                            content = `[Unreadable local file: ${normFile.path}]`;
                        }
                        scannedFiles[normFile.path] = content;
                        handlesMap[normFile.path] = entryHandle;
                        fileCounter++;
                    }
                }
            }

            await walkDir(rootHandle, "", 0);

            if (Object.keys(scannedFiles).length === 0 && scannedDirs.size === 0) {
                if (typeof showStudioToast === "function") {
                    showStudioToast("Folder Empty", "Selected folder contains no displayable project files.");
                }
                return { ok: false, supported: true, reason: "empty", fileCount: 0, dirCount: 0 };
            }

            m2LocalRootHandle = rootHandle;
            m2LocalRootName = String(rootHandle.name || "Local Project");
            m2LocalFileHandles = handlesMap;
            m2ProjectFiles = scannedFiles;
            m2ProjectDirs = scannedDirs;
            m2CollapsedDirs = new Set();
            m2ActiveFilePath = null;

            openProjectFilesSidebar();
            const stats = updateProjectExplorerCountsUi();
            renderProjectFilesTree();
            saveProjectExplorerState();

            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Mounted ${m2LocalRootName} (${stats.fileCount} files)`);
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("Local Folder Mounted", `Loaded ${stats.fileCount} file(s) across ${stats.dirCount} folder(s) from ${m2LocalRootName}.`);
            }
            return {
                ok: true,
                supported: true,
                rootName: m2LocalRootName,
                dirCount: stats.dirCount,
                fileCount: stats.fileCount
            };
        }

        function handleProjectTreeClick(event) {
            if (!event || !event.target) return;
            const target = typeof event.target.closest === "function"
                ? event.target.closest("[data-m2-action]")
                : event.target;
            if (!target || typeof target.getAttribute !== "function") return;
            const action = target.getAttribute("data-m2-action");
            if (action === "toggle-dir") {
                const dirPath = target.getAttribute("data-m2-dir");
                if (dirPath) toggleProjectDir(dirPath);
            } else if (action === "open-file") {
                const filePath = target.getAttribute("data-m2-path");
                if (filePath) openProjectFile(filePath);
            }
        }

        function snapshotWaveM2ExplorerState() {
            const mdEl = document.getElementById("live-markdown-input");
            const lxEl = document.getElementById("live-latex-input");
            const dxEl = document.getElementById("live-docx-input");
            const sqlEl = document.getElementById("web-sql-input");
            const bibEl = document.getElementById("zotero-mendeley-input");
            const bibPanel = document.getElementById("zotero-mendeley-panel");
            const crumbEl = document.getElementById("desktop-breadcrumb-path");
            const dsStorageRaw = typeof safeStorageGet === "function" && typeof PLAYGROUND_STORAGE_KEYS === "object"
                ? safeStorageGet(PLAYGROUND_STORAGE_KEYS.datastudio)
                : null;
            return {
                mode: m2SidebarMode,
                files: Object.assign({}, m2ProjectFiles),
                dirs: Array.from(m2ProjectDirs),
                collapsedDirs: Array.from(m2CollapsedDirs),
                activeFilePath: m2ActiveFilePath,
                wrappedMermaid: m2ActiveFileWrappedMermaid,
                searchQuery: m2SearchQuery,
                localRootName: m2LocalRootName,
                activeTab: typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor",
                storageRaw: typeof safeStorageGet === "function" ? safeStorageGet(M2_EXPLORER_STORAGE_KEY) : null,
                dsStorageRaw,
                dsKey: typeof currentDatasetKey === "string" ? currentDatasetKey : null,
                dsImported: typeof customImportedDataset !== "undefined" && customImportedDataset
                    ? JSON.parse(JSON.stringify(customImportedDataset))
                    : null,
                mdVal: mdEl ? mdEl.value : null,
                lxVal: lxEl ? lxEl.value : null,
                dxVal: dxEl ? dxEl.value : null,
                sqlVal: sqlEl ? sqlEl.value : null,
                bibVal: bibEl ? bibEl.value : null,
                bibPanelDisplay: bibPanel && bibPanel.style ? bibPanel.style.display : null,
                crumbText: crumbEl ? crumbEl.textContent : null
            };
        }

        function restoreWaveM2ExplorerState(snap) {
            if (!snap) return;
            m2SuppressEditorSync = true;
            try {
                m2ProjectFiles = Object.assign({}, snap.files);
                m2ProjectDirs = new Set(snap.dirs);
                m2CollapsedDirs = new Set(snap.collapsedDirs);
                m2ActiveFilePath = snap.activeFilePath;
                m2ActiveFileWrappedMermaid = Boolean(snap.wrappedMermaid);
                m2SearchQuery = snap.searchQuery || "";
                m2LocalRootName = snap.localRootName || null;

                const mdEl = document.getElementById("live-markdown-input");
                const lxEl = document.getElementById("live-latex-input");
                const dxEl = document.getElementById("live-docx-input");
                const sqlEl = document.getElementById("web-sql-input");
                const bibEl = document.getElementById("zotero-mendeley-input");
                const bibPanel = document.getElementById("zotero-mendeley-panel");
                const crumbEl = document.getElementById("desktop-breadcrumb-path");
                if (mdEl && snap.mdVal !== null) { mdEl.value = snap.mdVal; if (typeof updateLivePreview === "function") updateLivePreview(); }
                if (lxEl && snap.lxVal !== null) { lxEl.value = snap.lxVal; if (typeof updateLiveLatexPreview === "function") updateLiveLatexPreview(); }
                if (dxEl && snap.dxVal !== null) { dxEl.value = snap.dxVal; if (typeof updateLiveDocxPreview === "function") updateLiveDocxPreview(); }
                if (sqlEl && snap.sqlVal !== null) sqlEl.value = snap.sqlVal;
                if (bibEl && snap.bibVal !== null) bibEl.value = snap.bibVal;
                if (bibPanel && bibPanel.style && snap.bibPanelDisplay !== null) bibPanel.style.display = snap.bibPanelDisplay;
                if (crumbEl && snap.crumbText !== null) crumbEl.textContent = snap.crumbText;

                if (typeof currentDatasetKey !== "undefined" && snap.dsKey) {
                    currentDatasetKey = snap.dsKey;
                    if (typeof customImportedDataset !== "undefined") {
                        customImportedDataset = snap.dsImported;
                    }
                    const dsSel = document.getElementById("dataset-select");
                    if (dsSel) dsSel.value = snap.dsKey;
                    if (typeof renderSpreadsheet === "function") renderSpreadsheet();
                    if (typeof evaluateFormula === "function") evaluateFormula();
                    if (typeof renderTableauChart === "function") renderTableauChart();
                }
                if (typeof PLAYGROUND_STORAGE_KEYS === "object") {
                    if (snap.dsStorageRaw !== null && typeof safeStorageSet === "function") {
                        safeStorageSet(PLAYGROUND_STORAGE_KEYS.datastudio, snap.dsStorageRaw);
                    } else if (snap.dsStorageRaw === null && typeof safeStorageRemove === "function") {
                        safeStorageRemove(PLAYGROUND_STORAGE_KEYS.datastudio);
                    }
                }
                if (typeof showStudioTab === "function" && snap.activeTab) showStudioTab(snap.activeTab);

                setSidebarExplorerMode(snap.mode || "binder", { persist: false });
                if (snap.storageRaw !== null && typeof safeStorageSet === "function") {
                    safeStorageSet(M2_EXPLORER_STORAGE_KEY, snap.storageRaw);
                } else if (snap.storageRaw === null && typeof safeStorageRemove === "function") {
                    safeStorageRemove(M2_EXPLORER_STORAGE_KEY);
                }
            } finally {
                m2SuppressEditorSync = false;
            }
        }

        // Register Wave M2 Explorer Commands in Ctrl+K Command Palette
        (function registerWaveM2CommandPaletteItems() {
            if (typeof WEB_COMMAND_PALETTE_ITEMS === "undefined" || !Array.isArray(WEB_COMMAND_PALETTE_ITEMS)) {
                return;
            }
            const additions = [
                { id: "m2-open-project-files", cat: "Files", label: "Open Project Files & Nested Directory Tree (Ctrl+Shift+E)", run: () => openProjectFilesSidebar() },
                { id: "m2-new-project-file", cat: "Files", label: "Project Files: Create New File (+ File)", run: () => { openProjectFilesSidebar(); promptCreateProjectFile(); } },
                { id: "m2-new-project-dir", cat: "Files", label: "Project Files: Create New Directory (+ Dir)", run: () => { openProjectFilesSidebar(); promptCreateProjectDir(); } },
                { id: "m2-open-local-folder", cat: "Files", label: "Project Files: Open Local Folder (File System Access API)", run: () => openLocalProjectFolder() },
                { id: "m2-switch-binder", cat: "Files", label: "Sidebar: Switch to Project Binder", run: () => setSidebarExplorerMode("binder") }
            ];
            additions.forEach((item) => {
                if (!WEB_COMMAND_PALETTE_ITEMS.some((existing) => existing.id === item.id)) {
                    WEB_COMMAND_PALETTE_ITEMS.push(item);
                }
            });
        })();

        // Ctrl+Shift+E toggles Project Files Explorer (matches Desktop shortcut)
        function handleWaveM2GlobalKeydown(event) {
            if (!event) return false;
            if ((event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && (event.key === "e" || event.key === "E")) {
                if (typeof event.preventDefault === "function") event.preventDefault();
                toggleProjectFilesExplorer();
                return true;
            }
            return false;
        }

        if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
            document.addEventListener("keydown", handleWaveM2GlobalKeydown);
        }

        // Hook applyWebLocale so folder/file count label, RTL chevrons, and root badge re-render live
        const _waveM2OriginalApplyWebLocale = typeof applyWebLocale === "function" ? applyWebLocale : null;
        if (_waveM2OriginalApplyWebLocale) {
            applyWebLocale = function applyWebLocaleWithWaveM2(locale, persist = false) {
                const res = _waveM2OriginalApplyWebLocale(locale, persist);
                updateProjectExplorerCountsUi();
                if (m2SidebarMode === "files") {
                    renderProjectFilesTree();
                }
                return res;
            };
        }

        // Hook selectBinderPreviewDoc so selecting a Binder doc does not overwrite an unrelated Project File
        const _waveM2OriginalSelectBinder = typeof selectBinderPreviewDoc === "function" ? selectBinderPreviewDoc : null;
        if (_waveM2OriginalSelectBinder) {
            selectBinderPreviewDoc = function selectBinderPreviewDocWithWaveM2(docKey) {
                m2ActiveFilePath = null;
                return _waveM2OriginalSelectBinder(docKey);
            };
        }

        // Hook editor render/save functions so toolbar & programmatic edits also persist to active Project File
        const _waveM2OrigUpdateMd = typeof updateLivePreview === "function" ? updateLivePreview : null;
        if (_waveM2OrigUpdateMd) {
            updateLivePreview = function updateLivePreviewWithWaveM2() {
                const res = _waveM2OrigUpdateMd.apply(this, arguments);
                if (!m2SuppressEditorSync && m2ActiveFilePath) syncActiveProjectFileFromEditor("editor");
                return res;
            };
        }
        const _waveM2OrigUpdateLx = typeof updateLiveLatexPreview === "function" ? updateLiveLatexPreview : null;
        if (_waveM2OrigUpdateLx) {
            updateLiveLatexPreview = function updateLiveLatexPreviewWithWaveM2() {
                const res = _waveM2OrigUpdateLx.apply(this, arguments);
                if (!m2SuppressEditorSync && m2ActiveFilePath) syncActiveProjectFileFromEditor("latex");
                return res;
            };
        }
        const _waveM2OrigUpdateDx = typeof updateLiveDocxPreview === "function" ? updateLiveDocxPreview : null;
        if (_waveM2OrigUpdateDx) {
            updateLiveDocxPreview = function updateLiveDocxPreviewWithWaveM2() {
                const res = _waveM2OrigUpdateDx.apply(this, arguments);
                if (!m2SuppressEditorSync && m2ActiveFilePath) syncActiveProjectFileFromEditor("docx");
                return res;
            };
        }
        const _waveM2OrigSaveDs = typeof saveDataStudioState === "function" ? saveDataStudioState : null;
        if (_waveM2OrigSaveDs) {
            saveDataStudioState = function saveDataStudioStateWithWaveM2() {
                const res = _waveM2OrigSaveDs.apply(this, arguments);
                if (!m2SuppressEditorSync && m2ActiveFilePath) syncActiveProjectFileFromEditor("datastudio");
                return res;
            };
        }

        function wireWaveM2EditorPersistence() {
            const pairs = [
                ["live-markdown-input", "editor"],
                ["live-latex-input", "latex"],
                ["live-docx-input", "docx"],
                ["web-sql-input", "sql"],
                ["zotero-mendeley-input", "bib"]
            ];
            pairs.forEach(([elId, kind]) => {
                const el = document.getElementById(elId);
                if (el && typeof el.addEventListener === "function" && !el._m2SyncWired) {
                    el._m2SyncWired = true;
                    el.addEventListener("input", () => syncActiveProjectFileFromEditor(kind));
                }
            });
            const treeEl = document.getElementById("m2-project-files-tree");
            if (treeEl && typeof treeEl.addEventListener === "function" && !treeEl._m2ClickWired) {
                treeEl._m2ClickWired = true;
                treeEl.addEventListener("click", handleProjectTreeClick);
            }
        }

        function initWaveM2Explorer() {
            restoreProjectExplorerState();
            wireWaveM2EditorPersistence();
            renderProjectFilesTree();
            setSidebarExplorerMode(m2SidebarMode, { persist: false });
            m2ExplorerInitialized = true;
            return {
                initialized: true,
                mode: m2SidebarMode,
                stats: getProjectFilesStats()
            };
        }
