"""
Wave M2 Verification Suite — Overleaf / VS Code-Style Project File Explorer
============================================================================
Tests:
  (a) Nested multi-level directory tree scanning (frontmatter/, chapters/,
      figures/, tables/, references/), directories-first alphabetical order,
      folder child counts, clean file-type badges, and skipping noise dirs
      (.git, __pycache__, .venv, venv, node_modules, .pytest_cache, etc.).
  (b) Strict path traversal & symlink-escape rejection (../escape.txt,
      absolute paths, NUL bytes, symlink outside root) in create_file,
      create_dir, resolve_safe_path, and recursive directory scanning.
  (c) Live recursive search filtering hides non-matching leaves and empty
      directories while auto-expanding matching directory branches, and
      restores full visibility when cleared.
  (d) Programmatic create_file("chapters/new_sec.tex") and
      create_dir("appendices/app_d") create real files/directories on disk
      and refresh the tree immediately without blocking modal dialogs.
  (e) route_for_extension covers all 9 studio routes (35 extensions) and
      double-clicking / activating a file emits file_activated(str) once.
  (f) ProjectFileExplorerDock mounts cleanly on MultiWriterApp (left dock
      area) with Light/Dark/Sepia 3-theme propagation, 6-locale i18n + RTL,
      View menu toggle action (Ctrl+Shift+E), automatic project-root sync,
      and crash-free studio routing even when optional editors are absent.
  (g) AST & architecture guard: 0 silent `except ...: pass`, 0 `PyQt6`,
      0 external network imports, 0 `eval`/`exec`, and `main_window.py`
      strictly < 4,500 LOC.
"""

from __future__ import annotations

import ast
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import List

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from multi_writer.core.security import SecurityError
from multi_writer.ui.project_file_explorer import (
    EXPLORER_I18N,
    EXTENSION_ROUTES,
    NOISE_DIRS,
    ROLE_ABS_PATH,
    ROLE_BADGE,
    ROLE_IS_DIR,
    ROLE_REL_PATH,
    ROLE_ROUTE,
    STUDIO_ROUTES,
    PathTraversalError,
    ProjectFileExplorerDock,
    ProjectFileExplorerWidget,
    badge_for_extension,
    resolve_safe_path,
    route_for_extension,
    scan_project_tree,
)
from tests.qt_test_helpers import cleanup_mainwindow, cleanup_widget, ensure_qapplication

REPO_ROOT = Path(__file__).resolve().parents[1]


def _seed_academic_project(root: Path) -> None:
    """Create a realistic multi-level Overleaf/thesis directory hierarchy with noise dirs."""
    files = {
        "main.tex": "\\documentclass{report}\n\\begin{document}\n\\input{chapters/ch1_intro.tex}\n\\end{document}\n",
        "README.md": "# Thesis Project\n",
        "frontmatter/abstract.tex": "\\chapter*{Abstract}\nSummary.\n",
        "frontmatter/acknowledgements.md": "## Acknowledgements\n",
        "chapters/ch1_intro.tex": "\\chapter{Introduction}\nHello.\n",
        "chapters/ch2_methods.md": "# Methods\nMarkdown chapter.\n",
        "chapters/nested/sub_sec.tex": "\\section{Deep Section}\n",
        "figures/fig1_arch.mmd": "flowchart LR\n  A-->B\n",
        "figures/fig2_plot.svg": "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='10'></svg>",
        "figures/banner.png": "",
        "tables/table1_metrics.csv": "metric,value\nF1,0.95\n",
        "tables/queries.sql": "SELECT 1 AS ok;\n",
        "references/library.bib": "@article{wolberg2026,title={CNV Ensemble},author={Wolberg},year={2026}}\n",
        "notebooks/analysis.ipynb": '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}\n',
        "scripts/helper.py": "def run():\n    return 42\n",
        "docs/draft.docx": "synthetic placeholder\n",
    }
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    # Add an empty directory to test search hiding empty dirs
    (root / "empty_notes").mkdir(parents=True, exist_ok=True)

    # Add noise directories that MUST be skipped completely
    for noise_name in (".git", "__pycache__", ".venv", "node_modules", ".pytest_cache", "build", "dist"):
        nd = root / noise_name
        nd.mkdir(parents=True, exist_ok=True)
        (nd / "ignored_secret.txt").write_text("should never appear", encoding="utf-8")


