"""
Unit tests for Plottr narrative timeline matrix and templates.
"""

import unittest
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard


class TestPlottr(unittest.TestCase):
    def test_matrix_creation_and_cards(self):
        timeline = PlotTimelineData()
        p1 = timeline.add_plotline("Main Plot", "#2563eb")
        c1 = timeline.add_column("Chapter 1")

        card = SceneCard(title="The Incident", description="A spark sets off the conflict.")
        timeline.set_card(p1.id, c1.id, card)

        retrieved = timeline.get_card(p1.id, c1.id)
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.title, "The Incident")

    def test_save_the_cat_template(self):
        timeline = PlotTimelineData.create_template("save_the_cat")
        self.assertEqual(len(timeline.columns), 15)  # 15 beats
        self.assertTrue(len(timeline.plotlines) >= 2)

        first_col = timeline.columns[0]
        self.assertIn("Opening Image", first_col.title)

    def test_serialization(self):
        timeline = PlotTimelineData.create_template("heros_journey")
        data = timeline.to_dict()

        reloaded = PlotTimelineData.from_dict(data)
        self.assertEqual(len(reloaded.columns), len(timeline.columns))
        self.assertEqual(len(reloaded.plotlines), len(timeline.plotlines))
        self.assertEqual(len(reloaded.cards), len(timeline.cards))


if __name__ == "__main__":
    unittest.main()
