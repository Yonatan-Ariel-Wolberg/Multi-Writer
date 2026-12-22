"""
Multi-Writer — Chronology Engine, Writing Log & Frequency Analyzer
======================================================================
Module:       multi_writer.core.chronology
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (integrates with core.project and core.recovery)

Purpose:
    Combines four offline manuscript-management engines: (1) atomic extended
    project metadata hydration/persistence (`extended_metadata.json`), (2) an
    Aeon Timeline-style multi-lane chronology engine with character age math,
    paradox auditing, and offline HTML/SVG rendering (`chronology.json`), (3)
    a daily writing-log streak and deadline planner (`writing_log.json`), and
    (4) a Manuskript-style lexical & n-gram repetition heatmap analyzer.

Key Invariants & Design Notes:
    - Extended metadata persists in a dedicated sidecar (`extended_metadata.json`)
      via `atomic_write`, keeping `binder.json`/`project.json` backward-compatible
      and never mutating `project._dirty` during read-only hydration.
    - Proleptic Gregorian day calculation uses Howard Hinnant's algorithm outside
      years 1..9999 so BCE historical dates and distant sci-fi eras sort and
      audit cleanly without hitting Python `datetime.date` range limits.
    - Spatial double-booking uses half-open interval overlap for positive-duration
      events so back-to-back scenes never trigger false overlaps, while SVG lane
      rendering applies post-projection collision shifting to prevent card overlap.
"""

import html
import json
import math
import os
import re
import time
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from .project import BinderItem, MultiWriterProject
from .recovery import atomic_write


# ==============================================================================
# Shared Atomic Extended Metadata Store (extended_metadata.json)
# ==============================================================================

EXTENDED_METADATA_FILENAME = "extended_metadata.json"

_DEFAULT_MANUSKRIPT_SUMMARY: Dict[str, str] = {
    "one_sentence": "",
    "one_paragraph": "",
    "one_page": "",
    "full": "",
}

_DEFAULT_ITEM_CUSTOM_METADATA: Dict[str, Any] = {
    "locations": [],
    "story_date": "",
    "story_hour": None,
    "story_minute": None,
    "lasts_days": 0,
    "lasts_hours": 0,
    "lasts_minutes": 0,
    "action_reaction": "Action",
    "relevance_rating": 5,
    "humor_rating": 5,
    "quality_rating": 5,
    "bookmarks": [],
    "summary_one_sentence": "",
    "summary_one_paragraph": "",
    "summary_one_page": "",
    "summary_full": "",
}


def _resolve_root_dir(project_or_root: Union[MultiWriterProject, str, os.PathLike]) -> str:
    if hasattr(project_or_root, "root_dir"):
        return os.path.abspath(str(project_or_root.root_dir))
    return os.path.abspath(os.fspath(project_or_root))


def _clamp_rating(value: Any, default: int = 5) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        num = float(value)
        if math.isnan(num) or math.isinf(num):
            return default
        return max(1, min(10, int(round(num))))
    except (TypeError, ValueError):
        return default


def _read_extended_metadata_file(root_dir: str) -> Dict[str, Any]:
    path = os.path.join(root_dir, EXTENDED_METADATA_FILENAME)
    if not os.path.isfile(path):
        return {"version": 1, "project": {}, "items": {}}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"version": 1, "project": {}, "items": {}}
        if not isinstance(data.get("project"), dict):
            data["project"] = {}
        if not isinstance(data.get("items"), dict):
            data["items"] = {}
        return data
    except (OSError, json.JSONDecodeError, ValueError):
        return {"version": 1, "project": {}, "items": {}}


def hydrate_project_metadata(project: MultiWriterProject) -> Dict[str, Any]:
    """
    Loads `<project.root_dir>/extended_metadata.json` (when present) and hydrates
    in-memory `item.custom_metadata` dicts plus project-level extended attributes
    without overwriting newer in-memory values or mutating `project._dirty`.
    """
    data = _read_extended_metadata_file(project.root_dir)
    proj_meta = data.get("project", {})
    items_meta = data.get("items", {})

    # Project-level extended fields
    if not hasattr(project, "project_notes") or (
        not project.project_notes and proj_meta.get("project_notes")
    ):
        project.project_notes = list(proj_meta.get("project_notes", []))

    if not hasattr(project, "project_vars") or (
        not project.project_vars and proj_meta.get("project_vars")
    ):
        project.project_vars = list(proj_meta.get("project_vars", []))

    if not hasattr(project, "custom_collections") or (
        not project.custom_collections and proj_meta.get("custom_collections")
    ):
        project.custom_collections = dict(proj_meta.get("custom_collections", {}))

    disk_summary = proj_meta.get("manuskript_summary", {})
    if not hasattr(project, "manuskript_summary") or not isinstance(
        getattr(project, "manuskript_summary", None), dict
    ):
        merged_summary = dict(_DEFAULT_MANUSKRIPT_SUMMARY)
        if isinstance(disk_summary, dict):
            for k in _DEFAULT_MANUSKRIPT_SUMMARY:
                if k in disk_summary and disk_summary[k] is not None:
                    merged_summary[k] = str(disk_summary[k])
        project.manuskript_summary = merged_summary
    elif isinstance(disk_summary, dict):
        for k in _DEFAULT_MANUSKRIPT_SUMMARY:
            if not project.manuskript_summary.get(k) and disk_summary.get(k):
                project.manuskript_summary[k] = str(disk_summary[k])

    if not hasattr(project, "trash_previous_parents") or (
        not project.trash_previous_parents and proj_meta.get("trash_previous_parents")
    ):
        project.trash_previous_parents = dict(proj_meta.get("trash_previous_parents", {}))

    # Item-level extended metadata
    for item_id, item in project.items.items():
        disk_item = items_meta.get(item_id, {})
        existing = getattr(item, "custom_metadata", None)
        merged: Dict[str, Any] = {}
        for k, default_val in _DEFAULT_ITEM_CUSTOM_METADATA.items():
            merged[k] = list(default_val) if isinstance(default_val, list) else default_val
        if isinstance(disk_item, dict):
            for k, v in disk_item.items():
                merged[k] = list(v) if isinstance(v, list) else v
        if isinstance(existing, dict):
            for k, v in existing.items():
                merged[k] = list(v) if isinstance(v, list) else v
        item.custom_metadata = merged

    return data


def get_item_custom_metadata(project: MultiWriterProject, item_id: str) -> Dict[str, Any]:
    """Returns hydrated `custom_metadata` dict for a binder item."""
    if item_id not in project.items:
        return {}
    item = project.items[item_id]
    if not isinstance(getattr(item, "custom_metadata", None), dict):
        hydrate_project_metadata(project)
    if not isinstance(getattr(item, "custom_metadata", None), dict):
        item.custom_metadata = {
            k: (list(v) if isinstance(v, list) else v)
            for k, v in _DEFAULT_ITEM_CUSTOM_METADATA.items()
        }
    return item.custom_metadata


