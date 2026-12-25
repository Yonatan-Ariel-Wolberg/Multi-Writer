"""
Multi-Writer — PersonaIndex: Entity Bible, Dialogue Tracker & Hierarchy Engine
==============================================================================
Module:       multi_writer.core.entity_bible
Layer:        Core — PersonaIndex / BookSpine
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; integrates with `core.recovery.atomic_write`

Purpose:
    Implements PersonaIndex's four offline narrative-intelligence subsystems:
    (1) `EntityBible` for character/location/item profiles and alias-aware
    occurrence counting, (2) `DialogueTracker` for multi-style quote extraction
    and speaker attribution, (3) `ManuscriptStructureEngine` for 4-tier
    Arc/Act/Chapter/Scene parsing, and (4) `LocalSystemLanguageManager` for
    local OS dictionary discovery.

Security & Rootless Invariants:
    - Strictly offline pure-stdlib engine; persists `world_bible.json`
      atomically via AnchorWAL `atomic_write`.
    - Longest-first non-word-boundary regex alternation prevents double-counting
      overlapping entity aliases; structural parsing preserves preamble prose.

Key Exports:
    - `EntityProfile`, `EntityBible`, `DialogueLine`, `DialogueTracker`,
      `StructuredNode`, `ManuscriptStructureEngine`, `LocalSystemLanguageManager`
"""

import os
import re
import json
import glob
import time
import uuid
import logging
from typing import List, Dict, Any, Optional, Tuple, Set
from dataclasses import dataclass, field, asdict

from .recovery import atomic_write

logger = logging.getLogger(__name__)


# ==============================================================================
# 1. World-Building Entity Profiles (Scrivener & yWriter Supercharged)
# ==============================================================================

@dataclass
class EntityProfile:
    id: str
    name: str
    entity_type: str  # 'character', 'organization', 'location', 'item', 'concept'
    aliases: List[str] = field(default_factory=list)
    short_description: str = ""
    detailed_notes: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    occurrence_count: int = 0
    scenes_present: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'EntityProfile':
        return cls(**data)


