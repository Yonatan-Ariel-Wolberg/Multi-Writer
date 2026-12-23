        // =====================================================================
        // Wave K Catalogs: SIL OFL 1.1 Fonts, 8-72 pt Scale, 38 Code Languages
        // (10 pt monospace), 382 Cross-Editor Symbols (12 Categories), 7 Smart
        // Diagram Families, PPTX Slide Transitions & UK/US Spelling Pairs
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
            { id: "noto_sans_mono", name: "Noto Sans Mono", license: "SIL OFL 1.1", commercialSafe: true, category: "Monospace", officeAlias: "Lucida Console", latexPackage: "noto-mono", cssFamily: "'Noto Sans Mono', 'Lucida Console', monospace" }
        ]);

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

        // Unified 350+ (382) 12-Category Cross-Editor Symbol Catalog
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
                    ["!", "!", "factorial"]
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
                        flat.push(Object.freeze({
                            id: `sym_${catIdx + 1}_${seq++}`,
                            char: tuple[0],
                            latex: tuple[1],
                            name: tuple[2],
                            category: group.category
                        }));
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

        const UK_US_SPELLING_PAIRS = Object.freeze([
            ["analyse", "analyze"], ["analysed", "analyzed"], ["analysing", "analyzing"],
            ["optimise", "optimize"], ["optimised", "optimized"], ["optimising", "optimizing"],
            ["optimisation", "optimization"], ["colour", "color"], ["colours", "colors"],
            ["behaviour", "behavior"], ["behaviours", "behaviors"], ["modelling", "modeling"],
            ["labelled", "labeled"], ["labelling", "labeling"], ["centre", "center"],
            ["metre", "meter"], ["organisation", "organization"], ["generalise", "generalize"],
            ["summarise", "summarize"], ["visualisation", "visualization"], ["characterise", "characterize"],
            ["prioritise", "prioritize"], ["normalise", "normalize"], ["standardise", "standardize"],
            ["catalogue", "catalog"], ["programme", "program"], ["grey", "gray"],
            ["defence", "defense"], ["paediatric", "pediatric"], ["haemoglobin", "hemoglobin"],
            ["tumour", "tumor"], ["favour", "favor"], ["honour", "honor"],
            ["labour", "labor"], ["neighbour", "neighbor"]
        ]);