def persist_project_metadata(project: MultiWriterProject) -> str:
    """
    Atomically writes project-level and per-item extended metadata to
    `<project.root_dir>/extended_metadata.json`.
    """
    existing = _read_extended_metadata_file(project.root_dir)
    proj_payload = dict(existing.get("project", {}))

    if hasattr(project, "project_notes"):
        proj_payload["project_notes"] = list(project.project_notes)
    if hasattr(project, "project_vars"):
        proj_payload["project_vars"] = list(project.project_vars)
    if hasattr(project, "custom_collections"):
        proj_payload["custom_collections"] = dict(project.custom_collections)
    if hasattr(project, "manuskript_summary") and isinstance(project.manuskript_summary, dict):
        proj_payload["manuskript_summary"] = {
            k: str(project.manuskript_summary.get(k, ""))
            for k in _DEFAULT_MANUSKRIPT_SUMMARY
        }
    if hasattr(project, "trash_previous_parents"):
        proj_payload["trash_previous_parents"] = dict(project.trash_previous_parents)

    items_payload = dict(existing.get("items", {}))
    # Prune permanently deleted items
    for stale_id in list(items_payload.keys()):
        if stale_id not in project.items:
            items_payload.pop(stale_id, None)

    for item_id, item in project.items.items():
        cm = getattr(item, "custom_metadata", None)
        if isinstance(cm, dict):
            items_payload[item_id] = dict(cm)

    full_payload = {
        "version": 1,
        "updated_at": time.time(),
        "project": proj_payload,
        "items": items_payload,
    }
    out_path = os.path.join(project.root_dir, EXTENDED_METADATA_FILENAME)
    atomic_write(out_path, json.dumps(full_payload, indent=2))
    return out_path


# ==============================================================================
# Date / Era / Time Parsing Helpers
# ==============================================================================

_ISO_DATE_RE = re.compile(r"^\s*(-?\d{1,6})-(\d{1,2})-(\d{1,2})(?:[T\s](\d{1,2}):(\d{2}))?\s*$")
_TIME_24_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*$")
_TIME_12_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*(am|pm)\s*$", re.IGNORECASE)
_ERA_YEAR_RE = re.compile(r"(-?\d+)")


def _parse_time_of_day(time_str: str) -> Tuple[int, int, bool, bool]:
    """
    Parses a time_of_day string into (hour, minute, has_explicit_time, is_valid).
    Empty string returns (0, 0, False, True).
    """
    raw = (time_str or "").strip()
    if not raw:
        return (0, 0, False, True)

    m12 = _TIME_12_RE.match(raw)
    if m12:
        hr = int(m12.group(1))
        mn = int(m12.group(2))
        mer = m12.group(3).lower()
        if not (1 <= hr <= 12 and 0 <= mn <= 59):
            return (0, 0, True, False)
        if mer == "am":
            hr = 0 if hr == 12 else hr
        else:
            hr = 12 if hr == 12 else hr + 12
        return (hr, mn, True, True)

    m24 = _TIME_24_RE.match(raw)
    if m24:
        hr = int(m24.group(1))
        mn = int(m24.group(2))
        if not (0 <= hr <= 23 and 0 <= mn <= 59):
            return (0, 0, True, False)
        return (hr, mn, True, True)

    return (0, 0, True, False)


def _gregorian_days_from_ymd(year: int, month: int, day: int) -> int:
    """Proleptic Gregorian day number supporting arbitrary positive, zero, and BCE years."""
    # Python's datetime.date is restricted to years 1..9999; fall back to Hinnant's formula beyond that
    if 1 <= year <= 9999:
        return date(year, month, day).toordinal()
    # Howard Hinnant's proleptic Gregorian algorithm (exact for negative & >9999 years)
    y = year - (1 if month <= 2 else 0)
    era = y // 400 if y >= 0 else (y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe + 719468


def parse_chronology_date(
    raw_date: Union[str, int, None],
    time_of_day: str = "",
) -> Dict[str, Any]:
    """
    Parses an ISO date ('YYYY-MM-DD' / '-0044-03-15') or custom era/integer year
    into a normalized temporal descriptor for sorting, overlap checks, and age math.
    """
    hour, minute, has_time, time_valid = _parse_time_of_day(time_of_day)

    if isinstance(raw_date, bool) or raw_date is None:
        return {
            "mode": "unknown",
            "year": None,
            "month": None,
            "day": None,
            "date_obj": None,
            "sort_minutes": 0,
            "has_time": has_time,
            "valid": False,
            "display": "",
        }

    if isinstance(raw_date, int):
        sort_min = raw_date * 525600 + hour * 60 + minute
        return {
            "mode": "era",
            "year": raw_date,
            "month": None,
            "day": None,
            "date_obj": None,
            "sort_minutes": sort_min,
            "has_time": has_time,
            "valid": time_valid,
            "display": str(raw_date),
        }

    text = str(raw_date).strip()
    if not text:
        return {
            "mode": "unknown",
            "year": None,
            "month": None,
            "day": None,
            "date_obj": None,
            "sort_minutes": 0,
            "has_time": has_time,
            "valid": False,
            "display": "",
        }

    m_iso = _ISO_DATE_RE.match(text)
    if m_iso:
        yr = int(m_iso.group(1))
        mo = int(m_iso.group(2))
        dy = int(m_iso.group(3))
        if m_iso.group(4) is not None and not has_time:
            hr_inline = int(m_iso.group(4))
            mn_inline = int(m_iso.group(5))
            if 0 <= hr_inline <= 23 and 0 <= mn_inline <= 59:
                hour, minute, has_time = hr_inline, mn_inline, True
            else:
                time_valid = False
        try:
            date_obj: Optional[date] = date(yr, mo, dy) if 1 <= yr <= 9999 else None
            if date_obj is None:
                # Validate month/day for extended years
                if not (1 <= mo <= 12 and 1 <= dy <= 31):
                    raise ValueError("Invalid month/day")
            day_ord = _gregorian_days_from_ymd(yr, mo, dy)
        except ValueError:
            return {
                "mode": "iso",
                "year": yr,
                "month": mo,
                "day": dy,
                "date_obj": None,
                "sort_minutes": 0,
                "has_time": has_time,
                "valid": False,
                "display": text,
            }
        sort_min = day_ord * 1440 + hour * 60 + minute
        disp = f"{yr:04d}-{mo:02d}-{dy:02d}" if yr >= 0 else f"-{abs(yr):04d}-{mo:02d}-{dy:02d}"
        return {
            "mode": "iso",
            "year": yr,
            "month": mo,
            "day": dy,
            "date_obj": date_obj,
            "sort_minutes": sort_min,
            "has_time": has_time,
            "valid": time_valid,
            "display": disp,
        }

    # Custom era or plain integer year string (e.g. "3019", "Third Age 3019", "-44")
    m_yr = _ERA_YEAR_RE.search(text)
    if m_yr:
        yr = int(m_yr.group(1))
        sort_min = yr * 525600 + hour * 60 + minute
        return {
            "mode": "era",
            "year": yr,
            "month": None,
            "day": None,
            "date_obj": None,
            "sort_minutes": sort_min,
            "has_time": has_time,
            "valid": time_valid,
            "display": text,
        }

    return {
        "mode": "unknown",
        "year": None,
        "month": None,
        "day": None,
        "date_obj": None,
        "sort_minutes": 0,
        "has_time": has_time,
        "valid": False,
        "display": text,
    }


# ==============================================================================
# 1. Aeon-Style Chronology Engine
# ==============================================================================

