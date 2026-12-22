"""
Multi-Writer — Plottr Visual Timeline, Structural Templates & Series Bible
======================================================================
Module:       multi_writer.plottr.timeline
Layer:        Plottr
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (html, json, os, uuid) + multi_writer.core.recovery

Purpose:
    Owns the headless data model for Plottr-style story plotting: the 2D
    Plotline x Story-Beat sparse matrix (PlotTimelineData), SceneCard records,
    the 6 built-in narrative/academic structural templates, multi-facet
    filtering, standalone SVG/HTML/Markdown export, Binder synchronization,
    and multi-book SeriesBible persistence.

Key Invariants & Design Notes:
    - All file exports and JSON saves route through core.recovery.atomic_write
      so crashes never leave truncated plottr.json or series_bible.json files.
    - The timeline matrix stores cards in a sparse "plotline_id::column_id"
      dict for O(1) lookup, swap-safe drag moves, and O(N) multi-facet search;
      SceneCard and SeriesBible dual-alias `places` and `locations` for
      backward compatibility.
"""

import html
import json
import os
import uuid
from typing import Any, Dict, List, Optional, Tuple

from ..core.recovery import atomic_write


DEFAULT_CARD_COLOR = "#3b82f6"
DEFAULT_PLOTLINE_COLOR = "#2563eb"

PLOTTR_COLOR_PALETTE: List[str] = [
    "#2563eb",  # Royal Blue
    "#7c3aed",  # Violet
    "#db2777",  # Pink
    "#dc2626",  # Crimson
    "#ea580c",  # Orange
    "#d97706",  # Amber
    "#059669",  # Emerald
    "#0284c7",  # Sky
    "#0d9488",  # Teal
    "#4f46e5",  # Indigo
]


