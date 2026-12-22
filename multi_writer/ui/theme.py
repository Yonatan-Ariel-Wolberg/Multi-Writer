"""
Multi-Writer — Semantic Design Tokens & Dark/Light QSS Stylesheets
======================================================================
Module:       multi_writer.ui.theme
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (typing)

Purpose:
    Defines Multi-Writer's high-contrast semantic color tokens (`DARK_TOKENS`,
    `LIGHT_TOKENS`) and complete Qt Style Sheet (`DARK_THEME`, `LIGHT_THEME`)
    definitions applied uniformly across windows, docks, editors, and dialogs.

Key Invariants & Design Notes:
    - Zero Qt import dependency so headless modules and HTML preview generators
      can call `get_theme_tokens(dark=...)` without triggering GUI initialization.
    - Returns a defensive copy from `get_theme_tokens()` to prevent cross-widget
      mutation of shared palette dictionaries.
"""

from typing import Dict

DARK_TOKENS: Dict[str, str] = {
    "bg": "#0b0f19",
    "surface": "#111827",
    "surface_alt": "#1e293b",
    "border": "#334155",
    "divider": "#1f2937",
    "text": "#f8fafc",
    "text_muted": "#94a3b8",
    "accent": "#6366f1",
    "accent_hover": "#818cf8",
    "selection_bg": "#312e81",
    "selection_text": "#e0e7ff",
    "hover_bg": "#1e293b",
    "input_bg": "#0f172a",
    "card_bg": "#1e293b",
    "card_border": "#334155",
    "success": "#10b981",
    "warning": "#f59e0b",
    "danger": "#ef4444",
}

LIGHT_TOKENS: Dict[str, str] = {
    "bg": "#f8fafc",
    "surface": "#ffffff",
    "surface_alt": "#f1f5f9",
    "border": "#cbd5e1",
    "divider": "#e2e8f0",
    "text": "#0f172a",
    "text_muted": "#475569",
    "accent": "#4f46e5",
    "accent_hover": "#6366f1",
    "selection_bg": "#e0e7ff",
    "selection_text": "#312e81",
    "hover_bg": "#f1f5f9",
    "input_bg": "#ffffff",
    "card_bg": "#ffffff",
    "card_border": "#cbd5e1",
    "success": "#059669",
    "warning": "#d97706",
    "danger": "#dc2626",
}


def get_theme_tokens(dark: bool = True) -> Dict[str, str]:
    """Return a copy of semantic hex color tokens for the requested theme mode."""
    return dict(DARK_TOKENS if dark else LIGHT_TOKENS)


