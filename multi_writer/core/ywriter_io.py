"""
Multi-Writer — yWriter 7 & 8 Bidirectional XML I/O & Continuity Engine
======================================================================
Module:       multi_writer.core.ywriter_io
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (optional `defusedxml` for hardened XML parsing)

Purpose:
    Provides lossless bidirectional import/export between Multi-Writer projects
    and Simon Haynes' yWriter 7/8 XML format (`.yw7`/`.yw8`), a pure-Python
    brace-aware RTF-to-plain-text decoder, and a read-only dramatic continuity
    auditor tracking character POVs, locations, items, pacing, and chronometry.

Key Invariants & Design Notes:
    - XML parsing prefers `defusedxml` and otherwise explicitly rejects any
      `<!DOCTYPE` or `<!ENTITY` declarations to prevent XXE and Billion Laughs
      entity-expansion attacks.
    - Export and continuity reporting are strictly read-only on `project`,
      merging persisted `extended_metadata.json` with in-memory `custom_metadata`
      without mutating binder items, and writing `.yw7`/`.yw8` via `atomic_write`.
    - Handles VB6-style yWriter boolean flags (`-1` == True) and full RTF 1.9
      destination skipping, `cp1252` hex runs, and signed 16-bit `\\uN` escapes.
"""

import os
import re
import time
import xml.etree.ElementTree as _stdlib_ET
from typing import Dict, List, Optional, Tuple, Any

try:
    import defusedxml.ElementTree as _safe_ET
except ImportError:
    _safe_ET = None

from .project import MultiWriterProject, BinderItem
from .recovery import atomic_write
from .security import SecurityError
from .chronology import (
    _clamp_rating,
    _read_extended_metadata_file,
    persist_project_metadata,
)


_ILLEGAL_XML_1_0_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _sanitize_xml_text(value: Any) -> str:
    """Strip characters forbidden by the XML 1.0 grammar so exported XML is always parseable."""
    if value is None:
        return ""
    return _ILLEGAL_XML_1_0_RE.sub("", str(value))


def _read_project_text_readonly(project: MultiWriterProject, item_id: str) -> str:
    """Read document text without mutating project._text_hash_cache."""
    try:
        return project.get_text(item_id, update_cache=False)
    except TypeError:
        return project.get_text(item_id)