class EntityBible:
    """Project-wide encyclopedia and dictionary for characters, orgs, items, locations, and concepts."""

    def __init__(self, project_path: Optional[str] = None):
        self.project_path = project_path
        self.entities: Dict[str, EntityProfile] = {}
        self.load()

    def add_entity(
        self,
        name: str,
        entity_type: str,
        aliases: Optional[List[str]] = None,
        short_desc: str = "",
        notes: str = "",
        attributes: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
        entity_id: Optional[str] = None
    ) -> EntityProfile:
        slug = re.sub(r'[^a-z0-9_]+', '_', name.lower().strip()).strip('_') or "entity"
        e_id = entity_id or f"{entity_type}_{slug}_{uuid.uuid4().hex[:8]}"
        profile = EntityProfile(
            id=e_id,
            name=name,
            entity_type=entity_type,
            aliases=list(aliases) if aliases else [],
            short_description=short_desc,
            detailed_notes=notes,
            attributes=dict(attributes) if attributes else {},
            tags=list(tags) if tags else []
        )
        self.entities[e_id] = profile
        self.save()
        return profile

    def update_entity(self, entity_id: str, **kwargs) -> Optional[EntityProfile]:
        if entity_id not in self.entities:
            return None
        profile = self.entities[entity_id]
        for k, v in kwargs.items():
            if hasattr(profile, k):
                setattr(profile, k, v)
        self.save()
        return profile

    def remove_entity(self, entity_id: str) -> bool:
        if entity_id in self.entities:
            del self.entities[entity_id]
            self.save()
            return True
        return False

    def get_by_name(self, name: str) -> Optional[EntityProfile]:
        name_lower = name.strip().lower()
        for ent in self.entities.values():
            if ent.name.lower() == name_lower:
                return ent
            for a in ent.aliases:
                if a.lower() == name_lower:
                    return ent
        return None

    def get_by_type(self, entity_type: str) -> List[EntityProfile]:
        return [e for e in self.entities.values() if e.entity_type == entity_type]

    def scan_manuscript_occurrences(
        self,
        text: str,
        scene_title: str = "",
        reset: bool = True
    ) -> Dict[str, int]:
        """
        Scans manuscript text to count occurrences and register presence.
        Uses a single longest-first alternation regex per entity so overlapping
        name + alias spans (e.g. 'Alex Vance' and alias 'Vance') are NEVER double-counted.
        Resets counts before scanning by default (pass reset=False to accumulate across scenes).
        """
        counts: Dict[str, int] = {}
        for ent in self.entities.values():
            raw_terms = [ent.name] + list(ent.aliases)
            # Deduplicate case-insensitively and sort longest-first so full names win over sub-aliases
            seen_lower: Set[str] = set()
            clean_terms: List[str] = []
            for nm in sorted((t.strip() for t in raw_terms if t and t.strip()), key=len, reverse=True):
                low = nm.lower()
                if low not in seen_lower:
                    seen_lower.add(low)
                    clean_terms.append(nm)

            total_matches = 0
            if clean_terms:
                # Non-word lookarounds handle punctuation-adjacent aliases safely where \b can fail
                pattern = r'(?<!\w)(?:' + '|'.join(re.escape(nm) for nm in clean_terms) + r')(?!\w)'
                total_matches = len(re.findall(pattern, text, re.IGNORECASE))

            if reset:
                ent.occurrence_count = total_matches
                ent.scenes_present = [scene_title] if (total_matches > 0 and scene_title) else []
            else:
                ent.occurrence_count += total_matches
                if total_matches > 0 and scene_title and scene_title not in ent.scenes_present:
                    ent.scenes_present.append(scene_title)

            if total_matches > 0:
                counts[ent.name] = total_matches

        self.save()
        return counts

    scan_occurrences = scan_manuscript_occurrences

    def auto_register_untracked_names(self, text: str) -> List[str]:
        """Heuristic NER to identify capitalized character/entity candidates."""
        sentences = re.split(r'[.!?]\s+', text)
        candidates = set()
        stop_words = {
            "The", "A", "An", "In", "On", "At", "To", "For", "With", "By",
            "He", "She", "They", "It", "We", "You", "I", "Chapter", "Act", "Scene"
        }

        for s in sentences:
            words = s.strip().split()
            if len(words) <= 1:
                continue
            for w in words[1:]:
                clean_w = re.sub(r'[^a-zA-Z]', '', w)
                if len(clean_w) > 2 and clean_w[0].isupper() and clean_w not in stop_words:
                    candidates.add(clean_w)

        existing = {e.name.lower() for e in self.entities.values()}
        for e in self.entities.values():
            existing.update(a.lower() for a in e.aliases)

        return [c for c in sorted(candidates) if c.lower() not in existing]

    def save(self):
        if not self.project_path:
            return
        os.makedirs(self.project_path, exist_ok=True)
        file_path = os.path.join(self.project_path, "world_bible.json")
        payload = json.dumps([e.to_dict() for e in self.entities.values()], indent=2, ensure_ascii=False)
        atomic_write(file_path, payload)

    def load(self):
        if not self.project_path:
            return
        file_path = os.path.join(self.project_path, "world_bible.json")
        if not os.path.isfile(file_path):
            return
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                self.entities = {d["id"]: EntityProfile.from_dict(d) for d in data}
        except Exception as exc:
            logger.warning("Failed to load world_bible.json from %s: %s", file_path, exc)
            self.entities = {}


# ==============================================================================
# 2. Dialogue Tracker & Speaker Attribution Engine
# ==============================================================================

@dataclass
class DialogueLine:
    speaker: str
    quote: str
    speech_tag: str
    line_number: int
    word_count: int
    char_count: int


