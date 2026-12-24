/* ============================================================================
 * Multi-Writer Web Studio — Cross-Editor Typography, Symbols, Diagrams & Style
 * ============================================================================
 * Module:       web_studio/src/wave_k_features.js
 * Layer / Role: Web Studio (InkFlow / Typeset Studio / Folio Canvas /
 *               FlowSketch / VectorPlot / SlideCraft / StyleGuard)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+, `web_studio/src/wave_k_catalogs.js` (zero CDNs)
 *
 * Purpose:
 *   Implements interactive pickers and offline engines across the Web Studio:
 *   38-language 10 pt code blocks & inline code, SIL OFL font & 8–72 pt scale
 *   controls (including Hebrew, Rashi, Ktav Yad & Solitreo), 509-symbol
 *   14-category picker, VectorPlot / TabulaPress LOF/LOT caption generators,
 *   FlowSketch vector diagram generators, StyleGuard offline grammar/spelling
 *   checks, and SlideCraft transition controls.
 *
 * Security & Rootless Invariants:
 *   - Strictly offline: zero external network requests, zero dynamic code
 *     evaluation, XSS-escaped HTML/SVG generation, and zero premature HTML
 *     script-close tokens.
 *
 * Key Exports (Studio Scope):
 *   - `SMART_DIAGRAM_PALETTES`, `normalizeEditorMode`, `insertTextIntoEditor`
 *   - `renderWaveKCodeBlockHtml`, `buildCodeBlockSnippet`, `searchCodeLanguages`
 *   - `openCodeBlockPickerModal`, `selectCodeBlockLanguage`
 * ============================================================================ */
/* @PART:WAVE_K_TEST_DEFS */
                ,
                { id: 49, run: () => {
                    const extNodes = typeof document.querySelectorAll === "function"
                        ? Array.from(document.querySelectorAll('link[rel="stylesheet"][href^="http"], script[src^="http"]'))
                        : [];
                    return extNodes.length === 0 &&
                        CODE_BLOCK_FONT_SIZE_PT === 10 &&
                        Array.isArray(CODE_LANGUAGE_SPECS) && CODE_LANGUAGE_SPECS.length >= 34 &&
                        Array.isArray(SIL_OFL_FONT_CATALOG) && SIL_OFL_FONT_CATALOG.length >= 32 &&
                        Array.isArray(CROSS_EDITOR_SYMBOL_CATALOG) && CROSS_EDITOR_SYMBOL_CATALOG.length >= 500 &&
                        CROSS_EDITOR_SYMBOL_CATEGORIES.length === 14;
                }},
                { id: 50, run: () => {
                    const indentedCode = "def score(tp, fp):\n    if tp + fp == 0:\n        return 0.0\n    return tp / (tp + fp)";
                    const inlineMd = buildInlineCodeSnippet("z_score >= 2.5", "markdown");
                    const inlineTex = buildInlineCodeSnippet("z_score", "latex");
                    const mdBlock = buildCodeBlockSnippet("python", indentedCode, "markdown");
                    const texBlock = buildCodeBlockSnippet("nextflow", indentedCode, "latex");
                    const htmlRendered = renderMarkdownPreviewHtml(mdBlock);
                    const texRendered = renderLatexPreviewHtml("\\begin{document}\n" + texBlock + "\n\\end{document}");
                    const docxBytes = buildWordExportDocxBytes("# Code Check\n\nUse `inline_fn()` here.\n\n" + mdBlock);
                    const docxAscii = Array.from(docxBytes).map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "")).join("");
                    const xssBlock = renderWaveKCodeBlockHtml("python", xssPayload);
                    return CODE_LANGUAGE_SPECS.length >= 34 &&
                        inlineMd === "`z_score >= 2.5`" &&
                        inlineTex === "\\texttt{z_score}" &&
                        texBlock.includes("\\begin{lstlisting}") &&
                        texBlock.includes("\\fontsize{10}{12}\\selectfont") &&
                        htmlRendered.includes("font-size: 10pt; line-height: 1.15; white-space: pre;") &&
                        htmlRendered.includes("        return 0.0") &&
                        texRendered.includes("mw-code-block") &&
                        docxAscii.includes('<w:sz w:val="20"/>') &&
                        docxAscii.includes("        return 0.0") &&
                        !xssBlock.includes("<script") &&
                        !xssBlock.includes("<img");
                }},
                { id: 51, run: () => {
                    const allOfl = SIL_OFL_FONT_CATALOG.every((f) => f.license === "SIL OFL 1.1" && f.commercialSafe === true);
                    const calibriAlias = resolveOfficeFontAlias("Calibri");
                    const timesAlias = resolveOfficeFontAlias("Times New Roman");
                    const hasFullRange = FONT_SIZE_PT_PRESETS[0] === 8 && FONT_SIZE_PT_PRESETS[FONT_SIZE_PT_PRESETS.length - 1] === 72;
                    const customRes = applyWebDocumentFontSize(13.5, false);
                    const fontRes = applyWebDocumentFont("ibm_plex_serif", false);
                    const ktavRes = applyWebDocumentFont("gveret_levin", false);
                    const solitreoRes = applyWebDocumentFont("solitreo", false);
                    applyWebDocumentFont("carlito", false);
                    applyWebDocumentFontSize(11, false);
                    const hasHebrewFonts = ["Noto Rashi Hebrew", "Gveret Levin", "Solitreo", "Noto Serif Hebrew", "Frank Ruhl Libre", "Ezra SIL"]
                        .every((nm) => SIL_OFL_FONT_CATALOG.some((f) => f.name === nm && f.license === "SIL OFL 1.1" && f.commercialSafe === true));
                    return SIL_OFL_FONT_CATALOG.length >= 32 &&
                        allOfl &&
                        hasHebrewFonts &&
                        !!calibriAlias && calibriAlias.name === "Carlito" &&
                        !!timesAlias && timesAlias.name === "Liberation Serif" &&
                        hasFullRange &&
                        customRes.sizePt === 13.5 &&
                        fontRes.name === "IBM Plex Serif" &&
                        ktavRes.name === "Gveret Levin" &&
                        solitreoRes.name === "Solitreo";
                }},
                { id: 52, run: () => {
                    const cats = new Set(CROSS_EDITOR_SYMBOL_CATALOG.map((s) => s.category));
                    const alphaHits = searchCrossEditorSymbols("alpha");
                    const intHits = searchCrossEditorSymbols("\\int");
                    const alphaSym = alphaHits.find((s) => s.latex === "\\alpha");
                    const latexVal = alphaSym ? formatSymbolForEditor(alphaSym, "latex") : "";
                    const mdVal = alphaSym ? formatSymbolForEditor(alphaSym, "markdown") : "";
                    const wordVal = alphaSym ? formatSymbolForEditor(alphaSym, "docx") : "";
                    const hebrewLetters = CROSS_EDITOR_SYMBOL_CATALOG.filter((s) => s.category === "Hebrew Letters & Punctuation");
                    const niqqudSyms = CROSS_EDITOR_SYMBOL_CATALOG.filter((s) => s.category === "Hebrew Vowelisation (Niqqud & Vocalised)");
                    const kamatzMark = niqqudSyms.find((s) => s.char === "\u05B8");
                    const rashiSpan = formatHebrewScriptSpanHtml("\u05D0", "rashi");
                    const ktavSpan = formatHebrewScriptSpanHtml("\u05D0", "ktav");
                    const solitreoSpan = formatHebrewScriptSpanHtml("\u05D0", "solitreo");
                    return CROSS_EDITOR_SYMBOL_CATALOG.length >= 500 &&
                        cats.size === 14 &&
                        !cats.has("Hebrew Rashi Script (27 Letters)") &&
                        intHits.length >= 1 &&
                        latexVal === "\\alpha" &&
                        mdVal === "α" &&
                        wordVal === "α" &&
                        hebrewLetters.length === 32 &&
                        niqqudSyms.length >= 52 &&
                        !!kamatzMark && kamatzMark.displayChar === "\u25CC\u05B8" &&
                        formatSymbolForEditor(kamatzMark, "markdown") === "\u05B8" &&
                        rashiSpan === "<span class=\"rashi-hebrew\" style=\"font-family:'Noto Rashi Hebrew','Rashi',serif\" dir=\"rtl\">\u05D0</span>" &&
                        ktavSpan === "<span class=\"ktav-hebrew\" style=\"font-family:'Gveret Levin',cursive,serif\" dir=\"rtl\">\u05D0</span>" &&
                        solitreoSpan === "<span class=\"solitreo-hebrew\" style=\"font-family:'Solitreo',cursive,serif\" dir=\"rtl\">\u05D0</span>";
                }},
                { id: 53, run: () => {
                    const art = formatDataStudioCaptionArtifacts({
                        kind: "figure",
                        shortHeading: "Recall across CNV callers",
                        fullCaption: "Recall across eight CNV callers evaluated on DDD-UK benchmark (n = 5,927).",
                        label: "fig:caller_recall"
                    });
                    const docxBytes = buildWordExportDocxBytes(art.wordMarker + "\n\nBody paragraph.");
                    const docxAscii = Array.from(docxBytes).map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "")).join("");
                    return art.latex.includes("\\caption[Recall across CNV callers]{Recall across eight CNV callers") &&
                        art.latex.includes("\\label{fig:caller_recall}") &&
                        art.markdown.includes("<!-- lof/lot: Recall across CNV callers -->") &&
                        art.wordTcOoxml.includes('TC "Recall across CNV callers"') &&
                        docxAscii.includes('TC "Recall across CNV callers"');
                }},
                { id: 54, run: () => {
                    const families = ["process_chevron", "cycle", "hierarchy", "pyramid", "venn", "matrix_2x2", "timeline"];
                    return families.every((fam) => {
                        const svg = generateSmartDiagramSvg(fam, ["Alpha " + xssPayload, "Beta", "Gamma", "Delta"], { title: "Check " + fam });
                        return svg.startsWith('<?xml version="1.0" encoding="UTF-8"?>') &&
                            svg.includes('xmlns="http://www.w3.org/2000/svg"') &&
                            svg.includes(`data-smart-diagram="${fam}"`) &&
                            !svg.includes("<script") &&
                            !svg.includes("<img");
                    });
                }},
                { id: 55, run: () => {
                    const sample = [
                        "We observed a apple and an university in a hour.",
                        "The affect of calibration will effect their results; their is a mismatch, and it's performance improved.",
                        "We analyze and optimise the colour behavior (unclosed [bracket."
                    ].join("\n");
                    const resGb = runOfflineGrammarCheck(sample, { dialect: "en-GB" });
                    const resGbAlias = runOfflineGrammarCheck(sample, { dialect: "en_GB" });
                    const resUs = runOfflineGrammarCheck("We optimise colour and behaviour.", { dialect: "en-US" });
                    const resAu = runOfflineGrammarCheck("The program will analyze colour and centre.", { dialect: "en-AU" });
                    const resIn = runOfflineGrammarCheck("The program will optimize color.", { dialect: "en-IN" });
                    const resZa = runOfflineGrammarCheck("We analyze the program color.", { dialect: "en-ZA" });
                    const auFlagsProgram = resAu.findings.some((f) => f.matched && f.matched.toLowerCase() === "program");
                    const zaFlagsProgram = resZa.findings.some((f) => f.matched && f.matched.toLowerCase() === "program");
                    return resGb.clean === false &&
                        resGb.dialect === "en-GB" &&
                        resGbAlias.dialect === "en-GB" &&
                        resGb.countsByCategory.article >= 3 &&
                        resGb.countsByCategory.homophone >= 3 &&
                        resGb.countsByCategory.delimiter >= 2 &&
                        resGb.countsByCategory.dialect >= 2 &&
                        resUs.dialect === "en-US" &&
                        resUs.countsByCategory.dialect >= 3 &&
                        resAu.dialect === "en-AU" && !auFlagsProgram && resAu.countsByCategory.dialect === 1 &&
                        resIn.dialect === "en-IN" && resIn.countsByCategory.dialect >= 2 &&
                        resZa.dialect === "en-ZA" && zaFlagsProgram;
                }},
                { id: 56, run: () => {
                    const testSlides = [
                        { title: "Fade Slide", body: "- First point\n- Second point", notes: "Note 1", transition: "fade", bulletReveal: "by_click" },
                        { title: "Push Slide", body: "- Push bullet", notes: "", transition: "push", bulletReveal: "dim_previous" },
                        { title: "Wipe Slide", body: "- Wipe bullet", notes: "", transition: "wipe", bulletReveal: "none" },
                        { title: "Cut Slide", body: "- Cut bullet", notes: "", transition: "cut", bulletReveal: "none" },
                        { title: "Split Slide", body: "- Split bullet", notes: "", transition: "split", bulletReveal: "by_click" }
                    ];
                    const pptxBytes = buildWebPptxBytes(testSlides, { theme: "academic_light" });
                    const isZip = pptxBytes instanceof Uint8Array && pptxBytes[0] === 0x50 && pptxBytes[1] === 0x4B;
                    const ascii = Array.from(pptxBytes).map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "")).join("");
                    return isZip &&
                        ascii.includes("<p:transition") &&
                        ascii.includes("<p:fade/>") &&
                        ascii.includes('<p:push dir="l"/>') &&
                        ascii.includes('<p:wipe dir="d"/>') &&
                        ascii.includes("<p:cut/>") &&
                        ascii.includes('<p:split orient="horz" dir="out"/>') &&
                        ascii.includes("<p:timing>") &&
                        ascii.includes('build="p"');
                }},
                { id: 57, run: () => {
                    const locales = ["en-GB", "en-US", "en-IN", "en-AU", "en-ZA", "en", "es", "fr", "de", "ar", "he"];
                    const keyCountsOk = locales.every((loc) => WEB_I18N_CATALOG[loc] && Object.keys(WEB_I18N_CATALOG[loc]).length >= 120);
                    const prevLoc = webCurrentLocale;
                    const nonEnLocales = ["es", "fr", "de", "ar", "he"];
                    const catalogDistinctOk = nonEnLocales.every((loc) => {
                        let diffCnt = 0;
                        Object.keys(WEB_I18N_CATALOG.en).forEach((k) => {
                            if (k !== "name" && WEB_I18N_CATALOG[loc][k] && WEB_I18N_CATALOG[loc][k] !== WEB_I18N_CATALOG.en[k]) {
                                diffCnt++;
                            }
                        });
                        return diffCnt >= 100;
                    });
                    const probePhrases = [
                        "Full UI Preview", "Live Diagnostic", "Downloads", "Architecture",
                        "The All-in-One Offline Studio for Serious Academic & Creative Authors",
                        "Inline Code", "Code Block", "Symbols (350+)", "Smart Diagrams", "Grammar",
                        "Data Studio & Plots", "Scrivenings & Scenes", "Slides (.pptx)", "Notebook (.ipynb)"
                    ];
                    const phraseCoverageOk = nonEnLocales.every((loc) => {
                        const changed = probePhrases.filter((p) => {
                            const tr = translateWebPhrase(p, loc);
                            return tr && tr !== p;
                        });
                        return changed.length >= 10;
                    });
                    const hasFullDom = typeof document.querySelectorAll === "function" &&
                        document.querySelectorAll("[data-i18n]").length >= 30;
                    const prevDir = document.documentElement ? document.documentElement.dir : "ltr";
                    let domSwitchOk = true;
                    nonEnLocales.forEach((loc) => {
                        const res = applyWebLocale(loc, false);
                        if (res.locale !== loc) domSwitchOk = false;
                        if (res.isRtl !== (loc === "ar" || loc === "he")) domSwitchOk = false;
                        if (hasFullDom && res.translatedCount < 60) domSwitchOk = false;
                    });
                    const enRes = applyWebLocale("en-GB", false);
                    if (hasFullDom && enRes.restoredCount < 60) domSwitchOk = false;
                    const ukVsUsOk = WEB_I18N_CATALOG["en-GB"].uk_colour === "Colour" &&
                        WEB_I18N_CATALOG["en-GB"].uk_humaniser === "Humaniser" &&
                        WEB_I18N_CATALOG["en-US"].uk_colour === "Color" &&
                        WEB_I18N_CATALOG["en-US"].uk_humaniser === "Humanizer";
                    if (prevLoc && prevLoc !== "en-GB") applyWebLocale(prevLoc, false);
                    if (document.documentElement && prevDir) document.documentElement.dir = prevDir;
                    return keyCountsOk && catalogDistinctOk && phraseCoverageOk && domSwitchOk && ukVsUsOk && enRes.locale === "en-GB";
                }}
