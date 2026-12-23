"""
Multi-Writer — FractalPlan: Iterative Novel Blueprint & Outline Wizard
==============================================================================
Module:       multi_writer.core.snowflake_wizard
Layer:        Core — FractalPlan / QuillBinder
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; integrates with `core.{project,recovery}`

Purpose:
    Implements FractalPlan's iterative narrative blueprint engine (logline,
    three-disaster arc, character dossiers, synopsis, POV arcs, and scene
    sheets) with atomic JSON persistence, Markdown treatment export, and
    idempotent synchronization into QuillBinder.

Security & Rootless Invariants:
    - Strictly offline pure-stdlib engine; writes outline JSON atomically via
      SafeLedger `atomic_write`.
    - `sync_to_project_binder()` matches existing items case-insensitively so
      repeated syncs update metadata without duplicating items or clobbering
      drafted prose.

Key Exports:
    - `SnowflakeCharacter`, `SnowflakeScene`, `SnowflakeWizard`
"""

import json
import uuid
from typing import List, Dict, Any, Optional
from .project import MultiWriterProject, BinderItem
from .recovery import atomic_write


class SnowflakeCharacter:
    def __init__(self, name: str, role: str = "Protagonist", ambition: str = "",
                 goal: str = "", conflict: str = "", epiphany: str = "",
                 one_page_synopsis: str = ""):
        self.id: str = str(uuid.uuid4())
        self.name: str = name
        self.role: str = role  # Protagonist, Antagonist, Mentor, Foil, Supporting
        self.ambition: str = ambition
        self.goal: str = goal
        self.conflict: str = conflict
        self.epiphany: str = epiphany
        self.one_page_synopsis: str = one_page_synopsis

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "ambition": self.ambition,
            "goal": self.goal,
            "conflict": self.conflict,
            "epiphany": self.epiphany,
            "one_page_synopsis": self.one_page_synopsis,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SnowflakeCharacter":
        c = cls(
            name=d.get("name", "Unnamed"),
            role=d.get("role", "Protagonist"),
            ambition=d.get("ambition", ""),
            goal=d.get("goal", ""),
            conflict=d.get("conflict", ""),
            epiphany=d.get("epiphany", ""),
            one_page_synopsis=d.get("one_page_synopsis", ""),
        )
        c.id = d.get("id", str(uuid.uuid4()))
        return c


class SnowflakeScene:
    def __init__(self, chapter_title: str, scene_title: str,
                 pov_character: str = "", goal: str = "", conflict: str = "",
                 outcome: str = "", tension: int = 5):
        self.chapter_title: str = chapter_title
        self.scene_title: str = scene_title
        self.pov_character: str = pov_character
        self.goal: str = goal
        self.conflict: str = conflict
        self.outcome: str = outcome
        self.tension: int = tension

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chapter_title": self.chapter_title,
            "scene_title": self.scene_title,
            "pov_character": self.pov_character,
            "goal": self.goal,
            "conflict": self.conflict,
            "outcome": self.outcome,
            "tension": self.tension,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SnowflakeScene":
        return cls(
            chapter_title=d.get("chapter_title", "Chapter 1"),
            scene_title=d.get("scene_title", "Scene 1"),
            pov_character=d.get("pov_character", ""),
            goal=d.get("goal", ""),
            conflict=d.get("conflict", ""),
            outcome=d.get("outcome", ""),
            tension=d.get("tension", 5),
        )


