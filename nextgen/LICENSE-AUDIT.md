# Multi-Writer NextGen — Dependency & App-Store License Compliance Audit

**Policy:** Every runtime, static, dynamic, and build dependency in `nextgen/` MUST carry a permissive or weak-file-copyleft App-Store-compatible open-source license (**MIT, Apache-2.0, BSD-2/3-Clause, ISC, Zlib, Public Domain, or MPL-2.0**).
**Hard Floor:** **ZERO GPL, ZERO LGPL, ZERO AGPL, ZERO CPAL** across all 6 targets (macOS, Linux, Windows, Android, iOS/iPadOS, Offline Web PWA).

---

## 1. `nextgen/core-cpp/` (Portable C++20 Core Engine)

| Component | Version / Standard | License (SPDX) | Link Mode | iOS App Store Safe? |
|---|---|---|---|---|
| `multiwriter_core` (IR, RFC 8259 JSON, LaTeX/Typst/OOXML emitters, C-ABI) | C++20 stdlib only | `MIT` | Static `.a`/`.xcframework`, Shared `.so`/`.dylib`/`.dll`, WASM | **YES** (zero third-party runtime deps) |
| Optional Phase 1b XML/ZIP helpers (`pugixml`, `miniz`) — documented only | N/A (not yet linked) | `MIT` | Static | **YES** |

---

## 2. `nextgen/src-tauri/` (Tauri v2 Cross-Platform Rust Host)

### Core Dependencies (`Cargo.toml`)

| Crate | Version | License (SPDX) | Purpose | iOS / Play Store Safe? |
|---|---|---|---|---|
| `tauri` | `2` | `MIT OR Apache-2.0` | Native OS WebView host (`WKWebView`, `WebView2`, `WebKitGTK`, Android WebView) | **YES** |
| `tauri-build` | `2` | `MIT OR Apache-2.0` | Build script codegen | **YES** |
| `cc` | `1` | `MIT OR Apache-2.0` | Compiles `core-cpp` static C++20 archive | **YES** |
| `serde` | `1` | `MIT OR Apache-2.0` | Canonical IR / IPC serialization | **YES** |
| `serde_json` | `1` | `MIT OR Apache-2.0` | JSON transport | **YES** |
| `rusqlite` (`bundled`) | `0.32` | `MIT` (bundles SQLite 3 `Public Domain`) | Local-first WAL + FTS5 project persistence | **YES** |
| `uuid` | `1` | `MIT OR Apache-2.0` | Immutable snapshot & entity IDs | **YES** |
| `thiserror` | `2` | `MIT OR Apache-2.0` | Structured error types | **YES** |
| `chrono` | `0.4` | `MIT OR Apache-2.0` | ISO-8601 UTC timestamps | **YES** |

### Optional Feature-Gated In-Process Engines (`Cargo.toml` `[features]`)

| Feature Flag | Crate | License (SPDX) | Purpose | iOS / Play Store Safe? |
|---|---|---|---|---|
| `typst-engine` | `typst` | `Apache-2.0` | In-process fast PDF typesetting (zero subprocesses) | **YES** |
| `csl-engine` | `hayagriva` | `MIT OR Apache-2.0` | Native CSL 1.0.2 & BibLaTeX bibliography engine | **YES** |
| `grammar-engine` | `harper-core` | `Apache-2.0` | Offline English grammar & prose checking | **YES** |
| `crdt-sync` | `loro` | `MIT` | Local-first rich-text & tree CRDT sync | **YES** |
| `data-bridge` | `duckdb` (`bundled`) | `MIT` | Read-only analytical data & asset bridge | **YES** |

### Thin Platform Host Bridges (`gen/android/` & `gen/apple/`)

| Bridge | Language | License (SPDX) | Scope |
|---|---|---|---|
| `gen/android/MultiWriterSafPlugin.kt` | Kotlin (AndroidX `DocumentFile` — `Apache-2.0`) | `MIT` | Scoped Storage SAF URI persistence & UTF-8 I/O only |
| `gen/android/NativeCoreBridge.java` | Java (Android NDK JNI) | `MIT` | Loads `libmultiwriter_core.so` on Android only |
| `gen/apple/DocumentBookmarkPlugin.swift` | Swift (Apple `Foundation`/`UIKit`) | `MIT` | `UIDocumentPicker` security-scoped bookmarks + static C-ABI bridge |

