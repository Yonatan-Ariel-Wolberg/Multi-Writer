"""
Multi-Writer — Cross-Editor Template Gallery Dialog (Document, Table & Figure Presets)
======================================================================
Module:       multi_writer.ui.template_gallery_dialog
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: multi_writer.core.template_library, multi_writer.ui.{headless_qt,theme}

Purpose:
    Provides the unified 3-tab modal `TemplateGalleryDialog` covering:
    1. Document Templates (35+ structured templates across Journals & Academic,
       Technical Writing & Manuals, Fiction & Screenwriting, Non-Fiction & Books,
       and Professional & Correspondence) with live search, category filter,
       format preview switcher (Markdown / Word, LaTeX, Scrivener Binder),
       synchronized active-document apply, and New Project scaffolding.
    2. Table Templates (7 publication presets: Booktabs, ThreePartTable, Longtable,
       TabularX, SidewaysTable, Clinical Table 1, Comparison Matrix) with
       LaTeX / Markdown preview and one-click insertion.
    3. Figure Templates (7 publication presets: Single, 1x2, 1x3, 2x2, figure*,
       wrapfigure, sidewaysfigure) with LaTeX / Markdown preview and insertion.

Key Invariants & Design Notes:
    - Full 3-theme parity (Warm Paper Light, Midnight Slate Dark, Book Sepia)
      via `get_theme_tokens(dark=..., mode=...)`.
    - All `QPushButton.clicked` lambdas accept `_checked=False` for real PySide6
      signal-signature safety.
    - Dual-mode compatible with real PySide6/PyQt6 and `headless_qt` stubs.
    - Zero silent `except ...: pass` handlers.
"""

from typing import Any, Dict, List, Optional

