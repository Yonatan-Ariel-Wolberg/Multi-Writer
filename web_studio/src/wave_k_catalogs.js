/* ============================================================================
 * Multi-Writer Web Studio — Typography, 509-Symbol & Smart Diagram Catalogs
 * ============================================================================
 * Module:       web_studio/src/wave_k_catalogs.js
 * Layer / Role: Web Studio (Static Frozen Catalogs for InkFlow / Typeset Studio
 *               / Folio Canvas / SlideCraft / FlowSketch / StyleGuard)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+ (zero external CDNs, zero runtime side effects)
 *
 * Purpose:
 *   Declares immutable `Object.freeze()` static catalogs shared across all
 *   Web Studio editors: SIL OFL 1.1 commercial-safe font stacks (including
 *   Hebrew, Rashi & Cursive Ktav/Solitreo scripts), 8–72 pt typography scale,
 *   38 code-block language specifications (10 pt monospace), 509 cross-editor
 *   symbols across 14 categories (incl. Hebrew & Niqqud), 7 FlowSketch diagram
 *   families, SlideCraft transitions, and UK/US StyleGuard spelling pairs.
 *
 * Security & Rootless Invariants:
 *   - Pure frozen data definitions: zero network access, zero dynamic code
 *     evaluation, zero DOM writes, and zero premature HTML script-close tokens.
 *
 * Key Exports (Studio Scope):
 *   - `CODE_BLOCK_FONT_SIZE_PT`, `FONT_SIZE_PT_PRESETS`, `SIL_OFL_FONT_CATALOG`,
 *     `RASHI_HEBREW_FONT_STACK`, `KTAV_HEBREW_FONT_STACK`,
 *     `SOLITREO_HEBREW_FONT_STACK`, `CODE_LANGUAGE_SPECS`
 *   - `CROSS_EDITOR_SYMBOL_GROUPS`, `CROSS_EDITOR_SYMBOL_CATEGORIES`,
 *     `CROSS_EDITOR_SYMBOL_CATALOG`, `SMART_DIAGRAM_FAMILIES`,
 *     `SLIDE_TRANSITION_SPECS`, `SLIDE_REVEAL_MODES`
 * ============================================================================ */
        // =====================================================================
        // Wave K Catalogs: SIL OFL 1.1 Fonts (incl. Hebrew, Rashi, Ktav & Solitreo),
        // 8-72 pt Scale, 38 Code Languages (10 pt monospace), 509 Cross-Editor
        // Symbols (14 Categories incl. Hebrew & Niqqud), 7 Smart Diagram
        // Families, PPTX Slide Transitions & UK/US Spelling Pairs
        // =====================================================================

        const CODE_BLOCK_FONT_SIZE_PT = 10;
        const CODE_BLOCK_LINE_HEIGHT = 1.15;

        const FONT_SIZE_PT_PRESETS = Object.freeze([
            8, 9, 10, 10.5, 11, 12, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 42, 48, 56, 64, 72
        ]);

        const SIL_OFL_FONT_CATALOG = Object.freeze([
            { id: "carlito", name: "Carlito", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Calibri", latexPackage: "carlito", cssFamily: "'Carlito', 'Calibri', 'Segoe UI', sans-serif" },
            { id: "caladea", name: "Caladea", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Cambria", latexPackage: "caladea", cssFamily: "'Caladea', 'Cambria', Georgia, serif" },
            { id: "liberation_serif", name: "Liberation Serif", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Times New Roman", latexPackage: "liberation", cssFamily: "'Liberation Serif', 'Times New Roman', serif" },
            { id: "liberation_sans", name: "Liberation Sans", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Arial", latexPackage: "liberation", cssFamily: "'Liberation Sans', 'Arial', Helvetica, sans-serif" },
            { id: "liberation_mono", name: "Liberation Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Courier New", latexPackage: "liberation", cssFamily: "'Liberation Mono', 'Courier New', monospace" },
            { id: "inter", name: "Inter", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Segoe UI", latexPackage: "inter", cssFamily: "'Inter', 'Segoe UI', system-ui, sans-serif" },
            { id: "ibm_plex_sans", name: "IBM Plex Sans", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Helvetica Neue", latexPackage: "plex", cssFamily: "'IBM Plex Sans', 'Helvetica Neue', sans-serif" },
            { id: "ibm_plex_serif", name: "IBM Plex Serif", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Georgia", latexPackage: "plex", cssFamily: "'IBM Plex Serif', Georgia, serif" },
            { id: "ibm_plex_mono", name: "IBM Plex Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Consolas", latexPackage: "plex", cssFamily: "'IBM Plex Mono', 'Consolas', monospace" },
            { id: "source_serif_4", name: "Source Serif 4", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Palatino", latexPackage: "sourceserifpro", cssFamily: "'Source Serif 4', 'Source Serif Pro', Palatino, serif" },
            { id: "source_sans_3", name: "Source Sans 3", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Myriad Pro", latexPackage: "sourcesanspro", cssFamily: "'Source Sans 3', 'Source Sans Pro', sans-serif" },
            { id: "source_code_pro", name: "Source Code Pro", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Menlo", latexPackage: "sourcecodepro", cssFamily: "'Source Code Pro', Menlo, Consolas, monospace" },
            { id: "eb_garamond", name: "EB Garamond", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Garamond", latexPackage: "ebgaramond", cssFamily: "'EB Garamond', Garamond, Georgia, serif" },
            { id: "libertinus_serif", name: "Libertinus Serif", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Linux Libertine", latexPackage: "libertinus", cssFamily: "'Libertinus Serif', 'Linux Libertine', Georgia, serif" },
            { id: "libertinus_sans", name: "Libertinus Sans", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Linux Biolinum", latexPackage: "libertinus", cssFamily: "'Libertinus Sans', 'Linux Biolinum', sans-serif" },
            { id: "libertinus_math", name: "Libertinus Math", license: "SIL OFL 1.1", commercialSafe: true, category: "Math", officeAlias: "Cambria Math", latexPackage: "libertinus-otf", cssFamily: "'Libertinus Math', 'Cambria Math', serif" },
            { id: "latin_modern_roman", name: "Latin Modern Roman", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Computer Modern", latexPackage: "lmodern", cssFamily: "'Latin Modern Roman', 'Computer Modern', Georgia, serif" },
            { id: "latin_modern_sans", name: "Latin Modern Sans", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "CM Sans", latexPackage: "lmodern", cssFamily: "'Latin Modern Sans', sans-serif" },
            { id: "latin_modern_mono", name: "Latin Modern Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "CM Typewriter", latexPackage: "lmodern", cssFamily: "'Latin Modern Mono', monospace" },
            { id: "stix_two_text", name: "STIX Two Text", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Times", latexPackage: "stix2", cssFamily: "'STIX Two Text', 'Times New Roman', serif" },
            { id: "stix_two_math", name: "STIX Two Math", license: "SIL OFL 1.1", commercialSafe: true, category: "Math", officeAlias: "STIX Math", latexPackage: "stix2", cssFamily: "'STIX Two Math', 'Cambria Math', serif" },
            { id: "jetbrains_mono", name: "JetBrains Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Consolas", latexPackage: "jetbrainsmono", cssFamily: "'JetBrains Mono', Consolas, monospace" },
            { id: "fira_code", name: "Fira Code", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Monaco", latexPackage: "fira", cssFamily: "'Fira Code', Monaco, Consolas, monospace" },
            { id: "noto_sans", name: "Noto Sans", license: "SIL OFL 1.1", commercialSafe: true, category: "Sans-Serif", officeAlias: "Arial Unicode MS", latexPackage: "noto-sans", cssFamily: "'Noto Sans', Arial, sans-serif" },
            { id: "noto_serif", name: "Noto Serif", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Book Antiqua", latexPackage: "noto-serif", cssFamily: "'Noto Serif', Georgia, serif" },
            { id: "noto_sans_mono", name: "Noto Sans Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Lucida Console", latexPackage: "noto-mono", cssFamily: "'Noto Sans Mono', 'Lucida Console', monospace" },
            { id: "noto_rashi_hebrew", name: "Noto Rashi Hebrew", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "Rashi", latexPackage: "fontspec", cssFamily: "'Noto Rashi Hebrew', 'Rashi', 'Guttman Rashi', 'Frank Ruhl Libre', serif", script: "rashi" },
            { id: "gveret_levin", name: "Gveret Levin", license: "SIL OFL 1.1", commercialSafe: true, category: "Cursive", officeAlias: "Cursive Hebrew (Ktav)", latexPackage: "fontspec", cssFamily: "'Gveret Levin', cursive, serif", script: "ktav" },
            { id: "solitreo", name: "Solitreo", license: "SIL OFL 1.1", commercialSafe: true, category: "Cursive", officeAlias: "Sephardic Cursive", latexPackage: "fontspec", cssFamily: "'Solitreo', cursive, serif", script: "solitreo" },
            { id: "noto_serif_hebrew", name: "Noto Serif Hebrew", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "David", latexPackage: "fontspec", cssFamily: "'Noto Serif Hebrew', 'Frank Ruhl Libre', 'Ezra SIL', serif", script: "hebrew" },
            { id: "frank_ruhl_libre", name: "Frank Ruhl Libre", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "FrankRuehl", latexPackage: "fontspec", cssFamily: "'Frank Ruhl Libre', 'Noto Serif Hebrew', 'Ezra SIL', serif", script: "hebrew" },
            { id: "ezra_sil", name: "Ezra SIL", license: "SIL OFL 1.1", commercialSafe: true, category: "Serif", officeAlias: "SBL Hebrew", latexPackage: "fontspec", cssFamily: "'Ezra SIL', 'Noto Serif Hebrew', 'Frank Ruhl Libre', serif", script: "hebrew" }
        ]);

        const RASHI_HEBREW_FONT_STACK = "'Noto Rashi Hebrew', 'Rashi', 'Guttman Rashi', 'Frank Ruhl Libre', serif";
        const KTAV_HEBREW_FONT_STACK = "'Gveret Levin', cursive, serif";
        const SOLITREO_HEBREW_FONT_STACK = "'Solitreo', cursive, serif";

        const CODE_LANGUAGE_SPECS = Object.freeze([
            { id: "python", label: "Python", category: "Scientific", lstListingLang: "Python", fenceTag: "python", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "def compute_f1(tp: int, fp: int, fn: int) -> float:\n    denom = 2 * tp + fp + fn\n    return (2.0 * tp / denom) if denom > 0 else 0.0" },
            { id: "r", label: "R", category: "Scientific", lstListingLang: "R", fenceTag: "r", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "summary_stats <- function(x) {\n  c(mean = mean(x, na.rm = TRUE), sd = sd(x, na.rm = TRUE))\n}" },
            { id: "bash", label: "Bash / Shell", category: "Systems", lstListingLang: "bash", fenceTag: "bash", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "#!/usr/bin/env bash\nset -euo pipefail\nsha256sum docs/index.html index.html" },
            { id: "nextflow", label: "Nextflow DSL2", category: "Bioinformatics", lstListingLang: "Java", fenceTag: "nextflow", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "process CALL_CNV {\n    cpus 4\n    input:\n        tuple val(sample_id), path(bam)\n    output:\n        tuple val(sample_id), path(\"*.vcf.gz\")\n    script:\n    \"\"\"\n    caller --input ${bam} --out ${sample_id}.vcf.gz\n    \"\"\"\n}" },
            { id: "groovy", label: "Groovy", category: "JVM", lstListingLang: "Java", fenceTag: "groovy", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "def cohorts = ['DDD-UK', '1KGP-AFR', 'DDD-Africa']\nprintln cohorts.collect { it.toUpperCase() }" },
            { id: "sql", label: "SQL", category: "Data", lstListingLang: "SQL", fenceTag: "sql", commentPrefix: "--", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "SELECT caller, AVG(f1_score) AS mean_f1\nFROM benchmark_runs\nWHERE cohort = 'DDD-UK'\nGROUP BY caller\nORDER BY mean_f1 DESC;" },
            { id: "javascript", label: "JavaScript", category: "Web", lstListingLang: "Java", fenceTag: "javascript", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "function clampPt(val) {\n    const n = Number(val);\n    return Number.isFinite(n) ? Math.max(6, Math.min(144, n)) : 11;\n}" },
            { id: "typescript", label: "TypeScript", category: "Web", lstListingLang: "Java", fenceTag: "typescript", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "interface MetricRow {\n    readonly sampleId: string;\n    readonly recall: number;\n}" },
            { id: "rust", label: "Rust", category: "Systems", lstListingLang: "C", fenceTag: "rust", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "pub fn jaccard(a: usize, b: usize, inter: usize) -> f64 {\n    let union = a + b - inter;\n    if union == 0 { 0.0 } else { inter as f64 / union as f64 }\n}" },
            { id: "c", label: "C", category: "Systems", lstListingLang: "C", fenceTag: "c", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "#include <stdio.h>\nint main(void) {\n    printf(\"Multi-Writer 10pt Code\\n\");\n    return 0;\n}" },
            { id: "cpp", label: "C++", category: "Systems", lstListingLang: "C++", fenceTag: "cpp", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "#include <vector>\ndouble mean(const std::vector<double>& xs) {\n    double s = 0.0; for (double v : xs) s += v;\n    return xs.empty() ? 0.0 : s / xs.size();\n}" },
            { id: "csharp", label: "C#", category: "Application", lstListingLang: "[Sharp]C", fenceTag: "csharp", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "public record SampleMetric(string Id, double Precision, double Recall);" },
            { id: "java", label: "Java", category: "JVM", lstListingLang: "Java", fenceTag: "java", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "public final class Score {\n    public static double f1(double p, double r) { return (p + r) == 0 ? 0 : 2 * p * r / (p + r); }\n}" },
            { id: "go", label: "Go", category: "Systems", lstListingLang: "C", fenceTag: "go", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "package main\nimport \"fmt\"\nfunc main() { fmt.Println(\"Offline Go Snippet\") }" },
            { id: "julia", label: "Julia", category: "Scientific", lstListingLang: "Python", fenceTag: "julia", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "function harmonic_mean(a::Float64, b::Float64)\n    return (a + b) == 0 ? 0.0 : 2a * b / (a + b)\nend" },
            { id: "matlab", label: "MATLAB / Octave", category: "Scientific", lstListingLang: "Matlab", fenceTag: "matlab", commentPrefix: "%", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "function y = zscore_vec(x)\n    y = (x - mean(x)) ./ std(x);\nend" },
            { id: "perl", label: "Perl", category: "Scripting", lstListingLang: "Perl", fenceTag: "perl", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "use strict; use warnings;\nwhile (<>) { print if /PASS/; }" },
            { id: "ruby", label: "Ruby", category: "Scripting", lstListingLang: "Ruby", fenceTag: "ruby", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "def precision(tp, fp)\n  (tp + fp).zero? ? 0.0 : tp.to_f / (tp + fp)\nend" },
            { id: "php", label: "PHP", category: "Web", lstListingLang: "PHP", fenceTag: "php", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "<?php\nfunction safe_div(float $a, float $b): float { return $b == 0.0 ? 0.0 : $a / $b; }" },
            { id: "swift", label: "Swift", category: "Application", lstListingLang: "C", fenceTag: "swift", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "func clamp(_ x: Double, lo: Double, hi: Double) -> Double {\n    min(max(x, lo), hi)\n}" },
            { id: "kotlin", label: "Kotlin", category: "JVM", lstListingLang: "Java", fenceTag: "kotlin", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "data class Interval(val chrom: String, val start: Int, val end: Int)" },
            { id: "scala", label: "Scala", category: "JVM", lstListingLang: "Java", fenceTag: "scala", commentPrefix: "//", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "case class Variant(chrom: String, pos: Long, svtype: String)" },
            { id: "haskell", label: "Haskell", category: "Functional", lstListingLang: "Haskell", fenceTag: "haskell", commentPrefix: "--", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "harmonic :: Double -> Double -> Double\nharmonic p r = if p + r == 0 then 0 else 2 * p * r / (p + r)" },
            { id: "ocaml", label: "OCaml", category: "Functional", lstListingLang: "Caml", fenceTag: "ocaml", commentPrefix: "(*", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "let f1 p r = if p +. r = 0.0 then 0.0 else 2.0 *. p *. r /. (p +. r)" },
            { id: "fortran", label: "Fortran", category: "Scientific", lstListingLang: "Fortran", fenceTag: "fortran", commentPrefix: "!", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "program hello\n    implicit none\n    print *, 'Scientific Fortran 90'\nend program hello" },
            { id: "lua", label: "Lua", category: "Scripting", lstListingLang: "Lua", fenceTag: "lua", commentPrefix: "--", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "local function lerp(a, b, t)\n    return a + (b - a) * t\nend" },
            { id: "powershell", label: "PowerShell", category: "Systems", lstListingLang: "bash", fenceTag: "powershell", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "Get-FileHash -Algorithm SHA256 docs\\index.html | Format-List" },
            { id: "dockerfile", label: "Dockerfile", category: "DevOps", lstListingLang: "bash", fenceTag: "dockerfile", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "FROM python:3.12-slim\nWORKDIR /app\nCOPY . /app\nCMD [\"python3\", \"scripts/build_web_studio.py\", \"--check\"]" },
            { id: "yaml", label: "YAML", category: "Config", lstListingLang: "bash", fenceTag: "yaml", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "pipeline:\n  name: multi-writer\n  airgap: true\n  code_font_pt: 10" },
            { id: "json", label: "JSON", category: "Data", lstListingLang: "Java", fenceTag: "json", commentPrefix: "", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "{\n  \"studio\": \"Multi-Writer\",\n  \"offline\": true,\n  \"codeFontSizePt\": 10\n}" },
            { id: "toml", label: "TOML", category: "Config", lstListingLang: "bash", fenceTag: "toml", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "[project]\nname = \"multi-writer\"\nrequires-python = \">=3.10\"" },
            { id: "xml", label: "XML", category: "Markup", lstListingLang: "XML", fenceTag: "xml", commentPrefix: "<!--", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "<w:rPr>\n  <w:rFonts w:ascii=\"JetBrains Mono\" w:hAnsi=\"JetBrains Mono\"/>\n  <w:sz w:val=\"20\"/>\n</w:rPr>" },
            { id: "html", label: "HTML", category: "Markup", lstListingLang: "HTML", fenceTag: "html", commentPrefix: "<!--", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "<figure>\n  <figcaption>Offline Vector Output</figcaption>\n</figure>" },
            { id: "css", label: "CSS", category: "Web", lstListingLang: "HTML", fenceTag: "css", commentPrefix: "/*", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "pre.mw-code-block {\n    font-size: 10pt;\n    line-height: 1.15;\n    white-space: pre;\n}" },
            { id: "latex", label: "LaTeX", category: "Academic", lstListingLang: "TeX", fenceTag: "latex", commentPrefix: "%", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "\\begin{equation}\n    F_1 = \\frac{2 \\cdot \\mathrm{TP}}{2 \\cdot \\mathrm{TP} + \\mathrm{FP} + \\mathrm{FN}}\n\\end{equation}" },
            { id: "markdown", label: "Markdown", category: "Markup", lstListingLang: "TeX", fenceTag: "markdown", commentPrefix: "", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "# Results\n\n- **Sensitivity:** 94.2%\n- **Precision:** 91.8%" },
            { id: "snakemake", label: "Snakemake", category: "Bioinformatics", lstListingLang: "Python", fenceTag: "snakemake", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "rule index_bam:\n    input: \"{sample}.bam\"\n    output: \"{sample}.bam.bai\"\n    shell: \"samtools index {input}\"" },
            { id: "awk", label: "AWK", category: "Systems", lstListingLang: "Awk", fenceTag: "awk", commentPrefix: "#", fontSizePt: CODE_BLOCK_FONT_SIZE_PT, sample: "BEGIN { FS = \"\\t\"; sum = 0 }\nNR > 1 { sum += $3 }\nEND { printf \"Total: %.2f\\n\", sum }" }
        ]);

        // Unified 500+ (509) 14-Category Cross-Editor Symbol Catalog (incl. Hebrew & Niqqud)
        const CROSS_EDITOR_SYMBOL_GROUPS = Object.freeze([
            {
                category: "Greek Lowercase",
                items: [
                    ["α", "\\alpha", "alpha"], ["β", "\\beta", "beta"], ["γ", "\\gamma", "gamma"],
                    ["δ", "\\delta", "delta"], ["ε", "\\epsilon", "epsilon"], ["ϵ", "\\varepsilon", "varepsilon"],
                    ["ζ", "\\zeta", "zeta"], ["η", "\\eta", "eta"], ["θ", "\\theta", "theta"],
                    ["ϑ", "\\vartheta", "vartheta"], ["ι", "\\iota", "iota"], ["κ", "\\kappa", "kappa"],
                    ["ϰ", "\\varkappa", "varkappa"], ["λ", "\\lambda", "lambda"], ["μ", "\\mu", "mu"],
                    ["ν", "\\nu", "nu"], ["ξ", "\\xi", "xi"], ["ο", "o", "omicron"],
                    ["π", "\\pi", "pi"], ["ϖ", "\\varpi", "varpi"], ["ρ", "\\rho", "rho"],
                    ["ϱ", "\\varrho", "varrho"], ["σ", "\\sigma", "sigma"], ["ς", "\\varsigma", "varsigma"],
                    ["τ", "\\tau", "tau"], ["υ", "\\upsilon", "upsilon"], ["φ", "\\phi", "phi"],
                    ["ϕ", "\\varphi", "varphi"], ["χ", "\\chi", "chi"], ["ψ", "\\psi", "psi"],
                    ["ω", "\\omega", "omega"]
                ]
            },
            {
                category: "Greek Uppercase",
                items: [
                    ["Α", "A", "Alpha"], ["Β", "B", "Beta"], ["Γ", "\\Gamma", "Gamma"],
                    ["Δ", "\\Delta", "Delta"], ["Ε", "E", "Epsilon"], ["Ζ", "Z", "Zeta"],
                    ["Η", "H", "Eta"], ["Θ", "\\Theta", "Theta"], ["Ι", "I", "Iota"],
                    ["Κ", "K", "Kappa"], ["Λ", "\\Lambda", "Lambda"], ["Μ", "M", "Mu"],
                    ["Ν", "N", "Nu"], ["Ξ", "\\Xi", "Xi"], ["Ο", "O", "Omicron"],
                    ["Π", "\\Pi", "Pi"], ["Ρ", "P", "Rho"], ["Σ", "\\Sigma", "Sigma"],
                    ["Τ", "T", "Tau"], ["Υ", "\\Upsilon", "Upsilon"], ["Φ", "\\Phi", "Phi"],
                    ["Χ", "X", "Chi"], ["Ψ", "\\Psi", "Psi"], ["Ω", "\\Omega", "Omega"],
                    ["Ϝ", "\\digamma", "Digamma"]
                ]
            },
            {
                category: "Arithmetic & Algebra",
                items: [
                    ["±", "\\pm", "plus-minus"], ["∓", "\\mp", "minus-plus"], ["×", "\\times", "multiplication times"],
                    ["÷", "\\div", "division"], ["·", "\\cdot", "center dot"], ["∗", "\\ast", "asterisk operator"],
                    ["⋆", "\\star", "star operator"], ["∘", "\\circ", "ring composition"], ["∙", "\\bullet", "bullet operator"],
                    ["√", "\\sqrt{}", "square root"], ["∛", "\\sqrt[3]{}", "cube root"], ["∜", "\\sqrt[4]{}", "fourth root"],
                    ["∞", "\\infty", "infinity"], ["∝", "\\propto", "proportional to"], ["∣", "\\mid", "divides"],
                    ["∤", "\\nmid", "does not divide"], ["⊕", "\\oplus", "direct sum oplus"], ["⊖", "\\ominus", "circled minus"],
                    ["⊗", "\\otimes", "tensor product otimes"], ["⊘", "\\oslash", "circled slash"], ["⊙", "\\odot", "circled dot"],
                    ["†", "\\dagger", "dagger adjoint"], ["‡", "\\ddagger", "double dagger"], ["′", "'", "prime"],
                    ["″", "''", "double prime"], ["‴", "'''", "triple prime"], ["⌊", "\\lfloor", "left floor"],
                    ["⌋", "\\rfloor", "right floor"], ["⌈", "\\lceil", "left ceiling"], ["⌉", "\\rceil", "right ceiling"],
                    ["⟨", "\\langle", "left angle bracket"], ["⟩", "\\rangle", "right angle bracket"], ["‖", "\\|", "double norm bar"],
                    ["!", "!", "factorial"],
                    ["½", "\\frac{1}{2}", "one half"], ["⅓", "\\frac{1}{3}", "one third"], ["⅔", "\\frac{2}{3}", "two thirds"],
                    ["¼", "\\frac{1}{4}", "one quarter"], ["¾", "\\frac{3}{4}", "three quarters"], ["⅕", "\\frac{1}{5}", "one fifth"],
                    ["⅖", "\\frac{2}{5}", "two fifths"], ["⅗", "\\frac{3}{5}", "three fifths"], ["⅘", "\\frac{4}{5}", "four fifths"],
                    ["⅙", "\\frac{1}{6}", "one sixth"], ["⅚", "\\frac{5}{6}", "five sixths"], ["⅐", "\\frac{1}{7}", "one seventh"],
                    ["⅛", "\\frac{1}{8}", "one eighth"], ["⅜", "\\frac{3}{8}", "three eighths"], ["⅝", "\\frac{5}{8}", "five eighths"],
                    ["⅞", "\\frac{7}{8}", "seven eighths"], ["⅑", "\\frac{1}{9}", "one ninth"], ["⅒", "\\frac{1}{10}", "one tenth"]
                ]
            },
            {
                category: "Relations & Comparisons",
                items: [
                    ["≠", "\\neq", "not equal"], ["≈", "\\approx", "approximately equal"], ["≡", "\\equiv", "identically equivalent"],
                    ["≢", "\\not\\equiv", "not equivalent"], ["≅", "\\cong", "congruent"], ["≇", "\\ncong", "not congruent"],
                    ["∼", "\\sim", "tilde similar"], ["≃", "\\simeq", "asymptotically equal"], ["≍", "\\asymp", "asymptotic"],
                    ["≤", "\\leq", "less than or equal"], ["≥", "\\geq", "greater than or equal"], ["≦", "\\leqq", "less over equal"],
                    ["≧", "\\geqq", "greater over equal"], ["≪", "\\ll", "much less than"], ["≫", "\\gg", "much greater than"],
                    ["⋘", "\\lll", "very much less"], ["⋙", "\\ggg", "very much greater"], ["≺", "\\prec", "precedes"],
                    ["≻", "\\succ", "succeeds"], ["≼", "\\preceq", "precedes or equal"], ["≽", "\\succeq", "succeeds or equal"],
                    ["≜", "\\triangleq", "defined equal triangle"], ["≝", "\\stackrel{\\mathrm{def}}{=}", "equal by definition"],
                    ["≔", "\\coloneqq", "colon equals assign"], ["≕", "\\eqqcolon", "equals colon"], ["≟", "\\stackrel{?}{=}", "questioned equal"],
                    ["≐", "\\doteq", "approaches limit dot equal"], ["⊢", "\\vdash", "proves turnstile"], ["⊣", "\\dashv", "left turnstile"],
                    ["⊨", "\\models", "models entails"], ["⊭", "\\nvDash", "does not model"], ["⋈", "\\bowtie", "natural join bowtie"],
                    ["⌣", "\\smile", "smile relation"], ["⌢", "\\frown", "frown relation"], ["≏", "\\bumpeq", "bumpy equal"],
                    ["≎", "\\Bumpeq", "geometrically equivalent"]
                ]
            },
            {
                category: "Calculus & Analysis",
                items: [
                    ["∂", "\\partial", "partial derivative"], ["∇", "\\nabla", "nabla del gradient"], ["∆", "\\Delta", "Laplace increment"],
                    ["∫", "\\int", "integral"], ["∬", "\\iint", "double integral"], ["∭", "\\iiint", "triple integral"],
                    ["∮", "\\oint", "contour line integral"], ["∯", "\\oiint", "closed surface integral"], ["∰", "\\oiiint", "closed volume integral"],
                    ["∑", "\\sum", "summation sigma"], ["∏", "\\prod", "product pi"], ["∐", "\\coprod", "coproduct"],
                    ["lim", "\\lim_{x \\to \\infty}", "limit"], ["sup", "\\sup", "supremum"], ["inf", "\\inf", "infimum"],
                    ["arg", "\\arg", "argument"], ["det", "\\det", "determinant"], ["tr", "\\operatorname{tr}", "matrix trace"],
                    ["ℜ", "\\Re", "real part"], ["ℑ", "\\Im", "imaginary part"], ["℘", "\\wp", "Weierstrass p"],
                    ["ℓ", "\\ell", "script small l"], ["ℏ", "\\hbar", "reduced Planck hbar"], ["ℵ", "\\aleph", "aleph cardinal"],
                    ["ℶ", "\\beth", "beth cardinal"], ["ℷ", "\\gimel", "gimel cardinal"], ["ℸ", "\\daleth", "daleth cardinal"],
                    ["ℯ", "\\mathrm{e}", "Euler number e"], ["𝒾", "\\mathrm{i}", "imaginary unit i"], ["□", "\\Box", "d'Alembertian box"],
                    ["⋄", "\\diamond", "diamond operator"], ["∗", "\\star", "convolution star"]
                ]
            },
            {
                category: "Set Theory & Logic",
                items: [
                    ["∈", "\\in", "element of"], ["∉", "\\notin", "not element of"], ["∋", "\\ni", "contains as member"],
                    ["∌", "\\not\\ni", "does not contain"], ["⊂", "\\subset", "proper subset"], ["⊃", "\\supset", "proper superset"],
                    ["⊆", "\\subseteq", "subset or equal"], ["⊇", "\\supseteq", "superset or equal"], ["⊄", "\\not\\subset", "not subset"],
                    ["⊅", "\\not\\supset", "not superset"], ["⊈", "\\nsubseteq", "not subset or equal"], ["⊉", "\\nsupseteq", "not superset or equal"],
                    ["⊊", "\\subsetneq", "strict subsetneq"], ["⊋", "\\supsetneq", "strict supsetneq"], ["∪", "\\cup", "set union"],
                    ["∩", "\\cap", "set intersection"], ["⋃", "\\bigcup", "indexed union"], ["⋂", "\\bigcap", "indexed intersection"],
                    ["∅", "\\emptyset", "empty set"], ["⌀", "\\varnothing", "var empty set"], ["∖", "\\setminus", "set difference"],
                    ["⊔", "\\sqcup", "square union"], ["⊓", "\\sqcap", "square intersection"], ["∀", "\\forall", "for all universal"],
                    ["∃", "\\exists", "there exists"], ["∄", "\\nexists", "does not exist"], ["¬", "\\neg", "logical negation not"],
                    ["∧", "\\land", "logical and conjunction"], ["∨", "\\lor", "logical or disjunction"], ["⊻", "\\veebar", "exclusive or xor"],
                    ["⊤", "\\top", "tautology true top"], ["⊥", "\\bot", "contradiction false bot"], ["∴", "\\therefore", "therefore"],
                    ["∵", "\\because", "because"]
                ]
            },
            {
                category: "Arrows & Mappings",
                items: [
                    ["←", "\\leftarrow", "left arrow"], ["→", "\\rightarrow", "right arrow"], ["↑", "\\uparrow", "up arrow"],
                    ["↓", "\\downarrow", "down arrow"], ["↔", "\\leftrightarrow", "left right arrow"], ["↕", "\\updownarrow", "up down arrow"],
                    ["⇐", "\\Leftarrow", "double left arrow"], ["⇒", "\\Rightarrow", "implies double right"], ["⇑", "\\Uparrow", "double up arrow"],
                    ["⇓", "\\Downarrow", "double down arrow"], ["⇔", "\\Leftrightarrow", "iff double arrow"], ["⇕", "\\Updownarrow", "double up down"],
                    ["↦", "\\mapsto", "maps to"], ["↪", "\\hookrightarrow", "hook right injection"], ["↩", "\\hookleftarrow", "hook left"],
                    ["⟶", "\\longrightarrow", "long right arrow"], ["⟵", "\\longleftarrow", "long left arrow"], ["⟷", "\\longleftrightarrow", "long left right"],
                    ["⟹", "\\Longrightarrow", "long implies"], ["⟸", "\\Longleftarrow", "long implied by"], ["⟺", "\\Longleftrightarrow", "long iff"],
                    ["↗", "\\nearrow", "northeast arrow"], ["↘", "\\searrow", "southeast arrow"], ["↙", "\\swarrow", "southwest arrow"],
                    ["↖", "\\nwarrow", "northwest arrow"], ["⇀", "\\rightharpoonup", "right harpoon up"], ["⇁", "\\rightharpoondown", "right harpoon down"],
                    ["↼", "\\leftharpoonup", "left harpoon up"], ["↽", "\\leftharpoondown", "left harpoon down"], ["⇌", "\\rightleftharpoons", "equilibrium harpoons"],
                    ["⇄", "\\rightleftarrows", "right over left arrows"], ["⇆", "\\leftrightarrows", "left over right arrows"], ["↠", "\\twoheadrightarrow", "surjection twohead"],
                    ["↣", "\\rightarrowtail", "injection tail arrow"]
                ]
            },
            {
                category: "Geometry & Number Sets",
                items: [
                    ["ℕ", "\\mathbb{N}", "natural numbers N"], ["ℤ", "\\mathbb{Z}", "integers Z"], ["ℚ", "\\mathbb{Q}", "rationals Q"],
                    ["ℝ", "\\mathbb{R}", "real numbers R"], ["ℂ", "\\mathbb{C}", "complex numbers C"], ["ℙ", "\\mathbb{P}", "probability primes P"],
                    ["ℍ", "\\mathbb{H}", "quaternions H"], ["𝔽", "\\mathbb{F}", "finite field F"], ["𝔼", "\\mathbb{E}", "expectation E"],
                    ["𝕍", "\\mathbb{V}", "variance V"], ["𝕀", "\\mathbb{I}", "indicator I"], ["∠", "\\angle", "angle"],
                    ["∡", "\\measuredangle", "measured angle"], ["∢", "\\sphericalangle", "spherical angle"], ["∟", "\\rightangle", "right angle"],
                    ["⊥", "\\perp", "perpendicular orthogonal"], ["∥", "\\parallel", "parallel"], ["∦", "\\nparallel", "not parallel"],
                    ["△", "\\triangle", "triangle"], ["▽", "\\triangledown", "inverted triangle"], ["◁", "\\triangleleft", "left triangle"],
                    ["▷", "\\triangleright", "right triangle"], ["◇", "\\lozenge", "lozenge diamond"], ["○", "\\bigcirc", "circle"],
                    ["●", "\\bullet", "filled circle"], ["■", "\\blacksquare", "QED tombstone"], ["□", "\\square", "hollow square QED"],
                    ["★", "\\bigstar", "five-point star"], ["°", "^\\circ", "degree"], ["⌀", "\\diameter", "diameter"],
                    ["≅", "\\cong", "geometric congruence"], ["∼", "\\sim", "geometric similarity"]
                ]
            },
            {
                category: "Statistics & Probability",
                items: [
                    ["x̄", "\\bar{x}", "sample mean x-bar"], ["x̂", "\\hat{x}", "estimator x-hat"], ["ỹ", "\\tilde{y}", "median y-tilde"],
                    ["μ", "\\mu", "population mean mu"], ["σ", "\\sigma", "standard deviation sigma"], ["σ²", "\\sigma^2", "variance sigma squared"],
                    ["ρ", "\\rho", "Pearson correlation rho"], ["τ", "\\tau", "Kendall tau"], ["χ²", "\\chi^2", "chi-squared statistic"],
                    ["F", "F", "F-statistic"], ["p", "p", "p-value"], ["R²", "R^2", "coefficient of determination"],
                    ["α", "\\alpha", "significance level alpha"], ["β", "\\beta", "type II error beta"], ["λ", "\\lambda", "Poisson rate lambda"],
                    ["θ", "\\theta", "parameter theta"], ["θ̂", "\\hat{\\theta}", "MLE theta-hat"], ["η²", "\\eta^2", "effect size eta squared"],
                    ["κ", "\\kappa", "Cohen kappa"], ["ν", "\\nu", "degrees of freedom nu"], ["Φ", "\\Phi", "normal CDF Phi"],
                    ["ϕ", "\\phi", "normal PDF phi"], ["⫫", "\\perp\\!\\!\\!\\perp", "statistically independent"], ["∼", "\\sim", "distributed as"],
                    ["Pr", "\\Pr", "probability Pr"], ["Var", "\\operatorname{Var}", "variance Var"], ["Cov", "\\operatorname{Cov}", "covariance Cov"],
                    ["Corr", "\\operatorname{Corr}", "correlation Corr"]
                ]
            },
            {
                category: "Physics, Chemistry & Units",
                items: [
                    ["Å", "\\text{\\AA}", "Angstrom"], ["℃", "^\\circ\\mathrm{C}", "degrees Celsius"], ["℉", "^\\circ\\mathrm{F}", "degrees Fahrenheit"],
                    ["Ω", "\\Omega", "Ohm resistance"], ["µ", "\\mu", "micro prefix"], ["ℏ", "\\hbar", "reduced Planck constant"],
                    ["⇌", "\\rightleftharpoons", "reversible reaction"], ["→", "\\rightarrow", "yields reaction"], ["↑", "\\uparrow", "gas evolved"],
                    ["↓", "\\downarrow", "precipitate formed"], ["⦵", "\\ominus", "standard state plimsoll"], ["°", "^\\circ", "angular degree"],
                    ["⁰", "^0", "superscript 0"], ["¹", "^1", "superscript 1"], ["²", "^2", "superscript 2"],
                    ["³", "^3", "superscript 3"], ["⁴", "^4", "superscript 4"], ["⁵", "^5", "superscript 5"],
                    ["⁶", "^6", "superscript 6"], ["⁷", "^7", "superscript 7"], ["⁸", "^8", "superscript 8"],
                    ["⁹", "^9", "superscript 9"], ["⁺", "^+", "cation charge plus"], ["⁻", "^-", "anion charge minus"],
                    ["₀", "_0", "subscript 0"], ["₁", "_1", "subscript 1"], ["₂", "_2", "subscript 2"],
                    ["₃", "_3", "subscript 3"], ["₄", "_4", "subscript 4"], ["₅", "_5", "subscript 5"],
                    ["₆", "_6", "subscript 6"], ["₇", "_7", "subscript 7"], ["₈", "_8", "subscript 8"],
                    ["₉", "_9", "subscript 9"], ["₊", "_+", "subscript plus"], ["₋", "_-", "subscript minus"],
                    ["₌", "_=", "subscript equals"], ["⁼", "^=", "superscript equals"], ["♀", "\\female", "female sex symbol XX"],
                    ["♂", "\\male", "male sex symbol XY"], ["🧬", "\\text{DNA}", "DNA double helix"], ["🔬", "\\text{assay}", "microscope assay"],
                    ["⚛", "\\text{atom}", "atom symbol"], ["☢", "\\text{rad}", "radioactive hazard"]
                ]
            },
            {
                category: "Typography & Editorial",
                items: [
                    ["—", "---", "em dash"], ["–", "--", "en dash"], ["…", "\\ldots", "horizontal ellipsis"],
                    ["⋯", "\\cdots", "centered ellipsis"], ["⋮", "\\vdots", "vertical ellipsis"], ["⋱", "\\ddots", "diagonal ellipsis"],
                    ["§", "\\S", "section sign"], ["¶", "\\P", "pilcrow paragraph"], ["©", "\\copyright", "copyright"],
                    ["®", "\\textregistered", "registered trademark"], ["™", "\\texttrademark", "trademark"], ["℗", "\\textcircled{P}", "sound recording"],
                    ["«", "\\guillemotleft", "left guillemet"], ["»", "\\guillemotright", "right guillemet"], ["‹", "\\guilsinglleft", "single left guillemet"],
                    ["›", "\\guilsinglright", "single right guillemet"], ["“", "``", "left double quote"], ["”", "''", "right double quote"],
                    ["‘", "`", "left single quote"], ["’", "'", "right single quote"], ["•", "\\textbullet", "editorial bullet"],
                    ["№", "\\textnumero", "numero sign"], ["※", "\\textreferencemark", "reference mark"], ["⁂", "\\textasterism", "asterism"],
                    ["‽", "\\textinterrobang", "interrobang"], ["¡", "!`", "inverted exclamation"], ["¿", "?`", "inverted question"],
                    ["‰", "\\textperthousand", "per mille"], ["‱", "\\textpertenthousand", "basis point per myriad"], ["†", "\\textdagger", "footnote dagger"],
                    ["‡", "\\textdaggerdbl", "footnote double dagger"], ["‾", "\\overline{\\ }", "overline"]
                ]
            },
            {
                category: "Currency, Badges & Technical",
                items: [
                    ["$", "\\$", "US Dollar"], ["€", "\\texteuro", "Euro"], ["£", "\\pounds", "British Pound Sterling"],
                    ["¥", "\\textyen", "Japanese Yen / Yuan"], ["¢", "\\textcent", "Cent"], ["₹", "\\text{INR}", "Indian Rupee"],
                    ["₽", "\\text{RUB}", "Russian Ruble"], ["₩", "\\text{KRW}", "Korean Won"], ["₿", "\\text{BTC}", "Bitcoin"],
                    ["₪", "\\text{ILS}", "Israeli Shekel"], ["₴", "\\text{UAH}", "Ukrainian Hryvnia"], ["₦", "\\text{NGN}", "Nigerian Naira"],
                    ["₫", "\\text{VND}", "Vietnamese Dong"], ["₱", "\\text{PHP}", "Philippine Peso"], ["฿", "\\text{THB}", "Thai Baht"],
                    ["₺", "\\text{TRY}", "Turkish Lira"], ["R", "\\text{ZAR}", "South African Rand"], ["CHF", "\\text{CHF}", "Swiss Franc"],
                    ["✓", "\\checkmark", "checkmark"], ["✔", "\\checkmark", "heavy checkmark"], ["✕", "\\times", "multiplication X"],
                    ["✖", "\\times", "heavy X"], ["✗", "\\text{\\ding{55}}", "ballot X"], ["✘", "\\text{\\ding{56}}", "heavy ballot X"],
                    ["⚑", "\\text{flag}", "flag marker"], ["⚠", "\\text{warn}", "warning triangle"], ["ℹ", "\\text{info}", "information icon"],
                    ["⌘", "\\text{Cmd}", "command key"], ["⌥", "\\text{Opt}", "option key"], ["⇧", "\\text{Shift}", "shift key"],
                    ["⌃", "\\text{Ctrl}", "control key"], ["⏎", "\\text{Enter}", "return key"], ["⌫", "\\text{Del}", "backspace key"]
                ]
            },
            {
                category: "Hebrew Letters & Punctuation",
                script: "hebrew",
                dir: "rtl",
                items: [
                    ["\u05D0", "\\texthebrew{\u05D0}", "Hebrew Alef", { keywords: "alef aleph hebrew letter rtl" }],
                    ["\u05D1", "\\texthebrew{\u05D1}", "Hebrew Bet", { keywords: "bet vet beth hebrew letter rtl" }],
                    ["\u05D2", "\\texthebrew{\u05D2}", "Hebrew Gimel", { keywords: "gimel gimmel hebrew letter rtl" }],
                    ["\u05D3", "\\texthebrew{\u05D3}", "Hebrew Dalet", { keywords: "dalet daled daleth hebrew letter rtl" }],
                    ["\u05D4", "\\texthebrew{\u05D4}", "Hebrew He", { keywords: "he hey heh hebrew letter rtl" }],
                    ["\u05D5", "\\texthebrew{\u05D5}", "Hebrew Vav", { keywords: "vav waw hebrew letter rtl" }],
                    ["\u05D6", "\\texthebrew{\u05D6}", "Hebrew Zayin", { keywords: "zayin zain hebrew letter rtl" }],
                    ["\u05D7", "\\texthebrew{\u05D7}", "Hebrew Chet", { keywords: "chet het cheth heth hebrew letter rtl" }],
                    ["\u05D8", "\\texthebrew{\u05D8}", "Hebrew Tet", { keywords: "tet teth hebrew letter rtl" }],
                    ["\u05D9", "\\texthebrew{\u05D9}", "Hebrew Yod", { keywords: "yod yud yodh hebrew letter rtl" }],
                    ["\u05DB", "\\texthebrew{\u05DB}", "Hebrew Kaf", { keywords: "kaf kaph khaf chaf hebrew letter rtl" }],
                    ["\u05DC", "\\texthebrew{\u05DC}", "Hebrew Lamed", { keywords: "lamed lamedh hebrew letter rtl" }],
                    ["\u05DE", "\\texthebrew{\u05DE}", "Hebrew Mem", { keywords: "mem hebrew letter rtl" }],
                    ["\u05E0", "\\texthebrew{\u05E0}", "Hebrew Nun", { keywords: "nun hebrew letter rtl" }],
                    ["\u05E1", "\\texthebrew{\u05E1}", "Hebrew Samekh", { keywords: "samekh samech hebrew letter rtl" }],
                    ["\u05E2", "\\texthebrew{\u05E2}", "Hebrew Ayin", { keywords: "ayin ain hebrew letter rtl" }],
                    ["\u05E4", "\\texthebrew{\u05E4}", "Hebrew Pe", { keywords: "pe pey fe fey hebrew letter rtl" }],
                    ["\u05E6", "\\texthebrew{\u05E6}", "Hebrew Tsadi", { keywords: "tsadi tzadi tsade tzade hebrew letter rtl" }],
                    ["\u05E7", "\\texthebrew{\u05E7}", "Hebrew Qof", { keywords: "qof kof qoph kuf hebrew letter rtl" }],
                    ["\u05E8", "\\texthebrew{\u05E8}", "Hebrew Resh", { keywords: "resh hebrew letter rtl" }],
                    ["\u05E9", "\\texthebrew{\u05E9}", "Hebrew Shin", { keywords: "shin sin hebrew letter rtl" }],
                    ["\u05EA", "\\texthebrew{\u05EA}", "Hebrew Tav", { keywords: "tav taf taw thav hebrew letter rtl" }],
                    ["\u05DA", "\\texthebrew{\u05DA}", "Hebrew Final Kaf (Kaf Sofit)", { keywords: "kaf sofit final khaf hebrew letter rtl" }],
                    ["\u05DD", "\\texthebrew{\u05DD}", "Hebrew Final Mem (Mem Sofit)", { keywords: "mem sofit final hebrew letter rtl" }],
                    ["\u05DF", "\\texthebrew{\u05DF}", "Hebrew Final Nun (Nun Sofit)", { keywords: "nun sofit final hebrew letter rtl" }],
                    ["\u05E3", "\\texthebrew{\u05E3}", "Hebrew Final Pe (Pe Sofit)", { keywords: "pe fe sofit final hebrew letter rtl" }],
                    ["\u05E5", "\\texthebrew{\u05E5}", "Hebrew Final Tsadi (Tsadi Sofit)", { keywords: "tsadi tzadi sofit final hebrew letter rtl" }],
                    ["\u05F3", "\\texthebrew{\u05F3}", "Hebrew Geresh", { keywords: "geresh punctuation apostrophe abbreviation hebrew rtl" }],
                    ["\u05F4", "\\texthebrew{\u05F4}", "Hebrew Gershayim", { keywords: "gershayim punctuation acronym gematria hebrew rtl" }],
                    ["\u05BE", "\\texthebrew{\u05BE}", "Hebrew Maqaf", { keywords: "maqaf makaf hyphen dash punctuation hebrew rtl" }],
                    ["\u05C3", "\\texthebrew{\u05C3}", "Hebrew Sof Pasuq", { keywords: "sof pasuq punctuation verse end colon hebrew rtl" }],
                    ["\u20AA", "\\texthebrew{\u20AA}", "Israeli New Shekel", { keywords: "shekel sheqel nis ils currency hebrew" }]
                ]
            },
            {
                category: "Hebrew Vowelisation (Niqqud & Vocalised)",
                script: "hebrew",
                dir: "rtl",
                items: [
                    // 16 standalone combining Niqqud / Dagesh / Shin-Sin / Rafe / Meteg marks
                    ["\u05B0", "\\char\"05B0", "Niqqud Shva (combining)", { combining: true, displayChar: "\u25CC\u05B0", keywords: "niqqud nikud shva sheva vowel combining mark hebrew" }],
                    ["\u05B1", "\\char\"05B1", "Niqqud Chataf Segol (combining)", { combining: true, displayChar: "\u25CC\u05B1", keywords: "niqqud nikud chataf hataf segol vowel combining mark hebrew" }],
                    ["\u05B2", "\\char\"05B2", "Niqqud Chataf Patach (combining)", { combining: true, displayChar: "\u25CC\u05B2", keywords: "niqqud nikud chataf hataf patach patah vowel combining mark hebrew" }],
                    ["\u05B3", "\\char\"05B3", "Niqqud Chataf Kamatz (combining)", { combining: true, displayChar: "\u25CC\u05B3", keywords: "niqqud nikud chataf hataf kamatz qamats vowel combining mark hebrew" }],
                    ["\u05B4", "\\char\"05B4", "Niqqud Chirik (combining)", { combining: true, displayChar: "\u25CC\u05B4", keywords: "niqqud nikud chirik hiriq vowel combining mark hebrew" }],
                    ["\u05B5", "\\char\"05B5", "Niqqud Tzere (combining)", { combining: true, displayChar: "\u25CC\u05B5", keywords: "niqqud nikud tzere tsere vowel combining mark hebrew" }],
                    ["\u05B6", "\\char\"05B6", "Niqqud Segol (combining)", { combining: true, displayChar: "\u25CC\u05B6", keywords: "niqqud nikud segol vowel combining mark hebrew" }],
                    ["\u05B7", "\\char\"05B7", "Niqqud Patach (combining)", { combining: true, displayChar: "\u25CC\u05B7", keywords: "niqqud nikud patach patah vowel combining mark hebrew" }],
                    ["\u05B8", "\\char\"05B8", "Niqqud Kamatz (combining)", { combining: true, displayChar: "\u25CC\u05B8", keywords: "niqqud nikud kamatz qamats vowel combining mark hebrew" }],
                    ["\u05B9", "\\char\"05B9", "Niqqud Cholam (combining)", { combining: true, displayChar: "\u25CC\u05B9", keywords: "niqqud nikud cholam holam vowel combining mark hebrew" }],
                    ["\u05BB", "\\char\"05BB", "Niqqud Kubutz (combining)", { combining: true, displayChar: "\u25CC\u05BB", keywords: "niqqud nikud kubutz qubuts kibbutz vowel combining mark hebrew" }],
                    ["\u05BC", "\\char\"05BC", "Niqqud Dagesh / Mapiq (combining)", { combining: true, displayChar: "\u25CC\u05BC", keywords: "niqqud nikud dagesh mapiq mappiq shuruk combining mark hebrew" }],
                    ["\u05BD", "\\char\"05BD", "Niqqud Meteg (combining)", { combining: true, displayChar: "\u25CC\u05BD", keywords: "niqqud nikud meteg silluq stress combining mark hebrew" }],
                    ["\u05BF", "\\char\"05BF", "Niqqud Rafe (combining)", { combining: true, displayChar: "\u25CC\u05BF", keywords: "niqqud nikud rafe raphe fricative combining mark hebrew" }],
                    ["\u05C1", "\\char\"05C1", "Niqqud Shin Dot (combining)", { combining: true, displayChar: "\u25CC\u05C1", keywords: "niqqud nikud shin dot right combining mark hebrew" }],
                    ["\u05C2", "\\char\"05C2", "Niqqud Sin Dot (combining)", { combining: true, displayChar: "\u25CC\u05C2", keywords: "niqqud nikud sin dot left combining mark hebrew" }],
                    // 48 ready-to-insert pre-vocalised Hebrew letters
                    ["\u05D0\u05B8", "\\texthebrew{\u05D0\u05B8}", "Alef Kamatz", { keywords: "alef aleph kamatz qamats vocalised niqqud hebrew" }],
                    ["\u05D0\u05B7", "\\texthebrew{\u05D0\u05B7}", "Alef Patach", { keywords: "alef aleph patach patah vocalised niqqud hebrew" }],
                    ["\u05D0\u05B5", "\\texthebrew{\u05D0\u05B5}", "Alef Tzere", { keywords: "alef aleph tzere tsere vocalised niqqud hebrew" }],
                    ["\u05D0\u05B6", "\\texthebrew{\u05D0\u05B6}", "Alef Segol", { keywords: "alef aleph segol vocalised niqqud hebrew" }],
                    ["\u05D0\u05B4", "\\texthebrew{\u05D0\u05B4}", "Alef Chirik", { keywords: "alef aleph chirik hiriq vocalised niqqud hebrew" }],
                    ["\u05D0\u05B9", "\\texthebrew{\u05D0\u05B9}", "Alef Cholam", { keywords: "alef aleph cholam holam vocalised niqqud hebrew" }],
                    ["\u05D0\u05BB", "\\texthebrew{\u05D0\u05BB}", "Alef Kubutz", { keywords: "alef aleph kubutz qubuts vocalised niqqud hebrew" }],
                    ["\u05D0\u05B0", "\\texthebrew{\u05D0\u05B0}", "Alef Shva", { keywords: "alef aleph shva sheva vocalised niqqud hebrew" }],
                    ["\u05D0\u05B2", "\\texthebrew{\u05D0\u05B2}", "Alef Chataf Patach", { keywords: "alef aleph chataf hataf patach vocalised niqqud hebrew" }],
                    ["\u05D0\u05B1", "\\texthebrew{\u05D0\u05B1}", "Alef Chataf Segol", { keywords: "alef aleph chataf hataf segol vocalised niqqud hebrew" }],
                    ["\u05D0\u05B3", "\\texthebrew{\u05D0\u05B3}", "Alef Chataf Kamatz", { keywords: "alef aleph chataf hataf kamatz vocalised niqqud hebrew" }],
                    ["\u05D1\u05BC", "\\texthebrew{\u05D1\u05BC}", "Bet Dagesh", { keywords: "bet dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05D1\u05BF", "\\texthebrew{\u05D1\u05BF}", "Vet (Bet Rafe)", { keywords: "vet bet rafe begadkefat vocalised niqqud hebrew" }],
                    ["\u05D2\u05BC", "\\texthebrew{\u05D2\u05BC}", "Gimel Dagesh", { keywords: "gimel dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05D3\u05BC", "\\texthebrew{\u05D3\u05BC}", "Dalet Dagesh", { keywords: "dalet dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05DB\u05BC", "\\texthebrew{\u05DB\u05BC}", "Kaf Dagesh", { keywords: "kaf dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05DA\u05BC", "\\texthebrew{\u05DA\u05BC}", "Final Kaf Dagesh", { keywords: "kaf sofit final dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05DB\u05BF", "\\texthebrew{\u05DB\u05BF}", "Khaf (Kaf Rafe)", { keywords: "khaf kaf rafe begadkefat vocalised niqqud hebrew" }],
                    ["\u05E4\u05BC", "\\texthebrew{\u05E4\u05BC}", "Pe Dagesh", { keywords: "pe dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05E3\u05BC", "\\texthebrew{\u05E3\u05BC}", "Final Pe Dagesh", { keywords: "pe sofit final dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05E4\u05BF", "\\texthebrew{\u05E4\u05BF}", "Fe (Pe Rafe)", { keywords: "fe pe rafe begadkefat vocalised niqqud hebrew" }],
                    ["\u05EA\u05BC", "\\texthebrew{\u05EA\u05BC}", "Tav Dagesh", { keywords: "tav dagesh begadkefat vocalised niqqud hebrew" }],
                    ["\u05EA\u05BF", "\\texthebrew{\u05EA\u05BF}", "Tav Rafe (Thav)", { keywords: "tav thav rafe begadkefat vocalised niqqud hebrew" }],
                    ["\u05D5\u05BC", "\\texthebrew{\u05D5\u05BC}", "Vav Shuruk", { keywords: "vav shuruk dagesh vowel vocalised niqqud hebrew" }],
                    ["\u05D5\u05B9", "\\texthebrew{\u05D5\u05B9}", "Vav Cholam Male", { keywords: "vav cholam holam male vowel vocalised niqqud hebrew" }],
                    ["\u05E9\u05C1", "\\texthebrew{\u05E9\u05C1}", "Shin (Right Dot)", { keywords: "shin dot right vocalised niqqud hebrew" }],
                    ["\u05E9\u05C2", "\\texthebrew{\u05E9\u05C2}", "Sin (Left Dot)", { keywords: "sin dot left vocalised niqqud hebrew" }],
                    ["\u05E9\u05BC\u05C1", "\\texthebrew{\u05E9\u05BC\u05C1}", "Shin Dagesh", { keywords: "shin dot dagesh vocalised niqqud hebrew" }],
                    ["\u05E9\u05BC\u05C2", "\\texthebrew{\u05E9\u05BC\u05C2}", "Sin Dagesh", { keywords: "sin dot dagesh vocalised niqqud hebrew" }],
                    ["\u05D4\u05BC", "\\texthebrew{\u05D4\u05BC}", "He Mapiq", { keywords: "he mapiq mappiq dagesh vocalised niqqud hebrew" }],
                    ["\u05D9\u05B4", "\\texthebrew{\u05D9\u05B4}", "Yod Chirik", { keywords: "yod chirik hiriq vocalised niqqud hebrew" }],
                    ["\u05D9\u05BC", "\\texthebrew{\u05D9\u05BC}", "Yod Dagesh", { keywords: "yod dagesh vocalised niqqud hebrew" }],
                    ["\u05DC\u05B8", "\\texthebrew{\u05DC\u05B8}", "Lamed Kamatz", { keywords: "lamed kamatz qamats vocalised niqqud hebrew" }],
                    ["\u05DE\u05B8", "\\texthebrew{\u05DE\u05B8}", "Mem Kamatz", { keywords: "mem kamatz qamats vocalised niqqud hebrew" }],
                    ["\u05E0\u05B8", "\\texthebrew{\u05E0\u05B8}", "Nun Kamatz", { keywords: "nun kamatz qamats vocalised niqqud hebrew" }],
                    ["\u05E8\u05B8", "\\texthebrew{\u05E8\u05B8}", "Resh Kamatz", { keywords: "resh kamatz qamats vocalised niqqud hebrew" }],
                    ["\u05D7\u05B2", "\\texthebrew{\u05D7\u05B2}", "Chet Chataf Patach", { keywords: "chet het chataf patach vocalised niqqud hebrew" }],
                    ["\u05E2\u05B2", "\\texthebrew{\u05E2\u05B2}", "Ayin Chataf Patach", { keywords: "ayin chataf patach vocalised niqqud hebrew" }],
                    ["\u05D1\u05B8", "\\texthebrew{\u05D1\u05B8}", "Bet Kamatz", { keywords: "bet vet kamatz vocalised niqqud hebrew" }],
                    ["\u05D1\u05B0", "\\texthebrew{\u05D1\u05B0}", "Bet Shva (Preposition Be-)", { keywords: "bet shva prefix preposition vocalised niqqud hebrew" }],
                    ["\u05D4\u05B7", "\\texthebrew{\u05D4\u05B7}", "He Patach (Article Ha-)", { keywords: "he patach definite article prefix vocalised niqqud hebrew" }],
                    ["\u05D4\u05B8", "\\texthebrew{\u05D4\u05B8}", "He Kamatz (Article Ha-)", { keywords: "he kamatz definite article prefix vocalised niqqud hebrew" }],
                    ["\u05D5\u05B0", "\\texthebrew{\u05D5\u05B0}", "Vav Shva (Conjunction Ve-)", { keywords: "vav shva conjunction prefix vocalised niqqud hebrew" }],
                    ["\u05DC\u05B0", "\\texthebrew{\u05DC\u05B0}", "Lamed Shva (Preposition Le-)", { keywords: "lamed shva prefix preposition vocalised niqqud hebrew" }],
                    ["\u05DE\u05B4", "\\texthebrew{\u05DE\u05B4}", "Mem Chirik (Preposition Mi-)", { keywords: "mem chirik prefix preposition vocalised niqqud hebrew" }],
                    ["\u05E9\u05B6\u05C1", "\\texthebrew{\u05E9\u05B6\u05C1}", "Shin Segol (Prefix She-)", { keywords: "shin segol relative prefix vocalised niqqud hebrew" }],
                    ["\u05E9\u05B8\u05C1", "\\texthebrew{\u05E9\u05B8\u05C1}", "Shin Kamatz", { keywords: "shin kamatz vocalised niqqud hebrew" }],
                    ["\u05E2\u05B8", "\\texthebrew{\u05E2\u05B8}", "Ayin Kamatz", { keywords: "ayin kamatz vocalised niqqud hebrew" }]
                ]
            }
        ]);

        const CROSS_EDITOR_SYMBOL_CATEGORIES = Object.freeze(
            CROSS_EDITOR_SYMBOL_GROUPS.map((g) => g.category)
        );

        const CROSS_EDITOR_SYMBOL_CATALOG = Object.freeze(
            (() => {
                const flat = [];
                let seq = 1;
                CROSS_EDITOR_SYMBOL_GROUPS.forEach((group, catIdx) => {
                    group.items.forEach((tuple) => {
                        const opts = tuple[3] && typeof tuple[3] === "object" ? tuple[3] : {};
                        const isRashi = Boolean(opts.rashi || group.rashi || (opts.script || group.script) === "rashi");
                        const entry = {
                            id: `sym_${catIdx + 1}_${seq++}`,
                            char: tuple[0],
                            latex: tuple[1],
                            name: tuple[2],
                            category: group.category
                        };
                        if (opts.displayChar) entry.displayChar = opts.displayChar;
                        if (opts.keywords) entry.keywords = opts.keywords;
                        if (opts.combining) entry.combining = true;
                        if (opts.script || group.script) entry.script = opts.script || group.script;
                        if (opts.dir || group.dir) entry.dir = opts.dir || group.dir;
                        if (isRashi) {
                            entry.rashi = true;
                            entry.script = "rashi";
                            entry.dir = "rtl";
                            entry.fontStack = opts.fontStack || group.fontStack || RASHI_HEBREW_FONT_STACK;
                        }
                        flat.push(Object.freeze(entry));
                    });
                });
                return flat;
            })()
        );

        const SMART_DIAGRAM_FAMILIES = Object.freeze([
            { id: "process_chevron", label: "Process Chevron", defaultTitle: "Linear Research Workflow", defaultItems: ["Ingest Data", "Quality Control", "Ensemble Call", "ML Prioritise", "Clinical Sign-Out"] },
            { id: "cycle", label: "Cycle Diagram", defaultTitle: "Continuous Quality Improvement", defaultItems: ["Design", "Execute", "Benchmark", "Audit", "Refine"] },
            { id: "hierarchy", label: "Hierarchy Tree", defaultTitle: "Multi-Writer Studio Architecture", defaultItems: ["Multi-Writer Core", "Markdown & LaTeX", "Word & ODT", "Data Studio", "Offline AI"] },
            { id: "pyramid", label: "Pyramid Tiers", defaultTitle: "Evidence Strength Hierarchy", defaultItems: ["Meta-Analyses", "Randomised Trials", "Cohort Studies", "Case-Control", "Mechanistic Studies"] },
            { id: "venn", label: "Venn Diagram", defaultTitle: "Multi-Caller CNV Overlap", defaultItems: ["Read-Depth", "Split-Read", "Assembly", "Consensus"] },
            { id: "matrix_2x2", label: "2×2 Matrix", defaultTitle: "Sensitivity vs Precision Trade-Off", defaultItems: ["High Sens / High Prec", "High Sens / Low Prec", "Low Sens / High Prec", "Low Sens / Low Prec"] },
            { id: "timeline", label: "Milestone Timeline", defaultTitle: "Doctoral Release Roadmap", defaultItems: ["Q1: Calibration", "Q2: ML Training", "Q3: Cohort Validation", "Q4: Submission"] }
        ]);

        const SLIDE_TRANSITION_SPECS = Object.freeze({
            none: { label: "None", ooxmlTag: "" },
            fade: { label: "Fade", ooxmlTag: "<p:fade/>" },
            push: { label: "Push", ooxmlTag: '<p:push dir="l"/>' },
            wipe: { label: "Wipe", ooxmlTag: '<p:wipe dir="d"/>' },
            cut: { label: "Cut", ooxmlTag: "<p:cut/>" },
            split: { label: "Split", ooxmlTag: '<p:split orient="horz" dir="out"/>' }
        });

        const SLIDE_REVEAL_MODES = Object.freeze(["none", "by_click", "dim_previous"]);

        const DEFAULT_ENGLISH_LOCALE = "en-GB";
        const SUPPORTED_ENGLISH_LOCALES = Object.freeze(["en-GB", "en-US", "en-IN", "en-AU", "en-ZA"]);
        const COMMONWEALTH_ENGLISH_LOCALES = Object.freeze(["en-GB", "en-IN", "en-AU", "en-ZA"]);
        const ENGLISH_LOCALE_LABELS = Object.freeze({
            "en-GB": "en-GB (UK — Default)",
            "en-US": "en-US (US)",
            "en-IN": "en-IN (India)",
            "en-AU": "en-AU (Australia)",
            "en-ZA": "en-ZA (South Africa)"
        });
        const REGIONAL_SPELLING_EXEMPTIONS = Object.freeze({
            "en-GB": Object.freeze([]),
            "en-US": Object.freeze([]),
            "en-IN": Object.freeze(["program", "programs", "programmed", "programming", "programmer", "programmers"]),
            "en-AU": Object.freeze(["program", "programs", "programmed", "programming", "programmer", "programmers"]),
            "en-ZA": Object.freeze([])
        });
        const REGIONAL_ACCEPTED_VOCABULARY = Object.freeze({
            "en-GB": Object.freeze(["gbp", "nhs", "ukri", "wellcome", "viva", "postgraduate", "bursary", "enrolment", "invigilator"]),
            "en-US": Object.freeze(["usd", "nih", "nsf", "fda", "hipaa", "irb", "semester", "advisor", "enrollment"]),
            "en-IN": Object.freeze(["inr", "rupee", "lakh", "crore", "prepone", "marksheet", "invigilator", "icmr", "csir", "aiims", "program", "programs"]),
            "en-AU": Object.freeze(["aud", "nhmrc", "csiro", "atar", "tafe", "medicare", "bushfire", "canberra", "melbourne", "sydney", "program", "programs"]),
            "en-ZA": Object.freeze(["zar", "rand", "popia", "hrec", "nrf", "samrc", "wits", "witwatersrand", "ubuntu", "veld", "bursary", "johannesburg", "matric"])
        });

        const UK_US_SPELLING_PAIRS = Object.freeze([
            ["analyse", "analyze"], ["analysed", "analyzed"], ["analysing", "analyzing"],
            ["optimise", "optimize"], ["optimised", "optimized"], ["optimising", "optimizing"],
            ["optimisation", "optimization"], ["colour", "color"], ["colours", "colors"],
            ["behaviour", "behavior"], ["behaviours", "behaviors"], ["modelling", "modeling"],
            ["labelled", "labeled"], ["labelling", "labeling"], ["centre", "center"], ["centres", "centers"],
            ["metre", "meter"], ["litre", "liter"], ["organisation", "organization"],
            ["organise", "organize"], ["organised", "organized"], ["organising", "organizing"],
            ["generalise", "generalize"], ["summarise", "summarize"], ["summarised", "summarized"], ["summarising", "summarizing"],
            ["summariser", "summarizer"], ["visualise", "visualize"], ["visualised", "visualized"], ["visualising", "visualizing"],
            ["visualisation", "visualization"], ["visualiser", "visualizer"],
            ["customise", "customize"], ["customised", "customized"], ["customising", "customizing"],
            ["humanise", "humanize"], ["humanised", "humanized"], ["humanising", "humanizing"], ["humaniser", "humanizer"],
            ["harmonise", "harmonize"], ["harmonises", "harmonizes"],
            ["characterise", "characterize"], ["prioritise", "prioritize"], ["normalise", "normalize"],
            ["standardise", "standardize"], ["catalogue", "catalog"], ["programme", "program"], ["programmes", "programs"],
            ["grey", "gray"], ["defence", "defense"], ["paediatric", "pediatric"], ["haemoglobin", "hemoglobin"],
            ["tumour", "tumor"], ["favour", "favor"], ["honour", "honor"], ["rigour", "rigor"],
            ["labour", "labor"], ["neighbour", "neighbor"]
        ]);