# Built-in Plottr Pro Structural Templates Gallery (6 canonical story/academic arcs)
PLOTTR_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Three-Act Structure": {
        "slug": "three_act",
        "description": "Classic 3-Act dramatic structure spanning Setup, Confrontation, and Resolution.",
        "plotlines": [
            ("Main Plot (External Arc)", "#2563eb"),
            ("Character Arc (Internal)", "#7c3aed"),
            ("Subplot / Stakes", "#059669"),
        ],
        "beats": [
            ("1. Exposition / Status Quo", "Introduce protagonist, ordinary world, and core flaw.", "Act 1"),
            ("2. Inciting Incident", "Disruptive event that shatters equilibrium and poses the dramatic question.", "Act 1"),
            ("3. Plot Point 1 (Threshold)", "Protagonist commits to the central goal and enters Act 2.", "Act 1"),
            ("4. Rising Action & Pinch 1", "Initial obstacles, allies, and first reminder of antagonistic force.", "Act 2"),
            ("5. Midpoint Shift", "Major revelation or reversal shifts protagonist from reactive to proactive.", "Act 2"),
            ("6. Pinch Point 2 & Escalation", "Antagonist strikes hard; complications narrow options.", "Act 2"),
            ("7. Plot Point 2 (All Is Lost)", "Lowest moment leading to the final insight needed for Act 3.", "Act 2"),
            ("8. Climax", "Decisive confrontation answering the central dramatic question.", "Act 3"),
            ("9. Resolution / Denouement", "New equilibrium reflecting protagonist's transformation.", "Act 3"),
        ],
    },
    "Save the Cat (15 Beats)": {
        "slug": "save_the_cat",
        "description": "Blake Snyder's 15-beat screenplay and novel structure.",
        "plotlines": [
            ("Main Plot (A-Story)", "#2563eb"),
            ("Internal Arc / Theme", "#7c3aed"),
            ("B-Story (Relationship)", "#db2777"),
        ],
        "beats": [
            ("1. Opening Image", "Snapshot of ordinary world before change.", "Act 1"),
            ("2. Theme Stated", "Subtle hint of what hero needs to learn.", "Act 1"),
            ("3. Set-up", "Introduce flaws, supporting characters, stakes.", "Act 1"),
            ("4. Catalyst", "Inciting incident that flips status quo.", "Act 1"),
            ("5. Debate", "Reluctance or question of whether to proceed.", "Act 1"),
            ("6. Break into Two", "Act 2 begins; active decision to cross threshold.", "Act 2"),
            ("7. B Story", "Relationship that mirrors or teaches the theme.", "Act 2"),
            ("8. Fun and Games", "Promise of the premise explored.", "Act 2"),
            ("9. Midpoint", "False victory or defeat; stakes raised.", "Act 2"),
            ("10. Bad Guys Close In", "Internal friction and external pressure mount.", "Act 2"),
            ("11. All Hope is Lost", "Lowest point; 'whiff of death'.", "Act 2"),
            ("12. Dark Night of Soul", "Processing grief and discovering real answer.", "Act 2"),
            ("13. Break into Three", "Epiphany transforms knowledge into action.", "Act 3"),
            ("14. Finale", "Execute new plan; defeat antagonist or solve problem.", "Act 3"),
            ("15. Final Image", "Mirror of opening image showing true change.", "Act 3"),
        ],
    },
    "Hero's Journey (12 Stages)": {
        "slug": "heros_journey",
        "description": "Joseph Campbell / Christopher Vogler 12-stage monomyth.",
        "plotlines": [
            ("Hero's Journey", "#059669"),
            ("Antagonist / Obstacles", "#dc2626"),
        ],
        "beats": [
            ("1. Ordinary World", "Hero in mundane environment.", "Act 1"),
            ("2. Call to Adventure", "Disruption calls hero to action.", "Act 1"),
            ("3. Refusal of Call", "Fears and hesitation.", "Act 1"),
            ("4. Meeting Mentor", "Receives guidance or tools.", "Act 1"),
            ("5. Crossing Threshold", "Enters extraordinary world.", "Act 1"),
            ("6. Tests & Allies", "Navigating rules of new world.", "Act 2"),
            ("7. Approach Cave", "Preparation for major challenge.", "Act 2"),
            ("8. The Ordeal", "Central crisis and transformation.", "Act 2"),
            ("9. Reward", "Claiming the prize.", "Act 2"),
            ("10. Road Back", "Urgency of returning home.", "Act 3"),
            ("11. Resurrection", "Final exam of transformation.", "Act 3"),
            ("12. Return with Elixir", "Bringing benefit to the world.", "Act 3"),
        ],
    },
    "Seven-Point Story Structure": {
        "slug": "seven_point",
        "description": "Dan Wells' 7-point dramatic structure built backward from resolution to hook.",
        "plotlines": [
            ("Main Plot", "#0284c7"),
            ("Character Arc", "#7c3aed"),
        ],
        "beats": [
            ("1. Hook", "Starting state of protagonist, contrasting the eventual Resolution.", "Act 1"),
            ("2. Plot Turn 1", "Call to conflict that introduces the central problem and sets the plot moving.", "Act 1"),
            ("3. Pinch Point 1", "Pressure applied by antagonist forces protagonist to step up.", "Act 2"),
            ("4. Midpoint", "Protagonist shifts from reacting to taking active initiative.", "Act 2"),
            ("5. Pinch Point 2", "Severe setback removes mentors or safety nets; darkest hour.", "Act 2"),
            ("6. Plot Turn 2", "Final piece of information or strength acquired to confront the climax.", "Act 3"),
            ("7. Resolution", "Climax outcome and transformed final state.", "Act 3"),
        ],
    },
    "Dan Harmon Story Circle": {
        "slug": "story_circle",
        "description": "8-step circular character-driven narrative loop (Order -> Chaos -> Order).",
        "plotlines": [
            ("Protagonist Circle", "#d97706"),
            ("World / Thematic Echo", "#0d9488"),
        ],
        "beats": [
            ("1. You (Comfort Zone)", "Character exists in a zone of familiar order.", "Act 1"),
            ("2. Need (Desire)", "Something is missing or desired, creating tension.", "Act 1"),
            ("3. Go (Unfamiliar Situation)", "Character crosses into an unfamiliar world or challenge.", "Act 2"),
            ("4. Search (Adapt)", "Trial, error, and adaptation to the new rules.", "Act 2"),
            ("5. Find (Get What They Wanted)", "Character achieves the ostensible goal.", "Act 2"),
            ("6. Take (Pay a Heavy Price)", "Unexpected consequence or sacrifice demanded by the prize.", "Act 2"),
            ("7. Return (Familiar Situation)", "Character re-enters the familiar world carrying new insight.", "Act 3"),
            ("8. Change (Having Changed)", "Character demonstrates permanent internal growth.", "Act 3"),
        ],
    },
    "IMRaD / Doctoral Thesis Arc": {
        "slug": "academic_imrad",
        "description": "Structured scientific manuscript & doctoral thesis narrative from gap to contribution.",
        "plotlines": [
            ("Core Argument / Research Line", "#0284c7"),
            ("Empirical Evidence / Experiments", "#16a34a"),
            ("Methods & Validation Artifacts", "#7c3aed"),
        ],
        "beats": [
            ("1. Problem Statement", "Define research gap, significance, and clinical/scientific urgency.", "Introduction"),
            ("2. Literature & Research Questions", "Synthesise prior work, hypotheses, and targeted objectives.", "Introduction"),
            ("3. Methodology & Study Design", "Cohort/data curation, mathematical formulation, and experimental controls.", "Methods"),
            ("4. Benchmark & Ablation Tests", "Baseline evaluations, sensitivity analyses, and validation checks.", "Results"),
            ("5. Primary Empirical Results", "Main quantitative findings, effect sizes, and statistical significance.", "Results"),
            ("6. Discussion & Limitations", "Mechanistic interpretation, caveats, and theoretical/clinical implications.", "Discussion"),
            ("7. Conclusion & Future Work", "Key contributions, deliverables, and future translational avenues.", "Conclusion"),
        ],
    },
}

# Legacy slugs and alternate spellings accepted by saved projects and UI labels
_TEMPLATE_ALIASES: Dict[str, str] = {
    "three_act": "Three-Act Structure",
    "three-act": "Three-Act Structure",
    "three_act_structure": "Three-Act Structure",
    "save_the_cat": "Save the Cat (15 Beats)",
    "save-the-cat": "Save the Cat (15 Beats)",
    "heros_journey": "Hero's Journey (12 Stages)",
    "hero_journey": "Hero's Journey (12 Stages)",
    "seven_point": "Seven-Point Story Structure",
    "seven_point_story_structure": "Seven-Point Story Structure",
    "story_circle": "Dan Harmon Story Circle",
    "dan_harmon": "Dan Harmon Story Circle",
    "dan_harmon_story_circle": "Dan Harmon Story Circle",
    "academic_imrad": "IMRaD / Doctoral Thesis Arc",
    "imrad": "IMRaD / Doctoral Thesis Arc",
}


