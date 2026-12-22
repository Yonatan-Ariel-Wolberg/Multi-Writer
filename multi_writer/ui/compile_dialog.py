"""
Multi-Writer — Multi-Format Manuscript Compiler & Parity Export Dialog
======================================================================
Module:       multi_writer.ui.compile_dialog
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re); multi_writer.core/export/editors; optional PySide6 via qt_compat

Purpose:
    Assembles selected Binder chapters in exact Binder order and compiles them
    into Word (`.docx`), Overleaf `.zip`, Dual-Engine Parity (`.zip` + audited
    `.docx`), LaTeX (`.tex`), EPUB 3, Fountain Screenplay PDF, Beamer, offline
    Reveal.js HTML, Typst, Markdown, or standalone HTML.

Key Invariants & Design Notes:
    - Keeps Quarto `{python}` / `{r}` executable code-chunk evaluation strictly
      opt-in (`allow_execute=False` by default) to guarantee air-gap safety.
    - Uses `multi_writer.ui.qt_compat` (PySide6-first LGPLv3) with headless
      stubs so export assembly and dialog controls stay testable offscreen.
"""

import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.project import MultiWriterProject, BinderItem
from ..export.exporter import ManuscriptExporter
from ..export.epub_fountain import Epub3Exporter, FountainParser, FountainExporter
from ..export.quarto_slides import execute_code_chunks, SlideDeckExporter, TypstExporter
from ..editors.live_preview import PreviewRenderer
from .theme import get_theme_tokens
from multi_writer.ui.qt_compat import (
    QtWidgets,
    QtCore,
    QtGui,
    Signal,
    pyqtSignal,
    Slot,
    pyqtSlot,
    QT_AVAILABLE,
    PYQT_AVAILABLE,
    WEBENGINE_AVAILABLE,
    can_use_webengine,
)

if QT_AVAILABLE:
    QDialog = QtWidgets.QDialog
    QVBoxLayout = QtWidgets.QVBoxLayout
    QHBoxLayout = QtWidgets.QHBoxLayout
    QLabel = QtWidgets.QLabel
    QListWidget = QtWidgets.QListWidget
    QListWidgetItem = QtWidgets.QListWidgetItem
    QComboBox = QtWidgets.QComboBox
    QLineEdit = QtWidgets.QLineEdit
    QPushButton = QtWidgets.QPushButton
    QPlainTextEdit = QtWidgets.QPlainTextEdit
    QFileDialog = QtWidgets.QFileDialog
    QCheckBox = QtWidgets.QCheckBox
    Qt = QtCore.Qt
