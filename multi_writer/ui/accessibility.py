"""
Multi-Writer — Qt Accessibility Metadata & Coverage Audit Engine
======================================================================
Module:       multi_writer.ui.accessibility
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (re, typing); multi_writer.core.logging_utils;
              multi_writer.ui.{qt_compat, headless_qt}

Purpose:
    Ensures screen-reader compatibility and keyboard navigation clarity across
    Multi-Writer's Qt widget hierarchy by:
      1. `apply_accessibility_metadata(root_widget)`: traverses interactive Qt
         widgets (`QPushButton`, `QToolButton`, `QCheckBox`, `QLineEdit`,
         `QComboBox`, `QTabWidget`, `QTextEdit`, `QPlainTextEdit`,
         `QTextBrowser`, `QTreeWidget`, `QTableWidget`, `QListWidget`,
         `QSpinBox`) and populates meaningful `accessibleName` and
         `accessibleDescription` derived from tooltip, placeholder text, label
         text, active tab titles, or humanized `objectName` without overwriting
         explicitly authored labels.
      2. `audit_widget_accessibility(root_widget)`: inspects a widget subtree
         and returns structured coverage telemetry (`total_widgets`,
         `named_widgets`, `described_widgets`, `fully_accessible_widgets`,
         `name_coverage_pct`, `description_coverage_pct`, `coverage_pct`,
         `missing_names`, `missing_descriptions`, `by_widget_type`).

Key Invariants & Design Notes:
    - Works identically under real PySide6/PyQt6 (`findChildren(QWidget)` and
      native `setAccessibleName`/`setAccessibleDescription`) AND headless CI
      stub widgets (attribute/container graph traversal + headless accessors).
    - Cycle-safe traversal (`seen` object-id set) guarantees termination on
      arbitrary parent/child widget graphs.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import QT_AVAILABLE, QWidget, _BaseHeadlessWidget, _HeadlessStubWidget
from .qt_compat import QtWidgets

_logger = get_logger("ui.accessibility")

# Canonical interactive widget class names tracked by accessibility pass & audit
TRACKED_WIDGET_CLASS_NAMES: Tuple[str, ...] = (
    "QPushButton",
    "QToolButton",
    "QCheckBox",
    "QLineEdit",
    "QComboBox",
    "QTabWidget",
    "QTextEdit",
    "QPlainTextEdit",
    "QTextBrowser",
    "QTreeWidget",
    "QTableWidget",
    "QListWidget",
    "QSpinBox",
)

_ROLE_LABELS: Dict[str, str] = {
    "QPushButton": "Button",
    "QToolButton": "Toolbar Button",
    "QCheckBox": "Checkbox",
    "QLineEdit": "Text Input",
    "QComboBox": "Dropdown Selector",
    "QTabWidget": "Tab Workspace",
    "QTextEdit": "Rich Text Editor",
    "QPlainTextEdit": "Plain Text Editor",
    "QTextBrowser": "Document Preview",
    "QTreeWidget": "Hierarchy Tree",
    "QTableWidget": "Data Table",
    "QListWidget": "Item List",
    "QSpinBox": "Numeric Input",
}

_PREFIX_STRIP_RE = re.compile(
    r"^(?:btn|cb|cmb|chk|edt|txt|lbl|tbl|tree|lst|tab|spn|act|dlg|mw)_+",
    re.IGNORECASE,
)
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WHITESPACE_RE = re.compile(r"\s+")

# Container attributes inspected during headless widget graph traversal
_CONTAINER_ATTRS: Tuple[str, ...] = (
    "_central",
    "_widget",
    "_widgets",
    "_tabs",
    "_docks",
    "_toolbars",
    "_rows",
)


def _clean_text(raw: Any, max_len: int = 120) -> str:
    """Normalize UI label text by removing Qt `&` mnemonics and collapsing whitespace."""
    if raw is None:
        return ""
    text = str(raw).replace("&&", "\x00AMP\x00").replace("&", "").replace("\x00AMP\x00", "&")
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def _humanize_object_name(obj_name: str) -> str:
    """Convert `btn_commit_locally` or `BranchSelectorCombo` into `'Commit Locally'` / `'Branch Selector Combo'`."""
    cleaned = _PREFIX_STRIP_RE.sub("", str(obj_name or "").strip())
    if not cleaned:
        return ""
    spaced = _CAMEL_SPLIT_RE.sub(" ", cleaned).replace("_", " ").replace("-", " ")
    spaced = _WHITESPACE_RE.sub(" ", spaced).strip()
    if not spaced:
        return ""
    words = [w if w.isupper() and len(w) <= 4 else w.capitalize() for w in spaced.split(" ")]
    return " ".join(words)


def _match_tracked_class(widget: Any) -> Optional[str]:
    """Return canonical tracked Qt widget class name if `widget` matches, else `None`."""
    if widget is None or isinstance(widget, _HeadlessStubWidget):
        return None
    if QT_AVAILABLE and QtWidgets is not None:
        for cls_name in TRACKED_WIDGET_CLASS_NAMES:
            qt_cls = getattr(QtWidgets, cls_name, None)
            if qt_cls is not None and isinstance(widget, qt_cls):
                return cls_name

    # Headless or subclass fallback by MRO class names
    for base in type(widget).__mro__:
        bname = base.__name__
        if bname in TRACKED_WIDGET_CLASS_NAMES:
            return bname
        stripped = bname.lstrip("_")
        if stripped in TRACKED_WIDGET_CLASS_NAMES:
            return stripped
        if stripped.startswith("Headless") and stripped[8:] in TRACKED_WIDGET_CLASS_NAMES:
            return stripped[8:]
    return None


def _is_walkable_widget(obj: Any) -> bool:
    if obj is None or isinstance(obj, (str, bytes, int, float, bool, list, dict, set, tuple)):
        return False
    if isinstance(obj, _HeadlessStubWidget):
        return False
    if QT_AVAILABLE and QtWidgets is not None and isinstance(obj, QtWidgets.QWidget):
        return True
    if _BaseHeadlessWidget is not None and isinstance(obj, _BaseHeadlessWidget):
        return True
    if _match_tracked_class(obj) is not None:
        return True
    # Duck-typed widget containers in tests/headless mode
    return hasattr(obj, "objectName") and (hasattr(obj, "styleSheet") or hasattr(obj, "setVisible"))


def _iter_widgets(root_widget: Any) -> List[Any]:
    """Traverse `root_widget` and all reachable child widgets safely without cycles."""
    if root_widget is None:
        return []

    visited: Set[int] = set()
    ordered: List[Any] = []
    queue: List[Any] = [root_widget]

    def _enqueue(candidate: Any) -> None:
        if candidate is None:
            return
        cid = id(candidate)
        if cid not in visited and _is_walkable_widget(candidate):
            visited.add(cid)
            queue.append(candidate)

    visited.add(id(root_widget))

    while queue:
        current = queue.pop(0)
        ordered.append(current)

        # 1. Real Qt native object hierarchy
        if QT_AVAILABLE and hasattr(current, "findChildren") and QtWidgets is not None:
            try:
                for child in current.findChildren(QtWidgets.QWidget):
                    _enqueue(child)
            except Exception as exc:
                log_suppressed(_logger, "findChildren(QWidget) failed during accessibility walk", exc)

        # 2. Direct Qt `children()` method when present
        children_fn = getattr(current, "children", None)
        if callable(children_fn):
            try:
                for child in children_fn():
                    _enqueue(child)
            except Exception as exc:
                log_suppressed(_logger, "children() failed during accessibility walk", exc)

        # 3. Headless container structures & widget instance attributes
        for attr in _CONTAINER_ATTRS:
            val = getattr(current, attr, None)
            if val is None:
                continue
            if isinstance(val, (list, tuple, set)):
                for item in val:
                    if isinstance(item, tuple) and item:
                        _enqueue(item[0])
                    else:
                        _enqueue(item)
            else:
                _enqueue(val)

        # Inspect instance __dict__ references (covers headless containers holding child widgets as attributes)
        inst_dict = getattr(current, "__dict__", None)
        if isinstance(inst_dict, dict):
            for key, val in inst_dict.items():
                if key in ("parent", "_parent", "window"):
                    continue
                if isinstance(val, dict):
                    for sub_val in val.values():
                        if isinstance(sub_val, (list, tuple)):
                            for elem in sub_val:
                                _enqueue(elem)
                        else:
                            _enqueue(sub_val)
                elif isinstance(val, (list, tuple)):
                    for elem in val:
                        if isinstance(elem, tuple) and elem:
                            _enqueue(elem[0])
                        else:
                            _enqueue(elem)
                else:
                    _enqueue(val)

    return ordered


def _safe_call_str(obj: Any, method_name: str) -> str:
    fn = getattr(obj, method_name, None)
    if callable(fn):
        try:
            return _clean_text(fn())
        except Exception as exc:
            log_suppressed(_logger, f"Failed invoking {method_name}() during accessibility inspection", exc)
    return ""


def get_accessible_name(widget: Any) -> str:
    """Read a widget's `accessibleName` cleanly across real Qt and headless stubs."""
    if widget is None:
        return ""
    if callable(getattr(type(widget), "accessibleName", None)):
        return _safe_call_str(widget, "accessibleName")
    inst_fn = getattr(widget, "accessibleName", None)
    if callable(inst_fn):
        return _safe_call_str(widget, "accessibleName")
    return _clean_text(getattr(widget, "_accessible_name", ""))


