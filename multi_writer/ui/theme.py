"""
Multi-Writer — Editorial Design Tokens & Curated QSS Theme System
======================================================================
Module:       multi_writer.ui.theme
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (typing)

Purpose:
    Defines Multi-Writer's distraction-free, eye-friendly editorial color tokens
    (`DARK_TOKENS`, `LIGHT_TOKENS`, `SEPIA_TOKENS`) and complete Qt Style Sheets
    (`DARK_THEME`, `LIGHT_THEME`, `SEPIA_THEME`) following a "Quiet Chrome, Crisp
    Paper" hierarchy designed for multi-hour academic and creative writing:
      - Midnight Slate (`dark`): Warm charcoal surfaces, soft ivory ink (low
        halation), and calm Academic Steel-Blue accents.
      - Warm Paper (`light`): Warm stone chrome, off-white paper canvas, deep
        book-ink charcoal text, and classic Editorial Cobalt accents.
      - Book Sepia (`sepia`): Archival cream parchment, rich espresso ink, and
        warm terracotta accents for extended drafting and proofreading.

Key Invariants & Design Notes:
    - Zero Qt import dependency so headless modules and HTML preview generators
      can call `get_theme_tokens(dark=..., mode=...)` without GUI initialization.
    - Returns a defensive copy from `get_theme_tokens()` to prevent cross-widget
      mutation of shared palette dictionaries.
    - Preserves full backward compatibility with `get_theme_tokens(dark: bool)`,
      `DARK_THEME`, `LIGHT_THEME`, and every semantic QSS object selector.
"""

import getpass
import os
import re
import stat
import tempfile
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("ui.theme")

THEME_MODES: Tuple[str, ...] = ("light", "dark", "sepia")
DEFAULT_THEME_MODE: str = "light"

THEME_LABELS: Dict[str, str] = {
    "dark": "Midnight Slate (Dark)",
    "light": "Warm Paper (Light)",
    "sepia": "Book Sepia (Warm)",
}

# Midnight Slate — warm low-glare charcoal chrome & soft ivory ink
DARK_TOKENS: Dict[str, str] = {
    "bg": "#14171d",
    "rail_bg": "#101318",
    "surface": "#191d25",
    "surface_alt": "#212632",
    "editor_bg": "#151921",
    "border": "#2b3240",
    "divider": "#222733",
    "text": "#e5e9f0",
    "text_muted": "#8d97aa",
    "text_disabled": "#586174",
    "accent": "#4e88e8",
    "accent_hover": "#6ca0f4",
    "accent_pressed": "#3b73d1",
    "accent_subtle": "#1e2e49",
    "selection_bg": "#243a5e",
    "selection_text": "#eaf2ff",
    "hover_bg": "#232936",
    "input_bg": "#13171f",
    "card_bg": "#1c212b",
    "card_border": "#2e3545",
    "success": "#34c78e",
    "warning": "#e5a93c",
    "danger": "#e36464",
    "tooltip_bg": "#222733",
    "tooltip_text": "#e5e9f0",
    "scroll_handle": "#31394a",
    "scroll_handle_hover": "#48536b",
}

# Warm Paper — calm warm stone chrome, crisp off-white paper & deep book ink
LIGHT_TOKENS: Dict[str, str] = {
    "bg": "#f3f2ee",
    "rail_bg": "#ebe9e3",
    "surface": "#f9f8f4",
    "surface_alt": "#efede7",
    "editor_bg": "#fdfcf9",
    "border": "#dad6cc",
    "divider": "#e6e2d8",
    "text": "#23262c",
    "text_muted": "#646a76",
    "text_disabled": "#9ca2ae",
    "accent": "#2b64a8",
    "accent_hover": "#1f508c",
    "accent_pressed": "#183f70",
    "accent_subtle": "#e3edf8",
    "selection_bg": "#d7e6f7",
    "selection_text": "#163761",
    "hover_bg": "#eae7df",
    "input_bg": "#fdfcf9",
    "card_bg": "#fdfcf9",
    "card_border": "#dbd7cd",
    "success": "#1f845a",
    "warning": "#b57415",
    "danger": "#c23b3b",
    "tooltip_bg": "#23262c",
    "tooltip_text": "#f9f8f4",
    "scroll_handle": "#cfc9bc",
    "scroll_handle_hover": "#afa797",
}

# Book Sepia — archival cream parchment & espresso ink for fatigue-free long sessions
SEPIA_TOKENS: Dict[str, str] = {
    "bg": "#eee6d4",
    "rail_bg": "#e5dcc6",
    "surface": "#f5eedf",
    "surface_alt": "#eae0cb",
    "editor_bg": "#faf4e6",
    "border": "#d4c6ab",
    "divider": "#e1d5bc",
    "text": "#2f251b",
    "text_muted": "#72614f",
    "text_disabled": "#a3937e",
    "accent": "#994c24",
    "accent_hover": "#7f3d1b",
    "accent_pressed": "#662f13",
    "accent_subtle": "#eddcc7",
    "selection_bg": "#e7d2b5",
    "selection_text": "#4a230e",
    "hover_bg": "#e5dac4",
    "input_bg": "#fbf6ea",
    "card_bg": "#faf4e6",
    "card_border": "#d4c6ab",
    "success": "#2c7a51",
    "warning": "#a66712",
    "danger": "#b33a33",
    "tooltip_bg": "#2f251b",
    "tooltip_text": "#faf4e6",
    "scroll_handle": "#c9ba9d",
    "scroll_handle_hover": "#aa9876",
}

