# Multi-Writer v1.4.0 — Documentation Index

Welcome to the official documentation hub for **Multi-Writer v1.4.0** — the rootless, offline-first academic, scientific, and creative writing studio uniting Scrivener-style long-form organization, Overleaf Pro LaTeX, Dual-Engine LaTeX PDF ↔ ISO/IEC 29500 Microsoft Word (`.docx`) parity compilation, Obsidian Knowledge Graphs, multi-format publishing, R/Stata/Biostatistics Data Studio, and an air-gapped Apache-2.0 Offline AI Skill Engine.

---

## Documentation Guides

| Guide | Audience | What You Will Find |
|---|---|---|
| **[Complete User Guide](guides/USER_GUIDE.md)** | Writers, PhD candidates, novelists, researchers | Rootless installation & clean uninstall, Workspace layout & shortcuts, Scrivener/Plottr/yWriter/Snowflake/Aeon tools, Automatic Rolling Autosave Versioning, Overleaf Pro + Dual-Engine DOCX, Obsidian Knowledge Graph, 8-category Readability Linter, Publishing Suite (EPUB 3, Fountain, Slides, Typst, opt-in Quarto), and Data Studio & Biostatistics Pro |
| **[Air-Gapped Offline AI & Skills Guide](guides/OFFLINE_AI_AND_SKILLS.md)** | Privacy-conscious authors, air-gapped labs, power users | Pure Apache-2.0 US/EU models (`smollm2:1.7b`, `smollm2:360m`, `granite3.1-dense:2b`), loopback discard-proxy air-gap & thermal protection table, `ProjectContextBuilder`, all **7 built-in hybrid Python+Ollama skills**, custom `<project>/ai_skills/*.md` tutorial & template, and `scripts/bundle_offline_ollama.py` |
| **[System Architecture & API Reference](guides/ARCHITECTURE_AND_API.md)** | Developers, automation engineers, contributors | Mermaid system & Dual-Engine diagrams, full module inventory (`multi_writer/`, `multiwriter/`, `scripts/`, `installer/`, `docs/`), LGPLv3 `PySide6`-first `qt_compat.py`, atomic persistence & security primitives, verified performance invariants, and Python API / CLI recipes |
| **[Security, CI/CD & Commercial Licensing](guides/SECURITY_CI_AND_LICENSING.md)** | Enterprise IT, legal/compliance reviewers, maintainers | Commercial open-source license matrix (`MIT` + `LGPLv3 PySide6` `--onedir` + `Apache-2.0`), ClamAV malware gate, SLSA Build Provenance (`gh attestation verify`), SPDX 2.3 SBOM, fail-closed `SHA256SUMS.txt`, `.github/workflows/{ci,build-release}.yml`, local tests, and `denet` profiling |

### Repository Core Documents
- **[README.md](../README.md)** — Project overview, quick-start installation, and release links
- **[SECURITY.md](../SECURITY.md)** — Vulnerability reporting, end-user SHA-256 / SLSA / SBOM / ClamAV verification steps, and repository hardening
- **[THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)** — Complete LGPLv3 dynamic-linking, Apache-2.0, MIT (incl. KaTeX), BSD, and PSF-2.0 notices with local copies in `licenses/` (`LGPL-3.0.txt`, `GPL-3.0.txt`, `APACHE-2.0.txt`)
- **[LICENSE](../LICENSE)** — MIT License for Multi-Writer core codebases

---

## Role-Based Reading Paths

