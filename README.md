# Multi-Writer 🖋️📄
> **The All-in-One Offline Academic & Creative Writing Studio**
> *Uniting Overleaf (LaTeX), Scrivener (Binder & Corkboard), Plottr (Visual Timeline), yWriter 7/8 (Dramatic Scene Metadata), Microsoft Word (.docx, ISO/IEC 29500), and Zotero / Mendeley.*

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![OpenXML ISO/IEC 29500](https://img.shields.io/badge/OpenXML-ISO%2FIEC%2029500-green.svg)](https://www.iso.org/standard/71691.html)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![GitHub Pages](https://img.shields.io/badge/Web%20Studio-Live%20PWA-indigo.svg)](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)

Multi-Writer is an enterprise-grade, high-performance writing and compiling framework designed for novelists, screenwriters, academics, and doctoral researchers who demand deep-focus writing, complete data privacy, and mathematically certified output formatting across both LaTeX PDF and native Microsoft Word (`.docx`).

---

## 🏛️ The Multi-Writer Ecosystem

Multi-Writer synthesizes the strengths of five industry-standard tools into a unified application:

```
+---------------------------------------------------------------------------------------------------------+
|                                        MULTI-WRITER ARCHITECTURE                                        |
+------------------------------------+------------------------------------+-------------------------------+
| 1. SCRIVENER STUDIO                | 2. PLOTTR TIMELINE MATRIX          | 3. YWRITER 7/8 METADATA       |
|    • Hierarchical Binder Tree      |    • 2D Visual Beat Matrix         |    • Goal, Conflict, Outcome  |
|    • Corkboard with Index Cards    |    • Multiple Parallel Plotlines   |    • POV Character Tracking   |
|    • Scrivenings Continuous View   |    • Save the Cat! & 3-Act Beats   |    • Pacing & Scene Analytics |
|    • Inspector & Snapshot Diffs    |    • 1-Click Sync to Binder        |    • Native .yw7 / .yw8 I/O   |
+------------------------------------+------------------------------------+-------------------------------+
| 4. OVERLEAF & LATEX STUDIO         | 5. ACADEMIC OPENXML DOCX ENGINE    | 6. DATA STUDIO & ANALYTICS    |
|    • Live Sync Split-Pane Editor   |    • 100% ISO/IEC 29500 Compliance |    • Tableau Visual Analytics |
|    • Offline Math (KaTeX/Display)  |    • Repeating w:tblHeader         |    • KNIME Pipeline DAG       |
|    • Native BibTeX Harvard Engine  |    • Anti-Row Split (w:cantSplit)  |    • LibreOffice Calc Sheets  |
|    • 40+ Scientific Macro Catalog  |    • Auto Landscape for Wide Tables|    • Story Arc Tension Plots  |
+------------------------------------+------------------------------------+-------------------------------+
```

---

## 🌟 Major Capabilities

### 1. Scrivener Mode
- **Hierarchical Binder**: Full document tree organizing Frontmatter, Chapters, Scenes, Research Notes, and Trash.
- **Corkboard View**: Interactive index cards displaying synopses, status badges (Idea, Draft, 1st Edit, Final), and color-coded labels.
- **Scrivenings Mode**: Edit individual scenes or view the entire manuscript stitched together seamlessly.
- **Inspector Dock**: Contextual scene metadata, synopsis, character tags, and point-in-time snapshot diffs.

### 2. Plottr Narrative Matrix
- **Visual Multi-Track Timeline**: Tracks chapters along the horizontal axis against parallel narrative tracks (Main Plot, Subplots, Theoretical Arguments, Empirical Results).
- **Preloaded Structural Templates**: *Save the Cat! (15 Beats)*, *Hero's Journey (12 Stages)*, *Three-Act Structure*, and *Academic IMRaD (4-Objective PhD Outline)*.
- **Character & World Bible**: Detailed dossiers tracking motivations, arcs, locations, and experimental variables.

### 3. yWriter 7/8 Integration
- **Dramatic Scene Decomposition**: Dedicated tracking for scene **Goal**, **Conflict / Obstacle**, and **Outcome**.
- **POV & Perspective Tracking**: Viewpoint character allocation and occurrence distribution analytics.
- **Native File Compatibility**: Seamless import and export of Spacejock yWriter `.yw7` and `.yw8` project XML files.

### 4. Precision Academic OpenXML Engine (`multiwriter build / audit / parity`)
Multi-Writer solves the fatal flaw of pandoc, Adobe Acrobat, and Scrivener: **corrupted Word formatting**.
- **Strict ISO/IEC 29500**: Emits native Word XML without fragile floating frames (`<w:framePr>`).
- **Academic Booktabs Tables**: Repeating headers across page splits (`<w:tblHeader/>`) and anti-row splitting (`<w:cantSplit/>`).
- **Automatic Landscape Sections**: Tables with $\ge 6$ columns automatically switch to A4 landscape (`<w:orient="landscape"/>`) and restore portrait immediately after.
- **Formula Unwrapper**: Recursive parsing of nested LaTeX formulas (`\frac`, `\sqrt`, `^`, `_`, Greek letters) into clean Unicode and native OpenXML sub/superscript runs.
- **Harvard Citation Resolver**: Dynamic author-year citation compilation and styled reference list generation from `.bib` files.

---

## 💻 Cross-Platform Desktop App & Web Studio

### Native Desktop Binaries (Windows, macOS, Linux)
Download pre-built standalone binaries from [GitHub Releases](https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases):
- **Windows**: `Multi-Writer-Setup.exe` or standalone `.zip`
- **macOS**: `Multi-Writer-macOS.zip` (Universal Retina `.app`)
- **Linux**: `Multi-Writer-Linux.tar.gz` or run `bash install_linux_desktop.sh`

### Web Studio & PWA
Visit the live web app at **[yonatan-ariel-wolberg.github.io/Multi-Writer/](https://yonatan-ariel-wolberg.github.io/Multi-Writer/)** to use the interactive multi-tab studio directly in your browser or install it offline as a Progressive Web App (PWA).

---

## 🚀 Quick Start (CLI & Python)

### Installation
```bash
git clone https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer.git
cd Multi-Writer
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e .
```

### 1. Launch the Desktop GUI
```bash
python3 run.py
```

### 2. Academic LaTeX to Word DOCX CLI
```bash
# Compile LaTeX into ISO/IEC 29500 Word Document
multiwriter build main.tex -o output.docx --bib references.bib --title "Doctoral Thesis"

# Audit OpenXML Compliance (tables, headers, outline levels, floating frames)
multiwriter audit output.docx

# Verify Structural Parity between LaTeX PDF and Word DOCX
multiwriter parity main.pdf output.docx
```

---

## 🧪 Comprehensive Test Suite
Execute the full test suite covering all modules:
```bash
python3 -m unittest discover -s tests -v
```

---

## 📄 License
MIT License. Created by **Yonatan Ariel Wolberg**.