_TOKENS_BY_MODE: Dict[str, Dict[str, str]] = {
    "dark": DARK_TOKENS,
    "light": LIGHT_TOKENS,
    "sepia": SEPIA_TOKENS,
}


def normalize_theme_mode(mode: Optional[str] = None, dark: bool = True) -> str:
    """Resolve an optional theme mode string or legacy `dark` boolean to a canonical theme key."""
    if mode is not None:
        key = str(mode).strip().lower()
        if key in _TOKENS_BY_MODE:
            return key
    return "dark" if dark else "light"


def get_theme_tokens(dark: bool = True, mode: Optional[str] = None) -> Dict[str, str]:
    """Return a defensive copy of semantic hex color tokens for the requested theme mode."""
    key = normalize_theme_mode(mode=mode, dark=dark)
    return dict(_TOKENS_BY_MODE[key])


_PRIVATE_QSS_ICON_DIR: Optional[str] = None


def _get_private_qss_icon_dir() -> str:
    """
    Return a user-private (`0o700`), UID-scoped temporary directory for cached
    QSS SVG icons, immune to shared `/tmp/multi_writer_qss_icons` symlink
    pre-creation and cross-user overwrite attacks.
    """
    global _PRIVATE_QSS_ICON_DIR
    if _PRIVATE_QSS_ICON_DIR and os.path.isdir(_PRIVATE_QSS_ICON_DIR) and not os.path.islink(_PRIVATE_QSS_ICON_DIR):
        return _PRIVATE_QSS_ICON_DIR

    if hasattr(os, "getuid"):
        owner_tag = f"uid{os.getuid()}"
    else:
        raw_user = os.environ.get("USERNAME") or getpass.getuser() or "user"
        owner_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", raw_user)[:32] or "user"

    candidate = os.path.join(tempfile.gettempdir(), f"multi_writer_qss_icons_{owner_tag}")
    use_mkdtemp = False

    if os.path.lexists(candidate):
        if os.path.islink(candidate) or not os.path.isdir(candidate):
            use_mkdtemp = True
        elif hasattr(os, "getuid"):
            try:
                st = os.lstat(candidate)
                if st.st_uid != os.getuid():
                    use_mkdtemp = True
            except OSError:
                use_mkdtemp = True

    if use_mkdtemp:
        icon_dir = tempfile.mkdtemp(prefix=f"multi_writer_qss_icons_{owner_tag}_")
    else:
        os.makedirs(candidate, mode=0o700, exist_ok=True)
        icon_dir = candidate

    if os.name == "posix":
        try:
            os.chmod(icon_dir, 0o700)
        except OSError as exc:
            log_suppressed(_logger, f"Could not enforce 0o700 permissions on {icon_dir}", exc)

    _PRIVATE_QSS_ICON_DIR = icon_dir
    return icon_dir


def _ensure_qss_svg_icon(name: str, svg_markup: str) -> str:
    """
    Materializes a tiny vector SVG indicator icon in a user-private (`0o700`)
    UID-scoped temp cache and returns a forward-slash `url(...)` string usable
    in Qt6 QSS, or empty string if temp storage is read-only.
    """
    try:
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "icon")).strip("_") or "icon"
        icon_dir = _get_private_qss_icon_dir()
        path = os.path.join(icon_dir, f"{safe_name}.svg")
        if os.path.islink(path):
            log_suppressed(_logger, f"Refusing to overwrite symlinked QSS icon {path}", PermissionError("symlink"))
            return ""
        needs_write = True
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    if fh.read() == svg_markup:
                        needs_write = False
            except OSError as exc:
                log_suppressed(_logger, f"Could not verify cached QSS icon {path}", exc)
        if needs_write:
            tmp_fd, tmp_path = tempfile.mkstemp(prefix=f".{safe_name}_", suffix=".tmp", dir=icon_dir)
            try:
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
                    fh.write(svg_markup)
                if os.name == "posix":
                    try:
                        os.chmod(tmp_path, stat.S_IRUSR | stat.S_IWUSR)
                    except OSError as exc:
                        log_suppressed(_logger, f"Could not chmod temp QSS icon {tmp_path}", exc)
                os.replace(tmp_path, path)
            except OSError:
                try:
                    os.unlink(tmp_path)
                except OSError as cleanup_exc:
                    log_suppressed(_logger, f"Could not remove temp QSS icon {tmp_path}", cleanup_exc)
                raise
        posix_path = path.replace("\\", "/")
        return f'url("{posix_path}")'
    except OSError as exc:
        log_suppressed(_logger, f"Could not cache QSS icon '{name}'", exc)
        return ""


