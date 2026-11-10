"""
Unit Test Suite for Entity Bible, Dialogue Tracker, Manuscript Structure Engine,
Local System Language Manager, and Offline AI Engine.
"""

import unittest
import tempfile
import os
import json
from multi_writer.core.entity_bible import (
    EntityBible, EntityProfile, DialogueTracker, DialogueLine,
    ManuscriptStructureEngine, StructuredNode, LocalSystemLanguageManager
)
from multi_writer.ai.offline_ai import (
    OfflineAIEngine, LocalAIConfig, AIAnalysisResult
)


class TestEntityBible(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.bible = EntityBible(project_path=self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_add_and_retrieve_entities(self):
        """Tests adding profiles across all entity types and retrieving by name/alias."""
        char = self.bible.add_entity(
            name="Arthur Pendragon",
            entity_type="character",
            aliases=["King Arthur", "The Once and Future King"],
            short_desc="High King of Britain",
            notes="Wielder of Excalibur"
        )
        self.assertIsNotNone(char)
        self.assertEqual(char.name, "Arthur Pendragon")

        # Query by alias
        by_alias = self.bible.get_by_name("King Arthur")
        self.assertIsNotNone(by_alias)
        self.assertEqual(by_alias.id, char.id)

        # Query by partial/case-insensitive
        by_lower = self.bible.get_by_name("arthur pendragon")
        self.assertIsNotNone(by_lower)

        # Add organization, item, and concept
        org = self.bible.add_entity(name="Knights of the Round Table", entity_type="organization")
        item = self.bible.add_entity(name="Excalibur", entity_type="item", aliases=["Caliburn"])
        concept = self.bible.add_entity(name="The Holy Grail Quest", entity_type="concept")

        self.assertEqual(len(self.bible.get_by_type("character")), 1)
        self.assertEqual(len(self.bible.get_by_type("organization")), 1)
        self.assertEqual(len(self.bible.get_by_type("item")), 1)
        self.assertEqual(len(self.bible.get_by_type("concept")), 1)

    def test_serialization_persistence_roundtrip(self):
        """Tests JSON persistence in project_path."""
        self.bible.add_entity(
            name="Merlin",
            entity_type="character",
            aliases=["Myrddin"],
            short_desc="Court Wizard"
        )
        self.bible.save()

        # Reload in a new instance pointing to same project path
        reloaded = EntityBible(project_path=self.temp_dir.name)
        merlin = reloaded.get_by_name("Merlin")
        self.assertIsNotNone(merlin)
        self.assertEqual(merlin.short_description, "Court Wizard")
        self.assertIn("Myrddin", merlin.aliases)

    def test_occurrence_scanning_and_untracked_names(self):
        """Tests text scanning for registered occurrences and discovering new names."""
        self.bible.add_entity(name="Sherlock Holmes", entity_type="character", aliases=["Holmes"])
        self.bible.add_entity(name="Dr. John Watson", entity_type="character", aliases=["Watson"])

        scene_text = (
            "Holmes looked out of the Baker Street window. "
            "Watson picked up his medical bag. "
            "Suddenly, Inspector Lestrade arrived in haste with Lord Blackwood."
        )

        counts = self.bible.scan_occurrences(scene_text)
        self.assertGreaterEqual(counts.get("Sherlock Holmes", 0), 1)
        self.assertGreaterEqual(counts.get("Dr. John Watson", 0), 1)

        # Auto-discover untracked names
        untracked = self.bible.auto_register_untracked_names(scene_text)
        self.assertTrue(any("Lestrade" in name for name in untracked))
        self.assertTrue(any("Blackwood" in name for name in untracked))


class TestDialogueTracker(unittest.TestCase):

    def setUp(self):
        self.bible = EntityBible()
        self.char1 = self.bible.add_entity(name="Arthur", entity_type="character")
        self.char2 = self.bible.add_entity(name="Guinevere", entity_type="character")

    def test_dialogue_extraction_and_attribution(self):
        """Tests extraction of dialogue quotes and speech verb attribution."""
        text = (
            '"We must defend Camelot," said Arthur.\n'
            '"The eastern wall is breached," Guinevere replied.'
        )
        dialogues = DialogueTracker.extract_dialogue(text, entity_bible=self.bible)
        self.assertEqual(len(dialogues), 2)

        self.assertEqual(dialogues[0].quote, "We must defend Camelot,")
        self.assertEqual(dialogues[0].speaker, "Arthur")
        self.assertEqual(dialogues[0].speech_tag, "said")

        self.assertEqual(dialogues[1].quote, "The eastern wall is breached,")
        self.assertEqual(dialogues[1].speaker, "Guinevere")
        self.assertEqual(dialogues[1].speech_tag, "replied")

    def test_multi_quote_single_line_context_isolation(self):
        """Ensures that multiple quotes on the same line isolate sentence boundaries correctly."""
        line = '"No time to lose," said Arthur. "Follow me," shouted Guinevere.'
        dialogues = DialogueTracker.extract_dialogue(line, entity_bible=self.bible)
        self.assertEqual(len(dialogues), 2)

        self.assertEqual(dialogues[0].speaker, "Arthur")
        self.assertEqual(dialogues[0].quote, "No time to lose,")

        self.assertEqual(dialogues[1].speaker, "Guinevere")
        self.assertEqual(dialogues[1].quote, "Follow me,")

    def test_dialogue_balance_analytics(self):
        """Tests calculations of dialogue line count, word counts, and dialogue percentage."""
        lines = [
            DialogueLine(speaker="Arthur", quote="We fight together.", speech_tag="said", line_number=1, word_count=3, char_count=19),
            DialogueLine(speaker="Guinevere", quote="Always.", speech_tag="whispered", line_number=2, word_count=1, char_count=7),
            DialogueLine(speaker="Arthur", quote="To victory!", speech_tag="shouted", line_number=3, word_count=2, char_count=11)
        ]
        metrics = DialogueTracker.analyze_dialogue_balance(lines, total_manuscript_words=60)
        self.assertEqual(metrics["total_dialogue_lines"], 3)
        self.assertEqual(metrics["total_dialogue_words"], 6)
        self.assertAlmostEqual(metrics["dialogue_percentage"], 10.0, places=1)
        self.assertEqual(metrics["speaker_word_counts"]["Arthur"], 5)
        self.assertEqual(metrics["speaker_word_counts"]["Guinevere"], 1)


class TestManuscriptStructureEngine(unittest.TestCase):

    def test_parse_hierarchical_markdown(self):
        """Tests parsing Markdown headings into Arcs -> Acts -> Chapters -> Scenes."""
        md = (
            "# Arc I: The Rebellion\n"
            "## Act 1: Call to Adventure\n"
            "### Chapter 1: The Gathering Storm\n"
            "#### Scene 1: The Tavern\n"
            "The rain lashed against the wooden tavern shutters.\n\n"
            "#### Scene 2: The Ambush\n"
            "Blades were drawn in the midnight alley.\n"
        )
        nodes = ManuscriptStructureEngine.parse_hierarchical_text(md)
        self.assertEqual(len(nodes), 1)

        arc = nodes[0]
        self.assertEqual(arc.node_type, "arc")
        self.assertEqual(arc.title, "Arc I: The Rebellion")
        self.assertEqual(len(arc.children), 1)

        act = arc.children[0]
        self.assertEqual(act.node_type, "act")
        self.assertEqual(act.title, "Act 1: Call to Adventure")
        self.assertEqual(len(act.children), 1)

        chapter = act.children[0]
        self.assertEqual(chapter.node_type, "chapter")
        self.assertEqual(chapter.title, "Chapter 1: The Gathering Storm")
        self.assertEqual(len(chapter.children), 2)

        scene1 = chapter.children[0]
        self.assertEqual(scene1.node_type, "scene")
        self.assertEqual(scene1.title, "Scene 1: The Tavern")
        self.assertIn("The rain lashed", scene1.content)

        scene2 = chapter.children[1]
        self.assertEqual(scene2.node_type, "scene")
        self.assertEqual(scene2.title, "Scene 2: The Ambush")
        self.assertIn("Blades were drawn", scene2.content)


class TestLocalSystemLanguageManager(unittest.TestCase):

    def test_detect_installed_languages(self):
        """Verifies that installed or fallback language packs are detected."""
        langs = LocalSystemLanguageManager.detect_installed_languages()
        self.assertIsInstance(langs, list)
        self.assertGreater(len(langs), 0)
        for lang in langs:
            self.assertIn("tag", lang)
            self.assertIn("source", lang)
            self.assertIn("path", lang)


class TestOfflineAIEngine(unittest.TestCase):

    def setUp(self):
        self.ai = OfflineAIEngine()
        self.bible = EntityBible()

    def test_status_probe_and_heuristic_fallback(self):
        """Verifies status check falls back cleanly when no Ollama server is running."""
        status = self.ai.check_local_model_status()
        self.assertIn("backend", status)
        self.assertIn("installed_models", status)

    def test_extract_entities_heuristic_fallback(self):
        """Tests heuristic NER entity discovery in scene text."""
        text = "Lord Brandon and Captain Alistair discussed the defense of Highgarden."
        res = self.ai.extract_entities_from_scene(text, self.bible)
        self.assertTrue(res.success)
        self.assertIn(res.source, ["heuristic_engine", "ollama"])
        # Brandon or Alistair should be in the bible
        registered_names = [e.name for e in self.bible.entities.values()]
        self.assertTrue(any("Brandon" in n or "Alistair" in n for n in registered_names))

    def test_auto_split_manuscript_heuristic(self):
        """Tests splitting unheaded manuscript with Chapter lines and scene dividers."""
        raw = (
            "Chapter 1: The Journey Begins\n"
            "They packed their saddles at dawn.\n"
            "***\n"
            "By midday, the river was behind them.\n\n"
            "Chapter 2: The Mountain Pass\n"
            "The snow grew thicker with each mile.\n"
        )
        nodes = self.ai.auto_split_manuscript(raw)
        self.assertGreaterEqual(len(nodes), 1)
        arc = nodes[0]
        self.assertEqual(arc.node_type, "arc")
        act = arc.children[0]
        self.assertEqual(act.node_type, "act")
        self.assertEqual(len(act.children), 2)  # Chapter 1 and Chapter 2
        self.assertEqual(act.children[0].title, "Chapter 1: The Journey Begins")
        self.assertEqual(act.children[1].title, "Chapter 2: The Mountain Pass")

    def test_attribute_dialogue_speakers_alternation(self):
        """Tests 2-person alternating speaker attribution heuristic."""
        lines = [
            DialogueLine(speaker="Arthur", quote="Are you ready?", speech_tag="asked", line_number=1, word_count=3, char_count=14),
            DialogueLine(speaker="Unknown", quote="I was born ready.", speech_tag="", line_number=2, word_count=4, char_count=17),
            DialogueLine(speaker="Arthur", quote="Then we ride.", speech_tag="said", line_number=3, word_count=3, char_count=13)
        ]
        # First register known partner
        known_second = DialogueLine(speaker="Lancelot", quote="Indeed.", speech_tag="nodded", line_number=4, word_count=1, char_count=7)
        lines.append(known_second)

        # Now test attribution with two known speakers (Arthur and Lancelot)
        attributed = self.ai.attribute_dialogue_speakers("dialogue text", lines, self.bible)
        self.assertEqual(attributed[1].speaker, "Lancelot")


if __name__ == '__main__':
    unittest.main()
