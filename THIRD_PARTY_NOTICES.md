# Third-Party Notices & Commercial License Compliance

**Multi-Writer** is engineered for **100% commercial-safe redistribution** using strictly permissive (MIT, Apache-2.0, BSD, PSF-2.0) dependencies and **LGPLv3 dynamic linking** for the official Qt for Python (`PySide6`) desktop runtime.

No strong-copyleft (`GPLv3` / `AGPLv3`) packages are bundled in official Multi-Writer desktop installers, portable archives, or All-in-One Offline-AI bundles.

---

## 1. LGPLv3 Dynamic-Linking Compliance Notice (`PySide6` / Qt 6)

- **Component:** Qt for Python (`PySide6`, `PySide6-Addons`, `shiboken6`) and underlying **Qt 6** C++ libraries (including `QtCore`, `QtGui`, `QtWidgets`, `QtNetwork`, `QtPrintSupport`, `QtSvg`, `QtWebChannel`, `QtWebEngineCore`, `QtWebEngineWidgets`).
- **Copyright:** The Qt Company Ltd. and Qt Contributors.
- **License:** GNU Lesser General Public License, Version 3.0 (**LGPLv3**) (with QtWebEngine Chromium subcomponents under BSD/MIT/LGPL compatible open-source terms).
- **Dynamic Linking & Relinking Compliance (LGPLv3 Section 4(d)(1) & Section 4(e)):**
  - Official Multi-Writer standalone desktop distributions are packaged via PyInstaller **`--onedir`** mode so that `PySide6` and Qt 6 shared libraries (`*.dll` on Windows, `*.dylib` / `.framework` on macOS, `*.so*` on Linux) remain separate, dynamically linked shared libraries inside the application directory (`_internal/PySide6/` or `Contents/Frameworks/`).
  - Multi-Writer does **not** statically link Qt 6 / PySide6 binaries. End users may inspect, replace, or relink these shared libraries with a binary-compatible modified version of Qt 6 / PySide6.
  - Multi-Writer's own source code (`multi_writer/`, `multiwriter/`, `nextgen/`) is **Proprietary — All Rights Reserved** (Copyright (c) 2026 Yonatan Ariel Wolberg; see `LICENSE`).
  - Official release builds explicitly exclude `PyQt6` (`--exclude-module PyQt6`). An optional legacy developer extra (`pip install -e ".[pyqt6]"`) exists solely for local developer environments and is never shipped in official Multi-Writer releases.