def _build_theme_qss(t: Dict[str, str], *, is_dark: bool, mode_tag: str = "light") -> str:
    """Generate a cohesive, low-noise editorial Qt Style Sheet from semantic design tokens."""
    primary_btn_fg = "#ffffff"
    active_pill_fg = t["selection_text"] if not is_dark else t["selection_text"]
    active_rail_fg = t["text"] if is_dark else t["accent"]
    tab_selected_fg = t["text"] if is_dark else t["accent"]
    focus_ring = t["accent_hover"] if is_dark else t["accent"]

    check_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 14 14">'
        '<path d="M2.5 7.2 L5.6 10.3 L11.5 3.7" fill="none" stroke="#ffffff" '
        'stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )
    chevron_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
        f'<path d="M2.5 4.2 L6 7.8 L9.5 4.2" fill="none" stroke="{t["text_muted"]}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
        "</svg>"
    )
    check_url = _ensure_qss_svg_icon(f"check_{mode_tag}", check_svg)
    chevron_url = _ensure_qss_svg_icon(f"chevron_{mode_tag}", chevron_svg)

    checkbox_checked_extra = (
        f"    image: {check_url};\n"
        if check_url
        else f"    border: 3px solid {t['accent']};\n    background-color: {t['accent_subtle']};\n"
    )
    combo_arrow_rules = (
        f"""QComboBox::down-arrow {{
    image: {chevron_url};
    width: 11px;
    height: 11px;
}}"""
        if chevron_url
        else f"""QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {t["text_muted"]};
    margin-right: 6px;
}}"""
    )

    return f"""
QMainWindow, QWidget {{
    background-color: {t["bg"]};
    color: {t["text"]};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    selection-background-color: {t["selection_bg"]};
    selection-color: {t["selection_text"]};
}}

QDialog, QMessageBox {{
    background-color: {t["surface"]};
    color: {t["text"]};
}}

QFrame {{
    color: {t["text"]};
}}

QLabel {{
    background-color: transparent;
    color: {t["text"]};
}}
QLabel:disabled {{
    color: {t["text_disabled"]};
}}

/* Menu Bar & Popups */
QMenuBar {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border-bottom: 1px solid {t["divider"]};
    padding: 3px 8px;
    font-weight: 500;
}}
QMenuBar::item {{
    background-color: transparent;
    padding: 4px 10px;
    border-radius: 5px;
    color: {t["text"]};
}}
QMenuBar::item:selected, QMenuBar::item:pressed {{
    background-color: {t["hover_bg"]};
    color: {t["accent_hover"] if is_dark else t["accent"]};
}}

QMenu {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: 8px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 5px;
    color: {t["text"]};
    background-color: transparent;
}}
QMenu::item:selected {{
    background-color: {t["accent"]};
    color: {primary_btn_fg};
}}
QMenu::item:disabled {{
    color: {t["text_disabled"]};
}}
QMenu::separator {{
    height: 1px;
    background-color: {t["divider"]};
    margin: 5px 8px;
}}

/* Quiet Top Action Toolbar */
QToolBar {{
    background-color: {t["surface"]};
    border: none;
    border-bottom: 1px solid {t["divider"]};
    spacing: 3px;
    padding: 4px 10px;
}}
QToolBar::separator {{
    width: 1px;
    background-color: {t["divider"]};
    margin: 5px 8px;
}}
QToolButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 500;
    color: {t["text_muted"]};
}}
QToolButton:hover {{
    background-color: {t["hover_bg"]};
    color: {t["text"]};
}}
QToolButton:pressed {{
    background-color: {t["surface_alt"]};
    color: {t["text"]};
}}
QToolButton:checked {{
    background-color: {t["accent_subtle"]};
    color: {active_pill_fg};
    border-color: {t["border"]};
}}
QToolButton::menu-indicator {{
    image: none;
    width: 0px;
}}

/* Left Activity Rail & Semantic Shell Surfaces */
QFrame#ActivityRail {{
    background-color: {t["rail_bg"]};
    border-right: 1px solid {t["divider"]};
}}
QToolButton#ActivityButton {{
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    color: {t["text_muted"]};
    font-size: 11px;
    font-weight: 500;
    padding: 7px 2px;
    margin: 2px 0px;
}}
QToolButton#ActivityButton:hover {{
    background-color: {t["hover_bg"]};
    color: {t["text"]};
}}
QToolButton#ActivityButton:checked {{
    background-color: {t["surface"]};
    border-left: 3px solid {t["accent"]};
    color: {active_rail_fg};
    font-weight: 600;
}}
QToolButton#ActivityUtilButton {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {t["text_muted"]};
    font-size: 15px;
    padding: 6px;
    margin: 2px 8px;
}}
QToolButton#ActivityUtilButton:hover {{
    background-color: {t["hover_bg"]};
    color: {t["text"]};
}}
QToolButton#ActivityUtilButton:checked {{
    background-color: {t["accent_subtle"]};
    color: {active_rail_fg};
}}

/* Seamless Project Binder Sidebar (Single Clean Divider, Zero Nested Boxes) */
QFrame#BinderContainer {{
    background-color: {t["surface"]};
    border-right: 1px solid {t["divider"]};
}}
QFrame#BinderHeader {{
    background-color: {t["surface"]};
    border-bottom: 1px solid {t["divider"]};
}}
QFrame#BinderContainer QTreeWidget, QFrame#BinderContainer QTreeView {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 4px 4px;
}}

/* Quiet Document Breadcrumb Strip */
QFrame#DocBreadcrumb {{
    background-color: {t["surface"]};
    border-bottom: 1px solid {t["divider"]};
}}
QLabel#BreadcrumbModePill {{
    background-color: {t["accent_subtle"]};
    color: {active_pill_fg};
    border: none;
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}}

/* Inline Find & Replace Bar */
QFrame#FindReplaceBar {{
    background-color: {t["surface_alt"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
}}
QLabel#lbl_matches {{
    color: {t["text_muted"]};
    font-size: 12px;
    padding: 0px 6px;
}}

/* Minimalist Underline Workspace Sub-Tabs */
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {t["divider"]};
    background-color: {t["editor_bg"]};
    top: -1px;
}}
QTabBar {{
    background-color: {t["surface"]};
}}
QTabBar::tab {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    font-size: 12px;
    margin-right: 2px;
    font-weight: 500;
    color: {t["text_muted"]};
}}
QTabBar::tab:hover {{
    background: {t["hover_bg"]};
    color: {t["text"]};
}}
QTabBar::tab:selected {{
    background: transparent;
    border-bottom: 2px solid {t["accent"]};
    color: {tab_selected_fg};
    font-weight: 600;
}}

/* Trees, Lists & Tables */
QTreeView, QTreeWidget, QListWidget, QTableWidget {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["divider"]};
    border-radius: 6px;
    padding: 4px;
    outline: none;
}}
QTableWidget {{
    alternate-background-color: {t["surface_alt"]};
    gridline-color: {t["divider"]};
}}
QTableWidget::item {{
    padding: 5px 8px;
    color: {t["text"]};
}}
QTableWidget::item:selected {{
    background-color: {t["selection_bg"]};
    color: {t["selection_text"]};
}}
QTableCornerButton::section {{
    background-color: {t["surface_alt"]};
    border: none;
    border-right: 1px solid {t["divider"]};
    border-bottom: 1px solid {t["border"]};
}}
QTreeView::item, QListWidget::item {{
    padding: 6px 10px;
    margin: 1px 2px;
    border-radius: 5px;
    color: {t["text"]};
}}
QTreeView::item:hover, QListWidget::item:hover {{
    background-color: {t["hover_bg"]};
}}
QTreeView::item:selected, QListWidget::item:selected {{
    background-color: {t["selection_bg"]};
    color: {t["selection_text"]};
    font-weight: 500;
}}

QHeaderView::section {{
    background-color: {t["surface_alt"]};
    border: none;
    border-right: 1px solid {t["divider"]};
    border-bottom: 1px solid {t["border"]};
    padding: 6px 10px;
    font-weight: 600;
    font-size: 12px;
    color: {t["text_muted"]};
}}

/* Buttons & Semantic Variants */
QPushButton {{
    background-color: {t["surface_alt"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: 500;
    color: {t["text"]};
}}
QPushButton:hover {{
    background-color: {t["hover_bg"]};
    border-color: {t["text_muted"]};
}}
QPushButton:pressed {{
    background-color: {t["border"]};
}}
QPushButton:checked {{
    background-color: {t["accent_subtle"]};
    border-color: {t["accent"]};
    color: {active_pill_fg};
}}
QPushButton:disabled {{
    background-color: {t["surface"]};
    color: {t["text_disabled"]};
    border-color: {t["divider"]};
}}
QPushButton[variant="primary"] {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
    color: {primary_btn_fg};
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background-color: {t["accent_hover"]};
    border-color: {t["accent_hover"]};
}}
QPushButton[variant="primary"]:pressed {{
    background-color: {t["accent_pressed"]};
    border-color: {t["accent_pressed"]};
}}
QPushButton[variant="subtle"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 8px;
    color: {t["text_muted"]};
    font-size: 12px;
    font-weight: 500;
}}
QPushButton[variant="subtle"]:hover {{
    background-color: {t["hover_bg"]};
    color: {t["text"]};
}}
QPushButton[variant="subtle"]:pressed {{
    background-color: {t["surface_alt"]};
}}
QPushButton[variant="subtle"]:checked {{
    background-color: {t["accent_subtle"]};
    color: {active_pill_fg};
    border-color: {t["border"]};
}}
QPushButton:focus, QToolButton:focus, QCheckBox:focus, QRadioButton:focus {{
    border: 2px solid {focus_ring};
    outline: none;
}}
QTabBar::tab:focus {{
    border: 2px solid {focus_ring};
    border-radius: 4px;
}}
QListWidget:focus, QTreeWidget:focus, QTreeView:focus, QTableWidget:focus {{
    border: 2px solid {focus_ring};
}}

/* Calm Focus Preset Switcher Pills (Status Bar & Welcome Hub) */
QComboBox#focusPresetCombo {{
    background-color: {t["accent_subtle"]};
    color: {active_pill_fg};
    border: 1px solid {t["border"]};
    border-radius: 12px;
    padding: 3px 26px 3px 10px;
    font-size: 11px;
    font-weight: 600;
    min-height: 20px;
}}
QComboBox#focusPresetCombo:hover {{
    background-color: {t["hover_bg"]};
    border-color: {focus_ring};
}}
QComboBox#focusPresetCombo:focus {{
    border: 2px solid {focus_ring};
}}
QComboBox#focusPresetCombo::drop-down {{
    border-left: 1px solid {t["divider"]};
    border-top-right-radius: 12px;
    border-bottom-right-radius: 12px;
    background-color: transparent;
    width: 20px;
}}
QPushButton.preset-pill, QPushButton[class="preset-pill"] {{
    background-color: {t["card_bg"]};
    color: {t["text"]};
    border: 1px solid {t["card_border"]};
    border-radius: 12px;
    padding: 8px 14px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton.preset-pill:hover, QPushButton[class="preset-pill"]:hover {{
    background-color: {t["hover_bg"]};
    border-color: {focus_ring};
}}
QPushButton.preset-pill:checked, QPushButton[class="preset-pill"]:checked {{
    background-color: {t["accent_subtle"]};
    color: {active_pill_fg};
    border: 2px solid {focus_ring};
}}
QPushButton.preset-pill:focus, QPushButton[class="preset-pill"]:focus {{
    border: 2px solid {focus_ring};
}}

/* Inputs, Editors & ComboBox Dropdowns */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {t["input_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 10px;
    color: {t["text"]};
}}
QPlainTextEdit, QTextEdit, QTextBrowser {{
    background-color: {t["editor_bg"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 10px 14px;
    color: {t["text"]};
}}
QPlainTextEdit[codeBlock="true"], QTextEdit[codeBlock="true"], QLabel[codeBlock="true"], QPlainTextEdit#CodeBlockEditor {{
    font-family: "JetBrains Mono", "Fira Code", "Cascadia Code", Consolas, "DejaVu Sans Mono", monospace;
    font-size: 10pt;
    background-color: {t["surface_alt"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 8px 12px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 2px solid {focus_ring};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled {{
    background-color: {t["surface"]};
    color: {t["text_disabled"]};
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border-left: 1px solid {t["divider"]};
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
    background-color: {t["surface_alt"]};
}}
{combo_arrow_rules}
QComboBox::down-arrow:on {{
    top: 1px;
}}
QComboBox QAbstractItemView {{
    background-color: {t["surface"]};
    color: {t["text"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: {t["accent"]};
    selection-color: {primary_btn_fg};
    outline: none;
}}

/* Containers, Checkboxes, Radios & Tooltips */
QGroupBox {{
    background-color: {t["surface"]};
    border: 1px solid {t["divider"]};
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: {t["text"]};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0px 6px;
    left: 10px;
    color: {t["text_muted"]};
}}

QScrollArea {{
    background-color: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QCheckBox, QRadioButton {{
    spacing: 6px;
    color: {t["text"]};
    background-color: transparent;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {t["border"]};
    background-color: {t["input_bg"]};
}}
QCheckBox::indicator {{
    border-radius: 4px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {t["accent"]};
}}
QCheckBox::indicator:checked {{
    background-color: {t["accent"]};
    border: 1px solid {t["accent"]};
{checkbox_checked_extra}}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QRadioButton::indicator:checked {{
    background-color: {primary_btn_fg};
    border: 4px solid {t["accent"]};
    width: 9px;
    height: 9px;
    border-radius: 8px;
}}

QToolTip {{
    background-color: {t["tooltip_bg"]};
    color: {t["tooltip_text"]};
    border: 1px solid {t["border"]};
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 12px;
}}

/* Hairline Splitters */
QSplitter::handle {{
    background-color: {t["divider"]};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}
QSplitter::handle:vertical {{
    height: 1px;
}}
QSplitter::handle:hover {{
    background-color: {t["accent"]};
}}

/* Right Dock Panels */
QDockWidget {{
    font-weight: 600;
    color: {t["text"]};
}}
QDockWidget::title {{
    background-color: {t["surface"]};
    padding: 8px 12px;
    border-bottom: 1px solid {t["divider"]};
    font-size: 12px;
    color: {t["text_muted"]};
}}

/* Minimal Quiet Status Bar */
QStatusBar {{
    background-color: {t["surface"]};
    border-top: 1px solid {t["divider"]};
    color: {t["text_muted"]};
    font-size: 12px;
}}
QStatusBar::item {{
    border: none;
}}

/* Subtle Unobtrusive Scrollbars */
QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 7px;
    margin: 2px 1px;
}}
QScrollBar::handle:vertical {{
    background: {t["scroll_handle"]};
    min-height: 28px;
    border-radius: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    border: none;
    background: transparent;
    height: 7px;
    margin: 1px 2px;
}}
QScrollBar::handle:horizontal {{
    background: {t["scroll_handle"]};
    min-width: 28px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {t["scroll_handle_hover"]};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QProgressBar {{
    border: 1px solid {t["border"]};
    border-radius: 6px;
    text-align: center;
    background-color: {t["surface_alt"]};
    color: {t["text"]};
    font-size: 11px;
}}
QProgressBar::chunk {{
    background-color: {t["accent"]};
    border-radius: 5px;
}}
"""


