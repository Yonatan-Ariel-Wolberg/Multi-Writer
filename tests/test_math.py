"""
Unit tests for Multi-Writer mathematical equation parsing.
"""

import unittest
from multiwriter.parser.math_extractor import (
    unwrap_latex_fractions,
    unwrap_latex_sqrts,
    parse_math_to_runs,
)


class TestMathExtractor(unittest.TestCase):
    def test_nested_fractions(self):
        expr = r"\frac{\frac{a}{b}}{c}"
        unwrapped = unwrap_latex_fractions(expr)
        self.assertEqual(unwrapped, "((a)/(b))/(c)")

    def test_complex_fractions_and_roots(self):
        expr = r"\sqrt{\frac{1}{N-1} \sum_{i=1}^N (L2R_i - \bar{L2R})^2}"
        unwrapped_frac = unwrap_latex_fractions(expr)
        unwrapped_sqrt = unwrap_latex_sqrts(unwrapped_frac)
        self.assertIn("√((1)/(N-1)", unwrapped_sqrt)

    def test_literal_underscore_protection(self):
        expr = r"\frac{\text{length} - \sum \mathrm{target\_lengths}}{\text{length}}"
        runs = parse_math_to_runs(expr)
        full_text = "".join(r["text"] for r in runs)
        self.assertIn("target_lengths", full_text)
        # Ensure 'target_lengths' did not trigger a false subscript on 'l'
        sub_runs = [r["text"] for r in runs if r.get("sub")]
        self.assertNotIn("l", sub_runs)

    def test_subscripts_and_superscripts(self):
        runs = parse_math_to_runs(r"F_2 \text{ and } x^2")
        sub_runs = [r["text"] for r in runs if r.get("sub")]
        sup_runs = [r["text"] for r in runs if r.get("sup")]
        self.assertIn("2", sub_runs)
        self.assertIn("2", sup_runs)


if __name__ == "__main__":
    unittest.main()
