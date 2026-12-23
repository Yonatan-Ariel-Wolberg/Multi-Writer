"""
Multi-Writer — Figure & Table Asset Shelf Dock
======================================================================
Module:       multi_writer.data_studio.asset_shelf
Layer:        Data Studio
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib; optional PySide6 / PyQt6 via ui.qt_compat

Purpose:
    Provides the persistent project-scoped sidebar tray (``FigureTableAssetShelfDock``)
    and JSON registry manager (``ShelfAssetManager``) for plots, SVG/Plotly charts,
    images, and formatted tables pinned from Data Studio. Enables one-click snippet
    insertion into LaTeX, Markdown, and Word (.docx) manuscript editors.

Key Invariants & Design Notes:
    - Registry persistence writes to a unique sibling temp file with ``os.fsync``
      and atomic ``os.replace`` so crashes mid-write never corrupt ``assets_shelf.json``.
    - All user-supplied asset metadata (titles, captions, labels, badges) is
      escaped via ``html.escape`` before interpolation into Qt rich-text labels.
    - External figure imports guard against ``shutil.SameFileError`` when users
      re-import an image already residing inside ``<project>/figures/``.
    - Headless ``_Dummy`` Qt shims allow unit tests and CLI tooling to exercise
      shelf state and signal emission without a live display server.
    - Supports Light, Dark, and Book Sepia (#faf4e6 / #f5eedf) themes via
      `get_theme_tokens()` and escapes LaTeX caption specials (`_`, `%`, `&`, `#`).
"""

import os
import re
import json
import time
import uuid
import html
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, asdict

from ..core.logging_utils import get_logger, log_suppressed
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
    QDockWidget = QtWidgets.QDockWidget
    QWidget = QtWidgets.QWidget
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QPushButton = QtWidgets.QPushButton
    QScrollArea = QtWidgets.QScrollArea
    QFrame = QtWidgets.QFrame
    QLineEdit = QtWidgets.QLineEdit
    QComboBox = QtWidgets.QComboBox
    QFileDialog = QtWidgets.QFileDialog
    QMessageBox = QtWidgets.QMessageBox
    QTextEdit = QtWidgets.QTextEdit
    QMenu = QtWidgets.QMenu
    Qt = QtCore.Qt
    QIcon = QtGui.QIcon
    QFont = QtGui.QFont
    QColor = QtGui.QColor
else:
    # Headless Qt fallback shim so asset-shelf state and signals remain testable
    # in CI or CLI environments without an installed Qt binding or display server.
    class _Dummy:
        def __init__(self, *a, **k): 
            self._signals = {}
            self._items = []
            self._stylesheet = ""
            self._text = str(a[0]) if a and isinstance(a[0], str) else ""
        def __getattr__(self, name): 
            if name.startswith("_"):
                raise AttributeError(name)
            if name.endswith("Changed") or name in ("clicked", "currentTextChanged"):
                if name not in self._signals:
                    self._signals[name] = pyqtSignal()
                return self._signals[name]
            return lambda *a, **k: self
        def setContentsMargins(self, *a): pass
        def setSpacing(self, *a): pass
        def addWidget(self, w, *a): self._items.append(w)
        def addLayout(self, *a): pass
        def addStretch(self, *a): pass
        def setStyleSheet(self, css="", *a): self._stylesheet = str(css)
        def styleSheet(self): return self._stylesheet
        def setPlaceholderText(self, *a): pass
        def setText(self, txt): self._text = str(txt)
        def clear(self): self._items.clear()
        def count(self): return len(self._items)
        def takeAt(self, idx):
            class _Item:
                def __init__(self, w): self._w = w
                def widget(self): return self._w
            return _Item(self._items.pop(0)) if self._items else None
        def currentText(self): return "All Assets"
        def text(self): return self._text
    QDockWidget = _Dummy
    QWidget = _Dummy
    QVBoxLayout = _Dummy
    QHBoxLayout = _Dummy
    QLabel = _Dummy
    QPushButton = _Dummy
    QScrollArea = _Dummy
    class QFrame(_Dummy):
        class Shape:
            StyledPanel = 1
    QLineEdit = _Dummy
    QComboBox = _Dummy
    QFileDialog = _Dummy
    class QMessageBox(_Dummy):
        @staticmethod
        def information(*a, **k): pass
        @staticmethod
        def warning(*a, **k): pass
        @staticmethod
        def critical(*a, **k): pass
    QTextEdit = _Dummy
    QMenu = _Dummy
    class _DummyQt:
        class DockWidgetArea:
            RightDockWidgetArea = 2
            LeftDockWidgetArea = 1
        class AlignmentFlag:
            AlignTop = 1
        class Shape:
            StyledPanel = 1
    Qt = _DummyQt
    def pyqtSignal(*args, **kwargs):
        class _Signal:
            def __init__(self): self._cbs = []
            def connect(self, cb): self._cbs.append(cb)
            def emit(self, *a, **k):
                for cb in self._cbs: cb(*a, **k)
        return _Signal()