DARK_THEME: str = _build_theme_qss(DARK_TOKENS, is_dark=True, mode_tag="dark")
LIGHT_THEME: str = _build_theme_qss(LIGHT_TOKENS, is_dark=False, mode_tag="light")
SEPIA_THEME: str = _build_theme_qss(SEPIA_TOKENS, is_dark=False, mode_tag="sepia")

_THEMES_BY_MODE: Dict[str, str] = {
    "dark": DARK_THEME,
    "light": LIGHT_THEME,
    "sepia": SEPIA_THEME,
}


def get_theme_stylesheet(mode: str = DEFAULT_THEME_MODE) -> str:
    """Return the complete QSS stylesheet for `'light'`, `'dark'`, or `'sepia'`."""
    key = normalize_theme_mode(mode=mode)
    return _THEMES_BY_MODE[key]


# ---------------------------------------------------------------------------
# Theme-Adaptive Multi-Writer Fountain-Pen Icon & Vector Logo Engine
# ---------------------------------------------------------------------------

ICON_PALETTES: Dict[str, Dict[str, str]] = {
    "light": {
        "shield_bg": "#efede7",
        "shield_border": "#2b64a8",
        "card_bg": "#fdfcf9",
        "nib_fill": "#2b64a8",
        "nib_highlight": "#fdfcf9",
        "slit_ink": "#171a20",
        "collar_fill": "#b57415",
    },
    "dark": {
        "shield_bg": "#0f172a",
        "shield_border": "#5c9ce6",
        "card_bg": "#1e293b",
        "nib_fill": "#3b82f6",
        "nib_highlight": "#f8fafc",
        "slit_ink": "#0f172a",
        "collar_fill": "#f59e0b",
    },
    "sepia": {
        "shield_bg": "#e5dcc6",
        "shield_border": "#994c24",
        "card_bg": "#faf4e6",
        "nib_fill": "#994c24",
        "nib_highlight": "#fbf6ea",
        "slit_ink": "#2f251b",
        "collar_fill": "#a66712",
    },
}


