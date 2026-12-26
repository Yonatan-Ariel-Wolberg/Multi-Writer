"""
Multi-Writer — Offline 6-Locale i18n, Live Widget Retranslation & RTL Engine
==============================================================================
Module:       multi_writer.core.i18n
Layer:        Core — Localization & BiDi RTL Infrastructure
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (json, os, re, tempfile, threading, typing);
              optional LGPLv3 PySide6 widget bridge via `qt_compat`

Purpose:
    Provides Multi-Writer's 100% offline internationalization (i18n), reversible
    live Qt widget-tree retranslation (`retranslate_widget_tree`), community
    JSON language-pack loader (`load_locale_json`), persistent locale config
    (`~/.config/Multi-Writer/locale.json`), and automatic Right-to-Left (RTL)
    layout switching across 6 built-in locales (`en`, `es`, `fr`, `de`, `ar`,
    `he`) with 200+ parity-verified keys.

Security & Rootless Invariants:
    - Zero external translation APIs or network calls; bounded JSON load caps
      (`MAX_LOCALE_JSON_BYTES`, `MAX_LOCALE_PREF_BYTES`) and atomic user-space
      preference saves.
    - Thread-safe active locale state with lossless English restoration
      (`_mw_i18n_orig_*`) across both LGPLv3 `PySide6` and headless CI stubs.

Key Exports:
    - `BUILTIN_CATALOGS`, `DEFAULT_RTL_LOCALES`, `LOCALE_DISPLAY_NAMES`,
      `MAX_LOCALE_JSON_BYTES`, `MAX_LOCALE_PREF_BYTES`
    - `I18nManager`, `normalize_locale_code`, `get_i18n_manager`, `t`,
      `set_locale`, `get_locale`, `is_rtl`, `load_locale_json`,
      `translate_ui_text`, `get_default_locale_config_path`,
      `save_locale_preference`
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Set, Tuple

from .logging_utils import get_logger, log_suppressed

_logger = get_logger("core.i18n")

MAX_LOCALE_JSON_BYTES: int = 5 * 1024 * 1024  # 5 MB defensive cap for JSON packs
MAX_LOCALE_PREF_BYTES: int = 64 * 1024  # 64 KB defensive cap for preference JSON

# ISO 639-1 base codes whose primary writing system is Right-to-Left (RTL).
DEFAULT_RTL_LOCALES: Set[str] = {
    "ar",  # Arabic
    "he",  # Hebrew
    "iw",  # Legacy ISO code for Hebrew
    "fa",  # Persian / Farsi
    "ur",  # Urdu
    "ps",  # Pashto
    "yi",  # Yiddish
    "sd",  # Sindhi
    "dv",  # Dhivehi
}

LOCALE_DISPLAY_NAMES: Dict[str, str] = {
    "en": "English (LTR)",
    "es": "Español (LTR)",
    "fr": "Français (LTR)",
    "de": "Deutsch (LTR)",
    "ar": "العربية (RTL)",
    "he": "עברית (RTL)",
}

# Patterns used by `translate_ui_text` to normalize & preserve Qt decorators
_LEAD_TRAIL_WS_RE = re.compile(r"^(\s*)(.*?)(\s*)$", re.DOTALL)
_MNEMONIC_AMP_RE = re.compile(r"&(?=[^\s&])")
_TRAILING_PAREN_SHORTCUT_RE = re.compile(
    r"(\s*\((?:Ctrl|Alt|Shift|Cmd|Meta|F\d+)(?:[+\-][^\s)+\-]+)*(?:[+\-][+\-])?\))$",
    re.IGNORECASE,
)
_TRAILING_SPACED_SHORTCUT_RE = re.compile(
    r"(\s{2,}(?:Ctrl|Alt|Shift|Cmd|Meta|F\d+)(?:[+\-][^\s+\-]+)*(?:[+\-][+\-])?)$",
    re.IGNORECASE,
)
_TRAILING_DROPDOWN_RE = re.compile(r"(\s*[▾▸▼►])$")
_TRAILING_ELLIPSIS_RE = re.compile(r"(\.\.\.|…)$")
_TRAILING_COLON_RE = re.compile(r"(\s*:)$")
_LEADING_NON_ASCII_ICON_RE = re.compile(
    r"^([^\x00-\x7F]+(?:\uFE0F)?(?:[ \t]+|\n))(.*)$",
    re.DOTALL,
)

# Container attributes inspected during headless widget graph traversal
_WIDGET_CONTAINER_ATTRS: Tuple[str, ...] = (
    "_central",
    "_widget",
    "_widgets",
    "_tabs",
    "_docks",
    "_toolbars",
    "_rows",
    "_status_bar",
    "tabs",
)

_TEXT_WIDGET_CLASS_NAMES: Set[str] = {
    "QAbstractButton",
    "QPushButton",
    "QToolButton",
    "QCheckBox",
    "QRadioButton",
    "QLabel",
}

_EXCLUDED_CONTENT_CLASS_NAMES: Set[str] = {
    "QLineEdit",
    "QPlainTextEdit",
    "QTextEdit",
    "QTextBrowser",
    "QComboBox",
    "QListWidget",
    "QListWidgetItem",
    "QTreeWidget",
    "QTableWidget",
    "QSpinBox",
    "QDoubleSpinBox",
}

# ---------------------------------------------------------------------------
# Built-In Complete Core UI Translation Catalogs (6 Locales, 200+ Keys)
# ---------------------------------------------------------------------------

BUILTIN_CATALOGS: Dict[str, Dict[str, str]] = {
    "en": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "File",
        "menu.edit": "Edit",
        "menu.view": "View",
        "menu.plan": "Plan",
        "menu.review": "Review",
        "menu.tools": "Tools",
        "menu.insert": "Insert",
        "menu.help": "Help",
        "menu.recent_projects": "Recent Projects",
        "menu.import": "Import",
        "menu.export": "Export",
        "menu.vault_security": "Encrypted Vault & Security",
        "menu.panels": "Panels",
        "menu.appearance": "Appearance",
        "menu.binder_collections": "Binder Smart Collections",
        "menu.actions": "Actions",
        # File & project actions
        "action.new_project": "New Project",
        "action.new_novel_project": "New Novel Project",
        "action.new_academic_project": "New Academic / Thesis Project",
        "action.new_from_template": "New From Template / Template Library",
        "action.open_project": "Open Project",
        "action.open_project_folder": "Open Project Folder",
        "action.open_folder": "Open Folder",
        "action.save": "Save",
        "action.save_project": "Save Project",
        "action.save_as": "Save As",
        "action.auto_version": "Auto-Version Snapshots (Every 5 min & Save)",
        "action.set_active_author": "Set Active Author / Reviewer Name",
        "action.compile_export": "Compile / Export",
        "action.compile_dual_export": "Compile & Dual-Engine Export",
        "action.verified_backup": "Export Verified Portable Backup (.mwbackup.zip)",
        "action.print": "Print",
        "action.import": "Import",
        "action.export": "Export",
        "action.quit": "Quit",
        "action.exit": "Exit",
        "action.settings": "Settings",
        "action.about": "About",
        "action.no_recent_projects": "(No recent projects)",
        # Import / Export & Security formats
        "export.pdf": "Export PDF",
        "export.docx": "Export DOCX",
        "export.odt": "Export ODT",
        "export.epub": "Export EPUB",
        "export.html": "Export HTML",
        "export.word_doc": "Word Document (.docx)",
        "export.overleaf_zip": "Overleaf Package (.zip)",
        "export.overleaf_to_docx": "Compile Overleaf (.zip/.tex) to Word (.docx)",
        "export.overleaf_arrow_docx": "Compile Overleaf → Word (.docx)",
        "export.latex_doc": "LaTeX Document (.tex)",
        "export.markdown_doc": "Markdown Document (.md)",
        "export.ywriter": "yWriter Project (.yw7)",
        "export.pptx": "PowerPoint Slides (.pptx)",
        "export.xlsx": "Excel Workbook (.xlsx)",
        "export.ipynb": "Jupyter Notebook (.ipynb)",
        "export.scrivener": "Export Scrivener (.scriv)",
        "export.vault": "Export to Encrypted Vault (.mwvault)",
        "export.vault_short": "Encrypted Vault (.mwvault)",
        "import.overleaf_zip": "Overleaf Project (.zip)",
        "import.refs": "Reference Library (Zotero / Mendeley)",
        "import.ywriter": "yWriter Project (.yw7, .yw8)",
        "import.dataset": "Dataset (Excel, CSV, TSV)",
        "import.scrivener": "Import Scrivener (.scriv)",
        "import.vault": "Open Encrypted Vault (.mwvault)",
        "security.strict_airgap": "Strict Air-Gap Lock (Block All External Network)",
        # Edit, formatting & insert actions
        "action.undo": "Undo",
        "action.redo": "Redo",
        "action.cut": "Cut",
        "action.copy": "Copy",
        "action.paste": "Paste",
        "action.select_all": "Select All",
        "action.find": "Find",
        "action.find_replace": "Find & Replace",
        "action.project_search": "Project Search",
        "action.project_search_replace": "Project-Wide Search & Replace",
        "action.insert_citation": "Insert Citation",
        "action.take_snapshot": "Take Document Snapshot",
        "action.take_snapshot_short": "Take Snapshot",
        "action.snapshot": "Snapshot",
        "action.cite": "Cite",
        "action.split": "Split",
        "action.command_palette": "Command Palette",
        "action.commands": "Commands",
        "format.bold": "Bold",
        "format.italic": "Italic",
        "format.underline": "Underline",
        "format.inline_code": "Inline Code",
        "format.code_block": "Code Block",
        "insert.symbol": "Insert Symbol",
        "insert.table": "Insert Table",
        "insert.figure": "Insert Figure",
        "insert.page_numbering_break": "Insert Page Numbering Break",
        "insert.complex_table_builder": "Complex Table Builder",
        "insert.svg_figure_annotator": "SVG Figure Annotator",
        "insert.smart_diagram": "Insert Smart Diagram",
        # View, appearance & workspaces
        "view.minimalist_chrome": "Minimalist Chrome",
        "view.toggle_binder": "Toggle Project Binder",
        "view.toggle_right_panel": "Toggle Right Side Panel",
        "view.split_editor": "Split Editor Side-by-Side",
        "view.toggle_split_editor": "Toggle Split Editor",
        "view.zoom_in": "Zoom In",
        "view.zoom_out": "Zoom Out",
        "view.reset_zoom": "Reset Zoom",
        "view.focus_mode": "Focus Mode",
        "view.distraction_free_focus": "Distraction-Free Focus Mode",
        "view.typewriter_mode": "Typewriter Mode",
        "view.typewriter_scrolling": "Typewriter Scrolling",
        "view.dark_mode": "Dark Mode",
        "view.light_mode": "Light Mode",
        "view.sepia_mode": "Sepia Mode",
        "view.toggle_theme": "Toggle Dark / Light Theme",
        "view.live_preview": "Live Preview",
        "view.full_studio_toolbar": "Switch to Full Studio Toolbar",
        "workspace.write": "Write",
        "workspace.data": "Data",
        "workspace.diff": "Diff",
        "workspace.ws_write": "Workspace: Write",
        "workspace.ws_plan": "Workspace: Plan",
        "workspace.ws_cite": "Workspace: Cite",
        "workspace.ws_data": "Workspace: Data",
        "workspace.ws_diff": "Workspace: Diff",
        # Workspace tabs
        "tab.markdown": "Markdown",
        "tab.editor": "Markdown Editor",
        "tab.latex_short": "LaTeX",
        "tab.latex": "LaTeX Editor",
        "tab.word": "Word (DOCX)",
        "tab.scrivenings": "Scrivenings",
        "tab.corkboard": "Corkboard",
        "tab.outliner": "Outliner",
        "tab.timeline": "Timeline",
        "tab.characters": "Characters",
        "tab.references": "References",
        "tab.data_studio": "Data Studio",
        "tab.diff_viewer": "Diff Viewer",
        "tab.slides": "Slide Studio",
        "tab.notebook": "Notebook Studio",
        "tab.git_collab": "Git Collab",
        # Docks, panels & binder controls
        "panel.binder": "Binder",
        "panel.project_binder": "Project Binder",
        "panel.inspector": "Inspector",
        "panel.document_outline": "Document Outline",
        "panel.ai_assistant": "AI Assistant",
        "panel.ai_assistant_airgapped": "Offline AI Assistant (Air-Gapped)",
        "panel.entity_tracker": "Entity Tracker",
        "panel.local_entity_tracker": "Local Entity Tracker",
        "panel.asset_shelf": "Figures & Tables Shelf",
        "binder.new_document": "New Document",
        "binder.new_folder": "New Folder",
        "binder.rename": "Rename",
        "binder.rename_selected": "Rename Selected",
        "binder.trash": "Trash",
        "binder.move_to_trash": "Move to Trash",
        "binder.add_doc_short": "+ Doc",
        "binder.add_folder_short": "+ Folder",
        "binder.new_section": "+ New Section",
        "binder.section_short": "+ Section",
        "binder.filter_placeholder": "Filter binder...",
        "collection.prefix": "Collection",
        "collection.all_documents": "All Documents",
        "collection.to_do": "To Do",
        "collection.in_progress": "In Progress",
        "collection.first_draft": "First Draft",
        "collection.revised": "Revised",
        "collection.final": "Final",
        "collection.unused_scenes": "Unused Scenes",
        "collection.recently_modified": "Recently Modified",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "Knowledge Graph & Visual Canvas",
        "plan.visual_canvas": "Visual Canvas Board",
        "plan.chronology": "Aeon Chronology Timeline & Paradox Checker",
        "plan.snowflake": "Snowflake Structuring Wizard",
        "review.margin_comments": "Margin Comments & Track Changes",
        "review.readability_linter": "Hemingway / Vale Readability & Style Linter",
        "review.word_frequency": "Manuskript Word-Frequency Heatmap",
        "review.grammar_check": "Grammar Check",
        "review.offline_grammar_check": "Offline Grammar Check",
        "review.spell_check": "Spell Check",
        "review.terminology_audit": "Terminology Audit (Acronyms, Spelling & Labels)",
        "tools.ai_manuscript_review": "Offline AI Manuscript Review",
        "tools.table_fig_gallery": "Table & Figure Template Gallery",
        "tools.word_count": "Word Count & Target Progress",
        "tools.session_goal": "Set Session Word Goal",
        "tools.deadline_scheduler": "Deadline Word-Goal Scheduler",
        "tools.project_health": "Project Health Check",
        "tools.diagnostic_log": "Diagnostic Log",
        "tools.slide_deck_studio": "Slide Deck Studio (.pptx)",
        "tools.notebook_studio": "Notebook Studio (.ipynb)",
        "tools.sql_studio": "Offline SQL Studio (SQLite)",
        "tools.open_git_panel": "Open Git Panel",
        "tools.lan_sync": "Start/Join Encrypted LAN Sync",
        "tools.pdfa_preflight": "PDF/A-2b & Print Preflight",
        "tools.encrypted_vault": "Encrypted Vault (Lock/Unlock)",
        "tools.privacy_preflight": "Privacy Pre-Flight",
        "tools.privacy_secret_scan": "Privacy & Secret Pre-Flight Scan",
        "tools.read_aloud_tts": "Read Aloud (Offline TTS)",
        "tools.plugin_manager": "Local Plugin Manager",
        "tools.offline_dictation": "Offline Dictation",
        "tools.offline_voice_dictation": "Offline Voice Dictation",
        "tools.offline_tex_cache": "Offline TeX Cache Manager",
        "tools.smart_diagrams": "Smart Diagrams",
        "tools.support_diagnostics": "Support Diagnostics",
        "tools.export_support_diagnostics": "Export Support Diagnostics (.zip)",
        # Themes
        "theme.light": "Warm Paper (Light)",
        "theme.dark": "Midnight Slate (Dark)",
        "theme.sepia": "Book Sepia (Warm)",
        # Local Git Collaboration
        "git.panel_title": "Local Git Collaboration",
        "git.init_repo": "Init Local Git Repo",
        "git.branch": "Branch",
        "git.new_branch": "+ Branch",
        "git.refresh": "Refresh",
        "git.stage_all": "Stage All",
        "git.revert_file": "Revert File",
        "git.commit_locally": "Commit Locally",
        "git.commit_placeholder": "Enter local commit summary message...",
        "git.diff_preview": "Unified Diff Preview",
        "git.commit_history": "Recent Local Commits",
        "git.files_header": "Modified & Untracked Files",
        "git.status_clean": "Working tree clean",
        "git.status_changes": "{count} changed file(s)",
        "git.no_repo": "Not a Git repository yet (local-only).",
        # Encrypted LAN Sync
        "lan.title": "Encrypted LAN Peer Sync",
        "lan.start_server": "Start Local LAN Server",
        "lan.stop_server": "Stop Local LAN Server",
        "lan.join_peer": "Connect & Sync Peer",
        "lan.pairing_code": "Pairing Passphrase",
        "lan.host": "LAN Interface / Host",
        "lan.port": "Port",
        "lan.status_running": "LAN server listening on {host}:{port}",
        "lan.status_stopped": "LAN server stopped",
        "lan.conflict_detected": "Sync conflict preserved locally for '{title}'",
        # i18n & RTL
        "i18n.switch_language": "Switch UI Language / RTL",
        "i18n.current_language": "Language: {name}",
        "i18n.rtl_enabled": "Right-to-Left (RTL) layout active",
        "i18n.ltr_enabled": "Left-to-Right (LTR) layout active",
        "i18n.load_json": "Load Custom JSON Locale...",
        "i18n.load_json_short": "Load JSON Pack",
        "i18n.ui_language": "UI Language",
        "i18n.layout_direction": "Layout Direction",
        # Accessibility
        "a11y.run_audit": "Run Accessibility Audit",
        "a11y.audit_title": "Qt Accessibility Audit",
        "a11y.coverage_summary": "Accessibility coverage: {coverage:.1f}% ({covered}/{total} widgets labeled)",
        # Common & status
        "common.ok": "OK",
        "common.cancel": "Cancel",
        "common.close": "Close",
        "common.apply": "Apply",
        "common.search": "Search",
        "status.ready": "Ready",
        "status.offline_vault": "Offline Vault",
        "status.offline_vault_airgap": "Offline Vault (Air-Gap Locked)",
        "status.saved": "Saved",
        "status.unsaved": "Unsaved changes",
        "status.words_count": "{count} words",
    },
    "es": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "Archivo",
        "menu.edit": "Editar",
        "menu.view": "Ver",
        "menu.plan": "Planificar",
        "menu.review": "Revisar",
        "menu.tools": "Herramientas",
        "menu.insert": "Insertar",
        "menu.help": "Ayuda",
        "menu.recent_projects": "Proyectos recientes",
        "menu.import": "Importar",
        "menu.export": "Exportar",
        "menu.vault_security": "Bóveda cifrada y seguridad",
        "menu.panels": "Paneles",
        "menu.appearance": "Apariencia",
        "menu.binder_collections": "Colecciones inteligentes del archivador",
        "menu.actions": "Acciones",
        # File & project actions
        "action.new_project": "Nuevo proyecto",
        "action.new_novel_project": "Nuevo proyecto de novela",
        "action.new_academic_project": "Nuevo proyecto académico / tesis",
        "action.new_from_template": "Nuevo desde plantilla / Biblioteca de plantillas",
        "action.open_project": "Abrir proyecto",
        "action.open_project_folder": "Abrir carpeta del proyecto",
        "action.open_folder": "Abrir carpeta",
        "action.save": "Guardar",
        "action.save_project": "Guardar proyecto",
        "action.save_as": "Guardar como",
        "action.auto_version": "Instantáneas automáticas (cada 5 min y al guardar)",
        "action.set_active_author": "Definir autor / revisor activo",
        "action.compile_export": "Compilar / Exportar",
        "action.compile_dual_export": "Compilar y exportar (motor dual)",
        "action.verified_backup": "Exportar copia portátil verificada (.mwbackup.zip)",
        "action.print": "Imprimir",
        "action.import": "Importar",
        "action.export": "Exportar",
        "action.quit": "Salir",
        "action.exit": "Salir",
        "action.settings": "Configuración",
        "action.about": "Acerca de",
        "action.no_recent_projects": "(Sin proyectos recientes)",
        # Import / Export & Security formats
        "export.pdf": "Exportar PDF",
        "export.docx": "Exportar DOCX",
        "export.odt": "Exportar ODT",
        "export.epub": "Exportar EPUB",
        "export.html": "Exportar HTML",
        "export.word_doc": "Documento Word (.docx)",
        "export.overleaf_zip": "Paquete Overleaf (.zip)",
        "export.overleaf_to_docx": "Compilar Overleaf (.zip/.tex) a Word (.docx)",
        "export.overleaf_arrow_docx": "Compilar Overleaf → Word (.docx)",
        "export.latex_doc": "Documento LaTeX (.tex)",
        "export.markdown_doc": "Documento Markdown (.md)",
        "export.ywriter": "Proyecto yWriter (.yw7)",
        "export.pptx": "Diapositivas PowerPoint (.pptx)",
        "export.xlsx": "Libro de Excel (.xlsx)",
        "export.ipynb": "Cuaderno Jupyter (.ipynb)",
        "export.scrivener": "Exportar Scrivener (.scriv)",
        "export.vault": "Exportar a bóveda cifrada (.mwvault)",
        "export.vault_short": "Bóveda cifrada (.mwvault)",
        "import.overleaf_zip": "Proyecto Overleaf (.zip)",
        "import.refs": "Biblioteca de referencias (Zotero / Mendeley)",
        "import.ywriter": "Proyecto yWriter (.yw7, .yw8)",
        "import.dataset": "Conjunto de datos (Excel, CSV, TSV)",
        "import.scrivener": "Importar Scrivener (.scriv)",
        "import.vault": "Abrir bóveda cifrada (.mwvault)",
        "security.strict_airgap": "Bloqueo estricto sin red (bloquear red externa)",
        # Edit, formatting & insert actions
        "action.undo": "Deshacer",
        "action.redo": "Rehacer",
        "action.cut": "Cortar",
        "action.copy": "Copiar",
        "action.paste": "Pegar",
        "action.select_all": "Seleccionar todo",
        "action.find": "Buscar",
        "action.find_replace": "Buscar y reemplazar",
        "action.project_search": "Búsqueda en el proyecto",
        "action.project_search_replace": "Buscar y reemplazar en todo el proyecto",
        "action.insert_citation": "Insertar cita",
        "action.take_snapshot": "Tomar instantánea del documento",
        "action.take_snapshot_short": "Tomar instantánea",
        "action.snapshot": "Instantánea",
        "action.cite": "Citar",
        "action.split": "Dividir",
        "action.command_palette": "Paleta de comandos",
        "action.commands": "Comandos",
        "format.bold": "Negrita",
        "format.italic": "Cursiva",
        "format.underline": "Subrayado",
        "format.inline_code": "Código en línea",
        "format.code_block": "Bloque de código",
        "insert.symbol": "Insertar símbolo",
        "insert.table": "Insertar tabla",
        "insert.figure": "Insertar figura",
        "insert.page_numbering_break": "Insertar salto de numeración de páginas",
        "insert.complex_table_builder": "Constructor de tablas complejas",
        "insert.svg_figure_annotator": "Anotador de figuras SVG",
        "insert.smart_diagram": "Insertar diagrama inteligente",
        # View, appearance & workspaces
        "view.minimalist_chrome": "Interfaz minimalista",
        "view.toggle_binder": "Alternar archivador del proyecto",
        "view.toggle_right_panel": "Alternar panel lateral derecho",
        "view.split_editor": "Dividir editor lado a lado",
        "view.toggle_split_editor": "Alternar editor dividido",
        "view.zoom_in": "Acercar",
        "view.zoom_out": "Alejar",
        "view.reset_zoom": "Restablecer zoom",
        "view.focus_mode": "Modo concentración",
        "view.distraction_free_focus": "Modo concentración sin distracciones",
        "view.typewriter_mode": "Modo máquina de escribir",
        "view.typewriter_scrolling": "Desplazamiento máquina de escribir",
        "view.dark_mode": "Modo oscuro",
        "view.light_mode": "Modo claro",
        "view.sepia_mode": "Modo sepia",
        "view.toggle_theme": "Alternar tema oscuro / claro",
        "view.live_preview": "Vista previa en vivo",
        "view.full_studio_toolbar": "Cambiar a barra completa del estudio",
        "workspace.write": "Escribir",
        "workspace.data": "Datos",
        "workspace.diff": "Diferencias",
        "workspace.ws_write": "Espacio: Escribir",
        "workspace.ws_plan": "Espacio: Planificar",
        "workspace.ws_cite": "Espacio: Citar",
        "workspace.ws_data": "Espacio: Datos",
        "workspace.ws_diff": "Espacio: Diferencias",
        # Workspace tabs
        "tab.markdown": "Texto Markdown",
        "tab.editor": "Editor Markdown",
        "tab.latex_short": "Documento LaTeX",
        "tab.latex": "Editor LaTeX",
        "tab.word": "Documento Word (DOCX)",
        "tab.scrivenings": "Vista continua",
        "tab.corkboard": "Tablero de notas",
        "tab.outliner": "Esquema",
        "tab.timeline": "Línea temporal",
        "tab.characters": "Personajes",
        "tab.references": "Referencias",
        "tab.data_studio": "Estudio de datos",
        "tab.diff_viewer": "Visor de diferencias",
        "tab.slides": "Estudio de diapositivas",
        "tab.notebook": "Estudio de cuadernos",
        "tab.git_collab": "Colaboración Git",
        # Docks, panels & binder controls
        "panel.binder": "Archivador",
        "panel.project_binder": "Archivador del proyecto",
        "panel.inspector": "Inspección",
        "panel.document_outline": "Esquema del documento",
        "panel.ai_assistant": "Asistente de IA",
        "panel.ai_assistant_airgapped": "Asistente de IA sin conexión (aislado)",
        "panel.entity_tracker": "Rastreador de entidades",
        "panel.local_entity_tracker": "Rastreador local de entidades",
        "panel.asset_shelf": "Estante de figuras y tablas",
        "binder.new_document": "Nuevo documento",
        "binder.new_folder": "Nueva carpeta",
        "binder.rename": "Renombrar",
        "binder.rename_selected": "Renombrar selección",
        "binder.trash": "Papelera",
        "binder.move_to_trash": "Mover a la papelera",
        "binder.add_doc_short": "+ Doc.",
        "binder.add_folder_short": "+ Carpeta",
        "binder.new_section": "+ Nueva sección",
        "binder.section_short": "+ Sección",
        "binder.filter_placeholder": "Filtrar archivador...",
        "collection.prefix": "Colección",
        "collection.all_documents": "Todos los documentos",
        "collection.to_do": "Por hacer",
        "collection.in_progress": "En progreso",
        "collection.first_draft": "Primer borrador",
        "collection.revised": "Revisado",
        "collection.final": "Versión final",
        "collection.unused_scenes": "Escenas sin usar",
        "collection.recently_modified": "Modificados recientemente",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "Grafo de conocimiento y lienzo visual",
        "plan.visual_canvas": "Tablero de lienzo visual",
        "plan.chronology": "Cronología Aeon y verificador de paradojas",
        "plan.snowflake": "Asistente estructural Snowflake",
        "review.margin_comments": "Comentarios al margen y control de cambios",
        "review.readability_linter": "Analizador de legibilidad y estilo Hemingway / Vale",
        "review.word_frequency": "Mapa de frecuencia de palabras Manuskript",
        "review.grammar_check": "Revisión gramatical",
        "review.offline_grammar_check": "Revisión gramatical sin conexión",
        "review.spell_check": "Revisión ortográfica",
        "review.terminology_audit": "Auditoría terminológica (siglas, ortografía y etiquetas)",
        "tools.ai_manuscript_review": "Revisión de manuscrito con IA sin conexión",
        "tools.table_fig_gallery": "Galería de plantillas de tablas y figuras",
        "tools.word_count": "Recuento de palabras y metas",
        "tools.session_goal": "Definir meta de palabras por sesión",
        "tools.deadline_scheduler": "Planificador de meta por fecha límite",
        "tools.project_health": "Comprobación de salud del proyecto",
        "tools.diagnostic_log": "Registro de diagnóstico",
        "tools.slide_deck_studio": "Estudio de diapositivas (.pptx)",
        "tools.notebook_studio": "Estudio de cuadernos (.ipynb)",
        "tools.sql_studio": "Estudio SQL sin conexión (SQLite)",
        "tools.open_git_panel": "Abrir panel Git",
        "tools.lan_sync": "Iniciar/Unirse a sincronización LAN cifrada",
        "tools.pdfa_preflight": "Verificación PDF/A-2b e impresión",
        "tools.encrypted_vault": "Bóveda cifrada (Bloquear/Desbloquear)",
        "tools.privacy_preflight": "Verificación previa de privacidad",
        "tools.privacy_secret_scan": "Escaneo previo de privacidad y secretos",
        "tools.read_aloud_tts": "Leer en voz alta (TTS sin conexión)",
        "tools.plugin_manager": "Gestor local de complementos",
        "tools.offline_dictation": "Dictado sin conexión",
        "tools.offline_voice_dictation": "Dictado por voz sin conexión",
        "tools.offline_tex_cache": "Gestor local de caché TeX",
        "tools.smart_diagrams": "Diagramas inteligentes",
        "tools.support_diagnostics": "Diagnóstico de soporte",
        "tools.export_support_diagnostics": "Exportar diagnóstico de soporte (.zip)",
        # Themes
        "theme.light": "Papel cálido (Claro)",
        "theme.dark": "Pizarra nocturna (Oscuro)",
        "theme.sepia": "Sepia de libro (Cálido)",
        # Local Git Collaboration
        "git.panel_title": "Colaboración Git local",
        "git.init_repo": "Inicializar repositorio Git local",
        "git.branch": "Rama",
        "git.new_branch": "+ Rama",
        "git.refresh": "Actualizar",
        "git.stage_all": "Preparar todo",
        "git.revert_file": "Revertir archivo",
        "git.commit_locally": "Confirmar localmente",
        "git.commit_placeholder": "Escribe el mensaje de confirmación local...",
        "git.diff_preview": "Vista previa de diferencias",
        "git.commit_history": "Confirmaciones locales recientes",
        "git.files_header": "Archivos modificados y sin seguimiento",
        "git.status_clean": "Árbol de trabajo limpio",
        "git.status_changes": "{count} archivo(s) modificado(s)",
        "git.no_repo": "Aún no es un repositorio Git (solo local).",
        # Encrypted LAN Sync
        "lan.title": "Sincronización LAN cifrada",
        "lan.start_server": "Iniciar servidor LAN local",
        "lan.stop_server": "Detener servidor LAN local",
        "lan.join_peer": "Conectar y sincronizar par",
        "lan.pairing_code": "Frase de emparejamiento",
        "lan.host": "Interfaz LAN / Host",
        "lan.port": "Puerto",
        "lan.status_running": "Servidor LAN escuchando en {host}:{port}",
        "lan.status_stopped": "Servidor LAN detenido",
        "lan.conflict_detected": "Conflicto de sincronización preservado localmente para '{title}'",
        # i18n & RTL
        "i18n.switch_language": "Cambiar idioma de interfaz / RTL",
        "i18n.current_language": "Idioma: {name}",
        "i18n.rtl_enabled": "Diseño de derecha a izquierda (RTL) activo",
        "i18n.ltr_enabled": "Diseño de izquierda a derecha (LTR) activo",
        "i18n.load_json": "Cargar archivo JSON de idioma...",
        "i18n.load_json_short": "Cargar paquete JSON",
        "i18n.ui_language": "Idioma de la interfaz",
        "i18n.layout_direction": "Dirección del diseño",
        # Accessibility
        "a11y.run_audit": "Ejecutar auditoría de accesibilidad",
        "a11y.audit_title": "Auditoría de accesibilidad Qt",
        "a11y.coverage_summary": "Cobertura de accesibilidad: {coverage:.1f}% ({covered}/{total} controles etiquetados)",
        # Common & status
        "common.ok": "Aceptar",
        "common.cancel": "Cancelar",
        "common.close": "Cerrar",
        "common.apply": "Aplicar",
        "common.search": "Buscar",
        "status.ready": "Listo",
        "status.offline_vault": "Bóveda sin conexión",
        "status.offline_vault_airgap": "Bóveda sin conexión (aislada)",
        "status.saved": "Guardado",
        "status.unsaved": "Cambios sin guardar",
        "status.words_count": "{count} palabras",
    },
    "fr": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "Fichier",
        "menu.edit": "Édition",
        "menu.view": "Affichage",
        "menu.plan": "Planifier",
        "menu.review": "Révision",
        "menu.tools": "Outils",
        "menu.insert": "Insertion",
        "menu.help": "Aide",
        "menu.recent_projects": "Projets récents",
        "menu.import": "Importer",
        "menu.export": "Exporter",
        "menu.vault_security": "Coffre-fort chiffré et sécurité",
        "menu.panels": "Panneaux",
        "menu.appearance": "Apparence",
        "menu.binder_collections": "Collections intelligentes du classeur",
        "menu.actions": "Actions rapides",
        # File & project actions
        "action.new_project": "Nouveau projet",
        "action.new_novel_project": "Nouveau projet de roman",
        "action.new_academic_project": "Nouveau projet académique / thèse",
        "action.new_from_template": "Nouveau depuis un modèle / Bibliothèque",
        "action.open_project": "Ouvrir un projet",
        "action.open_project_folder": "Ouvrir le dossier du projet",
        "action.open_folder": "Ouvrir le dossier",
        "action.save": "Enregistrer",
        "action.save_project": "Enregistrer le projet",
        "action.save_as": "Enregistrer sous",
        "action.auto_version": "Instantanés automatiques (toutes les 5 min et à l'enregistrement)",
        "action.set_active_author": "Définir l'auteur / réviseur actif",
        "action.compile_export": "Compiler / Exporter",
        "action.compile_dual_export": "Compiler et exporter (double moteur)",
        "action.verified_backup": "Exporter une sauvegarde portable vérifiée (.mwbackup.zip)",
        "action.print": "Imprimer",
        "action.import": "Importer",
        "action.export": "Exporter",
        "action.quit": "Quitter",
        "action.exit": "Quitter",
        "action.settings": "Paramètres",
        "action.about": "À propos",
        "action.no_recent_projects": "(Aucun projet récent)",
        # Import / Export & Security formats
        "export.pdf": "Exporter en PDF",
        "export.docx": "Exporter en DOCX",
        "export.odt": "Exporter en ODT",
        "export.epub": "Exporter en EPUB",
        "export.html": "Exporter en HTML",
        "export.word_doc": "Document Word (.docx)",
        "export.overleaf_zip": "Archive Overleaf (.zip)",
        "export.overleaf_to_docx": "Compiler Overleaf (.zip/.tex) vers Word (.docx)",
        "export.overleaf_arrow_docx": "Compiler Overleaf → Word (.docx)",
        "export.latex_doc": "Document LaTeX (.tex)",
        "export.markdown_doc": "Document Markdown (.md)",
        "export.ywriter": "Projet yWriter (.yw7)",
        "export.pptx": "Diapositives PowerPoint (.pptx)",
        "export.xlsx": "Classeur Excel (.xlsx)",
        "export.ipynb": "Carnet Jupyter (.ipynb)",
        "export.scrivener": "Exporter Scrivener (.scriv)",
        "export.vault": "Exporter vers un coffre chiffré (.mwvault)",
        "export.vault_short": "Coffre-fort chiffré (.mwvault)",
        "import.overleaf_zip": "Projet Overleaf (.zip)",
        "import.refs": "Bibliothèque de références (Zotero / Mendeley)",
        "import.ywriter": "Projet yWriter (.yw7, .yw8)",
        "import.dataset": "Jeu de données (Excel, CSV, TSV)",
        "import.scrivener": "Importer Scrivener (.scriv)",
        "import.vault": "Ouvrir un coffre chiffré (.mwvault)",
        "security.strict_airgap": "Verrouillage hors ligne strict (bloquer le réseau externe)",
        # Edit, formatting & insert actions
        "action.undo": "Annuler",
        "action.redo": "Rétablir",
        "action.cut": "Couper",
        "action.copy": "Copier",
        "action.paste": "Coller",
        "action.select_all": "Tout sélectionner",
        "action.find": "Rechercher",
        "action.find_replace": "Rechercher et remplacer",
        "action.project_search": "Recherche dans le projet",
        "action.project_search_replace": "Rechercher et remplacer dans le projet",
        "action.insert_citation": "Insérer une citation",
        "action.take_snapshot": "Prendre un instantané du document",
        "action.take_snapshot_short": "Prendre un instantané",
        "action.snapshot": "Instantané",
        "action.cite": "Citer",
        "action.split": "Scinder",
        "action.command_palette": "Palette de commandes",
        "action.commands": "Commandes",
        "format.bold": "Gras",
        "format.italic": "Italique",
        "format.underline": "Souligné",
        "format.inline_code": "Code en ligne",
        "format.code_block": "Bloc de code",
        "insert.symbol": "Insérer un symbole",
        "insert.table": "Insérer un tableau",
        "insert.figure": "Insérer une figure",
        "insert.page_numbering_break": "Insérer un saut de numérotation de page",
        "insert.complex_table_builder": "Générateur de tableaux complexes",
        "insert.svg_figure_annotator": "Annotateur de figures SVG",
        "insert.smart_diagram": "Insérer un diagramme intelligent",
        # View, appearance & workspaces
        "view.minimalist_chrome": "Interface minimaliste",
        "view.toggle_binder": "Afficher/masquer le classeur",
        "view.toggle_right_panel": "Afficher/masquer le panneau droit",
        "view.split_editor": "Scinder l'éditeur côte à côte",
        "view.toggle_split_editor": "Activer/désactiver l'éditeur scindé",
        "view.zoom_in": "Zoom avant",
        "view.zoom_out": "Zoom arrière",
        "view.reset_zoom": "Réinitialiser le zoom",
        "view.focus_mode": "Mode concentration",
        "view.distraction_free_focus": "Mode concentration sans distraction",
        "view.typewriter_mode": "Mode machine à écrire",
        "view.typewriter_scrolling": "Défilement machine à écrire",
        "view.dark_mode": "Mode sombre",
        "view.light_mode": "Mode clair",
        "view.sepia_mode": "Mode sépia",
        "view.toggle_theme": "Basculer le thème sombre / clair",
        "view.live_preview": "Aperçu en direct",
        "view.full_studio_toolbar": "Passer à la barre d'outils complète",
        "workspace.write": "Écrire",
        "workspace.data": "Données",
        "workspace.diff": "Comparaison",
        "workspace.ws_write": "Espace : Écrire",
        "workspace.ws_plan": "Espace : Planifier",
        "workspace.ws_cite": "Espace : Citer",
        "workspace.ws_data": "Espace : Données",
        "workspace.ws_diff": "Espace : Comparaison",
        # Workspace tabs
        "tab.markdown": "Texte Markdown",
        "tab.editor": "Éditeur Markdown",
        "tab.latex_short": "Document LaTeX",
        "tab.latex": "Éditeur LaTeX",
        "tab.word": "Document Word (DOCX)",
        "tab.scrivenings": "Vue continue",
        "tab.corkboard": "Tableau de fiches",
        "tab.outliner": "Plan",
        "tab.timeline": "Chronologie",
        "tab.characters": "Personnages",
        "tab.references": "Références",
        "tab.data_studio": "Studio de données",
        "tab.diff_viewer": "Comparateur de versions",
        "tab.slides": "Studio de diapositives",
        "tab.notebook": "Studio de carnets",
        "tab.git_collab": "Collaboration Git",
        # Docks, panels & binder controls
        "panel.binder": "Classeur",
        "panel.project_binder": "Classeur du projet",
        "panel.inspector": "Inspecteur",
        "panel.document_outline": "Plan du document",
        "panel.ai_assistant": "Assistant IA",
        "panel.ai_assistant_airgapped": "Assistant IA hors ligne (isolé)",
        "panel.entity_tracker": "Suivi des entités",
        "panel.local_entity_tracker": "Suivi local des entités",
        "panel.asset_shelf": "Galerie figures et tableaux",
        "binder.new_document": "Nouveau document",
        "binder.new_folder": "Nouveau dossier",
        "binder.rename": "Renommer",
        "binder.rename_selected": "Renommer la sélection",
        "binder.trash": "Corbeille",
        "binder.move_to_trash": "Déplacer dans la corbeille",
        "binder.add_doc_short": "+ Doc.",
        "binder.add_folder_short": "+ Dossier",
        "binder.new_section": "+ Nouvelle section",
        "binder.section_short": "+ Section",
        "binder.filter_placeholder": "Filtrer le classeur...",
        "collection.prefix": "Collection",
        "collection.all_documents": "Tous les documents",
        "collection.to_do": "À faire",
        "collection.in_progress": "En cours",
        "collection.first_draft": "Premier jet",
        "collection.revised": "Révisé",
        "collection.final": "Version finale",
        "collection.unused_scenes": "Scènes inutilisées",
        "collection.recently_modified": "Modifiés récemment",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "Graphe de connaissances et toile visuelle",
        "plan.visual_canvas": "Tableau de toile visuelle",
        "plan.chronology": "Chronologie Aeon et vérificateur de paradoxes",
        "plan.snowflake": "Assistant de structuration Snowflake",
        "review.margin_comments": "Commentaires en marge et suivi des modifications",
        "review.readability_linter": "Analyseur de lisibilité et style Hemingway / Vale",
        "review.word_frequency": "Carte thermique de fréquence Manuskript",
        "review.grammar_check": "Vérification grammaticale",
        "review.offline_grammar_check": "Vérification grammaticale hors ligne",
        "review.spell_check": "Vérification orthographique",
        "review.terminology_audit": "Audit terminologique (sigles, orthographe et libellés)",
        "tools.ai_manuscript_review": "Revue du manuscrit par IA hors ligne",
        "tools.table_fig_gallery": "Galerie de modèles de tableaux et figures",
        "tools.word_count": "Nombre de mots et objectifs",
        "tools.session_goal": "Définir l'objectif de mots de la session",
        "tools.deadline_scheduler": "Planificateur d'échéance et d'objectifs",
        "tools.project_health": "Vérification de l'état du projet",
        "tools.diagnostic_log": "Journal de diagnostic",
        "tools.slide_deck_studio": "Studio de diapositives (.pptx)",
        "tools.notebook_studio": "Studio de carnets (.ipynb)",
        "tools.sql_studio": "Studio SQL hors ligne (SQLite)",
        "tools.open_git_panel": "Ouvrir le panneau Git",
        "tools.lan_sync": "Démarrer/Rejoindre la synchro LAN chiffrée",
        "tools.pdfa_preflight": "Contrôle PDF/A-2b et impression",
        "tools.encrypted_vault": "Coffre chiffré (Verrouiller/Déverrouiller)",
        "tools.privacy_preflight": "Contrôle de confidentialité",
        "tools.privacy_secret_scan": "Analyse de confidentialité et de secrets",
        "tools.read_aloud_tts": "Lecture à voix haute (TTS hors ligne)",
        "tools.plugin_manager": "Gestionnaire local de greffons",
        "tools.offline_dictation": "Dictée hors ligne",
        "tools.offline_voice_dictation": "Dictée vocale hors ligne",
        "tools.offline_tex_cache": "Gestionnaire local de cache TeX",
        "tools.smart_diagrams": "Diagrammes intelligents",
        "tools.support_diagnostics": "Diagnostics d'assistance",
        "tools.export_support_diagnostics": "Exporter les diagnostics d'assistance (.zip)",
        # Themes
        "theme.light": "Papier chaud (Clair)",
        "theme.dark": "Ardoise nocturne (Sombre)",
        "theme.sepia": "Sépia livre (Chaud)",
        # Local Git Collaboration
        "git.panel_title": "Collaboration Git locale",
        "git.init_repo": "Initialiser un dépôt Git local",
        "git.branch": "Branche",
        "git.new_branch": "+ Branche",
        "git.refresh": "Actualiser",
        "git.stage_all": "Tout indexer",
        "git.revert_file": "Rétablir le fichier",
        "git.commit_locally": "Valider localement",
        "git.commit_placeholder": "Saisissez le message de validation locale...",
        "git.diff_preview": "Aperçu du diff unifié",
        "git.commit_history": "Validations locales récentes",
        "git.files_header": "Fichiers modifiés et non suivis",
        "git.status_clean": "Répertoire de travail propre",
        "git.status_changes": "{count} fichier(s) modifié(s)",
        "git.no_repo": "Pas encore un dépôt Git (local uniquement).",
        # Encrypted LAN Sync
        "lan.title": "Synchronisation LAN chiffrée",
        "lan.start_server": "Démarrer le serveur LAN local",
        "lan.stop_server": "Arrêter le serveur LAN local",
        "lan.join_peer": "Connecter et synchroniser un pair",
        "lan.pairing_code": "Phrase d'appairage",
        "lan.host": "Interface LAN / Hôte",
        "lan.port": "Port",
        "lan.status_running": "Serveur LAN à l'écoute sur {host}:{port}",
        "lan.status_stopped": "Serveur LAN arrêté",
        "lan.conflict_detected": "Conflit de synchronisation préservé localement pour « {title} »",
        # i18n & RTL
        "i18n.switch_language": "Changer la langue / RTL",
        "i18n.current_language": "Langue : {name}",
        "i18n.rtl_enabled": "Disposition droite à gauche (RTL) active",
        "i18n.ltr_enabled": "Disposition gauche à droite (LTR) active",
        "i18n.load_json": "Charger un pack de langue JSON...",
        "i18n.load_json_short": "Charger un pack JSON",
        "i18n.ui_language": "Langue de l'interface",
        "i18n.layout_direction": "Direction de la mise en page",
        # Accessibility
        "a11y.run_audit": "Lancer l'audit d'accessibilité",
        "a11y.audit_title": "Audit d'accessibilité Qt",
        "a11y.coverage_summary": "Couverture d'accessibilité : {coverage:.1f}% ({covered}/{total} widgets étiquetés)",
        # Common & status
        "common.ok": "OK",
        "common.cancel": "Annuler",
        "common.close": "Fermer",
        "common.apply": "Appliquer",
        "common.search": "Rechercher",
        "status.ready": "Prêt",
        "status.offline_vault": "Coffre hors ligne",
        "status.offline_vault_airgap": "Coffre hors ligne (isolé)",
        "status.saved": "Enregistré",
        "status.unsaved": "Modifications non enregistrées",
        "status.words_count": "{count} mots",
    },
    "de": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "Datei",
        "menu.edit": "Bearbeiten",
        "menu.view": "Ansicht",
        "menu.plan": "Planen",
        "menu.review": "Überprüfen",
        "menu.tools": "Werkzeuge",
        "menu.insert": "Einfügen",
        "menu.help": "Hilfe",
        "menu.recent_projects": "Zuletzt geöffnete Projekte",
        "menu.import": "Importieren",
        "menu.export": "Exportieren",
        "menu.vault_security": "Verschlüsselter Tresor & Sicherheit",
        "menu.panels": "Bedienfelder",
        "menu.appearance": "Erscheinungsbild",
        "menu.binder_collections": "Intelligente Mappen-Sammlungen",
        "menu.actions": "Aktionen",
        # File & project actions
        "action.new_project": "Neues Projekt",
        "action.new_novel_project": "Neues Romanprojekt",
        "action.new_academic_project": "Neues akademisches / Promotionsprojekt",
        "action.new_from_template": "Neu aus Vorlage / Vorlagenbibliothek",
        "action.open_project": "Projekt öffnen",
        "action.open_project_folder": "Projektordner öffnen",
        "action.open_folder": "Ordner öffnen",
        "action.save": "Speichern",
        "action.save_project": "Projekt speichern",
        "action.save_as": "Speichern unter",
        "action.auto_version": "Automatische Schnappschüsse (alle 5 Min. & beim Speichern)",
        "action.set_active_author": "Aktiven Autor / Prüfer festlegen",
        "action.compile_export": "Kompilieren / Exportieren",
        "action.compile_dual_export": "Kompilieren & Dual-Engine-Export",
        "action.verified_backup": "Geprüfte portable Sicherung exportieren (.mwbackup.zip)",
        "action.print": "Drucken",
        "action.import": "Importieren",
        "action.export": "Exportieren",
        "action.quit": "Beenden",
        "action.exit": "Beenden",
        "action.settings": "Einstellungen",
        "action.about": "Über",
        "action.no_recent_projects": "(Keine kürzlichen Projekte)",
        # Import / Export & Security formats
        "export.pdf": "Als PDF exportieren",
        "export.docx": "Als DOCX exportieren",
        "export.odt": "Als ODT exportieren",
        "export.epub": "Als EPUB exportieren",
        "export.html": "Als HTML exportieren",
        "export.word_doc": "Word-Dokument (.docx)",
        "export.overleaf_zip": "Overleaf-Paket (.zip)",
        "export.overleaf_to_docx": "Overleaf (.zip/.tex) nach Word (.docx) kompilieren",
        "export.overleaf_arrow_docx": "Overleaf → Word (.docx) kompilieren",
        "export.latex_doc": "LaTeX-Dokument (.tex)",
        "export.markdown_doc": "Markdown-Dokument (.md)",
        "export.ywriter": "yWriter-Projekt (.yw7)",
        "export.pptx": "PowerPoint-Folien (.pptx)",
        "export.xlsx": "Excel-Arbeitsmappe (.xlsx)",
        "export.ipynb": "Jupyter-Notizbuch (.ipynb)",
        "export.scrivener": "Scrivener exportieren (.scriv)",
        "export.vault": "In verschlüsselten Tresor exportieren (.mwvault)",
        "export.vault_short": "Verschlüsselter Tresor (.mwvault)",
        "import.overleaf_zip": "Overleaf-Projekt (.zip)",
        "import.refs": "Literaturbibliothek (Zotero / Mendeley)",
        "import.ywriter": "yWriter-Projekt (.yw7, .yw8)",
        "import.dataset": "Datensatz (Excel, CSV, TSV)",
        "import.scrivener": "Scrivener importieren (.scriv)",
        "import.vault": "Verschlüsselten Tresor öffnen (.mwvault)",
        "security.strict_airgap": "Strenge Air-Gap-Sperre (externes Netzwerk blockieren)",
        # Edit, formatting & insert actions
        "action.undo": "Rückgängig",
        "action.redo": "Wiederholen",
        "action.cut": "Ausschneiden",
        "action.copy": "Kopieren",
        "action.paste": "Einfügen",
        "action.select_all": "Alles auswählen",
        "action.find": "Suchen",
        "action.find_replace": "Suchen & Ersetzen",
        "action.project_search": "Projektsuche",
        "action.project_search_replace": "Projektweites Suchen & Ersetzen",
        "action.insert_citation": "Zitat einfügen",
        "action.take_snapshot": "Dokumentschnappschuss erstellen",
        "action.take_snapshot_short": "Schnappschuss erstellen",
        "action.snapshot": "Schnappschuss",
        "action.cite": "Zitieren",
        "action.split": "Teilen",
        "action.command_palette": "Befehlspalette",
        "action.commands": "Befehle",
        "format.bold": "Fett",
        "format.italic": "Kursiv",
        "format.underline": "Unterstrichen",
        "format.inline_code": "Inline-Code",
        "format.code_block": "Codeblock",
        "insert.symbol": "Symbol einfügen",
        "insert.table": "Tabelle einfügen",
        "insert.figure": "Abbildung einfügen",
        "insert.page_numbering_break": "Seitennummerierungsumbruch einfügen",
        "insert.complex_table_builder": "Komplexer Tabelleneditor",
        "insert.svg_figure_annotator": "SVG-Abbildungsannotator",
        "insert.smart_diagram": "Intelligentes Diagramm einfügen",
        # View, appearance & workspaces
        "view.minimalist_chrome": "Minimalistische Oberfläche",
        "view.toggle_binder": "Projektmappe umschalten",
        "view.toggle_right_panel": "Rechtes Seitenpanel umschalten",
        "view.split_editor": "Editor nebeneinander teilen",
        "view.toggle_split_editor": "Geteilten Editor umschalten",
        "view.zoom_in": "Vergrößern",
        "view.zoom_out": "Verkleinern",
        "view.reset_zoom": "Zoom zurücksetzen",
        "view.focus_mode": "Fokusmodus",
        "view.distraction_free_focus": "Ablenkungsfreier Fokusmodus",
        "view.typewriter_mode": "Schreibmaschinenmodus",
        "view.typewriter_scrolling": "Schreibmaschinen-Bildlauf",
        "view.dark_mode": "Dunkler Modus",
        "view.light_mode": "Heller Modus",
        "view.sepia_mode": "Sepia-Modus",
        "view.toggle_theme": "Dunkles / Helles Design umschalten",
        "view.live_preview": "Live-Vorschau",
        "view.full_studio_toolbar": "Zur vollständigen Studio-Symbolleiste wechseln",
        "workspace.write": "Schreiben",
        "workspace.data": "Daten",
        "workspace.diff": "Vergleich",
        "workspace.ws_write": "Arbeitsbereich: Schreiben",
        "workspace.ws_plan": "Arbeitsbereich: Planen",
        "workspace.ws_cite": "Arbeitsbereich: Zitieren",
        "workspace.ws_data": "Arbeitsbereich: Daten",
        "workspace.ws_diff": "Arbeitsbereich: Vergleich",
        # Workspace tabs
        "tab.markdown": "Markdown-Text",
        "tab.editor": "Markdown-Editor",
        "tab.latex_short": "LaTeX-Dokument",
        "tab.latex": "LaTeX-Editor",
        "tab.word": "Word-Dokument (DOCX)",
        "tab.scrivenings": "Gesamtansicht",
        "tab.corkboard": "Pinnwand",
        "tab.outliner": "Gliederung",
        "tab.timeline": "Zeitstrahl",
        "tab.characters": "Figuren",
        "tab.references": "Literatur",
        "tab.data_studio": "Datenstudio",
        "tab.diff_viewer": "Diff-Ansicht",
        "tab.slides": "Folienstudio",
        "tab.notebook": "Notizbuchstudio",
        "tab.git_collab": "Git-Zusammenarbeit",
        # Docks, panels & binder controls
        "panel.binder": "Mappe",
        "panel.project_binder": "Projektmappe",
        "panel.inspector": "Inspektor",
        "panel.document_outline": "Dokumentgliederung",
        "panel.ai_assistant": "KI-Assistent",
        "panel.ai_assistant_airgapped": "Offline-KI-Assistent (Air-Gapped)",
        "panel.entity_tracker": "Entitätsverfolgung",
        "panel.local_entity_tracker": "Lokale Entitätsverfolgung",
        "panel.asset_shelf": "Abbildungs- & Tabellenablage",
        "binder.new_document": "Neues Dokument",
        "binder.new_folder": "Neuer Ordner",
        "binder.rename": "Umbenennen",
        "binder.rename_selected": "Auswahl umbenennen",
        "binder.trash": "Papierkorb",
        "binder.move_to_trash": "In den Papierkorb verschieben",
        "binder.add_doc_short": "+ Dok.",
        "binder.add_folder_short": "+ Ordner",
        "binder.new_section": "+ Neuer Abschnitt",
        "binder.section_short": "+ Abschnitt",
        "binder.filter_placeholder": "Mappe filtern...",
        "collection.prefix": "Sammlung",
        "collection.all_documents": "Alle Dokumente",
        "collection.to_do": "Zu erledigen",
        "collection.in_progress": "In Bearbeitung",
        "collection.first_draft": "Erster Entwurf",
        "collection.revised": "Überarbeitet",
        "collection.final": "Endfassung",
        "collection.unused_scenes": "Ungenutzte Szenen",
        "collection.recently_modified": "Kürzlich geändert",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "Wissensgraph & Visuelle Leinwand",
        "plan.visual_canvas": "Visuelles Leinwand-Board",
        "plan.chronology": "Aeon-Chronologie & Paradoxon-Prüfer",
        "plan.snowflake": "Snowflake-Strukturierungsassistent",
        "review.margin_comments": "Randkommentare & Änderungsverfolgung",
        "review.readability_linter": "Hemingway / Vale Lesbarkeits- & Stilprüfung",
        "review.word_frequency": "Manuskript Worthäufigkeits-Heatmap",
        "review.grammar_check": "Grammatikprüfung",
        "review.offline_grammar_check": "Offline-Grammatikprüfung",
        "review.spell_check": "Rechtschreibprüfung",
        "review.terminology_audit": "Terminologieprüfung (Akronyme, Rechtschreibung & Etiketten)",
        "tools.ai_manuscript_review": "Offline-KI-Manuskriptprüfung",
        "tools.table_fig_gallery": "Tabellen- & Abbildungsvorlagen-Galerie",
        "tools.word_count": "Wortzahl & Zielfortschritt",
        "tools.session_goal": "Sitzungs-Wortziel festlegen",
        "tools.deadline_scheduler": "Termin-Wortzielplaner",
        "tools.project_health": "Projekt-Gesundheitsprüfung",
        "tools.diagnostic_log": "Diagnoseprotokoll",
        "tools.slide_deck_studio": "Folienstudio (.pptx)",
        "tools.notebook_studio": "Notizbuchstudio (.ipynb)",
        "tools.sql_studio": "Offline-SQL-Studio (SQLite)",
        "tools.open_git_panel": "Git-Panel öffnen",
        "tools.lan_sync": "Verschlüsselte LAN-Synchronisation starten/beitreten",
        "tools.pdfa_preflight": "PDF/A-2b- & Druckvorprüfung",
        "tools.encrypted_vault": "Verschlüsselter Tresor (Sperren/Entsperren)",
        "tools.privacy_preflight": "Datenschutz-Vorprüfung",
        "tools.privacy_secret_scan": "Datenschutz- & Geheimnis-Vorabprüfung",
        "tools.read_aloud_tts": "Vorlesen (Offline-TTS)",
        "tools.plugin_manager": "Lokaler Plugin-Manager",
        "tools.offline_dictation": "Offline-Diktierfunktion",
        "tools.offline_voice_dictation": "Offline-Sprachdiktat",
        "tools.offline_tex_cache": "Offline-TeX-Cache-Manager",
        "tools.smart_diagrams": "Intelligente Diagramme",
        "tools.support_diagnostics": "Support-Diagnose",
        "tools.export_support_diagnostics": "Support-Diagnose exportieren (.zip)",
        # Themes
        "theme.light": "Warmes Papier (Hell)",
        "theme.dark": "Mitternachtsschiefer (Dunkel)",
        "theme.sepia": "Buch-Sepia (Warm)",
        # Local Git Collaboration
        "git.panel_title": "Lokale Git-Zusammenarbeit",
        "git.init_repo": "Lokales Git-Repository initialisieren",
        "git.branch": "Zweig",
        "git.new_branch": "+ Zweig",
        "git.refresh": "Aktualisieren",
        "git.stage_all": "Alle vormerken",
        "git.revert_file": "Datei verwerfen",
        "git.commit_locally": "Lokal committen",
        "git.commit_placeholder": "Lokale Commit-Nachricht eingeben...",
        "git.diff_preview": "Vereinheitlichte Diff-Vorschau",
        "git.commit_history": "Letzte lokale Commits",
        "git.files_header": "Geänderte & unversionierte Dateien",
        "git.status_clean": "Arbeitsverzeichnis sauber",
        "git.status_changes": "{count} geänderte Datei(en)",
        "git.no_repo": "Noch kein Git-Repository (nur lokal).",
        # Encrypted LAN Sync
        "lan.title": "Verschlüsselte LAN-Peer-Synchronisation",
        "lan.start_server": "Lokalen LAN-Server starten",
        "lan.stop_server": "Lokalen LAN-Server stoppen",
        "lan.join_peer": "Mit Peer verbinden & synchronisieren",
        "lan.pairing_code": "Kopplungs-Passphrase",
        "lan.host": "LAN-Schnittstelle / Host",
        "lan.port": "Port",
        "lan.status_running": "LAN-Server lauscht auf {host}:{port}",
        "lan.status_stopped": "LAN-Server gestoppt",
        "lan.conflict_detected": "Synchronisationskonflikt lokal für „{title}“ bewahrt",
        # i18n & RTL
        "i18n.switch_language": "UI-Sprache / RTL wechseln",
        "i18n.current_language": "Sprache: {name}",
        "i18n.rtl_enabled": "Rechts-nach-links-Layout (RTL) aktiv",
        "i18n.ltr_enabled": "Links-nach-rechts-Layout (LTR) aktiv",
        "i18n.load_json": "Eigene JSON-Sprachdatei laden...",
        "i18n.load_json_short": "JSON-Paket laden",
        "i18n.ui_language": "UI-Sprache",
        "i18n.layout_direction": "Layout-Richtung",
        # Accessibility
        "a11y.run_audit": "Barrierefreiheitsprüfung ausführen",
        "a11y.audit_title": "Qt-Barrierefreiheitsprüfung",
        "a11y.coverage_summary": "Barrierefreiheitsabdeckung: {coverage:.1f}% ({covered}/{total} Widgets beschriftet)",
        # Common & status
        "common.ok": "OK",
        "common.cancel": "Abbrechen",
        "common.close": "Schließen",
        "common.apply": "Anwenden",
        "common.search": "Suchen",
        "status.ready": "Bereit",
        "status.offline_vault": "Offline-Tresor",
        "status.offline_vault_airgap": "Offline-Tresor (Air-Gap gesperrt)",
        "status.saved": "Gespeichert",
        "status.unsaved": "Ungespeicherte Änderungen",
        "status.words_count": "{count} Wörter",
    },
    "ar": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "ملف",
        "menu.edit": "تحرير",
        "menu.view": "عرض",
        "menu.plan": "تخطيط",
        "menu.review": "مراجعة",
        "menu.tools": "أدوات",
        "menu.insert": "إدراج",
        "menu.help": "مساعدة",
        "menu.recent_projects": "المشاريع الأخيرة",
        "menu.import": "استيراد",
        "menu.export": "تصدير",
        "menu.vault_security": "الخزنة المشفرة والأمان",
        "menu.panels": "اللوحات",
        "menu.appearance": "المظهر",
        "menu.binder_collections": "المجموعات الذكية للملفات",
        "menu.actions": "إجراءات",
        # File & project actions
        "action.new_project": "مشروع جديد",
        "action.new_novel_project": "مشروع رواية جديد",
        "action.new_academic_project": "مشروع أكاديمي / أطروحة جديد",
        "action.new_from_template": "جديد من قالب / مكتبة القوالب",
        "action.open_project": "فتح مشروع",
        "action.open_project_folder": "فتح مجلد المشروع",
        "action.open_folder": "فتح المجلد",
        "action.save": "حفظ",
        "action.save_project": "حفظ المشروع",
        "action.save_as": "حفظ باسم",
        "action.auto_version": "لقطات تلقائية للإصدارات (كل 5 دقائق وعند الحفظ)",
        "action.set_active_author": "تحديد اسم المؤلف / المراجع النشط",
        "action.compile_export": "تجميع / تصدير",
        "action.compile_dual_export": "تجميع وتصدير ثنائي المحرك",
        "action.verified_backup": "تصدير نسخة احتياطية محمولة موثّقة (.mwbackup.zip)",
        "action.print": "طباعة",
        "action.import": "استيراد",
        "action.export": "تصدير",
        "action.quit": "إنهاء",
        "action.exit": "خروج",
        "action.settings": "الإعدادات",
        "action.about": "حول البرنامج",
        "action.no_recent_projects": "(لا توجد مشاريع حديثة)",
        # Import / Export & Security formats
        "export.pdf": "تصدير PDF",
        "export.docx": "تصدير DOCX",
        "export.odt": "تصدير ODT",
        "export.epub": "تصدير EPUB",
        "export.html": "تصدير HTML",
        "export.word_doc": "مستند وورد (.docx)",
        "export.overleaf_zip": "حزمة Overleaf (.zip)",
        "export.overleaf_to_docx": "تحويل Overleaf (.zip/.tex) إلى وورد (.docx)",
        "export.overleaf_arrow_docx": "تحويل Overleaf → وورد (.docx)",
        "export.latex_doc": "مستند لاتيكس (.tex)",
        "export.markdown_doc": "مستند ماركداون (.md)",
        "export.ywriter": "مشروع yWriter (.yw7)",
        "export.pptx": "شرائح PowerPoint (.pptx)",
        "export.xlsx": "مصنّف Excel (.xlsx)",
        "export.ipynb": "دفتر Jupyter (.ipynb)",
        "export.scrivener": "تصدير Scrivener (.scriv)",
        "export.vault": "تصدير إلى خزنة مشفرة (.mwvault)",
        "export.vault_short": "خزنة مشفرة (.mwvault)",
        "import.overleaf_zip": "مشروع Overleaf (.zip)",
        "import.refs": "مكتبة المراجع (Zotero / Mendeley)",
        "import.ywriter": "مشروع yWriter (.yw7, .yw8)",
        "import.dataset": "مجموعة بيانات (Excel, CSV, TSV)",
        "import.scrivener": "استيراد Scrivener (.scriv)",
        "import.vault": "فتح خزنة مشفرة (.mwvault)",
        "security.strict_airgap": "قفل العزل الصارم (حظر كل الشبكات الخارجية)",
        # Edit, formatting & insert actions
        "action.undo": "تراجع",
        "action.redo": "إعادة",
        "action.cut": "قص",
        "action.copy": "نسخ",
        "action.paste": "لصق",
        "action.select_all": "تحديد الكل",
        "action.find": "بحث",
        "action.find_replace": "بحث واستبدال",
        "action.project_search": "بحث في المشروع",
        "action.project_search_replace": "بحث واستبدال على مستوى المشروع",
        "action.insert_citation": "إدراج اقتباس",
        "action.take_snapshot": "أخذ لقطة للمستند",
        "action.take_snapshot_short": "أخذ لقطة",
        "action.snapshot": "لقطة",
        "action.cite": "اقتباس",
        "action.split": "تقسيم",
        "action.command_palette": "لوحة الأوامر",
        "action.commands": "الأوامر",
        "format.bold": "غامق",
        "format.italic": "مائل",
        "format.underline": "مسطّر",
        "format.inline_code": "شيفرة مضمّنة",
        "format.code_block": "كتلة شيفرة",
        "insert.symbol": "إدراج رمز",
        "insert.table": "إدراج جدول",
        "insert.figure": "إدراج شكل",
        "insert.page_numbering_break": "إدراج فاصل ترقيم الصفحات",
        "insert.complex_table_builder": "منشئ الجداول المعقدة",
        "insert.svg_figure_annotator": "أداة تعليق أشكال SVG",
        "insert.smart_diagram": "إدراج رسم تخطيطي ذكي",
        # View, appearance & workspaces
        "view.minimalist_chrome": "واجهة مبسّطة",
        "view.toggle_binder": "إظهار/إخفاء ملف المشروع",
        "view.toggle_right_panel": "إظهار/إخفاء اللوحة الجانبية",
        "view.split_editor": "تقسيم المحرر جنباً إلى جنب",
        "view.toggle_split_editor": "تبديل المحرر المقسّم",
        "view.zoom_in": "تكبير",
        "view.zoom_out": "تصغير",
        "view.reset_zoom": "إعادة ضبط التكبير",
        "view.focus_mode": "وضع التركيز",
        "view.distraction_free_focus": "وضع التركيز دون تشتيت",
        "view.typewriter_mode": "وضع الآلة الكاتبة",
        "view.typewriter_scrolling": "تمرير الآلة الكاتبة",
        "view.dark_mode": "الوضع الداكن",
        "view.light_mode": "الوضع الفاتح",
        "view.sepia_mode": "وضع السيبيا",
        "view.toggle_theme": "تبديل المظهر الداكن / الفاتح",
        "view.live_preview": "معاينة مباشرة",
        "view.full_studio_toolbar": "التبديل إلى شريط الاستوديو الكامل",
        "workspace.write": "كتابة",
        "workspace.data": "بيانات",
        "workspace.diff": "فروقات",
        "workspace.ws_write": "مساحة العمل: كتابة",
        "workspace.ws_plan": "مساحة العمل: تخطيط",
        "workspace.ws_cite": "مساحة العمل: اقتباس",
        "workspace.ws_data": "مساحة العمل: بيانات",
        "workspace.ws_diff": "مساحة العمل: فروقات",
        # Workspace tabs
        "tab.markdown": "ماركداون",
        "tab.editor": "محرر ماركداون",
        "tab.latex_short": "لاتيكس",
        "tab.latex": "محرر لاتيكس",
        "tab.word": "وورد (DOCX)",
        "tab.scrivenings": "العرض المتصل",
        "tab.corkboard": "لوحة البطاقات",
        "tab.outliner": "المخطط التفصيلي",
        "tab.timeline": "الخط الزمني",
        "tab.characters": "الشخصيات",
        "tab.references": "المراجع",
        "tab.data_studio": "استوديو البيانات",
        "tab.diff_viewer": "عارض الفروقات",
        "tab.slides": "استوديو الشرائح",
        "tab.notebook": "استوديو الدفاتر",
        "tab.git_collab": "تعاون Git المحلي",
        # Docks, panels & binder controls
        "panel.binder": "ملف المشروع",
        "panel.project_binder": "حافظة المشروع",
        "panel.inspector": "المفتّش",
        "panel.document_outline": "مخطط المستند",
        "panel.ai_assistant": "مساعد الذكاء الاصطناعي",
        "panel.ai_assistant_airgapped": "مساعد الذكاء الاصطناعي المحلي (معزول)",
        "panel.entity_tracker": "متعقّب الكيانات",
        "panel.local_entity_tracker": "متعقّب الكيانات المحلي",
        "panel.asset_shelf": "رف الأشكال والجداول",
        "binder.new_document": "مستند جديد",
        "binder.new_folder": "مجلد جديد",
        "binder.rename": "إعادة تسمية",
        "binder.rename_selected": "إعادة تسمية المحدد",
        "binder.trash": "سلة المهملات",
        "binder.move_to_trash": "نقل إلى سلة المهملات",
        "binder.add_doc_short": "+ مستند",
        "binder.add_folder_short": "+ مجلد",
        "binder.new_section": "+ قسم جديد",
        "binder.section_short": "+ قسم",
        "binder.filter_placeholder": "تصفية ملف المشروع...",
        "collection.prefix": "مجموعة",
        "collection.all_documents": "جميع المستندات",
        "collection.to_do": "قيد الانتظار",
        "collection.in_progress": "قيد التنفيذ",
        "collection.first_draft": "المسودة الأولى",
        "collection.revised": "مُراجع",
        "collection.final": "نهائي",
        "collection.unused_scenes": "مشاهد غير مستخدمة",
        "collection.recently_modified": "معدّل مؤخراً",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "مخطط المعرفة واللوحة البصرية",
        "plan.visual_canvas": "اللوحة البصرية الحرة",
        "plan.chronology": "التسلسل الزمني Aeon وفحص التناقضات",
        "plan.snowflake": "معالج التخطيط Snowflake",
        "review.margin_comments": "تعليقات الهامش وتعقّب التغييرات",
        "review.readability_linter": "مدقق القراءة والأسلوب Hemingway / Vale",
        "review.word_frequency": "خريطة تكرار الكلمات Manuskript",
        "review.grammar_check": "تدقيق نحوي",
        "review.offline_grammar_check": "تدقيق نحوي دون اتصال",
        "review.spell_check": "تدقيق إملائي",
        "review.terminology_audit": "تدقيق المصطلحات (الاختصارات والإملاء والتسميات)",
        "tools.ai_manuscript_review": "مراجعة المخطوطة بالذكاء الاصطناعي محلياً",
        "tools.table_fig_gallery": "معرض قوالب الجداول والأشكال",
        "tools.word_count": "عدد الكلمات والتقدم نحو الهدف",
        "tools.session_goal": "تحديد هدف كلمات الجلسة",
        "tools.deadline_scheduler": "مجدول هدف الكلمات للموعد النهائي",
        "tools.project_health": "فحص سلامة المشروع",
        "tools.diagnostic_log": "سجل التشخيص",
        "tools.slide_deck_studio": "استوديو الشرائح (.pptx)",
        "tools.notebook_studio": "استوديو الدفاتر (.ipynb)",
        "tools.sql_studio": "استوديو SQL دون اتصال (SQLite)",
        "tools.open_git_panel": "فتح لوحة Git",
        "tools.lan_sync": "بدء/الانضمام لمزامنة LAN المشفرة",
        "tools.pdfa_preflight": "فحص PDF/A-2b والطباعة",
        "tools.encrypted_vault": "الخزنة المشفرة (قفل/فتح)",
        "tools.privacy_preflight": "فحص الخصوصية المسبق",
        "tools.privacy_secret_scan": "فحص الخصوصية والأسرار قبل التصدير",
        "tools.read_aloud_tts": "القراءة بصوت عالٍ (TTS محلي)",
        "tools.plugin_manager": "مدير الإضافات المحلي",
        "tools.offline_dictation": "الإملاء الصوتي دون اتصال",
        "tools.offline_voice_dictation": "الإملاء الصوتي المحلي دون اتصال",
        "tools.offline_tex_cache": "مدير ذاكرة التخزين المؤقت لـ TeX محلياً",
        "tools.smart_diagrams": "الرسوم التخطيطية الذكية",
        "tools.support_diagnostics": "تشخيصات الدعم الفني",
        "tools.export_support_diagnostics": "تصدير تشخيصات الدعم الفني (.zip)",
        # Themes
        "theme.light": "ورق دافئ (فاتح)",
        "theme.dark": "أردواز ليلي (داكن)",
        "theme.sepia": "سيبيا الكتاب (دافئ)",
        # Local Git Collaboration
        "git.panel_title": "تعاون Git المحلي",
        "git.init_repo": "تهيئة مستودع Git محلي",
        "git.branch": "الفرع",
        "git.new_branch": "+ فرع",
        "git.refresh": "تحديث",
        "git.stage_all": "تجهيز الكل",
        "git.revert_file": "استعادة الملف",
        "git.commit_locally": "إيداع محلي",
        "git.commit_placeholder": "أدخل رسالة الإيداع المحلي...",
        "git.diff_preview": "معاينة الفروقات الموحدة",
        "git.commit_history": "أحدث الإيداعات المحلية",
        "git.files_header": "الملفات المعدّلة وغير المتعقّبة",
        "git.status_clean": "شجرة العمل نظيفة",
        "git.status_changes": "{count} ملف(ات) معدّلة",
        "git.no_repo": "ليس مستودع Git بعد (محلي فقط).",
        # Encrypted LAN Sync
        "lan.title": "مزامنة الشبكة المحلية المشفرة",
        "lan.start_server": "تشغيل خادم الشبكة المحلية",
        "lan.stop_server": "إيقاف خادم الشبكة المحلية",
        "lan.join_peer": "الاتصال ومزامنة النظير",
        "lan.pairing_code": "عبارة الاقتران",
        "lan.host": "واجهة الشبكة / المضيف",
        "lan.port": "المنفذ",
        "lan.status_running": "خادم الشبكة المحلية يستمع على {host}:{port}",
        "lan.status_stopped": "تم إيقاف خادم الشبكة المحلية",
        "lan.conflict_detected": "تم حفظ تعارض المزامنة محلياً للمستند '{title}'",
        # i18n & RTL
        "i18n.switch_language": "تبديل لغة الواجهة / RTL",
        "i18n.current_language": "اللغة: {name}",
        "i18n.rtl_enabled": "تخطيط من اليمين إلى اليسار (RTL) مفعّل",
        "i18n.ltr_enabled": "تخطيط من اليسار إلى اليمين (LTR) مفعّل",
        "i18n.load_json": "تحميل ملف لغة JSON مخصص...",
        "i18n.load_json_short": "تحميل حزمة JSON",
        "i18n.ui_language": "لغة الواجهة",
        "i18n.layout_direction": "اتجاه التخطيط",
        # Accessibility
        "a11y.run_audit": "تشغيل تدقيق إمكانية الوصول",
        "a11y.audit_title": "تدقيق إمكانية الوصول في Qt",
        "a11y.coverage_summary": "تغطية إمكانية الوصول: {coverage:.1f}% ({covered}/{total} عناصر موسومة)",
        # Common & status
        "common.ok": "موافق",
        "common.cancel": "إلغاء",
        "common.close": "إغلاق",
        "common.apply": "تطبيق",
        "common.search": "بحث",
        "status.ready": "جاهز",
        "status.offline_vault": "خزنة دون اتصال",
        "status.offline_vault_airgap": "خزنة دون اتصال (عزل تام)",
        "status.saved": "تم الحفظ",
        "status.unsaved": "تغييرات غير محفوظة",
        "status.words_count": "{count} كلمة",
    },
    "he": {
        "app.title": "Multi-Writer",
        # Top-level menus & submenus
        "menu.file": "קובץ",
        "menu.edit": "עריכה",
        "menu.view": "תצוגה",
        "menu.plan": "תכנון",
        "menu.review": "סקירה",
        "menu.tools": "כלים",
        "menu.insert": "הוספה",
        "menu.help": "עזרה",
        "menu.recent_projects": "פרויקטים אחרונים",
        "menu.import": "ייבוא",
        "menu.export": "ייצוא",
        "menu.vault_security": "כספת מוצפנת ואבטחה",
        "menu.panels": "חלוניות",
        "menu.appearance": "מראה",
        "menu.binder_collections": "אוספים חכמים בתיקיית הפרויקט",
        "menu.actions": "פעולות",
        # File & project actions
        "action.new_project": "פרויקט חדש",
        "action.new_novel_project": "פרויקט רומן חדש",
        "action.new_academic_project": "פרויקט אקדמי / תזה חדש",
        "action.new_from_template": "חדש מתבנית / ספריית תבניות",
        "action.open_project": "פתיחת פרויקט",
        "action.open_project_folder": "פתיחת תיקיית הפרויקט",
        "action.open_folder": "פתיחת תיקייה",
        "action.save": "שמירה",
        "action.save_project": "שמירת פרויקט",
        "action.save_as": "שמירה בשם",
        "action.auto_version": "צילומי גרסה אוטומטיים (כל 5 דקות ובשמירה)",
        "action.set_active_author": "הגדרת שם מחבר / סוקר פעיל",
        "action.compile_export": "הידור / ייצוא",
        "action.compile_dual_export": "הידור וייצוא דו-מנועי",
        "action.verified_backup": "ייצוא גיבוי נייד מאומת (.mwbackup.zip)",
        "action.print": "הדפסה",
        "action.import": "ייבוא",
        "action.export": "ייצוא",
        "action.quit": "יציאה",
        "action.exit": "יציאה",
        "action.settings": "הגדרות",
        "action.about": "אודות",
        "action.no_recent_projects": "(אין פרויקטים אחרונים)",
        # Import / Export & Security formats
        "export.pdf": "ייצוא PDF",
        "export.docx": "ייצוא DOCX",
        "export.odt": "ייצוא ODT",
        "export.epub": "ייצוא EPUB",
        "export.html": "ייצוא HTML",
        "export.word_doc": "מסמך Word (.docx)",
        "export.overleaf_zip": "חבילת Overleaf (.zip)",
        "export.overleaf_to_docx": "הידור Overleaf (.zip/.tex) ל-Word (.docx)",
        "export.overleaf_arrow_docx": "הידור Overleaf → Word (.docx)",
        "export.latex_doc": "מסמך LaTeX (.tex)",
        "export.markdown_doc": "מסמך Markdown (.md)",
        "export.ywriter": "פרויקט yWriter (.yw7)",
        "export.pptx": "שקופיות PowerPoint (.pptx)",
        "export.xlsx": "חוברת עבודה Excel (.xlsx)",
        "export.ipynb": "מחברת Jupyter (.ipynb)",
        "export.scrivener": "ייצוא Scrivener (.scriv)",
        "export.vault": "ייצוא לכספת מוצפנת (.mwvault)",
        "export.vault_short": "כספת מוצפנת (.mwvault)",
        "import.overleaf_zip": "פרויקט Overleaf (.zip)",
        "import.refs": "ספריית מקורות (Zotero / Mendeley)",
        "import.ywriter": "פרויקט yWriter (.yw7, .yw8)",
        "import.dataset": "מערך נתונים (Excel, CSV, TSV)",
        "import.scrivener": "ייבוא Scrivener (.scriv)",
        "import.vault": "פתיחת כספת מוצפנת (.mwvault)",
        "security.strict_airgap": "נעילת ניתוק רשת מחמירה (חסימת רשת חיצונית)",
        # Edit, formatting & insert actions
        "action.undo": "ביטול",
        "action.redo": "ביצוע מחדש",
        "action.cut": "גזירה",
        "action.copy": "העתקה",
        "action.paste": "הדבקה",
        "action.select_all": "בחירת הכול",
        "action.find": "חיפוש",
        "action.find_replace": "חיפוש והחלפה",
        "action.project_search": "חיפוש בפרויקט",
        "action.project_search_replace": "חיפוש והחלפה בכל הפרויקט",
        "action.insert_citation": "הוספת ציטוט",
        "action.take_snapshot": "שמירת צילום מסמך",
        "action.take_snapshot_short": "שמירת צילום",
        "action.snapshot": "צילום גרסה",
        "action.cite": "ציטוט",
        "action.split": "פיצול",
        "action.command_palette": "לוח פקודות",
        "action.commands": "פקודות",
        "format.bold": "מודגש",
        "format.italic": "נטוי",
        "format.underline": "קו תחתון",
        "format.inline_code": "קוד מוטבע",
        "format.code_block": "בלוק קוד",
        "insert.symbol": "הוספת סמל",
        "insert.table": "הוספת טבלה",
        "insert.figure": "הוספת איור",
        "insert.page_numbering_break": "הוספת מעבר מספור עמודים",
        "insert.complex_table_builder": "בונה טבלאות מורכבות",
        "insert.svg_figure_annotator": "עורך הערות איורי SVG",
        "insert.smart_diagram": "הוספת תרשים חכם",
        # View, appearance & workspaces
        "view.minimalist_chrome": "ממשק מינימליסטי",
        "view.toggle_binder": "הצגה/הסתרה של קלסר הפרויקט",
        "view.toggle_right_panel": "הצגה/הסתרה של החלונית הצדדית",
        "view.split_editor": "פיצול עורך זה לצד זה",
        "view.toggle_split_editor": "החלפת עורך מפוצל",
        "view.zoom_in": "התקרבות",
        "view.zoom_out": "התרחקות",
        "view.reset_zoom": "איפוס זום",
        "view.focus_mode": "מצב מיקוד",
        "view.distraction_free_focus": "מצב מיקוד ללא הסחות",
        "view.typewriter_mode": "מצב מכונת כתיבה",
        "view.typewriter_scrolling": "גלילת מכונת כתיבה",
        "view.dark_mode": "מצב כהה",
        "view.light_mode": "מצב בהיר",
        "view.sepia_mode": "מצב ספיה",
        "view.toggle_theme": "החלפת ערכת נושא כהה / בהירה",
        "view.live_preview": "תצוגה מקדימה חיה",
        "view.full_studio_toolbar": "מעבר לסרגל הכלים המלא",
        "workspace.write": "כתיבה",
        "workspace.data": "נתונים",
        "workspace.diff": "השוואה",
        "workspace.ws_write": "מרחב עבודה: כתיבה",
        "workspace.ws_plan": "מרחב עבודה: תכנון",
        "workspace.ws_cite": "מרחב עבודה: ציטוט",
        "workspace.ws_data": "מרחב עבודה: נתונים",
        "workspace.ws_diff": "מרחב עבודה: השוואה",
        # Workspace tabs
        "tab.markdown": "טקסט Markdown",
        "tab.editor": "עורך Markdown",
        "tab.latex_short": "מסמך LaTeX",
        "tab.latex": "עורך LaTeX",
        "tab.word": "וורד (DOCX)",
        "tab.scrivenings": "תצוגה רציפה",
        "tab.corkboard": "לוח שעם",
        "tab.outliner": "מתאר",
        "tab.timeline": "ציר זמן",
        "tab.characters": "דמויות",
        "tab.references": "מקורות",
        "tab.data_studio": "סטודיו נתונים",
        "tab.diff_viewer": "השוואת גרסאות",
        "tab.slides": "סטודיו שקופיות",
        "tab.notebook": "סטודיו מחברות",
        "tab.git_collab": "שיתוף Git מקומי",
        # Docks, panels & binder controls
        "panel.binder": "קלסר",
        "panel.project_binder": "קלסר הפרויקט",
        "panel.inspector": "מפקח",
        "panel.document_outline": "מתאר המסמך",
        "panel.ai_assistant": "עוזר בינה מלאכותית",
        "panel.ai_assistant_airgapped": "עוזר AI מקומי (מנותק רשת)",
        "panel.entity_tracker": "מעקב ישויות",
        "panel.local_entity_tracker": "מעקב ישויות מקומי",
        "panel.asset_shelf": "מדף איורים וטבלאות",
        "binder.new_document": "מסמך חדש",
        "binder.new_folder": "תיקייה חדשה",
        "binder.rename": "שינוי שם",
        "binder.rename_selected": "שינוי שם הפריט הנבחר",
        "binder.trash": "אשפה",
        "binder.move_to_trash": "העברה לאשפה",
        "binder.add_doc_short": "+ מסמך",
        "binder.add_folder_short": "+ תיקייה",
        "binder.new_section": "+ פרק חדש",
        "binder.section_short": "+ פרק",
        "binder.filter_placeholder": "סינון קלסר...",
        "collection.prefix": "אוסף",
        "collection.all_documents": "כל המסמכים",
        "collection.to_do": "לביצוע",
        "collection.in_progress": "בתהליך",
        "collection.first_draft": "טיוטה ראשונה",
        "collection.revised": "מעודכן",
        "collection.final": "סופי",
        "collection.unused_scenes": "סצנות לא בשימוש",
        "collection.recently_modified": "שונו לאחרונה",
        # Plan, Review & Tools actions
        "plan.knowledge_graph": "גרף ידע וקנבס חזותי",
        "plan.visual_canvas": "לוח קנבס חזותי",
        "plan.chronology": "ציר זמן Aeon ובודק פרדוקסים",
        "plan.snowflake": "אשף תכנון Snowflake",
        "review.margin_comments": "הערות שוליים ומעקב שינויים",
        "review.readability_linter": "בודק קריאות וסגנון Hemingway / Vale",
        "review.word_frequency": "מפת תדירות מילים Manuskript",
        "review.grammar_check": "בדיקת דקדוק",
        "review.offline_grammar_check": "בדיקת דקדוק מקוונת-למחצה (אופליין)",
        "review.spell_check": "בדיקת איות",
        "review.terminology_audit": "ביקורת מונחים (ראשי תיבות, איות ותוויות)",
        "tools.ai_manuscript_review": "סקירת כתב יד ב-AI מקומי",
        "tools.table_fig_gallery": "גלריית תבניות טבלאות ואיורים",
        "tools.word_count": "ספירת מילים והתקדמות ליעד",
        "tools.session_goal": "הגדרת יעד מילים למפגש",
        "tools.deadline_scheduler": "מתזמן יעד מילים לפי מועד הגשה",
        "tools.project_health": "בדיקת תקינות פרויקט",
        "tools.diagnostic_log": "יומן אבחון",
        "tools.slide_deck_studio": "סטודיו שקופיות (.pptx)",
        "tools.notebook_studio": "סטודיו מחברות (.ipynb)",
        "tools.sql_studio": "סטודיו SQL מקומי (SQLite)",
        "tools.open_git_panel": "פתיחת חלונית Git",
        "tools.lan_sync": "התחלה/הצטרפות לסנכרון LAN מוצפן",
        "tools.pdfa_preflight": "בדיקת PDF/A-2b והדפסה",
        "tools.encrypted_vault": "כספת מוצפנת (נעילה/פתיחה)",
        "tools.privacy_preflight": "בדיקת פרטיות מקדימה",
        "tools.privacy_secret_scan": "סריקת פרטיות וסודות לפני ייצוא",
        "tools.read_aloud_tts": "הקראה בקול (TTS מקומי)",
        "tools.plugin_manager": "מנהל תוספים מקומי",
        "tools.offline_dictation": "הכתבה קולית מקומית",
        "tools.offline_voice_dictation": "הכתבה קולית מקומית (אופליין)",
        "tools.offline_tex_cache": "מנהל מטמון TeX מקומי",
        "tools.smart_diagrams": "תרשימים חכמים",
        "tools.support_diagnostics": "אבחון תמיכה",
        "tools.export_support_diagnostics": "ייצוא אבחון תמיכה (.zip)",
        # Themes
        "theme.light": "נייר חם (בהיר)",
        "theme.dark": "צפחה לילית (כהה)",
        "theme.sepia": "ספיה ספרותית (חם)",
        # Local Git Collaboration
        "git.panel_title": "שיתוף פעולה Git מקומי",
        "git.init_repo": "אתחול מאגר Git מקומי",
        "git.branch": "ענף",
        "git.new_branch": "+ ענף",
        "git.refresh": "רענון",
        "git.stage_all": "הכן הכול",
        "git.revert_file": "שחזור קובץ",
        "git.commit_locally": "ביצוע Commit מקומי",
        "git.commit_placeholder": "הזן הודעת Commit מקומית...",
        "git.diff_preview": "תצוגה מקדימה של שינויים",
        "git.commit_history": "היסטוריית Commits מקומית",
        "git.files_header": "קבצים ששונו וחדשים",
        "git.status_clean": "עץ העבודה נקי",
        "git.status_changes": "{count} קבצים ששונו",
        "git.no_repo": "עדיין אין מאגר Git מקומי.",
        # Encrypted LAN Sync
        "lan.title": "סנכרון LAN מוצפן בין עמיתים",
        "lan.start_server": "הפעלת שרת LAN מקומי",
        "lan.stop_server": "עצירת שרת LAN מקומי",
        "lan.join_peer": "חיבור וסנכרון עמית",
        "lan.pairing_code": "סיסמת צימוד",
        "lan.host": "ממשק LAN / מארח",
        "lan.port": "פורט",
        "lan.status_running": "שרת LAN מאזין בכתובת {host}:{port}",
        "lan.status_stopped": "שרת LAN נעצר",
        "lan.conflict_detected": "התנגשות סנכרון נשמרה מקומית עבור '{title}'",
        # i18n & RTL
        "i18n.switch_language": "החלפת שפת ממשק / RTL",
        "i18n.current_language": "שפה: {name}",
        "i18n.rtl_enabled": "פריסה מימין לשמאל (RTL) פעילה",
        "i18n.ltr_enabled": "פריסה משמאל לימין (LTR) פעילה",
        "i18n.load_json": "טעינת חבילת שפה JSON מותאמת...",
        "i18n.load_json_short": "טעינת חבילת JSON",
        "i18n.ui_language": "שפת ממשק",
        "i18n.layout_direction": "כיוון פריסה",
        # Accessibility
        "a11y.run_audit": "הרצת ביקורת נגישות",
        "a11y.audit_title": "ביקורת נגישות Qt",
        "a11y.coverage_summary": "כיסוי נגישות: {coverage:.1f}% ({covered}/{total} פקדים מתויגים)",
        # Common & status
        "common.ok": "אישור",
        "common.cancel": "ביטול",
        "common.close": "סגירה",
        "common.apply": "החל",
        "common.search": "חיפוש",
        "status.ready": "מוכן",
        "status.offline_vault": "כספת מקומית",
        "status.offline_vault_airgap": "כספת מקומית (מנותקת רשת)",
        "status.saved": "נשמר",
        "status.unsaved": "שינויים שלא נשמרו",
        "status.words_count": "{count} מילים",
    },
}


def normalize_locale_code(locale: str) -> str:
    """Normalize locale identifiers such as `'ar-EG'`, `'he_IL'`, or `'EN'` -> `'ar'`, `'he'`, `'en'`."""
    cleaned = str(locale or "").strip().lower().replace("_", "-")
    if not cleaned:
        return "en"
    if cleaned == "iw" or cleaned.startswith("iw-"):
        return "he"
    return cleaned


def _base_locale(locale: str) -> str:
    norm = normalize_locale_code(locale)
    return norm.split("-", 1)[0]


def _strip_qt_mnemonic(text: str) -> Tuple[str, bool, bool]:
    """Strip Qt `&` keyboard accelerator without corrupting literal `' & '` or `'&&'`.

    Returns `(clean_text, had_mnemonic, had_escaped_amp)`.
    """
    had_escaped_amp = "&&" in text
    sentinel = "\x00MW_AMP\x00"
    work = text.replace("&&", sentinel)
    had_mnemonic = bool(_MNEMONIC_AMP_RE.search(work))
    if had_mnemonic:
        work = _MNEMONIC_AMP_RE.sub("", work)
    clean = work.replace(sentinel, "&")
    return clean, had_mnemonic, had_escaped_amp


def _restore_qt_mnemonic(translated: str, had_mnemonic: bool, had_escaped_amp: bool) -> str:
    """Re-apply Qt `&` mnemonic and `&&` literal escaping cleanly on translated UI text."""
    out = translated
    if had_escaped_amp and " & " in out and " && " not in out:
        out = out.replace(" & ", " && ")
    if had_mnemonic and out and not _MNEMONIC_AMP_RE.search(out):
        out = "&" + out
    return out


class I18nManager:
    """Thread-safe offline JSON localization & RTL layout manager."""

    def __init__(self, default_locale: str = "en") -> None:
        self._lock = threading.RLock()
        self._catalogs: Dict[str, Dict[str, str]] = {
            code: dict(entries) for code, entries in BUILTIN_CATALOGS.items()
        }
        self._display_names: Dict[str, str] = dict(LOCALE_DISPLAY_NAMES)
        self._rtl_locales: Set[str] = set(DEFAULT_RTL_LOCALES)
        self._listeners: List[Callable[[str], None]] = []
        self._locale: str = "en"
        self._en_exact_index: Dict[str, str] = {}
        self._en_lower_index: Dict[str, str] = {}
        self._rebuild_english_index_locked()
        self.set_locale(default_locale)

    def _rebuild_english_index_locked(self) -> None:
        """Build fast exact & case-insensitive English phrase -> canonical key lookup tables."""
        exact: Dict[str, str] = {}
        lower: Dict[str, str] = {}
        en_cat = self._catalogs.get("en", {})
        for key, value in en_cat.items():
            if not isinstance(value, str):
                continue
            trimmed = value.strip()
            if not trimmed:
                continue
            exact.setdefault(trimmed, key)
            lower.setdefault(trimmed.lower(), key)
        self._en_exact_index = exact
        self._en_lower_index = lower

    @property
    def current_locale(self) -> str:
        with self._lock:
            return self._locale

    def get_locale(self) -> str:
        return self.current_locale

    def available_locales(self) -> List[str]:
        with self._lock:
            return list(self._catalogs.keys())

    def resolve_locale(self, locale: Optional[str] = None) -> str:
        """Resolve an optional locale string to a loaded canonical locale code without mutating state."""
        if locale is None:
            return self.current_locale
        norm = normalize_locale_code(locale)
        base = _base_locale(norm)
        with self._lock:
            if norm in self._catalogs:
                return norm
            if base in self._catalogs:
                return base
            raise ValueError(
                f"Unsupported locale {locale!r}. Available locales: {sorted(self._catalogs.keys())}"
            )

    def locale_display_name(self, locale: str) -> str:
        norm = normalize_locale_code(locale)
        base = _base_locale(norm)
        with self._lock:
            if norm in self._display_names:
                return self._display_names[norm]
            if base in self._display_names:
                return self._display_names[base]
            direction = "RTL" if self.is_rtl(norm) else "LTR"
            return f"{norm} ({direction})"

    def set_locale(self, locale: str) -> str:
        """Activate a loaded locale (exact match or ISO base match) and notify listeners."""
        norm = normalize_locale_code(locale)
        base = _base_locale(norm)
        with self._lock:
            if norm in self._catalogs:
                resolved = norm
            elif base in self._catalogs:
                resolved = base
            else:
                raise ValueError(
                    f"Unsupported locale {locale!r}. Available locales: {sorted(self._catalogs.keys())}"
                )
            self._locale = resolved
            listeners = list(self._listeners)

        for cb in listeners:
            try:
                cb(resolved)
            except Exception as exc:
                log_suppressed(_logger, f"i18n listener failed for locale '{resolved}'", exc)
        return resolved

    def on_locale_changed(self, callback: Callable[[str], None]) -> None:
        """Register a listener invoked whenever `set_locale()` changes the active locale."""
        if not callable(callback):
            raise TypeError("Locale change callback must be callable.")
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def is_rtl(self, locale: Optional[str] = None) -> bool:
        """Return `True` if `locale` (or active locale when omitted) uses Right-to-Left layout."""
        target = normalize_locale_code(locale) if locale is not None else self.current_locale
        base = _base_locale(target)
        with self._lock:
            return target in self._rtl_locales or base in self._rtl_locales

    def register_catalog(
        self,
        locale: str,
        strings: Mapping[str, Any],
        *,
        display_name: Optional[str] = None,
        rtl: Optional[bool] = None,
        merge: bool = True,
    ) -> str:
        """Register or merge an in-memory translation catalog for `locale`."""
        norm = normalize_locale_code(locale)
        if not norm:
            raise ValueError("Locale code cannot be empty.")
        if not isinstance(strings, Mapping):
            raise ValueError("Translation catalog strings must be a JSON object/mapping.")

        sanitized: Dict[str, str] = {}
        for k, v in strings.items():
            if not isinstance(k, str) or not k.strip():
                continue
            sanitized[k] = str(v)

        with self._lock:
            if merge and norm in self._catalogs:
                self._catalogs[norm].update(sanitized)
            else:
                self._catalogs[norm] = sanitized
            if norm == "en":
                self._rebuild_english_index_locked()
            if rtl is True:
                self._rtl_locales.add(norm)
            elif rtl is False:
                self._rtl_locales.discard(norm)
            if display_name:
                self._display_names[norm] = str(display_name)
            elif norm not in self._display_names:
                direction = "RTL" if self.is_rtl(norm) else "LTR"
                self._display_names[norm] = f"{norm} ({direction})"
        return norm

    def load_locale_json(self, path: str, locale: Optional[str] = None) -> str:
        """Load a community JSON language pack from disk and register it locally.

        Supports both flat JSON (`{"menu.file": "Ficheiro", ...}`) and structured packs:
        `{"locale": "pt", "name": "Português (LTR)", "rtl": false, "strings": {...}}`.
        """
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(f"Locale JSON file not found: {path!r}")

        file_size = os.path.getsize(path)
        if file_size > MAX_LOCALE_JSON_BYTES:
            raise ValueError(
                f"Locale JSON exceeds safety size limit ({file_size} > {MAX_LOCALE_JSON_BYTES} bytes)."
            )

        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)

        if not isinstance(payload, dict):
            raise ValueError("Locale JSON root must be a JSON object.")

        display_name: Optional[str] = None
        rtl_flag: Optional[bool] = None
        detected_locale = locale

        if "strings" in payload and isinstance(payload["strings"], dict):
            strings_map = payload["strings"]
            if not detected_locale and isinstance(payload.get("locale"), str):
                detected_locale = payload["locale"]
            if isinstance(payload.get("name"), str) and payload["name"].strip():
                display_name = payload["name"].strip()
            if isinstance(payload.get("rtl"), bool):
                rtl_flag = payload["rtl"]
        else:
            # Flat key->value map (optional _meta keys handled safely)
            strings_map = {}
            for k, v in payload.items():
                if k == "_locale" and not detected_locale and isinstance(v, str):
                    detected_locale = v
                elif k == "_name" and isinstance(v, str):
                    display_name = v
                elif k == "_rtl" and isinstance(v, bool):
                    rtl_flag = v
                elif not k.startswith("_") and isinstance(v, (str, int, float)):
                    strings_map[k] = str(v)

        if not detected_locale:
            stem = os.path.splitext(os.path.basename(path))[0]
            detected_locale = stem or "custom"

        return self.register_catalog(
            detected_locale,
            strings_map,
            display_name=display_name,
            rtl=rtl_flag,
            merge=True,
        )

    def t(
        self,
        key: str,
        default: Optional[str] = None,
        *,
        locale: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """Translate `key` using requested/active locale with fallback to `en`, `default`, and `key`."""
        lookup_locale = normalize_locale_code(locale) if locale is not None else self.current_locale
        base = _base_locale(lookup_locale)

        with self._lock:
            template: Optional[str] = None
            for cand in (lookup_locale, base, "en"):
                cat = self._catalogs.get(cand)
                if cat is not None and key in cat:
                    template = cat[key]
                    break

        if template is None:
            template = default if default is not None else key

        if kwargs:
            try:
                return template.format(**kwargs)
            except (KeyError, ValueError, IndexError) as exc:
                log_suppressed(
                    _logger,
                    f"i18n format substitution failed for key={key!r} locale={lookup_locale!r}",
                    exc,
                )
        return template

    def _lookup_english_key_locked(self, phrase: str) -> Optional[str]:
        """Resolve an English phrase (exact then case-insensitive) to a canonical catalog key."""
        key = self._en_exact_index.get(phrase)
        if key is not None:
            return key
        return self._en_lower_index.get(phrase.lower())

    def _translate_core_phrase_locked(self, core: str, target_locale: str, base_locale: str) -> Optional[str]:
        """Translate a trimmed UI phrase while preserving Qt mnemonics, suffixes, icons, and prefixes."""
        clean, had_mnemonic, had_escaped_amp = _strip_qt_mnemonic(core)

        def _resolve_key(candidate: str) -> Optional[str]:
            k = self._lookup_english_key_locked(candidate)
            if k is None:
                return None
            for cand_loc in (target_locale, base_locale):
                cat = self._catalogs.get(cand_loc)
                if cat is not None and k in cat:
                    return cat[k]
            en_cat = self._catalogs.get("en")
            if en_cat is not None and k in en_cat:
                return en_cat[k]
            return None

        # 1. Exact/case-insensitive direct match
        direct = _resolve_key(clean)
        if direct is not None:
            return _restore_qt_mnemonic(direct, had_mnemonic, had_escaped_amp)

        # 2. Iteratively strip trailing shortcut / dropdown arrow / ellipsis / colon suffixes
        stem = clean
        collected_suffixes: List[str] = []
        suffix_patterns = (
            _TRAILING_PAREN_SHORTCUT_RE,
            _TRAILING_SPACED_SHORTCUT_RE,
            _TRAILING_DROPDOWN_RE,
            _TRAILING_ELLIPSIS_RE,
            _TRAILING_COLON_RE,
        )
        while stem:
            stripped_any = False
            for pat in suffix_patterns:
                m = pat.search(stem)
                if m is not None and m.start() > 0:
                    collected_suffixes.append(m.group(1))
                    stem = stem[: m.start()].rstrip()
                    stripped_any = True
                    matched = _resolve_key(stem)
                    if matched is not None:
                        out = _restore_qt_mnemonic(matched, had_mnemonic, had_escaped_amp)
                        for sfx in reversed(collected_suffixes):
                            # Avoid duplicating trailing punctuation if already present in catalog
                            if sfx in ("...", "…", ":") and out.endswith(sfx):
                                continue
                            out += sfx
                        return out
                    break
            if not stripped_any:
                break

        # 3. Leading non-ASCII icon / glyph prefix (e.g. "● Ready", "🎨 Figures & Tables Shelf", "✎\nWrite")
        icon_match = _LEADING_NON_ASCII_ICON_RE.match(core)
        if icon_match is not None:
            icon_prefix, remainder = icon_match.group(1), icon_match.group(2)
            if remainder:
                inner = self._translate_core_phrase_locked(remainder, target_locale, base_locale)
                if inner is not None:
                    return icon_prefix + inner

        # 4. Compound "<Prefix>: <Value>" when BOTH halves exist in the catalog (e.g. "Collection: All Documents")
        if ": " in clean:
            left, right = clean.split(": ", 1)
            left_tr = _resolve_key(left.strip())
            right_tr = _resolve_key(right.strip())
            if left_tr is not None and right_tr is not None:
                return _restore_qt_mnemonic(f"{left_tr}: {right_tr}", had_mnemonic, had_escaped_amp)

        return None

    def translate_ui_text(self, english_text: str, locale: Optional[str] = None) -> str:
        """Translate an English Qt UI string to `locale` (or active locale), preserving decorators.

        Normalizes leading/trailing whitespace, handles Qt `&` mnemonics cleanly without
        corrupting literal `' & '` conjunctions, preserves trailing `...` / `:` / dropdown
        arrows / `(Ctrl+...)` shortcut suffixes, and returns `english_text` unchanged when
        the target locale is English (`en`) or no matching key exists.
        """
        if not isinstance(english_text, str) or not english_text:
            return str(english_text or "")

        target_locale = normalize_locale_code(locale) if locale is not None else self.current_locale
        base_locale = _base_locale(target_locale)

        # Returning English source strings verbatim guarantees 100% lossless round-trip restoration.
        if target_locale == "en" or (base_locale == "en" and target_locale not in self._catalogs):
            return english_text

        ws_match = _LEAD_TRAIL_WS_RE.match(english_text)
        if ws_match is None:
            return english_text
        lead_ws, core, trail_ws = ws_match.group(1), ws_match.group(2), ws_match.group(3)
        if not core:
            return english_text

        with self._lock:
            translated = self._translate_core_phrase_locked(core, target_locale, base_locale)
        if translated is None:
            return english_text
        return f"{lead_ws}{translated}{trail_ws}"


# ---------------------------------------------------------------------------
# Module-Level Singleton, English Phrase Lookup & Offline Persistence
# ---------------------------------------------------------------------------

_DEFAULT_MANAGER = I18nManager(default_locale="en")


def get_i18n_manager() -> I18nManager:
    """Return the process-wide `I18nManager` singleton."""
    return _DEFAULT_MANAGER


def t(
    key: str,
    default: Optional[str] = None,
    *,
    locale: Optional[str] = None,
    **kwargs: Any,
) -> str:
    """Translate `key` through the global `I18nManager` singleton."""
    return _DEFAULT_MANAGER.t(key, default=default, locale=locale, **kwargs)


def set_locale(locale: str) -> str:
    """Set the active global UI locale."""
    return _DEFAULT_MANAGER.set_locale(locale)


def get_locale() -> str:
    """Return the active global UI locale code."""
    return _DEFAULT_MANAGER.get_locale()


def is_rtl(locale: Optional[str] = None) -> bool:
    """Return `True` when `locale` (or active locale) is Right-to-Left."""
    return _DEFAULT_MANAGER.is_rtl(locale)


def load_locale_json(path: str, locale: Optional[str] = None) -> str:
    """Load a custom JSON language pack into the global `I18nManager` singleton."""
    return _DEFAULT_MANAGER.load_locale_json(path, locale=locale)


def translate_ui_text(english_text: str, locale: Optional[str] = None) -> str:
    """Translate an English Qt UI string via the global `I18nManager` singleton."""
    return _DEFAULT_MANAGER.translate_ui_text(english_text, locale=locale)


def get_default_locale_config_path() -> str:
    """Return the default offline locale preference path (`~/.config/Multi-Writer/locale.json`)."""
    return os.path.join(os.path.expanduser("~"), ".config", "Multi-Writer", "locale.json")


def save_locale_preference(locale: str, config_path: Optional[str] = None) -> str:
    """Persist `{"locale": resolved}` atomically to disk (`tempfile` + `os.replace`).

    Defaults to `~/.config/Multi-Writer/locale.json` when `config_path` is omitted.
    Returns the resolved canonical locale code saved to disk.
    """
    resolved = _DEFAULT_MANAGER.resolve_locale(locale)
    target_path = (
        os.path.expanduser(str(config_path))
        if config_path is not None and str(config_path).strip()
        else get_default_locale_config_path()
    )
    parent_dir = os.path.dirname(os.path.abspath(target_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    payload = json.dumps({"locale": resolved}, indent=2, ensure_ascii=False) + "\n"
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent_dir or ".",
            prefix=".locale_",
            suffix=".tmp",
            delete=False,
        ) as tmp_fh:
            tmp_path = tmp_fh.name
            tmp_fh.write(payload)
            tmp_fh.flush()
            try:
                os.fsync(tmp_fh.fileno())
            except OSError as exc:
                log_suppressed(_logger, "os.fsync() unsupported for locale preference temp file", exc)
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError as exc:
                log_suppressed(_logger, f"Failed cleaning up temporary locale file {tmp_path!r}", exc)
    return resolved


def load_locale_preference(config_path: Optional[str] = None) -> str:
    """Load persisted locale code from disk, falling back cleanly to `'en'` on missing/corrupt data."""
    target_path = (
        os.path.expanduser(str(config_path))
        if config_path is not None and str(config_path).strip()
        else get_default_locale_config_path()
    )
    if not os.path.isfile(target_path):
        return "en"

    try:
        if os.path.getsize(target_path) > MAX_LOCALE_PREF_BYTES:
            _logger.warning("Locale preference file exceeds safety cap; defaulting to 'en': %s", target_path)
            return "en"
        with open(target_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, TypeError) as exc:
        log_suppressed(_logger, f"Failed reading locale preference from {target_path!r}; falling back to 'en'", exc)
        return "en"

    if not isinstance(data, dict):
        return "en"
    raw_locale = data.get("locale")
    if not isinstance(raw_locale, str) or not raw_locale.strip():
        return "en"

    try:
        return _DEFAULT_MANAGER.resolve_locale(raw_locale)
    except ValueError as exc:
        log_suppressed(_logger, f"Persisted locale {raw_locale!r} is unavailable; falling back to 'en'", exc)
        return "en"


# ---------------------------------------------------------------------------
# Qt Layout Direction & Reversible Recursive Widget-Tree Retranslator
# ---------------------------------------------------------------------------


def apply_qt_layout_direction(widget_or_app: Any, locale: Optional[str] = None) -> str:
    """Apply `Qt.LayoutDirection.RightToLeft` or `LeftToRight` cleanly on a Qt widget or QApplication.

    Works seamlessly under real PySide6/PyQt6 as well as headless CI widget stubs.
    Returns `'rtl'` or `'ltr'`.
    """
    rtl = is_rtl(locale)
    direction_tag = "rtl" if rtl else "ltr"
    if widget_or_app is None:
        return direction_tag

    qt_direction: Any = direction_tag
    try:
        from ..ui import qt_compat

        if qt_compat.QT_AVAILABLE and qt_compat.QtCore is not None:
            qt_ns = getattr(qt_compat.QtCore, "Qt", None)
            ld_enum = getattr(qt_ns, "LayoutDirection", None)
            if ld_enum is not None:
                qt_direction = (
                    ld_enum.RightToLeft if rtl else ld_enum.LeftToRight
                )
            elif qt_ns is not None and hasattr(qt_ns, "RightToLeft"):
                qt_direction = qt_ns.RightToLeft if rtl else qt_ns.LeftToRight
    except Exception as exc:
        log_suppressed(_logger, "Could not resolve Qt.LayoutDirection enum; using symbolic direction", exc)

    set_fn = getattr(widget_or_app, "setLayoutDirection", None)
    if callable(set_fn):
        try:
            set_fn(qt_direction)
        except Exception as exc:
            log_suppressed(_logger, "setLayoutDirection() failed on target object", exc)

    # Record deterministic symbolic direction metadata for headless inspection & diagnostics
    try:
        setattr(widget_or_app, "_mw_layout_direction", direction_tag)
        setattr(widget_or_app, "_mw_locale", normalize_locale_code(locale) if locale else get_locale())
    except Exception as exc:
        log_suppressed(_logger, "Could not attach symbolic layout direction metadata", exc)

    return direction_tag


def _load_qt_runtime() -> Tuple[bool, Any, Any]:
    """Safely inspect optional Qt runtime without failing in headless or core-only contexts."""
    try:
        from ..ui import qt_compat

        return bool(qt_compat.QT_AVAILABLE), qt_compat.QtWidgets, qt_compat.QtGui
    except Exception as exc:
        log_suppressed(_logger, "Optional qt_compat unavailable during widget retranslation", exc)
        return False, None, None


def _is_stub_catchall(obj: Any) -> bool:
    """Return True for `_HeadlessStubWidget` instances whose `__getattr__` synthesizes lambdas."""
    if obj is None:
        return True
    for cls in type(obj).__mro__:
        if cls.__name__ == "_HeadlessStubWidget":
            return True
    return False


def _mro_names(obj: Any) -> Set[str]:
    return {cls.__name__ for cls in type(obj).__mro__}


def _has_real_method(obj: Any, method_name: str) -> bool:
    """Return True if `method_name` is genuinely defined on `obj` (not synthesized by `__getattr__`)."""
    if obj is None or _is_stub_catchall(obj):
        return False
    inst_dict = getattr(obj, "__dict__", None)
    if isinstance(inst_dict, dict) and method_name in inst_dict:
        return callable(inst_dict[method_name])
    for cls in type(obj).__mro__:
        if method_name in getattr(cls, "__dict__", {}):
            return callable(getattr(obj, method_name, None))
    return False


def _get_orig_cache(obj: Any, attr: str) -> Any:
    """Read cached original English UI string/list from Python attr or Qt dynamic QObject property."""
    val = getattr(obj, attr, None)
    if val is not None:
        return val
    prop_fn = getattr(obj, "property", None)
    if callable(prop_fn):
        try:
            qval = prop_fn(attr)
            if qval is not None:
                if attr == "_mw_i18n_orig_tabs" and isinstance(qval, str):
                    try:
                        parsed = json.loads(qval)
                        if isinstance(parsed, list):
                            return parsed
                    except ValueError as exc:
                        log_suppressed(_logger, "Invalid JSON in Qt _mw_i18n_orig_tabs property", exc)
                return qval
        except Exception as exc:
            log_suppressed(_logger, f"property({attr!r}) lookup failed during i18n caching", exc)
    return None


def _set_orig_cache(obj: Any, attr: str, value: Any) -> None:
    """Cache original English UI string/list on BOTH Python attr and Qt dynamic QObject property."""
    try:
        setattr(obj, attr, value)
    except Exception as exc:
        log_suppressed(_logger, f"setattr({attr!r}) failed on UI object", exc)

    set_prop_fn = getattr(obj, "setProperty", None)
    if callable(set_prop_fn):
        try:
            qt_val = json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
            set_prop_fn(attr, qt_val)
        except Exception as exc:
            log_suppressed(_logger, f"setProperty({attr!r}) failed on UI object", exc)


def _safe_str_call(obj: Any, method_name: str) -> Optional[str]:
    fn = getattr(obj, method_name, None)
    if not callable(fn):
        return None
    try:
        res = fn()
        return str(res) if res is not None else ""
    except Exception as exc:
        log_suppressed(_logger, f"{method_name}() call failed during widget retranslation", exc)
        return None


def _is_qmenu(obj: Any, qt_available: bool, qt_widgets: Any) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    if qt_available and qt_widgets is not None:
        qmenu_cls = getattr(qt_widgets, "QMenu", None)
        if qmenu_cls is not None and isinstance(obj, qmenu_cls):
            return True
    names = _mro_names(obj)
    if any(n == "QMenu" or n.endswith("Menu") for n in names) and "QMenuBar" not in names:
        return callable(getattr(obj, "title", None)) and (
            callable(getattr(obj, "actions", None))
            or hasattr(obj, "_actions")
            or hasattr(obj, "_submenus")
        )
    return False


def _is_qaction(obj: Any, qt_available: bool, qt_widgets: Any, qt_gui: Any) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    if qt_available:
        qact_cls = getattr(qt_gui, "QAction", None) or getattr(qt_widgets, "QAction", None)
        if qact_cls is not None and isinstance(obj, qact_cls):
            return True
    names = _mro_names(obj)
    if any(n == "QAction" or n.endswith("Action") for n in names):
        return callable(getattr(obj, "text", None)) and callable(getattr(obj, "setText", None))
    return False


def _is_qtabwidget(obj: Any, qt_available: bool, qt_widgets: Any) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    names = _mro_names(obj)
    if "QTabBar" in names or any(n.endswith("TabBar") for n in names):
        return False
    if qt_available and qt_widgets is not None:
        qtab_cls = getattr(qt_widgets, "QTabWidget", None)
        if qtab_cls is not None and isinstance(obj, qtab_cls):
            return True
    if any(n == "QTabWidget" or n.endswith("TabWidget") for n in names):
        return callable(getattr(obj, "count", None)) and callable(getattr(obj, "tabText", None))
    return callable(getattr(obj, "count", None)) and callable(getattr(obj, "tabText", None))


def _is_qdockwidget(obj: Any, qt_available: bool, qt_widgets: Any, *, from_docks: bool = False) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    if qt_available and qt_widgets is not None:
        qdock_cls = getattr(qt_widgets, "QDockWidget", None)
        if qdock_cls is not None and isinstance(obj, qdock_cls):
            return True
    names = _mro_names(obj)
    if "QMainWindow" in names:
        return False
    if from_docks and callable(getattr(obj, "windowTitle", None)):
        return True
    if any(n == "QDockWidget" or n.endswith("DockWidget") or n.endswith("Dock") for n in names):
        return callable(getattr(obj, "windowTitle", None))
    return False


def _is_qgroupbox(obj: Any, qt_available: bool, qt_widgets: Any) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    if qt_available and qt_widgets is not None:
        qgb_cls = getattr(qt_widgets, "QGroupBox", None)
        if qgb_cls is not None and isinstance(obj, qgb_cls):
            return True
    names = _mro_names(obj)
    if any(n == "QGroupBox" or n.endswith("GroupBox") for n in names):
        return callable(getattr(obj, "title", None)) and (
            callable(getattr(obj, "setTitle", None)) or hasattr(obj, "_title")
        )
    return False


def _is_text_widget(obj: Any, qt_available: bool, qt_widgets: Any) -> bool:
    """Return True for buttons and labels whose `.text()` holds translatable UI chrome."""
    if obj is None or _is_stub_catchall(obj):
        return False
    names = _mro_names(obj)
    if names & _EXCLUDED_CONTENT_CLASS_NAMES:
        return False
    if qt_available and qt_widgets is not None:
        qbtn_cls = getattr(qt_widgets, "QAbstractButton", None)
        qlbl_cls = getattr(qt_widgets, "QLabel", None)
        if qbtn_cls is not None and isinstance(obj, qbtn_cls):
            return True
        if qlbl_cls is not None and isinstance(obj, qlbl_cls):
            return True
    if names & _TEXT_WIDGET_CLASS_NAMES:
        return callable(getattr(obj, "text", None))
    if any(
        n.endswith(("PushButton", "ToolButton", "CheckBox", "RadioButton", "Label", "Button"))
        for n in names
    ):
        return callable(getattr(obj, "text", None))
    return False


def _is_qlineedit(obj: Any, qt_available: bool, qt_widgets: Any) -> bool:
    if obj is None or _is_stub_catchall(obj):
        return False
    if qt_available and qt_widgets is not None:
        qle_cls = getattr(qt_widgets, "QLineEdit", None)
        if qle_cls is not None and isinstance(obj, qle_cls):
            return True
    names = _mro_names(obj)
    return any(n == "QLineEdit" or n.endswith("LineEdit") for n in names)


def _is_walkable_node(obj: Any, qt_available: bool, qt_widgets: Any, qt_gui: Any) -> bool:
    if obj is None or isinstance(obj, (str, bytes, int, float, bool, list, dict, set, tuple)):
        return False
    if _is_stub_catchall(obj):
        return False
    if qt_available and qt_widgets is not None:
        qwidget_cls = getattr(qt_widgets, "QWidget", None)
        if qwidget_cls is not None and isinstance(obj, qwidget_cls):
            return True
    if _is_qmenu(obj, qt_available, qt_widgets):
        return True
    if _is_qaction(obj, qt_available, qt_widgets, qt_gui):
        return True
    if _is_qtabwidget(obj, qt_available, qt_widgets):
        return True
    if _is_qdockwidget(obj, qt_available, qt_widgets):
        return True
    if _is_qgroupbox(obj, qt_available, qt_widgets):
        return True
    if _is_text_widget(obj, qt_available, qt_widgets):
        return True
    if _is_qlineedit(obj, qt_available, qt_widgets):
        return True
    if _has_real_method(obj, "retranslate_ui"):
        return True
    # Headless widget containers / mocks exposing typical Qt structure
    return any(
        hasattr(obj, attr)
        for attr in ("objectName", "styleSheet", "setVisible", "_widgets", "_tabs", "_docks", "_toolbars", "_menus")
    )


def _set_menu_title(menu: Any, new_title: str) -> bool:
    set_fn = getattr(menu, "setTitle", None)
    if callable(set_fn):
        try:
            set_fn(new_title)
            return True
        except Exception as exc:
            log_suppressed(_logger, "QMenu.setTitle() failed during retranslation", exc)
    if hasattr(menu, "_title"):
        try:
            menu._title = str(new_title)
            return True
        except Exception as exc:
            log_suppressed(_logger, "Fallback menu._title update failed during retranslation", exc)
    return False


def _set_tab_text(tab_widget: Any, index: int, new_label: str) -> bool:
    set_fn = getattr(tab_widget, "setTabText", None)
    if callable(set_fn):
        try:
            set_fn(index, new_label)
            return True
        except Exception as exc:
            log_suppressed(_logger, f"QTabWidget.setTabText({index}) failed during retranslation", exc)
    raw_tabs = getattr(tab_widget, "_tabs", None)
    if isinstance(raw_tabs, list) and 0 <= index < len(raw_tabs):
        try:
            entry = raw_tabs[index]
            if isinstance(entry, tuple) and len(entry) >= 2:
                raw_tabs[index] = (entry[0], str(new_label)) + entry[2:]
            else:
                raw_tabs[index] = (entry, str(new_label))
            return True
        except Exception as exc:
            log_suppressed(_logger, f"Fallback tab_widget._tabs[{index}] update failed", exc)
    return False


def _set_widget_text(widget: Any, new_text: str) -> bool:
    set_fn = getattr(widget, "setText", None)
    if callable(set_fn):
        try:
            set_fn(new_text)
            return True
        except Exception as exc:
            log_suppressed(_logger, "Widget.setText() failed during retranslation", exc)
    if hasattr(widget, "_text"):
        try:
            widget._text = str(new_text)
            return True
        except Exception as exc:
            log_suppressed(_logger, "Fallback widget._text update failed during retranslation", exc)
    return False


def _set_dock_title(dock: Any, new_title: str) -> bool:
    set_fn = getattr(dock, "setWindowTitle", None)
    if callable(set_fn):
        try:
            set_fn(new_title)
            return True
        except Exception as exc:
            log_suppressed(_logger, "QDockWidget.setWindowTitle() failed during retranslation", exc)
    if hasattr(dock, "_window_title"):
        try:
            dock._window_title = str(new_title)
            return True
        except Exception as exc:
            log_suppressed(_logger, "Fallback dock._window_title update failed", exc)
    return False


def retranslate_widget_tree(root: Any, locale: Optional[str] = None) -> Dict[str, Any]:
    """Recursively, reversibly, and idempotently retranslate a Qt/headless widget hierarchy.

    Caches every visited widget's original English label in `_mw_i18n_orig_*` on first visit
    (stored on both Python attributes and Qt dynamic properties when supported), guaranteeing
    that arbitrary locale sequences (`en -> es -> fr -> de -> ar -> he -> en`) are 100%
    lossless and reversible.

    Returns a summary dictionary:
        `{"locale": resolved, "menus": int, "actions": int, "tabs": int, "docks": int,
          "widgets": int, "total_updated": int}`.
    """
    resolved = _DEFAULT_MANAGER.resolve_locale(locale)
    counts: Dict[str, int] = {
        "menus": 0,
        "actions": 0,
        "tabs": 0,
        "docks": 0,
        "widgets": 0,
    }
    if root is None:
        return {
            "locale": resolved,
            "menus": 0,
            "actions": 0,
            "tabs": 0,
            "docks": 0,
            "widgets": 0,
            "total_updated": 0,
        }

    qt_available, qt_widgets, qt_gui = _load_qt_runtime()

    seen_menus: Set[int] = set()
    seen_actions: Set[int] = set()
    seen_tabs: Set[int] = set()
    seen_docks: Set[int] = set()
    seen_widgets: Set[int] = set()
    seen_nodes: Set[int] = set()
    panels_to_retranslate: List[Any] = []
    seen_panels: Set[int] = set()

    def _retranslate_action(act: Any) -> None:
        if act is None or _is_stub_catchall(act):
            return
        aid = id(act)
        if aid in seen_actions:
            return
        seen_actions.add(aid)

        # Skip menu separators
        is_sep_fn = getattr(act, "isSeparator", None)
        if callable(is_sep_fn):
            try:
                if is_sep_fn():
                    return
            except Exception as exc:
                log_suppressed(_logger, "QAction.isSeparator() check failed", exc)

        # If this action represents a submenu in headless mode, recurse safely.
        # On real PySide6 6.10+, NEVER call QAction.menu() (its wrapper can destroy live C++ QMenus);
        # direct child QMenus are traversed via QObject.children() in _retranslate_menu / menuBar pass.
        if not qt_available:
            menu_fn = getattr(act, "menu", None)
            if callable(menu_fn):
                try:
                    sub = menu_fn()
                    if sub is not None and _is_qmenu(sub, qt_available, qt_widgets):
                        _retranslate_menu(sub)
                        return
                except Exception as exc:
                    log_suppressed(_logger, "QAction.menu() check failed during retranslation", exc)

        updated = False
        cur_text = _safe_str_call(act, "text")
        if cur_text is not None:
            orig_text = _get_orig_cache(act, "_mw_i18n_orig_text")
            if orig_text is None:
                orig_text = cur_text
                _set_orig_cache(act, "_mw_i18n_orig_text", orig_text)
            if orig_text:
                new_text = translate_ui_text(str(orig_text), locale=resolved)
                if new_text != cur_text:
                    if _set_widget_text(act, new_text):
                        updated = True

        # Retranslate action tooltip if present
        cur_tip = _safe_str_call(act, "toolTip")
        if cur_tip is not None:
            orig_tip = _get_orig_cache(act, "_mw_i18n_orig_tooltip")
            if orig_tip is None:
                orig_tip = cur_tip
                _set_orig_cache(act, "_mw_i18n_orig_tooltip", orig_tip)
            if orig_tip:
                new_tip = translate_ui_text(str(orig_tip), locale=resolved)
                if new_tip != cur_tip:
                    set_tip_fn = getattr(act, "setToolTip", None)
                    if callable(set_tip_fn):
                        try:
                            set_tip_fn(new_tip)
                            updated = True
                        except Exception as exc:
                            log_suppressed(_logger, "QAction.setToolTip() failed", exc)

        if updated:
            counts["actions"] += 1

    def _retranslate_menu(menu: Any) -> None:
        if menu is None or _is_stub_catchall(menu):
            return
        mid = id(menu)
        if mid in seen_menus:
            return
        seen_menus.add(mid)

        # Skip Qt internal empty-title extension/overflow QMenus (e.g. QMenuBar overflow container)
        cur_title = _safe_str_call(menu, "title")
        if cur_title is not None and not cur_title.strip():
            return

        # Prevent QMenu.menuAction() from being re-processed as a standalone QAction by any overflow menu
        ma_fn = getattr(menu, "menuAction", None)
        if callable(ma_fn):
            try:
                ma = ma_fn()
                if ma is not None:
                    seen_actions.add(id(ma))
            except Exception as exc:
                log_suppressed(_logger, "QMenu.menuAction() inspection failed during retranslation", exc)

        if cur_title is not None:
            orig_title = _get_orig_cache(menu, "_mw_i18n_orig_title")
            if orig_title is None:
                orig_title = cur_title
                _set_orig_cache(menu, "_mw_i18n_orig_title", orig_title)
            if orig_title:
                new_title = translate_ui_text(str(orig_title), locale=resolved)
                if new_title != cur_title:
                    if _set_menu_title(menu, new_title):
                        counts["menus"] += 1

        # Traverse nested child QMenus safely via QObject.children() on real Qt (avoids PySide6 QAction.menu() GC bug)
        child_menu_action_ids: Set[int] = set()
        if qt_available and qt_widgets is not None and callable(getattr(menu, "children", None)):
            qmenu_cls = getattr(qt_widgets, "QMenu", None)
            if qmenu_cls is not None:
                try:
                    for child in menu.children():
                        if isinstance(child, qmenu_cls):
                            ma_fn = getattr(child, "menuAction", None)
                            if callable(ma_fn):
                                ma = ma_fn()
                                if ma is not None:
                                    child_menu_action_ids.add(id(ma))
                            _retranslate_menu(child)
                except Exception as exc:
                    log_suppressed(_logger, "QMenu.children() traversal failed during retranslation", exc)

        # Traverse menu actions (real Qt + headless)
        actions_list: List[Any] = []
        actions_fn = getattr(menu, "actions", None)
        if callable(actions_fn):
            try:
                actions_list.extend(list(actions_fn()))
            except Exception as exc:
                log_suppressed(_logger, "QMenu.actions() failed during retranslation", exc)
        raw_actions = getattr(menu, "_actions", None)
        if isinstance(raw_actions, (list, tuple)):
            actions_list.extend(raw_actions)

        for act in actions_list:
            if id(act) in child_menu_action_ids:
                continue
            _retranslate_action(act)

        # Traverse headless nested submenus stored in `_submenus`
        raw_submenus = getattr(menu, "_submenus", None)
        if isinstance(raw_submenus, (list, tuple)):
            for sub in raw_submenus:
                _retranslate_menu(sub)

    def _retranslate_tab_widget(tw: Any) -> None:
        tid = id(tw)
        if tid in seen_tabs:
            return
        seen_tabs.add(tid)

        count_fn = getattr(tw, "count", None)
        tab_text_fn = getattr(tw, "tabText", None)
        if not callable(count_fn) or not callable(tab_text_fn):
            return
        try:
            total_tabs = int(count_fn())
        except Exception as exc:
            log_suppressed(_logger, "QTabWidget.count() failed during retranslation", exc)
            return

        cached = _get_orig_cache(tw, "_mw_i18n_orig_tabs")
        orig_tabs: List[str] = list(cached) if isinstance(cached, list) else []
        cache_dirty = cached is None

        for idx in range(total_tabs):
            try:
                cur_label = str(tab_text_fn(idx) or "")
            except Exception as exc:
                log_suppressed(_logger, f"QTabWidget.tabText({idx}) failed", exc)
                continue

            if idx >= len(orig_tabs):
                orig_tabs.append(cur_label)
                cache_dirty = True

            orig_label = orig_tabs[idx]
            new_label = translate_ui_text(orig_label, locale=resolved)
            if new_label != cur_label:
                if _set_tab_text(tw, idx, new_label):
                    counts["tabs"] += 1

        if cache_dirty:
            _set_orig_cache(tw, "_mw_i18n_orig_tabs", orig_tabs)

    def _retranslate_dock(dock: Any) -> None:
        did = id(dock)
        if did in seen_docks:
            return
        seen_docks.add(did)

        cur_title = _safe_str_call(dock, "windowTitle")
        if cur_title is not None:
            orig_title = _get_orig_cache(dock, "_mw_i18n_orig_title")
            if orig_title is None:
                orig_title = cur_title
                _set_orig_cache(dock, "_mw_i18n_orig_title", orig_title)
            if orig_title:
                new_title = translate_ui_text(str(orig_title), locale=resolved)
                if new_title != cur_title:
                    if _set_dock_title(dock, new_title):
                        counts["docks"] += 1

    def _retranslate_groupbox(gb: Any) -> None:
        gid = id(gb)
        if gid in seen_widgets:
            return
        seen_widgets.add(gid)

        cur_title = _safe_str_call(gb, "title")
        if cur_title is not None:
            orig_title = _get_orig_cache(gb, "_mw_i18n_orig_title")
            if orig_title is None:
                orig_title = cur_title
                _set_orig_cache(gb, "_mw_i18n_orig_title", orig_title)
            if orig_title:
                new_title = translate_ui_text(str(orig_title), locale=resolved)
                if new_title != cur_title:
                    if _set_menu_title(gb, new_title):
                        counts["widgets"] += 1

    def _retranslate_text_widget(w: Any) -> None:
        wid = id(w)
        if wid in seen_widgets:
            return
        seen_widgets.add(wid)

        updated = False
        cur_text = _safe_str_call(w, "text")
        if cur_text is not None:
            orig_text = _get_orig_cache(w, "_mw_i18n_orig_text")
            if orig_text is None:
                orig_text = cur_text
                _set_orig_cache(w, "_mw_i18n_orig_text", orig_text)
            if orig_text:
                new_text = translate_ui_text(str(orig_text), locale=resolved)
                if new_text != cur_text:
                    if _set_widget_text(w, new_text):
                        updated = True

        # Retranslate attached dropdown menu on QToolButton / QPushButton if present
        menu_fn = getattr(w, "menu", None)
        if callable(menu_fn):
            try:
                popup = menu_fn()
                if popup is not None and _is_qmenu(popup, qt_available, qt_widgets):
                    _retranslate_menu(popup)
            except Exception as exc:
                log_suppressed(_logger, "Button.menu() inspection failed during retranslation", exc)

        # Retranslate tooltip if it matches a catalog phrase
        cur_tip = _safe_str_call(w, "toolTip")
        if cur_tip is not None:
            orig_tip = _get_orig_cache(w, "_mw_i18n_orig_tooltip")
            if orig_tip is None:
                orig_tip = cur_tip
                _set_orig_cache(w, "_mw_i18n_orig_tooltip", orig_tip)
            if orig_tip:
                new_tip = translate_ui_text(str(orig_tip), locale=resolved)
                if new_tip != cur_tip:
                    set_tip_fn = getattr(w, "setToolTip", None)
                    if callable(set_tip_fn):
                        try:
                            set_tip_fn(new_tip)
                            updated = True
                        except Exception as exc:
                            log_suppressed(_logger, "Widget.setToolTip() failed", exc)

        if updated:
            counts["widgets"] += 1

    def _retranslate_lineedit_placeholder(le: Any) -> None:
        lid = id(le)
        if lid in seen_widgets:
            return
        seen_widgets.add(lid)

        cur_ph = _safe_str_call(le, "placeholderText")
        if cur_ph is None and hasattr(le, "_placeholder"):
            cur_ph = str(getattr(le, "_placeholder") or "")
        if cur_ph is None:
            return

        orig_ph = _get_orig_cache(le, "_mw_i18n_orig_placeholder")
        if orig_ph is None:
            orig_ph = cur_ph
            _set_orig_cache(le, "_mw_i18n_orig_placeholder", orig_ph)
        if not orig_ph:
            return

        new_ph = translate_ui_text(str(orig_ph), locale=resolved)
        if new_ph != cur_ph:
            set_ph_fn = getattr(le, "setPlaceholderText", None)
            if callable(set_ph_fn):
                try:
                    set_ph_fn(new_ph)
                    counts["widgets"] += 1
                except Exception as exc:
                    log_suppressed(_logger, "QLineEdit.setPlaceholderText() failed", exc)
            elif hasattr(le, "_placeholder"):
                le._placeholder = new_ph
                counts["widgets"] += 1

    # 1. Traverse menuBar() top-level menus, nested submenus & actions
    menu_bar = None
    mb_fn = getattr(root, "menuBar", None)
    if callable(mb_fn):
        try:
            menu_bar = mb_fn()
        except Exception as exc:
            log_suppressed(_logger, "root.menuBar() failed during retranslation", exc)
    if menu_bar is None:
        menu_bar = getattr(root, "_menu_bar", None)

    if menu_bar is not None and not _is_stub_catchall(menu_bar):
        raw_menus = getattr(menu_bar, "_menus", None)
        if isinstance(raw_menus, (list, tuple)):
            for m in raw_menus:
                _retranslate_menu(m)
        if qt_available and qt_widgets is not None and callable(getattr(menu_bar, "children", None)):
            qmenu_cls = getattr(qt_widgets, "QMenu", None)
            if qmenu_cls is not None:
                try:
                    mb_menu_act_ids: Set[int] = set()
                    for child in menu_bar.children():
                        if isinstance(child, qmenu_cls):
                            ma_fn = getattr(child, "menuAction", None)
                            if callable(ma_fn):
                                ma = ma_fn()
                                if ma is not None:
                                    mb_menu_act_ids.add(id(ma))
                            _retranslate_menu(child)
                    mb_actions_fn = getattr(menu_bar, "actions", None)
                    if callable(mb_actions_fn):
                        for act in mb_actions_fn():
                            if id(act) not in mb_menu_act_ids:
                                _retranslate_action(act)
                except Exception as exc:
                    log_suppressed(_logger, "menuBar().children() failed during retranslation", exc)
        else:
            mb_actions_fn = getattr(menu_bar, "actions", None)
            if callable(mb_actions_fn):
                try:
                    for act in mb_actions_fn():
                        sub_fn = getattr(act, "menu", None)
                        sub = sub_fn() if callable(sub_fn) else None
                        if sub is not None and _is_qmenu(sub, qt_available, qt_widgets):
                            _retranslate_menu(sub)
                        else:
                            _retranslate_action(act)
                except Exception as exc:
                    log_suppressed(_logger, "menuBar().actions() failed during retranslation", exc)

    # 2. BFS traversal of the full widget hierarchy (real Qt + headless stubs)
    queue: List[Any] = []
    explicit_dock_ids: Set[int] = set()

    def _enqueue(candidate: Any, *, is_dock: bool = False) -> None:
        if candidate is None or _is_stub_catchall(candidate):
            return
        cid = id(candidate)
        if is_dock:
            explicit_dock_ids.add(cid)
        if cid not in seen_nodes and _is_walkable_node(candidate, qt_available, qt_widgets, qt_gui):
            seen_nodes.add(cid)
            queue.append(candidate)

    _enqueue(root)

    # Explicitly seed docks, toolbars, and statusBar on root
    for d in getattr(root, "_docks", []) or []:
        _enqueue(d, is_dock=True)
    for tb in getattr(root, "_toolbars", []) or []:
        _enqueue(tb)
    sb_fn = getattr(root, "statusBar", None)
    if callable(sb_fn):
        try:
            _enqueue(sb_fn())
        except Exception as exc:
            log_suppressed(_logger, "root.statusBar() failed during retranslation", exc)

    while queue:
        current = queue.pop(0)
        cid = id(current)

        # Process node by widget/object role
        if _is_qmenu(current, qt_available, qt_widgets):
            _retranslate_menu(current)
        elif _is_qaction(current, qt_available, qt_widgets, qt_gui):
            _retranslate_action(current)
        else:
            if _is_qtabwidget(current, qt_available, qt_widgets):
                _retranslate_tab_widget(current)
                # Enqueue each tab page widget
                c_fn = getattr(current, "count", None)
                w_fn = getattr(current, "widget", None)
                if callable(c_fn) and callable(w_fn):
                    try:
                        for i in range(int(c_fn())):
                            _enqueue(w_fn(i))
                    except Exception as exc:
                        log_suppressed(_logger, "QTabWidget page traversal failed", exc)

            if _is_qdockwidget(current, qt_available, qt_widgets, from_docks=(cid in explicit_dock_ids)):
                _retranslate_dock(current)
                dw_fn = getattr(current, "widget", None)
                if callable(dw_fn):
                    try:
                        _enqueue(dw_fn())
                    except Exception as exc:
                        log_suppressed(_logger, "QDockWidget.widget() inspection failed", exc)

            if _is_qgroupbox(current, qt_available, qt_widgets):
                _retranslate_groupbox(current)
            elif _is_text_widget(current, qt_available, qt_widgets):
                _retranslate_text_widget(current)
            elif _is_qlineedit(current, qt_available, qt_widgets):
                _retranslate_lineedit_placeholder(current)

            # Inspect toolbar/widget actions if present
            if _has_real_method(current, "actions"):
                try:
                    for act in current.actions():
                        _retranslate_action(act)
                except Exception as exc:
                    log_suppressed(_logger, "Widget.actions() inspection failed", exc)
            raw_acts = getattr(current, "_actions", None)
            if isinstance(raw_acts, (list, tuple)):
                for act in raw_acts:
                    _retranslate_action(act)

            # Record child panels exposing `retranslate_ui()` to invoke after generic caching pass
            if current is not root and cid not in seen_panels and _has_real_method(current, "retranslate_ui"):
                seen_panels.add(cid)
                panels_to_retranslate.append(current)

        # Expand children via real Qt `findChildren` when available
        if qt_available and qt_widgets is not None and hasattr(current, "findChildren"):
            for target_cls, dock_flag in (
                (getattr(qt_widgets, "QDockWidget", None), True),
                (getattr(qt_widgets, "QTabWidget", None), False),
                (getattr(qt_widgets, "QMenu", None), False),
                (getattr(qt_widgets, "QToolBar", None), False),
                (getattr(qt_widgets, "QWidget", None), False),
                (getattr(qt_gui, "QAction", None) or getattr(qt_widgets, "QAction", None), False),
            ):
                if target_cls is None:
                    continue
                try:
                    for child in current.findChildren(target_cls):
                        _enqueue(child, is_dock=dock_flag)
                except Exception as exc:
                    log_suppressed(_logger, f"findChildren({target_cls.__name__}) failed", exc)

        # Direct Qt / custom `children()` method
        if _has_real_method(current, "children"):
            try:
                for child in current.children():
                    _enqueue(child)
            except Exception as exc:
                log_suppressed(_logger, "children() failed during retranslation walk", exc)

        # Headless container attributes
        for attr in _WIDGET_CONTAINER_ATTRS:
            val = getattr(current, attr, None)
            if val is None:
                continue
            dock_flag = attr == "_docks"
            if isinstance(val, (list, tuple, set)):
                for item in val:
                    if isinstance(item, tuple) and item:
                        _enqueue(item[0], is_dock=dock_flag)
                    else:
                        _enqueue(item, is_dock=dock_flag)
            else:
                _enqueue(val, is_dock=dock_flag)

        # Instance attributes (covers headless containers holding child widgets/menus/docks as fields)
        inst_dict = getattr(current, "__dict__", None)
        if isinstance(inst_dict, dict):
            for key, val in inst_dict.items():
                if key in ("parent", "_parent", "window", "_host_window", "_service", "project"):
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

    # 3. Invoke `child.retranslate_ui()` on panels exposing it, bound to `resolved`
    if panels_to_retranslate:
        with _DEFAULT_MANAGER._lock:
            prev_locale = _DEFAULT_MANAGER._locale
            _DEFAULT_MANAGER._locale = resolved
        try:
            for panel in panels_to_retranslate:
                try:
                    panel.retranslate_ui()
                except Exception as exc:
                    log_suppressed(
                        _logger,
                        f"{type(panel).__name__}.retranslate_ui() failed for locale '{resolved}'",
                        exc,
                    )
        finally:
            with _DEFAULT_MANAGER._lock:
                _DEFAULT_MANAGER._locale = prev_locale

    # 4. Apply LTR/RTL layout direction on root (and any explicit child panels)
    apply_qt_layout_direction(root, resolved)

    total_updated = (
        counts["menus"]
        + counts["actions"]
        + counts["tabs"]
        + counts["docks"]
        + counts["widgets"]
    )
    return {
        "locale": resolved,
        "menus": counts["menus"],
        "actions": counts["actions"],
        "tabs": counts["tabs"],
        "docks": counts["docks"],
        "widgets": counts["widgets"],
        "total_updated": total_updated,
    }


__all__ = [
    "BUILTIN_CATALOGS",
    "DEFAULT_RTL_LOCALES",
    "LOCALE_DISPLAY_NAMES",
    "MAX_LOCALE_JSON_BYTES",
    "MAX_LOCALE_PREF_BYTES",
    "I18nManager",
    "normalize_locale_code",
    "get_i18n_manager",
    "t",
    "set_locale",
    "get_locale",
    "is_rtl",
    "load_locale_json",
    "translate_ui_text",
    "get_default_locale_config_path",
    "save_locale_preference",
    "load_locale_preference",
    "apply_qt_layout_direction",
    "retranslate_widget_tree",
]