def resolve_template_name(template_name: str) -> Optional[str]:
    """Resolves a gallery display name or legacy slug to a canonical PLOTTR_TEMPLATES key."""
    if not template_name:
        return None
    cleaned = str(template_name).strip()
    if cleaned in PLOTTR_TEMPLATES:
        return cleaned
    lower = cleaned.lower()
    for canonical in PLOTTR_TEMPLATES:
        if canonical.lower() == lower:
            return canonical
    if lower in _TEMPLATE_ALIASES:
        return _TEMPLATE_ALIASES[lower]
    # Substring fallback for UI labels like "Templates: Save the Cat (15 Beats)"
    for canonical in PLOTTR_TEMPLATES:
        if canonical.lower() in lower:
            return canonical
    for alias, canonical in _TEMPLATE_ALIASES.items():
        if alias.replace("_", " ") in lower:
            return canonical
    return None


def _dedupe_str_list(items: Optional[List[Any]]) -> List[str]:
    # Deduplicate case-insensitively while preserving the first-seen display casing
    out: List[str] = []
    seen = set()
    for item in (items or []):
        s = str(item).strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


class SceneCard:
    def __init__(
        self,
        card_id: Optional[str] = None,
        title: str = "New Scene",
        description: str = "",
        color: str = DEFAULT_CARD_COLOR,
        characters: Optional[List[str]] = None,
        places: Optional[List[str]] = None,
        locations: Optional[List[str]] = None,
        binder_item_id: str = "",
        tags: Optional[List[str]] = None,
        act: str = "Act 1",
        completed: bool = False,
        word_count_estimate: int = 1500,
    ):
        self.id = card_id or str(uuid.uuid4())
        self.title = title
        self.description = description
        self.color = color or DEFAULT_CARD_COLOR
        self.characters = _dedupe_str_list(characters)
        # Merge legacy `places` and Plottr `locations` fields so callers using either key stay synced
        merged_places = list(places or [])
        if locations:
            merged_places.extend(locations)
        self.places = _dedupe_str_list(merged_places)
        self.binder_item_id: str = str(binder_item_id) if binder_item_id else ""
        self.tags = _dedupe_str_list(tags)
        self.act = act
        self.completed = bool(completed)
        self.word_count_estimate = int(word_count_estimate)

    @property
    def locations(self) -> List[str]:
        """Alias for `places` ensuring seamless compatibility with Plottr location filters."""
        return self.places

    @locations.setter
    def locations(self, value: Optional[List[str]]) -> None:
        self.places = _dedupe_str_list(value)

    def to_dict(self) -> Dict[str, Any]:
        # Emit both `places` and `locations` for round-trip compatibility across older/newer schemas
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "color": self.color,
            "characters": list(self.characters),
            "places": list(self.places),
            "locations": list(self.places),
            "binder_item_id": self.binder_item_id,
            "tags": list(self.tags),
            "act": self.act,
            "completed": self.completed,
            "word_count_estimate": self.word_count_estimate,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SceneCard":
        return cls(
            card_id=data.get("id"),
            title=data.get("title", "Scene"),
            description=data.get("description", ""),
            color=data.get("color", DEFAULT_CARD_COLOR),
            characters=data.get("characters", []),
            places=data.get("places", []),
            locations=data.get("locations", []),
            binder_item_id=data.get("binder_item_id") or "",
            tags=data.get("tags", []),
            act=data.get("act", "Act 1"),
            completed=data.get("completed", False),
            word_count_estimate=data.get("word_count_estimate", 1500),
        )


class Plotline:
    def __init__(
        self,
        line_id: Optional[str] = None,
        title: str = "Main Plot",
        color: str = DEFAULT_PLOTLINE_COLOR,
        description: str = "",
    ):
        self.id = line_id or str(uuid.uuid4())
        self.title = title
        self.color = color or DEFAULT_PLOTLINE_COLOR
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
            color=data.get("color", DEFAULT_PLOTLINE_COLOR),
            description=data.get("description", ""),
        )