---

## 3. `nextgen/ui/` (Unified Desktop + Tablet + Offline Web PWA)

### Runtime Dependencies (`package.json`)

| Package | Version | License (SPDX) | Purpose | iOS / Web Safe? |
|---|---|---|---|---|
| `react` / `react-dom` | `^19.0.0` | `MIT` | Responsive UI rendering | **YES** |
| `@tauri-apps/api` | `^2.2.0` | `MIT OR Apache-2.0` | Tauri v2 native IPC bridge | **YES** |
| `@tiptap/core` / `@tiptap/pm` | `^2.11.0` | `MIT` | ProseMirror WYSIWYG structured editor | **YES** |
| `codemirror` / `@codemirror/lang-markdown` | `^6.x` | `MIT` | Source-mode LaTeX / Typst / Markdown editor | **YES** |
| `katex` | `^0.16.21` | `MIT` | Bundled offline math preview (zero CDN) | **YES** |
| `pdfjs-dist` | `^4.10.38` | `Apache-2.0` | Offline PDF rendering surface | **YES** |
| `dompurify` | `^3.2.4` | `Apache-2.0 OR MPL-2.0` | Strict XSS sanitization | **YES** |
| `@dnd-kit/core` | `^6.3.1` | `MIT` | Accessible pointer/touch drag-and-drop (Plottr & Binder) | **YES** |
| `@xyflow/react` | `^12.4.0` | `MIT` | Entity Bible relationship graph | **YES** |
| `echarts` | `^5.6.0` | `Apache-2.0` | Interactive Data Bridge charts | **YES** |
| `loro-crdt` | `^1.4.0` | `MIT` | Browser/WASM CRDT collaboration & offline sync | **YES** |

### Development & Build Dependencies (`package.json`)

| Package | Version | License (SPDX) | Purpose |
|---|---|---|---|
| `vite` / `@vitejs/plugin-react` | `^6.1.0` / `^4.3.4` | `MIT` | Offline production bundling |
| `vite-plugin-pwa` (Workbox) | `^0.21.1` | `MIT` | Real Service Worker precaching for air-gapped PWA |
| `typescript` | `^5.7.3` | `Apache-2.0` | Strict static type checking |
| `@types/{react,react-dom,dompurify}` | `^19` / `^3` | `MIT` | TypeScript declarations |

---

## 4. Disqualified Copyleft / App-Store-Incompatible Packages Permanently Excluded

The following packages were audited and **permanently excluded** from `nextgen/` to guarantee 100% permissive licensing and Apple App Store compliance:

| Excluded Package | License | Disqualification Reason | Approved Permissive Replacement in `nextgen/` |
|---|---|---|---|
| `PyQt6` / `PyQt6-WebEngine` | **GPLv3** | Incompatible with Apple App Store DRM/TOS; contradicts MIT license | **Tauri v2** (`MIT/Apache-2.0`) native OS WebViews |
| `Qt6` (static iOS build) | **LGPLv3** | Static linking on locked-down iOS violates LGPLv3 relinkability clause | **Tauri v2** + **C++20 `core-cpp`** (`MIT`) |
| `citeproc-js` / `citation-js` | **AGPLv3 / CPAL** | Copyleft contamination via transitive `citeproc-js` dependency | **Hayagriva** (`MIT/Apache-2.0`) in Rust |
| `HyperFormula` | **GPLv3** | Copyleft spreadsheet engine; replaced by lean Data Bridge | **DuckDB** (`MIT`) + external Python/R/Quarto scripts |
| `Nuspell` | **LGPLv3** | Static-linking relinkability hazard on iOS | **Harper** (`Apache-2.0`) / **SymSpell** (`MIT`) |
| `GraalVM + Gluon Substrate` | **GPLv3** | Incompatible with iOS App Store distribution; heavy JVM AOT footprint | **C++20 `core-cpp`** (`MIT`) + **Swift/Kotlin thin host bridges** |

---

**Audit Verdict:** `PASS` — 0 GPL, 0 LGPL, 0 AGPL, 0 CPAL dependencies across all manifests (`CMakeLists.txt`, `Cargo.toml`, `package.json`).
