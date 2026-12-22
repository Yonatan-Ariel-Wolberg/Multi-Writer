"""
Lightweight Offline AI Model Client & Heuristic Language Assistant.
Features:
- Connects ONLY to validated loopback/localhost local AI runtimes (Ollama, llama.cpp, LM Studio)
  by default (strictly blocking file:// and SSRF to non-loopback hosts).
- Sliding-window chunking for long manuscripts (no silent 2,500-character truncation).
- Seamless offline rule-based heuristic fallback when no local AI daemon is running.
- Narrative tasks:
  * Extract Characters, Organizations, Locations, Items, and Concepts for Entity Bible
  * Auto-split manuscript into Arcs, Acts, Chapters, and Scenes
  * Attribute ambiguous dialogue lines to speakers
"""

import re
import json
import ipaddress
import urllib.parse
import urllib.request
import urllib.error
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from ..core.entity_bible import (
    EntityBible, EntityProfile, DialogueTracker, DialogueLine,
    ManuscriptStructureEngine, StructuredNode
)
from ..core.security import SecurityError


@dataclass
class LocalAIConfig:
    backend: str = "ollama"  # 'ollama', 'openai_compatible', 'heuristic_only'
    endpoint: str = "http://127.0.0.1:11434"
    model: str = "llama3.2:1b"
    temperature: float = 0.3
    timeout_seconds: float = 30.0
    allow_remote: bool = False
    max_chunk_chars: int = 2500
    chunk_overlap_chars: int = 200
    max_chunks: int = 20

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
    """Orchestrates validated localhost-only AI model querying and pure-Python heuristic analysis."""

    def __init__(self, config: Optional[LocalAIConfig] = None):
        self.config = config or LocalAIConfig.default_config()

    @staticmethod
    def validate_endpoint_url(endpoint: str, allow_remote: bool = False) -> str:
        """
        Validates the AI server endpoint URL:
        - Strictly requires 'http' or 'https' scheme (blocks file://, ftp://, data://, gopher://, etc.).
        - Requires a loopback hostname ('localhost', '127.0.0.1', '::1', or any 127.0.0.0/8 loopback IP)
          unless allow_remote=True is explicitly enabled.
        Raises SecurityError on any violation.
        """
        if not endpoint or not isinstance(endpoint, str):
            raise SecurityError("AI endpoint URL must be a non-empty string.")

        parsed = urllib.parse.urlparse(endpoint.strip())
        scheme = (parsed.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise SecurityError(
                f"Blocked unsafe URL scheme '{scheme or '<empty>'}' in AI endpoint. "
                "Only 'http' and 'https' are permitted."
            )

        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise SecurityError("AI endpoint URL is missing a valid hostname.")

        if not allow_remote:
            is_loopback = hostname == "localhost"
            if not is_loopback:
                try:
                    ip_obj = ipaddress.ip_address(hostname)
                    is_loopback = ip_obj.is_loopback
                except ValueError:
                    is_loopback = False

            if not is_loopback:
                raise SecurityError(
                    f"SSRF / offline privacy violation: AI endpoint host '{hostname}' is not localhost/loopback. "
                    "Set allow_remote=True explicitly to permit remote inference endpoints."
                )

        return endpoint.strip().rstrip("/")

    @staticmethod
    def _chunk_text(text: str, chunk_size: int = 2500, overlap: int = 200, max_chunks: int = 20):
        """
        Splits long text into overlapping chunks along paragraph/sentence boundaries so
        content beyond 2,500 chars is never silently discarded.
        Returns (chunks, was_capped).
        """
        if not text:
            return [], False
        chunk_size = max(256, int(chunk_size))
        overlap = max(0, min(int(overlap), chunk_size // 3))
        if len(text) <= chunk_size:
            return [text], False

        chunks: List[str] = []
        n = len(text)
        start = 0
        was_capped = False

        while start < n:
            if len(chunks) >= max_chunks:
                was_capped = True
                break

            end = min(start + chunk_size, n)
            if end < n:
                # Prefer breaking on paragraph boundary, then sentence boundary, then whitespace
                window = text[start:end]
                para_break = window.rfind("\n\n")
                if para_break > chunk_size // 2:
                    end = start + para_break + 2
                else:
                    sent_break = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
                    if sent_break > chunk_size // 2:
                        end = start + sent_break + 2
                    else:
                        ws_break = window.rfind(" ")
                        if ws_break > chunk_size // 2:
                            end = start + ws_break + 1

            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end >= n:
                break
            next_start = max(start + 1, end - overlap)
            start = next_start

        return chunks, was_capped

    def check_local_model_status(self) -> Dict[str, Any]:
        """Checks if a local AI runtime (Ollama, llama.cpp) is running offline on localhost."""
        if self.config.backend == "heuristic_only":
            return {
                "available": False,
                "backend": "Built-in Heuristic NLP Engine (Pure Offline Python)",
                "installed_models": ["heuristic-v1"],
                "active_model": "heuristic-v1"
            }

        base_url = self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)

        if self.config.backend == "ollama":
            url = f"{base_url}/api/tags"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.1"})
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
            url = f"{base_url}/v1/models"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MultiWriter/1.1"})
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

    def _query_local_llm(self, prompt: str, system_prompt: str = "", json_mode: bool = False) -> Optional[str]:
        """Queries validated localhost Ollama or OpenAI-compatible server."""
        if self.config.backend == "heuristic_only":
            return None

        base_url = self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)

        if self.config.backend == "ollama":
            url = f"{base_url}/api/generate"
            payload: Dict[str, Any] = {
                "model": self.config.model,
                "prompt": prompt,
                "system": system_prompt,
                "stream": False,
                "options": {
                    "temperature": self.config.temperature
                }
            }
            if json_mode:
                payload["format"] = "json"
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
            url = f"{base_url}/v1/chat/completions"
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
        Extracts Characters, Organizations, Locations, Items, and Concepts from scene text.
        Chunks long manuscripts across sliding windows so prose beyond 2,500 chars is NOT silently
        truncated; emits explicit `truncated` / `warnings` metadata if `max_chunks` cap is reached.
        """
        chunks, was_capped = self._chunk_text(
            text,
            chunk_size=self.config.max_chunk_chars,
            overlap=self.config.chunk_overlap_chars,
            max_chunks=self.config.max_chunks,
        )
        warnings: List[str] = []
        if was_capped:
            warnings.append(
                f"Input text exceeded max_chunks ({self.config.max_chunks} x {self.config.max_chunk_chars} chars); "
                "remaining tail was not processed by LLM."
            )

        llm_extracted_all: List[Dict[str, Any]] = []
        llm_succeeded_any = False

        if self.config.backend != "heuristic_only" and chunks:
            # Validate endpoint once upfront so SSRF / file:// raises SecurityError immediately
            self.validate_endpoint_url(self.config.endpoint, allow_remote=self.config.allow_remote)
            for chunk in chunks:
                prompt = (
                    "Analyze the following story text and identify all named entities. "
                    "Return ONLY a JSON array of objects with keys: 'name', 'type' "
                    "(one of: character, organization, location, item, concept), 'short_description'. "
                    "Do not output any markdown formatting or commentary.\n\n"
                    f"TEXT:\n{chunk}"
                )
                llm_response = self._query_local_llm(
                    prompt,
                    system_prompt="You extract world-building entities. Output raw JSON only.",
                    json_mode=True,
                )
                if not llm_response:
                    # Daemon offline -> fall back cleanly to full-text heuristic engine
                    if not llm_succeeded_any:
                        break
                    continue
                try:
                    clean_json = re.sub(r'```json\s*', '', llm_response)
                    clean_json = re.sub(r'```', '', clean_json).strip()
                    extracted = json.loads(clean_json)
                    if isinstance(extracted, dict) and isinstance(extracted.get("entities"), list):
                        extracted = extracted["entities"]
                    if isinstance(extracted, list):
                        llm_succeeded_any = True
                        llm_extracted_all.extend(item for item in extracted if isinstance(item, dict))
                except Exception:
                    continue

        if llm_succeeded_any:
            added_count = 0
            seen_names = set()
            deduped_entities = []
            for item in llm_extracted_all:
                name = str(item.get("name", "")).strip()
                if not name or name.lower() in seen_names:
                    continue
                seen_names.add(name.lower())
                e_type = str(item.get("type", "character")).lower()
                if e_type not in ("character", "organization", "location", "item", "concept"):
                    e_type = "character"
                desc = str(item.get("short_description", ""))
                deduped_entities.append({"name": name, "type": e_type, "short_description": desc})
                if not entity_bible.get_by_name(name):
                    entity_bible.add_entity(name=name, entity_type=e_type, short_desc=desc)
                    added_count += 1
            return AIAnalysisResult(
                success=True,
                source=self.config.backend,
                data={
                    "added_entities": added_count,
                    "entities": deduped_entities,
                    "chunks_processed": len(chunks),
                    "truncated": was_capped,
                    "warnings": warnings,
                }
            )

        # Heuristic Rule-Based Fallback scans the ENTIRE text without any 2,500-char truncation!
        candidates = entity_bible.auto_register_untracked_names(text)
        added_entities = []
        for name in candidates:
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
            data={
                "added_entities": len(added_entities),
                "entities": added_entities,
                "chunks_processed": len(chunks) if chunks else 1,
                "truncated": False,
                "warnings": [],
            }
        )

    # ==========================================================================
    # Task 2: Split Manuscript into Arcs, Acts, Chapters, and Scenes
    # ==========================================================================
    def auto_split_manuscript(self, raw_text: str) -> List[StructuredNode]:
        """
        Splits unstructured manuscript text into Arcs, Acts, Chapters, and Scenes.
        Supports heading markers (#, ##, ###, ####), chapter titles, and scene dividers (***).
        """
        nodes = ManuscriptStructureEngine.parse_hierarchical_text(raw_text)
        if any(n.node_type in ("arc", "act", "chapter") for n in nodes):
            return nodes

        lines = raw_text.splitlines()
        act_node = StructuredNode(title="Act I: The Beginning", node_type="act")
        current_chapter: Optional[StructuredNode] = None
        current_scene: Optional[StructuredNode] = None
        scene_lines: List[str] = []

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
        known_speakers: List[str] = []
        for dl in dialogue_lines:
            if dl.speaker != "Unknown" and dl.speaker not in known_speakers:
                known_speakers.append(dl.speaker)

        if len(known_speakers) == 2:
            last_speaker = None
            for dl in dialogue_lines:
                if dl.speaker == "Unknown":
                    if last_speaker == known_speakers[0]:
                        dl.speaker = known_speakers[1]
                    elif last_speaker == known_speakers[1]:
                        dl.speaker = known_speakers[0]
                last_speaker = dl.speaker

        return dialogue_lines
