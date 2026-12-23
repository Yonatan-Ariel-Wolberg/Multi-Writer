/* ============================================================================
 * Multi-Writer Web Studio — ShieldScan & InkFlow: Safe Hyperlink & Anchor Engine
 * ============================================================================
 * Module:       web_studio/src/wave_l_links.js
 * Layer / Role: Web Studio (ShieldScan URL Guard / InkFlow / Folio Canvas /
 *               Typeset Studio Cross-Editor Hyperlinks)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+ & DOM APIs (zero external CDNs)
 *
 * Purpose:
 *   Provides linear-time `O(N)` Markdown/LaTeX/DOCX link tokenization, heading
 *   anchor slugification and deduplication, smooth in-preview anchor navigation,
 *   and fail-closed URL scheme validation across all Web Studio editors.
 *
 * Security & Rootless Invariants:
 *   - Strictly allowlists `https:`, `http:`, `mailto:`, `ftp:`, and local `#`
 *     anchors while blocking `javascript:`, `data:`, `vbscript:`, `file:`, and
 *     `blob:` even when obfuscated with HTML numeric/named entities, tabs,
 *     newlines, or mixed casing (`decodeWaveLSchemeEntities`).
 *   - Zero network requests, zero dynamic code evaluation, and zero premature
 *     HTML script-close tokens.
 *
 * Key Exports (Studio Scope):
 *   - `WAVE_L_ALLOWED_SCHEMES`, `WAVE_L_BLOCKED_SCHEMES`,
 *     `WAVE_L_HYPERLINK_REL_TYPE`
 *   - `decodeWaveLSchemeEntities`, `sanitizeAnchorId`, `validateSafeLinkUrl`,
 *     `isSafeLinkUrl`, `slugifyHeadingAnchor`, `allocateUniqueAnchor`,
 *     `tokenizeMarkdownInlineLinks`, `renderSafeLinkHtml`,
 *     `navigateWebPreviewAnchor`
 * ============================================================================ */
/* @PART:WAVE_L_TEST_DEFS */
                ,
                { id: 65, run: () => {
                    const safeHttps = validateSafeLinkUrl("https://example.org/docs?a=1&b=2#top");
                    const safeHttp = validateSafeLinkUrl("http://example.org/path");
                    const safeMail = validateSafeLinkUrl("mailto:author@example.org");
                    const safeFtp = validateSafeLinkUrl("ftp://files.example.org/pub/data.tsv");
                    const safeAnchor = validateSafeLinkUrl("#sec_methods");
                    const badJs = validateSafeLinkUrl("javascript:void(0)");
                    const badJsMixed = validateSafeLinkUrl("  JaVa\tScRiPt:void(0)");
                    const badJsEntity = validateSafeLinkUrl("&#106;avascript:void(0)");
                    const badData = validateSafeLinkUrl("data:text/html,<b>xss</b>");
                    const badVb = validateSafeLinkUrl("vbscript:msgbox(1)");

                    const mdSample = [
                        "# Introduction {#sec_intro}",
                        "",
                        "## Methods Overview",
                        "",
                        "Visit [Multi-Writer Docs](https://example.org/docs), jump to [Intro](#sec_intro), email <mailto:team@example.org>, see <https://example.org/auto> and bare https://example.org/bare.",
                        "",
                        "Blocked probes: [BadJS](javascript:void(0)) [BadData](data:text/html,<b>x</b>) [BadVB](vbscript:msgbox(1)) `<https://literal.code>`."
                    ].join("\n");

                    const mdHtml = renderMarkdownPreviewHtml(mdSample);
                    const docxHtml = renderDocxPreviewHtml(mdSample);

                    return safeHttps.safe && safeHttps.kind === "external" &&
                        safeHttp.safe && safeMail.safe && safeFtp.safe &&
                        safeAnchor.safe && safeAnchor.kind === "internal" && safeAnchor.anchor === "sec_methods" &&
                        !badJs.safe && !badJsMixed.safe && !badJsEntity.safe && !badData.safe && !badVb.safe &&
                        mdHtml.includes('id="sec_intro"') &&
                        mdHtml.includes('id="methods-overview"') &&
                        mdHtml.includes('href="https://example.org/docs"') &&
                        mdHtml.includes('href="#sec_intro"') &&
                        mdHtml.includes('href="mailto:team@example.org"') &&
                        mdHtml.includes('href="https://example.org/auto"') &&
                        mdHtml.includes('href="https://example.org/bare"') &&
                        mdHtml.includes('data-blocked-link="true"') &&
                        !mdHtml.toLowerCase().includes("href=\"javascript:") &&
                        !mdHtml.toLowerCase().includes("href=\"data:") &&
                        !mdHtml.toLowerCase().includes("href=\"vbscript:") &&
                        mdHtml.includes("&lt;https://literal.code&gt;") &&
                        docxHtml.includes('id="sec_intro"') &&
                        docxHtml.includes('id="methods-overview"') &&
                        docxHtml.includes('href="https://example.org/docs"') &&
                        docxHtml.includes('href="#sec_intro"') &&
                        !docxHtml.toLowerCase().includes("href=\"javascript:") &&
                        !docxHtml.toLowerCase().includes("href=\"data:") &&
                        !docxHtml.toLowerCase().includes("href=\"vbscript:");
                }},
                { id: 66, run: () => {
                    const mdSrc = [
                        "## Methods {#sec_methods}",
                        "",
                        "Read [Project Site](https://example.org/mw), browse <https://example.org/spec>, and jump to [Methods](#sec_methods).",
                        "Unsafe: [BlockMe](javascript:void(0)) and [BlockData](data:text/html,xss)."
                    ].join("\n");

                    const texOut = convertMarkdownToQuickLatex(mdSrc, "Link Sync");
                    const mdRoundtrip = convertLatexLinksToMarkdown(
                        "\\subsection{Methods}\\label{sec_methods}\n\n" +
                        "Read \\href{https://example.org/mw}{Project Site}, browse \\url{https://example.org/spec}, " +
                        "jump to \\hyperref[sec_methods]{Methods}, and see \\ref{sec_methods}, \\autoref{fig_1}, and \\cref{tab_2}.\n" +
                        "Unsafe: \\href{javascript:void(0)}{BlockedJs} and \\url{data:text/html,bad}."
                    );
                    const lxPreview = renderLatexPreviewHtml(
                        "\\begin{document}\n" +
                        "\\section{Results}\\label{sec_results}\n" +
                        "\\subsection{Auto Slug Heading}\n" +
                        "See \\href{https://example.org/paper}{Paper}, \\url{https://example.org/code}, " +
                        "\\hyperref[sec_results]{Results}, \\autoref{sec_results}, and \\cref{sec_results}.\n" +
                        "Blocked: \\href{javascript:void(0)}{BadJs} \\url{data:text/html,bad} \\href{vbscript:msgbox(1)}{BadVb}.\n" +
                        "\\end{document}"
                    );

                    return texOut.includes("\\usepackage{hyperref}") &&
                        texOut.includes("\\subsection{Methods}\\label{sec_methods}") &&
                        texOut.includes("\\href{https://example.org/mw}{Project Site}") &&
                        texOut.includes("\\url{https://example.org/spec}") &&
                        texOut.includes("\\hyperref[sec_methods]{Methods}") &&
                        !texOut.toLowerCase().includes("javascript:") &&
                        !texOut.toLowerCase().includes("data:text/html") &&
                        mdRoundtrip.includes("## Methods {#sec_methods}") &&
                        mdRoundtrip.includes("[Project Site](https://example.org/mw)") &&
                        mdRoundtrip.includes("<https://example.org/spec>") &&
                        mdRoundtrip.includes("[Methods](#sec_methods)") &&
                        mdRoundtrip.includes("[Ref](#sec_methods)") &&
                        mdRoundtrip.includes("[Ref](#fig_1)") &&
                        mdRoundtrip.includes("[Ref](#tab_2)") &&
                        !mdRoundtrip.toLowerCase().includes("javascript:") &&
                        !mdRoundtrip.toLowerCase().includes("data:text/html") &&
                        lxPreview.includes('id="sec_results"') &&
                        lxPreview.includes('id="auto-slug-heading"') &&
                        lxPreview.includes('href="https://example.org/paper"') &&
                        lxPreview.includes('href="https://example.org/code"') &&
                        lxPreview.includes('href="#sec_results"') &&
                        !lxPreview.toLowerCase().includes('href="javascript:') &&
                        !lxPreview.toLowerCase().includes('href="data:') &&
                        !lxPreview.toLowerCase().includes('href="vbscript:');
                }},
                { id: 67, run: () => {
                    const docSrc = [
                        "# Study Overview {#sec_overview}",
                        "",
                        "## Methods Section",
                        "",
                        "See [Official Portal](https://example.org/portal?v=1&ok=true), mail <mailto:help@example.org>, and review [Overview](#sec_overview).",
                        "Unsafe probes: [EvilJS](javascript:void(0)) [EvilData](data:text/html,bad) [EvilVB](vbscript:msgbox(1))."
                    ].join("\n");

                    const docxBytes = buildWordExportDocxBytes(docSrc);
                    const isDocxZip = docxBytes instanceof Uint8Array && docxBytes.length > 300 &&
                        docxBytes[0] === 0x50 && docxBytes[1] === 0x4B && docxBytes[2] === 0x03 && docxBytes[3] === 0x04;
                    const docxAscii = Array.from(docxBytes).map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "")).join("");

                    const odtBytes = buildWebOdtBytes(docSrc, { title: "Wave L Link Export" });
                    const isOdtZip = odtBytes instanceof Uint8Array && odtBytes.length > 300 &&
                        odtBytes[0] === 0x50 && odtBytes[1] === 0x4B && odtBytes[2] === 0x03 && odtBytes[3] === 0x04;
                    const odtAscii = Array.from(odtBytes).map((b) => (b >= 32 && b < 127 ? String.fromCharCode(b) : "")).join("");

                    return isDocxZip &&
                        docxAscii.includes('<w:hyperlink r:id="rId4"') &&
                        docxAscii.includes('Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"') &&
                        docxAscii.includes('Target="https://example.org/portal?v=1&amp;ok=true"') &&
                        docxAscii.includes('TargetMode="External"') &&
                        docxAscii.includes('<w:bookmarkStart ') &&
                        docxAscii.includes('w:name="sec_overview"') &&
                        docxAscii.includes('w:name="methods-section"') &&
                        docxAscii.includes('<w:bookmarkEnd ') &&
                        docxAscii.includes('<w:hyperlink w:anchor="sec_overview"') &&
                        !docxAscii.toLowerCase().includes("javascript:") &&
                        !docxAscii.toLowerCase().includes("data:text/html") &&
                        !docxAscii.toLowerCase().includes("vbscript:") &&
                        isOdtZip &&
                        odtAscii.includes('xmlns:xlink="http://www.w3.org/1999/xlink"') &&
                        odtAscii.includes('<text:a xlink:type="simple" xlink:href="https://example.org/portal?v=1&amp;ok=true"') &&
                        odtAscii.includes('<text:a xlink:type="simple" xlink:href="mailto:help@example.org"') &&
                        odtAscii.includes('<text:a xlink:type="simple" xlink:href="#sec_overview"') &&
                        odtAscii.includes('<text:bookmark text:name="sec_overview"/>') &&
                        odtAscii.includes('<text:bookmark text:name="methods-section"/>') &&
                        !odtAscii.toLowerCase().includes("javascript:") &&
                        !odtAscii.toLowerCase().includes("data:text/html") &&
                        !odtAscii.toLowerCase().includes("vbscript:");
                }}
