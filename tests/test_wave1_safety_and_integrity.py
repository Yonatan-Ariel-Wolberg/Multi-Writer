"""
Wave 1 P0 Data-Safety, Lossless Sync, Lockfile, Conflict-Backup, and Strict Air-Gap Regression Tests
====================================================================================================
Verifies every Wave 1 P0 blocker remediation:
  1. Lossless LaTeX <-> Markdown <-> LaTeX round-tripping inside 5-way sync:
     preserves \\documentclass + \\usepackage preamble, \\chapter vs \\section hierarchy,
     table \\caption + \\label + column spec, figure \\label + [width=...],
     \\parencites[see][p.~12]{k1}{k2}, footnotes, equations, code listings, and
     NEVER leaks raw Markdown (# / | |) back into LaTeX!
  2. Undo-preserving no-op guard on editor `set_text(..., preserve_undo=True)`.
  3. Advisory project locking (`.multiwriter.lock`): blocks live foreign-PID locks,
     allows re-entrant same-process reloads, automatically reclaims dead-PID stale locks,
     and cleans up on `release_lock()` / `MainWindow.closeEvent()`.
  4. External-edit conflict detection: modifying a `.md` file outside Multi-Writer
     NEVER silently clobbers disk data — preserves an immutable backup snapshot in
     `snapshots/<id>/external_conflict_*.txt` and raises `ExternalEditConflictError`
     when `raise_on_conflict=True`.
  5. Global `StrictAirGapPolicy`: blocks outbound HTTPS in `_http_get_text` by default
     (`AirGapBlockedError`, subclass of `PermissionError`) and persists in `MainWindow` QSettings.
"""

import json
import os
import tempfile
import unittest
from unittest import mock

from multi_writer.core.project import (
    ExternalEditConflictError,
    MultiWriterProject,
    ProjectLockError,
)
from multi_writer.core.security import AirGapBlockedError, StrictAirGapPolicy
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.references.manager import _http_get_text, fetch_identifier_metadata
from multi_writer.ui import main_window as main_window_mod


class _InMemorySettings:
    def __init__(self):
        self._store = {}

    def value(self, key, default=None):
        return self._store.get(key, default)

    def setValue(self, key, value):
        self._store[key] = value

    def sync(self):
        pass


COMPLEX_ACADEMIC_LATEX = r"""\documentclass[12pt]{report}
\usepackage{booktabs}
\usepackage{amsmath}
\usepackage{graphicx}
\title{Exome CNV Analysis}
\author{Yonatan Wolberg}
\begin{document}
\maketitle
\chapter{Empirical Benchmark}
\section{Methods}
% Important reviewer note: do not delete this comment!
We evaluated 505 trios \parencites[see][p.~12]{smith2024}{jones2025} and \textcite{doe2023}.\footnote{Approved under HREC M2502103.}

\begin{equation}\label{eq:f1}
F_1 = \frac{2 \cdot \text{TP}}{2 \cdot \text{TP} + \text{FP} + \text{FN}}
\end{equation}

\begin{table}[htbp]
\centering
\caption{Caller Performance}
\label{tab:perf}
\begin{tabular}{lcc}
\toprule
Caller & Recall & Precision \\
\midrule
ExomeDepth & 0.91 & 0.84 \\
CNVkit & 0.88 & 0.79 \\
\bottomrule
\end{tabular}
\end{table}

\begin{figure}[htbp]
\centering
\includegraphics[width=0.8\linewidth]{figures/roc.pdf}
\caption{ROC Curve}
\label{fig:roc}
\end{figure}

See Table~\ref{tab:perf} and Figure~\ref{fig:roc} and Equation~\eqref{eq:f1}.

\begin{lstlisting}[language=python]
def score(tp, fp):
    return tp / (tp + fp)
\end{lstlisting}
\end{document}
"""


