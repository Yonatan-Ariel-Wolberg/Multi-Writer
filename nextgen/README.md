# Multi-Writer NextGen — Phase 1 Cross-Platform Architecture Scaffold

**License:** MIT / Apache-2.0 (100% permissive open-source — ZERO GPL, ZERO LGPL, ZERO AGPL — Apple App Store & Google Play Store safe).

`nextgen/` is the clean Phase 1 cross-platform architecture targeting **macOS, Linux, Windows, Android, iOS/iPadOS, and an Offline Web PWA** from **one single-source Canonical Document IR**:

- **`core-cpp/`**: Portable C++20 Document IR, strict RFC 8259 JSON serializer/parser, single-pass XML/LaTeX/Typst escapers, deterministic single-source emitters (**LaTeX**, **Typst**, **ISO/IEC 29500 OpenXML WordprocessingML + native OMML + native Track Changes**), AST telemetry, and a zero-leakage **`extern "C"` C-ABI** (`multiwriter_core.h`).
- **`src-tauri/`**: Tauri v2 Rust host bridging `core-cpp` via static C-ABI FFI (`src/ffi.rs`) and local-first **SQLite WAL + FTS5** persistence (`src/storage.rs` covering Scrivener binder/EAV/snapshots, Plottr multi-book swimlanes, unified Entity Bible & relationship graph, yWriter 7 scene metadata, daily `<WCLog>`, CSL 1.0.2 references, and SHA-256 verified assets), plus thin platform bridges:
  - `gen/android/`: Scoped Storage SAF (`MultiWriterSafPlugin.kt`) + minimal NDK JNI loader (`NativeCoreBridge.java`) — Java/Kotlin strictly confined to the Android host layer.
  - `gen/apple/`: iOS/iPadOS `UIDocumentPicker` security-scoped bookmarks + direct Swift C-ABI wrapper (`DocumentBookmarkPlugin.swift`) over `multiwriter_core.xcframework` — **zero JVM, zero dynamic JIT, zero `fork`/`exec` subprocesses**.
- **`ui/`**: Unified responsive Desktop + iPad/Android Tablet + Offline Web PWA frontend (React 19, TypeScript, Vite, Workbox `vite-plugin-pwa`, TipTap/ProseMirror, CodeMirror 6, bundled KaTeX, PDF.js, DOMPurify, `@dnd-kit/core`, `@xyflow/react`, Apache ECharts, Loro CRDT) with runtime auto-selection (`coreBridge.ts`: Tauri v2 native IPC vs. Emscripten WASM WebWorker + OPFS/IndexedDB offline storage), `44px` touch targets, `env(safe-area-inset-*)`, `dir="auto"` RTL, and WCAG 2.1 AA focus indicators.

---

## Architecture Overview

| Layer | macOS (arm64/x64) | Windows (x64/ARM64) | Linux (x64/arm64) | Android (Tablets/Phones) | iOS / iPadOS | Offline Web PWA |
|---|---|---|---|---|---|---|
| **App Shell** | Tauri v2 (`WKWebView`) | Tauri v2 (`WebView2`) | Tauri v2 (`WebKitGTK 4.1`) | Tauri v2 Mobile + Kotlin SAF bridge | Tauri v2 Mobile + Swift Bookmark bridge | Workbox Service Worker (`vite-plugin-pwa`) |
| **Shared UI** | `nextgen/ui` (TS/React) | Same single codebase | Same single codebase | Same (adaptive tablet/stylus/IME) | Same (Stage Manager, safe areas) | Same (zero external CDNs) |
| **Shared Core** | `libmultiwriter_core.a` | `multiwriter_core.lib` | `libmultiwriter_core.a` | NDK `libmultiwriter_core.so` (16 KB aligned) | Static `multiwriter_core.xcframework` | Emscripten `multiwriter_core.mjs` + `.wasm` |
| **Storage** | SQLite 3 WAL + FTS5 | SQLite 3 WAL + FTS5 | SQLite 3 WAL + FTS5 | SQLite 3 WAL + SAF `DocumentFile` | SQLite 3 WAL + Security Bookmarks | OPFS + IndexedDB |
| **Typesetting** | In-process Typst (Apache-2.0) + Tectonic (MIT) / IR LaTeX + OOXML | In-process Typst (Apache-2.0) + Tectonic (MIT) / IR LaTeX + OOXML | In-process Typst (Apache-2.0) + Tectonic (MIT) / IR LaTeX + OOXML | In-process Typst (Apache-2.0) + IR LaTeX + OOXML | In-process Typst (Apache-2.0) + IR LaTeX + OOXML | Pure-Rust Typst-WASM (Apache-2.0) + C++20 IR LaTeX + OOXML |

