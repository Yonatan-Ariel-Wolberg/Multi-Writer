"""
Comprehensive Test Suite for Clean-Room Scrivener Pro, yWriter 7/8 Complete,
Manuskript Pro, Aeon Timeline Chronology Engine, Writing Log & Deadline Scheduler.

100% compatible with both headless Linux (PYQT_AVAILABLE=False) and real PyQt6
offscreen runners (retained singleton _QT_APP + QT_QPA_PLATFORM=offscreen).
"""

import os
import shutil
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET

from multi_writer.core.chronology import (
    CharacterBirthRecord,
    ChronologyEngine,
    TimelineEvent,
    WordFrequencyAnalyzer,
    WritingLogTracker,
)
from multi_writer.core.project import BinderItem, MultiWriterProject
from multi_writer.core.security import SecurityError
from multi_writer.core.ywriter_io import YWriterIO, generate_continuity_report
from multi_writer.scrivener.binder import BinderTreeWidget
from multi_writer.scrivener.corkboard import CorkboardView, IndexCardWidget
from multi_writer.scrivener.inspector import InspectorPanel
from multi_writer.scrivener.outliner import OutlinerView


_QT_APP = None


def _ensure_qt_app():
    """Initialize and retain a singleton offscreen QApplication when PyQt6 is installed."""
    global _QT_APP
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        return None
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QT_APP = app
    return app