else:
    class _HeadlessWidget:
        def __init__(self, *a, **k):
            self._title = ""
            self._stylesheet = ""
            self._props: Dict[str, Any] = {}
            self._tooltip = ""

        def setWindowTitle(self, t: str):
            self._title = str(t)

        def resize(self, *a):
            pass

        def setProperty(self, name: str, val: Any):
            self._props[name] = val

        def setStyleSheet(self, ss: str):
            self._stylesheet = str(ss)

        def styleSheet(self) -> str:
            return self._stylesheet

        def setToolTip(self, tip: str):
            self._tooltip = str(tip)

        def toolTip(self) -> str:
            return self._tooltip

        def setContentsMargins(self, *a):
            pass

        def setSpacing(self, *a):
            pass

        def addWidget(self, *a, **k):
            pass

        def addLayout(self, *a, **k):
            pass

        def addStretch(self, *a):
            pass

        def close(self):
            pass

        def exec(self):
            return 0

    class QDialog(_HeadlessWidget):
        pass

    class QVBoxLayout(_HeadlessWidget):
        pass

    class QHBoxLayout(_HeadlessWidget):
        pass

    class QLabel(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

    class QListWidgetItem:
        def __init__(self, text: str = ""):
            self._text = str(text)
            self._data: Dict[Any, Any] = {}
            self._flags = 0
            self._check_state = Qt.CheckState.Unchecked

        def text(self) -> str:
            return self._text

        def setData(self, role: Any, val: Any):
            self._data[role] = val

        def data(self, role: Any) -> Any:
            return self._data.get(role)

        def flags(self) -> int:
            return self._flags

        def setFlags(self, f: int):
            self._flags = int(f)

        def setCheckState(self, state: Any):
            self._check_state = state

        def checkState(self) -> Any:
            return self._check_state

    class QListWidget(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._items: List[QListWidgetItem] = []

        def clear(self):
            self._items.clear()

        def addItem(self, item: Any):
            if isinstance(item, str):
                item = QListWidgetItem(item)
            self._items.append(item)

        def count(self) -> int:
            return len(self._items)

        def item(self, row: int) -> Optional[QListWidgetItem]:
            if 0 <= row < len(self._items):
                return self._items[row]
            return None

    class QComboBox(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._entries: List[Tuple[str, Any]] = []
            self._idx = -1
            self.currentIndexChanged = Signal()

        def addItem(self, label: str, userData: Any = None):
            self._entries.append((str(label), userData))
            if self._idx == -1:
                self._idx = 0

        def count(self) -> int:
            return len(self._entries)

        def currentIndex(self) -> int:
            return self._idx

        def setCurrentIndex(self, idx: int):
            if 0 <= idx < len(self._entries):
                self._idx = idx
                self.currentIndexChanged.emit(idx)

        def currentData(self) -> Any:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][1]
            return None

        def currentText(self) -> str:
            if 0 <= self._idx < len(self._entries):
                return self._entries[self._idx][0]
            return ""

        def itemData(self, idx: int) -> Any:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][1]
            return None

        def itemText(self, idx: int) -> str:
            if 0 <= idx < len(self._entries):
                return self._entries[idx][0]
            return ""

        def findData(self, val: Any) -> int:
            for i, (_lbl, d) in enumerate(self._entries):
                if d == val:
                    return i
            return -1

    class QLineEdit(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""

        def setText(self, text: str):
            self._text = str(text)

        def text(self) -> str:
            return self._text

        def setPlaceholderText(self, *a):
            pass

    class QPushButton(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self.clicked = Signal()

        def click(self):
            self.clicked.emit(False)

    class QCheckBox(_HeadlessWidget):
        def __init__(self, text: str = "", *a, **k):
            super().__init__(*a, **k)
            self._text = str(text)
            self._checked = False
            self.toggled = Signal()
            self.stateChanged = Signal()

        def text(self) -> str:
            return self._text

        def isChecked(self) -> bool:
            return self._checked

        def setChecked(self, val: bool):
            new_val = bool(val)
            changed = new_val != self._checked
            self._checked = new_val
            if changed:
                self.toggled.emit(self._checked)
                self.stateChanged.emit(2 if self._checked else 0)

    class QPlainTextEdit(_HeadlessWidget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._text = ""

        def setReadOnly(self, *a):
            pass

        def setPlainText(self, text: str):
            self._text = str(text)

        def toPlainText(self) -> str:
            return self._text

        def setMaximumHeight(self, *a):
            pass

    class QFileDialog:
        @staticmethod
        def getSaveFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getExistingDirectory(*a, **k):
            return ""

    class Qt:
        class ItemDataRole:
            UserRole = 256

        class ItemFlag:
            ItemIsUserCheckable = 16
            ItemIsEnabled = 32
            ItemIsSelectable = 1

        class CheckState:
            Unchecked = 0
            Checked = 2


# ==============================================================================
# Pure-Python Manuscript Assembly & Multi-Format Compiler
# ==============================================================================

COMPILE_FORMATS: List[Tuple[str, str, str]] = [
    ("Word Document (.docx)", "docx", ".docx"),
    ("Overleaf LaTeX Package (.zip)", "overleaf_zip", ".zip"),
    ("Dual-Engine Parity (Overleaf .zip + Audited .docx)", "dual_parity", ""),
    ("LaTeX Source (.tex)", "latex", ".tex"),
    ("EPUB 3 Book (.epub)", "epub", ".epub"),
    ("Fountain Screenplay PDF (.pdf)", "fountain_pdf", ".pdf"),
    ("LaTeX Beamer Slides (.tex)", "beamer", ".tex"),
    ("Reveal.js Offline HTML Slides (.html)", "reveal_html", ".html"),
    ("Typst Document (.typ)", "typst", ".typ"),
    ("Markdown Manuscript (.md)", "markdown", ".md"),
    ("Standalone HTML (.html)", "html", ".html"),
]

_FORMAT_ALIASES = {
    "docx": "docx",
    "word": "docx",
    "latex": "latex",
    "tex": "latex",
    "overleaf_zip": "overleaf_zip",
    "overleaf": "overleaf_zip",
    "zip": "overleaf_zip",
    "epub": "epub",
    "epub3": "epub",
    "epub_3": "epub",
    "fountain_pdf": "fountain_pdf",
    "fountain": "fountain_pdf",
    "screenplay": "fountain_pdf",
    "screenplay_pdf": "fountain_pdf",
    "beamer": "beamer",
    "beamer_slides": "beamer",
    "latex_beamer": "beamer",
    "reveal_html": "reveal_html",
    "reveal": "reveal_html",
    "revealjs": "reveal_html",
    "reveal_slides": "reveal_html",
    "typst": "typst",
    "typ": "typst",
    "markdown": "markdown",
    "md": "markdown",
    "html": "html",
    "dual_parity": "dual_parity",
    "dual": "dual_parity",
}


def get_manuscript_compile_items(project: MultiWriterProject) -> List[BinderItem]:
    """Return all non-trash manuscript 'text' items in exact Binder DFS order."""
    if not project or not getattr(project, "items", None):
        return []

    trash_id = project.get_trash_folder_id() if hasattr(project, "get_trash_folder_id") else None
    result: List[BinderItem] = []
    visited = set()

    def _walk(item_id: str) -> None:
        if item_id in visited or item_id not in project.items:
            return
        item = project.items[item_id]
        if item.type == "trash" or (trash_id and item_id == trash_id):
            visited.add(item_id)
            return
        if trash_id and hasattr(project, "is_descendant") and project.is_descendant(trash_id, item_id):
            visited.add(item_id)
            return
        visited.add(item_id)
        if item.type == "text":
            result.append(item)
        for child_id in getattr(item, "children", []):
            _walk(child_id)

    for root_id in getattr(project, "root_item_ids", []):
        _walk(root_id)
    for item_id in list(project.items.keys()):
        if item_id not in visited:
            _walk(item_id)

    return result


def assemble_manuscript(
    project: MultiWriterProject,
    selected_item_ids: Sequence[str],
    *,
    separator: str = "\n\n",
) -> str:
    """Assemble selected Binder items into one continuous manuscript string."""
    if not project or not selected_item_ids:
        return ""

    chunks: List[str] = []
    for item_id in selected_item_ids:
        if item_id not in project.items:
            continue
        raw = project.get_text(item_id) or ""
        cleaned = raw.strip()
        if cleaned:
            chunks.append(cleaned)
    return separator.join(chunks)


def _safe_audit_openxml(docx_path: str) -> Dict[str, Any]:
    """Run ISO/IEC 29500 OpenXML compliance audit if available."""
    try:
        from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
        return audit_openxml_compliance(docx_path)
    except Exception as exc:
        return {"passed": False, "error": str(exc), "findings": [str(exc)]}


def compile_project(
    project: MultiWriterProject,
    selected_item_ids: Sequence[str],
    fmt: str,
    output_path: str,
    ref_manager: Any = None,
    *,
    execute_quarto_chunks: bool = False,
    quarto_work_dir: Optional[str] = None,
    epub_style: str = "classic",
    epub_drop_caps: bool = True,
    slide_theme: str = "dark",
    typst_compile_pdf: bool = False,
) -> Dict[str, Any]:
    """
    Compile selected Binder items into one of:
      'docx', 'latex', 'overleaf_zip', 'epub', 'fountain_pdf', 'beamer',
      'reveal_html', 'typst', 'markdown', 'html', or 'dual_parity'.
    Quarto `{python}`/`{r}` chunk execution is strictly OPT-IN (`execute_quarto_chunks=False`
    by default) and delegates to `execute_code_chunks(..., allow_execute=...)`.
    Returns a structured status & audit report dictionary.
    """
    fmt_key = _FORMAT_ALIASES.get((fmt or "").strip().lower())
    if not fmt_key:
        raise ValueError(f"Unsupported compile format: {fmt!r}")
    if not output_path or not str(output_path).strip():
        raise ValueError("Output path must not be empty.")

    valid_ids = [iid for iid in selected_item_ids if project and iid in project.items]
    assembled = assemble_manuscript(project, valid_ids)
    title = (getattr(project, "title", None) or "Manuscript") if project else "Manuscript"
    author = (getattr(project, "author", None) or "Author") if project else "Author"

    abs_out = os.path.abspath(os.path.expanduser(str(output_path)))
    parent_dir = os.path.dirname(abs_out)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    # Opt-in Quarto {python}/{r} executable code-chunk pre-pass (STRICTLY allow_execute=False by default!)
    allow_exec = bool(execute_quarto_chunks)
    chunk_work = quarto_work_dir or (os.path.join(parent_dir or os.getcwd(), "_quarto_chunks") if allow_exec else None)
    chunk_res = execute_code_chunks(assembled, allow_execute=allow_exec, work_dir=chunk_work)
    if allow_exec and chunk_res.executed:
        assembled = chunk_res.markdown

    quarto_meta: Dict[str, Any] = {
        "quarto_chunks_executed": bool(chunk_res.executed),
        "quarto_chunks_blocked": bool(chunk_res.blocked),
        "quarto_chunk_count": len(chunk_res.chunks),
        "quarto_figures": list(chunk_res.figures),
    }

    word_count = len(assembled.split()) if assembled else 0

    refs_dict = None
    if ref_manager is not None and getattr(ref_manager, "references", None):
        refs_dict = {
            k: f"{v.authors_display} ({v.year}) {v.title}"
            for k, v in ref_manager.references.items()
        }

    is_latex_doc = (r"\documentclass" in assembled and r"\begin{document}" in assembled)

    if fmt_key == "markdown":
        content_md = ManuscriptExporter.import_latex(assembled).get("content", assembled) if is_latex_doc else assembled
        ManuscriptExporter.export_markdown(content_md, abs_out)
        return {
            **quarto_meta,
            "format": "markdown",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Markdown: {abs_out}",
        }

    if fmt_key == "html":
        content_md = ManuscriptExporter.import_latex(assembled).get("content", assembled) if is_latex_doc else assembled
        rendered_html = PreviewRenderer.render(
            content_md,
            title=title,
            references=refs_dict,
            dark_mode=False,
        )
        with open(abs_out, "w", encoding="utf-8") as fh:
            fh.write(rendered_html)
        return {
            **quarto_meta,
            "format": "html",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to HTML: {abs_out}",
        }

    if fmt_key == "epub":
        chapters_payload: List[Dict[str, str]] = []
        if allow_exec and chunk_res.executed:
            for iid in valid_ids:
                item = project.items[iid]
                raw_ch = (project.get_text(iid) or "").strip()
                if raw_ch:
                    ch_chunk = execute_code_chunks(raw_ch, allow_execute=True, work_dir=chunk_work)
                    chapters_payload.append({"title": item.title, "content": ch_chunk.markdown})
        else:
            for iid in valid_ids:
                item = project.items[iid]
                raw_ch = (project.get_text(iid) or "").strip()
                if raw_ch:
                    chapters_payload.append({"title": item.title, "content": raw_ch})
        epub_path = Epub3Exporter.export_epub(
            chapters_payload or assembled,
            abs_out,
            title=title,
            author=author,
            style=epub_style,
            drop_caps=epub_drop_caps,
        )
        return {
            **quarto_meta,
            "format": "epub",
            "output_path": epub_path,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(epub_path),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to EPUB 3 Book: {epub_path}",
        }

    if fmt_key == "fountain_pdf":
        fountain_doc = FountainParser.parse(assembled)
        if not fountain_doc.title_page.get("title"):
            fountain_doc.title_page["title"] = title
        if not (fountain_doc.title_page.get("author") or fountain_doc.title_page.get("authors")):
            fountain_doc.title_page["author"] = author
        pdf_out = FountainExporter.export_screenplay_pdf(
            fountain_doc,
            abs_out,
            include_title_page=True,
        )
        est_pages = FountainExporter.estimate_page_count(fountain_doc, include_title_page=True)
        return {
            **quarto_meta,
            "format": "fountain_pdf",
            "output_path": pdf_out,
            "estimated_pages": est_pages,
            "elements_count": len(fountain_doc.elements),
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(pdf_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words, ~{est_pages} pages) "
                f"to Fountain Screenplay PDF: {pdf_out}"
            ),
        }

    if fmt_key == "beamer":
        SlideDeckExporter.export_beamer(
            assembled,
            output_path=abs_out,
            title=title,
            author=author,
        )
        return {
            **quarto_meta,
            "format": "beamer",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to LaTeX Beamer Slides: {abs_out}",
        }

    if fmt_key == "reveal_html":
        SlideDeckExporter.export_reveal_html(
            assembled,
            output_path=abs_out,
            title=title,
            author=author,
            theme=slide_theme,
        )
        return {
            **quarto_meta,
            "format": "reveal_html",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) "
                f"to Reveal.js Offline HTML Slides: {abs_out}"
            ),
        }

    if fmt_key == "typst":
        content_md = ManuscriptExporter.import_latex(assembled).get("content", assembled) if is_latex_doc else assembled
        bib_rel: Optional[str] = None
        if ref_manager is not None and getattr(ref_manager, "references", None):
            try:
                bib_target = os.path.join(os.path.dirname(abs_out), "references.bib")
                ref_manager.export_bibtex(bib_target)
                bib_rel = "references.bib"
            except Exception:
                bib_rel = None
        typ_res = TypstExporter.export_typst(
            content_md,
            output_path=abs_out,
            title=title,
            author=author,
            bibliography=bib_rel,
            compile_pdf=typst_compile_pdf,
        )
        return {
            **quarto_meta,
            "format": "typst",
            "output_path": abs_out,
            "typ_path": typ_res.get("typ_path"),
            "pdf_path": typ_res.get("pdf_path"),
            "compiled_pdf": bool(typ_res.get("compiled", False)),
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Typst: {abs_out}",
        }

    if fmt_key == "latex":
        if is_latex_doc:
            with open(abs_out, "w", encoding="utf-8") as fh:
                fh.write(assembled)
            if ref_manager is not None and getattr(ref_manager, "references", None):
                try:
                    ref_manager.export_bibtex(os.path.join(os.path.dirname(abs_out), "references.bib"))
                except Exception:
                    pass
        else:
            ManuscriptExporter.export_latex(
                assembled, abs_out, title=title, author=author, ref_manager=ref_manager
            )
        return {
            **quarto_meta,
            "format": "latex",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to LaTeX: {abs_out}",
        }

    if fmt_key == "overleaf_zip":
        ManuscriptExporter.export_overleaf_package(
            assembled, abs_out, title=title, author=author, ref_manager=ref_manager
        )
        return {
            **quarto_meta,
            "format": "overleaf_zip",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "passed": os.path.isfile(abs_out),
            "summary": f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Overleaf ZIP: {abs_out}",
        }

    if fmt_key == "docx":
        if is_latex_doc:
            try:
                from multiwriter.compiler import compile_overleaf_docx
                import tempfile

                with tempfile.TemporaryDirectory(prefix="mw_compile_docx_") as tmp_dir:
                    tex_p = os.path.join(tmp_dir, "main.tex")
                    with open(tex_p, "w", encoding="utf-8") as fh:
                        fh.write(assembled)
                    bib_p = None
                    if ref_manager is not None and getattr(ref_manager, "references", None):
                        bib_p = os.path.join(tmp_dir, "references.bib")
                        try:
                            ref_manager.export_bibtex(bib_p)
                        except Exception:
                            bib_p = None
                    compile_overleaf_docx(tex_p, abs_out, extra_bib=bib_p, title_override=title)
            except Exception:
                md_fallback = ManuscriptExporter.import_latex(assembled).get("content", assembled)
                ManuscriptExporter.export_docx(md_fallback, abs_out, title=title, author=author)
        else:
            ManuscriptExporter.export_docx(assembled, abs_out, title=title, author=author)

        openxml_audit = _safe_audit_openxml(abs_out) if os.path.isfile(abs_out) else {"passed": False}
        return {
            **quarto_meta,
            "format": "docx",
            "output_path": abs_out,
            "items_compiled": len(valid_ids),
            "words": word_count,
            "openxml_audit": openxml_audit,
            "passed": os.path.isfile(abs_out),
            "summary": (
                f"Compiled {len(valid_ids)} section(s) ({word_count:,} words) to Word (.docx): {abs_out}\n"
                f"OpenXML Compliance: {'PASS' if openxml_audit.get('passed') else 'CHECK FINDINGS'}"
            ),
        }

    # --- Dual-Engine Parity Export (Overleaf .zip + Native OpenXML .docx + Audit) ---
    ext = os.path.splitext(abs_out)[1].lower()
    if ext in (".zip", ".docx", ".pdf", ".tex"):
        out_dir = os.path.dirname(abs_out) or os.getcwd()
        stem = os.path.splitext(os.path.basename(abs_out))[0] or "manuscript"
    else:
        out_dir = abs_out
        stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", title).strip("_") or "manuscript"

    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"{stem}_overleaf.zip")
    docx_path = os.path.join(out_dir, f"{stem}.docx")

    ManuscriptExporter.export_overleaf_package(
        assembled, zip_path, title=title, author=author, ref_manager=ref_manager
    )

    dual_report: Dict[str, Any] = {}
    openxml_audit: Dict[str, Any] = {}
    pdf_path: Optional[str] = None
    used_dual_engine = False

    try:
        from multiwriter.compiler import dual_compile_and_certify

        dual_report = dual_compile_and_certify(zip_path, out_dir, stem=stem)
        openxml_audit = dual_report.get("openxml_audit", {})
        if dual_report.get("pdf_compile", {}).get("passed"):
            pdf_path = dual_report["pdf_compile"].get("pdf_path")
        used_dual_engine = True
    except Exception as exc:
        dual_report = {"fallback_reason": str(exc)}

    if not os.path.isfile(docx_path):
        md_fallback = ManuscriptExporter.import_latex(assembled).get("content", assembled) if is_latex_doc else assembled
        ManuscriptExporter.export_docx(md_fallback, docx_path, title=title, author=author)
        openxml_audit = _safe_audit_openxml(docx_path)
    elif not openxml_audit:
        openxml_audit = _safe_audit_openxml(docx_path)

    ooxml_passed = bool(openxml_audit.get("passed", False))
    findings = openxml_audit.get("findings") or openxml_audit.get("violations") or []
    summary_lines = [
        f"Dual-Engine Parity Export complete ({len(valid_ids)} section(s), {word_count:,} words):",
        f"  • Overleaf Package: {zip_path}",
        f"  • Native Word (.docx): {docx_path}",
    ]
    if pdf_path and os.path.isfile(pdf_path):
        summary_lines.append(f"  • Overleaf PDF: {pdf_path}")
    else:
        summary_lines.append("  • Overleaf PDF: Skipped (local pdflatex/latexmk not available; Overleaf .zip ready)")
    summary_lines.append(
        f"  • ISO/IEC 29500 OpenXML Audit: {'PASS' if ooxml_passed else f'ISSUES ({len(findings)})'}"
    )

    return {
        **quarto_meta,
        "format": "dual_parity",
        "output_path": out_dir,
        "overleaf_zip": zip_path,
        "docx_path": docx_path,
        "pdf_path": pdf_path,
        "used_dual_engine": used_dual_engine,
        "openxml_audit": openxml_audit,
        "dual_report": dual_report,
        "items_compiled": len(valid_ids),
        "words": word_count,
        "passed": bool(os.path.isfile(zip_path) and os.path.isfile(docx_path)),
        "summary": "\n".join(summary_lines),
    }


