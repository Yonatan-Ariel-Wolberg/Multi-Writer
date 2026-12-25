"""
Multi-Writer — Studio Shell: Curated Workspace Focus Presets & Persistence
==============================================================================
Module:       multi_writer.ui.focus_presets
Layer:        Desktop UI — Workspace Focus Presets
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`dataclasses`, `json`, `os`, `tempfile`, `typing`);
              `multi_writer.core.logging_utils`; lazy `multi_writer.core.i18n`

Purpose:
    Declares and applies Multi-Writer's 5 curated workspace focus presets
    (`academic_latex`, `novel_scrivener`, `data_sql_notebooks`, `office_suite`,
    `full_studio`) across all 14 studio tabs with 6-locale live i18n label
    compatibility and atomic user-space config persistence.

Security & Rootless Invariants:
    - Strictly offline and rootless: persists preferences atomically under
      `~/.config/Multi-Writer/focus_preset.json` with bounded config reads
      (`MAX_FOCUS_PRESET_CONFIG_BYTES`), safe show-before-hide tab visibility,
      and fallback to `"full_studio"` on corrupt config.

Key Exports:
    - `DEFAULT_FOCUS_PRESET_ID`, `MAX_FOCUS_PRESET_CONFIG_BYTES`,
      `FocusPreset`, `FOCUS_PRESET_LIST`, `FOCUS_PRESETS`, `FOCUS_PRESET_IDS`
    - `FocusPresetManager`, `get_default_focus_preset_config_path`,
      `normalize_focus_preset_id`, `save_focus_preset`, `load_focus_preset`,
      `save_welcome_hub_preference`, `load_welcome_hub_preference`,
      `is_tab_visible_safe`
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("ui.focus_presets")

DEFAULT_FOCUS_PRESET_ID: str = "academic_focus"
MAX_FOCUS_PRESET_CONFIG_BYTES: int = 64 * 1024  # 64 KB defensive cap


@dataclass(frozen=True)
class FocusPreset:
    """Immutable specification for a Multi-Writer workspace focus preset."""

    id: str
    label: str
    short_label: str
    description: str
    visible_tabs: Tuple[str, ...]
    default_tab: str
    show_all_tabs: bool = False
    recommended_binder_visible: bool = True
    recommended_inspector_visible: bool = False
    compact_chrome: bool = True
    badge: str = ""


FOCUS_PRESET_LIST: Tuple[FocusPreset, ...] = (
    FocusPreset(
        id="academic_focus",
        label="Academic Focus (4 Tabs)",
        short_label="Academic Focus",
        description="Calm 4-tab academic workspace (Write, LaTeX, Data & Figures, References); all other modules stay one click away in + Tools and Ctrl+K.",
        visible_tabs=(
            "Markdown",
            "LaTeX",
            "Data Studio",
            "References",
        ),
        default_tab="LaTeX",
        show_all_tabs=False,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="Write · LaTeX · Data · Refs",
    ),
    FocusPreset(
        id="zen_writer",
        label="Zen Writer (1 Tab)",
        short_label="Zen",
        description="Distraction-free single-tab writing canvas with binder and inspector tucked away.",
        visible_tabs=(
            "Markdown",
        ),
        default_tab="Markdown",
        show_all_tabs=False,
        recommended_binder_visible=False,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="Distraction-Free",
    ),
    FocusPreset(
        id="academic_latex",
        label="Academic & TeXAtelier",
        short_label="Academic+",
        description="Extended scholarly workspace with Markdown, LaTeX, Word (DOCX), BiblioDesk references, CellMatrix/ChromaPlot data, and DeltaTrace diffs.",
        visible_tabs=(
            "Markdown",
            "LaTeX",
            "Word (DOCX)",
            "References",
            "Data Studio",
            "Diff Viewer",
        ),
        default_tab="LaTeX",
        show_all_tabs=False,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="LaTeX · BibTeX · Data",
    ),
    FocusPreset(
        id="novel_scrivener",
        label="Fiction & BookSpine",
        short_label="Fiction",
        description="Long-form fiction studio with BookSpine binder, corkboard cards, outliner, ThreadLine plotlines, and PersonaIndex characters.",
        visible_tabs=(
            "Markdown",
            "Scrivenings",
            "Corkboard",
            "Outliner",
            "Timeline",
            "Characters",
        ),
        default_tab="Markdown",
        show_all_tabs=False,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="Draft · Cards · Plot",
    ),
    FocusPreset(
        id="data_sql_notebooks",
        label="Data, StrataSQL & KernelPad",
        short_label="Data & SQL",
        description="Reproducible analytics combining CellMatrix/ChromaPlot, StrataSQL queries, KernelPad notebooks, and PodiumStage slides.",
        visible_tabs=(
            "Data Studio",
            "Notebook Studio",
            "Markdown",
            "Slide Studio",
        ),
        default_tab="Data Studio",
        show_all_tabs=False,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="SQL · Notebooks · Slides",
    ),
    FocusPreset(
        id="office_suite",
        label="CodexPage & PodiumStage",
        short_label="Office",
        description="Calm everyday office suite for CodexPage documents, PodiumStage decks, CellMatrix sheets, VellumMark, and DeltaTrace diffs.",
        visible_tabs=(
            "Word (DOCX)",
            "Slide Studio",
            "Data Studio",
            "Markdown",
            "Diff Viewer",
        ),
        default_tab="Word (DOCX)",
        show_all_tabs=False,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=True,
        badge="DOCX · PPTX · Sheets",
    ),
    FocusPreset(
        id="full_studio",
        label="Full Suite (All 14 Tabs)",
        short_label="Full Suite",
        description="Show every workspace studio tab simultaneously for unrestricted multi-modal workflows.",
        visible_tabs=(),
        default_tab="Markdown",
        show_all_tabs=True,
        recommended_binder_visible=True,
        recommended_inspector_visible=False,
        compact_chrome=False,
        badge="All 14 Studios",
    ),
)

_PRESET_ALIASES: Dict[str, str] = {
    "academic": "academic_focus",
    "zen": "zen_writer",
    "fiction": "novel_scrivener",
    "fiction_script": "novel_scrivener",
    "full": "full_studio",
}

FOCUS_PRESETS: Dict[str, FocusPreset] = {p.id: p for p in FOCUS_PRESET_LIST}
FOCUS_PRESET_IDS: Tuple[str, ...] = tuple(p.id for p in FOCUS_PRESET_LIST)


def get_default_focus_preset_config_path() -> str:
    """Return the default offline local JSON config path for Focus Preset persistence."""
    return os.path.join(os.path.expanduser("~"), ".config", "Multi-Writer", "focus_preset.json")


def normalize_focus_preset_id(preset_id: Optional[str]) -> str:
    """Normalize a preset identifier string (preserving empty/unknown values for validation)."""
    if preset_id is None:
        return ""
    norm = str(preset_id).strip().lower().replace("-", "_").replace(" ", "_")
    return _PRESET_ALIASES.get(norm, norm)


def _read_config_payload(target: str) -> Dict[str, Any]:
    """Safely read an existing focus preset JSON config dictionary, or empty dict on error."""
    if not os.path.isfile(target):
        return {}
    try:
        if os.path.getsize(target) > MAX_FOCUS_PRESET_CONFIG_BYTES:
            _logger.warning("Focus preset config %s exceeds safety cap; ignoring.", target)
            return {}
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError) as exc:
        log_suppressed(_logger, f"Failed reading focus preset config {target!r}", exc)
        return {}


def _atomic_write_json(target: str, payload: Dict[str, Any]) -> None:
    """Atomically persist a JSON dictionary to `target` using a temp file + os.replace."""
    parent_dir = os.path.dirname(os.path.abspath(target))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent_dir or None,
            prefix=".focus_preset_",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            json.dump(payload, fh, indent=2, ensure_ascii=False, sort_keys=True)
            fh.write("\n")
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError as exc:
                log_suppressed(_logger, "os.fsync() unsupported on focus preset temp file", exc)
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                log_suppressed(_logger, f"Failed cleaning up temp file {tmp_path!r}", exc)


def save_focus_preset(
    preset_id: str,
    config_path: Optional[str] = None,
    *,
    show_welcome_on_startup: Optional[bool] = None,
) -> str:
    """Atomically save the selected Focus Preset ID to local JSON config."""
    canonical = normalize_focus_preset_id(preset_id)
    if canonical not in FOCUS_PRESETS:
        raise ValueError(
            f"Unknown focus preset {preset_id!r}. Valid presets: {', '.join(FOCUS_PRESET_IDS)}"
        )

    target = os.path.abspath(os.path.expanduser(config_path or get_default_focus_preset_config_path()))
    payload = _read_config_payload(target)
    payload["preset_id"] = canonical
    if show_welcome_on_startup is not None:
        payload["show_welcome_on_startup"] = bool(show_welcome_on_startup)

    _atomic_write_json(target, payload)
    return canonical


def load_focus_preset(config_path: Optional[str] = None) -> str:
    """Load the persisted Focus Preset ID, falling back cleanly to `'full_studio'` on any error."""
    target = os.path.abspath(os.path.expanduser(config_path or get_default_focus_preset_config_path()))
    if not os.path.isfile(target):
        return DEFAULT_FOCUS_PRESET_ID

    payload = _read_config_payload(target)
    raw_id = payload.get("preset_id")
    if not isinstance(raw_id, str):
        return DEFAULT_FOCUS_PRESET_ID

    canonical = normalize_focus_preset_id(raw_id)
    if canonical in FOCUS_PRESETS:
        return canonical
    return DEFAULT_FOCUS_PRESET_ID


def save_welcome_hub_preference(
    show_on_startup: bool,
    config_path: Optional[str] = None,
) -> bool:
    """Atomically save the Welcome Hub 'Show on startup' flag alongside the Focus Preset."""
    target = os.path.abspath(os.path.expanduser(config_path or get_default_focus_preset_config_path()))
    payload = _read_config_payload(target)
    raw_preset = payload.get("preset_id")
    canonical_preset = (
        normalize_focus_preset_id(raw_preset)
        if isinstance(raw_preset, str) and normalize_focus_preset_id(raw_preset) in FOCUS_PRESETS
        else DEFAULT_FOCUS_PRESET_ID
    )
    payload["preset_id"] = canonical_preset
    payload["show_welcome_on_startup"] = bool(show_on_startup)
    _atomic_write_json(target, payload)
    return bool(show_on_startup)


def load_welcome_hub_preference(config_path: Optional[str] = None, default: bool = True) -> bool:
    """Load the Welcome Hub 'Show on startup' preference cleanly with boolean fallback."""
    target = os.path.abspath(os.path.expanduser(config_path or get_default_focus_preset_config_path()))
    payload = _read_config_payload(target)
    val = payload.get("show_welcome_on_startup")
    if isinstance(val, bool):
        return val
    return bool(default)


def _build_reverse_i18n_tab_map() -> Dict[str, str]:
    """Build a lowercase translated-label -> canonical English tab label lookup across all locales."""
    reverse_map: Dict[str, str] = {}
    try:
        from ..core.i18n import BUILTIN_CATALOGS
    except Exception as exc:
        log_suppressed(_logger, "Could not load BUILTIN_CATALOGS for reverse tab lookup", exc)
        return reverse_map

    en_cat = BUILTIN_CATALOGS.get("en", {})
    tab_keys = [k for k in en_cat.keys() if k.startswith("tab.")]
    for key in tab_keys:
        canonical_en = str(en_cat.get(key, "")).strip()
        if not canonical_en:
            continue
        reverse_map[canonical_en.lower()] = canonical_en
        for _loc, loc_cat in BUILTIN_CATALOGS.items():
            translated = str(loc_cat.get(key, "")).strip()
            if translated:
                reverse_map[translated.lower()] = canonical_en
    return reverse_map


def _get_cached_orig_tabs(tab_widget: Any) -> Optional[List[str]]:
    """Retrieve `_mw_i18n_orig_tabs` from either Python attribute or Qt dynamic property."""
    attr_val = getattr(tab_widget, "_mw_i18n_orig_tabs", None)
    if isinstance(attr_val, (list, tuple)):
        return [str(v) for v in attr_val]
    prop_fn = getattr(tab_widget, "property", None)
    if callable(prop_fn):
        try:
            prop_val = prop_fn("_mw_i18n_orig_tabs")
            if isinstance(prop_val, (list, tuple)):
                return [str(v) for v in prop_val]
            if isinstance(prop_val, str) and prop_val.strip().startswith("["):
                parsed = json.loads(prop_val)
                if isinstance(parsed, list):
                    return [str(v) for v in parsed]
        except Exception as exc:
            log_suppressed(_logger, "Reading _mw_i18n_orig_tabs Qt property failed", exc)
    return None


def _resolve_tab_canonical_and_live(
    tab_widget: Any,
    idx: int,
    cached_orig: Optional[List[str]],
    reverse_i18n: Dict[str, str],
) -> Tuple[str, str]:
    """Return `(canonical_english_name, live_label)` for tab `idx` even under active i18n."""
    live_label = ""
    tab_text_fn = getattr(tab_widget, "tabText", None)
    if callable(tab_text_fn):
        try:
            live_label = str(tab_text_fn(idx) or "").strip()
        except Exception as exc:
            log_suppressed(_logger, f"tabText({idx}) failed during focus preset resolution", exc)

    if cached_orig is not None and 0 <= idx < len(cached_orig) and cached_orig[idx].strip():
        return cached_orig[idx].strip(), live_label

    if live_label:
        mapped = reverse_i18n.get(live_label.lower())
        if mapped:
            return mapped, live_label

    return live_label, live_label


def _set_tab_visible_safe(tab_widget: Any, idx: int, visible: bool) -> bool:
    """Apply tab visibility via `setTabVisible`, returning True if fallback storage was used."""
    setter = getattr(tab_widget, "setTabVisible", None)
    if callable(setter):
        try:
            setter(idx, bool(visible))
            return False
        except Exception as exc:
            log_suppressed(_logger, f"QTabWidget.setTabVisible({idx}, {visible}) failed; using fallback", exc)

    fallback = getattr(tab_widget, "_mw_focus_tab_visible", None)
    if not isinstance(fallback, dict):
        fallback = {}
        tab_widget._mw_focus_tab_visible = fallback
    fallback[idx] = bool(visible)
    return True


def is_tab_visible_safe(tab_widget: Any, idx: int) -> bool:
    """Query tab visibility cleanly across real Qt, headless stubs, and minimal fallback mocks."""
    getter = getattr(tab_widget, "isTabVisible", None)
    if callable(getter):
        try:
            return bool(getter(idx))
        except Exception as exc:
            log_suppressed(_logger, f"QTabWidget.isTabVisible({idx}) failed; checking fallback", exc)
    fallback = getattr(tab_widget, "_mw_focus_tab_visible", None)
    if isinstance(fallback, dict) and idx in fallback:
        return bool(fallback[idx])
    return True


class FocusPresetManager:
    """Applies, queries, and persists Multi-Writer's 5 Workspace Focus Presets."""

    PRESETS: Dict[str, FocusPreset] = FOCUS_PRESETS
    DEFAULT_PRESET_ID: str = DEFAULT_FOCUS_PRESET_ID

    @classmethod
    def list_presets(cls) -> List[FocusPreset]:
        """Return all 5 curated focus presets in canonical display order."""
        return list(FOCUS_PRESET_LIST)

    @classmethod
    def is_valid_preset(cls, preset_id: Optional[str]) -> bool:
        """Return True when `preset_id` resolves to one of the 5 known focus presets."""
        return normalize_focus_preset_id(preset_id) in FOCUS_PRESETS

    @classmethod
    def resolve_preset_id(cls, preset_id: Optional[str]) -> str:
        """Resolve an optional preset ID to a canonical preset key, raising ValueError if invalid."""
        canonical = normalize_focus_preset_id(preset_id)
        if canonical not in FOCUS_PRESETS:
            raise ValueError(
                f"Unknown focus preset {preset_id!r}. Valid presets: {', '.join(FOCUS_PRESET_IDS)}"
            )
        return canonical

    @classmethod
    def get_preset(cls, preset_id: str) -> FocusPreset:
        """Return the immutable `FocusPreset` specification for `preset_id`."""
        return FOCUS_PRESETS[cls.resolve_preset_id(preset_id)]

    @classmethod
    def save_preset(
        cls,
        preset_id: str,
        config_path: Optional[str] = None,
        *,
        show_welcome_on_startup: Optional[bool] = None,
    ) -> str:
        """Persist `preset_id` atomically to local JSON configuration."""
        return save_focus_preset(
            preset_id,
            config_path=config_path,
            show_welcome_on_startup=show_welcome_on_startup,
        )

    @classmethod
    def load_preset(cls, config_path: Optional[str] = None) -> str:
        """Load persisted focus preset ID with `'full_studio'` fallback."""
        return load_focus_preset(config_path=config_path)

    @classmethod
    def apply_preset(
        cls,
        window: Any,
        preset_id: str,
        *,
        persist: bool = False,
        config_path: Optional[str] = None,
        apply_layout_hints: bool = True,
    ) -> Dict[str, Any]:
        """Apply a curated workspace focus preset to `window` cleanly across all 6 UI locales.

        Steps:
          1. Resolve preset and map every tab index to its canonical English name
             (via `_mw_i18n_orig_tabs`, reverse i18n lookup, and live `tabText`).
          2. Under `_switching_workspace = True` (preventing `_on_tab_changed` from
             collapsing multi-workspace presets back to a single Activity Rail group),
             show matching tabs BEFORE hiding non-matching tabs and select the
             preset's preferred default tab.
          3. Apply calm optional inspector/binder layout hints and record
             `window.active_focus_preset` + `window._focus_preset_layout_hint`.
          4. Optionally persist the preset atomically to local JSON config.
        """
        preset = cls.get_preset(preset_id)
        tabs = getattr(window, "tabs", None)

        layout_hint: Dict[str, Any] = {
            "inspector_visible": preset.recommended_inspector_visible,
            "binder_visible": preset.recommended_binder_visible,
            "compact_chrome": preset.compact_chrome,
        }

        if tabs is None or not callable(getattr(tabs, "count", None)):
            if window is not None:
                window.active_focus_preset = preset.id
                window._focus_preset_layout_hint = dict(layout_hint)
            if persist:
                save_focus_preset(preset.id, config_path=config_path)
            return {
                "preset_id": preset.id,
                "label": preset.label,
                "description": preset.description,
                "visible_tabs": [],
                "visible_labels": [],
                "visible_indices": [],
                "hidden_indices": [],
                "active_tab": "",
                "active_index": -1,
                "total_tabs": 0,
                "used_fallback_visibility": False,
                "layout_hint": layout_hint,
            }

        total_tabs = int(tabs.count())
        cached_orig = _get_cached_orig_tabs(tabs)
        reverse_i18n = _build_reverse_i18n_tab_map()

        allowed_norm = {name.strip().lower() for name in preset.visible_tabs}
        default_norm = preset.default_tab.strip().lower()

        tab_meta: List[Tuple[int, str, str, bool]] = []
        for idx in range(total_tabs):
            canonical_name, live_label = _resolve_tab_canonical_and_live(
                tabs, idx, cached_orig, reverse_i18n
            )
            if preset.show_all_tabs:
                should_show = True
            else:
                should_show = (
                    canonical_name.lower() in allowed_norm
                    or live_label.lower() in allowed_norm
                )
            tab_meta.append((idx, canonical_name, live_label, should_show))

        visible_indices = [idx for idx, _c, _l, show in tab_meta if show]
        hidden_indices = [idx for idx, _c, _l, show in tab_meta if not show]

        # Safety net: if a custom/minimal window matched zero tabs, keep all visible
        if total_tabs > 0 and not visible_indices:
            visible_indices = list(range(total_tabs))
            hidden_indices = []
            tab_meta = [(idx, c, l, True) for idx, c, l, _s in tab_meta]

        # Resolve preferred active tab index among visible tabs
        target_index = visible_indices[0] if visible_indices else -1
        for idx, canonical_name, live_label, show in tab_meta:
            if not show:
                continue
            if canonical_name.lower() == default_norm or live_label.lower() == default_norm:
                target_index = idx
                break

        used_fallback = False
        prev_switching = getattr(window, "_switching_workspace", False)
        if hasattr(window, "_switching_workspace"):
            window._switching_workspace = True
        try:
            # 1. Reveal all preset-visible tabs first so Qt never drifts currentIndex
            for idx in visible_indices:
                if _set_tab_visible_safe(tabs, idx, True):
                    used_fallback = True

            # 2. Activate preferred tab before hiding non-preset tabs
            if target_index >= 0 and callable(getattr(tabs, "setCurrentIndex", None)):
                try:
                    tabs.setCurrentIndex(target_index)
                except Exception as exc:
                    log_suppressed(_logger, f"tabs.setCurrentIndex({target_index}) failed", exc)

            # 3. Hide non-preset tabs cleanly
            for idx in hidden_indices:
                if _set_tab_visible_safe(tabs, idx, False):
                    used_fallback = True

            # 4. Sync workspace metadata & Activity Rail checked state gently without overriding tab visibility
            target_widget = (
                tabs.widget(target_index)
                if target_index >= 0 and callable(getattr(tabs, "widget", None))
                else None
            )
            ws_map = getattr(window, "_tab_to_workspace", None)
            if target_widget is not None and isinstance(ws_map, dict):
                ws_key = ws_map.get(id(target_widget))
                if ws_key:
                    window.current_workspace = ws_key
                    last_map = getattr(window, "_workspace_last_tab", None)
                    if isinstance(last_map, dict):
                        last_map[ws_key] = target_widget
                    act_btns = getattr(window, "activity_buttons", None)
                    if isinstance(act_btns, dict):
                        for k, btn in act_btns.items():
                            if hasattr(btn, "setChecked"):
                                btn.setChecked(k == ws_key)
        finally:
            if hasattr(window, "_switching_workspace"):
                window._switching_workspace = prev_switching

        # 5. Apply optional calm layout hints (keep right inspector calm/closed unless full studio)
        window.active_focus_preset = preset.id
        window._focus_preset_layout_hint = dict(layout_hint)
        if apply_layout_hints:
            if (
                preset.recommended_inspector_visible is False
                and getattr(window, "inspector_visible", False)
                and callable(getattr(window, "set_inspector_visible", None))
            ):
                try:
                    window.set_inspector_visible(False)
                except Exception as exc:
                    log_suppressed(_logger, "Failed applying calm inspector hint during preset switch", exc)

        # Sync active tab view & breadcrumb cleanly after switching guard exits
        target_widget = (
            tabs.widget(target_index)
            if target_index >= 0 and callable(getattr(tabs, "widget", None))
            else None
        )
        if target_widget is not None and callable(getattr(window, "_sync_view_on_tab_activated", None)):
            try:
                window._sync_view_on_tab_activated(target_widget)
            except Exception as exc:
                log_suppressed(_logger, "Failed syncing view after focus preset activation", exc)
        if callable(getattr(window, "_update_breadcrumb", None)):
            try:
                window._update_breadcrumb()
            except Exception as exc:
                log_suppressed(_logger, "Failed updating breadcrumb after focus preset activation", exc)

        if persist:
            save_focus_preset(preset.id, config_path=config_path)

        visible_canonical = [c for _i, c, _l, show in tab_meta if show]
        visible_labels = [l for _i, _c, l, show in tab_meta if show]
        active_canonical = ""
        if 0 <= target_index < len(tab_meta):
            active_canonical = tab_meta[target_index][1]

        return {
            "preset_id": preset.id,
            "label": preset.label,
            "description": preset.description,
            "visible_tabs": visible_canonical,
            "visible_labels": visible_labels,
            "visible_indices": visible_indices,
            "hidden_indices": hidden_indices,
            "active_tab": active_canonical,
            "active_index": target_index,
            "total_tabs": total_tabs,
            "used_fallback_visibility": used_fallback,
            "layout_hint": layout_hint,
        }


__all__ = [
    "DEFAULT_FOCUS_PRESET_ID",
    "MAX_FOCUS_PRESET_CONFIG_BYTES",
    "FocusPreset",
    "FOCUS_PRESET_LIST",
    "FOCUS_PRESETS",
    "FOCUS_PRESET_IDS",
    "FocusPresetManager",
    "get_default_focus_preset_config_path",
    "normalize_focus_preset_id",
    "save_focus_preset",
    "load_focus_preset",
    "save_welcome_hub_preference",
    "load_welcome_hub_preference",
    "is_tab_visible_safe",
]
