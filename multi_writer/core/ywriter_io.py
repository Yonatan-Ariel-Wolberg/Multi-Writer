"""
yWriter 7 & 8 Native XML Import and Export Converter for Multi-Writer.
Provides bidirectional interoperability between Multi-Writer and Simon Haynes' yWriter (.yw7 / .yw8).
Preserves dramatic anatomy (Goal/Conflict/Outcome), tension ratings, chronometry,
entity rosters (Characters, Locations, Items), and chapter/scene hierarchies.
"""

import os
import re
import html
import time
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple, Any

from .project import MultiWriterProject, BinderItem


class YWriterIO:
    """
    Bidirectional reader and writer for yWriter 7 & 8 project files (.yw7 / .yw8).
    Pure offline implementation using Python standard library xml.etree.ElementTree.
    """

    @classmethod
    def import_from_xml(cls, xml_source: str, target_project_dir: str) -> MultiWriterProject:
        """
        Imports a yWriter 7/8 XML file (or raw XML string) into a newly initialized MultiWriterProject.
        
        :param xml_source: File path to .yw7/.yw8 or raw XML string.
        :param target_project_dir: Target directory where Multi-Writer project should be built.
        :return: Loaded and saved MultiWriterProject instance.
        """
        if os.path.isfile(xml_source):
            tree = ET.parse(xml_source)
            root = tree.getroot()
        else:
            root = ET.fromstring(xml_source)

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

        # 2. Extract Entities (Characters, Locations, Items)
        char_map: Dict[str, Dict[str, str]] = {}  # yW ID -> {name, bio, desc}
        chars_elem = root.find("CHARACTERS")
        if chars_elem is not None:
            for char_node in chars_elem.findall("CHARACTER"):
                cid = char_node.findtext("ID", "")
                c_name = char_node.findtext("Title", f"Character {cid}")
                c_desc = char_node.findtext("Desc", "")
                c_bio = char_node.findtext("Bio", "")
                is_major = char_node.findtext("MajorMarker", "0") == "-1"
                char_map[cid] = {
                    "name": c_name,
                    "desc": c_desc,
                    "bio": c_bio,
                    "is_major": is_major
                }

        loc_map: Dict[str, Dict[str, str]] = {}  # yW ID -> {name, desc}
        locs_elem = root.find("LOCATIONS")
        if locs_elem is not None:
            for loc_node in locs_elem.findall("LOCATION"):
                lid = loc_node.findtext("ID", "")
                l_name = loc_node.findtext("Title", f"Location {lid}")
                l_desc = loc_node.findtext("Desc", "")
                loc_map[lid] = {"name": l_name, "desc": l_desc}

        item_map: Dict[str, Dict[str, str]] = {}  # yW ID -> {name, desc}
        items_elem = root.find("ITEMS")
        if items_elem is not None:
            for item_node in items_elem.findall("ITEM"):
                it_id = item_node.findtext("ID", "")
                it_name = item_node.findtext("Title", f"Item {it_id}")
                it_desc = item_node.findtext("Desc", "")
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
            bio_text = f"# {cdata['name']}\n\n**Role**: {'Major' if cdata.get('is_major') else 'Supporting'}\n\n"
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

        # 4. Extract Scenes into a Lookup Dictionary
        scene_lookup: Dict[str, Dict[str, Any]] = {}
        scenes_elem = root.find("SCENES")
        if scenes_elem is not None:
            for sc_node in scenes_elem.findall("SCENE"):
                sid = sc_node.findtext("ID", "")
                stitle = sc_node.findtext("Title", f"Scene {sid}")
                sdesc = sc_node.findtext("Desc", "")
                content = sc_node.findtext("SceneContent", "") or ""
                
                # Strip RTF if raw yWriter RTF is present
                if content.startswith("{\\rtf"):
                    content = cls._clean_rtf_to_plain_text(content)

                goal = sc_node.findtext("Goal", "")
                conflict = sc_node.findtext("Conflict", "")
                outcome = sc_node.findtext("Outcome", "")

                try:
                    tension = int(sc_node.findtext("Rating1", "5"))
                except ValueError:
                    tension = 5

                try:
                    day = int(sc_node.findtext("Day", "1"))
                except ValueError:
                    day = 1

                time_str = sc_node.findtext("Time", "")

                try:
                    duration = int(sc_node.findtext("Minute", "0"))
                except ValueError:
                    duration = 0

                sc_type = sc_node.findtext("Type", "0")
                is_unused = (sc_type == "3")  # yWriter type 3 is Unused

                # Entity relations
                char_ids = [c.text for c in sc_node.findall("Characters/CharID") if c.text]
                loc_ids = [l.text for l in sc_node.findall("Locations/LocID") if l.text]
                it_ids = [it.text for it in sc_node.findall("Items/ItemID") if it.text]

                char_names = [char_map[cid]["name"] for cid in char_ids if cid in char_map]
                loc_name = loc_map[loc_ids[0]]["name"] if loc_ids and loc_ids[0] in loc_map else ""
                it_names = [item_map[iid]["name"] for iid in it_ids if iid in item_map]
                pov_char = char_names[0] if char_names else ""

                scene_lookup[sid] = {
                    "title": stitle,
                    "synopsis": sdesc,
                    "content": content,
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
                ch_desc = ch_node.findtext("Desc", "")
                ch_type = ch_node.findtext("Type", "0")
                ch_item = project.add_item(
                    title=ch_title,
                    item_type="folder",
                    parent_id=manuscript_folder.id,
                    synopsis=ch_desc
                )

                # Scenes in Chapter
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
                        project.save_text(scene_item.id, sc_info["content"])

        # Save and return project
        project.save(force=True)
        return project

    @classmethod
    def export_to_xml(cls, project: MultiWriterProject, version: str = "yw7") -> str:
        """
        Exports a MultiWriterProject into standard yWriter 7 or 8 XML format.
        
        :param project: MultiWriterProject instance.
        :param version: 'yw7' or 'yw8'.
        :return: Valid XML string.
        """
        root_tag = "YWRITER7" if version.lower() == "yw7" else "YWRITER8"
        root = ET.Element(root_tag)

        # 1. <PROJECT>
        proj_elem = ET.SubElement(root, "PROJECT")
        ET.SubElement(proj_elem, "Title").text = project.title
        ET.SubElement(proj_elem, "AuthorName").text = project.author
        ET.SubElement(proj_elem, "Desc").text = f"Exported from Multi-Writer at {time.strftime('%Y-%m-%d %H:%M:%S')}"
        ET.SubElement(proj_elem, "WordTarget").text = str(project.target_word_count)

        # 2. Gather Entities & Map IDs
        char_name_to_id: Dict[str, str] = {}
        loc_name_to_id: Dict[str, str] = {}
        item_name_to_id: Dict[str, str] = {}

        # Scan project binder for entity folders
        char_nodes = [item for item in project.items.values() if item.type == "character"]
        loc_nodes = [item for item in project.items.values() if item.type == "location"]
        item_nodes = [item for item in project.items.values() if item.type == "research" and "item" in item.title.lower()]

        # Also collect from scene attributes
        for item in project.items.values():
            if item.type == "text":
                if item.pov_character and item.pov_character not in char_name_to_id:
                    char_name_to_id[item.pov_character] = str(len(char_name_to_id) + 1)
                for cp in item.characters_present:
                    if cp and cp not in char_name_to_id:
                        char_name_to_id[cp] = str(len(char_name_to_id) + 1)
                if item.location and item.location not in loc_name_to_id:
                    loc_name_to_id[item.location] = str(len(loc_name_to_id) + 1)
                for it in item.items:
                    if it and it not in item_name_to_id:
                        item_name_to_id[it] = str(len(item_name_to_id) + 1)

        for c in char_nodes:
            if c.title not in char_name_to_id:
                char_name_to_id[c.title] = str(len(char_name_to_id) + 1)
        for l in loc_nodes:
            if l.title not in loc_name_to_id:
                loc_name_to_id[l.title] = str(len(loc_name_to_id) + 1)

        # Build <LOCATIONS>
        locs_elem = ET.SubElement(root, "LOCATIONS")
        for lname, lid in loc_name_to_id.items():
            loc_node = ET.SubElement(locs_elem, "LOCATION")
            ET.SubElement(loc_node, "ID").text = lid
            ET.SubElement(loc_node, "Title").text = lname

        # Build <CHARACTERS>
        chars_elem = ET.SubElement(root, "CHARACTERS")
        for cname, cid in char_name_to_id.items():
            char_node = ET.SubElement(chars_elem, "CHARACTER")
            ET.SubElement(char_node, "ID").text = cid
            ET.SubElement(char_node, "Title").text = cname
            ET.SubElement(char_node, "MajorMarker").text = "-1"

        # Build <ITEMS>
        items_elem = ET.SubElement(root, "ITEMS")
        for iname, iid in item_name_to_id.items():
            item_node = ET.SubElement(items_elem, "ITEM")
            ET.SubElement(item_node, "ID").text = iid
            ET.SubElement(item_node, "Title").text = iname

        # Empty yWriter meta tags
        ET.SubElement(root, "PROJECTVARS")
        ET.SubElement(root, "PROJECTATTR")
        ET.SubElement(root, "PROJECTEXP")

        # 3. Build Chapters and Scenes
        chapters_elem = ET.SubElement(root, "CHAPTERS")
        scenes_elem = ET.SubElement(root, "SCENES")

        # Find chapters (folders under Manuscript root, or root folders)
        ch_counter = 1
        sc_counter = 1

        # Locate manuscript root
        manuscript_roots = [
            item for item in project.items.values()
            if item.type == "folder" and item.title.lower() in ("manuscript", "draft", "novel")
        ]
        if manuscript_roots:
            ch_candidates = [project.items[cid] for cid in manuscript_roots[0].children if cid in project.items]
        else:
            ch_candidates = [item for item in project.items.values() if item.type == "folder" and not item.parent_id]

        if not ch_candidates:
            # Fallback: treat root items as one single chapter
            ch_candidates = [project.add_item("Chapter 1", item_type="folder")]

        for ch in ch_candidates:
            if ch.type == "trash":
                continue

            ch_node = ET.SubElement(chapters_elem, "CHAPTER")
            ET.SubElement(ch_node, "ID").text = str(ch_counter)
            ET.SubElement(ch_node, "Title").text = ch.title
            ET.SubElement(ch_node, "Desc").text = ch.synopsis
            ET.SubElement(ch_node, "Type").text = "0"
            sc_list_node = ET.SubElement(ch_node, "Scenes")

            # Find scenes belonging to this chapter
            scene_ids = ch.children if ch.children else [ch.id]
            for s_id in scene_ids:
                if s_id not in project.items:
                    continue
                sc_item = project.items[s_id]
                if sc_item.type == "folder":
                    continue

                sc_ywid = str(sc_counter)
                ET.SubElement(sc_list_node, "ScID").text = sc_ywid

                # Build <SCENE>
                sc_node = ET.SubElement(scenes_elem, "SCENE")
                ET.SubElement(sc_node, "ID").text = sc_ywid
                ET.SubElement(sc_node, "Title").text = sc_item.title
                ET.SubElement(sc_node, "Desc").text = sc_item.synopsis
                ET.SubElement(sc_node, "Type").text = "3" if sc_item.is_unused else "0"
                ET.SubElement(sc_node, "Status").text = "2"  # Draft

                # Dramatic Fields (G-C-O)
                ET.SubElement(sc_node, "Goal").text = sc_item.goal
                ET.SubElement(sc_node, "Conflict").text = sc_item.conflict
                ET.SubElement(sc_node, "Outcome").text = sc_item.outcome
                ET.SubElement(sc_node, "Rating1").text = str(sc_item.tension_rating)

                # Chronometry
                ET.SubElement(sc_node, "Day").text = str(sc_item.in_universe_day)
                ET.SubElement(sc_node, "Time").text = sc_item.in_universe_time
                ET.SubElement(sc_node, "Minute").text = str(sc_item.duration_minutes)

                # Content
                raw_text = project.get_text(sc_item.id)
                ET.SubElement(sc_node, "SceneContent").text = raw_text

                # Entity Relations
                if sc_item.pov_character or sc_item.characters_present:
                    sc_chars = ET.SubElement(sc_node, "Characters")
                    all_chars = ([sc_item.pov_character] if sc_item.pov_character else []) + sc_item.characters_present
                    for c_name in dict.fromkeys(all_chars):
                        if c_name in char_name_to_id:
                            ET.SubElement(sc_chars, "CharID").text = char_name_to_id[c_name]

                if sc_item.location and sc_item.location in loc_name_to_id:
                    sc_locs = ET.SubElement(sc_node, "Locations")
                    ET.SubElement(sc_locs, "LocID").text = loc_name_to_id[sc_item.location]

                if sc_item.items:
                    sc_items = ET.SubElement(sc_node, "Items")
                    for iname in sc_item.items:
                        if iname in item_name_to_id:
                            ET.SubElement(sc_items, "ItemID").text = item_name_to_id[iname]

                sc_counter += 1
            ch_counter += 1

        # Format XML
        ET.indent(root, space="  ", level=0)
        xml_str = ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
        return xml_str

    @classmethod
    def export_to_file(cls, project: MultiWriterProject, file_path: str, version: str = "yw7") -> str:
        """Exports project directly to a .yw7 or .yw8 file on disk."""
        xml_content = cls.export_to_xml(project, version=version)
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(xml_content)
        return file_path

    @staticmethod
    def _clean_rtf_to_plain_text(rtf_text: str) -> str:
        """Basic pure-Python stripping of RTF tags for imported text."""
        # Remove groups and tags
        text = re.sub(r'\\par[d]?', '\n', rtf_text)
        text = re.sub(r'\\[a-zA-Z]+(-?\d+)? ?', '', text)
        text = re.sub(r'[{}]', '', text)
        return text.strip()


# Aliases for direct imports
YWriterImporter = YWriterIO
YWriterExporter = YWriterIO
