"""
Modern Dark and Light Stylesheets for Multi-Writer.
Carefully tuned typography, contrast, and visual accents for deep-focus writing.
"""

LIGHT_THEME = """
QMainWindow, QWidget {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 13px;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
}

QMenuBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    padding: 3px 6px;
    font-weight: 500;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 8px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #f1f5f9;
    color: #4f46e5;
}

QMenu {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 6px;
}
QMenu::item {
    padding: 6px 20px 6px 12px;
    border-radius: 5px;
}
QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
QMenu::separator {
    height: 1px;
    background-color: #e2e8f0;
    margin: 4px 6px;
}

QToolBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    spacing: 6px;
    padding: 4px 8px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 500;
}
QToolButton:hover {
    background-color: #f1f5f9;
    border-color: #cbd5e1;
}
QToolButton:pressed {
    background-color: #e2e8f0;
}

QTabWidget::pane {
    border: 1px solid #e2e8f0;
    background-color: #ffffff;
    border-radius: 8px;
    top: -1px;
}
QTabBar::tab {
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    border-bottom: none;
    padding: 9px 18px;
    margin-right: 3px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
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

QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 6px;
    outline: none;
}
QTreeView::item, QListWidget::item {
    padding: 5px 8px;
    border-radius: 4px;
}
QTreeView::item:hover, QListWidget::item:hover {
    background-color: #f8fafc;
}
QTreeView::item:selected, QListWidget::item:selected {
    background-color: #e0e7ff;
    color: #3730a3;
    font-weight: 500;
}

QHeaderView::section {
    background-color: #f8fafc;
    border: none;
    border-bottom: 1px solid #cbd5e1;
    padding: 7px;
    font-weight: 600;
    color: #475569;
}

QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 14px;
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

QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 10px;
    color: #0f172a;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #4f46e5;
}

QSplitter::handle {
    background-color: #e2e8f0;
}
QSplitter::handle:hover {
    background-color: #4f46e5;
}

QDockWidget {
    font-weight: 600;
}
QDockWidget::title {
    background-color: #f1f5f9;
    padding: 8px;
    border-bottom: 1px solid #e2e8f0;
    font-size: 12px;
    color: #334155;
}

QStatusBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
    color: #64748b;
    font-size: 12px;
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

QMenuBar {
    background-color: #111827;
    border-bottom: 1px solid #1f2937;
    padding: 3px 6px;
    font-weight: 500;
}
QMenuBar::item {
    background-color: transparent;
    padding: 4px 8px;
    border-radius: 4px;
}
QMenuBar::item:selected {
    background-color: #1f2937;
    color: #818cf8;
}

QMenu {
    background-color: #111827;
    border: 1px solid #374151;
    border-radius: 8px;
    padding: 6px;
}
QMenu::item {
    padding: 6px 20px 6px 12px;
    border-radius: 5px;
    color: #e5e7eb;
}
QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
QMenu::separator {
    height: 1px;
    background-color: #1f2937;
    margin: 4px 6px;
}

QToolBar {
    background-color: #111827;
    border-bottom: 1px solid #1f2937;
    spacing: 6px;
    padding: 4px 8px;
}
QToolButton {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 8px;
    font-weight: 500;
    color: #e5e7eb;
}
QToolButton:hover {
    background-color: #1f2937;
    border-color: #374151;
}
QToolButton:pressed {
    background-color: #374151;
}

QTabWidget::pane {
    border: 1px solid #1f2937;
    background-color: #111827;
    border-radius: 8px;
    top: -1px;
}
QTabBar::tab {
    background: #0b0f19;
    border: 1px solid #1f2937;
    border-bottom: none;
    padding: 9px 18px;
    margin-right: 3px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    font-weight: 500;
    color: #94a3b8;
}
QTabBar::tab:hover {
    background: #1f2937;
    color: #f1f5f9;
}
QTabBar::tab:selected {
    background: #111827;
    border-bottom: 2px solid #818cf8;
    color: #818cf8;
    font-weight: 600;
}

QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #111827;
    border: 1px solid #1f2937;
    border-radius: 8px;
    padding: 6px;
    color: #f8fafc;
    outline: none;
}
QTreeView::item, QListWidget::item {
    padding: 5px 8px;
    border-radius: 4px;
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
    background-color: #0b0f19;
    border: none;
    border-bottom: 1px solid #374151;
    padding: 7px;
    color: #94a3b8;
    font-weight: 600;
}

QPushButton {
    background-color: #1f2937;
    border: 1px solid #374151;
    border-radius: 6px;
    padding: 6px 14px;
    color: #f8fafc;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #374151;
    border-color: #4b5563;
}
QPushButton:pressed {
    background-color: #4b5563;
}

QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QComboBox {
    background-color: #111827;
    border: 1px solid #374151;
    border-radius: 6px;
    padding: 6px 10px;
    color: #f8fafc;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid #818cf8;
}

QSplitter::handle {
    background-color: #1f2937;
}
QSplitter::handle:hover {
    background-color: #6366f1;
}

QDockWidget {
    font-weight: 600;
}
QDockWidget::title {
    background-color: #111827;
    padding: 8px;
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

QScrollBar:vertical {
    border: none;
    background: #0b0f19;
    width: 8px;
    border-radius: 4px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #374151;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #4b5563;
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
    background: #374151;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #4b5563;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QProgressBar {
    border: 1px solid #374151;
    border-radius: 6px;
    text-align: center;
    background-color: #0b0f19;
    color: #e5e7eb;
    font-size: 11px;
}
QProgressBar::chunk {
    background-color: #6366f1;
    border-radius: 5px;
}
"""
