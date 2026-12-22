# Multi-Writer 🖋️📄
> **Offline Academic & Creative Writing Studio and Dual-Engine LaTeX PDF ↔ Native Microsoft Word (DOCX) Framework**
> *Uniting Overleaf (LaTeX), Scrivener (Binder & Corkboard), Plottr (Visual Timeline), yWriter 7/8 (Scene Metadata), ISO/IEC 29500 Microsoft Word (`.docx`), and Zotero / Mendeley BibTeX.*

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![OpenXML ISO/IEC 29500](https://img.shields.io/badge/OpenXML-ISO%2FIEC%2029500-green.svg)](https://www.iso.org/standard/71691.html)
[![Core License: MIT](https://img.shields.io/badge/Core%20License-MIT-yellow.svg)](LICENSE)
[![GitHub Pages](https://img.shields.io/badge/Web%20Studio-Live%20PWA-indigo.svg)](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)

Multi-Writer is an offline-first writing, compilation, and auditing framework designed for doctoral researchers, academics, and long-form authors who require reproducible, mathematically verified formatting across both LaTeX PDF and native Microsoft Word (`.docx`) alongside local project management.

---

## 🏛️ Repository Architecture & Licensing

Multi-Writer consists of three cleanly bounded components:

1. **Core Dual-Engine Framework (`multiwriter/`, MIT License):**
   - Balanced-brace LaTeX AST parser, math extractor, BibTeX resolver, and hardened TeX compiler (`-norc`, `-no-shell-escape`, `--`).
   - Native ISO/IEC 29500 Microsoft Word `.docx` generator (`python-docx` + `lxml`) with native OMML equations (`<m:oMath>`), repeating booktabs table headers (`<w:tblHeader/>`), anti-row-split (`<w:cantSplit/>`), and automatic landscape sections for wide tables.
   - Automated OpenXML compliance and LaTeX PDF ↔ Word DOCX parity auditors (`multiwriter audit`, `multiwriter parity`, `multiwriter dual`).
2. **Legacy Python Desktop Studio (`multi_writer/`, MIT core + optional GPLv3 PyQt6 GUI):**
   - Scrivener-style hierarchical Binder, Corkboard, Outliner, and Scrivenings views; Plottr timeline matrix; yWriter 7/8 `.yw7` XML I/O; Zotero/Mendeley read-only SQLite + BibTeX reference manager; AES-256-GCM encrypted project vaults; and offline statistical/spreadsheet analytics.
   - **License Notice:** The optional desktop GUI extra (`pip install -e ".[gui]"`) depends on `PyQt6` and `PyQt6-WebEngine`, which are distributed by Riverbank Computing under **GPLv3** (not MIT/LGPLv3). Frozen PyInstaller desktop packages therefore carry GPLv3 terms and are desktop-only (Windows, macOS, Linux).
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
Pre-built PyInstaller desktop packages (both **Lean Installers** and **All-in-One Offline-AI Bundles** with portable Ollama + `gemma3:1b` pre-packed) and `SHA256SUMS.txt` checksums are published on [GitHub Releases](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases):
- **Windows (x64):** `Multi-Writer-Setup.exe` (lean Inno Setup wizard), `Multi-Writer-Windows.zip` (lean portable), or `Multi-Writer-Windows-OfflineAI.zip` (All-in-One Offline AI Bundle)
- **macOS:** `Multi-Writer-macOS.zip` (lean `.app` bundle) or `Multi-Writer-macOS-OfflineAI.zip` (All-in-One Offline AI `.app` Bundle)
- **Linux (x64):** `Multi-Writer-Linux.tar.gz` (lean binary), `Multi-Writer-Linux-OfflineAI.tar.gz` (All-in-One Offline AI Bundle), or automated installer (`install.sh`)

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

## 🤖 Offline Eco-Mode AI (`gemma3:1b`)

Multi-Writer ships with a **100% air-gapped, thermal-safe local AI assistant** with full project-wide context across all Binder chapters, synopses, Character & World Bible dossiers, Plottr timelines, Reference Library entries, Data Studio datasets, and Figures/Tables assets.

### Lean Installer vs. All-in-One Offline-AI Bundle

| Distribution | Included Runtime & Weights | Approximate Size | Internet Required | Admin / `sudo` Required |
|---|---|---|---|---|
| **Lean Installer** (`Setup.exe` / `Windows.zip` / `macOS.zip` / `Linux.tar.gz`) | Built-in pure-Python heuristic editorial assistant + optional one-time model pull | ~120–180 MB | None (optional opt-in once if pulling a local model) | None (100% rootless) |
| **All-in-One Offline-AI Bundle** (`*-OfflineAI.zip` / `*-OfflineAI.tar.gz`) | Multi-Writer + portable CPU-only **Ollama** (MIT) + pre-packed **`gemma3:1b`** weights | ~1.0 GB | **Zero — works air-gapped out of the box** | None (100% rootless) |

### Trusted US/European Open-Source Model Catalog
- **`gemma3:1b`** *(Default Recommended)* — **Google (USA/UK)** • ~815 MB disk • ~1.2 GB RAM • Gemma Terms
- **`llama3.2:1b`** — **Meta (USA)** • ~1.3 GB disk • ~1.6 GB RAM • Llama 3.2 Community License
- **`smollm2:360m`** — **Hugging Face (USA/France)** • ~270 MB disk • ~500 MB RAM • Apache-2.0 (ultra-minimal hardware)

### Hardware Thermal Safety & Air-Gap Guarantees
- **Cool & Quiet CPU Eco Defaults:** Caps CPU usage to **2 threads** (clamped `1..4`), `num_ctx=2048`, `num_predict=512`, `cpu_eco_mode=True` (`num_gpu=0` to avoid heating laptop GPUs), and runs the managed Ollama daemon at low OS priority (`BELOW_NORMAL_PRIORITY_CLASS` on Windows, `nice +10` on POSIX).
- **Zero Idle RAM Bloat:** Automatically unloads model weights after **2 minutes** (`keep_alive=2m`), provides one-click **Unload & Cool Down** (`keep_alive=0`), and cleanly shuts down its managed daemon when Multi-Writer exits.
- **Strict Loopback Air-Gap:** Binds strictly to `127.0.0.1:11434`, sets `DO_NOT_TRACK=1` and `OLLAMA_NOHISTORY=1`, injects loopback discard proxies (`HTTP_PROXY`/`HTTPS_PROXY=http://127.0.0.1:9`) during serve, and keeps optional Cloud Gemini disabled unless explicitly opted in.
- **Reproducible Offline Bundle Builder:** Build your own CPU-only air-gapped `ollama_bundle/` locally using Python 3 stdlib only:
  ```bash
  python3 scripts/bundle_offline_ollama.py --out-dir ollama_bundle --model gemma3:1b --cpu-only-eco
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

# Optional: legacy desktop GUI (NOTE: installs GPLv3 PyQt6 / PyQt6-WebEngine)
pip install -e ".[gui]"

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

## 🧪 Test Suite
Run the full Python unit test suite:
```bash
python3 -m unittest discover -s tests -v
```

---

## 📄 License
Core `multiwriter`, `multi_writer` Python modules, Web PWA, and the `nextgen/` Tauri v2 + C++20/Rust + TypeScript architecture are released under the **MIT License** — see [LICENSE](LICENSE). Optional `[gui]` dependencies (`PyQt6` / `PyQt6-WebEngine`) are licensed by Riverbank Computing under **GPLv3**.

Created by **Yonatan Ariel Wolberg**.