class StoryBeatColumn:
    def __init__(
        self,
        col_id: Optional[str] = None,
        title: str = "Chapter 1",
        position: int = 0,
    ):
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
        # Sparse 2D matrix keyed by "plotline_id::column_id" for O(1) lookup decoupled from visual row/col order
        self.cards: Dict[str, SceneCard] = {}

    def add_plotline(self, title: str, color: str = DEFAULT_PLOTLINE_COLOR, description: str = "") -> Plotline:
        line = Plotline(title=title, color=color, description=description)
        self.plotlines.append(line)
        return line

    def set_plotline_color(self, line_id: str, color: str) -> bool:
        """Updates a plotline's custom color hex code."""
        clean = str(color or "").strip()
        if not clean:
            return False
        for line in self.plotlines:
            if line.id == line_id:
                line.color = clean
                return True
        return False

    def get_plotline(self, line_id: str) -> Optional[Plotline]:
        for line in self.plotlines:
            if line.id == line_id:
                return line
        return None

    def get_column(self, col_id: str) -> Optional[StoryBeatColumn]:
        for col in self.columns:
            if col.id == col_id:
                return col
        return None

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

    def find_card_position(self, card_id: str) -> Optional[Tuple[str, str]]:
        """Finds the (plotline_id, column_id) coordinates of a card by its card_id."""
        for key, card in self.cards.items():
            if card.id == card_id and "::" in key:
                line_id, col_id = key.split("::", 1)
                return (line_id, col_id)
        return None

    def move_card(
        self,
        card_id: str,
        target_plotline_id: str,
        target_beat_id: str,
        swap: bool = True,
    ) -> bool:
        """
        Moves a SceneCard across plotlines and/or beat columns by card_id.
        If target cell is occupied and `swap=True`, swaps the target card back into
        the source cell so no scene card is accidentally lost.
        Returns True if moved (or already at target), False if card or target cell is invalid.
        """
        if self.get_plotline(target_plotline_id) is None or self.get_column(target_beat_id) is None:
            return False
        pos = self.find_card_position(card_id)
        if pos is None:
            return False
        src_line_id, src_col_id = pos
        if src_line_id == target_plotline_id and src_col_id == target_beat_id:
            return True

        src_key = self._cell_key(src_line_id, src_col_id)
        dst_key = self._cell_key(target_plotline_id, target_beat_id)
        # Pop source first, then optionally swap displaced card back into src_key to prevent silent overwrites
        moving_card = self.cards.pop(src_key)
        existing_dst = self.cards.get(dst_key)
        self.cards[dst_key] = moving_card
        if existing_dst is not None and swap:
            self.cards[src_key] = existing_dst
        return True

    def all_characters(self) -> List[str]:
        # Key by lowercase to collapse casing duplicates while keeping original display capitalization
        names: Dict[str, str] = {}
        for card in self.cards.values():
            for ch in card.characters:
                key = ch.strip().lower()
                if key and key not in names:
                    names[key] = ch.strip()
        return sorted(names.values(), key=lambda s: s.lower())

    def all_tags(self) -> List[str]:
        tags: Dict[str, str] = {}
        for card in self.cards.values():
            for t in card.tags:
                key = t.strip().lower()
                if key and key not in tags:
                    tags[key] = t.strip()
        return sorted(tags.values(), key=lambda s: s.lower())

    def all_locations(self) -> List[str]:
        locs: Dict[str, str] = {}
        for card in self.cards.values():
            for loc in card.places:
                key = loc.strip().lower()
                if key and key not in locs:
                    locs[key] = loc.strip()
        return sorted(locs.values(), key=lambda s: s.lower())

    def card_matches_filter(
        self,
        card: SceneCard,
        line_id: Optional[str] = None,
        *,
        character: Optional[str] = None,
        place: Optional[str] = None,
        location: Optional[str] = None,
        tag: Optional[str] = None,
        act: Optional[str] = None,
        completed: Optional[bool] = None,
        plotline: Optional[str] = None,
        search: Optional[str] = None,
    ) -> bool:
        """Evaluates multi-facet filtering criteria for a single SceneCard."""
        char_q = character.strip().lower() if character else None
        # `location` takes precedence over legacy `place` when both kwargs are supplied
        place_q = (location or place).strip().lower() if (location or place) else None
        tag_q = tag.strip().lower() if tag else None
        act_q = act.strip().lower() if act else None
        plotline_q = plotline.strip().lower() if plotline else None
        search_q = search.strip().lower() if search else None

        if char_q and not any(c.strip().lower() == char_q for c in card.characters):
            return False
        if place_q and not any(p.strip().lower() == place_q for p in card.places):
            return False
        if tag_q and not any(t.strip().lower() == tag_q for t in card.tags):
            return False
        if act_q and card.act.strip().lower() != act_q:
            return False
        if completed is not None and card.completed != completed:
            return False
        if plotline_q:
            line_obj = self.get_plotline(line_id) if line_id else None
            if line_obj is None:
                return False
            # Accept either plotline UUID (programmatic callers) or display title (UI filter dropdowns)
            if line_obj.id.lower() != plotline_q and line_obj.title.strip().lower() != plotline_q:
                return False
        if search_q:
            haystack = " ".join([
                card.title,
                card.description,
                card.act,
                " ".join(card.characters),
                " ".join(card.places),
                " ".join(card.tags),
            ]).lower()
            if search_q not in haystack:
                return False
        return True

    def filter_cards(
        self,
        character: Optional[str] = None,
        place: Optional[str] = None,
        tag: Optional[str] = None,
        act: Optional[str] = None,
        completed: Optional[bool] = None,
        location: Optional[str] = None,
        plotline: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[SceneCard]:
        """Filters scene cards across the matrix using case-insensitive multi-facet matching."""
        res: List[SceneCard] = []
        for key, card in self.cards.items():
            line_id = key.split("::", 1)[0] if "::" in key else None
            if self.card_matches_filter(
                card,
                line_id=line_id,
                character=character,
                place=place,
                location=location,
                tag=tag,
                act=act,
                completed=completed,
                plotline=plotline,
                search=search,
            ):
                res.append(card)
        return res

    def apply_template(self, template_name: str) -> "PlotTimelineData":
        """
        Replaces this timeline's plotlines, beat columns, and scene cards with one of
        the built-in structural templates in PLOTTR_TEMPLATES (or a blank 5-chapter grid).
        Returns self for fluent chaining.
        """
        self.plotlines = []
        self.columns = []
        self.cards = {}

        canonical = resolve_template_name(template_name)
        if canonical and canonical in PLOTTR_TEMPLATES:
            spec = PLOTTR_TEMPLATES[canonical]
            created_lines: List[Plotline] = []
            for p_title, p_color in spec["plotlines"]:
                created_lines.append(self.add_plotline(p_title, p_color))
            primary_line = created_lines[0]
            for beat_title, beat_desc, beat_act in spec["beats"]:
                col = self.add_column(beat_title)
                self.set_card(
                    primary_line.id,
                    col.id,
                    SceneCard(
                        title=beat_title,
                        description=beat_desc,
                        color=primary_line.color,
                        act=beat_act,
                        tags=[beat_act],
                    ),
                )
        else:
            p_main = self.add_plotline("Main Plot", DEFAULT_PLOTLINE_COLOR)
            for i in range(1, 6):
                col = self.add_column(f"Chapter {i}")
                self.set_card(
                    p_main.id,
                    col.id,
                    SceneCard(title=f"Chapter {i} Event", description="", color=DEFAULT_CARD_COLOR),
                )

        return self

    def export_outline_markdown(self) -> str:
        """Exports full timeline matrix into a comprehensive manuscript plot outline."""
        lines = ["# Narrative Timeline & Plot Outline\n"]
        plotline_map = {p.id: p for p in self.plotlines}

        for col in sorted(self.columns, key=lambda c: c.position):
            lines.append(f"## {col.title}")
            col_has_cards = False
            for p_id, p in plotline_map.items():
                card = self.get_card(p_id, col.id)
                if card:
                    col_has_cards = True
                    status_badge = "✓" if card.completed else "○"
                    lines.append(f"### {status_badge} [{p.title}] {card.title} ({card.act})")
                    if card.description:
                        lines.append(f"{card.description}\n")
                    meta_tags = []
                    if card.characters:
                        meta_tags.append(f"**POV/Characters**: {', '.join(card.characters)}")
                    if card.places:
                        meta_tags.append(f"**Location**: {', '.join(card.places)}")
                    if card.tags:
                        meta_tags.append(f"**Tags**: {', '.join(card.tags)}")
                    if meta_tags:
                        lines.append(" - " + " | ".join(meta_tags))
                    lines.append("")
            if not col_has_cards:
                lines.append("*No scene cards plotted for this beat.*\n")

        return "\n".join(lines)

    def export_timeline_svg(self, title: str = "Plottr Narrative Timeline", dark: bool = False) -> str:
        """Generates a crisp, standalone vector SVG swimlane diagram of the timeline matrix."""
        # Order beats by explicit `.position` rather than insertion order; escape all text/colors against SVG injection
        cols = sorted(self.columns, key=lambda c: c.position)
        lines = list(self.plotlines)

        left_w = 190
        col_w = 210
        header_h = 68
        row_h = 116
        pad = 24
        width = max(640, left_w + max(1, len(cols)) * col_w + pad * 2)
        height = max(240, header_h + max(1, len(lines)) * row_h + pad * 2)

        bg = "#0f172a" if dark else "#f8fafc"
        panel = "#1e293b" if dark else "#ffffff"
        grid = "#334155" if dark else "#cbd5e1"
        text_fg = "#f8fafc" if dark else "#0f172a"
        muted_fg = "#94a3b8" if dark else "#64748b"

        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            f'  <rect x="0" y="0" width="{width}" height="{height}" fill="{bg}"/>',
            f'  <text x="{pad}" y="30" font-family="Segoe UI, Arial, sans-serif" font-size="18" font-weight="700" fill="{text_fg}">{html.escape(title)}</text>',
            f'  <text x="{pad}" y="48" font-family="Segoe UI, Arial, sans-serif" font-size="11" fill="{muted_fg}">{len(lines)} plotline(s) · {len(cols)} beat(s) · {len(self.cards)} scene card(s)</text>',
        ]

        # Column headers and vertical beat guides
        for c_idx, col in enumerate(cols):
            cx = left_w + pad + c_idx * col_w
            label = col.title if len(col.title) <= 24 else col.title[:22] + "…"
            parts.append(
                f'  <line x1="{cx}" y1="{header_h}" x2="{cx}" y2="{height - pad}" stroke="{grid}" stroke-dasharray="3,4" stroke-width="1"/>'
            )
            parts.append(
                f'  <rect x="{cx + 6}" y="{header_h - 14}" width="{col_w - 12}" height="24" rx="6" fill="{panel}" stroke="{grid}"/>'
            )
            parts.append(
                f'  <text x="{cx + col_w // 2}" y="{header_h + 2}" text-anchor="middle" font-family="Segoe UI, Arial, sans-serif" font-size="11" font-weight="600" fill="{text_fg}">{html.escape(label)}</text>'
            )

        # Plotline swimlanes & scene cards
        for r_idx, line in enumerate(lines):
            ry = header_h + 22 + r_idx * row_h
            cy_mid = ry + row_h // 2 - 8
            p_color = line.color or DEFAULT_PLOTLINE_COLOR

            # Swimlane rail
            parts.append(
                f'  <line x1="{left_w + pad}" y1="{cy_mid}" x2="{width - pad}" y2="{cy_mid}" stroke="{html.escape(p_color)}" stroke-width="3" stroke-opacity="0.45"/>'
            )
            # Plotline label pill
            parts.append(
                f'  <rect x="{pad}" y="{ry + 18}" width="{left_w - 16}" height="52" rx="8" fill="{panel}" stroke="{html.escape(p_color)}" stroke-width="2"/>'
            )
            p_label = line.title if len(line.title) <= 20 else line.title[:18] + "…"
            parts.append(
                f'  <circle cx="{pad + 14}" cy="{ry + 44}" r="5" fill="{html.escape(p_color)}"/>'
            )
            parts.append(
                f'  <text x="{pad + 26}" y="{ry + 48}" font-family="Segoe UI, Arial, sans-serif" font-size="12" font-weight="700" fill="{text_fg}">{html.escape(p_label)}</text>'
            )

            for c_idx, col in enumerate(cols):
                card = self.get_card(line.id, col.id)
                if not card:
                    continue
                cx = left_w + pad + c_idx * col_w + 10
                card_w = col_w - 20
                card_h = row_h - 28
                c_accent = card.color or p_color
                c_title = card.title if len(card.title) <= 22 else card.title[:20] + "…"
                c_desc = card.description.replace("\n", " ").strip()
                c_desc = c_desc if len(c_desc) <= 28 else c_desc[:26] + "…"
                meta_bits = []
                if card.characters:
                    meta_bits.append(", ".join(card.characters[:2]))
                if card.tags:
                    meta_bits.append("#" + " #".join(card.tags[:2]))
                meta_txt = " · ".join(meta_bits)
                if len(meta_txt) > 28:
                    meta_txt = meta_txt[:26] + "…"

                parts.append(
                    f'  <rect x="{cx}" y="{ry + 6}" width="{card_w}" height="{card_h}" rx="8" fill="{panel}" stroke="{html.escape(c_accent)}" stroke-width="2"/>'
                )
                parts.append(
                    f'  <rect x="{cx}" y="{ry + 6}" width="{card_w}" height="6" rx="3" fill="{html.escape(c_accent)}"/>'
                )
                parts.append(
                    f'  <text x="{cx + 10}" y="{ry + 28}" font-family="Segoe UI, Arial, sans-serif" font-size="11.5" font-weight="700" fill="{text_fg}">{html.escape(c_title)}</text>'
                )
                if c_desc:
                    parts.append(
                        f'  <text x="{cx + 10}" y="{ry + 46}" font-family="Segoe UI, Arial, sans-serif" font-size="10" fill="{muted_fg}">{html.escape(c_desc)}</text>'
                    )
                if meta_txt:
                    parts.append(
                        f'  <text x="{cx + 10}" y="{ry + 68}" font-family="Segoe UI, Arial, sans-serif" font-size="9.5" fill="{html.escape(c_accent)}">{html.escape(meta_txt)}</text>'
                    )

        parts.append("</svg>")
        return "\n".join(parts)

    def export_timeline_html(
        self,
        title: str = "Plottr Narrative Timeline",
        dark: bool = False,
        include_svg: bool = True,
    ) -> str:
        """Exports the timeline matrix as a standalone, offline HTML5 + embedded SVG document."""
        bg = "#0f172a" if dark else "#f8fafc"
        card_bg = "#1e293b" if dark else "#ffffff"
        border = "#334155" if dark else "#e2e8f0"
        fg = "#f8fafc" if dark else "#0f172a"
        muted = "#94a3b8" if dark else "#475569"

        svg_block = self.export_timeline_svg(title=title, dark=dark) if include_svg else ""

        cards_html: List[str] = []
        for col in sorted(self.columns, key=lambda c: c.position):
            beat_cards: List[str] = []
            for line in self.plotlines:
                card = self.get_card(line.id, col.id)
                if not card:
                    continue
                accent = html.escape(card.color or line.color or DEFAULT_CARD_COLOR)
                badges = []
                for ch in card.characters:
                    badges.append(f'<span class="badge char">{html.escape(ch)}</span>')
                for loc in card.places:
                    badges.append(f'<span class="badge loc">{html.escape(loc)}</span>')
                for tag in card.tags:
                    badges.append(f'<span class="badge tag">#{html.escape(tag)}</span>')
                beat_cards.append(
                    f'<article class="scene-card" style="border-top: 4px solid {accent};">'
                    f'<div class="card-kicker">{html.escape(line.title)} · {html.escape(card.act)}</div>'
                    f'<h3>{html.escape(card.title)}</h3>'
                    f'<p>{html.escape(card.description)}</p>'
                    f'<div class="badges">{"".join(badges)}</div>'
                    f'</article>'
                )
            if beat_cards:
                cards_html.append(
                    f'<section class="beat-section"><h2>{html.escape(col.title)}</h2>'
                    f'<div class="card-grid">{"".join(beat_cards)}</div></section>'
                )

        return (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            f"<title>{html.escape(title)}</title>\n"
            "<style>\n"
            f"body {{ background:{bg}; color:{fg}; font-family: 'Segoe UI', system-ui, sans-serif; margin: 0; padding: 24px; }}\n"
            f".svg-wrap {{ overflow-x: auto; border: 1px solid {border}; border-radius: 10px; background: {card_bg}; padding: 12px; margin-bottom: 24px; }}\n"
            f".beat-section {{ margin-bottom: 24px; }}\n"
            f".beat-section h2 {{ font-size: 16px; border-bottom: 1px solid {border}; padding-bottom: 6px; }}\n"
            ".card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px; }\n"
            f".scene-card {{ background: {card_bg}; border: 1px solid {border}; border-radius: 8px; padding: 12px; }}\n"
            f".card-kicker {{ font-size: 11px; color: {muted}; text-transform: uppercase; letter-spacing: 0.04em; }}\n"
            ".scene-card h3 { margin: 6px 0; font-size: 15px; }\n"
            f".scene-card p {{ margin: 0 0 8px 0; font-size: 13px; color: {muted}; line-height: 1.45; }}\n"
            ".badges { display: flex; flex-wrap: wrap; gap: 5px; }\n"
            f".badge {{ font-size: 11px; padding: 2px 7px; border-radius: 999px; border: 1px solid {border}; }}\n"
            "</style>\n</head>\n<body>\n"
            f"<h1>{html.escape(title)}</h1>\n"
            + (f'<div class="svg-wrap">\n{svg_block}\n</div>\n' if svg_block else "")
            + "\n".join(cards_html)
            + "\n</body>\n</html>\n"
        )

    def export_html_file(self, filepath: str, title: str = "Plottr Narrative Timeline", dark: bool = False) -> str:
        """Atomically writes the standalone HTML/SVG timeline to disk."""
        atomic_write(filepath, self.export_timeline_html(title=title, dark=dark, include_svg=True))
        return filepath

    def export_markdown_file(self, filepath: str) -> str:
        """Atomically writes the Markdown outline to disk."""
        atomic_write(filepath, self.export_outline_markdown())
        return filepath

    def sync_to_binder(self, project) -> int:
        """Generates or updates binder text documents corresponding to timeline scene cards."""
        synced = 0
        plot_folder = None
        for i_id, item in project.items.items():
            if item.title == "Manuscript" and item.type == "folder":
                plot_folder = item
                break
        if not plot_folder:
            plot_folder = project.add_item("Plotted Manuscript", item_type="folder")

        for col in sorted(self.columns, key=lambda c: c.position):
            ch_folder = project.add_item(col.title, item_type="folder", parent_id=plot_folder.id)
            for p in self.plotlines:
                card = self.get_card(p.id, col.id)
                if card:
                    doc = project.add_item(
                        title=f"{card.title} ({p.title})",
                        item_type="text",
                        parent_id=ch_folder.id,
                        synopsis=card.description,
                        target_words=card.word_count_estimate,
                    )
                    card.binder_item_id = doc.id
                    doc_content = (
                        f"# {card.title}\n\n"
                        f"> **Beat**: {col.title} | **Plotline**: {p.title} | **Act**: {card.act}\n\n"
                        f"{card.description}\n\n"
                    )
                    project.save_text(doc.id, doc_content)
                    synced += 1

        # Force-save so newly created chapter hierarchy and card-to-binder links persist immediately
        project.save(force=True)
        return synced

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plotlines": [p.to_dict() for p in self.plotlines],
            "columns": [c.to_dict() for c in self.columns],
            "cards": {k: v.to_dict() for k, v in self.cards.items()},
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlotTimelineData":
        inst = cls()
        inst.plotlines = [Plotline.from_dict(p) for p in data.get("plotlines", [])]
        inst.columns = [StoryBeatColumn.from_dict(c) for c in data.get("columns", [])]
        inst.cards = {k: SceneCard.from_dict(v) for k, v in data.get("cards", {}).items()}
        return inst

    def save_to_file(self, filepath: str) -> None:
        """Atomically persists timeline data to JSON on disk."""
        atomic_write(filepath, json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load_from_file(cls, filepath: str) -> "PlotTimelineData":
        """Loads timeline data from a JSON file on disk."""
        with open(filepath, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    @classmethod
    def create_template(cls, template_name: str = "save_the_cat") -> "PlotTimelineData":
        inst = cls()
        inst.apply_template(template_name)
        return inst


class SeriesBible:
    """
    Series / Multi-Manuscript Bible sharing characters, places/locations, tags,
    per-book timelines, and an overarching series timeline across multiple projects.
    """

    SCHEMA_VERSION = "1.0"

    def __init__(
        self,
        series_title: str = "Untitled Series",
        description: str = "",
        characters: Optional[List[Dict[str, Any]]] = None,
        places: Optional[List[Dict[str, Any]]] = None,
        locations: Optional[List[Dict[str, Any]]] = None,
        tags: Optional[List[Dict[str, Any]]] = None,
        books: Optional[List[Dict[str, Any]]] = None,
        series_timeline: Optional[PlotTimelineData] = None,
    ):
        self.series_title = series_title
        self.description = description
        self.characters: List[Dict[str, Any]] = list(characters or [])
        merged_places = list(places or [])
        if locations:
            seen_loc = {str(p.get("name", "")).strip().lower() for p in merged_places}
            for loc in locations:
                name_key = str(loc.get("name", "")).strip().lower()
                if name_key and name_key not in seen_loc:
                    merged_places.append(dict(loc))
                    seen_loc.add(name_key)
        self.places: List[Dict[str, Any]] = merged_places
        self.tags: List[Dict[str, Any]] = list(tags or [])
        self.books: List[Dict[str, Any]] = list(books or [])
        self.series_timeline: PlotTimelineData = series_timeline or PlotTimelineData()

    @property
    def locations(self) -> List[Dict[str, Any]]:
        return self.places

    @locations.setter
    def locations(self, value: Optional[List[Dict[str, Any]]]) -> None:
        self.places = list(value or [])

    def add_character(
        self,
        name: str,
        role: str = "",
        description: str = "",
        tags: Optional[List[str]] = None,
        color: str = DEFAULT_CARD_COLOR,
    ) -> Dict[str, Any]:
        clean = name.strip()
        # Case-insensitive upsert merges metadata and tags so harvesting across books never duplicates entities
        for existing in self.characters:
            if existing.get("name", "").strip().lower() == clean.lower():
                if role:
                    existing["role"] = role
                if description:
                    existing["description"] = description
                if tags:
                    existing["tags"] = _dedupe_str_list(existing.get("tags", []) + list(tags))
                return existing
        entry = {
            "id": str(uuid.uuid4()),
            "name": clean,
            "role": role,
            "description": description,
            "tags": _dedupe_str_list(tags),
            "color": color or DEFAULT_CARD_COLOR,
        }
        self.characters.append(entry)
        return entry

    def add_place(
        self,
        name: str,
        description: str = "",
        tags: Optional[List[str]] = None,
        color: str = "#059669",
    ) -> Dict[str, Any]:
        clean = name.strip()
        for existing in self.places:
            if existing.get("name", "").strip().lower() == clean.lower():
                if description:
                    existing["description"] = description
                if tags:
                    existing["tags"] = _dedupe_str_list(existing.get("tags", []) + list(tags))
                return existing
        entry = {
            "id": str(uuid.uuid4()),
            "name": clean,
            "description": description,
            "tags": _dedupe_str_list(tags),
            "color": color or "#059669",
        }
        self.places.append(entry)
        return entry

    add_location = add_place

    def add_tag(
        self,
        name: str,
        color: str = "#6366f1",
        category: str = "general",
    ) -> Dict[str, Any]:
        clean = name.strip()
        for existing in self.tags:
            if existing.get("name", "").strip().lower() == clean.lower():
                if color:
                    existing["color"] = color
                if category:
                    existing["category"] = category
                return existing
        entry = {
            "name": clean,
            "color": color or "#6366f1",
            "category": category or "general",
        }
        self.tags.append(entry)
        return entry

    def add_book(
        self,
        title: str,
        timeline: Optional[PlotTimelineData] = None,
        order: Optional[int] = None,
        book_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tl = timeline or PlotTimelineData()
        entry = {
            "book_id": book_id or str(uuid.uuid4()),
            "title": title.strip() or f"Book {len(self.books) + 1}",
            "order": int(order) if order is not None else len(self.books) + 1,
            "timeline": tl.to_dict(),
        }
        self.books.append(entry)
        self.import_entities_from_timeline(tl)
        return entry

    def import_entities_from_timeline(self, timeline: PlotTimelineData) -> None:
        """Harvests unique characters, places/locations, and tags from a PlotTimelineData into the SeriesBible."""
        for ch in timeline.all_characters():
            self.add_character(ch)
        for loc in timeline.all_locations():
            self.add_place(loc)
        for tag in timeline.all_tags():
            self.add_tag(tag)

    def get_book_timeline(self, book_title_or_id: str) -> Optional[PlotTimelineData]:
        q = book_title_or_id.strip().lower()
        for b in self.books:
            if b.get("book_id", "").lower() == q or b.get("title", "").strip().lower() == q:
                return PlotTimelineData.from_dict(b.get("timeline", {}))
        return None

    def to_dict(self) -> Dict[str, Any]:
        # Emit both `places` and `locations` for round-trip compatibility across older/newer schemas
        return {
            "schema_version": self.SCHEMA_VERSION,
            "series_title": self.series_title,
            "description": self.description,
            "characters": list(self.characters),
            "places": list(self.places),
            "locations": list(self.places),
            "tags": list(self.tags),
            "books": list(self.books),
            "series_timeline": self.series_timeline.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SeriesBible":
        tl_raw = data.get("series_timeline") or {}
        st = PlotTimelineData.from_dict(tl_raw) if isinstance(tl_raw, dict) else PlotTimelineData()
        return cls(
            series_title=data.get("series_title", "Untitled Series"),
            description=data.get("description", ""),
            characters=data.get("characters", []),
            places=data.get("places", []),
            locations=data.get("locations", []),
            tags=data.get("tags", []),
            books=data.get("books", []),
            series_timeline=st,
        )

    def export_json(self, filepath: Optional[str] = None) -> str:
        """Serializes SeriesBible to JSON (and atomically writes to disk when filepath is given)."""
        payload = json.dumps(self.to_dict(), indent=2)
        if filepath:
            atomic_write(filepath, payload)
        return payload

    def save_to_file(self, filepath: str) -> str:
        self.export_json(filepath)
        return filepath

    @classmethod
    def import_json(cls, source: str) -> "SeriesBible":
        """Loads a SeriesBible from either a JSON filepath on disk or a raw JSON string."""
        # Guard against passing a raw JSON payload to os.path.isfile() (which raises OSError on long strings)
        if source and not source.lstrip().startswith("{") and os.path.isfile(source):
            with open(source, "r", encoding="utf-8") as fh:
                return cls.from_dict(json.load(fh))
        return cls.from_dict(json.loads(source))

    @classmethod
    def load_from_file(cls, filepath: str) -> "SeriesBible":
        with open(filepath, "r", encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))
