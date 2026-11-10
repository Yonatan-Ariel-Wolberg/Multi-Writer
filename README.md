# Multi-Writer ✍️📄

> **Dual-Engine Academic Authoring & Formatting Framework: 100% Typographic Parity between LaTeX PDF (Overleaf) and Native Microsoft Word (`.docx`, ISO/IEC 29500)**

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![OpenXML ISO/IEC 29500](https://img.shields.io/badge/OpenXML-ISO%2FIEC%2029500-green.svg)](https://www.iso.org/standard/71691.html)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

---

## 📌 Motivation: The Academic Dual-Output Dilemma

Academic writing workflows often force a painful compromise:
* **LaTeX / Overleaf** is unbeatable for complex mathematical modeling, dynamic cross-referencing, vector TikZ schematics, and clean bibliography curation.
* **University Examination Boards, Supervisors & Editorial Reviewers** frequently mandate **Microsoft Word (`.docx`)** for inline comments, track changes, and administrative submissions.

Existing conversion tools systematically fail when translating complex doctoral dissertations or journal manuscripts:
* ❌ **Adobe Acrobat Pro PDF-to-Word**: Converts text into hundreds of fragile floating frames (`<w:framePr>`); editing one line breaks twenty subsequent pages; equations become pixelated low-res bitmaps.
* ❌ **LibreOffice / soffice**: Splinters tables across lines; fails on nested table structures; loses page margins and running headers.
* ❌ **Raw Pandoc**: Drops landscape table rotations; ignores multi-page table repeat headers (`w:tblHeader`); lacks anti-row splitting (`w:cantSplit`); breaks on advanced math expressions inside tables.

**Multi-Writer** is an AST-driven OpenXML synthesizer that parses modular LaTeX source trees and directly emits pristine, fully styled native Microsoft Word documents without intermediary approximations.

---

## 🏛️ The 7 Pillars of Multi-Writer Native Formatting

```
+----------------------------------------------------------------------------------------------------+
|                                    7 NATIVE OPENXML FORMATTING PILLARS                             |
+------------------------------------+-----------------------------------+---------------------------+
| 1. DOCUMENT SCHEMA & PACKAGING     | 2. HEADING STYLES & OUTLINE       | 3. TABLE PAGINATION & FLOW|
|    • Strict OpenXML package        |    • Native Heading 1, 2, 3, 4    |    • w:tblHeader on row 0 |
|    • word/document.xml & styles    |    • w:outlineLvl for Word Nav    |    • w:cantSplit on rows  |
|    • Zero floating text frames     |    • w:keepNext on all headings   |    • Booktabs styling     |
+------------------------------------+-----------------------------------+---------------------------+
| 4. TYPOGRAPHY & WIDOW CONTROL      | 5. VECTOR-TO-RASTER ASSETS        | 6. PAGE LAYOUT & SECTIONS |
|    • w:widowControl on all body    |    • 300 DPI Ghostscript PNGs     |    • Standard A4 margins  |
|    • 1.35x line spacing            |    • Auto-cropped display math    |    • Auto landscape break |
|    • Native bullet & list styles   |    • Aspect ratio preservation    |    • PAGE of NUMPAGES     |
+------------------------------------+-----------------------------------+---------------------------+
| 7. MULTI-MODAL PDF <-> DOCX FORENSIC PARITY                                                        |
|    • Word count parity (±1%) across chapters and appendices                                        |
|    • All tables, figures, and equations synchronized with identical captions                       |
|    • Zero raw un-rendered LaTeX macros (\ref, \cite, \textbf) leaked into DOCX                     |
+----------------------------------------------------------------------------------------------------+
```

---

## 🚀 Quick Start

### Installation

```bash
git clone https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer.git
cd Multi-Writer
pip install -e .
```

### Basic CLI Usage

#### 1. Compile LaTeX into Native Microsoft Word
```bash
multiwriter build main.tex -o output.docx --bib references.bib --title "Doctoral Dissertation"
```

#### 2. Audit OpenXML ISO/IEC 29500 Compliance
Verifies that tables have repeating headers, anti-split rows, headings have outline levels, and zero floating text boxes exist:
```bash
multiwriter audit output.docx
```

#### 3. Verify PDF $\leftrightarrow$ DOCX Structural Parity
Audits word count consistency, display items, and detects any unparsed LaTeX tokens:
```bash
multiwriter parity main.pdf output.docx
```

---

## 🧩 Architectural Architecture

```
Multi-Writer/
├── multiwriter/
│   ├── cli.py                     # CLI entrypoint: build, audit, parity commands
│   ├── parser/
│   │   ├── latex_ast.py           # LaTeX environment, document, and table tokenizer
│   │   ├── bib_resolver.py        # BibTeX/BibLaTeX author-year citation resolver
│   │   └── math_extractor.py      # Recursive fraction/root unwrapper & sub/superscripts
│   ├── docx_engine/
│   │   ├── builder.py             # DocxBuilder coordinating OpenXML document lifecycle
│   │   ├── styles.py              # Word Heading 1-4 with w:outlineLvl & typography
│   │   ├── table_formatter.py     # Booktabs table schema, w:tblHeader & w:cantSplit
│   │   └── page_layout.py         # A4 margins, dynamic footers, landscape sections
│   ├── assets/
│   │   ├── vector_converter.py    # 300 DPI vector PDF to PNG converter
│   │   └── equation_renderer.py   # Standalone display equation compiler
│   └── auditor/
│       ├── openxml_compliance.py  # ISO/IEC 29500 schema auditor
│       └── pdf_docx_parity.py     # Structural & textual parity auditor
└── tests/                         # Unit tests covering tables, math, and OpenXML compliance
```

---

## 🧪 Testing

Execute the test suite:
```bash
python3 -m unittest discover tests
```

---

## 📄 License

MIT License. Designed and developed by **Yonatan Ariel Wolberg**.
