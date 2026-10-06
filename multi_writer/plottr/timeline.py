"""
Plottr-style visual story plotting, timeline matrix, and narrative beats engine.
Connects plotlines and story arcs to chapters, scene cards, and binder items.
"""

import uuid
from typing import Dict, List, Optional, Any


class SceneCard:
    def __init__(self, card_id: Optional[str] = None, title: str = "New Scene",
                 description: str = "", color: str = "#3b82f6",
                 characters: Optional[List[str]] = None, places: Optional[List[str]] = None,
                 binder_item_id: Optional[str] = None):
        self.id = card_id or str(uuid.uuid4())
        self.title = title
        self.description = description
        self.color = color
        self.characters = characters or []
        self.places = places or []
        self.binder_item_id = binder_item_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "color": self.color,
            "characters": self.characters,
            "places": self.places,
            "binder_item_id": self.binder_item_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SceneCard":
        return cls(
            card_id=data.get("id"),
            title=data.get("title", "Scene"),
            description=data.get("description", ""),
            color=data.get("color", "#3b82f6"),
            characters=data.get("characters", []),
            places=data.get("places", []),
            binder_item_id=data.get("binder_item_id"),
        )


class Plotline:
    def __init__(self, line_id: Optional[str] = None, title: str = "Main Plot",
                 color: str = "#2563eb", description: str = ""):
        self.id = line_id or str(uuid.uuid4())
        self.title = title
        self.color = color
        self.description = description

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "color": self.color,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Plotline":
        return cls(
            line_id=data.get("id"),
            title=data.get("title", "Main Plot"),
            color=data.get("color", "#2563eb"),
            description=data.get("description", ""),
        )


class StoryBeatColumn:
    def __init__(self, col_id: Optional[str] = None, title: str = "Chapter 1",
                 position: int = 0):
        self.id = col_id or str(uuid.uuid4())
        self.title = title
        self.position = position

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "position": self.position,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StoryBeatColumn":
        return cls(
            col_id=data.get("id"),
            title=data.get("title", "Chapter"),
            position=data.get("position", 0),
        )


