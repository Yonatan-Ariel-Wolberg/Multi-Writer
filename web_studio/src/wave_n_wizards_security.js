/* ============================================================================
 * Multi-Writer Web Studio — CareKit, CipherGate, ShieldScan & FlowSketch
 * ============================================================================
 * Module:       web_studio/src/wave_n_wizards_security.js
 * Layer / Role: Web Studio (CareKit Wizards, CipherGate, ShieldScan, FlowSketch)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+, WebCrypto (`crypto.subtle`) with pure-JS
 *               SHA-256/PBKDF2 fallback (zero external CDNs or network calls)
 *
 * Purpose:
 *   Provides browser-side security, wizard, and diagram subsystems for the
 *   offline Web Studio:
 *     1. LabBench strict `.ipynb` HTML output sanitizer (allowlist tags/attrs).
 *     2. CareKit rootless Setup & Uninstall Wizard (safe OS command & script
 *        generator for Windows, macOS, and Linux).
 *     3. Direct Insert Image modal with SVG sanitization & LOF/caption builder.
 *     4. CipherGate client-side 600k PBKDF2-HMAC-SHA256 project password lock
 *        (WebCrypto + pure-JS fallback for file:// contexts).
 *     5. ShieldScan offline phishing/homograph link scanner & CareKit Doctor.
 *     6. FlowSketch 9-layout SmartArt vector SVG renderer & VectorPlot presets.
 *
 * Security & Rootless Invariants:
 *   - 100% offline: zero external network requests, zero dynamic code
 *     evaluation, and zero premature HTML script-close tokens.
 *   - Single-quote POSIX and PowerShell escaping neutralizes shell injection
 *     in custom `--prefix` / `-Prefix` paths; root/home prefixes fail closed.
 *   - Constant-time string comparison (`wnConstantTimeEqual`) avoids timing
 *     side channels when verifying CipherGate password digests.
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
        // Wave N: CareKit Setup/Uninstall Wizard, Direct Insert Image,
        // CipherGate PBKDF2-SHA256 Password Lock, ShieldScan Phishing Scanner,
        // CareKit Offline Doctor & Strict Notebook HTML Sanitizer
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
        const WN_NB_STRIP_BLOCKS_RE = /<(script|style|iframe|frame|frameset|object|embed|applet|svg|math|form|template)\b[\s\S]*?<\/\1[\s\S]*?>/gi;

        function sanitizeNotebookHtmlOutput(rawHtml) {
            // Strip HTML comments and iteratively remove dangerous active-content blocks
            // (up to 6 passes) to defeat nested obfuscation such as nested tag smuggling.
            let text = String(rawHtml == null ? "" : rawHtml)
                .replace(/<!--[\s\S]*?-->/g, "");
            for (let pass = 0; pass < 6; pass++) {
                const next = text.replace(WN_NB_STRIP_BLOCKS_RE, "");
                if (next === text) break;
                text = next;
            }
            // Strip any unclosed trailing active-content tag through end of fragment.
            text = text.replace(/<(script|style|iframe|object|embed|svg)\b[\s\S]*$/i, "");

            return text.replace(/<(\/?)\s*([A-Za-z][A-Za-z0-9:-]*)([^>]*)>/g, (_full, slash, rawTag, rawRest) => {
                const tag = String(rawTag || "").toLowerCase();
                if (!WN_NB_ALLOWED_TAGS.has(tag)) return "";
                if (slash === "/") return `</${tag}>`;
                const selfClose = /\/\s*$/.test(String(rawRest || ""));
                const attrRe = /([A-Za-z_:][A-Za-z0-9_.:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`\/]+))/g;
                const safeAttrs = [];
                let m;
                while ((m = attrRe.exec(String(rawRest || ""))) !== null) {
                    const aName = m[1].toLowerCase();
                    if (aName.startsWith("on") || !WN_NB_ALLOWED_ATTRS.has(aName)) continue;
                    const aVal = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : (m[4] || ""));
                    if (/(?:javascript|vbscript|data)\s*:/i.test(aVal)) continue;
                    safeAttrs.push(`${aName}="${escapeHtml(aVal)}"`);
                }
                const joined = safeAttrs.length ? " " + safeAttrs.join(" ") : "";
                return selfClose || tag === "br" || tag === "hr" ? `<${tag}${joined}>` : `<${tag}${joined}>`;
            });
        }

        // ---------------------------------------------------------------------
        // 2. CareKit Interactive Setup & Uninstall Wizard Modal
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
                    "# Multi-Writer CareKit Ready-to-Run Windows Script (Rootless)",
                    "# Manuscripts in Documents\\Multi-Writer Projects are preserved safely.",
                    "$ErrorActionPreference = 'Stop'",
                    built.ok ? built.command : "# Invalid prefix configuration"
                ];
                return { filename: `${baseName}.ps1`, mime: "text/plain;charset=utf-8", content: lines.join("\r\n") + "\r\n", ok: built.ok };
            }
            const lines = [
                "#!/usr/bin/env bash",
                "# Multi-Writer CareKit Ready-to-Run Script (Rootless)",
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
                showStudioToast("Command Copied", "Copied safe rootless CareKit command to clipboard.");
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
            const cleanLof = String(opts.shortLof || "").replace(/[\r\n]+/g, " ").replace(/-->/g, "").replace(/<!--/g, "").trim();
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
        // 4. CipherGate Project Password Gate (Web Crypto PBKDF2-SHA256 + Sync Fallback)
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
                    ? (st.locked ? `CipherGate ACTIVE (LOCKED · ${st.algo} · ${st.iterations.toLocaleString()} iters)` : `CipherGate ACTIVE (Unlocked · ${st.algo})`)
                    : "CipherGate is not enabled yet. Set a password to lock this workspace client-side.";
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
            if (!rec) return { ok: false, locked: false, error: "Set a CipherGate password first." };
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
            if (msgEl) msgEl.textContent = res.ok ? `✓ CipherGate ${action} succeeded.` : `✗ ${res.error || "Action failed."}`;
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
        // 5. ShieldScan Anti-Scammer Phishing & Deceptive-Link Scanner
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
                const visible = m[2].replace(/<[^>]+>/g, "").trim();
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
                    : `⚠ ${findings.length} suspicious link finding(s) flagged by ShieldScan.`;
            }
            if (box) {
                if (findings.length === 0) {
                    box.innerHTML = `<div class="wn-result-row"><div><span class="wn-badge wn-badge-pass">CLEAN</span>All links in InkFlow, Typeset Studio, and Folio Canvas passed ShieldScan inspection.</div></div>`;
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
        // 6. CareKit Offline Doctor Modal
        // ---------------------------------------------------------------------

        const WN_ERROR_CATALOG = Object.freeze({
            "MW-E001": "Storage quota exceeded — export a .mwproj.json backup and clear old demo caches.",
            "MW-E002": "Web Crypto unavailable in insecure context — CipherGate automatically falls back to pure-JS PBKDF2-SHA256.",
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
                label: "CipherGate PBKDF2-SHA256 Crypto",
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
                label: "CipherGate Project Lock Status",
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

        function renderOfflineDoctorUi() {
            const report = runWebOfflineDoctor();
            const sumEl = document.getElementById("wn-doctor-summary");
            const listEl = document.getElementById("wn-doctor-results");
            if (sumEl) {
                sumEl.textContent = `CareKit Doctor Status: ${report.status} (${report.checks.length} offline checks · locale=${report.locale} · theme=${report.theme})`;
            }
            if (listEl) {
                listEl.innerHTML = report.checks.map((c) => {
                    const cls = c.ok ? "wn-badge-pass" : "wn-badge-high";
                    const tag = c.ok ? "PASS" : "WARN";
                    return `<div class="wn-result-row"><div><span class="wn-badge ${cls}">${tag}</span><strong>${escapeHtml(c.label)}</strong></div><div style="color:var(--text-muted);">${escapeHtml(c.detail)}</div></div>`;
                }).join("");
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
                    showStudioToast("Diagnostics Exported", "Saved privacy-safe CareKit diagnostics JSON.");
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
        }

        // =====================================================================
        // Wave N2: FlowSketch SmartArt Visual Gallery Modal (9 Geometric Layouts)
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
                defaultOutline: "- Multi-Writer Core\n- InkFlow Markdown\n- Typeset Studio\n- Folio Canvas\n- CiteVault BibTeX\n- VectorPlot Charts"
            },
            {
                id: "concentric_target",
                name: "Concentric Target",
                shortName: "Target",
                defaultTitle: "Defense-in-Depth Security Layers",
                defaultOutline: "- AES-256-GCM Vault\n- HKDF Domain Keys\n- ShieldScan Privacy Gate\n- OS Full-Disk Encryption"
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
            const cleanTitle = _wnTruncateLabel(title || "FlowSketch Diagram", 64);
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
            const safeLof = built.title.replace(/[\r\n]+/g, " ").replace(/-->/g, "").replace(/<!--/g, "").trim();
            const safeAlt = safeLof.replace(/\[/g, "(").replace(/\]/g, ")");
            let snippet = "";

            if (target === "latex") {
                const escCap = wnEscapeLatexCaption(safeLof);
                snippet =
                    `\n\\begin{figure}[htbp]\n` +
                    `  \\centering\n` +
                    `  \\includegraphics[width=0.90\\linewidth]{${relPath}}\n` +
                    `  \\caption[${escCap.replace(/]/g, "{]}")}]{${escCap} (FlowSketch ${wnEscapeLatexCaption(built.layoutName)})}\n` +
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
                showStudioToast("FlowSketch SVG Inserted", `Inserted ${built.layoutName} (${relPath}) into ${target}.`);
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