class TimelineEvent:
    """Single chronological event on an Aeon-style multi-lane narrative timeline."""

    def __init__(
        self,
        title: str,
        start_date: Union[str, int] = "",
        id: Optional[str] = None,
        binder_item_id: str = "",
        time_of_day: str = "",
        duration_minutes: int = 0,
        thread: str = "Main",
        participants: Optional[List[str]] = None,
        locations: Optional[Union[List[str], str]] = None,
        items: Optional[List[str]] = None,
        depends_on: Optional[List[str]] = None,
        summary: str = "",
    ):
        self.id: str = str(id) if id else str(uuid.uuid4())
        self.title: str = str(title)
        self.binder_item_id: str = str(binder_item_id or "")
        self.start_date: Union[str, int] = start_date
        self.time_of_day: str = str(time_of_day or "")
        self.duration_minutes: Any = duration_minutes
        self.thread: str = str(thread or "Main")
        self.participants: List[str] = [str(p).strip() for p in (participants or []) if str(p).strip()]
        if isinstance(locations, str):
            self.locations = [locations.strip()] if locations.strip() else []
        else:
            self.locations = [str(loc).strip() for loc in (locations or []) if str(loc).strip()]
        self.items: List[str] = [str(it).strip() for it in (items or []) if str(it).strip()]
        self.depends_on: List[str] = [str(d).strip() for d in (depends_on or []) if str(d).strip()]
        self.summary: str = str(summary or "")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "binder_item_id": self.binder_item_id,
            "start_date": self.start_date,
            "time_of_day": self.time_of_day,
            "duration_minutes": self.duration_minutes,
            "thread": self.thread,
            "participants": list(self.participants),
            "locations": list(self.locations),
            "items": list(self.items),
            "depends_on": list(self.depends_on),
            "summary": self.summary,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TimelineEvent":
        return cls(
            id=data.get("id"),
            title=data.get("title", "Untitled Event"),
            binder_item_id=data.get("binder_item_id", ""),
            start_date=data.get("start_date", ""),
            time_of_day=data.get("time_of_day", ""),
            duration_minutes=data.get("duration_minutes", 0),
            thread=data.get("thread", "Main"),
            participants=data.get("participants", []),
            locations=data.get("locations", []),
            items=data.get("items", []),
            depends_on=data.get("depends_on", []),
            summary=data.get("summary", ""),
        )


class CharacterBirthRecord:
    """Stores a character's birth date (ISO YYYY-MM-DD) and/or custom era birth year."""

    def __init__(
        self,
        name: str,
        birth_date: Optional[str] = None,
        birth_year: Optional[int] = None,
    ):
        self.name: str = str(name).strip()
        self.birth_date: Optional[str] = str(birth_date).strip() if birth_date else None
        if birth_year is not None:
            self.birth_year: Optional[int] = int(birth_year)
        elif self.birth_date:
            parsed = parse_chronology_date(self.birth_date)
            self.birth_year = parsed.get("year")
        else:
            self.birth_year = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "birth_date": self.birth_date,
            "birth_year": self.birth_year,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CharacterBirthRecord":
        return cls(
            name=data.get("name", ""),
            birth_date=data.get("birth_date"),
            birth_year=data.get("birth_year"),
        )


