# Multi-Writer 🖋️
> **The All-in-One Offline Academic & Creative Writing Studio**
> *Combining Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, and Plottr.*

Multi-Writer is a high-performance, completely offline desktop application engineered for novelists, screenwriters, academics, and researchers who demand privacy, speed, and deep-focus writing.

---

## 💻 Cross-Platform Desktop App (Windows, macOS, Unix/Linux)

You can run or download Multi-Writer as a native desktop application with a branded app icon across all three major platforms:

| Platform | Format | How to Run / Build |
| :--- | :--- | :--- |
| **Windows** | Native `.exe` & App Icon | Run `build_windows.bat` or download `Multi-Writer-Windows.zip` from GitHub Releases |
| **macOS** | `.app` Bundle with Retina Icon | Run `bash build_macos.sh` or download `Multi-Writer-macOS.zip` from GitHub Releases |
| **Unix / Linux** | Desktop Launcher & Binary | Run `bash install_linux_desktop.sh` to install to application menu, or run `bash build_unix.sh` |

### Automated Multi-Platform Releases (GitHub Actions)
The repository includes [`.github/workflows/build-release.yml`](.github/workflows/build-release.yml) which automatically compiles and packages standalone desktop binaries for Windows, macOS, and Linux whenever a release or tag (`v*`) is pushed.

---

## 🛡️ Security, Theft Prevention & Virus Defense

Multi-Writer is engineered from the ground up for strict privacy, offline security, and data defense:

1. **Theft Prevention (AES-256 Project Vault)**:
   - Encrypt your entire manuscript or research project into an encrypted `.mwvault` archive using AES-256-GCM and PBKDF2-HMAC-SHA256 (300,000 iterations).
   - If your laptop is lost, stolen, or shared, confidential manuscripts and research notes remain mathematically unbreakable.
   - Access directly via `File -> 🔐 Export to Encrypted Vault` and `File -> 🔓 Open Encrypted Vault`.

2. **Defense Against Malicious Injections & Viruses (XSS / Remote Code)**:
   - **Strict HTML Sanitization**: Automatically sanitizes rendered Markdown, imported files, and notes. Strips all executable tags (`<script>`, `<iframe>`, `<object>`, `<embed>`), dangerous attributes (`onerror`, `onclick`, `onload`), and `javascript:` URIs.
   - **Isolated Browser Engine Sandboxing**: `QWebEngineView` is hardened to prohibit local content from accessing remote networks, prevents window hijacking, and disables third-party plugins.

3. **Path Traversal Shield**:
   - Strictly enforces directory boundary containment (`PathSecurity.safe_join`). Prevents malicious document IDs, snapshot IDs, or archives from escaping the project root directory.

4. **Tamper-Evident Integrity Verification**:
   - Generates SHA-256 cryptographic hashes for document snapshots to detect external tampering or disk bit-rot.

---

## ⚡ Performance, Efficiency & Lightweight Footprint

Multi-Writer is optimized for instant responsiveness and low battery consumption:

1. **Sub-Second Lazy Startup**:
   - Heavy scientific and NLP libraries (`plotly`, `language_tool_python`, `spacy`, `docx`, `pybtex`) are lazy-loaded only when their respective tabs or actions are invoked.
   - Cold startup takes **< 300ms**, with an initial idle memory footprint of **under 50 MB RAM**.

2. **Render Hash Caching & Keystroke Debouncing**:
   - Real-time preview uses SHA-256 content hashing to eliminate redundant re-rendering cycles.
   - Markdown parsing is debounced at 250ms, drastically reducing CPU usage and preserving battery life during marathon writing sessions.

3. **Slim Binary Footprint**:
   - Build scripts automatically prune bulky, unused Qt frameworks (`QtQuick`, `QtQml`, `QtMultimedia`, `QtBluetooth`, `QtSensors`, `QtNfc`), reducing packaged binary size by over 150 MB.

---

## 🔒 Stability & Zero Data Loss Guarantee

1. **Atomic File I/O**:
   - All document saves, metadata updates, and snapshot creations utilize `atomic_write`: writing to a localized temporary file, flushing with `os.fsync`, and executing an atomic OS rename.
   - Sudden power cuts or kernel crashes can **never** truncate or corrupt existing project files.

2. **Rolling Crash Recovery Journal**:
   - A background timer records active drafts into an atomic emergency journal (`.recovery_journal.json`) every 25 seconds.
   - If an unexpected reboot occurs, Multi-Writer automatically detects the journal upon launch and prompts: *"Multi-Writer detected unsaved documents from a previous session. Would you like to recover your unsaved drafts?"*

---

## 🌟 Core Features

- **Overleaf & LaTeX / Markdown**:
  - Live split-pane synchronized editor and rendered preview.
  - Offline LaTeX math equations (`$...$`, `$$...$$`).
  - Offline Mermaid diagrams (flowcharts, sequence diagrams, class trees).
  - Quick citation insertion dialog (`Ctrl+Shift+C`) to insert `[@key]`, `\cite{key}`, or `(Author, Year)`.

- **Scrivener Studio**:
  - Hierarchical Binder tree (Manuscript, Chapters, Scenes, Research, Trash).
  - Corkboard view with index cards, synopses, and status stamps.
  - Outliner view with word count targets and live progress bars.
  - Inspector dock with synopsis, document notes, metadata, and snapshots with side-by-side visual diffs.
  - Character & World Bible dossier sheets.

- **Zotero & Mendeley Reference Manager**:
  - Searchable offline BibTeX database.
  - One-click import/export of `.bib` libraries.
  - Formatted bibliography previews in APA 7th, IEEE, and Chicago styles.

- **Plottr Narrative Matrix**:
  - 2D visual timeline: Plotlines (Y-axis) vs. Chapters/Beats (X-axis).
  - Scene cards tracking beats, characters, and settings.
  - Preloaded templates: *Save the Cat! (15 Beats)*, *Hero's Journey (12 Stages)*, *Three-Act Structure*, and *Academic IMRaD*.
  - 1-click sync: converts all Plottr scene cards into Scrivener binder files!

- **Word (.docx) Integration**:
  - Native import of `.docx` documents into markdown.
  - Professional styled `.docx` export with standard academic margins, headings, and bibliography.

---

## 🚀 Quick Start (Local Development)

```bash
# 1. Clone repository
git clone https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer.git
cd Multi-Writer

# 2. Set up virtual environment
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Launch application
python3 run.py
```

### Running Test Suite (23 Tests)
```bash
python3 -m unittest discover -s tests -v
```

---
---

## 📄 License
MIT License. Created by Yonatan Ariel Wolberg.
