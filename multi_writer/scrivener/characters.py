"""
Multi-Writer — Character & World-Building Dossier Studio
======================================================================
Module:       multi_writer.scrivener.characters
Layer:        Scrivener
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: optional PySide6 (or PyQt6) via multi_writer.ui.qt_compat;
              multi_writer.core.project

Purpose:
    Provides the Character & Location Dossier Studio tab for editing structured
    character sheets, narrative roles, goals, internal flaws, biographies, and
    relationships backed directly by Markdown Binder items (`character` and
    `location` types).

Key Invariants & Design Notes:
    - PySide6-first via qt_compat with zero direct PyQt6 imports and headless
      dummy-widget shims for automated testing.
    - Parses Markdown dossiers flexibly across Novel templates, yWriter
      imports, and native sheets; autosaves or prompts before switching
      entities and resets role widgets cleanly so character roles never leak
      onto Location sheets.
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      `get_theme_tokens()`.
"""

import re
from typing import Optional, Dict, Any, List
from ..ui.theme import get_theme_tokens, normalize_theme_mode
from ..ui.qt_compat import (
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    QtWidgets,
    QtCore,
    Signal,
    pyqtSignal,
)

if QT_AVAILABLE and QtWidgets is not None and QtCore is not None:
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QFormLayout = QtWidgets.QFormLayout
    QLineEdit = QtWidgets.QLineEdit
    QTextEdit = QtWidgets.QTextEdit
    QComboBox = QtWidgets.QComboBox
    QPushButton = QtWidgets.QPushButton
    QSplitter = QtWidgets.QSplitter
    QLabel = QtWidgets.QLabel
    QMessageBox = QtWidgets.QMessageBox
    Qt = QtCore.Qt
else:

    class _DummySignal:
        def __init__(self): self._cbs = []
        def connect(self, cb): self._cbs.append(cb)
        def emit(self, *a, **k):
            for cb in list(self._cbs): cb(*a, **k)

    def pyqtSignal(*args, **kwargs):
        return _DummySignal()

    class _DummyWidget:
        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._stylesheet = ""
            self._blocked = False
            self._items = []
            self._idx = 0
            self._row = -1
            self.textChanged = _DummySignal()
            self.currentIndexChanged = _DummySignal()
            self.itemSelectionChanged = _DummySignal()
            self.clicked = _DummySignal()
        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setWordWrap(self, *a): pass
        def setToolTip(self, *a): pass
        def addWidget(self, *a): pass
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def addRow(self, *a): pass
        def setSizes(self, *a): pass
        def setPlaceholderText(self, *a): pass
        def blockSignals(self, b): self._blocked = bool(b)
        def setText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.textChanged.emit(self._text)
        def text(self): return self._text
        def setPlainText(self, txt):
            self._text = str(txt)
            if not self._blocked:
                self.textChanged.emit()
        def toPlainText(self): return self._text
        def addItems(self, items):
            self._items.extend(items)
        def findText(self, txt):
            try:
                return self._items.index(txt)
            except ValueError:
                return -1
        def setCurrentIndex(self, idx):
            if 0 <= idx < len(self._items):
                self._idx = idx
                if not self._blocked:
                    self.currentIndexChanged.emit(idx)
        def currentText(self):
            if 0 <= self._idx < len(self._items):
                return self._items[self._idx]
            return ""
        def clear(self):
            self._items.clear()
            self._row = -1
        def addItem(self, it): self._items.append(it)
        def count(self): return len(self._items)
        def item(self, row):
            return self._items[row] if 0 <= row < len(self._items) else None
        def setCurrentRow(self, row):
            if 0 <= row < len(self._items):
                self._row = row
                if not self._blocked:
                    self.itemSelectionChanged.emit()
        def currentItem(self):
            if 0 <= self._row < len(self._items):
                return self._items[self._row]
            return None

    class QListWidgetItem:
        def __init__(self, text=""):
            self._text = str(text)
            self._data = {}
        def text(self): return self._text
        def setData(self, role, val): self._data[role] = val
        def data(self, role): return self._data.get(role)

    class QWidget(_DummyWidget): pass
    class QVBoxLayout(_DummyWidget): pass
    class QHBoxLayout(_DummyWidget): pass
    class QListWidget(_DummyWidget): pass
    class QFormLayout(_DummyWidget): pass
    class QLineEdit(_DummyWidget): pass
    class QTextEdit(_DummyWidget): pass
    class QComboBox(_DummyWidget): pass
    class QPushButton(_DummyWidget): pass
    class QSplitter(_DummyWidget): pass
    class QLabel(_DummyWidget): pass
    class QMessageBox:
        class StandardButton:
            Save = 1
            Discard = 2
            Yes = 1
            No = 2
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def question(*a, **k): return 1
    class Qt:
        class Orientation:
            Horizontal = 1
        class ItemDataRole:
            UserRole = 256