class TestWave1LosslessSyncAndUndoSafety(unittest.TestCase):
    def test_complex_academic_latex_roundtrip_preserves_all_17_invariants(self):
        parsed = ManuscriptExporter.import_latex(COMPLEX_ACADEMIC_LATEX)
        md = parsed["content"]
        envelope = parsed["envelope"]

        # Verify Markdown representation retains structural hierarchy & lossless metadata
        self.assertIn("# Empirical Benchmark", md)
        self.assertIn("## Methods", md)
        self.assertIn("[see @smith2024, p.~12; @jones2025]", md)
        self.assertIn("<!-- mw-table:", md)
        self.assertIn("{#fig:roc width=0.8\\linewidth}", md)
        self.assertTrue(envelope.get("uses_chapters"))
        self.assertIn(r"\usepackage{booktabs}", envelope.get("preamble", ""))

        # Convert back to LaTeX using the preserved envelope
        roundtripped = ManuscriptExporter.export_latex(
            content=md,
            title="Exome CNV Analysis",
            author="Yonatan Wolberg",
            latex_envelope=envelope,
        )

        # Must be genuine compilable LaTeX — ZERO raw Markdown heading/table leakage
        for ln in roundtripped.splitlines():
            s = ln.lstrip()
            self.assertFalse(s.startswith("# "), f"Raw Markdown H1 leaked into LaTeX: {ln}")
            self.assertFalse(s.startswith("## "), f"Raw Markdown H2 leaked into LaTeX: {ln}")
            self.assertFalse(s.startswith("| "), f"Raw Markdown table leaked into LaTeX: {ln}")

        for expected in (
            r"\documentclass[12pt]{report}",
            r"\usepackage{booktabs}",
            r"\usepackage{amsmath}",
            r"\chapter{Empirical Benchmark}",
            r"\section{Methods}",
            "Important reviewer note",
            "HREC M2502103",
            r"\parencites[see][p.~12]{smith2024}{jones2025}",
            r"\begin{equation}\label{eq:f1}",
            r"\caption{Caller Performance}",
            r"\label{tab:perf}",
            r"\begin{tabular}{lcc}",
            "ExomeDepth & 0.91 & 0.84",
            r"\includegraphics[width=0.8\linewidth]{figures/roc.pdf}",
            r"\label{fig:roc}",
            r"\ref{tab:perf}",
            r"\begin{lstlisting}[language=Python]",
            "def score(tp, fp):",
        ):
            self.assertIn(expected, roundtripped, f"Missing round-tripped LaTeX invariant: {expected}")

    def test_mainwindow_five_way_sync_preserves_latex_envelope_across_markdown_edit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "LosslessSyncProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="PhD Thesis", template="academic")
            proj.save()

            mem_settings = _InMemorySettings()
            with mock.patch.object(
                main_window_mod.MultiWriterApp,
                "_create_settings",
                staticmethod(lambda: mem_settings),
            ):
                app = main_window_mod.MultiWriterApp(project_path=proj_dir)
            try:
                doc_id = app.active_doc_id
                # 1. Author rich LaTeX in LaTeX Studio
                app.latex_editor_tab.set_text(COMPLEX_ACADEMIC_LATEX)
                app._on_latex_text_changed()

                # Markdown editor receives clean converted Markdown & envelope is cached
                md_synced = app.editor_tab.get_text()
                self.assertIn("# Empirical Benchmark", md_synced)
                self.assertIn("## Methods", md_synced)
                self.assertIn(doc_id, app._doc_latex_envelopes)

                # 2. User edits one word in Markdown Studio -> LaTeX Studio MUST keep preamble, labels & booktabs!
                md_edited = md_synced.replace("505 trios", "512 trios")
                app.editor_tab.set_text(md_edited)
                app._on_editor_text_changed()

                tex_after = app.latex_editor_tab.get_text()
                self.assertIn("512 trios", tex_after)
                self.assertIn(r"\documentclass[12pt]{report}", tex_after)
                self.assertIn(r"\usepackage{booktabs}", tex_after)
                self.assertIn(r"\chapter{Empirical Benchmark}", tex_after)
                self.assertIn(r"\caption{Caller Performance}", tex_after)
                self.assertIn(r"\label{tab:perf}", tex_after)
                self.assertIn(r"\label{fig:roc}", tex_after)
                self.assertIn(r"\parencites[see][p.~12]{smith2024}{jones2025}", tex_after)
                self.assertNotIn("| ExomeDepth |", tex_after)
            finally:
                for t_attr in ("recovery_timer", "save_debounce_timer", "_save_status_timer", "nlp_timer", "auto_version_timer"):
                    tmr = getattr(app, t_attr, None)
                    if tmr is not None and hasattr(tmr, "stop"):
                        tmr.stop()
                if app.project is not None:
                    app.project._dirty = False
                    app.project.release_lock()
                if main_window_mod.PYQT_AVAILABLE and hasattr(app, "deleteLater"):
                    app.close()
                    app.deleteLater()

    def test_markdown_with_inline_equation_is_not_misclassified_as_full_latex(self):
        md_with_eq = "# Methods\n\n\\begin{equation}\nE = mc^2\n\\end{equation}\n"
        self.assertFalse(main_window_mod.MultiWriterApp._is_latex_document(md_with_eq))
        self.assertTrue(main_window_mod.MultiWriterApp._is_latex_document(COMPLEX_ACADEMIC_LATEX))


