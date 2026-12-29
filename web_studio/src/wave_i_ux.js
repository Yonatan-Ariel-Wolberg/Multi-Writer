/* ============================================================================
 * Multi-Writer Web Studio — Workspace Focus Presets, Welcome Hub & Shortcuts
 * ============================================================================
 * Module:       web_studio/src/wave_i_ux.js
 * Layer / Role: Web Studio (Focus Presets, Full-Screen Mode & Shortcut Guide)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+ & DOM / localStorage APIs (zero external CDNs)
 *
 * Purpose:
 *   Implements curated workspace focus presets (`academic_latex`,
 *   `novel_scrivener`, `data_sql_notebooks`, `office_suite`, `full_studio`),
 *   collapsible hero / full-screen focus mode, Quick-Start Welcome Hub
 *   templates, offline readiness telemetry, and the searchable keyboard
 *   shortcut cheat-sheet modal (`?`).
 *
 * Security & Rootless Invariants:
 *   - 100% offline client-side DOM state: zero external network requests,
 *     zero dynamic code evaluation, and zero premature HTML script-close tokens.
 *   - All persisted UI preferences use safe `localStorage` wrappers that
 *     degrade cleanly in restricted or sandboxed browser contexts.
 *
 * Key Exports (Studio Scope):
 *   - `WEB_FOCUS_PRESETS`, `WEB_WELCOME_STARTER_TEMPLATES`,
 *     `WEB_SHORTCUT_CATALOG`, `ALL_WEB_STUDIO_TABS`, `ALL_WEB_WORKSPACES`
 *   - `applyWebFocusPreset`, `getActiveWebFocusPreset`, `setWebFullScreenFocus`,
 *     `toggleWebFullScreenFocus`, `openWebWelcomeHub`, `getWebOfflineReadinessStatus`
 * ============================================================================ */
/* @PART:WAVE_I_TEST_DEFS */
                ,
                { id: 58, run: () => {
                    const prevPreset = getActiveWebFocusPreset();
                    const prevTab = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
                    const expectedIds = ["academic_latex", "novel_scrivener", "data_sql_notebooks", "office_suite", "full_studio"];
                    const allDefined = expectedIds.every((id) => Boolean(WEB_FOCUS_PRESETS[id]));
                    const rAcad = applyWebFocusPreset("academic_latex", { persist: true, activatePrimary: true });
                    const storedAcad = typeof safeStorageGet === "function" ? safeStorageGet(WEB_FOCUS_PRESET_STORAGE_KEY) : null;
                    const rNovel = applyWebFocusPreset("novel_scrivener", { persist: true, activatePrimary: true });
                    const rData = applyWebFocusPreset("data_sql_notebooks", { persist: true, activatePrimary: true });
                    const rOffice = applyWebFocusPreset("office_suite", { persist: true, activatePrimary: true });
                    const rFull = applyWebFocusPreset("full_studio", { persist: true, activatePrimary: false });
                    applyWebFocusPreset(prevPreset || "full_studio", { persist: false, activatePrimary: false });
                    if (typeof showStudioTab === "function" && prevTab) showStudioTab(prevTab);
                    return allDefined &&
                        rAcad.presetId === "academic_latex" && rAcad.primaryTab === "latex" && storedAcad === "academic_latex" &&
                        rAcad.visibleTabs.includes("latex") && !rAcad.visibleTabs.includes("corkboard") &&
                        rNovel.presetId === "novel_scrivener" && rNovel.primaryTab === "chapters" && rNovel.visibleTabs.includes("corkboard") &&
                        rData.presetId === "data_sql_notebooks" && rData.primaryTab === "datastudio" && rData.visibleTabs.includes("notebook") &&
                        rOffice.presetId === "office_suite" && rOffice.primaryTab === "docx" && rOffice.visibleTabs.includes("slides") &&
                        rFull.presetId === "full_studio" && rFull.visibleTabs.length === 14;
                }},
                { id: 59, run: () => {
                    const prevState = isWebFullScreenFocus();
                    const onRes = setWebFullScreenFocus(true, true);
                    const persistedOn = typeof safeStorageGet === "function" ? safeStorageGet(WEB_FULLSCREEN_FOCUS_STORAGE_KEY) : null;
                    const toggledOff = toggleWebFullScreenFocus();
                    setWebFullScreenFocus(prevState, false);
                    const hasBody = Boolean(document && document.body && document.body.classList);
                    return onRes.enabled === true &&
                        persistedOn === "1" &&
                        toggledOff.enabled === false &&
                        (!hasBody || document.body.classList.contains("mw-focus-fullscreen") === prevState);
                }},
                { id: 60, run: () => {
                    const readiness = getWebOfflineReadinessStatus();
                    const openRes = openWebWelcomeHub();
                    const closeRes = closeWebWelcomeHub();
                    const requiredTemplates = ["phd_thesis", "journal_manuscript", "novel_chapter", "data_sql_analysis", "slide_deck"];
                    const templatesOk = requiredTemplates.every((k) => Boolean(WEB_WELCOME_STARTER_TEMPLATES[k]));
                    // Snapshot & restore user state while testing 1-click template launch
                    const mdEl = document.getElementById("live-markdown-input");
                    const texEl = document.getElementById("live-latex-input");
                    const docxEl = document.getElementById("live-docx-input");
                    const snapMd = mdEl ? mdEl.value : null;
                    const snapTex = texEl ? texEl.value : null;
                    const snapDocx = docxEl ? docxEl.value : null;
                    const prevPreset = getActiveWebFocusPreset();
                    const prevTab = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
                    const launchRes = launchWebQuickStartTemplate("phd_thesis", { persist: false });
                    if (mdEl && snapMd !== null) mdEl.value = snapMd;
                    if (texEl && snapTex !== null) texEl.value = snapTex;
                    if (docxEl && snapDocx !== null) docxEl.value = snapDocx;
                    applyWebFocusPreset(prevPreset || "full_studio", { persist: false, activatePrimary: false });
                    if (typeof showStudioTab === "function" && prevTab) showStudioTab(prevTab);
                    if (typeof updateLivePreview === "function") updateLivePreview();
                    if (typeof updateLiveLatexPreview === "function") updateLiveLatexPreview();
                    if (typeof updateLiveDocxPreview === "function") updateLiveDocxPreview();
                    return readiness.offlineReady === true &&
                        readiness.zeroCdn === true &&
                        openRes.open === true &&
                        closeRes.open === false &&
                        templatesOk &&
                        launchRes.ok === true &&
                        launchRes.presetId === "academic_latex";
                }},
                { id: 61, run: () => {
                    const catKeys = WEB_SHORTCUT_CATEGORIES.map((c) => c.id);
                    const usedCats = new Set(WEB_SHORTCUT_CATALOG.map((s) => s.category));
                    const openRes = openWebShortcutCheatSheet();
                    const searchPal = filterWebShortcuts("Command Palette", "all");
                    const searchCat = filterWebShortcuts("", "navigation");
                    const closeRes = closeWebShortcutCheatSheet();
                    const ignoreTextarea = shouldIgnoreShortcutKeyTarget({ tagName: "TEXTAREA" });
                    const ignoreInput = shouldIgnoreShortcutKeyTarget({ tagName: "INPUT" });
                    const allowBody = shouldIgnoreShortcutKeyTarget({ tagName: "BODY" });
                    return WEB_SHORTCUT_CATALOG.length >= 30 &&
                        catKeys.length === 6 &&
                        usedCats.size === 6 &&
                        openRes.open === true &&
                        openRes.totalShortcuts >= 30 &&
                        searchPal.length >= 1 &&
                        searchCat.length >= 4 &&
                        closeRes.open === false &&
                        ignoreTextarea === true &&
                        ignoreInput === true &&
                        allowBody === false;
                }},
                { id: 62, run: () => {
                    const locales = ["en", "es", "fr", "de", "ar", "he"];
                    const wiKeys = [
                        "wi_focus_label",
                        "wi_preset_academic_latex",
                        "wi_preset_novel_scrivener",
                        "wi_preset_data_sql_notebooks",
                        "wi_preset_office_suite",
                        "wi_preset_full_studio",
                        "wi_focus_mode_enter",
                        "wi_focus_mode_exit",
                        "wi_quick_start_btn",
                        "wi_welcome_title",
                        "wi_shortcuts_btn",
                        "wi_shortcuts_title",
                        "wi_shortcuts_search_placeholder"
                    ];
                    const allPresent = locales.every((loc) =>
                        WEB_I18N_CATALOG[loc] && wiKeys.every((k) => typeof WEB_I18N_CATALOG[loc][k] === "string" && WEB_I18N_CATALOG[loc][k].length > 0)
                    );
                    const nonEnDistinct = ["es", "fr", "de", "ar", "he"].every((loc) => {
                        const diff = wiKeys.filter((k) => WEB_I18N_CATALOG[loc][k] !== WEB_I18N_CATALOG.en[k]);
                        return diff.length >= 10;
                    });
                    const prevLoc = webCurrentLocale;
                    const arRes = applyWebLocale("ar", false);
                    const heRes = applyWebLocale("he", false);
                    const enRes = applyWebLocale("en", false);
                    if (prevLoc && prevLoc !== "en") applyWebLocale(prevLoc, false);
                    return allPresent && nonEnDistinct && arRes.isRtl === true && heRes.isRtl === true && enRes.isRtl === false;
                }},
                { id: 63, run: () => {
                    const prevTheme = typeof document !== "undefined" && document.documentElement && document.documentElement.getAttribute
                        ? (document.documentElement.getAttribute("data-theme") || "light")
                        : "light";
                    const themesOk = ["light", "dark", "sepia"].every((th) => {
                        if (typeof applyWebTheme === "function") applyWebTheme(th, false);
                        return WEB_THEME_ORDER.includes(th);
                    });
                    if (typeof applyWebTheme === "function") applyWebTheme(prevTheme, false);
                    return themesOk &&
                        typeof getWebFocusPresetTabIds === "function" &&
                        getWebFocusPresetTabIds("full_studio").length === 14 &&
                        getWebFocusPresetTabIds("academic_latex").length < 14;
                }},
                { id: 64, run: () => {
                    const prevPreset = getActiveWebFocusPreset();
                    const prevTab = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
                    applyWebFocusPreset("office_suite", { persist: false, activatePrimary: true });
                    const hasFullCmd = WEB_COMMAND_PALETTE_ITEMS.some((c) => c.id === "wi-focus-full_studio");
                    const hasWelcomeCmd = WEB_COMMAND_PALETTE_ITEMS.some((c) => c.id === "wi-welcome-hub");
                    const hasShortcutsCmd = WEB_COMMAND_PALETTE_ITEMS.some((c) => c.id === "wi-shortcut-cheatsheet");
                    const hasFocusModeCmd = WEB_COMMAND_PALETTE_ITEMS.some((c) => c.id === "wi-fullscreen-focus");
                    // Command palette / direct jump to a filtered tab (e.g. latex while in office_suite) must always succeed
                    if (typeof showStudioTab === "function") showStudioTab("latex");
                    const activeAfterJump = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "latex";
                    applyWebFocusPreset(prevPreset || "full_studio", { persist: false, activatePrimary: false });
                    if (typeof showStudioTab === "function" && prevTab) showStudioTab(prevTab);
                    return hasFullCmd && hasWelcomeCmd && hasShortcutsCmd && hasFocusModeCmd && activeAfterJump === "latex";
                }}
