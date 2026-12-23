"""
Multi-Writer — Chapter & Scene Decomposition and Compilation Engine
======================================================================
Module:       multi_writer.core.chapter_scene_manager
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (integrates with multi_writer.core.project)

Purpose:
    Handles structural decomposition and reassembly of manuscripts across
    Markdown, plain-text novel, and Overleaf LaTeX formats. Supports splitting
    monolithic text into Binder chapters/scenes, subset-safe scene merging,
    multi-file LaTeX chapter splitting with balanced-brace parsing, and full
    manuscript compilation excluding Trash and unused items.

Key Invariants & Design Notes:
    - Scene boundary patterns evaluate headings before horizontal-rule dividers
      so named scene headings are never shadowed by divider regexes.
    - Dramatic metadata extraction (`POV`, `Goal`, `Conflict`, `Outcome`,
      `Tension`) inspects only structured metadata lines (`>`, `<!--`, bullets,
      or standalone `Key: Value`) to prevent false matches inside prose.
    - `merge_scenes_into_chapter()` distinguishes full merges (folder -> text)
      from subset merges (preserving unselected sibling scenes without orphans).
"""

import re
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

    # Chapter heading regex patterns: (pattern, extract_full_line_flag)
    CHAPTER_PATTERNS = [
        re.compile(r'^(?:#|##)\s*(Chapter\s+[\w\d]+(?:\s*[:\-–—]\s*.*)?|Prologue(?:\s*[:\-–—]\s*.*)?|Epilogue(?:\s*[:\-–—]\s*.*)?|Act\s+[\w\d]+.*|Part\s+[\w\d]+.*)$', re.IGNORECASE | re.MULTILINE),
        re.compile(r'^((?:CHAPTER|Chapter)\s+(?:[0-9]+|[IVXLCDM]+)(?:\s*[:\-–—]\s*.*)?)$', re.MULTILINE),
        re.compile(r'^((?:PROLOGUE|Prologue|EPILOGUE|Epilogue)\b(?:\s*[:\-–—]\s*.*)?)$', re.MULTILINE),
        re.compile(r'^\\chapter\*?\{(.+)\}\s*$', re.MULTILINE),
        re.compile(r'^\\part\*?\{(.+)\}\s*$', re.MULTILINE),
    ]

    # Scene boundary regex patterns: headings BEFORE plain dividers so headings are NEVER shadowed!
    SCENE_PATTERNS = [
        re.compile(r'^(?:###|####)\s+(.+?)\s*$', re.MULTILINE),
        re.compile(r'^\s*(?:\*\s*\*\s*\*|—\s*—\s*—|\-{3,})\s*$', re.MULTILINE),
        re.compile(r'^\\section\*?\{(.+)\}\s*$', re.MULTILINE),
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
                if m.lastindex:
                    val = m.group(1)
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
        """
        Extracts dramatic metadata ONLY from structured metadata annotation lines
        (blockquotes `>`, bullet items `-`/`*`, HTML comments `<!--`, or standalone
        key:value header lines) so normal narrative prose is never misparsed.
        """
        pov = ""
        goal = ""
        conflict = ""
        outcome = ""
        tension = 5

        structured_lines: List[str] = []
        for raw_line in content.splitlines():
            s = raw_line.strip()
            if not s:
                continue
            # Accept blockquote lines (> POV: ...), HTML comments, markdown list metadata, or pure key:value metadata lines
            if (
                s.startswith((">", "<!--", "- **", "* **", "%"))
                or re.match(r'^(?:\*\*)?(?:POV|Goal|Conflict|Outcome|Tension)(?:\*\*)?\s*[:=]', s, re.IGNORECASE)
            ):
                # Strip leading blockquote/comment markers
                cleaned = re.sub(r'^(?:>|<!--|[-*]|%)\s*', '', s)
                cleaned = re.sub(r'-->$', '', cleaned).strip()
                cleaned = cleaned.replace("**", "")
                structured_lines.append(cleaned)

        meta_block = "\n".join(structured_lines)
        if not meta_block:
            return pov, goal, conflict, outcome, tension

        m_pov = re.search(r'(?:^|[|\n])\s*(?:POV|pov)\s*[:=]\s*([^\n|]+)', meta_block)
        if m_pov:
            pov = m_pov.group(1).strip()

        m_goal = re.search(r'(?:^|[|\n])\s*(?:Goal|goal)\s*[:=]\s*([^\n|]+)', meta_block)
        if m_goal:
            goal = m_goal.group(1).strip()

        m_conf = re.search(r'(?:^|[|\n])\s*(?:Conflict|conflict)\s*[:=]\s*([^\n|]+)', meta_block)
        if m_conf:
            conflict = m_conf.group(1).strip()

        m_out = re.search(r'(?:^|[|\n])\s*(?:Outcome|outcome)\s*[:=]\s*([^\n|]+)', meta_block)
        if m_out:
            outcome = m_out.group(1).strip()

        m_ten = re.search(r'(?:^|[|\n])\s*(?:Tension|tension)\s*[:=]\s*(-?\d+(?:\.\d+)?)', meta_block)
        if m_ten:
            try:
                tension = max(1, min(10, int(round(float(m_ten.group(1))))))
            except ValueError:
                pass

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
        parent_id = None
        for it_id, it in project.items.items():
            if it.type == "folder" and it.title.lower() == manuscript_folder_title.lower():
                parent_id = it_id
                break

        if not parent_id:
            m_folder = project.add_item(title=manuscript_folder_title, item_type="folder")
            parent_id = m_folder.id

        if clear_existing:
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

        raw_parts = re.split(delimiter, full_text)
        parts = [p.strip() for p in raw_parts if p.strip()]

        if not parts:
            parts = [full_text.strip()]

        # Create and save all child scenes BEFORE clearing chapter_item text so failures never lose prose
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

        chapter_item.type = "folder"
        project.save_text(chapter_item_id, "")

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
        Recombines child text scenes in a chapter folder.
        - Filters candidates strictly to `type == "text"` items so nested chapter/part
          sub-folders are NEVER deleted!
        - If ALL children of the folder are merged text scenes (no sub-folders or unselected
          siblings remain), converts the chapter folder into a single text item.
        - If only a SUBSET of children are merged (or nested sub-folders remain), keeps the
          chapter as a folder, merges the selected text scenes into the first selected scene,
          and preserves all unselected children and nested sub-folders untouched.
        """
        if chapter_folder_id not in project.items:
            raise KeyError(f"Folder not found: {chapter_folder_id}")

        folder_item = project.items[chapter_folder_id]
        raw_candidates = scene_ids if scene_ids is not None else list(folder_item.children)
        target_scenes = [
            sid for sid in dict.fromkeys(raw_candidates)
            if sid in project.items
            and sid != folder_item.id
            and project.items[sid].type == "text"
        ]
        if not target_scenes:
            return folder_item

        target_set = set(target_scenes)
        remaining_children = [cid for cid in folder_item.children if cid not in target_set]

        texts = []
        for sid in target_scenes:
            sc_text = project.get_text(sid).strip()
            if sc_text:
                texts.append(sc_text)
        combined = divider.join(texts)

        if not remaining_children:
            # Full merge: fold all scenes into the chapter item itself
            folder_item.type = "text"
            folder_item.children = []
            project.save_text(folder_item.id, combined)

            for sid in target_scenes:
                if sid in project.items and sid != folder_item.id:
                    project.delete_item(sid, permanent=True)

            project.mark_dirty()
            project.save()
            return folder_item
        else:
            # Subset merge: preserve folder & unselected children, merge subset into primary scene
            primary_id = target_scenes[0]
            primary_item = project.items[primary_id]
            project.save_text(primary_id, combined)

            for sid in target_scenes[1:]:
                if sid in project.items and sid != primary_id:
                    project.delete_item(sid, permanent=True)

            project.mark_dirty()
            project.save()
            return primary_item

    # -------------------------------------------------------------------------
    # Overleaf LaTeX Multi-Chapter Support
    # -------------------------------------------------------------------------
    @staticmethod
    def _extract_braced_arg(text: str, open_brace_idx: int) -> Tuple[str, int]:
        """Extracts balanced {...} content supporting arbitrary nested braces."""
        if open_brace_idx >= len(text) or text[open_brace_idx] != "{":
            return "", open_brace_idx
        # Balanced brace scanner avoids naive regex truncation on nested commands like \chapter{A \emph{B}}
        depth = 0
        i = open_brace_idx
        while i < len(text):
            ch = text[i]
            # Skip escaped characters (\{, \}, \\) so literal braces do not affect nesting depth
            if ch == "\\" and i + 1 < len(text):
                i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[open_brace_idx + 1:i], i + 1
            i += 1
        return text[open_brace_idx + 1:], len(text)

    @classmethod
    def split_latex_into_chapters(cls, latex_master_text: str) -> Dict[str, Any]:
        """
        Splits a monolithic LaTeX document into a Master preamble, frontmatter,
        individual Chapter .tex files (supporting nested braces & deduplicated slugs),
        and postamble, while ignoring commented-out LaTeX commands.
        """
        lines = latex_master_text.splitlines()

        preamble_lines = []
        body_lines = []
        postamble_lines = []

        in_preamble = True
        in_postamble = False

        def _strip_tex_comment(ln: str) -> str:
            # Strip unescaped % comments
            return re.sub(r'(?<!\\)%.*$', '', ln)

        for line in lines:
            code_part = _strip_tex_comment(line)
            if in_preamble:
                preamble_lines.append(line)
                if "\\begin{document}" in code_part:
                    in_preamble = False
            elif not in_postamble and "\\end{document}" in code_part:
                in_postamble = True
                postamble_lines.append(line)
            elif in_postamble:
                postamble_lines.append(line)
            else:
                body_lines.append(line)

        preamble = "\n".join(preamble_lines)
        body = "\n".join(body_lines)
        postamble = "\n".join(postamble_lines)

        # Find all non-commented \chapter{...} or \chapter*{...} starts
        chap_starts: List[Tuple[int, str]] = []
        for m in re.finditer(r'(?m)^[^%\n]*?(\\chapter\*?\{)', body):
            cmd_start = m.start(1)
            brace_idx = m.end(1) - 1
            title, _ = cls._extract_braced_arg(body, brace_idx)
            chap_starts.append((cmd_start, title.strip()))

        chapters: List[Dict[str, str]] = []
        used_filenames: Dict[str, int] = {}

        if not chap_starts:
            frontmatter = body.strip()
        else:
            frontmatter = body[:chap_starts[0][0]].strip()
            for idx, (start_pos, title) in enumerate(chap_starts):
                end_pos = chap_starts[idx + 1][0] if idx + 1 < len(chap_starts) else len(body)
                chunk = body[start_pos:end_pos].strip()
                plain_title = re.sub(r'\\[a-zA-Z]+\*?\{([^}]*)\}', r'\1', title)
                safe_slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', plain_title).strip('_').lower() or f"ch_{idx + 1}"
                base_fname = f"chapter_{safe_slug}"
                # Deduplicate colliding chapter slugs (e.g. repeated "Interlude") with numeric suffixes
                count = used_filenames.get(base_fname, 0) + 1
                used_filenames[base_fname] = count
                filename = f"{base_fname}.tex" if count == 1 else f"{base_fname}_{count}.tex"
                chapters.append({
                    "title": title,
                    "filename": filename,
                    "content": chunk,
                })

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
        Compiles the manuscript hierarchy (Chapters -> Scenes) into a finished document string.
        Supports target_format: 'markdown', 'latex', or 'plain'.
        Excludes Trash, unused scenes, and non-manuscript world-bible folders when compiling roots.
        """
        if folder_id and folder_id in project.items:
            items_to_process = [folder_id]
        else:
            # Prefer Manuscript/Draft/Paper Draft root if present; otherwise skip entity/trash folders
            manuscript_roots = [
                rid for rid in project.root_item_ids
                if rid in project.items
                and project.items[rid].type == "folder"
                and project.items[rid].title.strip().lower() in ("manuscript", "draft", "novel", "paper draft")
            ]
            if manuscript_roots:
                items_to_process = manuscript_roots
            else:
                items_to_process = [
                    rid for rid in project.root_item_ids
                    if rid in project.items and project.items[rid].type not in ("trash", "character", "location", "research")
                ]

        output_chunks: List[str] = []
        latex_break = "\n\\bigskip\\noindent\\centerline{* * *}\\bigskip\n"

        def has_compilable_text(i_id: str) -> bool:
            if i_id not in project.items:
                return False
            it = project.items[i_id]
            if getattr(it, "is_unused", False) or it.type in ("trash", "character", "location", "research"):
                return False
            if it.type == "text":
                return bool(project.get_text(it.id).strip())
            if it.type == "folder":
                return any(has_compilable_text(c) for c in it.children)
            return False

        def traverse(i_id: str, depth: int = 1):
            if i_id not in project.items:
                return
            item = project.items[i_id]

            if getattr(item, "is_unused", False):
                return
            if item.type in ("trash", "character", "location", "research"):
                return

            if item.type == "folder":
                # Suppress empty chapter/folder headings when all child scenes are blank or marked unused
                if not has_compilable_text(i_id):
                    return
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
                            output_chunks.append(latex_break)
                        else:
                            output_chunks.append(f"\n\n{scene_divider}\n\n")

        for root_id in items_to_process:
            traverse(root_id, depth=1)

        result = "\n".join(output_chunks).strip()
        if include_scene_breaks:
            if target_format == "latex":
                result = re.sub(r'(?:\s*\\bigskip\\noindent\\centerline\{\* \* \*\}\\bigskip\s*)+$', '', result).strip()
            elif scene_divider in result:
                result = re.sub(r'(\s*' + re.escape(scene_divider) + r'\s*)+$', '', result).strip()

        return result