def get_accessible_description(widget: Any) -> str:
    """Read a widget's `accessibleDescription` cleanly across real Qt and headless stubs."""
    if widget is None:
        return ""
    if callable(getattr(type(widget), "accessibleDescription", None)):
        return _safe_call_str(widget, "accessibleDescription")
    inst_fn = getattr(widget, "accessibleDescription", None)
    if callable(inst_fn):
        return _safe_call_str(widget, "accessibleDescription")
    return _clean_text(getattr(widget, "_accessible_description", ""))


def set_accessible_metadata(widget: Any, name: Optional[str] = None, description: Optional[str] = None) -> None:
    """Assign `accessibleName` and/or `accessibleDescription` on real Qt or headless stub widgets."""
    if widget is None:
        return

    if name is not None:
        native_setter = getattr(type(widget), "setAccessibleName", None)
        if callable(native_setter):
            try:
                widget.setAccessibleName(name)
            except Exception as exc:
                log_suppressed(_logger, "setAccessibleName() failed on Qt widget", exc)
        else:
            widget._accessible_name = str(name)
            if not hasattr(type(widget), "accessibleName"):
                widget.accessibleName = lambda _w=widget: getattr(_w, "_accessible_name", "")
            if not hasattr(type(widget), "setAccessibleName"):
                widget.setAccessibleName = lambda v, _w=widget: setattr(_w, "_accessible_name", str(v))

    if description is not None:
        native_desc_setter = getattr(type(widget), "setAccessibleDescription", None)
        if callable(native_desc_setter):
            try:
                widget.setAccessibleDescription(description)
            except Exception as exc:
                log_suppressed(_logger, "setAccessibleDescription() failed on Qt widget", exc)
        else:
            widget._accessible_description = str(description)
            if not hasattr(type(widget), "accessibleDescription"):
                widget.accessibleDescription = lambda _w=widget: getattr(_w, "_accessible_description", "")
            if not hasattr(type(widget), "setAccessibleDescription"):
                widget.setAccessibleDescription = lambda v, _w=widget: setattr(
                    _w, "_accessible_description", str(v)
                )


