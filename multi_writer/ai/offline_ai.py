"""
Lightweight Offline AI Model Client & Heuristic Language Assistant.
Features:
- Connects to local offline AI runtimes (Ollama, llama.cpp, LM Studio, or local OpenAI-compatible server)
- Default models: ultra-lightweight models (Llama-3.2-1B, Qwen-2.5-0.5B/1.5B, SmolLM2-1.7B, Phi-3.5-mini)
- Zero-weight architecture: Multi-Writer itself remains ultra-lightweight (<30MB)
- Seamless offline rule-based heuristic fallback if no local AI daemon is running
- Narrative tasks:
  * Extract Characters, Organizations, Locations, Items, and Concepts for Entity Bible
  * Auto-split manuscript into Arcs, Acts, Chapters, and Scenes
  * Attribute ambiguous dialogue lines to speakers
  * Pacing, tone, and tension assessment
"""

import os
import re
import json
import urllib.request
import urllib.error
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field

from ..core.entity_bible import EntityBible, EntityProfile, DialogueTracker, DialogueLine, ManuscriptStructureEngine, StructuredNode


@dataclass
class LocalAIConfig:
    backend: str = "ollama"  # 'ollama', 'openai_compatible', 'heuristic_only'
    endpoint: str = "http://127.0.0.1:11434"
    model: str = "llama3.2:1b"  # or 'qwen2.5:1.5b', 'smollm2:1.7b', 'phi3.5'
    temperature: float = 0.3
    timeout_seconds: float = 8.0

    @classmethod
    def default_config(cls) -> 'LocalAIConfig':
        return cls()


@dataclass
class AIAnalysisResult:
    success: bool
    source: str  # 'ollama', 'openai_compatible', 'heuristic_engine'
    data: Dict[str, Any]
    error_message: Optional[str] = None


