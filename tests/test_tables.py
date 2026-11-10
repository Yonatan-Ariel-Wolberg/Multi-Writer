"""
Unit tests for Multi-Writer table parsing and OpenXML table creation.
"""

import unittest
import os
import tempfile
from multiwriter.parser.latex_ast import parse_latex_table_block
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance


class TestTables(unittest.TestCase):
    def test_parse_table_block(self):
        latex_table = r"""
        \begin{table}[htbp]
        \caption{Sample Benchmark Table}
        \label{tab:sample}
        \begin{tabular}{l c r}
        \toprule
        \textbf{Algorithm} & \textbf{Recall} & \textbf{Precision} \\
        \midrule
        Tool A & 0.85 & 0.90 \\
        Tool B & 0.88 & 0.92 \\
        \bottomrule
        \end{tabular}
        \end{table}
        """
        caption, rows = parse_latex_table_block(latex_table)
        self.assertEqual(caption, "Sample Benchmark Table")
        self.assertEqual(len(rows), 3)
        self.assertIn("Algorithm", rows[0][0])
        self.assertEqual(rows[1][1], "0.85")

    def test_openxml_table_compliance(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_docx = os.path.join(tmpdir, "test_table.docx")
            builder = DocxBuilder(title="Test Table Docx")
            rows = [
                ["Method", "Sensitivity", "Specificity"],
                ["Ensemble", "92.5%", "99.8%"],
                ["Baseline", "84.2%", "98.1%"],
            ]
            builder.add_table("Test Table Caption", rows)
            builder.save(out_docx)

            res = audit_openxml_compliance(out_docx)
            self.assertTrue(res["passed"])
            self.assertEqual(res["total_tables"], 1)
            self.assertEqual(res["tables_with_header_repeat"], 1)
            self.assertGreater(res["rows_with_cantsplit"], 0)


if __name__ == "__main__":
    unittest.main()