/* @END:WAVE_K_TEST_DEFS */

        // =====================================================================
        // Wave K Features: Inline Code & 38-Language 10 pt Code Blocks, SIL OFL
        // Fonts (incl. Hebrew, Rashi, Ktav & Solitreo) & 8-72 pt Scale,
        // 509-Symbol 14-Category Cross-Editor Picker, Data Studio LOF/LOT Captions,
        // Pure-MIT Smart Diagrams (7 Families), Pure-MIT Offline Grammar & PPTX Transitions
        // =====================================================================

        let webActiveFontId = "carlito";
        let webActiveFontSizePt = 11;
        let webCodePickerTargetMode = "markdown";
        let webCodePickerSelectedLang = "python";
        let webSymbolPickerTargetMode = "markdown";
        let webSymbolPickerActiveCategory = "ALL";
        let webSymbolRecentList = [];
        let webSmartDiagramTargetMode = "markdown";
        let webGrammarTargetMode = "markdown";
        let webLastGrammarReport = null;

        function normalizeEditorMode(mode) {
            const m = String(mode || "").toLowerCase().trim();
            if (m === "latex" || m === "tex") return "latex";
            if (m === "docx" || m === "word") return "docx";
            if (m === "markdown" || m === "md" || m === "editor") return "markdown";
            const activeTab = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
            if (activeTab === "latex") return "latex";
            if (activeTab === "docx") return "docx";
            return "markdown";
        }

        function getEditorTextareaByMode(mode) {
            const norm = normalizeEditorMode(mode);
            if (norm === "latex") return document.getElementById("live-latex-input");
            if (norm === "docx") return document.getElementById("live-docx-input");
            return document.getElementById("live-markdown-input");
        }

        function refreshEditorPreviewByMode(mode) {
            const norm = normalizeEditorMode(mode);
            if (norm === "latex" && typeof updateLiveLatexPreview === "function") {
                updateLiveLatexPreview();
            } else if (norm === "docx" && typeof updateLiveDocxPreview === "function") {
                updateLiveDocxPreview();
            } else if (typeof updateLivePreview === "function") {
                updateLivePreview();
            }
        }

        function insertTextIntoEditor(mode, textToInsert, selectWrap = null) {
            const norm = normalizeEditorMode(mode);
            const ta = getEditorTextareaByMode(norm);
            if (!ta) return textToInsert;
            const start = typeof ta.selectionStart === "number" ? ta.selectionStart : ta.value.length;
            const end = typeof ta.selectionEnd === "number" ? ta.selectionEnd : ta.value.length;
            let payload = textToInsert;
            if (selectWrap && typeof selectWrap === "function") {
                const selected = ta.value.substring(start, end);
                payload = selectWrap(selected);
            }
            ta.value = ta.value.substring(0, start) + payload + ta.value.substring(end);
            const nextPos = start + payload.length;
            if (typeof ta.selectionStart === "number") {
                ta.selectionStart = nextPos;
                ta.selectionEnd = nextPos;
            }
            refreshEditorPreviewByMode(norm);
            return payload;
        }

        // ---------------------------------------------------------------------
        // 1. Inline Code & 38-Language 10 pt Monospace Code Block Engine
        // ---------------------------------------------------------------------
        function getCodeLanguageSpec(langQuery) {
            const q = String(langQuery || "python").trim().toLowerCase();
            return CODE_LANGUAGE_SPECS.find(
                (spec) => spec.id === q || spec.fenceTag.toLowerCase() === q || spec.label.toLowerCase() === q
            ) || CODE_LANGUAGE_SPECS[0];
        }

        function searchCodeLanguages(query) {
            const q = String(query || "").trim().toLowerCase();
            if (!q) return CODE_LANGUAGE_SPECS.slice();
            return CODE_LANGUAGE_SPECS.filter(
                (spec) =>
                    spec.id.includes(q) ||
                    spec.label.toLowerCase().includes(q) ||
                    spec.category.toLowerCase().includes(q) ||
                    spec.fenceTag.toLowerCase().includes(q)
            );
        }

        function renderWaveKCodeBlockHtml(lang, body) {
            const rawLang = String(lang || "").trim();
            const safeLang = rawLang.replace(/[^a-zA-Z0-9_+\-#]/g, "");
            const spec = safeLang ? CODE_LANGUAGE_SPECS.find((s) => s.id === safeLang.toLowerCase() || s.fenceTag.toLowerCase() === safeLang.toLowerCase()) : null;
            const displayLang = spec ? spec.label : (safeLang || "Plain Text");
            const clsAttr = safeLang ? ` class="language-${escapeHtml(safeLang.toLowerCase())}"` : "";
            const codeText = String(body == null ? "" : body);
            return `<div class="mw-code-block-wrap" data-lang="${escapeHtml(safeLang.toLowerCase() || "text")}" data-font-size-pt="${CODE_BLOCK_FONT_SIZE_PT}">` +
                `<div class="mw-code-block-header">` +
                `<span class="mw-code-lang-badge">${escapeHtml(displayLang)}</span>` +
                `<span class="mw-code-pt-badge">${CODE_BLOCK_FONT_SIZE_PT} pt monospace</span>` +
                `</div>` +
                `<pre class="mw-code-block" data-lang="${escapeHtml(safeLang.toLowerCase() || "text")}" data-font-size-pt="${CODE_BLOCK_FONT_SIZE_PT}" style="font-size: 10pt; line-height: 1.15; white-space: pre;"><code${clsAttr}>${escapeHtml(codeText)}</code></pre>` +
                `</div>`;
        }

        function buildInlineCodeSnippet(rawText, targetMode = "markdown") {
            const norm = normalizeEditorMode(targetMode);
            const clean = String(rawText || "code_var");
            if (norm === "latex") {
                return `\\texttt{${clean}}`;
            }
            if (clean.includes("`")) {
                return "`` " + clean + " ``";
            }
            return "`" + clean + "`";
        }

        function buildCodeBlockSnippet(langId, codeBody, targetMode = "markdown") {
            const spec = getCodeLanguageSpec(langId);
            const norm = normalizeEditorMode(targetMode);
            const body = (codeBody !== undefined && codeBody !== null && String(codeBody).length > 0)
                ? String(codeBody).replace(/\r\n/g, "\n")
                : spec.sample;
            if (norm === "latex") {
                return `\n\\begin{lstlisting}[language=${spec.lstListingLang}, basicstyle=\\ttfamily\\fontsize{${CODE_BLOCK_FONT_SIZE_PT}}{12}\\selectfont, breaklines=false, keepspaces=true, columns=fullflexible, frame=single]\n${body}\n\\end{lstlisting}\n`;
            }
            return `\n\`\`\`${spec.fenceTag}\n${body}\n\`\`\`\n`;
        }

        function insertWebInlineCode(editorMode) {
            const norm = normalizeEditorMode(editorMode);
            const inserted = insertTextIntoEditor(norm, "", (sel) => buildInlineCodeSnippet(sel || "inline_code", norm));
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Inserted Inline Code (${norm})`);
            }
            return inserted;
        }

        function insertWebCodeBlock(langId, codeBody, targetMode) {
            const norm = normalizeEditorMode(targetMode);
            const snippet = buildCodeBlockSnippet(langId, codeBody, norm);
            insertTextIntoEditor(norm, snippet);
            if (typeof setAutosaveStatus === "function") {
                const spec = getCodeLanguageSpec(langId);
                setAutosaveStatus(`● Inserted ${spec.label} 10 pt Code Block (${norm})`);
            }
            return snippet;
        }

        function openCodeBlockPickerModal(editorMode) {
            webCodePickerTargetMode = normalizeEditorMode(editorMode);
            const modeSel = document.getElementById("wk-code-target-mode");
            if (modeSel) modeSel.value = webCodePickerTargetMode;
            const searchEl = document.getElementById("wk-code-lang-search");
            if (searchEl) searchEl.value = "";
            renderCodeBlockLanguageGrid("");
            selectCodeBlockLanguage(webCodePickerSelectedLang);
            const bd = document.getElementById("web-code-block-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            return webCodePickerTargetMode;
        }

        function closeCodeBlockPickerModal() {
            const bd = document.getElementById("web-code-block-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
        }

        function renderCodeBlockLanguageGrid(query) {
            const grid = document.getElementById("wk-code-lang-grid");
            if (!grid) return [];
            const matches = searchCodeLanguages(query);
            grid.innerHTML = matches.map((spec) => {
                const activeCls = spec.id === webCodePickerSelectedLang ? " active" : "";
                return `<button type="button" class="wk-lang-chip${activeCls}" data-lang-id="${escapeHtml(spec.id)}" onclick="selectCodeBlockLanguage('${escapeHtml(spec.id)}')">` +
                    `<span>${escapeHtml(spec.label)}</span>` +
                    `<span style="font-size:0.65rem; opacity:0.7;">${escapeHtml(spec.category)}</span>` +
                    `</button>`;
            }).join("");
            return matches;
        }

        function selectCodeBlockLanguage(langId) {
            const spec = getCodeLanguageSpec(langId);
            webCodePickerSelectedLang = spec.id;
            const lbl = document.getElementById("wk-code-selected-lang-label");
            if (lbl) lbl.textContent = `${spec.label} (${spec.fenceTag} · 10 pt)`;
            const bodyEl = document.getElementById("wk-code-body-input");
            if (bodyEl) bodyEl.value = spec.sample;
            const searchEl = document.getElementById("wk-code-lang-search");
            renderCodeBlockLanguageGrid(searchEl ? searchEl.value : "");
            return spec;
        }

        function confirmInsertCodeBlockFromModal() {
            const modeSel = document.getElementById("wk-code-target-mode");
            const bodyEl = document.getElementById("wk-code-body-input");
            const target = modeSel ? modeSel.value : webCodePickerTargetMode;
            const codeBody = bodyEl ? bodyEl.value : "";
            const snippet = insertWebCodeBlock(webCodePickerSelectedLang, codeBody, target);
            closeCodeBlockPickerModal();
            return snippet;
        }

        // ---------------------------------------------------------------------
        // 2. SIL OFL 1.1 Commercial-Safe Font Picker & 8-72 pt + Custom Size
        // ---------------------------------------------------------------------
        function getSilOflFontById(fontId) {
            const q = String(fontId || "").trim().toLowerCase();
            return SIL_OFL_FONT_CATALOG.find(
                (f) => f.id === q || f.name.toLowerCase() === q
            ) || SIL_OFL_FONT_CATALOG[0];
        }

        function resolveOfficeFontAlias(officeFontName) {
            const q = String(officeFontName || "").trim().toLowerCase();
            return SIL_OFL_FONT_CATALOG.find(
                (f) => f.officeAlias.toLowerCase() === q || f.name.toLowerCase() === q
            ) || null;
        }

        function getActiveWebFontSpec() {
            return getSilOflFontById(webActiveFontId);
        }

        function getActiveWebFontSizePt() {
            return webActiveFontSizePt;
        }

        const WEB_FONT_FAMILY_SELECT_IDS = Object.freeze([
            "web-font-family-select",
            "web-md-font-family-select",
            "web-latex-font-family-select"
        ]);

        function populateWebFontAndSizePickers() {
            const fontOptsHtml = SIL_OFL_FONT_CATALOG.map((f) =>
                `<option value="${escapeHtml(f.id)}">${escapeHtml(f.name)} (≈ ${escapeHtml(f.officeAlias)})</option>`
            ).join("");
            WEB_FONT_FAMILY_SELECT_IDS.forEach((selId) => {
                const fontSel = document.getElementById(selId);
                if (fontSel && (!fontSel.children || fontSel.children.length === 0)) {
                    fontSel.innerHTML = fontOptsHtml;
                    fontSel.value = webActiveFontId;
                }
            });
            const sizeSel = document.getElementById("web-font-size-select");
            if (sizeSel && sizeSel.children && sizeSel.children.length === 0) {
                sizeSel.innerHTML = FONT_SIZE_PT_PRESETS.map((pt) =>
                    `<option value="${pt}">${pt} pt</option>`
                ).join("") + `<option value="custom">Custom…</option>`;
                sizeSel.value = String(webActiveFontSizePt);
            }
            const customEl = document.getElementById("web-font-size-custom");
            if (customEl) customEl.value = String(webActiveFontSizePt);
        }

        function applyWebDocumentFont(fontId, persist = true) {
            const spec = getSilOflFontById(fontId);
            webActiveFontId = spec.id;
            const rootEl = document.documentElement;
            if (rootEl && rootEl.style && typeof rootEl.style.setProperty === "function") {
                rootEl.style.setProperty("--mw-doc-font-family", spec.cssFamily);
            }
            ["live-docx-preview", "live-rendered-preview", "live-latex-preview"].forEach((id) => {
                const el = document.getElementById(id);
                if (el) {
                    if (el.classList) el.classList.add("wk-custom-typo");
                    if (el.style) el.style.fontFamily = spec.cssFamily;
                }
            });
            WEB_FONT_FAMILY_SELECT_IDS.forEach((selId) => {
                const fontSel = document.getElementById(selId);
                if (fontSel) fontSel.value = spec.id;
            });
            if (persist && typeof safeStorageSet === "function") {
                safeStorageSet("mw_web_font_id", spec.id);
            }
            if (typeof setAutosaveStatus === "function" && persist) {
                setAutosaveStatus(`● Font: ${spec.name} (SIL OFL 1.1)`);
            }
            return spec;
        }

        function applyWebDocumentFontSize(rawSizePt, persist = true) {
            const parsed = Number(rawSizePt);
            const clamped = Number.isFinite(parsed) ? Math.max(6, Math.min(144, Math.round(parsed * 10) / 10)) : 11;
            webActiveFontSizePt = clamped;
            const rootEl = document.documentElement;
            if (rootEl && rootEl.style && typeof rootEl.style.setProperty === "function") {
                rootEl.style.setProperty("--mw-doc-font-size-pt", `${clamped}pt`);
            }
            ["live-docx-preview", "live-rendered-preview", "live-latex-preview"].forEach((id) => {
                const el = document.getElementById(id);
                if (el) {
                    if (el.classList) el.classList.add("wk-custom-typo");
                    if (el.style) el.style.fontSize = `${clamped}pt`;
                }
            });
            const sizeSel = document.getElementById("web-font-size-select");
            if (sizeSel) {
                sizeSel.value = FONT_SIZE_PT_PRESETS.includes(clamped) ? String(clamped) : "custom";
            }
            const customEl = document.getElementById("web-font-size-custom");
            if (customEl) customEl.value = String(clamped);
            if (persist && typeof safeStorageSet === "function") {
                safeStorageSet("mw_web_font_size_pt", String(clamped));
            }
            if (typeof setAutosaveStatus === "function" && persist) {
                setAutosaveStatus(`● Font Size: ${clamped} pt`);
            }
            return { sizePt: clamped, halfPoints: Math.round(clamped * 2) };
        }

        function onWebFontSizePresetChange(val) {
            if (val === "custom") {
                const customEl = document.getElementById("web-font-size-custom");
                if (customEl && typeof customEl.focus === "function") customEl.focus();
                return getActiveWebFontSizePt();
            }
            return applyWebDocumentFontSize(val, true);
        }

        // ---------------------------------------------------------------------
        // 3. Unified 509-Symbol 14-Category Cross-Editor Symbol Picker (incl. Hebrew & Niqqud)
        // ---------------------------------------------------------------------
        function searchCrossEditorSymbols(query = "", category = "ALL") {
            const q = String(query || "").trim().toLowerCase();
            const cat = String(category || "ALL");
            return CROSS_EDITOR_SYMBOL_CATALOG.filter((sym) => {
                if (cat !== "ALL" && sym.category !== cat) return false;
                if (!q) return true;
                return sym.name.toLowerCase().includes(q) ||
                    sym.latex.toLowerCase().includes(q) ||
                    sym.char.toLowerCase().includes(q) ||
                    (sym.displayChar && sym.displayChar.toLowerCase().includes(q)) ||
                    (sym.keywords && sym.keywords.toLowerCase().includes(q)) ||
                    (sym.script && sym.script.toLowerCase().includes(q)) ||
                    sym.category.toLowerCase().includes(q);
            });
        }

        function formatHebrewScriptSpanHtml(glyph, script = "rashi") {
            const safeChar = escapeHtml(String(glyph || ""));
            const s = String(script || "rashi").trim().toLowerCase();
            if (s === "ktav" || s === "ktav-hebrew" || s === "gveret levin" || s === "gveret_levin") {
                return `<span class="ktav-hebrew" style="font-family:'Gveret Levin',cursive,serif" dir="rtl">${safeChar}</span>`;
            }
            if (s === "solitreo" || s === "solitreo-hebrew") {
                return `<span class="solitreo-hebrew" style="font-family:'Solitreo',cursive,serif" dir="rtl">${safeChar}</span>`;
            }
            return `<span class="rashi-hebrew" style="font-family:'Noto Rashi Hebrew','Rashi',serif" dir="rtl">${safeChar}</span>`;
        }

        function formatRashiSymbolHtml(glyph) {
            return formatHebrewScriptSpanHtml(glyph, "rashi");
        }

        function stashSafeRashiSpansHtml(rawText, tokenArr, tokenPrefix = "MWRASHI", stashFn = null) {
            const src = String(rawText == null ? "" : rawText);
            if (!src.includes("<")) return src;
            const lower = src.toLowerCase();
            if (!lower.includes("<span") || !lower.includes("</span>")) return src;
            const MAX_OPEN_TAG_LEN = 256;
            const MAX_INNER_LEN = 2048;
            const out = [];
            const len = src.length;
            let pos = 0;

            while (pos < len) {
                const idx = lower.indexOf("<span", pos);
                if (idx === -1) {
                    out.push(src.slice(pos));
                    break;
                }
                const nextCh = lower[idx + 5];
                if (!nextCh || (nextCh !== " " && nextCh !== "\t" && nextCh !== "\n" && nextCh !== "\r" && nextCh !== ">" && nextCh !== "/")) {
                    out.push(src.slice(pos, idx + 5));
                    pos = idx + 5;
                    continue;
                }
                const openLimit = Math.min(len, idx + MAX_OPEN_TAG_LEN);
                let gtIdx = -1;
                for (let k = idx + 5; k < openLimit; k++) {
                    const c = src[k];
                    if (c === ">") {
                        gtIdx = k;
                        break;
                    }
                    if (c === "<") {
                        break;
                    }
                }
                if (gtIdx === -1) {
                    out.push(src.slice(pos, idx + 5));
                    pos = idx + 5;
                    continue;
                }
                const openAttrs = src.slice(idx + 5, gtIdx);
                const clsAttrMatch = openAttrs.match(/(?:^|[\s/])class\s*=\s*(?:"([^"]*)"|'([^']*)')/i);
                const rawClasses = clsAttrMatch ? (clsAttrMatch[1] !== undefined ? clsAttrMatch[1] : (clsAttrMatch[2] || "")) : "";
                const classTokens = rawClasses.trim().toLowerCase().split(/\s+/);
                const matchedClass = classTokens.find(
                    (c) => c === "rashi-hebrew" || c === "ktav-hebrew" || c === "solitreo-hebrew"
                );
                if (!matchedClass) {
                    out.push(src.slice(pos, gtIdx + 1));
                    pos = gtIdx + 1;
                    continue;
                }
                const innerStart = gtIdx + 1;
                const closeLimit = Math.min(len, innerStart + MAX_INNER_LEN + 7);
                const closeRel = lower.slice(innerStart, closeLimit).indexOf("</span>");
                if (closeRel <= 0 || closeRel > MAX_INNER_LEN) {
                    out.push(src.slice(pos, gtIdx + 1));
                    pos = gtIdx + 1;
                    continue;
                }
                const innerText = src.slice(innerStart, innerStart + closeRel);
                if (innerText.includes("<") || innerText.includes(">")) {
                    out.push(src.slice(pos, gtIdx + 1));
                    pos = gtIdx + 1;
                    continue;
                }
                if (idx > pos) out.push(src.slice(pos, idx));
                const rendered = formatHebrewScriptSpanHtml(innerText, matchedClass);
                if (typeof stashFn === "function") {
                    out.push(stashFn(rendered));
                } else {
                    const tok = `@@${tokenPrefix}${tokenArr.length}@@`;
                    tokenArr.push(rendered);
                    out.push(tok);
                }
                pos = innerStart + closeRel + 7;
            }
            return out.join("");
        }

        function formatSymbolForEditor(symbolObj, targetMode = "markdown") {
            if (!symbolObj) return "";
            const rawMode = String(targetMode || "").toLowerCase().trim();
            if (rawMode === "unicode" || rawMode === "plain") return symbolObj.char;
            const norm = normalizeEditorMode(targetMode);
            if (norm === "latex") return symbolObj.latex;
            if (symbolObj.rashi || symbolObj.script === "rashi" || symbolObj.script === "ktav" || symbolObj.script === "solitreo") {
                return formatHebrewScriptSpanHtml(symbolObj.char, symbolObj.script || "rashi");
            }
            return symbolObj.char;
        }

        function openSymbolPickerModal(editorMode) {
            webSymbolPickerTargetMode = normalizeEditorMode(editorMode);
            const totalEl = document.getElementById("wk-symbol-total-count");
            if (totalEl) totalEl.textContent = String(CROSS_EDITOR_SYMBOL_CATALOG.length);
            const searchEl = document.getElementById("wk-symbol-search-input");
            if (searchEl) searchEl.value = "";
            renderSymbolCategoryTabs();
            renderSymbolPickerGrid();
            const bd = document.getElementById("web-symbol-picker-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            return CROSS_EDITOR_SYMBOL_CATALOG.length;
        }

        function closeSymbolPickerModal() {
            const bd = document.getElementById("web-symbol-picker-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
        }

        function renderSymbolCategoryTabs() {
            const tabsEl = document.getElementById("wk-symbol-cat-tabs");
            if (!tabsEl) return;
            const allActive = webSymbolPickerActiveCategory === "ALL" ? " active" : "";
            let html = `<button type="button" class="wk-cat-chip${allActive}" onclick="selectSymbolCategory('ALL')">All (${CROSS_EDITOR_SYMBOL_CATALOG.length})</button>`;
            CROSS_EDITOR_SYMBOL_GROUPS.forEach((g) => {
                const act = webSymbolPickerActiveCategory === g.category ? " active" : "";
                html += `<button type="button" class="wk-cat-chip${act}" onclick="selectSymbolCategory('${escapeHtml(g.category)}')">${escapeHtml(g.category)} (${g.items.length})</button>`;
            });
            tabsEl.innerHTML = html;
        }

        function selectSymbolCategory(category) {
            webSymbolPickerActiveCategory = String(category || "ALL");
            renderSymbolCategoryTabs();
            renderSymbolPickerGrid();
        }

        function renderSymbolPickerGrid() {
            const grid = document.getElementById("wk-symbol-grid");
            const searchEl = document.getElementById("wk-symbol-search-input");
            const modeSel = document.getElementById("wk-symbol-insert-mode");
            const countEl = document.getElementById("wk-symbol-match-count");
            const matches = searchCrossEditorSymbols(
                searchEl ? searchEl.value : "",
                webSymbolPickerActiveCategory
            );
            if (countEl) {
                countEl.textContent = `${matches.length} / ${CROSS_EDITOR_SYMBOL_CATALOG.length} symbols`;
            }
            if (!grid) return matches;
            const forceMode = modeSel ? modeSel.value : "auto";
            const effMode = forceMode === "latex" ? "latex" : (forceMode === "unicode" ? "unicode" : webSymbolPickerTargetMode);
            grid.innerHTML = matches.map((sym) => {
                const previewOut = formatSymbolForEditor(sym, effMode);
                const displayGlyph = sym.displayChar || sym.char;
                const isRashi = Boolean(sym.rashi || sym.script === "rashi");
                const isHebrew = isRashi || sym.script === "hebrew" || sym.dir === "rtl";
                const cellClass = isRashi ? "wk-symbol-cell wk-symbol-rashi" : "wk-symbol-cell";
                const scriptAttr = isRashi ? ' data-script="rashi"' : (isHebrew ? ' data-script="hebrew"' : "");
                const dirAttr = isHebrew ? ' dir="rtl"' : "";
                const glyphClass = isRashi ? "wk-symbol-glyph rashi-hebrew" : "wk-symbol-glyph";
                const glyphStyle = isRashi
                    ? " style=\"font-family:'Noto Rashi Hebrew','Rashi','Guttman Rashi','Frank Ruhl Libre',serif; font-style:normal; font-weight:400; direction:rtl; unicode-bidi:isolate; font-size:1.45rem;\""
                    : (isHebrew ? " style=\"font-family:'Noto Serif Hebrew','Frank Ruhl Libre','Ezra SIL',serif; direction:rtl;\"" : "");
                const rashiBadge = isRashi
                    ? `<span class="wk-rashi-badge" style="font-size:0.56rem; padding:1px 4px; border-radius:4px; background:rgba(139,92,246,0.14); color:#6d28d9; font-weight:700; letter-spacing:0.03em;">RASHI</span>`
                    : "";
                return `<button type="button" class="${cellClass}" data-sym-id="${escapeHtml(sym.id)}"${scriptAttr} title="${escapeHtml(sym.name)} (${escapeHtml(sym.category)}) — Inserts: ${escapeHtml(previewOut)}" onclick="insertCrossEditorSymbol('${escapeHtml(sym.id)}')">` +
                    `${rashiBadge}` +
                    `<span class="${glyphClass}"${dirAttr}${glyphStyle}>${escapeHtml(displayGlyph)}</span>` +
                    `<span class="wk-symbol-latex">${escapeHtml(sym.latex)}</span>` +
                    `<span class="wk-symbol-name">${escapeHtml(sym.name)}</span>` +
                    `</button>`;
            }).join("");
            return matches;
        }

        function insertCrossEditorSymbol(symbolOrId, targetModeOverride = null) {
            const sym = typeof symbolOrId === "string"
                ? CROSS_EDITOR_SYMBOL_CATALOG.find((s) => s.id === symbolOrId || s.latex === symbolOrId || s.char === symbolOrId)
                : symbolOrId;
            if (!sym) return "";
            const modeSel = document.getElementById("wk-symbol-insert-mode");
            const forceMode = (!targetModeOverride && modeSel) ? modeSel.value : "auto";
            const targetEditor = normalizeEditorMode(targetModeOverride || webSymbolPickerTargetMode);
            const token = forceMode === "latex"
                ? sym.latex
                : (forceMode === "unicode" ? sym.char : formatSymbolForEditor(sym, targetEditor));
            insertTextIntoEditor(targetEditor, token);
            webSymbolRecentList = [sym, ...webSymbolRecentList.filter((x) => x.id !== sym.id)].slice(0, 8);
            const recentEl = document.getElementById("wk-symbol-recent-strip");
            if (recentEl) {
                recentEl.textContent = `Inserted ${token} (${sym.name}) into ${targetEditor.toUpperCase()} · Recent: ${webSymbolRecentList.map((r) => r.displayChar || r.char).join(" ")}`;
            }
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Inserted Symbol ${token}`);
            }
            return token;
        }

        // ---------------------------------------------------------------------
        // 4. Data Studio LOF/LOT Short Heading + Full Detailed Caption
        // ---------------------------------------------------------------------
        function getDataStudioCaptionConfig(kindOverride = null) {
            const kindEl = document.getElementById("ds-caption-kind-select");
            const shortEl = document.getElementById("ds-short-heading-input");
            const fullEl = document.getElementById("ds-full-caption-input");
            const lblEl = document.getElementById("ds-caption-label-input");
            const kind = kindOverride || (kindEl ? kindEl.value : "figure");
            return {
                kind: kind === "table" ? "table" : "figure",
                shortHeading: shortEl ? String(shortEl.value || "").trim() : "",
                fullCaption: fullEl ? String(fullEl.value || "").trim() : "",
                label: lblEl ? String(lblEl.value || "").trim() : (kind === "table" ? "tab:dataset" : "fig:dataset")
            };
        }

        function formatDataStudioCaptionArtifacts(cfg = {}) {
            const kind = cfg.kind === "table" ? "table" : "figure";
            const shortHeading = String(cfg.shortHeading || "").trim();
            const fullCaption = String(cfg.fullCaption || shortHeading || "Empirical results summary.").trim();
            const label = String(cfg.label || (kind === "table" ? "tab:summary" : "fig:summary")).trim();
            const kindTitle = kind === "table" ? "Table" : "Figure";
            const tcFlag = kind === "table" ? "t" : "f";
            const safeTcShort = (shortHeading || fullCaption).replace(/"/g, "'");
            const latexCaption = shortHeading
                ? `\\caption[${shortHeading}]{${fullCaption}}`
                : `\\caption{${fullCaption}}`;
            const latex = `${latexCaption}\n\\label{${label}}`;
            const markdown = shortHeading
                ? `<!-- lof/lot: ${shortHeading} -->\n**${kindTitle}:** ${fullCaption}`
                : `**${kindTitle}:** ${fullCaption}`;
            const wordTcField = `TC "${safeTcShort}" \\f ${tcFlag} \\l "1"`;
            const wordTcOoxml =
                `<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>` +
                `<w:r><w:instrText xml:space="preserve"> TC "${escapeXml(safeTcShort)}" \\f ${tcFlag} \\l "1" </w:instrText></w:r>` +
                `<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>`;
            const wordMarker = `<!-- ${kind === "table" ? "lot" : "lof"}: ${shortHeading || fullCaption} -->\n**${kindTitle}:** ${fullCaption}`;
            return {
                kind,
                shortHeading,
                fullCaption,
                label,
                latex,
                markdown,
                wordMarker,
                wordTcField,
                wordTcOoxml
            };
        }

        function updateDataStudioCaptionPreview() {
            const cfg = getDataStudioCaptionConfig();
            const art = formatDataStudioCaptionArtifacts(cfg);
            const lxEl = document.getElementById("ds-caption-preview-latex");
            const mdEl = document.getElementById("ds-caption-preview-md");
            const wdEl = document.getElementById("ds-caption-preview-word");
            if (lxEl) lxEl.textContent = art.latex.split("\n")[0];
            if (mdEl) mdEl.textContent = art.markdown.split("\n")[0];
            if (wdEl) wdEl.textContent = art.wordTcField;
            return art;
        }

        function insertDataStudioCaptionIntoEditor(targetMode) {
            const norm = normalizeEditorMode(targetMode);
            const art = formatDataStudioCaptionArtifacts(getDataStudioCaptionConfig());
            const payload = norm === "latex"
                ? `\n${art.latex}\n`
                : (norm === "docx" ? `\n${art.wordMarker}\n` : `\n${art.markdown}\n`);
            insertTextIntoEditor(norm, payload);
            if (typeof showStudioTab === "function") {
                showStudioTab(norm === "markdown" ? "editor" : norm);
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("LOF/LOT Caption Inserted", `Emitted Short Heading + Full Detailed Caption into ${norm.toUpperCase()} Studio.`);
            }
            return art;
        }

        // ---------------------------------------------------------------------
        // 5. Pure-MIT Smart Diagrams SVG Generator (7 Publication Families)
        // ---------------------------------------------------------------------
        const SMART_DIAGRAM_PALETTES = Object.freeze({
            academic: ["#2b64a8", "#1f845a", "#6d4c9f", "#b57415", "#0e7490", "#c23b3b"],
            viridis: ["#440154", "#3b528b", "#21918c", "#5ec962", "#b5de2b", "#fde725"],
            emerald: ["#065f46", "#047857", "#059669", "#10b981", "#34d399", "#0f766e"],
            warm: ["#9a3412", "#c2410c", "#d97706", "#b45309", "#7c2d12", "#92400e"]
        });

        function generateSmartDiagramSvg(family = "process_chevron", rawItems = [], options = {}) {
            const famSpec = SMART_DIAGRAM_FAMILIES.find((f) => f.id === family) || SMART_DIAGRAM_FAMILIES[0];
            const famId = famSpec.id;
            const paletteKey = SMART_DIAGRAM_PALETTES[options.palette] ? options.palette : "academic";
            const colors = SMART_DIAGRAM_PALETTES[paletteKey];
            const title = String(options.title || famSpec.defaultTitle).trim();
            const items = (Array.isArray(rawItems) ? rawItems : String(rawItems || "").split("\n"))
                .map((s) => String(s || "").trim())
                .filter(Boolean);
            const nodes = items.length > 0 ? items.slice(0, 8) : famSpec.defaultItems.slice();

            const W = 760;
            const H = 400;
            const parts = [
                `<rect x="0" y="0" width="${W}" height="${H}" rx="12" fill="#fdfcf9" stroke="#dad6cc" stroke-width="1.5"/>`,
                `<text x="${W / 2}" y="34" text-anchor="middle" font-family="Inter, Carlito, sans-serif" font-size="16" font-weight="700" fill="#171a20">${escapeXml(title)}</text>`,
                `<text x="${W - 16}" y="${H - 12}" text-anchor="end" font-family="Inter, sans-serif" font-size="10" fill="#747b87">Pure-MIT Smart Diagram · ${escapeXml(famSpec.label)}</text>`
            ];

            if (famId === "process_chevron") {
                const n = nodes.length;
                const padX = 28;
                const gap = 8;
                const tip = 20;
                const stepW = (W - padX * 2 - gap * (n - 1)) / n;
                const yTop = 120;
                const boxH = 140;
                const yMid = yTop + boxH / 2;
                const yBot = yTop + boxH;
                nodes.forEach((label, idx) => {
                    const x0 = padX + idx * (stepW + gap);
                    const x1 = x0 + stepW;
                    const pts = idx === 0
                        ? `${x0},${yTop} ${x1 - tip},${yTop} ${x1},${yMid} ${x1 - tip},${yBot} ${x0},${yBot}`
                        : `${x0},${yTop} ${x1 - tip},${yTop} ${x1},${yMid} ${x1 - tip},${yBot} ${x0},${yBot} ${x0 + tip},${yMid}`;
                    const col = colors[idx % colors.length];
                    parts.push(`<polygon points="${pts}" fill="${col}" opacity="0.92"/>`);
                    parts.push(`<text x="${(x0 + x1) / 2 + (idx > 0 ? 4 : -4)}" y="${yMid - 10}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11" font-weight="700" fill="#ffffff">Step ${idx + 1}</text>`);
                    parts.push(`<text x="${(x0 + x1) / 2 + (idx > 0 ? 4 : -4)}" y="${yMid + 12}" text-anchor="middle" font-family="Inter, sans-serif" font-size="12" font-weight="600" fill="#ffffff">${escapeXml(label.slice(0, 20))}</text>`);
                });
            } else if (famId === "cycle") {
                const cx = W / 2;
                const cy = 215;
                const rOrbit = 115;
                const n = nodes.length;
                parts.push(`<circle cx="${cx}" cy="${cy}" r="${rOrbit}" fill="none" stroke="#94a3b8" stroke-width="2.5" stroke-dasharray="6,5"/>`);
                parts.push(`<circle cx="${cx}" cy="${cy}" r="34" fill="#f3f2ee" stroke="#cbd5e1" stroke-width="1.5"/>`);
                parts.push(`<text x="${cx}" y="${cy + 4}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11" font-weight="700" fill="#171a20">Cycle</text>`);
                nodes.forEach((label, idx) => {
                    const angle = (-Math.PI / 2) + (2 * Math.PI * idx) / n;
                    const nx = cx + rOrbit * Math.cos(angle);
                    const ny = cy + rOrbit * Math.sin(angle);
                    const col = colors[idx % colors.length];
                    parts.push(`<rect x="${(nx - 62).toFixed(1)}" y="${(ny - 22).toFixed(1)}" width="124" height="44" rx="22" fill="${col}"/>`);
                    parts.push(`<text x="${nx.toFixed(1)}" y="${(ny + 4).toFixed(1)}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="600" fill="#ffffff">${escapeXml(label.slice(0, 18))}</text>`);
                });
            } else if (famId === "hierarchy") {
                const rootLabel = nodes[0];
                const children = nodes.length > 1 ? nodes.slice(1) : ["Branch A", "Branch B", "Branch C"];
                const rootX = W / 2 - 110;
                const rootY = 68;
                const rootW = 220;
                const rootH = 48;
                parts.push(`<rect x="${rootX}" y="${rootY}" width="${rootW}" height="${rootH}" rx="8" fill="${colors[0]}"/>`);
                parts.push(`<text x="${W / 2}" y="${rootY + 29}" text-anchor="middle" font-family="Inter, sans-serif" font-size="13" font-weight="700" fill="#ffffff">${escapeXml(rootLabel.slice(0, 26))}</text>`);
                const midY = 160;
                const childY = 200;
                const childH = 58;
                const padX = 36;
                const gap = 14;
                const cw = (W - padX * 2 - gap * (children.length - 1)) / children.length;
                parts.push(`<line x1="${W / 2}" y1="${rootY + rootH}" x2="${W / 2}" y2="${midY}" stroke="#64748b" stroke-width="2"/>`);
                const firstCx = padX + cw / 2;
                const lastCx = padX + (children.length - 1) * (cw + gap) + cw / 2;
                parts.push(`<line x1="${firstCx.toFixed(1)}" y1="${midY}" x2="${lastCx.toFixed(1)}" y2="${midY}" stroke="#64748b" stroke-width="2"/>`);
                children.forEach((lbl, idx) => {
                    const x = padX + idx * (cw + gap);
                    const cx = x + cw / 2;
                    const col = colors[(idx + 1) % colors.length];
                    parts.push(`<line x1="${cx.toFixed(1)}" y1="${midY}" x2="${cx.toFixed(1)}" y2="${childY}" stroke="#64748b" stroke-width="2"/>`);
                    parts.push(`<rect x="${x.toFixed(1)}" y="${childY}" width="${cw.toFixed(1)}" height="${childH}" rx="8" fill="${col}"/>`);
                    parts.push(`<text x="${cx.toFixed(1)}" y="${childY + 34}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="600" fill="#ffffff">${escapeXml(lbl.slice(0, 20))}</text>`);
                });
            } else if (famId === "pyramid") {
                const n = nodes.length;
                const topY = 64;
                const botY = 352;
                const totalH = botY - topY;
                const layerH = totalH / n;
                const cx = W / 2;
                const maxHalfW = 280;
                nodes.forEach((lbl, idx) => {
                    const y0 = topY + idx * layerH;
                    const y1 = y0 + layerH - 4;
                    const hw0 = (idx / n) * maxHalfW;
                    const hw1 = ((idx + 1) / n) * maxHalfW;
                    const col = colors[idx % colors.length];
                    const pts = `${(cx - hw0).toFixed(1)},${y0.toFixed(1)} ${(cx + hw0).toFixed(1)},${y0.toFixed(1)} ${(cx + hw1).toFixed(1)},${y1.toFixed(1)} ${(cx - hw1).toFixed(1)},${y1.toFixed(1)}`;
                    parts.push(`<polygon points="${pts}" fill="${col}" opacity="0.93"/>`);
                    parts.push(`<text x="${cx}" y="${((y0 + y1) / 2 + 4).toFixed(1)}" text-anchor="middle" font-family="Inter, sans-serif" font-size="12" font-weight="700" fill="#ffffff">${escapeXml(lbl.slice(0, 28))}</text>`);
                });
            } else if (famId === "venn") {
                const useThree = nodes.length >= 3;
                const circles = useThree
                    ? [
                        { cx: 315, cy: 178, r: 96, label: nodes[0], lx: 255, ly: 158, col: colors[0] },
                        { cx: 445, cy: 178, r: 96, label: nodes[1], lx: 505, ly: 158, col: colors[1] },
                        { cx: 380, cy: 264, r: 96, label: nodes[2], lx: 380, ly: 320, col: colors[2] }
                    ]
                    : [
                        { cx: 310, cy: 215, r: 108, label: nodes[0], lx: 250, ly: 218, col: colors[0] },
                        { cx: 450, cy: 215, r: 108, label: nodes[1] || "Set B", lx: 510, ly: 218, col: colors[1] }
                    ];
                circles.forEach((c) => {
                    parts.push(`<circle cx="${c.cx}" cy="${c.cy}" r="${c.r}" fill="${c.col}" fill-opacity="0.34" stroke="${c.col}" stroke-width="2.5"/>`);
                });
                circles.forEach((c) => {
                    parts.push(`<text x="${c.lx}" y="${c.ly}" text-anchor="middle" font-family="Inter, sans-serif" font-size="12.5" font-weight="700" fill="#171a20">${escapeXml(c.label.slice(0, 18))}</text>`);
                });
                const centerLabel = nodes[3] || (useThree ? "Overlap" : "∩");
                parts.push(`<text x="380" y="${useThree ? 214 : 219}" text-anchor="middle" font-family="Inter, sans-serif" font-size="12" font-weight="800" fill="#171a20">${escapeXml(centerLabel.slice(0, 14))}</text>`);
            } else if (famId === "matrix_2x2") {
                const qLabels = [
                    nodes[0] || "Quadrant I",
                    nodes[1] || "Quadrant II",
                    nodes[2] || "Quadrant III",
                    nodes[3] || "Quadrant IV"
                ];
                const gx = 120;
                const gy = 66;
                const qw = 260;
                const qh = 134;
                const gap = 12;
                const coords = [
                    [gx, gy],
                    [gx + qw + gap, gy],
                    [gx, gy + qh + gap],
                    [gx + qw + gap, gy + qh + gap]
                ];
                coords.forEach(([x, y], idx) => {
                    const col = colors[idx % colors.length];
                    parts.push(`<rect x="${x}" y="${y}" width="${qw}" height="${qh}" rx="10" fill="${col}" fill-opacity="0.14" stroke="${col}" stroke-width="2"/>`);
                    parts.push(`<text x="${x + qw / 2}" y="${y + qh / 2 + 5}" text-anchor="middle" font-family="Inter, sans-serif" font-size="13" font-weight="700" fill="#171a20">${escapeXml(qLabels[idx].slice(0, 28))}</text>`);
                });
                parts.push(`<text x="${gx + qw + gap / 2}" y="${gy + qh * 2 + gap + 26}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="700" fill="#5b626e">Horizontal Dimension →</text>`);
                parts.push(`<text x="64" y="${gy + qh + gap / 2}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="700" fill="#5b626e" transform="rotate(-90 64 ${gy + qh + gap / 2})">Vertical Dimension →</text>`);
            } else {
                // timeline
                const n = nodes.length;
                const yAxis = 212;
                const xStart = 70;
                const xEnd = W - 70;
                parts.push(`<line x1="${xStart}" y1="${yAxis}" x2="${xEnd}" y2="${yAxis}" stroke="#2b64a8" stroke-width="4" stroke-linecap="round"/>`);
                nodes.forEach((lbl, idx) => {
                    const cx = n === 1 ? W / 2 : xStart + (idx / (n - 1)) * (xEnd - xStart);
                    const isTop = idx % 2 === 0;
                    const cardY = isTop ? 92 : 254;
                    const col = colors[idx % colors.length];
                    parts.push(`<line x1="${cx.toFixed(1)}" y1="${yAxis}" x2="${cx.toFixed(1)}" y2="${isTop ? cardY + 52 : cardY}" stroke="${col}" stroke-width="2"/>`);
                    parts.push(`<circle cx="${cx.toFixed(1)}" cy="${yAxis}" r="9" fill="${col}" stroke="#fdfcf9" stroke-width="2.5"/>`);
                    parts.push(`<rect x="${(cx - 70).toFixed(1)}" y="${cardY}" width="140" height="52" rx="8" fill="${col}" fill-opacity="0.14" stroke="${col}" stroke-width="1.8"/>`);
                    parts.push(`<text x="${cx.toFixed(1)}" y="${cardY + 22}" text-anchor="middle" font-family="Inter, sans-serif" font-size="10.5" font-weight="700" fill="${col}">Milestone ${idx + 1}</text>`);
                    parts.push(`<text x="${cx.toFixed(1)}" y="${cardY + 39}" text-anchor="middle" font-family="Inter, sans-serif" font-size="11.5" font-weight="600" fill="#171a20">${escapeXml(lbl.slice(0, 20))}</text>`);
                });
            }

            return `<?xml version="1.0" encoding="UTF-8"?>\n` +
                `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" data-smart-diagram="${escapeXml(famId)}" data-license="MIT">\n` +
                parts.join("\n") +
                `\n</svg>`;
        }

        function openSmartDiagramModal(editorMode) {
            webSmartDiagramTargetMode = normalizeEditorMode(editorMode);
            refreshSmartDiagramPreview();
            const bd = document.getElementById("web-smart-diagram-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            return webSmartDiagramTargetMode;
        }

        function closeSmartDiagramModal() {
            const bd = document.getElementById("web-smart-diagram-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
        }

        function onSmartDiagramFamilyChanged(family) {
            const spec = SMART_DIAGRAM_FAMILIES.find((f) => f.id === family) || SMART_DIAGRAM_FAMILIES[0];
            const tEl = document.getElementById("sd-title-input");
            const iEl = document.getElementById("sd-items-input");
            if (tEl) tEl.value = spec.defaultTitle;
            if (iEl) iEl.value = spec.defaultItems.join("\n");
            return refreshSmartDiagramPreview();
        }

        function refreshSmartDiagramPreview() {
            const famEl = document.getElementById("sd-family-select");
            const tEl = document.getElementById("sd-title-input");
            const pEl = document.getElementById("sd-palette-select");
            const iEl = document.getElementById("sd-items-input");
            const fam = famEl ? famEl.value : "process_chevron";
            const items = iEl ? iEl.value.split("\n") : [];
            const svg = generateSmartDiagramSvg(fam, items, {
                title: tEl ? tEl.value : "",
                palette: pEl ? pEl.value : "academic"
            });
            const box = document.getElementById("sd-svg-preview");
            if (box) box.innerHTML = svg;
            const st = document.getElementById("sd-svg-status");
            if (st) st.textContent = `✓ Valid Pure-MIT SVG (${svg.length.toLocaleString()} bytes · family=${fam})`;
            return svg;
        }

        function copySmartDiagramSvg() {
            const svg = refreshSmartDiagramPreview();
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(svg).catch(() => {});
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("Smart Diagram Copied", `Copied ${svg.length.toLocaleString()} bytes of pure-MIT SVG.`);
            }
            return svg;
        }

        function downloadSmartDiagramSvg() {
            const svg = refreshSmartDiagramPreview();
            const famEl = document.getElementById("sd-family-select");
            const fam = famEl ? famEl.value : "diagram";
            const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `smart-diagram-${fam}.svg`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            return svg;
        }

        function insertSmartDiagramIntoActiveEditor() {
            const famEl = document.getElementById("sd-family-select");
            const tEl = document.getElementById("sd-title-input");
            const fam = famEl ? famEl.value : "process_chevron";
            const title = (tEl ? tEl.value : "Smart Diagram").trim() || "Smart Diagram";
            const norm = normalizeEditorMode(webSmartDiagramTargetMode);
            const snippet = norm === "latex"
                ? `\n\\begin{figure}[htbp]\n  \\centering\n  \\includegraphics[width=0.9\\linewidth]{smart-diagram-${fam}.svg}\n  \\caption[${title}]{${title} (Pure-MIT Smart Diagram).}\n  \\label{fig:sd_${fam}}\n\\end{figure}\n`
                : `\n<!-- lof/lot: ${title} -->\n![${title}](smart-diagram-${fam}.svg)\n`;
            insertTextIntoEditor(norm, snippet);
            closeSmartDiagramModal();
            return snippet;
        }

        // ---------------------------------------------------------------------
        // 6. Pure-MIT Offline Grammar & Dialect Checker
        // ---------------------------------------------------------------------
        const SILENT_H_WORDS = new Set(["hour", "hours", "hourly", "honest", "honestly", "honesty", "heir", "heirs", "heiress", "honor", "honors", "honorary", "honour", "honours", "honourable", "herb", "herbal"]);
        const VOWEL_SOUND_ACRONYMS = new Set(["mba", "mri", "rna", "snp", "sql", "xml", "html", "http", "https", "f1", "l2r", "nhl", "nba", "nfl", "ssd", "sv"]);
        const CONSONANT_U_PREFIXES = ["uni", "use", "usu", "uti", "eu", "euk", "eur", "one", "once", "ubi", "uku", "uran", "urol"];

        function expectsAnArticle(nextWordRaw) {
            const w = String(nextWordRaw || "").replace(/^[^a-zA-Z0-9]+|[^a-zA-Z0-9]+$/g, "");
            if (!w) return null;
            const low = w.toLowerCase();
            if (SILENT_H_WORDS.has(low)) return true;
            if (VOWEL_SOUND_ACRONYMS.has(low)) return true;
            if (/^[A-Z0-9]{2,}$/.test(w)) {
                return /^[AEFHILMNORSX]/.test(w);
            }
            if (CONSONANT_U_PREFIXES.some((p) => low.startsWith(p))) return false;
            return /^[aeiou]/.test(low);
        }

        function maskFencedCodeBlocks(rawText) {
            return String(rawText || "").replace(/```[\s\S]*?```/g, (m) => m.replace(/[^\n]/g, " "));
        }

        function normalizeGrammarDialect(dialectOpt) {
            const raw = String(dialectOpt || "").trim().toLowerCase().replace(/_/g, "-");
            if (raw === "auto") return "auto";
            if (!raw) return (typeof webSpellingLocale === "string" && webSpellingLocale) ? webSpellingLocale : "en-GB";
            if (typeof normalizeEnglishLocale === "function") return normalizeEnglishLocale(raw, "en-GB");
            if (raw === "en-us" || raw === "us") return "en-US";
            if (raw === "en-in" || raw === "in") return "en-IN";
            if (raw === "en-au" || raw === "au") return "en-AU";
            if (raw === "en-za" || raw === "za") return "en-ZA";
            return "en-GB";
        }

        function runOfflineGrammarCheck(rawText, options = {}) {
            const text = String(rawText == null ? "" : rawText);
            const dialectOpt = normalizeGrammarDialect(options.dialect);
            const masked = maskFencedCodeBlocks(text);
            const findings = [];
            const lineOf = (idx) => text.slice(0, idx).split("\n").length;

            // 1. a / an phonetic article check
            const artRx = /\b(a|an)\s+([A-Za-z][A-Za-z0-9'-]*)\b/gi;
            let m;
            while ((m = artRx.exec(masked)) !== null) {
                const art = m[1];
                const nextWord = m[2];
                const wantAn = expectsAnArticle(nextWord);
                if (wantAn === null) continue;
                const isAn = art.toLowerCase() === "an";
                if (wantAn && !isAn) {
                    const repl = art[0] === "A" ? `An ${nextWord}` : `an ${nextWord}`;
                    findings.push({
                        category: "article",
                        rule: "a_an_phonetics",
                        line: lineOf(m.index),
                        offset: m.index,
                        matched: m[0],
                        suggestion: repl,
                        message: `Use "${repl}" before vowel-sound word "${nextWord}".`
                    });
                } else if (!wantAn && isAn) {
                    const repl = art[0] === "A" ? `A ${nextWord}` : `a ${nextWord}`;
                    findings.push({
                        category: "article",
                        rule: "a_an_phonetics",
                        line: lineOf(m.index),
                        offset: m.index,
                        matched: m[0],
                        suggestion: repl,
                        message: `Use "${repl}" before consonant-sound word "${nextWord}".`
                    });
                }
            }

            // 2. Context-sensitive homophone checks
            const homophoneRules = [
                { rx: /\b(the|a|an|this|that|positive|negative|direct|main|net)\s+affect\b/gi, fix: (mt) => mt.replace(/affect$/i, "effect"), msg: 'Noun context usually requires "effect" rather than "affect".' },
                { rx: /\b(will|would|could|may|might|can|to|does|did)\s+effect\s+(the|a|an|our|their|its|performance|results|outcome|recall|precision)\b/gi, fix: (mt) => mt.replace(/\beffect\b/i, "affect"), msg: 'Verb context usually requires "affect" rather than "effect".' },
                { rx: /\btheir\s+(is|are|was|were|exists|exist|remains|remain)\b/gi, fix: (mt) => mt.replace(/^their\b/i, (w) => w[0] === "T" ? "There" : "there"), msg: 'Existential clause requires "there" instead of "their".' },
                { rx: /\bthere\s+(results|model|cohort|study|paper|method|house|car|findings|data)\b/gi, fix: (mt) => mt.replace(/^there\b/i, (w) => w[0] === "T" ? "Their" : "their"), msg: 'Possessive determiner requires "their" instead of "there".' },
                { rx: /\bthey['’]re\s+(results|model|cohort|study|paper|method|findings|data)\b/gi, fix: (mt) => mt.replace(/^they['’]re\b/i, (w) => w[0] === "T" ? "Their" : "their"), msg: 'Possessive determiner requires "their" instead of "they\'re".' },
                { rx: /\bit['’]s\s+(own|performance|results|accuracy|precision|recall|scope|impact|value|output|runtime|latency)\b/gi, fix: (mt) => mt.replace(/^it['’]s\b/i, (w) => w[0] === "I" ? "Its" : "its"), msg: 'Possessive pronoun "its" takes no apostrophe.' },
                { rx: /\bits\s+(a|an|the|been|very|not|clear|evident|important)\b/gi, fix: (mt) => mt.replace(/^its\b/i, (w) => w[0] === "I" ? "It's" : "it's"), msg: 'Contraction of "it is / it has" requires "it\'s".' },
                { rx: /\b(better|more|higher|greater|lower|less|faster|slower)\s+then\b/gi, fix: (mt) => mt.replace(/\bthen$/i, "than"), msg: 'Comparative construction requires "than" instead of "then".' },
                { rx: /\b(will|would|could|might|can|to)\s+loose\b/gi, fix: (mt) => mt.replace(/\bloose$/i, "lose"), msg: 'Verb "lose" is spelled with one "o".' }
            ];
            homophoneRules.forEach((hr) => {
                hr.rx.lastIndex = 0;
                while ((m = hr.rx.exec(masked)) !== null) {
                    findings.push({
                        category: "homophone",
                        rule: "homophone_context",
                        line: lineOf(m.index),
                        offset: m.index,
                        matched: m[0],
                        suggestion: hr.fix(m[0]),
                        message: hr.msg
                    });
                }
            });

            // 3. Balanced delimiters check ((), [], {})
            const openToClose = { "(": ")", "[": "]", "{": "}" };
            const closeToOpen = { ")": "(", "]": "[", "}": "{" };
            const stack = [];
            for (let idx = 0; idx < masked.length; idx++) {
                const ch = masked[idx];
                if (idx > 0 && masked[idx - 1] === "\\") continue;
                if (openToClose[ch]) {
                    stack.push({ ch, idx, line: lineOf(idx) });
                } else if (closeToOpen[ch]) {
                    if (stack.length > 0 && stack[stack.length - 1].ch === closeToOpen[ch]) {
                        stack.pop();
                    } else {
                        findings.push({
                            category: "delimiter",
                            rule: "unmatched_closing_delimiter",
                            line: lineOf(idx),
                            offset: idx,
                            matched: ch,
                            suggestion: `Remove or pair "${ch}"`,
                            message: `Unmatched closing delimiter "${ch}" on line ${lineOf(idx)}.`
                        });
                    }
                }
            }
            stack.forEach((unclosed) => {
                findings.push({
                    category: "delimiter",
                    rule: "unclosed_delimiter",
                    line: unclosed.line,
                    offset: unclosed.idx,
                    matched: unclosed.ch,
                    suggestion: `Add matching "${openToClose[unclosed.ch]}"`,
                    message: `Unclosed delimiter "${unclosed.ch}" opened on line ${unclosed.line}.`
                });
            });

            // 4. 5-Regional English spelling consistency check (en-GB default, en-US, en-IN, en-AU, en-ZA)
            const ukHits = [];
            const usHits = [];
            const ukMap = new Map();
            const usMap = new Map();
            UK_US_SPELLING_PAIRS.forEach(([uk, us]) => {
                ukMap.set(uk, us);
                usMap.set(us, uk);
            });
            const wordRx = /\b([A-Za-z]{4,})\b/g;
            while ((m = wordRx.exec(masked)) !== null) {
                const tok = m[1];
                const low = tok.toLowerCase();
                const preserveCase = (target) => (tok[0] === tok[0].toUpperCase() ? target[0].toUpperCase() + target.slice(1) : target);
                if (ukMap.has(low)) {
                    ukHits.push({ tok, low, idx: m.index, line: lineOf(m.index), alt: preserveCase(ukMap.get(low)) });
                } else if (usMap.has(low)) {
                    usHits.push({ tok, low, idx: m.index, line: lineOf(m.index), alt: preserveCase(usMap.get(low)) });
                }
            }
            const effectiveDialect = dialectOpt === "auto"
                ? (ukHits.length >= usHits.length ? "en-GB" : "en-US")
                : dialectOpt;
            const isCommonwealth = effectiveDialect !== "en-US";
            const exemptList = (typeof REGIONAL_SPELLING_EXEMPTIONS !== "undefined" && REGIONAL_SPELLING_EXEMPTIONS[effectiveDialect])
                ? REGIONAL_SPELLING_EXEMPTIONS[effectiveDialect]
                : [];
            const exemptSet = new Set(exemptList);
            if (isCommonwealth) {
                usHits.forEach((h) => {
                    if (exemptSet.has(h.low)) return;
                    findings.push({
                        category: "dialect",
                        rule: `${effectiveDialect.replace("-", "_")}_consistency`,
                        line: h.line,
                        offset: h.idx,
                        matched: h.tok,
                        suggestion: h.alt,
                        message: `US spelling "${h.tok}" found in ${effectiveDialect} document; prefer Commonwealth "${h.alt}".`
                    });
                });
            } else {
                ukHits.forEach((h) => {
                    findings.push({
                        category: "dialect",
                        rule: "en_US_consistency",
                        line: h.line,
                        offset: h.idx,
                        matched: h.tok,
                        suggestion: h.alt,
                        message: `Commonwealth/UK spelling "${h.tok}" found in en-US document; prefer American "${h.alt}".`
                    });
                });
            }

            const countsByCategory = { article: 0, homophone: 0, delimiter: 0, dialect: 0 };
            findings.forEach((f) => {
                if (Object.prototype.hasOwnProperty.call(countsByCategory, f.category)) {
                    countsByCategory[f.category]++;
                }
            });

            return {
                clean: findings.length === 0,
                dialect: effectiveDialect,
                isCommonwealth,
                totalFindings: findings.length,
                countsByCategory,
                findings
            };
        }

        function applyOfflineGrammarFix(text, finding) {
            if (!finding || typeof finding.offset !== "number" || !finding.matched || finding.category === "delimiter") {
                return String(text || "");
            }
            const src = String(text || "");
            const slice = src.slice(finding.offset, finding.offset + finding.matched.length);
            if (slice !== finding.matched) return src;
            return src.slice(0, finding.offset) + finding.suggestion + src.slice(finding.offset + finding.matched.length);
        }

        let _wkGrammarListWired = false;

        function openGrammarCheckerModal(editorMode) {
            webGrammarTargetMode = normalizeEditorMode(editorMode);
            const dialSel = document.getElementById("wk-grammar-dialect-select");
            if (dialSel && dialSel.value !== "auto" && typeof webSpellingLocale === "string" && webSpellingLocale) {
                dialSel.value = webSpellingLocale;
            }
            const bd = document.getElementById("web-grammar-checker-backdrop");
            if (bd && bd.classList) bd.classList.add("open");
            if (!_wkGrammarListWired) {
                _wkGrammarListWired = true;
                const listEl = document.getElementById("wk-grammar-findings-list");
                if (listEl && typeof listEl.addEventListener === "function") {
                    listEl.addEventListener("click", (evt) => {
                        const btn = evt && evt.target && typeof evt.target.closest === "function"
                            ? evt.target.closest("[data-grammar-fix-idx]")
                            : null;
                        if (!btn) return;
                        const idx = Number(btn.getAttribute("data-grammar-fix-idx"));
                        if (Number.isInteger(idx)) applyGrammarFindingInActiveEditor(idx);
                    });
                }
            }
            const report = runGrammarCheckerModalUi();
            if (typeof runAiWatermarkPanelUi === "function") runAiWatermarkPanelUi(webGrammarTargetMode);
            return report;
        }

        function closeGrammarCheckerModal() {
            const bd = document.getElementById("web-grammar-checker-backdrop");
            if (bd && bd.classList) bd.classList.remove("open");
        }

        function runGrammarCheckerModalUi() {
            const ta = getEditorTextareaByMode(webGrammarTargetMode);
            const dialSel = document.getElementById("wk-grammar-dialect-select");
            const dialect = dialSel ? dialSel.value : (typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB");
            const report = runOfflineGrammarCheck(ta ? ta.value : "", { dialect });
            webLastGrammarReport = report;

            const pill = document.getElementById("wk-grammar-summary-pill");
            if (pill) {
                pill.className = `priv-summary-pill ${report.clean ? "clean" : "warn"}`;
                pill.textContent = report.clean
                    ? `✓ 0 Grammar Findings (${report.dialect})`
                    : `⚠ ${report.totalFindings} Finding(s) (${report.dialect})`;
            }
            const listEl = document.getElementById("wk-grammar-findings-list");
            if (listEl) {
                if (report.findings.length === 0) {
                    listEl.innerHTML = `<div style="padding:14px; text-align:center; color:var(--emerald); font-weight:600;">✓ No grammar, delimiter, or ${escapeHtml(report.dialect)} spelling issues detected.</div>`;
                } else {
                    listEl.innerHTML = report.findings.map((f, idx) => {
                        const fixBtn = f.category !== "delimiter"
                            ? `<button type="button" class="copy-btn" style="padding:3px 8px; font-size:0.74rem; white-space:nowrap;" data-grammar-fix-idx="${idx}">Apply → ${escapeHtml(f.suggestion)}</button>`
                            : "";
                        return `<div class="wk-grammar-card cat-${escapeHtml(f.category)}">` +
                            `<div>` +
                            `<div style="display:flex; gap:6px; align-items:center; margin-bottom:4px;">` +
                            `<span class="wk-grammar-badge">${escapeHtml(f.category)}</span>` +
                            `<span style="font-size:0.74rem; color:var(--text-muted);">Line ${f.line} · <code>${escapeHtml(f.matched)}</code></span>` +
                            `</div>` +
                            `<div style="font-size:0.82rem; color:var(--text-main);">${escapeHtml(f.message)}</div>` +
                            `</div>` +
                            `${fixBtn}` +
                            `</div>`;
                    }).join("");
                }
            }
            return report;
        }

        function applyGrammarFindingInActiveEditor(findingIdx) {
            if (!webLastGrammarReport || !webLastGrammarReport.findings[findingIdx]) return false;
            const ta = getEditorTextareaByMode(webGrammarTargetMode);
            if (!ta) return false;
            const updated = applyOfflineGrammarFix(ta.value, webLastGrammarReport.findings[findingIdx]);
            if (updated !== ta.value) {
                ta.value = updated;
                refreshEditorPreviewByMode(webGrammarTargetMode);
                runGrammarCheckerModalUi();
                return true;
            }
            return false;
        }

        // ---------------------------------------------------------------------
        // 7. PPTX Slide Transition & Bullet Reveal Controls + OOXML Emitters
        // ---------------------------------------------------------------------
        function setWebSlideTransition(transition, slideIdx = null) {
            const key = SLIDE_TRANSITION_SPECS[transition] ? transition : "none";
            const idx = slideIdx !== null ? slideIdx : webActiveSlideIdx;
            if (Array.isArray(webSlidesState) && webSlidesState[idx]) {
                webSlidesState[idx].transition = key;
            }
            if (typeof renderWebSlideStudio === "function") renderWebSlideStudio();
            return key;
        }

        function setWebSlideBulletReveal(revealMode, slideIdx = null) {
            const mode = SLIDE_REVEAL_MODES.includes(revealMode) ? revealMode : "none";
            const idx = slideIdx !== null ? slideIdx : webActiveSlideIdx;
            if (Array.isArray(webSlidesState) && webSlidesState[idx]) {
                webSlidesState[idx].bulletReveal = mode;
            }
            if (typeof renderWebSlideStudio === "function") renderWebSlideStudio();
            return mode;
        }

        function onWebSlideTransitionChanged(val) {
            return setWebSlideTransition(val, webActiveSlideIdx);
        }

        function onWebSlideRevealChanged(val) {
            return setWebSlideBulletReveal(val, webActiveSlideIdx);
        }

        function applySlideTransitionToAll() {
            const tSel = document.getElementById("web-slide-transition-select");
            const rSel = document.getElementById("web-slide-reveal-select");
            const tVal = tSel && SLIDE_TRANSITION_SPECS[tSel.value] ? tSel.value : "none";
            const rVal = rSel && SLIDE_REVEAL_MODES.includes(rSel.value) ? rSel.value : "none";
            if (Array.isArray(webSlidesState)) {
                webSlidesState.forEach((s) => {
                    s.transition = tVal;
                    s.bulletReveal = rVal;
                });
            }
            if (typeof renderWebSlideStudio === "function") renderWebSlideStudio();
            if (typeof showStudioToast === "function") {
                showStudioToast("Slide Transitions Updated", `Applied transition "${tVal}" and bullet reveal "${rVal}" to all ${webSlidesState.length} slide(s).`);
            }
            return { transition: tVal, bulletReveal: rVal, count: webSlidesState.length };
        }

        function syncWebSlideTransitionUi(activeSlide) {
            const tVal = (activeSlide && SLIDE_TRANSITION_SPECS[activeSlide.transition]) ? activeSlide.transition : "none";
            const rVal = (activeSlide && SLIDE_REVEAL_MODES.includes(activeSlide.bulletReveal)) ? activeSlide.bulletReveal : "none";
            const tSel = document.getElementById("web-slide-transition-select");
            const rSel = document.getElementById("web-slide-reveal-select");
            if (tSel) tSel.value = tVal;
            if (rSel) rSel.value = rVal;
            const stageEl = document.getElementById("web-slide-stage");
            if (stageEl && (tVal !== "none" || rVal !== "none")) {
                stageEl.innerHTML += `<div style="margin-top:8px;"><span class="wk-slide-meta-pill">✨ Transition: ${escapeHtml(tVal)} · Bullets: ${escapeHtml(rVal)}</span></div>`;
            }
        }

        function buildWebSlideTransitionOoxml(slide) {
            const key = (slide && SLIDE_TRANSITION_SPECS[slide.transition]) ? slide.transition : "none";
            const spec = SLIDE_TRANSITION_SPECS[key];
            if (!spec || !spec.ooxmlTag) return "";
            return `<p:transition spd="med" advClick="1">${spec.ooxmlTag}</p:transition>`;
        }

        function buildWebSlideTimingOoxml(slide, bulletCount = 0) {
            const mode = (slide && SLIDE_REVEAL_MODES.includes(slide.bulletReveal)) ? slide.bulletReveal : "none";
            if (mode === "none") return "";
            const dimAttr = mode === "dim_previous" ? ' afterEffect="1"' : "";
            const bldCount = Math.max(1, Number(bulletCount) || 1);
            return `<p:timing>` +
                `<p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">` +
                `<p:childTnLst><p:seq concurrent="1" nextAc="seek"><p:cTn id="2" dur="indefinite" nodeType="mainSeq">` +
                `<p:childTnLst><p:par><p:cTn id="3" fill="hold"${dimAttr}><p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>` +
                `<p:childTnLst><p:par><p:cTn id="4" presetID="1" presetClass="entr" presetSubtype="0" fill="hold" nodeType="clickEffect">` +
                `<p:stCondLst><p:cond delay="0"/></p:stCondLst>` +
                `<p:childTnLst><p:set><p:cBhvr><p:cTn id="5" dur="1" fill="hold"/><p:tgtEl><p:spTgt spid="3"><p:txEl><p:pRg st="0" end="${bldCount - 1}"/></p:txEl></p:spTgt></p:tgtEl><p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst></p:cBhvr><p:to><p:strVal val="visible"/></p:to></p:set></p:childTnLst>` +
                `</p:cTn></p:par></p:childTnLst></p:cTn></p:par></p:childTnLst>` +
                `</p:cTn></p:seq></p:childTnLst></p:cTn></p:par></p:tnLst>` +
                `<p:bldLst><p:bldP spid="3" grpId="0" build="p" rev="0"/></p:bldLst>` +
                `</p:timing>`;
        }

        // ---------------------------------------------------------------------
        // 8. Wave K Studio Initialiser
        // ---------------------------------------------------------------------
        function initWaveKStudio() {
            populateWebFontAndSizePickers();
            const savedFont = typeof safeStorageGet === "function" ? safeStorageGet("mw_web_font_id") : null;
            if (savedFont) applyWebDocumentFont(savedFont, false);
            const savedSize = typeof safeStorageGet === "function" ? safeStorageGet("mw_web_font_size_pt") : null;
            if (savedSize) applyWebDocumentFontSize(savedSize, false);
            updateDataStudioCaptionPreview();
            const totalEl = document.getElementById("wk-symbol-total-count");
            if (totalEl) totalEl.textContent = String(CROSS_EDITOR_SYMBOL_CATALOG.length);
        }