_logger = get_logger("data_studio.asset_shelf")


def _escape_latex_caption(text: str) -> str:
    """Escapes TeX special characters (_, %, &, #) in figure/table captions without double-escaping."""
    s = str(text or "")
    for ch in ("&", "%", "#", "_"):
        s = re.sub(rf"(?<!\\){re.escape(ch)}", lambda _m, c=ch: "\\" + c, s)
    return s


@dataclass
class ShelfAsset:
    id: str
    title: str
    caption: str
    label: str
    asset_type: str  # 'figure_svg', 'figure_interactive', 'table_markdown', 'table_latex', 'image'
    file_path: str   # Relative path in project (e.g. figures/pacing_arc.svg)
    content: str     # Raw text / SVG / table markdown or latex snippet
    created_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ShelfAsset":
        return cls(
            id=data.get("id", str(uuid.uuid4())[:8]),
            title=data.get("title", "Untitled Asset"),
            caption=data.get("caption", ""),
            label=data.get("label", ""),
            asset_type=data.get("asset_type", "figure_svg"),
            file_path=data.get("file_path", ""),
            content=data.get("content", ""),
            created_at=data.get("created_at", time.time())
        )


class ShelfAssetManager:
    """Manages serialization of the asset shelf registry inside project directory."""

    @staticmethod
    def get_shelf_file(project_root: str) -> str:
        assets_dir = os.path.join(project_root, "figures")
        os.makedirs(assets_dir, exist_ok=True)
        return os.path.join(assets_dir, "assets_shelf.json")

    @classmethod
    def load_assets(cls, project_root: str) -> List[ShelfAsset]:
        file_path = cls.get_shelf_file(project_root)
        if not os.path.isfile(file_path):
            return []
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return [ShelfAsset.from_dict(item) for item in data]
        except Exception as exc:
            log_suppressed(_logger, f"Failed to load asset shelf registry from {file_path}", exc)
            return []

    @classmethod
    def save_assets(cls, project_root: str, assets: List[ShelfAsset]):
        file_path = cls.get_shelf_file(project_root)
        parent_dir = os.path.dirname(os.path.abspath(file_path))
        os.makedirs(parent_dir, exist_ok=True)
        # Write to a unique sibling temp file + fsync before atomic os.replace so a
        # crash mid-write never leaves assets_shelf.json truncated or half-written.
        tmp_path = f"{file_path}.{uuid.uuid4().hex}.tmp"
        try:
            payload = json.dumps([a.to_dict() for a in assets], indent=2)
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, file_path)
        except Exception:
            # Clean up orphaned temp file on failure without masking the root error.
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError as cleanup_exc:
                    log_suppressed(_logger, f"Failed to clean up temp shelf file {tmp_path}", cleanup_exc)
            raise