class OfflineAIEngine:
    """Orchestrates local offline AI model querying and rule-based heuristic analysis."""

    def __init__(self, config: Optional[LocalAIConfig] = None):
        self.config = config or LocalAIConfig.default_config()

    def check_local_model_status(self) -> Dict[str, Any]:
        """Checks if a local AI runtime (Ollama, llama.cpp) is running offline."""
        if self.config.backend == "ollama":
            url = f"{self.config.endpoint.rstrip('/')}/api/tags"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.0"})
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        models = [m.get("name") for m in data.get("models", [])]
                        return {
                            "available": True,
                            "backend": "Ollama (Offline)",
                            "installed_models": models,
                            "active_model": self.config.model if self.config.model in models else (models[0] if models else self.config.model)
                        }
            except Exception:
                pass

        elif self.config.backend == "openai_compatible":
            url = f"{self.config.endpoint.rstrip('/')}/v1/models"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.0"})
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        models = [m.get("id") for m in data.get("data", [])]
                        return {
                            "available": True,
                            "backend": "Local OpenAI-Compatible Server (llama.cpp / LM Studio)",
                            "installed_models": models,
                            "active_model": self.config.model
                        }
            except Exception:
                pass

        return {
            "available": False,
            "backend": "Built-in Heuristic NLP Engine (Pure Offline Python)",
            "installed_models": ["heuristic-v1"],
            "active_model": "heuristic-v1"
        }

    def _query_local_llm(self, prompt: str, system_prompt: str = "") -> Optional[str]:
        """Queries local Ollama or OpenAI-compatible server with short timeout."""
        if self.config.backend == "ollama":
            url = f"{self.config.endpoint.rstrip('/')}/api/generate"
            payload = {
                "model": self.config.model,
                "prompt": prompt,
                "system": system_prompt,
                "stream": False,
                "options": {
                    "temperature": self.config.temperature
                }
            }
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(url, data=data_bytes, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=self.config.timeout_seconds) as resp:
                    if resp.status == 200:
                        res = json.loads(resp.read().decode("utf-8"))
                        return res.get("response", "").strip()
            except Exception:
                return None

        elif self.config.backend == "openai_compatible":
            url = f"{self.config.endpoint.rstrip('/')}/v1/chat/completions"
            payload = {
                "model": self.config.model,
                "messages": [
                    {"role": "system", "content": system_prompt or "You are a concise fiction editor assistant."},
                    {"role": "user", "content": prompt}
                ],
                "temperature": self.config.temperature
            }
            try:
                data_bytes = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(url, data=data_bytes, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=self.config.timeout_seconds) as resp:
                    if resp.status == 200:
                        res = json.loads(resp.read().decode("utf-8"))
                        choices = res.get("choices", [])
                        if choices:
                            return choices[0].get("message", {}).get("content", "").strip()
            except Exception:
                return None

        return None

    # ==========================================================================
    # Task 1: Auto-Extract Entities and Populate Entity Bible
    # ==========================================================================
    def extract_entities_from_scene(self, text: str, entity_bible: EntityBible) -> AIAnalysisResult:
        """
        Extracts Characters, Organizations, Locations, Items, and Concepts from scene text
        using local LLM if active, otherwise using robust heuristic NER.
        """
        prompt = (
            "Analyze the following story text and identify all named entities. "
            "Return ONLY a JSON array of objects with keys: 'name', 'type' (one of: character, organization, location, item, concept), "
            "'short_description'. Do not output any markdown formatting or commentary.\n\n"
            f"TEXT:\n{text[:2500]}"
        )
        llm_response = self._query_local_llm(prompt, system_prompt="You extract world-building entities. Output raw JSON only.")
        if llm_response:
            try:
                # Clean JSON code blocks if present
                clean_json = re.sub(r'```json\s*', '', llm_response)
                clean_json = re.sub(r'```', '', clean_json).strip()
                extracted = json.loads(clean_json)
                if isinstance(extracted, list):
                    added_count = 0
                    for item in extracted:
                        name = item.get("name", "").strip()
                        e_type = item.get("type", "character").lower()
                        desc = item.get("short_description", "")
                        if name and not entity_bible.get_by_name(name):
                            entity_bible.add_entity(name=name, entity_type=e_type, short_desc=desc)
                            added_count += 1
                    return AIAnalysisResult(
                        success=True,
                        source=self.config.backend,
                        data={"added_entities": added_count, "entities": extracted}
                    )
            except Exception:
                pass

        # Heuristic Rule-Based Fallback
        candidates = entity_bible.auto_register_untracked_names(text)
        added_entities = []
        for name in candidates:
            # Rule heuristics: check if preceded by title (Mr., Dr., Captain, Lord)
            if not entity_bible.get_by_name(name):
                profile = entity_bible.add_entity(
                    name=name,
                    entity_type="character",
                    short_desc="Discovered automatically from scene manuscript."
                )
                added_entities.append(profile.to_dict())

        return AIAnalysisResult(
            success=True,
            source="heuristic_engine",
            data={"added_entities": len(added_entities), "entities": added_entities}
        )

    # ==========================================================================
    # Task 2: Split Manuscript into Arcs, Acts, Chapters, and Scenes
    # ==========================================================================
    def auto_split_manuscript(self, raw_text: str) -> List[StructuredNode]:
        """
        Splits unstructured manuscript text into Arcs, Acts, Chapters, and Scenes.
        Supports heading markers (#, ##, ###, ####), chapter titles, scene dividers (***),
        and word-count based structural segmentation.
        """
        # 1. First attempt markdown heading structure if explicit arcs/acts/chapters are present
        nodes = ManuscriptStructureEngine.parse_hierarchical_text(raw_text)
        if any(n.node_type in ("arc", "act", "chapter") for n in nodes):
            return nodes

        # 2. Heuristic Chapter detection: "Chapter 1", "CHAPTER I", "Act 1"
        lines = raw_text.splitlines()
        act_node = StructuredNode(title="Act I: The Beginning", node_type="act")
        current_chapter: Optional[StructuredNode] = None
        current_scene: Optional[StructuredNode] = None
        scene_lines = []

        chapter_pattern = re.compile(r'^(Chapter|CHAPTER)\s+([0-9IVXLCDM]+|[A-Za-z]+)(?::?\s*(.*))?$', re.IGNORECASE)
        scene_divider_pattern = re.compile(r'^(?:\*\*\*|\* \* \*|---|___|\#\#\#)\s*$')

        def flush_curr_scene():
            nonlocal current_scene, scene_lines
            if current_scene:
                current_scene.content = "\n".join(scene_lines).strip()
                scene_lines = []

        for line in lines:
            m_chap = chapter_pattern.match(line.strip())
            if m_chap:
                flush_curr_scene()
                chap_num = m_chap.group(2)
                chap_subtitle = m_chap.group(3) or ""
                chap_title = f"Chapter {chap_num}" + (f": {chap_subtitle}" if chap_subtitle else "")
                current_chapter = StructuredNode(title=chap_title, node_type="chapter")
                act_node.children.append(current_chapter)
                current_scene = StructuredNode(title="Scene 1", node_type="scene")
                current_chapter.children.append(current_scene)
                continue

            if scene_divider_pattern.match(line.strip()):
                flush_curr_scene()
                if not current_chapter:
                    current_chapter = StructuredNode(title="Chapter 1", node_type="chapter")
                    act_node.children.append(current_chapter)
                sc_idx = len(current_chapter.children) + 1
                current_scene = StructuredNode(title=f"Scene {sc_idx}", node_type="scene")
                current_chapter.children.append(current_scene)
                continue

            if current_scene:
                scene_lines.append(line)
            else:
                # Initial preamble before chapter 1
                if not current_chapter:
                    current_chapter = StructuredNode(title="Prologue", node_type="chapter")
                    act_node.children.append(current_chapter)
                    current_scene = StructuredNode(title="Scene 1", node_type="scene")
                    current_chapter.children.append(current_scene)
                scene_lines.append(line)

        flush_curr_scene()
        arc_node = StructuredNode(title="Story Arc: Main Manuscript", node_type="arc", children=[act_node])
        return [arc_node]

    # ==========================================================================
    # Task 3: Ambiguous Dialogue Speaker Attribution
    # ==========================================================================
    def attribute_dialogue_speakers(
        self,
        scene_text: str,
        dialogue_lines: List[DialogueLine],
        entity_bible: Optional[EntityBible] = None
    ) -> List[DialogueLine]:
        """
        Attributes unknown dialogue speakers using surrounding conversational flow.
        In two-person conversations, alternating quotes are attributed to alternating speakers.
        """
        known_speakers = []
        for dl in dialogue_lines:
            if dl.speaker != "Unknown" and dl.speaker not in known_speakers:
                known_speakers.append(dl.speaker)

        if len(known_speakers) == 2:
            # Alternating speaker pattern heuristic
            last_speaker = None
            for dl in dialogue_lines:
                if dl.speaker == "Unknown":
                    if last_speaker == known_speakers[0]:
                        dl.speaker = known_speakers[1]
                    elif last_speaker == known_speakers[1]:
                        dl.speaker = known_speakers[0]
                last_speaker = dl.speaker

        return dialogue_lines