from ..core.logging_utils import get_logger, log_suppressed
from ..core.template_library import (
    DocumentTemplate,
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from .headless_qt import (
    QT_AVAILABLE,
    Qt,
    QtGui,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from .theme import get_theme_tokens, normalize_theme_mode

_logger = get_logger("ui.template_gallery_dialog")


def _apply_monospace_font(widget: Any, pt_size: int = 10) -> None:
    """Apply a clean monospace font to a preview text widget when QtGui is available."""
    if not QT_AVAILABLE or QtGui is None or not hasattr(widget, "setFont"):
        return
    qfont_cls = getattr(QtGui, "QFont", None)
    if qfont_cls is None:
        return
    try:
        font = qfont_cls("Consolas", int(pt_size))
        style_hint = getattr(qfont_cls, "StyleHint", None)
        if style_hint is not None and hasattr(style_hint, "Monospace"):
            font.setStyleHint(style_hint.Monospace)
        widget.setFont(font)
    except Exception as exc:
        log_suppressed(_logger, "Could not apply monospace font to template preview", exc)


def _format_binder_tree(nodes: List[Dict[str, Any]], indent: int = 0) -> str:
    """Render a template's Scrivener Binder structure into a readable indented outline."""
    lines: List[str] = []
    pad = "  " * indent
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        title = str(node.get("title", "Untitled"))
        ntype = str(node.get("type", "text")).lower()
        glyph = "📁" if ntype == "folder" else "📄"
        content = str(node.get("content", "") or "").strip()
        preview_snip = ""
        if content:
            first_line = next((ln.strip() for ln in content.splitlines() if ln.strip()), "")
            if first_line:
                preview_snip = f"  —  {first_line[:72]}"
        lines.append(f"{pad}{glyph} {title}{preview_snip}")
        children = node.get("children") or []
        if isinstance(children, list) and children:
            lines.append(_format_binder_tree(children, indent=indent + 1))
    return "\n".join(line for line in lines if line)


class TemplateGalleryDialog(QDialog):
    """Unified 3-tab Cross-Editor Template Gallery (Document, Table & Figure Templates)."""

    PREVIEW_FORMAT_MARKDOWN = "Markdown / Word"
    PREVIEW_FORMAT_LATEX = "LaTeX"
    PREVIEW_FORMAT_SCRIVENER = "Scrivener Binder"

    def __init__(
        self,
        *,
        initial_tab: int = 0,
        default_format: str = "markdown",
        dark: bool = False,
        mode: Optional[str] = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self._theme_mode: str = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme: bool = (self._theme_mode == "dark")
        self._default_format: str = "latex" if str(default_format or "").strip().lower() == "latex" else "markdown"

        # Selection state populated on accept
        self.selected_action: Optional[str] = None
        self.selected_kind: Optional[str] = None
        self.selected_template_id: Optional[str] = None
        self.selected_format: str = self._default_format

        # Backing lists for deterministic headless & Qt lookup
        self._filtered_doc_templates: List[DocumentTemplate] = []
        self._table_templates: List[Dict[str, str]] = list(TableTemplateGallery.get_all())
        self._figure_templates: List[Dict[str, str]] = list(FigureTemplateGallery.get_all())
        self._current_doc_template: Optional[DocumentTemplate] = None
        self._current_table_template: Optional[Dict[str, str]] = None
        self._current_figure_template: Optional[Dict[str, str]] = None

        self.setWindowTitle("Multi-Writer — Cross-Editor Template Library")
        self.resize(940, 640)

        self._init_ui()
        self._populate_table_templates()
        self._populate_figure_templates()
        self.filter_document_templates("", "All")

        tab_idx = max(0, min(2, int(initial_tab or 0)))
        self.tabs.setCurrentIndex(tab_idx)
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        self.lbl_header = QLabel("<b>Cross-Editor Template Library</b> — Synced across Markdown, LaTeX, Word & Scrivener")
        root.addWidget(self.lbl_header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_document_templates_tab(), "Document Templates")
        self.tabs.addTab(self._build_table_templates_tab(), "Table Templates")
        self.tabs.addTab(self._build_figure_templates_tab(), "Figure Templates")
        root.addWidget(self.tabs, 1)

    def _build_document_templates_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Filter & search bar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(QLabel("Category:"))

        self.cb_category = QComboBox()
        self.cb_category.addItem("All", "All")
        for cat in TemplateLibrary.get_categories():
            self.cb_category.addItem(cat, cat)
        self.cb_category.currentIndexChanged.connect(lambda _idx=0: self._on_doc_filter_changed())
        filter_row.addWidget(self.cb_category)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Search journals, manuals, fiction, CV, cover letter, tags...")
        if hasattr(self.txt_search, "setClearButtonEnabled"):
            self.txt_search.setClearButtonEnabled(True)
        self.txt_search.textChanged.connect(lambda _txt="": self._on_doc_filter_changed())
        filter_row.addWidget(self.txt_search, 1)

        self.lbl_doc_count = QLabel("")
        filter_row.addWidget(self.lbl_doc_count)
        layout.addLayout(filter_row)

        # Split pane: template list | metadata & format preview
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.doc_list = QListWidget()
        if hasattr(self.doc_list, "currentRowChanged"):
            self.doc_list.currentRowChanged.connect(self._on_doc_row_changed)
        self.doc_list.itemClicked.connect(lambda _it=None: self._on_doc_row_changed(self.doc_list.currentRow()))
        self.doc_list.itemDoubleClicked.connect(lambda _it=None: self._choose_apply_document())
        splitter.addWidget(self.doc_list)

        detail_panel = QWidget()
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.setSpacing(6)

        self.lbl_doc_title = QLabel("<b>Select a template</b>")
        detail_layout.addWidget(self.lbl_doc_title)

        self.lbl_doc_meta = QLabel("")
        if hasattr(self.lbl_doc_meta, "setWordWrap"):
            self.lbl_doc_meta.setWordWrap(True)
        detail_layout.addWidget(self.lbl_doc_meta)

        self.lbl_doc_desc = QLabel("")
        if hasattr(self.lbl_doc_desc, "setWordWrap"):
            self.lbl_doc_desc.setWordWrap(True)
        detail_layout.addWidget(self.lbl_doc_desc)

        preview_bar = QHBoxLayout()
        preview_bar.addWidget(QLabel("Preview Format:"))
        self.cb_doc_preview_format = QComboBox()
        self.cb_doc_preview_format.addItem(self.PREVIEW_FORMAT_MARKDOWN, "markdown")
        self.cb_doc_preview_format.addItem(self.PREVIEW_FORMAT_LATEX, "latex")
        self.cb_doc_preview_format.addItem(self.PREVIEW_FORMAT_SCRIVENER, "scrivener")
        if self._default_format == "latex":
            self.cb_doc_preview_format.setCurrentIndex(1)
        self.cb_doc_preview_format.currentIndexChanged.connect(lambda _idx=0: self._refresh_doc_preview())
        preview_bar.addWidget(self.cb_doc_preview_format)
        preview_bar.addStretch(1)
        detail_layout.addLayout(preview_bar)

        self.txt_doc_preview = QPlainTextEdit()
        self.txt_doc_preview.setReadOnly(True)
        _apply_monospace_font(self.txt_doc_preview, 10)
        detail_layout.addWidget(self.txt_doc_preview, 1)

        splitter.addWidget(detail_panel)
        splitter.setSizes([310, 590])
        layout.addWidget(splitter, 1)

        # Action row
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel_doc = QPushButton("Close")
        self.btn_cancel_doc.setProperty("variant", "subtle")
        self.btn_cancel_doc.clicked.connect(lambda _checked=False: self.reject())
        btn_row.addWidget(self.btn_cancel_doc)

        self.btn_new_project = QPushButton("New Project From Template")
        self.btn_new_project.clicked.connect(lambda _checked=False: self._choose_new_project())
        btn_row.addWidget(self.btn_new_project)

        self.btn_apply_doc = QPushButton("Insert / Apply to Active Document (Synced)")
        self.btn_apply_doc.setProperty("variant", "primary")
        self.btn_apply_doc.clicked.connect(lambda _checked=False: self._choose_apply_document())
        btn_row.addWidget(self.btn_apply_doc)

        layout.addLayout(btn_row)
        return tab

    def _build_table_templates_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table_list = QListWidget()
        if hasattr(self.table_list, "currentRowChanged"):
            self.table_list.currentRowChanged.connect(self._on_table_row_changed)
        self.table_list.itemClicked.connect(lambda _it=None: self._on_table_row_changed(self.table_list.currentRow()))
        self.table_list.itemDoubleClicked.connect(lambda _it=None: self._choose_insert_table())
        splitter.addWidget(self.table_list)

        detail_panel = QWidget()
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.setSpacing(6)

        self.lbl_table_title = QLabel("<b>Select a Table Template</b>")
        detail_layout.addWidget(self.lbl_table_title)

        self.lbl_table_desc = QLabel("")
        if hasattr(self.lbl_table_desc, "setWordWrap"):
            self.lbl_table_desc.setWordWrap(True)
        detail_layout.addWidget(self.lbl_table_desc)

        self.lbl_table_packages = QLabel("")
        if hasattr(self.lbl_table_packages, "setWordWrap"):
            self.lbl_table_packages.setWordWrap(True)
        detail_layout.addWidget(self.lbl_table_packages)

        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Snippet Format:"))
        self.cb_table_preview_format = QComboBox()
        self.cb_table_preview_format.addItem("LaTeX", "latex")
        self.cb_table_preview_format.addItem("Markdown", "markdown")
        self.cb_table_preview_format.setCurrentIndex(0 if self._default_format == "latex" else 1)
        self.cb_table_preview_format.currentIndexChanged.connect(lambda _idx=0: self._refresh_table_preview())
        fmt_row.addWidget(self.cb_table_preview_format)
        fmt_row.addStretch(1)
        detail_layout.addLayout(fmt_row)

        self.txt_table_preview = QPlainTextEdit()
        self.txt_table_preview.setReadOnly(True)
        _apply_monospace_font(self.txt_table_preview, 10)
        detail_layout.addWidget(self.txt_table_preview, 1)

        splitter.addWidget(detail_panel)
        splitter.setSizes([290, 610])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel_table = QPushButton("Close")
        self.btn_cancel_table.setProperty("variant", "subtle")
        self.btn_cancel_table.clicked.connect(lambda _checked=False: self.reject())
        btn_row.addWidget(self.btn_cancel_table)

        self.btn_insert_table = QPushButton("Insert Table Template")
        self.btn_insert_table.setProperty("variant", "primary")
        self.btn_insert_table.clicked.connect(lambda _checked=False: self._choose_insert_table())
        btn_row.addWidget(self.btn_insert_table)

        layout.addLayout(btn_row)
        return tab

    def _build_figure_templates_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.figure_list = QListWidget()
        if hasattr(self.figure_list, "currentRowChanged"):
            self.figure_list.currentRowChanged.connect(self._on_figure_row_changed)
        self.figure_list.itemClicked.connect(lambda _it=None: self._on_figure_row_changed(self.figure_list.currentRow()))
        self.figure_list.itemDoubleClicked.connect(lambda _it=None: self._choose_insert_figure())
        splitter.addWidget(self.figure_list)

        detail_panel = QWidget()
        detail_layout = QVBoxLayout(detail_panel)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.setSpacing(6)

        self.lbl_figure_title = QLabel("<b>Select a Figure Template</b>")
        detail_layout.addWidget(self.lbl_figure_title)

        self.lbl_figure_desc = QLabel("")
        if hasattr(self.lbl_figure_desc, "setWordWrap"):
            self.lbl_figure_desc.setWordWrap(True)
        detail_layout.addWidget(self.lbl_figure_desc)

        self.lbl_figure_packages = QLabel("")
        if hasattr(self.lbl_figure_packages, "setWordWrap"):
            self.lbl_figure_packages.setWordWrap(True)
        detail_layout.addWidget(self.lbl_figure_packages)

        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Snippet Format:"))
        self.cb_figure_preview_format = QComboBox()
        self.cb_figure_preview_format.addItem("LaTeX", "latex")
        self.cb_figure_preview_format.addItem("Markdown", "markdown")
        self.cb_figure_preview_format.setCurrentIndex(0 if self._default_format == "latex" else 1)
        self.cb_figure_preview_format.currentIndexChanged.connect(lambda _idx=0: self._refresh_figure_preview())
        fmt_row.addWidget(self.cb_figure_preview_format)
        fmt_row.addStretch(1)
        detail_layout.addLayout(fmt_row)

        self.txt_figure_preview = QPlainTextEdit()
        self.txt_figure_preview.setReadOnly(True)
        _apply_monospace_font(self.txt_figure_preview, 10)
        detail_layout.addWidget(self.txt_figure_preview, 1)

        splitter.addWidget(detail_panel)
        splitter.setSizes([290, 610])
        layout.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_cancel_figure = QPushButton("Close")
        self.btn_cancel_figure.setProperty("variant", "subtle")
        self.btn_cancel_figure.clicked.connect(lambda _checked=False: self.reject())
        btn_row.addWidget(self.btn_cancel_figure)

        self.btn_insert_figure = QPushButton("Insert Figure Template")
        self.btn_insert_figure.setProperty("variant", "primary")
        self.btn_insert_figure.clicked.connect(lambda _checked=False: self._choose_insert_figure())
        btn_row.addWidget(self.btn_insert_figure)

        layout.addLayout(btn_row)
        return tab

    # ------------------------------------------------------------------
    # Document Templates Filtering, Selection & Preview
    # ------------------------------------------------------------------

    def _on_doc_filter_changed(self) -> None:
        cat_data = self.cb_category.currentData() if hasattr(self.cb_category, "currentData") else None
        category = str(cat_data or self.cb_category.currentText() or "All")
        query = self.txt_search.text() if hasattr(self.txt_search, "text") else ""
        self.filter_document_templates(query=query, category=category)

    def filter_document_templates(
        self,
        query: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[DocumentTemplate]:
        """Filter the Document Templates list by live search query and category."""
        q = str(self.txt_search.text() if query is None else query).strip()
        if category is None:
            cat_data = self.cb_category.currentData() if hasattr(self.cb_category, "currentData") else None
            cat = str(cat_data or self.cb_category.currentText() or "All")
        else:
            cat = str(category).strip() or "All"
            idx = self.cb_category.findData(cat)
            if idx < 0:
                idx = self.cb_category.findText(cat)
            if idx >= 0 and self.cb_category.currentIndex() != idx:
                prev = self.cb_category.blockSignals(True)
                try:
                    self.cb_category.setCurrentIndex(idx)
                finally:
                    self.cb_category.blockSignals(prev)

        if query is not None and self.txt_search.text() != q:
            prev = self.txt_search.blockSignals(True)
            try:
                self.txt_search.setText(q)
            finally:
                self.txt_search.blockSignals(prev)

        effective_cat = None if cat.lower() == "all" else cat
        if q:
            matches = TemplateLibrary.search(q, category=effective_cat)
        elif effective_cat:
            matches = TemplateLibrary.get_by_category(effective_cat)
        else:
            matches = TemplateLibrary.get_all_templates()

        self._filtered_doc_templates = list(matches)
        self.doc_list.clear()
        for tmpl in self._filtered_doc_templates:
            tag_preview = ", ".join(tmpl.tags[:3])
            label = f"{tmpl.name}  [{tmpl.subcategory}]" if tmpl.subcategory else tmpl.name
            item = QListWidgetItem(label)
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, tmpl.id)
                if hasattr(Qt.ItemDataRole, "ToolTipRole"):
                    item.setData(Qt.ItemDataRole.ToolTipRole, f"{tmpl.description}\nTags: {tag_preview}")
            self.doc_list.addItem(item)

        total = len(TemplateLibrary.get_all_templates())
        shown = len(self._filtered_doc_templates)
        self.lbl_doc_count.setText(f"{shown} of {total} templates")

        if self._filtered_doc_templates:
            self.doc_list.setCurrentRow(0)
            self._on_doc_row_changed(0)
        else:
            self._current_doc_template = None
            self.lbl_doc_title.setText("<b>No matching templates</b>")
            self.lbl_doc_meta.setText("")
            self.lbl_doc_desc.setText("Try clearing the search query or switching to 'All' categories.")
            self.txt_doc_preview.setPlainText("")

        return list(self._filtered_doc_templates)

    def select_document_template(self, template_id: str) -> bool:
        """Select a document template by ID (resetting filters if needed)."""
        tid = str(template_id or "").strip()
        for idx, tmpl in enumerate(self._filtered_doc_templates):
            if tmpl.id == tid:
                self.doc_list.setCurrentRow(idx)
                self._on_doc_row_changed(idx)
                return True
        self.filter_document_templates("", "All")
        for idx, tmpl in enumerate(self._filtered_doc_templates):
            if tmpl.id == tid:
                self.doc_list.setCurrentRow(idx)
                self._on_doc_row_changed(idx)
                return True
        return False

    def _on_doc_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._filtered_doc_templates):
            self._current_doc_template = None
            return
        tmpl = self._filtered_doc_templates[row]
        self._current_doc_template = tmpl
        self.lbl_doc_title.setText(f"<b>{tmpl.name}</b>")
        tags_str = ", ".join(tmpl.tags) if tmpl.tags else "general"
        self.lbl_doc_meta.setText(
            f"Category: {tmpl.category}  |  Subcategory: {tmpl.subcategory}  |  "
            f"Word Profile: {tmpl.word_style_profile}  |  Tags: {tags_str}"
        )
        self.lbl_doc_desc.setText(tmpl.description)
        self._refresh_doc_preview()

    def set_document_preview_format(self, fmt: str) -> str:
        """Switch Document preview format ('markdown', 'latex', 'scrivener', or display label)."""
        raw = str(fmt or "").strip().lower()
        target_idx = 0
        if "latex" in raw or raw == "tex":
            target_idx = 1
        elif "scriv" in raw or "binder" in raw:
            target_idx = 2
        self.cb_doc_preview_format.setCurrentIndex(target_idx)
        self._refresh_doc_preview()
        return self.txt_doc_preview.toPlainText()

    def _refresh_doc_preview(self) -> None:
        tmpl = self._current_doc_template
        if tmpl is None:
            self.txt_doc_preview.setPlainText("")
            return
        fmt_key = str(self.cb_doc_preview_format.currentData() or "markdown").lower()
        if fmt_key == "latex":
            text = TemplateLibrary.render_for_editor(tmpl.id, editor_mode="latex")
        elif fmt_key == "scrivener":
            tree = _format_binder_tree(tmpl.binder_structure)
            text = (
                f"# Scrivener Binder Structure — {tmpl.name}\n"
                f"# (Root Manuscript/Draft + Research + Trash always preserved)\n\n"
                f"{tree}"
            )
        else:
            text = TemplateLibrary.render_for_editor(tmpl.id, editor_mode="markdown")
        self.txt_doc_preview.setPlainText(text)

    def _choose_apply_document(self) -> bool:
        tmpl = self._current_doc_template
        if tmpl is None and self._filtered_doc_templates:
            tmpl = self._filtered_doc_templates[0]
        if tmpl is None:
            return False
        fmt_key = str(self.cb_doc_preview_format.currentData() or self._default_format).lower()
        self.selected_action = "apply"
        self.selected_kind = "document"
        self.selected_template_id = tmpl.id
        self.selected_format = "latex" if fmt_key == "latex" else "markdown"
        self.accept()
        return True

    def _choose_new_project(self) -> bool:
        tmpl = self._current_doc_template
        if tmpl is None and self._filtered_doc_templates:
            tmpl = self._filtered_doc_templates[0]
        if tmpl is None:
            return False
        self.selected_action = "new_project"
        self.selected_kind = "document"
        self.selected_template_id = tmpl.id
        self.selected_format = "scrivener"
        self.accept()
        return True

    # ------------------------------------------------------------------
    # Table Templates Tab
    # ------------------------------------------------------------------

    def _populate_table_templates(self) -> None:
        self._table_templates = list(TableTemplateGallery.get_all())
        self.table_list.clear()
        for entry in self._table_templates:
            item = QListWidgetItem(str(entry.get("name", entry.get("id", "Table"))))
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, entry.get("id"))
            self.table_list.addItem(item)
        if self._table_templates:
            self.table_list.setCurrentRow(0)
            self._on_table_row_changed(0)

    def select_table_template(self, template_id: str) -> bool:
        tid = str(template_id or "").strip()
        for idx, entry in enumerate(self._table_templates):
            if entry.get("id") == tid:
                self.table_list.setCurrentRow(idx)
                self._on_table_row_changed(idx)
                return True
        return False

    def _on_table_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._table_templates):
            self._current_table_template = None
            return
        entry = self._table_templates[row]
        self._current_table_template = entry
        self.lbl_table_title.setText(f"<b>{entry.get('name', '')}</b>")
        self.lbl_table_desc.setText(str(entry.get("description", "")))
        pkgs = str(entry.get("packages", "") or "").strip()
        self.lbl_table_packages.setText(f"LaTeX Packages: {pkgs}" if pkgs else "LaTeX Packages: standard")
        self._refresh_table_preview()

    def set_table_preview_format(self, fmt: str) -> str:
        target_idx = 0 if str(fmt or "").strip().lower() == "latex" else 1
        self.cb_table_preview_format.setCurrentIndex(target_idx)
        self._refresh_table_preview()
        return self.txt_table_preview.toPlainText()

    def _refresh_table_preview(self) -> None:
        entry = self._current_table_template
        if entry is None:
            self.txt_table_preview.setPlainText("")
            return
        fmt_key = str(self.cb_table_preview_format.currentData() or "latex").lower()
        code = TableTemplateGallery.get_template(str(entry.get("id", "")), fmt=fmt_key)
        self.txt_table_preview.setPlainText(code)

    def _choose_insert_table(self) -> bool:
        entry = self._current_table_template
        if entry is None and self._table_templates:
            entry = self._table_templates[0]
        if entry is None:
            return False
        fmt_key = str(self.cb_table_preview_format.currentData() or self._default_format).lower()
        self.selected_action = "insert_table"
        self.selected_kind = "table"
        self.selected_template_id = str(entry.get("id", ""))
        self.selected_format = "latex" if fmt_key == "latex" else "markdown"
        self.accept()
        return True

    # ------------------------------------------------------------------
    # Figure Templates Tab
    # ------------------------------------------------------------------

    def _populate_figure_templates(self) -> None:
        self._figure_templates = list(FigureTemplateGallery.get_all())
        self.figure_list.clear()
        for entry in self._figure_templates:
            item = QListWidgetItem(str(entry.get("name", entry.get("id", "Figure"))))
            if hasattr(item, "setData") and hasattr(Qt, "ItemDataRole"):
                item.setData(Qt.ItemDataRole.UserRole, entry.get("id"))
            self.figure_list.addItem(item)
        if self._figure_templates:
            self.figure_list.setCurrentRow(0)
            self._on_figure_row_changed(0)

    def select_figure_template(self, template_id: str) -> bool:
        tid = str(template_id or "").strip()
        for idx, entry in enumerate(self._figure_templates):
            if entry.get("id") == tid:
                self.figure_list.setCurrentRow(idx)
                self._on_figure_row_changed(idx)
                return True
        return False

    def _on_figure_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._figure_templates):
            self._current_figure_template = None
            return
        entry = self._figure_templates[row]
        self._current_figure_template = entry
        self.lbl_figure_title.setText(f"<b>{entry.get('name', '')}</b>")
        self.lbl_figure_desc.setText(str(entry.get("description", "")))
        pkgs = str(entry.get("packages", "") or "").strip()
        self.lbl_figure_packages.setText(f"LaTeX Packages: {pkgs}" if pkgs else "LaTeX Packages: graphicx")
        self._refresh_figure_preview()

    def set_figure_preview_format(self, fmt: str) -> str:
        target_idx = 0 if str(fmt or "").strip().lower() == "latex" else 1
        self.cb_figure_preview_format.setCurrentIndex(target_idx)
        self._refresh_figure_preview()
        return self.txt_figure_preview.toPlainText()

    def _refresh_figure_preview(self) -> None:
        entry = self._current_figure_template
        if entry is None:
            self.txt_figure_preview.setPlainText("")
            return
        fmt_key = str(self.cb_figure_preview_format.currentData() or "latex").lower()
        code = FigureTemplateGallery.get_template(str(entry.get("id", "")), fmt=fmt_key)
        self.txt_figure_preview.setPlainText(code)

    def _choose_insert_figure(self) -> bool:
        entry = self._current_figure_template
        if entry is None and self._figure_templates:
            entry = self._figure_templates[0]
        if entry is None:
            return False
        fmt_key = str(self.cb_figure_preview_format.currentData() or self._default_format).lower()
        self.selected_action = "insert_figure"
        self.selected_kind = "figure"
        self.selected_template_id = str(entry.get("id", ""))
        self.selected_format = "latex" if fmt_key == "latex" else "markdown"
        self.accept()
        return True

    # ------------------------------------------------------------------
    # Payload & 3-Theme Parity (Light / Dark / Book Sepia)
    # ------------------------------------------------------------------

    def get_selected_payload(self) -> Dict[str, Any]:
        """Return a structured summary of the user's selected template action."""
        return {
            "action": self.selected_action,
            "kind": self.selected_kind,
            "template_id": self.selected_template_id,
            "format": self.selected_format,
        }

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Apply Warm Paper (Light), Midnight Slate (Dark), or Book Sepia palette tokens."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(self._is_dark_theme, mode=self._theme_mode)

        self.setStyleSheet(
            f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
            f"QWidget {{ color: {t['text']}; }}"
            f"QLabel {{ color: {t['text']}; background: transparent; }}"
            f"QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 7px; "
            f"background-color: {t['bg']}; top: -1px; }}"
            f"QTabBar::tab {{ background-color: {t['surface_alt']}; color: {t['text_muted']}; "
            f"border: 1px solid {t['border']}; border-bottom: none; border-top-left-radius: 6px; "
            f"border-top-right-radius: 6px; padding: 6px 14px; margin-right: 3px; font-weight: 500; }}"
            f"QTabBar::tab:selected {{ background-color: {t['bg']}; color: {t['accent']}; font-weight: 700; }}"
            f"QLineEdit, QComboBox {{ background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 9px; }}"
            f"QLineEdit:focus, QComboBox:focus {{ border-color: {t['accent']}; }}"
            f"QListWidget {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['divider']}; border-radius: 6px; padding: 4px; outline: none; }}"
            f"QListWidget::item {{ padding: 6px 9px; border-radius: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {t['selection_bg']}; color: {t['selection_text']}; }}"
            f"QPlainTextEdit {{ background-color: {t['editor_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['divider']}; border-radius: 6px; padding: 8px; }}"
            f"QPushButton {{ background-color: {t['surface_alt']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 6px; padding: 6px 14px; font-weight: 500; }}"
            f"QPushButton:hover {{ background-color: {t['hover_bg']}; }}"
            f"QPushButton[variant=\"primary\"] {{ background-color: {t['accent']}; color: #ffffff; "
            f"border-color: {t['accent']}; font-weight: 600; }}"
            f"QPushButton[variant=\"primary\"]:hover {{ background-color: {t['accent_hover']}; }}"
        )

        accent_title_ss = f"font-size: 14px; color: {t['accent']}; background: transparent;"
        muted_ss = f"color: {t['text_muted']}; font-size: 11px; background: transparent;"
        desc_ss = f"color: {t['text']}; font-size: 12px; background: transparent;"

        self.lbl_header.setStyleSheet(f"font-size: 13px; color: {t['text']}; background: transparent;")
        self.lbl_doc_count.setStyleSheet(muted_ss)
        self.lbl_doc_title.setStyleSheet(accent_title_ss)
        self.lbl_doc_meta.setStyleSheet(muted_ss)
        self.lbl_doc_desc.setStyleSheet(desc_ss)

        self.lbl_table_title.setStyleSheet(accent_title_ss)
        self.lbl_table_desc.setStyleSheet(desc_ss)
        self.lbl_table_packages.setStyleSheet(muted_ss)

        self.lbl_figure_title.setStyleSheet(accent_title_ss)
        self.lbl_figure_desc.setStyleSheet(desc_ss)
        self.lbl_figure_packages.setStyleSheet(muted_ss)