class FigureTableAssetShelfDock(QDockWidget):
    """
    Right sidebar dock panel providing a visual gallery of saved figures and tables.
    Supports 1-click insertion into LaTeX, Markdown, and Word documents.
    """
    insert_latex_requested = pyqtSignal(str)
    insert_markdown_requested = pyqtSignal(str)
    insert_docx_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__("🎨 Figures & Tables Shelf", parent)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea)

        self.project_path: Optional[str] = None
        self.assets: List[ShelfAsset] = []
        self._is_dark_theme: bool = True
        self._theme_mode: str = "dark"

        self._init_ui()

    def _init_ui(self):
        container = QWidget()
        main_layout = QVBoxLayout(container)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(6)

        # Ribbon Bar: Filter + Actions
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)

        self.cb_filter = QComboBox()
        self.cb_filter.addItems(["All Assets", "📊 Figures Only", "📋 Tables Only"])
        self.cb_filter.currentTextChanged.connect(self._refresh_cards)
        top_bar.addWidget(self.cb_filter)

        btn_add_ext = QPushButton("➕ Import Image...")
        btn_add_ext.setToolTip("Import an external image or figure file into project shelf")
        btn_add_ext.clicked.connect(lambda _checked=False: self._on_import_external_figure())
        top_bar.addWidget(btn_add_ext)

        main_layout.addLayout(top_bar)

        # Search bar
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("🔍 Filter figures & tables...")
        self.txt_search.textChanged.connect(self._refresh_cards)
        main_layout.addWidget(self.txt_search)

        # Scrollable Cards Container
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)

        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(6, 6, 6, 6)
        self.cards_layout.setSpacing(8)
        self.cards_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        self.scroll.setWidget(self.cards_container)
        main_layout.addWidget(self.scroll)

        # Bottom Info Status
        self.lbl_count = QLabel("0 saved assets in shelf.")
        main_layout.addWidget(self.lbl_count)

        self.setWidget(container)
        self.apply_theme(self._is_dark_theme, mode=self._theme_mode)

    def apply_theme(self, dark: bool, mode: Optional[str] = None) -> None:
        """Applies cohesive Dark, Light, or Book Sepia (#faf4e6 / #f5eedf) styling via get_theme_tokens."""
        self._theme_mode = normalize_theme_mode(mode=mode, dark=dark)
        self._is_dark_theme = (self._theme_mode == "dark")
        t = get_theme_tokens(dark=self._is_dark_theme, mode=self._theme_mode)

        if self._theme_mode == "sepia":
            tray_bg = t["surface"]
        elif self._is_dark_theme:
            tray_bg = "#0f172a"
        else:
            tray_bg = "#f8fafc"

        self.setStyleSheet(
            f"FigureTableAssetShelfDock, QDockWidget {{ background-color: {t['surface']}; color: {t['text']}; }}"
        )
        self.scroll.setStyleSheet(
            f"QScrollArea {{ border: 1px solid {t['border']}; background-color: {tray_bg}; border-radius: 6px; }}"
        )
        self.cards_container.setStyleSheet(f"background-color: {tray_bg};")
        self.lbl_count.setStyleSheet(f"color: {t['text_muted']}; background: transparent; font-size: 11px;")
        input_css = (
            f"background-color: {t['input_bg']}; color: {t['text']}; "
            f"border: 1px solid {t['border']}; border-radius: 4px; padding: 3px 6px;"
        )
        self.txt_search.setStyleSheet(input_css)
        self.cb_filter.setStyleSheet(input_css)
        self._refresh_cards()

    def load_project(self, project: Any):
        """Binds the active project and loads existing saved assets."""
        if not project:
            return
        self.project_path = getattr(project, "root_dir", None)
        if self.project_path:
            self.assets = ShelfAssetManager.load_assets(self.project_path)
        else:
            self.assets = []
        self._refresh_cards()

    def add_asset(self, asset: ShelfAsset):
        """Adds a newly pinned figure or table to the shelf and persists it."""
        # Deduplicate strictly by asset ID so distinct assets sharing a title are preserved
        existing = [i for i, a in enumerate(self.assets) if a.id == asset.id]
        if existing:
            self.assets[existing[0]] = asset
        else:
            self.assets.insert(0, asset)

        if self.project_path:
            ShelfAssetManager.save_assets(self.project_path, self.assets)

        self._refresh_cards()

    def remove_asset(self, asset_id: str):
        """Removes an asset from the shelf."""
        self.assets = [a for a in self.assets if a.id != asset_id]
        if self.project_path:
            ShelfAssetManager.save_assets(self.project_path, self.assets)
        self._refresh_cards()

    def _refresh_cards(self, *_args):
        """Re-renders asset cards in the shelf scroll container."""
        # Clear existing cards via deleteLater() so Qt destroys widgets safely
        # after the current event-loop tick instead of leaving dangling C++ pointers.
        while self.cards_layout.count() > 0:
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        filter_mode = self.cb_filter.currentText()
        query = self.txt_search.text().strip().lower()

        filtered = []
        for a in self.assets:
            # Type filter
            if "Figures" in filter_mode and not a.asset_type.startswith("figure") and a.asset_type != "image":
                continue
            if "Tables" in filter_mode and not a.asset_type.startswith("table"):
                continue
            # Search filter
            if query and (query not in a.title.lower() and query not in a.caption.lower() and query not in a.label.lower()):
                continue
            filtered.append(a)

        self.lbl_count.setText(f"{len(filtered)} asset{'s' if len(filtered) != 1 else ''} in shelf.")

        is_dark = getattr(self, "_is_dark_theme", True)
        theme_mode = normalize_theme_mode(mode=getattr(self, "_theme_mode", None), dark=is_dark)
        t = get_theme_tokens(dark=is_dark, mode=theme_mode)
        if not filtered:
            empty_lbl = QLabel(
                "<i>No figures or tables pinned yet.<br>"
                "Click <b>'📌 Pin to Shelf'</b> in Data Studio or import an image above.</i>"
            )
            empty_lbl.setStyleSheet(
                f"color: {t['text_muted']}; background: transparent; padding: 20px 10px; text-align: center;"
            )
            self.cards_layout.addWidget(empty_lbl)
            return

        for asset in filtered:
            card = self._create_asset_card(asset)
            self.cards_layout.addWidget(card)

    def _create_asset_card(self, asset: ShelfAsset) -> QWidget:
        """Constructs an individual interactive card for a saved asset using active theme tokens."""
        is_dark = getattr(self, "_is_dark_theme", True)
        theme_mode = normalize_theme_mode(mode=getattr(self, "_theme_mode", None), dark=is_dark)
        t = get_theme_tokens(dark=is_dark, mode=theme_mode)
        card = QFrame()
        card.setFrameShape(QFrame.Shape.StyledPanel)
        card.setStyleSheet(f"""
            QFrame {{
                background-color: {t['card_bg']};
                border: 1px solid {t['card_border']};
                border-radius: 6px;
                padding: 6px;
            }}
            QFrame:hover {{
                border: 1px solid {t['accent']};
            }}
        """)
        badge_style = (
            f"background-color: {t['accent_subtle']}; color: {t['accent']}; "
            "padding: 2px 6px; border-radius: 4px; font-size: 10px;"
        )
        title_style = f"color: {t['text']}; font-size: 12px; background: transparent;"
        del_style = f"color: {t['text_muted']}; font-weight: bold; border: none; background: transparent; font-size: 14px;"
        caption_color = t["text_muted"]
        ref_color = t["accent"]
        latex_btn_style = (
            f"background-color: {t['surface_alt']}; color: {t['text']}; border: 1px solid {t['border']}; "
            "padding: 3px 6px; border-radius: 3px; font-size: 10px; font-weight: bold;"
        )
        accent_btn_style = (
            f"background-color: {t['accent']}; color: #ffffff; border: 1px solid {t['accent_pressed']}; "
            "padding: 3px 6px; border-radius: 3px; font-size: 10px; font-weight: bold;"
        )

        layout = QVBoxLayout(card)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # Header: Type Pill + Title
        hdr = QHBoxLayout()
        type_badge = "📊 SVG" if asset.asset_type == "figure_svg" else (
            "📋 Table" if asset.asset_type.startswith("table") else (
                "🌐 Plotly" if asset.asset_type == "figure_interactive" else "📷 Image"
            )
        )
        # Escape all metadata because QLabel auto-enables HTML rich text when
        # wrapped in <b>/<span> tags; unescaped '<'/'>'/'&' would break layout or inject markup.
        badge_lbl = QLabel(f"<b>{html.escape(type_badge)}</b>")
        badge_lbl.setStyleSheet(badge_style)
        hdr.addWidget(badge_lbl)

        title_lbl = QLabel(f"<b>{html.escape(str(asset.title))}</b>")
        title_lbl.setStyleSheet(title_style)
        hdr.addWidget(title_lbl)
        hdr.addStretch()

        # Delete button (bind a_id as a default arg to avoid Python loop late-binding)
        btn_del = QPushButton("×")
        btn_del.setToolTip("Remove asset from shelf")
        btn_del.setStyleSheet(del_style)
        btn_del.clicked.connect(lambda _, a_id=asset.id: self.remove_asset(a_id))
        hdr.addWidget(btn_del)
        layout.addLayout(hdr)

        # Caption & Label Info
        info_text = f"<span style='color: {caption_color};'>{html.escape(str(asset.caption or asset.title))}</span>"
        if asset.label:
            info_text += f"<br><code style='color: {ref_color}; font-size: 10px;'>\\ref{{{html.escape(str(asset.label))}}}</code>"
        lbl_info = QLabel(info_text)
        lbl_info.setStyleSheet("background: transparent;")
        lbl_info.setWordWrap(True)
        layout.addWidget(lbl_info)

        # Action Buttons (1-Click Insertion)
        btn_box = QHBoxLayout()
        btn_box.setSpacing(4)

        btn_latex = QPushButton("📄 LaTeX")
        btn_latex.setToolTip("Insert publication-ready figure/table into LaTeX editor")
        btn_latex.setStyleSheet(latex_btn_style)
        btn_latex.clicked.connect(lambda _, a=asset: self._insert_to_latex(a))
        btn_box.addWidget(btn_latex)

        btn_md = QPushButton("📋 MD")
        btn_md.setToolTip("Insert figure or table into Markdown editor")
        btn_md.setStyleSheet(accent_btn_style)
        btn_md.clicked.connect(lambda _checked=False, a=asset: self._insert_to_markdown(a))
        btn_box.addWidget(btn_md)

        btn_docx = QPushButton("📝 Word")
        btn_docx.setToolTip("Insert figure or table into Word (.docx) document")
        btn_docx.setStyleSheet(accent_btn_style)
        btn_docx.clicked.connect(lambda _checked=False, a=asset: self._insert_to_docx(a))
        btn_box.addWidget(btn_docx)

        layout.addLayout(btn_box)
        return card

    # Insertion Code Generators
    def _insert_to_latex(self, asset: ShelfAsset):
        safe_caption = _escape_latex_caption(asset.caption or asset.title)
        if asset.asset_type.startswith("table"):
            code = asset.content if asset.content.startswith("\\begin{table") else (
                f"\\begin{{table}}[htbp]\n  \\centering\n  \\caption{{{safe_caption}}}\n  \\label{{{asset.label or 'tab:data'}}}\n"
                f"  {asset.content}\n\\end{{table}}"
            )
        else:
            rel_path = asset.file_path or f"figures/{asset.id}.svg"
            code = (
                f"\\begin{{figure}}[htbp]\n"
                f"  \\centering\n"
                f"  \\includegraphics[width=0.85\\linewidth]{{{rel_path}}}\n"
                f"  \\caption{{{safe_caption}}}\n"
                f"  \\label{{{asset.label or 'fig:' + asset.id}}}\n"
                f"\\end{{figure}}\n"
            )
        self.insert_latex_requested.emit(code)

    def _insert_to_markdown(self, asset: ShelfAsset):
        if asset.asset_type.startswith("table"):
            code = f"\n{asset.content}\n"
        elif asset.asset_type == "figure_interactive":
            rel_path = asset.file_path or f"figures/{asset.id}.html"
            code = f'\n<iframe src="{rel_path}" width="100%" height="450" frameborder="0"></iframe>\n'
        else:
            rel_path = asset.file_path or f"figures/{asset.id}.svg"
            caption = asset.caption or asset.title
            code = f"\n![{caption}]({rel_path})\n"
        self.insert_markdown_requested.emit(code)

    def _insert_to_docx(self, asset: ShelfAsset):
        if asset.asset_type.startswith("table"):
            code = f"\n{asset.content}\n"
        else:
            rel_path = asset.file_path or f"figures/{asset.id}.svg"
            code = f"\n[FIGURE: {asset.title} ({rel_path})]\n"
        self.insert_docx_requested.emit(code)

    def _on_import_external_figure(self):
        if not self.project_path:
            QMessageBox.information(self, "Asset Shelf", "Please open or create a project first.")
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Image or Plot",
            "",
            "Images & Vector (*.svg *.png *.jpg *.jpeg *.pdf);;All Files (*)"
        )
        if not file_path:
            return

        import shutil
        fname = os.path.basename(file_path)
        try:
            dest_dir = os.path.join(self.project_path, "figures")
            os.makedirs(dest_dir, exist_ok=True)
            dest_path = os.path.join(dest_dir, fname)
            # Guard both lexical path equality and SameFileError: symlinks or
            # case-insensitive filesystems can alias two paths to the same inode,
            # where copyfile would otherwise raise or risk truncating the source.
            try:
                if os.path.abspath(file_path) != os.path.abspath(dest_path):
                    shutil.copyfile(file_path, dest_path)
            except shutil.SameFileError as exc:
                log_suppressed(_logger, f"Imported figure already resides at destination {dest_path}", exc)

            base_name = os.path.splitext(fname)[0]
            new_asset = ShelfAsset(
                id=str(uuid.uuid4())[:8],
                title=base_name.replace("_", " ").title(),
                caption=f"Imported graphic: {fname}",
                label=f"fig:{base_name.lower().replace(' ', '_')}",
                asset_type="image" if not fname.endswith(".svg") else "figure_svg",
                file_path=f"figures/{fname}",
                content="",
                created_at=time.time()
            )
            self.add_asset(new_asset)
            QMessageBox.information(self, "Asset Shelf", f"Added '{fname}' to project shelf!")
        except Exception as exc:
            log_suppressed(_logger, f"Failed to import external figure {file_path}", exc)
            QMessageBox.critical(self, "Import Error", f"Failed to import figure '{fname}':\n{exc}")