class TestChronologyWritingLogAndFrequency(unittest.TestCase):
    """Tests Aeon ChronologyEngine, WritingLogTracker, Deadline Scheduler, and WordFrequencyAnalyzer."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_aeon_test_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_chronology_ages_lanes_paradoxes_persistence_and_html(self):
        engine = ChronologyEngine(self.test_dir)
        engine.add_birth_record(CharacterBirthRecord(name="Elena", birth_date="1995-06-15"))
        engine.add_birth_record(CharacterBirthRecord(name="Marcus", birth_year=1980))

        # Event 1: Day before Elena's 30th birthday -> age 29
        ev1 = engine.add_event(TimelineEvent(
            id="ev_briefing",
            title="Vault Briefing",
            start_date="2025-06-14",
            time_of_day="09:00",
            duration_minutes=60,
            thread="Heist Arc",
            participants=["Elena", "Marcus"],
            locations=["Archive Tower"],
            items=["Cipher Key"],
            summary="Team plans the vault infiltration.",
        ))

        # Event 2: On Elena's 30th birthday -> age 30; back-to-back valid dependency
        ev2 = engine.add_event(TimelineEvent(
            id="ev_infiltration",
            title="Vault Entry",
            start_date="2025-06-15",
            time_of_day="10:00",
            duration_minutes=90,
            thread="Heist Arc",
            participants=["Elena"],
            locations=["Subterranean Vault"],
            depends_on=["ev_briefing"],
        ))

        # Event 3: Back-to-back at 11:30 (touches 11:30 end of ev2 -> NOT double-booked!)
        engine.add_event(TimelineEvent(
            id="ev_debrief",
            title="Rooftop Extraction",
            start_date="2025-06-15",
            time_of_day="11:30",
            duration_minutes=30,
            thread="Escape Arc",
            participants=["Elena"],
            locations=["Helipad"],
            depends_on=["ev_infiltration"],
        ))

        ages = engine.compute_character_ages()
        self.assertEqual(ages[ev1.id]["Elena"], 29)
        self.assertEqual(ages[ev1.id]["Marcus"], 45)
        self.assertEqual(ages[ev2.id]["Elena"], 30)

        # Clean baseline has 0 paradoxes
        self.assertEqual(engine.detect_paradoxes(), [])

        # Thread lanes preserve chronological order
        lanes = engine.build_thread_lanes()
        self.assertEqual(list(lanes.keys()), ["Heist Arc", "Escape Arc"])
        self.assertEqual([e.id for e in lanes["Heist Arc"]], ["ev_briefing", "ev_infiltration"])

        # Introduce all 4 paradox families:
        # (a) Pre-birth participation
        engine.add_event(TimelineEvent(
            id="ev_prebirth",
            title="Impossible Childhood Meeting",
            start_date="1990-01-01",
            participants=["Elena"],
            locations=["Old Library"],
            thread="Flashback",
        ))
        # (b) Negative duration
        engine.add_event(TimelineEvent(
            id="ev_neg_dur",
            title="Temporal Glitch",
            start_date="2025-06-16",
            duration_minutes=-15,
            thread="Heist Arc",
        ))
        # (c) Causal dependency violation (depends on ev_infiltration which is AFTER ev_causal_bad)
        engine.add_event(TimelineEvent(
            id="ev_causal_bad",
            title="Premature Celebration",
            start_date="2025-06-10",
            depends_on=["ev_infiltration"],
            thread="Escape Arc",
        ))
        # (d) Spatial double-booking (Marcus in two distinct locations overlapping ev_briefing 09:00-10:00)
        engine.add_event(TimelineEvent(
            id="ev_double_book",
            title="<script>alert('xss')</script> Simultaneous Ambush",
            start_date="2025-06-14",
            time_of_day="09:30",
            duration_minutes=45,
            participants=["Marcus"],
            locations=["Harbor Docks"],
            thread="Subplot",
        ))

        paradoxes = engine.detect_paradoxes()
        paradox_types = {p["type"] for p in paradoxes}
        self.assertIn("pre_birth", paradox_types)
        self.assertIn("invalid_duration", paradox_types)
        self.assertIn("causal_order", paradox_types)
        self.assertIn("double_booking", paradox_types)

        # Atomic persistence & reload from chronology.json
        self.assertTrue(os.path.isfile(os.path.join(self.test_dir, "chronology.json")))
        reloaded = ChronologyEngine(self.test_dir)
        self.assertEqual(len(reloaded.events), 7)
        self.assertEqual(reloaded.compute_character_age("Elena", reloaded.get_event("ev_infiltration")), 30)
        self.assertEqual({p["type"] for p in reloaded.detect_paradoxes()}, paradox_types)

        # Self-contained offline HTML/SVG render (dark + light + XSS escape)
        html_dark = reloaded.render_timeline_html(dark=True)
        self.assertIn("<svg", html_dark)
        self.assertIn("Paradoxes Detected", html_dark)
        self.assertIn("&lt;script&gt;", html_dark)
        self.assertNotIn("<script>alert", html_dark)
        self.assertNotIn("cdn.", html_dark.lower())

        html_light = reloaded.render_timeline_html(dark=False)
        self.assertIn("#f8fafc", html_light)
        self.assertIn("Vault Briefing", html_light)

    def test_chronology_custom_era_years(self):
        engine = ChronologyEngine(self.test_dir)
        engine.set_character_birth("Aragorn", birth_year=2931)
        ev = engine.add_event(TimelineEvent(
            id="ring_war",
            title="Council of Elrond",
            start_date=3018,
            participants=["Aragorn"],
            locations=["Rivendell"],
        ))
        self.assertEqual(engine.compute_character_age("Aragorn", ev), 87)
        self.assertEqual(engine.detect_paradoxes(), [])

    def test_writing_log_tracker_and_deadline_scheduler(self):
        tracker = WritingLogTracker(self.test_dir)
        e1 = tracker.record_daily_words(1000, date_str="2026-04-01")
        self.assertEqual(e1["net_words"], 1000)

        # Second session same day updates net_words cleanly
        e1b = tracker.record_daily_words(1400, date_str="2026-04-01")
        self.assertEqual(e1b["net_words"], 1400)

        e2 = tracker.record_daily_words(2600, date_str="2026-04-02")
        self.assertEqual(e2["net_words"], 1200)

        e3 = tracker.record_daily_words(3900, date_str="2026-04-03")
        self.assertEqual(e3["net_words"], 1300)

        self.assertEqual(tracker.get_streak(), 3)
        self.assertEqual(tracker.get_longest_streak(), 3)
        self.assertAlmostEqual(tracker.get_average_daily_pace(), 1300.0, places=2)

        # Reload from atomic writing_log.json
        self.assertTrue(os.path.isfile(os.path.join(self.test_dir, "writing_log.json")))
        reloaded = WritingLogTracker(self.test_dir)
        self.assertEqual(len(reloaded.get_daily_entries()), 3)
        self.assertEqual(reloaded.get_streak(as_of_date="2026-04-03"), 3)

        # Deadline plan: 14 calendar days left -> 10 writing days (5 days/wk)
        # Need 10,000 words -> 1,000 words/writing day -> avg pace 1,300 >= 1,000 -> ON TRACK!
        plan_ok = reloaded.calculate_deadline_plan(
            current_words=40000,
            target_words=50000,
            deadline_iso="2026-04-17",
            writing_days_per_week=5,
            today_iso="2026-04-03",
        )
        self.assertEqual(plan_ok["remaining_words"], 10000)
        self.assertEqual(plan_ok["calendar_days_left"], 14)
        self.assertEqual(plan_ok["writing_days_left"], 10)
        self.assertEqual(plan_ok["words_per_writing_day"], 1000)
        self.assertTrue(plan_ok["on_track"])
        self.assertIn("On track", plan_ok["status_text"])

        # Tight deadline: 30,000 words in 10 writing days -> 3,000 w/day > 1,300 avg -> BEHIND PACE
        plan_behind = reloaded.calculate_deadline_plan(
            current_words=20000,
            target_words=50000,
            deadline_iso="2026-04-17",
            writing_days_per_week=5,
            today_iso="2026-04-03",
        )
        self.assertEqual(plan_behind["words_per_writing_day"], 3000)
        self.assertFalse(plan_behind["on_track"])
        self.assertIn("Behind pace", plan_behind["status_text"])

        # Target already met
        plan_done = reloaded.calculate_deadline_plan(
            current_words=52000,
            target_words=50000,
            deadline_iso="2026-04-01",
            today_iso="2026-04-03",
        )
        self.assertEqual(plan_done["remaining_words"], 0)
        self.assertTrue(plan_done["on_track"])
        self.assertIn("Target achieved", plan_done["status_text"])

    def test_word_frequency_analyzer_and_repetition_heatmap(self):
        proj = MultiWriterProject(self.test_dir)
        proj.initialize_new(title="Repetition Study", template="empty")
        ch = proj.add_item("Manuscript", item_type="folder")
        s1 = proj.add_item("Chapter 1", item_type="text", parent_id=ch.id)
        s2 = proj.add_item("Chapter 2", item_type="text", parent_id=ch.id)
        unused = proj.add_item("Cut Scene", item_type="text", parent_id=ch.id, is_unused=True)

        proj.save_text(
            s1.id,
            "The obsidian lantern glowed softly. Suddenly the obsidian lantern flickered. "
            "She gripped the obsidian lantern tightly as shadows moved silently across stone.",
        )
        proj.save_text(
            s2.id,
            "Morning fog curled around the harbor pier while bells echoed across cold water.",
        )
        proj.save_text(unused.id, "excludedword excludedword excludedword excludedword")

        analysis = WordFrequencyAnalyzer.analyze_project_frequencies(proj, top_n=40)
        self.assertGreater(analysis["total_words"], 20)
        overused_words = [w["word"] for w in analysis["overused_words"]]
        overused_bigrams = [b["bigram"] for b in analysis["overused_bigrams"]]
        self.assertIn("obsidian", overused_words)
        self.assertIn("lantern", overused_words)
        self.assertIn("obsidian lantern", overused_bigrams)

        # Unused scenes excluded by default
        all_top_words = [w["word"] for w in analysis["top_words"]]
        self.assertNotIn("excludedword", all_top_words)

        # Per-chapter heatmap & HTML render
        self.assertIn("Chapter 1", analysis["heatmap"])
        self.assertEqual(analysis["heatmap"]["Chapter 1"]["obsidian"], 1.0)
        heatmap_html = WordFrequencyAnalyzer.render_heatmap_html(analysis, dark=True)
        self.assertIn("obsidian", heatmap_html)
        self.assertIn("<table", heatmap_html)


class TestExtendedYWriterRoundTripAndContinuity(unittest.TestCase):
    """Tests full yWriter 7/8 XML round-trip (<ITEMS>, <LOCATIONS>, <PROJECTNOTES/VARS>, time, ratings, action/reaction) + XXE + continuity report."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_yw_pro_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_full_yw7_roundtrip_and_continuity_report(self):
        yw7_xml = """<?xml version="1.0" encoding="utf-8"?>
<YWRITER7>
  <PROJECT>
    <Title>Chronicle of Glass</Title>
    <AuthorName>Y. A. Wolberg</AuthorName>
    <WordTarget>80000</WordTarget>
  </PROJECT>
  <PROJECTNOTES>
    <PROJECTNOTE>
      <ID>1</ID>
      <Title>Thermodynamics Rule</Title>
      <Desc>Every portal jump drains ambient heat.</Desc>
    </PROJECTNOTE>
  </PROJECTNOTES>
  <PROJECTVARS>
    <PROJECTVAR>
      <ID>1</ID>
      <Title>SeriesBook</Title>
      <Desc>Book One</Desc>
      <Tags>series</Tags>
    </PROJECTVAR>
  </PROJECTVARS>
  <LOCATIONS>
    <LOCATION><ID>1</ID><Title>Observatory Dome</Title><Desc>Glass zenith dome.</Desc></LOCATION>
    <LOCATION><ID>2</ID><Title>Clockwork Basement</Title><Desc>Gear shaft beneath dome.</Desc></LOCATION>
  </LOCATIONS>
  <CHARACTERS>
    <CHARACTER><ID>1</ID><Title>Lyra</Title><Desc>Astronomer</Desc><Bio>Raised in Johannesburg.</Bio><MajorMarker>-1</MajorMarker></CHARACTER>
    <CHARACTER><ID>2</ID><Title>Devon</Title><Desc>Machinist</Desc><MajorMarker>0</MajorMarker></CHARACTER>
  </CHARACTERS>
  <ITEMS>
    <ITEM><ID>1</ID><Title>Brass Astrolabe</Title><Desc>Star-aligned compass.</Desc></ITEM>
    <ITEM><ID>2</ID><Title>Thermal Vial</Title><Desc>Liquid nitrogen canister.</Desc></ITEM>
  </ITEMS>
  <CHAPTERS>
    <CHAPTER>
      <ID>1</ID>
      <Title>Chapter 1: Alignment</Title>
      <Type>0</Type>
      <Scenes><ScID>1</ScID><ScID>2</ScID></Scenes>
    </CHAPTER>
  </CHAPTERS>
  <SCENES>
    <SCENE>
      <ID>1</ID>
      <Title>The Eclipse Signal</Title>
      <Desc>Lyra detects a phase anomaly.</Desc>
      <SceneContent>Frost crept across the telescope lens as the astrolabe clicked.</SceneContent>
      <Goal>Calibrate the meridian mirror</Goal>
      <Conflict>Power surge jams the aperture</Conflict>
      <Outcome>Mirror aligns, revealing a secondary shadow</Outcome>
      <Relevance>9</Relevance>
      <Tension>8</Tension>
      <Humor>3</Humor>
      <Quality>10</Quality>
      <ReactionScene>0</ReactionScene>
      <FieldTitle1>Action</FieldTitle1>
      <Day>1</Day>
      <Date>2027-08-14</Date>
      <Hour>22</Hour>
      <Minute>45</Minute>
      <LastsDays>0</LastsDays>
      <LastsHours>1</LastsHours>
      <LastsMinutes>20</LastsMinutes>
      <Characters><CharID>1</CharID><CharID>2</CharID></Characters>
      <Locations><LocID>1</LocID><LocID>2</LocID></Locations>
      <Items><ItemID>1</ItemID><ItemID>2</ItemID></Items>
    </SCENE>
    <SCENE>
      <ID>2</ID>
      <Title>Aftermath in the Shaft</Title>
      <Desc>Lyra processes the discovery.</Desc>
      <SceneContent>Silence settled beneath the frozen brass gears.</SceneContent>
      <Goal>Assess structural damage</Goal>
      <Relevance>7</Relevance>
      <Tension>4</Tension>
      <Humor>2</Humor>
      <Quality>8</Quality>
      <ReactionScene>-1</ReactionScene>
      <FieldTitle1>Reaction</FieldTitle1>
      <Day>2</Day>
      <Date>2027-08-13</Date>
      <Hour>01</Hour>
      <Minute>15</Minute>
      <LastsDays>0</LastsDays>
      <LastsHours>0</LastsHours>
      <LastsMinutes>40</LastsMinutes>
      <Characters><CharID>1</CharID></Characters>
      <Locations><LocID>2</LocID></Locations>
      <Items><ItemID>1</ItemID></Items>
    </SCENE>
  </SCENES>
</YWRITER7>
"""
        imp_dir = os.path.join(self.test_dir, "imported")
        proj = YWriterIO.import_from_xml(yw7_xml, imp_dir)

        # Reload fresh from disk to verify extended_metadata.json persistence!
        reloaded = MultiWriterProject(imp_dir)
        reloaded.load()

        # Export back to XML from reloaded project (must not mutate reloaded.items!)
        items_before = set(reloaded.items.keys())
        exported = YWriterIO.export_to_xml(reloaded, version="yw7")
        self.assertEqual(set(reloaded.items.keys()), items_before)

        root = ET.fromstring(exported)
        # PROJECTNOTES & PROJECTVARS round-tripped
        pnotes = root.findall("PROJECTNOTES/PROJECTNOTE")
        self.assertEqual(len(pnotes), 1)
        self.assertEqual(pnotes[0].findtext("Title"), "Thermodynamics Rule")
        self.assertIn("ambient heat", pnotes[0].findtext("Desc"))

        pvars = root.findall("PROJECTVARS/PROJECTVAR")
        self.assertEqual(len(pvars), 1)
        self.assertEqual(pvars[0].findtext("Title"), "SeriesBook")
        self.assertEqual(pvars[0].findtext("Desc"), "Book One")
        self.assertEqual(pvars[0].findtext("Tags"), "series")

        # ITEMS & LOCATIONS round-tripped
        item_titles = [n.findtext("Title") for n in root.findall("ITEMS/ITEM")]
        self.assertIn("Brass Astrolabe", item_titles)
        self.assertIn("Thermal Vial", item_titles)

        scenes = root.findall("SCENES/SCENE")
        self.assertEqual(len(scenes), 2)
        sc1 = scenes[0]
        self.assertEqual(sc1.findtext("Date"), "2027-08-14")
        self.assertEqual(sc1.findtext("Hour"), "22")
        self.assertEqual(sc1.findtext("Minute"), "45")
        self.assertEqual(sc1.findtext("LastsDays"), "0")
        self.assertEqual(sc1.findtext("LastsHours"), "1")
        self.assertEqual(sc1.findtext("LastsMinutes"), "20")
        self.assertEqual(sc1.findtext("Relevance"), "9")
        self.assertEqual(sc1.findtext("Tension"), "8")
        self.assertEqual(sc1.findtext("Humor"), "3")
        self.assertEqual(sc1.findtext("Quality"), "10")
        self.assertEqual(sc1.findtext("ReactionScene"), "0")
        self.assertEqual(sc1.findtext("FieldTitle1"), "Action")
        # Both locations & both items preserved on Scene 1
        self.assertEqual(len(sc1.findall("Locations/LocID")), 2)
        self.assertEqual(len(sc1.findall("Items/ItemID")), 2)

        sc2 = scenes[1]
        self.assertEqual(sc2.findtext("ReactionScene"), "-1")
        self.assertEqual(sc2.findtext("FieldTitle1"), "Reaction")
        self.assertEqual(sc2.findtext("Relevance"), "7")
        self.assertEqual(sc2.findtext("Humor"), "2")
        self.assertEqual(sc2.findtext("Quality"), "8")

        # Export yw8 root tag variant
        exported_yw8 = YWriterIO.export_to_xml(reloaded, version="yw8")
        self.assertIn("<YWRITER8>", exported_yw8)

        # Continuity report
        report = generate_continuity_report(reloaded)
        self.assertEqual(report["total_scenes"], 2)
        self.assertEqual(report["action_reaction_balance"]["Action"], 1)
        self.assertEqual(report["action_reaction_balance"]["Reaction"], 1)
        self.assertAlmostEqual(report["average_ratings"]["relevance"], 8.0, places=2)
        self.assertAlmostEqual(report["average_ratings"]["tension"], 6.0, places=2)
        self.assertIn("Lyra", report["character_appearances"])
        self.assertEqual(report["character_appearances"]["Lyra"]["scene_count"], 2)
        self.assertIn("Brass Astrolabe", report["item_tracking"])
        warning_types = {w["type"] for w in report["warnings"]}
        # Scene 2 has Goal without Outcome AND date 2027-08-13 < 2027-08-14
        self.assertIn("incomplete_gco", warning_types)
        self.assertIn("chronology_backstep", warning_types)
        self.assertIn("Continuity Report", report["markdown_summary"])

    def test_xxe_doctype_still_blocked(self):
        xxe_xml = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<YWRITER7><PROJECT><Title>&xxe;</Title></PROJECT></YWRITER7>'
        )
        with self.assertRaises(Exception):
            YWriterIO.import_from_xml(xxe_xml, os.path.join(self.test_dir, "xxe_out"))