---

## Quick Verification & Build Guide

### 1. Build & Run Native C++20 Core Tests (Linux / macOS / Windows)

Always run out-of-source builds (keeping `nextgen/core-cpp/` spotless):

```bash
cmake -S nextgen/core-cpp -B /tmp/mw_core_build \
  -DMW_BUILD_STATIC=ON -DMW_BUILD_SHARED=ON -DMW_BUILD_TESTS=ON
cmake --build /tmp/mw_core_build --parallel
ctest --test-dir /tmp/mw_core_build --output-on-failure --verbose
```

### 2. Cross-Compile `core-cpp` for Emscripten WebAssembly (Offline Web PWA)

```bash
emcmake cmake -S nextgen/core-cpp -B /tmp/mw_core_wasm -DMW_BUILD_WASM=ON
cmake --build /tmp/mw_core_wasm --parallel
# Copy /tmp/mw_core_wasm/multiwriter_core.{mjs,wasm} -> nextgen/ui/public/wasm/
```

### 3. Cross-Compile `core-cpp` for iOS / iPadOS Static `.xcframework`

```bash
# Device slice (arm64)
cmake -S nextgen/core-cpp -B /tmp/mw_ios_arm64 \
  -G Xcode -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_ARCHITECTURES=arm64 \
  -DMW_BUILD_STATIC=ON -DMW_BUILD_SHARED=OFF -DMW_BUILD_TESTS=OFF
cmake --build /tmp/mw_ios_arm64 --config Release

# Simulator slice (arm64 + x86_64)
cmake -S nextgen/core-cpp -B /tmp/mw_ios_sim \
  -G Xcode -DCMAKE_SYSTEM_NAME=iOS -DCMAKE_OSX_SYSROOT=iphonesimulator \
  -DCMAKE_OSX_ARCHITECTURES="arm64;x86_64" \
  -DMW_BUILD_STATIC=ON -DMW_BUILD_SHARED=OFF -DMW_BUILD_TESTS=OFF
cmake --build /tmp/mw_ios_sim --config Release

xcodebuild -create-xcframework \
  -library /tmp/mw_ios_arm64/Release-iphoneos/libmultiwriter_core.a \
  -headers nextgen/core-cpp/include \
  -library /tmp/mw_ios_sim/Release-iphonesimulator/libmultiwriter_core.a \
  -headers nextgen/core-cpp/include \
  -output /tmp/multiwriter_core.xcframework
```

### 4. Cross-Compile `core-cpp` for Android NDK (`arm64-v8a` / `x86_64`, 16 KB Page-Aligned)

```bash
cmake -S nextgen/core-cpp -B /tmp/mw_android_arm64 \
  -DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 \
  -DMW_BUILD_SHARED=ON -DMW_BUILD_STATIC=OFF -DMW_BUILD_TESTS=OFF
cmake --build /tmp/mw_android_arm64 --parallel
```

### 5. Build Tauri v2 Desktop & Mobile Apps (`nextgen/src-tauri/`)

```bash
cd nextgen/ui && npm install && npm run build
cd ../src-tauri
cargo tauri build                  # macOS / Linux / Windows
cargo tauri ios build              # iOS / iPadOS IPA (macOS host w/ Xcode)
cargo tauri android build --aab    # Android Play Store AAB / F-Droid APK
```

Optional in-process Rust engines can be enabled via Cargo features without adding any copyleft code:

```bash
cargo build --features full-local-engines
```

---

## Single Canonical IR Contract

All three emitters (`emit_latex`, `emit_typst`, `emit_ooxml_document_xml`) consume the identical `DocumentIR` v1.0.0 schema mirrored in:
- C++20: `nextgen/core-cpp/include/multiwriter/ir.hpp`
- Rust: `nextgen/src-tauri/src/ffi.rs`
- TypeScript: `nextgen/ui/src/ir/schema.ts`

See [LICENSE-AUDIT.md](./LICENSE-AUDIT.md) for the complete SPDX dependency compliance ledger.