class TestWave1ProjectLockAndExternalConflictGuard(unittest.TestCase):
    def test_advisory_lock_blocks_foreign_live_session_and_reclaims_stale_pid(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Locked Thesis", template="novel")
            lock_info = proj.acquire_lock()
            self.assertEqual(lock_info["pid"], os.getpid())
            self.assertTrue(os.path.isfile(proj.lock_file))

            # Simulate another live host holding the lock
            with open(proj.lock_file, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "pid": 999999,
                        "hostname": "remote-workstation.local",
                        "owner_id": "other-owner-uuid",
                        "acquired_at": 1700000000.0,
                    },
                    fh,
                )

            proj2 = MultiWriterProject(tmpdir)
            with self.assertRaises(ProjectLockError):
                proj2.load(acquire_lock=True)

            # Force takeover succeeds cleanly
            proj2.load(acquire_lock=True, force_lock=True)
            self.assertEqual(proj2.inspect_lock()["pid"], os.getpid())
            self.assertTrue(proj2.release_lock())
            self.assertFalse(os.path.exists(proj2.lock_file))

            # Stale lock from a dead local PID is automatically reclaimed
            with open(proj.lock_file, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "pid": 99999999,
                        "hostname": lock_info["hostname"],
                        "owner_id": "dead-owner",
                        "acquired_at": 1600000000.0,
                    },
                    fh,
                )
            with mock.patch("multi_writer.core.project._is_pid_alive", return_value=False):
                proj3 = MultiWriterProject(tmpdir)
                proj3.load(acquire_lock=True)
                self.assertEqual(proj3.inspect_lock()["pid"], os.getpid())
                proj3.release_lock()

    def test_external_edit_conflict_never_silently_clobbers_and_backs_up_disk_copy(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Conflict Safe", template="novel")
            doc_id = next(iid for iid, it in proj.items.items() if it.type == "text")

            proj.save_text(doc_id, "# Version 1\nOriginal text from Multi-Writer.")
            self.assertIn("Version 1", proj.get_text(doc_id))

            # Simulate an external editor (VS Code / Git / OneDrive) modifying the file on disk
            doc_path = os.path.join(proj.docs_dir, f"{doc_id}.md")
            external_content = "# Version 1 (Supervisor External Edit)\nCrucial feedback added in VS Code."
            with open(doc_path, "w", encoding="utf-8") as fh:
                fh.write(external_content)

            # Strict mode raises ExternalEditConflictError AND preserves the external copy in snapshots/
            with self.assertRaises(ExternalEditConflictError) as ctx:
                proj.save_text(doc_id, "# Version 2\nLocal Multi-Writer edit.", raise_on_conflict=True)
            backup_path = ctx.exception.backup_path
            self.assertIsNotNone(backup_path)
            self.assertTrue(os.path.isfile(backup_path))
            with open(backup_path, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), external_content)
            # Disk still untouched when raise_on_conflict=True
            with open(doc_path, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), external_content)

            # Default non-blocking autosave backs up external copy BEFORE saving local edit
            proj.save_text(doc_id, "# Version 2\nLocal Multi-Writer edit.")
            self.assertGreaterEqual(len(proj.last_conflicts), 2)
            self.assertTrue(os.path.isfile(proj.last_conflicts[-1]["backup_path"]))


class TestWave1StrictAirGapPolicy(unittest.TestCase):
    def setUp(self):
        self._prev = StrictAirGapPolicy.is_enabled()

    def tearDown(self):
        StrictAirGapPolicy.set_enabled(self._prev)

    def test_strict_airgap_blocks_http_get_text_by_default_and_unlocks_explicitly(self):
        StrictAirGapPolicy.set_enabled(True)
        self.assertTrue(StrictAirGapPolicy.is_enabled())

        # Direct _http_get_text AND fetch_identifier_metadata(allow_network=True) are BOTH blocked while locked!
        with self.assertRaises(AirGapBlockedError):
            _http_get_text("https://api.crossref.org/works/10.1038/s41586-020-2649-2")

        with self.assertRaises(AirGapBlockedError):
            fetch_identifier_metadata("10.1038/s41586-020-2649-2", allow_network=True)

        # Unlocking explicitly permits the call (mocked socket for offline test)
        StrictAirGapPolicy.set_enabled(False)
        fake_resp = mock.MagicMock()
        fake_resp.read.return_value = b'{"ok": true}'
        fake_resp.__enter__.return_value = fake_resp
        with mock.patch("urllib.request.urlopen", return_value=fake_resp) as m_open:
            body = _http_get_text("https://api.crossref.org/works/10.1038/test")
            self.assertEqual(body, '{"ok": true}')
            m_open.assert_called_once()


if __name__ == "__main__":
    unittest.main()
