# Multi-Writer System Architecture

## Strategic Architecture: The Decoupled Hybrid Pattern

Multi-Writer implements the **Decoupled Hybrid Architecture** utilized by modern industry leaders (such as VS Code, Obsidian, and LM Studio):

```
┌────────────────────────────────────────────────────────────────────────┐
│                   Multi-Writer Application Layers                      │
├────────────────────────────────────────────────────────────────────────┤
│ 1. Application & Editor Layer (Python 3.12 + Qt6)                      │
│    • Compiled native C++ GUI widgets (QTextEdit, QSplitter, QTreeWidget)│
│    • Document Transforms (Markdown, LaTeX, DOCX, ODT, RTF)             │
│    • Scrivener Corkboard, Outliner, Plottr Timeline, Entity Bible      │
│    • Zero bloat, instant launch (< 30 MB package size)                 │
├────────────────────────────────────────────────────────────────────────┤
│ 2. AI & Heavy Tensor Engine (C/C++ via llama.cpp / Ollama)             │
│    • Dedicated C/C++ engine running optimized AVX-512, Metal & CUDA   │
│    • Localhost IPC / HTTP (http://127.0.0.1:11434)                     │
│    • Zero binary bloat: no multi-gigabyte GGUF models bundled into app │
│    • Offline NLP Heuristic fallback when no external server is running │
├────────────────────────────────────────────────────────────────────────┤
│ 3. High-Performance Text Indexing (Optional Rust Acceleration / PyO3)  │
│    • Sub-millisecond inverted BM25 indexing across millions of words  │
│    • Seamless optional PyO3 / C-FFI Rust accelerator bridge            │
│    • Pure-Python fallback ensures 100% portability on all machines     │
└────────────────────────────────────────────────────────────────────────┘
```

### 1. Application & Editor Layer: Python + Qt6
- **Native Speed**: PyQt6 wraps Qt's battle-tested C++ GUI widgets. Text layout, scroll events, font rendering, and syntax highlighting execute in native C++.
- **Maintainability & Portability**: Python provides clean, air-gapped text manipulation for Scrivener corkboards, BibTeX formatting, Word (.docx) generation, and LibreOffice (.odt) packages.

### 2. AI & Heavy Tensor Engine: C/C++ via llama.cpp / Ollama
- **Hardware Acceleration**: Neural network inference is handled by llama.cpp or Ollama using SIMD/AVX-512 on CPU and CUDA/ROCm/Metal on GPU.
- **Zero Binary Bloat**: By communicating over localhost loopback IPC, Multi-Writer stays under 30 MB while giving authors access to models like Llama 3, Mistral, Gemma, and Phi.
- **Pure-Python Heuristic Fallback**: In completely offline, air-gapped environments without any AI runtime, Multi-Writer uses its built-in rule-based NLP engine for dialogue tracking, entity extraction, and chapter splitting.

### 3. Optional Rust Acceleration: PyO3
- **Massive Volume Indexing**: For multi-million word fantasy and sci-fi series, the text indexer utilizes a PyO3 Rust extension (`multi_writer_core_rs`) for sub-millisecond retrieval.
- **Graceful Fallback**: If no Rust compiler is installed, the optimized pure-Python BM25 indexer transparently handles full-text search.