class _HeadlessThemedIcon:
    """Lightweight themed icon descriptor returned when running without a Qt display."""

    def __init__(self, theme_mode: str, palette: Dict[str, str], svg: str):
        self.theme_mode = theme_mode
        self.palette = dict(palette)
        self.svg = svg

    def isNull(self) -> bool:
        return False


def get_icon_palette(dark: bool = False, mode: Optional[str] = None) -> Dict[str, str]:
    """Return a defensive copy of the Multi-Writer logo color palette for the active theme."""
    key = normalize_theme_mode(mode=mode, dark=dark)
    return dict(ICON_PALETTES[key])


def get_app_logo_svg(dark: bool = False, mode: Optional[str] = None) -> str:
    """Return the crisp 512x512 vector SVG Multi-Writer fountain-pen emblem themed to `mode`."""
    key = normalize_theme_mode(mode=mode, dark=dark)
    p = ICON_PALETTES[key]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" '
        f'aria-label="Multi-Writer Logo ({key})">'
        f'<rect x="32" y="32" width="448" height="448" rx="96" fill="{p["shield_bg"]}" '
        f'stroke="{p["shield_border"]}" stroke-width="10"/>'
        f'<rect x="56" y="56" width="400" height="400" rx="80" fill="{p["card_bg"]}"/>'
        f'<polygon points="256,110 340,230 300,380 212,380 172,230" fill="{p["nib_fill"]}"/>'
        f'<polygon points="256,160 290,240 270,360 242,360 222,240" fill="{p["nib_highlight"]}" fill-opacity="0.95"/>'
        f'<line x1="256" y1="120" x2="256" y2="250" stroke="{p["slit_ink"]}" stroke-width="7" stroke-linecap="round"/>'
        f'<circle cx="256" cy="262" r="12" fill="{p["slit_ink"]}"/>'
        f'<rect x="212" y="380" width="88" height="30" rx="4" fill="{p["collar_fill"]}"/>'
        "</svg>"
    )