LIGHT_THEME = """
QMainWindow, QWidget {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
}

QDialog, QMessageBox {
    background-color: #ffffff;
    color: #0f172a;
}

QFrame {
    color: #0f172a;
}

QLabel {
    background-color: transparent;
    color: #0f172a;
}
QLabel:disabled {
    color: #94a3b8;
}

QMenuBar {
    background-color: #ffffff;
    color: #0f172a;
    border-bottom: 1px solid #e2e8f0;
    padding: 2px 6px;
    font-weight: 500;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 8px;
    border-radius: 4px;
    color: #0f172a;
}
QMenuBar::item:selected, QMenuBar::item:pressed {
    background-color: #f1f5f9;
    color: #4f46e5;
}

QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
    color: #0f172a;
    background-color: transparent;
}
QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
QMenu::item:disabled {
    color: #94a3b8;
}
QMenu::separator {
    height: 1px;
    background-color: #e2e8f0;
    margin: 4px 6px;
}

QToolBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    spacing: 4px;
    padding: 3px 8px;
}
QToolBar::separator {
    width: 1px;
    background-color: #e2e8f0;
    margin: 4px 6px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 500;
    color: #0f172a;
}
QToolButton:hover {
    background-color: #f1f5f9;
    border-color: #cbd5e1;
}
QToolButton:pressed {
    background-color: #e2e8f0;
}
QToolButton:checked {
    background-color: #e0e7ff;
    color: #3730a3;
    border-color: #c7d2fe;
}
QToolButton::menu-indicator {
    image: none;
    width: 0px;
}

/* Activity Rail & Semantic Shell Surfaces */
QFrame#ActivityRail {
    background-color: #f1f5f9;
    border-right: 1px solid #e2e8f0;
}
QToolButton#ActivityButton {
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    color: #475569;
    font-size: 11px;
    font-weight: 600;
    padding: 6px 2px;
    margin: 1px 0px;
}
QToolButton#ActivityButton:hover {
    background-color: #e2e8f0;
    color: #0f172a;
}
QToolButton#ActivityButton:checked {
    background-color: #ffffff;
    border-left: 3px solid #4f46e5;
    color: #4f46e5;
    font-weight: 700;
}
QToolButton#ActivityUtilButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #475569;
    font-size: 15px;
    padding: 6px;
    margin: 2px 6px;
}
QToolButton#ActivityUtilButton:hover {
    background-color: #e2e8f0;
    color: #0f172a;
}
QToolButton#ActivityUtilButton:checked {
    background-color: #e0e7ff;
    color: #4f46e5;
    border-color: #c7d2fe;
}

QFrame#BinderContainer {
    background-color: #ffffff;
    border-right: 1px solid #e2e8f0;
}
QFrame#BinderHeader {
    background-color: #f8fafc;
    border-bottom: 1px solid #e2e8f0;
}

QFrame#DocBreadcrumb {
    background-color: #f8fafc;
    border-bottom: 1px solid #e2e8f0;
}
QLabel#BreadcrumbModePill {
    background-color: #e0e7ff;
    color: #3730a3;
    border: 1px solid #c7d2fe;
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}

QFrame#FindReplaceBar {
    background-color: #f8fafc;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
}
QLabel#lbl_matches {
    color: #64748b;
    font-size: 12px;
    padding: 0px 6px;
}

/* Compact Workspace Sub-Tabs */
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    background-color: #ffffff;
    border-radius: 6px;
    top: -1px;
}
QTabBar::tab {
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    border-bottom: none;
    padding: 7px 14px;
    font-size: 12px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
    color: #475569;
}
QTabBar::tab:hover {
    background: #e2e8f0;
    color: #0f172a;
}
QTabBar::tab:selected {
    background: #ffffff;
    border-bottom: 2px solid #4f46e5;
    color: #4f46e5;
    font-weight: 600;
}

/* Trees, Lists & Tables */
QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 4px;
    outline: none;
}
QTableWidget {
    alternate-background-color: #f8fafc;
    gridline-color: #e2e8f0;
}
QTableWidget::item {
    padding: 4px 6px;
    color: #0f172a;
}
QTableWidget::item:selected {
    background-color: #e0e7ff;
    color: #312e81;
}
QTableCornerButton::section {
    background-color: #f1f5f9;
    border: none;
    border-right: 1px solid #cbd5e1;
    border-bottom: 1px solid #cbd5e1;
}
QTreeView::item, QListWidget::item {
    padding: 5px 8px;
    border-radius: 4px;
    color: #0f172a;
}
QTreeView::item:hover, QListWidget::item:hover {
    background-color: #f1f5f9;
}
QTreeView::item:selected, QListWidget::item:selected {
    background-color: #e0e7ff;
    color: #3730a3;
    font-weight: 500;
}

QHeaderView::section {
    background-color: #f8fafc;
    border: none;
    border-right: 1px solid #e2e8f0;
    border-bottom: 1px solid #cbd5e1;
    padding: 6px 8px;
    font-weight: 600;
    color: #475569;
}

/* Buttons & Semantic Variants */
QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 5px 12px;
    font-weight: 500;
    color: #0f172a;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QPushButton:checked {
    background-color: #e0e7ff;
    border-color: #6366f1;
    color: #3730a3;
}
QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}
QPushButton[variant="primary"] {
    background-color: #4f46e5;
    border: 1px solid #4338ca;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: #4338ca;
    border-color: #3730a3;
}
QPushButton[variant="primary"]:pressed {
    background-color: #3730a3;
}
QPushButton[variant="subtle"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 7px;
    color: #475569;
    font-size: 12px;
    font-weight: 500;
}
QPushButton[variant="subtle"]:hover {
    background-color: #e2e8f0;
    color: #0f172a;
}
QPushButton[variant="subtle"]:pressed {
    background-color: #cbd5e1;
}
QPushButton[variant="subtle"]:checked {
    background-color: #e0e7ff;
    color: #4f46e5;
    border-color: #c7d2fe;
}

/* Inputs, Editors & ComboBox Dropdowns */
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 5px 9px;
    color: #0f172a;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #4f46e5;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid #e2e8f0;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
    outline: none;
}

/* Containers, Checkboxes, Radios & Tooltips */
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    margin-top: 12px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #334155;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0px 6px;
    left: 10px;
    color: #334155;
}

QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

QCheckBox, QRadioButton {
    spacing: 6px;
    color: #0f172a;
    background-color: transparent;
}
QCheckBox::indicator, QRadioButton::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid #94a3b8;
    background-color: #ffffff;
}
QCheckBox::indicator {
    border-radius: 3px;
}
QRadioButton::indicator {
    border-radius: 8px;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background-color: #4f46e5;
    border-color: #4f46e5;
}

QToolTip {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 12px;
}

QSplitter::handle {
    background-color: #e2e8f0;
}
QSplitter::handle:hover {
    background-color: #4f46e5;
}

QDockWidget {
    font-weight: 600;
    color: #0f172a;
}
QDockWidget::title {
    background-color: #f1f5f9;
    padding: 7px 10px;
    border-bottom: 1px solid #e2e8f0;
    font-size: 12px;
    color: #334155;
}

QStatusBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
    color: #475569;
    font-size: 12px;
}
QStatusBar::item {
    border: none;
}

QScrollBar:vertical {
    border: none;
    background: #f1f5f9;
    width: 8px;
    border-radius: 4px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #cbd5e1;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #94a3b8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    border: none;
    background: #f1f5f9;
    height: 8px;
    border-radius: 4px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: #cbd5e1;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #94a3b8;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QProgressBar {
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    text-align: center;
    background-color: #f1f5f9;
    color: #0f172a;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: #4f46e5;
    border-radius: 5px;
}
"""

