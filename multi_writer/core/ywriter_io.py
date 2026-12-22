"""
yWriter 7 & 8 Native XML Import and Export Converter for Multi-Writer.
Provides bidirectional interoperability between Multi-Writer and Simon Haynes' yWriter (.yw7 / .yw8).
Preserves dramatic anatomy (Goal/Conflict/Outcome), tension ratings, chronometry,
entity rosters (Characters, Locations, Items with bios/descriptions), and recursive Part/Chapter/Scene trees.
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
    def import_from_xml(cls, xml_source: str, target_project_dir: str) -> MultiWriterProject:
        """
        Imports a yWriter 7/8 XML file (or raw XML string) into a newly initialized MultiWriterProject.
        """
        root = cls._parse_xml_safe(xml_source)

        os.makedirs(target_project_dir, exist_ok=True)
        project = MultiWriterProject(target_project_dir)
        project.initialize_new(title="Imported yWriter Project", template="empty")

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

        # 2. Extract Entities (Characters, Locations, Items)
        char_map: Dict[str, Dict[str, Any]] = {}
        chars_elem = root.find("CHARACTERS")
        if chars_elem is not None:
            for char_node in chars_elem.findall("CHARACTER"):
                cid = char_node.findtext("ID", "")
                c_name = char_node.findtext("Title", f"Character {cid}")
                c_desc = char_node.findtext("Desc", "") or ""
                c_bio = char_node.findtext("Bio", "") or ""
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

                # Standard yWriter 7 uses <Tension>; fall back to legacy <Rating1>
                raw_tension = sc_node.findtext("Tension")
                if raw_tension is None or not raw_tension.strip():
                    raw_tension = sc_node.findtext("Rating1", "5")
                try:
                    tension = int(round(float(raw_tension)))
                except (ValueError, TypeError):
                    tension = 5

                try:
                    day = int(sc_node.findtext("Day", "1") or "1")
                except ValueError:
                    day = 1

                time_str = sc_node.findtext("Time", "") or ""

                # Standard yWriter 7 uses <LastsMinutes>; fall back to legacy <Minute>
                raw_duration = sc_node.findtext("LastsMinutes")
                if raw_duration is None or not raw_duration.strip():
                    raw_duration = sc_node.findtext("Minute", "0")
                try:
                    duration = int(raw_duration or "0")
                except ValueError:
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
                    "day": day,
                    "time": time_str,
                    "duration": duration,
                    "is_unused": is_unused,
                    "pov_character": pov_char,
                    "characters": char_names,
                    "location": loc_name,
                    "items": it_names,
                }

        # 5. Extract Chapters and Organize Manuscript
        manuscript_folder = project.add_item("Manuscript", item_type="folder")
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
                        sc_info = scene_lookup[sc_id]
                        scene_item = project.add_item(
                            title=sc_info["title"],
                            item_type="text",
                            parent_id=ch_item.id,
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
                        project.save_text(scene_item.id, sc_info["content"])

        project.save(force=True)
        return project

    @staticmethod
    def _extract_character_bio_and_major(project: MultiWriterProject, char_item: BinderItem) -> Tuple[str, str, bool]:
        """Extracts (desc, bio, is_major) from a character binder item and its markdown dossier."""
        desc = char_item.synopsis or ""
        raw_text = project.get_text(char_item.id)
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
        raw_text = project.get_text(item.id)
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

    @classmethod
    def export_to_xml(cls, project: MultiWriterProject, version: str = "yw7") -> str:
        """
        Exports a MultiWriterProject into standard yWriter 7 XML format without mutating `project`.
        """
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

        # Also collect any entity names referenced on scenes
        for item in project.items.values():
            if is_trashed(item.id) or item.type not in ("text", "document"):
                continue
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
            if item.location and item.location not in loc_records:
                loc_records[item.location] = {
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

        # Empty yWriter meta tags
        _stdlib_ET.SubElement(root, "PROJECTVARS")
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

                # Dramatic Fields (G-C-O) & authentic yWriter 7 <Tension> tag
                _stdlib_ET.SubElement(sc_node, "Goal").text = sc_item.goal
                _stdlib_ET.SubElement(sc_node, "Conflict").text = sc_item.conflict
                _stdlib_ET.SubElement(sc_node, "Outcome").text = sc_item.outcome
                _stdlib_ET.SubElement(sc_node, "Tension").text = str(sc_item.tension_rating)

                # Chronometry (authentic yWriter 7 <LastsMinutes>)
                _stdlib_ET.SubElement(sc_node, "Day").text = str(sc_item.in_universe_day)
                _stdlib_ET.SubElement(sc_node, "Time").text = sc_item.in_universe_time
                _stdlib_ET.SubElement(sc_node, "LastsMinutes").text = str(sc_item.duration_minutes)

                # Content
                raw_text = project.get_text(sc_item.id)
                _stdlib_ET.SubElement(sc_node, "SceneContent").text = raw_text

                # Entity Relations
                if sc_item.pov_character or sc_item.characters_present:
                    sc_chars = _stdlib_ET.SubElement(sc_node, "Characters")
                    all_chars = ([sc_item.pov_character] if sc_item.pov_character else []) + sc_item.characters_present
                    for c_name in dict.fromkeys(all_chars):
                        if c_name in char_records:
                            _stdlib_ET.SubElement(sc_chars, "CharID").text = char_records[c_name]["id"]

                if sc_item.location and sc_item.location in loc_records:
                    sc_locs = _stdlib_ET.SubElement(sc_node, "Locations")
                    _stdlib_ET.SubElement(sc_locs, "LocID").text = loc_records[sc_item.location]["id"]

                if sc_item.items:
                    sc_items = _stdlib_ET.SubElement(sc_node, "Items")
                    for iname in sc_item.items:
                        if iname in item_records:
                            _stdlib_ET.SubElement(sc_items, "ItemID").text = item_records[iname]["id"]

                sc_counter += 1
            ch_counter += 1

        _stdlib_ET.indent(root, space="  ", level=0)
        xml_str = _stdlib_ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
        return xml_str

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
        stack: List[Tuple[int, bool]] = []  # (uc_skip_count, is_ignorable)
        uc_count = 1
        ignorable = False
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
                                if code_val < 0:
                                    code_val += 65536
                                out.append(chr(code_val))
                                # Skip fallback replacement chars according to \ucN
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
        # Normalize excessive spaces around newlines while preserving paragraphs
        result = re.sub(r'[ \t]+\n', '\n', result)
        result = re.sub(r'\n[ \t]+', '\n', result)
        return result.strip()


# Aliases for direct imports
YWriterImporter = YWriterIO
YWriterExporter = YWriterIO
