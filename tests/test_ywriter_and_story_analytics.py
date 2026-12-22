"""
Comprehensive Unit Tests for yWriter 7/8 Interoperability,
Dramatic Metadata in BinderItem, and Story Analytics in Data Studio.
"""

import os
import shutil
import tempfile
import unittest
import xml.etree.ElementTree as ET

from multi_writer.core.project import MultiWriterProject, BinderItem
from multi_writer.core.ywriter_io import YWriterIO, YWriterImporter, YWriterExporter
from multi_writer.data_studio.story_analytics import StoryAnalyticsExtractor
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget


class TestYWriterAndStoryAnalytics(unittest.TestCase):

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_yw_test_")
        self.project = MultiWriterProject(self.test_dir)
        self.project.initialize_new(title="The Clockwork Detective", template="novel")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_binder_item_dramatic_metadata_serialization(self):
        """Verifies that BinderItem supports fiction metadata fields and roundtrips through dict."""
        item = BinderItem(
            item_id="scene_001",
            title="The Alchemist's Study",
            item_type="text",
            synopsis="Arthur confronts the guild master.",
            goal="Secure the cryptographic ledger",
            conflict="Automaton guards activate unexpectedly",
            outcome="Arthur escapes with half the cipher, but clocktower bell alerts city",
            pov_character="Arthur Pendelton",
            characters_present=["Arthur Pendelton", "Guild Master Vance"],
            location="High Alchemist Guild",
            items=["Clockwork Cipher Disk", "Grappling Pistol"],
            in_universe_day=3,
            in_universe_time="23:15",
            duration_minutes=45,
            tension_rating=8,
            is_unused=False
        )

        d = item.to_dict()
        self.assertEqual(d["goal"], "Secure the cryptographic ledger")
        self.assertEqual(d["tension_rating"], 8)
        self.assertEqual(d["in_universe_day"], 3)
        self.assertEqual(d["duration_minutes"], 45)
        self.assertEqual(d["pov_character"], "Arthur Pendelton")
        self.assertEqual(len(d["characters_present"]), 2)
        self.assertFalse(d["is_unused"])

        # Deserialization
        loaded = BinderItem.from_dict(d)
        self.assertEqual(loaded.id, "scene_001")
        self.assertEqual(loaded.goal, item.goal)
        self.assertEqual(loaded.conflict, item.conflict)
        self.assertEqual(loaded.outcome, item.outcome)
        self.assertEqual(loaded.tension_rating, 8)
        self.assertEqual(loaded.pov_character, "Arthur Pendelton")
        self.assertEqual(loaded.items, ["Clockwork Cipher Disk", "Grappling Pistol"])

    def test_unused_scene_exclusion_from_compile_and_word_count(self):
        """Tests that is_unused scenes are excluded from compile text and word count by default."""
        ch1 = self.project.add_item("Act I", item_type="folder")
        sc1 = self.project.add_item("Scene 1", item_type="text", parent_id=ch1.id)
        sc2 = self.project.add_item("Scene 2 (Deleted Variant)", item_type="text", parent_id=ch1.id, is_unused=True)

        self.project.save_text(sc1.id, "Active text with exactly six words.")
        self.project.save_text(sc2.id, "Unused deleted draft with exactly six words.")

        # Default compile should exclude unused
        composite_default = self.project.get_composite_text([sc1.id, sc2.id], include_unused=False)
        self.assertIn("Active text", composite_default)
        self.assertNotIn("Unused deleted", composite_default)

        # Include unused when requested
        composite_all = self.project.get_composite_text([sc1.id, sc2.id], include_unused=True)
        self.assertIn("Active text", composite_all)
        self.assertIn("Unused deleted", composite_all)

        # Scrivenings composite
        scriv_comp = self.project.get_scrivenings_composite([sc1.id, sc2.id], include_unused=False)
        self.assertIn("Active text", scriv_comp)
        self.assertNotIn("Unused deleted", scriv_comp)

    def test_ywriter_xml_import_and_export_roundtrip(self):
        """Tests importing a complete yWriter 7 XML string and exporting it back."""
        sample_yw7 = """<?xml version="1.0" encoding="utf-8"?>
<YWRITER7>
  <PROJECT>
    <Title>Nebula Protocol</Title>
    <AuthorName>Elena Rostova</AuthorName>
    <Desc>A hard sci-fi thriller.</Desc>
  </PROJECT>
  <LOCATIONS>
    <LOCATION>
      <ID>1</ID>
      <Title>Orbital Station Kepler</Title>
      <Desc>A pressurized station at L2 orbit.</Desc>
    </LOCATION>
  </LOCATIONS>
  <CHARACTERS>
    <CHARACTER>
      <ID>1</ID>
      <Title>Commander Chen</Title>
      <Desc>Chief flight engineer.</Desc>
      <MajorMarker>-1</MajorMarker>
    </CHARACTER>
    <CHARACTER>
      <ID>2</ID>
      <Title>Dr. Thorne</Title>
      <Desc>Quantum cryptography theorist.</Desc>
      <MajorMarker>0</MajorMarker>
    </CHARACTER>
  </CHARACTERS>
  <ITEMS>
    <ITEM>
      <ID>1</ID>
      <Title>Quantum Key Capsule</Title>
      <Desc>Cryogenic data carrier.</Desc>
    </ITEM>
  </ITEMS>
  <CHAPTERS>
    <CHAPTER>
      <ID>1</ID>
      <Title>Chapter 1: Decompression</Title>
      <Desc>The station loses primary telemetry.</Desc>
      <Type>0</Type>
      <Scenes>
        <ScID>1</ScID>
      </Scenes>
    </CHAPTER>
  </CHAPTERS>
  <SCENES>
    <SCENE>
      <ID>1</ID>
      <Title>The Warning Siren</Title>
      <Desc>Chen wakes to red alert klaxons.</Desc>
      <SceneContent>The red emergency beacons strobed silently against the bulkhead.</SceneContent>
      <Goal>Seal the pressure hatch</Goal>
      <Conflict>Hydraulic failure in Sector B</Conflict>
      <Outcome>Manual override locks hatch, but power is cut</Outcome>
      <Rating1>9</Rating1>
      <Day>1</Day>
      <Time>04:12</Time>
      <Minute>25</Minute>
      <Type>0</Type>
      <Characters>
        <CharID>1</CharID>
        <CharID>2</CharID>
      </Characters>
      <Locations>
        <LocID>1</LocID>
      </Locations>
      <Items>
        <ItemID>1</ItemID>
      </Items>
    </SCENE>
  </SCENES>
</YWRITER7>
"""
        import_dir = os.path.join(self.test_dir, "imported_yw")
        imported_proj = YWriterIO.import_from_xml(sample_yw7, import_dir)

        self.assertEqual(imported_proj.title, "Nebula Protocol")
        self.assertEqual(imported_proj.author, "Elena Rostova")

        # Find imported scene
        scenes = [it for it in imported_proj.items.values() if it.type == "text"]
        self.assertTrue(len(scenes) >= 1)
        sc = [it for it in scenes if it.title == "The Warning Siren"][0]
        self.assertEqual(sc.goal, "Seal the pressure hatch")
        self.assertEqual(sc.conflict, "Hydraulic failure in Sector B")
        self.assertEqual(sc.outcome, "Manual override locks hatch, but power is cut")
        self.assertEqual(sc.tension_rating, 9)
        self.assertEqual(sc.in_universe_day, 1)
        self.assertEqual(sc.in_universe_time, "04:12")
        self.assertEqual(sc.duration_minutes, 25)
        self.assertEqual(sc.location, "Orbital Station Kepler")
        self.assertIn("Commander Chen", sc.characters_present)
        self.assertIn("Quantum Key Capsule", sc.items)

        # Verify text content
        scene_text = imported_proj.get_text(sc.id)
        self.assertIn("The red emergency beacons", scene_text)

        # Export back to XML (authentic yWriter 7 tags: <Tension>, <Unused>, <LastsMinutes>)
        exported_xml = YWriterIO.export_to_xml(imported_proj, version="yw7")
        self.assertIn("<YWRITER7>", exported_xml)
        self.assertIn("<Title>Nebula Protocol</Title>", exported_xml)
        self.assertIn("<Goal>Seal the pressure hatch</Goal>", exported_xml)
        self.assertIn("<Tension>9</Tension>", exported_xml)
        self.assertIn("<LastsMinutes>25</LastsMinutes>", exported_xml)
        self.assertIn("<Unused>0</Unused>", exported_xml)
        self.assertIn("Commander Chen", exported_xml)

    def test_story_analytics_extractor_scene_arc_and_pov(self):
        """Tests extraction of dramatic pacing arc and POV balance datasets for Data Studio."""
        # Populate project with structured dramatic scenes
        manuscript = [it for it in self.project.items.values() if it.title == "Manuscript"][0]
        ch = self.project.add_item("Chapter 1: The Inciting Incident", item_type="folder", parent_id=manuscript.id)

        sc1 = self.project.add_item(
            "The Heist", item_type="text", parent_id=ch.id,
            pov_character="Alex Vance", tension_rating=7, goal="Steal cipher", in_universe_day=1
        )
        self.project.save_text(sc1.id, "Word " * 300)

        sc2 = self.project.add_item(
            "The Getaway", item_type="text", parent_id=ch.id,
            pov_character="Alex Vance", tension_rating=9, goal="Evade cruisers", in_universe_day=1
        )
        self.project.save_text(sc2.id, "Word " * 500)

        sc3 = self.project.add_item(
            "Safehouse Interrogation", item_type="text", parent_id=ch.id,
            pov_character="Sarah Connor", tension_rating=6, goal="Extract coordinates", in_universe_day=2
        )
        self.project.save_text(sc3.id, "Word " * 400)

        # 1. Extract Scene Arc Dataset
        arc_ds = StoryAnalyticsExtractor.extract_scene_arc_dataset(self.project)
        self.assertGreaterEqual(arc_ds.row_count, 3)
        self.assertIn("Tension", arc_ds.columns)
        self.assertIn("POV", arc_ds.columns)
        self.assertIn("Scene_Order", arc_ds.columns)

        # Check values in rows
        tensions = [r[arc_ds.columns.index("Tension")] for r in arc_ds.rows]
        self.assertIn(7, tensions)
        self.assertIn(9, tensions)
        self.assertIn(6, tensions)

        # 2. Extract POV Balance Dataset
        pov_ds = StoryAnalyticsExtractor.extract_pov_balance_dataset(self.project)
        self.assertGreaterEqual(pov_ds.row_count, 2)
        self.assertIn("POV_Character", pov_ds.columns)
        self.assertIn("Total_Words", pov_ds.columns)
        self.assertIn("Avg_Tension", pov_ds.columns)

        pov_chars = [r[pov_ds.columns.index("POV_Character")] for r in pov_ds.rows]
        self.assertIn("Alex Vance", pov_chars)
        self.assertIn("Sarah Connor", pov_chars)

    def test_data_studio_widget_story_analytics_methods(self):
        """Verifies DataStudioWidget load_story_arc and load_pov_balance methods execute cleanly."""
        class MockControl:
            def __init__(self, current=""):
                self._current = current
                self._items = [
                    "Line Chart", "Donut Chart", "Pie Chart", "Tableau10",
                    "Scene_Order", "Tension", "Chapter", "POV_Character", "Total_Words"
                ]
            def setCurrentText(self, t):
                self._current = t
            def currentText(self):
                return self._current
            def count(self):
                return len(self._items)
            def itemText(self, i):
                return self._items[i]
            def setChecked(self, b):
                pass
            def setText(self, t):
                self._current = t
            def setCurrentIndex(self, i):
                pass

        class MockWidget:
            def __init__(self):
                self.dataset = None
                self.project = None
                self.cb_chart_type = MockControl("Line Chart")
                self.cb_x_col = MockControl()
                self.cb_y_col = MockControl()
                self.cb_color_col = MockControl()
                self.cb_palette = MockControl()
                self.txt_title = MockControl()
                self.chk_grid = MockControl()
                self.chk_labels = MockControl()
                self.tabs = MockControl()
                self.lbl_status = MockControl()

            def set_project(self, p):
                self.project = p

            def load_dataset(self, ds, file_path=None):
                self.dataset = ds

            def _render_current_plot(self):
                pass

            def load_story_arc(self, p):
                DataStudioWidget.load_story_arc(self, p)

            def load_pov_balance(self, p):
                DataStudioWidget.load_pov_balance(self, p)

        widget = MockWidget()
        widget.set_project(self.project)

        # Test load_story_arc
        widget.load_story_arc(self.project)
        self.assertIsNotNone(widget.dataset)
        self.assertIn("Dramatic Pacing Arc", widget.dataset.name)
        self.assertEqual(widget.cb_chart_type.currentText(), "Line Chart")

        # Test load_pov_balance
        widget.load_pov_balance(self.project)
        self.assertIsNotNone(widget.dataset)
        self.assertIn("POV", widget.dataset.name)


if __name__ == "__main__":
    unittest.main()