DARK_THEME = """
QMainWindow, QWidget {
    background-color: #0b0f19;
    color: #f8fafc;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    selection-background-color: #6366f1;
    selection-color: #ffffff;
}

QDialog, QMessageBox {
    background-color: #111827;
    color: #f8fafc;
}

QFrame {
    color: #f8fafc;
}

QLabel {
    background-color: transparent;
    color: #f8fafc;
}
QLabel:disabled {
    color: #64748b;
}

QMenuBar {
    background-color: #111827;
    color: #e2e8f0;
    border-bottom: 1px solid #1f2937;
    padding: 2px 6px;
    font-weight: 500;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 8px;
    border-radius: 4px;
    color: #e2e8f0;
}
QMenuBar::item:selected, QMenuBar::item:pressed {
    background-color: #1e293b;
    color: #818cf8;
}

QMenu {
    background-color: #111827;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
    color: #e5e7eb;
    background-color: transparent;
}
QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
QMenu::item:disabled {
    color: #64748b;
}
QMenu::separator {
    height: 1px;
    background-color: #1f2937;
    margin: 4px 6px;
}

QToolBar {
    background-color: #111827;
    border-bottom: 1px solid #1f2937;
    spacing: 4px;
    padding: 3px 8px;
}
QToolBar::separator {
    width: 1px;
    background-color: #1f2937;
    margin: 4px 6px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 500;
    color: #e2e8f0;
}
QToolButton:hover {
    background-color: #1e293b;
    border-color: #334155;
}
QToolButton:pressed {
    background-color: #334155;
}
QToolButton:checked {
    background-color: #312e81;
    color: #e0e7ff;
    border-color: #4f46e5;
}
QToolButton::menu-indicator {
    image: none;
    width: 0px;
}

/* Activity Rail & Semantic Shell Surfaces */
QFrame#ActivityRail {
    background-color: #0d1322;
    border-right: 1px solid #1f2937;
}
QToolButton#ActivityButton {
    background-color: transparent;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    color: #94a3b8;
    font-size: 11px;
    font-weight: 600;
    padding: 6px 2px;
    margin: 1px 0px;
}
QToolButton#ActivityButton:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QToolButton#ActivityButton:checked {
    background-color: #172033;
    border-left: 3px solid #818cf8;
    color: #e0e7ff;
    font-weight: 700;
}
QToolButton#ActivityUtilButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #94a3b8;
    font-size: 15px;
    padding: 6px;
    margin: 2px 6px;
}
QToolButton#ActivityUtilButton:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QToolButton#ActivityUtilButton:checked {
    background-color: #312e81;
    color: #e0e7ff;
    border-color: #4f46e5;
}

QFrame#BinderContainer {
    background-color: #111827;
    border-right: 1px solid #1f2937;
}
QFrame#BinderHeader {
    background-color: #0f172a;
    border-bottom: 1px solid #1f2937;
}

QFrame#DocBreadcrumb {
    background-color: #0f172a;
    border-bottom: 1px solid #1f2937;
}
QLabel#BreadcrumbModePill {
    background-color: #1e1b4b;
    color: #c7d2fe;
    border: 1px solid #4338ca;
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}

QFrame#FindReplaceBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
}
QLabel#lbl_matches {
    color: #94a3b8;
    font-size: 12px;
    padding: 0px 6px;
}

/* Compact Workspace Sub-Tabs */
QTabWidget::pane {
    border: 1px solid #1f2937;
    background-color: #111827;
    border-radius: 6px;
    top: -1px;
}
QTabBar::tab {
    background: #0b0f19;
    border: 1px solid #1f2937;
    border-bottom: none;
    padding: 7px 14px;
    font-size: 12px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
    color: #94a3b8;
}
QTabBar::tab:hover {
    background: #1e293b;
    color: #f1f5f9;
}
QTabBar::tab:selected {
    background: #111827;
    border-bottom: 2px solid #818cf8;
    color: #818cf8;
    font-weight: 600;
}

/* Trees, Lists & Tables */
QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #111827;
    color: #f8fafc;
    border: 1px solid #1f2937;
    border-radius: 6px;
    padding: 4px;
    outline: none;
}
QTableWidget {
    alternate-background-color: #172033;
    gridline-color: #1f2937;
}
QTableWidget::item {
    padding: 4px 6px;
    color: #f8fafc;
}
QTableWidget::item:selected {
    background-color: #312e81;
    color: #e0e7ff;
}
QTableCornerButton::section {
    background-color: #0f172a;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
}
QTreeView::item, QListWidget::item {
    padding: 5px 8px;
    border-radius: 4px;
    color: #e2e8f0;
}
QTreeView::item:hover, QListWidget::item:hover {
    background-color: #1e293b;
}
QTreeView::item:selected, QListWidget::item:selected {
    background-color: #312e81;
    color: #e0e7ff;
    font-weight: 500;
}

QHeaderView::section {
    background-color: #0f172a;
    border: none;
    border-right: 1px solid #1f2937;
    border-bottom: 1px solid #334155;
    padding: 6px 8px;
    color: #94a3b8;
    font-weight: 600;
}

/* Buttons & Semantic Variants */
QPushButton {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 12px;
    color: #f8fafc;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #475569;
}
QPushButton:checked {
    background-color: #312e81;
    border-color: #6366f1;
    color: #e0e7ff;
}
QPushButton:disabled {
    background-color: #111827;
    color: #475569;
    border-color: #1f2937;
}
QPushButton[variant="primary"] {
    background-color: #6366f1;
    border: 1px solid #818cf8;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: #4f46e5;
    border-color: #818cf8;
}
QPushButton[variant="primary"]:pressed {
    background-color: #4338ca;
}
QPushButton[variant="subtle"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 3px 7px;
    color: #94a3b8;
    font-size: 12px;
    font-weight: 500;
}
QPushButton[variant="subtle"]:hover {
    background-color: #1e293b;
    color: #f8fafc;
}
QPushButton[variant="subtle"]:pressed {
    background-color: #334155;
}
QPushButton[variant="subtle"]:checked {
    background-color: #312e81;
    color: #e0e7ff;
    border-color: #4f46e5;
}

/* Inputs, Editors & ComboBox Dropdowns */
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 9px;
    color: #f8fafc;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #818cf8;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled {
    background-color: #111827;
    color: #64748b;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid #334155;
    border-top-right-radius: 6px;
    border-bottom-right-radius: 6px;
}
QComboBox QAbstractItemView {
    background-color: #111827;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
    outline: none;
}

/* Containers, Checkboxes, Radios & Tooltips */
QGroupBox {
    background-color: #111827;
    border: 1px solid #334155;
    border-radius: 6px;
    margin-top: 12px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #e2e8f0;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0px 6px;
    left: 10px;
    color: #cbd5e1;
}

QScrollArea {
    background-color: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

QCheckBox, QRadioButton {
    spacing: 6px;
    color: #e2e8f0;
    background-color: transparent;
}
QCheckBox::indicator, QRadioButton::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid #475569;
    background-color: #0f172a;
}
QCheckBox::indicator {
    border-radius: 3px;
}
QRadioButton::indicator {
    border-radius: 8px;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background-color: #6366f1;
    border-color: #818cf8;
}

QToolTip {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 5px;
    padding: 5px 8px;
    font-size: 12px;
}

QSplitter::handle {
    background-color: #1f2937;
}
QSplitter::handle:hover {
    background-color: #6366f1;
}

QDockWidget {
    font-weight: 600;
    color: #f8fafc;
}
QDockWidget::title {
    background-color: #0f172a;
    padding: 7px 10px;
    border-bottom: 1px solid #1f2937;
    font-size: 12px;
    color: #94a3b8;
}

QStatusBar {
    background-color: #111827;
    border-top: 1px solid #1f2937;
    color: #94a3b8;
    font-size: 12px;
}
QStatusBar::item {
    border: none;
}

QScrollBar:vertical {
    border: none;
    background: #0b0f19;
    width: 8px;
    border-radius: 4px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #334155;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    border: none;
    background: #0b0f19;
    height: 8px;
    border-radius: 4px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: #334155;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #475569;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QProgressBar {
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    background-color: #0f172a;
    color: #e5e7eb;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: #6366f1;
    border-radius: 5px;
}
"""