def _safe_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(round(float(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _parse_hhmm(time_str: str) -> Tuple[Optional[int], Optional[int]]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", (time_str or "").strip())
    if not m:
        return (None, None)
    hr, mn = int(m.group(1)), int(m.group(2))
    if 0 <= hr <= 23 and 0 <= mn <= 59:
        return (hr, mn)
    return (None, None)


_YW_STATUS_TO_MW = {
    "1": "To Do",
    "2": "First Draft",
    "3": "Revised",
    "4": "Revised",
    "5": "Final",
}

_MW_STATUS_TO_YW = {
    "to do": "1",
    "outline": "1",
    "in progress": "2",
    "first draft": "2",
    "draft": "2",
    "revised": "3",
    "final": "5",
}


class YWriterIO:
    """
    Bidirectional reader and writer for yWriter 7 & 8 project files (.yw7 / .yw8).
    Pure offline implementation using defusedxml (when available) or hardened ElementTree.
    """

    @staticmethod
    def _parse_xml_safe(xml_source: str) -> _stdlib_ET.Element:
        """Safely parses XML from a file path or raw XML string while blocking XML entity expansion."""
        if os.path.isfile(xml_source):
            with open(xml_source, "r", encoding="utf-8", errors="replace") as f:
                raw_xml = f.read()
        else:
            raw_xml = xml_source

        if _safe_ET is not None:
            return _safe_ET.fromstring(raw_xml)

        # Harden stdlib ET against Billion Laughs / DTD entity injection when defusedxml is absent
        if re.search(r'<!\s*(?:ENTITY|DOCTYPE)\b', raw_xml, re.IGNORECASE):
            raise SecurityError("XML DOCTYPE/ENTITY declarations are rejected for security.")
        return _stdlib_ET.fromstring(raw_xml)

    @classmethod
    def import_from_xml(
        cls,
        xml_source: str,
        target_project_dir: str,
        overwrite: bool = False,
    ) -> MultiWriterProject:
        """
        Imports a yWriter 7/8 XML file (or raw XML string) into a newly initialized MultiWriterProject.
        Refuses to overwrite an existing Multi-Writer project (`project.json` or `.multiwriter.lock`)
        unless `overwrite=True`, and guarantees a Trash folder is created in the imported project.
        """
        abs_target = os.path.abspath(target_project_dir)
        meta_path = os.path.join(abs_target, "project.json")
        lock_path = os.path.join(abs_target, ".multiwriter.lock")
        if not overwrite and (os.path.lexists(meta_path) or os.path.lexists(lock_path)):
            raise FileExistsError(
                f"Refusing to overwrite existing Multi-Writer project in '{abs_target}'. "
                "Choose an empty target directory or pass overwrite=True."
            )

        root = cls._parse_xml_safe(xml_source)

        os.makedirs(abs_target, exist_ok=True)
        project = MultiWriterProject(abs_target)
        project.initialize_new(
            title="Imported yWriter Project",
            template="empty",
            force_overwrite=overwrite,
        )

        # 1. Project Metadata
        proj_elem = root.find("PROJECT")
        if proj_elem is not None:
            title_node = proj_elem.find("Title")
            if title_node is not None and title_node.text:
                project.title = title_node.text.strip()
            author_node = proj_elem.find("AuthorName")
            if author_node is not None and author_node.text:
                project.author = author_node.text.strip()
            word_target = proj_elem.findtext("WordTarget", "")
            if word_target and word_target.strip().isdigit():
                project.target_word_count = int(word_target.strip())

        # 1b. Project Notes (<PROJECTNOTES>) & Project Variables (<PROJECTVARS>)
        project_notes: List[Dict[str, str]] = []
        pnotes_elem = root.find("PROJECTNOTES")
        if pnotes_elem is not None:
            for idx_n, pn in enumerate(pnotes_elem.findall("PROJECTNOTE"), start=1):
                project_notes.append({
                    "id": (pn.findtext("ID") or str(idx_n)).strip(),
                    "title": (pn.findtext("Title") or f"Note {idx_n}").strip(),
                    "desc": pn.findtext("Desc") or "",
                })
        project.project_notes = project_notes

        project_vars: List[Dict[str, str]] = []
        pvars_elem = root.find("PROJECTVARS")
        if pvars_elem is not None:
            for idx_v, pv in enumerate(pvars_elem.findall("PROJECTVAR"), start=1):
                project_vars.append({
                    "id": (pv.findtext("ID") or str(idx_v)).strip(),
                    "title": (pv.findtext("Title") or f"Var {idx_v}").strip(),
                    "desc": pv.findtext("Desc") or "",
                    "tags": pv.findtext("Tags") or "",
                })
        project.project_vars = project_vars

        # 2. Extract Entities (Characters, Locations, Items)
        char_map: Dict[str, Dict[str, Any]] = {}
        chars_elem = root.find("CHARACTERS")
        if chars_elem is not None:
            for char_node in chars_elem.findall("CHARACTER"):
                cid = char_node.findtext("ID", "")
                c_name = char_node.findtext("Title", f"Character {cid}")
                c_desc = char_node.findtext("Desc", "") or ""
                c_bio = char_node.findtext("Bio", "") or ""
                # VB6-era yWriter stores boolean True as "-1" alongside "1"/"true" in newer variants
                is_major = char_node.findtext("MajorMarker", "0") in ("-1", "1", "true", "True")
                char_map[cid] = {
                    "name": c_name,
                    "desc": c_desc,
                    "bio": c_bio,
                    "is_major": is_major,
                }

        loc_map: Dict[str, Dict[str, str]] = {}
        locs_elem = root.find("LOCATIONS")
        if locs_elem is not None:
            for loc_node in locs_elem.findall("LOCATION"):
                lid = loc_node.findtext("ID", "")
                l_name = loc_node.findtext("Title", f"Location {lid}")
                l_desc = loc_node.findtext("Desc", "") or ""
                loc_map[lid] = {"name": l_name, "desc": l_desc}

        item_map: Dict[str, Dict[str, str]] = {}
        items_elem = root.find("ITEMS")
        if items_elem is not None:
            for item_node in items_elem.findall("ITEM"):
                it_id = item_node.findtext("ID", "")
                it_name = item_node.findtext("Title", f"Item {it_id}")
                it_desc = item_node.findtext("Desc", "") or ""
                item_map[it_id] = {"name": it_name, "desc": it_desc}

        # 3. Create Root Entity Folders in Binder
        chars_folder = project.add_item("Characters", item_type="folder")
        for cid, cdata in char_map.items():
            c_item = project.add_item(
                title=cdata["name"],
                item_type="character",
                parent_id=chars_folder.id,
                synopsis=cdata["desc"]
            )
            bio_text = f"# {cdata['name']}\n\n- **Role**: {'Major' if cdata.get('is_major') else 'Supporting'}\n\n"
            if cdata["desc"]:
                bio_text += f"### Synopsis\n{cdata['desc']}\n\n"
            if cdata["bio"]:
                bio_text += f"### Biography\n{cdata['bio']}\n"
            project.save_text(c_item.id, bio_text)

        locs_folder = project.add_item("Locations & World", item_type="folder")
        for lid, ldata in loc_map.items():
            l_item = project.add_item(
                title=ldata["name"],
                item_type="location",
                parent_id=locs_folder.id,
                synopsis=ldata["desc"]
            )
            project.save_text(l_item.id, f"# {ldata['name']}\n\n{ldata['desc']}\n")

        items_folder = project.add_item("Props & Items", item_type="folder")
        for it_id, itdata in item_map.items():
            it_item = project.add_item(
                title=itdata["name"],
                item_type="research",
                parent_id=items_folder.id,
                synopsis=itdata["desc"]
            )
            project.save_text(it_item.id, f"# {itdata['name']}\n\n{itdata['desc']}\n")

        # 4. Extract Scenes into Lookup Dictionary
        scene_lookup: Dict[str, Dict[str, Any]] = {}
        scenes_elem = root.find("SCENES")
        if scenes_elem is not None:
            for sc_node in scenes_elem.findall("SCENE"):
                sid = sc_node.findtext("ID", "")
                stitle = sc_node.findtext("Title", f"Scene {sid}")
                sdesc = sc_node.findtext("Desc", "") or ""
                content = sc_node.findtext("SceneContent", "") or ""

                if content.lstrip().startswith("{\\rtf"):
                    content = cls._clean_rtf_to_plain_text(content)

                goal = sc_node.findtext("Goal", "") or ""
                conflict = sc_node.findtext("Conflict", "") or ""
                outcome = sc_node.findtext("Outcome", "") or ""

                # Ratings (1-10): Relevance, Tension (fallback Rating1), Humor, Quality
                raw_tension = sc_node.findtext("Tension")
                if raw_tension is None or not raw_tension.strip():
                    raw_tension = sc_node.findtext("Rating1", "5")
                tension = _clamp_rating(raw_tension, default=5)
                relevance = _clamp_rating(sc_node.findtext("Relevance"), default=5)
                humor = _clamp_rating(sc_node.findtext("Humor"), default=5)
                quality = _clamp_rating(sc_node.findtext("Quality"), default=5)

                # Action vs. Reaction (<ReactionScene> and/or <FieldTitle1>)
                raw_reaction = (sc_node.findtext("ReactionScene") or "").strip().lower()
                raw_field1 = (sc_node.findtext("FieldTitle1") or "").strip()
                if raw_reaction in ("-1", "1", "true", "yes", "reaction"):
                    action_reaction = "Reaction"
                elif raw_field1.lower() in ("reaction", "2", "sequel"):
                    action_reaction = "Reaction"
                elif raw_field1.lower() in ("action", "1", "scene"):
                    action_reaction = "Action"
                elif raw_field1:
                    action_reaction = raw_field1
                else:
                    action_reaction = "Action"

                # Story-time & Chronometry (<Date>, <Hour>, <Minute>, <Day>, <Time>, <LastsDays/Hours/Minutes>)
                day = _safe_int(sc_node.findtext("Day"), 1)
                story_date = (sc_node.findtext("Date") or "").strip()
                time_str = (sc_node.findtext("Time") or "").strip()
                raw_hour = sc_node.findtext("Hour")
                raw_minute = sc_node.findtext("Minute")

                has_hour = raw_hour is not None and raw_hour.strip() != ""
                has_minute = raw_minute is not None and raw_minute.strip() != ""

                raw_lasts_days = sc_node.findtext("LastsDays")
                raw_lasts_hours = sc_node.findtext("LastsHours")
                raw_lasts_mins = sc_node.findtext("LastsMinutes")
                has_lasts = any(
                    v is not None and v.strip() != ""
                    for v in (raw_lasts_days, raw_lasts_hours, raw_lasts_mins)
                )

                lasts_days = max(0, _safe_int(raw_lasts_days, 0))
                lasts_hours = max(0, _safe_int(raw_lasts_hours, 0))
                lasts_minutes = max(0, _safe_int(raw_lasts_mins, 0))

                # Disambiguate clock-time <Hour>/<Minute> vs. legacy <Minute>-only duration vs. explicit <Lasts*>
                if has_hour:
                    story_hour: Optional[int] = max(0, min(23, _safe_int(raw_hour, 0)))
                    story_minute: Optional[int] = max(0, min(59, _safe_int(raw_minute, 0))) if has_minute else 0
                    if not time_str:
                        time_str = f"{story_hour:02d}:{story_minute:02d}"
                else:
                    story_hour, story_minute = _parse_hhmm(time_str)

                if has_lasts:
                    duration = lasts_days * 1440 + lasts_hours * 60 + lasts_minutes
                elif not has_hour and has_minute:
                    # Legacy fallback where <Minute> stores duration in minutes
                    duration = max(0, _safe_int(raw_minute, 0))
                    lasts_minutes = duration
                else:
                    duration = 0

                # Standard yWriter 7 uses <Unused>-1</Unused>; also support legacy <Type>3</Type>
                unused_raw = sc_node.findtext("Unused")
                if unused_raw is not None and unused_raw.strip() != "":
                    is_unused = unused_raw.strip().lower() in ("-1", "1", "true", "yes")
                else:
                    is_unused = (sc_node.findtext("Type", "0") == "3")

                status_raw = (sc_node.findtext("Status", "2") or "2").strip()
                mw_status = _YW_STATUS_TO_MW.get(status_raw, "First Draft")

                # Entity relations
                char_ids = [c.text for c in sc_node.findall("Characters/CharID") if c.text]
                loc_ids = [l.text for l in sc_node.findall("Locations/LocID") if l.text]
                it_ids = [it.text for it in sc_node.findall("Items/ItemID") if it.text]

                char_names = [char_map[cid]["name"] for cid in char_ids if cid in char_map]
                loc_names = [loc_map[lid]["name"] for lid in loc_ids if lid in loc_map]
                loc_name = loc_names[0] if loc_names else ""
                it_names = [item_map[iid]["name"] for iid in it_ids if iid in item_map]
                pov_char = char_names[0] if char_names else ""

                scene_lookup[sid] = {
                    "title": stitle,
                    "synopsis": sdesc,
                    "content": content,
                    "status": mw_status,
                    "goal": goal,
                    "conflict": conflict,
                    "outcome": outcome,
                    "tension": tension,
                    "relevance": relevance,
                    "humor": humor,
                    "quality": quality,
                    "action_reaction": action_reaction,
                    "day": day,
                    "story_date": story_date,
                    "story_hour": story_hour,
                    "story_minute": story_minute,
                    "time": time_str,
                    "duration": duration,
                    "lasts_days": lasts_days,
                    "lasts_hours": lasts_hours,
                    "lasts_minutes": lasts_minutes,
                    "is_unused": is_unused,
                    "pov_character": pov_char,
                    "characters": char_names,
                    "location": loc_name,
                    "locations": loc_names,
                    "items": it_names,
                }

        # 5. Extract Chapters and Organize Manuscript
        manuscript_folder = project.add_item("Manuscript", item_type="folder")
        referenced_scene_ids = set()

        def _attach_scene(parent_id: str, sc_info: Dict[str, Any]) -> None:
            scene_item = project.add_item(
                title=sc_info["title"],
                item_type="text",
                parent_id=parent_id,
                synopsis=sc_info["synopsis"],
                goal=sc_info["goal"],
                conflict=sc_info["conflict"],
                outcome=sc_info["outcome"],
                pov_character=sc_info["pov_character"],
                characters_present=sc_info["characters"],
                location=sc_info["location"],
                items=sc_info["items"],
                in_universe_day=sc_info["day"],
                in_universe_time=sc_info["time"],
                duration_minutes=sc_info["duration"],
                tension_rating=sc_info["tension"],
                is_unused=sc_info["is_unused"]
            )
            scene_item.status = sc_info["status"]
            scene_item.custom_metadata = {
                "locations": list(sc_info["locations"]),
                "story_date": sc_info["story_date"],
                "story_hour": sc_info["story_hour"],
                "story_minute": sc_info["story_minute"],
                "lasts_days": sc_info["lasts_days"],
                "lasts_hours": sc_info["lasts_hours"],
                "lasts_minutes": sc_info["lasts_minutes"],
                "action_reaction": sc_info["action_reaction"],
                "relevance_rating": sc_info["relevance"],
                "humor_rating": sc_info["humor"],
                "quality_rating": sc_info["quality"],
                "bookmarks": [],
                "summary_one_sentence": "",
                "summary_one_paragraph": "",
                "summary_one_page": "",
                "summary_full": "",
            }
            project.save_text(scene_item.id, sc_info["content"])

        chapters_elem = root.find("CHAPTERS")
        if chapters_elem is not None:
            for ch_node in chapters_elem.findall("CHAPTER"):
                ch_title = ch_node.findtext("Title", "Untitled Chapter")
                ch_desc = ch_node.findtext("Desc", "") or ""
                ch_unused_raw = ch_node.findtext("Unused", "0") or "0"
                ch_is_unused = ch_unused_raw.strip().lower() in ("-1", "1", "true", "yes")
                ch_item = project.add_item(
                    title=ch_title,
                    item_type="folder",
                    parent_id=manuscript_folder.id,
                    synopsis=ch_desc,
                    is_unused=ch_is_unused,
                )

                for sc_ref in ch_node.findall("Scenes/ScID"):
                    sc_id = sc_ref.text
                    if sc_id and sc_id in scene_lookup:
                        referenced_scene_ids.add(sc_id)
                        _attach_scene(ch_item.id, scene_lookup[sc_id])

        # Preserve any unreferenced <SCENE> entries so no prose is silently dropped on import
        unassigned_ids = [sid for sid in scene_lookup if sid not in referenced_scene_ids]
        if unassigned_ids:
            unassigned_folder = project.add_item(
                title="Unassigned Scenes",
                item_type="folder",
                parent_id=manuscript_folder.id,
                synopsis="Scenes present in yWriter XML not assigned to a chapter.",
            )
            for sid in unassigned_ids:
                _attach_scene(unassigned_folder.id, scene_lookup[sid])

        # Ensure every imported project has a Trash folder so non-permanent deletes move to Trash safely
        if project.get_trash_folder_id() is None:
            project.add_item("Trash", item_type="trash")

        project.save(force=True)
        persist_project_metadata(project)
        return project

    @staticmethod
    def _extract_character_bio_and_major(project: MultiWriterProject, char_item: BinderItem) -> Tuple[str, str, bool]:
        """Extracts (desc, bio, is_major) from a character binder item and its markdown dossier."""
        desc = char_item.synopsis or ""
        raw_text = _read_project_text_readonly(project, char_item.id)
        is_major = True

        m_role = re.search(r'(?:^|\n)\s*(?:-\s+)?\*\*Role\*\*:\s*([^\n]+)', raw_text, re.IGNORECASE)
        if m_role:
            role_val = m_role.group(1).strip().lower()
            if any(k in role_val for k in ("supporting", "minor", "secondary")):
                is_major = False

        bio = ""
        m_bio = re.search(r'###\s*Biography\s*\n(.*?)(?=\n###\s|\Z)', raw_text, re.DOTALL | re.IGNORECASE)
        if m_bio:
            bio = m_bio.group(1).strip()
        else:
            m_notes = re.search(r'##\s*Description & Notes\s*\n(.*?)(?=\n##\s|\Z)', raw_text, re.DOTALL | re.IGNORECASE)
            if m_notes:
                bio = m_notes.group(1).strip()
            else:
                # Strip title heading and keep remaining prose as bio
                cleaned = re.sub(r'^#\s+[^\n]+\n*', '', raw_text).strip()
                if cleaned and cleaned != desc:
                    bio = cleaned

        if not desc:
            m_syn = re.search(r'###\s*Synopsis\s*\n(.*?)(?=\n###\s|\Z)', raw_text, re.DOTALL | re.IGNORECASE)
            if m_syn:
                desc = m_syn.group(1).strip()

        return desc, bio, is_major

    @staticmethod
    def _extract_entity_desc(project: MultiWriterProject, item: BinderItem) -> str:
        if item.synopsis:
            return item.synopsis
        raw_text = _read_project_text_readonly(project, item.id)
        cleaned = re.sub(r'^#\s+[^\n]+\n*', '', raw_text).strip()
        return cleaned

    @classmethod
    def _collect_chapters_recursive(
        cls,
        project: MultiWriterProject,
    ) -> List[Tuple[str, str, bool, List[BinderItem]]]:
        """
        Recursively collects (chapter_title, chapter_desc, is_unused, [scene_items])
        from the project binder WITHOUT mutating `project`.
        Handles arbitrary Part -> Chapter -> Scene nesting and flat root manuscripts.
        """
        trash_id = project.get_trash_folder_id()
        chapters: List[Tuple[str, str, bool, List[BinderItem]]] = []

        def is_trashed(item_id: str) -> bool:
            return bool(trash_id and project.is_descendant(trash_id, item_id))

        def walk_folder(folder_item: BinderItem, prefix: str = "") -> None:
            if folder_item.type == "trash" or is_trashed(folder_item.id):
                return

            direct_scenes: List[BinderItem] = []
            child_folders: List[BinderItem] = []

            for cid in folder_item.children:
                if cid not in project.items or is_trashed(cid):
                    continue
                child = project.items[cid]
                if child.type == "folder":
                    child_folders.append(child)
                elif child.type in ("text", "document"):
                    direct_scenes.append(child)

            full_title = f"{prefix} - {folder_item.title}" if prefix else folder_item.title

            # If this folder has direct scenes OR has no sub-folders (leaf chapter), emit as a chapter
            if direct_scenes or not child_folders:
                if direct_scenes or not prefix:
                    chapters.append((full_title, folder_item.synopsis, bool(folder_item.is_unused), direct_scenes))

            # Recurse into all nested child folders (Part -> Chapter -> Subchapter -> Scene)
            for sub in child_folders:
                sub_prefix = full_title if (child_folders and prefix) else (folder_item.title if child_folders else "")
                # If folder_item itself is a Part container (has child folders), pass its title or recurse cleanly
                walk_folder(sub, prefix=sub_prefix if sub_prefix != folder_item.title or child_folders else "")

        # 1. Locate manuscript root folder (supports novel & academic roots)
        manuscript_roots = [
            project.items[rid]
            for rid in project.root_item_ids
            if rid in project.items
            and project.items[rid].type == "folder"
            and project.items[rid].title.strip().lower() in ("manuscript", "draft", "novel", "paper draft")
        ]
        if not manuscript_roots:
            manuscript_roots = [
                item for item in project.items.values()
                if item.type == "folder"
                and item.title.strip().lower() in ("manuscript", "draft", "novel", "paper draft")
                and not is_trashed(item.id)
            ]

        if manuscript_roots:
            root_folder = manuscript_roots[0]
            direct_root_scenes: List[BinderItem] = []
            for cid in root_folder.children:
                if cid not in project.items or is_trashed(cid):
                    continue
                child = project.items[cid]
                if child.type == "folder":
                    walk_folder(child, prefix="")
                elif child.type in ("text", "document"):
                    direct_root_scenes.append(child)
            if direct_root_scenes:
                chapters.insert(0, (root_folder.title, root_folder.synopsis, bool(root_folder.is_unused), direct_root_scenes))
        else:
            # No standard Manuscript folder: walk non-entity root folders and collect any loose root text items
            entity_folder_names = {"characters", "locations & world", "props & items", "research & notes", "trash"}
            loose_scenes: List[BinderItem] = []
            for rid in project.root_item_ids:
                if rid not in project.items or is_trashed(rid):
                    continue
                item = project.items[rid]
                if item.type == "folder":
                    if item.title.strip().lower() in entity_folder_names:
                        continue
                    walk_folder(item, prefix="")
                elif item.type in ("text", "document"):
                    loose_scenes.append(item)

            if loose_scenes:
                chapters.append(("Chapter 1", "", False, loose_scenes))

        return chapters

    @staticmethod
    def _merged_item_meta(item: BinderItem, disk_items_meta: Dict[str, Any]) -> Dict[str, Any]:
        """Read-only merge of persisted extended metadata and in-memory item.custom_metadata."""
        merged: Dict[str, Any] = {}
        disk_rec = disk_items_meta.get(item.id, {})
        if isinstance(disk_rec, dict):
            merged.update(disk_rec)
        in_mem = getattr(item, "custom_metadata", None)
        if isinstance(in_mem, dict):
            merged.update(in_mem)
        return merged

    @classmethod
    def export_to_xml(cls, project: MultiWriterProject, version: str = "yw7") -> str:
        """
        Exports a MultiWriterProject into standard yWriter 7/8 XML format without mutating `project`.
        """
        ext_data = _read_extended_metadata_file(project.root_dir)
        disk_proj_meta = ext_data.get("project", {})
        disk_items_meta = ext_data.get("items", {})

        # Real yWriter 7 uses YWRITER7 root (preserve yw8 if explicitly requested for compatibility)
        root_tag = "YWRITER7" if version.lower() == "yw7" else "YWRITER8"
        root = _stdlib_ET.Element(root_tag)

        # 1. <PROJECT>
        proj_elem = _stdlib_ET.SubElement(root, "PROJECT")
        _stdlib_ET.SubElement(proj_elem, "Title").text = project.title
        _stdlib_ET.SubElement(proj_elem, "AuthorName").text = project.author
        _stdlib_ET.SubElement(proj_elem, "Desc").text = f"Exported from Multi-Writer at {time.strftime('%Y-%m-%d %H:%M:%S')}"
        _stdlib_ET.SubElement(proj_elem, "WordTarget").text = str(project.target_word_count)

        trash_id = project.get_trash_folder_id()

        def is_trashed(item_id: str) -> bool:
            return bool(trash_id and project.is_descendant(trash_id, item_id))

        # 2. Gather Entities (Characters, Locations, Items) with full bios & descriptions
        char_records: Dict[str, Dict[str, Any]] = {}   # name -> {id, desc, bio, is_major}
        loc_records: Dict[str, Dict[str, Any]] = {}    # name -> {id, desc}
        item_records: Dict[str, Dict[str, Any]] = {}   # name -> {id, desc}

        # Identify Props & Items folder IDs so all child research items are preserved as <ITEM>
        props_folder_ids = {
            it.id for it in project.items.values()
            if it.type == "folder" and any(k in it.title.lower() for k in ("item", "prop"))
            and not is_trashed(it.id)
        }

        # First collect rich binder entity nodes (preserves bios/descriptions/major markers)
        for item in project.items.values():
            if is_trashed(item.id):
                continue
            if item.type == "character":
                if item.title not in char_records:
                    desc, bio, is_major = cls._extract_character_bio_and_major(project, item)
                    char_records[item.title] = {
                        "id": str(len(char_records) + 1),
                        "desc": desc,
                        "bio": bio,
                        "is_major": is_major,
                    }
            elif item.type == "location":
                if item.title not in loc_records:
                    loc_records[item.title] = {
                        "id": str(len(loc_records) + 1),
                        "desc": cls._extract_entity_desc(project, item),
                    }
            elif item.type == "research" and (
                item.parent_id in props_folder_ids or "item" in item.title.lower()
            ):
                if item.title not in item_records:
                    item_records[item.title] = {
                        "id": str(len(item_records) + 1),
                        "desc": cls._extract_entity_desc(project, item),
                    }

        # Also collect any entity names referenced on scenes (including multi-location extended metadata)
        for item in project.items.values():
            if is_trashed(item.id) or item.type not in ("text", "document"):
                continue
            imeta = cls._merged_item_meta(item, disk_items_meta)
            if item.pov_character and item.pov_character not in char_records:
                char_records[item.pov_character] = {
                    "id": str(len(char_records) + 1),
                    "desc": "",
                    "bio": "",
                    "is_major": True,
                }
            for cp in item.characters_present:
                if cp and cp not in char_records:
                    char_records[cp] = {
                        "id": str(len(char_records) + 1),
                        "desc": "",
                        "bio": "",
                        "is_major": False,
                    }
            scene_locs: List[str] = []
            if item.location:
                scene_locs.append(item.location)
            for extra_loc in imeta.get("locations", []) or []:
                if extra_loc and extra_loc not in scene_locs:
                    scene_locs.append(extra_loc)
            for loc_name in scene_locs:
                if loc_name not in loc_records:
                    loc_records[loc_name] = {
                        "id": str(len(loc_records) + 1),
                        "desc": "",
                    }
            for it_name in item.items:
                if it_name and it_name not in item_records:
                    item_records[it_name] = {
                        "id": str(len(item_records) + 1),
                        "desc": "",
                    }

        # Build <LOCATIONS>
        locs_elem = _stdlib_ET.SubElement(root, "LOCATIONS")
        for lname, lrec in loc_records.items():
            loc_node = _stdlib_ET.SubElement(locs_elem, "LOCATION")
            _stdlib_ET.SubElement(loc_node, "ID").text = lrec["id"]
            _stdlib_ET.SubElement(loc_node, "Title").text = lname
            if lrec["desc"]:
                _stdlib_ET.SubElement(loc_node, "Desc").text = lrec["desc"]

        # Build <CHARACTERS>
        chars_elem = _stdlib_ET.SubElement(root, "CHARACTERS")
        for cname, crec in char_records.items():
            char_node = _stdlib_ET.SubElement(chars_elem, "CHARACTER")
            _stdlib_ET.SubElement(char_node, "ID").text = crec["id"]
            _stdlib_ET.SubElement(char_node, "Title").text = cname
            if crec["desc"]:
                _stdlib_ET.SubElement(char_node, "Desc").text = crec["desc"]
            if crec["bio"]:
                _stdlib_ET.SubElement(char_node, "Bio").text = crec["bio"]
            _stdlib_ET.SubElement(char_node, "MajorMarker").text = "-1" if crec["is_major"] else "0"

        # Build <ITEMS>
        items_elem = _stdlib_ET.SubElement(root, "ITEMS")
        for iname, irec in item_records.items():
            item_node = _stdlib_ET.SubElement(items_elem, "ITEM")
            _stdlib_ET.SubElement(item_node, "ID").text = irec["id"]
            _stdlib_ET.SubElement(item_node, "Title").text = iname
            if irec["desc"]:
                _stdlib_ET.SubElement(item_node, "Desc").text = irec["desc"]

        # Build <PROJECTNOTES> and <PROJECTVARS>
        in_mem_notes = getattr(project, "project_notes", None)
        project_notes = in_mem_notes if in_mem_notes else disk_proj_meta.get("project_notes", [])
        pnotes_elem = _stdlib_ET.SubElement(root, "PROJECTNOTES")
        for idx_n, note in enumerate(project_notes or [], start=1):
            pn_node = _stdlib_ET.SubElement(pnotes_elem, "PROJECTNOTE")
            _stdlib_ET.SubElement(pn_node, "ID").text = str(note.get("id") or idx_n)
            _stdlib_ET.SubElement(pn_node, "Title").text = str(note.get("title") or f"Note {idx_n}")
            _stdlib_ET.SubElement(pn_node, "Desc").text = str(note.get("desc") or "")

        in_mem_vars = getattr(project, "project_vars", None)
        project_vars = in_mem_vars if in_mem_vars else disk_proj_meta.get("project_vars", [])
        pvars_elem = _stdlib_ET.SubElement(root, "PROJECTVARS")
        for idx_v, pvar in enumerate(project_vars or [], start=1):
            pv_node = _stdlib_ET.SubElement(pvars_elem, "PROJECTVAR")
            _stdlib_ET.SubElement(pv_node, "ID").text = str(pvar.get("id") or idx_v)
            _stdlib_ET.SubElement(pv_node, "Title").text = str(pvar.get("title") or f"Var {idx_v}")
            _stdlib_ET.SubElement(pv_node, "Desc").text = str(pvar.get("desc") or "")
            if pvar.get("tags"):
                _stdlib_ET.SubElement(pv_node, "Tags").text = str(pvar.get("tags"))

        _stdlib_ET.SubElement(root, "PROJECTATTR")
        _stdlib_ET.SubElement(root, "PROJECTEXP")

        # 3. Build Chapters and Scenes recursively (zero mutation of project!)
        chapters_elem = _stdlib_ET.SubElement(root, "CHAPTERS")
        scenes_elem = _stdlib_ET.SubElement(root, "SCENES")

        chapter_tuples = cls._collect_chapters_recursive(project)
        ch_counter = 1
        sc_counter = 1

        for ch_title, ch_desc, ch_unused, scene_items in chapter_tuples:
            ch_node = _stdlib_ET.SubElement(chapters_elem, "CHAPTER")
            _stdlib_ET.SubElement(ch_node, "ID").text = str(ch_counter)
            _stdlib_ET.SubElement(ch_node, "Title").text = ch_title
            _stdlib_ET.SubElement(ch_node, "Desc").text = ch_desc
            _stdlib_ET.SubElement(ch_node, "Type").text = "0"
            if ch_unused:
                _stdlib_ET.SubElement(ch_node, "Unused").text = "-1"
            sc_list_node = _stdlib_ET.SubElement(ch_node, "Scenes")

            for sc_item in scene_items:
                imeta = cls._merged_item_meta(sc_item, disk_items_meta)
                sc_ywid = str(sc_counter)
                _stdlib_ET.SubElement(sc_list_node, "ScID").text = sc_ywid

                sc_node = _stdlib_ET.SubElement(scenes_elem, "SCENE")
                _stdlib_ET.SubElement(sc_node, "ID").text = sc_ywid
                _stdlib_ET.SubElement(sc_node, "Title").text = sc_item.title
                _stdlib_ET.SubElement(sc_node, "Desc").text = sc_item.synopsis
                _stdlib_ET.SubElement(sc_node, "Type").text = "0"
                _stdlib_ET.SubElement(sc_node, "Unused").text = "-1" if sc_item.is_unused else "0"
                yw_status = _MW_STATUS_TO_YW.get((sc_item.status or "").strip().lower(), "2")
                _stdlib_ET.SubElement(sc_node, "Status").text = yw_status

                # Dramatic Fields (G-C-O), Action vs. Reaction, and 4 yWriter Ratings
                _stdlib_ET.SubElement(sc_node, "Goal").text = sc_item.goal
                _stdlib_ET.SubElement(sc_node, "Conflict").text = sc_item.conflict
                _stdlib_ET.SubElement(sc_node, "Outcome").text = sc_item.outcome

                action_reaction = str(imeta.get("action_reaction") or "Action").strip() or "Action"
                is_reaction = "reaction" in action_reaction.lower()
                _stdlib_ET.SubElement(sc_node, "ReactionScene").text = "-1" if is_reaction else "0"
                _stdlib_ET.SubElement(sc_node, "FieldTitle1").text = action_reaction

                relevance = _clamp_rating(imeta.get("relevance_rating"), default=5)
                humor = _clamp_rating(imeta.get("humor_rating"), default=5)
                quality = _clamp_rating(imeta.get("quality_rating"), default=5)
                _stdlib_ET.SubElement(sc_node, "Relevance").text = str(relevance)
                _stdlib_ET.SubElement(sc_node, "Tension").text = str(sc_item.tension_rating)
                _stdlib_ET.SubElement(sc_node, "Humor").text = str(humor)
                _stdlib_ET.SubElement(sc_node, "Quality").text = str(quality)

                # Story-time & Chronometry (<Date>, <Hour>, <Minute>, <Day>, <Time>, <LastsDays/Hours/Minutes>)
                _stdlib_ET.SubElement(sc_node, "Day").text = str(sc_item.in_universe_day)
                story_date = str(imeta.get("story_date") or "").strip()
                if story_date:
                    _stdlib_ET.SubElement(sc_node, "Date").text = story_date
                _stdlib_ET.SubElement(sc_node, "Time").text = sc_item.in_universe_time

                s_hr = imeta.get("story_hour")
                s_mn = imeta.get("story_minute")
                if s_hr is None and sc_item.in_universe_time:
                    s_hr, s_mn = _parse_hhmm(sc_item.in_universe_time)
                if s_hr is not None:
                    _stdlib_ET.SubElement(sc_node, "Hour").text = f"{int(s_hr):02d}"
                    _stdlib_ET.SubElement(sc_node, "Minute").text = f"{int(s_mn or 0):02d}"

                # Preserve explicit lasts_days/hours/minutes when consistent with duration_minutes
                total_dur = max(0, int(sc_item.duration_minutes or 0))
                ld = max(0, _safe_int(imeta.get("lasts_days"), 0))
                lh = max(0, _safe_int(imeta.get("lasts_hours"), 0))
                lm = max(0, _safe_int(imeta.get("lasts_minutes"), 0))
                if (ld * 1440 + lh * 60 + lm) != total_dur:
                    if total_dur < 60:
                        ld, lh, lm = 0, 0, total_dur
                    else:
                        ld, rem = divmod(total_dur, 1440)
                        lh, lm = divmod(rem, 60)
                _stdlib_ET.SubElement(sc_node, "LastsDays").text = str(ld)
                _stdlib_ET.SubElement(sc_node, "LastsHours").text = str(lh)
                _stdlib_ET.SubElement(sc_node, "LastsMinutes").text = str(lm)

                # Content
                raw_text = _read_project_text_readonly(project, sc_item.id)
                _stdlib_ET.SubElement(sc_node, "SceneContent").text = raw_text

                # Entity Relations
                if sc_item.pov_character or sc_item.characters_present:
                    sc_chars = _stdlib_ET.SubElement(sc_node, "Characters")
                    all_chars = ([sc_item.pov_character] if sc_item.pov_character else []) + sc_item.characters_present
                    for c_name in dict.fromkeys(all_chars):
                        if c_name in char_records:
                            _stdlib_ET.SubElement(sc_chars, "CharID").text = char_records[c_name]["id"]

                all_locs: List[str] = []
                if sc_item.location:
                    all_locs.append(sc_item.location)
                for extra_loc in imeta.get("locations", []) or []:
                    if extra_loc and extra_loc not in all_locs:
                        all_locs.append(extra_loc)
                if all_locs:
                    sc_locs = _stdlib_ET.SubElement(sc_node, "Locations")
                    for lname in all_locs:
                        if lname in loc_records:
                            _stdlib_ET.SubElement(sc_locs, "LocID").text = loc_records[lname]["id"]

                if sc_item.items:
                    sc_items = _stdlib_ET.SubElement(sc_node, "Items")
                    for iname in dict.fromkeys(sc_item.items):
                        if iname in item_records:
                            _stdlib_ET.SubElement(sc_items, "ItemID").text = item_records[iname]["id"]

                sc_counter += 1
            ch_counter += 1

        # Strip illegal XML 1.0 control characters from all element text/tail before serialization
        for elem in root.iter():
            if elem.text is not None:
                elem.text = _sanitize_xml_text(elem.text)
            if elem.tail is not None:
                elem.tail = _sanitize_xml_text(elem.tail)

        _stdlib_ET.indent(root, space="  ", level=0)
        xml_str = _stdlib_ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
        return xml_str

    @classmethod
    def generate_continuity_report(cls, project: MultiWriterProject) -> Dict[str, Any]:
        """
        Generates a yWriter-style continuity & dramatic audit report across all
        manuscript chapters and scenes (read-only; never mutates `project`).
        Tracks character appearances, POV distribution, location & item continuity,
        Action-vs-Reaction balance, 4-dimension ratings, and chronology/metadata warnings.
        """
        ext_data = _read_extended_metadata_file(project.root_dir)
        disk_items_meta = ext_data.get("items", {})
        chapters = cls._collect_chapters_recursive(project)

        registered_chars = {
            it.title.strip().lower()
            for it in project.items.values()
            if it.type == "character" and not project.is_in_trash(it.id)
        }
        registered_locs = {
            it.title.strip().lower()
            for it in project.items.values()
            if it.type == "location" and not project.is_in_trash(it.id)
        }

        scenes_report: List[Dict[str, Any]] = []
        character_appearances: Dict[str, Dict[str, Any]] = {}
        location_usage: Dict[str, Dict[str, Any]] = {}
        item_tracking: Dict[str, Dict[str, Any]] = {}
        warnings: List[Dict[str, Any]] = []

        action_count = 0
        reaction_count = 0
        unused_count = 0
        total_words = 0
        rating_sums = {"relevance": 0, "tension": 0, "humor": 0, "quality": 0}

        prev_day: Optional[int] = None
        prev_date: Optional[str] = None
        consecutive_reactions = 0
        consecutive_peak_tension = 0

        for ch_title, _ch_desc, _ch_unused, scene_items in chapters:
            for sc in scene_items:
                if sc.is_unused:
                    unused_count += 1
                    continue

                imeta = cls._merged_item_meta(sc, disk_items_meta)
                words = project.get_word_count(sc.id)
                total_words += words

                all_chars = list(dict.fromkeys(
                    ([sc.pov_character] if sc.pov_character else []) + list(sc.characters_present)
                ))
                all_locs = list(dict.fromkeys(
                    ([sc.location] if sc.location else []) + list(imeta.get("locations", []) or [])
                ))
                all_items = list(dict.fromkeys(sc.items))

                action_reaction = str(imeta.get("action_reaction") or "Action").strip() or "Action"
                is_reaction = "reaction" in action_reaction.lower()
                if is_reaction:
                    reaction_count += 1
                    consecutive_reactions += 1
                else:
                    action_count += 1
                    consecutive_reactions = 0

                rel = _clamp_rating(imeta.get("relevance_rating"), default=5)
                ten = _clamp_rating(sc.tension_rating, default=5)
                hum = _clamp_rating(imeta.get("humor_rating"), default=5)
                qua = _clamp_rating(imeta.get("quality_rating"), default=5)
                rating_sums["relevance"] += rel
                rating_sums["tension"] += ten
                rating_sums["humor"] += hum
                rating_sums["quality"] += qua

                if ten >= 9:
                    consecutive_peak_tension += 1
                else:
                    consecutive_peak_tension = 0

                story_date = str(imeta.get("story_date") or "").strip()

                scenes_report.append({
                    "item_id": sc.id,
                    "chapter": ch_title,
                    "title": sc.title,
                    "status": sc.status,
                    "word_count": words,
                    "pov_character": sc.pov_character,
                    "characters": all_chars,
                    "locations": all_locs,
                    "items": all_items,
                    "story_date": story_date,
                    "day": sc.in_universe_day,
                    "time": sc.in_universe_time,
                    "duration_minutes": sc.duration_minutes,
                    "action_reaction": action_reaction,
                    "ratings": {
                        "relevance": rel,
                        "tension": ten,
                        "humor": hum,
                        "quality": qua,
                    },
                })

                # Track character appearances
                for cname in all_chars:
                    entry = character_appearances.setdefault(cname, {
                        "scene_count": 0,
                        "pov_count": 0,
                        "word_count": 0,
                        "first_scene": sc.title,
                        "last_scene": sc.title,
                        "scenes": [],
                    })
                    entry["scene_count"] += 1
                    if cname == sc.pov_character:
                        entry["pov_count"] += 1
                    entry["word_count"] += words
                    entry["last_scene"] = sc.title
                    entry["scenes"].append(sc.title)
                    if registered_chars and cname.strip().lower() not in registered_chars:
                        warnings.append({
                            "type": "unregistered_character",
                            "item_id": sc.id,
                            "scene": sc.title,
                            "message": f"Character '{cname}' in '{sc.title}' has no Character dossier card.",
                        })

                # Track locations
                for lname in all_locs:
                    entry = location_usage.setdefault(lname, {
                        "scene_count": 0,
                        "scenes": [],
                    })
                    entry["scene_count"] += 1
                    entry["scenes"].append(sc.title)
                    if registered_locs and lname.strip().lower() not in registered_locs:
                        warnings.append({
                            "type": "unregistered_location",
                            "item_id": sc.id,
                            "scene": sc.title,
                            "message": f"Location '{lname}' in '{sc.title}' has no Location dossier card.",
                        })

                # Track items/props
                for iname in all_items:
                    entry = item_tracking.setdefault(iname, {
                        "scene_count": 0,
                        "first_scene": sc.title,
                        "last_scene": sc.title,
                        "scenes": [],
                    })
                    entry["scene_count"] += 1
                    entry["last_scene"] = sc.title
                    entry["scenes"].append(sc.title)

                # Continuity warnings
                if not sc.pov_character:
                    warnings.append({
                        "type": "missing_pov",
                        "item_id": sc.id,
                        "scene": sc.title,
                        "message": f"Scene '{sc.title}' has no POV character assigned.",
                    })
                if not all_locs:
                    warnings.append({
                        "type": "missing_location",
                        "item_id": sc.id,
                        "scene": sc.title,
                        "message": f"Scene '{sc.title}' has no Location assigned.",
                    })
                if sc.goal and not sc.outcome:
                    warnings.append({
                        "type": "incomplete_gco",
                        "item_id": sc.id,
                        "scene": sc.title,
                        "message": f"Scene '{sc.title}' defines a Goal without an Outcome.",
                    })

                if story_date:
                    if prev_date and story_date < prev_date:
                        warnings.append({
                            "type": "chronology_backstep",
                            "item_id": sc.id,
                            "scene": sc.title,
                            "message": (
                                f"Scene '{sc.title}' date ({story_date}) precedes previous scene date ({prev_date})."
                            ),
                        })
                    prev_date = story_date
                else:
                    if prev_day is not None and sc.in_universe_day < prev_day:
                        warnings.append({
                            "type": "chronology_backstep",
                            "item_id": sc.id,
                            "scene": sc.title,
                            "message": (
                                f"Scene '{sc.title}' Day {sc.in_universe_day} precedes previous scene Day {prev_day}."
                            ),
                        })
                    prev_day = sc.in_universe_day

                if consecutive_reactions == 3:
                    warnings.append({
                        "type": "pacing_reaction_streak",
                        "item_id": sc.id,
                        "scene": sc.title,
                        "message": f"3 consecutive Reaction scenes ending at '{sc.title}' may slow pacing.",
                    })
                if consecutive_peak_tension == 4:
                    warnings.append({
                        "type": "pacing_tension_fatigue",
                        "item_id": sc.id,
                        "scene": sc.title,
                        "message": f"4 consecutive peak-tension (>=9) scenes ending at '{sc.title}'.",
                    })

        active_n = len(scenes_report)
        avg_ratings = {
            k: (round(v / active_n, 2) if active_n > 0 else 0.0)
            for k, v in rating_sums.items()
        }
        action_ratio = round(action_count / active_n, 3) if active_n > 0 else 0.0

        md_lines = [
            f"# Continuity Report: {project.title}",
            "",
            f"- **Active Scenes**: {active_n} (Unused excluded: {unused_count})",
            f"- **Total Words**: {total_words:,}",
            f"- **Action / Reaction**: {action_count} Action / {reaction_count} Reaction ({action_ratio * 100:.1f}% Action)",
            (
                f"- **Average Ratings (1-10)**: Relevance {avg_ratings['relevance']}, "
                f"Tension {avg_ratings['tension']}, Humor {avg_ratings['humor']}, Quality {avg_ratings['quality']}"
            ),
            f"- **Warnings**: {len(warnings)}",
            "",
        ]
        if warnings:
            md_lines.append("## Continuity Warnings")
            for w in warnings:
                md_lines.append(f"- **[{w['type']}]** {w['message']}")

        return {
            "project_title": project.title,
            "total_scenes": active_n,
            "unused_scenes": unused_count,
            "total_words": total_words,
            "scenes": scenes_report,
            "character_appearances": character_appearances,
            "location_usage": location_usage,
            "item_tracking": item_tracking,
            "action_reaction_balance": {
                "Action": action_count,
                "Reaction": reaction_count,
                "action_ratio": action_ratio,
            },
            "average_ratings": avg_ratings,
            "warnings": warnings,
            "markdown_summary": "\n".join(md_lines),
        }

    @classmethod
    def export_to_file(cls, project: MultiWriterProject, file_path: str, version: str = "yw7") -> str:
        """Exports project atomically to a .yw7 or .yw8 file on disk."""
        xml_content = cls.export_to_xml(project, version=version)
        atomic_write(file_path, xml_content)
        return file_path

    @staticmethod
    def _clean_rtf_to_plain_text(rtf_text: str) -> str:
        """
        Pure-Python brace-aware RTF stripper that discards metadata destination groups
        (\\fonttbl, \\colortbl, \\stylesheet, \\info, \\pict, \\*\\...) and decodes
        Windows-1252 hex escapes (\\'hh) and Unicode escapes (\\uN) into clean prose.
        """
        if not rtf_text:
            return ""

        skip_destinations = {
            "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
            "header", "footer", "headerl", "headerr", "headerf",
            "footerl", "footerr", "footerf", "listtable", "listoverridetable",
            "revtbl", "rsidtbl", "generator", "xmlnstbl", "datastore",
            "themedata", "colorschememapping", "latentstyles", "pgdsctbl",
        }

        out: List[str] = []
        # Group stack tracks (\ucN skip count, ignorable-destination flag) per nested RTF {...} scope
        stack: List[Tuple[int, bool]] = []  # (uc_skip_count, is_ignorable)
        uc_count = 1
        ignorable = False
        # Buffer consecutive \'hh hex bytes so multi-byte / Windows-1252 sequences decode cleanly
        hex_buf = bytearray()

        def flush_hex():
            if hex_buf:
                out.append(hex_buf.decode("cp1252", errors="replace"))
                hex_buf.clear()

        i = 0
        n = len(rtf_text)
        while i < n:
            ch = rtf_text[i]
            if ch == "{":
                flush_hex()
                stack.append((uc_count, ignorable))
                i += 1
            elif ch == "}":
                flush_hex()
                if stack:
                    uc_count, ignorable = stack.pop()
                else:
                    ignorable = False
                i += 1
            elif ch == "\\":
                i += 1
                if i >= n:
                    break
                nxt = rtf_text[i]
                if nxt in ("\\", "{", "}"):
                    flush_hex()
                    if not ignorable:
                        out.append(nxt)
                    i += 1
                elif nxt == "~":
                    flush_hex()
                    if not ignorable:
                        out.append("\u00a0")
                    i += 1
                elif nxt == "-":
                    flush_hex()
                    i += 1
                elif nxt == "_":
                    flush_hex()
                    if not ignorable:
                        out.append("-")
                    i += 1
                elif nxt == "*":
                    # Ignorable destination group {\*\...}
                    flush_hex()
                    ignorable = True
                    i += 1
                elif nxt == "'" and i + 2 < n:
                    hex_str = rtf_text[i + 1:i + 3]
                    try:
                        b = int(hex_str, 16)
                        if not ignorable:
                            hex_buf.append(b)
                        i += 3
                    except ValueError:
                        i += 1
                elif nxt in ("\r", "\n"):
                    flush_hex()
                    if not ignorable:
                        out.append("\n")
                    i += 1
                elif nxt.isalpha():
                    flush_hex()
                    start = i
                    while i < n and rtf_text[i].isalpha():
                        i += 1
                    word = rtf_text[start:i]
                    # Optional signed numeric parameter
                    param_start = i
                    if i < n and rtf_text[i] in ("-", "+"):
                        i += 1
                    while i < n and rtf_text[i].isdigit():
                        i += 1
                    param_str = rtf_text[param_start:i]
                    # Optional single space delimiter belongs to control word
                    if i < n and rtf_text[i] == " ":
                        i += 1

                    if word in skip_destinations:
                        ignorable = True
                    elif word == "uc" and param_str:
                        try:
                            uc_count = max(0, int(param_str))
                        except ValueError:
                            pass
                    elif not ignorable:
                        if word in ("par", "line"):
                            out.append("\n")
                        elif word == "tab":
                            out.append("\t")
                        elif word == "emdash":
                            out.append("\u2014")
                        elif word == "endash":
                            out.append("\u2013")
                        elif word == "lquote":
                            out.append("\u2018")
                        elif word == "rquote":
                            out.append("\u2019")
                        elif word == "ldblquote":
                            out.append("\u201c")
                        elif word == "rdblquote":
                            out.append("\u201d")
                        elif word == "u" and param_str:
                            try:
                                code_val = int(param_str)
                                # RTF encodes Unicode codepoints > 32767 as signed 16-bit negative integers
                                if code_val < 0:
                                    code_val += 65536
                                if 0 <= code_val <= 0x10FFFF:
                                    out.append(chr(code_val))
                                else:
                                    out.append("\ufffd")
                                # Skip ANSI fallback replacement chars mandated by the active \ucN state
                                skipped = 0
                                while skipped < uc_count and i < n:
                                    if rtf_text[i] == "\\" and i + 3 < n and rtf_text[i + 1] == "'":
                                        i += 4
                                    elif rtf_text[i] in ("{", "}"):
                                        break
                                    else:
                                        i += 1
                                    skipped += 1
                            except ValueError:
                                pass
                else:
                    flush_hex()
                    i += 1
            elif ch in ("\r", "\n"):
                # Unescaped newlines in RTF source are formatting whitespace, not prose breaks
                i += 1
            else:
                flush_hex()
                if not ignorable:
                    out.append(ch)
                i += 1

        flush_hex()
        result = "".join(out)
        # Recombine UTF-16 surrogate pairs (e.g. RTF emoji \u-10179?\u-8704?) and replace lone surrogates
        # so downstream UTF-8 encoding / atomic_write never crashes with UnicodeEncodeError.
        if any(0xD800 <= ord(c) <= 0xDFFF for c in result):
            fixed_chars: List[str] = []
            k = 0
            m = len(result)
            while k < m:
                o = ord(result[k])
                if 0xD800 <= o <= 0xDBFF and k + 1 < m:
                    o2 = ord(result[k + 1])
                    if 0xDC00 <= o2 <= 0xDFFF:
                        cp = 0x10000 + ((o - 0xD800) << 10) + (o2 - 0xDC00)
                        fixed_chars.append(chr(cp))
                        k += 2
                        continue
                    fixed_chars.append("\ufffd")
                    k += 1
                elif 0xD800 <= o <= 0xDFFF:
                    fixed_chars.append("\ufffd")
                    k += 1
                else:
                    fixed_chars.append(result[k])
                    k += 1
            result = "".join(fixed_chars)
        # Normalize excessive spaces around newlines while preserving paragraphs
        result = re.sub(r'[ \t]+\n', '\n', result)
        result = re.sub(r'\n[ \t]+', '\n', result)
        return result.strip()


# Aliases for direct imports
YWriterImporter = YWriterIO
YWriterExporter = YWriterIO
generate_continuity_report = YWriterIO.generate_continuity_report
