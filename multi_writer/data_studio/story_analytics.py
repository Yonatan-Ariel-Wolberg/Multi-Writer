"""
Multi-Writer — Story Analytics & Dramatic Pacing Extractor
======================================================================
Module:       multi_writer.data_studio.story_analytics
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (typing); internal dataset (TabularDataset), core.project (MultiWriterProject, BinderItem)

Purpose:
    Extracts structured fiction-writing telemetry (sequential scene pacing arcs,
    tension ratings, word counts, and POV character distributions) from a
    MultiWriterProject binder into TabularDataset instances consumable by the
    Data Studio plotter and statistical engines.

Key Invariants & Design Notes:
    - Strictly excludes Trash and Research folders (matched both by item.type
      == "trash" and case-insensitive ancestor folder titles) with cycle-safe
      parent/child traversal guards so deleted or background notes never skew
      manuscript pacing or POV percentages.
    - Respects the is_unused scene flag by default (opt-in via include_unused)
      and normalizes missing/blank POV fields to "Unassigned" for clean
      categorical grouping.
    - Zero eval()/exec() and zero direct PyQt6 UI imports.
"""

from typing import Dict, List, Any, Optional
from .dataset import TabularDataset
from ..core.project import MultiWriterProject, BinderItem


class StoryAnalyticsExtractor:
    """
    Extracts fiction analytics from MultiWriterProject Binder items into TabularDataset objects.
    Enables automatic generation of Dramatic Pacing Arcs and POV Balance Charts in Tableau Plotter.
    """

    # Case-insensitive folder names excluded from manuscript pacing/POV metrics
    _EXCLUDED_FOLDERS = frozenset({"trash", "research"})
    # Canonical root folder names prioritized when locating the primary manuscript tree
    _MANUSCRIPT_FOLDERS = frozenset({"manuscript", "draft", "novel", "paper draft"})

    @classmethod
    def _is_in_excluded_folder(cls, project: MultiWriterProject, item: BinderItem) -> bool:
        """Returns True if item or any of its ancestors is a Trash or Research container."""
        # Track visited IDs to guard against malformed cyclic parent_id chains in binder data
        visited = set()
        curr: Optional[BinderItem] = item
        while curr is not None and curr.id not in visited:
            visited.add(curr.id)
            if curr.type == "trash":
                return True
            if curr.type == "folder" and (curr.title or "").strip().lower() in cls._EXCLUDED_FOLDERS:
                return True
            parent_id = getattr(curr, "parent_id", None)
            curr = project.items.get(parent_id) if parent_id else None
        return False

    @staticmethod
    def _safe_pov(item: BinderItem) -> str:
        # Collapse None and whitespace-only POV tags to a single category so plots do not split blanks
        raw_pov = getattr(item, "pov_character", None)
        if raw_pov is None:
            return "Unassigned"
        cleaned = str(raw_pov).strip()
        return cleaned or "Unassigned"

    @classmethod
    def _collect_manuscript_scenes(
        cls, project: MultiWriterProject, include_unused: bool = False
    ) -> List[tuple]:
        """Collects ordered (chapter_name, BinderItem) pairs, excluding Trash and Research."""
        collected: List[tuple] = []

        manuscript_roots = [
            item for item in project.items.values()
            if item.type == "folder" and (item.title or "").strip().lower() in cls._MANUSCRIPT_FOLDERS
        ]

        # Track visited IDs across DFS so duplicated binder references cannot loop or double-count scenes
        visited_ids = set()

        def walk_container(container: BinderItem, chapter_name: str):
            for child_id in getattr(container, "children", []):
                if child_id not in project.items or child_id in visited_ids:
                    continue
                child = project.items[child_id]
                visited_ids.add(child_id)
                # Double-check ancestor exclusion during descent in case a Trash/Research folder sits inside Draft
                if cls._is_in_excluded_folder(project, child):
                    continue
                if child.type == "folder":
                    next_name = f"{chapter_name} / {child.title}" if chapter_name else child.title
                    walk_container(child, next_name)
                elif child.type == "text":
                    if not include_unused and getattr(child, "is_unused", False):
                        continue
                    collected.append((chapter_name or "General", child))

        # Tier 1: walk the primary Manuscript/Draft root to preserve author chapter ordering
        if manuscript_roots:
            for child_id in getattr(manuscript_roots[0], "children", []):
                if child_id not in project.items or child_id in visited_ids:
                    continue
                child = project.items[child_id]
                visited_ids.add(child_id)
                if cls._is_in_excluded_folder(project, child):
                    continue
                if child.type == "folder":
                    walk_container(child, child.title)
                elif child.type == "text":
                    if not include_unused and getattr(child, "is_unused", False):
                        continue
                    collected.append((manuscript_roots[0].title, child))
        else:
            # Tier 2: fall back to non-excluded top-level folders when a project uses custom root titles
            root_folders = [
                item for item in project.items.values()
                if item.type == "folder"
                and not getattr(item, "parent_id", None)
                and not cls._is_in_excluded_folder(project, item)
            ]
            for folder in root_folders:
                walk_container(folder, folder.title)

        # Tier 3: flat fallback for minimal binders containing standalone text items outside folders
        if not collected:
            for item in project.items.values():
                if item.type == "text" and not cls._is_in_excluded_folder(project, item):
                    if not include_unused and getattr(item, "is_unused", False):
                        continue
                    collected.append(("General", item))

        return collected

    @classmethod
    def extract_scene_arc_dataset(cls, project: MultiWriterProject, include_unused: bool = False) -> TabularDataset:
        """
        Extracts sequential scene records across chapters to plot the dramatic pacing arc.
        Columns: Scene_Order, Chapter, Scene_Title, POV, Tension, Word_Count, Day, Duration_Min, Goal, Conflict, Outcome
        """
        columns = [
            "Scene_Order", "Chapter", "Scene_Title", "POV", "Tension",
            "Word_Count", "Day", "Duration_Min", "Goal", "Conflict", "Outcome", "Status"
        ]
        rows: List[List[Any]] = []

        scenes = cls._collect_manuscript_scenes(project, include_unused=include_unused)
        for scene_counter, (chapter_name, child) in enumerate(scenes, 1):
            pov = cls._safe_pov(child)
            words = project.get_word_count(child.id)
            tension = getattr(child, "tension_rating", 5)
            day = getattr(child, "in_universe_day", 1)
            duration = getattr(child, "duration_minutes", 0)

            rows.append([
                scene_counter,
                chapter_name,
                child.title,
                pov,
                tension,
                words,
                day,
                duration,
                getattr(child, "goal", ""),
                getattr(child, "conflict", ""),
                getattr(child, "outcome", ""),
                child.status
            ])

        return TabularDataset(
            name=f"{project.title} - Dramatic Pacing Arc",
            columns=columns,
            rows=rows
        )

    @classmethod
    def extract_pov_balance_dataset(cls, project: MultiWriterProject, include_unused: bool = False) -> TabularDataset:
        """
        Extracts aggregate metrics grouped by POV Character (excluding Trash and Research items).
        Columns: POV_Character, Scene_Count, Total_Words, Avg_Tension, Pct_Words
        """
        columns = ["POV_Character", "Scene_Count", "Total_Words", "Avg_Tension", "Pct_Words"]

        pov_scenes: Dict[str, int] = {}
        pov_words: Dict[str, int] = {}
        pov_tensions: Dict[str, List[int]] = {}

        total_all_words = 0

        scenes = cls._collect_manuscript_scenes(project, include_unused=include_unused)
        for _, item in scenes:
            pov = cls._safe_pov(item)
            words = project.get_word_count(item.id)
            tension = getattr(item, "tension_rating", 5)

            pov_scenes[pov] = pov_scenes.get(pov, 0) + 1
            pov_words[pov] = pov_words.get(pov, 0) + words
            pov_tensions.setdefault(pov, []).append(tension)
            total_all_words += words

        rows: List[List[Any]] = []
        # Deterministic alphabetical POV ordering keeps chart legends stable across exports
        for pov in sorted(pov_scenes.keys()):
            sc_count = pov_scenes[pov]
            words = pov_words[pov]
            t_list = pov_tensions[pov]
            avg_t = round(sum(t_list) / len(t_list), 1) if t_list else 5.0
            # Guard zero-word drafts from division-by-zero when computing share of manuscript words
            pct = round((words / total_all_words * 100), 1) if total_all_words > 0 else 0.0

            rows.append([pov, sc_count, words, avg_t, pct])

        return TabularDataset(
            name=f"{project.title} - POV Distribution",
            columns=columns,
            rows=rows
        )
