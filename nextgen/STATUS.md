# Experimental Next-Gen Architecture Prototype (`nextgen/`)

> **Status: Experimental / Unshipped Prototype — NOT part of Multi-Writer v1.x releases.**

The files under `nextgen/` (`core-cpp/`, `src-tauri/`, `ui/`, Android/Apple stubs) are an **early architectural exploration** for a potential future C++/Rust/Tauri mobile+desktop rewrite.

- **Production Desktop & CLI Application:** Lives in `multi_writer/` and `multiwriter/` (Python 3.9+, PySide6 LGPLv3, pure-Python OOXML/OMML/LaTeX/Calc/Stats/Offline-Ollama).
- **Production Web Studio PWA:** Lives in `docs/index.html` (mirrored to `index.html` and published to `gh-pages`).
- **CI & Releases:** GitHub Actions (`ci.yml`, `build-release.yml`) tests, signs attestations for, and packages ONLY the production Python + Web Studio application. `nextgen/` is intentionally excluded from production builds until it reaches feature parity and full CI coverage.
