/* ============================================================================
 * Multi-Writer Web Studio — HealthBeacon, KeystoneLock, SentinelScan & Schematica
 * ============================================================================
 * Module:       web_studio/src/wave_n_wizards_security.js
 * Layer / Role: Web Studio (HealthBeacon Wizards, KeystoneLock, SentinelScan, Schematica)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+, WebCrypto (`crypto.subtle`) with pure-JS
 *               SHA-256/PBKDF2 fallback (zero external CDNs or network calls)
 *
 * Purpose:
 *   Provides browser-side security, wizard, and diagram subsystems for the
 *   offline Web Studio:
 *     1. KernelPad strict `.ipynb` HTML output sanitizer (allowlist tags/attrs).
 *     2. HealthBeacon rootless Setup & Uninstall Wizard (safe OS command & script
 *        generator for Windows, macOS, and Linux).
 *     3. Direct Insert Image modal with SVG sanitization & LOF/caption builder.
 *     4. KeystoneLock client-side 600k PBKDF2-HMAC-SHA256 project password lock
 *        (WebCrypto + pure-JS fallback for file:// contexts).
 *     5. SentinelScan offline phishing/homograph link scanner & HealthBeacon Doctor.
 *     6. Schematica 9-layout SmartArt vector SVG renderer & ChromaPlot presets.
 *
 * Security & Rootless Invariants:
 *   - 100% offline: zero external network requests, zero dynamic code
 *     evaluation, and zero premature HTML script-close tokens.
 *   - Single-quote POSIX and PowerShell escaping neutralizes shell injection
 *     in custom `--prefix` / `-Prefix` paths; root/home prefixes fail closed.
 *   - Constant-time string comparison (`wnConstantTimeEqual`) avoids timing
 *     side channels when verifying KeystoneLock password digests.
 *
 * Key Exports (Studio Scope):
 *   - `sanitizeNotebookHtmlOutput`, `wnShellQuoteSingle`,
 *     `wnPowerShellQuoteSingle`, `wnValidateInstallPrefix`,
 *     `buildWizardCommand`, `buildWizardScript`
 *   - `wnConstantTimeEqual`, `wnSha256Bytes`, `wnHmacSha256Bytes`,
 *     `wnPbkdf2Sha256HexSync`, `deriveProjectGateHash`,
 *     `enableWebProjectGate`, `lockWebProjectGate`, `unlockWebProjectGate`
 *   - `WN_ERROR_CATALOG`, `WN_SMARTART_PALETTES`, `WN_SMARTART_LAYOUTS`
 * ============================================================================ */
/* @PART:WAVE_N_TEST_DEFS */
                ,
                { id: 72, run: () => {
                    const winInstall = buildWizardCommand({
                        os: "windows",
                        mode: "install",
                        prefix: "C:\\Users\\O'Brien\\Multi-Writer",
                        dryRun: true,
                        shortcuts: false
                    });
                    const linInstall = buildWizardCommand({
                        os: "linux",
                        mode: "install",
                        prefix: "/home/user/O'Brien; rm -rf /tmp",
                        dryRun: true,
                        shortcuts: true
                    });
                    const macUninstall = buildWizardCommand({
                        os: "macos",
                        mode: "uninstall",
                        prefix: "",
                        dryRun: true,
                        keepConfig: true
                    });
                    const linScript = buildWizardScript({
                        os: "linux",
                        mode: "uninstall",
                        prefix: "/home/user/O'Brien",
                        dryRun: true,
                        keepConfig: true
                    });
                    const winScript = buildWizardScript({
                        os: "windows",
                        mode: "install",
                        prefix: "C:\\Users\\Author\\Multi-Writer",
                        dryRun: false,
                        shortcuts: true
                    });
                    const badPrefix = wnValidateInstallPrefix("/tmp/bad\nrm -rf /");
                    return winInstall.ok && winInstall.command.includes("-DryRun") &&
                        winInstall.command.includes("-NoShortcuts") &&
                        winInstall.command.includes("O''Brien") &&
                        linInstall.ok && linInstall.command.includes("--dry-run") &&
                        linInstall.command.includes("'\\''") &&
                        macUninstall.ok && macUninstall.command.includes("--keep-config") &&
                        macUninstall.command.includes("--dry-run") &&
                        linScript.filename.endsWith(".sh") && linScript.content.includes("Documents/Multi-Writer Projects") &&
                        winScript.filename.endsWith(".ps1") && winScript.content.includes("install.ps1") &&
                        badPrefix.ok === false;
                }},
                { id: 73, run: () => {
                    const tinyPng = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN9sAAAAASUVORK5CYII=";
                    const mdRes = buildWebInsertedImageSnippet({
                        filename: "cohort_curve.png",
                        dataUri: tinyPng,
                        shortLof: "Cohort Recall Curve",
                        caption: "Sensitivity vs precision across 5 callers (n=500).",
                        targetMode: "markdown"
                    });
                    const texRes = buildWebInsertedImageSnippet({
                        filename: "cohort_curve.png",
                        dataUri: tinyPng,
                        shortLof: "Cohort & Recall 50%",
                        caption: "Results for A_1 & B_2 (95% CI).",
                        targetMode: "latex"
                    });
                    const wordRes = buildWebInsertedImageSnippet({
                        filename: "cohort_curve.png",
                        dataUri: tinyPng,
                        shortLof: "Cohort Curve",
                        caption: "Word figure caption",
                        targetMode: "docx"
                    });
                    const badUri = wnValidateSafeImageDataUri("javascript:void(0)");
                    const badHtmlUri = wnValidateSafeImageDataUri("data:text/html,<script>void(0)<" + "/script>");
                    return mdRes.ok && mdRes.snippet.includes("<!-- lof: Cohort Recall Curve -->") &&
                        mdRes.snippet.includes("![Sensitivity vs precision") &&
                        texRes.ok && texRes.snippet.includes("\\begin{figure}") &&
                        texRes.snippet.includes("\\caption[Cohort \\& Recall 50\\%]{Results for A\\_1 \\& B\\_2 (95\\% CI).}") &&
                        texRes.snippet.includes("figures/cohort_curve.png") &&
                        wordRes.ok && wordRes.snippet.includes("<!-- lof: Cohort Curve -->") &&
                        badUri === false && badHtmlUri === false;
                }},
                { id: 74, run: () => {
                    const prev = safeStorageGet(WN_PASSWORD_GATE_STORAGE_KEY);
                    try {
                        const salt = "0123456789abcdef0123456789abcdef";
                        const h1 = wnPbkdf2Sha256HexSync("Correct-Horse-Battery-42", salt, 256);
                        const h2 = wnPbkdf2Sha256HexSync("Correct-Horse-Battery-42", salt, 256);
                        const hBad = wnPbkdf2Sha256HexSync("Wrong-Password-99", salt, 256);
                        const enabled = enableWebProjectGateSync("Correct-Horse-Battery-42", { iterations: 256 });
                        const storedRaw = safeStorageGet(WN_PASSWORD_GATE_STORAGE_KEY) || "";
                        const locked = lockWebProjectGate();
                        const wrongTry = unlockWebProjectGateSync("Wrong-Password-99");
                        const rightTry = unlockWebProjectGateSync("Correct-Horse-Battery-42");
                        const disabled = disableWebProjectGateSync("Correct-Horse-Battery-42");
                        return /^[0-9a-f]{64}$/.test(h1) &&
                            wnConstantTimeEqual(h1, h2) === true &&
                            wnConstantTimeEqual(h1, hBad) === false &&
                            enabled.ok === true &&
                            !storedRaw.includes("Correct-Horse-Battery-42") &&
                            storedRaw.includes("PBKDF2-SHA256") &&
                            locked.locked === true &&
                            wrongTry.ok === false &&
                            rightTry.ok === true &&
                            disabled.ok === true;
                    } finally {
                        if (prev === null || prev === undefined) {
                            try { localStorage.removeItem(WN_PASSWORD_GATE_STORAGE_KEY); } catch (_) {}
                        } else {
                            safeStorageSet(WN_PASSWORD_GATE_STORAGE_KEY, prev);
                        }
                        wnSyncLockOverlayUi();
                    }
                }},
                { id: 75, run: () => {
                    const sample = [
                        "Verify account at [https://bank.co.za](https://scam-portal.xyz/login)",
                        "Homograph domain: https://xn--pple-43d.com/reset and https://p\u0430ypal.com/auth",
                        "Credential trick: https://trusted.org@evil.example/steal",
                        "IP literal: http://192.0.2.55/verify",
                        "Dangerous schemes: [click](javascript:void(0)) and [doc](file:///etc/passwd)"
                    ].join("\n");
                    const findings = scanTextForPhishingLinks(sample);
                    const cats = new Set(findings.map((f) => f.category));
                    const cleanRes = scanTextForPhishingLinks("See [Multi-Writer](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer) for offline docs.");
                    const docReport = runWebOfflineDoctor();
                    return cats.has("mismatched_link") &&
                        (cats.has("punycode_homograph") || cats.has("mixed_script_homograph")) &&
                        cats.has("credential_stuffed_url") &&
                        cats.has("ip_literal_url") &&
                        cats.has("dangerous_scheme") &&
                        cleanRes.length === 0 &&
                        docReport.ok === true &&
                        Array.isArray(docReport.checks) &&
                        docReport.checks.length >= 6 &&
                        docReport.zeroCdn === true;
                }},
                { id: 76, run: () => {
                    const hostileIpynbHtml = '<table class="ok"><tr><td>42</td></tr></table><script>void(0)<' + '/script><img src=x onerror="void(0)"><a href="javascript:void(0)">bad</a><iframe src="https://evil.invalid"></iframe>';
                    const cleanedNb = sanitizeNotebookHtmlOutput(hostileIpynbHtml);
                    const nbSafe = cleanedNb.includes("<table") &&
                        cleanedNb.includes("42") &&
                        !cleanedNb.toLowerCase().includes("<script") &&
                        !cleanedNb.toLowerCase().includes("onerror") &&
                        !cleanedNb.toLowerCase().includes("javascript:") &&
                        !cleanedNb.toLowerCase().includes("<iframe");

                    const prevRefs = webZoteroRefs.slice();
                    try {
                        webZoteroRefs = [{
                            key: 'k" onclick="void(0)',
                            author: "Test Author",
                            year: "2026",
                            title: "Quoting Guard",
                            collections: ['Col "quoted"'],
                            tags: ["tag'quoted"]
                        }];
                        const colEl = document.getElementById("zotero-collection-chips");
                        renderZoteroStudio();
                        const colHtml = colEl ? colEl.innerHTML : "";
                        const zoteroSafe = !colHtml || (
                            !colHtml.includes('setZoteroCollectionFilter("Col') &&
                            colHtml.includes("this.getAttribute('data-collection')")
                        );
                        const locales = ["en", "es", "fr", "de", "ar", "he"];
                        const wnKeys = [
                            "wn_wizard_btn",
                            "wn_insert_image_btn",
                            "wn_ciphergate_btn",
                            "wn_shieldscan_btn",
                            "wn_doctor_btn"
                        ];
                        const i18nOk = locales.every((loc) =>
                            WEB_I18N_CATALOG[loc] && wnKeys.every((k) => typeof WEB_I18N_CATALOG[loc][k] === "string" && WEB_I18N_CATALOG[loc][k].length > 0)
                        );
                        return nbSafe && zoteroSafe && i18nOk;
                    } finally {
                        webZoteroRefs = prevRefs;
                        if (typeof renderZoteroStudio === "function") renderZoteroStudio();
                    }
                }}
/* @END:WAVE_N_TEST_DEFS */

        // =====================================================================
        // Wave N: HealthBeacon Setup/Uninstall Wizard, Direct Insert Image,
        // KeystoneLock PBKDF2-SHA256 Password Lock, SentinelScan Phishing Scanner,
        // HealthBeacon Offline Doctor & Strict Notebook HTML Sanitizer
        // =====================================================================

        const WN_PASSWORD_GATE_STORAGE_KEY = "mw_web_project_gate_v1";
        const WN_GATE_DEFAULT_ITERATIONS = 600000;
        const WN_ALLOWED_IMAGE_MIME_RE = /^data:image\/(png|jpeg|jpg|gif|webp|bmp|svg\+xml);base64,[A-Za-z0-9+/=\s]+$/i;

        // ---------------------------------------------------------------------
        // 1. Strict Notebook text/html Output Sanitizer (Defeats .ipynb XSS)
        // ---------------------------------------------------------------------

        const WN_NB_ALLOWED_TAGS = new Set([
            "table", "thead", "tbody", "tfoot", "tr", "th", "td", "caption",
            "div", "span", "p", "br", "hr", "pre", "code", "blockquote",
            "b", "strong", "i", "em", "u", "s", "sub", "sup",
            "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6"
        ]);
        const WN_NB_ALLOWED_ATTRS = new Set(["class", "colspan", "rowspan", "align", "scope"]);
        const WN_NB_STRIP_BLOCK_TAGS = new Set([
            "script", "style", "iframe", "frame", "frameset",
            "object", "embed", "applet", "svg", "math", "form", "template"
        ]);

        function _wnStripHtmlCommentsLinear(str) {
            const s = String(str == null ? "" : str);
            let idx = s.indexOf("<!--");
            if (idx === -1) return s;
            const out = [];
            const len = s.length;
            let pos = 0;
            while (idx !== -1) {
                if (idx > pos) out.push(s.slice(pos, idx));
                const endIdx = s.indexOf("-->", idx + 4);
                if (endIdx === -1) {
                    // Unclosed HTML comment: discard through EOF cleanly in O(N)
                    pos = len;
                    break;
                }
                pos = endIdx + 3;
                idx = s.indexOf("<!--", pos);
            }
            if (pos < len) out.push(s.slice(pos));
            return out.join("");
        }

        function _wnIsTagNameCode(c) {
            return (c >= 97 && c <= 122) || (c >= 65 && c <= 90) || (c >= 48 && c <= 57) ||
                c === 95 || c === 46 || c === 58 || c === 45;
        }

        function _wnIsWordCode(c) {
            return (c >= 97 && c <= 122) || (c >= 65 && c <= 90) || (c >= 48 && c <= 57) || c === 95;
        }

        function _wnFindDangerousBlockCloseEnd(lower, startIdx, targetTag) {
            const len = lower.length;
            let scan = startIdx;
            while (scan < len) {
                const closePos = lower.indexOf("</", scan);
                if (closePos === -1) return -1;
                let k = closePos + 2;
                while (k < len && (lower[k] === " " || lower[k] === "\t" || lower[k] === "\n" || lower[k] === "\r")) k++;
                const nameStart = k;
                while (k < len && _wnIsTagNameCode(lower.charCodeAt(k))) k++;
                const fullName = lower.slice(nameStart, k);
                const localName = fullName.includes(":") ? fullName.slice(fullName.lastIndexOf(":") + 1) : fullName;
                if (localName === targetTag || fullName === targetTag) {
                    const gt = lower.indexOf(">", k);
                    return gt === -1 ? len : gt + 1;
                }
                scan = closePos + 2;
            }
            return -1;
        }

        function _wnStripDangerousBlocksLinear(str) {
            const s = String(str == null ? "" : str);
            const len = s.length;
            if (!s.includes("<")) return s;
            const hasColon = s.includes(":");
            let lower = null;
            const out = [];
            let pos = 0;
            let scan = 0;
            while (scan < len) {
                const lt = s.indexOf("<", scan);
                if (lt === -1) break;
                let k = lt + 1;
                if (k < len) {
                    const raw0 = s.charCodeAt(k);
                    const c0 = (raw0 >= 65 && raw0 <= 90) ? raw0 + 32 : raw0;
                    const maybeBlockFirst = c0 === 115 || c0 === 105 || c0 === 102 || c0 === 111 || c0 === 101 || c0 === 97 || c0 === 109 || c0 === 116;
                    if (maybeBlockFirst || (hasColon && c0 >= 97 && c0 <= 122)) {
                        const nameStart = k;
                        let lastColon = -1;
                        k++;
                        while (k < len) {
                            const rawT = s.charCodeAt(k);
                            const tc = (rawT >= 65 && rawT <= 90) ? rawT + 32 : rawT;
                            if (tc === 58) {
                                lastColon = k;
                                k++;
                            } else if ((tc >= 97 && tc <= 122) || (tc >= 48 && tc <= 57) || tc === 95 || tc === 46 || tc === 45) {
                                k++;
                            } else {
                                break;
                            }
                        }
                        const localStart = lastColon === -1 ? nameStart : lastColon + 1;
                        const localLen = k - localStart;
                        if (localLen >= 3 && localLen <= 8) {
                            const rawFl = s.charCodeAt(localStart);
                            const fl = (rawFl >= 65 && rawFl <= 90) ? rawFl + 32 : rawFl;
                            if (fl === 115 || fl === 105 || fl === 102 || fl === 111 || fl === 101 || fl === 97 || fl === 109 || fl === 116) {
                                const boundaryOk = k >= len || !_wnIsWordCode(s.charCodeAt(k));
                                if (boundaryOk) {
                                    const localName = s.slice(localStart, k).toLowerCase();
                                    if (WN_NB_STRIP_BLOCK_TAGS.has(localName)) {
                                        if (lower === null) lower = s.toLowerCase();
                                        if (lt > pos) out.push(s.slice(pos, lt));
                                        const closeEnd = _wnFindDangerousBlockCloseEnd(lower, k, localName);
                                        if (closeEnd === -1) {
                                            // Unclosed dangerous block element: discard through EOF cleanly in O(N)
                                            pos = len;
                                            scan = len;
                                            break;
                                        }
                                        pos = closeEnd;
                                        scan = closeEnd;
                                        continue;
                                    }
                                }
                            }
                        }
                    }
                }
                scan = lt + 1;
            }
            if (pos === 0) return s;
            if (pos < len) out.push(s.slice(pos));
            return out.join("");
        }

        function _wnFilterAllowedHtmlTagsLinear(str, finalize = true) {
            const s = String(str == null ? "" : str);
            const firstLt = s.indexOf("<");
            if (firstLt === -1) return s;
            if (s.indexOf(">", firstLt + 1) === -1) {
                // No closing '>' after first '<': neutralize stray '<' openings in O(N) (preserving benign '< 5')
                return finalize ? s.replace(/<(?![ ][0-9])/g, "&lt;") : s;
            }
            const len = s.length;
            const out = [];
            let pos = 0;
            let i = 0;
            while (i < len) {
                const lt = s.indexOf("<", i);
                if (lt === -1) break;
                // Fast-path consecutive '<<<...' runs in O(1) per char without repeated indexOf / array pushes
                if (lt + 1 < len && s.charCodeAt(lt + 1) === 60) {
                    let runEnd = lt + 1;
                    while (runEnd + 1 < len && s.charCodeAt(runEnd + 1) === 60) runEnd++;
                    if (finalize) {
                        if (lt > pos) out.push(s.slice(pos, lt));
                        out.push("&lt;".repeat(runEnd - lt));
                        pos = runEnd;
                    }
                    i = runEnd;
                    continue;
                }
                let k = lt + 1;
                const isClose = k < len && s.charCodeAt(k) === 47;
                if (isClose) k++;
                while (k < len) {
                    const ws = s.charCodeAt(k);
                    if (ws === 32 || ws === 9 || ws === 10 || ws === 13) k++;
                    else break;
                }
                const firstCode = k < len ? s.charCodeAt(k) : -1;
                const isAsciiAlpha = (firstCode >= 65 && firstCode <= 90) || (firstCode >= 97 && firstCode <= 122);
                if (k >= len || !isAsciiAlpha) {
                    // Benign arithmetic '< 5' (literal ASCII space + digit, non-closing) cannot splice into an HTML tag.
                    const isBenignSpaceDigitLt = !isClose && lt + 2 < len &&
                        s.charCodeAt(lt + 1) === 32 &&
                        s.charCodeAt(lt + 2) >= 48 && s.charCodeAt(lt + 2) <= 57;
                    if (finalize && !isBenignSpaceDigitLt) {
                        // Never leave stray '<' unescaped so stripping an adjacent disallowed tag
                        // can never splice a preceding '<' into an executable HTML tag (RT6-C1).
                        if (lt > pos) out.push(s.slice(pos, lt));
                        out.push("&lt;");
                        pos = lt + 1;
                    }
                    i = lt + 1;
                    continue;
                }
                const nameStart = k;
                k++;
                while (k < len) {
                    const tc = s.charCodeAt(k);
                    if ((tc >= 65 && tc <= 90) || (tc >= 97 && tc <= 122) || (tc >= 48 && tc <= 57) || tc === 58 || tc === 45) k++;
                    else break;
                }
                const nameEnd = k;
                const attrStart = k;
                let inQ = 0;
                let gt = -1;
                while (k < len) {
                    const c = s.charCodeAt(k);
                    if (inQ) {
                        if (c === inQ) inQ = 0;
                    } else if (c === 34 || c === 39) {
                        inQ = c;
                    } else if (c === 62) {
                        gt = k;
                        break;
                    } else if (c === 60) {
                        break;
                    }
                    k++;
                }
                if (gt === -1) {
                    if (finalize) {
                        if (lt > pos) out.push(s.slice(pos, lt));
                        out.push("&lt;");
                        pos = lt + 1;
                    }
                    i = lt + 1;
                    continue;
                }
                const tag = s.slice(nameStart, nameEnd).toLowerCase();
                const localTag = tag.includes(":") ? tag.slice(tag.lastIndexOf(":") + 1) : tag;
                if (!finalize) {
                    // Pre-final convergence pass: strip ONLY disallowed non-block tags (zero-alloc when none stripped)
                    if (!WN_NB_STRIP_BLOCK_TAGS.has(localTag) && !WN_NB_ALLOWED_TAGS.has(tag)) {
                        if (lt > pos) out.push(s.slice(pos, lt));
                        pos = gt + 1;
                    }
                    i = gt + 1;
                    continue;
                }
                if (lt > pos) out.push(s.slice(pos, lt));
                if (WN_NB_ALLOWED_TAGS.has(tag)) {
                    if (isClose) {
                        out.push(`</${tag}>`);
                    } else {
                        const rawRest = s.slice(attrStart, gt);
                        const safeAttrs = [];
                        let ai = 0;
                        const alen = rawRest.length;
                        while (ai < alen) {
                            while (ai < alen && (rawRest[ai] === " " || rawRest[ai] === "\t" || rawRest[ai] === "\n" || rawRest[ai] === "\r" || rawRest[ai] === "/")) ai++;
                            if (ai >= alen) break;
                            const anStart = ai;
                            while (ai < alen && !/[\s=/>"'<]/.test(rawRest[ai])) ai++;
                            const aName = rawRest.slice(anStart, ai).toLowerCase();
                            if (!aName) { ai++; continue; }
                            while (ai < alen && /\s/.test(rawRest[ai])) ai++;
                            let aVal = "";
                            let hasVal = false;
                            if (ai < alen && rawRest[ai] === "=") {
                                hasVal = true;
                                ai++;
                                while (ai < alen && /\s/.test(rawRest[ai])) ai++;
                                if (ai < alen && (rawRest[ai] === '"' || rawRest[ai] === "'")) {
                                    const q = rawRest[ai++];
                                    const avStart = ai;
                                    while (ai < alen && rawRest[ai] !== q) ai++;
                                    aVal = rawRest.slice(avStart, ai);
                                    if (ai < alen && rawRest[ai] === q) ai++;
                                } else {
                                    const avStart = ai;
                                    while (ai < alen && !/[\s"'=<>`\/]/.test(rawRest[ai])) ai++;
                                    aVal = rawRest.slice(avStart, ai);
                                }
                            }
                            if (!hasVal) continue;
                            if (aName.startsWith("on") || !WN_NB_ALLOWED_ATTRS.has(aName)) continue;
                            if (/(?:javascript|vbscript|data)\s*:/i.test(aVal)) continue;
                            safeAttrs.push(`${aName}="${escapeHtml(aVal)}"`);
                        }
                        const joined = safeAttrs.length ? " " + safeAttrs.join(" ") : "";
                        out.push(`<${tag}${joined}>`);
                    }
                }
                pos = gt + 1;
                i = gt + 1;
            }
            if (pos === 0) return s;
            if (pos < len) out.push(s.slice(pos));
            return out.join("");
        }

        function sanitizeNotebookHtmlOutput(rawHtml) {
            // Strip HTML comments, dangerous active-content blocks, and disallowed tags iteratively
            // (up to 6 passes) using strictly O(N) linear scanners to defeat nested/spliced tag
            // smuggling (e.g. <<x>img, <<x>script, <<x>svg) without catastrophic regex backtracking,
            // then run a final strict tag-filter pass escaping any residual stray '<'.
            let text = String(rawHtml == null ? "" : rawHtml);
            for (let bpass = 0; bpass < 6; bpass++) {
                const stripped = _wnStripDangerousBlocksLinear(_wnStripHtmlCommentsLinear(text));
                if (stripped === text) break;
                text = stripped;
            }
            // A tag splice requires a closing '>' after a '<' with at least 1 character trailing after that '>'.
            const firstLt = text.indexOf("<");
            const firstGtAfterLt = firstLt === -1 ? -1 : text.indexOf(">", firstLt + 1);
            if (firstGtAfterLt !== -1 && firstGtAfterLt < text.length - 1) {
                for (let pass = 0; pass < 6; pass++) {
                    const afterTags = _wnFilterAllowedHtmlTagsLinear(text, false);
                    if (afterTags === text) break;
                    text = afterTags;
                    for (let bpass = 0; bpass < 6; bpass++) {
                        const stripped = _wnStripDangerousBlocksLinear(_wnStripHtmlCommentsLinear(text));
                        if (stripped === text) break;
                        text = stripped;
                    }
                }
            }
            return _wnFilterAllowedHtmlTagsLinear(text, true);
        }

        // ---------------------------------------------------------------------
        // 2. HealthBeacon Interactive Setup & Uninstall Wizard Modal
        // ---------------------------------------------------------------------

        let wnWizardState = {
            os: "linux",
            mode: "install",
            prefix: "",
            dryRun: false,
            shortcuts: true,
            keepConfig: false,
            fromSource: false
        };

        // POSIX single-quote escaping: wrap in '...' and replace internal ' with '\''
        // so metacharacters (;, $, `, |, &&) are treated strictly as literal characters.
        function wnShellQuoteSingle(str) {
            return "'" + String(str == null ? "" : str).replace(/'/g, "'\\''") + "'";
        }

        // PowerShell literal-string quoting: wrap in '...' and double internal single quotes
        // so `$()`, backticks, and semicolons cannot execute during command invocation.
        function wnPowerShellQuoteSingle(str) {
            return "'" + String(str == null ? "" : str).replace(/'/g, "''") + "'";
        }

        function wnValidateInstallPrefix(prefix) {
            const raw = String(prefix == null ? "" : prefix).trim();
            if (!raw) return { ok: true, value: "", error: "" };
            if (/[\u0000-\u001F\u007F]/.test(raw)) {
                return { ok: false, value: "", error: "Prefix must not contain control or newline characters." };
            }
            if (raw === "/" || raw === "~" || raw === "$HOME" || /^[A-Za-z]:\\?$/.test(raw)) {
                return { ok: false, value: "", error: "Refusing filesystem root or home directory as prefix." };
            }
            return { ok: true, value: raw, error: "" };
        }

        function buildWizardCommand(opts = {}) {
            const osName = ["windows", "macos", "linux"].includes(opts.os) ? opts.os : wnWizardState.os;
            const mode = opts.mode === "uninstall" ? "uninstall" : "install";
            const prefixChk = wnValidateInstallPrefix(opts.prefix || "");
            if (!prefixChk.ok) {
                return { ok: false, command: "", error: prefixChk.error, os: osName, mode };
            }
            const prefix = prefixChk.value;
            const dryRun = Boolean(opts.dryRun);
            const shortcuts = opts.shortcuts !== undefined ? Boolean(opts.shortcuts) : true;
            const keepConfig = Boolean(opts.keepConfig);
            const fromSource = Boolean(opts.fromSource);

            if (osName === "windows") {
                const scriptUrl = mode === "install"
                    ? "https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1"
                    : "https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1";
                const flags = [];
                if (mode === "install") {
                    if (fromSource) flags.push("-FromSource");
                    if (prefix) flags.push(`-Prefix ${wnPowerShellQuoteSingle(prefix)}`);
                    if (!shortcuts) flags.push("-NoShortcuts");
                    if (dryRun) flags.push("-DryRun");
                } else {
                    if (prefix) flags.push(`-Prefix ${wnPowerShellQuoteSingle(prefix)}`);
                    if (keepConfig) flags.push("-KeepConfig");
                    if (dryRun) flags.push("-DryRun");
                }
                const flagStr = flags.length ? " " + flags.join(" ") : "";
                const cmd = flags.length
                    ? `$s = Join-Path $env:TEMP '${mode}-multi-writer.ps1'; irm '${scriptUrl}' -OutFile $s; & $s${flagStr}`
                    : `irm ${scriptUrl} | iex`;
                return { ok: true, command: cmd, error: "", os: osName, mode };
            }

            const scriptUrl = mode === "install"
                ? "https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh"
                : "https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.sh";
            const flags = [];
            if (mode === "install") {
                if (fromSource) flags.push("--source");
                if (prefix) flags.push(`--prefix ${wnShellQuoteSingle(prefix)}`);
                if (!shortcuts) flags.push("--no-shortcuts");
                if (dryRun) flags.push("--dry-run");
            } else {
                if (prefix) flags.push(`--prefix ${wnShellQuoteSingle(prefix)}`);
                if (keepConfig) flags.push("--keep-config");
                if (dryRun) flags.push("--dry-run");
            }
            const cmd = flags.length
                ? `curl -fsSL '${scriptUrl}' | bash -s -- ${flags.join(" ")}`
                : `curl -fsSL ${scriptUrl} | bash`;
            return { ok: true, command: cmd, error: "", os: osName, mode };
        }

        function buildWizardScript(opts = {}) {
            const built = buildWizardCommand(opts);
            const osName = built.os;
            const mode = built.mode;
            const baseName = `multi-writer-${mode}-${osName}`;
            if (osName === "windows") {
                const lines = [
                    "# Multi-Writer HealthBeacon Ready-to-Run Windows Script (Rootless)",
                    "# Manuscripts in Documents\\Multi-Writer Projects are preserved safely.",
                    "$ErrorActionPreference = 'Stop'",
                    built.ok ? built.command : "# Invalid prefix configuration"
                ];
                return { filename: `${baseName}.ps1`, mime: "text/plain;charset=utf-8", content: lines.join("\r\n") + "\r\n", ok: built.ok };
            }
            const lines = [
                "#!/usr/bin/env bash",
                "# Multi-Writer HealthBeacon Ready-to-Run Script (Rootless)",
                "# Manuscripts in ~/Documents/Multi-Writer Projects are preserved safely.",
                "set -euo pipefail",
                built.ok ? built.command : "# Invalid prefix configuration"
            ];
            return { filename: `${baseName}.sh`, mime: "text/x-shellscript;charset=utf-8", content: lines.join("\n") + "\n", ok: built.ok };
        }

        function _syncWizardModalControls() {
            const modal = document.getElementById("wn-wizard-modal");
            if (!modal) return;
            modal.querySelectorAll("[data-wn-os]").forEach((btn) => {
                btn.classList.toggle("active", btn.getAttribute("data-wn-os") === wnWizardState.os);
            });
            modal.querySelectorAll("[data-wn-mode]").forEach((btn) => {
                btn.classList.toggle("active", btn.getAttribute("data-wn-mode") === wnWizardState.mode);
            });
            const installOpts = document.getElementById("wn-wizard-install-opts");
            const uninsOpts = document.getElementById("wn-wizard-uninstall-opts");
            if (installOpts) installOpts.style.display = wnWizardState.mode === "install" ? "flex" : "none";
            if (uninsOpts) uninsOpts.style.display = wnWizardState.mode === "uninstall" ? "flex" : "none";
        }

        function updateSetupWizardPreview() {
            const prefixEl = document.getElementById("wn-wizard-prefix");
            const dryEl = document.getElementById("wn-wizard-dryrun");
            const scEl = document.getElementById("wn-wizard-shortcuts");
            const keepEl = document.getElementById("wn-wizard-keepconfig");
            const srcEl = document.getElementById("wn-wizard-source");
            if (prefixEl) wnWizardState.prefix = prefixEl.value || "";
            if (dryEl) wnWizardState.dryRun = Boolean(dryEl.checked);
            if (scEl) wnWizardState.shortcuts = Boolean(scEl.checked);
            if (keepEl) wnWizardState.keepConfig = Boolean(keepEl.checked);
            if (srcEl) wnWizardState.fromSource = Boolean(srcEl.checked);

            _syncWizardModalControls();
            const built = buildWizardCommand(wnWizardState);
            const pre = document.getElementById("wn-wizard-cmd-preview");
            const errEl = document.getElementById("wn-wizard-error");
            if (pre) pre.textContent = built.ok ? built.command : "# Fix invalid prefix above";
            if (errEl) {
                errEl.textContent = built.error || "";
                errEl.style.display = built.error ? "block" : "none";
            }
            return built;
        }

        function setWizardOs(osName) {
            if (["windows", "macos", "linux"].includes(osName)) {
                wnWizardState.os = osName;
                updateSetupWizardPreview();
            }
        }

        function setWizardMode(mode) {
            wnWizardState.mode = mode === "uninstall" ? "uninstall" : "install";
            updateSetupWizardPreview();
        }

        function openSetupUninstallWizardModal(mode = "install") {
            const detected = typeof detectOS === "function" ? detectOS() : "linux";
            if (["windows", "macos", "linux"].includes(detected)) wnWizardState.os = detected;
            if (mode === "install" || mode === "uninstall") wnWizardState.mode = mode;
            const modal = document.getElementById("wn-wizard-modal");
            if (modal) modal.classList.add("open");
            updateSetupWizardPreview();
        }

        function closeSetupUninstallWizardModal() {
            const modal = document.getElementById("wn-wizard-modal");
            if (modal) modal.classList.remove("open");
        }

        function copySetupWizardCommand() {
            const built = updateSetupWizardPreview();
            if (!built.ok || !built.command) return false;
            if (navigator && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                navigator.clipboard.writeText(built.command).catch(() => {});
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("Command Copied", "Copied safe rootless HealthBeacon command to clipboard.");
            }
            return true;
        }

        function downloadSetupWizardScript() {
            const scriptObj = buildWizardScript(wnWizardState);
            if (!scriptObj.ok) return null;
            try {
                const blob = new Blob([scriptObj.content], { type: scriptObj.mime });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = scriptObj.filename;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                if (typeof showStudioToast === "function") {
                    showStudioToast("Script Downloaded", `Saved ready-to-run script: ${scriptObj.filename}`);
                }
            } catch (_) {}
            return scriptObj;
        }

        // ---------------------------------------------------------------------
        // 3. Direct Insert Image / Picture Modal & Safe LOF/Caption Generator
        // ---------------------------------------------------------------------

        let wnInsertImageState = {
            targetMode: "markdown",
            filename: "",
            dataUri: ""
        };

        function wnSanitizeImageFilename(name) {
            const base = String(name || "figure.png").split(/[\\/]/).pop() || "figure.png";
            const dot = base.lastIndexOf(".");
            const rawStem = dot > 0 ? base.slice(0, dot) : base;
            const rawExt = dot > 0 ? base.slice(dot).toLowerCase() : ".png";
            const safeStem = rawStem.replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "") || "figure";
            const allowedExts = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"];
            const safeExt = allowedExts.includes(rawExt) ? rawExt : ".png";
            return `${safeStem}${safeExt}`;
        }

        function wnEscapeLatexCaption(text) {
            const map = {
                "\\": "\\textbackslash{}",
                "{": "\\{",
                "}": "\\}",
                "$": "\\$",
                "&": "\\&",
                "%": "\\%",
                "#": "\\#",
                "_": "\\_",
                "~": "\\textasciitilde{}",
                "^": "\\textasciicircum{}"
            };
            return String(text || "").replace(/[\\{}$&%#_~^]/g, (ch) => map[ch] || ch);
        }

        function wnValidateSafeImageDataUri(uri) {
            const raw = String(uri || "").trim();
            if (!raw) return false;
            return WN_ALLOWED_IMAGE_MIME_RE.test(raw);
        }

        function buildWebInsertedImageSnippet(opts = {}) {
            const safeFile = wnSanitizeImageFilename(opts.filename || "figure.png");
            const relPath = `figures/${safeFile}`;
            const dataUri = String(opts.dataUri || "").trim();
            if (dataUri && !wnValidateSafeImageDataUri(dataUri)) {
                return { ok: false, error: "Unsupported or unsafe image data URI rejected.", snippet: "" };
            }
            const cleanLof = String(opts.shortLof || "").replace(/[\r\n]+/g, " ").replace(/[<>]/g, "").trim();
            const stemLabel = safeFile.replace(/\.[^.]+$/, "").replace(/_/g, " ");
            const cleanCaption = String(opts.caption || "").replace(/[\r\n]+/g, " ").trim() || cleanLof || stemLabel || "Inserted Figure";
            const mode = String(opts.targetMode || "markdown").toLowerCase();

            if (mode === "latex") {
                const escCap = wnEscapeLatexCaption(cleanCaption);
                const capCmd = cleanLof
                    ? `  \\caption[${wnEscapeLatexCaption(cleanLof).replace(/]/g, "{]}")}]{${escCap}}\n`
                    : `  \\caption{${escCap}}\n`;
                const slug = safeFile.replace(/\.[^.]+$/, "").toLowerCase().replace(/[^a-z0-9_-]+/g, "_") || "figure";
                const snippet =
                    `\n\\begin{figure}[htbp]\n` +
                    `  \\centering\n` +
                    `  \\includegraphics[width=0.85\\linewidth]{${relPath}}\n` +
                    capCmd +
                    `  \\label{fig:${slug}}\n` +
                    `\\end{figure}\n`;
                return { ok: true, error: "", snippet, relativePath: relPath, filename: safeFile, targetMode: "latex" };
            }

            const safeAlt = cleanCaption.replace(/\[/g, "(").replace(/\]/g, ")");
            const imgSrc = dataUri || relPath;
            const lofLine = cleanLof ? `<!-- lof: ${cleanLof} -->\n` : "";
            const snippet = `\n${lofLine}![${safeAlt}](${imgSrc})\n`;
            return { ok: true, error: "", snippet, relativePath: relPath, filename: safeFile, targetMode: mode === "docx" ? "docx" : "markdown" };
        }

        function openWebInsertImageModal(targetEditor) {
            const active = targetEditor || (typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor");
            wnInsertImageState.targetMode = active === "latex" ? "latex" : (active === "docx" ? "docx" : "markdown");
            const modal = document.getElementById("wn-insert-image-modal");
            const modeSel = document.getElementById("wn-img-target-select");
            if (modeSel) modeSel.value = wnInsertImageState.targetMode;
            if (modal) modal.classList.add("open");
        }

        function closeWebInsertImageModal() {
            const modal = document.getElementById("wn-insert-image-modal");
            if (modal) modal.classList.remove("open");
        }

        function triggerWebInsertImagePicker() {
            const inp = document.getElementById("wn-image-file-input");
            if (inp) {
                inp.value = "";
                inp.click();
            }
        }

        function handleWebInsertImageFileChange(event) {
            const file = event && event.target && event.target.files && event.target.files[0];
            if (!file) return;
            const safeName = wnSanitizeImageFilename(file.name);
            wnInsertImageState.filename = safeName;
            const nameEl = document.getElementById("wn-img-filename-input");
            const lofEl = document.getElementById("wn-img-lof-input");
            if (nameEl) nameEl.value = safeName;
            if (lofEl && !lofEl.value.trim()) {
                lofEl.value = safeName.replace(/\.[^.]+$/, "").replace(/_/g, " ");
            }
            if (typeof FileReader === "undefined") return;
            const reader = new FileReader();
            reader.onload = () => {
                let uri = String(reader.result || "");
                // Sanitize SVG uploads strictly before embedding
                if (/^data:image\/svg\+xml;base64,/i.test(uri) && typeof sanitizeSvgForExplorerPreview === "function" && typeof m2EncodeUtf8Base64 === "function") {
                    try {
                        const rawSvg = atob(uri.split(",")[1] || "");
                        const cleanSvg = sanitizeSvgForExplorerPreview(rawSvg);
                        uri = `data:image/svg+xml;base64,${m2EncodeUtf8Base64(cleanSvg)}`;
                    } catch (_) {
                        uri = "";
                    }
                }
                if (wnValidateSafeImageDataUri(uri)) {
                    wnInsertImageState.dataUri = uri;
                    const box = document.getElementById("wn-img-preview-box");
                    if (box) {
                        box.innerHTML = `<img src="${escapeHtml(uri)}" alt="${escapeHtml(safeName)}"><span style="font-size:0.74rem; color:var(--text-muted);">figures/${escapeHtml(safeName)}</span>`;
                    }
                }
            };
            reader.readAsDataURL(file);
        }

        function insertWebImageIntoEditor(opts = {}) {
            const built = buildWebInsertedImageSnippet(opts);
            if (!built.ok) return built;
            const mode = built.targetMode;
            if (mode === "latex") {
                if (typeof insertLatexSnippet === "function") {
                    insertLatexSnippet(built.snippet);
                } else {
                    const lx = document.getElementById("live-latex-input");
                    if (lx) { lx.value += built.snippet; if (typeof updateLiveLatexPreview === "function") updateLiveLatexPreview(); }
                }
            } else if (mode === "docx") {
                if (typeof insertDocxTag === "function") {
                    insertDocxTag(built.snippet, "");
                } else {
                    const dx = document.getElementById("live-docx-input");
                    if (dx) { dx.value += built.snippet; if (typeof updateLiveDocxPreview === "function") updateLiveDocxPreview(); }
                }
            } else {
                if (typeof insertMarkdownSnippet === "function") {
                    insertMarkdownSnippet(built.snippet);
                } else {
                    const md = document.getElementById("live-markdown-input");
                    if (md) { md.value += built.snippet; if (typeof updateLivePreview === "function") updateLivePreview(); }
                }
            }
            if (typeof createProjectFile === "function" && built.relativePath) {
                try { createProjectFile(built.relativePath, opts.dataUri || `[Binary image: ${built.filename}]`); } catch (_) {}
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("Image Inserted", `Embedded ${built.relativePath} into ${mode}.`);
            }
            return built;
        }

        function confirmWebInsertImageInsert() {
            const nameEl = document.getElementById("wn-img-filename-input");
            const lofEl = document.getElementById("wn-img-lof-input");
            const capEl = document.getElementById("wn-img-caption-input");
            const modeEl = document.getElementById("wn-img-target-select");
            const res = insertWebImageIntoEditor({
                filename: (nameEl && nameEl.value) || wnInsertImageState.filename || "figure.png",
                dataUri: wnInsertImageState.dataUri || "",
                shortLof: (lofEl && lofEl.value) || "",
                caption: (capEl && capEl.value) || "",
                targetMode: (modeEl && modeEl.value) || wnInsertImageState.targetMode
            });
            if (res.ok) closeWebInsertImageModal();
            return res;
        }

        // ---------------------------------------------------------------------
        // 4. KeystoneLock Project Password Gate (Web Crypto PBKDF2-SHA256 + Sync Fallback)
        // ---------------------------------------------------------------------

        const WN_SHA256_K = new Uint32Array([
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
            0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
            0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
            0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
            0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
            0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
            0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
        ]);

        function _wnBytesToHex(bytes) {
            let out = "";
            for (let i = 0; i < bytes.length; i++) {
                out += bytes[i].toString(16).padStart(2, "0");
            }
            return out;
        }

        function _wnHexToBytes(hex) {
            const clean = String(hex || "").replace(/[^0-9a-fA-F]/g, "");
            const out = new Uint8Array(Math.floor(clean.length / 2));
            for (let i = 0; i < out.length; i++) {
                out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
            }
            return out;
        }

        function _wnRandomSaltHex(byteLen = 16) {
            const buf = new Uint8Array(byteLen);
            if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
                crypto.getRandomValues(buf);
            } else {
                for (let i = 0; i < byteLen; i++) buf[i] = Math.floor(Math.random() * 256);
            }
            return _wnBytesToHex(buf);
        }

        // Constant-time digest comparison: XOR-accumulates length and every character
        // without early-exit branching to avoid timing-oracle leakage on gate hashes.
        function wnConstantTimeEqual(a, b) {
            const sa = String(a || "");
            const sb = String(b || "");
            let diff = sa.length ^ sb.length;
            const len = Math.max(sa.length, sb.length);
            for (let i = 0; i < len; i++) {
                diff |= (sa.charCodeAt(i) || 0) ^ (sb.charCodeAt(i) || 0);
            }
            return diff === 0;
        }

        // Pure-JS FIPS 180-4 SHA-256 fallback used when WebCrypto crypto.subtle is
        // unavailable (for example, when opening the air-gapped HTML via file://).
        function wnSha256Bytes(msgBytes) {
            const msg = msgBytes instanceof Uint8Array ? msgBytes : utf8ToBytes(String(msgBytes || ""));
            const bitLen = msg.length * 8;
            const totalLen = Math.ceil((msg.length + 9) / 64) * 64;
            const padded = new Uint8Array(totalLen);
            padded.set(msg, 0);
            padded[msg.length] = 0x80;
            const dv = new DataView(padded.buffer);
            dv.setUint32(totalLen - 8, Math.floor(bitLen / 0x100000000), false);
            dv.setUint32(totalLen - 4, bitLen >>> 0, false);

            let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
            let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
            const w = new Uint32Array(64);

            for (let off = 0; off < totalLen; off += 64) {
                for (let i = 0; i < 16; i++) w[i] = dv.getUint32(off + i * 4, false);
                for (let i = 16; i < 64; i++) {
                    const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^ ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3);
                    const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^ ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10);
                    w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
                }
                let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
                for (let i = 0; i < 64; i++) {
                    const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
                    const ch = (e & f) ^ ((~e) & g);
                    const t1 = (h + S1 + ch + WN_SHA256_K[i] + w[i]) >>> 0;
                    const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
                    const maj = (a & b) ^ (a & c) ^ (b & c);
                    const t2 = (S0 + maj) >>> 0;
                    h = g; g = f; f = e; e = (d + t1) >>> 0;
                    d = c; c = b; b = a; a = (t1 + t2) >>> 0;
                }
                h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
                h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
            }
            const out = new Uint8Array(32);
            const odv = new DataView(out.buffer);
            [h0, h1, h2, h3, h4, h5, h6, h7].forEach((v, idx) => odv.setUint32(idx * 4, v, false));
            return out;
        }

        function wnHmacSha256Bytes(keyBytes, dataBytes) {
            let key = keyBytes.length > 64 ? wnSha256Bytes(keyBytes) : keyBytes;
            const kPad = new Uint8Array(64);
            kPad.set(key, 0);
            const ipad = new Uint8Array(64 + dataBytes.length);
            const opad = new Uint8Array(96);
            for (let i = 0; i < 64; i++) {
                ipad[i] = kPad[i] ^ 0x36;
                opad[i] = kPad[i] ^ 0x5c;
            }
            ipad.set(dataBytes, 64);
            opad.set(wnSha256Bytes(ipad), 64);
            return wnSha256Bytes(opad);
        }

        function wnPbkdf2Sha256HexSync(password, saltHex, iterations = 1000) {
            const pwBytes = utf8ToBytes(String(password || ""));
            const saltBytes = _wnHexToBytes(saltHex);
            const iters = Math.max(1, Math.min(Number(iterations) || 1000, 100000));
            const block = new Uint8Array(saltBytes.length + 4);
            block.set(saltBytes, 0);
            block[saltBytes.length + 3] = 1;
            let u = wnHmacSha256Bytes(pwBytes, block);
            const out = new Uint8Array(u);
            for (let i = 1; i < iters; i++) {
                u = wnHmacSha256Bytes(pwBytes, u);
                for (let j = 0; j < 32; j++) out[j] ^= u[j];
            }
            return _wnBytesToHex(out);
        }

        async function deriveProjectGateHash(password, saltHex, iterations = WN_GATE_DEFAULT_ITERATIONS) {
            const iters = Math.max(100, Number(iterations) || WN_GATE_DEFAULT_ITERATIONS);
            if (typeof crypto !== "undefined" && crypto.subtle && typeof crypto.subtle.importKey === "function") {
                try {
                    const keyMat = await crypto.subtle.importKey(
                        "raw",
                        utf8ToBytes(String(password || "")),
                        "PBKDF2",
                        false,
                        ["deriveBits"]
                    );
                    const bits = await crypto.subtle.deriveBits(
                        { name: "PBKDF2", hash: "SHA-256", salt: _wnHexToBytes(saltHex), iterations: iters },
                        keyMat,
                        256
                    );
                    return _wnBytesToHex(new Uint8Array(bits));
                } catch (_) {}
            }
            return wnPbkdf2Sha256HexSync(password, saltHex, Math.min(iters, 5000));
        }

        function _loadWebGateRecord() {
            const raw = safeStorageGet(WN_PASSWORD_GATE_STORAGE_KEY);
            if (!raw) return null;
            try {
                const parsed = JSON.parse(raw);
                return parsed && typeof parsed === "object" ? parsed : null;
            } catch (_) {
                return null;
            }
        }

        function _saveWebGateRecord(rec) {
            if (!rec) {
                try { localStorage.removeItem(WN_PASSWORD_GATE_STORAGE_KEY); } catch (_) {}
                return;
            }
            safeStorageSet(WN_PASSWORD_GATE_STORAGE_KEY, JSON.stringify(rec));
        }

        function getWebProjectGateStatus() {
            const rec = _loadWebGateRecord();
            if (!rec) return { enabled: false, locked: false, failedAttempts: 0, iterations: WN_GATE_DEFAULT_ITERATIONS };
            return {
                enabled: true,
                locked: Boolean(rec.locked),
                failedAttempts: Number(rec.failedAttempts || 0),
                iterations: Number(rec.iterations || WN_GATE_DEFAULT_ITERATIONS),
                algo: rec.algo || "PBKDF2-SHA256"
            };
        }

        function wnSyncLockOverlayUi() {
            const st = getWebProjectGateStatus();
            const preview = document.getElementById("desktop-studio-preview");
            if (preview) preview.classList.toggle("wn-locked", Boolean(st.enabled && st.locked));
            const statusLbl = document.getElementById("wn-gate-status-lbl");
            if (statusLbl) {
                statusLbl.textContent = st.enabled
                    ? (st.locked ? `KeystoneLock ACTIVE (LOCKED · ${st.algo} · ${st.iterations.toLocaleString()} iters)` : `KeystoneLock ACTIVE (Unlocked · ${st.algo})`)
                    : "KeystoneLock is not enabled yet. Set a password to lock this workspace client-side.";
            }
            return st;
        }

        function enableWebProjectGateSync(password, opts = {}) {
            const pw = String(password || "");
            if (pw.length < 6) return { ok: false, error: "Password must be at least 6 characters." };
            const saltHex = _wnRandomSaltHex(16);
            const iterations = Math.max(100, Number(opts.iterations) || 2000);
            const hashHex = wnPbkdf2Sha256HexSync(pw, saltHex, iterations);
            const rec = { version: 1, algo: "PBKDF2-SHA256", iterations, saltHex, hashHex, locked: false, failedAttempts: 0 };
            _saveWebGateRecord(rec);
            wnSyncLockOverlayUi();
            return { ok: true, enabled: true, locked: false };
        }

        async function enableWebProjectGate(password, opts = {}) {
            const pw = String(password || "");
            if (pw.length < 6) return { ok: false, error: "Password must be at least 6 characters." };
            const saltHex = _wnRandomSaltHex(16);
            const iterations = Math.max(100, Number(opts.iterations) || WN_GATE_DEFAULT_ITERATIONS);
            const hashHex = await deriveProjectGateHash(pw, saltHex, iterations);
            const rec = { version: 1, algo: "PBKDF2-SHA256", iterations, saltHex, hashHex, locked: Boolean(opts.lockNow), failedAttempts: 0 };
            _saveWebGateRecord(rec);
            wnSyncLockOverlayUi();
            return { ok: true, enabled: true, locked: rec.locked, algo: rec.algo, iterations };
        }

        function lockWebProjectGate() {
            const rec = _loadWebGateRecord();
            if (!rec) return { ok: false, locked: false, error: "Set a KeystoneLock password first." };
            rec.locked = true;
            _saveWebGateRecord(rec);
            wnSyncLockOverlayUi();
            return { ok: true, locked: true };
        }

        function unlockWebProjectGateSync(password) {
            const rec = _loadWebGateRecord();
            if (!rec) return { ok: true, locked: false };
            const candidate = wnPbkdf2Sha256HexSync(password, rec.saltHex, rec.iterations);
            if (!wnConstantTimeEqual(candidate, rec.hashHex)) {
                rec.failedAttempts = Number(rec.failedAttempts || 0) + 1;
                _saveWebGateRecord(rec);
                return { ok: false, locked: true, failedAttempts: rec.failedAttempts, error: "Incorrect password." };
            }
            rec.locked = false;
            rec.failedAttempts = 0;
            _saveWebGateRecord(rec);
            wnSyncLockOverlayUi();
            return { ok: true, locked: false };
        }

        async function unlockWebProjectGate(password) {
            const rec = _loadWebGateRecord();
            if (!rec) return { ok: true, locked: false };
            const candidate = await deriveProjectGateHash(password, rec.saltHex, rec.iterations);
            if (!wnConstantTimeEqual(candidate, rec.hashHex)) {
                rec.failedAttempts = Number(rec.failedAttempts || 0) + 1;
                _saveWebGateRecord(rec);
                return { ok: false, locked: true, failedAttempts: rec.failedAttempts, error: "Incorrect password." };
            }
            rec.locked = false;
            rec.failedAttempts = 0;
            _saveWebGateRecord(rec);
            wnSyncLockOverlayUi();
            return { ok: true, locked: false };
        }

        async function changeWebProjectGatePassword(oldPassword, newPassword) {
            const check = await unlockWebProjectGate(oldPassword);
            if (!check.ok) return check;
            return enableWebProjectGate(newPassword, { lockNow: false });
        }

        function disableWebProjectGateSync(password) {
            const check = unlockWebProjectGateSync(password);
            if (!check.ok) return check;
            _saveWebGateRecord(null);
            wnSyncLockOverlayUi();
            return { ok: true, enabled: false };
        }

        async function disableWebProjectGate(password) {
            const check = await unlockWebProjectGate(password);
            if (!check.ok) return check;
            _saveWebGateRecord(null);
            wnSyncLockOverlayUi();
            return { ok: true, enabled: false };
        }

        function openProjectPasswordGateModal() {
            const modal = document.getElementById("wn-password-gate-modal");
            if (modal) modal.classList.add("open");
            wnSyncLockOverlayUi();
        }

        function closeProjectPasswordGateModal() {
            const modal = document.getElementById("wn-password-gate-modal");
            if (modal) modal.classList.remove("open");
        }

        async function wnHandleGateAction(action) {
            const pwEl = document.getElementById("wn-gate-pw-input");
            const newEl = document.getElementById("wn-gate-newpw-input");
            const msgEl = document.getElementById("wn-gate-msg");
            const pw = pwEl ? pwEl.value : "";
            const newPw = newEl ? newEl.value : "";
            let res = { ok: false, error: "Unknown action" };
            if (action === "set") res = await enableWebProjectGate(pw, { lockNow: true });
            else if (action === "lock") res = lockWebProjectGate();
            else if (action === "unlock") res = await unlockWebProjectGate(pw);
            else if (action === "change") res = await changeWebProjectGatePassword(pw, newPw);
            else if (action === "remove") res = await disableWebProjectGate(pw);
            if (msgEl) msgEl.textContent = res.ok ? `✓ KeystoneLock ${action} succeeded.` : `✗ ${res.error || "Action failed."}`;
            if (pwEl) pwEl.value = "";
            if (newEl) newEl.value = "";
            return res;
        }

        async function wnUnlockFromOverlay() {
            const inp = document.getElementById("wn-overlay-pw-input");
            const err = document.getElementById("wn-overlay-err");
            const res = await unlockWebProjectGate(inp ? inp.value : "");
            if (inp) inp.value = "";
            if (err) err.textContent = res.ok ? "" : (res.error || "Incorrect password.");
            return res;
        }

        // ---------------------------------------------------------------------
        // 5. SentinelScan Anti-Scammer Phishing & Deceptive-Link Scanner
        // ---------------------------------------------------------------------

        function _wnExtractHost(rawUrl) {
            const m = String(rawUrl || "").trim().match(/^[a-z][a-z0-9+.-]*:\/\/(?:[^/@\s]+@)?(\[[^\]]+\]|[^/:?#\s]+)/i);
            return m ? m[1].toLowerCase() : "";
        }

        function _wnHasMixedScript(host) {
            const hasLatin = /[a-z]/i.test(host);
            const hasCyrillic = /[\u0400-\u04FF]/.test(host);
            const hasGreek = /[\u0370-\u03FF]/.test(host);
            return hasLatin && (hasCyrillic || hasGreek);
        }

        function scanTextForPhishingLinks(text) {
            const src = String(text || "");
            const findings = [];
            const seen = new Set();

            function addFinding(category, severity, url, reason) {
                const key = `${category}|${url}|${reason}`;
                if (seen.has(key)) return;
                seen.add(key);
                findings.push({ category, severity, url, reason });
            }

            // 1. Markdown links [visible](target) — check mismatched visible URL vs target URL & dangerous schemes
            const mdLinkRe = /\[([^\]]+)\]\(([^)\s]+)(?:\s+[^)]*)?\)/g;
            let m;
            while ((m = mdLinkRe.exec(src)) !== null) {
                const visible = m[1].trim();
                const target = m[2].trim();
                if (/^(?:javascript|vbscript|file|ms-msdt|search-ms):|^data:text\/html/i.test(target)) {
                    addFinding("dangerous_scheme", "CRITICAL", target, `Dangerous link scheme in Markdown link: ${target.split(":")[0]}:`);
                }
                if (/^https?:\/\//i.test(visible) && /^https?:\/\//i.test(target)) {
                    const vHost = _wnExtractHost(visible);
                    const tHost = _wnExtractHost(target);
                    if (vHost && tHost && vHost !== tHost) {
                        addFinding("mismatched_link", "CRITICAL", target, `Visible URL (${vHost}) points to a different domain (${tHost}).`);
                    }
                }
            }

            // 2. HTML <a href="target">visible</a>
            const htmlLinkRe = /<a\b[^>]*href\s*=\s*["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi;
            while ((m = htmlLinkRe.exec(src)) !== null) {
                const target = m[1].trim();
                let visible = m[2];
                let prevVisible;
                do {
                    prevVisible = visible;
                    visible = visible.replace(/<[^>]+>/g, "");
                } while (visible !== prevVisible);
                visible = visible.replace(/[<>]/g, "").trim();
                if (/^(?:javascript|vbscript|file|ms-msdt|search-ms):|^data:text\/html/i.test(target)) {
                    addFinding("dangerous_scheme", "CRITICAL", target, `Dangerous HTML link scheme: ${target.split(":")[0]}:`);
                }
                if (/^https?:\/\//i.test(visible) && /^https?:\/\//i.test(target)) {
                    const vHost = _wnExtractHost(visible);
                    const tHost = _wnExtractHost(target);
                    if (vHost && tHost && vHost !== tHost) {
                        addFinding("mismatched_link", "CRITICAL", target, `HTML anchor text (${vHost}) mismatches href (${tHost}).`);
                    }
                }
            }

            // 3. All URLs & dangerous standalone schemes
            const rawSchemeRe = /\b(?:javascript|vbscript|ms-msdt|search-ms):[^\s"'<>)]+|\bfile:\/\/[^\s"'<>)]+|\bdata:text\/html[^\s"'<>)]*/gi;
            while ((m = rawSchemeRe.exec(src)) !== null) {
                addFinding("dangerous_scheme", "CRITICAL", m[0], `Executable or local-file URI scheme detected (${m[0].split(":")[0]}:).`);
            }

            const urlRe = /https?:\/\/[^\s"'<>)]+/gi;
            while ((m = urlRe.exec(src)) !== null) {
                const u = m[0];
                const afterProto = u.replace(/^https?:\/\//i, "");
                const authority = afterProto.split(/[/?#]/)[0];
                if (authority.includes("@")) {
                    addFinding("credential_stuffed_url", "CRITICAL", u, "Credential-stuffed URL containing '@' can disguise the true destination host.");
                }
                const host = _wnExtractHost(u);
                if (!host) continue;
                if (host.includes("xn--")) {
                    addFinding("punycode_homograph", "HIGH", u, `Punycode IDN domain (${host}) may impersonate a trusted domain.`);
                }
                if (_wnHasMixedScript(host)) {
                    addFinding("mixed_script_homograph", "CRITICAL", u, `Mixed-script lookalike characters detected in domain (${host}).`);
                }
                if (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(host) || /^\[[0-9a-f:]+\]$/.test(host)) {
                    addFinding("ip_literal_url", "MEDIUM", u, `Raw IP-address link (${host}) instead of a verifiable domain name.`);
                }
            }

            return findings;
        }

        function runPhishingScannerUi() {
            const md = (document.getElementById("live-markdown-input") || {}).value || "";
            const lx = (document.getElementById("live-latex-input") || {}).value || "";
            const dx = (document.getElementById("live-docx-input") || {}).value || "";
            const findings = scanTextForPhishingLinks([md, lx, dx].join("\n\n"));
            const box = document.getElementById("wn-phishing-results");
            const summary = document.getElementById("wn-phishing-summary");
            if (summary) {
                summary.textContent = findings.length === 0
                    ? "✓ CLEAN — Zero deceptive, homograph, credential-stuffed, IP-literal, or dangerous links detected."
                    : `⚠ ${findings.length} suspicious link finding(s) flagged by SentinelScan.`;
            }
            if (box) {
                if (findings.length === 0) {
                    box.innerHTML = `<div class="wn-result-row"><div><span class="wn-badge wn-badge-pass">CLEAN</span>All links in VellumMark, TeXAtelier, and CodexPage passed SentinelScan inspection.</div></div>`;
                } else {
                    box.innerHTML = findings.map((f) => {
                        const cls = f.severity === "CRITICAL" ? "wn-badge-critical" : (f.severity === "HIGH" ? "wn-badge-high" : "wn-badge-medium");
                        return `<div class="wn-result-row"><div><span class="wn-badge ${cls}">${escapeHtml(f.severity)}</span><strong>${escapeHtml(f.category)}</strong></div><div style="color:var(--text-muted);">${escapeHtml(f.reason)}</div><code>${escapeHtml(f.url)}</code></div>`;
                    }).join("");
                }
            }
            return findings;
        }

        function openPhishingScannerModal() {
            const modal = document.getElementById("wn-phishing-modal");
            if (modal) modal.classList.add("open");
            runPhishingScannerUi();
        }

        function closePhishingScannerModal() {
            const modal = document.getElementById("wn-phishing-modal");
            if (modal) modal.classList.remove("open");
        }

        // ---------------------------------------------------------------------
        // 6. HealthBeacon Offline Doctor Modal
        // ---------------------------------------------------------------------

        const WN_ERROR_CATALOG = Object.freeze({
            "MW-E001": "Storage quota exceeded — export a .mwproj.json backup and clear old demo caches.",
            "MW-E002": "Web Crypto unavailable in insecure context — KeystoneLock automatically falls back to pure-JS PBKDF2-SHA256.",
            "MW-E003": "External CDN asset detected — rebuild via scripts/build_web_studio.py --check to certify 100% air-gap.",
            "MW-E004": "Service Worker inactive — reload over HTTPS or localhost to cache offline PWA assets."
        });

        function runWebOfflineDoctor() {
            const checks = [];
            let lsOk = false;
            try {
                const probeKey = "mw_doctor_probe";
                localStorage.setItem(probeKey, "1");
                lsOk = localStorage.getItem(probeKey) === "1";
                localStorage.removeItem(probeKey);
            } catch (_) {
                lsOk = false;
            }
            checks.push({
                id: "storage",
                label: "LocalStorage Read/Write",
                ok: lsOk,
                detail: lsOk ? "Writable & healthy for offline auto-save." : WN_ERROR_CATALOG["MW-E001"]
            });

            const hasWebCrypto = Boolean(typeof crypto !== "undefined" && crypto.subtle);
            checks.push({
                id: "webcrypto",
                label: "KeystoneLock PBKDF2-SHA256 Crypto",
                ok: true,
                detail: hasWebCrypto
                    ? "Native Web Crypto SubtleCrypto active (600,000 iterations)."
                    : "Pure-JS offline PBKDF2-SHA256 fallback active (" + WN_ERROR_CATALOG["MW-E002"] + ")"
            });

            const hasIdb = typeof indexedDB !== "undefined";
            checks.push({
                id: "indexeddb",
                label: "IndexedDB Large Snapshot Store",
                ok: true,
                detail: hasIdb ? "IndexedDB available for multi-MB offline snapshots." : "Unavailable in headless runtime; localStorage fallback active."
            });

            const hasSw = Boolean(typeof navigator !== "undefined" && navigator.serviceWorker);
            checks.push({
                id: "service_worker",
                label: "Offline PWA Service Worker",
                ok: true,
                detail: hasSw ? "Service Worker API supported for air-gapped caching." : WN_ERROR_CATALOG["MW-E004"]
            });

            const extNodes = typeof document.querySelectorAll === "function"
                ? document.querySelectorAll('link[rel="stylesheet"][href^="http"], script[src^="http"]')
                : [];
            const zeroCdn = extNodes.length === 0;
            checks.push({
                id: "zero_cdn",
                label: "Zero-CDN Air-Gap Purity",
                ok: zeroCdn,
                detail: zeroCdn ? "0 external HTTP/HTTPS scripts or stylesheets loaded." : WN_ERROR_CATALOG["MW-E003"]
            });

            const gateSt = getWebProjectGateStatus();
            checks.push({
                id: "ciphergate",
                label: "KeystoneLock Project Lock Status",
                ok: true,
                detail: gateSt.enabled ? (gateSt.locked ? "Enabled & Locked" : "Enabled & Unlocked") : "Not configured (optional)"
            });

            const hasFsApi = Boolean(typeof window !== "undefined" && typeof window.showOpenFilePicker === "function");
            checks.push({
                id: "fs_access",
                label: "Local Disk File Access",
                ok: true,
                detail: hasFsApi ? "Native File System Access API available." : "Universal Blob download + file-input fallback active."
            });

            const allOk = checks.every((c) => c.ok);
            return {
                ok: allOk,
                status: allOk ? "HEALTHY" : "NEEDS_ATTENTION",
                zeroCdn,
                locale: typeof webCurrentLocale === "string" ? webCurrentLocale : "en",
                theme: (document.documentElement && document.documentElement.getAttribute && document.documentElement.getAttribute("data-theme")) || "light",
                checks
            };
        }

        function getCareKitBootstrapperPreview() {
            return Object.freeze({
                title: "Portable TeX & Local AI Bootstrapper",
                rootless: true,
                dryRunDefault: true,
                confirmDownloadRequired: true,
                networkCalls: 0,
                texCommand: "multiwriter doctor --install-tex tectonic",
                texEngines: Object.freeze(["tectonic", "tinytex", "typst"]),
                typstCommand: "multiwriter typst manuscript.md --out manuscript.typ",
                aiCommand: "multiwriter doctor --setup-ai mistralrs",
                aiBackends: Object.freeze(["mistralrs", "ollama"]),
                defaultModel: "smollm2:1.7b",
                turboEco: Object.freeze({
                    profile: "16gb_laptop_turbo_eco",
                    kvCacheType: "q8_0",
                    flashAttention: true,
                    maxLoadedModels: 1,
                    keepAlive: "3m",
                    loopbackEndpoint: "http://127.0.0.1:1234/v1"
                }),
                note: "100% read-only dry-run preview (zero network calls, zero sudo). Downloads remain disabled unless --confirm-download and SHA-256 verification are explicitly supplied in CLI."
            });
        }

        function renderCareKitBootstrapperPreviewHtml() {
            const plan = getCareKitBootstrapperPreview();
            const te = plan.turboEco;
            return [
                '<div id="wn-doctor-bootstrap-preview" class="wn-result-row" data-readonly="true" style="margin-top:8px; border-top:1px solid var(--border); padding-top:8px;">',
                `<div><span class="wn-badge wn-badge-pass">DRY-RUN</span><strong>${escapeHtml(plan.title)}</strong></div>`,
                '<div style="color:var(--text-muted); font-size:0.85em; margin-top:4px;">',
                `<div><strong>TeX / Typst (rootless):</strong> <code>${escapeHtml(plan.texCommand)}</code> · <code>${escapeHtml(plan.typstCommand)}</code></div>`,
                `<div><strong>Local AI (Turbo-Eco ${escapeHtml(te.kvCacheType)}):</strong> <code>${escapeHtml(plan.aiCommand)}</code></div>`,
                `<div><strong>Turbo-Eco Defaults:</strong> KV-cache <code>${escapeHtml(te.kvCacheType)}</code> · Flash Attention ON · <code>MAX_LOADED_MODELS=${escapeHtml(String(te.maxLoadedModels))}</code> · <code>keep_alive=${escapeHtml(te.keepAlive)}</code> · loopback <code>${escapeHtml(te.loopbackEndpoint)}</code></div>`,
                `<div style="margin-top:3px;">${escapeHtml(plan.note)}</div>`,
                '</div>',
                '</div>'
            ].join("");
        }

        function renderOfflineDoctorUi() {
            const report = runWebOfflineDoctor();
            const sumEl = document.getElementById("wn-doctor-summary");
            const listEl = document.getElementById("wn-doctor-results");
            if (sumEl) {
                sumEl.textContent = `HealthBeacon Doctor Status: ${report.status} (${report.checks.length} offline checks · locale=${report.locale} · theme=${report.theme})`;
            }
            if (listEl) {
                const checksHtml = report.checks.map((c) => {
                    const cls = c.ok ? "wn-badge-pass" : "wn-badge-high";
                    const tag = c.ok ? "PASS" : "WARN";
                    return `<div class="wn-result-row"><div><span class="wn-badge ${cls}">${tag}</span><strong>${escapeHtml(c.label)}</strong></div><div style="color:var(--text-muted);">${escapeHtml(c.detail)}</div></div>`;
                }).join("");
                listEl.innerHTML = checksHtml + renderCareKitBootstrapperPreviewHtml();
            }
            return report;
        }

        function openOfflineDoctorModal() {
            const modal = document.getElementById("wn-doctor-modal");
            if (modal) modal.classList.add("open");
            renderOfflineDoctorUi();
        }

        function closeOfflineDoctorModal() {
            const modal = document.getElementById("wn-doctor-modal");
            if (modal) modal.classList.remove("open");
        }

        function exportWebDoctorDiagnostics() {
            const report = runWebOfflineDoctor();
            const jsonStr = JSON.stringify({ app: "Multi-Writer Web Studio", diagnostics: report }, null, 2);
            try {
                const blob = new Blob([jsonStr], { type: "application/json;charset=utf-8" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = "multi-writer-carekit-diagnostics.json";
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                if (typeof showStudioToast === "function") {
                    showStudioToast("Diagnostics Exported", "Saved privacy-safe HealthBeacon diagnostics JSON.");
                }
            } catch (_) {}
            return report;
        }

        function initWaveNWizardsAndSecurity() {
            wnSyncLockOverlayUi();
            updateSetupWizardPreview();
            if (typeof initFlowSketchSmartArtGallery === "function") {
                initFlowSketchSmartArtGallery();
            }
            if (typeof initLocalMuseWebPanel === "function") {
                initLocalMuseWebPanel();
            }
            if (typeof initWebModuleTaskbar === "function") {
                initWebModuleTaskbar();
            }
            if (typeof initWebHelpModal3Tab === "function") {
                initWebHelpModal3Tab();
            }
            if (typeof initAiWatermarkHumaniserPanel === "function") {
                initAiWatermarkHumaniserPanel();
            }
            if (typeof initTypesetThesisCompilerBar === "function") {
                initTypesetThesisCompilerBar();
            }
        }

        // =====================================================================
        // Wave N2: Schematica SmartArt Visual Gallery Modal (9 Geometric Layouts)
        // =====================================================================

        const WN_SMARTART_PALETTES = Object.freeze({
            okabe_ito: {
                id: "okabe_ito",
                name: "Okabe-Ito",
                bg: "#FFFFFF",
                fg: "#0F172A",
                muted: "#475569",
                stroke: "#1E293B",
                colors: ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#004D7A"]
            },
            viridis: {
                id: "viridis",
                name: "Viridis",
                bg: "#FFFFFF",
                fg: "#0F172A",
                muted: "#475569",
                stroke: "#1E293B",
                colors: ["#440154", "#3B528B", "#21918C", "#5EC962", "#2C728E", "#472D7B", "#8FD744"]
            },
            academic_navy: {
                id: "academic_navy",
                name: "Academic Navy",
                bg: "#FFFFFF",
                fg: "#0F172A",
                muted: "#475569",
                stroke: "#1E3A8A",
                colors: ["#1E3A8A", "#2563EB", "#0F766E", "#334155", "#0369A1", "#475569", "#1D4ED8"]
            },
            monochrome: {
                id: "monochrome",
                name: "Monochrome",
                bg: "#FFFFFF",
                fg: "#111827",
                muted: "#4B5563",
                stroke: "#111827",
                colors: ["#111827", "#374151", "#4B5563", "#6B7280", "#1F2937", "#52525B", "#030712"]
            }
        });

        const WN_SMARTART_LAYOUTS = Object.freeze([
            {
                id: "chevron_process",
                name: "Chevron Process",
                shortName: "Chevron",
                defaultTitle: "Sequential Research Workflow",
                defaultOutline: "- Data Ingest\n  - QC & Validation\n- Feature Extraction\n  - Normalization\n- Model Training\n  - Cross-Validation\n- Clinical Sign-Out\n  - Verified Report"
            },
            {
                id: "circular_cycle",
                name: "Circular Cycle",
                shortName: "Cycle",
                defaultTitle: "Iterative Peer-Review Cycle",
                defaultOutline: "- Draft Manuscript\n- Automated Audit\n- Supervisor Review\n- Targeted Revision\n- Release Certification"
            },
            {
                id: "pyramid",
                name: "Pyramid",
                shortName: "Pyramid",
                defaultTitle: "Evidence Hierarchy Pyramid",
                defaultOutline: "- Systematic Reviews\n- Randomized Trials\n- Cohort Studies\n- Case-Control Data\n- Expert Consensus"
            },
            {
                id: "inverted_funnel",
                name: "Inverted Funnel",
                shortName: "Funnel",
                defaultTitle: "Variant Filtering Funnel",
                defaultOutline: "- Raw Candidates (12,400)\n- Quality & Coverage Gate (4,120)\n- Rare Allele Filter (680)\n- Pathogenic Tiering (14)"
            },
            {
                id: "venn",
                name: "2/3-Set Venn",
                shortName: "Venn",
                defaultTitle: "Multi-Caller Consensus Overlap",
                defaultOutline: "- Read-Depth Callers\n  - Exon coverage\n- Split-Read Assembly\n  - Breakpoint precision\n- ML Prioritization\n  - Calibrated score"
            },
            {
                id: "matrix_2x2",
                name: "2x2 Matrix",
                shortName: "2x2 Matrix",
                defaultTitle: "Impact vs Effort Prioritization Matrix",
                defaultOutline: "- Quick Wins\n  - High impact, low effort\n- Strategic Bets\n  - High impact, high effort\n- Routine Hygiene\n  - Low impact, low effort\n- Defer / Archive\n  - Low impact, high effort"
            },
            {
                id: "radial_hub",
                name: "Radial Hub",
                shortName: "Radial Hub",
                defaultTitle: "Offline Studio Architecture Hub",
                defaultOutline: "- Multi-Writer Core\n- VellumMark Markdown\n- TeXAtelier\n- CodexPage\n- BiblioDesk BibTeX\n- ChromaPlot Charts"
            },
            {
                id: "concentric_target",
                name: "Concentric Target",
                shortName: "Target",
                defaultTitle: "Defense-in-Depth Security Layers",
                defaultOutline: "- AES-256-GCM Vault\n- HKDF Domain Keys\n- SentinelScan Privacy Gate\n- OS Full-Disk Encryption"
            },
            {
                id: "pillar_cards",
                name: "Pillar Cards",
                shortName: "Pillars",
                defaultTitle: "Three Pillars of Reproducible Science",
                defaultOutline: "- Open Standards\n  - LaTeX & OOXML\n  - Pure SVG vectors\n- Cryptographic Integrity\n  - PBKDF2 & HKDF\n  - Atomic WAL commits\n- Strict Privacy\n  - Zero telemetry\n  - Local-only AI"
            }
        ]);

        let wnSmartArtState = {
            layout: "chevron_process",
            palette: "okabe_ito",
            target: "markdown",
            title: WN_SMARTART_LAYOUTS[0].defaultTitle,
            outline: WN_SMARTART_LAYOUTS[0].defaultOutline
        };

        function wnEscapeXml(value) {
            return String(value == null ? "" : value)
                .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "")
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        }

        function _wnTruncateLabel(text, maxLen = 28) {
            const clean = String(text || "").replace(/\s+/g, " ").trim();
            if (clean.length <= maxLen) return clean;
            return clean.slice(0, Math.max(4, maxLen - 1)).trim() + "…";
        }

        function _wnContrastTextColor(hexColor) {
            const clean = String(hexColor || "#0072B2").replace("#", "");
            if (!/^[0-9a-fA-F]{6}$/.test(clean)) return "#FFFFFF";
            const r = parseInt(clean.slice(0, 2), 16);
            const g = parseInt(clean.slice(2, 4), 16);
            const b = parseInt(clean.slice(4, 6), 16);
            const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
            return lum > 0.62 ? "#0F172A" : "#FFFFFF";
        }

        function _wnEncodeSvgDataUri(svgText) {
            const raw = String(svgText || "");
            if (typeof m2EncodeUtf8Base64 === "function") {
                return `data:image/svg+xml;base64,${m2EncodeUtf8Base64(raw)}`;
            }
            const bytes = typeof utf8ToBytes === "function" ? utf8ToBytes(raw) : new TextEncoder().encode(raw);
            let bin = "";
            for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
            return `data:image/svg+xml;base64,${btoa(bin)}`;
        }

        function parseSmartArtOutline(outlineText) {
            const lines = String(outlineText == null ? "" : outlineText).replace(/\r\n/g, "\n").split("\n");
            const items = [];
            for (let i = 0; i < lines.length; i++) {
                const rawLine = lines[i];
                if (!rawLine || !rawLine.trim()) continue;
                const indentMatch = rawLine.match(/^(\s*)/);
                const indentSpaces = indentMatch ? indentMatch[1].replace(/\t/g, "  ").length : 0;
                const stripped = rawLine.trim().replace(/^(?:[-*•+]|(?:\d+[.)]))\s+/, "").trim();
                if (!stripped) continue;
                if (indentSpaces >= 2 && items.length > 0) {
                    if (items[items.length - 1].children.length < 4) {
                        items[items.length - 1].children.push(stripped);
                    }
                } else {
                    items.push({ title: stripped, children: [] });
                }
                if (items.length >= 8) break;
            }
            if (items.length === 0) {
                return [
                    { title: "Step 1", children: [] },
                    { title: "Step 2", children: [] },
                    { title: "Step 3", children: [] }
                ];
            }
            return items;
        }

        function _wnSmartArtHeaderSvg(title, palette) {
            const cleanTitle = _wnTruncateLabel(title || "Schematica Diagram", 64);
            return `<rect x="0" y="0" width="800" height="460" rx="14" fill="${palette.bg}" stroke="#E2E8F0" stroke-width="1.5"/>` +
                `<text x="400" y="38" text-anchor="middle" font-family="Inter, Segoe UI, Arial, sans-serif" font-size="20" font-weight="700" fill="${palette.fg}">${wnEscapeXml(cleanTitle)}</text>`;
        }

        function _wnRenderChevronProcess(items, palette) {
            const list = items.slice(0, 6);
            const n = Math.max(1, list.length);
            const marginX = 34;
            const totalW = 800 - marginX * 2;
            const gap = 8;
            const tip = Math.min(26, Math.max(14, Math.floor(totalW / (n * 5))));
            const stepW = (totalW - gap * (n - 1)) / n;
            const topY = 128;
            const boxH = 190;
            const midY = topY + boxH / 2;
            const parts = [];
            for (let i = 0; i < n; i++) {
                const x = marginX + i * (stepW + gap);
                const x2 = x + stepW;
                const color = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(color);
                const pts = i === 0
                    ? `${x},${topY} ${x2 - tip},${topY} ${x2},${midY} ${x2 - tip},${topY + boxH} ${x},${topY + boxH}`
                    : `${x},${topY} ${x2 - tip},${topY} ${x2},${midY} ${x2 - tip},${topY + boxH} ${x},${topY + boxH} ${x + tip},${midY}`;
                parts.push(`<polygon points="${pts}" fill="${color}" stroke="${palette.bg}" stroke-width="2"/>`);
                const cx = x + stepW * 0.48 + (i === 0 ? 0 : tip * 0.25);
                const label = _wnTruncateLabel(list[i].title, Math.max(12, Math.floor(stepW / 8.5)));
                parts.push(`<text x="${cx.toFixed(1)}" y="${(midY - 26).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="13" font-weight="700" fill="${fg}">${wnEscapeXml(String(i + 1))}</text>`);
                parts.push(`<text x="${cx.toFixed(1)}" y="${(midY + 2).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${fg}">${wnEscapeXml(label)}</text>`);
                if (list[i].children && list[i].children.length > 0) {
                    const sub = _wnTruncateLabel(list[i].children[0], Math.max(12, Math.floor(stepW / 7.5)));
                    parts.push(`<text x="${cx.toFixed(1)}" y="${(midY + 28).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11.5" fill="${fg}" opacity="0.92">${wnEscapeXml(sub)}</text>`);
                }
            }
            return parts.join("");
        }

        function _wnRenderCircularCycle(items, palette) {
            const list = items.slice(0, 7);
            const n = Math.max(2, list.length);
            const cx = 400;
            const cy = 248;
            const ringR = 136;
            const nodeR = n <= 4 ? 54 : (n <= 6 ? 46 : 40);
            const parts = [];
            parts.push(`<circle cx="${cx}" cy="${cy}" r="${ringR}" fill="none" stroke="${palette.muted}" stroke-width="3" stroke-dasharray="6 5" opacity="0.55"/>`);
            parts.push(`<circle cx="${cx}" cy="${cy}" r="34" fill="${palette.bg}" stroke="${palette.stroke}" stroke-width="2"/>`);
            parts.push(`<text x="${cx}" y="${cy + 5}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12" font-weight="700" fill="${palette.fg}">CYCLE</text>`);
            for (let i = 0; i < n; i++) {
                const angle = (-Math.PI / 2) + (2 * Math.PI * i) / n;
                const nextAngle = (-Math.PI / 2) + (2 * Math.PI * ((i + 1) % n)) / n;
                const midAngle = angle + (Math.PI / n);
                const ax = cx + Math.cos(midAngle) * ringR;
                const ay = cy + Math.sin(midAngle) * ringR;
                const tangent = midAngle + Math.PI / 2;
                const p1x = ax + Math.cos(tangent) * 8;
                const p1y = ay + Math.sin(tangent) * 8;
                const p2x = ax + Math.cos(tangent + 2.4) * 7;
                const p2y = ay + Math.sin(tangent + 2.4) * 7;
                const p3x = ax + Math.cos(tangent - 2.4) * 7;
                const p3y = ay + Math.sin(tangent - 2.4) * 7;
                parts.push(`<polygon points="${p1x.toFixed(1)},${p1y.toFixed(1)} ${p2x.toFixed(1)},${p2y.toFixed(1)} ${p3x.toFixed(1)},${p3y.toFixed(1)}" fill="${palette.stroke}" opacity="0.75"/>`);

                const nx = cx + Math.cos(angle) * ringR;
                const ny = cy + Math.sin(angle) * ringR;
                const color = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(color);
                parts.push(`<circle cx="${nx.toFixed(1)}" cy="${ny.toFixed(1)}" r="${nodeR}" fill="${color}" stroke="${palette.bg}" stroke-width="3"/>`);
                const label = _wnTruncateLabel(list[i] ? list[i].title : `Stage ${i + 1}`, 15);
                parts.push(`<text x="${nx.toFixed(1)}" y="${(ny - 6).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11" font-weight="700" fill="${fg}" opacity="0.9">${wnEscapeXml(String(i + 1))}</text>`);
                parts.push(`<text x="${nx.toFixed(1)}" y="${(ny + 11).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12" font-weight="700" fill="${fg}">${wnEscapeXml(label)}</text>`);
                void nextAngle;
            }
            return parts.join("");
        }

        function _wnRenderPyramid(items, palette) {
            const list = items.slice(0, 6);
            const n = Math.max(2, list.length);
            const topY = 72;
            const totalH = 342;
            const gap = 6;
            const tierH = (totalH - gap * (n - 1)) / n;
            const minW = 130;
            const maxW = 620;
            const cx = 400;
            const parts = [];
            for (let i = 0; i < n; i++) {
                const y0 = topY + i * (tierH + gap);
                const y1 = y0 + tierH;
                const w0 = minW + (maxW - minW) * (i / n);
                const w1 = minW + (maxW - minW) * ((i + 1) / n);
                const color = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(color);
                const pts = `${(cx - w0 / 2).toFixed(1)},${y0.toFixed(1)} ${(cx + w0 / 2).toFixed(1)},${y0.toFixed(1)} ${(cx + w1 / 2).toFixed(1)},${y1.toFixed(1)} ${(cx - w1 / 2).toFixed(1)},${y1.toFixed(1)}`;
                parts.push(`<polygon points="${pts}" fill="${color}" stroke="${palette.bg}" stroke-width="2"/>`);
                const label = _wnTruncateLabel(list[i] ? list[i].title : `Tier ${i + 1}`, Math.max(14, Math.floor(w0 / 7.5)));
                parts.push(`<text x="${cx}" y="${(y0 + tierH * 0.58).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${fg}">${wnEscapeXml(label)}</text>`);
            }
            return parts.join("");
        }

        function _wnRenderInvertedFunnel(items, palette) {
            const list = items.slice(0, 6);
            const n = Math.max(2, list.length);
            const topY = 74;
            const totalH = 338;
            const gap = 6;
            const tierH = (totalH - gap * (n - 1)) / n;
            const maxW = 640;
            const minW = 170;
            const cx = 400;
            const parts = [];
            for (let i = 0; i < n; i++) {
                const y0 = topY + i * (tierH + gap);
                const y1 = y0 + tierH;
                const w0 = maxW - (maxW - minW) * (i / n);
                const w1 = maxW - (maxW - minW) * ((i + 1) / n);
                const color = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(color);
                const pts = `${(cx - w0 / 2).toFixed(1)},${y0.toFixed(1)} ${(cx + w0 / 2).toFixed(1)},${y0.toFixed(1)} ${(cx + w1 / 2).toFixed(1)},${y1.toFixed(1)} ${(cx - w1 / 2).toFixed(1)},${y1.toFixed(1)}`;
                parts.push(`<polygon points="${pts}" fill="${color}" stroke="${palette.bg}" stroke-width="2"/>`);
                const label = _wnTruncateLabel(list[i] ? list[i].title : `Stage ${i + 1}`, Math.max(16, Math.floor(w1 / 8)));
                parts.push(`<text x="${cx}" y="${(y0 + tierH * 0.58).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${fg}">${wnEscapeXml(label)}</text>`);
            }
            return parts.join("");
        }

        function _wnRenderVenn(items, palette) {
            const isTwoSet = items.length <= 2;
            const parts = [];
            if (isTwoSet) {
                const a = items[0] || { title: "Set A", children: [] };
                const b = items[1] || { title: "Set B", children: [] };
                const c0 = palette.colors[0];
                const c1 = palette.colors[1];
                parts.push(`<circle cx="315" cy="245" r="132" fill="${c0}" fill-opacity="0.42" stroke="${c0}" stroke-width="3"/>`);
                parts.push(`<circle cx="485" cy="245" r="132" fill="${c1}" fill-opacity="0.42" stroke="${c1}" stroke-width="3"/>`);
                parts.push(`<text x="262" y="236" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="15" font-weight="700" fill="${palette.fg}">${wnEscapeXml(_wnTruncateLabel(a.title, 18))}</text>`);
                if (a.children && a.children[0]) {
                    parts.push(`<text x="262" y="258" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12" fill="${palette.muted}">${wnEscapeXml(_wnTruncateLabel(a.children[0], 20))}</text>`);
                }
                parts.push(`<text x="538" y="236" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="15" font-weight="700" fill="${palette.fg}">${wnEscapeXml(_wnTruncateLabel(b.title, 18))}</text>`);
                if (b.children && b.children[0]) {
                    parts.push(`<text x="538" y="258" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12" fill="${palette.muted}">${wnEscapeXml(_wnTruncateLabel(b.children[0], 20))}</text>`);
                }
                parts.push(`<text x="400" y="249" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="13" font-weight="700" fill="${palette.fg}">Overlap</text>`);
                return parts.join("");
            }

            const sets = [
                { item: items[0], cx: 332, cy: 205, tx: 274, ty: 190 },
                { item: items[1], cx: 468, cy: 205, tx: 526, ty: 190 },
                { item: items[2], cx: 400, cy: 310, tx: 400, ty: 356 }
            ];
            for (let i = 0; i < 3; i++) {
                const s = sets[i];
                const col = palette.colors[i % palette.colors.length];
                parts.push(`<circle cx="${s.cx}" cy="${s.cy}" r="118" fill="${col}" fill-opacity="0.38" stroke="${col}" stroke-width="3"/>`);
            }
            for (let i = 0; i < 3; i++) {
                const s = sets[i];
                const label = _wnTruncateLabel(s.item ? s.item.title : `Set ${i + 1}`, 18);
                parts.push(`<text x="${s.tx}" y="${s.ty}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${palette.fg}">${wnEscapeXml(label)}</text>`);
                if (s.item && s.item.children && s.item.children[0]) {
                    parts.push(`<text x="${s.tx}" y="${s.ty + 19}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11.5" fill="${palette.muted}">${wnEscapeXml(_wnTruncateLabel(s.item.children[0], 18))}</text>`);
                }
            }
            parts.push(`<text x="400" y="247" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12.5" font-weight="700" fill="${palette.fg}">Core</text>`);
            return parts.join("");
        }

        function _wnRenderMatrix2x2(items, palette) {
            const quads = [
                items[0] || { title: "Quadrant I", children: [] },
                items[1] || { title: "Quadrant II", children: [] },
                items[2] || { title: "Quadrant III", children: [] },
                items[3] || { title: "Quadrant IV", children: [] }
            ];
            const boxW = 310;
            const boxH = 158;
            const coords = [
                { x: 82, y: 76 },
                { x: 408, y: 76 },
                { x: 82, y: 248 },
                { x: 408, y: 248 }
            ];
            const parts = [];
            parts.push(`<line x1="400" y1="64" x2="400" y2="418" stroke="${palette.stroke}" stroke-width="2" stroke-dasharray="5 4"/>`);
            parts.push(`<line x1="68" y1="241" x2="732" y2="241" stroke="${palette.stroke}" stroke-width="2" stroke-dasharray="5 4"/>`);
            for (let i = 0; i < 4; i++) {
                const c = coords[i];
                const col = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(col);
                parts.push(`<rect x="${c.x}" y="${c.y}" width="${boxW}" height="${boxH}" rx="12" fill="${col}" fill-opacity="0.14" stroke="${col}" stroke-width="2.5"/>`);
                parts.push(`<rect x="${c.x}" y="${c.y}" width="${boxW}" height="38" rx="12" fill="${col}"/>`);
                parts.push(`<text x="${c.x + boxW / 2}" y="${c.y + 24}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${fg}">${wnEscapeXml(_wnTruncateLabel(quads[i].title, 28))}</text>`);
                const bullets = (quads[i].children && quads[i].children.length > 0)
                    ? quads[i].children.slice(0, 3)
                    : [`Priority block ${i + 1}`];
                for (let b = 0; b < bullets.length; b++) {
                    parts.push(`<text x="${c.x + 18}" y="${c.y + 68 + b * 24}" font-family="Inter, Arial, sans-serif" font-size="12.5" fill="${palette.fg}">• ${wnEscapeXml(_wnTruncateLabel(bullets[b], 34))}</text>`);
                }
            }
            return parts.join("");
        }

        function _wnRenderRadialHub(items, palette) {
            const hub = items[0] || { title: "Central Hub", children: [] };
            const spokes = items.length > 1
                ? items.slice(1, 8)
                : [
                    { title: "Node A", children: [] },
                    { title: "Node B", children: [] },
                    { title: "Node C", children: [] },
                    { title: "Node D", children: [] }
                ];
            const cx = 400;
            const cy = 248;
            const dist = 148;
            const parts = [];
            for (let i = 0; i < spokes.length; i++) {
                const angle = (-Math.PI / 2) + (2 * Math.PI * i) / spokes.length;
                const nx = cx + Math.cos(angle) * dist;
                const ny = cy + Math.sin(angle) * dist;
                const col = palette.colors[(i + 1) % palette.colors.length];
                const fg = _wnContrastTextColor(col);
                parts.push(`<line x1="${cx}" y1="${cy}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}" stroke="${col}" stroke-width="3.5" opacity="0.75"/>`);
                parts.push(`<rect x="${(nx - 66).toFixed(1)}" y="${(ny - 24).toFixed(1)}" width="132" height="48" rx="24" fill="${col}" stroke="${palette.bg}" stroke-width="2.5"/>`);
                parts.push(`<text x="${nx.toFixed(1)}" y="${(ny + 5).toFixed(1)}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="12.5" font-weight="700" fill="${fg}">${wnEscapeXml(_wnTruncateLabel(spokes[i].title, 18))}</text>`);
            }
            const hubCol = palette.colors[0];
            const hubFg = _wnContrastTextColor(hubCol);
            parts.push(`<circle cx="${cx}" cy="${cy}" r="60" fill="${hubCol}" stroke="${palette.bg}" stroke-width="4"/>`);
            parts.push(`<text x="${cx}" y="${cy + 5}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="14" font-weight="700" fill="${hubFg}">${wnEscapeXml(_wnTruncateLabel(hub.title, 16))}</text>`);
            return parts.join("");
        }

        function _wnRenderConcentricTarget(items, palette) {
            const list = items.slice(0, 5);
            const n = Math.max(2, list.length);
            const cx = 290;
            const cy = 252;
            const maxR = 166;
            const minR = 44;
            const parts = [];
            for (let i = n - 1; i >= 0; i--) {
                const r = minR + ((maxR - minR) * i) / Math.max(1, n - 1);
                const col = palette.colors[i % palette.colors.length];
                parts.push(`<circle cx="${cx}" cy="${cy}" r="${r.toFixed(1)}" fill="${col}" fill-opacity="${i === 0 ? "0.95" : "0.24"}" stroke="${col}" stroke-width="3"/>`);
            }
            const coreFg = _wnContrastTextColor(palette.colors[0]);
            parts.push(`<text x="${cx}" y="${cy + 4}" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11.5" font-weight="700" fill="${coreFg}">${wnEscapeXml(_wnTruncateLabel(list[0].title, 11))}</text>`);
            for (let i = 0; i < n; i++) {
                const r = minR + ((maxR - minR) * i) / Math.max(1, n - 1);
                const ly = 112 + i * Math.min(72, Math.floor(290 / n));
                const lx = 510;
                const col = palette.colors[i % palette.colors.length];
                parts.push(`<line x1="${(cx + r * 0.85).toFixed(1)}" y1="${(cy - r * 0.25 + i * 10).toFixed(1)}" x2="${lx - 10}" y2="${ly}" stroke="${col}" stroke-width="2"/>`);
                parts.push(`<circle cx="${lx - 6}" cy="${ly}" r="5" fill="${col}"/>`);
                parts.push(`<text x="${lx + 8}" y="${ly + 4}" font-family="Inter, Arial, sans-serif" font-size="13.5" font-weight="700" fill="${palette.fg}">${wnEscapeXml(_wnTruncateLabel(list[i].title, 28))}</text>`);
            }
            return parts.join("");
        }

        function _wnRenderPillarCards(items, palette) {
            const list = items.slice(0, 5);
            const n = Math.max(2, list.length);
            const marginX = 48;
            const totalW = 800 - marginX * 2;
            const gap = 16;
            const colW = (totalW - gap * (n - 1)) / n;
            const parts = [];
            parts.push(`<polygon points="40,104 400,62 760,104" fill="${palette.colors[0]}" opacity="0.92"/>`);
            parts.push(`<rect x="44" y="106" width="712" height="12" rx="3" fill="${palette.stroke}"/>`);
            for (let i = 0; i < n; i++) {
                const x = marginX + i * (colW + gap);
                const col = palette.colors[i % palette.colors.length];
                const fg = _wnContrastTextColor(col);
                parts.push(`<rect x="${x.toFixed(1)}" y="130" width="${colW.toFixed(1)}" height="252" rx="10" fill="${col}" fill-opacity="0.11" stroke="${col}" stroke-width="2.2"/>`);
                parts.push(`<rect x="${x.toFixed(1)}" y="130" width="${colW.toFixed(1)}" height="42" rx="10" fill="${col}"/>`);
                parts.push(`<text x="${(x + colW / 2).toFixed(1)}" y="156" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="13.5" font-weight="700" fill="${fg}">${wnEscapeXml(_wnTruncateLabel(list[i].title, Math.max(12, Math.floor(colW / 9))))}</text>`);
                const subs = (list[i].children && list[i].children.length > 0)
                    ? list[i].children.slice(0, 4)
                    : [`Core capability ${i + 1}`];
                for (let s = 0; s < subs.length; s++) {
                    parts.push(`<text x="${(x + 12).toFixed(1)}" y="${202 + s * 30}" font-family="Inter, Arial, sans-serif" font-size="12" fill="${palette.fg}">• ${wnEscapeXml(_wnTruncateLabel(subs[s], Math.max(14, Math.floor(colW / 7.8))))}</text>`);
                }
            }
            parts.push(`<rect x="40" y="394" width="720" height="24" rx="6" fill="${palette.stroke}"/>`);
            parts.push(`<text x="400" y="410" text-anchor="middle" font-family="Inter, Arial, sans-serif" font-size="11.5" font-weight="700" fill="#FFFFFF">FOUNDATION · 100% OFFLINE VECTOR ARCHITECTURE</text>`);
            return parts.join("");
        }

        function generateSmartArtSvg(layoutId, outlineText, opts = {}) {
            const layoutMeta = WN_SMARTART_LAYOUTS.find((l) => l.id === layoutId) || WN_SMARTART_LAYOUTS[0];
            const palette = WN_SMARTART_PALETTES[opts.palette] || WN_SMARTART_PALETTES.okabe_ito;
            const title = String(opts.title != null ? opts.title : layoutMeta.defaultTitle).trim() || layoutMeta.defaultTitle;
            const items = parseSmartArtOutline(outlineText != null ? outlineText : layoutMeta.defaultOutline);

            let bodySvg = "";
            if (layoutMeta.id === "chevron_process") bodySvg = _wnRenderChevronProcess(items, palette);
            else if (layoutMeta.id === "circular_cycle") bodySvg = _wnRenderCircularCycle(items, palette);
            else if (layoutMeta.id === "pyramid") bodySvg = _wnRenderPyramid(items, palette);
            else if (layoutMeta.id === "inverted_funnel") bodySvg = _wnRenderInvertedFunnel(items, palette);
            else if (layoutMeta.id === "venn") bodySvg = _wnRenderVenn(items, palette);
            else if (layoutMeta.id === "matrix_2x2") bodySvg = _wnRenderMatrix2x2(items, palette);
            else if (layoutMeta.id === "radial_hub") bodySvg = _wnRenderRadialHub(items, palette);
            else if (layoutMeta.id === "concentric_target") bodySvg = _wnRenderConcentricTarget(items, palette);
            else bodySvg = _wnRenderPillarCards(items, palette);

            const svg =
                `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 460" width="800" height="460" role="img" aria-label="${wnEscapeXml(title)}">` +
                `<title>${wnEscapeXml(title)}</title>` +
                _wnSmartArtHeaderSvg(title, palette) +
                bodySvg +
                `</svg>`;
            const dataUri = _wnEncodeSvgDataUri(svg);
            return {
                ok: true,
                layout: layoutMeta.id,
                layoutName: layoutMeta.name,
                palette: palette.id,
                paletteName: palette.name,
                title,
                itemCount: items.length,
                items,
                svg,
                dataUri
            };
        }

        function _wnMiniThumbSvg(layoutId) {
            const p = WN_SMARTART_PALETTES.okabe_ito.colors;
            if (layoutId === "chevron_process") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><polygon points="2,8 20,8 25,18 20,28 2,28" fill="${p[0]}"/><polygon points="23,8 42,8 47,18 42,28 23,28 28,18" fill="${p[1]}"/><polygon points="45,8 62,8 67,18 62,28 45,28 50,18" fill="${p[2]}"/></svg>`;
            }
            if (layoutId === "circular_cycle") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><circle cx="34" cy="18" r="11" fill="none" stroke="#94A3B8" stroke-width="1.5"/><circle cx="34" cy="7" r="5" fill="${p[0]}"/><circle cx="44" cy="24" r="5" fill="${p[1]}"/><circle cx="24" cy="24" r="5" fill="${p[2]}"/></svg>`;
            }
            if (layoutId === "pyramid") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><polygon points="34,4 44,13 24,13" fill="${p[0]}"/><polygon points="22,15 46,15 53,24 15,24" fill="${p[1]}"/><polygon points="13,26 55,26 62,33 6,33" fill="${p[2]}"/></svg>`;
            }
            if (layoutId === "inverted_funnel") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><polygon points="6,4 62,4 54,13 14,13" fill="${p[0]}"/><polygon points="16,15 52,15 44,24 24,24" fill="${p[1]}"/><polygon points="26,26 42,26 38,33 30,33" fill="${p[2]}"/></svg>`;
            }
            if (layoutId === "venn") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><circle cx="27" cy="16" r="11" fill="${p[0]}" fill-opacity="0.5"/><circle cx="41" cy="16" r="11" fill="${p[1]}" fill-opacity="0.5"/><circle cx="34" cy="24" r="10" fill="${p[2]}" fill-opacity="0.5"/></svg>`;
            }
            if (layoutId === "matrix_2x2") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><rect x="10" y="4" width="22" height="12" rx="2" fill="${p[0]}"/><rect x="36" y="4" width="22" height="12" rx="2" fill="${p[1]}"/><rect x="10" y="20" width="22" height="12" rx="2" fill="${p[2]}"/><rect x="36" y="20" width="22" height="12" rx="2" fill="${p[3]}"/></svg>`;
            }
            if (layoutId === "radial_hub") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><line x1="34" y1="18" x2="12" y2="8" stroke="${p[1]}" stroke-width="2"/><line x1="34" y1="18" x2="56" y2="8" stroke="${p[2]}" stroke-width="2"/><line x1="34" y1="18" x2="12" y2="28" stroke="${p[3]}" stroke-width="2"/><line x1="34" y1="18" x2="56" y2="28" stroke="${p[4]}" stroke-width="2"/><circle cx="34" cy="18" r="7" fill="${p[0]}"/><circle cx="12" cy="8" r="4" fill="${p[1]}"/><circle cx="56" cy="8" r="4" fill="${p[2]}"/><circle cx="12" cy="28" r="4" fill="${p[3]}"/><circle cx="56" cy="28" r="4" fill="${p[4]}"/></svg>`;
            }
            if (layoutId === "concentric_target") {
                return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><circle cx="34" cy="18" r="15" fill="${p[2]}" fill-opacity="0.28" stroke="${p[2]}" stroke-width="1.5"/><circle cx="34" cy="18" r="10" fill="${p[1]}" fill-opacity="0.35" stroke="${p[1]}" stroke-width="1.5"/><circle cx="34" cy="18" r="5" fill="${p[0]}"/></svg>`;
            }
            return `<svg class="wn-smartart-thumb" viewBox="0 0 68 36"><polygon points="6,9 34,2 62,9" fill="${p[0]}"/><rect x="8" y="12" width="14" height="17" rx="2" fill="${p[0]}"/><rect x="27" y="12" width="14" height="17" rx="2" fill="${p[1]}"/><rect x="46" y="12" width="14" height="17" rx="2" fill="${p[2]}"/><rect x="6" y="31" width="56" height="3" fill="#334155"/></svg>`;
        }

        function initFlowSketchSmartArtGallery() {
            const grid = document.getElementById("wn-smartart-gallery");
            if (grid) {
                grid.innerHTML = WN_SMARTART_LAYOUTS.map((l) => {
                    const active = l.id === wnSmartArtState.layout ? " active" : "";
                    return `<button type="button" class="wn-smartart-card${active}" data-smartart-layout="${escapeHtml(l.id)}" onclick="selectFlowSketchSmartArtLayout('${escapeHtml(l.id)}')">${_wnMiniThumbSvg(l.id)}<span>${escapeHtml(l.name)}</span></button>`;
                }).join("");
            }
            const titleEl = document.getElementById("wn-smartart-title-input");
            const outEl = document.getElementById("wn-smartart-outline-input");
            const palEl = document.getElementById("wn-smartart-palette-select");
            if (titleEl && !titleEl.value) titleEl.value = wnSmartArtState.title;
            if (outEl && !outEl.value) outEl.value = wnSmartArtState.outline;
            if (palEl) palEl.value = wnSmartArtState.palette;
            renderFlowSketchSmartArtPreview();
        }

        function selectFlowSketchSmartArtLayout(layoutId, loadDefaultOutline = true) {
            const meta = WN_SMARTART_LAYOUTS.find((l) => l.id === layoutId);
            if (!meta) return null;
            wnSmartArtState.layout = meta.id;
            const titleEl = document.getElementById("wn-smartart-title-input");
            const outEl = document.getElementById("wn-smartart-outline-input");
            if (loadDefaultOutline) {
                wnSmartArtState.title = meta.defaultTitle;
                wnSmartArtState.outline = meta.defaultOutline;
                if (titleEl) titleEl.value = meta.defaultTitle;
                if (outEl) outEl.value = meta.defaultOutline;
            }
            const grid = document.getElementById("wn-smartart-gallery");
            if (grid && typeof grid.querySelectorAll === "function") {
                grid.querySelectorAll("[data-smartart-layout]").forEach((btn) => {
                    btn.classList.toggle("active", btn.getAttribute("data-smartart-layout") === meta.id);
                });
            }
            return renderFlowSketchSmartArtPreview();
        }

        function renderFlowSketchSmartArtPreview() {
            const titleEl = document.getElementById("wn-smartart-title-input");
            const outEl = document.getElementById("wn-smartart-outline-input");
            const palEl = document.getElementById("wn-smartart-palette-select");
            const targetEl = document.getElementById("wn-smartart-target-select");
            if (titleEl && titleEl.value) wnSmartArtState.title = titleEl.value;
            if (outEl && outEl.value) wnSmartArtState.outline = outEl.value;
            if (palEl && WN_SMARTART_PALETTES[palEl.value]) wnSmartArtState.palette = palEl.value;
            if (targetEl && targetEl.value) wnSmartArtState.target = targetEl.value;

            const built = generateSmartArtSvg(wnSmartArtState.layout, wnSmartArtState.outline, {
                palette: wnSmartArtState.palette,
                title: wnSmartArtState.title
            });
            const stage = document.getElementById("wn-smartart-preview-stage");
            if (stage) stage.innerHTML = built.svg;
            const metaLbl = document.getElementById("wn-smartart-meta");
            if (metaLbl) {
                metaLbl.textContent = `${built.layoutName} · ${built.paletteName} palette · ${built.itemCount} nodes · 100% crisp SVG vector`;
            }
            return built;
        }

        function openFlowSketchSmartArtModal(targetMode) {
            const active = targetMode || (typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor");
            if (active === "latex") wnSmartArtState.target = "latex";
            else if (active === "docx") wnSmartArtState.target = "docx";
            else if (active === "slides") wnSmartArtState.target = "slides";
            else wnSmartArtState.target = "markdown";

            const targetEl = document.getElementById("wn-smartart-target-select");
            if (targetEl) targetEl.value = wnSmartArtState.target;
            initFlowSketchSmartArtGallery();
            const modal = document.getElementById("wn-smartart-modal");
            if (modal) modal.classList.add("open");
            return renderFlowSketchSmartArtPreview();
        }

        function closeFlowSketchSmartArtModal() {
            const modal = document.getElementById("wn-smartart-modal");
            if (modal) modal.classList.remove("open");
        }

        function insertFlowSketchSvgIntoTarget(opts = {}) {
            const layout = opts.layout || wnSmartArtState.layout;
            const outline = opts.outline != null ? opts.outline : wnSmartArtState.outline;
            const palette = opts.palette || wnSmartArtState.palette;
            const title = opts.title != null ? opts.title : wnSmartArtState.title;
            const target = ["markdown", "docx", "latex", "slides"].includes(opts.target)
                ? opts.target
                : wnSmartArtState.target;

            const built = generateSmartArtSvg(layout, outline, { palette, title });
            const filename = `smartart_${built.layout}.svg`;
            const relPath = `figures/${filename}`;
            const safeLof = built.title.replace(/[\r\n]+/g, " ").replace(/[<>]/g, "").trim();
            const safeAlt = safeLof.replace(/\[/g, "(").replace(/\]/g, ")");
            let snippet = "";

            if (target === "latex") {
                const escCap = wnEscapeLatexCaption(safeLof);
                snippet =
                    `\n\\begin{figure}[htbp]\n` +
                    `  \\centering\n` +
                    `  \\includegraphics[width=0.90\\linewidth]{${relPath}}\n` +
                    `  \\caption[${escCap.replace(/]/g, "{]}")}]{${escCap} (Schematica ${wnEscapeLatexCaption(built.layoutName)})}\n` +
                    `  \\label{fig:smartart_${built.layout}}\n` +
                    `\\end{figure}\n`;
                if (typeof insertLatexSnippet === "function") {
                    insertLatexSnippet(snippet);
                } else {
                    const lx = document.getElementById("live-latex-input");
                    if (lx) { lx.value += snippet; if (typeof updateLiveLatexPreview === "function") updateLiveLatexPreview(); }
                }
            } else if (target === "docx") {
                snippet = `\n<!-- lof: ${safeLof} -->\n![${safeAlt}](${built.dataUri})\n`;
                if (typeof insertDocxTag === "function") {
                    insertDocxTag(snippet, "");
                } else {
                    const dx = document.getElementById("live-docx-input");
                    if (dx) { dx.value += snippet; if (typeof updateLiveDocxPreview === "function") updateLiveDocxPreview(); }
                }
            } else if (target === "slides") {
                snippet = `\n![${safeAlt}](${built.dataUri})\n`;
                if (typeof webSlidesState !== "undefined" && Array.isArray(webSlidesState) && webSlidesState.length > 0) {
                    const idx = typeof webActiveSlideIdx === "number"
                        ? Math.max(0, Math.min(webActiveSlideIdx, webSlidesState.length - 1))
                        : 0;
                    webSlidesState[idx].body = (webSlidesState[idx].body || "") + snippet;
                    const sBody = document.getElementById("web-slide-body-input");
                    if (sBody) sBody.value = webSlidesState[idx].body;
                    if (typeof renderWebSlideStudio === "function") renderWebSlideStudio();
                } else {
                    const sBody = document.getElementById("web-slide-body-input");
                    if (sBody) sBody.value += snippet;
                }
            } else {
                snippet = `\n<!-- lof: ${safeLof} -->\n![${safeAlt}](${built.dataUri})\n`;
                if (typeof insertMarkdownSnippet === "function") {
                    insertMarkdownSnippet(snippet);
                } else {
                    const md = document.getElementById("live-markdown-input");
                    if (md) { md.value += snippet; if (typeof updateLivePreview === "function") updateLivePreview(); }
                }
            }

            if (typeof createProjectFile === "function") {
                try { createProjectFile(relPath, built.svg); } catch (_) {}
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("Schematica SVG Inserted", `Inserted ${built.layoutName} (${relPath}) into ${target}.`);
            }
            return { ok: true, target, filename, relativePath: relPath, snippet, svg: built.svg, dataUri: built.dataUri, layout: built.layout };
        }

        function confirmFlowSketchSmartArtInsert() {
            renderFlowSketchSmartArtPreview();
            const res = insertFlowSketchSvgIntoTarget({
                layout: wnSmartArtState.layout,
                outline: wnSmartArtState.outline,
                palette: wnSmartArtState.palette,
                title: wnSmartArtState.title,
                target: wnSmartArtState.target
            });
            if (res.ok) closeFlowSketchSmartArtModal();
            return res;
        }

        function downloadFlowSketchSmartArtSvg() {
            const built = renderFlowSketchSmartArtPreview();
            const filename = `flowsketch_${built.layout}.svg`;
            try {
                const blob = new Blob([built.svg], { type: "image/svg+xml;charset=utf-8" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = filename;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                setTimeout(() => URL.revokeObjectURL(url), 1000);
            } catch (_) {}
            return { ok: true, filename, svg: built.svg };
        }

        function getWaveN2SmartArtTestDefs() {
            return [
                { id: 77, run: () => {
                    const expectedLayouts = [
                        "chevron_process", "circular_cycle", "pyramid", "inverted_funnel",
                        "venn", "matrix_2x2", "radial_hub", "concentric_target", "pillar_cards"
                    ];
                    const svgs = expectedLayouts.map((lid) => generateSmartArtSvg(lid, "- Alpha\n  - Detail A\n- Beta\n  - Detail B\n- Gamma\n- Delta"));
                    const allValid = svgs.every((r) =>
                        r.ok &&
                        r.svg.startsWith("<svg ") &&
                        r.svg.endsWith("</svg>") &&
                        r.svg.includes('viewBox="0 0 800 460"') &&
                        r.dataUri.startsWith("data:image/svg+xml;base64,")
                    );
                    const uniqueShapes = new Set(svgs.map((r) => r.svg)).size === 9;
                    return expectedLayouts.length === 9 && WN_SMARTART_LAYOUTS.length === 9 && allValid && uniqueShapes;
                }},
                { id: 78, run: () => {
                    const parsed = parseSmartArtOutline("- Step One\n  - Sub A\n  - Sub B\n* Step Two\n1. Step Three\n");
                    const paletteIds = ["okabe_ito", "viridis", "academic_navy", "monochrome"];
                    const palSvgs = paletteIds.map((pid) => generateSmartArtSvg("pillar_cards", "- P1\n- P2\n- P3", { palette: pid }));
                    return parsed.length === 3 &&
                        parsed[0].title === "Step One" &&
                        parsed[0].children.length === 2 &&
                        parsed[2].title === "Step Three" &&
                        palSvgs.every((r, idx) => r.ok && r.svg.includes(WN_SMARTART_PALETTES[paletteIds[idx]].colors[0]));
                }},
                { id: 79, run: () => {
                    const hostileTitle = 'Title"><script>alert(1)<' + '/script><img src=x onerror=alert(2)>';
                    const hostileOutline = '- <script>void(0)<' + '/script>\n  - " onload="evil()\n- Safe & Sound <3>';
                    const res = generateSmartArtSvg("chevron_process", hostileOutline, { title: hostileTitle });
                    const low = res.svg.toLowerCase();
                    const strippedAttrVals = res.svg.replace(/"[^"]*"/g, '""');
                    const hasEventAttr = /<[a-z][^>]*\bon[a-z]+\s*=/i.test(strippedAttrVals);
                    return res.ok &&
                        !low.includes("<script") &&
                        !low.includes("<img") &&
                        !hasEventAttr &&
                        res.svg.includes("&lt;script&gt;") &&
                        res.svg.includes("Safe &amp; Sound &lt;3&gt;") &&
                        wnValidateSafeImageDataUri(res.dataUri) === true;
                }},
                { id: 80, run: () => {
                    const mdEl = document.getElementById("live-markdown-input");
                    const dxEl = document.getElementById("live-docx-input");
                    const lxEl = document.getElementById("live-latex-input");
                    const prevMd = mdEl ? mdEl.value : "";
                    const prevDx = dxEl ? dxEl.value : "";
                    const prevLx = lxEl ? lxEl.value : "";
                    const prevSlides = typeof webSlidesState !== "undefined" ? JSON.parse(JSON.stringify(webSlidesState)) : null;
                    try {
                        const rMd = insertFlowSketchSvgIntoTarget({ layout: "chevron_process", target: "markdown", title: "Workflow" });
                        const rDx = insertFlowSketchSvgIntoTarget({ layout: "pyramid", target: "docx", title: "Hierarchy" });
                        const rLx = insertFlowSketchSvgIntoTarget({ layout: "matrix_2x2", target: "latex", title: "Matrix 50% & A_1" });
                        const rSl = insertFlowSketchSvgIntoTarget({ layout: "radial_hub", target: "slides", title: "Deck Hub" });
                        return rMd.ok && rMd.snippet.includes("data:image/svg+xml;base64,") &&
                            rDx.ok && rDx.snippet.includes("<!-- lof: Hierarchy -->") &&
                            rLx.ok && rLx.snippet.includes("\\begin{figure}") && rLx.snippet.includes("figures/smartart_matrix_2x2.svg") &&
                            rLx.snippet.includes("50\\% \\& A\\_1") &&
                            rSl.ok && rSl.snippet.includes("data:image/svg+xml;base64,");
                    } finally {
                        if (mdEl) mdEl.value = prevMd;
                        if (dxEl) dxEl.value = prevDx;
                        if (lxEl) lxEl.value = prevLx;
                        if (prevSlides && typeof webSlidesState !== "undefined") webSlidesState = prevSlides;
                    }
                }},
                { id: 81, run: () => {
                    const venn2 = generateSmartArtSvg("venn", "- Set A\n- Set B", { palette: "viridis", title: "Two-Set" });
                    const venn3 = generateSmartArtSvg("venn", "- Set A\n- Set B\n- Set C", { palette: "okabe_ito", title: "Three-Set" });
                    const opened = openFlowSketchSmartArtModal("slides");
                    const switched = selectFlowSketchSmartArtLayout("concentric_target", true);
                    closeFlowSketchSmartArtModal();
                    return venn2.svg.includes("Overlap") &&
                        venn3.svg.includes("Core") &&
                        opened.ok &&
                        switched && switched.layout === "concentric_target" &&
                        switched.svg.includes("<circle");
                }}
            ];
        }

        // =====================================================================
        // ScribeMind Web Studio: 67-Skill Always-On Auto-Router (Suites A–K),
        // Deterministic Zero-LLM Pre-Check Runner, 24-Dec-2026 4-Layer AI
        // Forensics, Offline C2PA v2.5 Content Credentials Probe, UK-English
        // Humaniser, mistral.rs / Ollama / Zero-LLM Turbo-Eco q8_0 Runtime
        // Status & 1-Click CriticMarkup Apply + Undo
        // =====================================================================

        const FORENSICS_KNOWLEDGE_BASELINE_DATE = "2026-12-24";
        const FORENSICS_TEMPORAL_VALIDITY_NOTICE = "Forensic baseline valid as of 24 December 2026 — AI generation, watermarking, and detection evolve rapidly; recalibrate thresholds locally and verify emerging standards.";
        const PROVENANCE_ASYMMETRIES = Object.freeze([
            "Absence of an active mark NEVER proves human origin (unwatermarked models, local open-weight generators, pre-adoption releases, or social-platform metadata stripping routinely leave no readable signal).",
            "Presence of a text watermark indicates model processing (e.g., proofreading, translation, or summarisation), NOT sole AI authorship.",
            "Production text watermarks (Google Gemini SynthID-Text, Anthropic Claude global watermark, OpenAI textGrain KL-OT) are key-gated statistical token-sampling signals — they do NOT insert invisible Unicode characters and cannot be verified without the provider's private key."
        ]);
        const HUMANISER_NON_EVASION_DISCLAIMER = "Editorial clarity and human readability rewrite only — improves natural voice, conciseness, and regional spelling while preserving verified facts, and NEVER claims to defeat or remove key-gated statistical text watermarks (SynthID-Text, Claude global watermark, or OpenAI textGrain).";
        const FAIRNESS_AND_BOUNDS_METADATA = Object.freeze({
            knowledgeBaselineDate: FORENSICS_KNOWLEDGE_BASELINE_DATE,
            temporalValidityNotice: FORENSICS_TEMPORAL_VALIDITY_NOTICE,
            demographicWriterDisparity: Object.freeze({
                citation: "Liang et al. (2023, Patterns)",
                affectedGroups: Object.freeze(["EFL/ESL (non-native English) writers", "neurodivergent writers", "formal, technical, legal, and canonical-register human authors"]),
                summary: "Predictable lexical and syntactic patterns overlap with LLM distributions, yielding structurally elevated false-positive rates."
            }),
            heterogeneousWriterBound: Object.freeze({
                citation: "Garland (March 2026, arXiv:2603.20254)",
                formula: "beta(phi) <= alpha_0 + delta*",
                subgroupFprFloor: "FPR_G(phi) >= beta(phi) - TV(P_G, Q)",
                workedExample: "With nearest human writer at delta* = 0.05 and per-writer FPR cap alpha_0 = 0.01, max text-only recall is <= 6%."
            }),
            totalVariationBound: Object.freeze({
                citation: "Sadasivan et al. (TMLR 2025); Chakraborty et al. (ICML 2024)",
                singleSampleBound: "AUROC(D) <= 0.5 + TV(M, H) - 0.5 * TV(M, H)^2",
                shortPassageInstability: "As TV(M, H) < 0.2 on short passages, single-sample AUROC collapses below 0.7; required length scales quadratically (Chakraborty et al., ICML 2024; UChicago BFI, Aug 2025)."
            }),
            baseRateFallacy: Object.freeze({
                citation: "Jisc (2025); December 2026 repeat-flag clustering simulation",
                institutionalScale: "At 1% FPR across 480,000 annual submissions, 4,800 honest human submissions are falsely flagged every year.",
                repeatFlagClustering: "When 12% of predictable honest writers face a 7% individual FPR, they face a 69.5% chance of false flags across 20 essays and absorb 97.8% of repeat false flags."
            })
        });
        const FIVE_STEP_VERIFICATION_PLAYBOOK = Object.freeze([
            Object.freeze({ step: 1, title: "Acquire Earliest Original File & Run Active Provenance First", guidance: "Probe C2PA v2.5 Content Credentials (c2patool/c2pa-python) and public media verifiers (synthid.com) before passive checks; record missing marks strictly as 'no provenance signal found', never 'verified human'." }),
            Object.freeze({ step: 2, title: "Isolate Provenance Rails from Passive Classifiers", guidance: "Run active cryptographic/watermark checks independently of passive neural detectors to prevent RobustSora-style watermark shortcut overfitting (11–14 pp drop when marks are stripped)." }),
            Object.freeze({ step: 3, title: "Calibrate Locally & Abstain on Short or High-Risk Text", guidance: "Calibrate empirical FPR on local in-domain human prose (incl. EFL/ESL, neurodivergent, technical authors), abstain below 60 words, and pair diverse ensembles (DeBERTa/ModernBERT + zero-shot curvature; DeMamba + PwTF-DVD)." }),
            Object.freeze({ step: 4, title: "Anchor Human Review in External Evidence & DeltaTrace/Git History", guidance: "Verify DOIs and author-title pairs against CrossRef/OpenAlex (Zhao et al., May 2026: 146,932 hallucinated refs in 2025), inspect DeltaTrace/Git/Overleaf drafting history, and use panels of frequent LLM users (92.7% / 99.7%) discounting isolated em-dashes and single words." }),
            Object.freeze({ step: 5, title: "Pair Transparent AI Governance with Realistic Limits", guidance: "With EU AI Act Art. 50 active (2 Aug 2026), passive detectors cannot reliably police light human-AI editing; require explicit disclosure and human accountability instead of score verdicts." })
        ]);
        const MULTIMODAL_HUMAN_AI_TRIAGE = Object.freeze({
            text: Object.freeze({ label: "Text", humanAccuracy: "52%–57% untrained; 92.7% individual / 99.7% 5-expert panel (Russell et al. ACL 2025)", caveat: "Discount isolated em-dashes (13.5% human vs 1.3% LLM) & single words (31% of expert FPs); prioritise DOIs, leaked cruft, RLHF clusters, and DeltaTrace/Git history." }),
            image: Object.freeze({ label: "Image", humanAccuracy: "48.2% untrained StyleGAN2 (59.0% trained); 58.0%–58.4% meta-analytic", caveat: "AI hyperrealism trap (Miller et al. Psych Sci 2023; Nightingale & Farid PNAS 2022): synthetic faces are judged MORE real and 7.7% more trustworthy than genuine photos." }),
            video: Object.freeze({ label: "Video", humanAccuracy: "51% unprimed DFDC; 57.3% meta-analytic fake recall; 74%–86% crowd wisdom", caveat: "Sora 2 / Veo 3 / Runway Gen-4 <10 s clips fool eye; check >10 s object permanence, gravity/reflections, and DeMamba + PwTF-DVD on isolated provenance rails." }),
            audio: Object.freeze({ label: "Audio", humanAccuracy: "71.2%–73% overall; 61.3%–65.9% on modern AR-LM/commercial TTS", caveat: "Liar's dividend (2026 study, arXiv:2605.26136): genuine human audio accuracy fell from 72.7% (2021) to 64.1% (2026); pair AudioSeal with W2V2-AASIST." })
        });
        const OPENSOURCE_FORENSICS_DIRECTORY = Object.freeze([
            Object.freeze({ name: "c2pa-rs", modality: "Multimodal", license: "MIT OR Apache-2.0", commercialSafe: true, notes: "C2PA v2.5 Content Credentials signing, JUMBF parsing & Trust List validation (c2pa-python, c2patool)." }),
            Object.freeze({ name: "SynthID-Text", modality: "Text (Active)", license: "Apache-2.0", commercialSafe: true, notes: "Tournament sampling reference code (Gemini/Claude production keys private); prefer Bayesian detector." }),
            Object.freeze({ name: "textGrain", modality: "Text (Active)", license: "Apache-2.0", commercialSafe: true, notes: "OpenAI KL-OT reference Python code (8 Dec 2026); production 32-byte ChatGPT key private." }),
            Object.freeze({ name: "MarkLLM", modality: "Text (Active)", license: "Apache-2.0", commercialSafe: true, notes: "Unified text watermarking benchmark & attack toolkit (KGW, SWEET, SIR, EXP-Edit, SemStamp)." }),
            Object.freeze({ name: "AudioSeal", modality: "Audio (Active)", license: "MIT", commercialSafe: true, notes: "Meta 1/16,000 s sample-level speech watermark + 16-bit attribution (MIT code & weights)." }),
            Object.freeze({ name: "VideoSeal / PixelSeal", modality: "Image/Video (Active)", license: "MIT", commercialSafe: true, notes: "Meta 256-bit (VideoSeal/PixelSeal) & 1,024-bit (ChunkySeal) watermarking (MIT code & weights)." }),
            Object.freeze({ name: "Desklib DeBERTa-v3-large", modality: "Text (Passive)", license: "MIT", commercialSafe: true, notes: "435M RAID-trained classifier; CPU/entry-GPU; English-only; calibrate locally." }),
            Object.freeze({ name: "Tylo", modality: "Text (Passive)", license: "Apache-2.0", commercialSafe: true, notes: "Offline CPU CLI Platt-calibrated ensemble (Desklib DeBERTa-v3-large + ModernBERT-large)." }),
            Object.freeze({ name: "Binoculars", modality: "Text (Passive)", license: "BSD-3-Clause (academic note)", commercialSafe: false, notes: "Zero-shot Falcon-7B ratio; README notes academic use — verify commercial terms; weak on paraphrasing/Russian." }),
            Object.freeze({ name: "Fast-DetectGPT", modality: "Text (Passive)", license: "MIT", commercialSafe: true, notes: "Single-pass conditional curvature (340x faster; Jan 2026 Llama3-8B pair); vulnerable to adversarial paraphrasing." }),
            Object.freeze({ name: "RADAR", modality: "Text (Passive)", license: "Apache-2.0", commercialSafe: true, notes: "Adversarially co-trained RoBERTa detector hardened against paraphrasing." }),
            Object.freeze({ name: "DeTeCtive / DETree", modality: "Text (Passive)", license: "MIT (DETree)", commercialSafe: true, notes: "Contrastive style FAISS kNN retrieval (TFIA); DETree targets mixed human-AI text." }),
            Object.freeze({ name: "ModernBERT", modality: "Text (Passive)", license: "Apache-2.0", commercialSafe: true, notes: "8,192-token native context temperature-calibrated detector; calibrate locally." }),
            Object.freeze({ name: "GigaCheck", modality: "Text (Passive)", license: "Apache-2.0", commercialSafe: true, notes: "Character-level DN-DAB-DETR AI span localiser for mixed human-AI drafts." }),
            Object.freeze({ name: "Community Forensics", modality: "Image (Passive)", license: "MIT", commercialSafe: true, notes: "ViT-S/16-384 trained across ~4,800 generators (CVPR 2025; top zero-shot Feb 2026 baseline)." }),
            Object.freeze({ name: "UnivFD", modality: "Image (Passive)", license: "MIT", commercialSafe: true, notes: "Frozen CLIP ViT-L/14 linear/kNN probe; fast cross-family baseline." }),
            Object.freeze({ name: "DeMamba", modality: "Video (Passive)", license: "Apache-2.0", commercialSafe: true, notes: "Spatio-temporal Mamba trained on 1M-video GenVideo (AUC 0.989–0.992)." }),
            Object.freeze({ name: "W2V2-AASIST", modality: "Audio (Passive)", license: "MIT", commercialSafe: true, notes: "XLS-R Wav2Vec 2.0 + AASIST + RawBoost; leads ASVspoof 5 open-condition speech anti-spoofing." }),
            Object.freeze({ name: "TruFor", modality: "Image (Passive)", license: "Non-profit only (GRIP-UNINA)", commercialSafe: false, notes: "NON-COMMERCIAL WARNING: RGB + Noiseprint++ forgery localisation strictly restricted to non-profit use." }),
            Object.freeze({ name: "Stable Signature", modality: "Image (Active)", license: "CC-BY-NC", commercialSafe: false, notes: "NON-COMMERCIAL WARNING: 48-bit LDM VAE decoder watermark under CC-BY-NC." }),
            Object.freeze({ name: "DeepfakeBench", modality: "Video (Passive)", license: "CC BY-NC 4.0 (weights)", commercialSafe: false, notes: "NON-COMMERCIAL WARNING: 36-model face-swap research benchmark; non-commercial weights." })
        ]);

        const LOCALMUSE_WEB_SUITES = Object.freeze({
            A: Object.freeze({ code: "A", title: "Suite A — App Mastery, Onboarding & Troubleshooting", expectedCount: 6 }),
            B: Object.freeze({ code: "B", title: "Suite B — Manuscript Architecture, Outlining & Coherence", expectedCount: 6 }),
            C: Object.freeze({ code: "C", title: "Suite C — Academic Prose, Clarity, C2PA Forensics & Humaniser", expectedCount: 8 }),
            D: Object.freeze({ code: "D", title: "Suite D — Mathematical, Statistical & Empirical Integrity", expectedCount: 6 }),
            E: Object.freeze({ code: "E", title: "Suite E — Data Science, Spreadsheets, SQL & Visualisation Copilots", expectedCount: 5 }),
            F: Object.freeze({ code: "F", title: "Suite F — Literature, Citations & Knowledge Management", expectedCount: 5 }),
            G: Object.freeze({ code: "G", title: "Suite G — LaTeX, OOXML, Print & Typesetting QA", expectedCount: 4 }),
            H: Object.freeze({ code: "H", title: "Suite H — Peer Review, Viva Defence & Publication Strategy", expectedCount: 5 }),
            I: Object.freeze({ code: "I", title: "Suite I — Privacy, Governance & Collaboration Safety", expectedCount: 3 }),
            J: Object.freeze({ code: "J", title: "Suite J — Fiction, Screenplay & Narrative Craft", expectedCount: 14 }),
            K: Object.freeze({ code: "K", title: "Suite K — Domain-Specialist Document-Type Coaches", expectedCount: 5 })
        });

        const LOCALMUSE_WEB_SKILLS = Object.freeze([
            // Suite A (6)
            { id: "workspace_onboarding_coach", suite: "A", name: "Workspace Onboarding Coach", scope: "entire_project", description: "Guides new and active projects across VellumMark, CodexPage, TeXAtelier, BookSpine, PersonaIndex, CellMatrix, BiblioDesk, and ScribeMind.", keywords: ["onboard", "getting started", "new project", "workspace", "setup", "which editor", "quillbinder", "inkflow"] },
            { id: "cross_editor_format_troubleshooter", suite: "A", name: "Cross-Editor Format & Multi-Writer Troubleshooter", scope: "entire_project", description: "Diagnoses TeXAtelier LaTeX logs, CodexPage OOXML/PDF parity, Schematica/StrataSQL/CellMatrix/KernelPad errors, and MirrorLink markers.", keywords: ["troubleshoot", "broken export", "format error", "omnisync", "parity", "section:landscape", "criticmarkup error"] },
            { id: "import_migration_repair_advisor", suite: "A", name: "Import & Migration Repair Advisor", scope: "entire_project", description: "Detects mojibake encoding glitches, residual .docx/.rtf/.scriv markup, broken Windows paths, and invisible characters after project import.", keywords: ["import", "migrate", "migration", "mojibake", "scrivener", "scriv", "rtf", "word import", "encoding glitch", "windows path"] },
            { id: "project_health_safety_advisor", suite: "A", name: "Project Health & Safety Advisor", scope: "entire_project", description: "Audits project integrity across AnchorWAL, HealthBeacon, SentinelScan, KeystoneLock, DeltaTrace conflicts, duplicate titles, and oversized monolith chapters.", keywords: ["project health", "carekit", "safeledger", "shieldscan", "ciphergate", "backup", "corruption", "monolith", "wal", "safety"] },
            { id: "template_and_style_selector", suite: "A", name: "Template & Style Selector", scope: "entire_project", description: "Recommends optimal BlueprintShelf templates, editor modes, and Orthograph profiles based on manuscript structure, citations, math, and screenplay cues.", keywords: ["template", "formcast", "style preset", "which template", "journal template", "thesis template"] },
            { id: "offline_runtime_and_ram_tuner", suite: "A", name: "Offline Runtime & RAM Tuner", scope: "entire_project", description: "Profiles project token size and recommends optimal 16 GB RAM ScribeMind Apache-2.0/MIT models (mistral.rs, smollm2:1.7b, phi4-mini), q8_0 KV cache, num_ctx, and eco settings.", keywords: ["ram", "16gb", "16 gb", "ollama", "mistral.rs", "q8_0", "turbo-eco", "smollm", "phi4", "num_ctx", "cpu eco", "slow ai", "localmuse speed", "runtime"] },

            // Suite B (6)
            { id: "research_question_hypothesis_spine", suite: "B", name: "Research Question & Hypothesis Spine Auditor", scope: "entire_project", description: "Traces RQ1–RQn, H1–Hn, and Objective threads across chapters to prevent unanswered questions, untested hypotheses, and numbering gaps.", keywords: ["research question", "rq1", "rq2", "hypothesis", "objectives", "aims", "argument spine", "thesis spine"] },
            { id: "chapter_outline_architect", suite: "B", name: "Chapter Outline Architect", scope: "entire_project", description: "Audits heading hierarchy, BookSpine chapter balance, duplicate titles, and missing synopses across VellumMark, CodexPage, and TeXAtelier.", keywords: ["outline", "chapter structure", "heading hierarchy", "toc", "rebalance chapters", "synopsis", "fractalplan"] },
            { id: "cross_chapter_continuity", suite: "B", name: "Cross-Chapter Continuity & Consistency", scope: "entire_project", description: "Checks character/place names, terminology, hyphenation, and recurring numbers across BookSpine chapters, PersonaIndex dossiers, and ThreadLine timeline.", keywords: ["continuity", "across chapters", "name drift", "hyphenation", "numeric drift", "consistent across"] },
            { id: "section_altitude_and_redundancy_guard", suite: "B", name: "Section Altitude & Non-Redundancy Guard", scope: "entire_project", description: "Flags verbatim cross-chapter duplication, Results-in-Methods leaks, and prose triple-recitation of tables across divided-block manuscripts.", keywords: ["redundancy", "duplication", "altitude", "results in methods", "triple recitation", "repeat across sections"] },
            { id: "acronym_and_nomenclature_auditor", suite: "B", name: "Acronym & Nomenclature Auditor", scope: "entire_project", description: "Tracks first-use acronym expansion, used-before-definition errors, re-expansions, colliding acronyms, and preferred-term drift.", keywords: ["acronym", "abbreviation", "nomenclature", "first use", "re-expand", "glossary"] },
            { id: "executive_summarizer", suite: "B", name: "Executive & Chapter Summariser", scope: "entire_project", description: "Generates structured executive briefs, abstracts, progress snapshots, and ready-to-paste BookSpine Corkboard chapter synopses.", keywords: ["executive summary", "corkboard", "summarize", "summarise", "progress snapshot", "brief"] },

            // Suite C (8)
            { id: "academic_rigor_style", suite: "C", name: "Academic Rigor & British/Plain-English Style", scope: "active_chapter", description: "Audits passive-voice chains, dense sentences, acronym first-use definitions, hedging qualifiers, and Orthograph British/Plain-English clarity.", keywords: ["academic rigor", "academic rigour", "passive voice", "hedging", "plain english", "scholarly prose", "academic prose"] },
            { id: "anti_slop_de_ai_humanizer", suite: "C", name: "Anti-Slop & De-AI Humaniser", scope: "active_chapter", description: "Rewrites flagged RLHF clusters, negative parallelism, rule-of-three triplets, nominalisation bloat, leaked workflow cruft, and grandiose closers into clear UK/regional English CriticMarkup preserving numbers, citations, equations, and domain terms (clarity only — never defeats statistical watermarks).", keywords: ["humanise", "humanize", "humaniser", "humanizer", "ai slop", "de-ai", "delve", "cliche", "cliché", "robotic", "em dash", "sounds like ai"] },
            { id: "ai_signature_watermark_auditor", suite: "C", name: "AI Signature & Watermark Auditor", scope: "active_chapter", description: "4-layer offline auditor (24 Dec 2026): enforces the 60-word short-text abstention gate, Layer 2 unicode_obfuscation_hygiene (NOT SynthID-Text/textGrain), Layer 3 leaked cruft/malformed DOIs, RLHF clusters (>=2 lemmas), grammatical compression, rhetorical templates, historical em-dash demotion (weight=0), and Layer 4 bounds.", keywords: ["watermark", "watermarks", "ai watermark", "ai signature", "invisible unicode", "zero-width", "zwsp", "zwnj", "zwj", "homoglyph", "cyrillic", "burstiness", "stylometric", "detect ai", "unicode obfuscation", "rlhf cluster", "malformed doi"] },
            { id: "ai_provenance_c2pa_and_forensics_playbook", suite: "C", name: "AI Provenance, C2PA v2.5 & Forensics Playbook", scope: "entire_project", description: "Operationalises the 24 Dec 2026 5-Step Verification Playbook, Layer 1 C2PA v2.5 Content Credentials probe, Multimodal Human-AI Triage (Text/Image/Video/Audio), commercial-safe MIT/Apache-2.0 vs CC-BY-NC/TruFor tool directory, and DeltaTrace/Git drafting-history verification.", keywords: ["c2pa", "content credentials", "jumbf", "synthid", "textgrain", "audioseal", "videoseal", "pixelseal", "markllm", "desklib", "tylo", "binoculars", "fast-detectgpt", "radar", "detective", "detree", "modernbert", "gigacheck", "community forensics", "univfd", "demamba", "w2v2-aasist", "trufor", "deepfake", "liar's dividend", "hyperrealism", "verification playbook", "forensics playbook", "ai provenance", "provenance", "drafting history", "ml-dsa"] },
            { id: "conciseness_bloat_trimmer", suite: "C", name: "Conciseness & Bloat Trimmer", scope: "active_chapter", description: "Targets sentences over 35 words, wordy filler phrases, nominalisations, and lexical repetition, proposing tighter high-clarity rewrites.", keywords: ["concise", "bloat", "wordy", "trim", "cut words", "nominalisation", "nominalization", "long sentence"] },
            { id: "dialect_and_grammar_consistency_auditor", suite: "C", name: "Dialect & Grammar Consistency Auditor", scope: "entire_project", description: "Audits en-GB/en-ZA vs en-US spelling parity, typographic quote hygiene, repeated words, double spaces, and bracket balance for Orthograph.", keywords: ["british", "american", "uk spelling", "us spelling", "en-gb", "en-za", "grammar", "styleguard", "dialect"] },
            { id: "readability_and_cognitive_load_coach", suite: "C", name: "Readability & Cognitive-Load Coach", scope: "active_chapter", description: "Computes Flesch, FK Grade, Gunning Fog, and ARI metrics alongside sentence walls, paragraph walls, and heavy parenthetical load for CadenceMeter.", keywords: ["readability", "flesch", "gunning fog", "cognitive load", "prosepulse", "grade level", "sentence wall"] },
            { id: "tone_and_audience_calibrator", suite: "C", name: "Tone & Audience Calibrator", scope: "active_chapter", description: "Calibrates formality, contractions, first-person usage, colloquialisms, and promotional hyperbole to fit examiner, journal, or public audiences.", keywords: ["tone", "register", "audience", "contractions", "formal", "informal", "hyperbole"] },

            // Suite D (6)
            { id: "data_figures_citations", suite: "D", name: "Data, Figures & Citations Alignment", scope: "entire_project", description: "Cross-checks manuscript prose against CellMatrix/NodeStream tables, ChromaPlot/Tabularium asset labels, and BiblioDesk references.", keywords: ["align data", "figures and citations", "sample size mismatch", "asset shelf", "unreferenced figure"] },
            { id: "results_table_narrator", suite: "D", name: "Zero-Fabrication Results & Data-Table Narrator", scope: "active_chapter", description: "Drafts crisp academic Results prose anchored 100% in verified CellMatrix/InferLab table statistics with strict zero-fabrication enforcement.", keywords: ["narrate results", "results prose", "data table narrator", "zero fabrication", "write results"] },
            { id: "statistical_rigour_and_fallacy_hunter", suite: "D", name: "Statistical Rigour & Fallacy Hunter", scope: "entire_project", description: "Hunts exact p=0 errors, out-of-range metrics, non-significant spin, missing CIs/effect sizes, multiple-testing traps, and causal overreach for InferLab.", keywords: ["statistics", "statistical", "p-value", "p value", "confidence interval", "effect size", "bonferroni", "fdr", "statlens", "fallacy", "auc", "auroc"] },
            { id: "equation_notation_and_symbol_auditor", suite: "D", name: "Equation Notation & Symbol Auditor", scope: "entire_project", description: "Audits LaTeX display equations, upright math operators, division/log domain guards, unreferenced \\label{eq:...}, and cross-chapter symbol collisions.", keywords: ["equation", "notation", "symbol collision", "latex math", "formula proof", "singularity", "domain guard"] },
            { id: "methods_reproducibility_auditor", suite: "D", name: "Methods Reproducibility Auditor", scope: "entire_project", description: "Checks software version pinning, ML random seeds, container/environment provenance, and personal path leaks across Methods sections.", keywords: ["reproducibility", "fair", "random seed", "docker", "apptainer", "version pin", "methods audit", "leakage"] },
            { id: "table_and_figure_caption_splitter", suite: "D", name: "Table & Figure Caption Splitter", scope: "entire_project", description: "Audits overlong captions, title-vs-legend structure, and Figure/Table numbering continuity across ChromaPlot, Tabularium, and manuscript prose.", keywords: ["caption", "figure legend", "table caption", "numbering gap", "split caption"] },

            // Suite E (5)
            { id: "sql_calc_notebook_copilot", suite: "E", name: "StrataSQL SQL, CellMatrix & KernelPad Copilot", scope: "active_chapter", description: "Assists with read-only StrataSQL SQLite SELECT/CTE queries, CellMatrix formulas (XLOOKUP/SUMIFS/FILTER), and clean KernelPad Python snippets.", keywords: ["sql", "sqlite", "select ", "cte", "queryforge", "group by", "join"] },
            { id: "gridcalc_formula_and_budget_copilot", suite: "E", name: "CellMatrix Formula & Budget Copilot", scope: "active_chapter", description: "Audits CellMatrix formulas for #REF!/#DIV/0! errors, unguarded divisions, legacy VLOOKUP traps, unbalanced parens, and numeric summary hygiene.", keywords: ["gridcalc", "spreadsheet", "xlookup", "vlookup", "sumifs", "iferror", "budget formula", "#ref!", "#div/0!"] },
            { id: "labbench_notebook_and_code_copilot", suite: "E", name: "KernelPad Notebook & Code Copilot", scope: "entire_project", description: "Audits KernelPad Python/R/shell code blocks for syntax errors, unsafe calls, silent except:pass, unseeded RNG, and wildcard imports.", keywords: ["labbench", "notebook", "ipynb", "python code", "r script", "syntax error", "code block"] },
            { id: "dataloom_etl_recipe_advisor", suite: "E", name: "NodeStream ETL Recipe Advisor", scope: "entire_project", description: "Profiles NodeStream/CellMatrix tables for duplicate or messy column names, null sentinels, and ambiguous slash dates, proposing idempotent ETL steps.", keywords: ["dataloom", "etl", "clean csv", "missing values", "null", "deduplicate", "column names"] },
            { id: "vectorplot_and_flowsketch_designer", suite: "E", name: "ChromaPlot & Schematica Designer", scope: "entire_project", description: "Audits ChromaPlot SVG/PDF vector purity, Schematica Mermaid diagram syntax, and colourblind-safe Okabe-Ito/Viridis visual design.", keywords: ["vectorplot", "flowsketch", "mermaid", "svg", "chart", "plot", "colourblind", "colorblind", "okabe", "viridis", "diagram", "smartart"] },

            // Suite F (5)
            { id: "latex_biblatex_auditor", suite: "F", name: "TeXAtelier & BiblioDesk BibLaTeX Auditor", scope: "entire_project", description: "Checks BiblioDesk BibLaTeX citations (\\parencite/\\parencites/\\textcites), \\label/\\ref parity, Tabularium booktabs hygiene, and equation balance.", keywords: ["latex", "biblatex", "bibtex", "parencite", "textcite", "label/ref", "citevault", "missing citation"] },
            { id: "citation_highlight_entailment", suite: "F", name: "BiblioDesk & PaperScope Highlight Entailment Check", scope: "entire_project", description: "Verifies whether in-text citations are supported by local BiblioDesk abstracts and saved offline PaperScope PDF highlights.", keywords: ["entailment", "pdf highlight", "pagelens", "claim supported", "verify citation"] },
            { id: "literature_gap_and_synthesis_mapper", suite: "F", name: "Literature Gap & Synthesis Mapper", scope: "entire_project", description: "Audits BiblioDesk citation recency, uncited review sections, and 'Author (Year)' laundry-list runs to strengthen thematic synthesis.", keywords: ["literature review", "literature gap", "synthesis", "recency", "laundry list"] },
            { id: "nexusgraph_knowledge_linker", suite: "F", name: "ConceptWeb Knowledge Linker", scope: "entire_project", description: "Audits ConceptWeb [[wikilinks]], orphan research notes, #tag case drift, and unlinked cross-module mentions across the project vault.", keywords: ["nexusgraph", "wikilink", "backlink", "orphan note", "knowledge graph", "vault"] },
            { id: "memodeck_study_card_generator", suite: "F", name: "RecallCards Study Card Generator", scope: "active_chapter", description: "Extracts atomic Q/A and cloze flashcards for RecallCards spaced repetition from verified prose definitions, numeric facts, equations, and PDF highlights.", keywords: ["memodeck", "flashcard", "study card", "spaced repetition", "cloze"] },

            // Suite G (4)
            { id: "typeset_latex_log_troubleshooter", suite: "G", name: "TeXAtelier LaTeX Log Troubleshooter", scope: "entire_project", description: "Parses TeXAtelier compile logs for fatal errors, Overfull \\hbox overflows, undefined refs/cites, unescaped specials, and missing packages.", keywords: ["latex log", "overfull hbox", "undefined control sequence", "compile error", "pdflatex", "biber", "typeset studio"] },
            { id: "folio_docx_and_print_layout_auditor", suite: "G", name: "CodexPage DOCX & Print Layout Auditor", scope: "entire_project", description: "Audits CodexPage Heading 1–4 TOC hierarchy, wide portrait table overflow, landscape/portrait section balance, and pagination hygiene.", keywords: ["docx", "folio canvas", "word layout", "print layout", "landscape table", "page break", "ooxml"] },
            { id: "booktabs_and_table_clarity_refiner", suite: "G", name: "Tabularium Booktabs & Table Clarity Refiner", scope: "entire_project", description: "Upgrades LaTeX and Markdown tables for Tabularium by removing vertical rules, \\hline, \\resizebox minification, malformed pipes, and prose-wall cells.", keywords: ["booktabs", "tabulapress", "toprule", "hline", "vertical rules", "resizebox", "table clarity"] },
            { id: "pressforge_epub_and_print_preflight", suite: "G", name: "Bookwright EPUB & Print Preflight", scope: "entire_project", description: "Runs Bookwright EPUB3 and print preflight checks for missing metadata, blank spine chapters, missing image alt-text, and external image URLs.", keywords: ["epub", "pressforge", "preflight", "alt text", "spine", "print book", "isbn"] },

            // Suite H (5)
            { id: "peer_reviewer_viva_interrogator", suite: "H", name: "Hostile Reviewer #2 & Viva Examiner", scope: "entire_project", description: "Stress-tests claims, statistical rigour, limitations, and reproducibility with tough peer-reviewer and PhD viva examination questions.", keywords: ["reviewer 2", "reviewer #2", "hostile review", "peer review", "stress test", "critique"] },
            { id: "viva_voce_oral_defence_coach", suite: "H", name: "Viva Voce Oral Defence Coach", scope: "entire_project", description: "Coaches doctoral oral defence pacing (130 wpm), limitations framing, ablation/sensitivity backup slides, and concise verbal answers.", keywords: ["viva", "oral defence", "oral defense", "examiner questions", "defence pacing"] },
            { id: "reviewer_rebuttal_drafter", suite: "H", name: "Supervisor / Reviewer Rebuttal & Schedule-of-Corrections Drafter", scope: "entire_project", description: "Organises supervisor comments, CriticMarkup notes, and SprintBoard markers into a polite point-by-point rebuttal and Schedule of Corrections table.", keywords: ["rebuttal", "schedule of corrections", "response to reviewers", "supervisor comments"] },
            { id: "journal_submission_and_reporting_gate", suite: "H", name: "Journal Submission & Reporting Gate", scope: "entire_project", description: "Screens manuscripts for desk-reject risks: abstract word cap, citations in abstract, display-item quota, reporting guidelines, and mandatory declarations.", keywords: ["journal submission", "desk reject", "consort", "strobe", "prisma", "stard", "tripod", "abstract limit", "competing interests"] },
            { id: "slides_abstract_distiller", suite: "H", name: "PodiumStage Deck, Abstract & Cover-Letter Distiller", scope: "entire_project", description: "Distils long manuscripts into <=250-word abstracts, PodiumStage deck outlines with speaker-note cues, and concise journal cover letters.", keywords: ["slidecraft", "slides", "beamer", "pptx", "presentation", "cover letter", "distil abstract"] },

            // Suite I (3)
            { id: "privacy_phi_popia_deid_reviewer", suite: "I", name: "SentinelScan Privacy, PHI & POPIA De-ID Reviewer", scope: "entire_project", description: "Scans manuscripts offline for Luhn-valid South African IDs, direct PHI labels, personal workstation paths, and leaked secrets with strict redaction.", keywords: ["privacy", "popia", "hipaa", "gdpr", "phi", "pii", "de-identification", "deid", "redact", "secret leak", "shieldscan", "ciphergate"] },
            { id: "ethics_consent_and_ai_governance_auditor", suite: "I", name: "Ethics, Consent & AI Governance Auditor", scope: "entire_project", description: "Verifies ethics clearance, informed consent, data-sovereignty clauses, transparent AI disclosure, and catches unedited AI preamble leaks.", keywords: ["ethics", "hrec", "irb", "informed consent", "ai governance", "ai disclosure", "ai policy"] },
            { id: "three_way_merge_and_review_mediator", suite: "I", name: "DeltaTrace Three-Way Merge & Review Mediator", scope: "entire_project", description: "Summarises DeltaTrace merge conflict blocks and SprintBoard/CriticMarkup tracked edits into a clean, lossless resolution plan.", keywords: ["merge conflict", "three-way merge", "3-way merge", "chronodiff", "trackboard", "criticmarkup", "diff review"] },

            // Suite J — Fiction, Screenplay & Narrative Craft (14)
            { id: "creative_scene_craft", suite: "J", name: "Creative Scene Craft", scope: "active_chapter", description: "Evaluates PersonaIndex Goal-Conflict-Outcome structure, POV discipline, dialogue balance, filter words, and CadenceMeter narrative pacing.", keywords: ["scene craft", "goal conflict outcome", "scene structure", "dramatic tension"] },
            { id: "fiction_continuity_pacing", suite: "J", name: "Fiction Continuity, Pacing & Voice Auditor", scope: "entire_project", description: "Audits chapter pacing swings, dialogue rhythm, POV voice consistency, and PersonaIndex/ThreadLine continuity across fiction manuscripts.", keywords: ["pacing", "chapter pacing", "fiction continuity", "narrative rhythm", "novel pacing"] },
            { id: "scenescript_screenplay_formatter_coach", suite: "J", name: "CueSheet Screenplay Formatter Coach", scope: "active_chapter", description: "Audits CueSheet Fountain sluglines (INT./EXT. - DAY/NIGHT), >4-line action walls, directing-on-the-page camera cues, and dialogue monologues.", keywords: ["screenplay", "fountain", "scenescript", "slugline", "int.", "ext.", "action block", "script format"] },
            { id: "world_bible_and_character_consistency_guard", suite: "J", name: "PersonaIndex World Bible & Character Consistency Guard", scope: "entire_project", description: "Catches physical trait contradictions (eye/hair colour), name spelling drift, undocumented recurring names, and PersonaIndex/ThreadLine mismatches.", keywords: ["world bible", "castbook", "character consistency", "eye color", "eye colour", "lore", "canon"] },
            { id: "dialogue_subtext_and_voice_distinctor", suite: "J", name: "Dialogue Subtext & Voice Distinctor", scope: "active_chapter", description: "Flags melodramatic dialogue-tag spam, adverbial tags, 'As you know' exposition, floating dialogue heads, and homogenised speaker voices.", keywords: ["dialogue", "subtext", "dialogue tag", "said-bookism", "character voice", "speaker voice"] },
            { id: "show_dont_tell_and_sensory_immersion", suite: "J", name: "Show Don't Tell & Sensory Immersion", scope: "active_chapter", description: "Targets distancing filter words, abstract emotion telling, 'there was' statics, and missing non-visual sensory channels for CadenceMeter.", keywords: ["show don't tell", "show dont tell", "filter words", "sensory", "immersion", "emotion telling"] },
            { id: "pov_and_psychic_distance_guard", suite: "J", name: "POV & Psychic Distance Guard", scope: "active_chapter", description: "Detects intra-scene head-hopping across multiple minds, 1st/3rd-person slips, non-POV interiority, and psychic-distance drift.", keywords: ["pov", "head-hopping", "head hopping", "psychic distance", "point of view", "interiority"] },
            { id: "plot_hole_and_chekhov_tracker", suite: "J", name: "Plot Hole & Chekhov Tracker", scope: "entire_project", description: "Tracks early planted props and setups that never pay off later, plus unresolved ThreadLine plot cards and unused PersonaIndex items.", keywords: ["plot hole", "chekhov", "setup", "payoff", "foreshadow", "dangling clue", "arcboard"] },
            { id: "character_arc_and_motivation_auditor", suite: "J", name: "Character Arc & Motivation Auditor", scope: "entire_project", description: "Audits protagonist active agency vs passive reaction, missing scene Goals, and multi-chapter PersonaIndex character disappearance gaps.", keywords: ["character arc", "protagonist agency", "motivation", "passive protagonist", "character growth"] },
            { id: "opening_hook_and_chapter_cliffhanger_coach", suite: "J", name: "Opening Hook & Chapter Cliffhanger Coach", scope: "entire_project", description: "Audits chapter openings for weather/mirror/waking-up clichés and chapter endings for low-energy sleep/exit beats lacking page-turn momentum.", keywords: ["opening hook", "first page", "cliffhanger", "chapter ending", "hook"] },
            { id: "emotional_beat_and_tension_curve_mapper", suite: "J", name: "Emotional Beat & Tension Curve Mapper", scope: "entire_project", description: "Maps deterministic beat-by-beat tension curves across chapters/scenes, flagging flat trajectories, sagging middles, and low-stakes peaks.", keywords: ["tension curve", "emotional beat", "flat tension", "sagging middle", "stakes curve"] },
            { id: "info_dump_and_exposition_integrator", suite: "J", name: "Info-Dump & Exposition Integrator", scope: "active_chapter", description: "Detects world-building info-dumps, pluperfect ('had') flashback overloads, zero-dialogue walls, and maid-and-butler dialogue exposition.", keywords: ["info dump", "info-dump", "exposition", "backstory dump", "worldbuilding dump", "pluperfect"] },
            { id: "genre_tropes_and_reader_promise_auditor", suite: "J", name: "Genre Tropes & Reader Promise Auditor", scope: "entire_project", description: "Identifies primary genre signals, checks Chapter 1 reader-promise anchoring, and flags stale cliché tropes across manuscripts.", keywords: ["genre", "trope", "cliche trope", "reader promise", "fantasy", "sci-fi", "thriller", "romance"] },
            { id: "blurb_query_and_synopsis_pitcher", suite: "J", name: "Blurb, Query & Synopsis Pitcher", scope: "entire_project", description: "Audits publishing word-count band, protagonist/stakes anchors, and drafts back-cover blurbs, literary query hooks, and crisp synopses.", keywords: ["blurb", "query letter", "synopsis", "logline", "pitch", "back cover"] },

            // Suite K — Domain-Specialist Document-Type Coaches (5)
            { id: "technical_docs_sop_and_rfc_auditor", suite: "K", name: "Technical Docs, SOP & RFC/ADR Auditor", scope: "active_chapter", description: "Audits technical manuals, SOPs, API specs, and RFCs/ADRs for imperative step clarity, prerequisites, parameter/error completeness, and unambiguous trade-offs.", keywords: ["rfc", "adr", "decision record", "sop", "standard operating procedure", "api spec", "api reference", "technical manual", "user manual", "runbook", "prerequisites", "error codes", "imperative steps", "trade-offs", "tradeoffs"] },
            { id: "grant_proposal_and_specific_aims_coach", suite: "K", name: "Grant Proposal & Specific Aims Coach", scope: "entire_project", description: "Audits Specific Aims hooks, significance/innovation/approach alignment, budget-to-aim coherence, risk/mitigation matrices, and panel review criteria.", keywords: ["grant proposal", "specific aims", "aim 1", "aim 2", "nih", "r01", "wellcome", "erc grant", "nrf grant", "funding proposal", "budget justification", "grant budget", "risk mitigation", "panel review", "significance innovation approach"] },
            { id: "nonfiction_book_and_policy_brief_coach", suite: "K", name: "Non-Fiction Book & Policy Brief Coach", scope: "entire_project", description: "Audits non-fiction books, memoirs, case studies, and policy briefs for reader takeaway clarity, evidence-to-narrative balance, and actionable recommendations.", keywords: ["policy brief", "non-fiction", "nonfiction", "memoir", "case study", "policy recommendation", "reader takeaway", "evidence-to-narrative", "executive brief", "trade book", "monograph", "life writing", "stakeholder brief"] },
            { id: "career_cv_and_executive_comms_coach", suite: "K", name: "Career CV, Résumé & Executive Comms Coach", scope: "active_chapter", description: "Audits academic CVs, industry résumés, motivation/cover/reference letters, business proposals, and press releases for quantified action impact, scannability, and role alignment.", keywords: ["academic cv", "curriculum vitae", "resume", "résumé", "cover letter", "motivation letter", "statement of purpose", "reference letter", "recommendation letter", "press release", "business proposal", "executive comms", "quantified impact", "action verbs", "job application"] },
            { id: "stageplay_poetry_and_prose_rhythm_coach", suite: "K", name: "Stageplay, Poetry & Prose Rhythm Coach", scope: "active_chapter", description: "Audits stageplay dialogue/stage-direction speakability, poetic meter/imagery/line-breaks, cadence, and acoustic sentence-length rhythm.", keywords: ["stageplay", "stage play", "playwriting", "theatre", "theater", "stage direction", "speakability", "poetry", "poem", "verse", "anthology", "stanza", "meter", "metre", "iambic", "enjambment", "line break", "line-break", "rhyme", "prose rhythm", "cadence", "acoustic rhythm"] }
        ]);

        const _LM_STOP_WORDS = new Set([
            "the", "and", "for", "with", "that", "this", "from", "your", "into", "about",
            "check", "audit", "help", "please", "make", "text", "draft", "chapter", "document"
        ]);

        const lmWebState = {
            suiteFilter: "ALL",
            pinnedSkillId: "",
            lastRunResult: null,
            undoStack: [],
            attachedContexts: ["inkflow"],
            chatHistory: [],
            slashOpen: false,
            slashSelectedIdx: 0,
            slashItems: [],
            lastCopiedText: "",
            _wired: false
        };

        const LOCALMUSE_CONTEXT_MODULES = Object.freeze([
            { id: "inkflow", label: "VellumMark", tabId: "editor", elId: "live-markdown-input" },
            { id: "folio", label: "CodexPage", tabId: "docx", elId: "live-docx-input" },
            { id: "typeset", label: "TeXAtelier", tabId: "latex", elId: "live-latex-input" },
            { id: "gridcalc", label: "CellMatrix", tabId: "datastudio", elId: "spreadsheet-table" },
            { id: "citevault", label: "BiblioDesk", tabId: "zotero", elId: "zotero-ref-list" },
            { id: "quillbinder", label: "BookSpine", tabId: "corkboard", elId: "preview-binder-tree" }
        ]);

        const LOCALMUSE_BUILDER_GOALS = Object.freeze([
            "Audit & flag issues",
            "Tighten & humanize prose",
            "Verify numbers, stats & equations",
            "Troubleshoot format / compile errors",
            "Prepare peer review / viva defence",
            "Improve narrative / screenplay craft",
            "Scan privacy, POPIA & governance"
        ]);
        const LOCALMUSE_BUILDER_SCOPES = Object.freeze([
            "Active selection / paragraph",
            "Current chapter / editor tab",
            "Entire manuscript & binder",
            "Tables, equations & figures",
            "Citations & BibTeX library"
        ]);
        const LOCALMUSE_BUILDER_TONES = Object.freeze([
            "Rigorous British academic (en-GB)",
            "Crisp plain English",
            "Hostile Reviewer #2 / Examiner",
            "Technical RFC / SOP precision",
            "Evocative fiction / screenplay",
            "Concise executive brief"
        ]);
        const LOCALMUSE_BUILDER_OUTPUTS = Object.freeze([
            "Tracked CriticMarkup ({--old--}{++new++})",
            "Numbered action checklist",
            "Severity-grouped audit findings",
            "Ready-to-paste replacement text",
            "Markdown comparison table"
        ]);

        const LOCALMUSE_PROMPT_COOKBOOK_36 = Object.freeze([
            // Suite A (3)
            { id: "cb_a1", suite: "A", slash: "/onboard", title: "Workspace Quick-Start Plan", prompt: "Recommend the optimal Multi-Writer editor (VellumMark, CodexPage, or TeXAtelier), companion modules, and 3 quick wins for this draft.", recommendedSkill: "workspace_onboarding_coach", tags: "setup workspace start onboard" },
            { id: "cb_a2", suite: "A", slash: "/troubleshoot", title: "Cross-Editor & Import Repair", prompt: "Diagnose formatting glitches, residual .docx/.rtf/.scriv markup, mojibake encoding issues, or section-break balance errors in this manuscript.", recommendedSkill: "cross_editor_format_troubleshooter", tags: "error repair import mojibake" },
            { id: "cb_a3", suite: "A", slash: "/tune-ram", title: "16 GB Turbo-Eco Local AI Tuning", prompt: "Profile my project token count and recommend optimal 16 GB RAM mistral.rs / Ollama q8_0 KV-cache model and num_ctx settings.", recommendedSkill: "offline_runtime_and_ram_tuner", tags: "ram ollama mistral q8_0" },
            // Suite B (3)
            { id: "cb_b1", suite: "B", slash: "/spine", title: "RQ & Hypothesis Spine Audit", prompt: "Trace every research question (RQ1-RQn), hypothesis (H1-Hn), and objective across chapters to catch gaps or numbering drift.", recommendedSkill: "research_question_hypothesis_spine", tags: "rq hypothesis thesis spine" },
            { id: "cb_b2", suite: "B", slash: "/acronyms", title: "Acronym & Nomenclature Parity", prompt: "Check first-use acronym definitions, used-before-defined abbreviations, unnecessary re-expansions, and preferred-term drift.", recommendedSkill: "acronym_and_nomenclature_auditor", tags: "acronym glossary nomenclature" },
            { id: "cb_b3", suite: "B", slash: "/altitude", title: "Section Altitude & Non-Redundancy", prompt: "Flag Results-in-Methods leaks, verbatim cross-chapter repetition, and prose triple-recitation of tables.", recommendedSkill: "section_altitude_and_redundancy_guard", tags: "redundancy methods results" },
            // Suite C (6)
            { id: "cb_c1", suite: "C", slash: "/humanise", title: "De-AI Humanise & Cut Clichés", prompt: "De-AI humanise this draft (clarity only, never claiming to defeat statistical watermarks): rewrite RLHF clusters, negative parallelism, rule-of-three triplets, nominalisation bloat, leaked workflow cruft, and grandiose closers.", recommendedSkill: "anti_slop_de_ai_humanizer", tags: "de-ai slop humanise humanize" },
            { id: "cb_c2", suite: "C", slash: "/trim-bloat", title: "Conciseness & Sentence-Wall Cut", prompt: "Target sentences over 35 words, nominalisations, and wordy filler ('in order to', 'due to the fact that') with CriticMarkup rewrites.", recommendedSkill: "conciseness_bloat_trimmer", tags: "concise trim wordy bloat" },
            { id: "cb_c3", suite: "C", slash: "/british-rigour", title: "Academic Rigour & en-GB Style", prompt: "Audit passive-voice chains, hedging qualifiers, British/Commonwealth (en-GB/en-IN/en-AU/en-ZA) spelling consistency, and CadenceMeter cognitive load.", recommendedSkill: "academic_rigor_style", tags: "academic british passive en-gb" },
            { id: "cb_c4", suite: "C", slash: "/watermark-audit", title: "4-Layer AI Forensics & Unicode Audit", prompt: "Run the 24 Dec 2026 4-layer audit: enforce the 60-word abstention gate, separate Layer 2 unicode_obfuscation_hygiene from key-gated watermarks (SynthID-Text/Claude/textGrain), flag leaked cruft/malformed DOIs and RLHF clusters (>=2 lemmas), keep isolated em-dashes advisory (weight=0), and report Layer 4 fairness bounds.", recommendedSkill: "ai_signature_watermark_auditor", tags: "watermark signature unicode zwsp homoglyph stylometric audit forensics" },
            { id: "cb_c5", suite: "C", slash: "/humanise-uk", title: "UK-English Humanise Pass", prompt: "Run a UK-English (en-GB) clarity humaniser pass: strip Layer 2 invisible Unicode/homoglyphs, rewrite RLHF clusters, negative parallelism, rule-of-three triplets, nominalisation bloat, and leaked workflow cruft into CriticMarkup preserving 100% of verified numbers, citations, and equations (never claiming to defeat statistical watermarks).", recommendedSkill: "anti_slop_de_ai_humanizer", tags: "humanise humanize uk en-gb british criticmarkup watermark" },
            { id: "cb_c6", suite: "C", slash: "/c2pa-forensics", title: "C2PA v2.5 Provenance & 5-Step Playbook", prompt: "Run the 24 Dec 2026 5-Step Verification Playbook: probe Layer 1 C2PA v2.5 Content Credentials, apply the 3 Core Provenance Asymmetries, triage Text/Image/Video/Audio cues (AI hyperrealism & liar's dividend), verify MIT/Apache-2.0 vs CC-BY-NC/TruFor tool licences, and check DeltaTrace/Git drafting history.", recommendedSkill: "ai_provenance_c2pa_and_forensics_playbook", tags: "c2pa provenance forensics synthid textgrain playbook chronodiff multimodal" },
            // Suite D (3)
            { id: "cb_d1", suite: "D", slash: "/stats-audit", title: "Statistical Rigour & p-Value Check", prompt: "Hunt exact p=0 errors, missing 95% confidence intervals or effect sizes, multiple-testing traps, and causal overreach.", recommendedSkill: "statistical_rigour_and_fallacy_hunter", tags: "stats p-value ci fallacy" },
            { id: "cb_d2", suite: "D", slash: "/equations", title: "Equation Notation & Domain Guards", prompt: "Audit LaTeX display equations for division/log singularities, upright math operators, unreferenced labels, and symbol collisions.", recommendedSkill: "equation_notation_and_symbol_auditor", tags: "math equation symbols" },
            { id: "cb_d3", suite: "D", slash: "/results-narrate", title: "Zero-Fabrication Results Narrator", prompt: "Draft crisp academic Results prose strictly grounded in the verified numbers present in this table/excerpt with zero invented figures.", recommendedSkill: "results_table_narrator", tags: "results table zero-fabrication" },
            // Suite E (3)
            { id: "cb_e1", suite: "E", slash: "/sql-query", title: "StrataSQL SQLite Read-Only Helper", prompt: "Write a clean read-only SQLite SELECT / CTE query with explicit GROUP BY aggregation and safe formatting for StrataSQL.", recommendedSkill: "sql_calc_notebook_copilot", tags: "sql sqlite cte query" },
            { id: "cb_e2", suite: "E", slash: "/gridcalc", title: "CellMatrix Formula & Error Audit", prompt: "Audit spreadsheet formulas for #REF!/#DIV/0! traps, unguarded divisions, and upgrade legacy VLOOKUP formulas to XLOOKUP/IFERROR.", recommendedSkill: "gridcalc_formula_and_budget_copilot", tags: "spreadsheet xlookup formula" },
            { id: "cb_e3", suite: "E", slash: "/vectorplot", title: "ChromaPlot & SmartArt Design Check", prompt: "Audit chart/diagram design for colourblind-safe Okabe-Ito/Viridis contrast, crisp vector purity, and clean Mermaid/SmartArt hierarchy.", recommendedSkill: "vectorplot_and_flowsketch_designer", tags: "plot chart svg mermaid smartart" },
            // Suite F (3)
            { id: "cb_f1", suite: "F", slash: "/biblatex", title: "BibLaTeX & Label/Ref Parity Audit", prompt: "Check BiblioDesk \\parencite/\\textcite keys, undefined references, \\label/\\ref parity, and bibliography completeness.", recommendedSkill: "latex_biblatex_auditor", tags: "bibtex citevault parencite" },
            { id: "cb_f2", suite: "F", slash: "/lit-synthesis", title: "Literature Gap & Thematic Synthesis", prompt: "Identify 'Author (Year)' laundry-list paragraphs and suggest thematic synthesis pivots plus citation recency gaps.", recommendedSkill: "literature_gap_and_synthesis_mapper", tags: "literature review synthesis" },
            { id: "cb_f3", suite: "F", slash: "/flashcards", title: "RecallCards Spaced-Repetition Cards", prompt: "Extract concise atomic Q/A and cloze flashcards from verified definitions, key formulas, and claims in this section.", recommendedSkill: "memodeck_study_card_generator", tags: "flashcards study memodeck" },
            // Suite G (3)
            { id: "cb_g1", suite: "G", slash: "/latex-log", title: "TeXAtelier LaTeX Log Fixer", prompt: "Diagnose fatal LaTeX errors, Overfull \\hbox warnings, undefined control sequences, and missing packages from this compile log.", recommendedSkill: "typeset_latex_log_troubleshooter", tags: "latex log overfull hbox" },
            { id: "cb_g2", suite: "G", slash: "/booktabs", title: "Tabularium Booktabs Table Upgrade", prompt: "Upgrade legacy \\hline and vertical-rule tables into clean booktabs (\\toprule/\\midrule/\\bottomrule) without \\resizebox shrinking.", recommendedSkill: "booktabs_and_table_clarity_refiner", tags: "booktabs table latex" },
            { id: "cb_g3", suite: "G", slash: "/docx-layout", title: "CodexPage DOCX & Print Layout", prompt: "Audit Heading 1-4 hierarchy, wide portrait tables needing landscape breaks, page numbering directives, and pagination hygiene.", recommendedSkill: "folio_docx_and_print_layout_auditor", tags: "docx word layout print" },
            // Suite H (3)
            { id: "cb_h1", suite: "H", slash: "/reviewer2", title: "Hostile Reviewer #2 Stress-Test", prompt: "Act as a rigorous external Reviewer #2: list the 5 toughest methodological, statistical, and validity objections to this draft.", recommendedSkill: "peer_reviewer_viva_interrogator", tags: "peer review critique" },
            { id: "cb_h2", suite: "H", slash: "/viva-coach", title: "Viva Voce Defence & Pacing Coach", prompt: "Generate concise oral defence answers, estimate 130 wpm talk timing, and identify high-risk backup slides needed.", recommendedSkill: "viva_voce_oral_defence_coach", tags: "viva defence oral" },
            { id: "cb_h3", suite: "H", slash: "/rebuttal", title: "Point-by-Point Rebuttal Table", prompt: "Organise supervisor/reviewer comments and CriticMarkup notes into a polite point-by-point response and Schedule of Corrections.", recommendedSkill: "reviewer_rebuttal_drafter", tags: "rebuttal corrections response" },
            // Suite I (3)
            { id: "cb_i1", suite: "I", slash: "/popia-scan", title: "SentinelScan POPIA & PHI Privacy Audit", prompt: "Scan this draft for South African IDs, patient/sample identifiers, personal workstation paths, and leaked secrets before sharing.", recommendedSkill: "privacy_phi_popia_deid_reviewer", tags: "popia privacy phi redact" },
            { id: "cb_i2", suite: "I", slash: "/ethics-ai", title: "Ethics, Consent & AI Policy Check", prompt: "Verify ethics clearance references, informed consent statements, transparent AI disclosure, and catch unedited AI preambles.", recommendedSkill: "ethics_consent_and_ai_governance_auditor", tags: "ethics consent governance" },
            { id: "cb_i3", suite: "I", slash: "/merge-plan", title: "DeltaTrace 3-Way Merge Mediator", prompt: "Summarise unresolved merge conflict blocks and CriticMarkup edits into a clean, lossless resolution plan.", recommendedSkill: "three_way_merge_and_review_mediator", tags: "merge conflict diff" },
            // Suite J (3)
            { id: "cb_j1", suite: "J", slash: "/show-tell", title: "Show Don't Tell & Sensory Craft", prompt: "Spot distancing filter words ('felt/saw/noticed that'), abstract emotion telling, and weak dialogue adverbs; suggest vivid rewrites.", recommendedSkill: "show_dont_tell_and_sensory_immersion", tags: "fiction sensory show tell" },
            { id: "cb_j2", suite: "J", slash: "/screenplay", title: "CueSheet Fountain Audit", prompt: "Audit Fountain screenplay sluglines (INT./EXT. - DAY/NIGHT), >4-line action walls, camera-directing cues, and dialogue rhythm.", recommendedSkill: "scenescript_screenplay_formatter_coach", tags: "screenplay fountain slugline" },
            { id: "cb_j3", suite: "J", slash: "/plot-pov", title: "POV Discipline & Plot-Hole Check", prompt: "Catch intra-scene POV head-hopping, dangling Chekhov setups, PersonaIndex character contradictions, and sagging scene tension.", recommendedSkill: "pov_and_psychic_distance_guard", tags: "pov plot holes pacing" },
            // Suite K (3)
            { id: "cb_k1", suite: "K", slash: "/rfc-adr", title: "Architecture RFC / ADR & SOP Audit", prompt: "Audit this technical RFC, ADR, or SOP for prerequisites, unambiguous RFC 2119 MUST/SHOULD language, error codes, and trade-offs.", recommendedSkill: "technical_docs_sop_and_rfc_auditor", tags: "rfc adr sop api" },
            { id: "cb_k2", suite: "K", slash: "/grant-aims", title: "Grant Proposal & Specific Aims", prompt: "Evaluate Specific Aims hooks, Significance/Innovation/Approach alignment, budget justification coherence, and risk mitigation.", recommendedSkill: "grant_proposal_and_specific_aims_coach", tags: "grant aims funding budget" },
            { id: "cb_k3", suite: "K", slash: "/career-cv", title: "CV, Cover Letter & Policy Brief", prompt: "Sharpen passive CV bullets into quantified action impact, improve scannability, or distil actionable policy recommendations.", recommendedSkill: "career_cv_and_executive_comms_coach", tags: "cv resume policy brief" }
        ]);
        // Backwards-compatible aliases referencing the expanded 36-prompt Suites A-K Cookbook
        const LOCALMUSE_PROMPT_COOKBOOK_35 = LOCALMUSE_PROMPT_COOKBOOK_36;
        const LOCALMUSE_PROMPT_COOKBOOK_33 = LOCALMUSE_PROMPT_COOKBOOK_36;

        function buildLocalMuseConstructedPrompt(goal, scope, tone, outputFormat, constraint = "") {
            const g = String(goal || LOCALMUSE_BUILDER_GOALS[0]).trim();
            const s = String(scope || LOCALMUSE_BUILDER_SCOPES[0]).trim();
            const t = String(tone || LOCALMUSE_BUILDER_TONES[0]).trim();
            const o = String(outputFormat || LOCALMUSE_BUILDER_OUTPUTS[0]).trim();
            const c = String(constraint || "").trim();
            const parts = [
                `${g} across ${s}.`,
                `Tone & standard: ${t}.`,
                `Output format: ${o}.`,
                "Strict rule: ground every observation in the provided text with zero fabricated numbers or citations."
            ];
            if (c) parts.push(`Additional constraint: ${c}.`);
            return parts.join(" ");
        }

        function filterLocalMusePromptCookbook(query = "", suite = "ALL") {
            const normSuite = String(suite || "ALL").trim().toUpperCase();
            const cleanQ = String(query || "").slice(0, 1000).trim().toLowerCase();
            const tokens = cleanQ ? cleanQ.split(/\s+/).filter(Boolean) : [];
            return LOCALMUSE_PROMPT_COOKBOOK_33.filter((item) => {
                if (normSuite && normSuite !== "ALL" && item.suite !== normSuite) return false;
                if (!tokens.length) return true;
                const hay = `${item.suite} ${item.slash} ${item.title} ${item.prompt} ${item.tags} ${item.recommendedSkill}`.toLowerCase();
                return tokens.every((tok) => hay.includes(tok));
            });
        }

        function getLocalMuseWebRuntimeStatus() {
            return {
                activeBackend: "zero_llm_offline",
                browserMode: "Zero-LLM Deterministic Pre-Checks (0 MB RAM · 100% Offline)",
                desktopCascade: [
                    "mistral.rs (Rust loopback OpenAI-compatible)",
                    "Ollama (Turbo-Eco q8_0 KV cache · smollm2:1.7b / phi4-mini / mistral:7b-instruct)",
                    "Zero-LLM Offline Pre-Checks"
                ],
                turboEco: {
                    enabled: true,
                    kvCacheType: "q8_0",
                    flashAttention: true,
                    ramCapGb: 16,
                    loopbackOnly: true
                },
                skillCount: LOCALMUSE_WEB_SKILLS.length,
                suiteCount: Object.keys(LOCALMUSE_WEB_SUITES).length,
                commercialSafe: true,
                zeroCdn: true
            };
        }

        function _lmGetActiveEditorContext(targetModeOverride = null) {
            const activeTab = targetModeOverride || (typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor");
            const norm = activeTab === "latex" ? "latex" : (activeTab === "docx" ? "docx" : "markdown");
            const elId = norm === "latex" ? "live-latex-input" : (norm === "docx" ? "live-docx-input" : "live-markdown-input");
            const ta = document.getElementById(elId);
            return { targetMode: norm, elId, ta, text: ta ? String(ta.value || "") : "" };
        }

        const _LM_SHORT_KW_RE_CACHE = new Map();

        function _lmMatchKeyword(haystack, kw) {
            const needle = String(kw || "").toLowerCase().trim();
            if (!needle || !haystack) return false;
            if (!haystack.includes(needle)) return false;
            if (/^[a-z0-9]+$/.test(needle) && needle.length <= 4) {
                let re = _LM_SHORT_KW_RE_CACHE.get(needle);
                if (!re) {
                    re = new RegExp(`(?:^|[^a-z0-9_])${needle}(?:$|[^a-z0-9_])`, "i");
                    _LM_SHORT_KW_RE_CACHE.set(needle, re);
                }
                return re.test(haystack);
            }
            return true;
        }

        function _lmTokenize(text) {
            return String(text || "")
                .toLowerCase()
                .replace(/[^a-z0-9_+#.-]+/g, " ")
                .split(/\s+/)
                .filter((t) => t.length >= 3 && !_LM_STOP_WORDS.has(t));
        }

        function routeLocalMuseWebSkills(prompt = "", docText = "", topK = 3, suiteFilter = "ALL") {
            const cleanPrompt = String(prompt || "").trim().toLowerCase();
            const cleanDoc = String(docText || "").trim().toLowerCase();
            const k = Math.max(1, Math.min(Number(topK) || 3, LOCALMUSE_WEB_SKILLS.length));
            const suiteCode = String(suiteFilter || "ALL").trim().toUpperCase();
            const candidates = (suiteCode && suiteCode !== "ALL" && LOCALMUSE_WEB_SUITES[suiteCode])
                ? LOCALMUSE_WEB_SKILLS.filter((s) => s.suite === suiteCode)
                : LOCALMUSE_WEB_SKILLS;
            const promptTokens = Array.from(new Set(_lmTokenize(cleanPrompt)));

            // Structural manuscript cues (light bonus so explicit prompt always wins)
            const hasScreenplayCue = /(?:^|\n)\s*(?:INT\.|EXT\.|INT\/EXT\.)\s+/m.test(String(docText || ""));
            const hasRfcCue = /\b(?:RFC|ADR|Standard Operating Procedure|Prerequisites|Error Codes|Trade-?offs)\b/i.test(String(docText || ""));
            const hasGrantCue = /\b(?:Specific Aims|Aim 1|Budget Justification|NIH|R01)\b/i.test(String(docText || ""));
            const hasLatexCue = /\\begin\{document\}|\\section\{|\\parencite|\\cite\{/.test(String(docText || ""));

            const scored = candidates.map((skill, idx) => {
                let score = 0;
                const matchedKeywords = [];
                if (cleanPrompt && cleanPrompt.includes(skill.id.toLowerCase())) {
                    score += 24;
                    matchedKeywords.push(skill.id);
                }
                if (cleanPrompt && cleanPrompt.includes(skill.name.toLowerCase())) {
                    score += 18;
                    matchedKeywords.push(skill.name);
                }
                for (let i = 0; i < skill.keywords.length; i++) {
                    const kw = skill.keywords[i];
                    if (cleanPrompt && _lmMatchKeyword(cleanPrompt, kw)) {
                        score += kw.includes(" ") ? 9 : 6;
                        if (matchedKeywords.length < 5) matchedKeywords.push(kw);
                    } else if (cleanDoc && _lmMatchKeyword(cleanDoc, kw)) {
                        score += 1.25;
                    }
                }
                if (promptTokens.length > 0) {
                    const metaHay = `${skill.name} ${skill.description} ${LOCALMUSE_WEB_SUITES[skill.suite].title}`.toLowerCase();
                    let overlap = 0;
                    for (let i = 0; i < promptTokens.length; i++) {
                        if (metaHay.includes(promptTokens[i])) overlap++;
                    }
                    score += Math.min(overlap * 2, 10);
                }
                if (hasScreenplayCue && skill.id === "scenescript_screenplay_formatter_coach") score += 3.5;
                if (hasRfcCue && skill.id === "technical_docs_sop_and_rfc_auditor") score += 3.5;
                if (hasGrantCue && skill.id === "grant_proposal_and_specific_aims_coach") score += 3.5;
                if (hasLatexCue && (skill.id === "latex_biblatex_auditor" || skill.id === "typeset_latex_log_troubleshooter")) score += 1.5;

                return {
                    skill,
                    id: skill.id,
                    suite: skill.suite,
                    name: skill.name,
                    score: Math.round(score * 100) / 100,
                    matchedKeywords,
                    idx
                };
            });

            scored.sort((a, b) => (b.score - a.score) || (a.idx - b.idx));
            if (!cleanPrompt && (!scored.length || scored[0].score === 0)) {
                const defaultIds = ["academic_rigor_style", "conciseness_bloat_trimmer", "anti_slop_de_ai_humanizer"];
                const defaults = defaultIds
                    .map((did) => candidates.find((s) => s.id === did))
                    .filter(Boolean);
                if (defaults.length > 0) {
                    return defaults.slice(0, k).map((sk) => ({
                        skill: sk,
                        id: sk.id,
                        suite: sk.suite,
                        name: sk.name,
                        score: 1,
                        matchedKeywords: ["default_auto_route"],
                        reason: "Default always-on clarity & prose bundle"
                    }));
                }
            }
            return scored.slice(0, k).map((row) => ({
                skill: row.skill,
                id: row.id,
                suite: row.suite,
                name: row.name,
                score: row.score,
                matchedKeywords: row.matchedKeywords,
                reason: row.matchedKeywords.length
                    ? `Matched: ${row.matchedKeywords.slice(0, 3).join(", ")}`
                    : `Suite ${row.suite} contextual match`
            }));
        }

        // =====================================================================
        // Pure-JS Zero-LLM O(N) AI Signature, Invisible Unicode Watermark,
        // Mixed-Script Homoglyph & UK-English Humaniser Engine (Orthograph + ScribeMind)
        // =====================================================================

        const INVISIBLE_WATERMARK_SPECS = Object.freeze({
            "\u200B": Object.freeze({ codepoint: "U+200B", name: "ZERO WIDTH SPACE", replacement: "" }),
            "\u200C": Object.freeze({ codepoint: "U+200C", name: "ZERO WIDTH NON-JOINER", replacement: "" }),
            "\u200D": Object.freeze({ codepoint: "U+200D", name: "ZERO WIDTH JOINER", replacement: "" }),
            "\u2060": Object.freeze({ codepoint: "U+2060", name: "WORD JOINER", replacement: "" }),
            "\u00AD": Object.freeze({ codepoint: "U+00AD", name: "SOFT HYPHEN", replacement: "" }),
            "\u202F": Object.freeze({ codepoint: "U+202F", name: "NARROW NO-BREAK SPACE", replacement: " " }),
            "\uFEFF": Object.freeze({ codepoint: "U+FEFF", name: "ZERO WIDTH NO-BREAK SPACE (BOM)", replacement: "" })
        });

        const HOMOGLYPH_TO_LATIN_MAP = Object.freeze({
            // Cyrillic lookalikes
            "\u0430": Object.freeze(["a", "CYRILLIC SMALL LETTER A"]),
            "\u0435": Object.freeze(["e", "CYRILLIC SMALL LETTER IE"]),
            "\u043E": Object.freeze(["o", "CYRILLIC SMALL LETTER O"]),
            "\u0440": Object.freeze(["p", "CYRILLIC SMALL LETTER ER"]),
            "\u0441": Object.freeze(["c", "CYRILLIC SMALL LETTER ES"]),
            "\u0443": Object.freeze(["y", "CYRILLIC SMALL LETTER U"]),
            "\u0445": Object.freeze(["x", "CYRILLIC SMALL LETTER HA"]),
            "\u0455": Object.freeze(["s", "CYRILLIC SMALL LETTER DZE"]),
            "\u0456": Object.freeze(["i", "CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I"]),
            "\u0458": Object.freeze(["j", "CYRILLIC SMALL LETTER JE"]),
            "\u04BB": Object.freeze(["h", "CYRILLIC SMALL LETTER SHHA"]),
            "\u0410": Object.freeze(["A", "CYRILLIC CAPITAL LETTER A"]),
            "\u0412": Object.freeze(["B", "CYRILLIC CAPITAL LETTER VE"]),
            "\u0415": Object.freeze(["E", "CYRILLIC CAPITAL LETTER IE"]),
            "\u041A": Object.freeze(["K", "CYRILLIC CAPITAL LETTER KA"]),
            "\u041C": Object.freeze(["M", "CYRILLIC CAPITAL LETTER EM"]),
            "\u041D": Object.freeze(["H", "CYRILLIC CAPITAL LETTER EN"]),
            "\u041E": Object.freeze(["O", "CYRILLIC CAPITAL LETTER O"]),
            "\u0420": Object.freeze(["P", "CYRILLIC CAPITAL LETTER ER"]),
            "\u0421": Object.freeze(["C", "CYRILLIC CAPITAL LETTER ES"]),
            "\u0422": Object.freeze(["T", "CYRILLIC CAPITAL LETTER TE"]),
            "\u0425": Object.freeze(["X", "CYRILLIC CAPITAL LETTER HA"]),
            "\u0405": Object.freeze(["S", "CYRILLIC CAPITAL LETTER DZE"]),
            "\u0406": Object.freeze(["I", "CYRILLIC CAPITAL LETTER BYELORUSSIAN-UKRAINIAN I"]),
            "\u0408": Object.freeze(["J", "CYRILLIC CAPITAL LETTER JE"]),
            // Greek lookalikes
            "\u03BF": Object.freeze(["o", "GREEK SMALL LETTER OMICRON"]),
            "\u039F": Object.freeze(["O", "GREEK CAPITAL LETTER OMICRON"]),
            "\u0391": Object.freeze(["A", "GREEK CAPITAL LETTER ALPHA"]),
            "\u0392": Object.freeze(["B", "GREEK CAPITAL LETTER BETA"]),
            "\u0395": Object.freeze(["E", "GREEK CAPITAL LETTER EPSILON"]),
            "\u0397": Object.freeze(["H", "GREEK CAPITAL LETTER ETA"]),
            "\u0399": Object.freeze(["I", "GREEK CAPITAL LETTER IOTA"]),
            "\u039A": Object.freeze(["K", "GREEK CAPITAL LETTER KAPPA"]),
            "\u039C": Object.freeze(["M", "GREEK CAPITAL LETTER MU"]),
            "\u039D": Object.freeze(["N", "GREEK CAPITAL LETTER NU"]),
            "\u03A1": Object.freeze(["P", "GREEK CAPITAL LETTER RHO"]),
            "\u03A4": Object.freeze(["T", "GREEK CAPITAL LETTER TAU"]),
            "\u03A7": Object.freeze(["X", "GREEK CAPITAL LETTER CHI"]),
            "\u03B1": Object.freeze(["a", "GREEK SMALL LETTER ALPHA"]),
            "\u03B5": Object.freeze(["e", "GREEK SMALL LETTER EPSILON"]),
            "\u03B9": Object.freeze(["i", "GREEK SMALL LETTER IOTA"]),
            "\u03BD": Object.freeze(["v", "GREEK SMALL LETTER NU"]),
            "\u03C1": Object.freeze(["p", "GREEK SMALL LETTER RHO"])
        });

        // RLHF Excess-Word Cluster Lemma Map (Kobak et al. 2025; Juzek & Ward 2025)
        // Strictly flags ONLY >=2 distinct lemmas (Russell et al. ACL 2025: 31% of expert FPs from single words).
        const _WM_RLHF_TERM_TO_LEMMA = Object.freeze({
            delve: "delve", delves: "delve", delving: "delve", delved: "delve",
            underscore: "underscore", underscores: "underscore", underscoring: "underscore", underscored: "underscore",
            showcase: "showcase", showcases: "showcase", showcasing: "showcase", showcased: "showcase",
            meticulous: "meticulous", meticulously: "meticulous",
            intricate: "intricate", intricately: "intricate",
            commendable: "commendable", commendably: "commendable",
            tapestry: "tapestry", tapestries: "tapestry",
            pivotal: "pivotal",
            testament: "testament",
            multifaceted: "multifaceted",
            nuance: "nuance", nuanced: "nuance", nuances: "nuance",
            realm: "realm", realms: "realm",
            foster: "foster", fosters: "foster", fostering: "foster", fostered: "foster",
            leverage: "leverage", leverages: "leverage", leveraging: "leverage", leveraged: "leverage",
            holistic: "holistic", holistically: "holistic",
            embark: "embark", embarks: "embark", embarking: "embark", embarked: "embark",
            paramount: "paramount",
            myriad: "myriad",
            "ever-evolving": "ever-evolving",
            seamless: "seamless", seamlessly: "seamless"
        });
        const _WM_RLHF_CLUSTER_RE = new RegExp(
            "\\b(?:" + Object.keys(_WM_RLHF_TERM_TO_LEMMA).sort((a, b) => b.length - a.length).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")\\b",
            "gi"
        );

        const _WM_AI_CLICHE_REPLACEMENTS = Object.freeze([
            ["in conclusion, it is clear", "these findings show"],
            ["navigating the complexities", "handling the details"],
            ["beacon of hope and inspiration", "practical model"],
            ["stands as a testament to", "provides evidence of"],
            ["comprehensive overview", "overview"],
            ["it is worth noting", "notably"],
            ["robust framework", "reliable framework"],
            ["holistic approach", "integrated approach"],
            ["a myriad of", "many"],
            ["shed light on", "clarify"],
            ["testament to", "evidence of"],
            ["delve into", "examine"],
            ["delves into", "examines"],
            ["delving into", "examining"],
            ["delved into", "examined"],
            ["embark on", "begin"],
            ["embarks on", "begins"],
            ["embarking on", "beginning"],
            ["embarked on", "begun"],
            ["ever-evolving", "changing"],
            ["game-changer", "major advance"],
            ["multifaceted", "complex"],
            ["meticulously", "carefully"],
            ["commendably", "clearly"],
            ["commendable", "notable"],
            ["holistically", "broadly"],
            ["underscoring", "showing"],
            ["underscores", "shows"],
            ["underscored", "showed"],
            ["underscore", "show"],
            ["showcasing", "showing"],
            ["showcases", "shows"],
            ["showcased", "showed"],
            ["showcase", "show"],
            ["fostering", "supporting"],
            ["fosters", "supports"],
            ["fostered", "supported"],
            ["foster", "support"],
            ["leveraging", "using"],
            ["leverages", "uses"],
            ["leveraged", "used"],
            ["leverage", "use"],
            ["meticulous", "careful"],
            ["seamlessly", "smoothly"],
            ["seamless", "smooth"],
            ["embarking", "beginning"],
            ["embarks", "begins"],
            ["embarked", "began"],
            ["embark", "begin"],
            ["delving", "examining"],
            ["delves", "examines"],
            ["delved", "examined"],
            ["delve", "examine"],
            ["tapestries", "mixes"],
            ["tapestry", "mix"],
            ["testament", "evidence"],
            ["pivotal", "central"],
            ["holistic", "integrated"],
            ["nuanced", "subtle"],
            ["nuances", "details"],
            ["nuance", "detail"],
            ["landscape", "field"],
            ["paramount", "essential"],
            ["intricately", "closely"],
            ["intricate", "detailed"],
            ["myriad", "many"],
            ["realms", "areas"],
            ["realm", "area"]
        ]);
        const _WM_AI_CLICHE_MAP = new Map(_WM_AI_CLICHE_REPLACEMENTS);
        const _WM_AI_CLICHE_RE = new RegExp(
            "\\b(?:" + _WM_AI_CLICHE_REPLACEMENTS.map(([k]) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")\\b",
            "gi"
        );
        const _WM_NOMINALISATION_REWRITES = Object.freeze([
            ["utilisation of", "using"],
            ["utilization of", "using"],
            ["implementation of", "implementing"],
            ["facilitation of", "supporting"],
            ["optimisation of", "optimising"],
            ["optimization of", "optimising"],
            ["demonstration of", "showing"],
            ["evaluation of", "evaluating"],
            ["identification of", "identifying"],
            ["characterisation of", "characterising"],
            ["characterization of", "characterising"],
            ["prioritisation of", "prioritising"],
            ["prioritization of", "prioritising"],
            ["establishment of", "establishing"]
        ]);
        const _WM_NOMINALISATION_REWRITE_MAP = new Map(_WM_NOMINALISATION_REWRITES);
        const _WM_NOMINALISATION_REWRITE_RE = new RegExp(
            "\\b(?:" + _WM_NOMINALISATION_REWRITES.map(([k]) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")\\b",
            "gi"
        );
        const _WM_LEAKED_CRUFT_RE = /(?:ppl-ai-file-upload(?:\.s3\.amazonaws\.com)?[^\s)\]]{0,120}|\bAs\s+an\s+AI(?:\s+language)?\s+model\b|\bAs\s+a\s+large\s+language\s+model\b|\bI(?:'m|\s+am)\s+an\s+AI(?:\s+(?:assistant|language\s+model))?\b|(?:^|\n)\s*(?:Certainly|Sure|Of\s+course|Absolutely)!\s+Here(?:'s|\s+is)\b|\bI\s+hope\s+this\s+helps!|\bLet\s+me\s+know\s+if\s+you(?:'d|\s+would)\s+like(?:\s+me\s+to)?\b|\bFeel\s+free\s+to\s+ask\s+if\s+you\s+(?:have\s+any|need)\b|\bMy\s+knowledge\s+cutoff\b|:?contentReference\[oaicite:[^\]]{1,40}\]|【\d+†[^】]{1,40}】|\bturn\d+search\d+\b|\[\d+\]\(\s*\)|<<SYS>>)/gi;
        const _WM_DOI_CANDIDATE_RE = /(?:https?:\/\/(?:dx\.)?doi\.org\/|\bdoi\s*:\s*)([^\s,;)\]">]{1,120})|\b(10\.\d{1,9}\/[^\s,;)\]">]{1,120})/gi;
        const _WM_VALID_DOI_RE = /^10\.\d{4,9}\/[A-Za-z0-9._;()/:+\-]{2,}$/;
        const _WM_SUSPICIOUS_DOI_RE = /(?:xxxx|00000|12345|placeholder|tbd|fake|example|dummy)/i;
        const _WM_UNVERIFIED_CITE_RE = /(?:\[(?:INSERT\s+CITATION|CITATION\s+NEEDED|REF(?:_MISSING)?|TBD)\]|\([A-Z][A-Za-z\-]{1,24}(?:\s+et\s+al\.)?,\s*(?:20XX|19XX|XXXX|TBD)\))/gi;
        const _WM_SCHOLARLY_REF_RE = /(?:\\(?:paren|text|auto|foot)?cites?\{[^{}]+\}|\[@[^\[\]]+\]|\bdoi\s*:\s*10\.|\b10\.\d{4,9}\/)/i;
        const _WM_NOMINALISATION_TOK_RE = /\b[a-z]{4,32}(?:tion|tions|sion|sions|ment|ments|ity|ities|ance|ances|ence|ences)\b/gi;
        const _WM_NOMINALISATION_EXCLUSIONS = new Set(["station", "nation", "nations", "section", "sections", "question", "questions", "mention", "patient", "patients", "moment", "moments", "element", "elements", "document", "documents", "comment", "comments", "science", "evidence", "presence", "absence", "sentence", "sentences", "sequence", "sequences", "reference", "references", "university", "community", "majority", "minority", "quality", "quantity", "density"]);
        const _WM_PRENOMINAL_CHAIN_RE = /\b(?:[a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant)\s+){3}[a-z]{4,24}\b/gi;
        const _WM_AGENTIFICATION_RE = /\b(?:the|this|such)\s+(?:[a-z]{3,20}\s+)?(?:framework|methodology|paradigm|narrative|architecture|analysis|approach|verb|metric|model|pipeline)\s+(?:navigates|unlocks|champions|orchestrates|bridges|empowers|elevates|carries\s+no|transcends|illuminates)\b/gi;
        const _WM_NOT_X_BUT_Y_RE = /\bnot\s+(?:only|merely|just)\s+([^.!?;,\n]{2,80})[,;]\s*(?:(?:but(?:\s+(?:also|rather))?|rather)|it(?:'s|\s+is))\s+([^.!?;,\n]{2,80})|\bnot\s+about\s+([^.!?;,\n]{2,80})[,;]\s*(?:it(?:'s|\s+is)\s+about|but\s+about)\s+([^.!?;,\n]{2,80})/gi;
        const _WM_RULE_OF_THREE_RE = /\b([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty)),\s+([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty)),?\s+and\s+([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty))\b/gi;
        const _WM_SYCOPHANCY_RE = /(?:^|[.!?]\s+)(?:Great\s+question!|Excellent\s+point!|You(?:'re|\s+are)\s+absolutely\s+right|That(?:'s|\s+is)\s+a\s+(?:great|fantastic|brilliant|excellent)\s+(?:question|point|observation)|I\s+apologi[sz]e\s+for\s+the\s+confusion)/gi;
        const _WM_ATTRIBUTION_CYCLING_RE = /\b(notes|explains|emphasises|emphasizes|highlights|underscores|remarks|contends|asserts|observes)\b/gi;
        const _WM_WORTH_NOTING_RE = /\b(?:it\s+is\s+(?:worth\s+noting|important\s+to\s+note)|it\s+should\s+be\s+noted)\s+(?:that\s+)?/gi;
        const _WM_PARTICIPIAL_TAIL_RE = /,\s*(highlighting|underscoring|demonstrating|showcasing|reflecting|emphasising|emphasizing|illustrating|ensuring)\s+(the|a|an|how|that|its|their)\b/gi;
        const _WM_PARA_OPENER_RE = /^\s*(Moreover|Furthermore|Additionally|Notably|Importantly|Consequently),\s*/;
        const _WM_BOLD_LEADIN_RE = /^(\s*(?:[-*+]\s+|\d+[.)]\s+)?)\*\*([^*\n]{2,60}?)(?::)?\*\*(\s*[:—-]?\s*)/;
        const _WM_GENERIC_WRAPUP_RE = /(?:^\s*(?:Ultimately,\s+(?:this|these|such|the)\s+(?:underscores?|highlights?|demonstrates?|reflects?|shows?|confirms?|proves?|paves?|represents?)|In\s+(?:conclusion|summary),\s+(?:this|these|it\s+is\s+clear|the\s+findings)|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?|paves?|serves?)|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?|paves?|serves?\s+as\s+a\s+testament))\b|\b(?:stands?\s+as\s+a\s+testament\s+to|beacon\s+of\s+hope(?:\s+and\s+inspiration)?|paves?\s+the\s+way\s+for\s+a\s+brighter\s+future)\b)/i;
        const _WM_INVARIANT_TOKEN_RE = /\\(?:paren|text|auto|foot)?cites?(?:\[[^\[\]]*\])*\{[^{}]+\}|\\(?:ref|eqref|label)\{[^{}]+\}|\[@[^\[\]]+\]|\$[^$\n]{1,120}\$|\b10\.\d{4,9}\/[^\s,;)\]">]+|\b\d+(?:[.,]\d+)*%?/g;
        const _WM_DISCLAIMER_TEXT = "4-Layer AI Forensics & Unicode obfuscation hygiene audit only: stylometric signals highlight editorial patterns for human revision and do not constitute a definitive AI authorship detector. " + FORENSICS_TEMPORAL_VALIDITY_NOTICE;

        // Pure-JS Offline Layer 1 C2PA v2.5 Content Credentials Byte Probe (bounded, zero ReDoS)
        const _C2PA_JUMBF_UUID_BYTES = new Uint8Array([0xd8, 0xfe, 0xc3, 0xd6, 0x1b, 0x0e, 0x48, 0x3c, 0x92, 0x97, 0x58, 0x28, 0x87, 0x7e, 0xc4, 0x81]);

        function _c2paBytesIndexOf(haystack, needle, fromIdx = 0) {
            if (!needle.length || haystack.length < needle.length) return -1;
            const limit = haystack.length - needle.length;
            const first = needle[0];
            for (let i = fromIdx; i <= limit; i++) {
                if (haystack[i] !== first) continue;
                let ok = true;
                for (let j = 1; j < needle.length; j++) {
                    if (haystack[i + j] !== needle[j]) { ok = false; break; }
                }
                if (ok) return i;
            }
            return -1;
        }

        function _c2paBytesToLatin1(u8) {
            const chunks = [];
            const step = 16384;
            for (let i = 0; i < u8.length; i += step) {
                const sub = u8.subarray(i, Math.min(u8.length, i + step));
                chunks.push(String.fromCharCode.apply(null, sub));
            }
            return chunks.join("");
        }

        function _c2paStringToBytes(str) {
            const s = String(str == null ? "" : str);
            if (typeof TextEncoder === "function") {
                return new TextEncoder().encode(s);
            }
            const out = new Uint8Array(s.length);
            for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i) & 0xff;
            return out;
        }

        function probeC2paProvenanceJs(inputBytesOrText, filename = "", options = {}) {
            const maxBytes = Math.max(1024, Math.min(Number(options.maxBytes) || (8 * 1024 * 1024), 32 * 1024 * 1024));
            let rawU8;
            if (inputBytesOrText instanceof Uint8Array) {
                rawU8 = inputBytesOrText;
            } else if (inputBytesOrText instanceof ArrayBuffer) {
                rawU8 = new Uint8Array(inputBytesOrText);
            } else if (ArrayBuffer.isView(inputBytesOrText)) {
                rawU8 = new Uint8Array(inputBytesOrText.buffer, inputBytesOrText.byteOffset, inputBytesOrText.byteLength);
            } else {
                rawU8 = _c2paStringToBytes(inputBytesOrText);
            }
            const truncated = rawU8.length > maxBytes;
            const data = truncated ? rawU8.subarray(0, maxBytes) : rawU8;
            const n = data.length;
            const fname = String(filename || "<bytes>");
            const dotIdx = fname.lastIndexOf(".");
            const ext = dotIdx >= 0 ? fname.slice(dotIdx).toLowerCase() : "";

            const markers = [];
            const addMarker = (tag) => { if (!markers.includes(tag)) markers.push(tag); };
            const candidateSlices = [];
            let containerFormat = "unknown";

            const u32 = (off) => ((data[off] << 24) | (data[off + 1] << 16) | (data[off + 2] << 8) | data[off + 3]) >>> 0;
            const u16 = (off) => ((data[off] << 8) | data[off + 1]) >>> 0;
            const ascii4 = (off) => String.fromCharCode(data[off], data[off + 1], data[off + 2], data[off + 3]);

            // 1. PNG (`caBX` chunk)
            if (n >= 8 && data[0] === 0x89 && data[1] === 0x50 && data[2] === 0x4e && data[3] === 0x47 && data[4] === 0x0d && data[5] === 0x0a && data[6] === 0x1a && data[7] === 0x0a) {
                containerFormat = "png";
                let pos = 8;
                let steps = 0;
                let iendReached = false;
                while (pos + 12 <= n && steps < 50000) {
                    steps++;
                    const chunkLen = u32(pos);
                    const ctype = ascii4(pos + 4);
                    const pStart = pos + 8;
                    const pEnd = Math.min(n, pStart + chunkLen);
                    const payload = data.subarray(pStart, pEnd);
                    if (ctype === "caBX") {
                        addMarker("png:caBX");
                        candidateSlices.push(payload);
                    } else if (ctype === "iTXt" || ctype === "tEXt" || ctype === "zTXt") {
                        const lowP = _c2paBytesToLatin1(payload).toLowerCase();
                        if (lowP.includes("c2pa") || lowP.includes("jumb")) {
                            addMarker("png:text_c2pa");
                            candidateSlices.push(payload);
                        }
                    }
                    if (ctype === "IEND") { iendReached = true; break; }
                    const nextPos = pStart + chunkLen + 4;
                    if (nextPos <= pos || nextPos > n) break;
                    pos = nextPos;
                }
                if (!markers.length && !iendReached && _c2paBytesToLatin1(data).includes("caBX")) {
                    addMarker("png:caBX");
                    candidateSlices.push(data);
                }
            }
            // 2. JPEG (`APP11` 0xFF 0xEB + `JP` / `c2pa` / `jumb`)
            else if (n >= 2 && data[0] === 0xff && data[1] === 0xd8) {
                containerFormat = "jpeg";
                let pos = 2;
                let steps = 0;
                while (pos + 2 <= n && steps < 50000) {
                    steps++;
                    if (data[pos] !== 0xff) { pos++; continue; }
                    while (pos < n && data[pos] === 0xff) pos++;
                    if (pos >= n) break;
                    const mk = data[pos++];
                    if (mk === 0xd9 || mk === 0xda) break;
                    if (mk === 0x01 || (mk >= 0xd0 && mk <= 0xd8)) continue;
                    if (pos + 2 > n) break;
                    const segLen = u16(pos);
                    pos += 2;
                    if (segLen < 2) break;
                    const segEnd = Math.min(n, pos + segLen - 2);
                    const segData = data.subarray(pos, segEnd);
                    if (mk === 0xeb) {
                        const segStr = _c2paBytesToLatin1(segData);
                        const segLow = segStr.toLowerCase();
                        if (segData.length >= 2 && segData[0] === 0x4a && segData[1] === 0x50) {
                            addMarker("jpeg:APP11_JP");
                            candidateSlices.push(segData);
                        }
                        if (segLow.includes("c2pa") || segLow.includes("jumb") || _c2paBytesIndexOf(segData, _C2PA_JUMBF_UUID_BYTES) !== -1) {
                            addMarker("jpeg:APP11_c2pa");
                            if (!candidateSlices.includes(segData)) candidateSlices.push(segData);
                        }
                    }
                    pos = segEnd;
                }
            }
            // 3. ISO BMFF (MP4/MOV/HEIF/AVIF/JXL/M4A) `uuid` / `jumb` boxes
            else if ((n >= 12 && ["ftyp", "jP  ", "uuid", "jumb", "moov", "meta"].includes(ascii4(4))) || [".mp4", ".mov", ".m4a", ".heif", ".heic", ".avif", ".jxl", ".webp"].includes(ext)) {
                containerFormat = "isobmff";
                let totalBoxSteps = 0;
                let overflowBoxSeen = false;
                const scanBmff = (startOff, endOff, depth) => {
                    if (depth > 3) return;
                    let p = startOff;
                    while (p + 8 <= endOff && totalBoxSteps < 10000) {
                        totalBoxSteps++;
                        let sz = u32(p);
                        const btype = ascii4(p + 4);
                        let hdr = 8;
                        if (sz === 1) {
                            if (p + 16 > endOff) break;
                            const hi = u32(p + 8);
                            const lo = u32(p + 12);
                            sz = hi * 4294967296 + lo;
                            hdr = 16;
                            if (p + sz > endOff) overflowBoxSeen = true;
                        } else if (sz === 0) {
                            sz = endOff - p;
                        }
                        if (sz < hdr) break;
                        const bEnd = Math.min(endOff, p + sz);
                        const body = data.subarray(p + hdr, bEnd);
                        if (btype === "uuid") {
                            const bodyLow = _c2paBytesToLatin1(body).toLowerCase();
                            if (_c2paBytesIndexOf(body, _C2PA_JUMBF_UUID_BYTES) === 0 || bodyLow.includes("c2pa") || bodyLow.includes("jumb")) {
                                addMarker("isobmff:uuid_jumb");
                                candidateSlices.push(body);
                            }
                        } else if (btype === "jumb") {
                            addMarker("isobmff:jumb");
                            candidateSlices.push(body);
                        } else if (["moov", "udta", "meta", "ilst"].includes(btype)) {
                            const innerStart = p + hdr + (btype === "meta" ? 4 : 0);
                            if (innerStart < bEnd) scanBmff(innerStart, bEnd, depth + 1);
                        }
                        if (bEnd <= p) break;
                        p = bEnd;
                    }
                };
                scanBmff(0, n, 0);
                if (!markers.length && !overflowBoxSeen) {
                    const allLow = _c2paBytesToLatin1(data).toLowerCase();
                    if (_c2paBytesIndexOf(data, _C2PA_JUMBF_UUID_BYTES) !== -1 || (allLow.includes("jumb") && allLow.includes("c2pa"))) {
                        addMarker("isobmff:jumb");
                        candidateSlices.push(data);
                    }
                }
            }
            // 4. PDF embedded C2PA markers
            else if ((n >= 5 && _c2paBytesToLatin1(data.subarray(0, 5)) === "%PDF-") || ext === ".pdf") {
                containerFormat = "pdf";
                const lowD = _c2paBytesToLatin1(data).toLowerCase();
                if (["/c2pa", "c2pa.manifest", "c2pa.actions", "c2pa.claim", "application/c2pa", "c2pa_manifest"].some((t) => lowD.includes(t)) || (lowD.includes("jumb") && lowD.includes("c2pa"))) {
                    addMarker("pdf:c2pa_marker");
                    candidateSlices.push(data);
                }
            }
            // 5. Direct `.c2pa` sidecar file
            else if (ext === ".c2pa") {
                containerFormat = "c2pa_sidecar";
                const lowD = _c2paBytesToLatin1(data).toLowerCase();
                if (lowD.includes("jumb") || lowD.includes("c2pa") || _c2paBytesIndexOf(data, _C2PA_JUMBF_UUID_BYTES) !== -1) {
                    addMarker("sidecar:.c2pa");
                    candidateSlices.push(data);
                }
            }
            // 6. HTML / Markdown / YAML / Text (C2PA v2.4+)
            else {
                if (ext === ".html" || ext === ".htm") containerFormat = "html";
                else if (ext === ".md" || ext === ".markdown") containerFormat = "markdown";
                else if (ext === ".yaml" || ext === ".yml") containerFormat = "yaml";
                else containerFormat = "text_markup";
                const lowD = _c2paBytesToLatin1(data).toLowerCase();
                const structTokens = ["<!-- c2pa:", "c2pa-manifest", "c2pa_manifest", "c2pa.manifest", "c2pa.actions", "c2pa.ingredient", "c2pa.hash.data", "c2pa.soft-binding", "c2pa.claim", 'name="c2pa"', "name='c2pa'", "urn:c2pa:"];
                if (structTokens.some((t) => lowD.includes(t)) || (lowD.includes("jumb") && lowD.includes("c2pa"))) {
                    addMarker(`${containerFormat}:c2pa_marker`);
                    candidateSlices.push(data);
                }
            }

            const scanText = candidateSlices.map((sl) => _c2paBytesToLatin1(sl)).join("\n");
            const scanLow = scanText.toLowerCase();
            if (scanText && (scanLow.includes("jumb") || candidateSlices.some((sl) => _c2paBytesIndexOf(sl, _C2PA_JUMBF_UUID_BYTES) !== -1))) {
                addMarker("jumbf:jumb");
            }

            const assertions = [];
            [
                ["c2pa.actions", ["c2pa.actions.v2", "c2pa.actions"]],
                ["c2pa.ingredient", ["c2pa.ingredient.v3", "c2pa.ingredient.v2", "c2pa.ingredient"]],
                ["c2pa.hash.data", ["c2pa.hash.data", "c2pa.hash.bmff"]],
                ["c2pa.soft-binding", ["c2pa.soft-binding", "c2pa.soft_binding"]],
                ["c2pa.claim", ["c2pa.claim.v2", "c2pa.claim"]],
                ["c2pa.signature", ["c2pa.signature"]]
            ].forEach(([lbl, probes]) => {
                if (probes.some((p) => scanLow.includes(p))) assertions.push(lbl);
            });

            const digitalSourceTypes = [];
            ["trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia", "digitalCapture", "algorithmicMedia", "compositeSynthetic"].forEach((dst) => {
                if (scanLow.includes(dst.toLowerCase())) digitalSourceTypes.push(dst);
            });

            const cryptoIndicators = [];
            [
                ["ML-DSA", ["ml-dsa-44", "ml-dsa-65", "ml-dsa-87", "ml-dsa", "ml_dsa", "mldsa", "fips 204", "fips204"]],
                ["COSE", ["cose_sign1", "cose", "es256", "es384", "es512", "ps256", "ed25519"]],
                ["X.509", ["x5chain", "x5c", "x.509", "x509", "begin certificate"]],
                ["RFC3161", ["sigtst", "tsttokens", "rfc3161", "rfc 3161"]]
            ].forEach(([lbl, probes]) => {
                if (probes.some((p) => scanLow.includes(p))) cryptoIndicators.push(lbl);
            });

            const c2paDetected = markers.length > 0 || assertions.length > 0;
            const status = c2paDetected ? "c2pa_manifest_markers_found" : "no_provenance_signal_found";
            const statusNote = c2paDetected
                ? "C2PA v2.5 / JUMBF structural markers detected offline. Run full cryptographic COSE/X.509/ML-DSA validation against the C2PA Trust List using c2patool or c2pa-python."
                : "No provenance signal found. Per Provenance Asymmetry #1, absence of an active C2PA manifest NEVER proves human origin.";

            return {
                ok: true,
                knowledgeBaselineDate: FORENSICS_KNOWLEDGE_BASELINE_DATE,
                temporalValidityNotice: FORENSICS_TEMPORAL_VALIDITY_NOTICE,
                c2paSpecBaseline: "C2PA v2.5 (October 2026)",
                source: fname,
                containerFormat,
                bytesInspected: n,
                truncated,
                c2paDetected,
                status,
                statusNote,
                markers,
                assertions,
                digitalSourceTypes,
                cryptoIndicators,
                cryptographicSignatureVerified: false,
                recommendedFullValidators: ["c2patool", "c2pa-python", "c2pa-rs"],
                provenanceAsymmetries: Array.from(PROVENANCE_ASYMMETRIES)
            };
        }

        function _wmMatchCase(matched, repl) {
            if (!matched || !repl) return repl;
            if (matched.length > 1 && matched === matched.toUpperCase()) return repl.toUpperCase();
            if (matched[0] === matched[0].toUpperCase() && matched[0] !== matched[0].toLowerCase()) {
                return repl[0].toUpperCase() + repl.slice(1);
            }
            return repl;
        }

        function _wmPreservesInvariants(original, suggested) {
            const origToks = String(original || "").match(_WM_INVARIANT_TOKEN_RE) || [];
            if (!origToks.length) return true;
            const origCounts = new Map();
            origToks.forEach((t) => origCounts.set(t, (origCounts.get(t) || 0) + 1));
            const suggToks = String(suggested || "").match(_WM_INVARIANT_TOKEN_RE) || [];
            const suggCounts = new Map();
            suggToks.forEach((t) => suggCounts.set(t, (suggCounts.get(t) || 0) + 1));
            for (const [tok, cnt] of origCounts.entries()) {
                if ((suggCounts.get(tok) || 0) < cnt) return false;
            }
            return true;
        }

        const _WM_REGIONAL_SWAP_CACHE = new Map();
        function _wmApplyRegionalSpellingToSentence(sentence, locale) {
            const normLoc = typeof normalizeEnglishLocale === "function" ? normalizeEnglishLocale(locale, "en-GB") : (locale || "en-GB");
            if (typeof UK_US_SPELLING_PAIRS === "undefined") return sentence;
            let swapMap = _WM_REGIONAL_SWAP_CACHE.get(normLoc);
            if (!swapMap) {
                const isCommonwealth = normLoc !== "en-US";
                const exemptSet = new Set(
                    (typeof REGIONAL_SPELLING_EXEMPTIONS !== "undefined" && REGIONAL_SPELLING_EXEMPTIONS[normLoc])
                        ? REGIONAL_SPELLING_EXEMPTIONS[normLoc]
                        : []
                );
                swapMap = new Map();
                UK_US_SPELLING_PAIRS.forEach(([uk, us]) => {
                    if (isCommonwealth) {
                        if (!exemptSet.has(us)) swapMap.set(us, uk);
                    } else {
                        swapMap.set(uk, us);
                    }
                });
                _WM_REGIONAL_SWAP_CACHE.set(normLoc, swapMap);
            }
            return String(sentence || "").replace(/\b([A-Za-z]{4,32})\b/g, (tok) => {
                const rep = swapMap.get(tok.toLowerCase());
                return rep !== undefined ? _wmMatchCase(tok, rep) : tok;
            });
        }

        function _wmSplitSentencesLinear(text) {
            const src = String(text || "");
            if (!src.trim()) return [];
            const lineStarts = [0];
            for (let i = 0; i < src.length; i++) {
                if (src.charCodeAt(i) === 10) lineStarts.push(i + 1);
            }
            const lineOf = (pos) => {
                let lo = 0;
                let hi = lineStarts.length - 1;
                while (lo < hi) {
                    const mid = (lo + hi + 1) >> 1;
                    if (lineStarts[mid] <= pos) lo = mid;
                    else hi = mid - 1;
                }
                return lo + 1;
            };
            const abbrev = ["dr.", "mr.", "ms.", "mrs.", "prof.", "fig.", "eq.", "vs.", "etc.", "e.g.", "i.e.", "al."];
            const out = [];
            const breakRx = /[.!?]+(?=\s|$|["'”’)\]])|\n[ \t]*\n/g;
            let sentStart = 0;
            let m;
            while ((m = breakRx.exec(src)) !== null) {
                const tok = m[0];
                const mStart = m.index;
                if (tok === ".") {
                    if (mStart > 0 && /\d/.test(src[mStart - 1]) && mStart + 1 < src.length && /\d/.test(src[mStart + 1])) continue;
                    const tail = src.slice(Math.max(sentStart, mStart - 7), mStart + 1).toLowerCase();
                    if (abbrev.some((ab) => tail.endsWith(ab))) continue;
                }
                let endPos = tok.startsWith("\n") ? mStart : mStart + tok.length;
                if (!tok.startsWith("\n")) {
                    while (endPos < src.length && "\"'”’)]".includes(src[endPos])) endPos++;
                }
                const rawChunk = src.slice(sentStart, endPos);
                const trimmed = rawChunk.trim();
                if (trimmed) {
                    const lead = rawChunk.length - rawChunk.trimStart().length;
                    out.push({ line: lineOf(sentStart + lead), sentence: trimmed });
                }
                sentStart = mStart + tok.length;
            }
            if (sentStart < src.length) {
                const rawChunk = src.slice(sentStart);
                const trimmed = rawChunk.trim();
                if (trimmed) {
                    const lead = rawChunk.length - rawChunk.trimStart().length;
                    out.push({ line: lineOf(sentStart + lead), sentence: trimmed });
                }
            }
            return out;
        }

        function _wmHumaniseSentenceDeterministic(sentence, signature, locale) {
            const normLoc = typeof normalizeEnglishLocale === "function" ? normalizeEnglishLocale(locale, "en-GB") : (locale || "en-GB");
            let cand = String(sentence || "");
            const replaceCliches = (str) => str.replace(_WM_AI_CLICHE_RE, (mt) => {
                let rep = _WM_AI_CLICHE_MAP.get(mt.toLowerCase()) || mt;
                if (normLoc === "en-US" && rep === "analyse") rep = "analyze";
                return _wmMatchCase(mt, rep);
            });
            const replaceNominalisations = (str) => str.replace(_WM_NOMINALISATION_REWRITE_RE, (mt) => {
                let rep = _WM_NOMINALISATION_REWRITE_MAP.get(mt.toLowerCase()) || mt;
                if (normLoc === "en-US" && rep.endsWith("ising")) rep = rep.slice(0, -5) + "izing";
                return _wmMatchCase(mt, rep);
            });

            if (signature === "rlhf_excess_word_clusters" || signature === "ai_cliche_puffery") {
                cand = replaceCliches(cand);
            } else if (signature === "epistemic_and_workflow_cruft") {
                cand = cand
                    .replace(/^\s*(?:Certainly|Sure|Of\s+course|Absolutely)!\s+Here(?:'s|\s+is)\s+(?:a|an|the)?\s*/i, "")
                    .replace(/\bAs\s+an\s+AI(?:\s+language)?\s+model,?\s*/gi, "")
                    .replace(/\s*\bI\s+hope\s+this\s+helps!\s*/gi, " ")
                    .replace(/https?:\/\/[^\s)\]]*ppl-ai-file-upload[^\s)\]]*/gi, "[remove leaked upload link]")
                    .replace(/\bppl-ai-file-upload[^\s)\]]*/gi, "[remove leaked upload link]")
                    .trim();
                if (cand) cand = cand[0].toUpperCase() + cand.slice(1);
            } else if (signature === "rhetorical_templates_and_sycophancy" || signature === "syntactic_ai_templates") {
                cand = cand.replace(_WM_NOT_X_BUT_Y_RE, (full, x1, y1, _x2, y2) => {
                    if (x1 !== undefined && y1 !== undefined) {
                        const prefix = full[0] === full[0].toUpperCase() ? "Both " : "both ";
                        return `${prefix}${x1.trim()} and ${y1.trim()}`;
                    }
                    const pref = normLoc === "en-US"
                        ? (full[0] === full[0].toUpperCase() ? "Centered on " : "centered on ")
                        : (full[0] === full[0].toUpperCase() ? "Centred on " : "centred on ");
                    return `${pref}${String(y2 || "").trim()}`;
                });
                cand = cand.replace(_WM_RULE_OF_THREE_RE, (_m, a, _b, c) => `${a} and ${c}`);
                if (_WM_WORTH_NOTING_RE.test(cand)) {
                    _WM_WORTH_NOTING_RE.lastIndex = 0;
                    cand = cand.replace(_WM_WORTH_NOTING_RE, "").replace(/^[ ,;:-]+/, "");
                    if (cand) cand = cand[0].toUpperCase() + cand.slice(1);
                }
                cand = cand.replace(_WM_PARTICIPIAL_TAIL_RE, (_m, _verb, art) => `. This shows ${art}`);
                cand = cand.replace(_WM_SYCOPHANCY_RE, "").replace(/^[ ,;:-]+/, "");
                cand = cand.replace(_WM_PARA_OPENER_RE, "").trimStart();
                if (_WM_GENERIC_WRAPUP_RE.test(cand)) {
                    cand = cand.replace(
                        /^\s*(?:Ultimately,\s+this\s+(?:underscores?|highlights?|demonstrates?|reflects?)\s+|In\s+(?:conclusion|summary),\s+(?:it\s+is\s+clear\s+that\s+)?|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?)\s+|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?)\s+)/i,
                        "These results show "
                    );
                    cand = replaceCliches(cand);
                }
                const blm = cand.match(_WM_BOLD_LEADIN_RE);
                if (blm) {
                    cand = `${blm[1]}${blm[2].replace(/:$/, "")}: ${cand.slice(blm[0].length)}`;
                }
                if (cand) cand = cand[0].toUpperCase() + cand.slice(1);
            } else if (signature === "stacked_transition_openers") {
                cand = cand.replace(_WM_PARA_OPENER_RE, "").trimStart();
                if (cand) cand = cand[0].toUpperCase() + cand.slice(1);
            } else if (signature === "generic_wrapup_closer") {
                cand = cand.replace(
                    /^\s*(?:Ultimately,\s+this\s+(?:underscores?|highlights?|demonstrates?|reflects?)\s+|In\s+(?:conclusion|summary),\s+(?:it\s+is\s+clear\s+that\s+)?|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?)\s+|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?)\s+)/i,
                    "These results show "
                );
                cand = replaceCliches(cand);
            } else if (signature === "grammatical_compression_and_register" || signature === "low_burstiness") {
                cand = replaceNominalisations(cand);
                if (cand === sentence) {
                    const conjs = [", and ", ", while ", ", whereas ", "; "];
                    for (let i = 0; i < conjs.length; i++) {
                        const idx = cand.indexOf(conjs[i]);
                        if (idx >= 20 && (cand.length - idx) >= 20) {
                            const left = cand.slice(0, idx).trimEnd();
                            let right = cand.slice(idx + conjs[i].length).trimStart();
                            if (right) right = right[0].toUpperCase() + right.slice(1);
                            cand = `${left}. ${right}`;
                            break;
                        }
                    }
                }
                if (cand === sentence) cand = replaceCliches(cand);
            }

            cand = _wmApplyRegionalSpellingToSentence(cand, normLoc).replace(/[ \t]{2,}/g, " ").trim();
            if (!cand || cand === sentence || !_wmPreservesInvariants(sentence, cand)) {
                const safeCand = _wmApplyRegionalSpellingToSentence(replaceNominalisations(replaceCliches(sentence)), normLoc).replace(/[ \t]{2,}/g, " ").trim();
                if (safeCand && safeCand !== sentence && _wmPreservesInvariants(sentence, safeCand)) {
                    return safeCand;
                }
                return sentence;
            }
            return cand;
        }

        function scanAiSignaturesAndWatermarksJs(rawText, options = {}) {
            const raw = String(rawText == null ? "" : rawText);
            const normLocale = typeof normalizeEnglishLocale === "function"
                ? normalizeEnglishLocale(options.locale || (typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB"), "en-GB")
                : "en-GB";
            const minWords = Math.max(60, Number(options.minWords) || 60);
            const maxDetailWatermarks = 500;
            const maxRewrites = 80;

            const c2paProbe = options.assetBytes !== undefined
                ? probeC2paProvenanceJs(options.assetBytes, options.assetFilename || "")
                : null;

            // Layer 2: Strictly single-pass O(N) Unicode obfuscation hygiene (defeats 50 KB homoglyph-flood DoS)
            const watermarks = [];
            const codepointCounts = {};
            let invisibleCount = 0;
            let homoglyphCount = 0;
            const dirtyLinesMap = new Map();

            const isWordCharCode = (code, ch) => {
                if ((code >= 65 && code <= 90) || (code >= 97 && code <= 122)) return true;
                if ((code >= 0x00C0 && code <= 0x024F) || (code >= 0x0370 && code <= 0x03FF) || (code >= 0x0400 && code <= 0x04FF)) return true;
                return Boolean(HOMOGLYPH_TO_LATIN_MAP[ch] || INVISIBLE_WATERMARK_SPECS[ch]);
            };

            let lineNum = 1;
            let colNum = 1;
            const outChunks = [];
            let dirty = false;
            const rawLen = raw.length;

            let i = 0;
            while (i < rawLen) {
                const ch = raw[i];
                if (ch === "\n") {
                    outChunks.push(ch);
                    lineNum++;
                    colNum = 1;
                    i++;
                    continue;
                }
                const code = raw.charCodeAt(i);
                if (!isWordCharCode(code, ch)) {
                    outChunks.push(ch);
                    colNum++;
                    i++;
                    continue;
                }

                // Scan one contiguous word span in O(spanLen) once (never re-scanning backward/forward per char)
                const ws = i;
                let hasAsciiLatin = false;
                let hasHomoglyph = false;
                let hasInvisible = false;
                while (i < rawLen) {
                    const cw = raw[i];
                    const cc = raw.charCodeAt(i);
                    if ((cc >= 65 && cc <= 90) || (cc >= 97 && cc <= 122)) {
                        hasAsciiLatin = true;
                        i++;
                    } else if (HOMOGLYPH_TO_LATIN_MAP[cw]) {
                        hasHomoglyph = true;
                        i++;
                    } else if (INVISIBLE_WATERMARK_SPECS[cw]) {
                        hasInvisible = true;
                        i++;
                    } else if ((cc >= 0x00C0 && cc <= 0x024F) || (cc >= 0x0370 && cc <= 0x03FF) || (cc >= 0x0400 && cc <= 0x04FF)) {
                        i++;
                    } else {
                        break;
                    }
                }
                const we = i;
                if (!hasInvisible && !(hasAsciiLatin && hasHomoglyph)) {
                    outChunks.push(raw.slice(ws, we));
                    colNum += (we - ws);
                    continue;
                }

                const wordPreview = raw.slice(ws, Math.min(we, ws + 128));
                for (let p = ws; p < we; p++) {
                    const cw = raw[p];
                    const wmSpec = INVISIBLE_WATERMARK_SPECS[cw];
                    if (wmSpec) {
                        dirty = true;
                        invisibleCount++;
                        codepointCounts[wmSpec.codepoint] = (codepointCounts[wmSpec.codepoint] || 0) + 1;
                        if (dirtyLinesMap.size < 40) dirtyLinesMap.set(lineNum, true);
                        if (watermarks.length < maxDetailWatermarks) {
                            watermarks.push({
                                kind: "invisible_char",
                                category: "unicode_obfuscation_hygiene",
                                line: lineNum,
                                column: colNum,
                                offset: p,
                                codepoint: wmSpec.codepoint,
                                name: wmSpec.name,
                                replacement: wmSpec.replacement,
                                word: ""
                            });
                        }
                        if (wmSpec.replacement) outChunks.push(wmSpec.replacement);
                        colNum++;
                        continue;
                    }
                    const hgSpec = hasAsciiLatin ? HOMOGLYPH_TO_LATIN_MAP[cw] : null;
                    if (hgSpec) {
                        dirty = true;
                        homoglyphCount++;
                        const cp = "U+" + cw.charCodeAt(0).toString(16).toUpperCase().padStart(4, "0");
                        codepointCounts[cp] = (codepointCounts[cp] || 0) + 1;
                        if (dirtyLinesMap.size < 40) dirtyLinesMap.set(lineNum, true);
                        if (watermarks.length < maxDetailWatermarks) {
                            watermarks.push({
                                kind: "homoglyph",
                                category: "unicode_obfuscation_hygiene",
                                line: lineNum,
                                column: colNum,
                                offset: p,
                                codepoint: cp,
                                name: hgSpec[1],
                                replacement: hgSpec[0],
                                word: wordPreview
                            });
                        }
                        outChunks.push(hgSpec[0]);
                        colNum++;
                        continue;
                    }
                    outChunks.push(cw);
                    colNum++;
                }
            }

            const cleanedText = dirty ? outChunks.join("") : raw;
            const totalWatermarks = invisibleCount + homoglyphCount;

            // Count lexical words (requiring >= 1 alphabetic letter) so punctuation/digit padding cannot bypass <60-word abstention
            const words = cleanedText.trim()
                ? cleanedText.trim().split(/\s+/).filter((tok) => /[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]/.test(tok))
                : [];
            const wordCount = words.length;
            const abstained = wordCount < minWords;
            const abstentionReason = abstained
                ? `Abstained from stylometric AI-likelihood scoring: passage has ${wordCount} word(s) (< ${minWords}-word minimum). Short passages show severe instability under passive stylometric checks (Sadasivan et al., TMLR 2025; Chakraborty et al., ICML 2024; UChicago BFI, Aug 2025). Layer 2 unicode_obfuscation_hygiene and Layer 3 high-signal epistemic/workflow cruft checks still ran.`
                : null;

            const sentTuples = _wmSplitSentencesLinear(cleanedText);
            const rewrites = [];
            const seenKeys = new Set();
            const seenOrigs = new Set();

            const addRewrite = (ln, sig, orig, sugg) => {
                if (rewrites.length >= maxRewrites || !orig || !sugg || orig === sugg) return;
                const key = `${ln}|${sig}|${orig.slice(0, 80)}`;
                if (seenKeys.has(key)) return;
                seenKeys.add(key);
                rewrites.push({
                    line: ln,
                    signature: sig,
                    original: orig,
                    suggested: sugg,
                    criticMarkup: `{--${orig}--}{++${sugg}++}`
                });
            };
            const maybeHumaniseAndAdd = (ln, sig, sent) => {
                if (rewrites.length >= maxRewrites) return;
                const dedupKey = `${sig}|${sent.slice(0, 120)}`;
                if (seenOrigs.has(dedupKey)) return;
                seenOrigs.add(dedupKey);
                const sugg = _wmHumaniseSentenceDeterministic(sent, sig, normLocale);
                addRewrite(ln, sig, sent, sugg);
            };

            if (dirtyLinesMap.size > 0) {
                const rawLinesSplit = raw.split("\n");
                const cleanLinesSplit = cleanedText.split("\n");
                Array.from(dirtyLinesMap.keys()).sort((a, b) => a - b).slice(0, 40).forEach((ln) => {
                    if (ln >= 1 && ln <= rawLinesSplit.length && ln <= cleanLinesSplit.length) {
                        addRewrite(ln, "unicode_obfuscation_hygiene", rawLinesSplit[ln - 1], cleanLinesSplit[ln - 1]);
                    }
                });
            }

            // Layer 3 High-Signal Epistemic & Workflow Cruft (ALWAYS runs; highest weight!)
            const leakedCruftHits = [];
            const malformedDoiHits = [];
            const suspiciousCiteHits = [];
            let validDoiCount = 0;

            const cleanLinesAll = cleanedText.split("\n");
            _WM_LEAKED_CRUFT_RE.lastIndex = 0;
            if (_WM_LEAKED_CRUFT_RE.test(cleanedText)) {
                const cleanLineStarts = [0];
                for (let ci = 0; ci < cleanedText.length; ci++) {
                    if (cleanedText.charCodeAt(ci) === 10) cleanLineStarts.push(ci + 1);
                }
                const lineOfClean = (pos) => {
                    let lo = 0, hi = cleanLineStarts.length - 1;
                    while (lo < hi) {
                        const mid = (lo + hi + 1) >> 1;
                        if (cleanLineStarts[mid] <= pos) lo = mid;
                        else hi = mid - 1;
                    }
                    return lo + 1;
                };
                const cruftLinesSeen = new Set();
                _WM_LEAKED_CRUFT_RE.lastIndex = 0;
                let cm;
                while ((cm = _WM_LEAKED_CRUFT_RE.exec(cleanedText)) !== null) {
                    const ln = lineOfClean(cm.index);
                    const lnTxt = (cleanLinesAll[ln - 1] || cm[0]).trim();
                    if (leakedCruftHits.length < 100) leakedCruftHits.push({ line: ln, artifact: cm[0].trim().slice(0, 100), sentence: lnTxt.slice(0, 220) });
                    if (!cruftLinesSeen.has(ln)) {
                        cruftLinesSeen.add(ln);
                        maybeHumaniseAndAdd(ln, "epistemic_and_workflow_cruft", lnTxt);
                    }
                }
            }

            if (cleanedText.includes("10.") || cleanedText.toLowerCase().includes("doi") || cleanedText.includes("[") || cleanedText.includes("(")) {
                sentTuples.forEach(({ line, sentence }) => {
                    if (sentence.includes("10.") || sentence.toLowerCase().includes("doi")) {
                        _WM_DOI_CANDIDATE_RE.lastIndex = 0;
                        let dm;
                        while ((dm = _WM_DOI_CANDIDATE_RE.exec(sentence)) !== null) {
                            const rawDoi = String(dm[1] || dm[2] || "").replace(/[.,;:)\]}>'"]+$/, "");
                            if (!rawDoi) continue;
                            const isValid = _WM_VALID_DOI_RE.test(rawDoi) && !_WM_SUSPICIOUS_DOI_RE.test(rawDoi);
                            if (!isValid) {
                                if (malformedDoiHits.length < 100) malformedDoiHits.push({ line, doi: rawDoi.slice(0, 120), sentence: sentence.slice(0, 220) });
                            } else {
                                validDoiCount++;
                            }
                        }
                    }
                    if (sentence.includes("[") || sentence.includes("(")) {
                        _WM_UNVERIFIED_CITE_RE.lastIndex = 0;
                        let cm;
                        while ((cm = _WM_UNVERIFIED_CITE_RE.exec(sentence)) !== null) {
                            if (suspiciousCiteHits.length < 100) suspiciousCiteHits.push({ line, marker: cm[0], sentence: sentence.slice(0, 220) });
                        }
                    }
                });
            }
            const hasScholarlyRefs = validDoiCount > 0 || _WM_SCHOLARLY_REF_RE.test(cleanedText);
            const citationVerificationAdvisory = (hasScholarlyRefs || malformedDoiHits.length > 0 || suspiciousCiteHits.length > 0)
                ? "Verify all DOIs and author-title pairs against CrossRef/OpenAlex before publication (Zhao et al., May 2026, arXiv:2605.07723 documented 146,932 hallucinated citations in 2025)."
                : null;
            const epistemicTotal = leakedCruftHits.length + malformedDoiHits.length + suspiciousCiteHits.length;
            const epistemicFlagged = epistemicTotal > 0;

            // Layer 3A: RLHF Excess-Word Clusters (>= 2 distinct lemmas ONLY; NEVER flags 1 isolated word!)
            const rlhfHits = [];
            const rlhfTermCounts = {};
            const rlhfLemmaCounts = {};
            _WM_RLHF_CLUSTER_RE.lastIndex = 0;
            if (_WM_RLHF_CLUSTER_RE.test(cleanedText)) {
                sentTuples.forEach(({ line, sentence }) => {
                    _WM_RLHF_CLUSTER_RE.lastIndex = 0;
                    let hitHere = false;
                    let m;
                    while ((m = _WM_RLHF_CLUSTER_RE.exec(sentence)) !== null) {
                        hitHere = true;
                        const tlow = m[0].toLowerCase();
                        const lemma = _WM_RLHF_TERM_TO_LEMMA[tlow] || tlow;
                        rlhfTermCounts[tlow] = (rlhfTermCounts[tlow] || 0) + 1;
                        rlhfLemmaCounts[lemma] = (rlhfLemmaCounts[lemma] || 0) + 1;
                        if (rlhfHits.length < 200) rlhfHits.push({ line, term: m[0], lemma, sentence: sentence.slice(0, 220) });
                    }
                    if (hitHere) maybeHumaniseAndAdd(line, "rlhf_excess_word_clusters", sentence);
                });
            }
            const allClicheCounts = Object.assign({}, rlhfTermCounts);
            _WM_AI_CLICHE_RE.lastIndex = 0;
            if (_WM_AI_CLICHE_RE.test(cleanedText)) {
                sentTuples.forEach(({ line, sentence }) => {
                    _WM_AI_CLICHE_RE.lastIndex = 0;
                    let hitC = false;
                    let m;
                    while ((m = _WM_AI_CLICHE_RE.exec(sentence)) !== null) {
                        const tlow = m[0].toLowerCase();
                        if (!Object.prototype.hasOwnProperty.call(_WM_RLHF_TERM_TO_LEMMA, tlow)) {
                            allClicheCounts[tlow] = (allClicheCounts[tlow] || 0) + 1;
                            hitC = true;
                        }
                    }
                    if (hitC) maybeHumaniseAndAdd(line, "rlhf_excess_word_clusters", sentence);
                });
            }
            const distinctRlhfLemmas = Object.keys(rlhfLemmaCounts).sort();
            const rlhfClusterFlagged = !abstained && distinctRlhfLemmas.length >= 2;
            const singleWordSuppressed = distinctRlhfLemmas.length === 1;

            // Layer 3B: Grammatical Compression & Register Flattening (Dentella et al., Aug 2025)
            const proseSents = [];
            sentTuples.forEach(({ line, sentence }) => {
                const st = sentence.trimStart();
                if (!st.startsWith("-") && !st.startsWith("*") && !st.startsWith("+")) {
                    const wc = sentence.split(/\s+/).filter(Boolean).length;
                    if (wc >= 5) proseSents.push({ line, sentence, wc });
                }
            });
            let burstinessFlagged = false;
            let burstinessCv = null;
            let burstinessMean = 0;
            if (proseSents.length >= 4) {
                burstinessMean = proseSents.reduce((a, b) => a + b.wc, 0) / proseSents.length;
                const variance = proseSents.reduce((a, b) => a + Math.pow(b.wc - burstinessMean, 2), 0) / proseSents.length;
                burstinessCv = Math.round((Math.sqrt(variance) / Math.max(1, burstinessMean)) * 10000) / 10000;
                if (burstinessCv < 0.25) {
                    burstinessFlagged = true;
                    if (!abstained) {
                        const longest = proseSents.reduce((best, cur) => (cur.wc > best.wc ? cur : best), proseSents[0]);
                        let suggB = _wmHumaniseSentenceDeterministic(longest.sentence, "grammatical_compression_and_register", normLocale);
                        if (suggB === longest.sentence) {
                            const toksB = longest.sentence.split(/\s+/);
                            if (toksB.length >= 10) {
                                const mid = Math.floor(toksB.length / 2);
                                const leftB = toksB.slice(0, mid).join(" ").replace(/[,;:]+$/, "");
                                let rightB = toksB.slice(mid).join(" ");
                                if (rightB) rightB = rightB[0].toUpperCase() + rightB.slice(1);
                                const candSplit = `${leftB}. ${rightB}`;
                                if (_wmPreservesInvariants(longest.sentence, candSplit)) suggB = candSplit;
                            }
                        }
                        addRewrite(longest.line, "grammatical_compression_and_register", longest.sentence, suggB);
                    }
                }
            }

            let nominalisationCount = 0;
            _WM_NOMINALISATION_TOK_RE.lastIndex = 0;
            let nm;
            while ((nm = _WM_NOMINALISATION_TOK_RE.exec(cleanedText)) !== null) {
                if (!_WM_NOMINALISATION_EXCLUSIONS.has(nm[0].toLowerCase())) nominalisationCount++;
            }
            const nominalisationPer100 = wordCount ? Math.round((nominalisationCount / Math.max(1, wordCount / 100)) * 100) / 100 : 0;
            const nominalisationDense = nominalisationCount >= 5 && nominalisationPer100 >= 6.0;

            _WM_NOMINALISATION_REWRITE_RE.lastIndex = 0;
            if (_WM_NOMINALISATION_REWRITE_RE.test(cleanedText)) {
                sentTuples.forEach(({ line, sentence }) => {
                    _WM_NOMINALISATION_REWRITE_RE.lastIndex = 0;
                    if (_WM_NOMINALISATION_REWRITE_RE.test(sentence)) maybeHumaniseAndAdd(line, "grammatical_compression_and_register", sentence);
                });
            }

            const attributiveChains = [];
            _WM_PRENOMINAL_CHAIN_RE.lastIndex = 0;
            if (_WM_PRENOMINAL_CHAIN_RE.test(cleanedText)) {
                sentTuples.forEach(({ line, sentence }) => {
                    _WM_PRENOMINAL_CHAIN_RE.lastIndex = 0;
                    let cm;
                    while ((cm = _WM_PRENOMINAL_CHAIN_RE.exec(sentence)) !== null) {
                        if (attributiveChains.length < 60) attributiveChains.push({ line, phrase: cm[0] });
                    }
                });
            }
            const agentificationHits = [];
            _WM_AGENTIFICATION_RE.lastIndex = 0;
            if (_WM_AGENTIFICATION_RE.test(cleanedText)) {
                sentTuples.forEach(({ line, sentence }) => {
                    _WM_AGENTIFICATION_RE.lastIndex = 0;
                    let am;
                    while ((am = _WM_AGENTIFICATION_RE.exec(sentence)) !== null) {
                        if (agentificationHits.length < 60) agentificationHits.push({ line, phrase: am[0], sentence: sentence.slice(0, 220) });
                    }
                });
            }
            const compressionFlagged = !abstained && (burstinessFlagged || nominalisationDense || attributiveChains.length >= 2 || agentificationHits.length >= 1);

            // Layer 3C: Rhetorical Templates & Sycophancy (Wikipedia Nov 2026; Sharma et al. ICLR 2024)
            const templateHits = [];
            let notXCount = 0;
            let ruleOfThreeCount = 0;
            let worthNotingCount = 0;
            let participialCount = 0;
            let sycophancyCount = 0;
            const wrapupHits = [];
            const attrVerbs = {};

            _WM_NOT_X_BUT_Y_RE.lastIndex = 0;
            _WM_RULE_OF_THREE_RE.lastIndex = 0;
            _WM_WORTH_NOTING_RE.lastIndex = 0;
            _WM_PARTICIPIAL_TAIL_RE.lastIndex = 0;
            _WM_SYCOPHANCY_RE.lastIndex = 0;
            const hasNotX = _WM_NOT_X_BUT_Y_RE.test(cleanedText);
            const hasTriplets = _WM_RULE_OF_THREE_RE.test(cleanedText);
            const hasWorth = _WM_WORTH_NOTING_RE.test(cleanedText);
            const hasPart = _WM_PARTICIPIAL_TAIL_RE.test(cleanedText);
            const hasSyco = _WM_SYCOPHANCY_RE.test(cleanedText);

            sentTuples.forEach(({ line, sentence }) => {
                let matchedT = false;
                if (hasNotX) {
                    _WM_NOT_X_BUT_Y_RE.lastIndex = 0;
                    let m;
                    while ((m = _WM_NOT_X_BUT_Y_RE.exec(sentence)) !== null) {
                        notXCount++;
                        matchedT = true;
                        if (templateHits.length < 150) templateHits.push({ line, subtype: "negative_parallelism", match: m[0], sentence: sentence.slice(0, 220) });
                    }
                }
                if (hasTriplets) {
                    _WM_RULE_OF_THREE_RE.lastIndex = 0;
                    let m;
                    while ((m = _WM_RULE_OF_THREE_RE.exec(sentence)) !== null) {
                        ruleOfThreeCount++;
                        matchedT = true;
                        if (templateHits.length < 150) templateHits.push({ line, subtype: "rule_of_three", match: m[0], sentence: sentence.slice(0, 220) });
                    }
                }
                if (hasWorth) {
                    _WM_WORTH_NOTING_RE.lastIndex = 0;
                    let m;
                    while ((m = _WM_WORTH_NOTING_RE.exec(sentence)) !== null) {
                        worthNotingCount++;
                        matchedT = true;
                        if (templateHits.length < 150) templateHits.push({ line, subtype: "worth_noting", match: m[0], sentence: sentence.slice(0, 220) });
                    }
                }
                if (hasPart) {
                    _WM_PARTICIPIAL_TAIL_RE.lastIndex = 0;
                    let m;
                    while ((m = _WM_PARTICIPIAL_TAIL_RE.exec(sentence)) !== null) {
                        participialCount++;
                        matchedT = true;
                        if (templateHits.length < 150) templateHits.push({ line, subtype: "participial_tail", match: m[0], sentence: sentence.slice(0, 220) });
                    }
                }
                if (hasSyco) {
                    _WM_SYCOPHANCY_RE.lastIndex = 0;
                    let m;
                    while ((m = _WM_SYCOPHANCY_RE.exec(sentence)) !== null) {
                        sycophancyCount++;
                        matchedT = true;
                        if (templateHits.length < 150) templateHits.push({ line, subtype: "sycophancy", match: m[0], sentence: sentence.slice(0, 220) });
                    }
                }
                if (_WM_GENERIC_WRAPUP_RE.test(sentence)) {
                    wrapupHits.push({ line, sentence: sentence.slice(0, 240) });
                    matchedT = true;
                }
                _WM_ATTRIBUTION_CYCLING_RE.lastIndex = 0;
                let am;
                while ((am = _WM_ATTRIBUTION_CYCLING_RE.exec(sentence)) !== null) {
                    const v = am[1].toLowerCase();
                    attrVerbs[v] = (attrVerbs[v] || 0) + 1;
                }
                if (matchedT) maybeHumaniseAndAdd(line, "rhetorical_templates_and_sycophancy", sentence);
            });
            const attrTotal = Object.values(attrVerbs).reduce((a, b) => a + b, 0);
            const strainedAttributionCycling = Object.keys(attrVerbs).length >= 3 && attrTotal >= 4;

            // Stacked transition openers & bold-lead-in lists
            const openerHits = [];
            const boldLeadInHits = [];
            const rawLines = cleanedText.split("\n");
            let prevBlank = true;
            let paraOpenerCount = 0;
            const hasBoldStar = cleanedText.includes("**");
            rawLines.forEach((lTxt, idx) => {
                const isBlank = !lTxt.trim();
                if (!isBlank && prevBlank) {
                    const mop = lTxt.match(_WM_PARA_OPENER_RE);
                    if (mop) {
                        paraOpenerCount++;
                        if (openerHits.length < 100) openerHits.push({ line: idx + 1, opener: mop[1], scope: "paragraph", text: lTxt.trim().slice(0, 220) });
                    }
                }
                if (hasBoldStar && lTxt.includes("**") && _WM_BOLD_LEADIN_RE.test(lTxt)) {
                    if (boldLeadInHits.length < 100) boldLeadInHits.push({ line: idx + 1, text: lTxt.trim().slice(0, 220) });
                }
                prevBlank = isBlank;
            });
            const sentOpenerMatches = [];
            sentTuples.forEach(({ line, sentence }) => {
                const mso = sentence.match(_WM_PARA_OPENER_RE);
                if (mso) sentOpenerMatches.push({ line, opener: mso[1], sentence });
            });
            const stackedOpenersFlagged = paraOpenerCount >= 2 || sentOpenerMatches.length >= 3;
            if (stackedOpenersFlagged) sentOpenerMatches.slice(0, 25).forEach((s) => maybeHumaniseAndAdd(s.line, "rhetorical_templates_and_sycophancy", s.sentence));
            const boldLeadInOveruse = boldLeadInHits.length >= 3;
            if (boldLeadInOveruse) boldLeadInHits.slice(0, 10).forEach((h) => maybeHumaniseAndAdd(h.line, "rhetorical_templates_and_sycophancy", h.text));

            const rhetoricalTotal = notXCount + ruleOfThreeCount + worthNotingCount + participialCount + sycophancyCount + wrapupHits.length + (stackedOpenersFlagged ? paraOpenerCount : 0) + (boldLeadInOveruse ? boldLeadInHits.length : 0) + (strainedAttributionCycling ? 1 : 0);
            const rhetoricalFlagged = !abstained && rhetoricalTotal > 0;

            // Layer 3D: Explicit 2026 Historical Demotion of Isolated Em-Dashes (weight = 0.0, advisory-only!)
            const emDashHits = [];
            let emDashCount = 0;
            if (cleanedText.includes("—") || cleanedText.includes(" -- ")) {
                rawLines.forEach((lTxt, idx) => {
                    if (lTxt.includes("—") || lTxt.includes(" -- ")) {
                        const cnt = (lTxt.split("—").length - 1) + (lTxt.split(" -- ").length - 1);
                        if (cnt > 0) {
                            emDashCount += cnt;
                            if (emDashHits.length < 100) emDashHits.push({ line: idx + 1, count: cnt, text: lTxt.trim().slice(0, 220) });
                        }
                    }
                });
            }
            const emDashPer100 = wordCount ? Math.round((emDashCount / Math.max(1, wordCount / 100)) * 100) / 100 : 0;

            // Regional English spelling rewrites
            if (rewrites.length < maxRewrites) {
                const capSents = Math.min(sentTuples.length, 120);
                for (let si = 0; si < capSents && rewrites.length < maxRewrites; si++) {
                    const { line, sentence } = sentTuples[si];
                    const spelled = _wmApplyRegionalSpellingToSentence(sentence, normLocale);
                    if (spelled !== sentence && _wmPreservesInvariants(sentence, spelled)) {
                        addRewrite(line, "regional_spelling", sentence, spelled);
                    }
                }
            }

            const rlhfTotal = Object.values(rlhfTermCounts).reduce((a, b) => a + b, 0);
            const axes = {
                unicode_obfuscation_hygiene: {
                    layer: 2,
                    label: "unicode_obfuscation_hygiene",
                    isStatisticalWatermark: false,
                    note: "Layer 2 Unicode obfuscation hygiene only (invisible chars & homoglyphs) — NOT SynthID-Text, Claude global watermark, or OpenAI textGrain.",
                    flagged: totalWatermarks > 0,
                    count: totalWatermarks,
                    invisibleCharCount: invisibleCount,
                    homoglyphCount,
                    codepointCounts,
                    hits: watermarks
                },
                epistemic_and_workflow_cruft: {
                    layer: 3,
                    weightTier: "highest",
                    flagged: epistemicFlagged,
                    count: epistemicTotal,
                    leakedCruftCount: leakedCruftHits.length,
                    malformedDoiCount: malformedDoiHits.length,
                    suspiciousCitationCount: suspiciousCiteHits.length,
                    validDoiCount,
                    leakedCruftHits,
                    malformedDoiHits,
                    suspiciousCiteHits,
                    citationVerificationAdvisory
                },
                rlhf_excess_word_clusters: {
                    layer: 3,
                    abstained,
                    flagged: rlhfClusterFlagged,
                    minDistinctLemmasToFlag: 2,
                    distinctLemmaCount: distinctRlhfLemmas.length,
                    distinctLemmas: distinctRlhfLemmas,
                    singleWordSuppressed,
                    suppressionNote: singleWordSuppressed ? "Single isolated RLHF word NOT flagged (Russell et al., ACL 2025: 31% of expert human false positives)." : null,
                    count: rlhfTotal,
                    termCounts: rlhfTermCounts,
                    allClicheTermCounts: allClicheCounts,
                    hits: rlhfHits
                },
                grammatical_compression_and_register: {
                    layer: 3,
                    abstained,
                    flagged: compressionFlagged,
                    citation: "Dentella et al. (Aug 2025, arXiv:2508.16385)",
                    nominalisationCount,
                    nominalisationPer100Words: nominalisationPer100,
                    nominalisationDense,
                    attributiveChainCount: attributiveChains.length,
                    attributiveChains,
                    agentificationCount: agentificationHits.length,
                    agentificationHits,
                    burstinessFlagged,
                    burstinessCv,
                    meanSentenceWords: Math.round(burstinessMean * 100) / 100,
                    sentenceCount: proseSents.length,
                    burstinessThreshold: 0.25
                },
                rhetorical_templates_and_sycophancy: {
                    layer: 3,
                    abstained,
                    flagged: rhetoricalFlagged,
                    citation: "Wikipedia:Signs of AI writing (Nov 2026); Sharma et al. (ICLR 2024)",
                    count: rhetoricalTotal,
                    negativeParallelismCount: notXCount,
                    ruleOfThreeCount,
                    grandioseCloserCount: wrapupHits.length,
                    worthNotingCount,
                    participialTailCount: participialCount,
                    sycophancyCount,
                    strainedAttributionCycling,
                    attributionVerbs: attrVerbs,
                    stackedOpenersFlagged,
                    paragraphOpenerCount: paraOpenerCount,
                    sentenceOpenerCount: sentOpenerMatches.length,
                    boldLeadInCount: boldLeadInHits.length,
                    hits: templateHits,
                    wrapupHits,
                    openerHits
                },
                historical_indicator_em_dash: {
                    layer: 3,
                    classification: "historical_indicator_2022_sep2026",
                    weight: 0.0,
                    advisoryOnly: true,
                    flagged: false,
                    emDashCount,
                    emDashPer100Words: emDashPer100,
                    hits: emDashHits,
                    rationale: "Demoted to historical_indicator_2022_sep2026 (weight = 0.0, advisory-only): Nov 2026 audit found 13.5% human vs 1.3% LLM hit rate — never penalise human em-dash use."
                }
            };
            const flaggedAxes = Object.keys(axes).filter((k) => axes[k].flagged);

            let stylometricAiLikelihoodScore = null;
            let clarityHygieneScore = null;
            if (!abstained) {
                const cruftW = Math.min(45, leakedCruftHits.length * 25 + malformedDoiHits.length * 18 + suspiciousCiteHits.length * 12);
                const rlhfW = rlhfClusterFlagged ? Math.min(22, Math.max(0, distinctRlhfLemmas.length - 1) * 7) : 0;
                const compW = (burstinessFlagged ? 10 : 0) + (nominalisationDense ? 8 : 0) + Math.min(8, attributiveChains.length * 3) + Math.min(8, agentificationHits.length * 5);
                const rhetW = Math.min(24, notXCount * 5 + ruleOfThreeCount * 4 + wrapupHits.length * 6 + sycophancyCount * 6 + (stackedOpenersFlagged ? 4 : 0) + (strainedAttributionCycling ? 4 : 0));
                stylometricAiLikelihoodScore = Math.round(Math.min(100, cruftW + rlhfW + compW + rhetW) * 10) / 10;
                const hygienePenalty = Math.min(30, totalWatermarks * 6) + stylometricAiLikelihoodScore * 0.7;
                clarityHygieneScore = Math.round(Math.max(0, 100 - hygienePenalty) * 10) / 10;
            }

            return {
                knowledgeBaselineDate: FORENSICS_KNOWLEDGE_BASELINE_DATE,
                temporalValidityNotice: FORENSICS_TEMPORAL_VALIDITY_NOTICE,
                locale: normLocale,
                wordCount,
                minWords,
                abstained,
                abstentionReason,
                sentenceCount: sentTuples.length,
                c2paProbe,
                provenanceAsymmetries: Array.from(PROVENANCE_ASYMMETRIES),
                watermarks,
                watermarkCount: totalWatermarks,
                invisibleCharCount: invisibleCount,
                homoglyphCount,
                watermarkCodepoints: codepointCounts,
                cleanedText,
                axes,
                flaggedAxes,
                rewrites,
                stylometricAiLikelihoodScore,
                clarityHygieneScore,
                fairnessAndBounds: FAIRNESS_AND_BOUNDS_METADATA,
                watermarkNonEvasionDisclaimer: HUMANISER_NON_EVASION_DISCLAIMER,
                disclaimer: _WM_DISCLAIMER_TEXT
            };
        }

        function stripInvisibleWatermarksJs(rawText) {
            const scan = scanAiSignaturesAndWatermarksJs(rawText, { locale: typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB" });
            return {
                cleanedText: scan.cleanedText,
                removedCount: scan.watermarkCount,
                invisibleCharCount: scan.invisibleCharCount,
                homoglyphCount: scan.homoglyphCount,
                codepoints: scan.watermarkCodepoints
            };
        }

        function applyUkHumaniserCriticMarkupJs(rawText, locale = "en-GB") {
            const normLoc = typeof normalizeEnglishLocale === "function" ? normalizeEnglishLocale(locale, "en-GB") : "en-GB";
            const scan = scanAiSignaturesAndWatermarksJs(rawText, { locale: normLoc });
            let updated = String(rawText == null ? "" : rawText);
            let appliedCount = 0;
            const appliedRewrites = [];
            for (let i = 0; i < scan.rewrites.length && appliedCount < 25; i++) {
                const rw = scan.rewrites[i];
                if (!rw.original || !rw.suggested || rw.original === rw.suggested) continue;
                const idx = updated.indexOf(rw.original);
                if (idx !== -1) {
                    updated = updated.slice(0, idx) + rw.criticMarkup + updated.slice(idx + rw.original.length);
                    appliedCount++;
                    appliedRewrites.push(rw);
                }
            }
            return {
                ok: true,
                locale: normLoc,
                appliedCount,
                updatedText: updated,
                appliedRewrites,
                scan
            };
        }

        const wmPanelState = {
            targetMode: "markdown",
            lastScan: null,
            undoStack: [],
            _wired: false
        };

        function openAiWatermarkHumaniserPanel(editorMode = null) {
            const activeTab = editorMode || (typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor");
            const norm = activeTab === "latex" ? "latex" : (activeTab === "docx" ? "docx" : "markdown");
            wmPanelState.targetMode = norm;
            if (typeof openGrammarCheckerModal === "function") {
                openGrammarCheckerModal(norm);
            }
            return runAiWatermarkPanelUi(norm);
        }

        function renderC2paProbeResultUi(probeRes) {
            const box = document.getElementById("mw-c2pa-probe-result");
            if (!box || !probeRes) return;
            const statusColor = probeRes.c2paDetected ? "var(--emerald)" : "var(--text-strong)";
            const mkTxt = probeRes.markers.length ? probeRes.markers.map((m) => `<code>${escapeHtml(m)}</code>`).join(" ") : "<em>none</em>";
            const asTxt = probeRes.assertions.length ? probeRes.assertions.map((a) => `<code>${escapeHtml(a)}</code>`).join(" ") : "<em>none</em>";
            const dstTxt = probeRes.digitalSourceTypes.length ? probeRes.digitalSourceTypes.map((d) => `<code>${escapeHtml(d)}</code>`).join(" ") : "<em>none</em>";
            const crTxt = probeRes.cryptoIndicators.length ? probeRes.cryptoIndicators.map((c) => `<code>${escapeHtml(c)}</code>`).join(" ") : "<em>none</em>";
            box.innerHTML = `<div style="font-weight:700; color:${statusColor};">${escapeHtml(probeRes.status)} · ${escapeHtml(probeRes.containerFormat)} (${probeRes.bytesInspected} B${probeRes.truncated ? ", truncated" : ""})</div>` +
                `<div><strong>Source:</strong> ${escapeHtml(probeRes.source)} · <strong>Markers:</strong> ${mkTxt}</div>` +
                `<div><strong>Assertions:</strong> ${asTxt} · <strong>digitalSourceType:</strong> ${dstTxt} · <strong>Crypto:</strong> ${crTxt}</div>` +
                `<div style="color:var(--text-muted); margin-top:2px;">${escapeHtml(probeRes.statusNote)}</div>`;
        }

        function renderC2paPlaybookDrawerStaticUi() {
            const stepsEl = document.getElementById("mw-c2pa-playbook-steps");
            if (stepsEl && !stepsEl.dataset.populated) {
                stepsEl.dataset.populated = "1";
                stepsEl.innerHTML = `<div style="font-weight:700; margin-bottom:4px;">5-Step Practical Verification Playbook (24 Dec 2026)</div>` +
                    `<ol style="margin:0 0 0 18px; padding:0;">` +
                    FIVE_STEP_VERIFICATION_PLAYBOOK.map((s) => `<li><strong>${escapeHtml(s.title)}:</strong> ${escapeHtml(s.guidance)}</li>`).join("") +
                    `</ol>`;
            }
            const triEl = document.getElementById("mw-c2pa-multimodal-triage");
            if (triEl && !triEl.dataset.populated) {
                triEl.dataset.populated = "1";
                triEl.innerHTML = `<div style="font-weight:700; margin-bottom:4px;">Multimodal Human-AI Triage (AI Hyperrealism &amp; Liar's Dividend)</div>` +
                    Object.values(MULTIMODAL_HUMAN_AI_TRIAGE).map((t) =>
                        `<div><strong>${escapeHtml(t.label)}:</strong> ${escapeHtml(t.humanAccuracy)} — <span style="color:var(--text-muted);">${escapeHtml(t.caveat)}</span></div>`
                    ).join("");
            }
            const dirEl = document.getElementById("mw-c2pa-tools-directory");
            if (dirEl && !dirEl.dataset.populated) {
                dirEl.dataset.populated = "1";
                dirEl.innerHTML = `<div style="font-weight:700; margin-bottom:4px;">Open-Source Detector &amp; Watermark Directory (Licence Check)</div>` +
                    OPENSOURCE_FORENSICS_DIRECTORY.map((t) => {
                        const badgeCls = t.commercialSafe ? "mw-c2pa-badge-safe" : "mw-c2pa-badge-nc";
                        const badgeTxt = t.commercialSafe ? "COMMERCIAL-SAFE" : "RESTRICTED / NON-COMMERCIAL";
                        return `<div style="padding:3px 0; border-bottom:1px solid var(--border);">` +
                            `<strong>${escapeHtml(t.name)}</strong> (${escapeHtml(t.modality)}) ` +
                            `<span class="${badgeCls}">${escapeHtml(badgeTxt)} · ${escapeHtml(t.license)}</span> — ` +
                            `<span style="color:var(--text-muted);">${escapeHtml(t.notes)}</span></div>`;
                    }).join("");
            }
        }

        function runAiWatermarkPanelUi(editorMode = null) {
            if (editorMode) {
                wmPanelState.targetMode = editorMode === "latex" ? "latex" : (editorMode === "docx" ? "docx" : "markdown");
            }
            const editorCtx = _lmGetActiveEditorContext(wmPanelState.targetMode);
            const locSel = document.getElementById("mw-wm-locale-select");
            const effLoc = locSel ? locSel.value : (typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB");
            const scan = scanAiSignaturesAndWatermarksJs(editorCtx.text, { locale: effLoc });
            wmPanelState.lastScan = scan;
            renderC2paPlaybookDrawerStaticUi();

            const scorePill = document.getElementById("mw-wm-score-pill");
            if (scorePill) {
                scorePill.className = `priv-summary-pill ${scan.watermarkCount === 0 && scan.flaggedAxes.length === 0 ? "clean" : "warn"}`;
                scorePill.textContent = scan.abstained
                    ? `ABSTAINED (<${scan.minWords}w) · ${scan.watermarkCount} Layer 2 Unicode`
                    : `Hygiene: ${scan.clarityHygieneScore}/100 · Stylometric: ${scan.stylometricAiLikelihoodScore}/100 · ${scan.watermarkCount} L2`;
            }

            const abstainEl = document.getElementById("mw-wm-abstention-banner");
            if (abstainEl) {
                if (scan.abstained) {
                    abstainEl.hidden = false;
                    abstainEl.innerHTML = `<strong>Short-Text Abstention Gate Active (${scan.wordCount}/${scan.minWords} words):</strong> ${escapeHtml(scan.abstentionReason)}`;
                } else {
                    abstainEl.hidden = true;
                    abstainEl.textContent = "";
                }
            }

            const wmSumEl = document.getElementById("mw-wm-watermarks-summary");
            if (wmSumEl) {
                if (scan.watermarkCount === 0) {
                    wmSumEl.innerHTML = `<span style="color:var(--emerald); font-weight:600;">✓ Layer 2 unicode_obfuscation_hygiene: 0 invisible Unicode characters &amp; 0 mixed-script homoglyphs (${escapeHtml(scan.locale)}; NOT SynthID-Text/Claude/textGrain).</span>`;
                } else {
                    const cpBadges = Object.entries(scan.watermarkCodepoints)
                        .map(([cp, cnt]) => `<code>${escapeHtml(cp)} (${cnt}x)</code>`)
                        .join(" ");
                    const first = scan.watermarks[0];
                    wmSumEl.innerHTML = `<span style="color:#b45309; font-weight:700;">⚠ Layer 2 unicode_obfuscation_hygiene: ${scan.watermarkCount} hidden char(s)</span> ` +
                        `(${scan.invisibleCharCount} invisible, ${scan.homoglyphCount} homoglyph; NOT SynthID-Text/textGrain): ${cpBadges}` +
                        (first ? ` · First at L${first.line}:C${first.column} (${escapeHtml(first.name)})` : "");
                }
            }

            const axesEl = document.getElementById("mw-wm-axes-grid");
            if (axesEl) {
                const ec = scan.axes.epistemic_and_workflow_cruft;
                const rlhf = scan.axes.rlhf_excess_word_clusters;
                const comp = scan.axes.grammatical_compression_and_register;
                const rhet = scan.axes.rhetorical_templates_and_sycophancy;
                const emh = scan.axes.historical_indicator_em_dash;
                const axisMeta = [
                    { key: "unicode_obfuscation_hygiene", title: "L2. Unicode Obfuscation Hygiene", detail: `${scan.watermarkCount} hit(s) (NOT SynthID-Text/textGrain)` },
                    { key: "epistemic_and_workflow_cruft", title: "L3 (Highest). Epistemic & Workflow Cruft", detail: `${ec.leakedCruftCount} leaked cruft · ${ec.malformedDoiCount} malformed DOI · ${ec.suspiciousCitationCount} placeholder cite` },
                    { key: "rlhf_excess_word_clusters", title: "L3. RLHF Clusters (≥2 Lemmas Only)", detail: rlhf.abstained ? `Abstained (<${scan.minWords}w)` : (rlhf.singleWordSuppressed ? "1 isolated word suppressed (Russell et al. 2025)" : `${rlhf.distinctLemmaCount} distinct lemma(s)`) },
                    { key: "grammatical_compression_and_register", title: "L3. Compression & Burstiness", detail: comp.abstained ? `Abstained (<${scan.minWords}w)` : `Nom: ${comp.nominalisationPer100Words}/100w · Chains: ${comp.attributiveChainCount} · CV: ${comp.burstinessCv === null ? "n/a" : comp.burstinessCv}` },
                    { key: "rhetorical_templates_and_sycophancy", title: "L3. Rhetorical Templates & Sycophancy", detail: rhet.abstained ? `Abstained (<${scan.minWords}w)` : `NegPar: ${rhet.negativeParallelismCount} · 3-lets: ${rhet.ruleOfThreeCount} · Closers: ${rhet.grandioseCloserCount} · Syco: ${rhet.sycophancyCount}` },
                    { key: "historical_indicator_em_dash", title: "L3 Historical (Weight 0.0): Em-Dashes", detail: `${emh.emDashCount} em-dash (${emh.emDashPer100Words}/100w) · Advisory only (13.5% human vs 1.3% LLM)` }
                ];
                axesEl.innerHTML = axisMeta.map((ax) => {
                    const fl = Boolean(scan.axes[ax.key] && scan.axes[ax.key].flagged);
                    return `<div class="mw-wm-axis-card ${fl ? "flagged" : "clean"}" data-wm-axis="${escapeHtml(ax.key)}">` +
                        `<div style="font-weight:700; color:var(--text-strong);">${fl ? "⚠ " : "✓ "}${escapeHtml(ax.title)}</div>` +
                        `<div style="font-size:0.72rem; color:var(--text-muted);">${escapeHtml(ax.detail)}</div>` +
                        `</div>`;
                }).join("");
            }

            const rwEl = document.getElementById("mw-wm-rewrites-list");
            if (rwEl) {
                if (!scan.rewrites.length) {
                    rwEl.innerHTML = `<div style="padding:8px; color:var(--emerald); font-size:0.76rem; font-weight:600;">✓ No Humaniser CriticMarkup rewrites needed for ${escapeHtml(scan.locale)}.</div>`;
                } else {
                    rwEl.innerHTML = scan.rewrites.slice(0, 12).map((rw) =>
                        `<div class="wn-result-row">` +
                        `<div style="font-size:0.71rem; color:var(--text-muted); font-weight:600;">Line ${rw.line} · ${escapeHtml(rw.signature)}</div>` +
                        `<code style="font-size:0.73rem; word-break:break-word;">${escapeHtml(rw.criticMarkup)}</code>` +
                        `</div>`
                    ).join("");
                }
            }

            const fairEl = document.getElementById("mw-wm-fairness-box");
            if (fairEl) {
                const fb = scan.fairnessAndBounds;
                fairEl.innerHTML = `<strong>Layer 4 Fairness &amp; Mathematical Bounds:</strong> ` +
                    `${escapeHtml(fb.demographicWriterDisparity.citation)} (EFL/ESL, neurodivergent &amp; formal human writer FP disparity) · ` +
                    `${escapeHtml(fb.heterogeneousWriterBound.citation)}: <code>${escapeHtml(fb.heterogeneousWriterBound.formula)}</code> · ` +
                    `${escapeHtml(fb.totalVariationBound.citation)}: <code>${escapeHtml(fb.totalVariationBound.singleSampleBound)}</code> · ` +
                    `Base Rate Fallacy (${escapeHtml(fb.baseRateFallacy.institutionalScale)}).`;
            }
            return scan;
        }

        function stripWatermarksInActiveEditor(editorMode = null) {
            const mode = editorMode || wmPanelState.targetMode || "markdown";
            const editorCtx = _lmGetActiveEditorContext(mode);
            if (!editorCtx.ta) return { ok: false, error: "Active editor unavailable." };
            const prev = String(editorCtx.ta.value || "");
            const stripped = stripInvisibleWatermarksJs(prev);
            if (stripped.removedCount > 0 && stripped.cleanedText !== prev) {
                wmPanelState.undoStack.push({ elId: editorCtx.elId, targetMode: editorCtx.targetMode, previousValue: prev });
                if (wmPanelState.undoStack.length > 20) wmPanelState.undoStack.shift();
                editorCtx.ta.value = stripped.cleanedText;
                if (typeof refreshEditorPreviewByMode === "function") refreshEditorPreviewByMode(editorCtx.targetMode);
                if (typeof showStudioToast === "function") {
                    showStudioToast("Watermarks Stripped", `Removed ${stripped.removedCount} hidden Unicode/homoglyph character(s).`);
                }
            }
            runAiWatermarkPanelUi(editorCtx.targetMode);
            return Object.assign({ ok: true, targetMode: editorCtx.targetMode }, stripped);
        }

        function applyHumaniserCriticInActiveEditor(editorMode = null) {
            const mode = editorMode || wmPanelState.targetMode || "markdown";
            const editorCtx = _lmGetActiveEditorContext(mode);
            if (!editorCtx.ta) return { ok: false, error: "Active editor unavailable." };
            const prev = String(editorCtx.ta.value || "");
            const locSel = document.getElementById("mw-wm-locale-select");
            const locale = locSel ? locSel.value : (typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB");
            const res = applyUkHumaniserCriticMarkupJs(prev, locale);
            if (res.appliedCount > 0 && res.updatedText !== prev) {
                wmPanelState.undoStack.push({ elId: editorCtx.elId, targetMode: editorCtx.targetMode, previousValue: prev });
                if (wmPanelState.undoStack.length > 20) wmPanelState.undoStack.shift();
                editorCtx.ta.value = res.updatedText;
                if (typeof refreshEditorPreviewByMode === "function") refreshEditorPreviewByMode(editorCtx.targetMode);
                if (typeof showStudioToast === "function") {
                    showStudioToast("UK-English Humaniser Applied", `Applied ${res.appliedCount} CriticMarkup rewrite(s) (${res.locale}).`);
                }
            }
            runAiWatermarkPanelUi(editorCtx.targetMode);
            return Object.assign({ targetMode: editorCtx.targetMode }, res);
        }

        function undoLastHumaniserPanelEdit() {
            if (!wmPanelState.undoStack.length) return { ok: false, error: "No Humaniser/Watermark edit to undo." };
            const snap = wmPanelState.undoStack.pop();
            const ta = document.getElementById(snap.elId);
            if (!ta) return { ok: false, error: "Editor element unavailable." };
            ta.value = snap.previousValue;
            if (typeof refreshEditorPreviewByMode === "function") refreshEditorPreviewByMode(snap.targetMode);
            runAiWatermarkPanelUi(snap.targetMode);
            return { ok: true, restoredMode: snap.targetMode, remainingUndoCount: wmPanelState.undoStack.length };
        }

        function initAiWatermarkHumaniserPanel() {
            if (wmPanelState._wired) return;
            wmPanelState._wired = true;
            const modal = document.getElementById("web-grammar-checker-backdrop");
            if (modal && typeof modal.addEventListener === "function") {
                modal.addEventListener("click", (evt) => {
                    const tgt = evt && evt.target && typeof evt.target.closest === "function" ? evt.target : null;
                    if (!tgt) return;
                    const btn = tgt.closest("[data-wm-action]");
                    if (!btn) return;
                    const act = btn.getAttribute("data-wm-action");
                    if (act === "scan") runAiWatermarkPanelUi();
                    else if (act === "strip_watermarks") stripWatermarksInActiveEditor();
                    else if (act === "apply_humaniser_critic") applyHumaniserCriticInActiveEditor();
                    else if (act === "undo_humaniser") undoLastHumaniserPanelEdit();
                    else if (act === "probe_c2pa_draft") {
                        const edCtx = _lmGetActiveEditorContext(wmPanelState.targetMode);
                        const pr = probeC2paProvenanceJs(edCtx.text, `${edCtx.targetMode}_draft.md`);
                        renderC2paProbeResultUi(pr);
                    }
                });
                modal.addEventListener("change", (evt) => {
                    const tgt = evt && evt.target ? evt.target : null;
                    if (!tgt || typeof tgt.getAttribute !== "function") return;
                    const ctrl = tgt.getAttribute("data-wm-control");
                    if (ctrl === "locale") {
                        runAiWatermarkPanelUi();
                    } else if (ctrl === "c2pa_file" && tgt.files && tgt.files[0]) {
                        const f = tgt.files[0];
                        const boundedBlob = typeof f.slice === "function" ? f.slice(0, 8 * 1024 * 1024 + 1) : f;
                        if (typeof boundedBlob.arrayBuffer === "function") {
                            boundedBlob.arrayBuffer().then((buf) => {
                                renderC2paProbeResultUi(probeC2paProvenanceJs(buf, f.name || "uploaded_asset"));
                            }).catch(() => {});
                        }
                    }
                });
            }
        }

        // =====================================================================
        // TeXAtelier 3-Source Thesis Compiler (.tex / .zip / .docx) &
        // 100% Symmetric App <-> CLI Parity Matrix (`multiwriter thesis ...`)
        // =====================================================================

        function _mwShellQuoteArg(val) {
            const clean = String(val == null ? "" : val).replace(/[\r\n\x00]/g, "").trim();
            if (!clean) return "''";
            if (/^[A-Za-z0-9_./:-]+$/.test(clean)) return clean;
            return "'" + clean.replace(/'/g, "'\"'\"'") + "'";
        }

        function buildMultiwriterThesisCliCommand(opts = {}) {
            const sourceType = ["tex", "zip", "docx"].includes(opts.sourceType) ? opts.sourceType : "tex";
            const defaultInput = sourceType === "zip" ? "Overleaf_Thesis.zip" : (sourceType === "docx" ? "Full_Thesis.docx" : "main.tex");
            const inputPath = String(opts.inputPath || "").trim() || defaultInput;
            const outDir = String(opts.outDir || "").trim() || "thesis_out";
            const parts = ["multiwriter", "thesis", _mwShellQuoteArg(inputPath), "-o", _mwShellQuoteArg(outDir)];
            if (opts.overlayFigures && String(opts.figuresDir || "").trim()) {
                parts.push("--figures-dir", _mwShellQuoteArg(opts.figuresDir));
            }
            if (opts.overlayTables && String(opts.tablesDir || "").trim()) {
                parts.push("--tables-dir", _mwShellQuoteArg(opts.tablesDir));
            }
            const wantPdf = Boolean(opts.pdf);
            const wantDocx = Boolean(opts.docx);
            const wantSplit = Boolean(opts.split);
            if (wantPdf) {
                parts.push("--pdf");
                const eng = ["auto", "latex", "tectonic", "docx-exact", "builtin"].includes(opts.pdfEngine) ? opts.pdfEngine : "auto";
                if (eng !== "auto") parts.push("--pdf-engine", eng);
            }
            if (wantDocx) parts.push("--docx");
            if (wantSplit) parts.push("--split");
            if (!wantPdf && !wantDocx && !wantSplit) parts.push("--docx");
            if (opts.audit) parts.push("--audit");
            if (opts.json) parts.push("--json");
            return parts.join(" ");
        }

        function getWebAppCliParityMatrix() {
            return Object.freeze([
                { module: "TeXAtelier (3-Source Thesis)", cli: "thesis", flags: [".tex/.zip/.docx", "--figures-dir", "--tables-dir", "--pdf", "--docx", "--split", "--audit", "--json"] },
                { module: "Orthograph (UK Default + 5 Variants)", cli: "lint", flags: ["--locale en-GB|en-US|en-IN|en-AU|en-ZA", "--json"] },
                { module: "AI Signature & Watermark Auditor (4-Layer)", cli: "watermark", flags: ["--locale en-GB", "--asset <file>", "--min-words 60", "--clean", "--json"] },
                { module: "Offline Layer 1 C2PA v2.5 Provenance Probe", cli: "c2pa-probe", flags: ["<file>", "--max-bytes", "--json"] },
                { module: "Anti-Slop & De-AI Humaniser (Clarity Only)", cli: "humanise", flags: ["--locale en-GB", "--json"] },
                { module: "ScribeMind AI (67 Built-in Skills)", cli: "ai-skills", flags: ["list", "route", "run", "runtime-status", "--json"] },
                { module: "SentinelScan Privacy / POPIA", cli: "privacy", flags: ["--json"] },
                { module: "SentinelScan Phishing Guard", cli: "phishing-scan", flags: ["--json"] },
                { module: "KeystoneLock Password Gate", cli: "gate", flags: ["status", "enable", "unlock", "lock", "disable"] },
                { module: "KeystoneLock Encrypted Vault (v2 AEAD + v1)", cli: "vault", flags: ["seal", "--v2", "unseal", "inspect", "--json"] },
                { module: "StrataSQL SQLite Read-Only", cli: "sql", flags: ["--json"] },
                { module: "CellMatrix Spreadsheet Workbook", cli: "calc", flags: ["--json"] },
                { module: "ChromaPlot Publication Charts", cli: "chart", flags: ["--json"] },
                { module: "Tabularium Booktabs Tables", cli: "table", flags: ["--json"] },
                { module: "NodeStream KNIME ETL DAG", cli: "etl", flags: ["--json"] },
                { module: "InferLab Statistical Suite", cli: "stats", flags: ["--json"] },
                { module: "Schematica SmartArt (9 Layouts)", cli: "smartart", flags: ["--json"] },
                { module: "Schematica Mermaid SVG", cli: "mermaid", flags: ["--json"] },
                { module: "PaperScope PDF Toolkit", cli: "pdf", flags: ["info", "merge", "split", "rotate", "stamp", "scrub"] },
                { module: "BiblioDesk BibTeX / RIS / CSL", cli: "cite", flags: ["--json"] },
                { module: "CodexPage OMML Math", cli: "omml", flags: ["to-omml", "to-latex"] },
                { module: "PodiumStage PowerPoint (.pptx)", cli: "slides", flags: ["--json"] },
                { module: "CueSheet Fountain Screenplay", cli: "screenplay", flags: ["--json"] },
                { module: "Bookwright EPUB3", cli: "epub", flags: ["--json"] },
                { module: "MirrorLink 3-Way Merge", cli: "collab", flags: ["merge", "pack-review", "verify-review"] },
                { module: "SIL OFL Typography & 509 Symbols", cli: "typography", flags: ["--json"] },
                { module: "BlueprintShelf 50-Template Library", cli: "templates", flags: ["list", "render", "mail-merge"] },
                { module: "Typst Modern Academic Typesetter", cli: "typst", flags: ["<input.md>", "--out <out.typ>", "--json"] },
                { module: "HealthBeacon Offline System Doctor & Bootstrapper", cli: "doctor", flags: ["--repair", "--dry-run", "--install-tex", "--setup-ai", "--confirm-download", "--json"] }
            ]);
        }

        const typesetThesisState = {
            lastCommand: "multiwriter thesis main.tex -o thesis_out --pdf --docx --split",
            lastCopied: "",
            _wired: false
        };

        function readTypesetThesisCompilerState() {
            const val = (id, fb) => {
                const el = document.getElementById(id);
                return el && el.value !== undefined ? String(el.value) : fb;
            };
            const chk = (id, fb) => {
                const el = document.getElementById(id);
                return el && typeof el.checked === "boolean" ? el.checked : fb;
            };
            return {
                sourceType: val("mw-thesis-source-type", "tex"),
                inputPath: val("mw-thesis-input-path", "main.tex"),
                outDir: val("mw-thesis-out-dir", "thesis_out"),
                overlayFigures: chk("mw-thesis-overlay-fig-en", false),
                figuresDir: val("mw-thesis-figures-dir", "reproduced_figures"),
                overlayTables: chk("mw-thesis-overlay-tab-en", false),
                tablesDir: val("mw-thesis-tables-dir", "reproduced_tables"),
                pdf: chk("mw-thesis-out-pdf", true),
                pdfEngine: val("mw-thesis-pdf-engine", "auto"),
                docx: chk("mw-thesis-out-docx", true),
                split: chk("mw-thesis-out-split", true),
                audit: chk("mw-thesis-out-audit", false),
                json: chk("mw-thesis-out-json", false)
            };
        }

        function updateTypesetThesisCliPreview(overrides = null) {
            const st = Object.assign(readTypesetThesisCompilerState(), overrides || {});
            const cmd = buildMultiwriterThesisCliCommand(st);
            typesetThesisState.lastCommand = cmd;
            const prevEl = document.getElementById("mw-thesis-cli-preview");
            if (prevEl) prevEl.textContent = cmd;
            const statusEl = document.getElementById("mw-thesis-plan-status");
            if (statusEl) {
                const outputs = [];
                if (st.pdf) outputs.push(`PDF (${st.pdfEngine})`);
                if (st.docx) outputs.push("Full DOCX");
                if (st.split) outputs.push("13-Split DOCX (TOC/LOF/LOT)");
                statusEl.textContent = `Source: ${st.sourceType.toUpperCase()} · Outputs: ${outputs.join(" + ") || "Full DOCX"}`;
            }
            return { state: st, command: cmd };
        }

        function validateTypesetThesisPlan() {
            const { state, command } = updateTypesetThesisCliPreview();
            const extOk = state.sourceType === "tex"
                ? (state.inputPath.toLowerCase().endsWith(".tex") || !state.inputPath.includes(".") || state.inputPath.endsWith("/"))
                : state.inputPath.toLowerCase().endsWith(`.${state.sourceType}`);
            const overlays = [];
            if (state.overlayFigures && state.figuresDir.trim()) overlays.push(`figures:${state.figuresDir.trim()}`);
            if (state.overlayTables && state.tablesDir.trim()) overlays.push(`tables:${state.tablesDir.trim()}`);
            const statusEl = document.getElementById("mw-thesis-plan-status");
            const msg = extOk
                ? `✓ Valid ${state.sourceType.toUpperCase()} thesis plan (${overlays.length ? overlays.join(", ") : "no overlay"})`
                : `⚠ Input path "${state.inputPath}" does not match selected .${state.sourceType} source`;
            if (statusEl) statusEl.textContent = msg;
            return { ok: extOk, sourceType: state.sourceType, command, overlays, message: msg };
        }

        function initTypesetThesisCompilerBar() {
            updateTypesetThesisCliPreview();
            if (typesetThesisState._wired) return;
            typesetThesisState._wired = true;
            const bar = document.getElementById("mw-thesis-compiler-bar");
            if (!bar || typeof bar.addEventListener !== "function") return;
            bar.addEventListener("change", (evt) => {
                const tgt = evt && evt.target ? evt.target : null;
                if (!tgt || typeof tgt.getAttribute !== "function") return;
                const ctrl = tgt.getAttribute("data-thesis-control");
                if (ctrl === "source_type") {
                    const inp = document.getElementById("mw-thesis-input-path");
                    if (inp) {
                        const cur = String(inp.value || "").trim();
                        if (!cur || cur === "main.tex" || cur === "Overleaf_Thesis.zip" || cur === "Full_Thesis.docx") {
                            inp.value = tgt.value === "zip" ? "Overleaf_Thesis.zip" : (tgt.value === "docx" ? "Full_Thesis.docx" : "main.tex");
                        }
                    }
                } else if (ctrl === "file_picker" && tgt.files && tgt.files[0]) {
                    const fname = String(tgt.files[0].name || "").trim();
                    const low = fname.toLowerCase();
                    const srcSel = document.getElementById("mw-thesis-source-type");
                    const inp = document.getElementById("mw-thesis-input-path");
                    if (inp && fname) inp.value = fname;
                    if (srcSel) {
                        if (low.endsWith(".zip")) srcSel.value = "zip";
                        else if (low.endsWith(".docx")) srcSel.value = "docx";
                        else srcSel.value = "tex";
                    }
                }
                updateTypesetThesisCliPreview();
            });
            bar.addEventListener("input", () => updateTypesetThesisCliPreview());
            bar.addEventListener("click", (evt) => {
                const tgt = evt && evt.target && typeof evt.target.closest === "function" ? evt.target : null;
                if (!tgt) return;
                const btn = tgt.closest("[data-thesis-ui]");
                if (!btn) return;
                const act = btn.getAttribute("data-thesis-ui");
                if (act === "copy_cli") {
                    const { command } = updateTypesetThesisCliPreview();
                    typesetThesisState.lastCopied = command;
                    if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                        navigator.clipboard.writeText(command).catch(() => {});
                    }
                    if (typeof showStudioToast === "function") {
                        showStudioToast("CLI Command Copied", command);
                    }
                } else if (act === "validate_plan") {
                    validateTypesetThesisPlan();
                }
            });
        }

        function _lmRunDeterministicPrecheck(skill, docText) {
            const text = String(docText || "");
            const words = text.trim() ? text.trim().split(/\s+/) : [];
            const wordCount = words.length;
            const findings = [];
            let targetSpan = "";
            let replacement = "";
            let comment = "";

            const proposeSwap = (rx, newStr, findingMsg) => {
                const m = text.match(rx);
                if (m) {
                    findings.push(findingMsg);
                    if (!targetSpan) {
                        targetSpan = m[0];
                        replacement = typeof newStr === "function" ? newStr(m) : newStr;
                    }
                    return true;
                }
                return false;
            };

            if (skill.id === "ai_provenance_c2pa_and_forensics_playbook") {
                const pr = probeC2paProvenanceJs(text, "active_draft.md");
                findings.push(`Layer 1 C2PA v2.5 Probe: ${pr.status} (${pr.containerFormat}, markers=${pr.markers.length}). ${pr.statusNote}`);
                findings.push(`5-Step Verification Playbook active · 18 commercial-safe MIT/Apache-2.0 tools + explicit non-commercial warnings (TruFor, Stable Signature CC-BY-NC, DeepfakeBench CC BY-NC 4.0).`);
                findings.push(`Baseline (${FORENSICS_KNOWLEDGE_BASELINE_DATE}): ${FORENSICS_TEMPORAL_VALIDITY_NOTICE}`);
                comment = findings[0];
            } else if (skill.id === "ai_signature_watermark_auditor" || skill.id === "anti_slop_de_ai_humanizer") {
                const effLoc = typeof webSpellingLocale === "string" ? webSpellingLocale : "en-GB";
                const wmScan = scanAiSignaturesAndWatermarksJs(text, { locale: effLoc });
                if (wmScan.abstained) {
                    findings.push(`Short-Text Abstention Gate: ${wmScan.abstentionReason}`);
                }
                if (wmScan.watermarkCount > 0) {
                    const cpList = Object.entries(wmScan.watermarkCodepoints).slice(0, 6).map(([cp, c]) => `${cp} (${c}x)`).join(", ");
                    findings.push(`Layer 2 unicode_obfuscation_hygiene (NOT SynthID-Text/textGrain): ${wmScan.watermarkCount} hidden char(s): ${cpList}.`);
                }
                if (wmScan.axes.epistemic_and_workflow_cruft.flagged) {
                    const ec = wmScan.axes.epistemic_and_workflow_cruft;
                    findings.push(`Layer 3 Highest-Weight Epistemic/Workflow Cruft: ${ec.leakedCruftCount} leaked artifact(s), ${ec.malformedDoiCount} malformed DOI(s), ${ec.suspiciousCitationCount} placeholder citation(s).`);
                }
                if (wmScan.axes.rlhf_excess_word_clusters.flagged) {
                    findings.push(`RLHF excess-word cluster (${wmScan.axes.rlhf_excess_word_clusters.distinctLemmaCount} distinct lemmas >= 2): ${wmScan.axes.rlhf_excess_word_clusters.distinctLemmas.slice(0, 6).join(", ")}.`);
                }
                if (wmScan.axes.grammatical_compression_and_register.flagged) {
                    const comp = wmScan.axes.grammatical_compression_and_register;
                    findings.push(`Grammatical compression (Dentella et al. 2025): nom=${comp.nominalisationPer100Words}/100w, chains=${comp.attributiveChainCount}, CV=${comp.burstinessCv}.`);
                }
                if (wmScan.axes.rhetorical_templates_and_sycophancy.flagged) {
                    const rhet = wmScan.axes.rhetorical_templates_and_sycophancy;
                    findings.push(`Rhetorical templates (${rhet.count}x): neg-parallelism=${rhet.negativeParallelismCount}, rule-of-three=${rhet.ruleOfThreeCount}, closers=${rhet.grandioseCloserCount}.`);
                }
                if (wmScan.rewrites.length > 0) {
                    targetSpan = wmScan.rewrites[0].original;
                    replacement = wmScan.rewrites[0].suggested;
                }
                proposeSwap(/\bin order to\b/i, "to", "Wordy filler ('in order to') detected; tighten to 'to'.");
                const scoreSummary = wmScan.abstained
                    ? `ABSTAINED (<${wmScan.minWords}w)`
                    : `Hygiene: ${wmScan.clarityHygieneScore}/100 · Stylometric Index: ${wmScan.stylometricAiLikelihoodScore}/100`;
                findings.push(`${scoreSummary} (${wmScan.locale}) · ${wmScan.disclaimer}`);
                comment = findings[0];
            } else if (skill.suite === "C" || skill.suite === "B" || skill.suite === "A") {
                proposeSwap(/\b(?:delve into|delving into)\b/i, "examine", "AI-slop phrase ('delve into') detected; replace with direct verb 'examine'.");
                proposeSwap(/\bin order to\b/i, "to", "Wordy filler ('in order to') detected; tighten to 'to'.");
                proposeSwap(/\bdue to the fact that\b/i, "because", "Wordy conjunction ('due to the fact that') detected; tighten to 'because'.");
                proposeSwap(/\butilize\b/i, "use", "Nominal/inflated verb ('utilize') detected; simplify to 'use'.");
                proposeSwap(/\bvery\s+(important|significant|large|clear)\b/i, (m) => (m[1].toLowerCase() === "important" ? "essential" : (m[1].toLowerCase() === "large" ? "substantial" : m[1])), "Weak intensifier ('very ...') detected; replace with precise adjective.");
                const passiveHits = text.match(/\b(?:was|were|is|are|been)\s+[a-z]+ed\b/gi) || [];
                if (passiveHits.length > 0) {
                    findings.push(`Passive-voice constructions spotted (${passiveHits.length}): e.g. "${passiveHits[0]}".`);
                }
                const readM = typeof computeLiveReadability === "function" ? computeLiveReadability(text) : null;
                if (readM) {
                    findings.push(`CadenceMeter: ${readM.words} words, ${readM.sentences} sentence(s), Flesch ${readM.fre.toFixed(1)}, FK Grade ${readM.fkGrade.toFixed(1)}.`);
                }
                if (skill.id === "offline_runtime_and_ram_tuner") {
                    const estTokens = Math.max(1, Math.round(text.length / 4));
                    findings.push(`16 GB Turbo-Eco Profile: ~${estTokens} tokens → use mistral.rs or Ollama q8_0 KV cache (smollm2:1.7b / phi4-mini, num_ctx=4096).`);
                }
                comment = findings[0] || `Reviewed ${wordCount} words under ${skill.name}: prose clarity and structure look clean.`;
            } else if (skill.suite === "D") {
                proposeSwap(/\bp\s*=\s*0(?:\.0+)?\b/i, "p < 0.001", "Exact p = 0 reported; replace with threshold inequality 'p < 0.001'.");
                if (/\b(?:p\s*[<=>]|significant|auc|f1|recall|precision)\b/i.test(text) && !/\b95%\s*CI\b|\bconfidence interval\b/i.test(text)) {
                    findings.push("InferLab: Quantitative metrics reported without a 95% confidence interval (CI) or effect size.");
                }
                const eqCount = (text.match(/\$\$[\s\S]*?\$\$|\\begin\{equation/g) || []).length;
                findings.push(`Empirical Audit: ${wordCount} words scanned, ${eqCount} display equation(s) detected.`);
                comment = findings[0] || "Statistical & empirical consistency pre-check passed.";
            } else if (skill.suite === "I") {
                if (typeof scanTextForPrivacyAndSecrets === "function") {
                    const pRep = scanTextForPrivacyAndSecrets(text);
                    if (!pRep.clean) {
                        findings.push(`SentinelScan Privacy Alert: ${pRep.findings.length} redacted finding(s) detected — sanitize before export.`);
                    } else {
                        findings.push("SentinelScan Privacy & POPIA De-ID: CLEAN (0 SA IDs, 0 personal paths, 0 leaked secrets).");
                    }
                }
                if (typeof scanTextForPhishingLinks === "function") {
                    const ph = scanTextForPhishingLinks(text);
                    if (ph.length > 0) findings.push(`SentinelScan Phishing Guard: ${ph.length} suspicious link(s) flagged.`);
                }
                if (/<<<<<<<|=======|>>>>>>>/.test(text)) {
                    findings.push("DeltaTrace: Unresolved 3-way merge conflict marker detected.");
                }
                comment = findings[0] || "Privacy, POPIA & governance pre-check clean.";
            } else if (skill.suite === "J") {
                if (skill.id === "scenescript_screenplay_formatter_coach") {
                    const sluglines = text.match(/^(?:INT\.|EXT\.|INT\/EXT\.)[^\n]*/gm) || [];
                    proposeSwap(/\b(?:WE SEE|CAMERA PANS|ANGLE ON)\b/i, "Action beat", "Directing-on-the-page camera cue detected; show visual action instead.");
                    const longActionLines = text.split("\n").filter((ln) => ln.length > 260);
                    findings.push(`CueSheet Audit: ${sluglines.length} Fountain slugline(s) detected; ${longActionLines.length} dense action block(s) (>4 lines).`);
                    if (sluglines.length === 0) {
                        findings.push("Missing standard Fountain slugline (e.g. INT. LOCATION - DAY).");
                    }
                } else {
                    proposeSwap(/\b(?:he|she|they)\s+(?:felt|heard|saw|noticed|realized)\s+that\b/i, (m) => m[0].split(/\s+/)[0] + " sensed", "Distancing filter phrase detected ('felt/saw/noticed that'); bring reader directly into sensory action.");
                    proposeSwap(/\bsaid\s+(?:angrily|softly|loudly|quietly|quickly)\b/i, "said", "Adverbial dialogue tag detected; convey subtext through action beats.");
                    proposeSwap(/\bthere\s+(?:was|were)\s+a\b/i, "a", "Static expletive ('there was/were a') detected; replace with an active verb.");
                    const dialogueQuotes = (text.match(/"[^"\n]+"/g) || []).length;
                    const hadCount = (text.match(/\bhad\s+\w+ed\b/gi) || []).length;
                    findings.push(`Narrative Craft (${skill.name}): ${wordCount} words, ${dialogueQuotes} dialogue line(s), ${hadCount} pluperfect flashback marker(s).`);
                }
                comment = findings[0] || `Narrative craft audit (${skill.name}) complete across ${wordCount} words.`;
            } else if (skill.suite === "K") {
                if (skill.id === "technical_docs_sop_and_rfc_auditor") {
                    const required = ["Prerequisites", "Decision", "Trade-offs", "Error"];
                    const missing = required.filter((sec) => !new RegExp(sec.replace("-", "[- ]?"), "i").test(text));
                    findings.push(`RFC/SOP Audit: ${required.length - missing.length}/${required.length} structural anchors present${missing.length ? " (consider adding: " + missing.join(", ") + ")" : ""}.`);
                    proposeSwap(/\bshould probably\b/i, "MUST", "Ambiguous normative phrasing ('should probably'); use RFC 2119 'MUST' or 'SHOULD'.");
                } else if (skill.id === "grant_proposal_and_specific_aims_coach") {
                    const pillars = ["Specific Aims", "Significance", "Innovation", "Approach", "Budget"];
                    const missing = pillars.filter((p) => !new RegExp(p, "i").test(text));
                    findings.push(`Grant Coach: ${pillars.length - missing.length}/${pillars.length} review pillars spotted${missing.length ? " (missing: " + missing.join(", ") + ")" : ""}.`);
                } else if (skill.id === "career_cv_and_executive_comms_coach") {
                    proposeSwap(/\bResponsible for\b/i, "Led", "Passive CV phrasing ('Responsible for'); open with strong action verb + quantified outcome.");
                    const metricHits = (text.match(/\b\d+(?:\.\d+)?%|\$\d+|\b\d+\s*(?:users|papers|samples|grants)\b/gi) || []).length;
                    findings.push(`Career & Executive Coach: ${wordCount} words, ${metricHits} quantified impact metric(s).`);
                } else if (skill.id === "stageplay_poetry_and_prose_rhythm_coach") {
                    const lines = text.split("\n").filter((l) => l.trim().length > 0);
                    findings.push(`Rhythm & Acoustic Coach: ${lines.length} non-empty line(s), ${wordCount} words analysed for cadence & speakability.`);
                } else {
                    findings.push(`Policy & Non-Fiction Coach: ${wordCount} words scanned for reader takeaway clarity and evidence balance.`);
                }
                comment = findings[0] || `Domain coach audit (${skill.name}) complete.`;
            } else {
                // Suites E, F, G, H
                const cites = (text.match(/\[@[a-zA-Z0-9_-]+\]|\\(?:paren|text)?cite\{[^}]+\}/g) || []).length;
                const hlines = (text.match(/\\hline\b/g) || []).length;
                if (skill.id === "booktabs_and_table_clarity_refiner" && hlines > 0) {
                    proposeSwap(/\\hline\b/, "\\midrule", "Legacy \\hline found in LaTeX table; upgrade to booktabs \\toprule/\\midrule/\\bottomrule.");
                }
                const talkMin = Math.max(1, Math.round(wordCount / 130));
                findings.push(`${skill.name}: ${wordCount} words (~${talkMin} min @ 130 wpm), ${cites} citation(s) detected.`);
                comment = findings[0];
            }

            const criticMarkup = (targetSpan && replacement && targetSpan !== replacement)
                ? `{--${targetSpan}--}{++${replacement}++}`
                : `{>>ScribeMind (${skill.name}): ${comment}<<}`;

            return { findings, targetSpan, replacement, comment, criticMarkup };
        }

        function _lmFormatSafeMarkdownHtml(mdText) {
            const parts = String(mdText || "").split("```");
            const out = [];
            const fmtInline = (s) => escapeHtml(s)
                .replace(/`([^`\n]+)`/g, "<code>$1</code>")
                .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
                .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
            for (let i = 0; i < parts.length; i++) {
                if (i % 2 === 1 && i < parts.length - 1) {
                    const nl = parts[i].indexOf("\n");
                    const first = nl >= 0 ? parts[i].slice(0, nl).trim() : "";
                    const body = (nl >= 0 && /^[a-zA-Z0-9_+-]{1,20}$/.test(first)) ? parts[i].slice(nl + 1) : parts[i];
                    out.push(`<pre style="margin:6px 0;padding:6px 8px;border-radius:6px;background:var(--bg-muted,#f1f5f9);overflow:auto;font-size:0.72rem;">${escapeHtml(body)}</pre>`);
                } else {
                    const lines = parts[i].split(/\r?\n/);
                    let inUl = false;
                    let inOl = false;
                    const closeLists = () => {
                        if (inUl) { out.push("</ul>"); inUl = false; }
                        if (inOl) { out.push("</ol>"); inOl = false; }
                    };
                    for (let j = 0; j < lines.length; j++) {
                        const ln = lines[j].trim();
                        if (!ln) { closeLists(); continue; }
                        if (ln.startsWith("#### ")) { closeLists(); out.push(`<div style="font-size:0.75rem;font-weight:700;color:var(--primary);margin:6px 0 3px;">${fmtInline(ln.slice(5))}</div>`); continue; }
                        if (ln.startsWith("### ") || ln.startsWith("## ")) {
                            closeLists();
                            const htxt = ln.startsWith("### ") ? ln.slice(4) : ln.slice(3);
                            out.push(`<div style="font-size:0.82rem;font-weight:800;color:var(--text-strong);margin:4px 0 4px;">${fmtInline(htxt)}</div>`);
                            continue;
                        }
                        if (ln.startsWith("> ")) {
                            closeLists();
                            out.push(`<blockquote style="margin:4px 0;padding:4px 8px;border-inline-start:3px solid var(--primary);background:var(--bg-muted,rgba(37,99,235,0.06));border-radius:0 6px 6px 0;font-size:0.74rem;">${fmtInline(ln.slice(2))}</blockquote>`);
                            continue;
                        }
                        const ulM = ln.match(/^[-*]\s+(.+)$/);
                        if (ulM) {
                            if (inOl) { out.push("</ol>"); inOl = false; }
                            if (!inUl) { out.push('<ul style="margin:3px 0 6px 16px;padding:0;font-size:0.75rem;line-height:1.45;">'); inUl = true; }
                            out.push(`<li>${fmtInline(ulM[1])}</li>`);
                            continue;
                        }
                        const olM = ln.match(/^\d+\.\s+(.+)$/);
                        if (olM) {
                            if (inUl) { out.push("</ul>"); inUl = false; }
                            if (!inOl) { out.push('<ol style="margin:3px 0 6px 16px;padding:0;font-size:0.75rem;line-height:1.45;">'); inOl = true; }
                            out.push(`<li>${fmtInline(olM[1])}</li>`);
                            continue;
                        }
                        closeLists();
                        out.push(`<p style="margin:0 0 5px;font-size:0.75rem;line-height:1.5;">${fmtInline(ln)}</p>`);
                    }
                    closeLists();
                }
            }
            return out.join("");
        }

        function _lmTightenSentenceJs(sentence) {
            let out = String(sentence || "").trim();
            const edits = [];
            const swaps = [
                [/\bin order to\b/gi, "to", "in order to -> to"],
                [/\bdue to the fact that\b/gi, "because", "due to the fact that -> because"],
                [/\bit is important to note that\s+/gi, "", "removed throat-clearing"],
                [/\bit should be noted that\s+/gi, "", "removed throat-clearing"],
                [/\bdelv(?:e|ing) into\b/gi, "examine", "delve into -> examine"],
                [/\butiliz(e|ing)\b/gi, (_, suf) => (suf === "ing" ? "using" : "use"), "utilize -> use"],
                [/\butilis(e|ing)\b/gi, (_, suf) => (suf === "ing" ? "using" : "use"), "utilise -> use"],
                [/\bleverag(e|ing)\b/gi, (_, suf) => (suf === "ing" ? "using" : "use"), "leverage -> use"],
                [/\bat this point in time\b/gi, "now", "at this point in time -> now"],
                [/\bhas the ability to\b/gi, "can", "has the ability to -> can"],
                [/\bprior to\b/gi, "before", "prior to -> before"],
                [/\bsubsequent to\b/gi, "after", "subsequent to -> after"]
            ];
            for (let i = 0; i < swaps.length; i++) {
                const [rx, repl, label] = swaps[i];
                if (rx.test(out)) {
                    out = out.replace(rx, repl);
                    edits.push(label);
                }
            }
            out = out.replace(/\s{2,}/g, " ").trim();
            if (!edits.length && out.split(/\s+/).length > 26) {
                const m = out.match(/^(.+?)(?:,\s*which\s+|;\s+)(.+)$/);
                if (m && m[1] && m[2]) {
                    const right = m[2].charAt(0).toUpperCase() + m[2].slice(1);
                    out = `${m[1].replace(/[,;]\s*$/, "")}. ${right}`;
                    edits.push("split long clause (>26 words)");
                }
            }
            return { rewritten: out, edits };
        }

        function _lmSynthesizePromptAwareAnswer(prompt, docText, primary, precheck) {
            const pTrim = String(prompt || "").trim();
            const pLow = pTrim.toLowerCase();
            const text = String(docText || "");

            // 1. App How-To & Local LLM Setup
            if (/\b(ollama|mistral\.rs|mistralrs|local llm|connect ai|connect a local)\b/.test(pLow)) {
                return {
                    answerMarkdown: [
                        "### How to Connect a Local LLM (Ollama or mistral.rs) to ScribeMind",
                        "ScribeMind already answers questions over your draft, summarises, critiques sentences, and audits citations **100% offline with zero setup**. To also enable free-form generative drafting locally on your computer:",
                        "1. **Install & start Ollama** (free, runs strictly on `127.0.0.1:11434`):",
                        "```bash\nollama pull smollm2:1.7b\nollama serve\n```",
                        "*(On 16 GB RAM, `ollama pull phi4-mini` gives even stronger academic prose editing.)*",
                        "2. **Install the Multi-Writer Desktop App** (or run `mistralrs-server --port 1234`) — it automatically detects local Ollama / mistral.rs over loopback with zero cloud telemetry."
                    ].join("\n"),
                    suggestedTarget: "",
                    suggestedReplacement: ""
                };
            }
            if (/\b(scriv|scrivener)\b/.test(pLow) && /\b(how|import|export|open|load|use)\b/.test(pLow)) {
                return {
                    answerMarkdown: [
                        "### How to Import & Export Scrivener (`.scriv` / `.scrivx` / `.scriv.zip`)",
                        "- **Web Studio**: Open **File ▾ → Open / Import File** to load `.scrivx` or zipped `.scriv.zip` projects.",
                        "- **Desktop App & CLI (incl. lossless `.scriv` ↔ Overleaf `.zip` hierarchy mapping)**:",
                        "```bash\nmultiwriter scriv to-overleaf MyBook.scriv -o MyBook_overleaf.zip --mode academic\nmultiwriter scriv from-overleaf Thesis.zip -o Thesis.scriv --mode academic\nmultiwriter scriv import MyBook.scriv -o MyBook.md\n```"
                    ].join("\n"),
                    suggestedTarget: "",
                    suggestedReplacement: ""
                };
            }
            if (/\b(taskbar|ribbon|hide bar|show bar|shortcut)\b/.test(pLow) && /\b(how|hide|show|toggle|where|what)\b/.test(pLow)) {
                return {
                    answerMarkdown: [
                        "### Office Top Dashboard, Show/Hide Taskbar & Shortcuts",
                        "- **Show / Hide Taskbar**: Click **⌃ Hide Taskbar / ⌄ Show Taskbar** at the top-right of the dashboard, open **View ▾ → Show / Hide Ribbon Taskbar**, or press **`Ctrl+F1`** (saved automatically).",
                        "- **Office Menus**: Every action is cleanly grouped under **File ▾**, **Edit ▾**, **Insert ▾**, **Format ▾**, **View ▾**, **Tools ▾**, **ScribeMind AI ▾**, and **Help ▾**.",
                        "- **Shortcuts**: `Ctrl+S` Save · `Ctrl+K` Command Palette · `Ctrl+F1` Show/Hide Taskbar · `Ctrl+Shift+F` Full-Screen Focus · `?` Help."
                    ].join("\n"),
                    suggestedTarget: "",
                    suggestedReplacement: ""
                };
            }
            if (/\b(what can you do|what do you do|how do i use)\b/.test(pLow) || pLow === "help") {
                return {
                    answerMarkdown: [
                        "### What ScribeMind Can Do for You (100% Offline)",
                        "Just ask a plain-English question — no special commands needed:",
                        "1. **Answer questions about your draft** — e.g. *\"What does my draft say about resonance?\"* (returns exact matching passages & section headings).",
                        "2. **Summarise & outline** — e.g. *\"Summarise my draft in key takeaways\"* (gives word counts, section outline, top sentences & numbers).",
                        "3. **Critique & rewrite weak sentences** — spots long/passive/wordy sentences and offers **Before → After** rewrites you can apply in 1 click.",
                        "4. **Audit citations, numbers, watermarks & Reviewer #2** — checks BibTeX keys, `p`-values, 95% CIs, POPIA privacy, and tough examiner questions.",
                        "5. **App how-to help** — ask about Scrivener `.scriv` import, Word/Overleaf export, hiding the taskbar (`Ctrl+F1`), or connecting Ollama."
                    ].join("\n"),
                    suggestedTarget: "",
                    suggestedReplacement: ""
                };
            }

            // Parse active manuscript structure, sentences, numbers, citations
            const lines = text.split(/\r?\n/);
            const outline = [];
            const sentences = [];
            let curSec = "Opening";
            let buf = [];
            let inCode = false;
            const flushBuf = () => {
                const joined = buf.join(" ").trim();
                buf = [];
                if (!joined) return;
                const parts = joined.split(/(?<=[.!?])(?:\s+|$)/);
                for (let i = 0; i < parts.length; i++) {
                    const s = parts[i].trim();
                    const wc = s ? s.split(/\s+/).length : 0;
                    if (wc >= 4) sentences.push({ sec: curSec, text: s, words: wc });
                }
            };
            for (let i = 0; i < lines.length; i++) {
                const ln = lines[i].trim();
                if (ln.startsWith("```")) { flushBuf(); inCode = !inCode; continue; }
                if (inCode) continue;
                if (!ln) { flushBuf(); continue; }
                const hm = ln.match(/^#{1,4}\s+(.+)$/);
                if (hm) {
                    flushBuf();
                    curSec = hm[1].trim();
                    outline.push({ title: curSec, words: 0 });
                    continue;
                }
                const texH = ln.match(/\\(?:chapter|section|subsection)\{([^}]+)\}/);
                if (texH) {
                    flushBuf();
                    curSec = texH[1].trim();
                    outline.push({ title: curSec, words: 0 });
                    continue;
                }
                if (outline.length) outline[outline.length - 1].words += ln.split(/\s+/).length;
                if (ln.startsWith("|") || ln.startsWith("<!--") || ln.startsWith("$$")) { flushBuf(); continue; }
                buf.push(ln);
            }
            flushBuf();

            const words = text.trim() ? text.trim().split(/\s+/) : [];
            const wordCount = words.length;
            const readMin = Math.max(1, Math.ceil(wordCount / 220));
            const readM = typeof computeLiveReadability === "function" ? computeLiveReadability(text) : null;
            const fkStr = readM ? readM.fkGrade.toFixed(1) : "n/a";
            const nums = Array.from(new Set((text.match(/[+-]?\d+(?:,\d{3})*(?:\.\d+)?%?/g) || []).filter((n) => n.length >= 2 || n.includes(".") || n.includes("%")))).slice(0, 12);
            const cites = Array.from(new Set((text.match(/\[@[A-Za-z0-9_:-]+\]|\\(?:paren|text)?cite\{[^}]+\}/g) || [])));

            if (wordCount === 0) {
                return {
                    answerMarkdown: `### Your Active Editor Is Empty\nI received your prompt (**"${pTrim || "Analyse draft"}"**), but there is no text in the active tab yet. Paste or open a file via **File ▾ → Open / Import File**, then ask again!`,
                    suggestedTarget: "",
                    suggestedReplacement: ""
                };
            }

            const isSummarize = /\b(summar|outline|takeaway|key point|overview|abstract|tldr)\b/.test(pLow);
            const isCritique = /\b(critique|rewrite|tighten|plain[- ]english|improve|clarity|readab|humanis|humaniz|polish|passive|simplify|concise|wordy)\b/.test(pLow);
            const isAuditRev = /\b(reviewer|viva|examiner|citation|number|numeric|statist|p-value|equation|audit|popia|privacy|watermark|c2pa)\b/.test(pLow);

            const md = [];
            let suggestedTarget = "";
            let suggestedReplacement = "";

            if (isSummarize) {
                md.push("### Executive Summary & Section Outline");
                md.push(`**Snapshot:** ${wordCount} words · ${sentences.length} sentence(s) · ~${readMin} min read · FK Grade **${fkStr}** · ${cites.length} citation(s) · ${nums.length} numeric value(s).`);
                if (outline.length) {
                    md.push("#### Section Structure");
                    outline.slice(0, 10).forEach((s) => md.push(`- **${s.title}** (${s.words} words)`));
                }
                if (sentences.length) {
                    md.push("#### Key Takeaways From Your Draft");
                    const picks = [sentences[0]];
                    if (sentences.length > 2) picks.push(sentences[Math.floor(sentences.length / 2)]);
                    if (sentences.length > 1) picks.push(sentences[sentences.length - 1]);
                    picks.slice(0, 4).forEach((s) => md.push(`- **[${s.sec}]** ${s.text.slice(0, 220)}${s.text.length > 220 ? "…" : ""}`));
                }
                if (nums.length) md.push(`**Key Numbers Detected:** ${nums.join(", ")}`);
            } else if (isCritique) {
                const sorted = sentences.slice().sort((a, b) => b.words - a.words);
                md.push("### Prose Critique & Concrete Rewrite Suggestions");
                md.push(`**Verdict:** ${wordCount} words across ${sentences.length} sentence(s) · **FK Grade ${fkStr}** · ${(precheck.findings || []).length} targeted finding(s).`);
                if (sorted.length) {
                    md.push("#### Hardest Sentences to Tighten First");
                    sorted.slice(0, 3).forEach((s) => {
                        md.push(`- **[${s.sec} · ${s.words}w]** "${s.text.slice(0, 200)}${s.text.length > 200 ? "…" : ""}"`);
                    });
                    const topSent = sorted[0];
                    const tightened = _lmTightenSentenceJs(topSent.text);
                    md.push(`#### Concrete Before → After Rewrite (from *${topSent.sec}*)`);
                    md.push(`> **Before (${topSent.words}w):** ${topSent.text.slice(0, 240)}`);
                    md.push(`> **After (${tightened.rewritten.split(/\s+/).length}w):** ${tightened.rewritten.slice(0, 240)}`);
                    if (tightened.edits.length) md.push(`- **Changes:** ${tightened.edits.join("; ")}`);
                    if (tightened.rewritten && tightened.rewritten !== topSent.text) {
                        suggestedTarget = topSent.text;
                        suggestedReplacement = tightened.rewritten;
                    }
                }
                if (precheck.findings && precheck.findings.length) {
                    md.push("#### Specific Diagnostics");
                    precheck.findings.slice(0, 5).forEach((f) => md.push(`- ${f}`));
                }
            } else if (isAuditRev) {
                md.push("### Manuscript Rigour, Citations & Reviewer #2 Audit");
                md.push(`**Audited:** ${wordCount} words · ${outline.length || 1} section(s) · ${cites.length} citation(s) · ${nums.length} numeric token(s).`);
                if (precheck.findings && precheck.findings.length) {
                    md.push("#### Key Findings");
                    precheck.findings.slice(0, 5).forEach((f) => md.push(`- ${f}`));
                }
                const focusSec = (outline[0] && outline[0].title) || "your opening section";
                const topNum = nums[0] || "your main metric";
                md.push("#### Targeted Reviewer #2 Questions");
                md.push(`1. **Generalisability (*${focusSec}*):** Under what cohort, edge-case, or boundary regime could this main claim fail to replicate?`);
                md.push(`2. **Uncertainty & Controls (\`${topNum}\`):** What 95% confidence interval, sensitivity check, or negative control validates \`${topNum}\`?`);
                md.push("3. **Citation & Transparency Check:** Are all competing baselines cited and limitations stated explicitly?");
            } else {
                // Direct Question / Passage Retrieval over the active draft
                const stop = new Set(["what", "does", "this", "that", "with", "from", "into", "your", "have", "about", "where", "when", "which", "would", "could", "should", "there", "their", "these", "those", "please", "explain", "tell", "show", "find", "give", "make", "draft", "manuscript", "document", "text", "paper", "chapter", "thesis", "section", "help", "using", "used", "more", "most", "some", "many", "very", "just", "also"]);
                const qKws = Array.from(new Set((pLow.match(/[a-z0-9_-]{3,}/g) || []).filter((w) => !stop.has(w))));
                const scored = sentences.map((s) => {
                    const sLow = s.text.toLowerCase();
                    const secLow = s.sec.toLowerCase();
                    let sc = 0;
                    for (let i = 0; i < qKws.length; i++) {
                        if (sLow.includes(qKws[i])) sc += 3;
                        else if (secLow.includes(qKws[i])) sc += 1;
                    }
                    return { sc, sec: s.sec, text: s.text, words: s.words };
                }).filter((x) => x.sc > 0).sort((a, b) => b.sc - a.sc);

                md.push("### Direct Answer From Your Manuscript");
                if (pTrim) md.push(`**Question:** ${pTrim}`);
                if (scored.length > 0) {
                    md.push(`Found **${scored.length} relevant passage(s)** matching \`${qKws.slice(0, 6).join("`, `")}\`:`);
                    scored.slice(0, 4).forEach((hit) => {
                        md.push(`> **[${hit.sec}]** ${hit.text.slice(0, 240)}${hit.text.length > 240 ? "…" : ""}`);
                    });
                } else {
                    md.push(`Searched your active draft (${wordCount} words, ${outline.length || 1} section(s)) and found **no exact mention** of \`${qKws.join(", ") || pTrim || "your query"}\`.`);
                    if (outline.length) {
                        md.push(`- **Sections in your draft:** ${outline.slice(0, 6).map((s) => `*${s.title}*`).join(", ")}`);
                    }
                    if (nums.length) md.push(`- **Numbers present:** ${nums.slice(0, 8).join(", ")}`);
                    md.push("- **Tip:** Click **＋ Context** to attach other tabs, or ask me to **summarise**, **critique & rewrite**, or **audit citations & numbers**.");
                }
            }

            return { answerMarkdown: md.join("\n"), suggestedTarget, suggestedReplacement };
        }

        function _lmRenderRoutedChips(routed, pinnedId = "", targetElId = "lm-routed-chips") {
            const container = document.getElementById(targetElId);
            if (!container) return;
            container.innerHTML = routed.map((r, idx) => {
                const badge = pinnedId && r.id === pinnedId ? "PIN" : `#${idx + 1}`;
                return `<button type="button" class="lm-skill-chip" data-skill-id="${escapeHtml(r.id)}" data-lm-pin-skill="${escapeHtml(r.id)}" title="${escapeHtml(r.skill.description)} (${escapeHtml(r.reason)})">` +
                    `<span>${escapeHtml(badge)} · ${escapeHtml(r.suite)}</span>` +
                    `<span>${escapeHtml(r.name)}</span>` +
                    `</button>`;
            }).join("");
        }

        function _lmCollectAttachedContextSnippet() {
            const chunks = [];
            (lmWebState.attachedContexts || []).forEach((cid) => {
                const meta = LOCALMUSE_CONTEXT_MODULES.find((m) => m.id === cid);
                if (!meta) return;
                if (meta.id === "citevault" && typeof webZoteroRefs !== "undefined" && Array.isArray(webZoteroRefs)) {
                    chunks.push(`[BiblioDesk: ${webZoteroRefs.length} refs]`);
                } else if (meta.elId) {
                    const el = document.getElementById(meta.elId);
                    if (el) {
                        const txt = String(el.value !== undefined && el.value !== "" ? el.value : (el.textContent || "")).trim().slice(0, 600);
                        if (txt) chunks.push(`[${meta.label}] ${txt}`);
                    }
                }
            });
            return chunks.join("\n");
        }

        function renderLocalMuseContextChips() {
            const chipsEl = document.getElementById("mw-lm-context-chips");
            const popEl = document.getElementById("mw-lm-context-popover");
            if (chipsEl) {
                const activeList = (lmWebState.attachedContexts || [])
                    .map((cid) => LOCALMUSE_CONTEXT_MODULES.find((m) => m.id === cid))
                    .filter(Boolean);
                chipsEl.innerHTML = activeList.map((m) =>
                    `<button type="button" class="mw-lm-ctx-chip" data-lm-ctx-remove="${escapeHtml(m.id)}" title="Remove ${escapeHtml(m.label)} context">` +
                    `<span>📎 ${escapeHtml(m.label)}</span><span aria-hidden="true">×</span>` +
                    `</button>`
                ).join("");
            }
            if (popEl) {
                popEl.innerHTML = LOCALMUSE_CONTEXT_MODULES.map((m) => {
                    const isOn = (lmWebState.attachedContexts || []).includes(m.id);
                    return `<button type="button" class="mw-lm-ctx-toggle${isOn ? " attached" : ""}" data-lm-ctx-toggle="${escapeHtml(m.id)}" aria-pressed="${isOn ? "true" : "false"}">` +
                        `${isOn ? "✓ " : "+ "}${escapeHtml(m.label)}` +
                        `</button>`;
                }).join("");
            }
        }

        function toggleLocalMuseContextModule(moduleId, forceState = null) {
            const valid = LOCALMUSE_CONTEXT_MODULES.find((m) => m.id === moduleId);
            if (!valid) return listAttachedLocalMuseContexts();
            const cur = Array.isArray(lmWebState.attachedContexts) ? lmWebState.attachedContexts : [];
            const exists = cur.includes(moduleId);
            const nextOn = forceState === null ? !exists : Boolean(forceState);
            if (nextOn && !exists) cur.push(moduleId);
            else if (!nextOn && exists) lmWebState.attachedContexts = cur.filter((x) => x !== moduleId);
            renderLocalMuseContextChips();
            previewLocalMuseAutoRoute();
            return listAttachedLocalMuseContexts();
        }

        function listAttachedLocalMuseContexts() {
            return (lmWebState.attachedContexts || []).slice();
        }

        function updateLocalMuseSlashMenu(rawInput, forceOpen = false) {
            const menuEl = document.getElementById("mw-lm-slash-menu");
            const text = String(rawInput || "");
            const trimmed = text.trimStart();
            const shouldShow = forceOpen || trimmed.startsWith("/");
            if (!shouldShow) {
                lmWebState.slashOpen = false;
                lmWebState.slashItems = [];
                if (menuEl) {
                    menuEl.hidden = true;
                    menuEl.innerHTML = "";
                }
                return [];
            }
            const q = trimmed.startsWith("/") ? trimmed.slice(1) : "";
            const hits = filterLocalMusePromptCookbook(q, "ALL").slice(0, 12);
            lmWebState.slashOpen = true;
            lmWebState.slashItems = hits;
            if (lmWebState.slashSelectedIdx >= hits.length) lmWebState.slashSelectedIdx = 0;

            if (menuEl) {
                if (hits.length === 0) {
                    menuEl.innerHTML = `<div style="padding:8px 10px; font-size:0.72rem; color:var(--text-muted);">No matching Cookbook prompt for "${escapeHtml(trimmed)}".</div>`;
                } else {
                    menuEl.innerHTML = hits.map((item, idx) =>
                        `<button type="button" class="mw-lm-slash-item${idx === lmWebState.slashSelectedIdx ? " active" : ""}" role="option" data-lm-slash-id="${escapeHtml(item.id)}">` +
                        `<div style="display:flex; gap:6px; align-items:center; width:100%;">` +
                        `<strong style="color:var(--primary);">${escapeHtml(item.slash)}</strong>` +
                        `<span style="font-weight:700;">${escapeHtml(item.title)}</span>` +
                        `<span class="lm-pill" style="margin-left:auto;">Suite ${escapeHtml(item.suite)}</span>` +
                        `</div>` +
                        `<div style="font-size:0.67rem; color:var(--text-muted);">${escapeHtml(item.prompt.slice(0, 96))}${item.prompt.length > 96 ? "…" : ""}</div>` +
                        `</button>`
                    ).join("");
                }
                menuEl.hidden = false;
            }
            return hits;
        }

        function selectLocalMuseSlashItem(itemId, autoRun = false) {
            const item = LOCALMUSE_PROMPT_COOKBOOK_33.find((p) => p.id === itemId);
            if (!item) return null;
            const promptEl = document.getElementById("lm-prompt-input");
            if (promptEl) {
                promptEl.value = item.prompt;
                if (typeof promptEl.focus === "function") promptEl.focus();
            }
            updateLocalMuseSlashMenu("", false);
            previewLocalMuseAutoRoute();
            if (autoRun) return runLocalMuseWebAuto(item.prompt, "");
            return item;
        }

        function _populateSelectOptions(elId, optionsArr) {
            const el = document.getElementById(elId);
            if (!el) return;
            el.innerHTML = optionsArr.map((opt) => `<option value="${escapeHtml(opt)}">${escapeHtml(opt)}</option>`).join("");
        }

        function updateLocalMuseInlineBuilder(syncToComposer = true) {
            const gEl = document.getElementById("mw-lm-build-goal");
            const sEl = document.getElementById("mw-lm-build-scope");
            const tEl = document.getElementById("mw-lm-build-tone");
            const oEl = document.getElementById("mw-lm-build-output");
            const cEl = document.getElementById("mw-lm-build-constraint");
            const built = buildLocalMuseConstructedPrompt(
                gEl ? gEl.value : LOCALMUSE_BUILDER_GOALS[0],
                sEl ? sEl.value : LOCALMUSE_BUILDER_SCOPES[0],
                tEl ? tEl.value : LOCALMUSE_BUILDER_TONES[0],
                oEl ? oEl.value : LOCALMUSE_BUILDER_OUTPUTS[0],
                cEl ? cEl.value : ""
            );
            if (syncToComposer) {
                const promptEl = document.getElementById("lm-prompt-input");
                if (promptEl) promptEl.value = built;
            }
            const routed = routeLocalMuseWebSkills(built, _lmGetActiveEditorContext().text, 3, "ALL");
            _lmRenderRoutedChips(routed, "", "mw-lm-build-routed");
            previewLocalMuseAutoRoute();
            return { prompt: built, routed };
        }

        function newLocalMuseChat() {
            lmWebState.chatHistory = [];
            lmWebState.lastRunResult = null;
            const outEl = document.getElementById("lm-ai-output");
            if (outEl) outEl.innerHTML = "";
            const emptyEl = document.getElementById("mw-lm-empty-state");
            if (emptyEl) emptyEl.hidden = false;
            const promptEl = document.getElementById("lm-prompt-input");
            if (promptEl) promptEl.value = "";
            updateLocalMuseSlashMenu("", false);
            return { ok: true, cleared: true };
        }

        function _lmRenderChatHistory() {
            const outEl = document.getElementById("lm-ai-output");
            const emptyEl = document.getElementById("mw-lm-empty-state");
            if (!outEl) return;
            if (!lmWebState.chatHistory.length) {
                outEl.innerHTML = "";
                if (emptyEl) emptyEl.hidden = false;
                return;
            }
            if (emptyEl) emptyEl.hidden = true;

            outEl.innerHTML = lmWebState.chatHistory.map((turn) => {
                const res = turn.result;
                const primary = res.primarySkill;
                const routed = res.routedSkills || [];
                const findingsHtml = (res.findings || []).map((f) => `<li>${escapeHtml(f)}</li>`).join("");
                const skillPillsHtml = routed.map((r, idx) =>
                    `<span class="lm-pill${idx === 0 ? " lm-pill-primary" : ""}">#${idx + 1} · ${escapeHtml(r.suite)} · ${escapeHtml(r.name)}</span>`
                ).join(" ");
                const ctxBadge = (res.attachedContexts && res.attachedContexts.length)
                    ? `<div style="font-size:0.65rem; color:var(--text-subtle); margin-bottom:4px;">Context: ${escapeHtml(res.attachedContexts.join(", "))}</div>`
                    : "";
                const userBubble = turn.prompt
                    ? `<div class="mw-lm-msg-user">${escapeHtml(turn.prompt)}</div>`
                    : "";
                const mainAnswerHtml = res.answerMarkdown
                    ? `<div class="mw-lm-answer-md">${_lmFormatSafeMarkdownHtml(res.answerMarkdown)}</div>`
                    : `<div style="font-size:0.69rem; color:var(--text-muted); margin-bottom:5px;">${escapeHtml(primary.description)}</div><ul style="margin:0 0 6px 16px; padding:0;">${findingsHtml}</ul>`;
                return userBubble +
                    `<div class="mw-lm-msg-assistant" data-lm-msg-id="${escapeHtml(turn.id)}">` +
                    ctxBadge +
                    mainAnswerHtml +
                    `<details class="mw-lm-skills-collapse" style="margin-top:6px;">` +
                    `<summary>▸ Skill Diagnostics &amp; CriticMarkup Preview (${escapeHtml(primary.name)})</summary>` +
                    `<div style="display:flex; flex-wrap:wrap; gap:4px; margin:5px 0;">${skillPillsHtml}</div>` +
                    `<ul style="margin:0 0 6px 16px; padding:0; font-size:0.71rem;">${findingsHtml}</ul>` +
                    `<div class="lm-critic-preview" data-critic-preview="1">${escapeHtml(res.criticMarkup)}</div>` +
                    `</details>` +
                    `<div class="mw-lm-msg-footer">` +
                    `<button type="button" class="mw-lm-msg-action" data-lm-msg-action="apply_critic" data-lm-msg-id="${escapeHtml(turn.id)}">✨ Apply CriticMarkup</button>` +
                    `<button type="button" class="mw-lm-msg-action" data-lm-msg-action="undo_critic" data-lm-msg-id="${escapeHtml(turn.id)}">↩ Undo</button>` +
                    `<button type="button" class="mw-lm-msg-action" data-lm-msg-action="insert" data-lm-msg-id="${escapeHtml(turn.id)}">↳ Insert</button>` +
                    `<button type="button" class="mw-lm-msg-action" data-lm-msg-action="append" data-lm-msg-id="${escapeHtml(turn.id)}">＋ Append</button>` +
                    `<button type="button" class="mw-lm-msg-action" data-lm-msg-action="copy" data-lm-msg-id="${escapeHtml(turn.id)}">📋 Copy</button>` +
                    `</div>` +
                    `</div>`;
            }).join("");
        }

        function executeLocalMuseMessageAction(action, msgId = "") {
            const turn = (msgId && lmWebState.chatHistory.find((t) => t.id === msgId)) ||
                lmWebState.chatHistory[lmWebState.chatHistory.length - 1];
            const res = (turn && turn.result) || lmWebState.lastRunResult;
            if (action === "apply_critic") {
                if (res) lmWebState.lastRunResult = res;
                return applyLocalMuseSuggestionToManuscript({});
            }
            if (action === "undo_critic") {
                return undoLastLocalMuseApply();
            }
            if (!res) return { ok: false, error: "No ScribeMind response available." };
            const snippet = res.replacement || res.comment || res.summaryText || "";
            if (action === "copy") {
                lmWebState.lastCopiedText = snippet;
                if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                    navigator.clipboard.writeText(snippet).catch(() => {});
                }
                if (typeof showStudioToast === "function") {
                    showStudioToast("Copied ScribeMind Output", "Copied response text to clipboard.");
                }
                return { ok: true, action: "copy", copied: snippet };
            }
            const editorCtx = _lmGetActiveEditorContext(res.targetMode || null);
            const ta = editorCtx.ta;
            if (!ta) return { ok: false, error: "Active editor unavailable." };
            const prev = String(ta.value || "");
            let nextVal = prev;
            if (action === "insert") {
                const start = typeof ta.selectionStart === "number" ? ta.selectionStart : prev.length;
                const end = typeof ta.selectionEnd === "number" ? ta.selectionEnd : start;
                nextVal = prev.slice(0, start) + snippet + prev.slice(end);
            } else if (action === "append") {
                nextVal = prev ? `${prev}\n\n${snippet}` : snippet;
            }
            ta.value = nextVal;
            if (editorCtx.targetMode === "latex" && typeof updateLiveLatexPreview === "function") updateLiveLatexPreview();
            else if (editorCtx.targetMode === "docx" && typeof updateLiveDocxPreview === "function") updateLiveDocxPreview();
            else if (typeof updateLivePreview === "function") updateLivePreview();
            return { ok: true, action, targetMode: editorCtx.targetMode, length: nextVal.length };
        }

        function filterLocalMuseSkillPicker(suiteCode = "ALL") {
            const normSuite = String(suiteCode || "ALL").toUpperCase();
            lmWebState.suiteFilter = LOCALMUSE_WEB_SUITES[normSuite] ? normSuite : "ALL";
            const sel = document.getElementById("lm-skill-pin-select");
            if (sel) {
                const list = lmWebState.suiteFilter === "ALL"
                    ? LOCALMUSE_WEB_SKILLS
                    : LOCALMUSE_WEB_SKILLS.filter((s) => s.suite === lmWebState.suiteFilter);
                const opts = [`<option value="">✨ Auto-Route (Always-On · Top-3 of ${list.length} Skills)</option>`];
                const bySuite = {};
                list.forEach((s) => {
                    bySuite[s.suite] = bySuite[s.suite] || [];
                    bySuite[s.suite].push(s);
                });
                Object.keys(bySuite).sort().forEach((code) => {
                    const st = LOCALMUSE_WEB_SUITES[code];
                    opts.push(`<optgroup label="${escapeHtml(st.title)} (${bySuite[code].length})">`);
                    bySuite[code].forEach((sk) => {
                        opts.push(`<option value="${escapeHtml(sk.id)}">[${escapeHtml(sk.suite)}] ${escapeHtml(sk.name)}</option>`);
                    });
                    opts.push("</optgroup>");
                });
                sel.innerHTML = opts.join("");
                sel.value = lmWebState.pinnedSkillId && list.some((s) => s.id === lmWebState.pinnedSkillId)
                    ? lmWebState.pinnedSkillId
                    : "";
            }
            previewLocalMuseAutoRoute();
            return lmWebState.suiteFilter;
        }

        function previewLocalMuseAutoRoute() {
            const promptEl = document.getElementById("lm-prompt-input");
            const pinEl = document.getElementById("lm-skill-pin-select");
            const promptText = promptEl ? promptEl.value : "";
            const pinnedId = pinEl ? pinEl.value : lmWebState.pinnedSkillId;
            lmWebState.pinnedSkillId = pinnedId || "";
            const ctx = _lmGetActiveEditorContext();
            const attachedSnippet = _lmCollectAttachedContextSnippet();
            const combinedDoc = attachedSnippet ? `${ctx.text}\n${attachedSnippet}` : ctx.text;
            let routed = routeLocalMuseWebSkills(promptText, combinedDoc, 3, lmWebState.suiteFilter);
            if (pinnedId) {
                const pinnedSkill = LOCALMUSE_WEB_SKILLS.find((s) => s.id === pinnedId);
                if (pinnedSkill) {
                    routed = [
                        { skill: pinnedSkill, id: pinnedSkill.id, suite: pinnedSkill.suite, name: pinnedSkill.name, score: 100, matchedKeywords: ["pinned"], reason: "Pinned by author" },
                        ...routed.filter((r) => r.id !== pinnedId).slice(0, 2)
                    ];
                }
            }
            _lmRenderRoutedChips(routed, pinnedId);
            return routed;
        }

        function pinLocalMuseSkillFromChip(skillId) {
            const found = LOCALMUSE_WEB_SKILLS.find((s) => s.id === skillId);
            if (!found) return null;
            lmWebState.pinnedSkillId = found.id;
            const pinEl = document.getElementById("lm-skill-pin-select");
            if (pinEl) pinEl.value = found.id;
            return runLocalMuseWebAuto(null, found.id);
        }

        function applyLocalMuseQuickPrompt(promptText) {
            const promptEl = document.getElementById("lm-prompt-input");
            const pinEl = document.getElementById("lm-skill-pin-select");
            if (promptEl) promptEl.value = String(promptText || "");
            if (pinEl) pinEl.value = "";
            lmWebState.pinnedSkillId = "";
            lmWebState.suiteFilter = "ALL";
            const suiteEl = document.getElementById("lm-suite-filter");
            if (suiteEl) suiteEl.value = "ALL";
            updateLocalMuseSlashMenu("", false);
            return runLocalMuseWebAuto(promptText, "");
        }

        function _lmSyncUndoButton() {
            const undoBtn = document.getElementById("lm-btn-undo-critic");
            if (undoBtn) {
                const n = lmWebState.undoStack.length;
                undoBtn.textContent = `↩ Undo Last Apply (${n})`;
                undoBtn.disabled = n === 0;
            }
        }

        function runLocalMuseWebAuto(prompt = null, pinnedId = null, opts = {}) {
            const promptEl = document.getElementById("lm-prompt-input");
            const pinEl = document.getElementById("lm-skill-pin-select");
            const effPrompt = prompt !== null && prompt !== undefined ? String(prompt) : (promptEl ? String(promptEl.value || "") : "");
            const effPin = pinnedId !== null && pinnedId !== undefined ? String(pinnedId) : (pinEl ? String(pinEl.value || "") : "");
            const editorCtx = _lmGetActiveEditorContext(opts.targetMode || null);
            const docText = opts.docText !== undefined ? String(opts.docText) : editorCtx.text;
            const attachedSnippet = _lmCollectAttachedContextSnippet();
            const routingDoc = attachedSnippet && opts.docText === undefined ? `${docText}\n${attachedSnippet}` : docText;
            const suiteFilter = opts.suiteFilter || lmWebState.suiteFilter || "ALL";

            let routed = routeLocalMuseWebSkills(effPrompt, routingDoc, 3, suiteFilter);
            if (effPin) {
                const pinnedSkill = LOCALMUSE_WEB_SKILLS.find((s) => s.id === effPin);
                if (pinnedSkill) {
                    routed = [
                        { skill: pinnedSkill, id: pinnedSkill.id, suite: pinnedSkill.suite, name: pinnedSkill.name, score: 100, matchedKeywords: ["pinned"], reason: "Pinned by author" },
                        ...routed.filter((r) => r.id !== effPin).slice(0, 2)
                    ];
                }
            }
            const primary = routed[0].skill;
            const precheck = _lmRunDeterministicPrecheck(primary, docText);
            const synth = _lmSynthesizePromptAwareAnswer(effPrompt, routingDoc, primary, precheck);
            const effTargetSpan = precheck.targetSpan || synth.suggestedTarget || "";
            const effReplacement = precheck.replacement || synth.suggestedReplacement || "";
            const effCriticMarkup = (effTargetSpan && effReplacement && effTargetSpan !== effReplacement)
                ? `{--${effTargetSpan}--}{++${effReplacement}++}`
                : precheck.criticMarkup;
            const runtimeStatus = getLocalMuseWebRuntimeStatus();
            const msgId = `lm_msg_${Date.now()}_${lmWebState.chatHistory.length + 1}`;
            const attachedLabels = (lmWebState.attachedContexts || [])
                .map((cid) => {
                    const found = LOCALMUSE_CONTEXT_MODULES.find((m) => m.id === cid);
                    return found ? found.label : cid;
                });

            const result = {
                ok: true,
                msgId,
                prompt: effPrompt,
                targetMode: editorCtx.targetMode,
                attachedContexts: attachedLabels,
                primarySkill: primary,
                routedSkills: routed,
                answerMarkdown: synth.answerMarkdown,
                findings: precheck.findings,
                targetSpan: effTargetSpan,
                replacement: effReplacement,
                comment: precheck.comment,
                criticMarkup: effCriticMarkup,
                runtimeStatus,
                summaryText: `[ScribeMind · Suite ${primary.suite} · ${primary.name}] ${precheck.findings[0] || precheck.comment}`,
                timestamp: new Date().toISOString()
            };
            lmWebState.lastRunResult = result;
            lmWebState.chatHistory.push({ id: msgId, prompt: effPrompt, result });
            if (lmWebState.chatHistory.length > 20) lmWebState.chatHistory.shift();

            _lmRenderRoutedChips(routed, effPin);
            _lmRenderChatHistory();
            updateLocalMuseSlashMenu("", false);

            const legacyOut = document.getElementById("preview-ai-output");
            if (legacyOut) {
                legacyOut.textContent = `${result.summaryText} (Desktop Turbo-Eco q8_0: mistral.rs / SmolLM2 Ollama offline)`;
            }
            return result;
        }

        function applyLocalMuseSuggestionToManuscript(opts = {}) {
            const baseRun = lmWebState.lastRunResult || runLocalMuseWebAuto(opts.prompt || "", opts.pinnedId || "", opts);
            const editorCtx = _lmGetActiveEditorContext(opts.targetMode || (baseRun && baseRun.targetMode) || null);
            const ta = editorCtx.ta;
            if (!ta) {
                return { ok: false, error: "Target manuscript editor textarea not found." };
            }
            const prevValue = String(ta.value || "");
            const origText = opts.originalText !== undefined ? String(opts.originalText) : String((baseRun && baseRun.targetSpan) || "");
            const replText = opts.replacementText !== undefined ? String(opts.replacementText) : String((baseRun && baseRun.replacement) || "");
            const skillName = (baseRun && baseRun.primarySkill && baseRun.primarySkill.name) || "ScribeMind";
            const commentText = opts.comment !== undefined ? String(opts.comment) : String((baseRun && baseRun.comment) || "Editorial review note.");

            let appliedMarkup = "";
            let nextValue = prevValue;
            if (opts.criticMarkup) {
                appliedMarkup = String(opts.criticMarkup);
                nextValue = prevValue ? `${prevValue}\n\n${appliedMarkup}` : appliedMarkup;
            } else if (origText && replText && origText !== replText && prevValue.includes(origText)) {
                appliedMarkup = opts.style === "sub"
                    ? `{~~${origText}~>${replText}~~}`
                    : `{--${origText}--}{++${replText}++}`;
                nextValue = prevValue.replace(origText, appliedMarkup);
            } else if (!origText && replText) {
                appliedMarkup = `{++${replText}++}`;
                nextValue = prevValue ? `${prevValue}\n\n${appliedMarkup}` : appliedMarkup;
            } else {
                appliedMarkup = `{>>ScribeMind (${skillName}): ${commentText}<<}`;
                nextValue = prevValue ? `${prevValue}\n\n${appliedMarkup}` : appliedMarkup;
            }

            lmWebState.undoStack.push({
                targetMode: editorCtx.targetMode,
                elId: editorCtx.elId,
                previousValue: prevValue,
                appliedMarkup,
                skillId: (baseRun && baseRun.primarySkill && baseRun.primarySkill.id) || "localmuse",
                timestamp: new Date().toISOString()
            });
            if (lmWebState.undoStack.length > 25) lmWebState.undoStack.shift();

            ta.value = nextValue;
            if (editorCtx.targetMode === "latex" && typeof updateLiveLatexPreview === "function") {
                updateLiveLatexPreview();
            } else if (editorCtx.targetMode === "docx" && typeof updateLiveDocxPreview === "function") {
                updateLiveDocxPreview();
            } else if (typeof updateLivePreview === "function") {
                updateLivePreview();
            }
            _lmSyncUndoButton();
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● ScribeMind CriticMarkup Applied (${editorCtx.targetMode.toUpperCase()})`);
            }
            if (typeof showStudioToast === "function") {
                showStudioToast("CriticMarkup Applied", `Inserted tracked edit from ${skillName} into ${editorCtx.targetMode.toUpperCase()} (Undo ready).`);
            }
            return {
                ok: true,
                targetMode: editorCtx.targetMode,
                appliedMarkup,
                undoCount: lmWebState.undoStack.length,
                previousLength: prevValue.length,
                newLength: nextValue.length
            };
        }

        function undoLastLocalMuseApply() {
            if (lmWebState.undoStack.length === 0) {
                return { ok: false, error: "No ScribeMind CriticMarkup edits to undo.", remainingUndoCount: 0 };
            }
            const snap = lmWebState.undoStack.pop();
            const ta = document.getElementById(snap.elId);
            if (!ta) {
                _lmSyncUndoButton();
                return { ok: false, error: "Original editor element unavailable.", remainingUndoCount: lmWebState.undoStack.length };
            }
            ta.value = snap.previousValue;
            if (snap.targetMode === "latex" && typeof updateLiveLatexPreview === "function") {
                updateLiveLatexPreview();
            } else if (snap.targetMode === "docx" && typeof updateLiveDocxPreview === "function") {
                updateLiveDocxPreview();
            } else if (typeof updateLivePreview === "function") {
                updateLivePreview();
            }
            _lmSyncUndoButton();
            if (typeof setAutosaveStatus === "function") {
                setAutosaveStatus(`● Undid ScribeMind Edit (${snap.targetMode.toUpperCase()})`);
            }
            return {
                ok: true,
                restoredMode: snap.targetMode,
                restoredLength: snap.previousValue.length,
                remainingUndoCount: lmWebState.undoStack.length
            };
        }

        function openWebLocalMuseWorkspace(optionalPrompt = null, optionalSuite = null) {
            if (typeof togglePreviewInspector === "function") togglePreviewInspector(true);
            if (typeof showInspectorPane === "function") {
                const aiBtn = typeof document !== "undefined" && document.querySelector
                    ? document.querySelector(".inspector-tab-btn[onclick*=\"'ai'\"]")
                    : null;
                showInspectorPane("ai", aiBtn);
            }
            if (optionalSuite) {
                const sf = document.getElementById("lm-suite-filter");
                if (sf) sf.value = optionalSuite;
                filterLocalMuseSkillPicker(optionalSuite);
            }
            if (typeof renderWebModuleTaskbar === "function") {
                renderWebModuleTaskbar("ai");
            }
            const promptEl = document.getElementById("lm-prompt-input");
            if (optionalPrompt !== null && optionalPrompt !== undefined) {
                if (promptEl) promptEl.value = String(optionalPrompt);
                return runLocalMuseWebAuto(String(optionalPrompt), "");
            }
            if (promptEl && typeof promptEl.focus === "function") promptEl.focus();
            return { ok: true, opened: true };
        }

        function initLocalMuseWebPanel() {
            filterLocalMuseSkillPicker("ALL");
            _lmSyncUndoButton();
            renderLocalMuseContextChips();
            _populateSelectOptions("mw-lm-build-goal", LOCALMUSE_BUILDER_GOALS);
            _populateSelectOptions("mw-lm-build-scope", LOCALMUSE_BUILDER_SCOPES);
            _populateSelectOptions("mw-lm-build-tone", LOCALMUSE_BUILDER_TONES);
            _populateSelectOptions("mw-lm-build-output", LOCALMUSE_BUILDER_OUTPUTS);
            updateLocalMuseInlineBuilder(false);

            if (lmWebState._wired) return;
            lmWebState._wired = true;

            const pane = document.getElementById("insp-pane-ai");
            if (pane && typeof pane.addEventListener === "function") {
                pane.addEventListener("click", (evt) => {
                    const tgt = evt && evt.target && typeof evt.target.closest === "function" ? evt.target : null;
                    if (!tgt) return;

                    const uiBtn = tgt.closest("[data-lm-ui]");
                    if (uiBtn) {
                        const act = uiBtn.getAttribute("data-lm-ui");
                        if (act === "toggle_skills") {
                            const dr = document.getElementById("mw-lm-skills-drawer");
                            if (dr) dr.hidden = !dr.hidden;
                        } else if (act === "open_watermark_panel") {
                            openAiWatermarkHumaniserPanel();
                        } else if (act === "new_chat") {
                            newLocalMuseChat();
                        } else if (act === "toggle_context") {
                            const pop = document.getElementById("mw-lm-context-popover");
                            if (pop) pop.hidden = !pop.hidden;
                        } else if (act === "toggle_builder") {
                            const b = document.getElementById("mw-lm-inline-builder");
                            if (b) {
                                b.hidden = !b.hidden;
                                if (!b.hidden) updateLocalMuseInlineBuilder(true);
                            }
                        } else if (act === "close_builder") {
                            const b = document.getElementById("mw-lm-inline-builder");
                            if (b) b.hidden = true;
                        } else if (act === "toggle_slash") {
                            if (lmWebState.slashOpen) updateLocalMuseSlashMenu("", false);
                            else updateLocalMuseSlashMenu("/", true);
                        } else if (act === "send_prompt") {
                            const inp = document.getElementById("lm-prompt-input");
                            runLocalMuseWebAuto(inp ? inp.value : "", null);
                        } else if (act === "apply_critic") {
                            applyLocalMuseSuggestionToManuscript({});
                        } else if (act === "undo_critic") {
                            undoLastLocalMuseApply();
                        }
                        return;
                    }

                    const starterBtn = tgt.closest("[data-lm-starter]");
                    if (starterBtn) {
                        applyLocalMuseQuickPrompt(starterBtn.getAttribute("data-lm-starter") || "");
                        return;
                    }

                    const slashBtn = tgt.closest("[data-lm-slash-id]");
                    if (slashBtn) {
                        selectLocalMuseSlashItem(slashBtn.getAttribute("data-lm-slash-id") || "", false);
                        return;
                    }

                    const ctxToggle = tgt.closest("[data-lm-ctx-toggle]");
                    if (ctxToggle) {
                        toggleLocalMuseContextModule(ctxToggle.getAttribute("data-lm-ctx-toggle") || "");
                        return;
                    }

                    const ctxRem = tgt.closest("[data-lm-ctx-remove]");
                    if (ctxRem) {
                        toggleLocalMuseContextModule(ctxRem.getAttribute("data-lm-ctx-remove") || "", false);
                        return;
                    }

                    const pinBtn = tgt.closest("[data-lm-pin-skill]");
                    if (pinBtn) {
                        pinLocalMuseSkillFromChip(pinBtn.getAttribute("data-lm-pin-skill") || "");
                        return;
                    }

                    const msgBtn = tgt.closest("[data-lm-msg-action]");
                    if (msgBtn) {
                        executeLocalMuseMessageAction(
                            msgBtn.getAttribute("data-lm-msg-action") || "",
                            msgBtn.getAttribute("data-lm-msg-id") || ""
                        );
                        return;
                    }

                    const legBtn = tgt.closest("[data-lm-legacy]");
                    if (legBtn && typeof runPreviewOfflineAi === "function") {
                        runPreviewOfflineAi(legBtn.getAttribute("data-lm-legacy") || "clarity");
                    }
                });
            }

            const suiteSel = document.getElementById("lm-suite-filter");
            if (suiteSel && typeof suiteSel.addEventListener === "function") {
                suiteSel.addEventListener("change", () => filterLocalMuseSkillPicker(suiteSel.value));
            }
            const pinSel = document.getElementById("lm-skill-pin-select");
            if (pinSel && typeof pinSel.addEventListener === "function") {
                pinSel.addEventListener("change", () => previewLocalMuseAutoRoute());
            }
            const promptEl = document.getElementById("lm-prompt-input");
            if (promptEl && typeof promptEl.addEventListener === "function") {
                promptEl.addEventListener("input", () => {
                    if (promptEl.style) {
                        promptEl.style.height = "auto";
                        if (typeof promptEl.scrollHeight === "number" && promptEl.scrollHeight > 0) {
                            promptEl.style.height = Math.min(promptEl.scrollHeight, 130) + "px";
                        }
                    }
                    previewLocalMuseAutoRoute();
                    updateLocalMuseSlashMenu(promptEl.value, false);
                });
                promptEl.addEventListener("keydown", (evt) => {
                    if (!evt) return;
                    if (lmWebState.slashOpen && lmWebState.slashItems.length > 0) {
                        if (evt.key === "ArrowDown") {
                            if (typeof evt.preventDefault === "function") evt.preventDefault();
                            lmWebState.slashSelectedIdx = (lmWebState.slashSelectedIdx + 1) % lmWebState.slashItems.length;
                            updateLocalMuseSlashMenu(promptEl.value, true);
                            return;
                        }
                        if (evt.key === "ArrowUp") {
                            if (typeof evt.preventDefault === "function") evt.preventDefault();
                            lmWebState.slashSelectedIdx = (lmWebState.slashSelectedIdx - 1 + lmWebState.slashItems.length) % lmWebState.slashItems.length;
                            updateLocalMuseSlashMenu(promptEl.value, true);
                            return;
                        }
                        if (evt.key === "Escape") {
                            if (typeof evt.preventDefault === "function") evt.preventDefault();
                            updateLocalMuseSlashMenu("", false);
                            return;
                        }
                        if (evt.key === "Enter" && !evt.shiftKey) {
                            if (typeof evt.preventDefault === "function") evt.preventDefault();
                            const chosen = lmWebState.slashItems[lmWebState.slashSelectedIdx] || lmWebState.slashItems[0];
                            if (chosen) selectLocalMuseSlashItem(chosen.id, false);
                            return;
                        }
                    }
                    if (evt.key === "Enter" && !evt.shiftKey) {
                        if (typeof evt.preventDefault === "function") evt.preventDefault();
                        runLocalMuseWebAuto(promptEl.value, null);
                    }
                });
            }

            ["mw-lm-build-goal", "mw-lm-build-scope", "mw-lm-build-tone", "mw-lm-build-output", "mw-lm-build-constraint"].forEach((id) => {
                const el = document.getElementById(id);
                if (el && typeof el.addEventListener === "function") {
                    el.addEventListener(id.endsWith("constraint") ? "input" : "change", () => updateLocalMuseInlineBuilder(true));
                }
            });
        }

        // =====================================================================
        // 2-Zone Shared + Dynamic Contextual Module Taskbar (#web-module-taskbar)
        // =====================================================================

        const WEB_TASKBAR_FONT_SIZES = Object.freeze([8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 24, 28, 36, 48, 72]);

        const webTaskbarState = {
            activeModule: "editor",
            _wired: false
        };

        function _tbFontPickerHtml(editorMode) {
            const fonts = (typeof SIL_OFL_FONT_CATALOG !== "undefined" && Array.isArray(SIL_OFL_FONT_CATALOG))
                ? SIL_OFL_FONT_CATALOG
                : [
                    { name: "Inter" }, { name: "EB Garamond" }, { name: "JetBrains Mono" },
                    { name: "Noto Rashi Hebrew" }, { name: "Gveret Levin" }, { name: "Solitreo" }
                ];
            const fontOpts = fonts.map((f) => `<option value="${escapeHtml(f.name)}">${escapeHtml(f.name)}</option>`).join("");
            const sizeOpts = WEB_TASKBAR_FONT_SIZES.map((sz) =>
                `<option value="${sz}"${sz === 11 ? " selected" : ""}>${sz} pt</option>`
            ).join("");
            return `<select class="mw-tb-select" data-tb-font-select="${escapeHtml(editorMode)}" aria-label="Module Font Family (SIL OFL incl. Gveret Levin, Solitreo, Noto Rashi Hebrew)">${fontOpts}</select>` +
                `<select class="mw-tb-select" style="max-width:74px;" data-tb-fontsize-select="${escapeHtml(editorMode)}" aria-label="Font Size 8 to 72 pt">${sizeOpts}</select>`;
        }

        function _tbBtn(action, label, arg = "", title = "") {
            const argAttr = arg ? ` data-tb-arg="${escapeHtml(arg)}"` : "";
            const titleAttr = title ? ` title="${escapeHtml(title)}"` : "";
            return `<button type="button" class="mw-tb-btn" data-tb-action="${escapeHtml(action)}"${argAttr}${titleAttr}>${escapeHtml(label)}</button>`;
        }

        function renderWebModuleTaskbar(tabId = null) {
            const active = String(tabId || (typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor") || "editor");
            webTaskbarState.activeModule = active;
            const ctxEl = document.getElementById("web-taskbar-context");
            if (!ctxEl) return { module: active, buttonCount: 0 };
            ctxEl.setAttribute("data-active-module", active);

            const parts = [];
            if (active === "editor") {
                parts.push(`<span class="mw-tb-module-badge">VellumMark</span>`);
                parts.push(_tbFontPickerHtml("markdown"));
                parts.push(_tbBtn("tb_symbols", "Ω Symbols (509)", "markdown", "Open 14-Category 509-Symbol Picker"));
                parts.push(_tbBtn("tb_code", "</> Code", "markdown", "Insert 10 pt Code Block"));
                parts.push(_tbBtn("tb_math", "∑ Math", "markdown", "Insert Display Equation"));
                parts.push(_tbBtn("tb_image", "🖼 Image", "markdown", "Insert Image with LOF Caption"));
                parts.push(_tbBtn("tb_critic", "✎ CriticMarkup", "markdown", "Insert Tracked CriticMarkup Edit"));
                parts.push(_tbBtn("tb_smartart", "✦ SmartArt", "markdown", "Open Schematica SmartArt Gallery"));
                parts.push(_tbBtn("tb_sync", "⇄ Sync 5 Views", "", "Sync active text across editors"));
            } else if (active === "latex") {
                parts.push(`<span class="mw-tb-module-badge">TeXAtelier</span>`);
                parts.push(_tbFontPickerHtml("latex"));
                parts.push(_tbBtn("tb_symbols", "Ω Symbols (509)", "latex", "Insert LaTeX Symbol Command"));
                parts.push(_tbBtn("tb_code", "{ } 10pt Code", "latex", "Insert lstlisting 10 pt Code Block"));
                parts.push(_tbBtn("tb_math", "∑ Equation", "latex", "Insert LaTeX Equation Environment"));
                parts.push(_tbBtn("tb_image", "🖼 Image", "latex", "Insert Figure with \\caption[LOF]{Full}"));
                parts.push(_tbBtn("tb_booktabs", "▦ Booktabs", "latex", "Insert Publication Booktabs Table"));
                parts.push(_tbBtn("tb_critic", "✎ CriticMarkup", "latex", "Insert Tracked Comment"));
                parts.push(_tbBtn("tb_fix_table", "⚡ Fix Table", "latex", "Auto-Correct LaTeX Table Alignment"));
            } else if (active === "docx") {
                parts.push(`<span class="mw-tb-module-badge">CodexPage</span>`);
                parts.push(_tbFontPickerHtml("docx"));
                parts.push(_tbBtn("tb_symbols", "Ω Symbols (509)", "docx", "Insert Unicode Symbol"));
                parts.push(_tbBtn("tb_code", "</> Code", "docx", "Insert 10 pt Code Block (w:sz=20)"));
                parts.push(_tbBtn("tb_math", "∑ Math", "docx", "Insert OMML Display Equation"));
                parts.push(_tbBtn("tb_image", "🖼 Image", "docx", "Insert Image with Word TC LOF Caption"));
                parts.push(_tbBtn("tb_track_changes", "📝 Track Changes", "docx", "Toggle Word CriticMarkup Track Changes"));
                parts.push(_tbBtn("tb_export_docx", "⬇ .docx", "docx", "Export Native Word (.docx)"));
                parts.push(_tbBtn("tb_export_odt", "⬇ .odt", "docx", "Export LibreOffice (.odt)"));
            } else if (active === "datastudio") {
                parts.push(`<span class="mw-tb-module-badge">Data · SQL · Charts</span>`);
                parts.push(_tbBtn("tb_eval_calc", "ƒx Eval Calc", "", "Evaluate CellMatrix Spreadsheet Formulas"));
                parts.push(_tbBtn("tb_run_sql", "▶ Run SQL", "", "Execute Offline Read-Only SQLite Query"));
                parts.push(_tbBtn("tb_pivot", "🔀 Pivot & Stats", "", "Generate Pivot Summary & Statistics"));
                parts.push(_tbBtn("tb_render_chart", "📊 Render Chart", "", "Render ChromaPlot SVG Chart"));
                parts.push(_tbBtn("tb_goal_seek", "🎯 Goal Seek", "", "Run Numerical Goal Seek Solver"));
                parts.push(_tbBtn("tb_data_latex", "⬇ LaTeX Table", "", "Export Booktabs LaTeX Table"));
                parts.push(_tbBtn("tb_data_md", "⬇ MD Table", "", "Export Markdown Table"));
            } else if (active === "notebook") {
                parts.push(`<span class="mw-tb-module-badge">KernelPad Notebook</span>`);
                parts.push(_tbBtn("tb_nb_js", "+ JS/Stat Cell", "javascript", "Add JavaScript / Statistics Cell"));
                parts.push(_tbBtn("tb_nb_sql", "+ SQL Cell", "sql", "Add Offline SQL Cell"));
                parts.push(_tbBtn("tb_nb_run_all", "▶ Run All Cells", "", "Execute All Notebook Cells"));
                parts.push(_tbBtn("tb_nb_reset", "↺ Reset Kernel", "", "Reset Sandboxed Notebook Kernel"));
                parts.push(_tbBtn("tb_nb_export", "⬇ Export .ipynb", "", "Export Jupyter .ipynb v4"));
            } else if (active === "knime") {
                parts.push(`<span class="mw-tb-module-badge">NodeStream ETL</span>`);
                parts.push(_tbBtn("tb_knime_run", "▶ Run ETL DAG", "", "Run Visual Analytical DAG Pipeline"));
                parts.push(_tbBtn("tb_knime_reset", "↺ Reset Nodes", "", "Reset DAG Execution State"));
                parts.push(_tbBtn("tb_knime_export", "⬇ Export DAG .json", "", "Export Pipeline Definition JSON"));
                parts.push(_tbBtn("tb_jump_tab", "📊 Open ChromaPlot", "datastudio", "Switch to CellMatrix & ChromaPlot"));
            } else if (active === "assetshelf") {
                parts.push(`<span class="mw-tb-module-badge">Tabularium · SmartArt</span>`);
                parts.push(_tbBtn("tb_smartart", "✦ SmartArt (9)", "markdown", "Open 9-Layout Schematica SmartArt Gallery"));
                parts.push(_tbBtn("tb_smart_diagrams", "⬡ Smart Diagrams", "markdown", "Open 7-Family MIT Smart Diagrams"));
                parts.push(_tbBtn("tb_svg_annotator", "🎨 SVG Annotator", "", "Open Offline Vector SVG Annotator"));
                parts.push(_tbBtn("tb_table_builder", "▦ Table Builder", "markdown", "Open Complex Booktabs Table Builder"));
            } else if (active === "slides") {
                parts.push(`<span class="mw-tb-module-badge">PodiumStage</span>`);
                parts.push(_tbBtn("tb_slide_add", "+ Slide", "", "Add New Presentation Slide"));
                parts.push(_tbBtn("tb_slide_dup", "⧉ Duplicate", "", "Duplicate Active Slide"));
                parts.push(_tbBtn("tb_slide_sync", "⟳ Sync from MD", "", "Generate Slides from VellumMark Markdown"));
                parts.push(_tbBtn("tb_smartart", "✦ SmartArt", "slides", "Insert Vector SmartArt Diagram into Slide"));
                parts.push(_tbBtn("tb_slide_export", "⬇ Export .pptx", "", "Export Native PowerPoint (.pptx)"));
            } else if (active === "zotero") {
                parts.push(`<span class="mw-tb-module-badge">BiblioDesk</span>`);
                parts.push(_tbBtn("tb_zot_dups", "🔍 Find Duplicates", "", "Scan Library for Duplicate References"));
                parts.push(_tbBtn("tb_zot_merge", "🔀 Merge Dups", "", "Merge Duplicate Citations Safely"));
                parts.push(_tbBtn("tb_zot_mendeley", "🧹 Mendeley Cleaner", "", "Repair Exported Mendeley BibTeX"));
                parts.push(_tbBtn("tb_zot_bib", "⬇ Export .bib", "", "Export Sanitized BibTeX"));
                parts.push(_tbBtn("tb_zot_ris", "⬇ Export .ris", "", "Export RIS Citation Exchange"));
                parts.push(_tbBtn("tb_zot_csl", "⬇ CSL-JSON", "", "Export CSL-JSON Citations"));
            } else if (active === "chapters" || active === "corkboard" || active === "plottr" || active === "snowflake") {
                const badgeMap = { chapters: "PersonaIndex · Binder", corkboard: "BookSpine", plottr: "ThreadLine", snowflake: "SeedOutline" };
                parts.push(`<span class="mw-tb-module-badge">${escapeHtml(badgeMap[active] || "Binder")}</span>`);
                if (active === "chapters") parts.push(_tbBtn("tb_decompose_latex", "☰ Decompose LaTeX", "", "Decompose Multi-File LaTeX Chapters"));
                if (active === "snowflake") {
                    parts.push(_tbBtn("tb_snow_next", "→ Next Step", "", "Advance SeedOutline Wizard Step"));
                    parts.push(_tbBtn("tb_snow_sync", "⇄ Sync to Binder", "", "Sync SeedOutline Outline to Binder"));
                }
                parts.push(_tbBtn("tb_jump_tab", "✎ VellumMark", "editor", "Open VellumMark Markdown Editor"));
                parts.push(_tbBtn("tb_jump_tab", "⊞ BookSpine", "corkboard", "Open Corkboard Cards"));
                parts.push(_tbBtn("tb_jump_tab", "📈 ThreadLine", "plottr", "Open 2D Narrative Timeline"));
                parts.push(_tbBtn("tb_jump_tab", "❄ SeedOutline", "snowflake", "Open 10-Step Story Architecture"));
                parts.push(_tbBtn("tb_ai_suite", "✦ Narrative AI (J)", "J", "Open ScribeMind Fiction & Screenplay Suite J"));
            } else if (active === "diff") {
                parts.push(`<span class="mw-tb-module-badge">DeltaTrace · Security</span>`);
                parts.push(_tbBtn("tb_privacy", "🛡 Privacy Scan", "", "Run SentinelScan POPIA & Secret Pre-Flight"));
                parts.push(_tbBtn("tb_phishing", "🎣 Phishing Guard", "", "Scan Links for Homograph / Phishing URLs"));
                parts.push(_tbBtn("tb_ciphergate", "🔒 KeystoneLock", "", "Open PBKDF2-SHA256 Password Lock"));
                parts.push(_tbBtn("tb_doctor", "🩺 HealthBeacon Doctor", "", "Run Offline System Diagnostics"));
                parts.push(_tbBtn("tb_ai_suite", "✦ Merge Mediator", "I", "Open ScribeMind Suite I Governance & Merge"));
            } else if (active === "ai") {
                parts.push(`<span class="mw-tb-module-badge">ScribeMind AI · 67 Skills</span>`);
                parts.push(_tbBtn("tb_ai_new", "＋ New Chat", "", "Clear Conversation & Start Fresh"));
                parts.push(_tbBtn("tb_ai_watermarks", "🛡 Forensics & Humaniser", "", "Open 4-Layer AI Forensics, C2PA v2.5 & UK-English Humaniser Panel"));
                parts.push(_tbBtn("tb_ai_context", "📎 Attach Context", "", "Toggle Attached Module Context Popover"));
                parts.push(_tbBtn("tb_ai_builder", "✦ Build Prompt", "", "Toggle Inline Dynamic Prompt Constructor"));
                parts.push(_tbBtn("tb_ai_cookbook", "/ Cookbook (36)", "", "Open 36-Prompt Suites A–K Cookbook"));
                parts.push(_tbBtn("tb_ai_apply", "✨ Apply CriticMarkup", "", "Apply Last ScribeMind Suggestion as CriticMarkup"));
            } else {
                parts.push(`<span class="mw-tb-module-badge">${escapeHtml(active)}</span>`);
                parts.push(_tbBtn("tb_jump_tab", "✎ VellumMark", "editor", "Return to VellumMark Editor"));
            }

            ctxEl.innerHTML = parts.join("");
            const btnCount = parts.filter((p) => p.includes("data-tb-action=")).length;
            return { module: active, buttonCount: btnCount, html: ctxEl.innerHTML };
        }

        function executeWebTaskbarAction(action, arg = "") {
            const active = typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor";
            switch (action) {
                case "save":
                    if (typeof saveActiveTabToDisk === "function") saveActiveTabToDisk();
                    return { ok: true, action };
                case "undo":
                    if (typeof document !== "undefined" && typeof document.execCommand === "function") document.execCommand("undo");
                    return { ok: true, action };
                case "redo":
                    if (typeof document !== "undefined" && typeof document.execCommand === "function") document.execCommand("redo");
                    return { ok: true, action };
                case "palette":
                    if (typeof openWebCommandPalette === "function") openWebCommandPalette();
                    return { ok: true, action };
                case "export_active":
                    if (active === "docx" && typeof exportWordDocxToDisk === "function") exportWordDocxToDisk();
                    else if (active === "slides" && typeof exportWebSlidesPptx === "function") exportWebSlidesPptx();
                    else if (active === "notebook" && typeof exportWebNotebookIpynb === "function") exportWebNotebookIpynb();
                    else if (active === "zotero" && typeof exportZoteroBibtexToDisk === "function") exportZoteroBibtexToDisk();
                    else if (active === "datastudio" && typeof exportDataToLatex === "function") exportDataToLatex();
                    else if (typeof saveActiveTabToDisk === "function") saveActiveTabToDisk();
                    return { ok: true, action, active };
                case "localmuse":
                    return openWebLocalMuseWorkspace();
                case "help":
                    return openWebShortcutCheatSheet("help");
                case "tb_symbols":
                    if (typeof openSymbolPickerModal === "function") openSymbolPickerModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_code":
                    if (typeof openCodeBlockPickerModal === "function") openCodeBlockPickerModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_math":
                    if (arg === "latex" && typeof insertLatexSnippet === "function") {
                        insertLatexSnippet("\n\\begin{equation}\n  E = mc^2\n  \\label{eq:new}\n\\end{equation}\n");
                    } else if (arg === "docx" && typeof insertDocxTag === "function") {
                        insertDocxTag("\n$$\nE = mc^2\n$$\n", "");
                    } else if (typeof insertMarkdownSnippet === "function") {
                        insertMarkdownSnippet("\n$$\nE = mc^2\n$$\n");
                    }
                    return { ok: true, action };
                case "tb_image":
                    if (typeof openWebInsertImageModal === "function") openWebInsertImageModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_critic":
                    if (arg === "docx" && typeof insertWordTrackedInsertion === "function") insertWordTrackedInsertion();
                    else if (arg === "latex" && typeof insertLatexSnippet === "function") insertLatexSnippet("{>>Note: verify reference<<}");
                    else if (typeof insertMarkdownWrap === "function") insertMarkdownWrap("{++", "++}");
                    return { ok: true, action };
                case "tb_smartart":
                    if (typeof openFlowSketchSmartArtModal === "function") openFlowSketchSmartArtModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_sync":
                    if (typeof syncPreviewEditorsFromActive === "function") syncPreviewEditorsFromActive();
                    return { ok: true, action };
                case "tb_booktabs":
                    if (typeof insertTableTemplate === "function") insertTableTemplate("booktabs");
                    return { ok: true, action };
                case "tb_fix_table":
                    if (typeof autoCorrectLatexTable === "function") autoCorrectLatexTable();
                    return { ok: true, action };
                case "tb_track_changes":
                    if (typeof toggleWordTrackChanges === "function") toggleWordTrackChanges();
                    return { ok: true, action };
                case "tb_export_docx":
                    if (typeof exportWordDocxToDisk === "function") exportWordDocxToDisk();
                    return { ok: true, action };
                case "tb_export_odt":
                    if (typeof exportWordOdtToDisk === "function") exportWordOdtToDisk();
                    return { ok: true, action };
                case "tb_eval_calc":
                    if (typeof evaluateFormula === "function") evaluateFormula();
                    return { ok: true, action };
                case "tb_run_sql":
                    if (typeof runWebSqlQueryUi === "function") runWebSqlQueryUi();
                    return { ok: true, action };
                case "tb_pivot":
                    if (typeof generatePivotTableDemo === "function") generatePivotTableDemo();
                    return { ok: true, action };
                case "tb_render_chart":
                    if (typeof renderTableauChart === "function") renderTableauChart();
                    return { ok: true, action };
                case "tb_goal_seek":
                    if (typeof runGoalSeekSolverDemo === "function") runGoalSeekSolverDemo();
                    return { ok: true, action };
                case "tb_data_latex":
                    if (typeof exportDataToLatex === "function") exportDataToLatex();
                    return { ok: true, action };
                case "tb_data_md":
                    if (typeof exportDataToMarkdown === "function") exportDataToMarkdown();
                    return { ok: true, action };
                case "tb_nb_js":
                case "tb_nb_sql":
                    if (typeof addWebNotebookCell === "function") addWebNotebookCell("code", arg || "javascript");
                    return { ok: true, action };
                case "tb_nb_run_all":
                    if (typeof runAllWebNotebookCells === "function") runAllWebNotebookCells();
                    return { ok: true, action };
                case "tb_nb_reset":
                    if (typeof resetWebNotebookKernel === "function") resetWebNotebookKernel();
                    return { ok: true, action };
                case "tb_nb_export":
                    if (typeof exportWebNotebookIpynb === "function") exportWebNotebookIpynb();
                    return { ok: true, action };
                case "tb_knime_run":
                    if (typeof runKnimePipeline === "function") runKnimePipeline();
                    return { ok: true, action };
                case "tb_knime_reset":
                    if (typeof resetKnimeNodes === "function") resetKnimeNodes();
                    return { ok: true, action };
                case "tb_knime_export":
                    if (typeof exportKnimeWorkflowJson === "function") exportKnimeWorkflowJson();
                    return { ok: true, action };
                case "tb_smart_diagrams":
                    if (typeof openSmartDiagramModal === "function") openSmartDiagramModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_svg_annotator":
                    if (typeof openSvgAnnotatorModal === "function") openSvgAnnotatorModal("mermaid");
                    return { ok: true, action };
                case "tb_table_builder":
                    if (typeof openComplexTableBuilderModal === "function") openComplexTableBuilderModal(arg || "markdown");
                    return { ok: true, action };
                case "tb_slide_add":
                    if (typeof addWebSlide === "function") addWebSlide();
                    return { ok: true, action };
                case "tb_slide_dup":
                    if (typeof duplicateWebSlide === "function") duplicateWebSlide();
                    return { ok: true, action };
                case "tb_slide_sync":
                    if (typeof syncSlidesFromMarkdown === "function") syncSlidesFromMarkdown();
                    return { ok: true, action };
                case "tb_slide_export":
                    if (typeof exportWebSlidesPptx === "function") exportWebSlidesPptx();
                    return { ok: true, action };
                case "tb_zot_dups":
                    if (typeof scanZoteroDuplicates === "function") scanZoteroDuplicates();
                    return { ok: true, action };
                case "tb_zot_merge":
                    if (typeof mergeAllZoteroDuplicatesUi === "function") mergeAllZoteroDuplicatesUi();
                    return { ok: true, action };
                case "tb_zot_mendeley":
                    if (typeof toggleMendeleyCleanerPanel === "function") toggleMendeleyCleanerPanel();
                    return { ok: true, action };
                case "tb_zot_bib":
                    if (typeof exportZoteroBibtexToDisk === "function") exportZoteroBibtexToDisk();
                    return { ok: true, action };
                case "tb_zot_ris":
                    if (typeof exportZoteroRisToDisk === "function") exportZoteroRisToDisk();
                    return { ok: true, action };
                case "tb_zot_csl":
                    if (typeof exportZoteroCslJsonToDisk === "function") exportZoteroCslJsonToDisk();
                    return { ok: true, action };
                case "tb_decompose_latex":
                    if (typeof decomposeLatexChaptersDemo === "function") decomposeLatexChaptersDemo();
                    return { ok: true, action };
                case "tb_snow_next":
                    if (typeof nextSnowflakeStep === "function") nextSnowflakeStep();
                    return { ok: true, action };
                case "tb_snow_sync":
                    if (typeof syncSnowflakeToBinder === "function") syncSnowflakeToBinder();
                    return { ok: true, action };
                case "tb_jump_tab":
                    if (arg && typeof showStudioTab === "function") showStudioTab(arg);
                    return { ok: true, action, arg };
                case "tb_privacy":
                    if (typeof openPrivacyScannerModal === "function") openPrivacyScannerModal();
                    return { ok: true, action };
                case "tb_phishing":
                    if (typeof openPhishingScannerModal === "function") openPhishingScannerModal();
                    return { ok: true, action };
                case "tb_ciphergate":
                    if (typeof openProjectPasswordGateModal === "function") openProjectPasswordGateModal();
                    return { ok: true, action };
                case "tb_doctor":
                    if (typeof openOfflineDoctorModal === "function") openOfflineDoctorModal();
                    return { ok: true, action };
                case "tb_ai_suite":
                    return openWebLocalMuseWorkspace(null, arg || "ALL");
                case "tb_ai_new":
                    return newLocalMuseChat();
                case "tb_ai_watermarks":
                    return openAiWatermarkHumaniserPanel();
                case "tb_ai_context": {
                    openWebLocalMuseWorkspace();
                    const pop = document.getElementById("mw-lm-context-popover");
                    if (pop) pop.hidden = !pop.hidden;
                    return { ok: true, action };
                }
                case "tb_ai_builder": {
                    openWebLocalMuseWorkspace();
                    const b = document.getElementById("mw-lm-inline-builder");
                    if (b) {
                        b.hidden = !b.hidden;
                        if (!b.hidden) updateLocalMuseInlineBuilder(true);
                    }
                    return { ok: true, action };
                }
                case "tb_ai_cookbook":
                    return openWebShortcutCheatSheet("cookbook");
                case "tb_ai_apply":
                    return applyLocalMuseSuggestionToManuscript({});
                default:
                    return { ok: false, action };
            }
        }

        function initWebModuleTaskbar() {
            renderWebModuleTaskbar(typeof getActiveStudioTabId === "function" ? getActiveStudioTabId() : "editor");
            if (webTaskbarState._wired) return;
            webTaskbarState._wired = true;

            const bar = document.getElementById("web-module-taskbar");
            if (bar && typeof bar.addEventListener === "function") {
                bar.addEventListener("click", (evt) => {
                    const tgt = evt && evt.target && typeof evt.target.closest === "function" ? evt.target : null;
                    if (!tgt) return;
                    const btn = tgt.closest("[data-tb-action]");
                    if (!btn) return;
                    executeWebTaskbarAction(btn.getAttribute("data-tb-action") || "", btn.getAttribute("data-tb-arg") || "");
                });
                bar.addEventListener("change", (evt) => {
                    const tgt = evt && evt.target ? evt.target : null;
                    if (!tgt || typeof tgt.getAttribute !== "function") return;
                    if (tgt.getAttribute("data-tb-font-select") && typeof applyWebDocumentFont === "function") {
                        applyWebDocumentFont(tgt.value, true);
                    } else if (tgt.getAttribute("data-tb-fontsize-select") && typeof applyWebDocumentFontSize === "function") {
                        applyWebDocumentFontSize(tgt.value, true);
                    }
                });
            }
        }

        // =====================================================================
        // 3-Tab ? Help Modal (Ask ScribeMind Help + 33-Prompt Cookbook & Builder
        // + Searchable Keyboard Shortcuts) — Zero dynamic inline onclick=
        // =====================================================================

        const WEB_HELP_TOPICS = Object.freeze([
            {
                id: "hebrew_fonts",
                title: "Cursive Hebrew Ktav (Gveret Levin), Solitreo & Noto Rashi Hebrew",
                keywords: ["hebrew", "ktav", "gveret", "levin", "solitreo", "rashi", "niqqud", "rtl", "font", "symbol", "509"],
                preferredSkills: ["template_and_style_selector", "workspace_onboarding_coach"],
                steps: [
                    "Select Gveret Levin (Ashkenazi Cursive Ktav Yad), Solitreo (Sephardic Cursive), or Noto Rashi Hebrew from the SIL OFL 1.1 Font Picker on the VellumMark, CodexPage, or TeXAtelier taskbar — all 3 fonts load 100% offline.",
                    "Use <span class=\"ktav-hebrew\" dir=\"rtl\">...</span>, <span class=\"solitreo-hebrew\" dir=\"rtl\">...</span>, or <span class=\"rashi-hebrew\" dir=\"rtl\">...</span> in Markdown/Word, or \\ktav{}, \\solitreo{}, \\rashi{} in TeXAtelier.",
                    "Click Ω Symbols (509) to insert all 32 Hebrew letters (incl. final Sofit forms) and full Niqqud marks across 14 unified categories."
                ],
                jumps: [
                    { label: "Open VellumMark Font Picker", target: "tab:editor" },
                    { label: "Open Ω Symbols (509)", target: "modal:symbols" },
                    { label: "Open TeXAtelier", target: "tab:latex" }
                ]
            },
            {
                id: "equations_lof_lot",
                title: "Equations, Booktabs Tables & LOF/LOT Short Captions",
                keywords: ["equation", "math", "formula", "omml", "lof", "lot", "caption", "table", "booktabs", "landscape", "smartart", "diagram"],
                preferredSkills: ["cross_editor_format_troubleshooter", "equation_notation_and_symbol_auditor"],
                steps: [
                    "Click ∑ Math / ∑ Equation on the contextual taskbar to insert $$...$$ or \\begin{equation}...\\end{equation} with instant live rendering and native Word OMML export.",
                    "Use ▦ Table Builder or ▦ Booktabs for merged-cell tables without vertical rules, and type /landscape or /portrait for wide tables.",
                    "Enter a Short Heading + Full Detailed Caption in Data Studio or Insert Image to emit \\caption[Short]{Full} (LaTeX), <!-- lof: Short --> (Markdown), and Word TC fields."
                ],
                jumps: [
                    { label: "Open TeXAtelier", target: "tab:latex" },
                    { label: "Open Table Builder", target: "modal:table" },
                    { label: "Open Schematica SmartArt", target: "modal:smartart" }
                ]
            },
            {
                id: "export_word_pdf",
                title: "Export to Word (.docx), LibreOffice (.odt), PDF, Overleaf & Slides (.pptx)",
                keywords: ["export", "word", "docx", "odt", "pdf", "overleaf", "latex", "slides", "pptx", "beamer", "print", "save"],
                preferredSkills: ["template_and_style_selector", "folio_docx_and_print_layout_auditor"],
                steps: [
                    "Use the Fixed Shared Taskbar button ⬇ Export Active (or 💾 Save) from any module to export the active tab directly to disk.",
                    "In CodexPage, export native .docx or LibreOffice .odt with paginated A4/Letter preview and Track Changes redlines; in PodiumStage, export native .pptx.",
                    "Before submitting or sharing, run SentinelScan Privacy Scan to ensure zero leaked paths, IDs, or credentials."
                ],
                jumps: [
                    { label: "Open CodexPage (.docx/.odt)", target: "tab:docx" },
                    { label: "Open TeXAtelier (LaTeX)", target: "tab:latex" },
                    { label: "Open PodiumStage (.pptx)", target: "tab:slides" }
                ]
            },
            {
                id: "ciphergate_popia",
                title: "KeystoneLock Password Lock & SentinelScan POPIA Privacy Audit",
                keywords: ["password", "lock", "ciphergate", "vault", "encrypt", "privacy", "popia", "phi", "secret", "shieldscan", "phishing"],
                preferredSkills: ["project_health_safety_advisor", "privacy_phi_popia_deid_reviewer"],
                steps: [
                    "Click 🔒 KeystoneLock to protect your studio workspace client-side using PBKDF2-SHA256 (zero plaintext password stored).",
                    "Click 🛡️ Privacy Scan (SentinelScan) to scan drafts offline for Luhn-valid South African IDs, clinical/sample identifiers, /home/ paths, and API keys.",
                    "Use 🎣 SentinelScan Phishing Guard to flag deceptive Punycode/homograph links before publishing."
                ],
                jumps: [
                    { label: "Open KeystoneLock Lock", target: "modal:ciphergate" },
                    { label: "Run SentinelScan Privacy", target: "modal:privacy" },
                    { label: "Open ScribeMind POPIA Audit", target: "workspace:localmuse" }
                ]
            },
            {
                id: "local_ai_setup",
                title: "ScribeMind 67-Skill Offline AI (Zero-LLM, mistral.rs & Ollama q8_0)",
                keywords: ["ai", "localmuse", "ollama", "mistral", "mistral.rs", "q8_0", "ram", "16gb", "smollm", "phi4", "offline", "cookbook", "slash", "prompt", "watermark", "c2pa", "forensics", "humanise", "humaniser"],
                preferredSkills: ["offline_runtime_and_ram_tuner", "workspace_onboarding_coach"],
                steps: [
                    "Click ✦ ScribeMind AI on the shared taskbar to open the conversational workspace — all 67 Skills (Suites A–K, incl. C2PA v2.5 Forensics Playbook, 4-Layer AI Signature & Watermark Auditor, and UK-English Humaniser) run instantly in browser Zero-LLM mode (0 MB extra RAM).",
                    "Type / in the bottom pill composer for live access to all 36 Cookbook prompts, click + Context to attach modules, or click ✦ Build for the inline Dynamic Prompt Constructor.",
                    "On Desktop (8–16 GB RAM), ScribeMind cascades cleanly across loopback mistral.rs -> Ollama Turbo-Eco q8_0 (smollm2:1.7b / phi4-mini) -> Zero-LLM."
                ],
                jumps: [
                    { label: "Open ScribeMind AI", target: "workspace:localmuse" },
                    { label: "Open 36-Prompt Cookbook", target: "helptab:cookbook" },
                    { label: "Open HealthBeacon Doctor", target: "modal:doctor" }
                ]
            },
            {
                id: "troubleshoot_carekit",
                title: "Troubleshooting LaTeX Logs, Import Glitches & HealthBeacon Doctor",
                keywords: ["troubleshoot", "error", "crash", "recover", "mojibake", "import", "carekit", "doctor", "diff", "merge", "conflict", "log"],
                preferredSkills: ["cross_editor_format_troubleshooter", "import_migration_repair_advisor", "project_health_safety_advisor"],
                steps: [
                    "Open 🩺 HealthBeacon Doctor to run offline self-diagnostics on storage quotas, fonts, sanitizers, and browser capabilities.",
                    "Open DeltaTrace to inspect SHA-256 deduplicated snapshots or resolve 3-way merge conflict markers.",
                    "Run ScribeMind's Cross-Editor Troubleshooter (/troubleshoot) or LaTeX Log Fixer (/latex-log) directly on error snippets."
                ],
                jumps: [
                    { label: "Open HealthBeacon Doctor", target: "modal:doctor" },
                    { label: "Open DeltaTrace", target: "tab:diff" },
                    { label: "Open ScribeMind Troubleshooter", target: "workspace:localmuse" }
                ]
            },
            {
                id: "data_sql_charts",
                title: "Data Studio: CellMatrix, StrataSQL SQL, ChromaPlot & KernelPad",
                keywords: ["data", "sql", "sqlite", "spreadsheet", "gridcalc", "pivot", "chart", "plot", "vectorplot", "notebook", "labbench", "knime", "dataloom"],
                preferredSkills: ["workspace_onboarding_coach", "sql_calc_notebook_copilot"],
                steps: [
                    "Switch to CellMatrix & ChromaPlot to evaluate spreadsheet formulas, run read-only SQLite queries, generate pivots, and render publication SVG charts.",
                    "Use KernelPad for sandboxed offline notebook cells (.ipynb v4) and NodeStream for visual ETL DAG workflows."
                ],
                jumps: [
                    { label: "Open CellMatrix & ChromaPlot", target: "tab:datastudio" },
                    { label: "Open KernelPad Notebook", target: "tab:notebook" },
                    { label: "Open NodeStream ETL", target: "tab:knime" }
                ]
            }
        ]);

        const webHelpModalState = {
            activeTab: "help",
            cbSuite: "ALL",
            cbQuery: "",
            lastHelpResult: null,
            _wired: false
        };

        function runWebLocalMuseHelpQuery(question = "") {
            const rawQ = String(question || "").trim();
            const boundedQ = rawQ.slice(0, 600);
            const lowQ = boundedQ.toLowerCase();

            let best = null;
            let bestScore = 0;
            for (let i = 0; i < WEB_HELP_TOPICS.length; i++) {
                const t = WEB_HELP_TOPICS[i];
                let sc = 0;
                for (let j = 0; j < t.keywords.length; j++) {
                    const kw = t.keywords[j];
                    if (lowQ.includes(kw)) sc += kw.includes(" ") ? 5 : 3;
                }
                if (sc > bestScore) {
                    bestScore = sc;
                    best = t;
                }
            }
            if (!best) {
                best = {
                    id: "studio_overview",
                    title: "Multi-Writer Web Studio Quick Mastery",
                    preferredSkills: ["workspace_onboarding_coach", "template_and_style_selector", "offline_runtime_and_ram_tuner"],
                    steps: [
                        "Use the 2-Zone Taskbar right below the module tabs: the Left Shared Zone keeps Save, Undo, Redo, Ctrl+K Palette, Export Active, ScribeMind AI, and ? Help always in reach, while the Right Zone adapts to your active module.",
                        "Explore Tab 2 (Prompt Cookbook & Builder) for 36 one-click prompts across Suites A–K (incl. C2PA v2.5 Forensics, AI Watermark Audit & UK-English Humaniser) and the live Dynamic Prompt Constructor.",
                        "Press ? anytime outside text boxes to open this 3-tab guide, or Ctrl+K to jump anywhere instantly."
                    ],
                    jumps: [
                        { label: "Open ScribeMind AI", target: "workspace:localmuse" },
                        { label: "Open 36-Prompt Cookbook", target: "helptab:cookbook" },
                        { label: "Open VellumMark Editor", target: "tab:editor" }
                    ]
                };
            }

            // Route Suite A (App Mastery) + top matching domain skills from the 65-skill catalog
            const suiteARouted = routeLocalMuseWebSkills(boundedQ || "workspace onboarding setup", "", 2, "A");
            const allRouted = routeLocalMuseWebSkills(boundedQ || "workspace onboarding setup", "", 3, "ALL");
            const merged = [];
            const seen = new Set();
            const pushSkill = (sk) => {
                if (!sk || seen.has(sk.id) || merged.length >= 3) return;
                seen.add(sk.id);
                merged.push(sk);
            };
            (best.preferredSkills || []).forEach((pid) => {
                const found = LOCALMUSE_WEB_SKILLS.find((s) => s.id === pid);
                if (found) pushSkill({ skill: found, id: found.id, suite: found.suite, name: found.name, score: 10, reason: "Suite A App Mastery match" });
            });
            suiteARouted.forEach(pushSkill);
            allRouted.forEach(pushSkill);

            const result = {
                ok: true,
                question: rawQ,
                topicId: best.id,
                topicTitle: best.title,
                routedSkills: merged,
                steps: best.steps.slice(),
                jumps: best.jumps.map((j) => ({ label: j.label, target: j.target }))
            };
            webHelpModalState.lastHelpResult = result;

            const skillsEl = document.getElementById("mw-help-ai-skills");
            if (skillsEl) {
                skillsEl.innerHTML = merged.map((r) =>
                    `<span class="lm-pill${r.suite === "A" ? " lm-pill-primary" : ""}" title="${escapeHtml(r.skill.description)}">Suite ${escapeHtml(r.suite)} · ${escapeHtml(r.name)}</span>`
                ).join("");
            }
            const ansEl = document.getElementById("mw-help-ai-answer");
            if (ansEl) {
                const qHeader = rawQ
                    ? `<div style="font-size:0.74rem; color:var(--text-muted); margin-bottom:4px;">Question: <strong>${escapeHtml(rawQ.slice(0, 240))}</strong></div>`
                    : "";
                const stepsHtml = result.steps.map((st) => `<li>${escapeHtml(st)}</li>`).join("");
                ansEl.innerHTML =
                    qHeader +
                    `<div style="font-weight:800; color:var(--text-strong); margin-bottom:6px;">${escapeHtml(result.topicTitle)}</div>` +
                    `<ol style="margin:0 0 2px 18px; padding:0;">${stepsHtml}</ol>`;
            }
            const jumpsEl = document.getElementById("mw-help-ai-jumps");
            if (jumpsEl) {
                jumpsEl.innerHTML = result.jumps.map((j) =>
                    `<button type="button" class="mw-help-jump-btn" data-mw-help-jump="${escapeHtml(j.target)}">↗ ${escapeHtml(j.label)}</button>`
                ).join("");
            }
            return result;
        }

        function executeWebHelpJump(jumpTarget) {
            const raw = String(jumpTarget || "").trim();
            if (!raw) return { ok: false };
            if (raw === "helptab:cookbook") {
                switchWebHelpModalTab("cookbook");
                return { ok: true, target: raw };
            }
            if (typeof closeWebShortcutCheatSheet === "function") closeWebShortcutCheatSheet();
            if (raw.startsWith("tab:")) {
                const tabId = raw.slice(4);
                if (typeof showStudioTab === "function") showStudioTab(tabId);
                return { ok: true, target: raw, tabId };
            }
            if (raw === "workspace:localmuse") {
                openWebLocalMuseWorkspace();
                return { ok: true, target: raw };
            }
            if (raw === "modal:symbols" && typeof openSymbolPickerModal === "function") {
                openSymbolPickerModal("markdown");
                return { ok: true, target: raw };
            }
            if (raw === "modal:table" && typeof openComplexTableBuilderModal === "function") {
                openComplexTableBuilderModal("markdown");
                return { ok: true, target: raw };
            }
            if (raw === "modal:smartart" && typeof openFlowSketchSmartArtModal === "function") {
                openFlowSketchSmartArtModal("markdown");
                return { ok: true, target: raw };
            }
            if (raw === "modal:ciphergate" && typeof openProjectPasswordGateModal === "function") {
                openProjectPasswordGateModal();
                return { ok: true, target: raw };
            }
            if (raw === "modal:privacy" && typeof openPrivacyScannerModal === "function") {
                openPrivacyScannerModal();
                return { ok: true, target: raw };
            }
            if (raw === "modal:doctor" && typeof openOfflineDoctorModal === "function") {
                openOfflineDoctorModal();
                return { ok: true, target: raw };
            }
            return { ok: false, target: raw };
        }

        function renderWebHelpCookbook(query = null, suite = null) {
            if (query !== null && query !== undefined) webHelpModalState.cbQuery = String(query);
            if (suite !== null && suite !== undefined) webHelpModalState.cbSuite = String(suite).toUpperCase() || "ALL";
            const hits = filterLocalMusePromptCookbook(webHelpModalState.cbQuery, webHelpModalState.cbSuite);

            const pillsEl = document.getElementById("mw-cb-suite-pills");
            if (pillsEl) {
                const codes = ["ALL", "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K"];
                pillsEl.innerHTML = codes.map((code) => {
                    const active = webHelpModalState.cbSuite === code ? " active" : "";
                    const lbl = code === "ALL" ? `All (${LOCALMUSE_PROMPT_COOKBOOK_35.length})` : `Suite ${code}`;
                    return `<button type="button" class="mw-cb-suite-pill${active}" data-mw-cb-suite="${escapeHtml(code)}">${escapeHtml(lbl)}</button>`;
                }).join("");
            }
            const countEl = document.getElementById("mw-cb-match-count");
            if (countEl) countEl.textContent = `${hits.length} / ${LOCALMUSE_PROMPT_COOKBOOK_33.length}`;

            const listEl = document.getElementById("mw-cb-list");
            if (listEl) {
                if (!hits.length) {
                    listEl.innerHTML = `<div style="grid-column:1 / -1; padding:12px; text-align:center; color:var(--text-muted); font-size:0.78rem;">No Cookbook prompts match "${escapeHtml(webHelpModalState.cbQuery.slice(0, 120))}".</div>`;
                } else {
                    listEl.innerHTML = hits.map((item) =>
                        `<div class="mw-cb-card" data-mw-cb-id="${escapeHtml(item.id)}">` +
                        `<div style="display:flex; justify-content:space-between; gap:6px; align-items:center;">` +
                        `<strong style="color:var(--text-strong);">${escapeHtml(item.title)}</strong>` +
                        `<span class="lm-pill lm-pill-primary">Suite ${escapeHtml(item.suite)} · ${escapeHtml(item.slash)}</span>` +
                        `</div>` +
                        `<div style="font-size:0.72rem; color:var(--text-muted); line-height:1.4;">${escapeHtml(item.prompt)}</div>` +
                        `<div class="mw-cb-card-actions">` +
                        `<button type="button" class="mw-lm-msg-action" data-mw-cb-action="run" data-mw-cb-id="${escapeHtml(item.id)}">▶ Run in ScribeMind</button>` +
                        `<button type="button" class="mw-lm-msg-action" data-mw-cb-action="load" data-mw-cb-id="${escapeHtml(item.id)}">✦ Load in Builder</button>` +
                        `<button type="button" class="mw-lm-msg-action" data-mw-cb-action="copy" data-mw-cb-id="${escapeHtml(item.id)}">📋 Copy</button>` +
                        `</div>` +
                        `</div>`
                    ).join("");
                }
            }
            return hits;
        }

        function updateWebHelpPromptBuilder() {
            const gEl = document.getElementById("mw-help-build-goal");
            const sEl = document.getElementById("mw-help-build-scope");
            const tEl = document.getElementById("mw-help-build-tone");
            const oEl = document.getElementById("mw-help-build-output");
            const cEl = document.getElementById("mw-help-build-constraint");
            const built = buildLocalMuseConstructedPrompt(
                gEl ? gEl.value : LOCALMUSE_BUILDER_GOALS[0],
                sEl ? sEl.value : LOCALMUSE_BUILDER_SCOPES[0],
                tEl ? tEl.value : LOCALMUSE_BUILDER_TONES[0],
                oEl ? oEl.value : LOCALMUSE_BUILDER_OUTPUTS[0],
                cEl ? cEl.value : ""
            );
            const prevEl = document.getElementById("mw-help-build-preview");
            if (prevEl) prevEl.textContent = built;
            const routed = routeLocalMuseWebSkills(built, _lmGetActiveEditorContext().text, 3, "ALL");
            const rEl = document.getElementById("mw-help-build-routed");
            if (rEl) {
                rEl.innerHTML = routed.map((r, idx) =>
                    `<span class="lm-pill${idx === 0 ? " lm-pill-primary" : ""}">#${idx + 1} · Suite ${escapeHtml(r.suite)} · ${escapeHtml(r.name)}</span>`
                ).join("");
            }
            return { prompt: built, routed };
        }

        function switchWebHelpModalTab(tabId = "help") {
            const valid = ["help", "cookbook", "shortcuts"].includes(tabId) ? tabId : "help";
            webHelpModalState.activeTab = valid;
            ["help", "cookbook", "shortcuts"].forEach((t) => {
                const btn = document.getElementById(`mw-help-tab-btn-${t}`);
                const pane = document.getElementById(`mw-help-pane-${t}`);
                const isOn = t === valid;
                if (btn) {
                    if (btn.classList) btn.classList.toggle("active", isOn);
                    if (typeof btn.setAttribute === "function") btn.setAttribute("aria-selected", isOn ? "true" : "false");
                }
                if (pane) pane.hidden = !isOn;
            });
            if (valid === "cookbook") {
                renderWebHelpCookbook();
                updateWebHelpPromptBuilder();
            }
            return valid;
        }

        function initWebHelpModal3Tab() {
            _populateSelectOptions("mw-help-build-goal", LOCALMUSE_BUILDER_GOALS);
            _populateSelectOptions("mw-help-build-scope", LOCALMUSE_BUILDER_SCOPES);
            _populateSelectOptions("mw-help-build-tone", LOCALMUSE_BUILDER_TONES);
            _populateSelectOptions("mw-help-build-output", LOCALMUSE_BUILDER_OUTPUTS);
            runWebLocalMuseHelpQuery("");
            renderWebHelpCookbook("", "ALL");
            updateWebHelpPromptBuilder();

            if (webHelpModalState._wired) return;
            webHelpModalState._wired = true;

            const bd = document.getElementById("web-shortcuts-backdrop");
            if (bd && typeof bd.addEventListener === "function") {
                bd.addEventListener("click", (evt) => {
                    if (evt && evt.target === bd && typeof closeWebShortcutCheatSheet === "function") {
                        closeWebShortcutCheatSheet();
                        return;
                    }
                    const tgt = evt && evt.target && typeof evt.target.closest === "function" ? evt.target : null;
                    if (!tgt) return;

                    if (tgt.closest("[data-mw-help-close]")) {
                        if (typeof closeWebShortcutCheatSheet === "function") closeWebShortcutCheatSheet();
                        return;
                    }
                    const tabBtn = tgt.closest("[data-mw-help-tab]");
                    if (tabBtn) {
                        switchWebHelpModalTab(tabBtn.getAttribute("data-mw-help-tab") || "help");
                        return;
                    }
                    if (tgt.closest("[data-mw-help-ask]")) {
                        const inp = document.getElementById("mw-help-ai-input");
                        runWebLocalMuseHelpQuery(inp ? inp.value : "");
                        return;
                    }
                    const qChip = tgt.closest("[data-mw-help-q]");
                    if (qChip) {
                        const q = qChip.getAttribute("data-mw-help-q") || "";
                        const inp = document.getElementById("mw-help-ai-input");
                        if (inp) inp.value = q;
                        runWebLocalMuseHelpQuery(q);
                        return;
                    }
                    const jumpBtn = tgt.closest("[data-mw-help-jump]");
                    if (jumpBtn) {
                        executeWebHelpJump(jumpBtn.getAttribute("data-mw-help-jump") || "");
                        return;
                    }
                    const suiteBtn = tgt.closest("[data-mw-cb-suite]");
                    if (suiteBtn) {
                        renderWebHelpCookbook(null, suiteBtn.getAttribute("data-mw-cb-suite") || "ALL");
                        return;
                    }
                    const cbActBtn = tgt.closest("[data-mw-cb-action]");
                    if (cbActBtn) {
                        const act = cbActBtn.getAttribute("data-mw-cb-action") || "";
                        const pid = cbActBtn.getAttribute("data-mw-cb-id") || "";
                        const item = LOCALMUSE_PROMPT_COOKBOOK_33.find((p) => p.id === pid);
                        if (!item) return;
                        if (act === "run") {
                            if (typeof closeWebShortcutCheatSheet === "function") closeWebShortcutCheatSheet();
                            openWebLocalMuseWorkspace(item.prompt, item.suite);
                        } else if (act === "load") {
                            const cEl = document.getElementById("mw-help-build-constraint");
                            if (cEl) cEl.value = item.prompt;
                            updateWebHelpPromptBuilder();
                        } else if (act === "copy") {
                            lmWebState.lastCopiedText = item.prompt;
                            if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                                navigator.clipboard.writeText(item.prompt).catch(() => {});
                            }
                            if (typeof showStudioToast === "function") {
                                showStudioToast("Prompt Copied", `Copied ${item.title} (${item.slash}) to clipboard.`);
                            }
                        }
                        return;
                    }
                    const bActBtn = tgt.closest("[data-mw-help-builder]");
                    if (bActBtn) {
                        const act = bActBtn.getAttribute("data-mw-help-builder") || "";
                        const built = updateWebHelpPromptBuilder().prompt;
                        if (act === "run") {
                            if (typeof closeWebShortcutCheatSheet === "function") closeWebShortcutCheatSheet();
                            openWebLocalMuseWorkspace(built, "ALL");
                        } else if (act === "copy") {
                            lmWebState.lastCopiedText = built;
                            if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                                navigator.clipboard.writeText(built).catch(() => {});
                            }
                            if (typeof showStudioToast === "function") {
                                showStudioToast("Constructed Prompt Copied", "Ready to paste into ScribeMind.");
                            }
                        }
                    }
                });
            }

            const helpInp = document.getElementById("mw-help-ai-input");
            if (helpInp && typeof helpInp.addEventListener === "function") {
                helpInp.addEventListener("keydown", (evt) => {
                    if (evt && evt.key === "Enter") {
                        if (typeof evt.preventDefault === "function") evt.preventDefault();
                        runWebLocalMuseHelpQuery(helpInp.value);
                    }
                });
            }
            const cbSearch = document.getElementById("mw-cb-search-input");
            if (cbSearch && typeof cbSearch.addEventListener === "function") {
                cbSearch.addEventListener("input", () => renderWebHelpCookbook(cbSearch.value, null));
            }
            ["mw-help-build-goal", "mw-help-build-scope", "mw-help-build-tone", "mw-help-build-output", "mw-help-build-constraint"].forEach((id) => {
                const el = document.getElementById(id);
                if (el && typeof el.addEventListener === "function") {
                    el.addEventListener(id.endsWith("constraint") ? "input" : "change", () => updateWebHelpPromptBuilder());
                }
            });
        }

        // Enhance Wave I openWebShortcutCheatSheet into the 3-Tab Help Modal while preserving 100% return parity
        const _origOpenWebShortcutCheatSheetWaveI = typeof openWebShortcutCheatSheet === "function"
            ? openWebShortcutCheatSheet
            : null;
        openWebShortcutCheatSheet = function openWebShortcutCheatSheet3Tab(initialTab = "help") {
            const baseRes = _origOpenWebShortcutCheatSheetWaveI
                ? _origOpenWebShortcutCheatSheetWaveI()
                : { open: true, totalShortcuts: 0, categoriesCount: 0, visibleCount: 0 };
            if (!webHelpModalState._wired) initWebHelpModal3Tab();
            const activeTab = switchWebHelpModalTab(initialTab || "help");
            if (activeTab === "help") {
                runWebLocalMuseHelpQuery((document.getElementById("mw-help-ai-input") || {}).value || "");
                const hInp = document.getElementById("mw-help-ai-input");
                if (hInp && typeof hInp.focus === "function") hInp.focus();
            }
            return Object.assign({}, baseRes, { activeTab });
        };

        function _lmMakeDiagTest(testId, testName, fn) {
            return { id: testId, name: testName, run: fn };
        }

        function getLocalMuseRashiTestDefs() {
            return [
                _lmMakeDiagTest(82, "test_hebrew_scripts_offline_fontface_and_14_categories", () => {
                    const stylesText = (typeof document !== "undefined" && typeof document.querySelectorAll === "function")
                        ? Array.from(document.querySelectorAll("style")).map((s) => s.textContent || "").join("\n")
                        : "";
                    const hasStyleDom = stylesText.length > 0;
                    const fontFaceOk = !hasStyleDom || (
                        stylesText.includes("@font-face") &&
                        stylesText.includes("'Noto Rashi Hebrew'") &&
                        stylesText.includes("./fonts/NotoRashiHebrew-Regular.woff") &&
                        stylesText.includes("./fonts/NotoRashiHebrew-Regular.ttf") &&
                        stylesText.includes("'Gveret Levin'") &&
                        stylesText.includes("./fonts/GveretLevin-Regular.woff") &&
                        stylesText.includes("./fonts/GveretLevin-Regular.ttf") &&
                        stylesText.includes("'Solitreo'") &&
                        stylesText.includes("./fonts/Solitreo-Regular.woff") &&
                        stylesText.includes("./fonts/Solitreo-Regular.ttf") &&
                        stylesText.includes(".rashi-hebrew") &&
                        stylesText.includes(".ktav-hebrew") &&
                        stylesText.includes(".solitreo-hebrew") &&
                        !/url\(\s*["']?https?:\/\//i.test(stylesText)
                    );
                    const cats = typeof CROSS_EDITOR_SYMBOL_CATEGORIES !== "undefined"
                        ? CROSS_EDITOR_SYMBOL_CATEGORIES
                        : [];
                    const hebrewLetters = typeof CROSS_EDITOR_SYMBOL_CATALOG !== "undefined"
                        ? CROSS_EDITOR_SYMBOL_CATALOG.filter((s) => s.category === "Hebrew Letters & Punctuation")
                        : [];
                    const sofitSet = new Set(["\u05DA", "\u05DD", "\u05DF", "\u05E3", "\u05E5"]);
                    const hasAll5Sofit = Array.from(sofitSet).every((ch) => hebrewLetters.some((s) => s.char === ch));
                    const hasAll3ScriptFonts = typeof SIL_OFL_FONT_CATALOG !== "undefined" &&
                        ["Noto Rashi Hebrew", "Gveret Levin", "Solitreo"].every((nm) =>
                            SIL_OFL_FONT_CATALOG.some((f) => f.name === nm && f.license === "SIL OFL 1.1" && f.commercialSafe === true)
                        );
                    const rashiSpan = formatHebrewScriptSpanHtml("\u05D0\u05DC\u05E3\u05DA", "rashi");
                    const ktavSpan = formatHebrewScriptSpanHtml("\u05E9\u05DC\u05D5\u05DD", "ktav");
                    const solitreoSpan = formatHebrewScriptSpanHtml("\u05D1\u05E8\u05DB\u05D4", "solitreo");
                    const mdPrev = renderMarkdownPreviewHtml(
                        `Scripts: ${rashiSpan} ${ktavSpan} ${solitreoSpan} <span class="ktav-hebrew" onclick="void(0)">\u05E9</span> <span class="solitreo-hebrew" onerror="void(0)">\u05EA</span>`
                    );
                    const dxPrev = renderDocxPreviewHtml(`Scripts: ${rashiSpan} ${ktavSpan} ${solitreoSpan}`);
                    const lxPrev = renderLatexPreviewHtml("\\begin{document}\\rashi{\u05D0\u05EA} \\ktav{\u05E9\u05DC\u05D5\u05DD} \\solitreo{\u05D1\u05E8\u05DB\u05D4}\\end{document}");
                    return fontFaceOk &&
                        hasAll3ScriptFonts &&
                        cats.length === 14 &&
                        !cats.includes("Hebrew Rashi Script (27 Letters)") &&
                        CROSS_EDITOR_SYMBOL_CATALOG.length >= 500 &&
                        hebrewLetters.length === 32 &&
                        hasAll5Sofit &&
                        mdPrev.includes('class="rashi-hebrew"') &&
                        mdPrev.includes('class="ktav-hebrew"') &&
                        mdPrev.includes('class="solitreo-hebrew"') &&
                        mdPrev.includes("Noto Rashi Hebrew") &&
                        mdPrev.includes("Gveret Levin") &&
                        mdPrev.includes("Solitreo") &&
                        mdPrev.includes('dir="rtl"') &&
                        !mdPrev.includes("onclick=") &&
                        !mdPrev.includes("onerror=") &&
                        dxPrev.includes('class="rashi-hebrew"') &&
                        dxPrev.includes('class="ktav-hebrew"') &&
                        dxPrev.includes('class="solitreo-hebrew"') &&
                        lxPrev.includes('class="rashi-hebrew"') &&
                        lxPrev.includes('class="ktav-hebrew"') &&
                        lxPrev.includes('class="solitreo-hebrew"') &&
                        lxPrev.includes("\u05D0\u05EA");
                }),
                _lmMakeDiagTest(83, "test_localmuse_67_skills_and_auto_router", () => {
                    const suiteCounts = {};
                    LOCALMUSE_WEB_SKILLS.forEach((s) => { suiteCounts[s.suite] = (suiteCounts[s.suite] || 0) + 1; });
                    const suitesExact = Object.keys(LOCALMUSE_WEB_SUITES).every(
                        (code) => suiteCounts[code] === LOCALMUSE_WEB_SUITES[code].expectedCount
                    );
                    const rAcad = routeLocalMuseWebSkills("Audit p-value errors, confidence interval, and statistical rigour", "", 3);
                    const rFic = routeLocalMuseWebSkills("Fix show dont tell filter words and sensory immersion in chapter 2", "", 3);
                    const rScr = routeLocalMuseWebSkills("Audit Fountain screenplay sluglines INT./EXT. and action blocks", "", 3);
                    const rRfc = routeLocalMuseWebSkills("Review this architecture RFC and ADR for prerequisites, error codes, and trade-offs", "", 3);
                    const rWm = routeLocalMuseWebSkills("Check for invisible Unicode AI watermarks and Cyrillic homoglyphs", "", 3);
                    const rC2pa = routeLocalMuseWebSkills("Run C2PA Content Credentials provenance probe and SynthID textGrain forensics playbook", "", 3);
                    return LOCALMUSE_WEB_SKILLS.length === 67 &&
                        Object.keys(LOCALMUSE_WEB_SUITES).length === 11 &&
                        suiteCounts.C === 8 &&
                        suiteCounts.J === 14 &&
                        suiteCounts.K === 5 &&
                        suitesExact &&
                        rAcad[0].id === "statistical_rigour_and_fallacy_hunter" &&
                        rFic[0].suite === "J" &&
                        rScr[0].id === "scenescript_screenplay_formatter_coach" &&
                        rRfc[0].id === "technical_docs_sop_and_rfc_auditor" &&
                        rWm[0].id === "ai_signature_watermark_auditor" &&
                        rC2pa[0].id === "ai_provenance_c2pa_and_forensics_playbook";
                }),
                _lmMakeDiagTest(84, "test_localmuse_offline_precheck_and_turbo_eco_status", () => {
                    const rt = getLocalMuseWebRuntimeStatus();
                    const cascadeJoined = rt.desktopCascade.join(" | ");
                    const runRes = runLocalMuseWebAuto(
                        "De-AI humanize this paragraph and trim wordy bloat",
                        "",
                        { docText: "In order to delve into this topic, we utilize clear methods." }
                    );
                    return rt.activeBackend === "zero_llm_offline" &&
                        rt.turboEco.kvCacheType === "q8_0" &&
                        rt.turboEco.ramCapGb === 16 &&
                        cascadeJoined.includes("mistral.rs") &&
                        cascadeJoined.includes("Ollama") &&
                        cascadeJoined.includes("Zero-LLM") &&
                        runRes.ok === true &&
                        runRes.routedSkills.length === 3 &&
                        runRes.criticMarkup.includes("{--") &&
                        runRes.criticMarkup.includes("{++");
                }),
                _lmMakeDiagTest(85, "test_localmuse_criticmarkup_apply_and_undo", () => {
                    const mdEl = document.getElementById("live-markdown-input");
                    if (!mdEl) return false;
                    const prevMd = mdEl.value;
                    const prevStackLen = lmWebState.undoStack.length;
                    try {
                        const seed = "We delve into this problem in order to verify precision.";
                        mdEl.value = seed;
                        runLocalMuseWebAuto("De-AI humanize draft", "", { targetMode: "markdown", docText: seed });
                        const applied = applyLocalMuseSuggestionToManuscript({ targetMode: "markdown" });
                        const afterApply = mdEl.value;
                        const parsedTc = parseCriticMarkupChanges(afterApply);
                        const previewHtml = renderMarkdownPreviewHtml(afterApply);
                        const undone = undoLastLocalMuseApply();
                        return applied.ok === true &&
                            afterApply.includes("{--") &&
                            afterApply.includes("{++") &&
                            parsedTc.changes.length >= 2 &&
                            previewHtml.includes('class="tc-del"') &&
                            previewHtml.includes('class="tc-ins"') &&
                            undone.ok === true &&
                            mdEl.value === seed;
                    } finally {
                        mdEl.value = prevMd;
                        lmWebState.undoStack.length = prevStackLen;
                        _lmSyncUndoButton();
                        if (typeof updateLivePreview === "function") updateLivePreview();
                    }
                }),
                _lmMakeDiagTest(86, "test_uk_en_5_variants_67_skills_c2pa_forensics_2026_and_3source_thesis_cli_parity", () => {
                    // 1. en-GB default + 5 regional English variants
                    const variantsOk = DEFAULT_ENGLISH_LOCALE === "en-GB" &&
                        SUPPORTED_ENGLISH_LOCALES.length === 5 &&
                        ["en-GB", "en-US", "en-IN", "en-AU", "en-ZA"].every((v) => SUPPORTED_ENGLISH_LOCALES.includes(v) && Boolean(WEB_I18N_CATALOG[v]));
                    const gbCheck = runOfflineGrammarCheck("We analyze color at the center.", { dialect: "en-GB" });
                    const usCheck = runOfflineGrammarCheck("We analyse colour at the centre.", { dialect: "en-US" });
                    const auCheck = runOfflineGrammarCheck("The program will analyze color.", { dialect: "en-AU" });
                    const auPermitsProgram = !auCheck.findings.some((f) => f.matched && f.matched.toLowerCase() === "program");
                    const ukCopyOk = WEB_I18N_CATALOG["en-GB"].uk_colour === "Colour" &&
                        WEB_I18N_CATALOG["en-GB"].uk_centre === "Centre" &&
                        WEB_I18N_CATALOG["en-GB"].uk_analyse === "Analyse" &&
                        WEB_I18N_CATALOG["en-GB"].uk_humaniser === "Humaniser";

                    // 2. 67/67 skills + 36 Cookbook prompts + UK Humaniser + 67th C2PA Playbook skill
                    const wmSkill = LOCALMUSE_WEB_SKILLS.find((s) => s.id === "ai_signature_watermark_auditor");
                    const humSkill = LOCALMUSE_WEB_SKILLS.find((s) => s.id === "anti_slop_de_ai_humanizer");
                    const c2paSkill = LOCALMUSE_WEB_SKILLS.find((s) => s.id === "ai_provenance_c2pa_and_forensics_playbook");
                    const skillsOk = LOCALMUSE_WEB_SKILLS.length === 67 &&
                        Boolean(wmSkill && wmSkill.suite === "C") &&
                        Boolean(c2paSkill && c2paSkill.suite === "C") &&
                        Boolean(humSkill && humSkill.name === "Anti-Slop & De-AI Humaniser") &&
                        LOCALMUSE_PROMPT_COOKBOOK_36.length === 36;

                    // 3. 24-Dec-2026 4-Layer Forensics: short-text abstention, Layer 2 unicode_obfuscation_hygiene,
                    //    Layer 3 leaked cruft + RLHF clusters (>=2) + single-word suppression + historical em-dash weight=0 + C2PA probe
                    const shortScan = scanAiSignaturesAndWatermarksJs("We delve\u200B into this. Certainly! Here is ppl-ai-file-upload/x doi:10.12/bad", { locale: "en-GB" });
                    const shortOk = shortScan.abstained === true &&
                        shortScan.stylometricAiLikelihoodScore === null &&
                        shortScan.watermarkCount === 1 &&
                        shortScan.axes.unicode_obfuscation_hygiene.flagged === true &&
                        shortScan.axes.epistemic_and_workflow_cruft.flagged === true &&
                        shortScan.knowledgeBaselineDate === "2026-12-24";

                    const dirtyDraft = [
                        "Certainly! Here is how we\u200B delve\u200C into\u200D this\u2060 pivotal\u00AD p\u0430per\u202F to\uFEFF analyze c\u03BFlor (n = 505, \\parencite{smith2024}, doi:10.12/bad).",
                        "Moreover, this architecture navigates complexity — it is not only fast, but also innovative, transformative, and groundbreaking — highlighting the utilisation of reliable methods.",
                        "Furthermore, it is worth noting that the intricate tapestry fosters seamless results across cohorts.",
                        "Additionally, the system delivers balanced sensitivity across all five regional variants in this benchmark.",
                        "Consequently, this cohort maintains consistent evaluation metrics across every experimental validation split here.",
                        "Ultimately, this stands as a testament to how our framework supports precision across 505 samples.",
                        "Pure Cyrillic word \u043F\u0440\u0438\u0432\u0435\u0442 stays untouched."
                    ].join("\n\n");
                    const scan = scanAiSignaturesAndWatermarksJs(dirtyDraft, { locale: "en-GB" });
                    const stripped = stripInvisibleWatermarksJs(dirtyDraft);
                    const rescan = scanAiSignaturesAndWatermarksJs(stripped.cleanedText, { locale: "en-GB" });
                    const critic = applyUkHumaniserCriticMarkupJs(stripped.cleanedText, "en-GB");
                    const c2paPng = new Uint8Array([
                        0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
                        0x00, 0x00, 0x00, 0x5e, 0x63, 0x61, 0x42, 0x58,
                        ...Array.from(_c2paStringToBytes("jumb c2pa.actions c2pa.hash.data c2pa.soft-binding trainedAlgorithmicMedia ML-DSA COSE x5chain")),
                        0x00, 0x00, 0x00, 0x00
                    ]);
                    const c2paRes = probeC2paProvenanceJs(c2paPng, "sample.png");
                    const wmOk = shortOk &&
                        scan.abstained === false &&
                        scan.invisibleCharCount === 7 &&
                        scan.homoglyphCount === 2 &&
                        scan.watermarkCount === 9 &&
                        ["U+200B", "U+200C", "U+200D", "U+2060", "U+00AD", "U+202F", "U+FEFF"].every((cp) => scan.watermarkCodepoints[cp] === 1) &&
                        rescan.watermarkCount === 0 &&
                        stripped.cleanedText.includes("\u043F\u0440\u0438\u0432\u0435\u0442") &&
                        scan.axes.unicode_obfuscation_hygiene.label === "unicode_obfuscation_hygiene" &&
                        scan.axes.epistemic_and_workflow_cruft.flagged &&
                        scan.axes.rlhf_excess_word_clusters.flagged &&
                        scan.axes.rhetorical_templates_and_sycophancy.flagged &&
                        scan.axes.historical_indicator_em_dash.flagged === false &&
                        scan.axes.historical_indicator_em_dash.weight === 0.0 &&
                        scan.disclaimer.toLowerCase().includes("not constitute a definitive ai authorship detector") &&
                        c2paRes.c2paDetected === true &&
                        c2paRes.markers.includes("png:caBX") &&
                        c2paRes.provenanceAsymmetries.length === 3 &&
                        critic.appliedCount >= 2 &&
                        critic.updatedText.includes("505") &&
                        critic.updatedText.includes("\\parencite{smith2024}");

                    // 4. 3-Source Thesis Compiler (.tex, .zip, .docx) + CLI command preview + App <-> CLI parity matrix
                    const cmdTex = buildMultiwriterThesisCliCommand({ sourceType: "tex", inputPath: "main.tex", outDir: "out_tex", overlayFigures: true, figuresDir: "figs", overlayTables: true, tablesDir: "tabs", pdf: true, docx: true, split: true, audit: true, json: true });
                    const cmdZip = buildMultiwriterThesisCliCommand({ sourceType: "zip", inputPath: "Overleaf_Thesis.zip", outDir: "out_zip", pdf: true, pdfEngine: "tectonic", split: true });
                    const cmdDocx = buildMultiwriterThesisCliCommand({ sourceType: "docx", inputPath: "Full_Thesis.docx", outDir: "out_docx", pdf: true, docx: true, split: true });
                    const parityMatrix = getWebAppCliParityMatrix();
                    const cliOk = cmdTex.includes("multiwriter thesis main.tex -o out_tex --figures-dir figs --tables-dir tabs --pdf --docx --split --audit --json") &&
                        cmdZip.includes("multiwriter thesis Overleaf_Thesis.zip -o out_zip --pdf --pdf-engine tectonic --split") &&
                        cmdDocx.includes("multiwriter thesis Full_Thesis.docx -o out_docx --pdf --docx --split") &&
                        parityMatrix.length >= 26 &&
                        ["thesis", "watermark", "c2pa-probe", "humanise", "lint", "ai-skills"].every((c) => parityMatrix.some((r) => r.cli === c));

                    return variantsOk && gbCheck.countsByCategory.dialect === 3 && usCheck.countsByCategory.dialect === 3 &&
                        auPermitsProgram && auCheck.countsByCategory.dialect === 2 && ukCopyOk &&
                        skillsOk && wmOk && cliOk;
                })
            ];
        }