def render_app_icon_pixmap(
    dark: bool = False,
    mode: Optional[str] = None,
    size: int = 128,
) -> Any:
    """
    Paint an antialiased, theme-adaptive Multi-Writer fountain-pen QPixmap using
    pure QtGui.QPainter (no QtSvg dependency). In headless mode, returns a
    structured dict descriptor with the active palette and SVG markup.
    """
    key = normalize_theme_mode(mode=mode, dark=dark)
    pal = ICON_PALETTES[key]
    px_size = max(16, int(size))

    try:
        from multi_writer.ui.qt_compat import QT_AVAILABLE, QtCore, QtGui
    except Exception as exc:
        log_suppressed(_logger, "qt_compat unavailable while rendering app icon pixmap", exc)
        QT_AVAILABLE = False
        QtCore = None
        QtGui = None

    if not QT_AVAILABLE or QtGui is None or QtCore is None:
        return {
            "theme_mode": key,
            "size": px_size,
            "palette": dict(pal),
            "svg": get_app_logo_svg(dark=(key == "dark"), mode=key),
        }

    pixmap = QtGui.QPixmap(px_size, px_size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)

    painter = QtGui.QPainter(pixmap)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        scale = px_size / 512.0
        painter.scale(scale, scale)

        # 1. Outer rounded shield
        outer_pen = QtGui.QPen(QtGui.QColor(pal["shield_border"]))
        outer_pen.setWidthF(10.0)
        painter.setPen(outer_pen)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(pal["shield_bg"])))
        painter.drawRoundedRect(QtCore.QRectF(32, 32, 448, 448), 96, 96)

        # 2. Inner editorial card
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(pal["card_bg"])))
        painter.drawRoundedRect(QtCore.QRectF(56, 56, 400, 400), 80, 80)

        # 3. Fountain pen nib outer body
        nib_poly = QtGui.QPolygonF([
            QtCore.QPointF(256, 110),
            QtCore.QPointF(340, 230),
            QtCore.QPointF(300, 380),
            QtCore.QPointF(212, 380),
            QtCore.QPointF(172, 230),
        ])
        painter.setBrush(QtGui.QBrush(QtGui.QColor(pal["nib_fill"])))
        painter.drawPolygon(nib_poly)

        # 4. Inner nib highlight
        hi_color = QtGui.QColor(pal["nib_highlight"])
        hi_color.setAlpha(242)
        hi_poly = QtGui.QPolygonF([
            QtCore.QPointF(256, 160),
            QtCore.QPointF(290, 240),
            QtCore.QPointF(270, 360),
            QtCore.QPointF(242, 360),
            QtCore.QPointF(222, 240),
        ])
        painter.setBrush(QtGui.QBrush(hi_color))
        painter.drawPolygon(hi_poly)

        # 5. Ink slit & breather hole
        slit_pen = QtGui.QPen(QtGui.QColor(pal["slit_ink"]))
        slit_pen.setWidthF(7.0)
        slit_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        painter.setPen(slit_pen)
        painter.drawLine(QtCore.QPointF(256, 120), QtCore.QPointF(256, 250))

        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(pal["slit_ink"])))
        painter.drawEllipse(QtCore.QRectF(244, 250, 24, 24))

        # 6. Metallic collar ring
        painter.setBrush(QtGui.QBrush(QtGui.QColor(pal["collar_fill"])))
        painter.drawRoundedRect(QtCore.QRectF(212, 380, 88, 30), 4, 4)
    finally:
        painter.end()

    return pixmap


