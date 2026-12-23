"""
Multi-Writer — Pure-Python Okapi BM25 Inverted Index Search Engine
======================================================================
Module:       multi_writer.core.rust_accelerator
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (collections, math, re, typing)

Purpose:
    Provides fast, deterministic, zero-dependency Okapi BM25 full-text ranked
    search across multi-volume manuscripts and project documents using an
    in-memory pure-Python inverted index.

    Note: The legacy module filename ``rust_accelerator.py`` is preserved
    strictly for backwards-compatible import paths across existing callers and
    tests. Multi-Writer ships 100% pure Python here with zero native FFI
    stubs or nonexistent external DLL dependencies.

Key Invariants & Design Notes:
    - Maintains O(1) per-document term-frequency lookups and O(1) incremental
      corpus length tracking (``_total_tokens``) while evicting stale tokens on
      re-indexing so deleted words never leak into search results or skew
      document-frequency (DF) statistics.
    - Uses Lucene-style positive-definite IDF (``log(1 + ...)``) and
      denominator clamping so small corpora (including 1–2 documents or empty
      documents) never produce negative scores or division-by-zero errors.
"""

from collections import Counter
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple


class HighPerformanceTextIndexer:
    """
    Pure-Python Okapi BM25 inverted index and multi-volume full-text search engine.
    """

    BACKEND: str = "pure_python"
    _TOKEN_RE = re.compile(r"\b[A-Za-z0-9'-]+\b")

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        self.backend: str = self.BACKEND
        self.use_rust: bool = False
        self._rust_module: Optional[Any] = None
        self._k1: float = float(k1)
        self._b: float = float(b)
        self._doc_term_freqs: Dict[str, Dict[str, int]] = {}
        self._inverted_index: Dict[str, Set[str]] = {}
        self._doc_lengths: Dict[str, int] = {}
        self._total_tokens: int = 0
        self._total_docs: int = 0
        self._avg_doc_len: float = 0.0

    def _evict_doc_tokens(self, doc_id: str) -> None:
        """Removes all previously indexed tokens for ``doc_id`` from the inverted index."""
        old_tf = self._doc_term_freqs.pop(doc_id, None)
        if old_tf:
            for old_tok in old_tf.keys():
                postings = self._inverted_index.get(old_tok)
                if postings is not None:
                    postings.discard(doc_id)
                    # Prune empty posting sets to prevent unbounded vocabulary growth and stale DF counts
                    if not postings:
                        del self._inverted_index[old_tok]
        old_len = self._doc_lengths.pop(doc_id, 0)
        self._total_tokens = max(0, self._total_tokens - old_len)

    def _recompute_stats(self) -> None:
        self._total_docs = len(self._doc_term_freqs)
        if self._total_docs > 0:
            self._avg_doc_len = self._total_tokens / float(self._total_docs)
        else:
            self._avg_doc_len = 0.0

    def index_document(self, doc_id: str, text: str) -> None:
        """Indexes or re-indexes document text, evicting any stale tokens from prior versions."""
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "index_document"):
            self._rust_module.index_document(doc_id, text)
            return

        if doc_id in self._doc_term_freqs:
            self._evict_doc_tokens(doc_id)

        tokens = [t.lower() for t in self._TOKEN_RE.findall(text or "")]
        tf_map = dict(Counter(tokens))
        doc_len = len(tokens)

        self._doc_term_freqs[doc_id] = tf_map
        self._doc_lengths[doc_id] = doc_len
        self._total_tokens += doc_len

        inverted = self._inverted_index
        for tok in tf_map.keys():
            postings = inverted.get(tok)
            if postings is None:
                inverted[tok] = {doc_id}
            else:
                postings.add(doc_id)

        self._recompute_stats()

    def index_documents(self, documents: Dict[str, str]) -> None:
        """Batch-indexes a mapping of ``{doc_id: text}``."""
        for doc_id, text in (documents or {}).items():
            self.index_document(doc_id, text)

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
        Executes Okapi BM25 ranked search across all indexed documents using O(1)
        term-frequency lookups. Returns ``(doc_id, score)`` pairs sorted by
        descending relevance.
        """
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "search"):
            return list(self._rust_module.search(query, top_k))

        query_terms = [t.lower() for t in self._TOKEN_RE.findall(query or "")]
        if not query_terms or self._total_docs == 0 or top_k <= 0:
            return []

        k1 = self._k1
        b = self._b
        k1_plus_1 = k1 + 1.0
        one_minus_b = 1.0 - b
        scores: Dict[str, float] = {}
        # Clamp avg_len >= 1.0 to avoid ZeroDivisionError when all indexed docs are empty
        avg_len = max(1.0, self._avg_doc_len)
        total_docs = self._total_docs
        doc_lengths = self._doc_lengths
        doc_term_freqs = self._doc_term_freqs
        inverted = self._inverted_index

        for term in query_terms:
            matching_docs = inverted.get(term)
            if not matching_docs:
                continue
            df = len(matching_docs)

            # Lucene-style +1.0 smoothed IDF stays strictly non-negative even when df > N/2
            idf = math.log(1.0 + (total_docs - df + 0.5) / (df + 0.5))

            for doc_id in matching_docs:
                tf = doc_term_freqs[doc_id].get(term, 0)
                if tf <= 0:
                    continue
                doc_len = doc_lengths.get(doc_id, 1)
                denominator = tf + k1 * (one_minus_b + b * (doc_len / avg_len))
                scores[doc_id] = scores.get(doc_id, 0.0) + idf * (
                    (tf * k1_plus_1) / max(1e-9, denominator)
                )

        sorted_results = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return sorted_results[:top_k]

    def get_stats(self) -> Dict[str, Any]:
        """Returns diagnostic metadata about the current inverted index."""
        return {
            "backend": self.backend,
            "total_docs": self._total_docs,
            "vocab_size": len(self._inverted_index),
            "total_tokens": self._total_tokens,
            "avg_doc_len": round(self._avg_doc_len, 2),
        }

    def clear(self) -> None:
        """Resets the index."""
        if self.use_rust and self._rust_module is not None and hasattr(self._rust_module, "clear"):
            self._rust_module.clear()
            return

        self._doc_term_freqs.clear()
        self._inverted_index.clear()
        self._doc_lengths.clear()
        self._total_tokens = 0
        self._total_docs = 0
        self._avg_doc_len = 0.0