# ==============================================================================
# Compile & Dual-Engine Export Dialog
# ==============================================================================


class CompileDialog(QDialog):
    """Interactive Manuscript Compiler & Dual-Engine Parity Export Dialog."""

    def __init__(
        self,
        project: Optional[MultiWriterProject] = None,
        ref_manager: Any = None,
        parent: Any = None,
    ):
        super().__init__(parent)
        self.project: Optional[MultiWriterProject] = project
        self.ref_manager: Any = ref_manager
        self.last_result: Optional[Dict[str, Any]] = None
        self._is_dark_theme: bool = True

        self.setWindowTitle("Compile & Dual-Engine Export")
        self.resize(680, 560)
        self._init_ui()
        self._populate_chapters()
        self._suggest_default_output()
        self.apply_theme(dark=True)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        # Header & Select All / None
        hdr = QHBoxLayout()
        self.lbl_chapters = QLabel("<b>Manuscript Sections (Binder Order):</b>")
        hdr.addWidget(self.lbl_chapters)
        hdr.addStretch(1)

        self.btn_select_all = QPushButton("Select All")
        self.btn_select_all.setProperty("variant", "subtle")
        self.btn_select_all.clicked.connect(lambda: self._set_all_checked(True))
        hdr.addWidget(self.btn_select_all)

        self.btn_select_none = QPushButton("Select None")
        self.btn_select_none.setProperty("variant", "subtle")
        self.btn_select_none.clicked.connect(lambda: self._set_all_checked(False))
        hdr.addWidget(self.btn_select_none)

        layout.addLayout(hdr)

        self.chapter_list = QListWidget()
        layout.addWidget(self.chapter_list, 1)

        # Format selector
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(8)
        fmt_row.addWidget(QLabel("Export Format:"))
        self.cb_format = QComboBox()
        for label, key, _ext in COMPILE_FORMATS:
            self.cb_format.addItem(label, key)
        self.cb_format.currentIndexChanged.connect(lambda _idx=0: self._suggest_default_output())
        fmt_row.addWidget(self.cb_format, 1)
        layout.addLayout(fmt_row)

        # Output path picker
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        out_row.addWidget(QLabel("Output Path:"))
        self.txt_output = QLineEdit()
        self.txt_output.setPlaceholderText("Choose destination file or directory...")
        out_row.addWidget(self.txt_output, 1)

        self.btn_browse = QPushButton("Browse...")
        self.btn_browse.clicked.connect(self._browse_output)
        out_row.addWidget(self.btn_browse)
        layout.addLayout(out_row)

        # Strictly Opt-In Quarto {python}/{r} Code-Chunk Execution Toggle (Default: False!)
        self.chk_execute_quarto = QCheckBox("Execute Quarto {python}/{r} code chunks before compile")
        self.chk_execute_quarto.setChecked(False)
        self.chk_execute_quarto.setToolTip(
            "Disabled by default for air-gapped safety. Check ONLY to run fenced {python}/{r} "
            "Quarto code chunks locally before exporting."
        )
        layout.addWidget(self.chk_execute_quarto)

        # Live status & OpenXML audit summary
        self.lbl_status_hdr = QLabel("<b>Compile & Compliance Report:</b>")
        layout.addWidget(self.lbl_status_hdr)

        self.txt_status = QPlainTextEdit()
        self.txt_status.setReadOnly(True)
        self.txt_status.setMaximumHeight(130)
        self.txt_status.setPlainText("Ready to compile selected manuscript chapters.")
        layout.addWidget(self.txt_status)

        # Action row
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_compile = QPushButton("Compile Manuscript")
        self.btn_compile.setProperty("variant", "primary")
        self.btn_compile.clicked.connect(lambda: self.run_compile())
        btn_row.addWidget(self.btn_compile)

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.close)
        btn_row.addWidget(self.btn_close)

        layout.addLayout(btn_row)

    def _populate_chapters(self) -> None:
        self.chapter_list.clear()
        if not self.project:
            return
        for item in get_manuscript_compile_items(self.project):
            words = len((self.project.get_text(item.id) or "").split())
            suffix = " [unused]" if item.is_unused else ""
            li = QListWidgetItem(f"{item.title} ({words:,} words){suffix}")
            li.setData(Qt.ItemDataRole.UserRole, item.id)
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(
                Qt.CheckState.Unchecked if item.is_unused else Qt.CheckState.Checked
            )
            self.chapter_list.addItem(li)

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.chapter_list.count()):
            li = self.chapter_list.item(i)
            if li is not None:
                li.setCheckState(state)

    def _suggest_default_output(self) -> None:
        if not self.project:
            return
        safe_title = re.sub(r"[^A-Za-z0-9_\-]+", "_", self.project.title or "manuscript").strip("_") or "manuscript"
        fmt_key = self.get_selected_format()
        ext_map = {key: ext for _lbl, key, ext in COMPILE_FORMATS}
        ext = ext_map.get(fmt_key, ".docx")
        base_dir = os.path.join(self.project.root_dir, "exports")
        if fmt_key == "dual_parity":
            self.txt_output.setText(os.path.join(base_dir, f"{safe_title}_dual_parity"))
        else:
            self.txt_output.setText(os.path.join(base_dir, f"{safe_title}{ext}"))

    def _browse_output(self) -> None:
        fmt_key = self.get_selected_format()
        if fmt_key == "dual_parity":
            chosen = QFileDialog.getExistingDirectory(self, "Select Output Directory for Dual-Engine Export")
            if chosen:
                self.txt_output.setText(chosen)
            return
        filters = {
            "docx": "Word Documents (*.docx)",
            "overleaf_zip": "ZIP Archives (*.zip)",
            "latex": "LaTeX Files (*.tex)",
            "epub": "EPUB 3 Books (*.epub)",
            "fountain_pdf": "Fountain Screenplay PDF (*.pdf)",
            "beamer": "LaTeX Beamer Slides (*.tex)",
            "reveal_html": "Reveal.js Offline HTML Slides (*.html)",
            "typst": "Typst Documents (*.typ)",
            "markdown": "Markdown Files (*.md)",
            "html": "HTML Files (*.html)",
        }
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save Compiled Manuscript", self.txt_output.text(), filters.get(fmt_key, "All Files (*)")
        )
        if chosen:
            self.txt_output.setText(chosen)

    def get_available_formats(self) -> List[str]:
        return [key for _lbl, key, _ext in COMPILE_FORMATS]

    def is_quarto_execute_enabled(self) -> bool:
        return bool(self.chk_execute_quarto.isChecked())

    def set_quarto_execute_enabled(self, enabled: bool) -> None:
        self.chk_execute_quarto.setChecked(bool(enabled))

    def get_selected_item_ids(self) -> List[str]:
        selected: List[str] = []
        for i in range(self.chapter_list.count()):
            li = self.chapter_list.item(i)
            if li is not None and li.checkState() == Qt.CheckState.Checked:
                item_id = li.data(Qt.ItemDataRole.UserRole)
                if item_id:
                    selected.append(str(item_id))
        return selected

    def get_selected_format(self) -> str:
        val = self.cb_format.currentData()
        return str(val) if val else "docx"

    def set_selected_format(self, fmt_key: str) -> None:
        idx = self.cb_format.findData(fmt_key)
        if idx >= 0:
            self.cb_format.setCurrentIndex(idx)

    def run_compile(self) -> Optional[Dict[str, Any]]:
        """Run compilation for checked chapters and display live status / OpenXML report."""
        if not self.project:
            self.txt_status.setPlainText("No project loaded.")
            return None
        selected = self.get_selected_item_ids()
        if not selected:
            self.txt_status.setPlainText("Select at least one manuscript section to compile.")
            return None
        out_path = self.txt_output.text().strip()
        if not out_path:
            self.txt_status.setPlainText("Choose a valid output path first.")
            return None

        try:
            result = compile_project(
                self.project,
                selected,
                self.get_selected_format(),
                out_path,
                ref_manager=self.ref_manager,
                execute_quarto_chunks=self.is_quarto_execute_enabled(),
            )
            self.last_result = result
            self.txt_status.setPlainText(result.get("summary", "Compilation succeeded."))
            return result
        except Exception as exc:
            self.txt_status.setPlainText(f"Compilation failed:\n{exc}")
            return None

    def apply_theme(self, dark: bool) -> None:
        self._is_dark_theme = bool(dark)
        t = get_theme_tokens(self._is_dark_theme)
        self.txt_status.setStyleSheet(
            f"background-color: {t['input_bg']}; color: {t['text']}; border: 1px solid {t['border']};"
        )
        if hasattr(self, "chk_execute_quarto"):
            self.chk_execute_quarto.setStyleSheet(f"color: {t['text']}; font-size: 12px;")