### 1. For Writers & PhD Candidates
1. **Install & Set Up Safely:** [User Guide — Installation & Clean Uninstall](guides/USER_GUIDE.md#1-installation-web-studio-pwa--clean-uninstall)
2. **Master Long-Form Structuring & Versioning:** [User Guide — Writing & Structuring Suite](guides/USER_GUIDE.md#3-writing--structuring-suite) (Binder, Smart Collections, Automatic 5-min + Save Versioning, Plottr IMRaD/Story templates, Aeon Chronology)
3. **Compile Overleaf PDF ↔ Native Word DOCX:** [User Guide — Academic & LaTeX Overleaf Pro](guides/USER_GUIDE.md#4-academic--latex-overleaf-pro-suite) (SyncTeX, `multiwriter dual`, Track Changes, Zotero Citation Audit)
4. **Polish Prose & Publish:** [User Guide — Knowledge Graph & Review Tools](guides/USER_GUIDE.md#5-obsidian-knowledge-graph--review-tools) and [Multi-Format Publishing Suite](guides/USER_GUIDE.md#6-multi-format-publishing-suite)

### 2. For Data Scientists & Bioinformaticians
1. **Ingest & Wrangle Tables Safely:** [User Guide — Data Studio & Biostatistics Pro](guides/USER_GUIDE.md#7-data-studio--biostatistics-pro) (Read-Only SQLite, Join/Pivot/Melt/Calc/Impute, R/Stata/Biostats IRLS & Kaplan–Meier, 10 Okabe–Ito/Viridis 600-DPI SVG/PNG plots, KNIME DAG, Asset Shelf)
2. **Run Reproducible Code Chunks (Opt-In):** [User Guide — Opt-In Quarto Executable Code Chunks](guides/USER_GUIDE.md#opt-in-quarto-executable-code-chunks-python--r)
3. **Verify Prose ↔ Data ↔ Figure Parity Offline:** [Offline AI & Skills — `data_figures_citations` Skill](guides/OFFLINE_AI_AND_SKILLS.md#4-complete-reference-all-7-built-in-hybrid-python--ollama-skills)
4. **Script Pipelines Programmatically:** [Architecture & API — Data Studio & Profiling Cookbook](guides/ARCHITECTURE_AND_API.md#57-data-studio-read-only-sqlite-wrangling--publication-plots-tabulardataloader)

### 3. For Privacy / Offline-AI Users
1. **Verify Air-Gap & Thermal Guardrails:** [Offline AI & Skills — Air-Gap Isolation & Thermal Protection](guides/OFFLINE_AI_AND_SKILLS.md#2-air-gap-isolation-thermal-protection--ram-reclamation) (`127.0.0.1`, loopback discard proxy `http://127.0.0.1:9`, `num_gpu=0`, `max_threads=2`, `keep_alive=2m`)
2. **Author Custom Domain Skills:** [Offline AI & Skills — Custom `<project>/ai_skills/*.md`](guides/OFFLINE_AI_AND_SKILLS.md#5-authoring-custom-per-project-skills-projectai_skillsmd)
3. **Build Your Own Portable Offline Bundle:** [Offline AI & Skills — `scripts/bundle_offline_ollama.py`](guides/OFFLINE_AI_AND_SKILLS.md#6-building-portable-air-gapped-bundles-locally-scriptsbundle_offline_ollamapy)
4. **Verify Downloads Cryptographically:** [SECURITY.md — End-User Download Verification Guide](../SECURITY.md#5-end-user-download-verification-guide)

### 4. For Developers & Commercial Distributors
1. **Understand Modules & Performance Invariants:** [Architecture & API Reference](guides/ARCHITECTURE_AND_API.md) (`qt_compat.py`, PEP 562 lazy `data_studio`, cached `bib_resolver`, memoized `spellcheck`, atomic I/O)
2. **Audit Commercial License Compliance:** [Security, CI & Licensing — Commercial License Matrix](guides/SECURITY_CI_AND_LICENSING.md#1-commercial-open-source-license-matrix) and [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)
3. **Inspect Supply-Chain & CI Gates:** [Security, CI & Licensing — GitHub Actions Workflows](guides/SECURITY_CI_AND_LICENSING.md#3-github-actions-workflows-guide) (ClamAV, SLSA Provenance, SPDX 2.3 SBOM, `bandit`, `pip-audit`)
4. **Run Tests & `denet` Benchmarks Locally:** [Security, CI & Licensing — Local Tests & Profiling](guides/SECURITY_CI_AND_LICENSING.md#4-running-tests--computational-benchmarks-locally)