/* @END:WAVE_I_TEST_DEFS */

        // =====================================================================
        // Wave I: Final UX Polish — Workspace Focus Presets, Collapsible Hero /
        // Full-Screen Focus Mode, Quick-Start Welcome Hub & Searchable
        // Keyboard Shortcut Cheat-Sheet (?)
        // =====================================================================

        const WEB_FOCUS_PRESET_STORAGE_KEY = "mw_web_focus_preset";
        const WEB_FULLSCREEN_FOCUS_STORAGE_KEY = "mw_web_hero_collapsed";
        const WEB_QUICKSTART_DISMISSED_KEY = "mw_web_quickstart_dismissed";

        const ALL_WEB_STUDIO_TABS = Object.freeze([
            "editor", "latex", "docx", "chapters", "slides",
            "corkboard", "plottr", "snowflake",
            "zotero",
            "datastudio", "notebook", "knime", "assetshelf",
            "diff"
        ]);

        const ALL_WEB_WORKSPACES = Object.freeze(["write", "plan", "cite", "data", "review"]);

        const WEB_FOCUS_PRESETS = Object.freeze({
            academic_focus: Object.freeze({
                id: "academic_focus",
                i18nKey: "wi_preset_academic_focus",
                label: "Academic Focus",
                primaryTab: "editor",
                workspaces: Object.freeze(["write", "cite", "data"]),
                tabs: Object.freeze(["editor", "latex", "datastudio", "zotero"]),
                recommendedTemplate: "phd_dissertation"
            }),
            zen_writer: Object.freeze({
                id: "zen_writer",
                i18nKey: "wi_preset_zen_writer",
                label: "Zen Writer",
                primaryTab: "editor",
                workspaces: Object.freeze(["write"]),
                tabs: Object.freeze(["editor"]),
                recommendedTemplate: "academic_article"
            }),
            academic_latex: Object.freeze({
                id: "academic_latex",
                i18nKey: "wi_preset_academic_latex",
                label: "Academic+",
                primaryTab: "latex",
                workspaces: Object.freeze(["write", "cite", "data", "review"]),
                tabs: Object.freeze(["latex", "editor", "zotero", "datastudio", "assetshelf", "diff"]),
                recommendedTemplate: "phd_dissertation"
            }),
            novel_scrivener: Object.freeze({
                id: "novel_scrivener",
                i18nKey: "wi_preset_novel_scrivener",
                label: "Fiction & BookSpine",
                primaryTab: "chapters",
                workspaces: Object.freeze(["write", "plan", "review"]),
                tabs: Object.freeze(["editor", "chapters", "corkboard", "plottr", "snowflake", "diff"]),
                recommendedTemplate: "fiction_novel"
            }),
            data_sql_notebooks: Object.freeze({
                id: "data_sql_notebooks",
                i18nKey: "wi_preset_data_sql_notebooks",
                label: "Data & KernelPad",
                primaryTab: "datastudio",
                workspaces: Object.freeze(["data", "write", "review"]),
                tabs: Object.freeze(["datastudio", "notebook", "knime", "assetshelf", "editor", "diff"]),
                recommendedTemplate: "tech_whitepaper"
            }),
            office_suite: Object.freeze({
                id: "office_suite",
                i18nKey: "wi_preset_office_suite",
                label: "CodexPage & Decks",
                primaryTab: "docx",
                workspaces: Object.freeze(["write", "data", "review"]),
                tabs: Object.freeze(["docx", "slides", "datastudio", "editor", "diff"]),
                recommendedTemplate: "prof_meeting_memo"
            }),
            full_studio: Object.freeze({
                id: "full_studio",
                i18nKey: "wi_preset_full_studio",
                label: "Full Suite",
                primaryTab: "editor",
                workspaces: ALL_WEB_WORKSPACES,
                tabs: ALL_WEB_STUDIO_TABS,
                recommendedTemplate: "academic_article"
            })
        });

        const WEB_WELCOME_STARTER_TEMPLATES = Object.freeze({
            phd_thesis: Object.freeze({
                id: "phd_thesis",
                i18nKey: "wi_tpl_phd_thesis",
                label: "PhD Thesis",
                presetId: "academic_latex",
                templateId: "phd_dissertation",
                targetTab: "latex"
            }),
            journal_manuscript: Object.freeze({
                id: "journal_manuscript",
                i18nKey: "wi_tpl_journal_ms",
                label: "Journal Manuscript",
                presetId: "academic_latex",
                templateId: "journal_oxford_bioinformatics",
                targetTab: "latex"
            }),
            novel_chapter: Object.freeze({
                id: "novel_chapter",
                i18nKey: "wi_tpl_novel_ch",
                label: "Novel Chapter",
                presetId: "novel_scrivener",
                templateId: "fiction_novel",
                targetTab: "chapters"
            }),
            data_sql_analysis: Object.freeze({
                id: "data_sql_analysis",
                i18nKey: "wi_tpl_data_sql",
                label: "Data & SQL Analysis",
                presetId: "data_sql_notebooks",
                templateId: null,
                targetTab: "datastudio"
            }),
            slide_deck: Object.freeze({
                id: "slide_deck",
                i18nKey: "wi_tpl_slide_deck",
                label: "Slide Deck",
                presetId: "office_suite",
                templateId: "beamer_presentation",
                targetTab: "slides"
            })
        });

        const WEB_SHORTCUT_CATEGORIES = Object.freeze([
            Object.freeze({ id: "navigation", i18nKey: "wi_shortcuts_cat_navigation", label: "Navigation & Focus" }),
            Object.freeze({ id: "file_io", i18nKey: "wi_shortcuts_cat_file_io", label: "File & Project I/O" }),
            Object.freeze({ id: "editing", i18nKey: "wi_shortcuts_cat_editing", label: "Writing & Formatting" }),
            Object.freeze({ id: "workspace_views", i18nKey: "wi_shortcuts_cat_workspace_views", label: "Workspace & Layout" }),
            Object.freeze({ id: "research_data", i18nKey: "wi_shortcuts_cat_research_data", label: "Citations, Data & Diagrams" }),
            Object.freeze({ id: "accessibility_theme", i18nKey: "wi_shortcuts_cat_accessibility_theme", label: "Themes & Accessibility" })
        ]);

        // 36 shortcuts across 6 categories
        const WEB_SHORTCUT_CATALOG = Object.freeze([
            // 1. Navigation & Focus (6)
            Object.freeze({ id: "sc_cmd_palette", category: "navigation", keys: ["Ctrl", "K"], action: "Open Universal Command Palette", desc: "Jump to any tab, template, export, or preset instantly" }),
            Object.freeze({ id: "sc_cheatsheet", category: "navigation", keys: ["?"], action: "Open Keyboard Shortcut Cheat-Sheet", desc: "Press ? anywhere outside text inputs to search shortcuts" }),
            Object.freeze({ id: "sc_preset_acad", category: "navigation", keys: ["Alt", "1"], action: "Focus Preset: Academic & LaTeX", desc: "Filter Studio to LaTeX, Markdown, Zotero, Data, Assets & Diff" }),
            Object.freeze({ id: "sc_preset_novel", category: "navigation", keys: ["Alt", "2"], action: "Focus Preset: Novel & Scrivener", desc: "Filter Studio to Scrivenings, Corkboard, Plottr & Snowflake" }),
            Object.freeze({ id: "sc_preset_data", category: "navigation", keys: ["Alt", "3"], action: "Focus Preset: Data, SQL & Notebooks", desc: "Filter Studio to Data Studio, Notebook (.ipynb), KNIME & Assets" }),
            Object.freeze({ id: "sc_preset_office_full", category: "navigation", keys: ["Alt", "4 / 5"], action: "Focus Preset: Office Suite / Full Studio", desc: "Alt+4 switches to Office Suite; Alt+5 restores all 14 modules" }),

            // 2. File & Project I/O (6)
            Object.freeze({ id: "sc_save_disk", category: "file_io", keys: ["Ctrl", "S"], action: "Save Active Tab to Local Disk", desc: "Writes active file directly via File System Access API or download" }),
            Object.freeze({ id: "sc_open_disk", category: "file_io", keys: ["Ctrl", "O"], action: "Open Local File from Disk", desc: "Load .md, .tex, .txt, .csv, .tsv, or .mwproj.json offline" }),
            Object.freeze({ id: "sc_save_project", category: "file_io", keys: ["Ctrl", "Shift", "S"], action: "Export Full Workspace (.mwproj.json)", desc: "Save all tabs, Data Studio tables, and settings in one JSON file" }),
            Object.freeze({ id: "sc_export_docx", category: "file_io", keys: ["Ctrl", "Shift", "E"], action: "Export Genuine Microsoft Word (.docx)", desc: "Generate client-side OpenXML .docx with styles and numbering" }),
            Object.freeze({ id: "sc_idb_snapshot", category: "file_io", keys: ["Ctrl", "Alt", "I"], action: "Save Snapshot to IndexedDB", desc: "Persist large offline workspace snapshots locally in browser DB" }),
            Object.freeze({ id: "sc_privacy_scan", category: "file_io", keys: ["Ctrl", "Shift", "P"], action: "Run Offline Privacy & Secret Scan", desc: "Detect SA IDs, PAT/SUBJ/MRN/SAMPLE/CASE IDs, local paths, and API keys" }),

            // 3. Writing & Formatting (6)
            Object.freeze({ id: "sc_bold", category: "editing", keys: ["Ctrl", "B"], action: "Bold Selection", desc: "Wrap selected prose in bold markup across active editor" }),
            Object.freeze({ id: "sc_italic", category: "editing", keys: ["Ctrl", "I"], action: "Italic Selection", desc: "Wrap selected prose in emphasis markup across active editor" }),
            Object.freeze({ id: "sc_inline_code", category: "editing", keys: ["Ctrl", "`"], action: "Insert 10 pt Inline Code", desc: "Wrap selection as inline code (`code` or \\texttt{code})" }),
            Object.freeze({ id: "sc_code_block", category: "editing", keys: ["Ctrl", "Shift", "C"], action: "Open 38-Language 10 pt Code Block Picker", desc: "Insert topology-preserving 10 pt code block in MD, LaTeX, or Word" }),
            Object.freeze({ id: "sc_symbol_picker", category: "editing", keys: ["Ctrl", "Shift", "U"], action: "Open 350+ Cross-Editor Symbol Picker", desc: "Search 12 symbol categories inserting \\latex or Unicode glyphs" }),
            Object.freeze({ id: "sc_slash_cmds", category: "editing", keys: ["/landscape"], action: "Editor Slash Commands", desc: "Type /landscape, /portrait, /pagenumber, or /mermaid in editor" }),

            // 4. Workspace & Layout (6)
            Object.freeze({ id: "sc_fullscreen_focus", category: "workspace_views", keys: ["Ctrl", "Shift", "F"], action: "Toggle Collapsible Hero / Full-Screen Focus", desc: "Collapse marketing Hero banner for distraction-free full-viewport editing" }),
            Object.freeze({ id: "sc_minimal_chrome", category: "workspace_views", keys: ["Ctrl", "Shift", "M"], action: "Toggle Minimalist vs Full Studio Chrome", desc: "Switch between calm Minimalist Chrome and classic full toolbar" }),
            Object.freeze({ id: "sc_toggle_binder", category: "workspace_views", keys: ["Alt", "B"], action: "Toggle Project Binder Sidebar", desc: "Collapse or reveal the left manuscript Binder navigation tree" }),
            Object.freeze({ id: "sc_toggle_inspector", category: "workspace_views", keys: ["Ctrl", "Shift", "I"], action: "Toggle Offline AI & Inspector Dock", desc: "Show or hide right-side Inspector, Entities, AI & Assets panel" }),
            Object.freeze({ id: "sc_sync_views", category: "workspace_views", keys: ["Ctrl", "Alt", "S"], action: "Sync 5 Views (MD / LaTeX / Word / Scenes)", desc: "Propagate current draft content cleanly across synchronized panes" }),
            Object.freeze({ id: "sc_zoom_canvas", category: "workspace_views", keys: ["Ctrl", "+ / - / 0"], action: "Zoom Editor Canvas In / Out / Reset", desc: "Adjust live Studio editor typography scale (80% to 150%)" }),

            // 5. Citations, Data & Diagrams (6)
            Object.freeze({ id: "sc_zotero_lib", category: "research_data", keys: ["Alt", "Z"], action: "Jump to Zotero / BibTeX Library", desc: "Manage collections, CSL styles, duplicates, RIS & CSL-JSON export" }),
            Object.freeze({ id: "sc_data_sql", category: "research_data", keys: ["Alt", "S"], action: "Jump to Data Studio & Offline SQL", desc: "Run read-only SQL queries, Pivot Tables & Tableau/Plotly charts" }),
            Object.freeze({ id: "sc_notebook", category: "research_data", keys: ["Alt", "N"], action: "Jump to Offline Notebook (.ipynb)", desc: "Execute local JS/Stat/SQL cells and export nbformat 4.5 notebooks" }),
            Object.freeze({ id: "sc_grammar_check", category: "research_data", keys: ["Alt", "G"], action: "Open Pure-MIT Offline Grammar Checker", desc: "Audit a/an phonetics, homophones, delimiters & en_GB/en_US style" }),
            Object.freeze({ id: "sc_smart_diagrams", category: "research_data", keys: ["Alt", "D"], action: "Open Smart Diagrams SVG Generator", desc: "Build 7 pure-MIT vector diagram families (Chevron, Cycle, Venn, etc.)" }),
            Object.freeze({ id: "sc_table_builder", category: "research_data", keys: ["Alt", "T"], action: "Open Visual Complex Table Builder", desc: "Merge/split cells, add \\diagbox headers & export LaTeX/MD/HTML" }),

            // 6. Themes & Accessibility (6)
            Object.freeze({ id: "sc_cycle_theme", category: "accessibility_theme", keys: ["Alt", "Shift", "T"], action: "Cycle Studio Theme (Light / Dark / Sepia)", desc: "Switch between Warm Paper, Midnight Slate, and Book Sepia palettes" }),
            Object.freeze({ id: "sc_welcome_hub", category: "accessibility_theme", keys: ["Alt", "Shift", "W"], action: "Open Quick-Start Focus Launcher", desc: "Launch a Focus Preset or 1-click starter template with offline badge" }),
            Object.freeze({ id: "sc_read_aloud", category: "accessibility_theme", keys: ["Alt", "Shift", "R"], action: "Toggle Local Offline Read-Aloud TTS", desc: "Speak active manuscript text offline using browser speechSynthesis" }),
            Object.freeze({ id: "sc_locale_switch", category: "accessibility_theme", keys: ["Alt", "Shift", "L"], action: "Focus 6-Locale Language & RTL Switcher", desc: "Switch seamlessly across EN, ES, FR, DE, AR (RTL) & HE (RTL)" }),
            Object.freeze({ id: "sc_tab_focus", category: "accessibility_theme", keys: ["Tab / Shift+Tab"], action: "Keyboard Focus Traversal", desc: "Navigate controls with high-contrast WCAG-AA focus-visible rings" }),
            Object.freeze({ id: "sc_escape_modal", category: "accessibility_theme", keys: ["Esc"], action: "Close Active Modal or Command Palette", desc: "Dismiss Command Palette, Welcome Hub, or Shortcut Cheat-Sheet" })
        ]);

        let webActiveFocusPreset = "full_studio";
        let webFullScreenFocusActive = false;
        let webShortcutActiveCategory = "all";
        let webShortcutSearchQuery = "";

        function _wiText(key, fallback) {
            const loc = (typeof webCurrentLocale === "string" && WEB_I18N_CATALOG[webCurrentLocale])
                ? webCurrentLocale
                : "en";
            const dict = WEB_I18N_CATALOG[loc] || WEB_I18N_CATALOG.en || {};
            if (Object.prototype.hasOwnProperty.call(dict, key)) return dict[key];
            if (WEB_I18N_CATALOG.en && Object.prototype.hasOwnProperty.call(WEB_I18N_CATALOG.en, key)) {
                return WEB_I18N_CATALOG.en[key];
            }
            return fallback;
        }

        function _extractTabIdFromButton(btn) {
            if (!btn || typeof btn.getAttribute !== "function") return "";
            const explicit = btn.getAttribute("data-tab");
            if (explicit) return explicit;
            const oc = btn.getAttribute("onclick") || "";
            const m = oc.match(/showStudioTab\(['"]([^'"]+)['"]\)/);
            return m ? m[1] : "";
        }

        function getActiveWebFocusPreset() {
            return webActiveFocusPreset;
        }

        function getWebFocusPresetTabIds(presetId) {
            const safeId = Object.prototype.hasOwnProperty.call(WEB_FOCUS_PRESETS, presetId)
                ? presetId
                : "full_studio";
            return WEB_FOCUS_PRESETS[safeId].tabs.slice();
        }

        function _syncFocusPresetDomFiltering(preset) {
            const allowedTabs = new Set(preset.tabs);
            const allowedWorkspaces = new Set(preset.workspaces);

            if (typeof document.querySelectorAll === "function") {
                document.querySelectorAll(".rail-ws-btn").forEach((rb) => {
                    const ws = rb.getAttribute ? rb.getAttribute("data-workspace") : "";
                    if (ws && rb.classList) {
                        rb.classList.toggle("focus-preset-hidden", !allowedWorkspaces.has(ws));
                    }
                });

                document.querySelectorAll(".studio-tab-btn").forEach((btn) => {
                    const tabId = _extractTabIdFromButton(btn);
                    if (tabId && btn.classList) {
                        btn.classList.toggle("focus-preset-hidden", !allowedTabs.has(tabId));
                    }
                });

                document.querySelectorAll(".wi-focus-pill[data-focus-preset]").forEach((pill) => {
                    const pid = pill.getAttribute ? pill.getAttribute("data-focus-preset") : "";
                    const isAct = pid === preset.id;
                    if (pill.classList) pill.classList.toggle("active", isAct);
                    if (pill.setAttribute) pill.setAttribute("aria-pressed", isAct ? "true" : "false");
                });

                document.querySelectorAll(".wi-welcome-card[data-welcome-preset]").forEach((card) => {
                    const pid = card.getAttribute ? card.getAttribute("data-welcome-preset") : "";
                    if (card.classList) card.classList.toggle("active", pid === preset.id);
                });
            }

            const countBadge = document.getElementById("web-focus-preset-count");
            if (countBadge) {
                countBadge.textContent = `${preset.tabs.length}/${ALL_WEB_STUDIO_TABS.length}`;
            }

            const previewEl = document.getElementById("desktop-studio-preview");
            if (previewEl && typeof previewEl.setAttribute === "function") {
                previewEl.setAttribute("data-focus-preset", preset.id);
            }
        }

        function applyWebFocusPreset(presetId, options = {}) {
            const safeId = Object.prototype.hasOwnProperty.call(WEB_FOCUS_PRESETS, presetId)
                ? presetId
                : "full_studio";
            const preset = WEB_FOCUS_PRESETS[safeId];
            const persist = options && options.persist !== undefined ? Boolean(options.persist) : true;
            const activatePrimary = options && options.activatePrimary !== undefined ? Boolean(options.activatePrimary) : true;

            webActiveFocusPreset = safeId;
            _syncFocusPresetDomFiltering(preset);

            const currentTab = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
            if (activatePrimary) {
                if (typeof showStudioTab === "function") {
                    showStudioTab(preset.primaryTab);
                }
            } else if (!preset.tabs.includes(currentTab)) {
                if (typeof showStudioTab === "function") {
                    showStudioTab(preset.primaryTab);
                }
            } else {
                // Re-apply filtering after ensuring active tab stays visible
                _syncFocusPresetDomFiltering(preset);
            }

            if (persist && typeof safeStorageSet === "function") {
                safeStorageSet(WEB_FOCUS_PRESET_STORAGE_KEY, safeId);
            }
            if (persist && typeof setAutosaveStatus === "function") {
                const localizedName = _wiText(preset.i18nKey, preset.label);
                setAutosaveStatus(`● ${localizedName} (${preset.tabs.length}/${ALL_WEB_STUDIO_TABS.length})`);
            }

            return {
                presetId: preset.id,
                label: _wiText(preset.i18nKey, preset.label),
                primaryTab: preset.primaryTab,
                visibleTabs: preset.tabs.slice(),
                visibleWorkspaces: preset.workspaces.slice()
            };
        }

        // Enhance selectPreviewWorkspace & showStudioTab so filtered presets work
        // smoothly while Ctrl+K Command Palette can ALWAYS jump to any module.
        const _waveIOriginalSelectPreviewWorkspace = typeof selectPreviewWorkspace === "function"
            ? selectPreviewWorkspace
            : null;

        selectPreviewWorkspace = function selectPreviewWorkspaceWithFocusPreset(wsKey) {
            const wsTabs = (typeof WEB_WORKSPACE_TABS !== "undefined" && WEB_WORKSPACE_TABS[wsKey])
                ? WEB_WORKSPACE_TABS[wsKey]
                : null;
            if (!wsTabs || wsTabs.length === 0) return;
            const preset = WEB_FOCUS_PRESETS[webActiveFocusPreset] || WEB_FOCUS_PRESETS.full_studio;
            const allowedInWs = wsTabs.filter((t) => preset.tabs.includes(t));
            const targetTab = allowedInWs.length > 0 ? allowedInWs[0] : wsTabs[0];
            if (typeof showStudioTab === "function") {
                showStudioTab(targetTab);
            } else if (_waveIOriginalSelectPreviewWorkspace) {
                _waveIOriginalSelectPreviewWorkspace(wsKey);
            }
        };

        const _waveIOriginalShowStudioTab = typeof showStudioTab === "function"
            ? showStudioTab
            : null;

        showStudioTab = function showStudioTabWithFocusPreset(tabId) {
            if (_waveIOriginalShowStudioTab) {
                _waveIOriginalShowStudioTab(tabId);
            }
            const preset = WEB_FOCUS_PRESETS[webActiveFocusPreset] || WEB_FOCUS_PRESETS.full_studio;
            _syncFocusPresetDomFiltering(preset);
            // If user jumped via Ctrl+K or API to a tab outside the active preset, keep that
            // chosen tab button & workspace visible so Command Palette always works cleanly.
            if (typeof document.querySelectorAll === "function") {
                const targetBtn = Array.from(document.querySelectorAll(".studio-tab-btn"))
                    .find((b) => _extractTabIdFromButton(b) === tabId);
                if (targetBtn && targetBtn.classList) {
                    targetBtn.classList.remove("focus-preset-hidden");
                    targetBtn.classList.remove("ws-hidden");
                }
                const targetWs = (typeof WEB_TAB_TO_WORKSPACE !== "undefined" && WEB_TAB_TO_WORKSPACE[tabId])
                    ? WEB_TAB_TO_WORKSPACE[tabId]
                    : "write";
                document.querySelectorAll(".rail-ws-btn").forEach((rb) => {
                    if (rb.getAttribute && rb.getAttribute("data-workspace") === targetWs && rb.classList) {
                        rb.classList.remove("focus-preset-hidden");
                    }
                });
            }
        };

        // ---------------------------------------------------------------------
        // Collapsible Hero / Full-Screen Distraction-Free Focus Mode
        // ---------------------------------------------------------------------
        function isWebFullScreenFocus() {
            return webFullScreenFocusActive;
        }

        function _syncFullScreenFocusButtons() {
            const labelKey = webFullScreenFocusActive ? "wi_focus_mode_exit" : "wi_focus_mode_enter";
            const fallback = webFullScreenFocusActive ? "Exit Focus Mode" : "Full-Screen Focus";
            const text = _wiText(labelKey, fallback);
            ["btn-web-fullscreen-focus", "studio-fullscreen-focus-btn"].forEach((btnId) => {
                const el = document.getElementById(btnId);
                if (!el) return;
                if (el.setAttribute) {
                    el.setAttribute("aria-pressed", webFullScreenFocusActive ? "true" : "false");
                    el.setAttribute("data-i18n", labelKey);
                }
                if (el.classList) el.classList.toggle("is-active", webFullScreenFocusActive);
                el.textContent = text;
            });
            const heroToggle = document.getElementById("btn-hero-collapse-focus");
            if (heroToggle) {
                const hk = webFullScreenFocusActive ? "wi_show_hero" : "wi_collapse_hero";
                heroToggle.textContent = _wiText(hk, webFullScreenFocusActive ? "Show Hero" : "Collapse Hero");
                if (heroToggle.setAttribute) {
                    heroToggle.setAttribute("data-i18n", hk);
                    heroToggle.setAttribute("aria-pressed", webFullScreenFocusActive ? "true" : "false");
                }
            }
        }

        function setWebFullScreenFocus(enabled, persist = true) {
            webFullScreenFocusActive = Boolean(enabled);
            if (document && document.body && document.body.classList) {
                document.body.classList.toggle("mw-focus-fullscreen", webFullScreenFocusActive);
            }
            const heroEl = document.getElementById("hero-section");
            if (heroEl && typeof heroEl.setAttribute === "function") {
                heroEl.setAttribute("aria-hidden", webFullScreenFocusActive ? "true" : "false");
            }
            _syncFullScreenFocusButtons();
            if (persist && typeof safeStorageSet === "function") {
                safeStorageSet(WEB_FULLSCREEN_FOCUS_STORAGE_KEY, webFullScreenFocusActive ? "1" : "0");
            }
            if (persist && typeof setAutosaveStatus === "function") {
                setAutosaveStatus(
                    webFullScreenFocusActive
                        ? `● ${_wiText("wi_focus_mode_enter", "Full-Screen Focus")} ON`
                        : `● ${_wiText("wi_focus_mode_exit", "Exit Focus Mode")}`
                );
            }
            return { enabled: webFullScreenFocusActive };
        }

        function toggleWebFullScreenFocus(forceState) {
            const next = forceState !== undefined ? Boolean(forceState) : !webFullScreenFocusActive;
            return setWebFullScreenFocus(next, true);
        }

        // ---------------------------------------------------------------------
        // Quick-Start Welcome Strip & Focus Launcher Modal
        // ---------------------------------------------------------------------
        function getWebOfflineReadinessStatus() {
            const extNodes = (typeof document !== "undefined" && typeof document.querySelectorAll === "function")
                ? Array.from(document.querySelectorAll('link[rel="stylesheet"][href^="http"], script[src^="http"]'))
                : [];
            const hasSw = typeof navigator !== "undefined" && Boolean(navigator.serviceWorker);
            const hasStorage = typeof localStorage !== "undefined";
            return {
                offlineReady: extNodes.length === 0,
                zeroCdn: extNodes.length === 0,
                serviceWorkerSupported: hasSw,
                localStorageSupported: hasStorage,
                badgeText: _wiText("wi_welcome_offline_ready", "100% Offline Ready · Zero CDN · Local Auto-Save")
            };
        }

        function openWebWelcomeHub() {
            const bd = document.getElementById("web-welcome-hub-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            const status = getWebOfflineReadinessStatus();
            const badgeEl = document.getElementById("wi-welcome-offline-badge");
            if (badgeEl) badgeEl.textContent = status.badgeText;
            const preset = WEB_FOCUS_PRESETS[webActiveFocusPreset] || WEB_FOCUS_PRESETS.full_studio;
            _syncFocusPresetDomFiltering(preset);
            return {
                open: true,
                activePreset: preset.id,
                templates: Object.keys(WEB_WELCOME_STARTER_TEMPLATES),
                offlineStatus: status
            };
        }

        function closeWebWelcomeHub() {
            const bd = document.getElementById("web-welcome-hub-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
            return { open: false };
        }

        function dismissWebQuickStartStrip(persist = true) {
            const strip = document.getElementById("web-quickstart-strip");
            if (strip && strip.classList) strip.classList.add("is-dismissed");
            if (persist && typeof safeStorageSet === "function") {
                safeStorageSet(WEB_QUICKSTART_DISMISSED_KEY, "1");
            }
            return { dismissed: true };
        }

        function launchWebQuickStartPreset(presetId) {
            const res = applyWebFocusPreset(presetId, { persist: true, activatePrimary: true });
            closeWebWelcomeHub();
            return res;
        }

        function launchWebQuickStartTemplate(templateKey, options = {}) {
            const spec = WEB_WELCOME_STARTER_TEMPLATES[templateKey];
            if (!spec) return { ok: false, templateKey };
            const persist = options && options.persist !== undefined ? Boolean(options.persist) : true;

            applyWebFocusPreset(spec.presetId, { persist, activatePrimary: false });
            if (spec.templateId && typeof applyCrossEditorTemplate === "function") {
                applyCrossEditorTemplate(spec.templateId);
            }
            if (typeof showStudioTab === "function") {
                showStudioTab(spec.targetTab);
            }
            if (spec.id === "data_sql_analysis") {
                if (typeof runWebSqlQueryUi === "function") runWebSqlQueryUi();
                if (typeof renderWebPivotTable === "function") renderWebPivotTable();
            } else if (spec.id === "slide_deck") {
                if (typeof syncSlidesFromMarkdown === "function") syncSlidesFromMarkdown(true);
            }
            closeWebWelcomeHub();
            return {
                ok: true,
                templateKey: spec.id,
                presetId: spec.presetId,
                targetTab: spec.targetTab,
                templateId: spec.templateId
            };
        }

        // ---------------------------------------------------------------------
        // Interactive Keyboard Shortcut Cheat-Sheet Modal (?)
        // ---------------------------------------------------------------------
        function shouldIgnoreShortcutKeyTarget(el) {
            if (!el) return false;
            const tag = String(el.tagName || "").toUpperCase();
            if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
            if (el.isContentEditable === true) return true;
            if (typeof el.getAttribute === "function") {
                const ce = el.getAttribute("contenteditable");
                if (ce === "" || ce === "true" || ce === "plaintext-only") return true;
            }
            return false;
        }

        function _shortcutCategoryLabel(catId) {
            const found = WEB_SHORTCUT_CATEGORIES.find((c) => c.id === catId);
            if (!found) return catId;
            return _wiText(found.i18nKey, found.label);
        }

        function filterWebShortcuts(query = "", category = "all") {
            const q = String(query || "").trim().toLowerCase();
            const cat = String(category || "all").trim().toLowerCase();
            webShortcutSearchQuery = q;
            webShortcutActiveCategory = cat;

            const filtered = WEB_SHORTCUT_CATALOG.filter((item) => {
                if (cat !== "all" && item.category !== cat) return false;
                if (!q) return true;
                const catLbl = _shortcutCategoryLabel(item.category);
                const haystack = `${item.keys.join(" ")} ${item.action} ${item.desc} ${item.category} ${catLbl}`.toLowerCase();
                return haystack.includes(q);
            });

            renderWebShortcutCheatSheet(filtered);
            return filtered;
        }

        function setWebShortcutCategory(catId) {
            const safeCat = (catId === "all" || WEB_SHORTCUT_CATEGORIES.some((c) => c.id === catId))
                ? catId
                : "all";
            webShortcutActiveCategory = safeCat;
            if (typeof document.querySelectorAll === "function") {
                document.querySelectorAll(".wi-shortcut-cat-btn[data-shortcut-cat]").forEach((btn) => {
                    const c = btn.getAttribute ? btn.getAttribute("data-shortcut-cat") : "";
                    const isAct = c === safeCat;
                    if (btn.classList) btn.classList.toggle("active", isAct);
                    if (btn.setAttribute) btn.setAttribute("aria-pressed", isAct ? "true" : "false");
                });
            }
            const searchEl = document.getElementById("wi-shortcut-search-input");
            const q = searchEl ? searchEl.value : webShortcutSearchQuery;
            return filterWebShortcuts(q, safeCat);
        }

        function renderWebShortcutCheatSheet(items) {
            const list = Array.isArray(items) ? items : WEB_SHORTCUT_CATALOG;
            const countEl = document.getElementById("wi-shortcut-match-count");
            if (countEl) {
                countEl.textContent = `${list.length} / ${WEB_SHORTCUT_CATALOG.length}`;
            }
            const container = document.getElementById("wi-shortcut-list");
            if (!container) return list;

            if (list.length === 0) {
                const emptyMsg = _wiText("wi_shortcuts_no_matches", "No shortcuts match your search.");
                container.innerHTML = `<div style="grid-column:1 / -1; padding:18px; text-align:center; color:var(--text-muted); font-size:0.84rem;">${escapeHtml(emptyMsg)}</div>`;
                return list;
            }

            const grouped = {};
            list.forEach((sc) => {
                if (!grouped[sc.category]) grouped[sc.category] = [];
                grouped[sc.category].push(sc);
            });

            const htmlParts = [];
            WEB_SHORTCUT_CATEGORIES.forEach((cat) => {
                const rows = grouped[cat.id];
                if (!rows || rows.length === 0) return;
                htmlParts.push(`<div class="wi-shortcut-group-heading">${escapeHtml(_shortcutCategoryLabel(cat.id))}</div>`);
                rows.forEach((sc) => {
                    const kbdHtml = sc.keys
                        .map((k) => `<kbd class="wi-kbd">${escapeHtml(k)}</kbd>`)
                        .join(`<span style="color:var(--text-subtle); font-size:0.7rem;">+</span>`);
                    htmlParts.push(
                        `<div class="wi-shortcut-row" data-shortcut-id="${escapeHtml(sc.id)}">` +
                        `<div>` +
                        `<div class="wi-shortcut-action">${escapeHtml(sc.action)}</div>` +
                        `<div class="wi-shortcut-desc">${escapeHtml(sc.desc)}</div>` +
                        `</div>` +
                        `<div class="wi-shortcut-keys">${kbdHtml}</div>` +
                        `</div>`
                    );
                });
            });
            container.innerHTML = htmlParts.join("");
            return list;
        }

        function openWebShortcutCheatSheet() {
            const bd = document.getElementById("web-shortcuts-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            const input = document.getElementById("wi-shortcut-search-input");
            if (input) {
                input.value = "";
                if (typeof input.focus === "function") input.focus();
            }
            const shown = setWebShortcutCategory("all");
            return {
                open: true,
                totalShortcuts: WEB_SHORTCUT_CATALOG.length,
                categoriesCount: WEB_SHORTCUT_CATEGORIES.length,
                visibleCount: shown.length
            };
        }

        function closeWebShortcutCheatSheet() {
            const bd = document.getElementById("web-shortcuts-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
            return { open: false };
        }

        // Register Wave I Commands in Ctrl+K Command Palette
        (function registerWaveICommandPaletteItems() {
            if (typeof WEB_COMMAND_PALETTE_ITEMS === "undefined" || !Array.isArray(WEB_COMMAND_PALETTE_ITEMS)) {
                return;
            }
            const additions = [
                { id: "wi-focus-academic_latex", cat: "Focus", label: "Focus Preset: Academic & LaTeX", run: () => applyWebFocusPreset("academic_latex") },
                { id: "wi-focus-novel_scrivener", cat: "Focus", label: "Focus Preset: Novel & Scrivener", run: () => applyWebFocusPreset("novel_scrivener") },
                { id: "wi-focus-data_sql_notebooks", cat: "Focus", label: "Focus Preset: Data, SQL & Notebooks", run: () => applyWebFocusPreset("data_sql_notebooks") },
                { id: "wi-focus-office_suite", cat: "Focus", label: "Focus Preset: Office Suite", run: () => applyWebFocusPreset("office_suite") },
                { id: "wi-focus-full_studio", cat: "Focus", label: "Focus Preset: Full Studio (Show All 14 Modules)", run: () => applyWebFocusPreset("full_studio") },
                { id: "wi-fullscreen-focus", cat: "Focus", label: "Toggle Collapsible Hero / Full-Screen Focus Mode (Ctrl+Shift+F)", run: () => toggleWebFullScreenFocus() },
                { id: "wi-welcome-hub", cat: "Start", label: "Open Quick-Start Focus Launcher & Templates", run: () => openWebWelcomeHub() },
                { id: "wi-shortcut-cheatsheet", cat: "Help", label: "Open Interactive Keyboard Shortcut Cheat-Sheet (?)", run: () => openWebShortcutCheatSheet() }
            ];
            additions.forEach((item) => {
                if (!WEB_COMMAND_PALETTE_ITEMS.some((existing) => existing.id === item.id)) {
                    WEB_COMMAND_PALETTE_ITEMS.push(item);
                }
            });
        })();

        // Global Keyboard Listeners for ? Cheat-Sheet, Escape, Alt+1..5 Presets, Ctrl+Shift+F
        function handleWaveIGlobalKeydown(event) {
            if (!event) return false;
            const key = event.key;

            // Escape closes Wave I modals cleanly
            if (key === "Escape") {
                const scBd = document.getElementById("web-shortcuts-backdrop");
                if (scBd && scBd.classList && scBd.classList.contains("open")) {
                    if (typeof event.preventDefault === "function") event.preventDefault();
                    closeWebShortcutCheatSheet();
                    return true;
                }
                const whBd = document.getElementById("web-welcome-hub-backdrop");
                if (whBd && whBd.classList && whBd.classList.contains("open")) {
                    if (typeof event.preventDefault === "function") event.preventDefault();
                    closeWebWelcomeHub();
                    return true;
                }
                return false;
            }

            // `?` outside text inputs opens/toggles Shortcut Cheat-Sheet
            if (key === "?" && !event.ctrlKey && !event.metaKey && !event.altKey) {
                const targetEl = event.target || (typeof document !== "undefined" ? document.activeElement : null);
                if (shouldIgnoreShortcutKeyTarget(targetEl)) return false;
                if (typeof event.preventDefault === "function") event.preventDefault();
                const scBd = document.getElementById("web-shortcuts-backdrop");
                if (scBd && scBd.classList && scBd.classList.contains("open")) {
                    closeWebShortcutCheatSheet();
                } else {
                    openWebShortcutCheatSheet();
                }
                return true;
            }

            // Ctrl+Shift+F toggles Full-Screen Focus Mode
            if ((event.ctrlKey || event.metaKey) && event.shiftKey && !event.altKey && (key === "f" || key === "F")) {
                const targetEl = event.target || (typeof document !== "undefined" ? document.activeElement : null);
                if (shouldIgnoreShortcutKeyTarget(targetEl)) return false;
                if (typeof event.preventDefault === "function") event.preventDefault();
                toggleWebFullScreenFocus();
                return true;
            }

            if (event.key === "Escape") {
                closeAllMwOfficeMenus();
            }

            // Ctrl+F1 / Cmd+F1 -> Show / Hide Ribbon Taskbar (Microsoft Office convention)
            if ((event.ctrlKey || event.metaKey) && event.key === "F1") {
                if (typeof event.preventDefault === "function") event.preventDefault();
                toggleWebModuleTaskbar();
                return true;
            }

            // Alt+1..5 quick-switch Focus Presets
            if (event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
                const presetByDigit = {
                    "1": "academic_latex",
                    "2": "novel_scrivener",
                    "3": "data_sql_notebooks",
                    "4": "office_suite",
                    "5": "full_studio"
                };
                if (presetByDigit[key]) {
                    if (typeof event.preventDefault === "function") event.preventDefault();
                    applyWebFocusPreset(presetByDigit[key], { persist: true, activatePrimary: true });
                    return true;
                }
            }

            return false;
        }

        if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
            document.addEventListener("keydown", handleWaveIGlobalKeydown);
        }

        // Hook applyWebLocale so dynamic Wave I cheat-sheet & fullscreen states stay localized
        const _waveIOriginalApplyWebLocale = typeof applyWebLocale === "function" ? applyWebLocale : null;
        if (_waveIOriginalApplyWebLocale) {
            applyWebLocale = function applyWebLocaleWithWaveI(locale, persist = false) {
                const res = _waveIOriginalApplyWebLocale(locale, persist);
                const scBd = document.getElementById("web-shortcuts-backdrop");
                if (scBd && scBd.classList && scBd.classList.contains("open")) {
                    filterWebShortcuts(webShortcutSearchQuery, webShortcutActiveCategory);
                }
                return res;
            };
        }

        function toggleWebToolsDrawer(event) {
            if (event && typeof event.stopPropagation === "function") event.stopPropagation();
            const pop = document.getElementById("mw-tools-drawer-popover");
            const btn = document.getElementById("btn-mw-tools-drawer");
            if (!pop) return false;
            const open = pop.classList.toggle("open");
            if (btn && btn.setAttribute) btn.setAttribute("aria-expanded", open ? "true" : "false");
            return open;
        }

        function openToolFromWebDrawer(tabId) {
            const pop = document.getElementById("mw-tools-drawer-popover");
            const btn = document.getElementById("btn-mw-tools-drawer");
            if (pop && pop.classList) pop.classList.remove("open");
            if (btn && btn.setAttribute) btn.setAttribute("aria-expanded", "false");
            if (typeof showStudioTab === "function") showStudioTab(tabId);
        }

        const MW_TASKBAR_STORAGE_KEY = "mw.web.taskbarHidden";

        function closeAllMwOfficeMenus() {
            if (typeof document === "undefined" || !document.querySelectorAll) return;
            document.querySelectorAll(".mw-om-wrap.open").forEach((wrap) => {
                wrap.classList.remove("open");
                const trig = wrap.querySelector(".mw-om-trigger");
                if (trig && trig.setAttribute) trig.setAttribute("aria-expanded", "false");
            });
        }

        function setWebModuleTaskbarVisible(visible, persist = true) {
            const bar = typeof document !== "undefined" ? document.getElementById("web-module-taskbar") : null;
            const btn = typeof document !== "undefined" ? document.getElementById("btn-mw-toggle-taskbar") : null;
            if (!bar) return false;
            const show = Boolean(visible);
            if (bar.classList) bar.classList.toggle("mw-taskbar-hidden", !show);
            if (btn) {
                if (btn.setAttribute) btn.setAttribute("aria-expanded", show ? "true" : "false");
                btn.textContent = show ? "⌃ Hide Taskbar" : "⌄ Show Taskbar";
                btn.title = (show ? "Hide" : "Show") + " the Ribbon Taskbar (Ctrl+F1)";
            }
            if (persist) {
                try {
                    if (typeof safeStorageSet === "function") safeStorageSet(MW_TASKBAR_STORAGE_KEY, show ? "0" : "1");
                    else if (typeof localStorage !== "undefined") localStorage.setItem(MW_TASKBAR_STORAGE_KEY, show ? "0" : "1");
                } catch (_) {}
            }
            return show;
        }

        function toggleWebModuleTaskbar() {
            const bar = typeof document !== "undefined" ? document.getElementById("web-module-taskbar") : null;
            if (!bar) return false;
            const currentlyVisible = !(bar.classList && bar.classList.contains("mw-taskbar-hidden"));
            const next = setWebModuleTaskbarVisible(!currentlyVisible, true);
            if (typeof showStudioToast === "function") {
                showStudioToast("Ribbon Taskbar", next ? "Taskbar shown." : "Taskbar hidden (press Ctrl+F1 or click Show Taskbar to restore).");
            }
            return next;
        }

        function wireMwOfficeDashboard() {
            if (typeof document === "undefined") return;
            const toggleBtn = document.getElementById("btn-mw-toggle-taskbar");
            if (toggleBtn && !toggleBtn.dataset.mwWired) {
                toggleBtn.dataset.mwWired = "1";
                toggleBtn.addEventListener("click", () => toggleWebModuleTaskbar());
            }
            const menubar = document.getElementById("mw-office-menubar");
            if (menubar && !menubar.dataset.mwWired) {
                menubar.dataset.mwWired = "1";
                menubar.addEventListener("click", (e) => {
                    const trig = e.target && e.target.closest ? e.target.closest(".mw-om-trigger") : null;
                    if (trig) {
                        e.stopPropagation();
                        const wrap = trig.closest(".mw-om-wrap");
                        const wasOpen = wrap && wrap.classList.contains("open");
                        closeAllMwOfficeMenus();
                        if (wrap && !wasOpen) {
                            wrap.classList.add("open");
                            trig.setAttribute("aria-expanded", "true");
                        }
                        return;
                    }
                    const omBtn = e.target && e.target.closest ? e.target.closest("[data-mw-om]") : null;
                    if (omBtn) {
                        const act = omBtn.getAttribute("data-mw-om");
                        closeAllMwOfficeMenus();
                        switch (act) {
                            case "toggle-taskbar": toggleWebModuleTaskbar(); break;
                            case "undo": if (typeof executeWebTaskbarAction === "function") executeWebTaskbarAction("undo"); break;
                            case "redo": if (typeof executeWebTaskbarAction === "function") executeWebTaskbarAction("redo"); break;
                            case "ai-open": if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace(); break;
                            case "ai-summarize":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("Summarise my active draft into key takeaways, section outline, and main numbers.", "");
                                break;
                            case "ai-critique":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("Critique my active draft and rewrite the hardest, wordiest sentences in clear plain English.", "");
                                break;
                            case "ai-audit":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("Audit citations, numbers, equations, and statistical claims in my active draft.", "");
                                break;
                            case "ai-reviewer2":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("Act as Reviewer #2 and give me the hardest methodological and statistical critique questions for my draft.", "");
                                break;
                            case "ai-watermarks":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("Check for invisible AI watermarks, homoglyphs, and apply UK-English humaniser pass.", "");
                                break;
                            case "ai-setup":
                                if (typeof openWebLocalMuseWorkspace === "function") openWebLocalMuseWorkspace();
                                if (typeof runLocalMuseWebAuto === "function") runLocalMuseWebAuto("How do I connect a local LLM (Ollama or mistral.rs) to ScribeMind?", "");
                                break;
                            case "help-cookbook":
                                if (typeof openWebShortcutCheatSheet === "function") openWebShortcutCheatSheet();
                                if (typeof switchWebHelpModalTab === "function") switchWebHelpModalTab("cookbook");
                                break;
                        }
                        return;
                    }
                    if (e.target && e.target.closest && e.target.closest(".mw-om-menu button")) {
                        closeAllMwOfficeMenus();
                    }
                });
                menubar.addEventListener("mouseover", (e) => {
                    const trig = e.target && e.target.closest ? e.target.closest(".mw-om-trigger") : null;
                    if (!trig || !document.querySelector(".mw-om-wrap.open")) return;
                    const wrap = trig.closest(".mw-om-wrap");
                    if (wrap && !wrap.classList.contains("open")) {
                        closeAllMwOfficeMenus();
                        wrap.classList.add("open");
                        trig.setAttribute("aria-expanded", "true");
                    }
                });
            }
            let savedHidden = false;
            try {
                const raw = typeof safeStorageGet === "function"
                    ? safeStorageGet(MW_TASKBAR_STORAGE_KEY)
                    : (typeof localStorage !== "undefined" ? localStorage.getItem(MW_TASKBAR_STORAGE_KEY) : null);
                savedHidden = raw === "1";
            } catch (_) {}
            setWebModuleTaskbarVisible(!savedHidden, false);
        }

        function initWaveIUx() {
            wireMwOfficeDashboard();
            let savedPreset = "academic_focus";
            try {
                const stored = typeof safeStorageGet === "function"
                    ? safeStorageGet(WEB_FOCUS_PRESET_STORAGE_KEY)
                    : null;
                if (stored && Object.prototype.hasOwnProperty.call(WEB_FOCUS_PRESETS, stored)) {
                    savedPreset = stored;
                }
            } catch (_) {}
            applyWebFocusPreset(savedPreset, { persist: false, activatePrimary: false });

            if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
                document.addEventListener("click", (e) => {
                    if (!e.target || !e.target.closest || !e.target.closest("#mw-office-menubar")) {
                        closeAllMwOfficeMenus();
                    }
                    const pop = document.getElementById("mw-tools-drawer-popover");
                    const btn = document.getElementById("btn-mw-tools-drawer");
                    if (pop && pop.classList && pop.classList.contains("open")) {
                        if (!pop.contains(e.target) && e.target !== btn) {
                            pop.classList.remove("open");
                            if (btn && btn.setAttribute) btn.setAttribute("aria-expanded", "false");
                        }
                    }
                });
            }

            let savedHeroCollapsed = false;
            try {
                const storedHero = typeof safeStorageGet === "function"
                    ? safeStorageGet(WEB_FULLSCREEN_FOCUS_STORAGE_KEY)
                    : null;
                if (storedHero === "1") savedHeroCollapsed = true;
            } catch (_) {}
            if (savedHeroCollapsed) {
                setWebFullScreenFocus(true, false);
            }

            try {
                const dismissed = typeof safeStorageGet === "function"
                    ? safeStorageGet(WEB_QUICKSTART_DISMISSED_KEY)
                    : null;
                if (dismissed === "1") {
                    dismissWebQuickStartStrip(false);
                }
            } catch (_) {}
        }
