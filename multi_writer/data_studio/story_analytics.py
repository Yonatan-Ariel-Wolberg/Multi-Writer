"""
Story Analytics Engine for Data Studio.
Extracts dramatic metrics, tension arcs, and Point-of-View distributions
from a MultiWriterProject binder into structured TabularDatasets for Tableau visual plotting.
"""

from typing import Dict, List, Any, Optional
from .dataset import TabularDataset
from ..core.project import MultiWriterProject, BinderItem


class StoryAnalyticsExtractor:
    """
    Extracts fiction analytics from MultiWriterProject Binder items into TabularDataset objects.
    Enables automatic generation of Dramatic Pacing Arcs and POV Balance Charts in Tableau Plotter.
    """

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

        # Find manuscript folders
        manuscript_roots = [
            item for item in project.items.values()
            if item.type == "folder" and item.title.lower() in ("manuscript", "draft", "novel", "paper draft")
        ]
        if manuscript_roots:
            ch_candidates = [project.items[cid] for cid in manuscript_roots[0].children if cid in project.items]
        else:
            ch_candidates = [
                item for item in project.items.values()
                if item.type == "folder" and not item.parent_id and item.type != "trash"
            ]

        scene_counter = 1

        def process_chapter(ch_item: BinderItem, chapter_name: str):
            nonlocal scene_counter
            for child_id in ch_item.children:
                if child_id not in project.items:
                    continue
                child = project.items[child_id]
                if child.type == "folder":
                    process_chapter(child, f"{chapter_name} / {child.title}")
                elif child.type == "text":
                    if not include_unused and getattr(child, "is_unused", False):
                        continue
                    pov = child.pov_character.strip() or "Unassigned"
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
                    scene_counter += 1

        for ch in ch_candidates:
            process_chapter(ch, ch.title)

        # If no scenes found via chapters, fallback to all text items
        if not rows:
            for item in project.items.values():
                if item.type == "text" and (include_unused or not getattr(item, "is_unused", False)):
                    rows.append([
                        scene_counter,
                        "General",
                        item.title,
                        item.pov_character or "Unassigned",
                        getattr(item, "tension_rating", 5),
                        project.get_word_count(item.id),
                        getattr(item, "in_universe_day", 1),
                        getattr(item, "duration_minutes", 0),
                        getattr(item, "goal", ""),
                        getattr(item, "conflict", ""),
                        getattr(item, "outcome", ""),
                        item.status
                    ])
                    scene_counter += 1

        return TabularDataset(
            name=f"{project.title} - Dramatic Pacing Arc",
            columns=columns,
            rows=rows
        )

    @classmethod
    def extract_pov_balance_dataset(cls, project: MultiWriterProject, include_unused: bool = False) -> TabularDataset:
        """
        Extracts aggregate metrics grouped by POV Character.
        Columns: POV_Character, Scene_Count, Total_Words, Avg_Tension, Pct_Words
        """
        columns = ["POV_Character", "Scene_Count", "Total_Words", "Avg_Tension", "Pct_Words"]

        pov_scenes: Dict[str, int] = {}
        pov_words: Dict[str, int] = {}
        pov_tensions: Dict[str, List[int]] = {}

        total_all_words = 0

        for item in project.items.values():
            if item.type == "text":
                if not include_unused and getattr(item, "is_unused", False):
                    continue
                pov = item.pov_character.strip() or "Unassigned"
                words = project.get_word_count(item.id)
                tension = getattr(item, "tension_rating", 5)

                pov_scenes[pov] = pov_scenes.get(pov, 0) + 1
                pov_words[pov] = pov_words.get(pov, 0) + words
                pov_tensions.setdefault(pov, []).append(tension)
                total_all_words += words

        rows: List[List[Any]] = []
        for pov in sorted(pov_scenes.keys()):
            sc_count = pov_scenes[pov]
            words = pov_words[pov]
            t_list = pov_tensions[pov]
            avg_t = round(sum(t_list) / len(t_list), 1) if t_list else 5.0
            pct = round((words / total_all_words * 100), 1) if total_all_words > 0 else 0.0

            rows.append([pov, sc_count, words, avg_t, pct])

        return TabularDataset(
            name=f"{project.title} - POV Distribution",
            columns=columns,
            rows=rows
        )
