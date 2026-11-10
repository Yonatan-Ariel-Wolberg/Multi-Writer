"""
Manuskript-Style Snowflake Method Wizard for Multi-Writer.
Guides novelists and screenwriters through Randy Ingermanson's 6-step Snowflake Method:
1. One-Sentence Logline (Premise)
2. Three-Disaster Paragraph (Setup, Disaster 1, Disaster 2, Disaster 3, Climax)
3. Character Dossiers (Motivation, Goal, Conflict, Epiphany)
4. One-Page Synopsis
5. Character Arcs & POV Synopses
6. Scene List & Treatment -> 1-Click Sync to Multi-Writer Binder tree!
"""

import uuid
import time
from typing import List, Dict, Any, Optional
from .project import MultiWriterProject, BinderItem


class SnowflakeCharacter:
    def __init__(self, name: str, role: str = "Protagonist", ambition: str = "",
                 goal: str = "", conflict: str = "", epiphany: str = ""):
        self.id: str = str(uuid.uuid4())
        self.name: str = name
        self.role: str = role  # Protagonist, Antagonist, Mentor, Foil, Supporting
        self.ambition: str = ambition
        self.goal: str = goal
        self.conflict: str = conflict
        self.epiphany: str = epiphany
        self.one_page_synopsis: str = ""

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
        )
        c.id = d.get("id", str(uuid.uuid4()))
        c.one_page_synopsis = d.get("one_page_synopsis", "")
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


class SnowflakeWizard:
    """
    Manages state and transformations across the 6 steps of the Snowflake Method.
    Can export a generated outline directly into Multi-Writer Project Binder.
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

        # Step 3 & 5: Character Dossiers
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

    def generate_full_treatment(self) -> str:
        """Assembles all 6 steps into a comprehensive treatment document."""
        out = [
            f"# Snowflake Method Manuscript Blueprint\n",
            f"## Step 1: One-Sentence Premise\n{self.logline or '*(Logline not yet defined)*'}\n",
            f"## Step 2: Three-Disaster Narrative Arc\n",
            f"- **Setup:** {self.setup}",
            f"- **Disaster 1:** {self.disaster_1}",
            f"- **Disaster 2:** {self.disaster_2}",
            f"- **Disaster 3:** {self.disaster_3}",
            f"- **Climax & Resolution:** {self.climax_resolution}\n",
            f"## Step 3: Character Dossiers\n"
        ]
        for c in self.characters:
            out.append(f"### {c.name} ({c.role})")
            out.append(f"- **Ambition:** {c.ambition}")
            out.append(f"- **Story Goal:** {c.goal}")
            out.append(f"- **Core Conflict:** {c.conflict}")
            out.append(f"- **Epiphany:** {c.epiphany}\n")

        if self.scenes:
            out.append(f"## Step 6: Scene Outline ({len(self.scenes)} Scenes)\n")
            for idx, s in enumerate(self.scenes, 1):
                out.append(f"{idx}. **{s.chapter_title} - {s.scene_title}** (POV: {s.pov_character}, Tension: {s.tension}/10)")
                if s.goal: out.append(f"   - *Goal:* {s.goal} | *Conflict:* {s.conflict} | *Outcome:* {s.outcome}")

        return "\n".join(out)

    def sync_to_project_binder(self, project: MultiWriterProject, manuscript_folder_name: str = "Manuscript"):
        """
        Creates Binder folders and scenes inside the Multi-Writer project matching Step 6!
        """
        # Find or create Manuscript folder
        target_folder_id = None
        for item_id, item in project.items.items():
            if item.type == "folder" and item.title.lower() == manuscript_folder_name.lower():
                target_folder_id = item_id
                break

        if not target_folder_id:
            m_folder = project.add_item(title=manuscript_folder_name, item_type="folder")
            target_folder_id = m_folder.id

        # Track created chapter folders
        chapter_folders: Dict[str, str] = {}

        for scene in self.scenes:
            c_title = scene.chapter_title.strip() or "Chapter 1"
            if c_title not in chapter_folders:
                c_item = project.add_item(title=c_title, item_type="folder", parent_id=target_folder_id)
                chapter_folders[c_title] = c_item.id

            ch_folder_id = chapter_folders[c_title]
            sc_item = project.add_item(title=scene.scene_title, item_type="text", parent_id=ch_folder_id)
            sc_item.pov_character = scene.pov_character
            sc_item.goal = scene.goal
            sc_item.conflict = scene.conflict
            sc_item.outcome = scene.outcome
            sc_item.tension_rating = scene.tension

            # Populate initial scene starter template
            starter_content = (
                f"# {scene.scene_title}\n\n"
                f"> **POV:** {scene.pov_character} | **Goal:** {scene.goal} | **Conflict:** {scene.conflict}\n\n"
                f"*Write scene here...*\n"
            )
            project.save_text(sc_item.id, starter_content)

        project.save()