def build_themed_app_icon(dark: bool = False, mode: Optional[str] = None) -> Any:
    """
    Build a multi-resolution theme-adaptive QIcon (32/64/128/256 px) matching
    the active editorial theme (`'light'`, `'dark'`, or `'sepia'`).
    """
    key = normalize_theme_mode(mode=mode, dark=dark)
    pal = ICON_PALETTES[key]
    svg = get_app_logo_svg(dark=(key == "dark"), mode=key)

    try:
        from multi_writer.ui.qt_compat import QT_AVAILABLE, QtGui
    except Exception as exc:
        log_suppressed(_logger, "qt_compat unavailable while building themed app icon", exc)
        QT_AVAILABLE = False
        QtGui = None

    if not QT_AVAILABLE or QtGui is None:
        return _HeadlessThemedIcon(theme_mode=key, palette=pal, svg=svg)

    icon = QtGui.QIcon()
    for sz in (32, 64, 128, 256):
        pm = render_app_icon_pixmap(dark=(key == "dark"), mode=key, size=sz)
        if isinstance(pm, QtGui.QPixmap) and not pm.isNull():
            icon.addPixmap(pm)
    return icon


# ---------------------------------------------------------------------------
# 1366x768 Compact Laptop Viewport Ergonomics Helper
# ---------------------------------------------------------------------------


def _estimate_widget_width(widget: Any, fallback_px: int = 80) -> int:
    """Safely estimate a widget's rendered width across both real Qt and headless stubs."""
    if widget is None:
        return 0
    if hasattr(widget, "isHidden"):
        try:
            if widget.isHidden():
                return 0
        except Exception as exc:
            log_suppressed(_logger, "Checking widget.isHidden() failed during viewport audit", exc)

    max_w: Optional[int] = None
    if callable(getattr(widget, "maximumWidth", None)):
        try:
            mw = int(widget.maximumWidth())
            if 0 < mw < 10000:
                max_w = mw
        except Exception as exc:
            log_suppressed(_logger, "Reading widget.maximumWidth() failed", exc)

    hint_w: Optional[int] = None
    if callable(getattr(widget, "sizeHint", None)):
        try:
            sh = widget.sizeHint()
            if sh is not None and callable(getattr(sh, "width", None)):
                w = int(sh.width())
                if w > 0:
                    hint_w = w
        except Exception as exc:
            log_suppressed(_logger, "Reading widget.sizeHint() failed", exc)

    if hint_w is None:
        text_fn = getattr(widget, "text", None)
        if callable(text_fn):
            try:
                txt = str(text_fn() or "")
                hint_w = max(36, len(txt) * 7 + 22)
            except Exception as exc:
                log_suppressed(_logger, "Estimating widget text width failed", exc)
        elif callable(getattr(widget, "currentText", None)):
            try:
                txt = str(widget.currentText() or "")
                hint_w = max(54, len(txt) * 7 + 34)
            except Exception as exc:
                log_suppressed(_logger, "Estimating combobox text width failed", exc)

    est = hint_w if hint_w is not None else fallback_px
    if max_w is not None:
        est = min(est, max_w)
    explicit_cap = getattr(widget, "_mw_compact_max_width", None)
    if isinstance(explicit_cap, int) and explicit_cap > 0:
        est = min(est, explicit_cap)
    return max(0, int(est))


