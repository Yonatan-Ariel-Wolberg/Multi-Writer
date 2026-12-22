# Multi-Writer 🖋️📄
> **Offline Academic & Creative Writing Studio and Dual-Engine LaTeX PDF ↔ Native Microsoft Word (DOCX) Framework**
> *Uniting Overleaf (LaTeX), Scrivener (Binder & Corkboard), Plottr (Visual Timeline), yWriter 7/8 (Scene Metadata), ISO/IEC 29500 Microsoft Word (`.docx`), and Zotero / Mendeley BibTeX.*

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![CI Matrix & Security Gate](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci.yml/badge.svg)](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/actions/workflows/ci.yml)
[![OpenXML ISO/IEC 29500](https://img.shields.io/badge/OpenXML-ISO%2FIEC%2029500-green.svg)](https://www.iso.org/standard/71691.html)
[![Commercial-Ready: MIT + LGPLv3 + Apache-2.0](https://img.shields.io/badge/License-MIT%20%2B%20LGPLv3%20%2B%20Apache--2.0-brightgreen.svg)](THIRD_PARTY_NOTICES.md)
[![Supply Chain: SLSA + SBOM + ClamAV](https://img.shields.io/badge/Supply%20Chain-SLSA%20%2B%20SPDX%20SBOM%20%2B%20ClamAV-0ea5e9.svg)](SECURITY.md)
[![GitHub Pages](https://img.shields.io/badge/Web%20Studio-Live%20PWA-indigo.svg)](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)

Multi-Writer is an offline-first writing, compilation, and auditing framework designed for doctoral researchers, academics, and long-form authors who require reproducible, mathematically verified formatting across both LaTeX PDF and native Microsoft Word (`.docx`) alongside local project management.

---

## 🏛️ Repository Architecture & Licensing

Multi-Writer consists of three cleanly bounded components:

1. **Core Dual-Engine Framework (`multiwriter/`, MIT License):**
   - Balanced-brace LaTeX AST parser, math extractor, BibTeX resolver, and hardened TeX compiler (`-norc`, `-no-shell-escape`, `--`).
   - Native ISO/IEC 29500 Microsoft Word `.docx` generator (`python-docx` + `lxml`) with native OMML equations (`<m:oMath>`), repeating booktabs table headers (`<w:tblHeader/>`), anti-row-split (`<w:cantSplit/>`), and automatic landscape sections for wide tables.
   - Automated OpenXML compliance and LaTeX PDF ↔ Word DOCX parity auditors (`multiwriter audit`, `multiwriter parity`, `multiwriter dual`).
2. **Commercial-Ready Python Desktop Studio (`multi_writer/`, MIT core + LGPLv3 `PySide6` GUI):**
   - Scrivener-style hierarchical Binder, Corkboard, Outliner, and Scrivenings views; Plottr timeline matrix; yWriter 7/8 `.yw7` XML I/O; Zotero/Mendeley read-only SQLite + BibTeX reference manager; AES-256-GCM encrypted project vaults; offline statistical/spreadsheet analytics; and a Modular Offline Ollama Skill Engine (7 built-in + custom per-project skills).
   - **Commercial License Cleanliness (`LGPLv3` / `MIT` / `Apache-2.0`):** Official desktop distributions link dynamically against **PySide6 / Qt 6 (LGPLv3)** via PyInstaller `--onedir` (excluding `PyQt6` completely) and ship [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) alongside the executable. An optional legacy `[pyqt6]` extra remains available for developer machines via `multi_writer/ui/qt_compat.py` fallback, but is never shipped in official releases.
3. **Next-Gen Cross-Platform Architecture (`nextgen/` + `docs/` Web PWA — 100% Permissive MIT / Apache-2.0):**
   - Built on **Tauri v2 + C++20/Rust native core + TypeScript UI** with zero GPL/LGPL/AGPL dependencies, cleanly targeting **macOS, Windows, Linux, Android, iOS / iPadOS, and Web PWA**.
   - See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full technical details.

---

## 🌟 Core Capabilities

### 1. Precision Academic Dual-Engine (`multiwriter`)
- **Strict ISO/IEC 29500 OpenXML:** Emits clean native Word XML without fragile floating frames (`<w:framePr>`).
- **Academic Booktabs Tables:** Repeating headers across page breaks (`<w:tblHeader/>`), anti-row-split (`<w:cantSplit/>`), and automatic landscape orientation for wide tables.
- **Native OMML Equations:** Converts LaTeX math into native Word OMML (`<m:oMath>` / `<m:oMathPara>`).
- **Hardened Dual Compilation:** Runs `latexmk`/`pdflatex` safely (`-norc -no-shell-escape --`) alongside OpenXML and PDF-vs-DOCX parity certification.

### 2. Creative & Long-Form Manuscript Studio (`multi_writer`)
- **Scrivener Mode:** Hierarchical Binder tree, Corkboard index cards, Outliner, Inspector metadata, and snapshot diffs.
- **Plottr Narrative Matrix:** Multi-track chapter-vs-plotline timeline matrix with structural templates and persistent JSON storage.
- **yWriter 7/8 Interoperability:** Import and export `.yw7` XML project files with Goal, Conflict, Outcome, and POV tracking.
- **Reference & Vault Security:** Read-only Zotero/Mendeley SQLite integration, BibTeX formatting, and AES-256-GCM `.mwvault` encryption.
- **Offline Data Studio:** Calc-compatible spreadsheet engine, statistical tests, Simplex LP, matrix algebra, and KNIME-style DAG nodes.

---

## 💻 Cross-Platform Distribution & Web PWA

### Web Studio (PWA — Desktop, iPadOS, iOS, Android)
Visit **[yonatan-ariel-wolberg.github.io/Multi-Writer/](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)** to use the interactive browser playground with local auto-save persistence (`localStorage`) and registered Service Worker offline caching. On iOS/iPadOS and Android, use **Add to Home Screen** to install the Web PWA directly.

### Desktop Releases (Windows, macOS, Linux)
Pre-built commercial-ready PyInstaller `--onedir` desktop packages (**LGPLv3 `PySide6`** dynamic linking + `THIRD_PARTY_NOTICES.md` — both **Lean Installers** and **All-in-One Offline-AI Bundles** with portable MIT Ollama + pure Apache-2.0 **`smollm2:1.7b`** pre-packed) and `SHA256SUMS.txt` checksums are published on [GitHub Releases](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases):
- **Windows (x64):** `Multi-Writer-Setup.exe` (lean Inno Setup wizard), `Multi-Writer-Windows.zip` (lean portable), or `Multi-Writer-Windows-OfflineAI.zip` (All-in-One Offline AI Bundle — SmolLM2 1.7B, Apache-2.0)
- **macOS:** `Multi-Writer-macOS.zip` (lean `.app` bundle) or `Multi-Writer-macOS-OfflineAI.zip` (All-in-One Offline AI `.app` Bundle — SmolLM2 1.7B, Apache-2.0)
- **Linux (x64):** `Multi-Writer-Linux.tar.gz` (lean binary), `Multi-Writer-Linux-OfflineAI.tar.gz` (All-in-One Offline AI Bundle — SmolLM2 1.7B, Apache-2.0), or automated installer (`install.sh`)

One-line installers (PEP 668 isolated `.venv` fallback + `SHA256SUMS.txt` verification):
```bash
# macOS / Linux
curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash
```
```powershell
# Windows (PowerShell)
irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
```

---

## 🤖 Offline Eco-Mode AI (`smollm2:1.7b`, Apache-2.0) & Modular Skill Engine

Multi-Writer ships with a **100% air-gapped, commercial-safe, thermal-safe local AI assistant** powered by pure **Apache-2.0** US/European open-weight models and full project-wide context across all Binder chapters, synopses, Character & World Bible dossiers, Plottr timelines, Reference Library entries, Data Studio datasets, and Figures/Tables assets.

### Lean Installer vs. All-in-One Offline-AI Bundle

| Distribution | Included Runtime & Weights | Approximate Size | Internet Required | Admin / `sudo` Required |
|---|---|---|---|---|
| **Lean Installer** (`Setup.exe` / `Windows.zip` / `macOS.zip` / `Linux.tar.gz`) | Built-in pure-Python heuristic editorial assistant + 7 deterministic AI skill pre-checks + optional one-time model pull | ~120–180 MB | None (optional opt-in once if pulling a local model) | None (100% rootless) |
| **All-in-One Offline-AI Bundle** (`*-OfflineAI.zip` / `*-OfflineAI.tar.gz`) | Multi-Writer (LGPLv3 `PySide6`) + portable CPU-only **Ollama** (MIT) + pre-packed **`smollm2:1.7b`** (Hugging Face, Apache-2.0) | ~1.25 GB | **Zero — works air-gapped out of the box** | None (100% rootless) |

### 100% Pure Apache-2.0 US/European Commercial-Safe Model Catalog
- **`smollm2:1.7b`** *(Default Pre-Bundled)* — **Hugging Face (USA/France)** • ~1.05 GB disk • ~1.5 GB RAM • **Apache-2.0** (commercial-safe)
- **`smollm2:360m`** — **Hugging Face (USA/France)** • ~270 MB disk • ~500 MB RAM • **Apache-2.0** (ultra-minimal hardware)
- **`granite3.1-dense:2b`** — **IBM (USA)** • ~1.5 GB disk • ~1.9 GB RAM • **Apache-2.0** (enterprise & academic prose)

### 7 Built-In + Custom Per-Project Offline AI Skills
Each built-in skill combines a compact (<220-token) 1B-optimized system prompt, targeted project-module slicing, and a **fast deterministic Python pre-check** so even 360M/1.7B models deliver sharp, grounded, zero-hallucination feedback (with structured pure-Python fallback when Ollama is unloaded):
1. **`academic_rigor_style`** — Academic Rigor & British/Plain-English Style (passive chains, dense sentences, acronym first-use, hedging)
2. **`latex_biblatex_auditor`** — LaTeX & BibLaTeX Auditor (`\parencite`/`\parencites`/`\textcites`, `\label`/`\ref`, `booktabs`, equation balance)
3. **`cross_chapter_continuity`** — Cross-Chapter Continuity & Consistency (names, terminology, hyphenation, recurring numbers across Binder + Bible + Plottr)
4. **`data_figures_citations`** — Data, Figures & Citations Alignment (prose vs. Data Studio tables/stats, Asset Shelf labels, Reference Library)
5. **`conciseness_bloat_trimmer`** — Conciseness & Bloat Trimmer (long sentences >35 words, filler phrases, nominalisations, repetition)
6. **`creative_scene_craft`** — Creative Scene Craft (yWriter Goal-Conflict-Outcome, POV discipline, dialogue ratio, pacing)
7. **`executive_summarizer`** — Executive & Chapter Summarizer (progress briefs, abstracts, ready-to-paste Corkboard synopses)
- **Custom Per-Project Skills (`<project>/ai_skills/*.md`):** Define unlimited domain-specific Markdown skills with YAML-like frontmatter (`name`, `description`, `scope`, `temperature`, `modules`) saved atomically alongside your manuscript.

### Hardware Thermal Safety & Air-Gap Guarantees
- **Cool & Quiet CPU Eco Defaults:** Caps CPU usage to **2 threads** (clamped `1..4`), `num_ctx=2048`, `num_predict=512`, `cpu_eco_mode=True` (`num_gpu=0` to avoid heating laptop GPUs), and runs the managed Ollama daemon at low OS priority (`BELOW_NORMAL_PRIORITY_CLASS` on Windows, `nice +10` on POSIX).
- **Zero Idle RAM Bloat:** Automatically unloads model weights after **2 minutes** (`keep_alive=2m`), provides one-click **Unload & Cool Down** (`keep_alive=0`), and cleanly shuts down its managed daemon when Multi-Writer exits.
- **Strict Loopback Air-Gap:** Binds strictly to `127.0.0.1:11434`, sets `DO_NOT_TRACK=1` and `OLLAMA_NOHISTORY=1`, injects loopback discard proxies (`HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:9`) during serve, and keeps optional Cloud Gemini disabled unless explicitly opted in.
- **Reproducible Offline Bundle Builder:** Build your own CPU-only air-gapped `ollama_bundle/` locally using Python 3 stdlib only:
  ```bash
  python3 scripts/bundle_offline_ollama.py --out-dir ollama_bundle --model smollm2:1.7b --cpu-only-eco
  ```

---

## 🚀 Quick Start (Python CLI & Studio)

### Installation (PEP 517 / `pyproject.toml`)
```bash
git clone https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer.git
cd Multi-Writer
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Core MIT dual-engine CLI (python-docx, pypdf, Pillow, lxml)
pip install -e .

# Commercial-safe desktop GUI (LGPLv3 PySide6 + PySide6-Addons dynamic linking)
pip install -e ".[gui]"

# Optional legacy developer fallback ONLY (GPLv3 PyQt6 — excluded from official releases)
pip install -e ".[pyqt6]"

# Optional: numerical analytics (numpy, scipy, duckdb, plotly) or dev tools
pip install -e ".[analytics,dev]"
```

### 1. Academic LaTeX ↔ Word DOCX CLI
```bash
# Build native ISO/IEC 29500 Word DOCX from LaTeX
multiwriter build main.tex -o output.docx --bib references.bib --title "Doctoral Thesis"

# Compile Overleaf ZIP to both PDF and DOCX + run strict audits
multiwriter dual thesis_overleaf.zip -o build_out --stem Thesis --dpi 300

# Audit OpenXML compliance
multiwriter audit output.docx

# Verify structural & textual parity between LaTeX PDF and Word DOCX
multiwriter parity main.pdf output.docx
```

### 2. Launch the Optional Desktop GUI
```bash
python3 run.py
# or after `pip install -e ".[gui]"`:
multi-writer
```

---

### Clean Uninstall / Removal
Multi-Writer can be completely removed at any time without leaving stray shortcuts, desktop entries, caches, offline AI model caches (`ollama_models` / `ollama_bundle`), or Windows registry keys. **By default, your manuscripts in `Documents/Multi-Writer Projects` are preserved safely.**

- **Windows (Settings or PowerShell):**
  - Uninstall cleanly via **Settings → Apps → Installed Apps → Multi-Writer** (or Start Menu → *Uninstall Multi-Writer*), **or** run the 1-line uninstaller:
  ```powershell
  irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1 | iex
  # Optional: also remove user manuscripts in Documents\Multi-Writer Projects
  powershell -ExecutionPolicy Bypass -File uninstall.ps1 -PurgeUserData
  ```
- **macOS & Linux (1-line or local command):**
  ```bash
  # Local command installed by install.sh:
  ~/.local/bin/uninstall-multi-writer

  # Or 1-line remote uninstaller:
  curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.sh | bash

  # Optional: also delete manuscripts in ~/Documents/Multi-Writer Projects
  bash uninstall.sh --purge-user-data --yes

  # Linux desktop entry only:
  ./install_linux_desktop.sh --uninstall
  ```
- **Python Setup Wizard CLI:**
  ```bash
  python3 installer_gui.py --uninstall --yes
  ```

---

## 🛡️ Security, Supply-Chain Verification & Release Immutability

Multi-Writer enforces verifiable software supply-chain security from commit through end-user installation (see [SECURITY.md](SECURITY.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)):

- **Rootless Zero-Admin Installers & Fail-Closed `SHA256SUMS.txt`:** `install.ps1` (Windows `HKCU` / `%LOCALAPPDATA%`) and `install.sh` (macOS `~/Applications` / Linux `~/.local`) require zero admin/`sudo` privileges and **fail closed by default** if `SHA256SUMS.txt` is unreachable, missing an entry, or fails digest matching (explicit `-SkipChecksum` / `--skip-checksum` opt-out required to bypass).
- **Air-Gapped Apache-2.0 `smollm2:1.7b` Offline AI:** Binds strictly to `127.0.0.1:11434` with loopback discard proxies (`http://127.0.0.1:9`), `DO_NOT_TRACK=1`, and **0 B outbound telemetry**.
- **Commercial LGPLv3 `PySide6` Compliance:** Official desktop distributions link dynamically against LGPLv3 `PySide6` (`--onedir`), strictly exclude GPLv3 `PyQt6`, and bundle both [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [SECURITY.md](SECURITY.md).
- **ClamAV Malware-Scanned Releases:** Every release archive and installer is scanned with fresh ClamAV definitions (`clamscan`) before release checksums are finalized.
- **SLSA Build Provenance Attestation:** Every release artifact, SBOM, and `SHA256SUMS.txt` is cryptographically attested via `actions/attest-build-provenance` and independently verifiable:
  ```bash
  gh attestation verify Multi-Writer-Linux.tar.gz -R Yonatan-Ariel-Wolberg/Multi-Writer
  gh attestation verify Multi-Writer-Setup.exe -R Yonatan-Ariel-Wolberg/Multi-Writer
  ```
- **SPDX 2.3 SBOM & Release Immutability:** Every release publishes `Multi-Writer-sbom.spdx.json` alongside `SHA256SUMS.txt` under least-privilege CI (`permissions: contents: read`), paired with `.github/CODEOWNERS`, `bandit` SAST, `pip-audit` CVE gating, and GitHub Immutable Releases guidance in [SECURITY.md](SECURITY.md).

---

## 🧪 Test Suite & Computational Performance Telemetry
Run the full Python unit test suite:
```bash
python3 -m unittest discover -s tests -v
```
Run the computational performance regression suite or generate a Markdown telemetry report (automatically uses `denet` when installed, with stdlib `resource`+`tracemalloc` fallback):
```bash
python3 -m unittest tests/test_computational_performance.py -v
python3 scripts/benchmark_denet.py --quick --markdown-summary
```

---

## 📄 License & Commercial Compliance
Core `multiwriter`, `multi_writer` Python modules, Web PWA, and the `nextgen/` Tauri v2 + C++20/Rust + TypeScript architecture are released under the **MIT License** — see [LICENSE](LICENSE). Official desktop releases link dynamically against **PySide6 / Qt 6 (LGPLv3)** via PyInstaller `--onedir` and bundle pure **Apache-2.0** AI weights (`smollm2:1.7b`) + **MIT** Ollama — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for complete LGPLv3, Apache-2.0, MIT, and BSD attribution, and [SECURITY.md](SECURITY.md) for verification instructions.

Created by **Yonatan Ariel Wolberg**.