class TestScrivenerProWidgets(unittest.TestCase):
    """Tests Binder Pro, Corkboard Pro, Outliner Pro, and Inspector Pro (headless + PyQt6 offscreen safe)."""

    def setUp(self):
        _ensure_qt_app()
        self.test_dir = tempfile.mkdtemp(prefix="mw_scriv_pro_")
        self.proj = MultiWriterProject(self.test_dir)
        self.proj.initialize_new(title="Scrivener Pro Suite", template="empty")
        self.ms = self.proj.add_item("Manuscript", item_type="folder")
        self.ch1 = self.proj.add_item("Chapter 1", item_type="folder", parent_id=self.ms.id)
        self.s1 = self.proj.add_item(
            "Scene Alpha", item_type="text", parent_id=self.ch1.id,
            synopsis="Opening beat", goal="Find key", pov_character="Elena",
            location="Library", tension_rating=4,
        )
        self.s1.status = "First Draft"
        self.s1.label = "Important"
        self.proj.save_text(self.s1.id, "First half of scene alpha.\nSecond half of scene alpha.")

        self.s2 = self.proj.add_item(
            "Scene Beta", item_type="text", parent_id=self.ch1.id,
            synopsis="Middle twist", goal="Escape guards", pov_character="Marcus",
            location="Courtyard", tension_rating=9,
        )
        self.s2.status = "To Do"
        self.s2.label = "Scene"
        self.proj.save_text(self.s2.id, "word " * 120)

        self.s3 = self.proj.add_item(
            "Scene Gamma", item_type="text", parent_id=self.ch1.id,
            synopsis="Climax", goal="Unlock vault", pov_character="Elena",
            location="Vault", tension_rating=7, is_unused=True,
        )
        self.s3.status = "Revised"
        self.s3.label = "Scene"
        self.proj.save_text(self.s3.id, "word " * 40)

        self.trash = self.proj.add_item("Trash", item_type="trash")
        self.proj.save(force=True)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_binder_pro_collections_split_merge_bulk_and_trash_restore(self):
        binder = BinderTreeWidget()
        binder.load_project(self.proj)

        # 1. Built-in Smart Collections
        self.assertEqual(binder.filter_by_collection("status:First Draft"), [self.s1.id])
        self.assertEqual(binder.filter_by_collection("status:To Do"), [self.s2.id])
        self.assertEqual(binder.filter_by_collection("label:Important"), [self.s1.id])
        self.assertEqual(binder.filter_by_collection("unused"), [self.s3.id])

        # Modified recent: make s2 artificially old to test cutoff
        self.proj.items[self.s2.id].updated_at = time.time() - 72 * 3600
        recent_ids = binder.filter_by_collection("modified_recent", recent_hours=24.0)
        self.assertIn(self.s1.id, recent_ids)
        self.assertNotIn(self.s2.id, recent_ids)

        # Custom Static & Smart Collections persisted across reload
        binder.create_static_collection("Climax Picks", [self.s1.id, self.s3.id])
        binder.create_smart_collection("Elena POV", "pov:Elena")
        self.assertEqual(set(binder.filter_by_collection("Climax Picks")), {self.s1.id, self.s3.id})
        self.assertEqual(set(binder.filter_by_collection("Elena POV")), {self.s1.id, self.s3.id})

        reloaded_p = MultiWriterProject(self.test_dir)
        reloaded_p.load()
        binder2 = BinderTreeWidget()
        binder2.load_project(reloaded_p)
        self.assertIn("Climax Picks", binder2.list_collections())
        self.assertEqual(set(binder2.filter_by_collection("collection:Climax Picks")), {self.s1.id, self.s3.id})
        binder2.filter_by_collection("all")

        # 2. Split Document at index
        self.assertTrue(binder2.select_item_by_id(self.s1.id))
        split_res = binder2.split_selected_item(split_index=26, new_title="Scene Alpha Part 2")
        self.assertIsNotNone(split_res)
        p1, p2 = split_res
        self.assertIn("First half", reloaded_p.get_text(p1.id))
        self.assertIn("Second half", reloaded_p.get_text(p2.id))
        self.assertEqual(p2.parent_id, self.ch1.id)

        # 3. Merge Selected Documents
        merged = binder2.merge_selected_items([p1.id, p2.id], merged_title="Scene Alpha Merged")
        self.assertIsNotNone(merged)
        self.assertEqual(merged.title, "Scene Alpha Merged")
        self.assertNotIn(p2.id, reloaded_p.items)
        self.assertIn("First half", reloaded_p.get_text(merged.id))
        self.assertIn("Second half", reloaded_p.get_text(merged.id))

        # Test marker-based split as well
        reloaded_p.save_text(self.s1.id, "Intro before split<!-- SPLIT -->Body after split")
        self.assertTrue(binder2.select_item_by_id(self.s1.id))
        marker_res = binder2.split_selected_item(marker="<!-- SPLIT -->", new_title="After Marker")
        self.assertIsNotNone(marker_res)
        mp1, mp2 = marker_res
        self.assertEqual(reloaded_p.get_text(mp1.id), "Intro before split")
        self.assertEqual(reloaded_p.get_text(mp2.id), "Body after split")
        binder2.merge_selected_items([mp1.id, mp2.id], merged_title="Scene Alpha Restored")

        # 4. Bulk Set Status & Label
        count = binder2.bulk_update_metadata([self.s1.id, self.s2.id], status="Final", label="Chapter")
        self.assertEqual(count, 2)
        self.assertEqual(reloaded_p.items[self.s1.id].status, "Final")
        self.assertEqual(reloaded_p.items[self.s2.id].label, "Chapter")

        # 5. Move to Trash, Restore to original parent, and Empty Trash
        self.assertTrue(binder2.select_item_by_id(self.s2.id))
        self.assertTrue(binder2.prompt_delete_selected())
        self.assertTrue(reloaded_p.is_in_trash(self.s2.id))

        self.assertTrue(binder2.restore_from_trash(self.s2.id))
        self.assertFalse(reloaded_p.is_in_trash(self.s2.id))
        self.assertEqual(reloaded_p.items[self.s2.id].parent_id, self.ch1.id)

        # Move s3 to trash and empty trash permanently
        self.assertTrue(binder2.select_item_by_id(self.s3.id))
        binder2.prompt_delete_selected()
        self.assertTrue(reloaded_p.is_in_trash(self.s3.id))
        emptied = binder2.empty_trash()
        self.assertEqual(emptied, 1)
        self.assertNotIn(self.s3.id, reloaded_p.items)

    def test_corkboard_pro_reorder_stamp_zoom_and_filters(self):
        board = CorkboardView()
        board.set_folder(self.proj, self.ch1.id)
        self.assertEqual(len(board._cards), 3)

        # Diagonal status stamp badge present and XSS-safe
        self.assertEqual(board._cards[0].lbl_stamp.text(), "FIRST DRAFT")
        xss_card = IndexCardWidget(BinderItem("x1", "Title", status="<img src=x>"), 5)
        self.assertIn("&lt;IMG", xss_card.lbl_stamp.text())
        self.assertNotIn("<img", xss_card.lbl_stamp.text().lower())

        # Move card reorder + order_changed signal
        events = []
        board.order_changed.connect(lambda pid, order: events.append((pid, list(order))))
        self.assertTrue(board.move_card(self.s3.id, 0))
        self.assertEqual(self.proj.items[self.ch1.id].children, [self.s3.id, self.s1.id, self.s2.id])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0], (self.ch1.id, [self.s3.id, self.s1.id, self.s2.id]))

        # Card scale / zoom control
        scaled = board.set_card_scale(1.4)
        self.assertAlmostEqual(scaled, 1.4, places=2)
        self.assertEqual(board.lbl_zoom.text(), "140%")
        self.assertEqual(board._cards[0].card_width, int(round(260 * 1.4)))

        # Status & Label filter bar
        self.assertEqual(board.set_filters(status="To Do", label="All Labels"), 1)
        self.assertEqual(board._cards[0].item.id, self.s2.id)
        self.assertEqual(board.set_filters(status="All Statuses", label="Important"), 1)
        self.assertEqual(board._cards[0].item.id, self.s1.id)
        self.assertEqual(board.set_filters(status="All Statuses", label="All Labels"), 3)

    def test_outliner_pro_columns_sorting_inline_combos_and_reorder(self):
        outliner = OutlinerView()
        outliner.populate(self.proj, root_folder_id=self.ch1.id)
        self.assertEqual(outliner.table.columnCount(), 12)
        self.assertEqual(len(outliner.item_id_map), 3)
        self.assertTrue(outliner.table.isSortingEnabled())

        # Column Chooser toggle
        self.assertIn("POV", outliner.get_visible_columns())
        self.assertTrue(outliner.set_column_visible("POV", False))
        self.assertNotIn("POV", outliner.get_visible_columns())
        self.assertTrue(outliner.table.isColumnHidden(6))
        outliner.toggle_column("POV")
        self.assertIn("POV", outliner.get_visible_columns())

        # Inline QComboBox cell widgets (Status col 2, Label col 3, Action/Reaction col 9)
        changed_events = []
        outliner.item_changed.connect(lambda iid, f, v: changed_events.append((iid, f, v)))
        cb_status = outliner.table.cellWidget(0, 2)
        self.assertIsNotNone(cb_status)
        cb_status.setCurrentText("Final")
        self.assertEqual(self.proj.items[self.s1.id].status, "Final")
        self.assertIn((self.s1.id, "status", "Final"), changed_events)

        cb_ar = outliner.table.cellWidget(0, 9)
        self.assertIsNotNone(cb_ar)
        cb_ar.setCurrentText("Reaction")
        self.assertEqual(self.proj.items[self.s1.id].custom_metadata["action_reaction"], "Reaction")

        # Pure-Python Sorting (numeric Word Count descending & Tension descending)
        by_words_desc = outliner.sort_by_column("Word Count", ascending=False)
        self.assertEqual(by_words_desc[0], self.s2.id)  # 120 words

        by_tension_desc = outliner.sort_by_column("Tension", ascending=False)
        self.assertEqual(by_tension_desc, [self.s2.id, self.s3.id, self.s1.id])  # 9, 7, 4

        # Move Row Up / Down & Drag-Reorder synced to Binder order
        outliner.populate(self.proj, root_folder_id=self.ch1.id)
        order_events = []
        outliner.order_changed.connect(lambda pid, order: order_events.append((pid, list(order))))

        self.assertTrue(outliner.move_row_down(0))  # s1 moves from 0 -> 1
        self.assertEqual(self.proj.items[self.ch1.id].children, [self.s2.id, self.s1.id, self.s3.id])
        self.assertTrue(outliner.move_row_up(2))    # s3 moves from 2 -> 1
        self.assertEqual(self.proj.items[self.ch1.id].children, [self.s2.id, self.s3.id, self.s1.id])
        self.assertTrue(outliner.reorder_row(2, 0))  # s1 moves to 0
        self.assertEqual(self.proj.items[self.ch1.id].children, [self.s1.id, self.s2.id, self.s3.id])
        self.assertEqual(len(order_events), 3)

    def test_inspector_pro_ywriter_bookmarks_and_manuskript_summary(self):
        insp = InspectorPanel()
        self.proj.save(force=True)
        self.assertFalse(self.proj._dirty)

        # Loading item MUST NOT mark project dirty
        insp.load_item(self.proj, self.s1.id)
        self.assertFalse(self.proj._dirty)

        # Extended yWriter fields
        insp.txt_characters.setText("Elena, Marcus, Dr. Vance")
        insp.txt_locations.setText("Archive Tower, Rooftop")
        insp.txt_items.setText("Cipher Key, Lantern")
        insp.txt_story_date.setText("2026-11-04")
        insp.txt_story_time.setText("21:45")
        insp.sp_duration.setValue(95)
        insp.cb_action_reaction.setCurrentText("Reaction")
        insp.sp_relevance.setValue(9)
        insp.sp_tension.setValue(8)
        insp.sp_humor.setValue(4)
        insp.sp_quality.setValue(10)

        # Scrivener Document Bookmarks
        bm_events = []
        insp.bookmark_activated.connect(lambda tgt: bm_events.append(tgt))
        bm1 = insp.add_bookmark(self.s2.id)
        bm2 = insp.add_bookmark("https://example.org/research", title="Archive Reference")
        self.assertEqual(bm1["kind"], "item")
        self.assertEqual(bm1["title"], "Scene Beta")
        self.assertEqual(bm2["kind"], "url")
        self.assertEqual(len(insp.get_bookmarks()), 2)

        # Manuskript 4-Stage Summary Progression (per-item + project-level)
        insp.set_summary_stages(
            one_sentence="Elena decodes the vault blueprint under threat.",
            one_paragraph="Inside the Archive Tower, Elena uncovers the true cipher while Marcus watches the guards.",
            one_page="Beat 1: Arrival. Beat 2: Discovery. Beat 3: Alarm.",
            full="Full detailed progression across every turning point in Scene Alpha.",
        )
        insp.set_summary_stages(
            one_sentence="A clockwork heist unravels an imperial conspiracy.",
            project_level=True,
        )

        self.proj.save()

        # Reload fresh project & InspectorPanel from disk and verify 100% persistence!
        reloaded = MultiWriterProject(self.test_dir)
        reloaded.load()
        insp2 = InspectorPanel()
        insp2.load_item(reloaded, self.s1.id)

        rs1 = reloaded.items[self.s1.id]
        self.assertEqual(rs1.characters_present, ["Elena", "Marcus", "Dr. Vance"])
        self.assertEqual(rs1.location, "Archive Tower")
        self.assertEqual(rs1.custom_metadata["locations"], ["Archive Tower", "Rooftop"])
        self.assertEqual(rs1.items, ["Cipher Key", "Lantern"])
        self.assertEqual(rs1.custom_metadata["story_date"], "2026-11-04")
        self.assertEqual(rs1.in_universe_time, "21:45")
        self.assertEqual(rs1.duration_minutes, 95)
        self.assertEqual(rs1.custom_metadata["action_reaction"], "Reaction")
        self.assertEqual(rs1.custom_metadata["relevance_rating"], 9)
        self.assertEqual(rs1.tension_rating, 8)
        self.assertEqual(rs1.custom_metadata["humor_rating"], 4)
        self.assertEqual(rs1.custom_metadata["quality_rating"], 10)

        self.assertEqual(len(insp2.get_bookmarks()), 2)
        self.assertTrue(insp2.remove_bookmark("https://example.org/research"))
        self.assertEqual(len(insp2.get_bookmarks()), 1)

        item_summary = insp2.get_summary_stages(project_level=False)
        self.assertIn("vault blueprint", item_summary["one_sentence"])
        self.assertIn("Beat 3", item_summary["one_page"])
        proj_summary = insp2.get_summary_stages(project_level=True)
        self.assertIn("imperial conspiracy", proj_summary["one_sentence"])


if __name__ == "__main__":
    unittest.main()