def _extract_placeholder(widget: Any) -> str:
    txt = _safe_call_str(widget, "placeholderText")
    if txt:
        return txt
    return _clean_text(getattr(widget, "_placeholder", ""))


def _extract_tab_summary(widget: Any) -> Tuple[str, int]:
    """Return `(tab_label_summary, tab_count)` for a `QTabWidget`."""
    count_fn = getattr(widget, "count", None)
    tab_text_fn = getattr(widget, "tabText", None)
    if not callable(count_fn):
        return ("", 0)
    try:
        total = int(count_fn())
    except Exception as exc:
        log_suppressed(_logger, "Failed reading QTabWidget.count()", exc)
        return ("", 0)
    labels: List[str] = []
    if callable(tab_text_fn):
        for idx in range(min(total, 5)):
            try:
                lbl = _clean_text(tab_text_fn(idx), max_len=40)
                if lbl:
                    labels.append(lbl)
            except Exception as exc:
                log_suppressed(_logger, f"Failed reading QTabWidget.tabText({idx})", exc)
    return (", ".join(labels), total)


def _derive_accessible_pair(widget: Any, class_name: str) -> Tuple[str, str]:
    """Compute meaningful `(accessibleName, accessibleDescription)` from widget state."""
    role = _ROLE_LABELS.get(class_name, class_name)
    tooltip = _safe_call_str(widget, "toolTip")
    placeholder = _extract_placeholder(widget)
    text = _safe_call_str(widget, "text")
    obj_human = _humanize_object_name(_safe_call_str(widget, "objectName"))
    whats_this = _safe_call_str(widget, "whatsThis")
    status_tip = _safe_call_str(widget, "statusTip")

    # Derive accessibleName
    name = ""
    if class_name in ("QPushButton", "QToolButton", "QCheckBox"):
        name = text or tooltip or obj_human or role
    elif class_name in ("QLineEdit", "QPlainTextEdit", "QTextEdit", "QTextBrowser"):
        name = placeholder or tooltip or obj_human or role
    elif class_name == "QComboBox":
        current_txt = _safe_call_str(widget, "currentText")
        name = tooltip or obj_human or (f"{role}: {current_txt}" if current_txt else role)
    elif class_name == "QTabWidget":
        tab_summary, _tab_count = _extract_tab_summary(widget)
        name = tooltip or obj_human or (f"Tabs ({tab_summary})" if tab_summary else role)
    elif class_name in ("QTreeWidget", "QTableWidget", "QListWidget"):
        name = tooltip or obj_human or role
    elif class_name == "QSpinBox":
        name = tooltip or obj_human or role
    else:
        name = text or placeholder or tooltip or obj_human or role

    # Derive accessibleDescription
    if tooltip and tooltip.lower() != name.lower():
        description = tooltip
    elif whats_this:
        description = whats_this
    elif status_tip:
        description = status_tip
    elif placeholder and placeholder.lower() != name.lower():
        description = f"{role}: {placeholder}"
    elif class_name == "QTabWidget":
        tab_summary, tab_count = _extract_tab_summary(widget)
        if tab_summary:
            description = f"{role} with {tab_count} tab(s): {tab_summary}"
        else:
            description = f"{role} with {tab_count} tab(s)"
    else:
        description = f"{role}: {name}" if name.lower() != role.lower() else f"Interactive {role}"

    return name, description