class TestWaveM2ProjectExplorer(unittest.TestCase):
    """Comprehensive headless Qt & security test suite for ProjectFileExplorerWidget/Dock."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.qapp = ensure_qapplication()

    # ------------------------------------------------------------------
    # (a) Nested Multi-Level Scanning, Ordering, Counts, Badges & Noise Skip
    # ------------------------------------------------------------------

    def test_a_nested_directory_tree_scanning_badges_counts_and_noise_skip(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_m2_scan_") as tmp:
            root = Path(tmp)
            _seed_academic_project(root)

            explorer = ProjectFileExplorerWidget(project_root=root)
            try:
                all_paths = explorer.all_relative_paths()

                # Constituent directories & nested files are present
                for expected in (
                    "frontmatter",
                    "frontmatter/abstract.tex",
                    "chapters",
                    "chapters/ch1_intro.tex",
                    "chapters/nested",
                    "chapters/nested/sub_sec.tex",
                    "figures",
                    "figures/fig1_arch.mmd",
                    "figures/fig2_plot.svg",
                    "tables",
                    "tables/table1_metrics.csv",
                    "tables/queries.sql",
                    "references",
                    "references/library.bib",
                    "notebooks/analysis.ipynb",
                    "scripts/helper.py",
                    "docs/draft.docx",
                    "main.tex",
                    "README.md",
                ):
                    self.assertIn(expected, all_paths, f"Missing scanned entry: {expected}")

                # Noise directories and their contents are strictly excluded
                for forbidden in (
                    ".git",
                    "__pycache__",
                    ".venv",
                    "node_modules",
                    ".pytest_cache",
                    "build",
                    "dist",
                ):
                    self.assertNotIn(forbidden, all_paths)
                    self.assertFalse(
                        any(p.startswith(f"{forbidden}/") for p in all_paths),
                        f"Noise child leaked under {forbidden}/",
                    )

                # Top-level ordering: directories first (alphabetical), then files (alphabetical)
                top_items = [
                    explorer.tree.topLevelItem(i)
                    for i in range(explorer.tree.topLevelItemCount())
                ]
                top_dirs = [
                    it.data(0, ROLE_REL_PATH)
                    for it in top_items
                    if it is not None and bool(it.data(0, ROLE_IS_DIR))
                ]
                top_files = [
                    it.data(0, ROLE_REL_PATH)
                    for it in top_items
                    if it is not None and not bool(it.data(0, ROLE_IS_DIR))
                ]
                self.assertEqual(top_dirs, sorted(top_dirs, key=lambda s: (s.lower(), s)))
                self.assertEqual(top_files, sorted(top_files, key=lambda s: (s.lower(), s)))
                # Every directory precedes every file at top level
                saw_file = False
                for it in top_items:
                    is_dir = bool(it.data(0, ROLE_IS_DIR))
                    if not is_dir:
                        saw_file = True
                    else:
                        self.assertFalse(saw_file, "Directory appeared after a file at top level")

                # Folder child counts shown in folder labels
                chapters_item = explorer.find_item_by_rel_path("chapters")
                self.assertIsNotNone(chapters_item)
                self.assertIn("(3)", chapters_item.text(0))  # nested/, ch1_intro.tex, ch2_methods.md

                frontmatter_item = explorer.find_item_by_rel_path("frontmatter")
                self.assertIsNotNone(frontmatter_item)
                self.assertIn("(2)", frontmatter_item.text(0))

                # Clean file-type badges on constituent files
                expected_badges = {
                    "main.tex": "TEX",
                    "README.md": "MD",
                    "docs/draft.docx": "DOCX",
                    "tables/table1_metrics.csv": "CSV",
                    "tables/queries.sql": "SQL",
                    "references/library.bib": "BIB",
                    "figures/fig2_plot.svg": "SVG",
                    "scripts/helper.py": "PY",
                    "notebooks/analysis.ipynb": "IPYNB",
                    "figures/fig1_arch.mmd": "MMD",
                }
                for rel, want_badge in expected_badges.items():
                    item = explorer.find_item_by_rel_path(rel)
                    self.assertIsNotNone(item, f"Tree item missing for {rel}")
                    self.assertEqual(item.text(1), want_badge)
                    self.assertEqual(item.data(0, ROLE_BADGE), want_badge)
            finally:
                cleanup_widget(explorer)

    # ------------------------------------------------------------------
    # (b) Path Traversal & Symlink Escape Rejection
    # ------------------------------------------------------------------

    def test_b_path_traversal_and_symlink_escape_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_m2_sec_") as outer_tmp:
            outer = Path(outer_tmp)
            root = outer / "project"
            root.mkdir()
            outside_secret = outer / "outside_secret.txt"
            outside_secret.write_text("TOP SECRET", encoding="utf-8")
            outside_dir = outer / "outside_dir"
            outside_dir.mkdir()
            (outside_dir / "leak.tex").write_text("leaked", encoding="utf-8")

            explorer = ProjectFileExplorerWidget(project_root=root)
            try:
                # Direct ../ traversal blocked in create_file and create_dir
                for bad_path in (
                    "../escape.txt",
                    "chapters/../../escape.txt",
                    "/etc/passwd",
                    "chapters/foo\x00bar.tex",
                    "C:/windows/system.ini",
                    "",
                    "   ",
                ):
                    with self.assertRaises((PathTraversalError, SecurityError, ValueError)):
                        explorer.create_file(bad_path)
                    with self.assertRaises((PathTraversalError, SecurityError, ValueError)):
                        explorer.create_dir(bad_path)
                    with self.assertRaises((PathTraversalError, SecurityError, ValueError)):
                        resolve_safe_path(root, bad_path)

                self.assertFalse((outer / "escape.txt").exists())

                # Symlink pointing outside project_root MUST be skipped during scan AND blocked on write
                escape_link = root / "sneaky_link"
                escape_file_link = root / "sneaky_file.txt"
                try:
                    os.symlink(str(outside_dir), str(escape_link))
                    os.symlink(str(outside_secret), str(escape_file_link))
                    can_symlink = True
                except OSError:
                    can_symlink = False

                if can_symlink:
                    explorer.refresh()
                    scanned = explorer.all_relative_paths()
                    self.assertNotIn("sneaky_link", scanned)
                    self.assertNotIn("sneaky_link/leak.tex", scanned)
                    self.assertNotIn("sneaky_file.txt", scanned)

                    with self.assertRaises((PathTraversalError, SecurityError, ValueError)):
                        explorer.create_file("sneaky_link/pwned.tex", "bad")
                    with self.assertRaises((PathTraversalError, SecurityError, ValueError)):
                        explorer.create_dir("sneaky_link/pwned_dir")
                    self.assertFalse((outside_dir / "pwned.tex").exists())

                    # Internal symlink cycle must not hang or recurse infinitely
                    cycle_link = root / "self_cycle"
                    os.symlink(str(root), str(cycle_link))
                    tree_data = scan_project_tree(root)
                    self.assertIsInstance(tree_data["total_files"], int)
            finally:
                cleanup_widget(explorer)

    # ------------------------------------------------------------------
    # (c) Live Recursive Search Filtering & Branch Auto-Expansion
    # ------------------------------------------------------------------

    def test_c_live_search_filtering_hides_non_matching_and_expands_matches(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_m2_search_") as tmp:
            root = Path(tmp)
            _seed_academic_project(root)

            explorer = ProjectFileExplorerWidget(project_root=root)
            try:
                # Collapse everything first to prove search auto-expands matching branches
                explorer.tree.collapseAll()
                chapters_item = explorer.find_item_by_rel_path("chapters")
                nested_item = explorer.find_item_by_rel_path("chapters/nested")
                self.assertFalse(chapters_item.isExpanded())
                self.assertFalse(nested_item.isExpanded())

                # Filter via live QLineEdit search_input for deep nested file
                explorer.search_input.setText("sub_sec")
                visible = explorer.visible_relative_paths()

                self.assertIn("chapters", visible)
                self.assertIn("chapters/nested", visible)
                self.assertIn("chapters/nested/sub_sec.tex", visible)
                # Non-matching leaves and empty/non-matching folders are hidden
                self.assertNotIn("chapters/ch1_intro.tex", visible)
                self.assertNotIn("figures", visible)
                self.assertNotIn("tables", visible)
                self.assertNotIn("empty_notes", visible)
                self.assertNotIn("README.md", visible)

                # Matching ancestor branches auto-expanded
                self.assertTrue(chapters_item.isExpanded())
                self.assertTrue(nested_item.isExpanded())

                # Verify hidden flags directly on QTreeWidgetItem
                self.assertTrue(explorer.find_item_by_rel_path("empty_notes").isHidden())
                self.assertTrue(explorer.find_item_by_rel_path("README.md").isHidden())
                self.assertFalse(explorer.find_item_by_rel_path("chapters/nested/sub_sec.tex").isHidden())

                # Clearing search restores full tree visibility
                explorer.search_input.setText("")
                restored = explorer.visible_relative_paths()
                self.assertIn("README.md", restored)
                self.assertIn("figures/fig2_plot.svg", restored)
                self.assertIn("empty_notes", restored)
            finally:
                cleanup_widget(explorer)

    # ------------------------------------------------------------------
    # (d) Real Disk Creation: create_file & create_dir + Tree Refresh
    # ------------------------------------------------------------------

    def test_d_create_file_and_create_dir_persist_on_disk_and_refresh_tree(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_m2_create_") as tmp:
            root = Path(tmp)
            explorer = ProjectFileExplorerWidget(project_root=root)
            created_files: List[str] = []
            created_dirs: List[str] = []
            explorer.file_created.connect(created_files.append)
            explorer.folder_created.connect(created_dirs.append)
            try:
                new_file = explorer.create_file(
                    "chapters/new_sec.tex",
                    "\\section{Discussion}\nVerified.\n",
                )
                self.assertTrue(new_file.is_file())
                self.assertEqual(new_file.read_text(encoding="utf-8"), "\\section{Discussion}\nVerified.\n")
                self.assertEqual(new_file.resolve(), (root / "chapters" / "new_sec.tex").resolve())
                self.assertIn("chapters", explorer.all_relative_paths())
                self.assertIn("chapters/new_sec.tex", explorer.all_relative_paths())
                self.assertEqual(len(created_files), 1)

                # Refusing accidental silent overwrite when overwrite=False
                with self.assertRaises(FileExistsError):
                    explorer.create_file("chapters/new_sec.tex", "overwrite attempt")

                new_dir = explorer.create_dir("appendices/app_d")
                self.assertTrue(new_dir.is_dir())
                self.assertEqual(new_dir.resolve(), (root / "appendices" / "app_d").resolve())
                self.assertIn("appendices", explorer.all_relative_paths())
                self.assertIn("appendices/app_d", explorer.all_relative_paths())
                self.assertEqual(len(created_dirs), 1)
            finally:
                cleanup_widget(explorer)

    # ------------------------------------------------------------------
    # (e) All 9 Studio Routes + Activation Signal Emission
    # ------------------------------------------------------------------

    def test_e_route_for_extension_covers_all_9_routes_and_activation_signal(self) -> None:
        expected_matrix = {
            # 1. latex
            "main.tex": "latex",
            "custom.sty": "latex",
            "thesis.cls": "latex",
            "paper.ltx": "latex",
            # 2. markdown
            "README.md": "markdown",
            "notes.markdown": "markdown",
            "plain.txt": "markdown",
            "guide.rst": "markdown",
            # 3. word
            "chapter.docx": "word",
            "draft.odt": "word",
            "scene.rtf": "word",
            # 4. datastudio
            "bench.csv": "datastudio",
            "cohort.tsv": "datastudio",
            "table.xlsx": "datastudio",
            "legacy.xls": "datastudio",
            "features.parquet": "datastudio",
            # 5. sql
            "query.sql": "sql",
            "metrics.sqlite": "sql",
            "cohort.sqlite3": "sql",
            "archive.db": "sql",
            # 6. references
            "refs.bib": "references",
            "export.ris": "references",
            "nature.csl": "references",
            # 7. notebook
            "analysis.ipynb": "notebook",
            # 8. preview
            "workflow.mmd": "preview",
            "figure.svg": "preview",
            "chart.png": "preview",
            "photo.jpg": "preview",
            "scan.JPEG": "preview",
            # 9. code
            "pipeline.py": "code",
            "accel.rs": "code",
            "app.js": "code",
            "types.ts": "code",
            "config.json": "code",
            "pyproject.toml": "code",
            "workflow.yaml": "code",
            "ci.yml": "code",
        }
        seen_routes = set()
        for fname, expected_route in expected_matrix.items():
            actual = route_for_extension(fname)
            self.assertEqual(actual, expected_route, f"Wrong route for {fname}")
            seen_routes.add(actual)

        self.assertEqual(seen_routes, set(STUDIO_ROUTES))
        self.assertEqual(len(STUDIO_ROUTES), 9)
        self.assertEqual(len(EXTENSION_ROUTES), 37)
        self.assertEqual(route_for_extension("unrecognized.xyz"), "unknown")
        self.assertEqual(badge_for_extension("chapters/ch1.tex"), "TEX")
        self.assertEqual(badge_for_extension("Makefile"), "FILE")

        # Double-clicking / activating a file emits file_activated(str) once; folders toggle without emitting
        with tempfile.TemporaryDirectory(prefix="mw_m2_act_") as tmp:
            root = Path(tmp)
            _seed_academic_project(root)
            explorer = ProjectFileExplorerWidget(project_root=root)
            activated: List[str] = []
            explorer.file_activated.connect(activated.append)
            try:
                tex_item = explorer.find_item_by_rel_path("chapters/ch1_intro.tex")
                self.assertIsNotNone(tex_item)
                self.assertEqual(tex_item.data(0, ROLE_ROUTE), "latex")

                # Simulate double-click followed by immediate itemActivated (deduped to 1 emission)
                explorer._on_item_double_clicked(tex_item, 0)
                explorer._on_item_activated(tex_item, 0)
                self.assertEqual(len(activated), 1)
                self.assertEqual(Path(activated[0]).resolve(), (root / "chapters" / "ch1_intro.tex").resolve())

                # Double-clicking a folder toggles expansion and does NOT emit file_activated
                dir_item = explorer.find_item_by_rel_path("chapters")
                was_expanded = dir_item.isExpanded()
                explorer._on_item_double_clicked(dir_item, 0)
                self.assertEqual(dir_item.isExpanded(), not was_expanded)
                self.assertEqual(len(activated), 1)

                # Programmatic activate_path emits file_activated
                explorer.activate_path("tables/table1_metrics.csv")
                self.assertEqual(len(activated), 2)
                self.assertEqual(Path(activated[1]).resolve(), (root / "tables" / "table1_metrics.csv").resolve())
            finally:
                cleanup_widget(explorer)

    # ------------------------------------------------------------------
    # (f) MainWindow Integration: Left Dock, 3 Themes, 6 Locales, Toggle, Routing
    # ------------------------------------------------------------------

    def test_f_dock_mounts_on_mainwindow_with_themes_i18n_toggle_and_routing(self) -> None:
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_m2_app_") as tmp:
            root = Path(tmp)
            _seed_academic_project(root)
            # Also seed a real tiny SQLite DB to test SQL Studio attachment cleanly
            db_path = root / "tables" / "sample.sqlite"
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)")
                conn.execute("INSERT INTO items VALUES (1, 'alpha')")
                conn.commit()
            finally:
                conn.close()

            win = MultiWriterApp(project_path=str(root))
            try:
                # 1. Dock mounted cleanly on MainWindow
                self.assertTrue(hasattr(win, "project_explorer_dock"))
                self.assertIsInstance(win.project_explorer_dock, ProjectFileExplorerDock)
                self.assertIsNotNone(win.project_explorer_dock.project_root())
                self.assertEqual(win.project_explorer_dock.project_root().resolve(), root.resolve())
                self.assertIn("chapters/ch1_intro.tex", win.project_explorer_dock.all_relative_paths())

                # 2. View menu toggle action (Ctrl+Shift+E) wired and functional
                self.assertTrue(hasattr(win, "act_toggle_project_explorer"))
                act = win.act_toggle_project_explorer
                self.assertTrue(act.isCheckable())
                sc = (
                    act.shortcut()
                    if callable(getattr(act, "shortcut", None))
                    else getattr(act, "_shortcut", None)
                )
                self.assertIsNotNone(sc)
                sc_str = sc.toString() if callable(getattr(sc, "toString", None)) else str(sc or "")
                if sc_str and "QKeySequence" not in sc_str:
                    self.assertIn("E", sc_str.upper())

                # Verify action is registered inside the View menu
                view_menu_actions = []
                mb = win.menuBar()
                menus = (
                    list(mb._menus)
                    if hasattr(mb, "_menus")
                    else [a.menu() for a in mb.actions() if hasattr(a, "menu") and a.menu() is not None]
                )
                for m in menus:
                    title = str(m.title() if callable(getattr(m, "title", None)) else "").replace("&", "").strip().lower()
                    if title == "view":
                        view_menu_actions = list(m.actions()) if hasattr(m, "actions") else list(getattr(m, "_actions", []))
                        break
                self.assertIn(act, view_menu_actions)

                self.assertFalse(win.project_explorer_dock.isHidden())
                self.assertFalse(win.toggle_project_explorer(False))
                self.assertTrue(win.project_explorer_dock.isHidden())
                self.assertFalse(act.isChecked())
                self.assertTrue(win.toggle_project_explorer(True))
                self.assertFalse(win.project_explorer_dock.isHidden())
                self.assertTrue(act.isChecked())

                # 3. 3-theme propagation (light, dark, sepia)
                for mode in ("dark", "sepia", "light"):
                    win.apply_theme(dark=(mode == "dark"), mode=mode)
                    self.assertEqual(win.project_explorer_dock._theme_mode, mode)
                    self.assertEqual(win.project_explorer_dock.explorer._theme_mode, mode)
                    self.assertTrue(len(win.project_explorer_dock.explorer.styleSheet()) > 40)

                # 4. 6-locale live i18n + RTL/LTR round-trip
                for loc in ("es", "fr", "de", "ar", "he", "en"):
                    win.switch_ui_language(loc, persist=False)
                    self.assertEqual(win.project_explorer_dock._locale, loc)
                    self.assertEqual(win.project_explorer_dock.windowTitle(), EXPLORER_I18N[loc]["title"])
                    self.assertEqual(
                        win.project_explorer_dock.explorer.btn_new_file.text(),
                        EXPLORER_I18N[loc]["new_file"],
                    )
                    self.assertEqual(
                        win.project_explorer_dock.explorer.search_input.placeholderText(),
                        EXPLORER_I18N[loc]["search_placeholder"],
                    )

                # 5. Activating constituent files routes cleanly to matching studios without crashing
                route_samples = [
                    ("chapters/ch1_intro.tex", "latex"),
                    ("README.md", "markdown"),
                    ("docs/draft.docx", "word"),
                    ("tables/table1_metrics.csv", "datastudio"),
                    ("tables/queries.sql", "sql"),
                    ("tables/sample.sqlite", "sql"),
                    ("references/library.bib", "references"),
                    ("notebooks/analysis.ipynb", "notebook"),
                    ("figures/fig1_arch.mmd", "preview"),
                    ("figures/fig2_plot.svg", "preview"),
                    ("figures/banner.png", "preview"),
                    ("scripts/helper.py", "code"),
                ]
                for rel, want_route in route_samples:
                    abs_target = str((root / rel).resolve())
                    res = win.open_file_from_explorer(abs_target)
                    self.assertTrue(res["ok"], f"Failed opening {rel}")
                    self.assertEqual(res["route"], want_route)

                # Verify LaTeX activation loaded file text into latex_editor_tab cleanly
                win.project_explorer_dock.activate_path("chapters/ch1_intro.tex")
                self.assertEqual(win._last_explorer_route, "latex")
                self.assertIn("\\chapter{Introduction}", win.latex_editor_tab.get_text())

                # 6. Resilience when optional editors are missing (None)
                orig_nb = win.notebook_studio_tab
                win.notebook_studio_tab = None
                try:
                    res_missing = win.open_file_from_explorer(str((root / "notebooks" / "analysis.ipynb").resolve()))
                    self.assertTrue(res_missing["ok"])
                    self.assertEqual(res_missing["route"], "notebook")
                finally:
                    win.notebook_studio_tab = orig_nb

                # 7. External file creation on disk is picked up cleanly by Refresh
                ext_file = root / "chapters" / "ch3_external.md"
                ext_file.write_text("# External Chapter\n", encoding="utf-8")
                win.project_explorer_dock.refresh()
                self.assertIn("chapters/ch3_external.md", win.project_explorer_dock.all_relative_paths())

                # 8. Project root sync when opening a second project directory
                with tempfile.TemporaryDirectory(prefix="mw_m2_proj2_") as tmp2:
                    root2 = Path(tmp2)
                    (root2 / "sections").mkdir()
                    (root2 / "sections" / "sec2.tex").write_text("\\section{Two}\n", encoding="utf-8")
                    self.assertTrue(win.create_new_project(str(root2), title="Second Project", template="novel"))
                    self.assertEqual(win.project_explorer_dock.project_root().resolve(), root2.resolve())
                    self.assertIn("sections/sec2.tex", win.project_explorer_dock.all_relative_paths())
            finally:
                cleanup_mainwindow(win)

    # ------------------------------------------------------------------
    # (g) AST & Architectural Guard
    # ------------------------------------------------------------------

    def test_g_ast_hygiene_zero_silent_except_zero_pyqt6_and_mainwindow_loc(self) -> None:
        owned_files = (
            "multi_writer/ui/project_file_explorer.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveM2_project_explorer.py",
        )
        forbidden_gpl = {"PyQt6"}
        forbidden_net = {"urllib", "http", "requests", "socket", "ftplib", "ssl"}

        for rel in owned_files:
            full_path = REPO_ROOT / rel
            self.assertTrue(full_path.is_file(), f"Missing owned file: {rel}")
            src = full_path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)

            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    self.assertFalse(is_silent, f"Silent except handler in {rel}:{node.lineno}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        root_mod = alias.name.split(".", 1)[0]
                        self.assertNotIn(root_mod, forbidden_gpl, f"Forbidden PyQt6 import in {rel}:{node.lineno}")
                        self.assertNotIn(root_mod, forbidden_net, f"Forbidden network import in {rel}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root_mod = node.module.split(".", 1)[0]
                    self.assertNotIn(root_mod, forbidden_gpl, f"Forbidden PyQt6 import in {rel}:{node.lineno}")
                    self.assertNotIn(root_mod, forbidden_net, f"Forbidden network import in {rel}:{node.lineno}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        {"eval", "exec"},
                        f"Forbidden builtin {node.func.id}() in {rel}:{node.lineno}",
                    )

        # main_window.py MUST stay strictly untouched and < 4,500 LOC
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(mw_lines), 4500)
        self.assertEqual(len(mw_lines), 4250)


if __name__ == "__main__":
    unittest.main()
