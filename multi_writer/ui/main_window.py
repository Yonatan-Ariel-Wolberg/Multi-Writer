"""
Main Application Window for Multi-Writer.
Harmonizes Overleaf, Scrivener, Markdown, DOCX, Zotero, Mendeley, and Plottr.
"""

import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, Optional

try:
    from PyQt6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, 
                                 QSplitter, QTabWidget, QMenuBar, QMenu, QFileDialog, 
                                 QMessageBox, QInputDialog, QApplication, QLineEdit,
                                 QLabel, QToolBar)
    from PyQt6.QtCore import Qt, QTimer, QStandardPaths
    from PyQt6.QtGui import QAction, QKeySequence, QIcon
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False
    class QMainWindow:
        def __init__(self, *a, **k): pass
        def setWindowTitle(self, *a): pass
        def resize(self, *a): pass
        def setCentralWidget(self, *a): pass
        def menuBar(self): return QMenuBar()
        def closeEvent(self, event): pass
    class QWidget:
        def __init__(self, *a, **k): pass
        def setContentsMargins(self, *a): pass
        def setLayout(self, *a): pass
    class QHBoxLayout:
        def __init__(self, *a, **k): pass
        def setContentsMargins(self, *a): pass
        def addWidget(self, *a): pass
    class QVBoxLayout:
        def __init__(self, *a, **k): pass
        def setContentsMargins(self, *a): pass
        def addWidget(self, *a): pass
    class QSplitter:
        def __init__(self, *a, **k): pass
        def addWidget(self, *a): pass
        def setSizes(self, *a): pass
    class QTabWidget:
        def __init__(self, *a, **k): pass
        def addTab(self, *a): pass
        def currentWidget(self): return None
        def setCurrentWidget(self, *a): pass
    class QMenuBar:
        def __init__(self, *a, **k): pass
        def addMenu(self, *a): return QMenu()
    class QMenu:
        def __init__(self, *a, **k): pass
        def addAction(self, *a): pass
        def addSeparator(self): pass
    class QMessageBox:
        class StandardButton:
            Yes = 1
            No = 2
            Save = 4
            Discard = 8
            Cancel = 16
        @staticmethod
        def critical(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def question(*a, **k): return QMessageBox.StandardButton.Discard
    class QInputDialog:
        @staticmethod
        def getText(*a, **k): return ("", False)
    class QFileDialog:
        @staticmethod
        def getExistingDirectory(*a, **k): return ""
        @staticmethod
        def getOpenFileName(*a, **k): return ("", "")
        @staticmethod
        def getSaveFileName(*a, **k): return ("", "")
    class QAction:
        def __init__(self, *a, **k):
            self.triggered = type("Signal", (), {"connect": lambda s, x: None})()
        def setShortcut(self, *a): pass
    class QKeySequence:
        StandardKey = type("StandardKey", (), {"Quit": 1, "Save": 2, "Open": 3, "New": 4})
        def __init__(self, *a, **k): pass
    class QIcon:
        def __init__(self, *a, **k): pass
    class Qt:
        class Orientation:
            Horizontal = 1
            Vertical = 2
    class QTimer:
        def __init__(self, *a, **k):
            self.timeout = type("Signal", (), {"connect": lambda s, x: None})()
        def start(self, *a): pass
        def stop(self): pass
    class QStandardPaths:
        class StandardLocation:
            DocumentsLocation = 1
            HomeLocation = 2
            AppDataLocation = 3
        @staticmethod
        def writableLocation(*a): return ""
    class QLineEdit:
        def __init__(self, *a, **k): pass
    class QLabel:
        def __init__(self, *a, **k): pass
    class QToolBar:
        def __init__(self, *a, **k): pass
    class QApplication:
        pass

from ..core.project import MultiWriterProject, get_default_user_projects_dir, _is_program_files_path
from ..core.ywriter_io import YWriterIO
from ..references.manager import ReferenceManager
from ..plottr.timeline import PlotTimelineData
from ..analysis.graphs import ManuscriptAnalytics
from ..analysis.grammar import OfflineGrammarChecker
from ..export.exporter import ManuscriptExporter
from ..core.security import VaultEncryption, SecurityError
from ..core.recovery import CrashRecoveryJournal
from .theme import LIGHT_THEME, DARK_THEME

if PYQT_AVAILABLE:
    from ..scrivener.binder import BinderTreeWidget
    from ..scrivener.corkboard import CorkboardView
    from ..scrivener.outliner import OutlinerView
    from ..scrivener.inspector import InspectorPanel
    from ..scrivener.characters import CharacterDossierTab
    from ..editors.markdown_editor import OverleafMarkdownEditor
    from ..editors.latex_editor import OverleafLaTeXEditor
    from ..editors.diff_viewer import ManuscriptDiffViewer
    from ..editors.docx_viewer import DocxEditorTab
    from ..data_studio.data_viewer_widget import DataStudioWidget
    from ..data_studio.asset_shelf import FigureTableAssetShelfDock
    from ..references.ui_tab import ReferenceLibraryTab
    from ..references.picker import CitationPickerDialog
    from ..plottr.ui_tab import PlottrTimelineTab
    from .assistant_pane import LocalContextDock, AntigravityDock
else:
    class _HeadlessStubWidget:
        def __init__(self, *a, **k):
            pass

    BinderTreeWidget = _HeadlessStubWidget
    CorkboardView = _HeadlessStubWidget
    OutlinerView = _HeadlessStubWidget
    InspectorPanel = _HeadlessStubWidget
    CharacterDossierTab = _HeadlessStubWidget
    OverleafMarkdownEditor = _HeadlessStubWidget
    OverleafLaTeXEditor = _HeadlessStubWidget
    ManuscriptDiffViewer = _HeadlessStubWidget
    DocxEditorTab = _HeadlessStubWidget
    DataStudioWidget = _HeadlessStubWidget
    FigureTableAssetShelfDock = _HeadlessStubWidget
    ReferenceLibraryTab = _HeadlessStubWidget
    CitationPickerDialog = _HeadlessStubWidget
    PlottrTimelineTab = _HeadlessStubWidget
    LocalContextDock = _HeadlessStubWidget
    AntigravityDock = _HeadlessStubWidget


class MultiWriterApp(QMainWindow):
    def __init__(self, project_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Multi-Writer — Offline Academic & Creative Studio")
        self.resize(1400, 900)
        self.is_dark_theme = True
        self.is_focus_mode = False

        # Core project & data managers
        self.project: Optional[MultiWriterProject] = None
        self.ref_manager = ReferenceManager()
        self.active_doc_id: Optional[str] = None
        self._doc_editor_modes: Dict[str, str] = {}
        self._pending_save_doc_id: Optional[str] = None
        self._pending_save_text: Optional[str] = None
        self.grammar_checker = OfflineGrammarChecker()

        # Build UI
        self._init_ui()
        self._create_menus()

        # Load or initialize project safely
        project_loaded = False
        if project_path:
            try:
                resolved_project_path = os.path.abspath(os.path.expanduser(project_path))
                if os.path.isdir(resolved_project_path) and os.path.exists(os.path.join(resolved_project_path, "project.json")):
                    project_loaded = bool(self.open_project(resolved_project_path))
                elif os.path.isdir(resolved_project_path):
                    project_loaded = bool(
                        self.create_new_project(
                            resolved_project_path,
                            title=os.path.basename(resolved_project_path) or "My Manuscript",
                            template="novel",
                        )
                    )
            except (PermissionError, OSError):
                project_loaded = False

        if not project_loaded:
            # Default working project in user Documents or home (never C:\Program Files)
            projects_root = get_default_user_projects_dir()
            default_dir = os.path.join(projects_root, "My_Manuscript")
            if os.path.exists(os.path.join(default_dir, "project.json")):
                try:
                    project_loaded = bool(self.open_project(default_dir))
                except Exception:
                    project_loaded = False

            if not project_loaded:
                project_loaded = bool(
                    self.create_new_project(default_dir, title="My New Manuscript", template="novel")
                )

        self.project_loaded = project_loaded

        self.apply_theme(dark=True)

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(4, 4, 4, 4)

        # Primary Splitter: [Binder Tree] | [Tabs Workspace]
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        root_layout.addWidget(self.main_splitter)

        # 1. Left Binder
        self.binder = BinderTreeWidget()
        self.binder.item_selected.connect(self._on_binder_item_selected)
        self.binder.folder_selected.connect(self._on_binder_folder_selected)
        self.main_splitter.addWidget(self.binder)

        # 2. Central Workspace Tabs
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)

        # Tab 1: Markdown Studio (Live KaTeX Preview + Citations + Mermaid)
        self.editor_tab = OverleafMarkdownEditor()
        self.editor_tab.text_changed.connect(self._on_editor_text_changed)
        self.editor_tab.request_citation_picker.connect(self.show_citation_picker)
        self.editor_tab.send_to_latex.connect(self._transfer_to_latex)
        self.tabs.addTab(self.editor_tab, "📝 Markdown Studio")

        # Tab 2: Overleaf LaTeX Studio (Full Offline Suite)
        self.latex_editor_tab = OverleafLaTeXEditor()
        self.latex_editor_tab.text_changed.connect(self._on_latex_text_changed)
        self.latex_editor_tab.request_citation_picker.connect(self.show_citation_picker)
        self.latex_editor_tab.send_to_markdown.connect(self._transfer_to_markdown)
        self.tabs.addTab(self.latex_editor_tab, "🔬 LaTeX Studio (Overleaf)")


        # Tab 2: Scrivener Corkboard
        self.corkboard = CorkboardView()
        self.corkboard.open_document_requested.connect(self._open_document_by_id)
        self.corkboard.synopsis_changed.connect(self._on_corkboard_synopsis_changed)
        self.tabs.addTab(self.corkboard, "📌 Corkboard")

        # Tab 3: Scrivener Outliner
        self.outliner = OutlinerView()
        self.outliner.open_document_requested.connect(self._open_document_by_id)
        self.outliner.item_changed.connect(self._on_outliner_item_changed)
        self.tabs.addTab(self.outliner, "📋 Outliner")

        # Tab 4: Plottr Narrative Matrix
        self.plottr_tab = PlottrTimelineTab()
        self.tabs.addTab(self.plottr_tab, "🗺️ Plottr Timeline")

        # Tab 5: Zotero & Mendeley Reference Library
        self.ref_tab = ReferenceLibraryTab(self.ref_manager)
        self.ref_tab.insert_citation_to_editor.connect(self._insert_citation_text)
        self.tabs.addTab(self.ref_tab, "📚 Reference Library (Zotero)")

        # Tab 6: DOCX Workspace
        self.docx_tab = DocxEditorTab()
        self.docx_tab.import_to_binder_requested.connect(self._import_docx_to_binder)
        self.tabs.addTab(self.docx_tab, "📄 Word (DOCX)")

        # Tab 7: Legal / Version Diff Viewer
        self.diff_tab = ManuscriptDiffViewer()
        self.tabs.addTab(self.diff_tab, "⚖️ Diff Viewer")

        # Tab 8: Character & World Bible
        self.chars_tab = CharacterDossierTab()
        self.tabs.addTab(self.chars_tab, "👤 Character & World Bible")

        # Tab 9: Data Studio & Tableau Visual Analytics (Excel, TSV, CSV)
        self.data_studio_tab = DataStudioWidget()
        self.data_studio_tab.insert_markdown_requested.connect(self._insert_data_to_markdown_editor)
        self.data_studio_tab.insert_latex_requested.connect(self._insert_data_to_latex_editor)
        if hasattr(self.data_studio_tab, "insert_docx_requested"):
            self.data_studio_tab.insert_docx_requested.connect(self._insert_data_to_docx_editor)
        if hasattr(self.data_studio_tab, "data_modified"):
            self.data_studio_tab.data_modified.connect(self._mark_modified)
        self.tabs.addTab(self.data_studio_tab, "📊 Data Studio (Tableau)")

        self.main_splitter.addWidget(self.tabs)
        self.main_splitter.setSizes([260, 1140])

        # 3. Right Docks: Inspector, Context Engine, Assistant, Figures & Tables Shelf
        self.inspector = InspectorPanel(self)
        self.inspector.document_modified.connect(self._on_snapshot_restored)
        self.inspector.compare_snapshot_requested.connect(self._compare_snapshot_with_current)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.inspector)

        self.context_dock = LocalContextDock(self)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.context_dock)

        self.assistant_dock = AntigravityDock(self)
        if hasattr(self.assistant_dock, "review_requested"):
            self.assistant_dock.review_requested.connect(self._request_ai_review)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.assistant_dock)

        self.asset_shelf = FigureTableAssetShelfDock(self)
        self.asset_shelf.insert_latex_requested.connect(self._insert_data_to_latex_editor)
        self.asset_shelf.insert_markdown_requested.connect(self._insert_data_to_markdown_editor)
        self.asset_shelf.insert_docx_requested.connect(self._insert_data_to_docx_editor)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.asset_shelf)

        self.data_studio_tab.pin_to_shelf_requested.connect(self.asset_shelf.add_asset)

        # Tabify right dock widgets for compact clean layout
        self.tabifyDockWidget(self.inspector, self.context_dock)
        self.tabifyDockWidget(self.context_dock, self.assistant_dock)
        self.tabifyDockWidget(self.assistant_dock, self.asset_shelf)
        self.inspector.raise_()

        # Debounced disk-write timer (avoids atomic_write I/O storm on every keystroke)
        self.save_debounce_timer = QTimer(self)
        self.save_debounce_timer.setSingleShot(True)
        self.save_debounce_timer.timeout.connect(self._flush_pending_doc_write)

        # Debounced context NLP trigger
        self.nlp_timer = QTimer()
        self.nlp_timer.setSingleShot(True)
        self.nlp_timer.timeout.connect(self._trigger_nlp_analysis)

        # Rolling auto-save recovery timer (every 25 seconds)
        self.recovery_timer = QTimer(self)
        self.recovery_timer.timeout.connect(self._on_auto_save_timer)
        self.recovery_timer.start(25000)

        # Quick Actions Toolbar & Status Bar
        self._create_toolbar()
        self._create_statusbar()

    def _create_toolbar(self):
        tb = self.addToolBar("Quick Actions")
        tb.setMovable(False)

        act_save = QAction("💾 Save", self)
        act_save.setToolTip("Save all manuscripts, datasets, references, and plots (Ctrl+S)")
        act_save.triggered.connect(self.save_project)
        tb.addAction(act_save)

        act_add_doc = QAction("➕ Section", self)
        act_add_doc.setToolTip("Add new draft document to Binder")
        act_add_doc.triggered.connect(self._prompt_add_document)
        tb.addAction(act_add_doc)

        act_snap = QAction("📷 Snapshot", self)
        act_snap.setToolTip("Capture immutable manuscript snapshot (Ctrl+Shift+S)")
        act_snap.triggered.connect(self._take_quick_snapshot)
        tb.addAction(act_snap)

        tb.addSeparator()

        act_cite = QAction("📚 Citation", self)
        act_cite.setToolTip("Insert BibTeX reference citation (Ctrl+Shift+C)")
        act_cite.triggered.connect(self.show_citation_picker)
        tb.addAction(act_cite)

        act_vault = QAction("🔐 Vault", self)
        act_vault.setToolTip("Export project to AES-256 encrypted air-gapped vault")
        act_vault.triggered.connect(self._export_encrypted_vault)
        tb.addAction(act_vault)

        tb.addSeparator()

        act_theme = QAction("🌓 Theme", self)
        act_theme.setToolTip("Toggle Dark / Light writing theme")
        act_theme.triggered.connect(self.toggle_theme)
        tb.addAction(act_theme)

        act_focus = QAction("🔍 Focus", self)
        act_focus.setToolTip("Distraction-free fullscreen writing mode (F11)")
        act_focus.triggered.connect(self.toggle_focus_mode)
        tb.addAction(act_focus)

    def _create_statusbar(self):
        sb = self.statusBar()
        self.status_lbl = QLabel("● Ready")
        self.status_lbl.setStyleSheet("color: #10b981; font-weight: 600; padding: 0 10px;")
        
        self.stats_chip = QLabel("0 words • 0 chars")
        self.stats_chip.setStyleSheet("color: #94a3b8; padding: 0 10px;")

        self.vault_chip = QLabel("🛡️ 100% Offline Vault")
        self.vault_chip.setStyleSheet("color: #818cf8; font-weight: 500; padding: 0 10px;")

        sb.addWidget(self.status_lbl)
        sb.addWidget(self.stats_chip)
        sb.addPermanentWidget(self.vault_chip)

    def _prompt_add_document(self):
        if not self.project:
            return
        title, ok = QInputDialog.getText(self, "New Document", "Document Title:")
        if ok and title.strip():
            folder_id = None
            for i_id, item in self.project.items.items():
                if item.type == "folder":
                    folder_id = i_id
                    break
            doc = self.project.add_item(title.strip(), item_type="text", parent_id=folder_id)
            self.project.save_text(doc.id, f"# {title.strip()}\n\nBegin writing here...\n")
            self.project.save()
            self.binder.load_project(self.project)
            self._open_document_by_id(doc.id)

    def _create_menus(self):
        mb = self.menuBar()

        # File Menu
        menu_file = mb.addMenu("&File")

        act_new_novel = QAction("New Novel Project...", self)
        act_new_novel.triggered.connect(lambda: self._prompt_new_project("novel"))
        menu_file.addAction(act_new_novel)

        act_new_acad = QAction("New Academic Project...", self)
        act_new_acad.triggered.connect(lambda: self._prompt_new_project("academic"))
        menu_file.addAction(act_new_acad)

        act_open = QAction("Open Project...", self)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._prompt_open_project)
        menu_file.addAction(act_open)

        act_save = QAction("Save Project", self)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(self.save_project)
        menu_file.addAction(act_save)

        menu_file.addSeparator()

        act_export_vault = QAction("🔐 Export to Encrypted Vault (.mwvault)...", self)
        act_export_vault.triggered.connect(self._export_encrypted_vault)
        menu_file.addAction(act_export_vault)

        act_import_vault = QAction("🔓 Open Encrypted Vault (.mwvault)...", self)
        act_import_vault.triggered.connect(self._import_encrypted_vault)
        menu_file.addAction(act_import_vault)

        menu_file.addSeparator()

        act_import_overleaf = QAction("📥 Import Overleaf Project (.zip)...", self)
        act_import_overleaf.triggered.connect(self._import_overleaf_zip)
        menu_file.addAction(act_import_overleaf)

        act_import_latex = QAction("📥 Import LaTeX Document (.tex)...", self)
        act_import_latex.triggered.connect(self._import_latex_doc)
        menu_file.addAction(act_import_latex)

        act_import_refs = QAction("📥 Import Reference Library (Zotero / Mendeley)...", self)
        act_import_refs.triggered.connect(self._import_reference_library)
        menu_file.addAction(act_import_refs)

        act_import_ywriter = QAction("📥 Import yWriter Project (.yw7, .yw8)...", self)
        act_import_ywriter.triggered.connect(self._import_ywriter_project)
        menu_file.addAction(act_import_ywriter)

        act_open_dataset = QAction("📊 Open Dataset (Excel, CSV, TSV)...", self)
        act_open_dataset.triggered.connect(self._open_dataset_file)
        menu_file.addAction(act_open_dataset)

        menu_file.addSeparator()

        act_export_overleaf = QAction("📤 Export Overleaf Package (.zip)...", self)
        act_export_overleaf.triggered.connect(self._export_overleaf_zip)
        menu_file.addAction(act_export_overleaf)

        act_export_overleaf_docx = QAction("📤 Compile Overleaf (.zip/.tex) to Word (.docx)...", self)
        act_export_overleaf_docx.triggered.connect(self._export_overleaf_to_docx)
        menu_file.addAction(act_export_overleaf_docx)

        act_export_docx = QAction("Export to Word (.docx)...", self)
        act_export_docx.triggered.connect(self._export_docx)
        menu_file.addAction(act_export_docx)

        act_export_latex = QAction("Export to LaTeX (.tex)...", self)
        act_export_latex.triggered.connect(self._export_latex)
        menu_file.addAction(act_export_latex)

        act_export_md = QAction("Export to Markdown (.md)...", self)
        act_export_md.triggered.connect(self._export_markdown)
        menu_file.addAction(act_export_md)

        act_export_ywriter = QAction("📤 Export to yWriter (.yw7)...", self)
        act_export_ywriter.triggered.connect(self._export_ywriter_project)
        menu_file.addAction(act_export_ywriter)

        menu_file.addSeparator()
        act_quit = QAction("Exit", self)
        act_quit.setShortcut(QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        menu_file.addAction(act_quit)

        # Edit Menu
        menu_edit = mb.addMenu("&Edit")
        act_cite = QAction("Insert Citation...", self)
        act_cite.setShortcut(QKeySequence("Ctrl+Shift+C"))
        act_cite.triggered.connect(self.show_citation_picker)
        menu_edit.addAction(act_cite)

        act_snap = QAction("Take Document Snapshot...", self)
        act_snap.setShortcut(QKeySequence("Ctrl+Shift+S"))
        act_snap.triggered.connect(self._take_quick_snapshot)
        menu_edit.addAction(act_snap)

        # View Menu
        menu_view = mb.addMenu("&View")
        act_focus = QAction("Distraction-Free Focus Mode", self)
        act_focus.setShortcut(QKeySequence("F11"))
        act_focus.triggered.connect(self.toggle_focus_mode)
        menu_view.addAction(act_focus)

        act_toggle_theme = QAction("Toggle Dark / Light Theme", self)
        act_toggle_theme.triggered.connect(self.toggle_theme)
        menu_view.addAction(act_toggle_theme)

        menu_view.addSeparator()
        menu_view.addAction(self.asset_shelf.toggleViewAction())

        # Tools Menu
        menu_tools = mb.addMenu("&Tools")
        act_grammar = QAction("Run Offline Grammar Check", self)
        act_grammar.triggered.connect(self._check_grammar)
        menu_tools.addAction(act_grammar)

        act_ai_review = QAction("Request AI Manuscript Review...", self)
        act_ai_review.triggered.connect(self._request_ai_review)
        menu_tools.addAction(act_ai_review)

    def create_new_project(
        self,
        directory: str,
        title: str = "My Manuscript",
        template: str = "novel",
        _fallback_attempted: bool = False,
    ) -> bool:
        safe_dir = os.path.abspath(os.path.join(get_default_user_projects_dir(), "My_Manuscript"))
        raw_dir = str(directory).strip() if directory is not None else ""
        redirected_to_safe = False

        if not raw_dir:
            resolved_dir = safe_dir
            redirected_to_safe = True
        else:
            resolved_dir = os.path.abspath(os.path.expanduser(raw_dir))
            if _is_program_files_path(raw_dir) or _is_program_files_path(resolved_dir):
                resolved_dir = safe_dir
                redirected_to_safe = True

        if redirected_to_safe and os.path.exists(os.path.join(safe_dir, "project.json")):
            return bool(self.open_project(safe_dir))

        prev_project = self.project
        try:
            candidate = MultiWriterProject(resolved_dir)
            candidate.initialize_new(title=title, template=template)
            self.project = candidate
        except (PermissionError, OSError) as err:
            self.project = prev_project
            QMessageBox.critical(
                self,
                "Permission Denied",
                f"Cannot create manuscript in:\n{resolved_dir}\n\n"
                f"Access is denied or insufficient write permissions ({err}).\n\n"
                f"Please choose a folder inside your user Documents or Desktop directory."
            )
            # If no project is loaded yet, fall back once to safe user documents folder
            if not _fallback_attempted and (
                not self.project or not os.path.exists(getattr(self.project, "meta_file", ""))
            ):
                norm_safe = os.path.normcase(os.path.abspath(safe_dir))
                norm_resolved = os.path.normcase(os.path.abspath(resolved_dir))
                if norm_safe != norm_resolved:
                    if os.path.exists(os.path.join(safe_dir, "project.json")):
                        return bool(self.open_project(safe_dir))
                    return bool(
                        self.create_new_project(
                            safe_dir,
                            title=title,
                            template=template,
                            _fallback_attempted=True,
                        )
                    )
            return False

        self._doc_editor_modes.clear()
        self._pending_save_doc_id = None
        self._pending_save_text = None
        self.active_doc_id = None

        self.ref_manager = ReferenceManager(self.project.references_file)
        self.ref_tab.manager = self.ref_manager
        if hasattr(self.ref_tab, "_refresh_table"):
            self.ref_tab._refresh_table()
        self.editor_tab.set_references({})
        self.latex_editor_tab.set_references({})
        self.plottr_tab.set_project(self.project)
        self.chars_tab.load_project(self.project)
        self.binder.load_project(self.project)
        self.data_studio_tab.set_project(self.project)
        self.asset_shelf.load_project(self.project)

        # Select first text item
        for item_id, item in self.project.items.items():
            if item.type == "text":
                self._open_document_by_id(item_id)
                break

        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        return True

    def open_project(self, directory: str) -> bool:
        prev_project = self.project
        try:
            candidate = MultiWriterProject(directory)
            candidate.load()
            self.project = candidate
        except (PermissionError, OSError) as err:
            self.project = prev_project
            QMessageBox.critical(
                self,
                "Cannot Open Project",
                f"Cannot open project in:\n{directory}\n\n"
                f"Access is denied or insufficient read permissions: {err}"
            )
            return False

        self._doc_editor_modes.clear()
        self._pending_save_doc_id = None
        self._pending_save_text = None
        self.active_doc_id = None

        self.ref_manager = ReferenceManager(self.project.references_file)
        self.ref_manager.load()
        self.ref_tab.manager = self.ref_manager
        if hasattr(self.ref_tab, "_refresh_table"):
            self.ref_tab._refresh_table()
        self.plottr_tab.set_project(self.project)
        self.chars_tab.load_project(self.project)
        self.binder.load_project(self.project)
        refs_dict = {k: f"{v.authors_display} ({v.year}) {v.title}" for k, v in self.ref_manager.references.items()}
        self.editor_tab.set_references(refs_dict)
        self.latex_editor_tab.set_references(refs_dict)
        self.data_studio_tab.set_project(self.project)
        self.asset_shelf.load_project(self.project)

        for item_id, item in self.project.items.items():
            if item.type == "text":
                self._open_document_by_id(item_id)
                break

        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._check_recovery()
        return True

    def _get_doc_editor_mode(self, doc_id: Optional[str]) -> str:
        """Return tracked editor mode ('latex' or 'markdown') for a document ID."""
        if doc_id and doc_id in self._doc_editor_modes:
            return self._doc_editor_modes[doc_id]
        return "markdown"

    def _get_active_document_text(self, doc_id: Optional[str] = None) -> str:
        """Read text from the editor owning doc_id regardless of which tab is currently visible."""
        target_id = doc_id or self.active_doc_id
        if self._get_doc_editor_mode(target_id) == "latex":
            return self.latex_editor_tab.get_text()
        return self.editor_tab.get_text()

    def _flush_pending_doc_write(self):
        """Persist any debounced document edit to disk."""
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer:
            self.save_debounce_timer.stop()
        if self.project and self._pending_save_doc_id and self._pending_save_text is not None:
            self.project.save_text(self._pending_save_doc_id, self._pending_save_text)
            self._pending_save_doc_id = None
            self._pending_save_text = None
            if hasattr(self, "inspector") and self.inspector:
                self.inspector.update_progress()

    def save_project(self):
        if not self.project:
            return
        self._flush_pending_doc_write()
        if self.active_doc_id:
            active_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, active_text)
        if hasattr(self, "plottr_tab") and hasattr(self.plottr_tab, "save_to_project"):
            self.plottr_tab.save_to_project()
        if hasattr(self, "data_studio_tab") and hasattr(self.data_studio_tab, "save_to_project"):
            self.data_studio_tab.save_to_project()
        self.project.save()
        self.ref_manager.save()
        CrashRecoveryJournal(self.project.root_dir).clear_all(committed=True)
        self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        if hasattr(self, 'status_lbl'):
            self.status_lbl.setText("● Ready")
            self.status_lbl.setStyleSheet("color: #10b981; font-weight: 600; padding: 0 10px;")
        QMessageBox.information(self, "Project Saved", "All manuscripts, datasets, references, and plots saved successfully!")

    def _open_document_by_id(self, item_id: str):
        if not self.project or item_id not in self.project.items:
            return
        self._flush_pending_doc_write()
        if self.active_doc_id and self.active_doc_id != item_id:
            prev_text = self._get_active_document_text(self.active_doc_id)
            self.project.save_text(self.active_doc_id, prev_text)

        self.active_doc_id = item_id
        text = self.project.get_text(item_id)
        if text.strip().startswith("\\documentclass") or "\\begin{document}" in text:
            self._doc_editor_modes[item_id] = "latex"
            self.latex_editor_tab.set_text(text)
            self.tabs.setCurrentWidget(self.latex_editor_tab)
        else:
            self._doc_editor_modes[item_id] = "markdown"
            self.editor_tab.set_text(text)
            self.tabs.setCurrentWidget(self.editor_tab)

        self.inspector.load_item(self.project, item_id)
        self.context_dock.analyze_text(text)

        words = len(text.split()) if text else 0
        chars = len(text)
        if hasattr(self, 'stats_chip'):
            self.stats_chip.setText(f"{words:,} words • {chars:,} chars")

    def _on_binder_item_selected(self, item_id: str):
        self._open_document_by_id(item_id)

    def _on_binder_folder_selected(self, folder_id: str):
        if not self.project:
            return
        self.corkboard.set_folder(self.project, folder_id)
        self.outliner.populate(self.project, folder_id)
        self.tabs.setCurrentWidget(self.corkboard)

    def _on_corkboard_synopsis_changed(self, item_id: str, new_synopsis: str):
        if self.project and self.active_doc_id == item_id:
            self.inspector.load_item(self.project, item_id)

    def _on_outliner_item_changed(self, item_id: str, field: str, new_val: str):
        if not self.project or item_id not in self.project.items:
            return
        item = self.project.items[item_id]
        if self.active_doc_id == item_id:
            self.inspector.load_item(self.project, item.id)
        if field == "title":
            self.binder.load_project(self.project)

    def _on_editor_text_changed(self):
        if self.project and self.active_doc_id:
            txt = self.editor_tab.get_text()
            self._doc_editor_modes[self.active_doc_id] = "markdown"
            self._pending_save_doc_id = self.active_doc_id
            self._pending_save_text = txt
            self.save_debounce_timer.start(800)
            self.nlp_timer.start(1500)
            self._mark_modified()

            words = len(txt.split()) if txt else 0
            chars = len(txt)
            if hasattr(self, 'stats_chip'):
                self.stats_chip.setText(f"{words:,} words • {chars:,} chars")

    def _mark_modified(self):
        if self.project:
            self.project._dirty = True
            title = self.project.title or "Manuscript"
            self.setWindowTitle(f"Multi-Writer — {title}*")
            if hasattr(self, 'status_lbl'):
                self.status_lbl.setText("● Modified")
                self.status_lbl.setStyleSheet("color: #f59e0b; font-weight: 600; padding: 0 10px;")

    def _trigger_nlp_analysis(self):
        if self.active_doc_id and self.project:
            self.context_dock.analyze_text(self._get_active_document_text(self.active_doc_id))

    def _on_snapshot_restored(self, item_id: str):
        if item_id == self.active_doc_id and self.project:
            restored = self.project.get_text(item_id)
            if self._get_doc_editor_mode(item_id) == "latex":
                self.latex_editor_tab.set_text(restored)
            else:
                self.editor_tab.set_text(restored)

    def _compare_snapshot_with_current(self, item_id: str, snap_text: str, current_text: str):
        self.diff_tab.set_diff(snap_text, current_text, original_title="Snapshot Version", revised_title="Current Draft")
        self.tabs.setCurrentWidget(self.diff_tab)

    def show_citation_picker(self):
        diag = CitationPickerDialog(self.ref_manager, self)
        diag.citation_selected.connect(self._insert_citation_text)
        diag.exec()

    def _insert_citation_text(self, citation_str: str):
        if self.tabs.currentWidget() == self.latex_editor_tab:
            clean_key = re.sub(r'^[\[@]*(.*?)[\]]*$', r'\1', citation_str.strip())
            self.latex_editor_tab.insert_text_at_cursor(f"\\cite{{{clean_key}}}")
            self.tabs.setCurrentWidget(self.latex_editor_tab)
        else:
            self.editor_tab.insert_text_at_cursor(citation_str)
            self.tabs.setCurrentWidget(self.editor_tab)

    def _on_latex_text_changed(self):
        if self.project and self.active_doc_id:
            txt = self.latex_editor_tab.get_text()
            self._doc_editor_modes[self.active_doc_id] = "latex"
            self._pending_save_doc_id = self.active_doc_id
            self._pending_save_text = txt
            self.save_debounce_timer.start(800)
            self._mark_modified()

    def _transfer_to_latex(self, md_text: str):
        """Converts Markdown manuscript into Overleaf LaTeX and opens LaTeX Editor tab."""
        title = self.project.title if self.project else "Manuscript"
        author = self.project.author if self.project else "Author"
        tex_content = ManuscriptExporter.export_latex(
            content=md_text,
            title=title,
            author=author,
            ref_manager=self.ref_manager
        )
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "latex"
        self.latex_editor_tab.set_text(tex_content)
        self.tabs.setCurrentWidget(self.latex_editor_tab)
        if hasattr(self, 'status_lbl'):
            self.status_lbl.setText("● Converted to Overleaf LaTeX")
            self.status_lbl.setStyleSheet("color: #38bdf8; font-weight: 600; padding: 0 10px;")

    def _transfer_to_markdown(self, latex_text: str):
        """Converts Overleaf LaTeX manuscript into Markdown and opens Markdown Editor tab."""
        parsed = ManuscriptExporter.import_latex(latex_text)
        md_content = parsed.get("content", "")
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "markdown"
        self.editor_tab.set_text(md_content)
        self.tabs.setCurrentWidget(self.editor_tab)
        if hasattr(self, 'status_lbl'):
            self.status_lbl.setText("● Converted to Markdown")
            self.status_lbl.setStyleSheet("color: #38bdf8; font-weight: 600; padding: 0 10px;")

    def _insert_data_to_markdown_editor(self, text: str):
        if hasattr(self, 'editor_tab') and self.editor_tab:
            self.editor_tab.insert_text_at_cursor(text)
            self.tabs.setCurrentWidget(self.editor_tab)

    def _insert_data_to_latex_editor(self, text: str):
        if hasattr(self, 'latex_editor_tab') and self.latex_editor_tab:
            self.latex_editor_tab.insert_text_at_cursor(text)
            self.tabs.setCurrentWidget(self.latex_editor_tab)

    def _insert_data_to_docx_editor(self, text: str):
        if hasattr(self, 'docx_tab') and self.docx_tab:
            if hasattr(self.docx_tab, 'editor') and hasattr(self.docx_tab.editor, 'textCursor'):
                self.docx_tab.editor.textCursor().insertText(text)
            self.tabs.setCurrentWidget(self.docx_tab)

    def _open_dataset_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Spreadsheet / Dataset",
            "",
            "Spreadsheets & Data (*.csv *.tsv *.xlsx *.xls *.txt);;All Files (*)"
        )
        if file_path:
            self.data_studio_tab.load_file(file_path)
            self.tabs.setCurrentWidget(self.data_studio_tab)

    def _import_ywriter_project(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import yWriter Project",
            "",
            "yWriter Projects (*.yw7 *.yw8);;XML Files (*.xml);;All Files (*)"
        )
        if not file_path:
            return
        target_dir = QFileDialog.getExistingDirectory(self, "Select Directory for Imported Project")
        if not target_dir:
            return
        try:
            proj = YWriterIO.import_from_xml(file_path, target_dir)
            self.open_project(target_dir)
            QMessageBox.information(self, "yWriter Import", f"Successfully imported '{proj.title}' from yWriter!")
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Failed to import yWriter project: {str(e)}")

    def _export_ywriter_project(self):
        if not self.project:
            QMessageBox.warning(self, "yWriter Export", "No active manuscript project loaded to export.")
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export to yWriter 7/8",
            f"{self.project.title.lower().replace(' ', '_')}.yw7",
            "yWriter 7 Project (*.yw7);;yWriter 8 Project (*.yw8)"
        )
        if not file_path:
            return
        try:
            version = "yw8" if file_path.endswith(".yw8") else "yw7"
            YWriterIO.export_to_file(self.project, file_path, version=version)
            QMessageBox.information(self, "yWriter Export", f"Successfully exported project to {os.path.basename(file_path)}!")
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Failed to export yWriter project: {str(e)}")

    def _import_docx_to_binder(self, title: str, text: str):
        if not self.project:
            return
        folder_id = None
        for i_id, item in self.project.items.items():
            if item.title in ["Manuscript", "Paper Draft", "Draft"]:
                folder_id = i_id
                break
        doc = self.project.add_item(title, item_type="text", parent_id=folder_id)
        self.project.save_text(doc.id, text)
        self.project.save()
        self.binder.load_project(self.project)
        self._open_document_by_id(doc.id)

    def _take_quick_snapshot(self):
        if not self.project or not self.active_doc_id:
            return
        self._flush_pending_doc_write()
        note, ok = QInputDialog.getText(self, "Document Snapshot", "Version Note:")
        if ok:
            self.project.take_snapshot(self.active_doc_id, note=note)
            self.inspector.load_item(self.project, self.active_doc_id)

    def _check_grammar(self):
        text = self._get_active_document_text()
        report = self.grammar_checker.generate_manuscript_report(text)
        issues = self.grammar_checker.check(text)
        if not issues:
            QMessageBox.information(self, "Manuscript Quality Report", 
                                    "✅ Clean draft!\nClarity Score: 100/100\nNo grammatical, stylistic, or wordiness issues detected.")
            return

        cat_str = ", ".join(f"{k}: {v}" for k, v in report.get("category_breakdown", {}).items())
        msg_lines = [
            f"📊 Manuscript Clarity Score: {report['clarity_score']}/100",
            f"Breakdown: {cat_str}\n",
            f"Top Suggestions ({len(issues)} total):"
        ]
        for i, issue in enumerate(issues[:8], 1):
            sug = f" ➔ '{', '.join(issue.replacements)}'" if issue.replacements else ""
            msg_lines.append(f"{i}. [{issue.category}] {issue.message}{sug}")

        QMessageBox.information(self, "ProWritingAid / Grammarly Style Report", "\n".join(msg_lines))

    def _request_ai_review(self):
        self.assistant_dock.request_review(self._get_active_document_text())
        self.assistant_dock.raise_()

    def _prompt_new_project(self, template: str):
        path = QFileDialog.getExistingDirectory(self, f"Select Directory for New {template.capitalize()} Project")
        if path:
            title, ok = QInputDialog.getText(self, "Project Title", "Manuscript Title:", text="New Manuscript")
            if ok and title:
                self.create_new_project(path, title=title, template=template)

    def _prompt_open_project(self):
        path = QFileDialog.getExistingDirectory(self, "Open Multi-Writer Project Directory")
        if path:
            self.open_project(path)

    def _import_overleaf_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Overleaf Project Archive", "", "ZIP Archives (*.zip);;All Files (*)")
        if path:
            try:
                res = ManuscriptExporter.import_overleaf_package(path, ref_manager=self.ref_manager)
                if self.project:
                    self.project.title = res["title"]
                    if res.get("author"):
                        self.project.author = res["author"]
                    if self.active_doc_id and self.active_doc_id in self.project.items:
                        doc_item = self.project.items[self.active_doc_id]
                        doc_item.title = res["title"]
                        self.project.save_text(self.active_doc_id, res["content"])
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
                self.ref_tab._refresh_table()
                self._mark_modified()
                QMessageBox.information(
                    self, "Overleaf Import Complete",
                    f"Successfully loaded '{res['title']}' from Overleaf!\n"
                    f"Imported {res['references_imported']} references into project library."
                )
            except Exception as e:
                QMessageBox.critical(self, "Import Failed", f"Could not load Overleaf package:\n{e}")

    def _import_latex_doc(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import LaTeX Document", "", "LaTeX Files (*.tex);;All Files (*)")
        if path:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    raw_latex = f.read()
                res = ManuscriptExporter.import_latex(raw_latex)
                if self.project:
                    self.project.title = res["title"]
                    if res.get("author"):
                        self.project.author = res["author"]
                    if self.active_doc_id and self.active_doc_id in self.project.items:
                        doc_item = self.project.items[self.active_doc_id]
                        doc_item.title = res["title"]
                        self.project.save_text(self.active_doc_id, res["content"])
                    self.binder.load_project(self.project)
                self.editor_tab.set_text(res["content"])
                self._mark_modified()
                QMessageBox.information(
                    self, "LaTeX Import Complete",
                    f"Successfully loaded manuscript from:\n{path}"
                )
            except Exception as e:
                QMessageBox.critical(self, "Import Failed", f"Could not parse LaTeX file:\n{e}")

    def _import_reference_library(self):
        self.ref_tab._import_library()

    def _export_overleaf_zip(self):
        if not self.project: return
        path, _ = QFileDialog.getSaveFileName(self, "Export Overleaf Project Package", f"{self.project.title}_overleaf.zip", "ZIP Archives (*.zip)")
        if path:
            is_latex = (self.tabs.currentWidget() == self.latex_editor_tab
                        or self._get_doc_editor_mode(self.active_doc_id) == "latex")
            text = self.latex_editor_tab.get_text() if is_latex else self.editor_tab.get_text()
            ManuscriptExporter.export_overleaf_package(text, path, title=self.project.title, author=self.project.author, ref_manager=self.ref_manager)
            QMessageBox.information(self, "Overleaf Package Exported", f"Ready-to-upload Overleaf package created at:\n{path}")

    def _compile_latex_source_to_docx(self, latex_text: str, output_docx: str) -> str:
        """Compiles LaTeX source to native OpenXML .docx using multiwriter.compiler.compile_overleaf_docx."""
        from multiwriter.compiler import compile_overleaf_docx

        with tempfile.TemporaryDirectory(prefix="multiwriter_gui_docx_") as tmp_dir:
            tex_path = os.path.join(tmp_dir, "main.tex")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(latex_text)
            bib_path = None
            if self.ref_manager and self.ref_manager.references:
                bib_path = os.path.join(tmp_dir, "references.bib")
                try:
                    self.ref_manager.export_bibtex(bib_path)
                except Exception:
                    bib_path = None
            compile_overleaf_docx(
                source_path=tex_path,
                output_docx=output_docx,
                extra_bib=bib_path,
                title_override=self.project.title if self.project else None,
            )
        return output_docx

    def _export_overleaf_to_docx(self):
        """Compiles an Overleaf .zip archive or .tex file directly into native OpenXML .docx."""
        from multiwriter.compiler import compile_overleaf_docx

        source_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Overleaf Archive (.zip) or LaTeX Source (.tex)",
            "",
            "Overleaf / LaTeX (*.zip *.tex);;All Files (*)"
        )
        if not source_path:
            return
        default_out = os.path.splitext(os.path.basename(source_path))[0] + ".docx"
        out_path, _ = QFileDialog.getSaveFileName(self, "Save Compiled Word Document", default_out, "Word Documents (*.docx)")
        if not out_path:
            return
        try:
            compile_overleaf_docx(source_path=source_path, output_docx=out_path)
            QMessageBox.information(self, "Overleaf → DOCX Complete", f"Successfully compiled OpenXML Word document:\n{out_path}")
        except Exception as e:
            QMessageBox.critical(self, "Compilation Error", f"Failed to compile Overleaf source to DOCX:\n{e}")

    def _export_docx(self):
        if not self.project: return
        path, _ = QFileDialog.getSaveFileName(self, "Export Word Document", f"{self.project.title}.docx", "Word Documents (*.docx)")
        if path:
            is_latex = (self.tabs.currentWidget() == self.latex_editor_tab
                        or self._get_doc_editor_mode(self.active_doc_id) == "latex")
            if is_latex:
                latex_text = self.latex_editor_tab.get_text()
                try:
                    saved_path = self._compile_latex_source_to_docx(latex_text, path)
                except Exception:
                    # Fallback if python-docx/multiwriter dependency unavailable
                    md_fallback = ManuscriptExporter.import_latex(latex_text).get("content", "")
                    saved_path = ManuscriptExporter.export_docx(md_fallback, path, title=self.project.title, author=self.project.author)
            else:
                text = self.editor_tab.get_text()
                saved_path = ManuscriptExporter.export_docx(text, path, title=self.project.title, author=self.project.author)
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{saved_path}")

    def _export_latex(self):
        if not self.project: return
        path, _ = QFileDialog.getSaveFileName(self, "Export Overleaf LaTeX Document", f"{self.project.title}.tex", "LaTeX Files (*.tex)")
        if path:
            is_latex = (self.tabs.currentWidget() == self.latex_editor_tab
                        or self._get_doc_editor_mode(self.active_doc_id) == "latex")
            if is_latex:
                text = self.latex_editor_tab.get_text()
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                if self.ref_manager and self.ref_manager.references:
                    target_bib = os.path.join(os.path.dirname(path), "references.bib")
                    try:
                        self.ref_manager.export_bibtex(target_bib)
                    except Exception:
                        pass
            else:
                text = self.editor_tab.get_text()
                ManuscriptExporter.export_latex(text, path, title=self.project.title, author=self.project.author, ref_manager=self.ref_manager)
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{path}")

    def _export_markdown(self):
        if not self.project: return
        path, _ = QFileDialog.getSaveFileName(self, "Export Markdown Document", f"{self.project.title}.md", "Markdown (*.md)")
        if path:
            is_latex = (self.tabs.currentWidget() == self.latex_editor_tab
                        or self._get_doc_editor_mode(self.active_doc_id) == "latex")
            text = (ManuscriptExporter.import_latex(self.latex_editor_tab.get_text())["content"]
                    if is_latex
                    else self.editor_tab.get_text())
            ManuscriptExporter.export_markdown(text, path)
            QMessageBox.information(self, "Exported", f"Successfully exported to:\n{path}")

    def toggle_focus_mode(self):
        self.is_focus_mode = not self.is_focus_mode
        self.binder.setVisible(not self.is_focus_mode)
        self.inspector.setVisible(not self.is_focus_mode)
        self.context_dock.setVisible(not self.is_focus_mode)
        self.assistant_dock.setVisible(not self.is_focus_mode)
        if hasattr(self, "asset_shelf") and self.asset_shelf:
            self.asset_shelf.setVisible(not self.is_focus_mode)
        if self.is_focus_mode:
            self.showFullScreen()
        else:
            self.showNormal()

    def toggle_theme(self):
        self.is_dark_theme = not self.is_dark_theme
        self.apply_theme(self.is_dark_theme)

    def apply_theme(self, dark: bool):
        self.is_dark_theme = dark
        app = QApplication.instance()
        if app:
            app.setStyleSheet(DARK_THEME if dark else LIGHT_THEME)

    def _on_auto_save_timer(self):
        if self.project and self.active_doc_id:
            journal = CrashRecoveryJournal(self.project.root_dir)
            active_item = self.project.items.get(self.active_doc_id)
            title = active_item.title if active_item else "Document"
            current_text = self._get_active_document_text(self.active_doc_id)
            journal.record_dirty_draft(self.active_doc_id, title, current_text)


    def _check_recovery(self):
        if not self.project:
            return
        journal = CrashRecoveryJournal(self.project.root_dir)
        if journal.has_pending_recovery():
            drafts = journal.get_recoverable_drafts()
            msg = f"Multi-Writer detected {len(drafts)} unsaved document(s) from a previous session.\nWould you like to recover your unsaved drafts?"
            resp = QMessageBox.question(self, "Crash Recovery Available", msg,
                                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if resp == QMessageBox.StandardButton.Yes:
                for doc_id, data in drafts.items():
                    if doc_id in self.project.items:
                        self.project.save_text(doc_id, data["content"])
                journal.clear_all()
                if self.active_doc_id in drafts:
                    recovered_text = drafts[self.active_doc_id]["content"]
                    if self._get_doc_editor_mode(self.active_doc_id) == "latex":
                        self.latex_editor_tab.set_text(recovered_text)
                    else:
                        self.editor_tab.set_text(recovered_text)
                QMessageBox.information(self, "Recovered", "Drafts successfully restored!")
            else:
                journal.clear_all()

    def _export_encrypted_vault(self):
        if not self.project:
            return
        password, ok = QInputDialog.getText(self, "Encrypt Project Vault", "Enter Vault Password (AES-256):", QLineEdit.EchoMode.Password)
        if not ok or not password:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Encrypted Vault", f"{self.project.title}.mwvault", "Multi-Writer Vault (*.mwvault)")
        if path:
            try:
                self.save_project()
                VaultEncryption.export_project_to_vault(self.project.root_dir, password, path)
                QMessageBox.information(self, "Vault Created", f"Project successfully encrypted and saved to:\n{path}")
            except Exception as e:
                QMessageBox.critical(self, "Vault Error", f"Failed to encrypt vault:\n{e}")

    def _import_encrypted_vault(self):
        vault_path, _ = QFileDialog.getOpenFileName(self, "Open Encrypted Vault", "", "Multi-Writer Vault (*.mwvault)")
        if not vault_path:
            return
        password, ok = QInputDialog.getText(self, "Decrypt Project Vault", "Enter Vault Password:", QLineEdit.EchoMode.Password)
        if not ok or not password:
            return
        dest_dir = QFileDialog.getExistingDirectory(self, "Select Directory to Restore Project Into")
        if not dest_dir:
            return
        try:
            VaultEncryption.import_vault_to_project(vault_path, password, dest_dir)
            self.open_project(dest_dir)
            QMessageBox.information(self, "Vault Decrypted", "Project successfully decrypted and opened!")
        except SecurityError as se:
            QMessageBox.critical(self, "Access Denied", str(se))
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to open vault:\n{e}")

    def closeEvent(self, event):
        if self.project:
            self._flush_pending_doc_write()
            has_unsaved = getattr(self.project, "_dirty", False) or getattr(
                getattr(self, "data_studio_tab", None), "_is_dirty", False
            )
            if has_unsaved:
                reply = QMessageBox.question(
                    self, "Unsaved Changes",
                    "You have unsaved changes in your manuscript or dataset. Do you want to save before closing?",
                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel
                )
                if reply == QMessageBox.StandardButton.Save:
                    self.save_project()
                elif reply == QMessageBox.StandardButton.Cancel:
                    event.ignore()
                    return
            journal = CrashRecoveryJournal(self.project.root_dir)
            journal.clear_all()
        super().closeEvent(event)