from ..core.project import MultiWriterProject


class CharacterDossierTab(QWidget):
    binder_changed = pyqtSignal()

    def __init__(self, parent=None, auto_save_on_switch: bool = True):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = None
        self.current_char_id: Optional[str] = None
        self._dirty_form: bool = False
        self.auto_save_on_switch: bool = auto_save_on_switch
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Toolbar
        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.lbl_head = QLabel("<b>Character & World-Building Bible:</b>")
        tb.addWidget(self.lbl_head)

        self.btn_new_char = QPushButton("➕ New Character")
        self.btn_new_char.clicked.connect(lambda _checked=False: self._add_character())
        self.btn_new_place = QPushButton("🏰 New Location")
        self.btn_new_place.clicked.connect(lambda _checked=False: self._add_location())
        self.btn_save_sheet = QPushButton("💾 Save Sheet")
        self.btn_save_sheet.clicked.connect(lambda _checked=False: self._save_sheet(show_popup=True))

        tb.addWidget(self.btn_new_char)
        tb.addWidget(self.btn_new_place)
        tb.addStretch()
        tb.addWidget(self.btn_save_sheet)
        layout.addLayout(tb)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left list
        self.list_entities = QListWidget()
        self.list_entities.itemSelectionChanged.connect(self._on_item_selected)
        splitter.addWidget(self.list_entities)

        # Right Form
        form_widget = QWidget()
        form_layout = QFormLayout(form_widget)

        self.name_in = QLineEdit()
        self.name_in.textChanged.connect(self._mark_form_dirty)

        self.role_in = QComboBox()
        self.role_in.addItems([
            "Protagonist", "Antagonist", "Mentor", "Sidekick",
            "Love Interest", "Foil", "Minor", "Major", "Supporting",
            "Location / Setting", "Organization / Faction"
        ])
        self.role_in.currentIndexChanged.connect(self._mark_form_dirty)

        self.goal_in = QLineEdit()
        self.goal_in.setPlaceholderText("External Want (Tangible objective)")
        self.goal_in.textChanged.connect(self._mark_form_dirty)

        self.flaw_in = QLineEdit()
        self.flaw_in.setPlaceholderText("Internal Need / Fatal Flaw / Fear")
        self.flaw_in.textChanged.connect(self._mark_form_dirty)

        self.bio_in = QTextEdit()
        self.bio_in.setPlaceholderText("Physical appearance, backstory, personality, voice...")
        self.bio_in.textChanged.connect(self._mark_form_dirty)

        self.relations_in = QTextEdit()
        self.relations_in.setPlaceholderText("Key relationships, conflicts, and dynamic...")
        self.relations_in.textChanged.connect(self._mark_form_dirty)

        form_layout.addRow("Entity Name:", self.name_in)
        form_layout.addRow("Narrative Role:", self.role_in)
        form_layout.addRow("Goal / Want:", self.goal_in)
        form_layout.addRow("Need / Flaw:", self.flaw_in)
        form_layout.addRow("Biography & Details:", self.bio_in)
        form_layout.addRow("Relationships:", self.relations_in)

        splitter.addWidget(form_widget)
        splitter.setSizes([260, 640])
        layout.addWidget(splitter)
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) styling via get_theme_tokens."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        self.setStyleSheet(
            f"CharacterDossierTab, QWidget {{ background-color: {t['bg']}; color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
        )
        self.lbl_head.setStyleSheet(f"color: {t['text']}; background: transparent; font-size: 13px;")
        self.list_entities.setStyleSheet(
            f"QListWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
        )
        field_style = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 6px;"
        )
        combo_style = (
            f"QComboBox {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 4px 6px; }}"
            f"QComboBox QAbstractItemView {{ background-color: {t['surface']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; selection-background-color: {t['selection_bg']}; "
            f"selection-color: {t['selection_text']}; }}"
        )
        btn_style = (
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 5px; padding: 4px 10px; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; border-color: {t['accent']}; }}"
        )
        self.role_in.setStyleSheet(combo_style)
        for field in (self.name_in, self.goal_in, self.flaw_in, self.bio_in, self.relations_in):
            field.setStyleSheet(field_style)
        for btn in (self.btn_new_char, self.btn_new_place, self.btn_save_sheet):
            btn.setStyleSheet(btn_style)

    def save_current_if_dirty(self) -> bool:
        """Persists unsaved character/location dossier edits silently (for Ctrl+S / closeEvent)."""
        if not self._dirty_form or not self.project or not self.current_char_id:
            return False
        self._save_sheet(show_popup=False, reload_list=False)
        return True

    def _mark_form_dirty(self, *args):
        self._dirty_form = True

    @staticmethod
    def parse_dossier_markdown(text: str, item_type: str = "character") -> Dict[str, str]:
        """
        Parses structured fields across Novel template (- **Flaw**:),
        yWriter import (**Role**: Major), and CharacterDossierTab (- **Flaw/Need**:) formats.
        """
        # Tolerate optional leading bullet prefixes and synonym labels so templates and yWriter imports round-trip
        m_role = re.search(r'(?:^|\n)\s*(?:-\s+)?\*\*Role\*\*:\s*([^\n]+)', text, re.IGNORECASE)
        if m_role:
            role = m_role.group(1).strip()
        elif item_type == "location":
            role = "Location / Setting"
        else:
            role = "Protagonist"

        m_goal = re.search(r'(?:^|\n)\s*(?:-\s+)?\*\*Goal(?:/Want)?\*\*:\s*([^\n]+)', text, re.IGNORECASE)
        goal = m_goal.group(1).strip() if m_goal else ""

        m_flaw = re.search(
            r'(?:^|\n)\s*(?:-\s+)?\*\*(?:Flaw/Need|Need/Flaw|Flaw|Need)\*\*:\s*([^\n]+)',
            text,
            re.IGNORECASE,
        )
        flaw = m_flaw.group(1).strip() if m_flaw else ""

        m_rel = re.search(r'##\s*Relationships\s*\n\n?(.*)$', text, flags=re.DOTALL | re.IGNORECASE)
        relations = m_rel.group(1).strip() if m_rel else ""

        m_bio = re.search(
            r'##\s*Description & Notes\s*\n\n?(.*?)(?=\n##\s*Relationships|\Z)',
            text,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if m_bio:
            bio = m_bio.group(1).strip()
        else:
            # Fallback for freeform sheets without an explicit section heading: strip only the top # Title line
            cleaned_bio = re.sub(r'^#\s+[^\n]+\n*', '', text)
            bio = cleaned_bio.strip()

        return {
            "role": role,
            "goal": goal,
            "flaw": flaw,
            "bio": bio,
            "relations": relations,
        }

    def load_project(self, project: MultiWriterProject, select_id: Optional[str] = None):
        self.project = project
        self._dirty_form = False
        self.current_char_id = None
        self.list_entities.blockSignals(True)
        self.list_entities.clear()
        select_row = 0
        row_idx = 0
        for item_id, item in project.items.items():
            if item.type in ["character", "location"]:
                icon = "👤 " if item.type == "character" else "🏰 "
                list_item = QListWidgetItem(f"{icon}{item.title}")
                list_item.setData(Qt.ItemDataRole.UserRole, item_id)
                self.list_entities.addItem(list_item)
                if select_id and item_id == select_id:
                    select_row = row_idx
                row_idx += 1
        self.list_entities.blockSignals(False)

        if self.list_entities.count() > 0:
            self.list_entities.setCurrentRow(select_row)
            # In headless mode (or if row 0 was already active), explicitly hydrate the form
            if not PYQT_AVAILABLE or self.current_char_id is None:
                self._on_item_selected()

    def focus_or_create_entity(self, name: str, item_type: str = "character") -> Optional[str]:
        """
        Locates an existing dossier by case-insensitive title or creates a new one in `self.project`,
        reloads the entity list, selects it, and returns its Binder item ID.
        """
        clean_name = (name or "").strip()
        if not clean_name or not self.project:
            return None

        self._handle_unsaved_edits_before_switch()

        target_lower = clean_name.lower()
        for item_id, item in self.project.items.items():
            if item.type in ("character", "location"):
                if hasattr(self.project, "is_in_trash") and self.project.is_in_trash(item_id):
                    continue
                if (item.title or "").strip().lower() == target_lower:
                    self.load_project(self.project, select_id=item_id)
                    return item_id

        raw_type = (item_type or "character").strip().lower()
        # Organizations share the 'location' Binder node icon/folder taxonomy while defaulting to Organization role
        is_org = raw_type in ("organization", "org", "faction")
        binder_type = "character" if raw_type in ("character", "person", "char") else "location"

        folder_id = None
        for i_id, it in self.project.items.items():
            if it.type != "folder":
                continue
            if hasattr(self.project, "is_in_trash") and self.project.is_in_trash(i_id):
                continue
            low = (it.title or "").lower()
            if binder_type == "character" and "character" in low:
                folder_id = i_id
                break
            if binder_type == "location" and any(k in low for k in ("location", "world", "setting", "research")):
                folder_id = i_id
                break

        default_role = (
            "Organization / Faction"
            if is_org
            else ("Location / Setting" if binder_type == "location" else "Supporting")
        )
        doc = self.project.add_item(clean_name, item_type=binder_type, parent_id=folder_id)
        initial_md = f"# {clean_name}\n\n- **Role**: {default_role}\n\n## Description & Notes\n\n"
        self.project.save_text(doc.id, initial_md)
        self.project.mark_dirty()
        self.project.save()
        self.load_project(self.project, select_id=doc.id)
        self.binder_changed.emit()
        return doc.id

    def _handle_unsaved_edits_before_switch(self) -> None:
        """Autosaves or prompts to save unsaved edits before switching away from current entity."""
        if not self._dirty_form or not self.current_char_id or not self.project:
            return
        if self.auto_save_on_switch:
            # Skip list reload during switch-triggered autosave to avoid re-entering _on_item_selected mid-switch
            self._save_sheet(show_popup=False, reload_list=False)
        else:
            resp = QMessageBox.question(
                self,
                "Unsaved Dossier Changes",
                "Save changes to the current character/location dossier before switching?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                self._save_sheet(show_popup=False, reload_list=False)
            else:
                self._dirty_form = False

    def _on_item_selected(self):
        item = self.list_entities.currentItem()
        if not item or not self.project:
            return
        item_id = item.data(Qt.ItemDataRole.UserRole)

        # Preserve unsaved edits before loading a different entity
        if self.current_char_id and self.current_char_id != item_id:
            self._handle_unsaved_edits_before_switch()

        self.current_char_id = item_id
        doc_item = self.project.items.get(item_id)
        if not doc_item:
            return

        text = self.project.get_text(item_id)
        parsed = self.parse_dossier_markdown(text, item_type=doc_item.type)

        widgets = (self.name_in, self.role_in, self.goal_in, self.flaw_in, self.bio_in, self.relations_in)
        # Suppress dirty-tracking callbacks while hydrating form fields from disk
        for w in widgets:
            w.blockSignals(True)

        self.name_in.setText(doc_item.title)

        # Always reset role_in cleanly so previous character's role never leaks onto Locations
        idx = self.role_in.findText(parsed["role"])
        if idx >= 0:
            self.role_in.setCurrentIndex(idx)
        elif doc_item.type == "location":
            loc_idx = self.role_in.findText("Location / Setting")
            if loc_idx >= 0:
                self.role_in.setCurrentIndex(loc_idx)
        else:
            self.role_in.setCurrentIndex(0)

        self.goal_in.setText(parsed["goal"])
        self.flaw_in.setText(parsed["flaw"])
        self.relations_in.setPlainText(parsed["relations"])
        self.bio_in.setPlainText(parsed["bio"])

        for w in widgets:
            w.blockSignals(False)

        self._dirty_form = False

    def _add_character(self):
        if not self.project:
            return
        self._handle_unsaved_edits_before_switch()
        folder_id = None
        for i_id, it in self.project.items.items():
            if it.title == "Characters":
                folder_id = i_id
                break
        doc = self.project.add_item("New Character", item_type="character", parent_id=folder_id)
        self.project.save()
        self.load_project(self.project, select_id=doc.id)
        self.binder_changed.emit()

    def _add_location(self):
        if not self.project:
            return
        self._handle_unsaved_edits_before_switch()
        folder_id = None
        for i_id, it in self.project.items.items():
            if "Location" in it.title or "World" in it.title:
                folder_id = i_id
                break
        doc = self.project.add_item("New Location", item_type="location", parent_id=folder_id)
        self.project.save()
        self.load_project(self.project, select_id=doc.id)
        self.binder_changed.emit()

    def _save_sheet(self, show_popup: bool = True, reload_list: bool = True):
        if not self.project or not self.current_char_id:
            return
        item = self.project.items.get(self.current_char_id)
        if not item:
            return

        saved_id = self.current_char_id
        item.title = self.name_in.text().strip() or item.title
        content = f"# {item.title}\n\n"
        content += f"- **Role**: {self.role_in.currentText()}\n"
        if self.goal_in.text().strip():
            content += f"- **Goal**: {self.goal_in.text().strip()}\n"
        if self.flaw_in.text().strip():
            content += f"- **Flaw/Need**: {self.flaw_in.text().strip()}\n"
        content += f"\n## Description & Notes\n\n{self.bio_in.toPlainText().strip()}\n\n"
        if self.relations_in.toPlainText().strip():
            content += f"## Relationships\n\n{self.relations_in.toPlainText().strip()}\n"

        self.project.save_text(saved_id, content)
        self.project.mark_dirty()
        self.project.save()
        self._dirty_form = False
        if reload_list:
            self.load_project(self.project, select_id=saved_id)
            self.binder_changed.emit()
        if show_popup:
            QMessageBox.information(self, "Saved", f"Sheet for '{item.title}' successfully saved!")
