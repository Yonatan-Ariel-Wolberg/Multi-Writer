# Multi-Writer System Architecture

Multi-Writer is engineered around an honest, modular, **two-generation architecture** spanning the production Python dual-engine & desktop studio (`multiwriter/` + `multi_writer/`) and the **100% permissive cross-platform `nextgen/` architecture** targeting desktop, tablet, mobile, and Web PWA.

---

## 1. Current Python Stack (`multiwriter/` & `multi_writer/`)

```
┌────────────────────────────────────────────────────────────────────────────┐
│                    Python Multi-Writer Packages (v1.1.0)                   │
├────────────────────────────────────────────────────────────────────────────┤
│ 1. Core Dual-Engine Framework (`multiwriter/`, MIT License)                │
│    • Balanced-brace LaTeX AST parser, math extractor & BibTeX resolver     │
│    • Hardened Overleaf/TeX compiler (`-norc`, `-no-shell-escape`, `--`)    │
│    • ISO/IEC 29500 Native Word OpenXML builder (`python-docx`, `lxml`)     │
│    • Native OMML math (`<m:oMath>`), booktabs headers, auto-landscape      │
│    • Automated OpenXML compliance & PDF <-> DOCX parity auditors           │
├────────────────────────────────────────────────────────────────────────────┤
│ 2. Offline Writing & Analytics Modules (`multi_writer/`, MIT core)         │
│    • Project binder, Scrivener Corkboard/Outliner, Plottr timeline, yWriter│
│    • Pure-Python BM25 full-text inverted index (`rust_accelerator.py`)     │
│    • AES-256-GCM encrypted project vaults (`cryptography`)                 │
│    • Offline Calc workbook, statistical engines & KNIME-style DAG nodes    │
│    • Optional local LLM integration via loopback HTTP (llama.cpp / Ollama  │
│      on `http://127.0.0.1:11434`) with rule-based heuristic NLP fallback   │
├────────────────────────────────────────────────────────────────────────────┤
│ 3. Optional Legacy Desktop GUI (`multi-writer[gui]`, PyQt6 — GPLv3)        │
│    • Desktop-only Qt6 interface (`PyQt6` + `PyQt6-WebEngine`)              │
│    • NOTE: PyQt6 is licensed under Riverbank GPLv3 (not MIT/LGPLv3).       │
│      Standalone PyInstaller desktop bundles therefore carry GPLv3 terms    │
│      and are typically ~150–250 MB due to Qt6 + Chromium WebEngine.        │
└────────────────────────────────────────────────────────────────────────────┘
```

### Licensing & Footprint Clarity
- **Core Python Packages (`multiwriter/` & core `multi_writer/`):** Licensed under the **MIT License** (`LICENSE`). Core dependencies (`python-docx`, `pypdf`, `Pillow`, `lxml`) are 100% permissive.
- **Optional Legacy PyQt6 Desktop GUI (`pip install -e ".[gui]"`):** `PyQt6` and `PyQt6-WebEngine` are distributed under **GPLv3**. Because Riverbank PyQt6 is GPLv3 and bundles Qt/Chromium binaries, frozen PyInstaller installers are desktop-only (Windows, macOS, Linux), are substantially larger than pure-Python installs, and cannot be distributed via the Apple App Store.
- **Full-Text Search Engine (`multi_writer/core/rust_accelerator.py`):** Operates as a pure-Python BM25 inverted index with zero compiled Rust extension in the legacy Python package; native compiled C++20/Rust indexing is implemented in `nextgen/`.
- **Local AI Runtime (`multi_writer/ai/offline_ai.py`):** Communicates with an optional user-managed `llama.cpp` or `Ollama` server over loopback HTTP (`http://127.0.0.1:11434`), avoiding bundled gigabyte model weights and falling back cleanly to pure-Python heuristic NLP when no local server is running.

---

## 2. Next-Generation Cross-Platform Architecture (`nextgen/` — 100% MIT / Apache-2.0)

To support **macOS, Windows, Linux, Android, iOS / iPadOS, and Web PWA** cleanly from a single permissive open-source stack with zero GPL/LGPL/AGPL contamination:

| Layer | Technology Stack | License | Target Platforms |
|---|---|---|---|
| **App Shell** | **Tauri v2** (`WKWebView` / `WebView2` / `WebKitGTK` / Tauri Mobile) + Registered **Service Worker PWA** | MIT / Apache-2.0 | macOS, Windows, Linux, Android, iOS / iPadOS, Web PWA |
| **Native Core Engine** | **C++20 / Rust** shared core (`nextgen/core-cpp/` + `nextgen/src-tauri/`) compiled natively (and to WASM for Web) | MIT / Apache-2.0 | Desktop (x64/arm64), Android NDK, iOS XCFramework, WebAssembly |
| **Unified UI Layer** | **TypeScript** single-source responsive editor & studio (`nextgen/ui/`) with adaptive desktop/tablet touch ergonomics | MIT / Apache-2.0 | All 5 OSes + Web PWA |
| **Persistence & Sync** | Local-first structured storage (SQLite WAL / OPFS / CRDT) | Public Domain / MIT | Offline-first across Desktop, Tablet, Mobile & Web |

This clean separation guarantees that:
1. Researchers using the CLI dual-engine (`multiwriter build / audit / parity / dual`) get a lightweight, 100% MIT Python package with zero GUI bloat.
2. Desktop users who want the existing Qt6 workstation can opt into `pip install -e ".[gui]"` with transparent GPLv3 disclosure.
3. Cross-platform desktop, tablet, mobile (iPadOS/iOS/Android), and Web PWA deployments build on the 100% permissive **Tauri v2 + C++20/Rust + TypeScript** stack in `nextgen/`.