/* @END:WAVE_L_TEST_DEFS */

        // =====================================================================
        // Wave L: Clickable Hyperlinks, URLs, Bookmarks & \hyperref Engine
        // 100% offline, XSS-safe, zero dynamic code execution, O(N) tokenization
        // =====================================================================

        const WAVE_L_ALLOWED_SCHEMES = Object.freeze(["https", "http", "mailto", "ftp"]);
        const WAVE_L_BLOCKED_SCHEMES = Object.freeze(["javascript", "data", "vbscript", "file", "blob"]);
        const WAVE_L_HYPERLINK_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink";

        // Decode hex/decimal numeric entities, &colon;/&tab;/&newline;, and strip ASCII
        // control/whitespace bytes before scheme prefix matching so obfuscated XSS URIs
        // (e.g. `&#106;avascript:` or `JaVa\tScRiPt:`) are deterministically blocked.
        function decodeWaveLSchemeEntities(raw) {
            return String(raw == null ? "" : raw)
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
                .replace(/[\u0000-\u0020\u007F]+/g, "")
                .toLowerCase();
        }

        function sanitizeAnchorId(raw) {
            let s = String(raw == null ? "" : raw).trim();
            if (s.startsWith("#")) s = s.slice(1).trim();
            s = s.replace(/\s+/g, "-").replace(/[^A-Za-z0-9_.:-]/g, "");
            if (!s || !/^[A-Za-z0-9]/.test(s)) {
                s = s.replace(/^[^A-Za-z0-9]+/, "");
            }
            return s;
        }

        function validateSafeLinkUrl(rawUrl) {
            const raw = String(rawUrl == null ? "" : rawUrl).trim();
            if (!raw) {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "empty" };
            }
            const schemeProbe = decodeWaveLSchemeEntities(raw);
            for (let i = 0; i < WAVE_L_BLOCKED_SCHEMES.length; i++) {
                const bad = WAVE_L_BLOCKED_SCHEMES[i];
                if (schemeProbe.startsWith(bad + ":")) {
                    return { safe: false, kind: "blocked", href: "", anchor: "", scheme: bad };
                }
            }
            // Reject control characters or attribute-breaking characters anywhere in raw URL
            if (/[\u0000-\u001F\u007F<>"'\\]/.test(raw)) {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "invalid_chars" };
            }
            if (raw.startsWith("#")) {
                const anchor = sanitizeAnchorId(raw.slice(1));
                if (!anchor) {
                    return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "invalid_anchor" };
                }
                return { safe: true, kind: "internal", href: "#" + anchor, anchor, scheme: "#" };
            }
            if (/\s/.test(raw)) {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "whitespace" };
            }
            const schemeMatch = raw.match(/^([A-Za-z][A-Za-z0-9+.-]*):/);
            if (!schemeMatch) {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "missing_scheme" };
            }
            const scheme = schemeMatch[1].toLowerCase();
            if (!WAVE_L_ALLOWED_SCHEMES.includes(scheme)) {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme };
            }
            if (scheme === "mailto") {
                const addr = raw.slice(7);
                if (!addr || addr.length < 3 || !addr.includes("@") || addr.startsWith("@") || addr.endsWith("@")) {
                    return { safe: false, kind: "blocked", href: "", anchor: "", scheme: "mailto" };
                }
                return { safe: true, kind: "external", href: raw, anchor: "", scheme: "mailto" };
            }
            // https://, http://, ftp:// must have a non-empty host authority
            const afterProto = raw.slice(scheme.length + 1);
            if (!afterProto.startsWith("//") || afterProto.length <= 2 || afterProto[2] === "/") {
                return { safe: false, kind: "blocked", href: "", anchor: "", scheme };
            }
            return { safe: true, kind: "external", href: raw, anchor: "", scheme };
        }

        function isSafeLinkUrl(rawUrl) {
            return validateSafeLinkUrl(rawUrl).safe;
        }

        function slugifyHeadingAnchor(rawText) {
            let s = String(rawText == null ? "" : rawText);
            s = s
                .replace(/@@MW[A-Z0-9]+@@/g, " ")
                .replace(/<[^>]*>/g, " ")
                .replace(/&(?:amp|lt|gt|quot|#39|apos);/gi, " ")
                .replace(/\s*\{#[A-Za-z0-9_.:-]+\}\s*$/g, "")
                .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
                .replace(/[`*_~]/g, "")
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, "-")
                .replace(/^-+|-+$/g, "");
            return s || "section";
        }

        function allocateUniqueAnchor(baseAnchor, usedAnchors) {
            const base = sanitizeAnchorId(baseAnchor) || "section";
            if (!usedAnchors || typeof usedAnchors.has !== "function") {
                return base;
            }
            if (!usedAnchors.has(base)) {
                usedAnchors.add(base);
                return base;
            }
            let suffix = 2;
            while (usedAnchors.has(`${base}-${suffix}`)) {
                suffix++;
            }
            const unique = `${base}-${suffix}`;
            usedAnchors.add(unique);
            return unique;
        }

        function extractHeadingWithAnchor(rawHeadingText, usedAnchors = null) {
            const raw = String(rawHeadingText == null ? "" : rawHeadingText).trim();
            const attrMatch = raw.match(/^(.*?)\s*\{#([A-Za-z0-9_.:-]+)\}\s*$/);
            if (attrMatch) {
                const cleanText = attrMatch[1].trim();
                const explicitAnchor = sanitizeAnchorId(attrMatch[2]) || slugifyHeadingAnchor(cleanText);
                const anchor = usedAnchors ? allocateUniqueAnchor(explicitAnchor, usedAnchors) : explicitAnchor;
                return { text: cleanText, anchor, explicit: true };
            }
            const slug = slugifyHeadingAnchor(raw);
            const anchor = usedAnchors ? allocateUniqueAnchor(slug, usedAnchors) : slug;
            return { text: raw, anchor, explicit: false };
        }

        function _parseMarkdownLinkTargetAndTitle(innerRaw) {
            let s = String(innerRaw || "").trim();
            if (!s) return { target: "", title: "" };
            if (s.startsWith("<")) {
                const closeAngle = s.indexOf(">");
                if (closeAngle > 1) {
                    const target = s.slice(1, closeAngle).trim();
                    const rest = s.slice(closeAngle + 1).trim();
                    const titleM = rest.match(/^["']([\s\S]*)["']$/);
                    return { target, title: titleM ? titleM[1] : "" };
                }
            }
            // Match optional trailing quoted title separated by whitespace
            const titled = s.match(/^(\S+)\s+["']([^"']*)["']$/);
            if (titled) {
                return { target: titled[1], title: titled[2] };
            }
            return { target: s, title: "" };
        }

        function tokenizeMarkdownInlineLinks(text) {
            const src = String(text == null ? "" : text);
            const tokens = [];
            let buf = "";
            let i = 0;

            const flushText = () => {
                if (buf) {
                    tokens.push({ type: "text", text: buf });
                    buf = "";
                }
            };

            while (i < src.length) {
                const ch = src[i];

                // 1. Preserve inline code spans verbatim
                if (ch === "`") {
                    const closeTick = src.indexOf("`", i + 1);
                    if (closeTick > i && src.slice(i + 1, closeTick).indexOf("\n") === -1) {
                        flushText();
                        tokens.push({ type: "raw", text: src.slice(i, closeTick + 1) });
                        i = closeTick + 1;
                        continue;
                    }
                }

                // 2. Preserve internal stash placeholders @@MW...@@
                if (ch === "@" && src.startsWith("@@MW", i)) {
                    const endTok = src.indexOf("@@", i + 4);
                    if (endTok > i + 4 && /^[A-Z0-9]+$/.test(src.slice(i + 2, endTok))) {
                        flushText();
                        tokens.push({ type: "raw", text: src.slice(i, endTok + 2) });
                        i = endTok + 2;
                        continue;
                    }
                }

                // 3. Preserve Markdown image syntax ![alt](src) verbatim
                if (ch === "!" && src[i + 1] === "[") {
                    const closeBracket = src.indexOf("]", i + 2);
                    if (closeBracket > i + 1 && src[closeBracket + 1] === "(") {
                        let depth = 1;
                        let j = closeBracket + 2;
                        while (j < src.length && depth > 0 && src[j] !== "\n") {
                            if (src[j] === "(") depth++;
                            else if (src[j] === ")") depth--;
                            j++;
                        }
                        if (depth === 0) {
                            flushText();
                            tokens.push({ type: "raw", text: src.slice(i, j) });
                            i = j;
                            continue;
                        }
                    }
                }

                // 4. Markdown link [label](target)
                if (ch === "[") {
                    const closeBracket = src.indexOf("]", i + 1);
                    if (closeBracket > i + 1 && src[closeBracket + 1] === "(" && src.slice(i + 1, closeBracket).indexOf("\n") === -1) {
                        let depth = 1;
                        let j = closeBracket + 2;
                        while (j < src.length && depth > 0 && src[j] !== "\n") {
                            if (src[j] === "(") depth++;
                            else if (src[j] === ")") depth--;
                            j++;
                        }
                        if (depth === 0) {
                            const label = src.slice(i + 1, closeBracket);
                            const rawInner = src.slice(closeBracket + 2, j - 1);
                            const parsed = _parseMarkdownLinkTargetAndTitle(rawInner);
                            const check = validateSafeLinkUrl(parsed.target);
                            flushText();
                            if (check.safe) {
                                tokens.push({
                                    type: "link",
                                    kind: check.kind,
                                    autolink: false,
                                    label,
                                    href: check.href,
                                    anchor: check.anchor,
                                    scheme: check.scheme,
                                    title: parsed.title,
                                    raw: src.slice(i, j)
                                });
                            } else {
                                tokens.push({
                                    type: "blocked_link",
                                    label,
                                    rawTarget: parsed.target,
                                    scheme: check.scheme,
                                    raw: src.slice(i, j)
                                });
                            }
                            i = j;
                            continue;
                        }
                    }
                }

                // 5. Angle-bracket autolinks <https://...>, <mailto:...>, <ftp://...> & blocked <javascript:...>
                if (ch === "<") {
                    const closeAngle = src.indexOf(">", i + 1);
                    if (closeAngle > i + 4 && src.slice(i + 1, closeAngle).indexOf("\n") === -1) {
                        const inner = src.slice(i + 1, closeAngle).trim();
                        const probe = decodeWaveLSchemeEntities(inner);
                        const looksLikeAngleLink =
                            /^(https?|ftp):\/\//.test(probe) ||
                            /^mailto:[^\s]+@[^\s]+/.test(probe) ||
                            /^(javascript|data|vbscript):/.test(probe);
                        if (looksLikeAngleLink) {
                            const check = validateSafeLinkUrl(inner);
                            flushText();
                            if (check.safe) {
                                const displayLabel = check.scheme === "mailto" ? check.href.replace(/^mailto:/i, "") : check.href;
                                tokens.push({
                                    type: "link",
                                    kind: "external",
                                    autolink: true,
                                    label: displayLabel,
                                    href: check.href,
                                    anchor: "",
                                    scheme: check.scheme,
                                    title: "",
                                    raw: src.slice(i, closeAngle + 1)
                                });
                            } else {
                                tokens.push({
                                    type: "blocked_link",
                                    label: "[blocked-url]",
                                    rawTarget: inner,
                                    scheme: check.scheme,
                                    raw: src.slice(i, closeAngle + 1)
                                });
                            }
                            i = closeAngle + 1;
                            continue;
                        }
                    }
                }

                // 6. Bare URL autolink: https://..., http://..., ftp://...
                if ((ch === "h" || ch === "H" || ch === "f" || ch === "F")) {
                    const prevCh = i > 0 ? src[i - 1] : "";
                    const boundaryOk = !prevCh || /[\s(\[{,:;|]/.test(prevCh);
                    if (boundaryOk) {
                        const slice = src.slice(i);
                        const bareM = slice.match(/^(?:https?|ftp):\/\/[^\s<>"'`]+/i);
                        if (bareM) {
                            let urlCandidate = bareM[0];
                            // Strip trailing sentence punctuation while keeping balanced parens inside URL
                            while (urlCandidate.length > 0) {
                                const last = urlCandidate[urlCandidate.length - 1];
                                if (/[.,;:!?]/.test(last)) {
                                    urlCandidate = urlCandidate.slice(0, -1);
                                } else if (last === ")") {
                                    const opens = (urlCandidate.match(/\(/g) || []).length;
                                    const closes = (urlCandidate.match(/\)/g) || []).length;
                                    if (closes > opens) urlCandidate = urlCandidate.slice(0, -1);
                                    else break;
                                } else if (last === "]") {
                                    const opens = (urlCandidate.match(/\[/g) || []).length;
                                    const closes = (urlCandidate.match(/\]/g) || []).length;
                                    if (closes > opens) urlCandidate = urlCandidate.slice(0, -1);
                                    else break;
                                } else {
                                    break;
                                }
                            }
                            const check = validateSafeLinkUrl(urlCandidate);
                            if (check.safe) {
                                flushText();
                                tokens.push({
                                    type: "link",
                                    kind: "external",
                                    autolink: true,
                                    label: check.href,
                                    href: check.href,
                                    anchor: "",
                                    scheme: check.scheme,
                                    title: "",
                                    raw: urlCandidate
                                });
                                i += urlCandidate.length;
                                continue;
                            }
                        }
                    }
                }

                buf += ch;
                i++;
            }

            flushText();
            return tokens;
        }

        function navigateWebPreviewAnchor(event, anchorId) {
            if (event && typeof event.preventDefault === "function") {
                event.preventDefault();
            }
            const cleanId = sanitizeAnchorId(anchorId);
            if (!cleanId || typeof document === "undefined" || typeof document.getElementById !== "function") {
                return false;
            }
            let target = null;
            if (event && event.currentTarget && typeof event.currentTarget.closest === "function") {
                const container = event.currentTarget.closest(".preview-pane, .docx-paper, .latex-preview, .studio-tab-content");
                if (container && typeof container.querySelector === "function") {
                    const allWithId = container.querySelectorAll ? Array.from(container.querySelectorAll("[id]")) : [];
                    target = allWithId.find((el) => el.id === cleanId) || null;
                }
            }
            if (!target) {
                target = document.getElementById(cleanId);
            }
            if (target && typeof target.scrollIntoView === "function") {
                target.scrollIntoView({ behavior: "smooth", block: "start" });
            }
            return false;
        }

        function _formatSafeLinkLabelHtml(rawLabel) {
            return escapeHtml(rawLabel)
                .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
                .replace(/`([^`\n]+)`/g, '<code class="mw-inline-code">$1</code>');
        }

        function renderSafeLinkHtml(tok) {
            const labelHtml = _formatSafeLinkLabelHtml(tok.label || tok.href || "");
            if (tok.type === "blocked_link") {
                return `<span class="mw-blocked-link" data-blocked-link="true" data-blocked-scheme="${escapeHtml(tok.scheme || "unsafe")}" title="Blocked unsafe URL scheme">${labelHtml}</span>`;
            }
            const titleAttr = tok.title ? ` title="${escapeHtml(tok.title)}"` : "";
            if (tok.kind === "internal") {
                const safeAnchor = sanitizeAnchorId(tok.anchor);
                return `<a class="mw-link mw-link-internal" href="#${escapeHtml(safeAnchor)}" data-anchor="${escapeHtml(safeAnchor)}"${titleAttr} onclick="return navigateWebPreviewAnchor(event, '${escapeHtml(safeAnchor)}')">${labelHtml}</a>`;
            }
            const cls = tok.autolink ? "mw-link mw-link-url" : "mw-link mw-link-external";
            return `<a class="${cls}" href="${escapeHtml(tok.href)}" target="_blank" rel="noopener noreferrer"${titleAttr}>${labelHtml}</a>`;
        }

        function stashMarkdownLinksToHtml(text, linkTokens, prefix = "MWLINK") {
            const tokens = tokenizeMarkdownInlineLinks(text);
            return tokens.map((tok) => {
                if (tok.type === "text" || tok.type === "raw") {
                    return tok.text;
                }
                const placeholder = `@@${prefix}${linkTokens.length}@@`;
                linkTokens.push(renderSafeLinkHtml(tok));
                return placeholder;
            }).join("");
        }

        function renderMarkdownHeadingHtml(level, rawTitle, usedAnchors) {
            const info = extractHeadingWithAnchor(rawTitle, usedAnchors);
            const idAttr = ` id="${escapeHtml(info.anchor)}"`;
            if (level === 1) {
                return `<h2${idAttr}>${info.text}</h2>`;
            }
            if (level === 2) {
                return `<h3${idAttr} style="color:var(--text-strong); margin: 12px 0 6px;">${info.text}</h3>`;
            }
            return `<h4${idAttr} style="color:var(--text-strong); margin: 10px 0 4px;">${info.text}</h4>`;
        }

        function renderDocxHeadingHtml(level, rawTitle, usedAnchors) {
            const info = extractHeadingWithAnchor(rawTitle, usedAnchors);
            const tag = level === 1 ? "h1" : (level === 2 ? "h2" : "h3");
            return `<${tag} id="${escapeHtml(info.anchor)}">${info.text}</${tag}>`;
        }

        // ---------------------------------------------------------------------
        // LaTeX \href / \url / \hyperref / \ref / \label Engine
        // ---------------------------------------------------------------------

        function extractWaveLBraceArg(str, startIdx) {
            if (!str || str[startIdx] !== "{") return null;
            let depth = 0;
            for (let i = startIdx; i < str.length; i++) {
                const c = str[i];
                if (c === "\\" && i + 1 < str.length) {
                    i++;
                    continue;
                }
                if (c === "{") depth++;
                else if (c === "}") {
                    depth--;
                    if (depth === 0) {
                        return { content: str.slice(startIdx + 1, i), endIdx: i + 1 };
                    }
                }
            }
            return null;
        }

        function unescapeLatexUrl(rawUrl) {
            return String(rawUrl == null ? "" : rawUrl)
                .trim()
                .replace(/\\([_%#&~])/g, "$1");
        }

        function escapeLatexUrl(rawUrl) {
            return String(rawUrl == null ? "" : rawUrl)
                .trim()
                .replace(/%/g, "\\%")
                .replace(/#/g, "\\#");
        }

        function stashLatexLinksToHtml(body, linkTokens, prefix = "MWLXLINK") {
            const src = String(body == null ? "" : body);
            const stash = (frag) => {
                const tok = `@@${prefix}${linkTokens.length}@@`;
                linkTokens.push(frag);
                return tok;
            };
            let out = "";
            let i = 0;

            while (i < src.length) {
                if (src[i] !== "\\") {
                    out += src[i++];
                    continue;
                }
                const rest = src.slice(i);

                // \href{url}{label}
                if (/^\\href\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 5);
                    const urlArg = extractWaveLBraceArg(src, bracePos);
                    if (urlArg) {
                        let nextPos = urlArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const url = unescapeLatexUrl(urlArg.content);
                            const check = validateSafeLinkUrl(url);
                            if (check.safe) {
                                out += stash(renderSafeLinkHtml({
                                    type: "link",
                                    kind: check.kind,
                                    autolink: false,
                                    label: lblArg.content,
                                    href: check.href,
                                    anchor: check.anchor,
                                    scheme: check.scheme,
                                    title: ""
                                }));
                            } else {
                                out += stash(renderSafeLinkHtml({
                                    type: "blocked_link",
                                    label: lblArg.content,
                                    scheme: check.scheme
                                }));
                            }
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                // \url{url}
                if (/^\\url\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 4);
                    const urlArg = extractWaveLBraceArg(src, bracePos);
                    if (urlArg) {
                        const url = unescapeLatexUrl(urlArg.content);
                        const check = validateSafeLinkUrl(url);
                        if (check.safe) {
                            out += stash(renderSafeLinkHtml({
                                type: "link",
                                kind: check.kind,
                                autolink: true,
                                label: check.href,
                                href: check.href,
                                anchor: check.anchor,
                                scheme: check.scheme,
                                title: ""
                            }));
                        } else {
                            out += stash(renderSafeLinkHtml({
                                type: "blocked_link",
                                label: "[blocked-url]",
                                scheme: check.scheme
                            }));
                        }
                        i = urlArg.endIdx;
                        continue;
                    }
                }

                // \hyperref[anchor]{label}
                const hyperrefM = rest.match(/^\\hyperref\s*\[([^\]]+)\]\s*\{/);
                if (hyperrefM) {
                    const bracePos = i + hyperrefM[0].length - 1;
                    const lblArg = extractWaveLBraceArg(src, bracePos);
                    if (lblArg) {
                        const anchor = sanitizeAnchorId(hyperrefM[1]);
                        if (anchor) {
                            out += stash(renderSafeLinkHtml({
                                type: "link",
                                kind: "internal",
                                autolink: false,
                                label: lblArg.content,
                                href: "#" + anchor,
                                anchor,
                                scheme: "#",
                                title: ""
                            }));
                        } else {
                            out += escapeHtml(lblArg.content);
                        }
                        i = lblArg.endIdx;
                        continue;
                    }
                }

                // \hyperlink{anchor}{label}
                if (/^\\hyperlink\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 10);
                    const ancArg = extractWaveLBraceArg(src, bracePos);
                    if (ancArg) {
                        let nextPos = ancArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const anchor = sanitizeAnchorId(ancArg.content);
                            if (anchor) {
                                out += stash(renderSafeLinkHtml({
                                    type: "link",
                                    kind: "internal",
                                    autolink: false,
                                    label: lblArg.content,
                                    href: "#" + anchor,
                                    anchor,
                                    scheme: "#",
                                    title: ""
                                }));
                            }
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                // \hypertarget{anchor}{label}
                if (/^\\hypertarget\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 12);
                    const ancArg = extractWaveLBraceArg(src, bracePos);
                    if (ancArg) {
                        let nextPos = ancArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const anchor = sanitizeAnchorId(ancArg.content);
                            const idAttr = anchor ? ` id="${escapeHtml(anchor)}"` : "";
                            out += stash(`<span${idAttr} class="mw-latex-anchor">${escapeHtml(lblArg.content)}</span>`);
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                // \ref{lbl}, \autoref{lbl}, \cref{lbl}, \Cref{lbl}, \eqref{lbl}, \nameref{lbl}, \pageref{lbl}
                const refM = rest.match(/^\\(ref|autoref|cref|Cref|eqref|nameref|pageref)\s*\{([^}]+)\}/);
                if (refM) {
                    const cmd = refM[1];
                    const anchor = sanitizeAnchorId(refM[2]);
                    const displayLabel = cmd === "eqref" ? `(${anchor || refM[2]})` : `[Ref: ${anchor || refM[2]}]`;
                    if (anchor) {
                        out += stash(
                            `<a class="mw-link mw-link-internal mw-link-ref" href="#${escapeHtml(anchor)}" data-anchor="${escapeHtml(anchor)}" data-ref-cmd="${escapeHtml(cmd)}" onclick="return navigateWebPreviewAnchor(event, '${escapeHtml(anchor)}')">${escapeHtml(displayLabel)}</a>`
                        );
                    } else {
                        out += stash(escapeHtml(displayLabel));
                    }
                    i += refM[0].length;
                    continue;
                }

                out += src[i++];
            }

            return out;
        }

        function renderLatexHeadingsAndLabelsHtml(escapedHtml, usedAnchors = null) {
            const anchors = usedAnchors || new Set();
            let html = String(escapedHtml || "");

            const headingSpecs = [
                {
                    rx: /\\chapter\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g,
                    tag: "h1",
                    style: "color:var(--text-strong); border-bottom:2px solid var(--border-highlight); padding-bottom:6px; margin:18px 0 12px;"
                },
                {
                    rx: /\\section\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g,
                    tag: "h2",
                    style: "color:var(--text-strong); border-bottom:1px solid var(--border); padding-bottom:6px; margin:16px 0 10px;"
                },
                {
                    rx: /\\subsection\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g,
                    tag: "h3",
                    style: "color:var(--primary-light); margin:14px 0 8px;"
                },
                {
                    rx: /\\subsubsection\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g,
                    tag: "h4",
                    style: "color:var(--text-strong); margin:12px 0 6px;"
                }
            ];

            headingSpecs.forEach((spec) => {
                html = html.replace(spec.rx, (_m, title, explicitLabel) => {
                    const base = explicitLabel ? sanitizeAnchorId(explicitLabel) : slugifyHeadingAnchor(title);
                    const anchor = allocateUniqueAnchor(base, anchors);
                    return `<${spec.tag} id="${escapeHtml(anchor)}" style="${spec.style}">${title}</${spec.tag}>`;
                });
            });

            // Remaining standalone \label{key} -> invisible anchor span
            html = html.replace(/\\label\{([^}]+)\}/g, (_m, lbl) => {
                const anchor = sanitizeAnchorId(lbl);
                if (!anchor) return "";
                anchors.add(anchor);
                return `<span id="${escapeHtml(anchor)}" class="mw-latex-anchor" data-latex-label="${escapeHtml(anchor)}"></span>`;
            });

            return html;
        }

        // ---------------------------------------------------------------------
        // Bidirectional Markdown <-> LaTeX Link, Bookmark & \hyperref Sync
        // ---------------------------------------------------------------------

        function _convertMarkdownInlineLinksToLatex(line) {
            const tokens = tokenizeMarkdownInlineLinks(line);
            return tokens.map((tok) => {
                if (tok.type === "text" || tok.type === "raw") {
                    return tok.text;
                }
                if (tok.type === "blocked_link") {
                    return tok.label;
                }
                if (tok.kind === "internal") {
                    return `\\hyperref[${tok.anchor}]{${tok.label}}`;
                }
                if (tok.autolink) {
                    return `\\url{${escapeLatexUrl(tok.href)}}`;
                }
                return `\\href{${escapeLatexUrl(tok.href)}}{${tok.label}}`;
            }).join("");
        }

        function convertMarkdownLinksToLatex(mdText) {
            const lines = String(mdText == null ? "" : mdText).replace(/\r\n/g, "\n").split("\n");
            const outLines = [];
            let inFence = false;
            for (let i = 0; i < lines.length; i++) {
                const ln = lines[i];
                if (/^\s*```/.test(ln)) {
                    inFence = !inFence;
                    outLines.push(ln);
                    continue;
                }
                if (inFence) {
                    outLines.push(ln);
                    continue;
                }
                const h3 = ln.match(/^### (.+)$/);
                if (h3) {
                    const info = extractHeadingWithAnchor(h3[1]);
                    const labelTex = info.explicit ? `\\label{${info.anchor}}` : "";
                    outLines.push(`\\subsubsection{${_convertMarkdownInlineLinksToLatex(info.text)}}${labelTex}`);
                    continue;
                }
                const h2 = ln.match(/^## (.+)$/);
                if (h2) {
                    const info = extractHeadingWithAnchor(h2[1]);
                    const labelTex = info.explicit ? `\\label{${info.anchor}}` : "";
                    outLines.push(`\\subsection{${_convertMarkdownInlineLinksToLatex(info.text)}}${labelTex}`);
                    continue;
                }
                const h1 = ln.match(/^# (.+)$/);
                if (h1) {
                    const info = extractHeadingWithAnchor(h1[1]);
                    const labelTex = info.explicit ? `\\label{${info.anchor}}` : "";
                    outLines.push(`\\section{${_convertMarkdownInlineLinksToLatex(info.text)}}${labelTex}`);
                    continue;
                }
                outLines.push(_convertMarkdownInlineLinksToLatex(ln));
            }
            return outLines.join("\n");
        }

        function convertLatexLinksToMarkdown(texText) {
            let src = String(texText == null ? "" : texText).replace(/\r\n/g, "\n");

            // Preserve lstlisting and verbatim environments untouched
            const protectedBlocks = [];
            src = src.replace(/\\begin\{(lstlisting|verbatim)\}[\s\S]*?\\end\{\1\}/g, (match) => {
                const tok = `@@MWLPROTECT${protectedBlocks.length}@@`;
                protectedBlocks.push(match);
                return tok;
            });

            // Headings with optional \label{id} -> Markdown heading with optional {#id}
            src = src
                .replace(/\\subsubsection\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g, (_m, title, lbl) => {
                    const anchor = lbl ? sanitizeAnchorId(lbl) : "";
                    return anchor ? `### ${title} {#${anchor}}` : `### ${title}`;
                })
                .replace(/\\subsection\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g, (_m, title, lbl) => {
                    const anchor = lbl ? sanitizeAnchorId(lbl) : "";
                    return anchor ? `## ${title} {#${anchor}}` : `## ${title}`;
                })
                .replace(/\\(?:section|chapter)\*?\{([^}]+)\}(?:\s*\\label\{([^}]+)\})?/g, (_m, title, lbl) => {
                    const anchor = lbl ? sanitizeAnchorId(lbl) : "";
                    return anchor ? `# ${title} {#${anchor}}` : `# ${title}`;
                });

            // Brace-balanced scan for \href, \url, \hyperref, \hyperlink, \hypertarget, \ref/\autoref/\cref
            let out = "";
            let i = 0;
            while (i < src.length) {
                if (src[i] !== "\\") {
                    out += src[i++];
                    continue;
                }
                const rest = src.slice(i);

                if (/^\\href\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 5);
                    const urlArg = extractWaveLBraceArg(src, bracePos);
                    if (urlArg) {
                        let nextPos = urlArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const url = unescapeLatexUrl(urlArg.content);
                            const check = validateSafeLinkUrl(url);
                            if (check.safe) {
                                out += `[${lblArg.content}](${check.href})`;
                            } else {
                                out += lblArg.content;
                            }
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                if (/^\\url\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 4);
                    const urlArg = extractWaveLBraceArg(src, bracePos);
                    if (urlArg) {
                        const url = unescapeLatexUrl(urlArg.content);
                        const check = validateSafeLinkUrl(url);
                        if (check.safe && check.kind === "external") {
                            out += `<${check.href}>`;
                        } else if (check.safe && check.kind === "internal") {
                            out += `[${check.anchor}](${check.href})`;
                        } else {
                            out += "[blocked-url]";
                        }
                        i = urlArg.endIdx;
                        continue;
                    }
                }

                const hyperrefM = rest.match(/^\\hyperref\s*\[([^\]]+)\]\s*\{/);
                if (hyperrefM) {
                    const bracePos = i + hyperrefM[0].length - 1;
                    const lblArg = extractWaveLBraceArg(src, bracePos);
                    if (lblArg) {
                        const anchor = sanitizeAnchorId(hyperrefM[1]);
                        out += anchor ? `[${lblArg.content}](#${anchor})` : lblArg.content;
                        i = lblArg.endIdx;
                        continue;
                    }
                }

                if (/^\\hyperlink\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 10);
                    const ancArg = extractWaveLBraceArg(src, bracePos);
                    if (ancArg) {
                        let nextPos = ancArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const anchor = sanitizeAnchorId(ancArg.content);
                            out += anchor ? `[${lblArg.content}](#${anchor})` : lblArg.content;
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                if (/^\\hypertarget\s*\{/.test(rest)) {
                    const bracePos = src.indexOf("{", i + 12);
                    const ancArg = extractWaveLBraceArg(src, bracePos);
                    if (ancArg) {
                        let nextPos = ancArg.endIdx;
                        while (nextPos < src.length && /\s/.test(src[nextPos])) nextPos++;
                        const lblArg = extractWaveLBraceArg(src, nextPos);
                        if (lblArg) {
                            const anchor = sanitizeAnchorId(ancArg.content);
                            out += anchor ? `${lblArg.content} {#${anchor}}` : lblArg.content;
                            i = lblArg.endIdx;
                            continue;
                        }
                    }
                }

                const refM = rest.match(/^\\(?:ref|autoref|cref|Cref|eqref|nameref|pageref)\s*\{([^}]+)\}/);
                if (refM) {
                    const anchor = sanitizeAnchorId(refM[1]);
                    out += anchor ? `[Ref](#${anchor})` : "Ref";
                    i += refM[0].length;
                    continue;
                }

                out += src[i++];
            }

            protectedBlocks.forEach((blk, idx) => {
                out = out.split(`@@MWLPROTECT${idx}@@`).join(blk);
            });
            return out;
        }

        // ---------------------------------------------------------------------
        // Client-Side OOXML (.docx) Hyperlinks, Relationships & Bookmarks
        // ---------------------------------------------------------------------

        function registerWordHyperlinkRel(state, safeHref) {
            if (!state) return null;
            if (!Array.isArray(state.hyperlinks)) state.hyperlinks = [];
            if (!state.hyperlinkMap) state.hyperlinkMap = Object.create(null);
            if (typeof state.nextRelId !== "number" || state.nextRelId < 4) state.nextRelId = 4;

            if (Object.prototype.hasOwnProperty.call(state.hyperlinkMap, safeHref)) {
                return state.hyperlinkMap[safeHref];
            }
            const rId = `rId${state.nextRelId++}`;
            state.hyperlinkMap[safeHref] = rId;
            state.hyperlinks.push({ rId, target: safeHref });
            return rId;
        }

        function buildWaveLWordHyperlinkRelsXml(hyperlinks) {
            return (hyperlinks || []).map((h) =>
                `<Relationship Id="${escapeXml(h.rId)}" Type="${WAVE_L_HYPERLINK_REL_TYPE}" Target="${escapeXml(h.target)}" TargetMode="External"/>`
            ).join("");
        }

        function _buildPlainWordFormattedRuns(text, extraBold = false, isDeleted = false) {
            const segments = [];
            const rx = /(`[^`\n]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*]+\*)/g;
            let lastIdx = 0;
            let m;
            while ((m = rx.exec(text)) !== null) {
                if (m.index > lastIdx) {
                    segments.push({ t: text.slice(lastIdx, m.index), bold: extraBold, italic: false, underline: false, code: false });
                }
                const tok = m[0];
                if (tok.startsWith("`")) {
                    segments.push({ t: tok.slice(1, -1), bold: extraBold, italic: false, underline: false, code: true });
                } else if (tok.startsWith("**")) {
                    segments.push({ t: tok.slice(2, -2), bold: true, italic: false, underline: false, code: false });
                } else if (tok.startsWith("__")) {
                    segments.push({ t: tok.slice(2, -2), bold: extraBold, italic: false, underline: true, code: false });
                } else {
                    segments.push({ t: tok.slice(1, -1), bold: extraBold, italic: true, underline: false, code: false });
                }
                lastIdx = m.index + tok.length;
            }
            if (lastIdx < text.length) {
                segments.push({ t: text.slice(lastIdx), bold: extraBold, italic: false, underline: false, code: false });
            }
            if (segments.length === 0) {
                segments.push({ t: "", bold: extraBold, italic: false, underline: false, code: false });
            }
            const tag = isDeleted ? "w:delText" : "w:t";
            return segments.map((seg) => {
                const props = [];
                if (seg.code) {
                    props.push('<w:rFonts w:ascii="JetBrains Mono" w:hAnsi="JetBrains Mono" w:cs="JetBrains Mono"/>');
                    props.push('<w:sz w:val="20"/>');
                    props.push('<w:szCs w:val="20"/>');
                    props.push('<w:shd w:val="clear" w:color="auto" w:fill="EEF2F7"/>');
                }
                if (seg.bold) props.push("<w:b/>");
                if (seg.italic) props.push("<w:i/>");
                if (seg.underline) props.push('<w:u w:val="single"/>');
                const rPr = props.length ? `<w:rPr>${props.join("")}</w:rPr>` : "";
                return `<w:r>${rPr}<${tag} xml:space="preserve">${escapeXml(seg.t)}</${tag}></w:r>`;
            }).join("");
        }

        function buildWaveLWordInlineRunsXml(text, extraBold = false, isDeleted = false, state = null) {
            const src = String(text == null ? "" : text);
            if (!src) {
                return _buildPlainWordFormattedRuns("", extraBold, isDeleted);
            }
            const tokens = tokenizeMarkdownInlineLinks(src);
            const parts = [];
            for (let i = 0; i < tokens.length; i++) {
                const tok = tokens[i];
                if (tok.type === "text" || tok.type === "raw") {
                    parts.push(_buildPlainWordFormattedRuns(tok.text, extraBold, isDeleted));
                } else if (tok.type === "blocked_link") {
                    parts.push(_buildPlainWordFormattedRuns(tok.label, extraBold, isDeleted));
                } else if (tok.type === "link") {
                    if (isDeleted) {
                        parts.push(_buildPlainWordFormattedRuns(tok.label, extraBold, true));
                        continue;
                    }
                    const rPr = `<w:rPr><w:rStyle w:val="Hyperlink"/><w:color w:val="0563C1"/><w:u w:val="single"/>${extraBold ? "<w:b/>" : ""}</w:rPr>`;
                    const runXml = `<w:r>${rPr}<w:t xml:space="preserve">${escapeXml(tok.label)}</w:t></w:r>`;
                    if (tok.kind === "internal") {
                        parts.push(`<w:hyperlink w:anchor="${escapeXml(tok.anchor)}" w:history="1">${runXml}</w:hyperlink>`);
                    } else if (state) {
                        const rId = registerWordHyperlinkRel(state, tok.href);
                        if (rId) {
                            parts.push(`<w:hyperlink r:id="${escapeXml(rId)}" w:history="1">${runXml}</w:hyperlink>`);
                        } else {
                            parts.push(runXml);
                        }
                    } else {
                        parts.push(runXml);
                    }
                }
            }
            return parts.length ? parts.join("") : _buildPlainWordFormattedRuns("", extraBold, isDeleted);
        }

        function buildWaveLWordHeadingXml(level, rawTitle, state) {
            const lvl = level === 1 ? 1 : (level === 2 ? 2 : 3);
            if (state && !state.usedAnchors) state.usedAnchors = new Set();
            const info = extractHeadingWithAnchor(rawTitle, state ? state.usedAnchors : null);
            const bmId = state ? (state.nextBookmarkId = (state.nextBookmarkId || 1), state.nextBookmarkId++) : 1;
            const runsXml = buildWordRunsXml(info.text, false, state);
            return `<w:p><w:pPr><w:pStyle w:val="Heading${lvl}"/></w:pPr>` +
                `<w:bookmarkStart w:id="${bmId}" w:name="${escapeXml(info.anchor)}"/>` +
                `${runsXml}` +
                `<w:bookmarkEnd w:id="${bmId}"/></w:p>`;
        }

        // ---------------------------------------------------------------------
        // Client-Side ODF 1.2 (.odt) Hyperlinks (<text:a>) & Bookmarks
        // ---------------------------------------------------------------------

        function _buildPlainOdtFormattedXml(text) {
            const src = String(text == null ? "" : text);
            const rx = /(`[^`\n]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*]+\*)/g;
            let lastIdx = 0;
            let out = "";
            let m;
            while ((m = rx.exec(src)) !== null) {
                if (m.index > lastIdx) {
                    out += escapeXml(src.slice(lastIdx, m.index));
                }
                const tok = m[0];
                if (tok.startsWith("`")) {
                    out += `<text:span text:style-name="T_Code">${escapeXml(tok.slice(1, -1))}</text:span>`;
                } else if (tok.startsWith("**")) {
                    out += `<text:span text:style-name="T_Bold">${escapeXml(tok.slice(2, -2))}</text:span>`;
                } else if (tok.startsWith("__")) {
                    out += `<text:span text:style-name="T_Underline">${escapeXml(tok.slice(2, -2))}</text:span>`;
                } else {
                    out += `<text:span text:style-name="T_Italic">${escapeXml(tok.slice(1, -1))}</text:span>`;
                }
                lastIdx = m.index + tok.length;
            }
            if (lastIdx < src.length) {
                out += escapeXml(src.slice(lastIdx));
            }
            return out;
        }

        function _buildOdtSegmentWithLinksXml(text) {
            const tokens = tokenizeMarkdownInlineLinks(text);
            return tokens.map((tok) => {
                if (tok.type === "text" || tok.type === "raw") {
                    return _buildPlainOdtFormattedXml(tok.text);
                }
                if (tok.type === "blocked_link") {
                    return escapeXml(tok.label);
                }
                return `<text:a xlink:type="simple" xlink:href="${escapeXml(tok.href)}" text:style-name="T_Link">${escapeXml(tok.label)}</text:a>`;
            }).join("");
        }

        function buildWaveLOdtInlineXml(text, isoDate) {
            const src = String(text == null ? "" : text);
            const defaultAuthor = typeof getActiveAuthorName === "function" ? getActiveAuthorName() : "Author (You)";
            const criticRx = /(\{\+\+[\s\S]*?\+\+\}|\{--[\s\S]*?--\}|\{~~[\s\S]*?~>[\s\S]*?~~\}|\{>>[\s\S]*?<<\})/g;
            let lastIdx = 0;
            let out = "";
            let m;
            while ((m = criticRx.exec(src)) !== null) {
                if (m.index > lastIdx) {
                    out += _buildOdtSegmentWithLinksXml(src.slice(lastIdx, m.index));
                }
                const tok = m[0];
                if (tok.startsWith("{++")) {
                    out += `<text:span text:style-name="T_Ins">${escapeXml(tok.slice(3, -3))}</text:span>`;
                } else if (tok.startsWith("{--")) {
                    out += `<text:span text:style-name="T_Del">${escapeXml(tok.slice(3, -3))}</text:span>`;
                } else if (tok.startsWith("{~~")) {
                    const inner = tok.slice(3, -3);
                    const sep = inner.indexOf("~>");
                    const oldT = sep >= 0 ? inner.slice(0, sep) : inner;
                    const newT = sep >= 0 ? inner.slice(sep + 2) : "";
                    out += `<text:span text:style-name="T_Del">${escapeXml(oldT)}</text:span><text:span text:style-name="T_Ins">${escapeXml(newT)}</text:span>`;
                } else if (tok.startsWith("{>>")) {
                    const parsedC = parseCriticCommentPayload(tok.slice(3, -3), defaultAuthor);
                    out += `<office:annotation><dc:creator>${escapeXml(parsedC.author)}</dc:creator><dc:date>${escapeXml(isoDate)}</dc:date><text:p>${escapeXml(parsedC.text)}</text:p></office:annotation>`;
                }
                lastIdx = m.index + tok.length;
            }
            if (lastIdx < src.length) {
                out += _buildOdtSegmentWithLinksXml(src.slice(lastIdx));
            }
            return out;
        }

        function buildWaveLOdtHeadingXml(level, styleName, rawTitle, isoDate, usedAnchors = null) {
            const info = extractHeadingWithAnchor(rawTitle, usedAnchors);
            return `<text:h text:style-name="${escapeXml(styleName)}" text:outline-level="${level}">` +
                `<text:bookmark text:name="${escapeXml(info.anchor)}"/>` +
                `${buildOdtInlineXml(info.text, isoDate)}</text:h>`;
        }