class ChronologyEngine:
    """
    Aeon Timeline-inspired chronology engine persisted atomically to `<project_root>/chronology.json`.
    Computes exact character ages, organizes horizontal thread lanes, detects temporal/causal/spatial
    paradoxes, and renders self-contained offline HTML/SVG timelines.
    """

    FILENAME = "chronology.json"

    def __init__(self, project_root: Union[MultiWriterProject, str, os.PathLike]):
        self.project_root: str = _resolve_root_dir(project_root)
        self.storage_path: str = os.path.join(self.project_root, self.FILENAME)
        self.events: Dict[str, TimelineEvent] = {}
        self.birth_records: Dict[str, CharacterBirthRecord] = {}
        if os.path.isfile(self.storage_path):
            self.load()

    # --- Persistence ---

    def save(self) -> str:
        payload = {
            "version": 1,
            "updated_at": time.time(),
            "birth_records": [rec.to_dict() for rec in self.birth_records.values()],
            "events": [ev.to_dict() for ev in self.events.values()],
        }
        atomic_write(self.storage_path, json.dumps(payload, indent=2))
        return self.storage_path

    def load(self) -> None:
        if not os.path.isfile(self.storage_path):
            return
        with open(self.storage_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.events = {}
        self.birth_records = {}
        for rec_dict in data.get("birth_records", []):
            rec = CharacterBirthRecord.from_dict(rec_dict)
            if rec.name:
                self.birth_records[rec.name.lower()] = rec
        for ev_dict in data.get("events", []):
            ev = TimelineEvent.from_dict(ev_dict)
            self.events[ev.id] = ev

    # --- CRUD ---

    def add_event(self, event: TimelineEvent, auto_save: bool = True) -> TimelineEvent:
        self.events[event.id] = event
        if auto_save:
            self.save()
        return event

    def remove_event(self, event_id: str, auto_save: bool = True) -> bool:
        if event_id not in self.events:
            return False
        del self.events[event_id]
        if auto_save:
            self.save()
        return True

    def get_event(self, event_id: str) -> Optional[TimelineEvent]:
        return self.events.get(event_id)

    def add_birth_record(self, record: CharacterBirthRecord, auto_save: bool = True) -> CharacterBirthRecord:
        if not record.name:
            raise ValueError("CharacterBirthRecord requires a non-empty name.")
        self.birth_records[record.name.lower()] = record
        if auto_save:
            self.save()
        return record

    def set_character_birth(
        self,
        name: str,
        birth_date: Optional[str] = None,
        birth_year: Optional[int] = None,
        auto_save: bool = True,
    ) -> CharacterBirthRecord:
        rec = CharacterBirthRecord(name=name, birth_date=birth_date, birth_year=birth_year)
        return self.add_birth_record(rec, auto_save=auto_save)

    def get_birth_record(self, name: str) -> Optional[CharacterBirthRecord]:
        return self.birth_records.get((name or "").strip().lower())

    # --- Character Age Calculations ---

    def compute_character_age(
        self,
        character_name: str,
        event: TimelineEvent,
    ) -> Optional[int]:
        """
        Computes exact integer age (in years) of `character_name` at `event.start_date`.
        Returns a negative integer if the event occurs strictly before the character's birth,
        or None if no birth record / parseable date exists.
        """
        rec = self.get_birth_record(character_name)
        if rec is None:
            return None

        ev_info = parse_chronology_date(event.start_date, event.time_of_day)
        if not ev_info["valid"] or ev_info["year"] is None:
            return None

        if rec.birth_date and ev_info["mode"] == "iso":
            b_info = parse_chronology_date(rec.birth_date)
            if b_info["valid"] and b_info["mode"] == "iso":
                # Subtract 1 when the event date falls earlier in the calendar year than the birthday
                before_bday = (ev_info["month"], ev_info["day"]) < (b_info["month"], b_info["day"])
                return int(ev_info["year"] - b_info["year"] - (1 if before_bday else 0))

        if rec.birth_year is not None:
            return int(ev_info["year"] - rec.birth_year)

        return None

    def get_event_character_ages(self, event_id: str) -> Dict[str, int]:
        """Returns `{character_name: age_years}` for all participants in an event with birth records."""
        ev = self.events.get(event_id)
        if ev is None:
            return {}
        ages: Dict[str, int] = {}
        for name in ev.participants:
            age = self.compute_character_age(name, ev)
            if age is not None:
                ages[name] = age
        return ages

    def compute_character_ages(self) -> Dict[str, Dict[str, int]]:
        """Computes exact character ages at every event: `{event_id: {character_name: age_years}}`."""
        result: Dict[str, Dict[str, int]] = {}
        for ev in self.get_sorted_events():
            result[ev.id] = self.get_event_character_ages(ev.id)
        return result

    # --- Sorting & Horizontal Thread Lanes ---

    def _event_span(self, ev: TimelineEvent) -> Tuple[Dict[str, Any], int, int, bool]:
        info = parse_chronology_date(ev.start_date, ev.time_of_day)
        start = int(info["sort_minutes"])
        dur_valid = True
        dur_val = 0
        if isinstance(ev.duration_minutes, bool) or ev.duration_minutes is None:
            dur_valid = False
        else:
            try:
                num = float(ev.duration_minutes)
                if math.isnan(num) or math.isinf(num) or num < 0:
                    dur_valid = False
                else:
                    dur_val = int(round(num))
            except (TypeError, ValueError):
                dur_valid = False
        end = start + max(0, dur_val)
        return info, start, end, dur_valid

    def get_sorted_events(self) -> List[TimelineEvent]:
        """Returns all events sorted chronologically by start timestamp, duration, and title."""
        def _sort_key(ev: TimelineEvent) -> Tuple[int, int, str, str]:
            info, start, end, _ = self._event_span(ev)
            mode_rank = 0 if info["valid"] else 1
            return (mode_rank, start, ev.title.lower(), ev.id)

        return sorted(self.events.values(), key=_sort_key)

    def build_thread_lanes(self) -> Dict[str, List[TimelineEvent]]:
        """Groups chronologically sorted events into horizontal thread lanes."""
        lanes: Dict[str, List[TimelineEvent]] = {}
        for ev in self.get_sorted_events():
            lane = (ev.thread or "Main").strip() or "Main"
            lanes.setdefault(lane, []).append(ev)
        return lanes

    # --- Paradox Detection ---

    @staticmethod
    def _spans_overlap(
        start1: int,
        end1: int,
        dur1: int,
        start2: int,
        end2: int,
        dur2: int,
    ) -> bool:
        # Half-open [start, end) overlap ensures back-to-back events (end1 == start2) are not false conflicts
        if dur1 > 0 and dur2 > 0:
            return start1 < end2 and start2 < end1
        if dur1 == 0 and dur2 == 0:
            return start1 == start2
        if dur1 == 0:
            return start2 <= start1 < end2
        return start1 <= start2 < end1

    def detect_paradoxes(self) -> List[Dict[str, Any]]:
        """
        Audits all timeline events for chronological, biographical, causal, and spatial paradoxes:
          (a) pre_birth: character participating strictly before birth date/year
          (b) invalid_duration: negative or invalid duration_minutes
          (c) causal_order: prerequisite event A occurs after dependent event B (or causal cycle)
          (d) double_booking: same character in two distinct locations at overlapping timestamps
        """
        paradoxes: List[Dict[str, Any]] = []
        sorted_events = self.get_sorted_events()
        spans: Dict[str, Tuple[Dict[str, Any], int, int, bool]] = {}

        for ev in sorted_events:
            info, start, end, dur_valid = self._event_span(ev)
            spans[ev.id] = (info, start, end, dur_valid)

            # (b) Negative / invalid duration
            if not dur_valid:
                paradoxes.append({
                    "type": "invalid_duration",
                    "severity": "error",
                    "event_id": ev.id,
                    "event_title": ev.title,
                    "duration_minutes": ev.duration_minutes,
                    "message": (
                        f"Event '{ev.title}' has an invalid/negative duration "
                        f"({ev.duration_minutes!r} minutes)."
                    ),
                })

            # (a) Pre-birth participation
            for char_name in ev.participants:
                age = self.compute_character_age(char_name, ev)
                if age is not None and age < 0:
                    rec = self.get_birth_record(char_name)
                    born_str = (rec.birth_date or str(rec.birth_year)) if rec else "unknown"
                    paradoxes.append({
                        "type": "pre_birth",
                        "severity": "error",
                        "event_id": ev.id,
                        "event_title": ev.title,
                        "character": char_name,
                        "age": age,
                        "message": (
                            f"Character '{char_name}' participates in '{ev.title}' "
                            f"({ev.start_date}) before birth ({born_str}; computed age {age})."
                        ),
                    })

        # (c) Causal dependency violations (A in B.depends_on must occur before B)
        for ev_b in sorted_events:
            info_b, start_b, _end_b, _ = spans[ev_b.id]
            for dep_id in ev_b.depends_on:
                if dep_id == ev_b.id:
                    paradoxes.append({
                        "type": "causal_order",
                        "severity": "error",
                        "event_id": ev_b.id,
                        "dependency_id": dep_id,
                        "message": f"Event '{ev_b.title}' cannot depend on itself.",
                    })
                    continue
                ev_a = self.events.get(dep_id)
                if ev_a is None:
                    continue
                info_a, start_a, end_a, dur_valid_a = spans[ev_a.id]
                if not (info_a["valid"] and info_b["valid"]):
                    continue
                if info_a["mode"] != info_b["mode"]:
                    # Compare years if one is ISO and one is era
                    if info_a["year"] is not None and info_b["year"] is not None:
                        if info_a["year"] > info_b["year"]:
                            paradoxes.append({
                                "type": "causal_order",
                                "severity": "error",
                                "event_id": ev_b.id,
                                "dependency_id": ev_a.id,
                                "message": (
                                    f"Causal paradox: prerequisite '{ev_a.title}' ({ev_a.start_date}) "
                                    f"occurs after dependent '{ev_b.title}' ({ev_b.start_date})."
                                ),
                            })
                    continue

                violates_start = start_a > start_b
                violates_finish = (
                    dur_valid_a
                    and int(ev_a.duration_minutes or 0) > 0
                    and info_a["has_time"]
                    and info_b["has_time"]
                    and end_a > start_b
                )
                if violates_start or violates_finish:
                    paradoxes.append({
                        "type": "causal_order",
                        "severity": "error",
                        "event_id": ev_b.id,
                        "dependency_id": ev_a.id,
                        "message": (
                            f"Causal paradox: prerequisite '{ev_a.title}' ({ev_a.start_date} "
                            f"{ev_a.time_of_day}) occurs after dependent '{ev_b.title}' "
                            f"({ev_b.start_date} {ev_b.time_of_day})."
                        ),
                    })

        # (d) Spatial double-booking: same character in two distinct locations at overlapping timestamps
        n = len(sorted_events)
        for i in range(n):
            ev1 = sorted_events[i]
            info1, start1, end1, valid1 = spans[ev1.id]
            if not info1["valid"] or not ev1.participants or not ev1.locations:
                continue
            dur1 = max(0, int(round(float(ev1.duration_minutes)))) if valid1 else 0
            locs1_norm = {loc.strip().lower() for loc in ev1.locations if loc.strip()}
            chars1_map = {c.strip().lower(): c.strip() for c in ev1.participants if c.strip()}

            for j in range(i + 1, n):
                ev2 = sorted_events[j]
                info2, start2, end2, valid2 = spans[ev2.id]
                if not info2["valid"] or info1["mode"] != info2["mode"]:
                    continue
                if not ev2.participants or not ev2.locations:
                    continue
                dur2 = max(0, int(round(float(ev2.duration_minutes)))) if valid2 else 0
                if not self._spans_overlap(start1, end1, dur1, start2, end2, dur2):
                    continue

                locs2_norm = {loc.strip().lower() for loc in ev2.locations if loc.strip()}
                if not locs1_norm or not locs2_norm or (locs1_norm & locs2_norm):
                    continue  # Overlapping locations or shared setting is not a spatial conflict

                chars2_norm = {c.strip().lower() for c in ev2.participants if c.strip()}
                shared_chars = sorted(set(chars1_map.keys()) & chars2_norm)
                for char_key in shared_chars:
                    char_disp = chars1_map[char_key]
                    paradoxes.append({
                        "type": "double_booking",
                        "severity": "error",
                        "character": char_disp,
                        "event_ids": [ev1.id, ev2.id],
                        "locations": [", ".join(ev1.locations), ", ".join(ev2.locations)],
                        "message": (
                            f"Double-booking paradox: '{char_disp}' is in "
                            f"'{', '.join(ev1.locations)}' ({ev1.title}) and "
                            f"'{', '.join(ev2.locations)}' ({ev2.title}) at overlapping times."
                        ),
                    })

        return paradoxes

    # --- Self-Contained Offline HTML/SVG Timeline Renderer ---

    def render_timeline_html(self, dark: bool = True, title: str = "Story Chronology") -> str:
        """
        Generates a 100% offline, self-contained HTML5 + inline SVG horizontal
        calendar/era timeline with thread swimlanes, character ages, causal edges,
        and paradox warnings. Zero external CDN dependencies.
        """
        lanes = self.build_thread_lanes()
        sorted_events = self.get_sorted_events()
        paradoxes = self.detect_paradoxes()
        ages_by_event = self.compute_character_ages()

        bg = "#0f172a" if dark else "#f8fafc"
        surface = "#1e293b" if dark else "#ffffff"
        lane_alt = "#162033" if dark else "#f1f5f9"
        border = "#334155" if dark else "#cbd5e1"
        text = "#f8fafc" if dark else "#0f172a"
        muted = "#94a3b8" if dark else "#475569"

        palette = [
            "#3b82f6", "#10b981", "#f59e0b", "#8b5cf6",
            "#ec4899", "#06b6d4", "#ef4444", "#84cc16",
        ]

        left_pad = 160
        right_pad = 40
        top_pad = 54
        lane_h = 84
        card_w = 170
        card_h = 56
        min_svg_w = 960

        lane_names = list(lanes.keys()) if lanes else ["Main"]
        svg_h = top_pad + max(1, len(lane_names)) * lane_h + 36

        # Compute horizontal coordinates along sorted timeline
        valid_starts = []
        for ev in sorted_events:
            info, st, _, _ = self._event_span(ev)
            if info["valid"]:
                valid_starts.append(st)

        min_t = min(valid_starts) if valid_starts else 0
        max_t = max(valid_starts) if valid_starts else 1
        span_t = max(1, max_t - min_t)

        svg_w = max(min_svg_w, left_pad + max(len(sorted_events), 4) * 190 + right_pad)
        usable_w = svg_w - left_pad - right_pad - card_w

        # Map each event to (x, y) while preventing same-lane card overlap
        event_coords: Dict[str, Tuple[float, float]] = {}
        lane_index = {name: idx for idx, name in enumerate(lane_names)}
        lane_last_x: Dict[str, float] = {}

        for idx, ev in enumerate(sorted_events):
            lane = (ev.thread or "Main").strip() or "Main"
            l_idx = lane_index.get(lane, 0)
            info, st, _, _ = self._event_span(ev)
            if len(valid_starts) > 1 and info["valid"] and max_t > min_t:
                frac = (st - min_t) / span_t
                x = left_pad + frac * usable_w
            else:
                x = left_pad + idx * 185

            # Push clustered cards right within the same lane so simultaneous dates never paint on top of each other
            prev_x = lane_last_x.get(lane)
            if prev_x is not None and x < prev_x + card_w + 14:
                x = prev_x + card_w + 14
            lane_last_x[lane] = x
            y = top_pad + l_idx * lane_h + 14
            event_coords[ev.id] = (x, y)

        # Adjust svg_w if collision shifting pushed past right edge
        if event_coords:
            max_card_right = max(x + card_w for x, _ in event_coords.values())
            svg_w = max(svg_w, int(max_card_right + right_pad))

        paradox_event_ids: Set[str] = set()
        for p in paradoxes:
            if "event_id" in p:
                paradox_event_ids.add(p["event_id"])
            for eid in p.get("event_ids", []):
                paradox_event_ids.add(eid)

        svg_parts: List[str] = []
        svg_parts.append(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" '
            f'viewBox="0 0 {svg_w} {svg_h}" role="img" aria-label="{html.escape(title)}">'
        )
        svg_parts.append(
            f'<defs><marker id="dep-arrow" viewBox="0 0 10 10" refX="8" refY="5" '
            f'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{muted}" /></marker></defs>'
        )
        svg_parts.append(f'<rect x="0" y="0" width="{svg_w}" height="{svg_h}" fill="{surface}" rx="8" />')

        # Axis line
        svg_parts.append(
            f'<line x1="{left_pad}" y1="{top_pad - 12}" x2="{svg_w - right_pad}" '
            f'y2="{top_pad - 12}" stroke="{border}" stroke-width="2" />'
        )

        # Swimlanes
        for idx, lname in enumerate(lane_names):
            ly = top_pad + idx * lane_h
            fill = lane_alt if idx % 2 == 1 else surface
            color = palette[idx % len(palette)]
            svg_parts.append(
                f'<rect x="0" y="{ly}" width="{svg_w}" height="{lane_h}" fill="{fill}" />'
            )
            svg_parts.append(
                f'<line x1="0" y1="{ly + lane_h}" x2="{svg_w}" y2="{ly + lane_h}" '
                f'stroke="{border}" stroke-width="1" />'
            )
            svg_parts.append(
                f'<rect x="10" y="{ly + 24}" width="6" height="36" rx="3" fill="{color}" />'
            )
            svg_parts.append(
                f'<text x="24" y="{ly + 47}" fill="{text}" font-family="sans-serif" '
                f'font-size="13" font-weight="600">{html.escape(lname[:18])}</text>'
            )

        # Dependency connectors
        for ev in sorted_events:
            if ev.id not in event_coords:
                continue
            x2, y2 = event_coords[ev.id]
            for dep_id in ev.depends_on:
                if dep_id not in event_coords:
                    continue
                x1, y1 = event_coords[dep_id]
                sx, sy = x1 + card_w, y1 + card_h / 2
                ex, ey = x2, y2 + card_h / 2
                cx = (sx + ex) / 2
                svg_parts.append(
                    f'<path d="M {sx:.1f} {sy:.1f} C {cx:.1f} {sy:.1f}, {cx:.1f} {ey:.1f}, '
                    f'{ex:.1f} {ey:.1f}" fill="none" stroke="{muted}" stroke-width="1.5" '
                    f'stroke-dasharray="4 3" marker-end="url(#dep-arrow)" />'
                )

        # Event cards + axis date ticks
        for ev in sorted_events:
            x, y = event_coords[ev.id]
            lane = (ev.thread or "Main").strip() or "Main"
            color = palette[lane_index.get(lane, 0) % len(palette)]
            is_paradox = ev.id in paradox_event_ids
            stroke_col = "#ef4444" if is_paradox else color

            date_label = str(ev.start_date)
            if ev.time_of_day:
                date_label = f"{date_label} {ev.time_of_day}"

            # Axis tick
            svg_parts.append(
                f'<circle cx="{x + 8:.1f}" cy="{top_pad - 12}" r="3.5" fill="{stroke_col}" />'
            )
            svg_parts.append(
                f'<text x="{x + 14:.1f}" y="{top_pad - 18}" fill="{muted}" '
                f'font-family="monospace" font-size="10">{html.escape(date_label[:20])}</text>'
            )

            ages_map = ages_by_event.get(ev.id, {})
            ages_badge = ", ".join(f"{k} ({v}y)" for k, v in ages_map.items())
            sub_line = ages_badge if ages_badge else ", ".join(ev.locations[:2])
            tooltip_parts = [ev.title, date_label]
            if ev.locations:
                tooltip_parts.append(f"Locations: {', '.join(ev.locations)}")
            if ages_badge:
                tooltip_parts.append(f"Ages: {ages_badge}")
            if ev.summary:
                tooltip_parts.append(ev.summary)

            svg_parts.append('<g class="timeline-event">')
            svg_parts.append(f"<title>{html.escape(' | '.join(tooltip_parts))}</title>")
            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{card_w}" height="{card_h}" rx="6" '
                f'fill="{bg}" stroke="{stroke_col}" stroke-width="{"2.5" if is_paradox else "1.5"}" />'
            )
            svg_parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="5" height="{card_h}" rx="2" fill="{stroke_col}" />'
            )
            svg_parts.append(
                f'<text x="{x + 12:.1f}" y="{y + 20:.1f}" fill="{text}" font-family="sans-serif" '
                f'font-size="12" font-weight="700">{html.escape(ev.title[:22])}</text>'
            )
            svg_parts.append(
                f'<text x="{x + 12:.1f}" y="{y + 36:.1f}" fill="{muted}" font-family="monospace" '
                f'font-size="10">{html.escape(date_label[:24])}</text>'
            )
            if sub_line:
                svg_parts.append(
                    f'<text x="{x + 12:.1f}" y="{y + 49:.1f}" fill="{color}" font-family="sans-serif" '
                    f'font-size="10">{html.escape(sub_line[:26])}</text>'
                )
            svg_parts.append("</g>")

        if not sorted_events:
            svg_parts.append(
                f'<text x="{svg_w / 2:.1f}" y="{svg_h / 2:.1f}" text-anchor="middle" '
                f'fill="{muted}" font-family="sans-serif" font-size="14">'
                f'No timeline events recorded yet.</text>'
            )

        svg_parts.append("</svg>")
        svg_markup = "\n".join(svg_parts)

        # Paradox diagnostics banner
        if paradoxes:
            items_html = "".join(
                f"<li><strong>{html.escape(p['type'].upper())}</strong>: "
                f"{html.escape(p['message'])}</li>"
                for p in paradoxes
            )
            paradox_html = (
                f'<section class="paradox-box"><h3>Paradoxes Detected ({len(paradoxes)})</h3>'
                f"<ul>{items_html}</ul></section>"
            )
        else:
            paradox_html = (
                '<section class="ok-box"><strong>Chronology Consistent</strong>: '
                "0 paradoxes detected.</section>"
            )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{html.escape(title)}</title>
