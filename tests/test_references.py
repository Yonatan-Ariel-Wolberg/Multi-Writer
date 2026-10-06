"""
Unit tests for ReferenceManager, BibTeX parsing, and CSL-style citation formatting.
"""

import os
import tempfile
import unittest
from multi_writer.references.manager import ReferenceManager, ReferenceItem


class TestReferences(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".json")
        self.tmp.close()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def test_add_and_search_reference(self):
        mgr = ReferenceManager(self.tmp.name)
        ref = ReferenceItem(
            citekey="turing1950",
            entry_type="article",
            title="Computing Machinery and Intelligence",
            authors=["A. M. Turing"],
            year="1950",
            journal="Mind",
            tags=["AI", "philosophy"]
        )
        mgr.add(ref)
        mgr.save()

        # Reload
        reloaded = ReferenceManager(self.tmp.name)
        self.assertIsNotNone(reloaded.get("turing1950"))

        # Search
        results = reloaded.search("machinery")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].citekey, "turing1950")

    def test_bibtex_import_and_export(self):
        mgr = ReferenceManager()
        bib_sample = """
        @article{shannon1948,
          author = {Shannon, Claude E.},
          title = {A Mathematical Theory of Communication},
          journal = {Bell System Technical Journal},
          year = {1948},
          volume = {27},
          pages = {379-423}
        }
        """
        mgr.import_bibtex(bib_sample)
        item = mgr.get("shannon1948")
        self.assertIsNotNone(item)
        self.assertEqual(item.year, "1948")
        self.assertIn("Shannon", item.authors[0])

        # Test bibtex conversion
        out_bib = item.to_bibtex()
        self.assertIn("@article{shannon1948", out_bib)
        self.assertIn("Bell System Technical Journal", out_bib)

    def test_citation_formatting(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(
            citekey="knuth1984",
            title="Literate Programming",
            authors=["Donald E. Knuth"],
            year="1984",
            journal="The Computer Journal"
        ))

        apa_cite = mgr.format_citation("knuth1984", style="apa")
        self.assertEqual(apa_cite, "(Donald E. Knuth, 1984)")

        ieee_cite = mgr.format_citation("knuth1984", style="ieee")
        self.assertEqual(ieee_cite, "[knuth1984]")

        apa_bib = mgr.format_bibliography_entry("knuth1984", style="apa")
        self.assertIn("Literate Programming", apa_bib)
        self.assertIn("1984", apa_bib)


if __name__ == "__main__":
    unittest.main()
