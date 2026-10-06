"""
Modern Dark and Light Stylesheets for Multi-Writer.
Carefully tuned typography and contrast for deep-focus writing.
"""

LIGHT_THEME = """
QMainWindow, QWidget {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
}
QMenuBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    padding: 2px;
}
QMenuBar::item:selected {
    background-color: #f1f5f9;
    border-radius: 4px;
}
QMenu {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item:selected {
    background-color: #3b82f6;
    color: #ffffff;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #e2e8f0;
    background-color: #ffffff;
    border-radius: 6px;
}
QTabBar::tab {
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    padding: 8px 16px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background: #ffffff;
    border-bottom-color: #ffffff;
    color: #2563eb;
    font-weight: 600;
}
QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 4px;
}
QHeaderView::section {
    background-color: #f8fafc;
    border: none;
    border-bottom: 1px solid #cbd5e1;
    padding: 6px;
    font-weight: 600;
}
QPushButton {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    padding: 5px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #f1f5f9;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #e2e8f0;
}
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 5px;
    padding: 6px;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #3b82f6;
}
QDockWidget {
    font-weight: 600;
}
QDockWidget::title {
    background-color: #f1f5f9;
    padding: 6px;
    border-bottom: 1px solid #e2e8f0;
}
QProgressBar {
    border: 1px solid #cbd5e1;
    border-radius: 4px;
    text-align: center;
    background-color: #f1f5f9;
}
QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 3px;
}
"""

DARK_THEME = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #f8fafc;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    font-size: 13px;
}
QMenuBar {
    background-color: #1e293b;
    border-bottom: 1px solid #334155;
    padding: 2px;
}
QMenuBar::item:selected {
    background-color: #334155;
    border-radius: 4px;
}
QMenu {
    background-color: #1e293b;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item:selected {
    background-color: #3b82f6;
    color: #ffffff;
    border-radius: 4px;
}
QTabWidget::pane {
    border: 1px solid #334155;
    background-color: #1e293b;
    border-radius: 6px;
}
QTabBar::tab {
    background: #0f172a;
    border: 1px solid #334155;
    padding: 8px 16px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    color: #94a3b8;
    font-weight: 500;
}
QTabBar::tab:selected {
    background: #1e293b;
    border-bottom-color: #1e293b;
    color: #60a5fa;
    font-weight: 600;
}
QTreeView, QTreeWidget, QListWidget, QTableWidget {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    color: #f8fafc;
    padding: 4px;
}
QHeaderView::section {
    background-color: #0f172a;
    border: none;
    border-bottom: 1px solid #475569;
    padding: 6px;
    color: #cbd5e1;
    font-weight: 600;
}
QPushButton {
    background-color: #1e293b;
    border: 1px solid #475569;
    border-radius: 5px;
    padding: 5px 12px;
    color: #f8fafc;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #64748b;
}
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: #1e293b;
    border: 1px solid #475569;
    border-radius: 5px;
    padding: 6px;
    color: #f8fafc;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #60a5fa;
}
QDockWidget {
    font-weight: 600;
}
QDockWidget::title {
    background-color: #1e293b;
    padding: 6px;
    border-bottom: 1px solid #334155;
}
QProgressBar {
    border: 1px solid #475569;
    border-radius: 4px;
    text-align: center;
    background-color: #0f172a;
}
QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 3px;
}
"""
