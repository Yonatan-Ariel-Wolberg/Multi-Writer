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

    def test_ris_and_csl_import(self):
        import json
        mgr = ReferenceManager()
        
        # RIS
        ris_text = ("TY  - JOUR\nTI  - The Mathematical Analysis of Logic\n"
                    "AU  - Boole, George\nPY  - 1847\nJO  - Cambridge Math J\nER  -\n")
        with tempfile.NamedTemporaryFile(delete=False, suffix=".ris", mode="w", encoding="utf-8") as f:
            f.write(ris_text)
            f_ris = f.name

        # CSL-JSON
        csl_data = [{
            "id": "bohr1913",
            "type": "article-journal",
            "title": "On the Constitution of Atoms",
            "author": [{"family": "Bohr", "given": "Niels"}],
            "issued": {"date-parts": [[1913]]}
        }]
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json", mode="w", encoding="utf-8") as f:
            json.dump(csl_data, f)
            f_csl = f.name

        try:
            c1 = mgr.import_auto(f_ris)
            self.assertEqual(c1, 1)
            self.assertTrue(any("Boole" in a for item in mgr.references.values() for a in item.authors))

            c2 = mgr.import_auto(f_csl)
            self.assertEqual(c2, 1)
            self.assertIsNotNone(mgr.get("bohr1913"))
        finally:
            if os.path.exists(f_ris): os.remove(f_ris)
            if os.path.exists(f_csl): os.remove(f_csl)

    def test_zotero_sqlite_import(self):
        import sqlite3
        with tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite") as f:
            db_path = f.name

        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute('CREATE TABLE itemTypes (itemTypeID INT, typeName TEXT)')
            c.execute('INSERT INTO itemTypes VALUES (1, "journalArticle")')
            c.execute('CREATE TABLE items (itemID INT, itemTypeID INT, key TEXT)')
            c.execute('INSERT INTO items VALUES (10, 1, "ABCD1234")')
            c.execute('CREATE TABLE fields (fieldID INT, fieldName TEXT)')
            c.execute('INSERT INTO fields VALUES (1, "title"), (2, "date"), (3, "publicationTitle")')
            c.execute('CREATE TABLE itemDataValues (valueID INT, value TEXT)')
            c.execute('INSERT INTO itemDataValues VALUES (1, "Quantum Theory"), (2, "1925"), (3, "Phys. Rev.")')
            c.execute('CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT)')
            c.execute('INSERT INTO itemData VALUES (10, 1, 1), (10, 2, 2), (10, 3, 3)')
            c.execute('CREATE TABLE itemCreators (itemID INT, creatorID INT, orderIndex INT)')
            c.execute('INSERT INTO itemCreators VALUES (10, 5, 0)')
            c.execute('CREATE TABLE creatorData (creatorID INT, lastName TEXT, firstName TEXT)')
            c.execute('INSERT INTO creatorData VALUES (5, "Heisenberg", "Werner")')
            conn.commit()
            conn.close()

            mgr = ReferenceManager()
            count = mgr.import_zotero_sqlite(db_path)
            self.assertEqual(count, 1)
            item = next(iter(mgr.references.values()))
            self.assertEqual(item.title, "Quantum Theory")
            self.assertIn("Heisenberg", item.authors[0])
        finally:
            if os.path.exists(db_path): os.remove(db_path)

    def test_mendeley_sqlite_import(self):
        import sqlite3
        with tempfile.NamedTemporaryFile(delete=False, suffix=".sqlite") as f:
            db_path = f.name

        try:
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute('''CREATE TABLE Documents (
                id INT, title TEXT, type TEXT, publication TEXT, year INT, volume TEXT,
                issue TEXT, pages TEXT, doi TEXT, url TEXT, abstract TEXT, citationKey TEXT,
                deletionPending TEXT
            )''')
            c.execute('''INSERT INTO Documents VALUES (
                1, "Supernova Cosmology", "article", "Astrophys. J.", 1998, "500", "1", "1-10", "10.1086/123", "", "", "perlmutter1998", "false"
            )''')
            c.execute('CREATE TABLE DocumentContributors (id INT, documentId INT, lastName TEXT, firstNames TEXT)')
            c.execute('INSERT INTO DocumentContributors VALUES (1, 1, "Perlmutter", "Saul")')
            conn.commit()
            conn.close()

            mgr = ReferenceManager()
            count = mgr.import_mendeley_sqlite(db_path)
            self.assertEqual(count, 1)
            item = mgr.get("perlmutter1998")
            self.assertIsNotNone(item)
            self.assertEqual(item.title, "Supernova Cosmology")
            self.assertIn("Perlmutter", item.authors[0])
        finally:
            if os.path.exists(db_path): os.remove(db_path)

    def test_expanded_citation_and_bibliography_styles(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(
            citekey="feynman1965",
            title="Quantum Electrodynamics",
            authors=["Richard Feynman"],
            year="1965",
            journal="Phys. Rev.",
            volume="138",
            pages="100-120",
            doi="10.1103/PhysRev.138.B100"
        ))

        # Citations
        self.assertEqual(mgr.format_citation("feynman1965", style="chicago"), "(Richard Feynman 1965)")
        self.assertEqual(mgr.format_citation("feynman1965", style="harvard"), "(Richard Feynman, 1965)")
        self.assertEqual(mgr.format_citation("feynman1965", style="nature"), "[feynman1965]")
        self.assertEqual(mgr.format_citation("feynman1965", style="vancouver"), "[feynman1965]")
        self.assertEqual(mgr.format_citation("feynman1965", style="mla"), "(Richard Feynman)")

        # Bibliography
        chicago_bib = mgr.format_bibliography_entry("feynman1965", style="chicago")
        self.assertIn("1965", chicago_bib)
        self.assertIn("Quantum Electrodynamics", chicago_bib)

        harvard_bib = mgr.format_bibliography_entry("feynman1965", style="harvard")
        self.assertIn("'Quantum Electrodynamics'", harvard_bib)

        nature_bib = mgr.format_bibliography_entry("feynman1965", style="nature")
        self.assertIn("**138**", nature_bib)

        vancouver_bib = mgr.format_bibliography_entry("feynman1965", style="vancouver")
        self.assertIn("Phys. Rev. 1965", vancouver_bib)

    def test_inverted_index_fast_search(self):
        mgr = ReferenceManager()
        for i in range(50):
            mgr.add(ReferenceItem(
                citekey=f"author{i}year",
                title=f"Novel findings on thermodynamics {i}",
                authors=[f"Scientist {i}"],
                year=f"{2000 + i}",
                tags=["physics", "quantum" if i % 2 == 0 else "optics"]
            ))

        # Search by token
        q_res = mgr.search("thermodynamics")
        self.assertEqual(len(q_res), 50)

        # Search by specific tag
        opt_res = mgr.search("optics")
        self.assertEqual(len(opt_res), 25)

        # Prefix search
        sci_res = mgr.search("scien")
        self.assertEqual(len(sci_res), 50)


if __name__ == "__main__":
    unittest.main()