class DialogueTracker:
    """Parses, attributes, and analyzes dialogue across manuscript scenes."""

    SPEECH_VERBS = [
        "said", "asked", "replied", "whispered", "shouted", "muttered", "murmured",
        "cried", "yelled", "answered", "exclaimed", "snapped", "barked", "growled",
        "hissed", "sighed", "gasped", "breathed", "demanded", "inquired", "observed",
        "remarked", "noted", "added", "continued", "concluded", "warned", "threatened"
    ]

    @classmethod
    def extract_dialogue(cls, text: str, entity_bible: Optional[EntityBible] = None) -> List[DialogueLine]:
        """Extracts dialogue quotes (double, curly, guillemet, or single-quoted) and attributes speakers."""
        lines: List[DialogueLine] = []
        # Matches double quotes, curly quotes, guillemets, or single-quoted speech (avoiding contractions like don't)
        pattern = re.compile(
            r'([“"«])([^”"»\n]+)([”"»])|(?:(?<=^)|(?<=[\s(\[]))([‘\'])([^’\'\n]{2,})([’\'])(?=$|[\s.,!?;:\])])'
        )

        known_characters: List[str] = []
        if entity_bible:
            for char in entity_bible.get_by_type("character"):
                known_characters.append(char.name)
                known_characters.extend(char.aliases)
        # Sort longest-first so multi-word character names match before shorter surnames/aliases
        known_characters.sort(key=len, reverse=True)

        text_lines = text.splitlines()
        for line_idx, raw_line in enumerate(text_lines, start=1):
            matches = list(pattern.finditer(raw_line))
            for match_idx, m in enumerate(matches):
                quote = (m.group(2) if m.group(2) is not None else m.group(5) or "").strip()
                if not quote:
                    continue

                # Restrict attribution context to spans between adjacent quotes on the same line
                prev_end = matches[match_idx - 1].end() if match_idx > 0 else 0
                next_start = matches[match_idx + 1].start() if match_idx + 1 < len(matches) else len(raw_line)
                between_prev = raw_line[prev_end:m.start()].strip()
                between_next = raw_line[m.end():next_start].strip()

                # Keep immediate prefix sentence fragment, plus preserve preceding action beat sentence as fallback
                preceding_action_beat = ""
                if any(p in between_prev for p in ['.', '!', '?']):
                    parts = [p.strip() for p in re.split(r'[.!?]+', between_prev)]
                    prefix = parts[-1] if parts else ""
                    non_empty = [p for p in parts if p]
                    if non_empty:
                        preceding_action_beat = non_empty[-1]
                else:
                    prefix = between_prev

                if any(p in between_next for p in ['.', '!', '?']):
                    parts = re.split(r'[.!?]\s*', between_next)
                    suffix = parts[0].strip()
                else:
                    suffix = between_next

                context = f"{prefix} {suffix}".strip()

                speaker = "Unknown"
                speech_tag = ""

                # 1. Explicit speech verb regex: "said Arthur" or "Arthur said"
                verb_alt = '|'.join(cls.SPEECH_VERBS)
                m_verb = re.search(rf'\b({verb_alt})\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)', context)
                if m_verb:
                    speech_tag = m_verb.group(1)
                    speaker = m_verb.group(2)
                else:
                    m_verb_rev = re.search(rf'\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+({verb_alt})\b', context)
                    if m_verb_rev:
                        speaker = m_verb_rev.group(1)
                        speech_tag = m_verb_rev.group(2)

                # 2. Check known characters in immediate context, then preceding action beat
                if speaker == "Unknown":
                    for search_span in (context, preceding_action_beat):
                        if not search_span:
                            continue
                        for char_name in known_characters:
                            if re.search(r'\b' + re.escape(char_name) + r'\b', search_span, re.IGNORECASE):
                                speaker = char_name
                                break
                        if speaker != "Unknown":
                            break

                # 3. Canonicalize speaker name via entity bible
                if entity_bible and speaker != "Unknown":
                    canonical = entity_bible.get_by_name(speaker)
                    if canonical:
                        speaker = canonical.name

                words = len(quote.split())
                lines.append(DialogueLine(
                    speaker=speaker,
                    quote=quote,
                    speech_tag=speech_tag,
                    line_number=line_idx,
                    word_count=words,
                    char_count=len(quote)
                ))

        return lines

    @classmethod
    def analyze_dialogue_balance(cls, dialogue_lines: List[DialogueLine], total_manuscript_words: int) -> Dict[str, Any]:
        """Computes dialogue metrics: speaker word counts, shares, and dialogue-to-narrative ratio."""
        speaker_words: Dict[str, int] = {}
        speaker_lines: Dict[str, int] = {}
        total_dialogue_words = sum(dl.word_count for dl in dialogue_lines)

        for dl in dialogue_lines:
            speaker_words[dl.speaker] = speaker_words.get(dl.speaker, 0) + dl.word_count
            speaker_lines[dl.speaker] = speaker_lines.get(dl.speaker, 0) + 1

        dialogue_ratio = (total_dialogue_words / total_manuscript_words) if total_manuscript_words > 0 else 0.0

        return {
            "total_dialogue_lines": len(dialogue_lines),
            "total_dialogue_words": total_dialogue_words,
            "dialogue_percentage": dialogue_ratio * 100.0,
            "speaker_word_counts": speaker_words,
            "speaker_line_counts": speaker_lines
        }