<style>
  body {{
    margin: 0; padding: 20px; background: {bg}; color: {text};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }}
  h1 {{ margin: 0 0 12px 0; font-size: 20px; }}
  .meta {{ color: {muted}; font-size: 13px; margin-bottom: 14px; }}
  .canvas-wrap {{
    overflow-x: auto; border: 1px solid {border}; border-radius: 8px; background: {surface};
  }}
  .paradox-box {{
    margin-top: 16px; padding: 12px 16px; border-radius: 8px;
    border: 1px solid #ef4444; background: {"#3b1219" if dark else "#fef2f2"};
  }}
  .paradox-box h3 {{ margin: 0 0 8px 0; color: #ef4444; font-size: 14px; }}
  .paradox-box ul {{ margin: 0; padding-left: 18px; font-size: 13px; }}
  .ok-box {{
    margin-top: 16px; padding: 10px 14px; border-radius: 8px; font-size: 13px;
    border: 1px solid #10b981; background: {"#0f2e24" if dark else "#ecfdf5"};
  }}
</style>
</head>
<body>
  <h1>{html.escape(title)}</h1>
  <div class="meta">{len(sorted_events)} events across {len(lanes)} thread(s) &bull; {len(self.birth_records)} character birth record(s)</div>
  <div class="canvas-wrap">{svg_markup}</div>
  {paradox_html}
</body>
</html>
"""


# ==============================================================================
# 2. Writing Log Tracker & Deadline Scheduler
# ==============================================================================

class WritingLogTracker:
    """
    Tracks daily net manuscript word counts atomically in `<project_root>/writing_log.json`,
    computes writing streaks & average daily pace, and plans deadline quotas.
    """

    FILENAME = "writing_log.json"

    def __init__(self, project_root: Union[MultiWriterProject, str, os.PathLike]):
        self.project_root: str = _resolve_root_dir(project_root)
        self.storage_path: str = os.path.join(self.project_root, self.FILENAME)
        self.entries: Dict[str, Dict[str, Any]] = {}
        self.baseline_words: int = 0
        if os.path.isfile(self.storage_path):
            self.load()

    def save(self) -> str:
        payload = {
            "version": 1,
            "baseline_words": self.baseline_words,
            "updated_at": time.time(),
            "entries": self.entries,
        }
        atomic_write(self.storage_path, json.dumps(payload, indent=2, sort_keys=True))
        return self.storage_path

    def load(self) -> None:
        if not os.path.isfile(self.storage_path):
            return
        with open(self.storage_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.baseline_words = int(data.get("baseline_words", 0) or 0)
        raw_entries = data.get("entries", {})
        self.entries = dict(raw_entries) if isinstance(raw_entries, dict) else {}
        self._recompute_net_words()

    def _recompute_net_words(self) -> None:
        # Walk entries in ascending ISO date order so backfilled or edited logs recompute deltas deterministically
        prev_total = self.baseline_words
        for d_key in sorted(self.entries.keys()):
            entry = self.entries[d_key]
            cur_total = int(entry.get("total_words", 0))
            entry["date"] = d_key
            entry["net_words"] = cur_total - prev_total
            prev_total = cur_total

    def record_daily_words(
        self,
        total_words: int,
        date_str: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Records the cumulative manuscript word count for `date_str` (ISO YYYY-MM-DD;
        defaults to today), updates daily net words written, and saves atomically.
        """
        if date_str is None:
            d_key = date.today().isoformat()
        else:
            parsed = date.fromisoformat(str(date_str).strip()[:10])
            d_key = parsed.isoformat()

        total_int = max(0, int(total_words))
        prev_sessions = int(self.entries.get(d_key, {}).get("sessions", 0))
        self.entries[d_key] = {
            "date": d_key,
            "total_words": total_int,
            "net_words": 0,
            "sessions": prev_sessions + 1,
            "updated_at": time.time(),
        }
        self._recompute_net_words()
        self.save()
        return dict(self.entries[d_key])

    def get_daily_entries(self) -> List[Dict[str, Any]]:
        return [dict(self.entries[k]) for k in sorted(self.entries.keys())]

    def get_streak(self, as_of_date: Optional[str] = None) -> int:
        """
        Returns consecutive calendar days with positive net words (> 0) ending on
        `as_of_date` (or on the most recent logged active date when `as_of_date` is None).
        """
        active_dates = sorted(
            date.fromisoformat(k)
            for k, v in self.entries.items()
            if int(v.get("net_words", 0)) > 0
        )
        if not active_dates:
            return 0

        active_set = set(active_dates)
        cursor = date.fromisoformat(as_of_date[:10]) if as_of_date else active_dates[-1]
        if cursor not in active_set:
            return 0

        streak = 0
        while cursor in active_set:
            streak += 1
            cursor = cursor - timedelta(days=1)
        return streak

    def get_longest_streak(self) -> int:
        active_dates = sorted(
            date.fromisoformat(k)
            for k, v in self.entries.items()
            if int(v.get("net_words", 0)) > 0
        )
        if not active_dates:
            return 0
        best = 1
        run = 1
        for idx in range(1, len(active_dates)):
            if (active_dates[idx] - active_dates[idx - 1]).days == 1:
                run += 1
                best = max(best, run)
            else:
                run = 1
        return best

    def get_average_daily_pace(self, active_days_only: bool = True) -> float:
        """Computes average net words written per day."""
        if not self.entries:
            return 0.0
        if active_days_only:
            vals = [int(v.get("net_words", 0)) for v in self.entries.values() if int(v.get("net_words", 0)) > 0]
        else:
            vals = [int(v.get("net_words", 0)) for v in self.entries.values()]
        if not vals:
            return 0.0
        return round(sum(vals) / len(vals), 2)

    def calculate_deadline_plan(
        self,
        current_words: int,
        target_words: int,
        deadline_iso: str,
        writing_days_per_week: int = 5,
        today_iso: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Computes a structured writing deadline schedule:
        `{remaining_words, calendar_days_left, writing_days_left, words_per_writing_day, on_track, status_text}`.
        """
        cur_w = max(0, int(current_words))
        tgt_w = max(0, int(target_words))
        remaining_words = max(0, tgt_w - cur_w)

        deadline_dt = date.fromisoformat(str(deadline_iso).strip()[:10])
        today_dt = date.fromisoformat(str(today_iso).strip()[:10]) if today_iso else date.today()
        delta_days = (deadline_dt - today_dt).days
        calendar_days_left = max(0, delta_days)

        wdpw = max(1, min(7, int(writing_days_per_week)))
        if calendar_days_left <= 0:
            writing_days_left = 0
        else:
            full_weeks, rem_days = divmod(calendar_days_left, 7)
            writing_days_left = full_weeks * wdpw + min(rem_days, wdpw)
            writing_days_left = max(1, writing_days_left)

        avg_pace = self.get_average_daily_pace(active_days_only=True)

        if remaining_words == 0:
            words_per_writing_day = 0
            on_track = True
            status_text = f"Target achieved! ({cur_w:,} / {tgt_w:,} words)"
        elif delta_days < 0 or writing_days_left == 0:
            words_per_writing_day = remaining_words
            on_track = False
            status_text = (
                f"Deadline passed ({deadline_dt.isoformat()}) with "
                f"{remaining_words:,} words remaining."
            )
        else:
            words_per_writing_day = int(math.ceil(remaining_words / writing_days_left))
            if avg_pace > 0:
                on_track = avg_pace >= words_per_writing_day
            else:
                on_track = words_per_writing_day <= 2000

            if on_track:
                pace_note = f" (avg pace: {avg_pace:,.0f} w/day)" if avg_pace > 0 else ""
                status_text = (
                    f"On track: {words_per_writing_day:,} words/writing day needed across "
                    f"{writing_days_left} writing days ({calendar_days_left} calendar days left){pace_note}."
                )
            else:
                pace_note = f" vs current avg {avg_pace:,.0f} w/day" if avg_pace > 0 else ""
                status_text = (
                    f"Behind pace: need {words_per_writing_day:,} words/writing day across "
                    f"{writing_days_left} writing days{pace_note}."
                )

        return {
            "remaining_words": remaining_words,
            "calendar_days_left": calendar_days_left,
            "writing_days_left": writing_days_left,
            "words_per_writing_day": words_per_writing_day,
            "on_track": on_track,
            "status_text": status_text,
            "average_daily_pace": avg_pace,
            "streak_days": self.get_streak(),
        }


# ==============================================================================
# 3. Manuskript-Style Word & N-Gram Frequency / Repetition Heatmap Analyzer
# ==============================================================================

_STOPWORDS: Set[str] = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "say", "her", "she", "will", "one", "all", "would",
    "there", "their", "what", "out", "about", "who", "get", "which", "when",
    "make", "can", "like", "time", "just", "him", "know", "take", "into",
    "year", "your", "some", "could", "them", "see", "other", "than", "then",
    "now", "look", "only", "come", "its", "over", "think", "also", "back",
    "after", "use", "two", "how", "our", "work", "first", "well", "way",
    "even", "new", "want", "because", "any", "these", "give", "day", "most",
    "was", "were", "been", "had", "has", "are", "did", "does", "done", "wasn",
    "weren", "isn", "aren", "don", "didn", "couldn", "wouldn", "shouldn",
    "she", "him", "hers", "ours", "yours", "theirs", "itself", "himself",
    "herself", "themselves", "very", "more", "much", "such", "through", "where",
    "before", "between", "under", "again", "still", "while", "being", "here",
    "upon", "down", "both", "each", "those", "against", "during", "without",
    "off", "too", "own", "same", "few", "should", "must", "might", "may",
    "yet", "nor", "per", "via", "onto",
}

_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z']*")


class WordFrequencyAnalyzer:
    """
    Manuskript-style lexical frequency, n-gram repetition detector, and
    per-chapter overuse heatmap generator.
    """

    @staticmethod
    def _clean_text(raw_text: str) -> str:
        # Remove fenced code blocks, markdown links, HTML comments/tags, and LaTeX commands
        cleaned = re.sub(r"```.*?```", " ", raw_text or "", flags=re.DOTALL)
        cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.DOTALL)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        cleaned = re.sub(r"https?://\S+", " ", cleaned)
        cleaned = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", cleaned)
        return cleaned

    @classmethod
    def tokenize(cls, text: str) -> List[str]:
        cleaned = cls._clean_text(text)
        tokens: List[str] = []
        for match in _TOKEN_RE.findall(cleaned):
            tok = match.strip("'").lower()
            if len(tok) >= 2:
                tokens.append(tok)
        return tokens

    @classmethod
    def analyze_project_frequencies(
        cls,
        project: MultiWriterProject,
        top_n: int = 40,
        include_stopwords: bool = False,
        include_unused: bool = False,
        overuse_rate_per_1000: float = 15.0,
    ) -> Dict[str, Any]:
        """
        Analyzes word & bigram frequencies across all active manuscript documents,
        flagging overused words and repeated bigrams per chapter and building a
        normalized repetition heatmap.
        """
        top_limit = max(1, int(top_n))
        trash_id = project.get_trash_folder_id()

        # Collect active manuscript text items in binder order
        ordered_ids: List[str] = []
        seen: Set[str] = set()

        def _walk(item_id: str) -> None:
            if item_id in seen or item_id not in project.items:
                return
            seen.add(item_id)
            item = project.items[item_id]
            if item.type == "trash" or (trash_id and project.is_descendant(trash_id, item_id)):
                return
            if item.type not in project.NON_MANUSCRIPT_TYPES:
                if include_unused or not getattr(item, "is_unused", False):
                    ordered_ids.append(item_id)
            for cid in item.children:
                _walk(cid)

        for rid in project.root_item_ids:
            _walk(rid)
        for iid in project.items:
            if iid not in seen:
                _walk(iid)

        global_word_counts: Counter = Counter()
        global_bigram_counts: Counter = Counter()
        global_trigram_counts: Counter = Counter()
        word_by_chapter: Dict[str, Dict[str, int]] = defaultdict(dict)
        bigram_by_chapter: Dict[str, Dict[str, int]] = defaultdict(dict)

        per_chapter: List[Dict[str, Any]] = []
        total_raw_words = 0

        for item_id in ordered_ids:
            item = project.items[item_id]
            raw_tokens = cls.tokenize(project.get_text(item_id))
            ch_total = len(raw_tokens)
            total_raw_words += ch_total

            content_tokens = (
                raw_tokens
                if include_stopwords
                else [t for t in raw_tokens if t not in _STOPWORDS and len(t) >= 3]
            )
            ch_word_counts = Counter(content_tokens)

            ch_bigrams: Counter = Counter()
            for i in range(len(raw_tokens) - 1):
                w1, w2 = raw_tokens[i], raw_tokens[i + 1]
                if not include_stopwords and (w1 in _STOPWORDS and w2 in _STOPWORDS):
                    continue
                if len(w1) < 2 or len(w2) < 2:
                    continue
                bg = f"{w1} {w2}"
                ch_bigrams[bg] += 1

            ch_trigrams: Counter = Counter()
            for i in range(len(raw_tokens) - 2):
                w1, w2, w3 = raw_tokens[i], raw_tokens[i + 1], raw_tokens[i + 2]
                if not include_stopwords and (w1 in _STOPWORDS and w2 in _STOPWORDS and w3 in _STOPWORDS):
                    continue
                tg = f"{w1} {w2} {w3}"
                ch_trigrams[tg] += 1

            global_word_counts.update(ch_word_counts)
            global_bigram_counts.update(ch_bigrams)
            global_trigram_counts.update(ch_trigrams)

            for w, cnt in ch_word_counts.items():
                word_by_chapter[w][item.title] = cnt
            for bg, cnt in ch_bigrams.items():
                bigram_by_chapter[bg][item.title] = cnt

            # Flag overused words & bigrams within this chapter
            ch_overused_words: List[Dict[str, Any]] = []
            for w, cnt in ch_word_counts.most_common(25):
                rate = (cnt / ch_total * 1000.0) if ch_total > 0 else 0.0
                if cnt >= 3 and rate >= overuse_rate_per_1000:
                    ch_overused_words.append({
                        "word": w,
                        "count": cnt,
                        "rate_per_1000": round(rate, 2),
                    })

            ch_overused_bigrams: List[Dict[str, Any]] = []
            for bg, cnt in ch_bigrams.most_common(20):
                rate = (cnt / ch_total * 1000.0) if ch_total > 0 else 0.0
                if cnt >= 2 and (cnt >= 3 or rate >= overuse_rate_per_1000):
                    ch_overused_bigrams.append({
                        "bigram": bg,
                        "count": cnt,
                        "rate_per_1000": round(rate, 2),
                    })

            unique_ch = len(ch_word_counts)
            content_total = sum(ch_word_counts.values())
            rep_score = round(1.0 - (unique_ch / content_total), 4) if content_total > 0 else 0.0

            per_chapter.append({
                "item_id": item_id,
                "title": item.title,
                "word_count": ch_total,
                "unique_words": unique_ch,
                "repetition_score": rep_score,
                "top_words": [
                    {"word": w, "count": cnt}
                    for w, cnt in ch_word_counts.most_common(min(15, top_limit))
                ],
                "overused_words": ch_overused_words,
                "overused_bigrams": ch_overused_bigrams,
            })

        top_words: List[Dict[str, Any]] = []
        overused_words: List[Dict[str, Any]] = []
        for w, cnt in global_word_counts.most_common(top_limit):
            rate = (cnt / total_raw_words * 1000.0) if total_raw_words > 0 else 0.0
            flagged = cnt >= 3 and rate >= overuse_rate_per_1000
            rec = {
                "word": w,
                "count": cnt,
                "rate_per_1000": round(rate, 2),
                "chapters": dict(word_by_chapter[w]),
                "overused": flagged,
            }
            top_words.append(rec)
            if flagged:
                overused_words.append(rec)

        top_bigrams: List[Dict[str, Any]] = []
        overused_bigrams: List[Dict[str, Any]] = []
        for bg, cnt in global_bigram_counts.most_common(top_limit):
            rate = (cnt / total_raw_words * 1000.0) if total_raw_words > 0 else 0.0
            flagged = cnt >= 2 and (cnt >= 3 or rate >= overuse_rate_per_1000)
            rec = {
                "bigram": bg,
                "count": cnt,
                "rate_per_1000": round(rate, 2),
                "chapters": dict(bigram_by_chapter[bg]),
                "overused": flagged,
            }
            top_bigrams.append(rec)
            if flagged:
                overused_bigrams.append(rec)

        top_trigrams = [
            {
                "trigram": tg,
                "count": cnt,
                "rate_per_1000": round((cnt / total_raw_words * 1000.0) if total_raw_words > 0 else 0.0, 2),
            }
            for tg, cnt in global_trigram_counts.most_common(min(20, top_limit))
            if cnt >= 2
        ]

        # Build normalized [0.0, 1.0] repetition heatmap across chapters for top 20 words
        heatmap_words = [entry["word"] for entry in top_words[:20]]
        max_cell = 1
        for w in heatmap_words:
            for cnt in word_by_chapter[w].values():
                if cnt > max_cell:
                    max_cell = cnt

        heatmap: Dict[str, Dict[str, float]] = {}
        for ch_entry in per_chapter:
            ch_title = ch_entry["title"]
            row_map: Dict[str, float] = {}
            for w in heatmap_words:
                cnt = word_by_chapter[w].get(ch_title, 0)
                row_map[w] = round(cnt / max_cell, 3) if max_cell > 0 else 0.0
            heatmap[ch_title] = row_map

        return {
            "total_words": total_raw_words,
            "unique_words": len(global_word_counts),
            "top_words": top_words,
            "top_bigrams": top_bigrams,
            "top_trigrams": top_trigrams,
            "overused_words": overused_words,
            "overused_bigrams": overused_bigrams,
            "per_chapter": per_chapter,
            "heatmap": heatmap,
        }

    @staticmethod
    def render_heatmap_html(analysis: Dict[str, Any], dark: bool = True) -> str:
        """Renders an offline HTML repetition heatmap table from `analyze_project_frequencies()`."""
        bg = "#0f172a" if dark else "#ffffff"
        text = "#f8fafc" if dark else "#0f172a"
        border = "#334155" if dark else "#cbd5e1"
        heatmap = analysis.get("heatmap", {})
        chapters = list(heatmap.keys())
        words = list(next(iter(heatmap.values())).keys()) if chapters else []

        header_cells = "".join(f"<th>{html.escape(w)}</th>" for w in words)
        body_rows: List[str] = []
        for ch in chapters:
            cells = []
            for w in words:
                val = float(heatmap[ch].get(w, 0.0))
                alpha = min(0.9, max(0.05, val))
                cell_bg = f"rgba(239, 68, 68, {alpha:.2f})" if val > 0 else "transparent"
                cells.append(f'<td style="background:{cell_bg};text-align:center;">{val:.2f}</td>')
            body_rows.append(f"<tr><th>{html.escape(ch)}</th>{''.join(cells)}</tr>")

        return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8" /><title>Word Repetition Heatmap</title>
<style>
  body {{ background:{bg}; color:{text}; font-family:sans-serif; padding:16px; }}
  table {{ border-collapse:collapse; font-size:12px; }}
  th, td {{ border:1px solid {border}; padding:4px 8px; }}
</style></head>
<body>
  <h2>Word Repetition Heatmap</h2>
  <table><thead><tr><th>Chapter</th>{header_cells}</tr></thead>
  <tbody>{''.join(body_rows)}</tbody></table>
</body></html>"""