def apply_compact_viewport_ergonomics(
    window: Any,
    width: int = 1366,
    height: int = 768,
) -> Dict[str, Any]:
    """Ensure toolbars, tab bar, binder, and status widgets never clip on 1366x768 laptop displays.

    Returns a structured ergonomics report suitable for both runtime inspection
    and automated layout verification across headless and real PySide6 runners.
    """
    vp_w = max(640, int(width))
    vp_h = max(480, int(height))
    compact = vp_w <= 1440 or vp_h <= 820
    adjustments: List[str] = []

    if window is None:
        return {
            "viewport": (vp_w, vp_h),
            "compact_applied": compact,
            "toolbar_overflow": False,
            "statusbar_overflow": False,
            "estimated_toolbar_width": 0,
            "estimated_statusbar_width": 0,
            "workspace_available_width": vp_w,
            "tab_scroll_buttons_enabled": False,
            "adjustments": adjustments,
        }

    # 1. Clamp window minimum size & resize cleanly within viewport bounds
    if callable(getattr(window, "setMinimumSize", None)):
        try:
            window.setMinimumSize(min(960, vp_w), min(580, vp_h))
            adjustments.append("clamped_window_minimum_size")
        except Exception as exc:
            log_suppressed(_logger, "window.setMinimumSize() failed during viewport ergonomics", exc)

    if callable(getattr(window, "resize", None)):
        try:
            window.resize(vp_w, vp_h)
            adjustments.append(f"resized_viewport_{vp_w}x{vp_h}")
        except Exception as exc:
            log_suppressed(_logger, "window.resize() failed during viewport ergonomics", exc)

    # 2. Keep Activity Rail & Binder compact so central workspace retains generous breathing room
    rail_width = 56 if compact else 60
    rail = getattr(window, "activity_rail", None)
    if rail is not None and callable(getattr(rail, "setFixedWidth", None)):
        try:
            rail.setFixedWidth(rail_width)
            adjustments.append(f"rail_width_{rail_width}px")
        except Exception as exc:
            log_suppressed(_logger, "Failed setting Activity Rail width", exc)

    binder_width = min(200, max(160, vp_w // 7)) if compact else 230
    binder_visible = bool(getattr(window, "binder_visible", True))
    binder_panel = getattr(window, "binder_panel", None)
    if binder_panel is not None and callable(getattr(binder_panel, "setMaximumWidth", None)):
        try:
            binder_panel.setMaximumWidth(280 if compact else 360)
            adjustments.append("clamped_binder_max_width")
        except Exception as exc:
            log_suppressed(_logger, "Failed clamping binder_panel maximum width", exc)

    splitter = getattr(window, "main_splitter", None)
    workspace_w = max(480, vp_w - rail_width - (binder_width if binder_visible else 0))
    if splitter is not None and callable(getattr(splitter, "setSizes", None)):
        try:
            splitter.setSizes([binder_width if binder_visible else 0, workspace_w])
            adjustments.append(f"splitter_sizes_{binder_width}_{workspace_w}")
        except Exception as exc:
            log_suppressed(_logger, "Failed balancing main_splitter sizes for compact viewport", exc)

    # 3. Guarantee QTabWidget tab bar uses scroll buttons + right-elide so 14 tabs never overflow
    tab_scroll_ok = False
    tabs = getattr(window, "tabs", None)
    if tabs is not None:
        if callable(getattr(tabs, "setUsesScrollButtons", None)):
            try:
                tabs.setUsesScrollButtons(True)
                tab_scroll_ok = True
            except Exception as exc:
                log_suppressed(_logger, "tabs.setUsesScrollButtons(True) failed", exc)
        tab_bar = tabs.tabBar() if callable(getattr(tabs, "tabBar", None)) else None
        if tab_bar is not None:
            if callable(getattr(tab_bar, "setUsesScrollButtons", None)):
                try:
                    tab_bar.setUsesScrollButtons(True)
                    tab_scroll_ok = True
                except Exception as exc:
                    log_suppressed(_logger, "tabBar.setUsesScrollButtons(True) failed", exc)
            if callable(getattr(tab_bar, "setExpanding", None)):
                try:
                    tab_bar.setExpanding(False)
                    tab_scroll_ok = True
                except Exception as exc:
                    log_suppressed(_logger, "tabBar.setExpanding(False) failed", exc)
            if callable(getattr(tab_bar, "setElideMode", None)):
                try:
                    from .headless_qt import Qt

                    if hasattr(Qt, "TextElideMode"):
                        tab_bar.setElideMode(Qt.TextElideMode.ElideRight)
                        tab_scroll_ok = True
                except Exception as exc:
                    log_suppressed(_logger, "tabBar.setElideMode() failed", exc)
            adjustments.append("tabbar_scroll_and_elide_enabled")

    # 4. Clamp toolbar spacing & audit toolbar width against viewport
    tb = getattr(window, "main_toolbar", None)
    tb_est_width = 0
    if tb is not None:
        if compact and callable(getattr(tb, "setContentsMargins", None)):
            try:
                tb.setContentsMargins(4, 2, 4, 2)
                adjustments.append("compact_toolbar_margins")
            except Exception as exc:
                log_suppressed(_logger, "main_toolbar.setContentsMargins() failed", exc)
        if not (callable(getattr(tb, "isHidden", None)) and tb.isHidden()):
            tb_actions = list(getattr(tb, "_actions", []))
            if not tb_actions and callable(getattr(tb, "actions", None)):
                try:
                    tb_actions = list(tb.actions())
                except Exception as exc:
                    log_suppressed(_logger, "main_toolbar.actions() failed", exc)
            for act in tb_actions:
                txt = str(act.text() if callable(getattr(act, "text", None)) else "")
                if txt:
                    tb_est_width += max(48, len(txt) * 7 + 22)
            for w_child in getattr(tb, "_widgets", []) or []:
                tb_est_width += _estimate_widget_width(w_child, fallback_px=76)
            tb_est_width += 24  # outer padding

    # 5. Clamp status bar widgets & selectors so every status chip fits cleanly inside 1366px
    narrow = vp_w < 1100
    sb_caps: Dict[str, int] = {
        "status_lbl": 165 if narrow else (210 if compact else 280),
        "stats_chip": 130 if narrow else (155 if compact else 200),
        "goal_chip": 125 if narrow else (145 if compact else 185),
        "pace_chip": 165 if compact else 210,
        "vault_chip": 100 if narrow else (120 if compact else 170),
        "btn_zoom_out": 28,
        "btn_zoom_reset": 48,
        "btn_zoom_in": 28,
        "focus_preset_combo": 140 if narrow else (162 if compact else 200),
        "suite_lang_combo": 56 if narrow else (64 if compact else 76),
    }
    sb_est_width = 16
    for attr, cap_px in sb_caps.items():
        w = getattr(window, attr, None)
        if w is None:
            continue
        if attr == "pace_chip" and vp_w < 1100 and callable(getattr(w, "setVisible", None)):
            try:
                w.setVisible(False)
                adjustments.append("hid_secondary_pace_chip_narrow_viewport")
                continue
            except Exception as exc:
                log_suppressed(_logger, "Hiding pace_chip on narrow viewport failed", exc)
        if callable(getattr(w, "setMaximumWidth", None)):
            try:
                w.setMaximumWidth(cap_px)
            except Exception as exc:
                log_suppressed(_logger, f"setMaximumWidth({cap_px}) failed for {attr}", exc)
        try:
            w._mw_compact_max_width = cap_px
        except Exception as exc:
            log_suppressed(_logger, f"Recording compact max width failed for {attr}", exc)
        sb_est_width += _estimate_widget_width(w, fallback_px=min(cap_px, 80)) + 4
    adjustments.append("clamped_statusbar_chips")

    report: Dict[str, Any] = {
        "viewport": (vp_w, vp_h),
        "compact_applied": compact,
        "toolbar_overflow": tb_est_width > vp_w,
        "statusbar_overflow": sb_est_width > vp_w,
        "estimated_toolbar_width": tb_est_width,
        "estimated_statusbar_width": sb_est_width,
        "workspace_available_width": workspace_w,
        "tab_scroll_buttons_enabled": tab_scroll_ok,
        "adjustments": adjustments,
    }
    try:
        window._viewport_ergonomics = report
    except Exception as exc:
        log_suppressed(_logger, "Storing _viewport_ergonomics metadata on window failed", exc)
    return report