class PlotTimelineData:
    """Manages the 2D matrix of plotlines vs chapters/beats."""

    def __init__(self):
        self.plotlines: List[Plotline] = []
        self.columns: List[StoryBeatColumn] = []
        # Key: (plotline_id, column_id) -> SceneCard
        self.cards: Dict[str, SceneCard] = {}

    def add_plotline(self, title: str, color: str = "#2563eb") -> Plotline:
        line = Plotline(title=title, color=color)
        self.plotlines.append(line)
        return line

    def add_column(self, title: str) -> StoryBeatColumn:
        col = StoryBeatColumn(title=title, position=len(self.columns))
        self.columns.append(col)
        return col

    def _cell_key(self, line_id: str, col_id: str) -> str:
        return f"{line_id}::{col_id}"

    def get_card(self, line_id: str, col_id: str) -> Optional[SceneCard]:
        return self.cards.get(self._cell_key(line_id, col_id))

    def set_card(self, line_id: str, col_id: str, card: SceneCard):
        self.cards[self._cell_key(line_id, col_id)] = card

    def remove_card(self, line_id: str, col_id: str):
        key = self._cell_key(line_id, col_id)
        if key in self.cards:
            del self.cards[key]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plotlines": [p.to_dict() for p in self.plotlines],
            "columns": [c.to_dict() for c in self.columns],
            "cards": {k: v.to_dict() for k, v in self.cards.items()}
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlotTimelineData":
        inst = cls()
        inst.plotlines = [Plotline.from_dict(p) for p in data.get("plotlines", [])]
        inst.columns = [StoryBeatColumn.from_dict(c) for c in data.get("columns", [])]
        inst.cards = {k: SceneCard.from_dict(v) for k, v in data.get("cards", {}).items()}
        return inst

    @classmethod
    def create_template(cls, template_name: str = "save_the_cat") -> "PlotTimelineData":
        inst = cls()
        if template_name == "save_the_cat":
            p_main = inst.add_plotline("Main Plot (A-Story)", "#2563eb")
            p_char = inst.add_plotline("Internal Arc / Theme", "#7c3aed")
            p_sub = inst.add_plotline("B-Story (Relationship)", "#db2777")

            beats = [
                ("1. Opening Image", "Snapshot of ordinary world before change."),
                ("2. Theme Stated", "Subtle hint of what hero needs to learn."),
                ("3. Set-up", "Introduce flaws, supporting characters, stakes."),
                ("4. Catalyst", "Inciting incident that flips status quo."),
                ("5. Debate", "Reluctance or question of whether to proceed."),
                ("6. Break into Two", "Act 2 begins; active decision to cross threshold."),
                ("7. B Story", "Relationship that mirrors or teaches the theme."),
                ("8. Fun and Games", "Promise of the premise explored."),
                ("9. Midpoint", "False victory or defeat; stakes raised."),
                ("10. Bad Guys Close In", "Internal friction and external pressure mount."),
                ("11. All Hope is Lost", "Lowest point; 'whiff of death'."),
                ("12. Dark Night of Soul", "Processing grief and discovering real answer."),
                ("13. Break into Three", "Epiphany transforms knowledge into action."),
                ("14. Finale", "Execute new plan; defeat antagonist or solve problem."),
                ("15. Final Image", "Mirror of opening image showing true change.")
            ]

            for title, desc in beats:
                col = inst.add_column(title)
                inst.set_card(p_main.id, col.id, SceneCard(
                    title=title,
                    description=desc,
                    color="#2563eb"
                ))

        elif template_name == "heros_journey":
            p_main = inst.add_plotline("Hero's Journey", "#059669")
            p_shadow = inst.add_plotline("Antagonist / Obstacles", "#dc2626")

            stages = [
                ("1. Ordinary World", "Hero in mundane environment."),
                ("2. Call to Adventure", "Disruption calls hero to action."),
                ("3. Refusal of Call", "Fears and hesitation."),
                ("4. Meeting Mentor", "Receives guidance or tools."),
                ("5. Crossing Threshold", "Enters extraordinary world."),
                ("6. Tests & Allies", "Navigating rules of new world."),
                ("7. Approach Cave", "Preparation for major challenge."),
                ("8. The Ordeal", "Central crisis and transformation."),
                ("9. Reward", "Claiming the prize."),
                ("10. Road Back", "Urgency of returning home."),
                ("11. Resurrection", "Final exam of transformation."),
                ("12. Return with Elixir", "Bringing benefit to the world.")
            ]
            for title, desc in stages:
                col = inst.add_column(title)
                inst.set_card(p_main.id, col.id, SceneCard(title=title, description=desc, color="#059669"))

        elif template_name == "academic_imrad":
            p_thesis = inst.add_plotline("Core Argument / Research Line", "#0284c7")
            p_evidence = inst.add_plotline("Empirical Evidence / Experiments", "#16a34a")

            sections = [
                ("1. Problem Statement", "Define research gap and urgency."),
                ("2. Research Questions", "Hypotheses and targeted objectives."),
                ("3. Methodology", "Data collection, mathematical formulation, setup."),
                ("4. Benchmark Tests", "Baseline evaluations and ablation tests."),
                ("5. Primary Results", "Main empirical findings and statistical significance."),
                ("6. Discussion", "Interpretation, limitations, and theoretical implications."),
                ("7. Conclusion", "Key takeaways and future avenues.")
            ]
            for title, desc in sections:
                col = inst.add_column(title)
                inst.set_card(p_thesis.id, col.id, SceneCard(title=title, description=desc, color="#0284c7"))

        else:
            p_main = inst.add_plotline("Main Plot", "#2563eb")
            for i in range(1, 6):
                col = inst.add_column(f"Chapter {i}")
                inst.set_card(p_main.id, col.id, SceneCard(title=f"Chapter {i} Event", description=""))

        return inst