- **Corresponding Source Code & Verbatim License Texts (LGPLv3 Section 4(b)):**
  - Qt 6 Official Source Archives: <https://download.qt.io/official_releases/qt/>
  - Qt for Python (`PySide6`) Git Repository: <https://code.qt.io/cgit/pyside/pyside-setup.git>
  - Local Verbatim LGPLv3 License Text: [licenses/LGPL-3.0.txt](licenses/LGPL-3.0.txt) (<https://www.gnu.org/licenses/lgpl-3.0.txt>)
  - Local Verbatim GPLv3 License Text (incorporated by LGPLv3 §4(b)): [licenses/GPL-3.0.txt](licenses/GPL-3.0.txt) (<https://www.gnu.org/licenses/gpl-3.0.txt>)

---

## 2. Pre-Bundled Offline AI Models (100% Pure Apache-2.0, US/EU Provenance)

Official Multi-Writer All-in-One Offline-AI bundles ship strictly **Apache-2.0** open-weight models of verified US/European provenance with zero commercial field-of-use restrictions:

| Model Identifier | Provider & Origin | License | Role |
|---|---|---|---|
| **`smollm2:1.7b`** | Hugging Face (USA / France) | **Apache-2.0** | **Default Pre-Bundled Offline AI Model** (~1.05 GB disk, ~1.5 GB RAM) |
| **`smollm2:360m`** | Hugging Face (USA / France) | **Apache-2.0** | Ultra-lightweight optional model (~270 MB disk, ~500 MB RAM) |
| **`granite3.1-dense:2b`** | IBM Research (USA) | **Apache-2.0** | Enterprise/academic optional model (~1.5 GB disk, ~1.9 GB RAM) |

### Apache License 2.0 Notice (Apache-2.0 Section 4(a))
Licensed under the Apache License, Version 2.0 (the "License"); you may not use these components except in compliance with the License. A full verbatim copy of the License is bundled locally at [licenses/APACHE-2.0.txt](licenses/APACHE-2.0.txt) and is also available at <https://www.apache.org/licenses/LICENSE-2.0>. Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.

---

## 3. MIT-Licensed Components

The following core application modules, bundled runtimes, and Python dependencies are distributed under the **MIT License**:

- **Multi-Writer** (`multiwriter/`, `multi_writer/`, `nextgen/`, Web PWA) — Copyright (c) 2026 Yonatan Ariel Wolberg (**Proprietary — All Rights Reserved**, see [LICENSE](LICENSE))
- **Ollama** (portable rootless local LLM runtime, CPU-only Eco bundle) — Copyright (c) Ollama (**MIT**, <https://github.com/ollama/ollama/blob/main/LICENSE>)
- **KaTeX** (fast math typesetting library used in Web Studio / Live Preview) — Copyright (c) Khan Academy (**MIT License**, <https://github.com/KaTeX/KaTeX/blob/main/LICENSE>)
- **Tectonic** (optional self-contained TeX/LaTeX compilation engine) — Copyright (c) The Tectonic Project (**MIT**)
- **python-docx** (ISO/IEC 29500 `.docx` document engine) — (**MIT**)
- **pybtex** (BibTeX / BibLaTeX bibliographic parser) — (**MIT**)
- **plotly** (interactive data visualization library) — (**MIT**)
- **duckdb** (optional analytical SQL/Parquet engine) — (**MIT**)

---

## 4. Apache-2.0 & Dual Permissive Dependencies

- **Typst** (optional sub-second offline PDF typesetting engine) — Copyright (c) The Typst Project (**Apache-2.0**, <https://typst.app/>)
- **cryptography** (PyCA — AES-256-GCM / PBKDF2-HMAC-SHA256 vault encryption) — Dual-licensed under **Apache-2.0** OR **BSD-3-Clause**
- **SmolLM2 (`smollm2:1.7b`, `smollm2:360m`)** — Hugging Face (**Apache-2.0**)
- **Granite 3.1 Dense (`granite3.1-dense:2b`)** — IBM (**Apache-2.0**)

---

## 5. BSD & PSF-2.0 Permissive Components

- **pypdf** (PDF inspection, page verification & annotation extraction) — **BSD-3-Clause**
- **lxml** (fast XML/OOXML processing) — **BSD-3-Clause**
- **Python-Markdown (`markdown`)** (Markdown-to-HTML rendering) — **BSD-3-Clause**
- **NumPy (`numpy`)** (optional scientific array & numerical computing) — **BSD-3-Clause** (<https://numpy.org/doc/stable/license.html>)
- **SciPy (`scipy`)** (optional statistical & scientific computing) — **BSD-3-Clause** (<https://scipy.org/>)
- **Pandas (`pandas`)** (optional tabular data analysis & manipulation) — **BSD-3-Clause** (<https://pandas.pydata.org/>)
- **Matplotlib (`matplotlib`)** (optional publication vector plotting engine) — **PSF-based / BSD-compatible** (<https://matplotlib.org/stable/users/project/license.html>)
- **Seaborn (`seaborn`)** (optional statistical visualization built on Matplotlib) — **BSD-3-Clause** (<https://github.com/mwaskom/seaborn/blob/master/LICENSE.md>)
- **Inno Setup** (Windows per-user setup wizard compiler, `installer/setup.iss`) — **Inno Setup License (Modified BSD-style permissive)**
- **defusedxml** (XXE-hardened XML parser) — **PSF-2.0**
- **Pillow** (image processing & icon generation) — **MIT-CMU (HPND)**

---

## 6. Verification & Reproducibility

To verify the exact runtime GUI binding and license classification in any Multi-Writer environment, run:

```bash
python3 -c "from multi_writer.ui.qt_compat import get_qt_binding_info; print(get_qt_binding_info())"
```

Official desktop distributions report `binding: "PySide6"`, `license: "LGPLv3"`, and `commercial_safe: True`.
