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
    def test_card_filtering_and_outline_export(self):
        timeline = PlotTimelineData()
        p1 = timeline.add_plotline("A-Plot", "#2563eb")
        c1 = timeline.add_column("Chapter 1")
        c2 = timeline.add_column("Chapter 2")

        card1 = SceneCard(title="Scene 1", characters=["Alex"], tags=["Clue"], act="Act 1", completed=True)
        card2 = SceneCard(title="Scene 2", characters=["Sarah"], tags=["Action"], act="Act 2", completed=False)

        timeline.set_card(p1.id, c1.id, card1)
        timeline.set_card(p1.id, c2.id, card2)

        # Filtering
        alex_cards = timeline.filter_cards(character="Alex")
        self.assertEqual(len(alex_cards), 1)
        self.assertEqual(alex_cards[0].title, "Scene 1")

        clue_cards = timeline.filter_cards(tag="Clue")
        self.assertEqual(len(clue_cards), 1)

        completed_cards = timeline.filter_cards(completed=True)
        self.assertEqual(len(completed_cards), 1)

        # Outline Export
        outline_md = timeline.export_outline_markdown()
        self.assertIn("Narrative Timeline & Plot Outline", outline_md)
        self.assertIn("Scene 1", outline_md)
        self.assertIn("Scene 2", outline_md)
        self.assertIn("Alex", outline_md)

    def test_timeline_sync_to_binder(self):
        import tempfile, shutil
        from multi_writer.core.project import MultiWriterProject

        test_dir = tempfile.mkdtemp()
        try:
            project = MultiWriterProject(test_dir)
            project.initialize_new(title="Sync Project", template="blank")

            timeline = PlotTimelineData.create_template("save_the_cat")
            synced = timeline.sync_to_binder(project)
            self.assertTrue(synced > 0)

            # Verify docs generated
            self.assertTrue(len(project.items) > 10)
            manuscript_words = project.get_manuscript_total_words()
            self.assertTrue(manuscript_words > 0)
        finally:
            shutil.rmtree(test_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