class SnowflakeWizard:
    """
    Manages state, serialization, and transformations across all 6 steps of the Snowflake Method.
    Can export a generated outline idempotently into a Multi-Writer Project Binder.
    """
    def __init__(self):
        # Step 1: Logline
        self.logline: str = ""

        # Step 2: Three-Disaster Paragraph
        self.setup: str = ""
        self.disaster_1: str = ""
        self.disaster_2: str = ""
        self.disaster_3: str = ""
        self.climax_resolution: str = ""

        # Step 3 & 5: Character Dossiers & Character Arcs
        self.characters: List[SnowflakeCharacter] = []

        # Step 4: 1-Page Synopsis
        self.full_synopsis: str = ""

        # Step 6: Scene Spreadsheet
        self.scenes: List[SnowflakeScene] = []

    def add_character(self, name: str, role: str = "Protagonist", **kwargs) -> SnowflakeCharacter:
        char = SnowflakeCharacter(name, role, **kwargs)
        self.characters.append(char)
        return char

    def add_scene(self, chapter_title: str, scene_title: str, pov: str = "",
                  goal: str = "", conflict: str = "", outcome: str = "", tension: int = 5) -> SnowflakeScene:
        sc = SnowflakeScene(chapter_title, scene_title, pov, goal, conflict, outcome, tension)
        self.scenes.append(sc)
        return sc

    def to_dict(self) -> Dict[str, Any]:
        """Serializes all 6 Snowflake steps to a JSON-compatible dictionary."""
        return {
            "logline": self.logline,
            "setup": self.setup,
            "disaster_1": self.disaster_1,
            "disaster_2": self.disaster_2,
            "disaster_3": self.disaster_3,
            "climax_resolution": self.climax_resolution,
            "full_synopsis": self.full_synopsis,
            "characters": [c.to_dict() for c in self.characters],
            "scenes": [s.to_dict() for s in self.scenes],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SnowflakeWizard":
        """Deserializes a SnowflakeWizard instance from a dictionary."""
        wiz = cls()
        wiz.logline = data.get("logline", "")
        wiz.setup = data.get("setup", "")
        wiz.disaster_1 = data.get("disaster_1", "")
        wiz.disaster_2 = data.get("disaster_2", "")
        wiz.disaster_3 = data.get("disaster_3", "")
        wiz.climax_resolution = data.get("climax_resolution", "")
        wiz.full_synopsis = data.get("full_synopsis", "")
        wiz.characters = [SnowflakeCharacter.from_dict(c) for c in data.get("characters", [])]
        wiz.scenes = [SnowflakeScene.from_dict(s) for s in data.get("scenes", [])]
        return wiz

    def save(self, filepath: str) -> None:
        """Atomically saves the Snowflake blueprint to JSON."""
        atomic_write(filepath, json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load(cls, filepath: str) -> "SnowflakeWizard":
        """Loads a Snowflake blueprint from JSON."""
        with open(filepath, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    def generate_full_treatment(self) -> str:
        """Assembles all 6 steps (including Steps 4 & 5) into a comprehensive treatment document."""
        out = [
            "# Snowflake Method Manuscript Blueprint\n",
            f"## Step 1: One-Sentence Premise\n{self.logline or '*(Logline not yet defined)*'}\n",
            "## Step 2: Three-Disaster Narrative Arc\n",
            f"- **Setup:** {self.setup}",
            f"- **Disaster 1:** {self.disaster_1}",
            f"- **Disaster 2:** {self.disaster_2}",
            f"- **Disaster 3:** {self.disaster_3}",
            f"- **Climax & Resolution:** {self.climax_resolution}\n",
            "## Step 3: Character Dossiers\n"
        ]
        for c in self.characters:
            out.append(f"### {c.name} ({c.role})")
            out.append(f"- **Ambition:** {c.ambition}")
            out.append(f"- **Story Goal:** {c.goal}")
            out.append(f"- **Core Conflict:** {c.conflict}")
            out.append(f"- **Epiphany:** {c.epiphany}\n")

        # Step 4: One-Page Synopsis
        out.append("## Step 4: One-Page Synopsis\n")
        out.append(f"{self.full_synopsis or '*(One-page synopsis not yet written)*'}\n")

        # Step 5: Character Arcs & POV Synopses
        out.append("## Step 5: Character Arcs & POV Synopses\n")
        has_arcs = False
        for c in self.characters:
            if c.one_page_synopsis:
                has_arcs = True
                out.append(f"### {c.name} — Character Arc Synopsis")
                out.append(f"{c.one_page_synopsis}\n")
        if not has_arcs:
            out.append("*(No character arc synopses written yet)*\n")

        # Step 6: Scene Outline
        if self.scenes:
            out.append(f"## Step 6: Scene Outline ({len(self.scenes)} Scenes)\n")
            for idx, s in enumerate(self.scenes, 1):
                out.append(f"{idx}. **{s.chapter_title} - {s.scene_title}** (POV: {s.pov_character}, Tension: {s.tension}/10)")
                if s.goal or s.conflict or s.outcome:
                    out.append(f"   - *Goal:* {s.goal} | *Conflict:* {s.conflict} | *Outcome:* {s.outcome}")

        return "\n".join(out)

    def sync_to_project_binder(self, project: MultiWriterProject, manuscript_folder_name: str = "Manuscript"):
        """
        Idempotently creates or updates Binder folders, characters, and scenes
        inside the Multi-Writer project matching Steps 3-6.
        """
        # 1. Find or create Manuscript folder
        target_folder_id = None
        for item_id, item in project.items.items():
            if item.type == "folder" and item.title.lower() == manuscript_folder_name.lower():
                target_folder_id = item_id
                break

        if not target_folder_id:
            m_folder = project.add_item(title=manuscript_folder_name, item_type="folder")
            target_folder_id = m_folder.id

        # 2. Index existing chapters under manuscript folder to avoid duplicates on re-sync
        chapter_folders: Dict[str, str] = {}
        for cid in project.items[target_folder_id].children:
            ch_it = project.items.get(cid)
            if ch_it and ch_it.type == "folder":
                chapter_folders[ch_it.title.strip().lower()] = ch_it.id

        for scene in self.scenes:
            c_title = scene.chapter_title.strip() or "Chapter 1"
            c_key = c_title.lower()
            if c_key not in chapter_folders:
                c_item = project.add_item(title=c_title, item_type="folder", parent_id=target_folder_id)
                chapter_folders[c_key] = c_item.id

            ch_folder_id = chapter_folders[c_key]

            # Check if scene with matching title already exists in this chapter
            existing_scene = None
            for sc_cid in project.items[ch_folder_id].children:
                sc_candidate = project.items.get(sc_cid)
                if sc_candidate and sc_candidate.type == "text" and sc_candidate.title.strip().lower() == scene.scene_title.strip().lower():
                    existing_scene = sc_candidate
                    break

            if existing_scene is not None:
                # Preserve any prose already written in the existing scene; refresh metadata only
                sc_item = existing_scene
                sc_item.pov_character = scene.pov_character
                sc_item.goal = scene.goal
                sc_item.conflict = scene.conflict
                sc_item.outcome = scene.outcome
                sc_item.tension_rating = scene.tension
                project.mark_dirty()
            else:
                sc_item = project.add_item(
                    title=scene.scene_title,
                    item_type="text",
                    parent_id=ch_folder_id,
                    pov_character=scene.pov_character,
                    goal=scene.goal,
                    conflict=scene.conflict,
                    outcome=scene.outcome,
                    tension_rating=scene.tension,
                )
                starter_content = (
                    f"# {scene.scene_title}\n\n"
                    f"> **POV:** {scene.pov_character} | **Goal:** {scene.goal} | **Conflict:** {scene.conflict}\n\n"
                    f"*Write scene here...*\n"
                )
                project.save_text(sc_item.id, starter_content)

        # 3. Sync characters idempotently if defined
        if self.characters:
            chars_folder_id = None
            for item_id, item in project.items.items():
                if item.type == "folder" and item.title.lower() == "characters":
                    chars_folder_id = item_id
                    break
            if not chars_folder_id:
                chars_folder_id = project.add_item(title="Characters", item_type="folder").id

            # Track normalized character names so re-running sync never duplicates character dossiers
            existing_chars = {
                project.items[cid].title.strip().lower()
                for cid in project.items[chars_folder_id].children
                if cid in project.items
            }
            for ch in self.characters:
                if ch.name.strip().lower() not in existing_chars:
                    c_doc = project.add_item(
                        title=ch.name,
                        item_type="character",
                        parent_id=chars_folder_id,
                        synopsis=ch.ambition or ch.goal,
                    )
                    dossier = (
                        f"# {ch.name}\n\n"
                        f"- **Role**: {ch.role}\n"
                        f"- **Goal**: {ch.goal}\n"
                        f"- **Flaw/Need**: {ch.conflict}\n\n"
                        f"## Description & Notes\n\n"
                        f"**Ambition:** {ch.ambition}\n"
                        f"**Epiphany:** {ch.epiphany}\n\n"
                        f"{ch.one_page_synopsis}\n"
                    )
                    project.save_text(c_doc.id, dossier)
                    existing_chars.add(ch.name.strip().lower())

        project.save()
