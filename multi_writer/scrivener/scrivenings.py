"""
Multi-Writer — Scrivenings Composite Multi-Scene Editing Engine & View
======================================================================
Module:       multi_writer.scrivener.scrivenings
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat

Purpose:
    Combines multiple child scenes from a Binder folder into a single
    continuous editable document (ScriveningsEngine + ScriveningsEditor)
    delimited by resilient HTML comment markers, then decomposes user edits
    atomically back into individual scene files on disk.

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and headless
      dummy-widget shims for automated testing.
    - Zero-loss decomposition: scene titles escape `"`, `<!--`, and `-->` so
      comment markers never break; deleted end markers rescue text up to the
      next start marker; preamble, inter-scene, and trailing prose outside
      markers is preserved in `unattributed`; duplicate IDs append instead of
      overwriting; saving with 0 matched markers leaves disk files untouched.
"""

import html
import re
from typing import List, Tuple, Dict, Any, Optional

from ..ui.theme import get_theme_tokens, normalize_theme_mode
from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None and QtGui is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QTextBrowser = QtWidgets.QTextBrowser
    QSplitter = QtWidgets.QSplitter
    QComboBox = QtWidgets.QComboBox
    Qt = QtCore.Qt
    QFont = QtGui.QFont
else:

    class _DummySignal:
        def __init__(self):
            self._cbs = []

        def connect(self, cb):
            self._cbs.append(cb)

        def emit(self, *a, **k):
            for cb in list(self._cbs):
                cb(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._blocked = False
            self._visible = True
            self.clicked = _DummySignal()
            self.textChanged = _DummySignal()

        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def addWidget(self, *a, **k): pass
        def addLayout(self, *a, **k): pass
        def addStretch(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setWordWrap(self, *a): pass
        def setToolTip(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def setFont(self, *a): pass
        def setVisible(self, v): self._visible = bool(v)
        def isVisible(self): return self._visible
        def isHidden(self): return not self._visible
        def blockSignals(self, b): self._blocked = bool(b)
        def setText(self, txt): self._text = str(txt)
        def text(self): return self._text
        def setPlainText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.textChanged.emit()
        def toPlainText(self): return self._text

    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QPlainTextEdit(_DummyWidget): pass

    class _DummyScrollBar:
        def __init__(self):
            self._val = 0
        def value(self): return self._val
        def setValue(self, v): self._val = int(v)

    class QTextBrowser(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._html = ""
            self._vbar = _DummyScrollBar()
        def setOpenExternalLinks(self, *a): pass
        def setHtml(self, h): self._html = str(h)
        def toHtml(self): return self._html
        def verticalScrollBar(self): return self._vbar

    class QSplitter(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._sizes = [550, 550]
        def setSizes(self, s): self._sizes = list(s)

    class QComboBox(_DummyWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items = []
            self._idx = 0
            self.currentTextChanged = _DummySignal()
        def addItems(self, items): self._items.extend(list(items))
        def currentText(self):
            return self._items[self._idx] if 0 <= self._idx < len(self._items) else ""

    class Qt:
        class Orientation:
            Horizontal = 1
            Vertical = 2

    class QFont:
        def __init__(self, *a, **k): pass


class ScriveningsEngine:
    """
    Safely composes and decomposes multiple documents into a single editing session.
    Features resilient marker extraction, title escaping, and zero-loss inter-scene fragment rescue.
    """

    # HTML comment delimiters remain readable in Markdown while binding scenes by immutable UUID rather than title
    START_MARKER_PAT = r'<!--\s*MW_SCENE_START\s+id="([^"]+)"(?:\s+title="([^"]*)")?\s*-->'
    END_MARKER_PAT = r'<!--\s*MW_SCENE_END\s+id="([^"]+)"\s*-->'

    @classmethod
    def compose(cls, items: List[Tuple[str, str, str]]) -> str:
        """
        Combines multiple items into a single composite text buffer.
        items: List of (item_id, title, content_text)
        Escapes quotes and HTML comment delimiters ('-->', '<!--') in titles so markers never break.
        """
        sections = []
        for item_id, title, text in items:
            # Escape quotes and comment tokens so arbitrary scene titles can never prematurely terminate start markers
            clean_title = (
                (title or "Untitled")
                .replace('"', '&quot;')
                .replace('-->', '--&gt;')
                .replace('<!--', '&lt;!--')
            )
            start_tag = f'<!-- MW_SCENE_START id="{item_id}" title="{clean_title}" -->'
            end_tag = f'<!-- MW_SCENE_END id="{item_id}" -->'
            body = text.strip() if text else ""
            sections.append(f"{start_tag}\n\n{body}\n\n{end_tag}")
        return "\n\n\n".join(sections)

    @classmethod
    def decompose(cls, composite_text: str) -> Dict[str, Any]:
        """
        Extracts updated scene texts from a composite document.
        Guarantees zero text loss:
          - If matching markers exist, extracts clean scene contents.
          - If end markers were inadvertently deleted, scopes content up to next section start.
          - Any prose before the first start marker, BETWEEN an end marker and the next start
            marker, or after the final end marker is preserved in 'unattributed'.
        """
        results: Dict[str, str] = {}
        unattributed: List[str] = []

        starts = list(re.finditer(cls.START_MARKER_PAT, composite_text))
        if not starts:
            # No recognizable scene markers: refuse to attribute prose to any scene, returning everything safely
            clean_full = composite_text.strip()
            return {
                "scenes": {},
                "unattributed": [clean_full] if clean_full else [],
                "success": False
            }

        # 1. Preserve any preamble before first start marker
        preamble = composite_text[:starts[0].start()].strip()
        if preamble:
            unattributed.append(preamble)

        for i, m_start in enumerate(starts):
            item_id = m_start.group(1)
            content_start_idx = m_start.end()
            next_start_idx = starts[i + 1].start() if (i + 1 < len(starts)) else len(composite_text)

            # Search for matching end marker strictly before the next scene's start marker
            scene_region = composite_text[content_start_idx:next_start_idx]
            end_pat = rf'<!--\s*MW_SCENE_END\s+id="{re.escape(item_id)}"\s*-->'
            m_end = re.search(end_pat, scene_region)

            if m_end:
                scene_content = scene_region[:m_end.start()].strip()
                # Preserve ANY inter-scene prose (or postscript after final scene) following the end marker
                trailing = scene_region[m_end.end():].strip()
                if trailing:
                    unattributed.append(trailing)
            else:
                # End marker was deleted: rescue everything up to next scene start (or EOF)
                scene_content = scene_region.strip()

            if item_id in results and results[item_id]:
                # Duplicate scene ID in composite buffer: append rather than silently overwriting
                if scene_content:
                    results[item_id] = f"{results[item_id]}\n\n{scene_content}"
            else:
                results[item_id] = scene_content

        return {
            "scenes": results,
            "unattributed": unattributed,
            "success": True
        }

    @classmethod
    def merge_unattributed_into_scenes(cls, composite_text: str) -> Dict[str, Any]:
        """
        Decomposes a composite document while rescuing any prose outside scene markers
        into the nearest valid scene so zero author prose is ever silently discarded:
          - Preamble before the first start marker is prepended to the first scene.
          - Inter-scene prose after a scene's end marker (or trailing prose after the
            final end marker) is appended to that preceding scene.
        Returns {'scenes', 'unattributed', 'rescued_scene_ids', 'success'}.
        """
        starts = list(re.finditer(cls.START_MARKER_PAT, composite_text))
        if not starts:
            clean_full = composite_text.strip()
            return {
                "scenes": {},
                "unattributed": [clean_full] if clean_full else [],
                "rescued_scene_ids": [],
                "success": False,
            }

        results: Dict[str, str] = {}
        raw_unattributed: List[str] = []
        rescued_scene_ids: List[str] = []

        preamble = composite_text[:starts[0].start()].strip()
        if preamble:
            raw_unattributed.append(preamble)

        for i, m_start in enumerate(starts):
            item_id = m_start.group(1)
            content_start_idx = m_start.end()
            next_start_idx = starts[i + 1].start() if (i + 1 < len(starts)) else len(composite_text)

            scene_region = composite_text[content_start_idx:next_start_idx]
            end_pat = rf'<!--\s*MW_SCENE_END\s+id="{re.escape(item_id)}"\s*-->'
            m_end = re.search(end_pat, scene_region)

            trailing = ""
            if m_end:
                scene_content = scene_region[:m_end.start()].strip()
                trailing = scene_region[m_end.end():].strip()
                if trailing:
                    raw_unattributed.append(trailing)
            else:
                scene_content = scene_region.strip()

            if i == 0 and preamble:
                scene_content = f"{preamble}\n\n{scene_content}".strip() if scene_content else preamble
                if item_id not in rescued_scene_ids:
                    rescued_scene_ids.append(item_id)

            if trailing:
                scene_content = f"{scene_content}\n\n{trailing}".strip() if scene_content else trailing
                if item_id not in rescued_scene_ids:
                    rescued_scene_ids.append(item_id)

            if item_id in results and results[item_id]:
                if scene_content:
                    results[item_id] = f"{results[item_id]}\n\n{scene_content}"
            else:
                results[item_id] = scene_content

        return {
            "scenes": results,
            "unattributed": raw_unattributed,
            "rescued_scene_ids": rescued_scene_ids,
            "success": True,
        }


class ScriveningsEditor(QWidget):
    """
    Composite multi-scene manuscript editor backed by ScriveningsEngine.
    Loads all non-unused text scenes under a Binder folder (defaulting to the root
    Manuscript folder) into one continuous editor and decomposes edits back to disk.
    """

    content_modified = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project: Optional[Any] = None
        self.current_folder_id: Optional[str] = None
        self.loaded_item_ids: List[str] = []
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"
        self._is_loading: bool = False
        self._is_dirty: bool = False
        self._baseline_scenes: Dict[str, str] = {}
        self.last_unattributed_text: List[str] = []
        self._last_preview_html: str = ""
        self.references_dict: Dict[str, str] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Toolbar
        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.lbl_header = QLabel("<b>Scrivenings Composite View</b>")
        self.lbl_count = QLabel("0 scenes")
        tb.addWidget(self.lbl_header)
        tb.addWidget(self.lbl_count)
        tb.addStretch()

        self.cb_view = QComboBox()
        self.cb_view.addItems(["Split View", "Editor Only", "Preview Only"])
        self.cb_view.setToolTip("Toggle side-by-side Scrivenings editor and synchronized document viewer")
        self.cb_view.currentTextChanged.connect(self._on_view_mode_changed)
        tb.addWidget(self.cb_view)

        self.btn_reload = QPushButton("Reload")
        self.btn_reload.setToolTip("Reload scenes from the active folder")
        self.btn_reload.clicked.connect(self.reload)
        tb.addWidget(self.btn_reload)

        self.btn_save = QPushButton("Save All Scenes")
        self.btn_save.setToolTip("Decompose and save edits back to each Binder scene")
        self.btn_save.clicked.connect(self.save_changes)
        tb.addWidget(self.btn_save)
        layout.addLayout(tb)

        self.lbl_hint = QLabel(
            "Edit multiple scenes in one continuous flow. Keep <!-- MW_SCENE_START ... --> markers intact when saving."
        )
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        # Synchronized Split View: Composite Editor | Live Document Viewer
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.editor = QPlainTextEdit()
        self.editor.setFont(QFont("Consolas", 11))
        self.editor.setPlaceholderText("Select a folder in the Binder or open a project to edit scenes together...")
        self.editor.textChanged.connect(self._on_text_changed)
        self.splitter.addWidget(self.editor)

        self.preview_view = QTextBrowser()
        self.preview_view.setOpenExternalLinks(False)
        self.splitter.addWidget(self.preview_view)
        self.splitter.setSizes([560, 440])
        layout.addWidget(self.splitter)

        self.lbl_status = QLabel("No folder loaded.")
        layout.addWidget(self.lbl_status)

        self.apply_theme(self._is_dark_theme)

    @staticmethod
    def _resolve_default_folder_id(project: Any) -> Optional[str]:
        if project is None or not hasattr(project, "items"):
            return None
        # Prioritize canonical manuscript folder names (skipping Trash) before falling back to any non-trash folder
        preferred_names = {"manuscript", "paper draft", "draft", "chapters"}
        root_ids = getattr(project, "root_item_ids", None) or list(project.items.keys())
        for rid in root_ids:
            it = project.items.get(rid)
            if it and it.type == "folder":
                if hasattr(project, "is_in_trash") and project.is_in_trash(rid):
                    continue
                if (it.title or "").strip().lower() in preferred_names:
                    return rid
        for rid in root_ids:
            it = project.items.get(rid)
            if it and it.type == "folder":
                if hasattr(project, "is_in_trash") and project.is_in_trash(rid):
                    continue
                return rid
        for iid, it in project.items.items():
            if it.type == "folder":
                if hasattr(project, "is_in_trash") and project.is_in_trash(iid):
                    continue
                return iid
        return None

    def set_project(self, project: Any, folder_id: Optional[str] = None) -> int:
        """Attaches a project and loads the requested (or default Manuscript) folder."""
        return self.load_folder(project, folder_id=folder_id)

    def load_folder(self, project: Any, folder_id: Optional[str] = None) -> int:
        """Loads all non-unused text scenes under `folder_id` (or root Manuscript folder)."""
        self.project = project
        if project is None:
            self.current_folder_id = None
            self.loaded_item_ids = []
            self._baseline_scenes = {}
            self.last_unattributed_text = []
            self._set_editor_text_silently("")
            self._is_dirty = False
            self.lbl_header.setText("<b>Scrivenings Composite View</b>")
            self.lbl_count.setText("0 scenes")
            self.lbl_status.setText("No project loaded.")
            return 0

        target_folder = (
            folder_id
            if (folder_id and folder_id in project.items)
            else self._resolve_default_folder_id(project)
        )
        self.current_folder_id = target_folder

        if target_folder and target_folder in project.items:
            raw_ids = project.get_all_descendant_ids(target_folder)
            folder_title = project.items[target_folder].title or "Folder"
        else:
            raw_ids = list(project.items.keys())
            folder_title = getattr(project, "title", "Manuscript") or "Manuscript"

        scene_ids: List[str] = []
        # Include only active (non-unused, non-trashed) text documents in canonical Binder descendant order
        for iid in raw_ids:
            it = project.items.get(iid)
            if not it or it.type != "text":
                continue
            if getattr(it, "is_unused", False):
                continue
            if hasattr(project, "is_in_trash") and project.is_in_trash(iid):
                continue
            scene_ids.append(iid)

        self.loaded_item_ids = scene_ids
        composite = project.get_scrivenings_composite(scene_ids) if scene_ids else ""
        self._set_editor_text_silently(composite)
        self._snapshot_baseline(composite)
        self.last_unattributed_text = []
        self._is_dirty = False

        safe_title = html.escape(folder_title)
        self.lbl_header.setText(f"<b>Scrivenings: {safe_title}</b>")
        self.lbl_count.setText(f"({len(scene_ids)} scene{'s' if len(scene_ids) != 1 else ''})")
        if scene_ids:
            self.lbl_status.setText(f"Loaded {len(scene_ids)} scene(s) from '{folder_title}'.")
        else:
            self.lbl_status.setText(
                f"No text scenes in '{folder_title}' yet. Add documents in the Binder to edit them together."
            )
        return len(scene_ids)

    def reload(self) -> int:
        if self.project is None:
            return 0
        return self.load_folder(self.project, folder_id=self.current_folder_id)

    def _set_editor_text_silently(self, text: str) -> None:
        # Guard both _is_loading and blockSignals so programmatic folder loads never trip _is_dirty or autosave
        self._is_loading = True
        try:
            self.editor.blockSignals(True)
            self.editor.setPlainText(text)
            self.editor.blockSignals(False)
        finally:
            self._is_loading = False
        self._update_preview()

    def set_references(self, refs: Dict[str, str]) -> None:
        self.references_dict = dict(refs or {})
        self._update_preview()

    def _on_view_mode_changed(self, mode_str: str) -> None:
        low = str(mode_str or "").lower()
        if "split" in low:
            self.editor.setVisible(True)
            self.preview_view.setVisible(True)
            self.splitter.setSizes([560, 440])
        elif "editor" in low:
            self.editor.setVisible(True)
            self.preview_view.setVisible(False)
        elif "preview" in low:
            self.editor.setVisible(False)
            self.preview_view.setVisible(True)
            self._update_preview()

    def _composite_to_preview_markdown(self, composite_text: str) -> str:
        """Convert composite scene markers into clean reader dividers for live preview."""
        if not composite_text or not composite_text.strip():
            return ""
        parsed = ScriveningsEngine.decompose(composite_text)
        if not parsed.get("success") or not parsed.get("scenes"):
            return composite_text
        if parsed.get("unattributed"):
            parsed = ScriveningsEngine.merge_unattributed_into_scenes(composite_text)
        # Preserve exact scene order in the composite buffer
        blocks: List[str] = []
        starts = list(re.finditer(ScriveningsEngine.START_MARKER_PAT, composite_text))
        seen = set()
        for m in starts:
            iid = m.group(1)
            if iid in seen:
                continue
            seen.add(iid)
            body = parsed["scenes"].get(iid, "").strip()
            if body:
                blocks.append(body)
        return "\n\n---\n\n".join(blocks)

    def _update_preview(self) -> None:
        """Render the current Scrivenings composite buffer in the synchronized side viewer."""
        if not hasattr(self, "preview_view") or self.preview_view is None:
            return
        from ..editors.live_preview import PreviewRenderer

        preview_md = self._composite_to_preview_markdown(self.editor.toPlainText())
        theme_mode = getattr(self, "_theme_mode", "dark" if self._is_dark_theme else "light")
        rendered = PreviewRenderer.render(
            preview_md or "*No scenes loaded yet.*",
            title="Scrivenings Preview",
            references=self.references_dict,
            dark_mode=self._is_dark_theme,
            theme_mode=theme_mode,
        )
        self._last_preview_html = rendered
        vbar = self.preview_view.verticalScrollBar() if hasattr(self.preview_view, "verticalScrollBar") else None
        old_scroll = vbar.value() if vbar is not None else 0
        self.preview_view.setHtml(rendered)
        if vbar is not None:
            vbar.setValue(old_scroll)

    def _decompose_effective_scenes(self, composite_text: Optional[str] = None) -> Dict[str, Any]:
        """
        Decomposes the composite buffer consistently across get_scene_content(),
        get_modified_scene_ids(), _snapshot_baseline(), and mark_clean(), merging
        any unattributed prose into the first/nearest valid scene whenever present
        so debounced sync writes never drop prose typed outside scene markers.
        """
        src = self.editor.toPlainText() if composite_text is None else composite_text
        parsed = ScriveningsEngine.decompose(src)
        if not parsed.get("success"):
            return parsed
        if parsed.get("unattributed"):
            return ScriveningsEngine.merge_unattributed_into_scenes(src)
        return parsed

    def get_scene_content(self, item_id: str) -> Optional[str]:
        """Extract the live text of a single scene by Binder UUID (including any rescued unattributed prose)."""
        if not item_id:
            return None
        parsed = self._decompose_effective_scenes()
        if not parsed.get("success"):
            return None
        scenes = parsed.get("scenes") or {}
        return scenes.get(item_id)

    def update_scene_content(self, item_id: str, new_text: str) -> bool:
        """
        Silently update a single scene inside the loaded Scrivenings composite buffer
        (without tripping `_is_dirty` or emitting `content_modified`) and refresh the viewer.
        Returns True if the scene was present and updated in-place.
        """
        if not item_id:
            return False
        composite = self.editor.toPlainText()
        start_re = re.compile(
            rf'(<!--\s*MW_SCENE_START\s+id="{re.escape(item_id)}"(?:\s+title="[^"]*")?\s*-->)'
        )
        end_re = re.compile(rf'(<!--\s*MW_SCENE_END\s+id="{re.escape(item_id)}"\s*-->)')
        m_start = start_re.search(composite)
        if not m_start:
            return False
        m_end = end_re.search(composite, m_start.end())
        if not m_end:
            return False

        clean_body = (new_text or "").strip()
        replacement = f"{m_start.group(1)}\n\n{clean_body}\n\n{m_end.group(1)}"
        updated_composite = composite[: m_start.start()] + replacement + composite[m_end.end() :]
        if updated_composite != composite:
            self._set_editor_text_silently(updated_composite)
        else:
            self._update_preview()
        self._baseline_scenes[item_id] = clean_body
        return True

    def _snapshot_baseline(self, composite_text: Optional[str] = None) -> None:
        """Records the per-scene baseline text so only genuinely edited scenes are flagged dirty."""
        parsed = self._decompose_effective_scenes(composite_text)
        if parsed.get("success"):
            self._baseline_scenes = {
                iid: (txt or "").strip() for iid, txt in (parsed.get("scenes") or {}).items()
            }
        else:
            self._baseline_scenes = {}

    def get_modified_scene_ids(self) -> List[str]:
        """
        Returns the ordered list of scene IDs whose current buffer text differs from
        their loaded/last-saved baseline (including scenes receiving rescued unattributed
        prose outside markers), so callers never clobber untouched scenes (such as LaTeX
        chapters) and never skip saving unattributed prose.
        """
        parsed = self._decompose_effective_scenes()
        if not parsed.get("success"):
            return []
        scenes = parsed.get("scenes") or {}
        modified: List[str] = []
        for iid, current_txt in scenes.items():
            baseline_txt = self._baseline_scenes.get(iid)
            if baseline_txt is None or (current_txt or "").strip() != baseline_txt.strip():
                modified.append(iid)
        return modified

    def mark_clean(self, scene_ids: Optional[List[str]] = None) -> None:
        """
        Updates the loaded baseline to match the current composite buffer (for all scenes
        when `scene_ids` is None, or only the specified `scene_ids`) and refreshes `_is_dirty`.
        """
        if scene_ids is None:
            self._snapshot_baseline()
            self._is_dirty = False
            return
        parsed = self._decompose_effective_scenes()
        scenes = parsed.get("scenes") or {} if parsed.get("success") else {}
        for iid in scene_ids:
            if iid in scenes:
                self._baseline_scenes[iid] = (scenes[iid] or "").strip()
        self._is_dirty = bool(self.get_modified_scene_ids())

    def get_text(self) -> str:
        return self.editor.toPlainText()

    def set_text(self, text: str) -> None:
        self.editor.setPlainText(str(text))

    def _on_text_changed(self) -> None:
        if self._is_loading:
            return
        self._is_dirty = True
        self.lbl_status.setText("Unsaved Scrivenings changes — click 'Save All Scenes' or press Ctrl+S.")
        self._update_preview()
        self.content_modified.emit()

    def save_changes(self) -> Dict[str, Any]:
        """
        Decomposes the composite buffer and saves ONLY modified scenes back to disk.
        Any prose typed outside scene markers (`unattributed`) is rescued into the
        first/nearest valid scene (and recorded in `last_unattributed_text`) rather
        than ever being silently discarded.
        """
        if not self.project:
            return {"updated_count": 0, "modified_scene_ids": [], "unattributed": [], "success": False}

        composite = self.editor.toPlainText()
        if not composite.strip() and not self.loaded_item_ids:
            self.mark_clean()
            return {"updated_count": 0, "modified_scene_ids": [], "unattributed": [], "success": True}

        decomp = ScriveningsEngine.decompose(composite)
        if not decomp.get("success"):
            unattributed = list(decomp.get("unattributed") or [])
            self.last_unattributed_text = list(unattributed)
            self.lbl_status.setText(
                "No scene markers matched — no files overwritten (text preserved in last_unattributed_text)."
            )
            return {
                "updated_count": 0,
                "modified_scene_ids": [],
                "unattributed": unattributed,
                "rescued_scene_ids": [],
                "success": False,
            }

        raw_unattributed = list(decomp.get("unattributed") or [])
        self.last_unattributed_text = list(raw_unattributed)
        rescued_ids: List[str] = []

        if raw_unattributed:
            merged = ScriveningsEngine.merge_unattributed_into_scenes(composite)
            scenes_to_check = merged.get("scenes") or {}
            rescued_ids = list(merged.get("rescued_scene_ids") or [])
        else:
            scenes_to_check = decomp.get("scenes") or {}

        # Save ONLY scenes whose content actually changed vs baseline (or rescued unattributed prose)
        saved_ids: List[str] = []
        for iid, content in scenes_to_check.items():
            if iid not in self.project.items:
                continue
            baseline_txt = self._baseline_scenes.get(iid)
            if baseline_txt is None or (content or "").strip() != baseline_txt.strip():
                self.project.save_text(iid, content)
                saved_ids.append(iid)

        updated = len(saved_ids)

        # If unattributed prose was rescued into valid scenes, rebuild the composite buffer cleanly
        # so the rescued prose lives inside scene markers and survives reload/tab switches.
        if raw_unattributed and rescued_ids:
            items_data: List[Tuple[str, str, str]] = []
            for iid, content in scenes_to_check.items():
                it = self.project.items.get(iid)
                title = it.title if it is not None else iid
                items_data.append((iid, title, content))
            if items_data:
                recomposed = ScriveningsEngine.compose(items_data)
                self._set_editor_text_silently(recomposed)

        if updated > 0:
            self.project.mark_dirty()
            self.project.save()

        self.mark_clean()

        if raw_unattributed:
            self.lbl_status.setText(
                f"Saved {updated} scene(s) and rescued {len(raw_unattributed)} inter-scene fragment(s) into nearest scene(s)."
            )
        elif updated > 0:
            self.lbl_status.setText(f"✓ Saved edits across {updated} modified scene(s).")
        else:
            self.lbl_status.setText("No scene changes detected — all scenes already up to date.")

        return {
            "updated_count": updated,
            "modified_scene_ids": saved_ids,
            "unattributed": raw_unattributed,
            "rescued_scene_ids": rescued_ids,
            "success": True,
        }

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Sepia editorial styling to Scrivenings and its live viewer."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)
        self.lbl_header.setStyleSheet(f"color: {t['text']}; font-size: 13px;")
        self.lbl_count.setStyleSheet(f"color: {t['text_muted']}; font-size: 12px;")
        self.lbl_hint.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self.lbl_status.setStyleSheet(f"color: {t['text_muted']}; font-size: 11px;")
        self.btn_save.setStyleSheet(
            f"background-color: {t['accent']}; color: #ffffff; font-weight: 600; "
            f"border: none; padding: 4px 12px; border-radius: 5px;"
        )
        canvas_bg = "#faf4e6" if self._theme_mode == "sepia" else ("#0f172a" if self._is_dark_theme else "#ffffff")
        self.editor.setStyleSheet(
            f"QPlainTextEdit {{ background-color: {canvas_bg}; color: {t['text']}; "
            f"border: 1px solid {t['divider']}; border-radius: 6px; padding: 18px 24px; "
            f"selection-background-color: {t['selection_bg']}; selection-color: {t['selection_text']}; }}"
        )
        if hasattr(self, "preview_view") and self.preview_view is not None:
            self.preview_view.setStyleSheet(
                f"QTextBrowser {{ background-color: {canvas_bg}; color: {t['text']}; "
                f"border: 1px solid {t['divider']}; border-radius: 6px; }}"
            )
        self._update_preview()
