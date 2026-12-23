"""
Multi-Writer — 5-Way Document Sync, Dual Split, Conflict Guard & Recovery Mixin
======================================================================
Module:       multi_writer.ui.document_sync_mixin
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (hashlib, os); multi_writer.core.*; multi_writer.export.exporter;
              multi_writer.ui.{headless_qt,studio_dialogs,theme}

Purpose:
    Extracts the cohesive document synchronization, Scrivenings selective-save,
    DOCX cross-doc guard, Binder active-document lifecycle, Dual Split Editor
    debounce, external-edit conflict surfacing, snapshot restore safety, and
    crash-recovery journal workflows out of `main_window.py`.

Key Invariants & Design Notes:
    - Imports `QMessageBox` directly from `.headless_qt` (identical class object
      as `main_window.QMessageBox`) so test patches targeting `main_window.QMessageBox`
      apply seamlessly without indirection.
    - Zero silent `except ...: pass` handlers; all suppressed errors route through
      `log_suppressed`.
    - Strictly preserves untouched LaTeX scenes during Scrivenings edits, prevents
      cross-document clobbers across all 5 surfaces, and guarantees deleted
      documents never resurrect ghost `.md` files.
"""

import hashlib
import os
import re
from typing import Any, Dict, List, Optional

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import CrashRecoveryJournal
from ..core.template_library import (
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from ..export.exporter import ManuscriptExporter
from .headless_qt import (
    PYQT_AVAILABLE,
    QDesktopServices,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QUrl,
)
from .studio_dialogs import DualSplitEditorPane
from .template_gallery_dialog import TemplateGalleryDialog
from .theme import get_theme_tokens

_logger = get_logger("ui.document_sync_mixin")


class DocumentSyncMixin:
    """Cohesive 5-way sync, split-pane debounce, conflict guard & recovery mixin for MultiWriterApp."""

    @staticmethod
    def _is_flag_true(obj: Any, attr: str) -> bool:
        """Safely check boolean dirty flags on real Qt widgets, stubs, or _HeadlessStubWidget."""
        if obj is None:
            return False
        val = getattr(obj, attr, False)
        return isinstance(val, (bool, int)) and bool(val)

    @staticmethod
    def _has_external_docx_filepath(docx_tab: Any) -> bool:
        if docx_tab is None:
            return False
        fp = getattr(docx_tab, "current_filepath", None)
        return isinstance(fp, (str, os.PathLike)) and bool(str(fp).strip())

    @staticmethod
    def _is_latex_document(text: str) -> bool:
        s = (text or "").strip()
        return s.startswith("\\documentclass") or ("\\begin{document}" in s and "\\end{document}" in s)

    @classmethod
    def _document_to_markdown(cls, raw_text: str, *, envelope_out: Optional[Dict[str, Any]] = None) -> str:
        if not raw_text:
            return ""
        if cls._is_latex_document(raw_text):
            try:
                parsed = ManuscriptExporter.import_latex(raw_text)
                if isinstance(envelope_out, dict) and isinstance(parsed.get("envelope"), dict):
                    envelope_out.clear()
                    envelope_out.update(parsed["envelope"])
                return parsed.get("content", raw_text)
            except Exception as exc:
                log_suppressed(_logger, "Failed converting LaTeX document to Markdown view", exc)
                return raw_text
        return raw_text

    def _document_to_latex(
        self,
        raw_text: str,
        title: Optional[str] = None,
        doc_id: Optional[str] = None,
    ) -> str:
        if not raw_text:
            return ""
        if self._is_latex_document(raw_text):
            envelopes = getattr(self, "_doc_latex_envelopes", None)
            target_id = doc_id or getattr(self, "active_doc_id", None)
            if isinstance(envelopes, dict) and target_id:
                env = ManuscriptExporter.extract_latex_envelope(raw_text)
                if env:
                    envelopes[target_id] = env
            return raw_text
        proj = getattr(self, "project", None)
        doc_title = (
            title
            or (proj.title if proj else "Manuscript")
            or "Manuscript"
        ).strip()
        doc_author = (
            self.get_active_author()
            if hasattr(self, "get_active_author")
            else (proj.author if proj else "Author")
        )
        envelopes = getattr(self, "_doc_latex_envelopes", None)
        target_id = doc_id or getattr(self, "active_doc_id", None)
        cached_env = envelopes.get(target_id) if (isinstance(envelopes, dict) and target_id) else None
        return ManuscriptExporter.export_latex(
            content=raw_text,
            title=doc_title,
            author=doc_author or "Author",
            ref_manager=getattr(self, "ref_manager", None),
            latex_envelope=cached_env,
        )

    def _get_folder_for_document(self, doc_id: Optional[str]) -> Optional[str]:
        """Return the Binder folder containing `doc_id`, or the default Manuscript folder."""
        if self.project and doc_id and doc_id in self.project.items:
            item = self.project.items[doc_id]
            parent_id = getattr(item, "parent_id", None)
            if parent_id and parent_id in self.project.items:
                parent = self.project.items[parent_id]
                if parent.type == "folder":
                    if not (hasattr(self.project, "is_in_trash") and self.project.is_in_trash(parent_id)):
                        return parent_id
        return self._get_default_manuscript_folder_id()

    # ------------------------------------------------------------------
    # Unified 5-Way Real-Time Document Synchronization Hub
    # ------------------------------------------------------------------

    def sync_all_document_views(
        self,
        source: str,
        text: str,
        doc_id: Optional[str] = None,
        *,
        sync_scrivenings: bool = True,
        force: bool = False,
    ) -> None:
        """
        Unified 5-Way Real-Time Document Synchronization Hub.
        Keeps Markdown Editor + Viewer, LaTeX Editor + Viewer, Word (DOCX) Editor + Viewer,
        Scrivener (Scrivenings) Editor + Viewer, and Dual Split Viewer continuously aligned
        for the active document with strict re-entrancy and cross-document clobber protection.
        """
        if self._syncing_document_views:
            return
        target_id = doc_id or self.active_doc_id
        if not target_id:
            return
        if self.project and target_id not in self.project.items:
            return

        # Cross-document clobber guard: NEVER overwrite the active editor/outline surfaces
        # when a signal arrives for a non-active document ID.
        if self.active_doc_id and target_id != self.active_doc_id:
            self._syncing_document_views = True
            try:
                md_text = self._document_to_markdown(text)
                scriv = getattr(self, "scrivenings_tab", None)
                if sync_scrivenings and source != "scrivenings" and scriv is not None:
                    if hasattr(scriv, "update_scene_content") and scriv.update_scene_content(target_id, md_text):
                        self._scrivenings_scene_baselines[target_id] = (md_text or "").strip()
                pane = getattr(self, "split_editor_pane", None)
                if source != "split" and self.is_split_editor_enabled and pane is not None:
                    if pane.selected_doc_id() == target_id:
                        self._split_syncing = True
                        try:
                            pane.set_text(text)
                        finally:
                            self._split_syncing = False
            finally:
                self._syncing_document_views = False
            return

        sig = hashlib.sha256(f"{target_id}|{source}|{text}".encode("utf-8", errors="replace")).hexdigest()
        if not force and self._doc_sync_hashes.get(target_id) == sig:
            return

        doc_title = (
            self.project.items[target_id].title
            if (self.project and target_id in self.project.items)
            else "Active Document"
        )
        extracted_env: Dict[str, Any] = {}
        md_text = self._document_to_markdown(text, envelope_out=extracted_env)
        if extracted_env:
            self._doc_latex_envelopes[target_id] = extracted_env
        tex_text = self._document_to_latex(text, title=doc_title, doc_id=target_id)

        self._syncing_document_views = True
        try:
            # 1. Markdown Editor + Live Preview Viewer (preserve Undo stack on cross-view sync)
            editor_tab = getattr(self, "editor_tab", None)
            if source != "markdown" and editor_tab is not None and hasattr(editor_tab, "set_text"):
                try:
                    editor_tab.set_text(md_text, preserve_undo=(source != "disk"))
                except TypeError:
                    editor_tab.set_text(md_text)

            # 2. LaTeX Editor + Live Preview Viewer
            latex_tab = getattr(self, "latex_editor_tab", None)
            if source != "latex" and latex_tab is not None and hasattr(latex_tab, "set_text"):
                try:
                    latex_tab.set_text(tex_text, preserve_undo=(source != "disk"))
                except TypeError:
                    latex_tab.set_text(tex_text)

            # 3. Word (DOCX) Editor + Paginated Paper Viewer (preserve external standalone .docx files)
            docx_tab = getattr(self, "docx_tab", None)
            if (
                source != "docx"
                and docx_tab is not None
                and not self._has_external_docx_filepath(docx_tab)
            ):
                if hasattr(docx_tab, "set_document_text"):
                    try:
                        docx_tab.set_document_text(md_text, title=doc_title, binder_item_id=target_id)
                    except TypeError:
                        docx_tab.set_document_text(md_text, title=doc_title)
                elif hasattr(docx_tab, "load_markdown_content"):
                    try:
                        docx_tab.load_markdown_content(md_text, title=doc_title, binder_item_id=target_id)
                    except TypeError:
                        docx_tab.load_markdown_content(md_text, title=doc_title)

            # 4. Scrivener (Scrivenings) Composite Editor + Live Viewer
            scriv = getattr(self, "scrivenings_tab", None)
            if sync_scrivenings and source != "scrivenings" and scriv is not None:
                updated_in_place = False
                if hasattr(scriv, "update_scene_content"):
                    updated_in_place = bool(scriv.update_scene_content(target_id, md_text))
                if not updated_in_place and self.project and force:
                    target_folder = self._get_folder_for_document(target_id)
                    self._refresh_scrivenings(folder_id=target_folder)
                    if hasattr(scriv, "update_scene_content"):
                        updated_in_place = bool(scriv.update_scene_content(target_id, md_text))
                if updated_in_place:
                    self._scrivenings_scene_baselines[target_id] = (md_text or "").strip()

            # 5. Dual Split Viewer / Secondary Pane
            if source != "split" and self.is_split_editor_enabled:
                split_text = tex_text if self._get_doc_editor_mode(target_id) == "latex" else md_text
                self._sync_primary_to_split(split_text)

            if hasattr(self, "document_outline") and self.document_outline is not None:
                self.document_outline.set_document_text(text)

            self._doc_sync_hashes[target_id] = sig
        finally:
            self._syncing_document_views = False

    # ------------------------------------------------------------------
    # Scrivenings Selective-Scene & DOCX Bidirectional Sync
    # ------------------------------------------------------------------

    def _refresh_scrivenings(self, folder_id: Optional[str] = None) -> None:
        """Load the active/default manuscript folder into the Scrivenings composite editor."""
        scriv = getattr(self, "scrivenings_tab", None)
        if scriv is None or not self.project:
            return
        target = folder_id or self._scrivenings_folder_id or self._get_default_manuscript_folder_id()
        self._scrivenings_folder_id = target
        if hasattr(scriv, "load_folder"):
            scriv.load_folder(self.project, folder_id=target)
        elif hasattr(scriv, "set_project"):
            scriv.set_project(self.project, folder_id=target)
        # Snapshot per-scene baselines so _on_scrivenings_modified() only touches scenes actually edited
        self._scrivenings_scene_baselines.clear()
        loaded_ids = getattr(scriv, "loaded_item_ids", None)
        if isinstance(loaded_ids, (list, tuple)) and hasattr(scriv, "get_scene_content"):
            for sid in loaded_ids:
                content = scriv.get_scene_content(sid)
                if content is not None:
                    self._scrivenings_scene_baselines[sid] = content.strip()

    def _get_scrivenings_modified_scene_ids(self, scriv: Any) -> List[str]:
        """Return only the scene IDs actually modified inside Scrivenings."""
        if scriv is None:
            return []
        if hasattr(scriv, "get_modified_scene_ids"):
            try:
                mod = scriv.get_modified_scene_ids()
                if isinstance(mod, (list, tuple, set)):
                    return [str(sid) for sid in mod]
            except Exception as exc:
                log_suppressed(_logger, "Failed querying scriv.get_modified_scene_ids()", exc)

        # Fallback diff against loaded baselines when widget does not implement get_modified_scene_ids()
        modified: List[str] = []
        loaded_ids = getattr(scriv, "loaded_item_ids", None)
        if isinstance(loaded_ids, (list, tuple)) and hasattr(scriv, "get_scene_content"):
            for sid in loaded_ids:
                current = scriv.get_scene_content(sid)
                if current is None:
                    continue
                baseline = self._scrivenings_scene_baselines.get(sid)
                if baseline is None or current.strip() != baseline:
                    modified.append(sid)
        return modified

    def _prepare_scrivenings_scene_payload(self, scene_id: str, scene_txt: str) -> str:
        """Preserve LaTeX envelope when saving a modified scene that is in LaTeX mode."""
        if self._is_latex_document(scene_txt):
            return scene_txt
        if (
            self._get_doc_editor_mode(scene_id) == "latex"
            and scene_id in self._doc_latex_envelopes
            and self.project
            and scene_id in self.project.items
        ):
            return self._document_to_latex(
                scene_txt,
                title=self.project.items[scene_id].title,
                doc_id=scene_id,
            )
        return scene_txt

    def _save_dirty_scrivenings(self, scriv: Any) -> List[str]:
        """Persist ONLY actually modified Scrivenings scenes without clobbering untouched scenes."""
        if not self.project or scriv is None:
            return []
        modified_ids = self._get_scrivenings_modified_scene_ids(scriv)
        # Include any pending non-active edits already queued from earlier keystrokes
        for sid in list(self._pending_scrivenings_edits.keys()):
            if sid not in modified_ids:
                modified_ids.append(sid)

        scriv_dirty = self._is_flag_true(scriv, "_is_dirty")
        if not modified_ids and not scriv_dirty:
            if hasattr(scriv, "mark_clean"):
                try:
                    scriv.mark_clean()
                except Exception as exc:
                    log_suppressed(_logger, "Failed marking Scrivenings clean", exc)
            if hasattr(scriv, "_is_dirty"):
                scriv._is_dirty = False
            return []

        if hasattr(scriv, "get_modified_scene_ids") and hasattr(scriv, "save_changes"):
            conflicts_before = len(getattr(self.project, "last_conflicts", []) or [])
            res = scriv.save_changes() or {}
            self._surface_external_conflicts_if_any(previous_count=conflicts_before)

            saved_ids: List[str] = list(modified_ids)
            if isinstance(res, dict):
                for key in ("modified_scene_ids", "rescued_scene_ids"):
                    for sid in res.get(key) or []:
                        sid_str = str(sid)
                        if sid_str not in saved_ids:
                            saved_ids.append(sid_str)

            saved_set = set(saved_ids)
            # Clear pending debounced active-doc write for any scene already saved by scriv.save_changes()
            # so save_project()'s subsequent _flush_pending_doc_write() never clobbers rescued unattributed prose.
            if self._pending_save_doc_id in saved_set:
                tmr = getattr(self, "save_debounce_timer", None)
                if tmr is not None and hasattr(tmr, "stop"):
                    tmr.stop()
                self._pending_save_doc_id = None
                self._pending_save_text = None
                self._pending_save_from_scrivenings = False

            for sid in saved_ids:
                if hasattr(scriv, "get_scene_content"):
                    cur = scriv.get_scene_content(sid)
                    if cur is not None:
                        self._scrivenings_scene_baselines[sid] = cur.strip()
            self._pending_scrivenings_edits.clear()
            return saved_ids

        # Fallback when widget lacks get_modified_scene_ids(): save ONLY modified scenes individually
        saved_ids = []
        for sid in modified_ids:
            if sid not in self.project.items:
                continue
            raw_txt = self._pending_scrivenings_edits.get(sid)
            if raw_txt is None and hasattr(scriv, "get_scene_content"):
                raw_txt = scriv.get_scene_content(sid)
            if raw_txt is None:
                continue
            payload = self._prepare_scrivenings_scene_payload(sid, raw_txt)
            self._save_project_text(sid, payload)
            self._scrivenings_scene_baselines[sid] = raw_txt.strip()
            saved_ids.append(sid)

        if self._pending_save_doc_id in set(saved_ids):
            tmr = getattr(self, "save_debounce_timer", None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
            self._pending_save_doc_id = None
            self._pending_save_text = None
            self._pending_save_from_scrivenings = False

        self._pending_scrivenings_edits.clear()
        if hasattr(scriv, "_is_dirty"):
            scriv._is_dirty = False
        return saved_ids

    def _on_scrivenings_modified(self) -> None:
        if self._syncing_document_views:
            return
        scriv = getattr(self, "scrivenings_tab", None)
        if not self.project or scriv is None or not hasattr(scriv, "get_scene_content"):
            self._mark_modified()
            self.update_session_goal_chip()
            return

        modified_ids = self._get_scrivenings_modified_scene_ids(scriv)
        if not modified_ids:
            return

        any_queued = False
        for sid in modified_ids:
            if sid not in self.project.items:
                continue
            scene_txt = scriv.get_scene_content(sid)
            if scene_txt is None:
                continue

            if sid == self.active_doc_id:
                if self._is_latex_document(scene_txt):
                    self._doc_editor_modes[sid] = "latex"
                    save_payload = scene_txt
                elif self._get_doc_editor_mode(sid) == "latex" and sid in self._doc_latex_envelopes:
                    save_payload = self._prepare_scrivenings_scene_payload(sid, scene_txt)
                else:
                    self._doc_editor_modes[sid] = "markdown"
                    save_payload = scene_txt

                if self._docx_dirty_doc_id == sid:
                    self._docx_dirty_doc_id = None
                self._docx_latest_text.pop(sid, None)
                self._pending_save_doc_id = sid
                self._pending_save_text = save_payload
                self._pending_save_from_scrivenings = True
                any_queued = True
                self.sync_all_document_views(
                    source="scrivenings",
                    text=scene_txt,
                    doc_id=sid,
                    sync_scrivenings=False,
                )
                self._update_document_stats_chip(scene_txt)
            else:
                # Queue non-active modified scenes cleanly without touching active_doc_id or its mode
                self._pending_scrivenings_edits[sid] = self._prepare_scrivenings_scene_payload(sid, scene_txt)
                any_queued = True
                pane = getattr(self, "split_editor_pane", None)
                if self.is_split_editor_enabled and pane is not None and pane.selected_doc_id() == sid:
                    self._split_syncing = True
                    try:
                        pane.set_text(scene_txt)
                    finally:
                        self._split_syncing = False

        if any_queued:
            if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
                self.save_debounce_timer.start(800)
            self._mark_modified()
            self.update_session_goal_chip()

    def _sync_active_doc_to_docx(self) -> None:
        """Auto-sync the active Binder document into Word (DOCX) Studio when no external file is open."""
        docx_tab = getattr(self, "docx_tab", None)
        if docx_tab is None or not self.project or not self.active_doc_id:
            return
        if self.active_doc_id not in self.project.items:
            return
        # Respect an externally opened .docx file so we never clobber user work
        if self._has_external_docx_filepath(docx_tab):
            return

        item = self.project.items[self.active_doc_id]
        text = self._document_to_markdown(self._get_active_document_text(self.active_doc_id))

        if hasattr(docx_tab, "set_document_text"):
            try:
                docx_tab.set_document_text(text, title=item.title, binder_item_id=self.active_doc_id)
            except TypeError:
                docx_tab.set_document_text(text, title=item.title)
        elif hasattr(docx_tab, "load_markdown_content"):
            try:
                docx_tab.load_markdown_content(text, title=item.title, binder_item_id=self.active_doc_id)
            except TypeError:
                docx_tab.load_markdown_content(text, title=item.title)

    def _on_docx_document_edited(self, item_id: str, text: str) -> None:
        """Receive live edits from Word (DOCX) Studio and sync across Binder, Markdown, LaTeX, Scrivenings & Viewers."""
        if self._syncing_document_views:
            return
        if not self.project or not item_id or item_id not in self.project.items:
            return
        docx_tab = getattr(self, "docx_tab", None)
        if self._has_external_docx_filepath(docx_tab):
            # External standalone .docx is active — NEVER propagate edits into Binder documents!
            return
        if self.active_doc_id and item_id != self.active_doc_id:
            # Stale Binder binding from another document — NEVER clobber active editors!
            _logger.warning(
                "Ignored stale DOCX edit signal for '%s' while active document is '%s'.",
                item_id,
                self.active_doc_id,
            )
            return
        self._doc_editor_modes[item_id] = "markdown"
        self._docx_dirty_doc_id = item_id
        self._docx_latest_text[item_id] = text
        self._pending_save_doc_id = item_id
        self._pending_save_text = text
        self._pending_save_from_scrivenings = False
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
            self.save_debounce_timer.start(800)
        self.sync_all_document_views(source="docx", text=text, doc_id=item_id)
        self._mark_modified()

        self._update_document_stats_chip(text)
        self.update_session_goal_chip()

    def _refresh_active_editor_from_disk_if_synced(self, target_widget: Any) -> None:
        """Refresh Markdown or LaTeX editor + its Viewer cleanly when switching tabs."""
        if not self.project or not self.active_doc_id or self.active_doc_id not in self.project.items:
            return
        if self._pending_save_doc_id == self.active_doc_id:
            self._flush_pending_doc_write()

        canonical = self._get_active_document_text(self.active_doc_id)
        doc_title = self.project.items[self.active_doc_id].title
        self._syncing_document_views = True
        try:
            if target_widget is getattr(self, "editor_tab", None):
                desired_md = self._document_to_markdown(canonical)
                if self.editor_tab.get_text() != desired_md:
                    self.editor_tab.set_text(desired_md)
            elif target_widget is getattr(self, "latex_editor_tab", None):
                desired_tex = self._document_to_latex(canonical, title=doc_title)
                if self.latex_editor_tab.get_text() != desired_tex:
                    self.latex_editor_tab.set_text(desired_tex)
            self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)
        finally:
            self._syncing_document_views = False

    # ------------------------------------------------------------------
    # Binder Structure Sync & Ghost-File Prevention
    # ------------------------------------------------------------------

    def _find_next_available_doc_id(self) -> Optional[str]:
        """Return the first non-trashed text document in the active project, or None."""
        if not self.project:
            return None
        for iid, item in self.project.items.items():
            if item.type == "text":
                if hasattr(self.project, "is_in_trash") and self.project.is_in_trash(iid):
                    continue
                return iid
        return None

    def _clear_all_document_views(self) -> None:
        """Clear all editor surfaces cleanly when no active document remains."""
        self._syncing_document_views = True
        try:
            editor_tab = getattr(self, "editor_tab", None)
            if editor_tab is not None and hasattr(editor_tab, "set_text"):
                editor_tab.set_text("")
            latex_tab = getattr(self, "latex_editor_tab", None)
            if latex_tab is not None and hasattr(latex_tab, "set_text"):
                latex_tab.set_text("")
            docx_tab = getattr(self, "docx_tab", None)
            if docx_tab is not None and not self._has_external_docx_filepath(docx_tab):
                if hasattr(docx_tab, "set_document_text"):
                    try:
                        docx_tab.set_document_text("", title="", binder_item_id=None)
                    except TypeError:
                        docx_tab.set_document_text("", title="")
            outline = getattr(self, "document_outline", None)
            if outline is not None and hasattr(outline, "set_document_text"):
                outline.set_document_text("")
            if self.is_split_editor_enabled:
                self._sync_primary_to_split("")
            inspector = getattr(self, "inspector", None)
            if inspector is not None:
                inspector.current_item_id = None
                if hasattr(inspector, "setEnabled"):
                    inspector.setEnabled(False)
            self._update_document_stats_chip("")
        finally:
            self._syncing_document_views = False

    def _on_binder_structure_changed(self) -> None:
        if self.project:
            # Cancel any pending debounced saves targeting deleted documents so they NEVER resurrect ghost .md files
            if self._pending_save_doc_id and self._pending_save_doc_id not in self.project.items:
                tmr = getattr(self, "save_debounce_timer", None)
                if tmr is not None and hasattr(tmr, "stop"):
                    tmr.stop()
                self._pending_save_doc_id = None
                self._pending_save_text = None
                self._pending_save_from_scrivenings = False

            if (
                getattr(self, "_pending_split_save_doc_id", None)
                and self._pending_split_save_doc_id not in self.project.items
            ):
                stmr = getattr(self, "split_save_debounce_timer", None)
                if stmr is not None and hasattr(stmr, "stop"):
                    stmr.stop()
                self._pending_split_save_doc_id = None
                self._pending_split_save_text = None

            for dead_id in [
                sid for sid in list(self._pending_scrivenings_edits.keys())
                if sid not in self.project.items
            ]:
                self._pending_scrivenings_edits.pop(dead_id, None)

            if self._docx_dirty_doc_id and self._docx_dirty_doc_id not in self.project.items:
                self._docx_dirty_doc_id = None
            for dead_id in [k for k in list(self._docx_latest_text.keys()) if k not in self.project.items]:
                self._docx_latest_text.pop(dead_id, None)

            # If active_doc_id was permanently deleted (e.g. Empty Trash / permanent delete), detach & open next doc
            if self.active_doc_id and self.active_doc_id not in self.project.items:
                dead_active = self.active_doc_id
                tmr = getattr(self, "save_debounce_timer", None)
                if tmr is not None and hasattr(tmr, "stop"):
                    tmr.stop()
                self._pending_save_doc_id = None
                self._pending_save_text = None
                self._pending_save_from_scrivenings = False
                self._doc_editor_modes.pop(dead_active, None)
                self._doc_sync_hashes.pop(dead_active, None)
                self._doc_latex_envelopes.pop(dead_active, None)
                self.active_doc_id = None

                next_doc_id = self._find_next_available_doc_id()
                if next_doc_id:
                    self._open_document_by_id(next_doc_id)
                else:
                    self._clear_all_document_views()

            if (
                self.split_doc_id
                and self.split_doc_id != DualSplitEditorPane.SYNC_ACTIVE_SENTINEL
                and self.split_doc_id not in self.project.items
            ):
                self.split_doc_id = DualSplitEditorPane.SYNC_ACTIVE_SENTINEL

        self._update_breadcrumb()
        self.refresh_binder_collections()
        self._refresh_split_editor_docs()
        if self.is_split_editor_enabled and self.project:
            self._load_split_editor_content()
        if self.project:
            self._populate_planning_views(force=True)
            self._refresh_scrivenings()
            self._refresh_diff_sources()
            self.setWindowTitle(f"Multi-Writer — {self.project.title}")
        self._refresh_assistant_project_index()

    # ------------------------------------------------------------------
    # Dual Split Editor (Debounced Non-Active Persistence)
    # ------------------------------------------------------------------

    def toggle_split_editor(
        self,
        enabled: Optional[bool] = None,
        doc_id: Optional[str] = None,
        *,
        persist: bool = True,
    ) -> bool:
        """Toggle side-by-side Dual Split Editor pane cleanly (headless & Qt6 safe)."""
        target_state = (not self.is_split_editor_enabled) if enabled is None else bool(enabled)
        self.is_split_editor_enabled = target_state
        pane = getattr(self, "split_editor_pane", None)
        if pane is not None:
            pane.setVisible(self.is_split_editor_enabled)
            if self.is_split_editor_enabled:
                self._refresh_split_editor_docs(selected_id=doc_id)
                self._load_split_editor_content()
                splitter = getattr(self, "editor_split_splitter", None)
                if splitter is not None and hasattr(splitter, "setSizes"):
                    splitter.setSizes([600, 500])
        if hasattr(self, "act_split_editor") and self.act_split_editor is not None:
            self.act_split_editor.setChecked(self.is_split_editor_enabled)
        if hasattr(self, "act_tb_split") and self.act_tb_split is not None:
            self.act_tb_split.setChecked(self.is_split_editor_enabled)
        if persist:
            self._save_preferences()
        return self.is_split_editor_enabled

    def _refresh_split_editor_docs(self, selected_id: Optional[str] = None) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        pane.populate_documents(self.project, selected_id=selected_id or self.split_doc_id)

    def _load_split_editor_content(self) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None or not self.project:
            return
        sel = pane.selected_doc_id()
        self.split_doc_id = sel
        self._split_syncing = True
        try:
            if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
                pane.set_text(self._get_active_document_text(self.active_doc_id))
            elif sel in self.project.items:
                pane.set_text(self.project.get_text(sel) or "")
            else:
                pane.set_text("")
        finally:
            self._split_syncing = False

    def set_split_editor_document(self, doc_id: Optional[str]) -> bool:
        """Select a Binder document (or None for active-doc sync) in the Dual Split pane."""
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return False
        target = doc_id or DualSplitEditorPane.SYNC_ACTIVE_SENTINEL
        self._refresh_split_editor_docs(selected_id=target)
        idx = pane.cb_doc.findData(target)
        if idx < 0:
            return False
        pane.cb_doc.setCurrentIndex(idx)
        self._load_split_editor_content()
        return True

    def _on_split_doc_selected(self, doc_id: str) -> None:
        self._flush_pending_split_doc_write()
        self.split_doc_id = doc_id
        self._load_split_editor_content()

    def _sync_primary_to_split(self, text: str) -> None:
        if not self.is_split_editor_enabled or self._split_syncing:
            return
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        sel = pane.selected_doc_id()
        if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
            self._split_syncing = True
            try:
                pane.set_text(text)
            finally:
                self._split_syncing = False

    def _flush_pending_split_doc_write(self) -> None:
        """Persist any debounced non-active DualSplitEditorPane edit to disk."""
        stmr = getattr(self, "split_save_debounce_timer", None)
        if stmr is not None and hasattr(stmr, "stop"):
            stmr.stop()
        target_id = getattr(self, "_pending_split_save_doc_id", None)
        target_text = getattr(self, "_pending_split_save_text", None)
        self._pending_split_save_doc_id = None
        self._pending_split_save_text = None
        if self.project and target_id and target_text is not None and target_id in self.project.items:
            self._save_project_text(target_id, target_text)
            self.update_session_goal_chip()
            self._refresh_assistant_project_index()

    def _on_split_editor_text_changed(self) -> None:
        if self._split_syncing or self._syncing_document_views or not self.project:
            return
        pane = getattr(self, "split_editor_pane", None)
        if pane is None:
            return
        new_text = pane.get_text()
        sel = pane.selected_doc_id()
        self._split_syncing = True
        try:
            if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
                if self.active_doc_id:
                    self._doc_editor_modes[self.active_doc_id] = (
                        "latex" if self._is_latex_document(new_text) else "markdown"
                    )
                    self.sync_all_document_views(source="split", text=new_text, doc_id=self.active_doc_id)
                    self._pending_save_doc_id = self.active_doc_id
                    self._pending_save_text = new_text
                    self._pending_save_from_scrivenings = False
                    if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
                        self.save_debounce_timer.start(800)
                    self._mark_modified()
            elif sel in self.project.items:
                # Debounce secondary split-pane writes via QTimer instead of fsyncing on every keystroke
                if self._pending_split_save_doc_id and self._pending_split_save_doc_id != sel:
                    self._flush_pending_split_doc_write()
                self._pending_split_save_doc_id = sel
                self._pending_split_save_text = new_text
                stmr = getattr(self, "split_save_debounce_timer", None)
                if stmr is not None and hasattr(stmr, "start"):
                    stmr.start(800)
                scriv = getattr(self, "scrivenings_tab", None)
                if scriv is not None and hasattr(scriv, "update_scene_content"):
                    md_split = self._document_to_markdown(new_text)
                    if scriv.update_scene_content(sel, md_split):
                        self._scrivenings_scene_baselines[sel] = (md_split or "").strip()
                self._mark_modified()
        finally:
            self._split_syncing = False

    def _save_split_editor_pane(self) -> bool:
        pane = getattr(self, "split_editor_pane", None)
        if pane is None or not self.project:
            return False
        sel = pane.selected_doc_id()
        text = pane.get_text()
        if sel == DualSplitEditorPane.SYNC_ACTIVE_SENTINEL or sel == self.active_doc_id:
            if self.active_doc_id and self.active_doc_id in self.project.items:
                self._pending_save_doc_id = None
                self._pending_save_text = None
                self._pending_save_from_scrivenings = False
                self._save_project_text(self.active_doc_id, text)
                self.save_project()
                return True
            return False
        if sel in self.project.items:
            stmr = getattr(self, "split_save_debounce_timer", None)
            if stmr is not None and hasattr(stmr, "stop"):
                stmr.stop()
            self._pending_split_save_doc_id = None
            self._pending_split_save_text = None
            self._save_project_text(sel, text)
            self.project.save()
            self.update_session_goal_chip()
            return True
        return False

    def get_split_editor_text(self) -> str:
        pane = getattr(self, "split_editor_pane", None)
        return pane.get_text() if pane is not None else ""

    def set_split_editor_text(self, text: str) -> None:
        pane = getattr(self, "split_editor_pane", None)
        if pane is not None:
            pane.editor.setPlainText(str(text or ""))

    # ------------------------------------------------------------------
    # Conflict-Safe Disk Persistence, Debounce Flush & Snapshot Restore
    # ------------------------------------------------------------------

    def _save_project_text(self, item_id: str, text: str) -> None:
        """Persist document text safely (skipping deleted IDs) and surface external-edit conflicts."""
        if not self.project or not item_id or item_id not in self.project.items:
            return
        conflicts = getattr(self.project, "last_conflicts", None)
        before_count = len(conflicts) if isinstance(conflicts, list) else 0
        self.project.save_text(item_id, text, author=self.get_active_author())
        self._surface_external_conflicts_if_any(previous_count=before_count)

    def _surface_external_conflicts_if_any(self, previous_count: Optional[int] = None) -> List[Dict[str, Any]]:
        """Warn the user whenever `project.last_conflicts` records a new external-edit conflict backup."""
        if not self.project:
            return []
        conflicts = getattr(self.project, "last_conflicts", None)
        if not isinstance(conflicts, list):
            return []
        baseline = (
            self._last_reported_conflict_count
            if previous_count is None
            else min(previous_count, self._last_reported_conflict_count)
        )
        if len(conflicts) <= baseline:
            return []
        new_conflicts = list(conflicts[baseline:])
        self._last_reported_conflict_count = len(conflicts)
        latest = new_conflicts[-1]
        doc_id = latest.get("item_id", "")
        doc_title = (
            self.project.items[doc_id].title
            if doc_id in self.project.items
            else (doc_id or "Document")
        )
        backup_path = latest.get("backup_path", "")
        msg = (
            f"External edit conflict detected on '{doc_title}'. "
            "The external disk version was automatically preserved as a conflict backup"
            + (f":\n{backup_path}" if backup_path else ".")
        )
        _logger.warning("%s", msg)
        self.last_conflict_warning = msg
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText(f"⚠ External edit conflict backed up ({doc_title})")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['warning']}; font-weight: 600; padding: 0 10px;")
        QMessageBox.warning(
            self,
            "External Edit Conflict Preserved",
            f"{msg}\n\nYou can compare or restore it from the Inspector → Snapshots tab.",
        )
        return new_conflicts

    def _flush_pending_doc_write(self):
        """Persist any debounced active document and Scrivenings edits to disk."""
        if hasattr(self, "save_debounce_timer") and self.save_debounce_timer:
            self.save_debounce_timer.stop()
        flushed_any = False
        flushed_scriv_ids: List[str] = []

        if self.project and self._pending_save_doc_id and self._pending_save_text is not None:
            target_id = self._pending_save_doc_id
            target_text = self._pending_save_text
            from_scriv = bool(getattr(self, "_pending_save_from_scrivenings", False))
            self._pending_save_doc_id = None
            self._pending_save_text = None
            self._pending_save_from_scrivenings = False
            if target_id in self.project.items:
                self._save_project_text(target_id, target_text)
                flushed_any = True
                if from_scriv:
                    flushed_scriv_ids.append(target_id)
                    self._scrivenings_scene_baselines[target_id] = self._document_to_markdown(target_text).strip()

        if self.project and self._pending_scrivenings_edits:
            pending_items = list(self._pending_scrivenings_edits.items())
            self._pending_scrivenings_edits.clear()
            for sid, stext in pending_items:
                if sid in self.project.items:
                    self._save_project_text(sid, stext)
                    self._scrivenings_scene_baselines[sid] = self._document_to_markdown(stext).strip()
                    flushed_scriv_ids.append(sid)
                    flushed_any = True

        if flushed_scriv_ids:
            scriv = getattr(self, "scrivenings_tab", None)
            if scriv is not None and hasattr(scriv, "mark_clean"):
                try:
                    scriv.mark_clean(flushed_scriv_ids)
                except TypeError:
                    scriv.mark_clean()
                except Exception as exc:
                    log_suppressed(_logger, "Failed marking flushed Scrivenings scenes clean", exc)

        if flushed_any:
            if hasattr(self, "inspector") and self.inspector and hasattr(self.inspector, "update_progress"):
                self.inspector.update_progress()
            self.update_session_goal_chip()
            self._refresh_assistant_project_index()

    def _on_snapshot_restored(self, item_id: str):
        if not self.project or not item_id or item_id not in self.project.items:
            return
        # Cancel any pending debounced write for item_id so an <800 ms timer NEVER clobbers the restored snapshot
        if self._pending_save_doc_id == item_id:
            tmr = getattr(self, "save_debounce_timer", None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
            self._pending_save_doc_id = None
            self._pending_save_text = None
            self._pending_save_from_scrivenings = False
        if getattr(self, "_pending_split_save_doc_id", None) == item_id:
            stmr = getattr(self, "split_save_debounce_timer", None)
            if stmr is not None and hasattr(stmr, "stop"):
                stmr.stop()
            self._pending_split_save_doc_id = None
            self._pending_split_save_text = None
        self._pending_scrivenings_edits.pop(item_id, None)
        if self._docx_dirty_doc_id == item_id:
            self._docx_dirty_doc_id = None
        self._docx_latest_text.pop(item_id, None)

        restored = self.project.get_text(item_id)
        self._doc_editor_modes[item_id] = "latex" if self._is_latex_document(restored) else "markdown"
        if item_id == self.active_doc_id:
            self.sync_all_document_views(source="disk", text=restored, doc_id=item_id, force=True)
            self._update_document_stats_chip(restored)
            if hasattr(self, "inspector") and self.inspector is not None and hasattr(self.inspector, "update_progress"):
                self.inspector.update_progress()
        else:
            scriv = getattr(self, "scrivenings_tab", None)
            if scriv is not None and hasattr(scriv, "update_scene_content"):
                md_restored = self._document_to_markdown(restored)
                if scriv.update_scene_content(item_id, md_restored):
                    self._scrivenings_scene_baselines[item_id] = (md_restored or "").strip()
            pane = getattr(self, "split_editor_pane", None)
            if self.is_split_editor_enabled and pane is not None and pane.selected_doc_id() == item_id:
                self._split_syncing = True
                try:
                    pane.set_text(restored)
                finally:
                    self._split_syncing = False
        self.update_session_goal_chip()
        self._refresh_assistant_project_index()

    # ------------------------------------------------------------------
    # Auto-Save Crash Recovery Journal
    # ------------------------------------------------------------------

    def _on_auto_save_timer(self):
        if not self.project:
            return
        active_dirty = bool(
            self.active_doc_id
            and self.active_doc_id in self.project.items
            and (
                (self._pending_save_doc_id == self.active_doc_id and self._pending_save_text is not None)
                or self._docx_dirty_doc_id == self.active_doc_id
                or self._is_flag_true(self.project, "_dirty")
            )
        )
        split_dirty = bool(
            getattr(self, "_pending_split_save_doc_id", None)
            and getattr(self, "_pending_split_save_text", None) is not None
            and self._pending_split_save_doc_id in self.project.items
        )
        scriv_dirty_edits = {
            sid: txt
            for sid, txt in self._pending_scrivenings_edits.items()
            if sid in self.project.items
        }
        # Skip idle journal writes when nothing is dirty
        if not active_dirty and not split_dirty and not scriv_dirty_edits:
            return

        journal = CrashRecoveryJournal(self.project.root_dir)
        if active_dirty and self.active_doc_id:
            active_item = self.project.items.get(self.active_doc_id)
            title = active_item.title if active_item else "Document"
            current_text = self._get_active_document_text(self.active_doc_id)
            journal.record_dirty_draft(self.active_doc_id, title, current_text)
        if split_dirty and self._pending_split_save_doc_id:
            split_item = self.project.items.get(self._pending_split_save_doc_id)
            title = split_item.title if split_item else "Document"
            journal.record_dirty_draft(
                self._pending_split_save_doc_id,
                title,
                str(self._pending_split_save_text or ""),
            )
        for sid, stxt in scriv_dirty_edits.items():
            s_item = self.project.items.get(sid)
            title = s_item.title if s_item else "Document"
            journal.record_dirty_draft(sid, title, stxt)

    def _check_recovery(self):
        if not self.project:
            return
        journal = CrashRecoveryJournal(self.project.root_dir)
        if journal.has_pending_recovery():
            drafts = journal.get_recoverable_drafts()
            msg = (
                f"Multi-Writer detected {len(drafts)} unsaved document(s) from a previous session.\n"
                f"Would you like to recover your unsaved drafts?"
            )
            resp = QMessageBox.question(
                self,
                "Crash Recovery Available",
                msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                added_recovered = False
                for doc_id, data in drafts.items():
                    content = str(data.get("content", ""))
                    if doc_id in self.project.items:
                        self._save_project_text(doc_id, content)
                    else:
                        title = str(data.get("title") or f"Recovered {doc_id[:8]}")
                        rec_item = self.project.add_item(
                            f"{title} (Recovered)",
                            item_type="text",
                            parent_id=self._get_default_manuscript_folder_id(),
                        )
                        self._save_project_text(rec_item.id, content)
                        added_recovered = True
                if added_recovered:
                    self.project.save()
                    self.binder.load_project(self.project)
                    self._populate_planning_views(force=True)
                self._refresh_scrivenings()
                journal.clear_all(committed=True)
                if self.active_doc_id and self.active_doc_id in drafts and self.active_doc_id in self.project.items:
                    recovered_text = str(drafts[self.active_doc_id].get("content", ""))
                    self._doc_editor_modes[self.active_doc_id] = (
                        "latex" if self._is_latex_document(recovered_text) else "markdown"
                    )
                    self.sync_all_document_views(
                        source="disk",
                        text=recovered_text,
                        doc_id=self.active_doc_id,
                        force=True,
                    )
                    self._update_document_stats_chip(recovered_text)
                self.update_session_goal_chip()
                QMessageBox.information(self, "Recovered", "Drafts successfully restored!")
            else:
                archive_path = journal.archive_drafts()
                _logger.info("Archived declined crash-recovery drafts to %s", archive_path)
                journal.clear_all(committed=True)

    # ------------------------------------------------------------------
    # Unified Dirty Flush, Dialog Theming & Cross-Widget Signal Handlers
    # ------------------------------------------------------------------

    def _flush_chars_tab_if_dirty(self) -> bool:
        """Persist any unsaved Character / World-Building Bible edits cleanly."""
        chars_tab = getattr(self, "chars_tab", None)
        if chars_tab is None:
            return False
        has_real_save_if_dirty = (
            "save_current_if_dirty" in getattr(chars_tab, "__dict__", {})
            or any("save_current_if_dirty" in cls.__dict__ for cls in type(chars_tab).__mro__)
        )
        if has_real_save_if_dirty and callable(getattr(chars_tab, "save_current_if_dirty", None)):
            try:
                return bool(chars_tab.save_current_if_dirty())
            except Exception as exc:
                log_suppressed(_logger, "chars_tab.save_current_if_dirty() failed", exc)
        if self._is_flag_true(chars_tab, "_dirty_form") and hasattr(chars_tab, "_save_sheet"):
            try:
                chars_tab._save_sheet(show_popup=False, reload_list=False)
                return True
            except TypeError:
                chars_tab._save_sheet()
                return True
            except Exception as exc:
                log_suppressed(_logger, "chars_tab._save_sheet() failed", exc)
        return False

    def _flush_all_dirty_editors(self) -> List[str]:
        """Flush Scrivenings, Character Bible, Split Editor, and active debounced writes."""
        scriv_modified_ids: List[str] = []
        scriv = getattr(self, "scrivenings_tab", None)
        if scriv is not None and self._is_flag_true(scriv, "_is_dirty"):
            scriv_modified_ids = self._save_dirty_scrivenings(scriv)
        self._flush_pending_split_doc_write()
        self._flush_pending_doc_write()
        self._flush_chars_tab_if_dirty()
        return scriv_modified_ids

    def _refresh_diff_sources(self) -> None:
        """Refresh Diff Viewer document/snapshot selectors after Binder or snapshot updates."""
        diff_tab = getattr(self, "diff_tab", None)
        if diff_tab is not None and hasattr(diff_tab, "refresh_sources"):
            try:
                diff_tab.refresh_sources()
            except Exception as exc:
                log_suppressed(_logger, "Failed refreshing diff_tab sources", exc)

    def _apply_dialog_theme(self, dlg: Any) -> None:
        """Apply Light / Dark / Book Sepia tokens cleanly to any modal dialog (including external ones)."""
        if dlg is None:
            return
        mode = getattr(self, "theme_mode", "light")
        is_dark = bool(getattr(self, "is_dark_theme", False))
        applied_with_mode = False
        if hasattr(dlg, "apply_theme"):
            try:
                dlg.apply_theme(is_dark, mode=mode)
                applied_with_mode = True
            except TypeError:
                dlg.apply_theme(is_dark)
        if (not applied_with_mode or mode == "sepia") and hasattr(dlg, "setStyleSheet"):
            t = get_theme_tokens(is_dark, mode=mode)
            dlg.setStyleSheet(
                f"QDialog {{ background-color: {t['surface']}; color: {t['text']}; }}"
                f"QLabel {{ color: {t['text']}; background: transparent; }}"
                f"QLineEdit, QListWidget, QPlainTextEdit, QComboBox {{ "
                f"background-color: {t['input_bg']}; color: {t['text']}; "
                f"border: 1px solid {t['border']}; border-radius: 5px; }}"
                f"QRadioButton, QCheckBox {{ color: {t['text']}; }}"
            )

    def _on_docx_send_to_latex(self, text: str) -> None:
        """Route Word (DOCX) Studio 'Send to LaTeX' cleanly through the 5-way sync hub."""
        self._transfer_to_latex(text or "")

    def _on_docx_send_to_markdown(self, text: str) -> None:
        """Route Word (DOCX) Studio 'Send to Markdown' cleanly into Markdown Editor + 5-way sync."""
        raw = str(text or "")
        if self._is_latex_document(raw):
            self._transfer_to_markdown(raw)
            return
        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = "markdown"
        self.editor_tab.set_text(raw)
        if self.active_doc_id:
            self.sync_all_document_views(source="markdown", text=raw, doc_id=self.active_doc_id, force=True)
        self._mark_modified()
        self.set_workspace("write", target_widget=self.editor_tab)
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText("● Synced from Word to Markdown")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 600; padding: 0 10px;")

    def _on_planning_order_changed(self, parent_id: str = "", _new_order: Any = None) -> None:
        """Refresh Binder, Corkboard, Outliner, Scrivenings & Diff sources after card/row reorder."""
        if not self.project:
            return
        target_folder = parent_id or self._planning_folder_id or self._get_default_manuscript_folder_id()
        self.binder.load_project(self.project)
        self._populate_planning_views(folder_id=target_folder, force=True)
        self._refresh_scrivenings(folder_id=target_folder)
        self._refresh_diff_sources()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()

    def _on_external_binder_changed(self, *_args) -> None:
        """Refresh Binder, planning views, Scrivenings & Diff sources after Characters/Plottr edits."""
        if not self.project:
            return
        self.binder.load_project(self.project)
        self._populate_planning_views(force=True)
        self._refresh_scrivenings()
        self._refresh_diff_sources()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()

    def _on_insert_note_to_research(self, note_markdown: str) -> Optional[str]:
        """Create a Research note document in the Binder from Reference Library PDF/audit notes."""
        body = str(note_markdown or "").strip()
        if not self.project or not body:
            return None
        research_folder_id: Optional[str] = None
        for rid in getattr(self.project, "root_item_ids", []):
            cand = self.project.items.get(rid)
            if cand and cand.type == "folder" and (cand.title or "").strip().lower() == "research":
                research_folder_id = rid
                break
        if research_folder_id is None:
            for iid, cand in self.project.items.items():
                if cand.type == "folder" and (cand.title or "").strip().lower() == "research":
                    if not (hasattr(self.project, "is_in_trash") and self.project.is_in_trash(iid)):
                        research_folder_id = iid
                        break
        if research_folder_id is None:
            folder = self.project.add_item("Research", item_type="folder", parent_id=None)
            research_folder_id = folder.id

        first_line = next((ln.strip() for ln in body.splitlines() if ln.strip()), "Reference Note")
        note_title = first_line.lstrip("#").strip()[:64] or "Reference Research Note"
        note_doc = self.project.add_item(note_title, item_type="text", parent_id=research_folder_id)
        self._save_project_text(note_doc.id, body)
        self.project.save()
        self.binder.load_project(self.project)
        self._refresh_diff_sources()
        self._update_breadcrumb()
        self._refresh_assistant_project_index()
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText(f"● Added Research Note: {note_title}")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")
        return note_doc.id

    def _on_inspector_bookmark_activated(self, target: str) -> bool:
        """Open a bookmarked Binder item, jump to item:line, or open a URL (respecting air-gap lock)."""
        clean = str(target or "").strip()
        if not clean:
            return False
        if clean.lower().startswith(("http://", "https://")):
            if getattr(self, "strict_airgap_enabled", True):
                QMessageBox.information(
                    self,
                    "Air-Gap Lock Active",
                    f"External bookmark blocked while Strict Air-Gap Lock is enabled:\n{clean}",
                )
                return False
            if PYQT_AVAILABLE:
                QDesktopServices.openUrl(QUrl(clean))
            return True

        if not self.project:
            return False

        # Support optional "<item_id>:<line_no>" bookmark syntax
        if ":" in clean:
            maybe_id, maybe_line = clean.rsplit(":", 1)
            if maybe_id in self.project.items and maybe_line.isdigit():
                self._jump_to_search_hit(maybe_id, int(maybe_line))
                return True

        if clean in self.project.items:
            item = self.project.items[clean]
            if item.type == "folder":
                self._on_binder_folder_selected(clean)
            else:
                self._open_document_by_id(clean)
            return True

        # Fallback: case-insensitive Binder item title match
        low = clean.lower()
        for iid, item in self.project.items.items():
            if (item.title or "").strip().lower() == low:
                if item.type == "folder":
                    self._on_binder_folder_selected(iid)
                else:
                    self._open_document_by_id(iid)
                return True
        return False

    def _refresh_open_review_dialogs(self) -> None:
        alive: List[Any] = []
        for dlg in list(getattr(self, "_open_v130_dialogs", [])):
            if dlg is None:
                continue
            try:
                if hasattr(dlg, "refresh_lists"):
                    dlg.refresh_lists()
                alive.append(dlg)
            except RuntimeError as exc:
                log_suppressed(_logger, "Dropped closed ReviewCommentsDialog from tracker", exc)
        self._open_v130_dialogs = alive

    def _on_editor_comment_added(self, comment: Any = None) -> None:
        """Refresh Inspector and any open Review Comments dialog after an inline margin comment is added."""
        self._last_added_comment = comment
        if self.project and self.active_doc_id and hasattr(self, "inspector") and self.inspector is not None:
            if hasattr(self.inspector, "load_item"):
                self.inspector.load_item(self.project, self.active_doc_id)
        self._refresh_open_review_dialogs()
        self._mark_modified()

    def _on_editor_request_add_comment(self, quote: str = "", line_no: int = 1) -> None:
        """Track inline comment anchor requests and sync open Review Comments dialogs without hijacking."""
        self._last_comment_request = (str(quote or ""), max(1, int(line_no or 1)))
        for dlg in list(getattr(self, "_open_v130_dialogs", [])):
            try:
                if hasattr(dlg, "txt_comment_quote") and quote:
                    dlg.txt_comment_quote.setText(str(quote))
                if hasattr(dlg, "refresh_lists"):
                    dlg.refresh_lists()
            except RuntimeError as exc:
                log_suppressed(_logger, "Skipped closed ReviewCommentsDialog on comment request", exc)

    def _on_binder_collection_signal(self, rule: str) -> None:
        """Propagate Binder collection filter changes to Corkboard and Outliner planning views."""
        clean = str(rule or "all").strip() or "all"
        self._active_collection_rule = clean
        low = clean.lower()
        corkboard = getattr(self, "corkboard", None)
        if corkboard is not None and hasattr(corkboard, "set_filters"):
            if low == "all":
                corkboard.set_filters(status="All Statuses", label="All Labels")
            elif low.startswith("status:"):
                corkboard.set_filters(status=clean.split(":", 1)[1].strip(), label="All Labels")
            elif low.startswith("label:"):
                corkboard.set_filters(status="All Statuses", label=clean.split(":", 1)[1].strip())
        outliner = getattr(self, "outliner", None)
        if outliner is not None and hasattr(outliner, "set_filters"):
            if low == "all":
                outliner.set_filters(status="All Statuses", label="All Labels")
            elif low.startswith("status:"):
                outliner.set_filters(status=clean.split(":", 1)[1].strip(), label="All Labels")
            elif low.startswith("label:"):
                outliner.set_filters(status="All Statuses", label=clean.split(":", 1)[1].strip())

    def _insert_plot_to_active_editor(self, md_snippet: str, latex_snippet: str) -> str:
        """
        Unified single-shot Data Studio plot insertion handler.
        Inserts the LaTeX snippet when the active write editor is LaTeX, or the Markdown
        snippet when the active write editor is Markdown / Word / Scrivenings — NEVER
        duplicating insertions and NEVER hijacking the user's currently active tab!
        """
        curr = self.tabs.currentWidget() if hasattr(self, "tabs") and hasattr(self.tabs, "currentWidget") else None
        last_write = getattr(self, "_workspace_last_tab", {}).get("write")
        doc_mode = self._get_doc_editor_mode(self.active_doc_id)

        use_latex = (
            curr is getattr(self, "latex_editor_tab", None)
            or (
                curr not in (
                    getattr(self, "editor_tab", None),
                    getattr(self, "docx_tab", None),
                    getattr(self, "scrivenings_tab", None),
                )
                and (last_write is getattr(self, "latex_editor_tab", None) or doc_mode == "latex")
            )
        )

        if use_latex and getattr(self, "latex_editor_tab", None) is not None:
            snippet = str(latex_snippet or md_snippet or "")
            if snippet:
                self.latex_editor_tab.insert_text_at_cursor(snippet)
                self._on_latex_text_changed()
            return "latex"

        snippet = str(md_snippet or latex_snippet or "")
        if curr is getattr(self, "docx_tab", None) and self._has_external_docx_filepath(self.docx_tab):
            if snippet:
                if hasattr(self.docx_tab, "editor") and hasattr(self.docx_tab.editor, "textCursor"):
                    self.docx_tab.editor.textCursor().insertText(snippet)
                elif hasattr(self.docx_tab, "insert_text_at_cursor"):
                    self.docx_tab.insert_text_at_cursor(snippet)
            return "docx"

        if getattr(self, "editor_tab", None) is not None and snippet:
            self.editor_tab.insert_text_at_cursor(snippet)
            self._on_editor_text_changed()
        return "markdown"

    # ------------------------------------------------------------------
    # Cross-Editor Template Library, Table/Figure Snippets & Scaffolding
    # ------------------------------------------------------------------

    def _resolve_template_target_mode(self, explicit_mode: Optional[str] = None) -> str:
        """Return 'latex' when the active write target is LaTeX, else 'markdown'."""
        if explicit_mode is not None:
            return "latex" if str(explicit_mode).strip().lower() == "latex" else "markdown"
        curr = self.tabs.currentWidget() if hasattr(self, "tabs") and hasattr(self.tabs, "currentWidget") else None
        latex_tab = getattr(self, "latex_editor_tab", None)
        if curr is latex_tab and latex_tab is not None:
            return "latex"
        write_non_latex = (
            getattr(self, "editor_tab", None),
            getattr(self, "docx_tab", None),
            getattr(self, "scrivenings_tab", None),
        )
        if curr not in write_non_latex:
            last_write = getattr(self, "_workspace_last_tab", {}).get("write")
            doc_mode = (
                self._get_doc_editor_mode(self.active_doc_id)
                if hasattr(self, "_get_doc_editor_mode")
                else "markdown"
            )
            if last_write is latex_tab or doc_mode == "latex":
                return "latex"
        return "markdown"

    def show_template_gallery(
        self,
        initial_tab: int = 0,
        *,
        exec_dialog: bool = True,
    ) -> TemplateGalleryDialog:
        """Open the 3-tab Cross-Editor Template Library (Documents, Tables & Figures)."""
        default_fmt = self._resolve_template_target_mode()
        dlg = TemplateGalleryDialog(
            initial_tab=initial_tab,
            default_format=default_fmt,
            dark=bool(getattr(self, "is_dark_theme", False)),
            mode=getattr(self, "theme_mode", "light"),
            parent=self,
        )
        self._last_template_gallery_dialog = dlg

        if exec_dialog and PYQT_AVAILABLE and hasattr(dlg, "exec"):
            res = dlg.exec()
            accepted_code = getattr(getattr(QDialog, "DialogCode", None), "Accepted", 1)
            if res == accepted_code and dlg.selected_template_id:
                action = str(dlg.selected_action or "").strip().lower()
                if action == "apply":
                    self.apply_document_template(dlg.selected_template_id)
                elif action == "new_project":
                    self.create_project_from_template(dlg.selected_template_id)
                elif action == "insert_table":
                    self.insert_snippet_template(
                        "table",
                        dlg.selected_template_id,
                        fmt=dlg.selected_format,
                    )
                elif action == "insert_figure":
                    self.insert_snippet_template(
                        "figure",
                        dlg.selected_template_id,
                        fmt=dlg.selected_format,
                    )
        return dlg

    def apply_document_template(
        self,
        template_id: str,
        *,
        mode: Optional[str] = None,
    ) -> bool:
        """
        Apply a unified `TemplateLibrary` document template to the active document
        in the appropriate mode (`latex` or `markdown`) and force 5-way sync across
        Markdown, LaTeX, Word, Scrivenings, Split Pane & Live Preview.
        """
        tmpl = TemplateLibrary.get_template(str(template_id or "").strip())
        if tmpl is None:
            return False

        target_mode = self._resolve_template_target_mode(explicit_mode=mode)
        content = TemplateLibrary.render_for_editor(tmpl.id, editor_mode=target_mode)
        if not content:
            return False

        # Ensure an active document target exists when a project is open
        if self.project and (not self.active_doc_id or self.active_doc_id not in self.project.items):
            next_id = self._find_next_available_doc_id()
            if next_id is None:
                folder_id = self._get_default_manuscript_folder_id()
                created = self.project.add_item(tmpl.name, item_type="text", parent_id=folder_id)
                next_id = created.id
                if hasattr(self, "binder") and self.binder is not None:
                    self.binder.load_project(self.project)
            self.active_doc_id = next_id

        # Cancel any stale debounced write for the active document before replacing content
        if self._pending_save_doc_id == self.active_doc_id:
            tmr = getattr(self, "save_debounce_timer", None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
            self._pending_save_doc_id = None
            self._pending_save_text = None
            self._pending_save_from_scrivenings = False

        if self.active_doc_id:
            self._doc_editor_modes[self.active_doc_id] = target_mode
            if target_mode == "markdown":
                self._doc_latex_envelopes.pop(self.active_doc_id, None)
            if self._docx_dirty_doc_id == self.active_doc_id:
                self._docx_dirty_doc_id = None
            self._docx_latest_text.pop(self.active_doc_id, None)

        # Populate primary surface under re-entrancy guard, then force 5-way synchronization
        self._syncing_document_views = True
        try:
            if target_mode == "latex":
                latex_tab = getattr(self, "latex_editor_tab", None)
                if latex_tab is not None and hasattr(latex_tab, "set_text"):
                    latex_tab.set_text(content)
            else:
                editor_tab = getattr(self, "editor_tab", None)
                if editor_tab is not None and hasattr(editor_tab, "set_text"):
                    editor_tab.set_text(content)
        finally:
            self._syncing_document_views = False

        if self.active_doc_id:
            self.sync_all_document_views(
                source=target_mode,
                text=content,
                doc_id=self.active_doc_id,
                force=True,
            )
            if self.project and self.active_doc_id in self.project.items:
                self._save_project_text(self.active_doc_id, content)
        else:
            # No project bound yet — keep editor views aligned anyway
            md_text = self._document_to_markdown(content)
            tex_text = self._document_to_latex(content, title=tmpl.name)
            self._syncing_document_views = True
            try:
                if target_mode != "markdown" and getattr(self, "editor_tab", None) is not None:
                    self.editor_tab.set_text(md_text)
                if target_mode != "latex" and getattr(self, "latex_editor_tab", None) is not None:
                    self.latex_editor_tab.set_text(tex_text)
                docx_tab = getattr(self, "docx_tab", None)
                if docx_tab is not None and not self._has_external_docx_filepath(docx_tab):
                    if hasattr(docx_tab, "set_document_text"):
                        docx_tab.set_document_text(md_text, title=tmpl.name, binder_item_id=None)
            finally:
                self._syncing_document_views = False

        self._mark_modified()
        if hasattr(self, "_update_document_stats_chip"):
            self._update_document_stats_chip(content)
        if hasattr(self, "update_session_goal_chip"):
            self.update_session_goal_chip()
        if hasattr(self, "status_lbl") and self.status_lbl is not None:
            t = get_theme_tokens(self.is_dark_theme, mode=self.theme_mode)
            self.status_lbl.setText(f"● Applied template: {tmpl.name}")
            if hasattr(self.status_lbl, "setStyleSheet"):
                self.status_lbl.setStyleSheet(f"color: {t['success']}; font-weight: 600; padding: 0 10px;")
        return True

    def insert_snippet_template(
        self,
        kind: str,
        template_id: str,
        *,
        fmt: Optional[str] = None,
    ) -> str:
        """Insert a publication Table or Figure template snippet into the active editor and sync views."""
        kind_norm = str(kind or "").strip().lower()
        tid = str(template_id or "").strip()
        if kind_norm not in ("table", "figure") or not tid:
            return ""

        resolved_fmt = (
            "latex"
            if (
                (fmt is not None and str(fmt).strip().lower() == "latex")
                or (fmt is None and self._resolve_template_target_mode() == "latex")
            )
            else "markdown"
        )

        if kind_norm == "table":
            snippet = TableTemplateGallery.get_template(tid, fmt=resolved_fmt)
        else:
            snippet = FigureTemplateGallery.get_template(tid, fmt=resolved_fmt)

        if not snippet:
            return ""

        if resolved_fmt == "latex" and getattr(self, "latex_editor_tab", None) is not None:
            self.latex_editor_tab.insert_text_at_cursor(f"\n{snippet}\n")
            if hasattr(self, "_on_latex_text_changed"):
                self._on_latex_text_changed()
            return snippet

        curr = self.tabs.currentWidget() if hasattr(self, "tabs") and hasattr(self.tabs, "currentWidget") else None
        docx_tab = getattr(self, "docx_tab", None)
        if curr is docx_tab and docx_tab is not None and self._has_external_docx_filepath(docx_tab):
            inserted = False
            if kind_norm == "table" and hasattr(docx_tab, "insert_table_template"):
                inserted = bool(docx_tab.insert_table_template(tid))
            elif kind_norm == "figure" and hasattr(docx_tab, "insert_figure_template"):
                inserted = bool(docx_tab.insert_figure_template(tid))
            if not inserted and hasattr(docx_tab, "insert_text_at_cursor"):
                docx_tab.insert_text_at_cursor(f"\n{snippet}\n")
            return snippet

        editor_tab = getattr(self, "editor_tab", None)
        if editor_tab is not None:
            inserted = False
            if kind_norm == "table" and hasattr(editor_tab, "insert_table_template"):
                inserted = bool(editor_tab.insert_table_template(tid))
            elif kind_norm == "figure" and hasattr(editor_tab, "insert_figure_template"):
                inserted = bool(editor_tab.insert_figure_template(tid))
            if not inserted:
                editor_tab.insert_text_at_cursor(f"\n{snippet}\n")
            if self.active_doc_id:
                updated = editor_tab.get_text()
                self._doc_editor_modes[self.active_doc_id] = "markdown"
                self.sync_all_document_views(
                    source="markdown",
                    text=updated,
                    doc_id=self.active_doc_id,
                    force=True,
                )
                self._pending_save_doc_id = self.active_doc_id
                self._pending_save_text = updated
                self._pending_save_from_scrivenings = False
                if hasattr(self, "_update_document_stats_chip"):
                    self._update_document_stats_chip(updated)
            self._mark_modified()
        return snippet

    @classmethod
    def _allocate_template_project_dir(cls, base_dir: str, title: str) -> str:
        """Choose a safe, non-conflicting directory for scaffolding a new project from a template."""
        clean_base = os.path.abspath(os.path.expanduser(str(base_dir or "").strip()))
        # Use clean_base directly only if it does not exist yet or is completely empty
        if not os.path.exists(clean_base):
            return clean_base
        try:
            entries = os.listdir(clean_base)
        except OSError as exc:
            log_suppressed(_logger, f"Could not inspect candidate project dir '{clean_base}'", exc)
            entries = ["_occupied"]
        if not entries:
            return clean_base

        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "New_Manuscript").strip()).strip("._-")
        slug = slug[:48] or "New_Manuscript"
        candidate = os.path.join(clean_base, slug)
        suffix = 2
        while os.path.exists(candidate):
            candidate = os.path.join(clean_base, f"{slug}_{suffix}")
            suffix += 1
        return candidate

    def create_project_from_template(
        self,
        template_id: str,
        *,
        directory: Optional[str] = None,
        title: Optional[str] = None,
    ) -> bool:
        """Scaffold a new Multi-Writer project from any `TemplateLibrary` ID in a safe unique directory."""
        tid = str(template_id or "").strip()
        tmpl = TemplateLibrary.get_template(tid)
        default_title = (title or (tmpl.name if tmpl else "New Manuscript")).strip() or "New Manuscript"

        chosen_dir = directory
        chosen_title = default_title
        if chosen_dir is None:
            chosen_dir = QFileDialog.getExistingDirectory(
                self,
                f"Select Parent Directory for New '{default_title}' Project",
            )
            if not chosen_dir:
                return False
            if title is None:
                entered, ok = QInputDialog.getText(
                    self,
                    "New Project From Template",
                    "Manuscript Title:",
                    text=default_title,
                )
                if not ok or not str(entered or "").strip():
                    return False
                chosen_title = str(entered).strip()

        target_dir = self._allocate_template_project_dir(chosen_dir, chosen_title)
        return bool(self.create_new_project(target_dir, title=chosen_title, template=tid))