# ==============================================================================
# 3. Manuscript Structural Hierarchy Engine (Arcs -> Acts -> Chapters -> Scenes)
# ==============================================================================

@dataclass
class StructuredNode:
    title: str
    node_type: str  # 'arc', 'act', 'chapter', 'scene'
    content: str = ""
    synopsis: str = ""
    pov_character: str = ""
    tension_rating: int = 5
    children: List['StructuredNode'] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["children"] = [c.to_dict() if isinstance(c, StructuredNode) else c for c in self.children]
        return d


class ManuscriptStructureEngine:
    """Parses and organizes raw text into Arcs, Acts, Chapters, and Scenes without dropping preamble prose."""

    @classmethod
    def parse_hierarchical_text(cls, text: str) -> List[StructuredNode]:
        """
        Parses Markdown or standard book manuscript text by headings into a 4-tier tree:
        Level 1 (#): Story Arc
        Level 2 (##): Act
        Level 3 (###): Chapter
        Level 4 (####): Scene
        """
        lines = text.splitlines()
        root_nodes: List[StructuredNode] = []
        cur_arc: Optional[StructuredNode] = None
        cur_act: Optional[StructuredNode] = None
        cur_chapter: Optional[StructuredNode] = None
        cur_scene: Optional[StructuredNode] = None
        scene_content_lines: List[str] = []

        def flush_scene():
            nonlocal cur_scene, scene_content_lines
            if cur_scene:
                cur_scene.content = "\n".join(scene_content_lines).strip()
                scene_content_lines = []

        for line in lines:
            if line.startswith("# ") and not line.startswith("## "):
                flush_scene()
                cur_arc = StructuredNode(title=line[2:].strip(), node_type="arc")
                root_nodes.append(cur_arc)
                cur_act = None
                cur_chapter = None
                cur_scene = None

            elif line.startswith("## ") and not line.startswith("### "):
                flush_scene()
                cur_act = StructuredNode(title=line[3:].strip(), node_type="act")
                if cur_arc:
                    cur_arc.children.append(cur_act)
                else:
                    root_nodes.append(cur_act)
                cur_chapter = None
                cur_scene = None

            elif line.startswith("### ") and not line.startswith("#### "):
                flush_scene()
                cur_chapter = StructuredNode(title=line[4:].strip(), node_type="chapter")
                target_parent = cur_act or cur_arc
                if target_parent:
                    target_parent.children.append(cur_chapter)
                else:
                    root_nodes.append(cur_chapter)
                cur_scene = None

            elif line.startswith("#### ") or line.strip() in ("***", "* * *", "---"):
                flush_scene()
                title = line[5:].strip() if line.startswith("#### ") else f"Scene {len(cur_chapter.children)+1 if cur_chapter else 1}"
                cur_scene = StructuredNode(title=title, node_type="scene")
                target_parent = cur_chapter or cur_act or cur_arc
                if target_parent:
                    target_parent.children.append(cur_scene)
                else:
                    root_nodes.append(cur_scene)
            else:
                if cur_scene:
                    scene_content_lines.append(line)
                elif cur_chapter:
                    if line.strip():
                        cur_scene = StructuredNode(title="Scene 1", node_type="scene")
                        cur_chapter.children.append(cur_scene)
                        scene_content_lines.append(line)
                elif line.strip():
                    # Preserve prose occurring before any heading or directly under an Arc/Act
                    cur_scene = StructuredNode(title="Opening", node_type="scene")
                    target_parent = cur_act or cur_arc
                    if target_parent:
                        target_parent.children.append(cur_scene)
                    else:
                        root_nodes.append(cur_scene)
                    scene_content_lines.append(line)

        flush_scene()
        return root_nodes

    @classmethod
    def apply_structure_to_project(cls, project: Any, root_nodes: List[StructuredNode]):
        """Creates folders and text items directly inside a MultiWriterProject."""
        manuscript_id = None
        for it in project.items.values():
            if getattr(it, "title", "") == "Manuscript":
                manuscript_id = it.id
                break

        def add_recursive(node: StructuredNode, parent_id: Optional[str]):
            item_type = "text" if node.node_type == "scene" else "folder"
            item = project.add_item(
                title=node.title,
                item_type=item_type,
                parent_id=parent_id,
                synopsis=node.synopsis,
                pov_character=node.pov_character,
                tension_rating=node.tension_rating
            )
            if node.content:
                project.save_text(item.id, node.content)
            for ch in node.children:
                add_recursive(ch, item.id)

        for n in root_nodes:
            add_recursive(n, manuscript_id)


