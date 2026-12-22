"""
Multi-Writer — BM25 Text Indexing Engine & Native Accelerator Hook
======================================================================
Module:       multi_writer.core.rust_accelerator
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (optional native `multi_writer_core_rs` extension)

Purpose:
    Provides fast full-text BM25 ranked search across multi-volume manuscripts
    and project documents. Defaults to a pure-Python inverted index and
    transparently dispatches to a compiled Rust extension (`multi_writer_core_rs`)
    whenever one is installed in the host Python environment.

Key Invariants & Design Notes:
    - Maintains O(1) per-document term-frequency lookups and evicts stale
      tokens on re-indexing so deleted words never leak into search results or
      skew document-frequency (DF) statistics.
    - Uses Lucene-style positive-definite IDF (`log(1 + ...)`) and denominator
      clamping so small corpora (including 1-2 documents) never produce negative
      scores or division-by-zero errors.
"""

import re
import math
from collections import Counter
from typing import List, Dict, Set, Tuple, Optional, Any


class HighPerformanceTextIndexer:
    """
    Pure-Python BM25 inverted index and multi-volume search engine (default),
    with transparent dispatch to an optional `multi_writer_core_rs` native module when present.
    """
    _TOKEN_RE = re.compile(r"\b[A-Za-z0-9'-]+\b")

    def __init__(self):
        self.use_rust: bool = False
        self._rust_module: Optional[Any] = None
        self._doc_term_freqs: Dict[str, Dict[str, int]] = {}
        self._inverted_index: Dict[str, Set[str]] = {}
        self._doc_lengths: Dict[str, int] = {}
        self._total_docs: int = 0
        self._avg_doc_len: float = 0.0

        self._detect_rust_accelerator()

    def _detect_rust_accelerator(self):
        """Checks whether an optional compiled `multi_writer_core_rs` extension is installed."""
        try:
            import multi_writer_core_rs  # type: ignore
            # Support both stateful PyO3 class bindings (TextIndexer) and flat module functions
            if hasattr(multi_writer_core_rs, "TextIndexer"):
                self._rust_module = multi_writer_core_rs.TextIndexer()
            else:
                self._rust_module = multi_writer_core_rs
            self.use_rust = True
        except ImportError:
            # Pure-Python BM25 fallback keeps zero-compile portability across platforms
            self._rust_module = None
            self.use_rust = False

    def _evict_doc_tokens(self, doc_id: str) -> None:
        """Removes all previously indexed tokens for doc_id from the inverted index."""
        old_tf = self._doc_term_freqs.pop(doc_id, None)
        if old_tf:
            for old_tok in old_tf.keys():
                postings = self._inverted_index.get(old_tok)
                if postings is not None:
                    postings.discard(doc_id)
                    # Prune empty posting sets to prevent unbounded vocabulary growth and stale DF counts
                    if not postings:
                        del self._inverted_index[old_tok]
        self._doc_lengths.pop(doc_id, None)

    def _recompute_stats(self) -> None:
        self._total_docs = len(self._doc_term_freqs)
        if self._total_docs > 0:
            self._avg_doc_len = sum(self._doc_lengths.values()) / self._total_docs
        else:
            self._avg_doc_len = 0.0

    def index_document(self, doc_id: str, text: str) -> None:
        """Indexes or re-indexes document text, evicting any stale tokens from prior versions."""
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "index_document"):
            self._rust_module.index_document(doc_id, text)
            return

        # Evict previous tokens when re-indexing an existing doc_id
        if doc_id in self._doc_term_freqs:
            self._evict_doc_tokens(doc_id)

        tokens = [t.lower() for t in self._TOKEN_RE.findall(text or "")]
        tf_map = dict(Counter(tokens))

        self._doc_term_freqs[doc_id] = tf_map
        self._doc_lengths[doc_id] = len(tokens)

        for tok in tf_map.keys():
            postings = self._inverted_index.get(tok)
            if postings is None:
                self._inverted_index[tok] = {doc_id}
            else:
                postings.add(doc_id)

        self._recompute_stats()

    def remove_document(self, doc_id: str) -> None:
        """Removes a document completely from the search index."""
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "remove_document"):
            self._rust_module.remove_document(doc_id)
            return

        if doc_id in self._doc_term_freqs:
            self._evict_doc_tokens(doc_id)
            self._recompute_stats()

    def search(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """
        Executes BM25 ranked search across all indexed documents using O(1) term-frequency lookup.
        Returns list of (doc_id, score) pairs sorted by descending relevance.
        """
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "search"):
            return list(self._rust_module.search(query, top_k))

        query_terms = [t.lower() for t in self._TOKEN_RE.findall(query or "")]
        if not query_terms or self._total_docs == 0:
            return []

        # Standard Okapi BM25 saturation (k1) and length-normalization (b) hyperparameters
        k1 = 1.5
        b = 0.75
        scores: Dict[str, float] = {}
        # Clamp avg_len >= 1.0 to avoid ZeroDivisionError when all indexed docs are empty
        avg_len = max(1.0, self._avg_doc_len)

        for term in query_terms:
            matching_docs = self._inverted_index.get(term)
            if not matching_docs:
                continue
            df = len(matching_docs)

            # Lucene-style +1.0 smoothed IDF stays strictly non-negative even when df > N/2
            idf = math.log(1.0 + (self._total_docs - df + 0.5) / (df + 0.5))

            for doc_id in matching_docs:
                doc_len = self._doc_lengths.get(doc_id, 1)
                tf = self._doc_term_freqs[doc_id].get(term, 0)
                if tf <= 0:
                    continue

                numerator = tf * (k1 + 1.0)
                denominator = tf + k1 * (1.0 - b + b * (doc_len / avg_len))
                # Guard denominator against pathological near-zero floating-point edge cases
                bm25_term = idf * (numerator / max(1e-9, denominator))
                scores[doc_id] = scores.get(doc_id, 0.0) + bm25_term

        sorted_results = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        return sorted_results[:top_k]

    def clear(self) -> None:
        """Resets the index."""
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "clear"):
            self._rust_module.clear()
            return

        self._doc_term_freqs.clear()
        self._inverted_index.clear()
        self._doc_lengths.clear()
        self._total_docs = 0
        self._avg_doc_len = 0.0
