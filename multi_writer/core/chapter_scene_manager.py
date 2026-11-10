"""
Chapter and Scene Management Engine for Multi-Writer.
Provides clean-room, first-class structural decomposition and assembly:
1. Automated & interactive splitting of documents into Chapters and Scenes
   (supporting Markdown, Novel plain text, and Overleaf LaTeX).
2. Granular Scene management: split at cursor, merge scenes, promote/demote.
3. Multi-file LaTeX project splitter (\chapter, \include, \input).
4. Dramatic metadata tracking per scene (Goal, Conflict, Outcome, POV, Tension).
5. Compiler engine: recombines the hierarchical Binder tree into a unified publication.
100% original, offline, zero-telemetry implementation.
"""

import os
import re
import time
import uuid
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field

from .project import MultiWriterProject, BinderItem


@dataclass
class SceneFragment:
    title: str
    content: str
    pov_character: str = ""
    goal: str = ""
    conflict: str = ""
    outcome: str = ""
    location: str = ""
    tension_rating: int = 5
    is_unused: bool = False
    synopsis: str = ""


@dataclass
class ChapterFragment:
    title: str
    scenes: List[SceneFragment] = field(default_factory=list)
    synopsis: str = ""
    target_words: int = 0


class ChapterSceneManager:
    """
    Manages the lifecycle, decomposition, and assembly of Chapters and Scenes
    across Novel, Academic, and Overleaf LaTeX manuscript formats.
    """

    # Novel chapter heading regex patterns (e.g. "Chapter 1", "CHAPTER I", "## Chapter 1", "\chapter{...}")
    CHAPTER_PATTERNS = [
        re.compile(r'^(?:#|##)\s*(Chapter\s+[\w\d]+(?::\s*.*)?|Prologue|Epilogue|Act\s+[\w\d]+|Part\s+[\w\d]+.*)$', re.IGNORECASE | re.MULTILINE),
        re.compile(r'^(?:CHAPTER|Chapter)\s+([0-9]+|[IVXLCDM]+)(?:\s*[:\-–—]\s*(.*))?$', re.MULTILINE),
        re.compile(r'^(?:PROLOGUE|Prologue|EPILOGUE|Epilogue)\b(?:\s*[:\-–—]\s*(.*))?$', re.MULTILINE),
        re.compile(r'^\\chapter\*?\{([^}]+)\}', re.MULTILINE),
        re.compile(r'^\\part\*?\{([^}]+)\}', re.MULTILINE),
    ]

    # Scene divider regex patterns (e.g. "***", "* * *", "---", "### Scene", "\section{...}")
    SCENE_PATTERNS = [
        re.compile(r'^\s*(?:\*\s*\*\s*\*|—\s*—\s*—|\#{3,4}\s*.*|\-{3,})\s*$', re.MULTILINE),
        re.compile(r'^(?:###|####)\s*(Scene\s+.*|.*)$', re.MULTILINE),
        re.compile(r'^\\section\*?\{([^}]+)\}', re.MULTILINE),
    ]

    @classmethod
    def detect_chapters_and_scenes(cls, raw_text: str) -> List[ChapterFragment]:
        """
        Parses monolithic text and decomposes it into ChapterFragment and SceneFragment objects.
        Works across Markdown, plain text novels, and LaTeX documents.
        """
        lines = raw_text.splitlines()
        chapters: List[ChapterFragment] = []

        cur_chapter_title = "Chapter 1"
        cur_chapter_scenes: List[SceneFragment] = []
        cur_scene_title = "Scene 1"
        cur_scene_lines: List[str] = []

        def flush_current_scene():
            nonlocal cur_scene_title, cur_scene_lines
            content = "\n".join(cur_scene_lines).strip()
            if content or cur_scene_title != "Scene 1":
                # Check for dramatic header metadata if present in comments or blockquotes
                pov, goal, conflict, outcome, tension = cls._extract_scene_metadata(content)
                frag = SceneFragment(
                    title=cur_scene_title,
                    content=content,
                    pov_character=pov,
                    goal=goal,
                    conflict=conflict,
                    outcome=outcome,
                    tension_rating=tension
                )
                cur_chapter_scenes.append(frag)
            cur_scene_lines = []

        def flush_current_chapter():
            nonlocal cur_chapter_title, cur_chapter_scenes
            flush_current_scene()
            if cur_chapter_scenes:
                chap = ChapterFragment(
                    title=cur_chapter_title,
                    scenes=list(cur_chapter_scenes)
                )
                chapters.append(chap)
            cur_chapter_scenes = []

        i = 0
        while i < len(lines):
            line = lines[i]
            trimmed = line.strip()

            # 1. Check for Chapter Boundary
            is_chap, chap_title = cls._match_chapter_header(trimmed)
            if is_chap:
                flush_current_chapter()
                cur_chapter_title = chap_title or f"Chapter {len(chapters) + 1}"
                cur_scene_title = "Scene 1"
                i += 1
                continue

            # 2. Check for Scene Boundary
            is_scene, scene_title = cls._match_scene_boundary(trimmed)
            if is_scene:
                flush_current_scene()
                cur_scene_title = scene_title or f"Scene {len(cur_chapter_scenes) + 1}"
                i += 1
                continue

            cur_scene_lines.append(line)
            i += 1

        flush_current_chapter()

        # Fallback if no explicit chapters found: create a single Chapter containing the scenes
        if not chapters and (cur_scene_lines or cur_chapter_scenes):
            flush_current_chapter()

        if not chapters and raw_text.strip():
            chapters.append(ChapterFragment(
                title="Chapter 1",
                scenes=[SceneFragment(title="Scene 1", content=raw_text.strip())]
            ))

        return chapters

    @classmethod
    def _match_chapter_header(cls, line: str) -> Tuple[bool, str]:
        for pattern in cls.CHAPTER_PATTERNS:
            m = pattern.match(line)
            if m:
                # Extract cleanest title group
                for g in range(1, m.lastindex + 1 if m.lastindex else 1):
                    val = m.group(g)
                    if val and val.strip():
                        return True, val.strip()
                return True, line.lstrip("#").strip()
        return False, ""

    @classmethod
    def _match_scene_boundary(cls, line: str) -> Tuple[bool, str]:
        for pattern in cls.SCENE_PATTERNS:
            m = pattern.match(line)
            if m:
                if m.lastindex:
                    val = m.group(1)
                    if val and val.strip():
                        return True, val.strip()
                return True, ""
        return False, ""

    @classmethod
    def _extract_scene_metadata(cls, content: str) -> Tuple[str, str, str, str, int]:
        pov = ""
        goal = ""
        conflict = ""
        outcome = ""
        tension = 5

        m_pov = re.search(r'(?:POV|pov)\s*[:=]\s*([^\n|]+)', content)
        if m_pov: pov = m_pov.group(1).strip()

        m_goal = re.search(r'(?:Goal|goal)\s*[:=]\s*([^\n|]+)', content)
        if m_goal: goal = m_goal.group(1).strip()

        m_conf = re.search(r'(?:Conflict|conflict)\s*[:=]\s*([^\n|]+)', content)
        if m_conf: conflict = m_conf.group(1).strip()

        m_out = re.search(r'(?:Outcome|outcome)\s*[:=]\s*([^\n|]+)', content)
        if m_out: outcome = m_out.group(1).strip()

        m_ten = re.search(r'(?:Tension|tension)\s*[:=]\s*(\d+)', content)
        if m_ten:
            try: tension = max(1, min(10, int(m_ten.group(1))))
            except ValueError: pass

        return pov, goal, conflict, outcome, tension

    # -------------------------------------------------------------------------
    # Project Binder Integration
    # -------------------------------------------------------------------------
    @classmethod
    def import_text_as_chapters_and_scenes(
        cls,
        project: MultiWriterProject,
        text: str,
        manuscript_folder_title: str = "Manuscript",
        clear_existing: bool = False
    ) -> List[str]:
        """
        Parses raw manuscript text, creates Chapter Folders and Scene texts
        directly within the Project Binder, and returns list of created Chapter IDs.
        """
        # Locate or create parent Manuscript folder
        parent_id = None
        for it_id, it in project.items.items():
            if it.type == "folder" and it.title.lower() == manuscript_folder_title.lower():
                parent_id = it_id
                break

        if not parent_id:
            m_folder = project.add_item(title=manuscript_folder_title, item_type="folder")
            parent_id = m_folder.id

        if clear_existing:
            # Delete existing children of manuscript folder
            children = list(project.items[parent_id].children)
            for c_id in children:
                project.delete_item(c_id, permanent=True)

        fragments = cls.detect_chapters_and_scenes(text)
        created_chapter_ids: List[str] = []

        for ch in fragments:
            chap_item = project.add_item(
                title=ch.title,
                item_type="folder",
                parent_id=parent_id,
                synopsis=ch.synopsis
            )
            created_chapter_ids.append(chap_item.id)

            for sc in ch.scenes:
                scene_item = project.add_item(
                    title=sc.title,
                    item_type="text",
                    parent_id=chap_item.id,
                    synopsis=sc.synopsis,
                    pov_character=sc.pov_character,
                    goal=sc.goal,
                    conflict=sc.conflict,
                    outcome=sc.outcome,
                    tension_rating=sc.tension_rating,
                    is_unused=sc.is_unused
                )
                project.save_text(scene_item.id, sc.content)

        project.save()
        return created_chapter_ids

    @classmethod
    def split_chapter_into_scenes(
        cls,
        project: MultiWriterProject,
        chapter_item_id: str,
        delimiter: str = r"\n\s*(?:\*\s*\*\s*\*|—\s*—\s*—|\-{3,})\s*\n"
    ) -> List[str]:
        """
        Takes an existing Chapter item that contains continuous text,
        splits it into multiple child scenes, converts the chapter into a folder,
        and saves each scene under it.
        """
        if chapter_item_id not in project.items:
            raise KeyError(f"Chapter item not found: {chapter_item_id}")

        chapter_item = project.items[chapter_item_id]
        full_text = project.get_text(chapter_item_id)

        # Split text by delimiter
        raw_parts = re.split(delimiter, full_text)
        parts = [p.strip() for p in raw_parts if p.strip()]

        if not parts:
            parts = [full_text.strip()]

        # Convert chapter to folder if it was text
        chapter_item.type = "folder"
        project.save_text(chapter_item_id, "")  # Clear parent text

        created_scene_ids = []
        for idx, part in enumerate(parts, 1):
            sc_title = f"Scene {idx}"
            first_line = part.splitlines()[0].strip() if part.splitlines() else ""
            if first_line.startswith("#"):
                sc_title = first_line.lstrip("#").strip()
                part = "\n".join(part.splitlines()[1:]).strip()

            pov, goal, conflict, outcome, tension = cls._extract_scene_metadata(part)

            scene_item = project.add_item(
                title=sc_title,
                item_type="text",
                parent_id=chapter_item_id,
                pov_character=pov or chapter_item.pov_character,
                goal=goal,
                conflict=conflict,
                outcome=outcome,
                tension_rating=tension
            )
            project.save_text(scene_item.id, part)
            created_scene_ids.append(scene_item.id)

        project.save()
        return created_scene_ids

    @classmethod
    def merge_scenes_into_chapter(
        cls,
        project: MultiWriterProject,
        chapter_folder_id: str,
        scene_ids: Optional[List[str]] = None,
        divider: str = "\n\n* * *\n\n"
    ) -> BinderItem:
        """
        Recombines all child scenes in a chapter folder into a single chapter text item.
        """
        if chapter_folder_id not in project.items:
            raise KeyError(f"Folder not found: {chapter_folder_id}")

        folder_item = project.items[chapter_folder_id]
        target_scenes = scene_ids if scene_ids is not None else list(folder_item.children)

        texts = []
        for sid in target_scenes:
            if sid in project.items:
                sc_text = project.get_text(sid).strip()
                if sc_text:
                    texts.append(sc_text)

        combined = divider.join(texts)

        # Convert folder into text item
        folder_item.type = "text"
        folder_item.children = []
        project.save_text(folder_item.id, combined)

        # Remove merged child items
        for sid in target_scenes:
            if sid in project.items and sid != folder_item.id:
                project.delete_item(sid, permanent=True)

        project.save()
        return folder_item

    # -------------------------------------------------------------------------
    # Overleaf LaTeX Multi-Chapter Support
    # -------------------------------------------------------------------------
    @classmethod
    def split_latex_into_chapters(cls, latex_master_text: str) -> Dict[str, Any]:
        """
        Splits a monolithic LaTeX document into a Master preamble,
        individual Chapter .tex files, and postamble (bibliography & end document).
        """
        lines = latex_master_text.splitlines()

        preamble_lines = []
        body_lines = []
        postamble_lines = []

        in_preamble = True
        in_postamble = False

        for line in lines:
            if in_preamble:
                if "\\begin{document}" in line:
                    preamble_lines.append(line)
                    in_preamble = False
                else:
                    preamble_lines.append(line)
            elif "\\end{document}" in line:
                in_postamble = True
                postamble_lines.append(line)
            elif in_postamble:
                postamble_lines.append(line)
            else:
                body_lines.append(line)

        preamble = "\n".join(preamble_lines)
        body = "\n".join(body_lines)
        postamble = "\n".join(postamble_lines)

        # Split body by \chapter{...}
        chap_split = re.split(r'(?=\\chapter\*?\{[^}]+\})', body)
        chapters: List[Dict[str, str]] = []

        frontmatter = ""
        for chunk in chap_split:
            chunk = chunk.strip()
            if not chunk:
                continue

            m_chap = re.match(r'\\chapter\*?\{([^}]+)\}', chunk)
            if m_chap:
                title = m_chap.group(1).strip()
                safe_slug = re.sub(r'[^a-zA-Z0-9_-]', '_', title).lower()
                filename = f"chapter_{safe_slug}.tex"
                chapters.append({
                    "title": title,
                    "filename": filename,
                    "content": chunk
                })
            else:
                frontmatter = chunk

        return {
            "preamble": preamble,
            "frontmatter": frontmatter,
            "chapters": chapters,
            "postamble": postamble
        }

    @classmethod
    def compile_latex_project(cls, project_dict: Dict[str, Any], use_include: bool = True) -> str:
        """
        Assembles individual LaTeX chapter files back into a complete compilable master document.
        """
        preamble = project_dict.get("preamble", "\\documentclass{book}\n\\begin{document}")
        frontmatter = project_dict.get("frontmatter", "")
        chapters = project_dict.get("chapters", [])
        postamble = project_dict.get("postamble", "\\end{document}")

        parts = [preamble]
        if frontmatter:
            parts.append(frontmatter)

        for ch in chapters:
            if use_include and "filename" in ch:
                cmd = f"\\include{{{ch['filename'][:-4] if ch['filename'].endswith('.tex') else ch['filename']}}}"
                parts.append(cmd)
            else:
                parts.append(ch.get("content", ""))

        parts.append(postamble)
        return "\n\n".join(parts)

    # -------------------------------------------------------------------------
    # Manuscript Compilation
    # -------------------------------------------------------------------------
    @classmethod
    def compile_project_manuscript(
        cls,
        project: MultiWriterProject,
        folder_id: Optional[str] = None,
        target_format: str = "markdown",
        include_scene_breaks: bool = True,
        scene_divider: str = "* * *"
    ) -> str:
        """
        Compiles the entire hierarchy (Chapters -> Scenes) into a finished document string.
        Supports target_format: 'markdown', 'latex', or 'plain'.
        """
        items_to_process = []
        if folder_id and folder_id in project.items:
            items_to_process = [folder_id]
        else:
            items_to_process = project.root_item_ids

        output_chunks = []

        def traverse(i_id: str, depth: int = 1):
            if i_id not in project.items:
                return
            item = project.items[i_id]

            if getattr(item, "is_unused", False):
                return
            if item.type == "trash":
                return

            if item.type == "folder":
                # Render Chapter / Section Heading
                if target_format == "latex":
                    if depth == 1:
                        output_chunks.append(f"\\chapter{{{item.title}}}\n")
                    else:
                        output_chunks.append(f"\\section{{{item.title}}}\n")
                elif target_format == "markdown":
                    h_level = min(6, depth)
                    output_chunks.append(f"{'#' * h_level} {item.title}\n")
                else:
                    output_chunks.append(f"\n{item.title.upper()}\n{'=' * len(item.title)}\n")

                for child_id in item.children:
                    traverse(child_id, depth + 1)

            elif item.type == "text":
                text = project.get_text(item.id).strip()
                if text:
                    output_chunks.append(text)
                    if include_scene_breaks:
                        if target_format == "latex":
                            output_chunks.append("\n\\bigskip\\noindent\\centerline{* * *}\\bigskip\n")
                        else:
                            output_chunks.append(f"\n\n{scene_divider}\n\n")

        for root_id in items_to_process:
            traverse(root_id, depth=1)

        result = "\n".join(output_chunks).strip()
        # Clean trailing dividers
        if include_scene_breaks and scene_divider in result:
            result = re.sub(r'(\s*' + re.escape(scene_divider) + r'\s*)+$', '', result).strip()

        return result