# ==============================================================================
# 4. Local System Language Packs & Proofing Dictionary Manager
# ==============================================================================

class LocalSystemLanguageManager:
    """
    Scans language packs and proofing dictionaries installed on the local computer:
    - Microsoft Windows Spellcheck (%LOCALAPPDATA%\\Microsoft\\Spelling)
    - Linux Hunspell / Myspell system dictionaries
    - macOS Spelling dictionaries (excluding binary .dat metadata files)
    """

    @classmethod
    def detect_installed_languages(cls) -> List[Dict[str, str]]:
        """Scans the local operating system for installed language packs."""
        installed: List[Dict[str, str]] = []
        seen_tags = set()

        # 1. Windows Microsoft Spelling location
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            ms_spelling_dir = os.path.join(local_app_data, "Microsoft", "Spelling")
            if os.path.isdir(ms_spelling_dir):
                for lang_folder in os.listdir(ms_spelling_dir):
                    fpath = os.path.join(ms_spelling_dir, lang_folder)
                    if os.path.isdir(fpath) and lang_folder not in seen_tags:
                        seen_tags.add(lang_folder)
                        installed.append({
                            "tag": lang_folder,
                            "source": "Microsoft Windows Language Pack",
                            "path": fpath
                        })

        # 2. Linux Hunspell / Myspell directories
        for d in ["/usr/share/hunspell", "/usr/share/myspell", "/var/lib/dictionaries-common/hunspell"]:
            if os.path.isdir(d):
                for dic_file in glob.glob(os.path.join(d, "*.dic")):
                    lang_name = os.path.splitext(os.path.basename(dic_file))[0]
                    if lang_name not in seen_tags:
                        seen_tags.add(lang_name)
                        installed.append({
                            "tag": lang_name,
                            "source": "System Hunspell Dictionary",
                            "path": dic_file
                        })

        # 3. macOS Spelling dictionaries (filter out binary .dat / system files like dynamic-counts.dat)
        macos_spelling = os.path.expanduser("~/Library/Spelling")
        if os.path.isdir(macos_spelling):
            for fname in os.listdir(macos_spelling):
                if fname.startswith(".") or fname.endswith((".dat", ".plist", ".db")):
                    continue
                base, ext = os.path.splitext(fname)
                # Require BCP-47-like locale stems to exclude auxiliary macOS metadata files
                if ext.lower() in (".dic", "") and re.fullmatch(r'[a-zA-Z]{2,3}(?:[_-][a-zA-Z0-9]{2,4})?', base):
                    if base not in seen_tags:
                        seen_tags.add(base)
                        installed.append({
                            "tag": base,
                            "source": "macOS User Spelling",
                            "path": os.path.join(macos_spelling, fname)
                        })

        if not installed:
            installed.append({"tag": "en-US", "source": "Built-in English (United States)", "path": "internal"})
            installed.append({"tag": "en-GB", "source": "Built-in English (United Kingdom)", "path": "internal"})

        return installed