def apply_accessibility_metadata(root_widget: Any) -> Dict[str, Any]:
    """Walk `root_widget` and ensure all tracked interactive controls have accessible names & descriptions."""
    widgets = _iter_widgets(root_widget)
    visited_tracked = 0
    updated_count = 0
    already_labeled = 0

    for widget in widgets:
        cls_name = _match_tracked_class(widget)
        if cls_name is None:
            continue
        visited_tracked += 1
        existing_name = get_accessible_name(widget)
        existing_desc = get_accessible_description(widget)

        if existing_name and existing_desc:
            already_labeled += 1
            continue

        derived_name, derived_desc = _derive_accessible_pair(widget, cls_name)
        new_name = existing_name or derived_name
        new_desc = existing_desc or derived_desc
        set_accessible_metadata(widget, name=new_name, description=new_desc)
        updated_count += 1

    coverage = 100.0 if visited_tracked == 0 else round(
        ((already_labeled + updated_count) / visited_tracked) * 100.0, 2
    )
    return {
        "visited": visited_tracked,
        "updated": updated_count,
        "already_labeled": already_labeled,
        "coverage_pct": coverage,
    }


def audit_widget_accessibility(root_widget: Any) -> Dict[str, Any]:
    """Audit accessibility name & description coverage across all tracked widgets under `root_widget`."""
    widgets = _iter_widgets(root_widget)
    total = 0
    named = 0
    described = 0
    fully_accessible = 0
    missing_names: List[Dict[str, str]] = []
    missing_descriptions: List[Dict[str, str]] = []
    by_type: Dict[str, Dict[str, int]] = {}

    for widget in widgets:
        cls_name = _match_tracked_class(widget)
        if cls_name is None:
            continue
        total += 1
        obj_name = _safe_call_str(widget, "objectName") or "<unnamed>"
        acc_name = get_accessible_name(widget)
        acc_desc = get_accessible_description(widget)

        type_bucket = by_type.setdefault(
            cls_name,
            {"total": 0, "named": 0, "described": 0, "fully_accessible": 0},
        )
        type_bucket["total"] += 1

        has_name = bool(acc_name)
        has_desc = bool(acc_desc)
        if has_name:
            named += 1
            type_bucket["named"] += 1
        else:
            missing_names.append({"widget_type": cls_name, "object_name": obj_name})

        if has_desc:
            described += 1
            type_bucket["described"] += 1
        else:
            missing_descriptions.append({"widget_type": cls_name, "object_name": obj_name})

        if has_name and has_desc:
            fully_accessible += 1
            type_bucket["fully_accessible"] += 1

    def _pct(num: int, den: int) -> float:
        return 100.0 if den == 0 else round((num / den) * 100.0, 2)

    return {
        "total_widgets": total,
        "named_widgets": named,
        "described_widgets": described,
        "fully_accessible_widgets": fully_accessible,
        "name_coverage_pct": _pct(named, total),
        "description_coverage_pct": _pct(described, total),
        "coverage_pct": _pct(fully_accessible, total),
        "missing_names": missing_names,
        "missing_descriptions": missing_descriptions,
        "by_widget_type": by_type,
    }


__all__ = [
    "TRACKED_WIDGET_CLASS_NAMES",
    "get_accessible_name",
    "get_accessible_description",
    "set_accessible_metadata",
    "apply_accessibility_metadata",
    "audit_widget_accessibility",
]
