"""
Multi-Writer — Studio Shell: Suite Tabs & Tool-Wiring Mixin
==============================================================================
Module:       multi_writer.ui.suite_tabs_mixin
Layer:        Desktop UI — PodiumStage / KernelPad / StrataSQL / BookSpine /
              DeltaTrace / KeystoneLock / SentinelScan / HealthBeacon Shell Mixin
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`os`, `re`); `multi_writer.core.logging_utils`,
              `multi_writer.ui.{headless_qt,theme}`; lazy feature modules

Purpose:
    Keeps `multi_writer/ui/main_window.py` strictly modular (< 4,500 LOC) by
    encapsulating PodiumStage, KernelPad, StrataSQL, BookSpine `.scriv` I/O,
    DeltaTrace local Git, MirrorLink encrypted LAN sync, 6-locale i18n/RTL,
    accessibility audits, Tabularium complex table builder, ChromaPlot SVG
    annotator, Bookwright PDF/A-2b preflight, KeystoneLock vaults, SentinelScan
    privacy scans, offline TTS, and plugin manager wiring.

Security & Rootless Invariants:
    - Defensive lazy imports with explicit `log_suppressed` logging, 3-theme
      propagation, clean shutdown cleanup, and preserved canonical Activity
      Rail workspace tab counts.

Key Exports:
    - `SuiteTabsMixin`
"""

from __future__ import annotations

import functools
import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .qt_compat import get_direct_child_menus
from .headless_qt import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequence,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    Qt,
    _HeadlessStubWidget,
)
from .theme import apply_compact_viewport_ergonomics as _apply_compact_viewport_ergonomics
from .theme import get_theme_tokens

_logger = get_logger("ui.suite_tabs_mixin")


def _is_qt_wrapper_valid(obj: Any) -> bool:
    """Return False if `obj` is None or a deleted PySide6/shiboken6 C++ wrapper."""
    if obj is None:
        return False
    try:
        import shiboken6  # type: ignore

        is_valid = getattr(shiboken6, "isValid", None)
        if callable(is_valid) and hasattr(obj, "metaObject"):
            return bool(is_valid(obj))
    except ImportError:
        return True
    except Exception as exc:
        log_suppressed(_logger, "shiboken6.isValid() probe failed", exc)
    return True


def _safe_slug(name: str, fallback: str = "manuscript") -> str:
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", (name or "").strip()).strip("_")
    return slug or fallback


_IMAGE_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".pdf", ".eps",
})

_LATEX_SPECIAL_MAP = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def _escape_latex_text(text: str) -> str:
    """Escape LaTeX special characters cleanly for captions and LOF short headings."""
    return "".join(_LATEX_SPECIAL_MAP.get(ch, ch) for ch in str(text or ""))


def _sha256_file_bytes(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_image_into_project_figures(
    project_root: Optional[str],
    image_path: str,
) -> Tuple[str, str]:
    """
    Copy `image_path` safely into `<project_root>/figures/` with filename sanitization,
    collision avoidance, and strict containment check.
    Returns `(relative_or_display_path, absolute_target_path)`.
    """
    src_abs = os.path.realpath(os.path.abspath(os.path.expanduser(str(image_path))))
    if not os.path.isfile(src_abs):
        raise FileNotFoundError(f"Image file not found: {image_path}")

    base_name = os.path.basename(src_abs)
    stem, ext = os.path.splitext(base_name)
    ext_low = ext.lower()
    if ext_low not in _IMAGE_EXTENSIONS:
        raise ValueError(f"Unsupported image file extension: {ext or '(none)'}")

    safe_stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem).strip("_") or "figure"
    safe_name = f"{safe_stem}{ext_low}"

    if not project_root or not os.path.isdir(str(project_root)):
        return src_abs.replace("\\", "/"), src_abs

    root_real = os.path.realpath(os.path.abspath(str(project_root)))
    figures_dir = os.path.join(root_real, "figures")
    os.makedirs(figures_dir, exist_ok=True)
    figures_real = os.path.realpath(figures_dir)
    if os.path.commonpath([root_real, figures_real]) != root_real:
        raise ValueError("Refusing to copy image outside project root (figures symlink escape).")

    src_hash = _sha256_file_bytes(src_abs)
    dst_abs = os.path.join(figures_real, safe_name)
    counter = 2
    while os.path.lexists(dst_abs):
        if os.path.realpath(dst_abs) == src_abs:
            rel_same = os.path.relpath(dst_abs, root_real).replace("\\", "/")
            return rel_same, dst_abs
        if os.path.isfile(dst_abs) and not os.path.islink(dst_abs):
            try:
                if _sha256_file_bytes(dst_abs) == src_hash:
                    rel_dup = os.path.relpath(dst_abs, root_real).replace("\\", "/")
                    return rel_dup, dst_abs
            except OSError as exc:
                log_suppressed(_logger, f"Could not hash existing figure {dst_abs}", exc)
        dst_abs = os.path.join(figures_real, f"{safe_stem}_{counter}{ext_low}")
        counter += 1

    if os.path.commonpath([figures_real, os.path.realpath(os.path.dirname(dst_abs))]) != figures_real:
        raise ValueError("Resolved destination figure path escapes figures/ directory.")

    shutil.copy2(src_abs, dst_abs)
    rel_path = os.path.relpath(dst_abs, root_real).replace("\\", "/")
    return rel_path, dst_abs


def _format_inserted_image_snippet(
    rel_path: str,
    *,
    short_lof_title: str = "",
    caption: str = "",
    target_mode: str = "markdown",
) -> str:
    """Build a properly formatted image insertion snippet for Markdown, LaTeX, or Word."""
    posix_path = str(rel_path or "").replace("\\", "/")
    stem = os.path.splitext(os.path.basename(posix_path))[0]
    label_slug = _safe_slug(stem, fallback="figure").lower()
    clean_short = str(short_lof_title or "").replace("\r", " ").replace("\n", " ").strip()
    clean_caption = str(caption or "").replace("\r", " ").replace("\n", " ").strip()
    if not clean_caption:
        clean_caption = clean_short or stem.replace("_", " ").strip() or "Inserted Figure"
    mode = str(target_mode or "markdown").strip().lower()

    if mode == "latex":
        esc_cap = _escape_latex_text(clean_caption)
        if clean_short:
            esc_short = _escape_latex_text(clean_short).replace("]", "{]}")
            cap_line = f"  \\caption[{esc_short}]{{{esc_cap}}}\n"
        else:
            cap_line = f"  \\caption{{{esc_cap}}}\n"
        return (
            "\n\\begin{figure}[htbp]\n"
            "  \\centering\n"
            f"  \\includegraphics[width=0.85\\linewidth]{{{posix_path}}}\n"
            f"{cap_line}"
            f"  \\label{{fig:{label_slug}}}\n"
            "\\end{figure}\n"
        )

    # Markdown & Word (DOCX) unified format with short LOF directive
    safe_short = clean_short.replace("-->", "").replace("<!--", "")
    safe_alt = clean_caption.replace("[", "(").replace("]", ")")
    if safe_short:
        return f"\n<!-- lof: {safe_short} -->\n![{safe_alt}]({posix_path})\n"
    return f"\n![{safe_alt}]({posix_path})\n"


class _InsertImageDialog(QDialog):
    """Unified dialog to pick a local image, copy it into figures/, and set LOF heading + caption."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.insert_result: Optional[Dict[str, Any]] = None
        self.setObjectName("InsertImageFromFileDialog")
        self.setWindowTitle("Insert Image / Picture from File")
        self.resize(520, 280)

        root = QVBoxLayout(self)
        form = QFormLayout()

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(self)
        self.path_edit.setObjectName("InsertImagePathEdit")
        self.path_edit.setPlaceholderText("Select PNG, JPEG, SVG, WebP, GIF, or TIFF image...")
        self.btn_browse = QPushButton("Browse...", self)
        self.btn_browse.setObjectName("InsertImageBrowseBtn")
        self.btn_browse.clicked.connect(self._on_browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.btn_browse)

        self.lof_edit = QLineEdit(self)
        self.lof_edit.setObjectName("InsertImageLofEdit")
        self.lof_edit.setPlaceholderText("Short List of Figures (LOF) heading (optional)")

        self.caption_edit = QLineEdit(self)
        self.caption_edit.setObjectName("InsertImageCaptionEdit")
        self.caption_edit.setPlaceholderText("Full descriptive figure caption")

        self.mode_combo = QComboBox(self)
        self.mode_combo.setObjectName("InsertImageModeCombo")
        for label, key in (
            ("Auto-Detect Active Editor", "auto"),
            ("Markdown (<!-- lof: ... --> + ![...])", "markdown"),
            ("LaTeX (\\begin{figure} + \\caption[short]{full})", "latex"),
            ("Word (.docx)", "word"),
        ):
            self.mode_combo.addItem(label, key)

        form.addRow("Image File:", path_row)
        form.addRow("Short LOF Header:", self.lof_edit)
        form.addRow("Full Caption:", self.caption_edit)
        form.addRow("Insert Format:", self.mode_combo)
        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_insert = QPushButton("Copy to figures/ & Insert", self)
        self.btn_insert.setObjectName("InsertImageConfirmBtn")
        self.btn_insert.clicked.connect(self._on_insert)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("InsertImageCancelBtn")
        self.btn_cancel.clicked.connect(lambda _c=False: self.reject())
        btn_row.addWidget(self.btn_insert)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _InsertImageDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#InsertImageFromFileDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit, QComboBox {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _on_browse(self, _checked: bool = False) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Image / Picture",
            "",
            "Images (*.png *.jpg *.jpeg *.svg *.gif *.webp *.bmp *.tif *.tiff);;All Files (*)",
        )
        if path:
            self.path_edit.setText(path)
            if not self.lof_edit.text().strip():
                stem = os.path.splitext(os.path.basename(path))[0].replace("_", " ").strip()
                self.lof_edit.setText(stem.title() if stem else "Figure")

    def _on_insert(self, _checked: bool = False) -> None:
        path = self.path_edit.text().strip()
        if not path:
            QMessageBox.warning(self, "Insert Image", "Select an image file first.")
            return
        mode_val = str(self.mode_combo.currentData() or "auto")
        target_mode = None if mode_val == "auto" else mode_val
        try:
            self.insert_result = self._host_window.insert_image_from_file(
                path,
                short_lof_title=self.lof_edit.text().strip(),
                caption=self.caption_edit.text().strip(),
                target_mode=target_mode,
                interactive=False,
            )
            self.accept()
        except Exception as exc:
            log_suppressed(_logger, f"Insert Image failed for {path!r}", exc)
            QMessageBox.critical(self, "Insert Image Failed", str(exc))


class _ProjectPasswordGateDialog(QDialog):
    """KeystoneLock Project Password Gate control dialog (Set / Lock / Unlock / Change / Remove)."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.last_result: Optional[Dict[str, Any]] = None
        self.setObjectName("ProjectPasswordGateDialog")
        self.setWindowTitle("KeystoneLock — Project Password Gate (PBKDF2-SHA256)")
        self.resize(540, 300)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.pw_edit = QLineEdit(self)
        self.pw_edit.setObjectName("GatePasswordEdit")
        self.pw_edit.setPlaceholderText("Current or new project password")
        if hasattr(self.pw_edit, "setEchoMode"):
            self.pw_edit.setEchoMode(QLineEdit.EchoMode.Password)

        self.new_pw_edit = QLineEdit(self)
        self.new_pw_edit.setObjectName("GateNewPasswordEdit")
        self.new_pw_edit.setPlaceholderText("New password (only required when changing password)")
        if hasattr(self.new_pw_edit, "setEchoMode"):
            self.new_pw_edit.setEchoMode(QLineEdit.EchoMode.Password)

        self.chk_encrypt = QCheckBox("Encrypt project files at rest (AES-256-GCM) when locked", self)
        self.chk_encrypt.setObjectName("GateEncryptAtRestCheck")

        form.addRow("Password:", self.pw_edit)
        form.addRow("New Password:", self.new_pw_edit)
        root.addLayout(form)
        root.addWidget(self.chk_encrypt)

        self.lbl_status = QLabel("", self)
        self.lbl_status.setObjectName("GateStatusLabel")
        root.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_set = QPushButton("Set Password", self)
        self.btn_set.setObjectName("GateSetBtn")
        self.btn_set.clicked.connect(self._on_set)

        self.btn_lock = QPushButton("Lock Now", self)
        self.btn_lock.setObjectName("GateLockBtn")
        self.btn_lock.clicked.connect(self._on_lock)

        self.btn_unlock = QPushButton("Unlock", self)
        self.btn_unlock.setObjectName("GateUnlockBtn")
        self.btn_unlock.clicked.connect(self._on_unlock)

        self.btn_change = QPushButton("Change Password", self)
        self.btn_change.setObjectName("GateChangeBtn")
        self.btn_change.clicked.connect(self._on_change)

        self.btn_remove = QPushButton("Remove Gate", self)
        self.btn_remove.setObjectName("GateRemoveBtn")
        self.btn_remove.clicked.connect(self._on_remove)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("GateCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())

        for b in (self.btn_set, self.btn_lock, self.btn_unlock, self.btn_change, self.btn_remove, self.btn_close):
            btn_row.addWidget(b)
        root.addLayout(btn_row)

        self._refresh_state()
        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _ProjectPasswordGateDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#ProjectPasswordGateDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _refresh_state(self) -> None:
        gated = self._host_window.is_project_password_gated()
        self.lbl_status.setText(
            "Status: Password Gate ACTIVE (.mw_access.gate.json present)"
            if gated
            else "Status: Unlocked / No Project Password Gate configured."
        )

    def _on_set(self, _checked: bool = False) -> None:
        pw = self.pw_edit.text()
        if not pw:
            self.lbl_status.setText("Enter a non-empty password to set the project gate.")
            return
        res = self._host_window.set_project_password(pw, encrypt_at_rest=bool(self.chk_encrypt.isChecked()))
        self.last_result = res
        self.lbl_status.setText(str(res.get("message") or ("Password gate enabled." if res.get("ok") else res.get("error"))))

    def _on_lock(self, _checked: bool = False) -> None:
        pw = self.pw_edit.text() or None
        res = self._host_window.lock_project_password(pw)
        self.last_result = res
        self.lbl_status.setText(str(res.get("message") or ("Project locked." if res.get("ok") else res.get("error"))))

    def _on_unlock(self, _checked: bool = False) -> None:
        res = self._host_window.unlock_project_password(self.pw_edit.text())
        self.last_result = res
        self.lbl_status.setText(str(res.get("message") or ("Project unlocked." if res.get("ok") else res.get("error"))))

    def _on_change(self, _checked: bool = False) -> None:
        res = self._host_window.change_project_password(self.pw_edit.text(), self.new_pw_edit.text())
        self.last_result = res
        self.lbl_status.setText(str(res.get("message") or ("Password updated." if res.get("ok") else res.get("error"))))

    def _on_remove(self, _checked: bool = False) -> None:
        res = self._host_window.remove_project_password(self.pw_edit.text())
        self.last_result = res
        self.lbl_status.setText(str(res.get("message") or ("Password gate removed." if res.get("ok") else res.get("error"))))


class _MultiWriterDoctorDialog(QDialog):
    """HealthBeacon offline Multi-Writer System Doctor & Self-Troubleshooter dialog (lazy-imports doctor.py)."""

    def __init__(self, host_window: Any, project_dir: Optional[str] = None, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self._project_dir = project_dir
        self.last_report: Optional[Dict[str, Any]] = None
        self.setObjectName("MultiWriterDoctorDialog")
        self.setWindowTitle("HealthBeacon — Multi-Writer System Doctor & Offline Troubleshooter")
        self.resize(620, 420)

        root = QVBoxLayout(self)
        self.lbl_summary = QLabel("Click Run Diagnostics to inspect Python, Qt, TeX, Ollama, locks & WAL health.", self)
        self.lbl_summary.setObjectName("DoctorSummaryLabel")
        root.addWidget(self.lbl_summary)

        self.output_view = QPlainTextEdit(self)
        self.output_view.setObjectName("DoctorOutputView")
        self.output_view.setReadOnly(True)
        root.addWidget(self.output_view, 1)

        btn_row = QHBoxLayout()
        self.btn_run = QPushButton("Run Diagnostics", self)
        self.btn_run.setObjectName("DoctorRunBtn")
        self.btn_run.clicked.connect(lambda _c=False: self.refresh_diagnostics(repair=False))

        self.btn_repair = QPushButton("Safe Repair Locks / WAL", self)
        self.btn_repair.setObjectName("DoctorRepairBtn")
        self.btn_repair.clicked.connect(lambda _c=False: self.refresh_diagnostics(repair=True))

        self.btn_export = QPushButton("Export Sanitized Diagnostics...", self)
        self.btn_export.setObjectName("DoctorExportBtn")
        self.btn_export.clicked.connect(lambda _c=False: self._host_window.export_support_diagnostics(show_dialog=True))

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("DoctorCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())

        for b in (self.btn_run, self.btn_repair, self.btn_export):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.refresh_diagnostics(repair=False)
        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _MultiWriterDoctorDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#MultiWriterDoctorDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QPlainTextEdit {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def refresh_diagnostics(self, *, repair: bool = False) -> Dict[str, Any]:
        report = self._host_window.run_system_doctor(project_dir=self._project_dir, repair=repair)
        self.last_report = report
        status = str(report.get("status") or ("OK" if report.get("ok") else "WARN"))
        checks = report.get("checks") or []
        self.lbl_summary.setText(f"Doctor Status: {status} ({len(checks)} check(s))")
        lines = [f"=== Multi-Writer System Doctor ({status}) ==="]
        for chk in checks:
            if isinstance(chk, dict):
                code = chk.get("code") or chk.get("name") or "CHECK"
                st = chk.get("status") or ("PASS" if chk.get("ok") else "WARN")
                msg = chk.get("message") or chk.get("detail") or ""
                hint = chk.get("fix_hint") or chk.get("hint") or ""
                lines.append(f"[{st}] {code}: {msg}" + (f" -> Fix: {hint}" if hint else ""))
            else:
                lines.append(f"- {chk}")
        if report.get("repairs"):
            lines.append("\nSafe Repairs Applied:")
            for rep in report["repairs"]:
                lines.append(f"  * {rep}")
        if report.get("error"):
            lines.append(f"\nNotice: {report['error']}")
        self.output_view.setPlainText("\n".join(lines))
        return report


class _LanSyncControlDialog(QDialog):
    """Offline Encrypted LAN Peer Sync control dialog (loopback/RFC1918 only)."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.setObjectName("LanSyncControlDialog")
        self.setWindowTitle("Encrypted LAN Peer Sync (Offline / Zero-Cloud)")
        self.resize(480, 290)

        from ..core.lan_sync import generate_pairing_code

        existing_srv = getattr(host_window, "_lan_sync_server", None)
        default_host = getattr(existing_srv, "host", "127.0.0.1") if existing_srv else "127.0.0.1"
        default_port = int(getattr(existing_srv, "port", 0) or 0) if existing_srv else 0
        default_code = (
            str(getattr(existing_srv, "pairing_token", "") or "")
            if existing_srv is not None
            else generate_pairing_code()
        )

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.host_edit = QLineEdit(self)
        self.host_edit.setObjectName("LanSyncHostEdit")
        self.host_edit.setText(default_host)
        self.host_edit.setPlaceholderText("127.0.0.1 or RFC1918 LAN IP (e.g. 192.168.1.25)")
        self.host_edit.setToolTip("Private LAN interface or 127.0.0.1 loopback address")

        self.port_spin = QSpinBox(self)
        self.port_spin.setObjectName("LanSyncPortSpin")
        self.port_spin.setRange(0, 65535)
        self.port_spin.setValue(default_port)
        self.port_spin.setToolTip("TCP port (0 lets the OS pick an ephemeral local port)")

        token_row = QHBoxLayout()
        self.token_edit = QLineEdit(self)
        self.token_edit.setObjectName("LanSyncPairingEdit")
        self.token_edit.setText(default_code)
        self.token_edit.setPlaceholderText("Shared ephemeral pairing passphrase")
        self.token_edit.setToolTip("Shared secret passphrase used to authenticate and encrypt LAN frames")
        self.btn_regen_token = QPushButton("New Code", self)
        self.btn_regen_token.setObjectName("LanSyncRegenBtn")
        self.btn_regen_token.setToolTip("Generate a fresh ephemeral high-entropy pairing passphrase")
        self.btn_regen_token.clicked.connect(self._on_regen_code)
        token_row.addWidget(self.token_edit, 1)
        token_row.addWidget(self.btn_regen_token)

        form.addRow("LAN Interface / Host:", self.host_edit)
        form.addRow("Port (0 = auto):", self.port_spin)
        form.addRow("Pairing Code:", token_row)
        root.addLayout(form)

        self.lbl_status = QLabel("", self)
        self.lbl_status.setObjectName("LanSyncStatusLabel")
        root.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_start_server = QPushButton("Start Local LAN Server", self)
        self.btn_start_server.setObjectName("LanSyncStartBtn")
        self.btn_start_server.clicked.connect(self._on_start_server)

        self.btn_stop_server = QPushButton("Stop Server", self)
        self.btn_stop_server.setObjectName("LanSyncStopBtn")
        self.btn_stop_server.clicked.connect(self._on_stop_server)

        self.btn_push_peer = QPushButton("Sync Active Doc to Peer", self)
        self.btn_push_peer.setObjectName("LanSyncPushBtn")
        self.btn_push_peer.clicked.connect(self._on_push_to_peer)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("LanSyncCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())

        btn_row.addWidget(self.btn_start_server)
        btn_row.addWidget(self.btn_stop_server)
        btn_row.addWidget(self.btn_push_peer)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self._refresh_status()
        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _LanSyncControlDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#LanSyncControlDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit, QSpinBox {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _refresh_status(self) -> None:
        srv = getattr(self._host_window, "_lan_sync_server", None)
        if srv is not None and getattr(srv, "is_running", False):
            self.lbl_status.setText(f"Listening locally on {srv.host}:{srv.port} (encrypted)")
            self.port_spin.setValue(int(srv.port))
            self.btn_stop_server.setEnabled(True)
        else:
            self.lbl_status.setText("LAN sync server stopped (zero background network listeners).")
            self.btn_stop_server.setEnabled(False)

    def _on_regen_code(self, _checked: bool = False) -> None:
        from ..core.lan_sync import generate_pairing_code

        self.token_edit.setText(generate_pairing_code())

    def _on_start_server(self, _checked: bool = False) -> None:
        try:
            srv = self._host_window.start_lan_sync_server(
                host=self.host_edit.text().strip() or "127.0.0.1",
                port=int(self.port_spin.value()),
                pairing_token=self.token_edit.text().strip() or None,
            )
            if srv is not None:
                self.port_spin.setValue(int(srv.port))
                self.token_edit.setText(str(srv.pairing_token))
            self._refresh_status()
        except Exception as exc:
            log_suppressed(_logger, "Starting LAN sync server from dialog failed", exc)
            QMessageBox.warning(self, "LAN Sync Server Error", str(exc))

    def _on_stop_server(self, _checked: bool = False) -> None:
        self._host_window.stop_lan_sync_server()
        self._refresh_status()

    def _on_push_to_peer(self, _checked: bool = False) -> None:
        try:
            result = self._host_window.sync_active_document_to_lan_peer(
                host=self.host_edit.text().strip() or "127.0.0.1",
                port=int(self.port_spin.value()),
                pairing_token=self.token_edit.text().strip(),
            )
            status = str(result.get("status") or "synced")
            self.lbl_status.setText(f"Peer sync result: {status}")
        except Exception as exc:
            log_suppressed(_logger, "Pushing active document to LAN peer failed", exc)
            QMessageBox.warning(self, "LAN Peer Sync Error", str(exc))


class _LanguageSwitcherDialog(QDialog):
    """Offline UI Language & RTL/LTR layout selector dialog with custom JSON pack loading."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.selected_locale: Optional[str] = None
        self.setObjectName("LanguageSwitcherDialog")
        self.setWindowTitle("Switch UI Language / RTL")
        self.resize(400, 190)

        from ..core.i18n import get_i18n_manager

        mgr = get_i18n_manager()
        root = QVBoxLayout(self)
        form = QFormLayout()

        self.locale_combo = QComboBox(self)
        self.locale_combo.setObjectName("LanguageLocaleCombo")
        self.locale_combo.setToolTip("Select active user interface language and text direction")
        self._populate_locales()
        self.locale_combo.currentIndexChanged.connect(self._on_locale_preview_changed)

        self.lbl_direction = QLabel("", self)
        self.lbl_direction.setObjectName("LanguageDirectionLabel")
        form.addRow("UI Language:", self.locale_combo)
        form.addRow("Layout Direction:", self.lbl_direction)
        root.addLayout(form)

        btn_row = QHBoxLayout()
        self.btn_load_json = QPushButton("Load JSON Pack...", self)
        self.btn_load_json.setObjectName("LanguageLoadJsonBtn")
        self.btn_load_json.clicked.connect(self._on_load_json)

        self.btn_apply = QPushButton("Apply", self)
        self.btn_apply.setObjectName("LanguageApplyBtn")
        self.btn_apply.clicked.connect(self._on_apply)

        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("LanguageCancelBtn")
        self.btn_cancel.clicked.connect(lambda _c=False: self.reject())

        btn_row.addWidget(self.btn_load_json)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_apply)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        cur_idx = self.locale_combo.findData(mgr.get_locale())
        if cur_idx >= 0:
            self.locale_combo.setCurrentIndex(cur_idx)
        self._on_locale_preview_changed()
        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _LanguageSwitcherDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#LanguageSwitcherDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QComboBox {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _populate_locales(self) -> None:
        from ..core.i18n import get_i18n_manager

        mgr = get_i18n_manager()
        self.locale_combo.clear()
        for code in mgr.available_locales():
            self.locale_combo.addItem(f"{mgr.locale_display_name(code)} [{code}]", code)

    def _on_locale_preview_changed(self, *_args: Any) -> None:
        from ..core.i18n import is_rtl

        code = str(self.locale_combo.currentData() or "en")
        self.lbl_direction.setText(
            "Right-to-Left (RTL)" if is_rtl(code) else "Left-to-Right (LTR)"
        )

    def _on_load_json(self, _checked: bool = False) -> None:
        from ..core.i18n import load_locale_json

        path, _flt = QFileDialog.getOpenFileName(
            self,
            "Load Community Locale JSON Pack",
            "",
            "JSON Language Packs (*.json);;All Files (*)",
        )
        if not path:
            return
        try:
            code = load_locale_json(path)
            self._populate_locales()
            idx = self.locale_combo.findData(code)
            if idx >= 0:
                self.locale_combo.setCurrentIndex(idx)
            self._on_locale_preview_changed()
        except Exception as exc:
            log_suppressed(_logger, f"Failed loading custom locale JSON from {path!r}", exc)
            QMessageBox.warning(self, "Locale JSON Error", str(exc))

    def _on_apply(self, _checked: bool = False) -> None:
        code = self.locale_combo.currentData()
        if code:
            self.selected_locale = str(code)
            self._host_window.switch_ui_language(self.selected_locale)
        self.accept()


class _PageNumberingBreakDialog(QDialog):
    """Dialog for inserting per-section page numbering breaks (Roman/Arabic/Letter/Unnumbered)."""

    _FORMATS = (
        ("Lowercase Roman (i, ii, iii...)", "roman"),
        ("Uppercase Roman (I, II, III...)", "Roman"),
        ("Arabic Decimal (1, 2, 3...)", "arabic"),
        ("Lowercase Letters (a, b, c...)", "alph"),
        ("Uppercase Letters (A, B, C...)", "Alph"),
        ("No Page Number (none / gobble)", "none"),
    )

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.inserted_snippet: str = ""
        self.setObjectName("PageNumberingBreakDialog")
        self.setWindowTitle("Insert Page Numbering Break")
        self.resize(440, 220)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.fmt_combo = QComboBox(self)
        self.fmt_combo.setObjectName("PageNumFormatCombo")
        self.fmt_combo.setToolTip("Select page number format for the new document section")
        for label, code in self._FORMATS:
            self.fmt_combo.addItem(label, code)
        self.fmt_combo.setCurrentIndex(2)  # arabic default

        self.start_spin = QSpinBox(self)
        self.start_spin.setObjectName("PageNumStartSpin")
        self.start_spin.setRange(1, 9999)
        self.start_spin.setValue(1)
        self.start_spin.setToolTip("Starting page number for this section")

        self.chk_titlepage = QCheckBox("Unnumbered Title / First Page (suppress page number)", self)
        self.chk_titlepage.setObjectName("PageNumTitlePageCheck")
        self.chk_titlepage.setToolTip("Insert an unnumbered title-page directive instead of a numbered break")

        form.addRow("Numbering Format:", self.fmt_combo)
        form.addRow("Restart At Page:", self.start_spin)
        root.addLayout(form)
        root.addWidget(self.chk_titlepage)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_insert = QPushButton("Insert Break", self)
        self.btn_insert.setObjectName("PageNumInsertBtn")
        self.btn_insert.clicked.connect(self._on_insert)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("PageNumCancelBtn")
        self.btn_cancel.clicked.connect(lambda _c=False: self.reject())
        btn_row.addWidget(self.btn_insert)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _PageNumberingBreakDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#PageNumberingBreakDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QComboBox, QSpinBox {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _on_insert(self, _checked: bool = False) -> None:
        fmt = str(self.fmt_combo.currentData() or "arabic")
        start = int(self.start_spin.value())
        suppress = bool(self.chk_titlepage.isChecked())
        self.inserted_snippet = self._host_window.insert_page_numbering_break(
            fmt=fmt,
            start=start,
            suppress_first_page=suppress,
        )
        self.accept()


class _EncryptedVaultDialog(QDialog):
    """Offline AES-256-GCM / Encrypt-then-MAC Project Vault Lock/Unlock dialog."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.last_result: Optional[Dict[str, Any]] = None
        self.setObjectName("EncryptedVaultDialog")
        self.setWindowTitle("Encrypted Project Vault (Lock / Unlock)")
        self.resize(480, 240)

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.passphrase_edit = QLineEdit(self)
        self.passphrase_edit.setObjectName("VaultPassphraseEdit")
        self.passphrase_edit.setPlaceholderText("Strong vault passphrase (PBKDF2 600k + AEAD)")
        self.passphrase_edit.setToolTip("Passphrase used to encrypt or decrypt the portable .mwvault archive")
        if hasattr(self.passphrase_edit, "setEchoMode"):
            self.passphrase_edit.setEchoMode(QLineEdit.EchoMode.Password)

        form.addRow("Vault Passphrase:", self.passphrase_edit)
        root.addLayout(form)

        self.lbl_status = QLabel("Ready to lock active project or unlock a .mwvault archive offline.", self)
        self.lbl_status.setObjectName("VaultStatusLabel")
        root.addWidget(self.lbl_status)

        btn_row = QHBoxLayout()
        self.btn_lock = QPushButton("Lock Project (.mwvault)...", self)
        self.btn_lock.setObjectName("VaultLockBtn")
        self.btn_lock.clicked.connect(self._on_lock_project)

        self.btn_unlock = QPushButton("Unlock Vault (.mwvault)...", self)
        self.btn_unlock.setObjectName("VaultUnlockBtn")
        self.btn_unlock.clicked.connect(self._on_unlock_vault)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("VaultCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())

        btn_row.addWidget(self.btn_lock)
        btn_row.addWidget(self.btn_unlock)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _EncryptedVaultDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#EncryptedVaultDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _on_lock_project(self, _checked: bool = False) -> None:
        passphrase = self.passphrase_edit.text()
        if not passphrase:
            QMessageBox.warning(self, "Encrypted Vault", "Enter a non-empty passphrase before locking.")
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Encrypted Project Vault",
            self._host_window._default_suite_export_path(".mwvault"),
            "Multi-Writer Vault (*.mwvault);;All Files (*)",
        )
        if not out_path:
            return
        if not str(out_path).lower().endswith(".mwvault"):
            out_path = f"{out_path}.mwvault"
        try:
            res = self._host_window.lock_project_to_vault(out_path, passphrase)
            self.last_result = res
            self.lbl_status.setText(
                f"Locked {res.get('file_count', 0)} files ({res.get('cipher', 'aead')}) -> {os.path.basename(out_path)}"
            )
        except Exception as exc:
            log_suppressed(_logger, f"Failed locking project to vault {out_path!r}", exc)
            QMessageBox.critical(self, "Vault Lock Error", str(exc))

    def _on_unlock_vault(self, _checked: bool = False) -> None:
        passphrase = self.passphrase_edit.text()
        if not passphrase:
            QMessageBox.warning(self, "Encrypted Vault", "Enter the vault passphrase before unlocking.")
            return
        vault_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Encrypted Project Vault",
            "",
            "Multi-Writer Vault (*.mwvault);;All Files (*)",
        )
        if not vault_path:
            return
        dest_dir = QFileDialog.getExistingDirectory(self, "Select Destination Directory for Decrypted Vault")
        if not dest_dir:
            return
        try:
            res = self._host_window.unlock_vault_to_directory(vault_path, dest_dir, passphrase)
            self.last_result = res
            self.lbl_status.setText(f"Unlocked {res.get('file_count', 0)} files into {dest_dir}")
        except Exception as exc:
            log_suppressed(_logger, f"Failed unlocking vault {vault_path!r}", exc)
            QMessageBox.critical(self, "Vault Unlock Error", str(exc))


class _PdfaPreflightDialog(QDialog):
    """Offline Archival PDF/A-2b Conversion, Visual PDF Preflight & Paperback Cover Calculator."""

    def __init__(self, host_window: Any, pdf_path: Optional[str] = None, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.setObjectName("PdfaPreflightDialog")
        self.setWindowTitle("PDF/A-2b Archival & Print-Shop Preflight")
        self.resize(580, 420)

        root = QVBoxLayout(self)
        form = QFormLayout()

        pdf_row = QHBoxLayout()
        self.pdf_edit = QLineEdit(self)
        self.pdf_edit.setObjectName("PreflightPdfPathEdit")
        self.pdf_edit.setText(str(pdf_path or ""))
        self.pdf_edit.setPlaceholderText("Path to compiled manuscript PDF...")
        self.btn_browse = QPushButton("Browse...", self)
        self.btn_browse.setObjectName("PreflightBrowseBtn")
        self.btn_browse.clicked.connect(self._on_browse_pdf)
        pdf_row.addWidget(self.pdf_edit, 1)
        pdf_row.addWidget(self.btn_browse)

        self.pages_spin = QSpinBox(self)
        self.pages_spin.setObjectName("PreflightPageCountSpin")
        self.pages_spin.setRange(24, 1200)
        self.pages_spin.setValue(240)
        self.pages_spin.setToolTip("Paperback page count for KDP / IngramSpark spine width calculation")

        self.stock_combo = QComboBox(self)
        self.stock_combo.setObjectName("PreflightPaperStockCombo")
        self.stock_combo.setToolTip("Paperback paper stock thickness profile")
        for label, key in (
            ("White Paper (0.002252 in/page)", "white"),
            ("Cream Paper (0.002500 in/page)", "cream"),
            ("Premium Color (0.002347 in/page)", "color"),
            ("Standard Color (0.002252 in/page)", "standard_color"),
        ):
            self.stock_combo.addItem(label, key)

        form.addRow("Target PDF:", pdf_row)
        form.addRow("Paperback Pages:", self.pages_spin)
        form.addRow("Paper Stock:", self.stock_combo)
        root.addLayout(form)

        action_row = QHBoxLayout()
        self.btn_run_preflight = QPushButton("Run Visual Preflight", self)
        self.btn_run_preflight.setObjectName("PreflightRunAuditBtn")
        self.btn_run_preflight.clicked.connect(self._on_run_preflight)

        self.btn_convert_pdfa = QPushButton("Convert to PDF/A-2b...", self)
        self.btn_convert_pdfa.setObjectName("PreflightConvertPdfaBtn")
        self.btn_convert_pdfa.clicked.connect(self._on_convert_pdfa)

        self.btn_calc_spine = QPushButton("Calculate Cover Spine", self)
        self.btn_calc_spine.setObjectName("PreflightCalcSpineBtn")
        self.btn_calc_spine.clicked.connect(self._on_calc_spine)

        action_row.addWidget(self.btn_run_preflight)
        action_row.addWidget(self.btn_convert_pdfa)
        action_row.addWidget(self.btn_calc_spine)
        root.addLayout(action_row)

        self.output_view = QPlainTextEdit(self)
        self.output_view.setObjectName("PreflightOutputView")
        self.output_view.setReadOnly(True)
        self.output_view.setPlaceholderText("Preflight audit results, PDF/A-2b status, and cover specs appear here.")
        root.addWidget(self.output_view, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("PreflightCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())
        close_row.addWidget(self.btn_close)
        root.addLayout(close_row)

        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _PdfaPreflightDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#PdfaPreflightDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def _on_browse_pdf(self, _checked: bool = False) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select PDF Document", "", "PDF Files (*.pdf);;All Files (*)")
        if path:
            self.pdf_edit.setText(path)

    def _on_run_preflight(self, _checked: bool = False) -> None:
        pdf_path = self.pdf_edit.text().strip()
        if not pdf_path:
            self.output_view.setPlainText("Select a PDF file first.")
            return
        try:
            from ..export.pdfa_preflight import run_pdf_visual_preflight

            res = run_pdf_visual_preflight(pdf_path)
            lines = [f"Visual Preflight Status: {res.get('status', 'UNKNOWN')}"]
            for finding in res.get("findings", []):
                lines.append(f"  - {finding}")
            self.output_view.setPlainText("\n".join(lines))
        except Exception as exc:
            log_suppressed(_logger, "PDF visual preflight failed", exc)
            self.output_view.setPlainText(f"PDF preflight error: {exc}")

    def _on_convert_pdfa(self, _checked: bool = False) -> None:
        in_pdf = self.pdf_edit.text().strip()
        if not in_pdf:
            self.output_view.setPlainText("Select an input PDF file first.")
            return
        out_pdf, _ = QFileDialog.getSaveFileName(
            self, "Save Archival PDF/A-2b", in_pdf.replace(".pdf", "_pdfa2b.pdf"), "PDF Files (*.pdf)"
        )
        if not out_pdf:
            return
        try:
            from ..export.pdfa_preflight import convert_to_pdfa2b

            res = convert_to_pdfa2b(in_pdf, out_pdf)
            if res.get("ok"):
                self.output_view.setPlainText(
                    f"Converted cleanly to PDF/A-2b:\n{res.get('output_pdf')} ({res.get('size_bytes', 0)} bytes)"
                )
            else:
                self.output_view.setPlainText(f"PDF/A-2b conversion unavailable: {res.get('error')}")
        except Exception as exc:
            log_suppressed(_logger, "PDF/A-2b conversion failed", exc)
            self.output_view.setPlainText(f"PDF/A-2b conversion error: {exc}")

    def _on_calc_spine(self, _checked: bool = False) -> None:
        try:
            from ..export.pdfa_preflight import calculate_paperback_cover_specs

            specs = calculate_paperback_cover_specs(
                page_count=int(self.pages_spin.value()),
                paper_stock=str(self.stock_combo.currentData() or "white"),
            )
            self.output_view.setPlainText(
                f"Spine Width: {specs.get('spine_width_in', 0):.4f} in ({specs.get('spine_width_mm', 0):.2f} mm)\n"
                f"Full Cover (incl. bleed): {specs.get('full_cover_width_in', 0):.4f} x "
                f"{specs.get('full_cover_height_in', 0):.4f} in\n"
                f"Spine Text Allowed (>= 79 pages): {specs.get('spine_text_allowed')}"
            )
        except Exception as exc:
            log_suppressed(_logger, "Paperback spine calculation failed", exc)
            self.output_view.setPlainText(f"Cover spec error: {exc}")


class _PluginManagerDialog(QDialog):
    """Offline Local Plugin Manager with Strict SHA-256 Trust Gate controls."""

    def __init__(self, host_window: Any, parent: Any = None) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self._descriptors: List[Any] = []
        self.setObjectName("PluginManagerDialog")
        self.setWindowTitle("Local Plugin Manager (Strict SHA-256 Trust Gate)")
        self.resize(580, 380)

        root = QVBoxLayout(self)
        self.lbl_info = QLabel(
            "Project-local plugins are NEVER auto-executed until explicitly trusted by SHA-256.",
            self,
        )
        self.lbl_info.setObjectName("PluginInfoLabel")
        root.addWidget(self.lbl_info)

        self.plugin_list = QListWidget(self)
        self.plugin_list.setObjectName("PluginDiscoveredList")
        self.plugin_list.setToolTip("Discovered local user and project plugins with trust status")
        root.addWidget(self.plugin_list, 1)

        btn_row = QHBoxLayout()
        self.btn_refresh = QPushButton("Discover", self)
        self.btn_refresh.setObjectName("PluginDiscoverBtn")
        self.btn_refresh.clicked.connect(lambda _c=False: self.refresh_plugins())

        self.btn_trust = QPushButton("Trust Selected (Pin SHA-256)", self)
        self.btn_trust.setObjectName("PluginTrustBtn")
        self.btn_trust.clicked.connect(self._on_trust_selected)

        self.btn_revoke = QPushButton("Revoke Trust", self)
        self.btn_revoke.setObjectName("PluginRevokeBtn")
        self.btn_revoke.clicked.connect(self._on_revoke_selected)

        self.btn_load = QPushButton("Load Trusted", self)
        self.btn_load.setObjectName("PluginLoadTrustedBtn")
        self.btn_load.clicked.connect(self._on_load_trusted)

        self.btn_close = QPushButton("Close", self)
        self.btn_close.setObjectName("PluginCloseBtn")
        self.btn_close.clicked.connect(lambda _c=False: self.accept())

        btn_row.addWidget(self.btn_refresh)
        btn_row.addWidget(self.btn_trust)
        btn_row.addWidget(self.btn_revoke)
        btn_row.addWidget(self.btn_load)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        self.refresh_plugins()
        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _PluginManagerDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#PluginManagerDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QListWidget {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def refresh_plugins(self) -> List[Any]:
        pm = self._host_window.get_plugin_manager()
        self._descriptors = pm.discover_plugins()
        self.plugin_list.clear()
        for desc in self._descriptors:
            state = "TRUSTED" if desc.trusted else ("TAMPERED" if desc.tampered else "UNTRUSTED")
            caps = ",".join(desc.capabilities)
            item = QListWidgetItem(
                f"[{state}] {desc.id} v{desc.version} ({desc.scope}) — {caps} [sha256:{desc.sha256[:12]}]"
            )
            item.setData(Qt.ItemDataRole.UserRole, desc.id)
            self.plugin_list.addItem(item)
        return self._descriptors

    def _selected_descriptor(self) -> Any:
        row = self.plugin_list.currentRow()
        if 0 <= row < len(self._descriptors):
            return self._descriptors[row]
        return None

    def _on_trust_selected(self, _checked: bool = False) -> None:
        desc = self._selected_descriptor()
        if desc is None:
            return
        pm = self._host_window.get_plugin_manager()
        pm.trust_plugin(desc.id, desc.sha256)
        self.refresh_plugins()

    def _on_revoke_selected(self, _checked: bool = False) -> None:
        desc = self._selected_descriptor()
        if desc is None:
            return
        pm = self._host_window.get_plugin_manager()
        pm.revoke_trust(desc.id)
        self.refresh_plugins()

    def _on_load_trusted(self, _checked: bool = False) -> None:
        pm = self._host_window.get_plugin_manager()
        summary = pm.load_all_trusted()
        self.lbl_info.setText(
            f"Loaded {len(summary['loaded'])} trusted plugin(s); blocked {len(summary['blocked'])}."
        )
        self.refresh_plugins()


class _SmartDiagramDialog(QDialog):
    """Pure-MIT Smart Diagrams vector generator dialog (7 diagram families, lazy-imported)."""

    def __init__(
        self,
        host_window: Any,
        *,
        diagram_type: str = "process_chevron",
        parent: Any = None,
    ) -> None:
        super().__init__(parent or host_window)
        self._host_window = host_window
        self.generated_svg: str = ""
        self.setObjectName("SmartDiagramDialog")
        self.setWindowTitle("Insert Pure-MIT Smart Diagram (Vector SVG)")
        self.resize(520, 380)

        from ..data_studio.smart_diagrams import DIAGRAM_METADATA, DIAGRAM_TYPES, PALETTES

        root = QVBoxLayout(self)
        form = QFormLayout()

        self.type_combo = QComboBox(self)
        self.type_combo.setObjectName("SmartDiagramTypeCombo")
        for key in DIAGRAM_TYPES:
            self.type_combo.addItem(DIAGRAM_METADATA[key]["label"], key)
        sel_idx = self.type_combo.findData(diagram_type)
        if sel_idx >= 0:
            self.type_combo.setCurrentIndex(sel_idx)

        self.palette_combo = QComboBox(self)
        self.palette_combo.setObjectName("SmartDiagramPaletteCombo")
        for pkey, pmeta in PALETTES.items():
            self.palette_combo.addItem(str(pmeta.get("label", pkey)), pkey)

        self.title_edit = QLineEdit(self)
        self.title_edit.setObjectName("SmartDiagramTitleEdit")
        self.title_edit.setText(DIAGRAM_METADATA.get(diagram_type, DIAGRAM_METADATA["process_chevron"])["default_title"])

        self.items_edit = QPlainTextEdit(self)
        self.items_edit.setObjectName("SmartDiagramItemsEdit")
        default_lines = [
            f"{it['label']}: {it['detail']}" if it.get("detail") else str(it["label"])
            for it in DIAGRAM_METADATA.get(diagram_type, DIAGRAM_METADATA["process_chevron"])["default_items"]
        ]
        self.items_edit.setPlainText("\n".join(default_lines))

        form.addRow("Diagram Type:", self.type_combo)
        form.addRow("Palette:", self.palette_combo)
        form.addRow("Title:", self.title_edit)
        form.addRow("Items (1 per line):", self.items_edit)
        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_generate = QPushButton("Generate & Insert", self)
        self.btn_generate.setObjectName("SmartDiagramInsertBtn")
        self.btn_generate.clicked.connect(self._on_generate)
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_cancel.setObjectName("SmartDiagramCancelBtn")
        self.btn_cancel.clicked.connect(lambda _c=False: self.reject())
        btn_row.addWidget(self.btn_generate)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

        self.apply_theme(getattr(host_window, "theme_mode", "light"))
        try:
            from .accessibility import apply_accessibility_metadata

            apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Failed applying accessibility metadata to _SmartDiagramDialog", exc)

    def apply_theme(self, mode: str = "light") -> None:
        tok = get_theme_tokens(dark=(mode == "dark"), mode=mode)
        self.setStyleSheet(
            f"QDialog#SmartDiagramDialog {{ background-color: {tok['surface']}; color: {tok['text']}; }}\n"
            f"QLineEdit, QComboBox, QPlainTextEdit {{ background-color: {tok['input_bg']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 4px 6px; }}\n"
            f"QPushButton {{ background-color: {tok['surface_alt']}; color: {tok['text']};"
            f" border: 1px solid {tok['border']}; border-radius: 4px; padding: 5px 10px; }}\n"
        )

    def render_current_svg(self) -> str:
        from ..data_studio.smart_diagrams import SmartDiagramEngine

        dtype = str(self.type_combo.currentData() or "process_chevron")
        palette = str(self.palette_combo.currentData() or "okabe_ito")
        title = self.title_edit.text().strip()
        raw_lines = [ln.strip() for ln in self.items_edit.toPlainText().splitlines() if ln.strip()]
        svg = SmartDiagramEngine.render_svg(
            dtype,
            items=raw_lines if raw_lines else None,
            title=title,
            palette=palette,
        )
        self.generated_svg = svg
        return svg

    def _on_generate(self, _checked: bool = False) -> None:
        svg = self.render_current_svg()
        if hasattr(self._host_window, "_insert_wavej_snippet"):
            self._host_window._insert_wavej_snippet(svg + "\n")
        if hasattr(self._host_window, "_on_suite_status_message"):
            self._host_window._on_suite_status_message("Inserted Smart Diagram SVG")
        self.accept()


class SuiteTabsMixin:
    """Slide Studio (`.pptx`), Notebook Studio (`.ipynb`), SQL Studio & Export mixin for MultiWriterApp."""

    # ------------------------------------------------------------------
    # Tab Mounting & Lazy Initialization
    # ------------------------------------------------------------------

    def _init_suite_tabs(self) -> None:
        """Mount Slide Deck Studio and Notebook Studio tabs cleanly into `self.tabs`."""
        self.slide_studio_tab: Any = None
        self.notebook_studio_tab: Any = None
        self._slides_initial_synced: bool = False

        # 1. Slide Deck Studio (.pptx)
        try:
            from .slide_studio_tab import SlideDeckStudioTab

            self.slide_studio_tab = SlideDeckStudioTab(parent=self)
        except Exception as exc:
            log_suppressed(_logger, "SlideDeckStudioTab unavailable; mounting headless stub", exc)
            self.slide_studio_tab = _HeadlessStubWidget(self) if _HeadlessStubWidget is not None else QWidget(self)

        if hasattr(self.slide_studio_tab, "slides_synced_to_markdown"):
            try:
                self.slide_studio_tab.slides_synced_to_markdown.connect(
                    self._on_slides_synced_to_markdown
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting slides_synced_to_markdown signal", exc)

        if hasattr(self.slide_studio_tab, "status_message"):
            try:
                self.slide_studio_tab.status_message.connect(self._on_suite_status_message)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting slide_studio_tab.status_message", exc)

        self.tabs.addTab(self.slide_studio_tab, "Slide Studio")

        # 2. Offline Notebook Studio (.ipynb)
        try:
            from ..data_studio.notebook_tab import NotebookStudioTab

            self.notebook_studio_tab = NotebookStudioTab(parent=self)
        except Exception as exc:
            log_suppressed(_logger, "NotebookStudioTab unavailable; mounting headless stub", exc)
            self.notebook_studio_tab = _HeadlessStubWidget(self) if _HeadlessStubWidget is not None else QWidget(self)

        if hasattr(self.notebook_studio_tab, "insert_into_document"):
            try:
                self.notebook_studio_tab.insert_into_document.connect(
                    self._on_notebook_insert_into_document
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting insert_into_document signal", exc)

        if hasattr(self.notebook_studio_tab, "status_message"):
            try:
                self.notebook_studio_tab.status_message.connect(self._on_suite_status_message)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting notebook_studio_tab.status_message", exc)

        self.tabs.addTab(self.notebook_studio_tab, "Notebook Studio")

        # 3. Wave H Local Visual Git Collaboration Panel
        self.git_collab_panel: Any = None
        self._lan_sync_server: Any = None
        self.ui_locale: str = "en"
        try:
            from .git_collab_panel import GitCollabPanel

            proj_root = getattr(getattr(self, "project", None), "root_dir", None)
            self.git_collab_panel = GitCollabPanel(repo_path=proj_root, parent=self)
        except Exception as exc:
            log_suppressed(_logger, "GitCollabPanel unavailable; mounting headless stub", exc)
            self.git_collab_panel = _HeadlessStubWidget(self) if _HeadlessStubWidget is not None else QWidget(self)

        if hasattr(self.git_collab_panel, "status_message"):
            try:
                self.git_collab_panel.status_message.connect(self._on_suite_status_message)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting git_collab_panel.status_message", exc)

        self.tabs.addTab(self.git_collab_panel, "Git Collab")

        # Register dedicated tab workspaces so existing 5 Activity Rail workspaces keep exact tab counts
        if hasattr(self, "_workspace_tabs") and isinstance(self._workspace_tabs, dict):
            self._workspace_tabs["slides"] = [self.slide_studio_tab]
            self._workspace_tabs["notebook"] = [self.notebook_studio_tab]
            self._workspace_tabs["git"] = [self.git_collab_panel]
        if hasattr(self, "_workspace_last_tab") and isinstance(self._workspace_last_tab, dict):
            self._workspace_last_tab["slides"] = self.slide_studio_tab
            self._workspace_last_tab["notebook"] = self.notebook_studio_tab
            self._workspace_last_tab["git"] = self.git_collab_panel
        if hasattr(self, "_tab_to_workspace") and isinstance(self._tab_to_workspace, dict):
            self._tab_to_workspace[id(self.slide_studio_tab)] = "slides"
            self._tab_to_workspace[id(self.notebook_studio_tab)] = "notebook"
            self._tab_to_workspace[id(self.git_collab_panel)] = "git"

        self._init_project_file_explorer()
        self._init_focus_preset_selector()
        self._init_compact_language_selector()
        self._apply_saved_locale_if_non_english()
        self._apply_window_accessibility_pass()

    def _init_project_file_explorer(self) -> None:
        """Mount the Overleaf / VS Code-style Physical Project Files Explorer on the left dock area."""
        self.project_explorer_dock: Any = None
        self.project_file_explorer: Any = None
        self.project_explorer_visible: bool = True
        self._explorer_root_dir: Optional[str] = None
        self._last_explorer_opened_file: Optional[str] = None
        self._last_explorer_route: Optional[str] = None
        self._last_preview_asset_path: Optional[str] = None

        proj_root = getattr(getattr(self, "project", None), "root_dir", None)
        initial_root = proj_root if (proj_root and os.path.isdir(str(proj_root))) else None

        try:
            from .project_file_explorer import ProjectFileExplorerDock

            self.project_explorer_dock = ProjectFileExplorerDock(
                project_root=initial_root,
                parent=self,
            )
            self.project_file_explorer = getattr(
                self.project_explorer_dock, "explorer", self.project_explorer_dock
            )
        except Exception as exc:
            log_suppressed(_logger, "ProjectFileExplorerDock unavailable; mounting headless stub", exc)
            self.project_explorer_dock = _HeadlessStubWidget(self) if _HeadlessStubWidget is not None else QWidget(self)
            self.project_file_explorer = self.project_explorer_dock

        if hasattr(self, "addDockWidget") and hasattr(Qt, "DockWidgetArea"):
            try:
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea,
                    self.project_explorer_dock,
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed adding ProjectFileExplorerDock to left dock area", exc)

        if hasattr(self.project_explorer_dock, "file_activated"):
            try:
                self.project_explorer_dock.file_activated.connect(
                    self._on_project_explorer_file_activated
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting project_explorer_dock.file_activated", exc)

        if hasattr(self.project_explorer_dock, "project_root_changed"):
            try:
                self.project_explorer_dock.project_root_changed.connect(
                    self._on_project_explorer_root_changed
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting project_explorer_dock.project_root_changed", exc)

        if hasattr(self.project_explorer_dock, "status_message"):
            try:
                self.project_explorer_dock.status_message.connect(self._on_suite_status_message)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting project_explorer_dock.status_message", exc)

        if hasattr(self.project_explorer_dock, "visibilityChanged"):
            try:
                self.project_explorer_dock.visibilityChanged.connect(
                    self._on_project_explorer_visibility_changed
                )
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting project_explorer_dock.visibilityChanged", exc)

        # Sync explorer root automatically when MainWindow opens or creates a project (zero edits to main_window.py)
        if not getattr(self, "_explorer_project_hooks_installed", False):
            self._explorer_project_hooks_installed = True
            for hook_name in ("open_project", "create_new_project"):
                orig_fn = getattr(self, hook_name, None)
                if callable(orig_fn):
                    def _wrap_project_lifecycle(fn: Any) -> Any:
                        @functools.wraps(fn)
                        def _wrapped(*args: Any, **kwargs: Any) -> Any:
                            ok = fn(*args, **kwargs)
                            if ok:
                                self.sync_project_explorer_root()
                            return ok
                        return _wrapped

                    try:
                        setattr(self, hook_name, _wrap_project_lifecycle(orig_fn))
                    except Exception as exc:
                        log_suppressed(_logger, f"Failed binding project explorer hook on {hook_name}", exc)

            # Guard _rebuild_recent_projects_menu against PySide6 6.10 QMenu wrapper lifetime edge cases
            orig_rebuild_recent = getattr(self, "_rebuild_recent_projects_menu", None)
            if callable(orig_rebuild_recent):
                def _wrap_rebuild_recent(fn: Any) -> Any:
                    @functools.wraps(fn)
                    def _safe_rebuild_recent(*args: Any, **kwargs: Any) -> Any:
                        self._ensure_recent_projects_menu_alive()
                        return fn(*args, **kwargs)
                    return _safe_rebuild_recent

                try:
                    setattr(self, "_rebuild_recent_projects_menu", _wrap_rebuild_recent(orig_rebuild_recent))
                except Exception as exc:
                    log_suppressed(_logger, "Failed binding safe _rebuild_recent_projects_menu wrapper", exc)

        # Ensure wide editor ribbons/toolbars never lock MainWindow wider than compact 1366x768 displays
        self._relax_wide_ribbon_min_widths()

    def _relax_wide_ribbon_min_widths(self) -> None:
        """Allow tabs and wide editor ribbon bars to shrink horizontally so 1366x768 laptop viewports never clip."""
        from . import qt_compat as _qtc

        if not _qtc.QT_AVAILABLE or _qtc.QtWidgets is None:
            return
        qsp = getattr(_qtc.QtWidgets, "QSizePolicy", None)
        qwidget_cls = getattr(_qtc.QtWidgets, "QWidget", None)
        qsplitter_cls = getattr(_qtc.QtWidgets, "QSplitter", None)
        policy_enum = getattr(qsp, "Policy", None) if qsp is not None else None
        ignored_pol = getattr(policy_enum, "Ignored", None) if policy_enum is not None else None
        if qsp is None or ignored_pol is None:
            return

        def _relax_horiz(widget: Any) -> None:
            if widget is None:
                return
            if callable(getattr(widget, "setMinimumWidth", None)):
                widget.setMinimumWidth(0)
            if callable(getattr(widget, "sizePolicy", None)) and callable(getattr(widget, "setSizePolicy", None)):
                sp = widget.sizePolicy()
                widget.setSizePolicy(ignored_pol, sp.verticalPolicy())

        wide_names = frozenset({
            "LatexRibbonBar",
            "MarkdownToolbar",
            "DocxFileRibbon",
            "PlottrToolbar",
            "DocxRibbonTabContent",
            "DocxPageSetupBar",
            "LatexHeaderBar",
        })
        tabs = getattr(self, "tabs", None)
        if tabs is not None:
            try:
                _relax_horiz(tabs)
                if callable(getattr(tabs, "tabBar", None)):
                    tb = tabs.tabBar()
                    if tb is not None and callable(getattr(tb, "setUsesScrollButtons", None)):
                        tb.setUsesScrollButtons(True)
                if callable(getattr(tabs, "count", None)) and callable(getattr(tabs, "widget", None)):
                    for idx in range(tabs.count()):
                        _relax_horiz(tabs.widget(idx))
                if qwidget_cls is not None and callable(getattr(tabs, "findChild", None)):
                    stacked = tabs.findChild(qwidget_cls, "qt_tabwidget_stackedwidget")
                    _relax_horiz(stacked)
                parent_w = tabs.parentWidget() if callable(getattr(tabs, "parentWidget", None)) else None
                while parent_w is not None and parent_w is not self:
                    _relax_horiz(parent_w)
                    parent_w = parent_w.parentWidget() if callable(getattr(parent_w, "parentWidget", None)) else None
            except Exception as exc:
                log_suppressed(_logger, "Failed relaxing QTabWidget horizontal minimum width", exc)
        if callable(getattr(self, "centralWidget", None)):
            try:
                cw = self.centralWidget()
                _relax_horiz(cw)
                if cw is not None and qsplitter_cls is not None and callable(getattr(cw, "findChildren", None)):
                    for sp_w in cw.findChildren(qsplitter_cls):
                        _relax_horiz(sp_w)
                        for idx in range(sp_w.count()):
                            child_w = sp_w.widget(idx)
                            if child_w is not None and child_w.objectName() != "BinderContainer":
                                _relax_horiz(child_w)
            except Exception as exc:
                log_suppressed(_logger, "Failed relaxing centralWidget horizontal minimum width", exc)
        if callable(getattr(self, "statusBar", None)):
            try:
                _relax_horiz(self.statusBar())
            except Exception as exc:
                log_suppressed(_logger, "Failed relaxing statusBar horizontal minimum width", exc)
        if qwidget_cls is not None and callable(getattr(self, "findChildren", None)):
            try:
                for child in self.findChildren(qwidget_cls):
                    if child.objectName() in wide_names:
                        _relax_horiz(child)
            except Exception as exc:
                log_suppressed(_logger, "Failed relaxing wide ribbon minimum widths", exc)
        if callable(getattr(self, "setMinimumSize", None)):
            try:
                self.setMinimumSize(960, 580)
            except Exception as exc:
                log_suppressed(_logger, "Failed setting compact minimum size on MainWindow", exc)

    def _on_project_explorer_visibility_changed(self, visible: bool) -> None:
        self.project_explorer_visible = bool(visible)
        act = getattr(self, "act_toggle_project_explorer", None)
        if act is not None and hasattr(act, "setChecked"):
            try:
                act.setChecked(bool(visible))
            except Exception as exc:
                log_suppressed(_logger, "Failed syncing act_toggle_project_explorer state", exc)

    def toggle_project_explorer(self, visible: Optional[bool] = None) -> bool:
        """Toggle or explicitly set visibility of the left Project Files Explorer dock."""
        dock = getattr(self, "project_explorer_dock", None)
        if dock is None:
            return False
        currently_shown = (
            not bool(dock.isHidden())
            if hasattr(dock, "isHidden")
            else bool(getattr(self, "project_explorer_visible", True))
        )
        target = (not currently_shown) if visible is None else bool(visible)
        try:
            dock.setVisible(target)
            if target and hasattr(dock, "raise_"):
                dock.raise_()
        except Exception as exc:
            log_suppressed(_logger, "Failed toggling ProjectFileExplorerDock visibility", exc)
        self.project_explorer_visible = target
        act = getattr(self, "act_toggle_project_explorer", None)
        if act is not None and hasattr(act, "setChecked"):
            try:
                act.setChecked(target)
            except Exception as exc:
                log_suppressed(_logger, "Failed updating act_toggle_project_explorer check state", exc)
        return target

    def sync_project_explorer_root(self, root_dir: Optional[str] = None) -> Optional[str]:
        """Synchronize the Project File Explorer dock root with the active project or specified folder."""
        dock = getattr(self, "project_explorer_dock", None)
        target = root_dir or getattr(getattr(self, "project", None), "root_dir", None)
        if dock is None or not target or not os.path.isdir(str(target)):
            return None
        if not hasattr(dock, "set_project_root"):
            return None
        try:
            resolved = dock.set_project_root(target)
            resolved_str = str(resolved)
            self._explorer_root_dir = resolved_str
            return resolved_str
        except Exception as exc:
            log_suppressed(_logger, f"Failed syncing ProjectFileExplorerDock root to {target!r}", exc)
            return None

    def _on_project_explorer_root_changed(self, root_path: str) -> None:
        """Propagate explorer root changes cleanly to TeX, Markdown, and Git views."""
        if not root_path or not os.path.isdir(str(root_path)):
            return
        self._explorer_root_dir = str(root_path)
        latex_tab = getattr(self, "latex_editor_tab", None)
        if latex_tab is not None and hasattr(latex_tab, "set_project_dir"):
            try:
                if getattr(latex_tab, "_project_dir", None) != os.path.abspath(str(root_path)):
                    latex_tab.set_project_dir(str(root_path))
            except Exception as exc:
                log_suppressed(_logger, "Failed syncing explorer root to latex_editor_tab", exc)
        git_panel = getattr(self, "git_collab_panel", None)
        if git_panel is not None and hasattr(git_panel, "set_repo_path"):
            try:
                if getattr(git_panel, "repo_path", None) != os.path.realpath(os.path.abspath(str(root_path))):
                    git_panel.set_repo_path(str(root_path))
            except Exception as exc:
                log_suppressed(_logger, "Failed syncing explorer root to git_collab_panel", exc)

    def _activate_suite_workspace_tab(self, workspace_key: str, widget: Any) -> None:
        """Safely switch to a studio workspace tab without crashing on missing optional editors."""
        if widget is None:
            return
        if hasattr(self, "set_workspace") and hasattr(self, "_workspace_tabs") and workspace_key in self._workspace_tabs:
            try:
                self.set_workspace(workspace_key, target_widget=widget)
                return
            except Exception as exc:
                log_suppressed(_logger, f"set_workspace({workspace_key!r}) failed while opening explorer file", exc)
        tabs = getattr(self, "tabs", None)
        if tabs is not None and hasattr(tabs, "setCurrentWidget"):
            try:
                tabs.setCurrentWidget(widget)
            except Exception as exc:
                log_suppressed(_logger, "tabs.setCurrentWidget() failed while opening explorer file", exc)

    def _set_editor_text_safely(self, editor: Any, content: str) -> bool:
        """Load text into an editor while guarding against overwriting active Scrivener binder items."""
        if editor is None or not hasattr(editor, "set_text"):
            return False
        prev_sync = getattr(self, "_syncing_document_views", False)
        self._syncing_document_views = True
        try:
            editor.set_text(content)
            return True
        except Exception as exc:
            log_suppressed(_logger, f"Failed setting text on {type(editor).__name__}", exc)
            return False
        finally:
            self._syncing_document_views = prev_sync

    def _on_project_explorer_file_activated(self, file_path: str) -> Dict[str, Any]:
        """Route a double-clicked/activated physical file into the appropriate Multi-Writer studio/editor."""
        from .project_file_explorer import is_within_root, route_for_extension

        if not file_path:
            return {"ok": False, "path": "", "route": "unknown", "target": ""}

        path_obj = Path(file_path).resolve(strict=False)
        if not path_obj.is_file():
            self._on_suite_status_message(f"File not found: {path_obj.name}")
            return {"ok": False, "path": str(path_obj), "route": "unknown", "target": ""}

        dock = getattr(self, "project_explorer_dock", None)
        active_root = dock.project_root() if (dock is not None and callable(getattr(dock, "project_root", None))) else None
        if active_root is not None and not is_within_root(active_root, path_obj):
            _logger.warning("Blocked opening explorer file outside active root: %s", path_obj)
            return {"ok": False, "path": str(path_obj), "route": "blocked", "target": ""}

        # Sync explorer root to file's parent directory if explorer had no root yet
        if active_root is None and dock is not None and hasattr(dock, "set_project_root"):
            try:
                dock.set_project_root(path_obj.parent)
            except Exception as exc:
                log_suppressed(_logger, "Failed syncing explorer root from activated file parent", exc)

        route = route_for_extension(path_obj)
        ext = path_obj.suffix.lower()
        self._last_explorer_opened_file = str(path_obj)
        self._last_explorer_route = route
        target_name = ""

        if route == "latex":
            latex_tab = getattr(self, "latex_editor_tab", None)
            if latex_tab is not None:
                try:
                    content = path_obj.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    log_suppressed(_logger, f"Failed reading LaTeX file {str(path_obj)!r}", exc)
                    return {"ok": False, "path": str(path_obj), "route": route, "target": ""}
                self._activate_suite_workspace_tab("write", latex_tab)
                self._set_editor_text_safely(latex_tab, content)
                if active_root is not None and hasattr(latex_tab, "_current_file_rel_path"):
                    try:
                        latex_tab._current_file_rel_path = path_obj.relative_to(active_root).as_posix()
                    except ValueError as exc:
                        log_suppressed(_logger, "Could not set relative path on latex_editor_tab", exc)
                target_name = "latex_editor_tab"
                self._on_suite_status_message(f"Opened LaTeX file: {path_obj.name}")

        elif route in ("markdown", "code", "unknown"):
            ed_tab = getattr(self, "editor_tab", None)
            if ed_tab is not None:
                try:
                    content = path_obj.read_text(encoding="utf-8", errors="replace")
                except OSError as exc:
                    log_suppressed(_logger, f"Failed reading text/code file {str(path_obj)!r}", exc)
                    return {"ok": False, "path": str(path_obj), "route": route, "target": ""}
                self._activate_suite_workspace_tab("write", ed_tab)
                self._set_editor_text_safely(ed_tab, content)
                target_name = "editor_tab"
                label = "Code" if route == "code" else "Markdown"
                self._on_suite_status_message(f"Opened {label} file: {path_obj.name}")

        elif route == "word":
            docx_tab = getattr(self, "docx_tab", None)
            if docx_tab is not None:
                self._activate_suite_workspace_tab("write", docx_tab)
                target_name = "docx_tab"
                if ext == ".docx" and hasattr(docx_tab, "import_docx"):
                    try:
                        docx_tab.import_docx(str(path_obj), preserve_redlines=True)
                    except Exception as exc:
                        log_suppressed(_logger, f"Failed importing DOCX {str(path_obj)!r} into DocxEditorTab", exc)
                elif ext in (".odt", ".rtf"):
                    try:
                        text = path_obj.read_text(encoding="utf-8", errors="replace")
                        self._set_editor_text_safely(docx_tab, text)
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed reading Word/ODT/RTF file {str(path_obj)!r}", exc)
                self._on_suite_status_message(f"Opened Word document: {path_obj.name}")

        elif route == "datastudio":
            ds_tab = getattr(self, "data_studio_tab", None)
            if ds_tab is not None:
                self._activate_suite_workspace_tab("data", ds_tab)
                target_name = "data_studio_tab"
                if hasattr(ds_tab, "load_file"):
                    try:
                        ds_tab.load_file(str(path_obj))
                    except Exception as exc:
                        log_suppressed(_logger, f"Failed loading dataset {str(path_obj)!r} in Data Studio", exc)
                self._on_suite_status_message(f"Opened dataset in Data Studio: {path_obj.name}")

        elif route == "sql":
            sql_panel = self.open_sql_studio()
            target_name = "sql_studio"
            if sql_panel is not None:
                if ext == ".sql":
                    try:
                        sql_text = path_obj.read_text(encoding="utf-8", errors="replace")
                        sql_editor = getattr(sql_panel, "sql_editor", None)
                        if sql_editor is not None and hasattr(sql_editor, "setPlainText"):
                            sql_editor.setPlainText(sql_text)
                    except OSError as exc:
                        log_suppressed(_logger, f"Failed reading SQL script {str(path_obj)!r}", exc)
                elif ext in (".sqlite", ".sqlite3", ".db") and hasattr(sql_panel, "attach_sqlite_db"):
                    try:
                        sql_panel.attach_sqlite_db(str(path_obj), read_only=True)
                    except Exception as exc:
                        log_suppressed(_logger, f"Failed attaching SQLite database {str(path_obj)!r}", exc)
            self._on_suite_status_message(f"Opened SQL file: {path_obj.name}")

        elif route == "references":
            ref_tab = getattr(self, "ref_tab", None)
            if ref_tab is not None:
                self._activate_suite_workspace_tab("cite", ref_tab)
                target_name = "ref_tab"
            ref_mgr = getattr(self, "ref_manager", None)
            if ref_mgr is not None:
                try:
                    if ext == ".bib" and hasattr(ref_mgr, "import_bibtex"):
                        ref_mgr.import_bibtex(str(path_obj))
                    elif ext == ".ris" and hasattr(ref_mgr, "import_ris"):
                        ref_mgr.import_ris(str(path_obj))
                    elif ext == ".csl" and hasattr(ref_mgr, "import_csl_json"):
                        ref_mgr.import_csl_json(str(path_obj))
                    if ref_tab is not None and hasattr(ref_tab, "_refresh_table"):
                        ref_tab._refresh_table()
                except Exception as exc:
                    log_suppressed(_logger, f"Failed importing reference file {str(path_obj)!r}", exc)
            self._on_suite_status_message(f"Opened references file: {path_obj.name}")

        elif route == "notebook":
            nb_tab = self.open_notebook_studio()
            target_name = "notebook_studio_tab"
            if nb_tab is not None and hasattr(nb_tab, "load_ipynb"):
                try:
                    nb_tab.load_ipynb(str(path_obj))
                except Exception as exc:
                    log_suppressed(_logger, f"Failed loading notebook {str(path_obj)!r}", exc)
            self._on_suite_status_message(f"Opened Notebook: {path_obj.name}")

        elif route == "preview":
            self._last_preview_asset_path = str(path_obj)
            ed_tab = getattr(self, "editor_tab", None)
            if ext == ".mmd" and ed_tab is not None:
                try:
                    mmd_src = path_obj.read_text(encoding="utf-8", errors="replace")
                    fenced = mmd_src if "```mermaid" in mmd_src else f"```mermaid\n{mmd_src.rstrip()}\n```\n"
                    self._activate_suite_workspace_tab("write", ed_tab)
                    self._set_editor_text_safely(ed_tab, fenced)
                    target_name = "editor_tab"
                except OSError as exc:
                    log_suppressed(_logger, f"Failed reading Mermaid diagram {str(path_obj)!r}", exc)
            elif ext == ".svg" and ed_tab is not None:
                try:
                    svg_src = path_obj.read_text(encoding="utf-8", errors="replace")
                    self._activate_suite_workspace_tab("write", ed_tab)
                    self._set_editor_text_safely(ed_tab, svg_src)
                    target_name = "editor_tab"
                except OSError as exc:
                    log_suppressed(_logger, f"Failed reading SVG file {str(path_obj)!r}", exc)
            else:
                shelf = getattr(self, "asset_shelf", None)
                if shelf is not None and hasattr(shelf, "raise_"):
                    try:
                        shelf.raise_()
                    except Exception as exc:
                        log_suppressed(_logger, "Failed raising asset_shelf for image preview", exc)
                target_name = "preview"
            self._on_suite_status_message(f"Previewing asset: {path_obj.name}")

        return {"ok": True, "path": str(path_obj), "route": route, "target": target_name}

    open_file_from_explorer = _on_project_explorer_file_activated

    def _init_focus_preset_selector(self) -> None:
        """Mount a compact Focus Preset pill selector in the status bar without disrupting startup tabs."""
        if getattr(self, "focus_preset_combo", None) is not None:
            return
        from .focus_presets import (
            DEFAULT_FOCUS_PRESET_ID,
            FOCUS_PRESET_LIST,
            load_focus_preset,
        )

        self._syncing_focus_preset_combo = False
        self.active_focus_preset: str = DEFAULT_FOCUS_PRESET_ID
        try:
            saved_preset = load_focus_preset()
            if saved_preset:
                self.active_focus_preset = saved_preset
        except Exception as exc:
            log_suppressed(_logger, "Failed loading persisted focus preset preference", exc)

        self.focus_preset_combo: Any = QComboBox(self)
        self.focus_preset_combo.setObjectName("focusPresetCombo")
        self.focus_preset_combo.setToolTip(
            "Switch Workspace Focus Preset (filters visible studio tabs; all features stay in Ctrl+K)"
        )
        for preset in FOCUS_PRESET_LIST:
            self.focus_preset_combo.addItem(preset.label, preset.id)

        init_idx = self.focus_preset_combo.findData(self.active_focus_preset)
        if init_idx >= 0:
            self._syncing_focus_preset_combo = True
            try:
                self.focus_preset_combo.setCurrentIndex(init_idx)
            finally:
                self._syncing_focus_preset_combo = False

        self.focus_preset_combo.currentIndexChanged.connect(self._on_focus_preset_combo_changed)
        if callable(getattr(self, "statusBar", None)):
            try:
                sb = self.statusBar()
                if sb is not None and hasattr(sb, "addPermanentWidget"):
                    sb.addPermanentWidget(self.focus_preset_combo)
            except Exception as exc:
                log_suppressed(_logger, "Could not mount Focus Preset selector on statusBar", exc)

        self._init_tools_drawer_button()

    def _init_tools_drawer_button(self) -> None:
        """Mount a calm '+ Tools' opt-in module drawer button so hidden modules open in one click."""
        if getattr(self, "tools_drawer_btn", None) is not None:
            return
        try:
            btn = QPushButton("+ Tools ▾", self)
            btn.setObjectName("toolsDrawerButton")
            btn.setToolTip(
                "Reveal and open any specialist studio module on demand without switching to Full Suite"
            )
            menu = QMenu(btn)
            groups = (
                (
                    "Publishing & Slides",
                    (
                        ("Word (DOCX)", "CodexPage — Paginated Word & ODT (.docx)"),
                        ("Slide Studio", "PodiumStage — Slides & Beamer (.pptx)"),
                        ("Asset Shelf", "Tabularium & ChromaPlot — Tables & Figures Shelf"),
                    ),
                ),
                (
                    "Fiction, Binder & Narrative",
                    (
                        ("Scrivenings", "BookSpine — Composite Manuscript View"),
                        ("Corkboard", "BookSpine — Corkboard Index Cards"),
                        ("Outliner", "BookSpine — Structural Outliner"),
                        ("Timeline", "ThreadLine — 2D Plotlines & Chronology"),
                        ("Characters", "PersonaIndex — Character & World Bible"),
                    ),
                ),
                (
                    "Notebooks, ETL & Versioning",
                    (
                        ("Notebook Studio", "KernelPad — Offline Python/R/SQL Notebooks"),
                        ("Diff Viewer", "DeltaTrace — Visual Manuscript Diff"),
                        ("Git Collab", "DeltaTrace — Local Git History & Merge"),
                    ),
                ),
            )
            for heading, items in groups:
                sub = menu.addMenu(heading)
                for tab_canonical, label in items:
                    act = QAction(label, self)
                    act.triggered.connect(
                        lambda _c=False, tname=tab_canonical: self.reveal_and_activate_tab(tname)
                    )
                    sub.addAction(act)
            if hasattr(btn, "setMenu"):
                btn.setMenu(menu)
            self.tools_drawer_btn: Any = btn
            self._tools_drawer_menu: Any = menu
            if callable(getattr(self, "statusBar", None)):
                sb = self.statusBar()
                if sb is not None and hasattr(sb, "addPermanentWidget"):
                    sb.addPermanentWidget(btn)
        except Exception as exc:
            log_suppressed(_logger, "Could not mount + Tools drawer button", exc)
            self.tools_drawer_btn = None

    def reveal_and_activate_tab(self, canonical_tab_name: str) -> bool:
        """Reveal a single hidden studio tab on demand and activate it without leaving Focus Mode."""
        tabs = getattr(self, "tabs", None)
        if tabs is None or not callable(getattr(tabs, "count", None)):
            return False
        from .focus_presets import _build_reverse_i18n_tab_map, _get_cached_orig_tabs, _resolve_tab_canonical_and_live, _set_tab_visible_safe

        target_norm = str(canonical_tab_name or "").strip().lower()
        cached_orig = _get_cached_orig_tabs(tabs)
        rev = _build_reverse_i18n_tab_map()
        for idx in range(int(tabs.count())):
            canon, live = _resolve_tab_canonical_and_live(tabs, idx, cached_orig, rev)
            if canon.lower() == target_norm or live.lower() == target_norm:
                prev_sw = getattr(self, "_switching_workspace", False)
                if hasattr(self, "_switching_workspace"):
                    self._switching_workspace = True
                try:
                    _set_tab_visible_safe(tabs, idx, True)
                    if callable(getattr(tabs, "setCurrentIndex", None)):
                        tabs.setCurrentIndex(idx)
                finally:
                    if hasattr(self, "_switching_workspace"):
                        self._switching_workspace = prev_sw
                return True
        return False

    def _on_focus_preset_combo_changed(self, *_args: Any) -> None:
        if getattr(self, "_syncing_focus_preset_combo", False):
            return
        preset_id = self.focus_preset_combo.currentData()
        if isinstance(preset_id, str) and preset_id:
            self.apply_focus_preset(preset_id, persist=True)

    def _init_compact_language_selector(self) -> None:
        """Mount a compact visible EN/ES/FR/DE/AR/HE selector in the status bar when available."""
        if getattr(self, "suite_lang_combo", None) is not None:
            return
        self._syncing_lang_combo = False
        self.suite_lang_combo: Any = QComboBox(self)
        self.suite_lang_combo.setObjectName("SuiteLanguageQuickCombo")
        self.suite_lang_combo.setToolTip("Switch UI language (EN / ES / FR / DE / AR / HE)")
        for code, short_lbl in (
            ("en", "EN"),
            ("es", "ES"),
            ("fr", "FR"),
            ("de", "DE"),
            ("ar", "AR"),
            ("he", "HE"),
        ):
            self.suite_lang_combo.addItem(short_lbl, code)
        self.suite_lang_combo.currentIndexChanged.connect(self._on_suite_lang_combo_changed)
        if callable(getattr(self, "statusBar", None)):
            try:
                sb = self.statusBar()
                if sb is not None and hasattr(sb, "addPermanentWidget"):
                    sb.addPermanentWidget(self.suite_lang_combo)
            except Exception as exc:
                log_suppressed(_logger, "Could not mount compact language selector on statusBar", exc)

    def _on_suite_lang_combo_changed(self, *_args: Any) -> None:
        if getattr(self, "_syncing_lang_combo", False):
            return
        code = self.suite_lang_combo.currentData()
        if isinstance(code, str) and code and code != getattr(self, "ui_locale", "en"):
            self.switch_ui_language(code)

    def _apply_saved_locale_if_non_english(self) -> None:
        """Load persisted locale preference if available and apply silently when non-English."""
        try:
            from ..core.i18n import load_locale_preference
        except ImportError as exc:
            log_suppressed(_logger, "load_locale_preference not yet available in core.i18n", exc)
            return
        try:
            saved = str(load_locale_preference() or "en").strip().lower()
            if saved and saved != "en":
                self.switch_ui_language(saved, persist=False)
        except Exception as exc:
            log_suppressed(_logger, "Failed restoring persisted UI locale preference", exc)

    # ------------------------------------------------------------------
    # Workspace Navigation & Focus Helpers
    # ------------------------------------------------------------------

    def open_slide_studio(self, *, sync_from_active: bool = False) -> Any:
        """Activate Slide Studio tab, optionally seeding from the active manuscript."""
        tab = getattr(self, "slide_studio_tab", None)
        if tab is None:
            return None
        if sync_from_active or not getattr(self, "_slides_initial_synced", False):
            self._sync_active_doc_to_slide_studio(force=sync_from_active)
        if hasattr(self, "_workspace_tabs") and "slides" in self._workspace_tabs:
            self.set_workspace("slides", target_widget=tab)
        elif hasattr(self, "tabs") and hasattr(self.tabs, "setCurrentWidget"):
            self.tabs.setCurrentWidget(tab)
        return tab

    def open_notebook_studio(self) -> Any:
        """Activate Notebook Studio (`.ipynb`) tab."""
        tab = getattr(self, "notebook_studio_tab", None)
        if tab is None:
            return None
        if hasattr(self, "_workspace_tabs") and "notebook" in self._workspace_tabs:
            self.set_workspace("notebook", target_widget=tab)
        elif hasattr(self, "tabs") and hasattr(self.tabs, "setCurrentWidget"):
            self.tabs.setCurrentWidget(tab)
        return tab

    def open_sql_studio(self) -> Any:
        """Activate Data Studio and focus the embedded Offline SQL Studio sub-tab."""
        ds_tab = getattr(self, "data_studio_tab", None)
        if ds_tab is None:
            return None
        if hasattr(self, "_workspace_tabs") and "data" in self._workspace_tabs:
            self.set_workspace("data", target_widget=ds_tab)
        elif hasattr(self, "tabs") and hasattr(self.tabs, "setCurrentWidget"):
            self.tabs.setCurrentWidget(ds_tab)

        # Focus SQL Studio sub-tab cleanly regardless of internal DataStudioWidget layout name
        for method_name in ("open_sql_studio", "focus_sql_studio", "show_sql_studio"):
            fn = getattr(ds_tab, method_name, None)
            if callable(fn):
                try:
                    fn()
                    return ds_tab
                except Exception as exc:
                    log_suppressed(_logger, f"Failed invoking data_studio_tab.{method_name}()", exc)

        sql_panel = (
            getattr(ds_tab, "sql_studio_panel", None)
            or getattr(ds_tab, "sql_panel", None)
            or getattr(ds_tab, "sql_studio", None)
        )
        for tab_attr in ("sub_tabs", "tabs", "workspace_tabs", "right_tabs", "main_tabs", "tab_widget"):
            tw = getattr(ds_tab, tab_attr, None)
            if tw is None or not hasattr(tw, "count"):
                continue
            try:
                if sql_panel is not None and hasattr(tw, "indexOf"):
                    idx = tw.indexOf(sql_panel)
                    if idx >= 0 and hasattr(tw, "setCurrentIndex"):
                        tw.setCurrentIndex(idx)
                        return sql_panel
                if hasattr(tw, "tabText") and hasattr(tw, "setCurrentIndex"):
                    for i in range(tw.count()):
                        if "sql" in str(tw.tabText(i)).lower():
                            tw.setCurrentIndex(i)
                            return tw.widget(i) if hasattr(tw, "widget") else ds_tab
            except Exception as exc:
                log_suppressed(_logger, f"Failed selecting SQL sub-tab on data_studio_tab.{tab_attr}", exc)
        return sql_panel or ds_tab

    # ------------------------------------------------------------------
    # Active Document Sync & Signal Handlers
    # ------------------------------------------------------------------

    def _get_suite_active_markdown(self) -> str:
        """Retrieve current manuscript content normalized to Markdown."""
        raw = ""
        if hasattr(self, "_get_active_document_text"):
            try:
                raw = self._get_active_document_text() or ""
            except Exception as exc:
                log_suppressed(_logger, "Failed reading active document text for suite studio", exc)
        if not raw and hasattr(self, "editor_tab") and self.editor_tab is not None and hasattr(self.editor_tab, "get_text"):
            try:
                raw = self.editor_tab.get_text() or ""
            except Exception as exc:
                log_suppressed(_logger, "Failed reading editor_tab text for suite studio", exc)
        if raw and hasattr(self, "_document_to_markdown"):
            try:
                return self._document_to_markdown(raw) or raw
            except Exception as exc:
                log_suppressed(_logger, "Failed normalizing document to Markdown for suite studio", exc)
        return raw

    def _sync_active_doc_to_slide_studio(self, *, force: bool = False) -> int:
        """Seed Slide Studio from active Markdown when empty or when explicitly requested."""
        tab = getattr(self, "slide_studio_tab", None)
        if tab is None or not hasattr(tab, "load_from_markdown"):
            return 0
        if not force and getattr(self, "_slides_initial_synced", False):
            return 0
        md_text = self._get_suite_active_markdown()
        if not md_text.strip():
            return 0
        base_dir = getattr(getattr(self, "project", None), "root_dir", None)
        try:
            count = int(tab.load_from_markdown(md_text, base_dir=base_dir) or 0)
            self._slides_initial_synced = True
            return count
        except Exception as exc:
            log_suppressed(_logger, "Failed syncing active document into SlideDeckStudioTab", exc)
            return 0

    def _sync_suite_tab_on_activated(self, dest: Any) -> None:
        """Respond when Slide Studio, Notebook Studio, or Git Collab becomes the active tab."""
        if dest is None:
            return
        if dest is getattr(self, "slide_studio_tab", None):
            if not getattr(self, "_slides_initial_synced", False):
                self._sync_active_doc_to_slide_studio(force=False)
        elif dest is getattr(self, "git_collab_panel", None):
            proj_root = getattr(getattr(self, "project", None), "root_dir", None)
            if proj_root and hasattr(dest, "set_repo_path"):
                try:
                    if getattr(dest, "repo_path", None) != os.path.realpath(os.path.abspath(str(proj_root))):
                        dest.set_repo_path(proj_root)
                    elif hasattr(dest, "refresh"):
                        dest.refresh()
                except Exception as exc:
                    log_suppressed(_logger, "Failed syncing project path to GitCollabPanel", exc)

    def _on_slides_synced_to_markdown(self, md_text: str) -> None:
        """Push edited slide deck Markdown back into the active document sync hub."""
        if md_text is None:
            return
        text = str(md_text)
        if hasattr(self, "editor_tab") and self.editor_tab is not None and hasattr(self.editor_tab, "set_text"):
            try:
                self.editor_tab.set_text(text)
            except Exception as exc:
                log_suppressed(_logger, "Failed setting Markdown editor text from Slide Studio", exc)

        active_id = getattr(self, "active_doc_id", None)
        if getattr(self, "project", None) is not None and active_id:
            if hasattr(self, "_doc_editor_modes") and isinstance(self._doc_editor_modes, dict):
                self._doc_editor_modes[active_id] = "markdown"
            self._pending_save_doc_id = active_id
            self._pending_save_text = text
            self._pending_save_from_scrivenings = False
            if hasattr(self, "save_debounce_timer") and self.save_debounce_timer is not None:
                self.save_debounce_timer.start(800)
            if hasattr(self, "sync_all_document_views"):
                try:
                    self.sync_all_document_views(source="markdown", text=text, doc_id=active_id, force=True)
                except Exception as exc:
                    log_suppressed(_logger, "Failed syncing slide Markdown across document views", exc)

        if hasattr(self, "_mark_modified"):
            self._mark_modified()
        if hasattr(self, "_update_document_stats_chip"):
            try:
                self._update_document_stats_chip(text)
            except Exception as exc:
                log_suppressed(_logger, "Failed updating stats chip after slide sync", exc)
        if hasattr(self, "set_workspace") and getattr(self, "editor_tab", None) is not None:
            self.set_workspace("write", target_widget=self.editor_tab)
        self._on_suite_status_message("Synced Slide Deck to Markdown")

    def _on_notebook_insert_into_document(self, content: str) -> None:
        """Insert Notebook cell output / Markdown into the active document editor."""
        if not content:
            return
        text = str(content)
        active_id = getattr(self, "active_doc_id", None)
        mode = getattr(self, "_doc_editor_modes", {}).get(active_id, "markdown") if active_id else "markdown"

        if mode == "latex" and hasattr(self, "_insert_data_to_latex_editor"):
            self._insert_data_to_latex_editor(text)
        elif hasattr(self, "_insert_data_to_markdown_editor"):
            self._insert_data_to_markdown_editor(text)
        elif hasattr(self, "editor_tab") and self.editor_tab is not None and hasattr(self.editor_tab, "insert_text_at_cursor"):
            self.editor_tab.insert_text_at_cursor(text)
        self._on_suite_status_message("Inserted Notebook content into manuscript")

    def _on_suite_status_message(self, message: str) -> None:
        """Display transient Wave F studio status messages on the main window status chip."""
        msg = str(message or "").strip()
        if not msg:
            return
        lbl = getattr(self, "status_lbl", None)
        if lbl is not None and hasattr(lbl, "setText"):
            lbl.setText(f"● {msg}")
            if hasattr(lbl, "setStyleSheet"):
                t = get_theme_tokens(getattr(self, "is_dark_theme", False), mode=getattr(self, "theme_mode", "light"))
                lbl.setStyleSheet(f"color: {t['accent_hover']}; font-weight: 600; padding: 0 10px;")

    # ------------------------------------------------------------------
    # Theme Propagation (Light / Dark / Book Sepia) & Clean Shutdown
    # ------------------------------------------------------------------

    def _apply_suite_tabs_theme(self) -> None:
        """Propagate canonical theme name (`'light' | 'dark' | 'sepia'`) to Wave F, Wave H & Wave M2 panels."""
        mode = str(getattr(self, "theme_mode", "light") or "light").strip().lower()
        if mode not in ("light", "dark", "sepia"):
            mode = "dark" if getattr(self, "is_dark_theme", False) else "light"
        for attr in ("slide_studio_tab", "notebook_studio_tab", "git_collab_panel", "project_explorer_dock"):
            widget = getattr(self, attr, None)
            if widget is None or not hasattr(widget, "apply_theme"):
                continue
            try:
                widget.apply_theme(mode)
            except TypeError:
                try:
                    widget.apply_theme(mode == "dark", mode=mode)
                except Exception as exc:
                    log_suppressed(_logger, f"Failed applying theme '{mode}' to {attr}", exc)
            except Exception as exc:
                log_suppressed(_logger, f"Failed applying theme '{mode}' to {attr}", exc)

        # Ensure explorer root stays synced once project is initialized
        dock = getattr(self, "project_explorer_dock", None)
        proj_root = getattr(getattr(self, "project", None), "root_dir", None)
        if (
            dock is not None
            and proj_root
            and callable(getattr(dock, "project_root", None))
            and dock.project_root() is None
        ):
            self.sync_project_explorer_root(proj_root)

    def _shutdown_suite_tabs(self) -> None:
        """Gracefully shut down Notebook kernels, Slide Studio, and Wave H LAN sync server on `closeEvent`."""
        nb_tab = getattr(self, "notebook_studio_tab", None)
        if nb_tab is not None and hasattr(nb_tab, "shutdown_kernels"):
            try:
                nb_tab.shutdown_kernels()
            except Exception as exc:
                log_suppressed(_logger, "Failed shutting down NotebookStudioTab kernels", exc)

        sl_tab = getattr(self, "slide_studio_tab", None)
        if sl_tab is not None and hasattr(sl_tab, "shutdown"):
            try:
                sl_tab.shutdown()
            except Exception as exc:
                log_suppressed(_logger, "Failed shutting down SlideDeckStudioTab", exc)

        self.stop_lan_sync_server()
        self.stop_read_aloud_tts()

    # ------------------------------------------------------------------
    # Command Palette & Menu Bar Actions
    # ------------------------------------------------------------------

    def _build_suite_command_palette_entries(self) -> List[Dict[str, Any]]:
        """Return Wave F/G/H/J Command Palette commands for studios, security, accessibility & plugins."""
        return [
            {
                "id": "ws:slides",
                "category": "Slides",
                "label": "Open Slide Studio",
                "shortcut": "",
                "keywords": "pptx powerpoint slide deck presentation impress notes",
                "callback": lambda: self.open_slide_studio(),
            },
            {
                "id": "ws:notebook",
                "category": "Notebook",
                "label": "Open Notebook Studio",
                "shortcut": "",
                "keywords": "ipynb jupyter rstudio notebook python r sql kernel cells",
                "callback": lambda: self.open_notebook_studio(),
            },
            {
                "id": "ws:sql",
                "category": "Data",
                "label": "Open SQL Studio",
                "shortcut": "",
                "keywords": "sql sqlite query database schema pivot tableau",
                "callback": lambda: self.open_sql_studio(),
            },
            {
                "id": "export:pptx",
                "category": "Export",
                "label": "Export PowerPoint (.pptx)",
                "shortcut": "",
                "keywords": "export pptx powerpoint slides presentation",
                "callback": lambda: self._export_pptx(),
            },
            {
                "id": "export:xlsx",
                "category": "Export",
                "label": "Export Excel Workbook (.xlsx)",
                "shortcut": "",
                "keywords": "export xlsx excel spreadsheet workbook formulas pivot",
                "callback": lambda: self._export_xlsx(),
            },
            {
                "id": "export:ipynb",
                "category": "Export",
                "label": "Export Jupyter Notebook (.ipynb)",
                "shortcut": "",
                "keywords": "export ipynb jupyter notebook python",
                "callback": lambda: self._export_ipynb(),
            },
            {
                "id": "import:scrivener",
                "category": "Import",
                "label": "Import Scrivener (.scriv)...",
                "shortcut": "",
                "keywords": "import scrivener scriv scrivx rtf binder manuscript",
                "callback": lambda: self._import_scrivener_project(),
            },
            {
                "id": "export:scrivener",
                "category": "Export",
                "label": "Export Scrivener (.scriv)...",
                "shortcut": "",
                "keywords": "export scrivener scriv scrivx rtf binder manuscript",
                "callback": lambda: self._export_scrivener_project(),
            },
            {
                "id": "ws:git",
                "category": "Collaboration",
                "label": "Open Git Panel",
                "shortcut": "",
                "keywords": "git local version control commit diff branch stage history",
                "callback": lambda: self.open_git_panel(),
            },
            {
                "id": "collab:lan_sync",
                "category": "Collaboration",
                "label": "Start/Join Encrypted LAN Sync",
                "shortcut": "",
                "keywords": "lan sync encrypted peer offline local network pairing conflict",
                "callback": lambda: self.open_lan_sync_dialog(),
            },
            {
                "id": "ui:language",
                "category": "View",
                "label": "Switch UI Language / RTL",
                "shortcut": "",
                "keywords": "i18n language locale translation rtl arabic hebrew spanish french german",
                "callback": lambda: self.switch_ui_language(),
            },
            {
                "id": "tool:a11y_audit",
                "category": "Accessibility",
                "label": "Run Accessibility Audit",
                "shortcut": "",
                "keywords": "accessibility a11y screen reader labels keyboard audit wcag",
                "callback": lambda: self.run_accessibility_audit(),
            },
            {
                "id": "insert:page_numbering",
                "category": "Insert",
                "label": "Insert Page Numbering Break",
                "shortcut": "",
                "keywords": "page number roman arabic frontmatter mainmatter section break titlepage",
                "callback": lambda: self.open_page_numbering_break_dialog(),
            },
            {
                "id": "tool:complex_table_builder",
                "category": "Insert",
                "label": "Complex Table Builder",
                "shortcut": "",
                "keywords": "table builder merge split colspan rowspan diagbox booktabs threeparttable",
                "callback": lambda: self.open_complex_table_builder(),
            },
            {
                "id": "tool:svg_annotator",
                "category": "Insert",
                "label": "SVG Figure Annotator",
                "shortcut": "",
                "keywords": "svg figure annotator arrow bezier callout badge stencil vector 600dpi",
                "callback": lambda: self.open_svg_figure_annotator(),
            },
            {
                "id": "tool:pdfa_preflight",
                "category": "Export",
                "label": "PDF/A-2b & Print Preflight",
                "shortcut": "",
                "keywords": "pdfa pdf/a archival ghostscript print kdp ingramspark spine visual preflight",
                "callback": lambda: self.open_pdfa_preflight_dialog(),
            },
            {
                "id": "security:encrypted_vault",
                "category": "Security",
                "label": "Encrypted Vault (Lock/Unlock)",
                "shortcut": "",
                "keywords": "vault encrypt decrypt aes256 gcm mwvault lock unlock offline password",
                "callback": lambda: self.open_encrypted_vault_dialog(),
            },
            {
                "id": "security:privacy_preflight",
                "category": "Security",
                "label": "Privacy & Secret Pre-Flight Scan",
                "shortcut": "",
                "keywords": "privacy phi popia secret scan redaction luhn mrn patient subject sample case api key preflight",
                "callback": lambda: self.run_privacy_preflight_scan(),
            },
            {
                "id": "tool:read_aloud_tts",
                "category": "Accessibility",
                "label": "Read Aloud (Offline TTS)",
                "shortcut": "",
                "keywords": "read aloud tts speech espeak say offline voice narration accessibility",
                "callback": lambda: self.toggle_read_aloud_tts(),
            },
            {
                "id": "tool:plugin_manager",
                "category": "Tools",
                "label": "Local Plugin Manager",
                "shortcut": "",
                "keywords": "plugin sdk extensions trust sha256 template chart exporter linter",
                "callback": lambda: self.open_plugin_manager_dialog(),
            },
            {
                "id": "insert:smart_diagram",
                "category": "Insert",
                "label": "Insert Smart Diagram",
                "shortcut": "",
                "keywords": "smart diagram smartart chevron cycle hierarchy pyramid venn matrix timeline svg",
                "callback": lambda: self.open_smart_diagram_dialog(),
            },
            {
                "id": "tool:offline_grammar",
                "category": "Review",
                "label": "Offline Grammar Check",
                "shortcut": "",
                "keywords": "grammar homophone british american spelling agreement offline mit",
                "callback": lambda: self.run_offline_grammar_check(),
            },
            {
                "id": "tool:offline_dictation",
                "category": "Tools",
                "label": "Offline Voice Dictation",
                "shortcut": "",
                "keywords": "dictation voice speech whisper wav offline transcribe microphone",
                "callback": lambda: self.open_offline_dictation(),
            },
            {
                "id": "tool:tex_cache_manager",
                "category": "Tools",
                "label": "Offline TeX Cache Manager",
                "shortcut": "",
                "keywords": "tex latex airgap cache ctan tectonic pdflatex bundle verify",
                "callback": lambda: self.open_tex_cache_manager(),
            },
            {
                "id": "tool:support_diagnostics",
                "category": "Tools",
                "label": "Export Support Diagnostics (.zip)",
                "shortcut": "",
                "keywords": "diagnostics support zip sanitized privacy redacted logs manifest",
                "callback": lambda: self.export_support_diagnostics(),
            },
            {
                "id": "insert:image_from_file",
                "category": "Insert",
                "label": "Insert Image / Picture from File...",
                "shortcut": "",
                "keywords": "insert image picture photo figure png jpg svg lof caption figures",
                "callback": lambda: self.open_insert_image_dialog(),
            },
            {
                "id": "security:project_password_gate",
                "category": "Security",
                "label": "Project Password Gate (Set / Lock / Change / Remove)...",
                "shortcut": "",
                "keywords": "password gate lock unlock change remove pbkdf2 project security protect",
                "callback": lambda: self.open_project_password_gate_dialog(),
            },
            {
                "id": "security:phishing_scanner",
                "category": "Security",
                "label": "Anti-Scammer Phishing & Deceptive Link Scanner",
                "shortcut": "",
                "keywords": "phishing scammer link url punycode homograph security scan deceptive",
                "callback": lambda: self.run_phishing_link_scan(),
            },
            {
                "id": "tool:system_doctor",
                "category": "Tools",
                "label": "Multi-Writer System Doctor & Troubleshooter...",
                "shortcut": "",
                "keywords": "doctor diagnostics troubleshoot repair wal lockfile health check",
                "callback": lambda: self.open_doctor_dialog(),
            },
            {
                "id": "import:universal_15_formats",
                "category": "Import",
                "label": "Open / Import Any Document (15 Formats)...",
                "shortcut": "",
                "keywords": "universal open import 15 formats md tex zip docx dot odt scriv pptx xlsx csv epub html rtf ipynb bib ris",
                "callback": lambda: self.open_universal_document(),
            },
            # Wave I UX Polish: Focus Presets, Welcome Hub & Keyboard Shortcut Cheat-Sheet
            {
                "id": "view:project_file_explorer",
                "category": "View",
                "label": "Toggle Project Files Explorer",
                "shortcut": "Ctrl+Alt+E",
                "keywords": "project files explorer directory tree folder overleaf vscode sidebar",
                "callback": lambda: self.toggle_project_explorer(),
            },
            {
                "id": "view:welcome_hub",
                "category": "View",
                "label": "Quick-Start Welcome Hub",
                "shortcut": "Ctrl+Shift+W",
                "keywords": "welcome hub quickstart templates presets recent projects onboarding",
                "callback": lambda: self.open_welcome_hub(),
            },
            {
                "id": "help:shortcut_cheatsheet",
                "category": "Help",
                "label": "Keyboard Shortcut Cheat-Sheet",
                "shortcut": "F1 / Ctrl+?",
                "keywords": "shortcuts hotkeys keybindings cheatsheet help f1 reference",
                "callback": lambda: self.open_shortcut_cheatsheet(),
            },
            {
                "id": "preset:academic_focus",
                "category": "Focus Preset",
                "label": "Focus Preset: Academic Focus (4 Calm Tabs)",
                "shortcut": "",
                "keywords": "focus preset academic focus calm 4 tabs latex markdown data references default",
                "callback": lambda: self.apply_focus_preset("academic_focus", persist=True),
            },
            {
                "id": "preset:zen_writer",
                "category": "Focus Preset",
                "label": "Focus Preset: Zen Writer (Distraction-Free)",
                "shortcut": "",
                "keywords": "focus preset zen writer distraction free single tab markdown calm",
                "callback": lambda: self.apply_focus_preset("zen_writer", persist=True),
            },
            {
                "id": "preset:academic_latex",
                "category": "Focus Preset",
                "label": "Focus Preset: Academic & TeXAtelier",
                "shortcut": "",
                "keywords": "focus preset academic latex thesis references bibtex data diff",
                "callback": lambda: self.apply_focus_preset("academic_latex", persist=True),
            },
            {
                "id": "preset:novel_scrivener",
                "category": "Focus Preset",
                "label": "Focus Preset: Fiction & BookSpine",
                "shortcut": "",
                "keywords": "focus preset novel fiction bookspine scrivenings corkboard outliner timeline characters",
                "callback": lambda: self.apply_focus_preset("novel_scrivener", persist=True),
            },
            {
                "id": "preset:data_sql_notebooks",
                "category": "Focus Preset",
                "label": "Focus Preset: Data, StrataSQL & KernelPad",
                "shortcut": "",
                "keywords": "focus preset data sql sqlite notebooks kernelpad python slides analytics",
                "callback": lambda: self.apply_focus_preset("data_sql_notebooks", persist=True),
            },
            {
                "id": "preset:office_suite",
                "category": "Focus Preset",
                "label": "Focus Preset: CodexPage & PodiumStage",
                "shortcut": "",
                "keywords": "focus preset office word docx slides pptx data spreadsheets diff",
                "callback": lambda: self.apply_focus_preset("office_suite", persist=True),
            },
            {
                "id": "preset:full_studio",
                "category": "Focus Preset",
                "label": "Focus Preset: Full Suite (All 14 Tabs)",
                "shortcut": "",
                "keywords": "focus preset full suite studio all tabs show everything reset",
                "callback": lambda: self.apply_focus_preset("full_studio", persist=True),
            },
        ]

    def _find_suite_import_menu(self, menu_export: Any = None) -> Any:
        """Locate the File -> Import submenu cleanly in both real Qt and headless stubs."""
        file_menu = None

        # 1. Try parent() on menu_export (real Qt QMenu.addMenu sets menu_file as parent)
        if menu_export is not None and callable(getattr(menu_export, "parent", None)):
            try:
                cand_parent = menu_export.parent()
                if cand_parent is not None and (
                    hasattr(cand_parent, "actions") or hasattr(cand_parent, "_submenus")
                ):
                    file_menu = cand_parent
            except Exception as exc:
                log_suppressed(_logger, "Failed inspecting menu_export.parent() for File menu", exc)

        # 2. Fallback: scan self.menuBar() across both real Qt and headless QMenuBar
        if file_menu is None and callable(getattr(self, "menuBar", None)):
            try:
                mb = self.menuBar()
                top_menus: List[Any] = get_direct_child_menus(mb)
                for m in top_menus:
                    title = str(m.title() if callable(getattr(m, "title", None)) else "").replace("&", "").strip().lower()
                    if title == "file":
                        file_menu = m
                        break
            except Exception as exc:
                log_suppressed(_logger, "Failed scanning menuBar() for File menu", exc)

        if file_menu is None:
            return None

        # Locate the "Import" submenu inside File menu
        try:
            submenus: List[Any] = get_direct_child_menus(file_menu)
            for sub in submenus:
                stitle = str(sub.title() if callable(getattr(sub, "title", None)) else "").replace("&", "").strip().lower()
                if stitle == "import":
                    return sub
        except Exception as exc:
            log_suppressed(_logger, "Failed locating File -> Import submenu", exc)
        return None

    def _populate_suite_import_menu(self, menu_import: Any) -> None:
        """Append Wave G Scrivener (.scriv) import action to File -> Import without duplicates."""
        if menu_import is None:
            return
        existing_labels: set = set()
        if hasattr(menu_import, "actions"):
            try:
                existing_labels = {
                    str(a.text() if callable(getattr(a, "text", None)) else "")
                    for a in menu_import.actions()
                }
            except Exception as exc:
                log_suppressed(_logger, "Failed inspecting existing File -> Import actions", exc)

        if "Import Scrivener (.scriv)..." not in existing_labels:
            act_scriv_import = QAction("Import Scrivener (.scriv)...", self)
            act_scriv_import.triggered.connect(lambda _c=False: self._import_scrivener_project())
            menu_import.addAction(act_scriv_import)
            self._act_import_scrivener = act_scriv_import

        if "Open / Import Any Document (15 Formats)..." not in existing_labels:
            act_univ_import = QAction("Open / Import Any Document (15 Formats)...", self)
            act_univ_import.triggered.connect(lambda _c=False: self.open_universal_document())
            menu_import.addAction(act_univ_import)
            self._act_universal_import = act_univ_import

    def _populate_suite_export_menu(self, menu_export: Any) -> None:
        """Append PowerPoint, Excel, Jupyter, and Scrivener actions to File -> Export (and File -> Import)."""
        if menu_export is None:
            return
        menu_export.addSeparator()

        act_pptx = QAction("PowerPoint Slides (.pptx)...", self)
        act_pptx.triggered.connect(lambda _c=False: self._export_pptx())
        menu_export.addAction(act_pptx)

        act_xlsx = QAction("Excel Workbook (.xlsx)...", self)
        act_xlsx.triggered.connect(lambda _c=False: self._export_xlsx())
        menu_export.addAction(act_xlsx)

        act_ipynb = QAction("Jupyter Notebook (.ipynb)...", self)
        act_ipynb.triggered.connect(lambda _c=False: self._export_ipynb())
        menu_export.addAction(act_ipynb)

        act_scriv_export = QAction("Export Scrivener (.scriv)...", self)
        act_scriv_export.triggered.connect(lambda _c=False: self._export_scrivener_project())
        menu_export.addAction(act_scriv_export)
        self._act_export_scrivener = act_scriv_export

        # Wire companion File -> Import -> Import Scrivener (.scriv)... without touching main_window.py
        menu_import = self._find_suite_import_menu(menu_export)
        if menu_import is not None:
            self._populate_suite_import_menu(menu_import)

        # Retain strong Python references to File menu & submenus before _create_menus() exits (PySide6 6.10 GC guard)
        extra_file_menus: List[Any] = [menu_export]
        if menu_import is not None:
            extra_file_menus.append(menu_import)
        if callable(getattr(menu_export, "parent", None)):
            try:
                p_menu = menu_export.parent()
                if p_menu is not None:
                    extra_file_menus.append(p_menu)
            except Exception as exc:
                log_suppressed(_logger, "Failed inspecting menu_export.parent() for retention", exc)
        self._retain_menubar_hierarchy(extra_menus=extra_file_menus)

    def _retain_menubar_hierarchy(self, extra_menus: Optional[List[Any]] = None) -> None:
        """Keep strong Python references to all QMenuBar / QMenu / popup menus on `self`.

        In PySide6 6.10+, local `QMenu` variables returned by `QMenuBar.addMenu(str)` inside
        `MainWindow._create_menus()` can have their C++ objects destroyed when the local scope
        exits unless retained on `self`. Keeping strong references here prevents premature
        deletion of `&File` (and its child `recent_projects_menu`) with zero edits to
        `main_window.py`.
        """
        retained = getattr(self, "_retained_menus", None)
        if not isinstance(retained, list):
            retained = []
            self._retained_menus = retained
        seen_ids = getattr(self, "_retained_menu_ids", None)
        if not isinstance(seen_ids, set):
            seen_ids = set()
            self._retained_menu_ids = seen_ids

        def _keep(obj: Any) -> bool:
            if obj is None or not _is_qt_wrapper_valid(obj):
                return False
            oid = id(obj)
            if oid in seen_ids:
                return False
            seen_ids.add(oid)
            retained.append(obj)
            return True

        def _walk_menu(menu: Any) -> None:
            if menu is None or not _is_qt_wrapper_valid(menu):
                return
            if not _keep(menu):
                return
            if callable(getattr(menu, "menuAction", None)):
                try:
                    _keep(menu.menuAction())
                except Exception as exc:
                    log_suppressed(_logger, "Failed retaining menuAction()", exc)
            for sub in get_direct_child_menus(menu):
                if sub is not menu:
                    _walk_menu(sub)
            if callable(getattr(menu, "actions", None)):
                try:
                    for act in list(menu.actions()):
                        _keep(act)
                except Exception as exc:
                    log_suppressed(_logger, "Failed walking menu actions for retention", exc)

        if callable(getattr(self, "menuBar", None)):
            try:
                mb = self.menuBar()
                self._retained_menu_bar = mb
                _keep(mb)
                for m in get_direct_child_menus(mb):
                    _walk_menu(m)
                if callable(getattr(mb, "actions", None)):
                    for act in list(mb.actions()):
                        _keep(act)
            except Exception as exc:
                log_suppressed(_logger, "Failed retaining menuBar hierarchy", exc)

        for btn_attr in ("btn_binder_compact_menu", "btn_minimal_export", "btn_minimal_more", "btn_export"):
            btn = getattr(self, btn_attr, None)
            if btn is not None and callable(getattr(btn, "menu", None)):
                try:
                    popup = btn.menu()
                    if popup is not None:
                        _walk_menu(popup)
                except Exception as exc:
                    log_suppressed(_logger, f"Failed retaining popup menu on {btn_attr}", exc)

        recent_menu = getattr(self, "recent_projects_menu", None)
        if recent_menu is not None:
            _walk_menu(recent_menu)

        for extra in (extra_menus or []):
            _walk_menu(extra)

    def _ensure_recent_projects_menu_alive(self) -> None:
        """Ensure `self.recent_projects_menu` points to a live QMenu before rebuilding it."""
        menu = getattr(self, "recent_projects_menu", None)
        if menu is None:
            return
        alive = _is_qt_wrapper_valid(menu)
        if alive and callable(getattr(menu, "title", None)):
            try:
                menu.title()
            except RuntimeError:
                alive = False
        if alive:
            return

        # Recover cleanly by locating or recreating 'Recent Projects' under '&File'
        file_menu = None
        if callable(getattr(self, "menuBar", None)):
            try:
                mb = self.menuBar()
                top_menus: List[Any] = get_direct_child_menus(mb)
                for m in top_menus:
                    if not _is_qt_wrapper_valid(m):
                        continue
                    title = str(m.title() if callable(getattr(m, "title", None)) else "").replace("&", "").strip().lower()
                    if title == "file":
                        file_menu = m
                        break
            except Exception as exc:
                log_suppressed(_logger, "Failed scanning menuBar() while recovering recent_projects_menu", exc)

        if file_menu is not None:
            try:
                rebuilt = QMenu("Recent Projects", file_menu)
                file_menu.addMenu(rebuilt)
                self.recent_projects_menu = rebuilt
                self._retain_menubar_hierarchy(extra_menus=[file_menu, rebuilt])
                return
            except Exception as exc:
                log_suppressed(_logger, "Failed recreating Recent Projects submenu under File", exc)
        self.recent_projects_menu = None

    def _populate_suite_tools_menu(self, menu_tools: Any) -> None:
        """Append Slide Studio, Notebook Studio, and SQL Studio launchers to Tools menu."""
        if menu_tools is None:
            return
        menu_tools.addSeparator()

        act_slides = QAction("Slide Deck Studio (.pptx)...", self)
        act_slides.triggered.connect(lambda _c=False: self.open_slide_studio())
        menu_tools.addAction(act_slides)

        act_nb = QAction("Notebook Studio (.ipynb)...", self)
        act_nb.triggered.connect(lambda _c=False: self.open_notebook_studio())
        menu_tools.addAction(act_nb)

        act_sql = QAction("Offline SQL Studio (SQLite)...", self)
        act_sql.triggered.connect(lambda _c=False: self.open_sql_studio())
        menu_tools.addAction(act_sql)

        menu_tools.addSeparator()

        act_git = QAction("Open Git Panel", self)
        act_git.triggered.connect(lambda _c=False: self.open_git_panel())
        menu_tools.addAction(act_git)
        self._act_open_git_panel = act_git

        act_lan = QAction("Start/Join Encrypted LAN Sync...", self)
        act_lan.triggered.connect(lambda _c=False: self.open_lan_sync_dialog())
        menu_tools.addAction(act_lan)
        self._act_lan_sync = act_lan

        act_i18n = QAction("Switch UI Language / RTL...", self)
        act_i18n.triggered.connect(lambda _c=False: self.switch_ui_language())
        menu_tools.addAction(act_i18n)
        self._act_switch_language = act_i18n

        act_a11y = QAction("Run Accessibility Audit...", self)
        act_a11y.triggered.connect(lambda _c=False: self.run_accessibility_audit())
        menu_tools.addAction(act_a11y)
        self._act_a11y_audit = act_a11y

        # Wave J Tools menu items (zero edits to main_window.py)
        menu_tools.addSeparator()

        act_pdfa = QAction("PDF/A-2b & Print Preflight...", self)
        act_pdfa.triggered.connect(lambda _c=False: self.open_pdfa_preflight_dialog())
        menu_tools.addAction(act_pdfa)
        self._act_pdfa_preflight = act_pdfa

        act_vault = QAction("Encrypted Vault (Lock/Unlock)...", self)
        act_vault.triggered.connect(lambda _c=False: self.open_encrypted_vault_dialog())
        menu_tools.addAction(act_vault)
        self._act_encrypted_vault = act_vault

        act_privacy = QAction("Privacy & Secret Pre-Flight Scan...", self)
        act_privacy.triggered.connect(lambda _c=False: self.run_privacy_preflight_scan())
        menu_tools.addAction(act_privacy)
        self._act_privacy_preflight = act_privacy

        act_tts = QAction("Read Aloud (Offline TTS)", self)
        act_tts.triggered.connect(lambda _c=False: self.toggle_read_aloud_tts())
        menu_tools.addAction(act_tts)
        self._act_read_aloud_tts = act_tts

        act_plugins = QAction("Local Plugin Manager...", self)
        act_plugins.triggered.connect(lambda _c=False: self.open_plugin_manager_dialog())
        menu_tools.addAction(act_plugins)
        self._act_plugin_manager = act_plugins

        # Wave K Tools menu items (lazy-imported inside handlers, zero startup overhead)
        menu_tools.addSeparator()

        act_grammar = QAction("Offline Grammar Check...", self)
        act_grammar.triggered.connect(lambda _c=False: self.run_offline_grammar_check())
        menu_tools.addAction(act_grammar)
        self._act_offline_grammar = act_grammar

        act_dictation = QAction("Offline Voice Dictation...", self)
        act_dictation.triggered.connect(lambda _c=False: self.open_offline_dictation())
        menu_tools.addAction(act_dictation)
        self._act_offline_dictation = act_dictation

        act_tex_cache = QAction("Offline TeX Cache Manager...", self)
        act_tex_cache.triggered.connect(lambda _c=False: self.open_tex_cache_manager())
        menu_tools.addAction(act_tex_cache)
        self._act_tex_cache_manager = act_tex_cache

        act_diag = QAction("Export Support Diagnostics (.zip)...", self)
        act_diag.triggered.connect(lambda _c=False: self.export_support_diagnostics())
        menu_tools.addAction(act_diag)
        self._act_support_diagnostics = act_diag

        # Wave N Security, Doctor & Universal Input Tools menu items
        menu_tools.addSeparator()

        act_pw_gate = QAction("Project Password Gate (Set / Lock / Change / Remove)...", self)
        act_pw_gate.triggered.connect(lambda _c=False: self.open_project_password_gate_dialog())
        menu_tools.addAction(act_pw_gate)
        self._act_project_password_gate = act_pw_gate

        act_phish = QAction("Anti-Scammer Phishing & Link Scanner...", self)
        act_phish.triggered.connect(lambda _c=False: self.run_phishing_link_scan())
        menu_tools.addAction(act_phish)
        self._act_phishing_scanner = act_phish

        act_doctor = QAction("Multi-Writer System Doctor & Troubleshooter...", self)
        act_doctor.triggered.connect(lambda _c=False: self.open_doctor_dialog())
        menu_tools.addAction(act_doctor)
        self._act_system_doctor = act_doctor

        act_univ_open = QAction("Open / Import Any Document (15 Formats)...", self)
        act_univ_open.triggered.connect(lambda _c=False: self.open_universal_document())
        menu_tools.addAction(act_univ_open)
        self._act_universal_open = act_univ_open

        # Wave I UX Polish Tools menu items
        menu_tools.addSeparator()

        act_cheatsheet = QAction("Keyboard Shortcut Cheat-Sheet...", self)
        if hasattr(act_cheatsheet, "setShortcuts"):
            act_cheatsheet.setShortcuts([QKeySequence("F1"), QKeySequence("Ctrl+?")])
        else:
            act_cheatsheet.setShortcut(QKeySequence("F1"))
        act_cheatsheet.triggered.connect(lambda _c=False: self.open_shortcut_cheatsheet())
        menu_tools.addAction(act_cheatsheet)
        self._act_shortcut_cheatsheet = act_cheatsheet

        # Wave J/K Insert menu & Wave I View menu wiring (zero edits to main_window.py)
        self._populate_suite_insert_menu()
        self._populate_suite_view_menu()
        # Retain full menu hierarchy before MainWindow._create_menus() returns (PySide6 6.10 GC guard)
        self._retain_menubar_hierarchy(extra_menus=[menu_tools])

    def _populate_suite_view_menu(self) -> Any:
        """Locate the `&View` menu and wire Focus Presets & Quick-Start Welcome Hub cleanly."""
        if not callable(getattr(self, "menuBar", None)):
            return None
        menu_view = None
        try:
            mb = self.menuBar()
            top_menus: List[Any] = get_direct_child_menus(mb)
            menu_view = next(
                (
                    m
                    for m in top_menus
                    if str(m.title() if callable(getattr(m, "title", None)) else "")
                    .replace("&", "")
                    .strip()
                    .lower()
                    == "view"
                ),
                None,
            )
        except Exception as exc:
            log_suppressed(_logger, "Failed locating View menu for Wave I actions", exc)
            return None

        if menu_view is None:
            return None

        if getattr(self, "_waveI_view_wired", False):
            return menu_view

        from .focus_presets import FOCUS_PRESET_LIST

        menu_view.addSeparator()
        preset_submenu = menu_view.addMenu("Workspace Focus Preset...")
        self._menu_focus_presets = preset_submenu
        self._focus_preset_actions: Dict[str, Any] = {}
        active_id = getattr(self, "active_focus_preset", "full_studio")
        for preset in FOCUS_PRESET_LIST:
            act_p = QAction(preset.label, self)
            act_p.setCheckable(True)
            act_p.setChecked(preset.id == active_id)
            act_p.setToolTip(preset.description)
            act_p.triggered.connect(
                lambda _c=False, pid=preset.id: self.apply_focus_preset(pid, persist=True)
            )
            preset_submenu.addAction(act_p)
            self._focus_preset_actions[preset.id] = act_p

        act_explorer = QAction("Toggle Project Files Explorer", self)
        act_explorer.setCheckable(True)
        act_explorer.setChecked(bool(getattr(self, "project_explorer_visible", True)))
        act_explorer.setShortcut(QKeySequence("Ctrl+Alt+E"))
        act_explorer.setToolTip("Show or hide the Project Files directory tree side panel (Ctrl+Alt+E)")
        act_explorer.triggered.connect(lambda _c=False: self.toggle_project_explorer())
        menu_view.addAction(act_explorer)
        self.act_toggle_project_explorer = act_explorer

        act_welcome = QAction("Quick-Start Welcome Hub...", self)
        act_welcome.setShortcut(QKeySequence("Ctrl+Shift+W"))
        act_welcome.triggered.connect(lambda _c=False: self.open_welcome_hub())
        menu_view.addAction(act_welcome)
        self._act_welcome_hub = act_welcome
        self._waveI_view_wired = True
        return menu_view

    # ------------------------------------------------------------------
    # Wave I Final UX Polish: Focus Presets, Welcome Hub & Cheat-Sheet
    # ------------------------------------------------------------------

    def apply_focus_preset(
        self,
        preset_id: str,
        *,
        persist: bool = False,
        config_path: Optional[str] = None,
        apply_layout_hints: bool = True,
    ) -> Dict[str, Any]:
        """Apply one of the 5 curated Workspace Focus Presets cleanly across all 6 UI locales."""
        from .focus_presets import FocusPresetManager

        result = FocusPresetManager.apply_preset(
            self,
            preset_id,
            persist=persist,
            config_path=config_path,
            apply_layout_hints=apply_layout_hints,
        )
        canonical = result["preset_id"]
        self.active_focus_preset = canonical

        combo = getattr(self, "focus_preset_combo", None)
        if combo is not None and hasattr(combo, "findData"):
            idx = combo.findData(canonical)
            if idx >= 0 and combo.currentIndex() != idx:
                self._syncing_focus_preset_combo = True
                try:
                    combo.setCurrentIndex(idx)
                finally:
                    self._syncing_focus_preset_combo = False

        for pid, act in getattr(self, "_focus_preset_actions", {}).items():
            if act is not None and hasattr(act, "setChecked"):
                act.setChecked(pid == canonical)

        self._on_suite_status_message(
            f"Focus Preset: {result['label']} ({len(result['visible_tabs'])} tabs)"
        )
        return result

    def _on_welcome_template_selected(self, template_id: str) -> None:
        """Handle a Quick-Start template click from WelcomeHubDialog cleanly."""
        from .welcome_hub import QUICK_START_TEMPLATES

        meta = next((t for t in QUICK_START_TEMPLATES if t["id"] == template_id), None)
        if meta is None:
            return
        rec_preset = meta.get("recommended_preset")
        if rec_preset:
            self.apply_focus_preset(rec_preset, persist=False)
        if hasattr(self, "show_template_gallery"):
            try:
                self.show_template_gallery(initial_tab=0)
            except Exception as exc:
                log_suppressed(_logger, f"Failed opening template gallery for '{template_id}'", exc)
        self._on_suite_status_message(f"Template selected: {meta['title']}")

    def _on_welcome_open_recent(self, project_path: str) -> None:
        """Open a recent project chosen inside WelcomeHubDialog when directory exists."""
        if not project_path or not os.path.isdir(project_path):
            self._on_suite_status_message("Recent project directory no longer exists")
            return
        if hasattr(self, "open_project"):
            try:
                self.open_project(project_path)
            except Exception as exc:
                log_suppressed(_logger, f"Failed opening recent project {project_path!r}", exc)

    def open_welcome_hub(
        self,
        *,
        exec_dialog: bool = True,
        config_path: Optional[str] = None,
    ) -> Any:
        """Open the distraction-free Quick-Start Welcome Hub dialog."""
        from .focus_presets import (
            load_welcome_hub_preference,
            save_welcome_hub_preference,
        )
        from .welcome_hub import WelcomeHubDialog

        show_pref = load_welcome_hub_preference(config_path=config_path, default=True)
        recent = list(getattr(self, "recent_projects", []) or [])
        dlg = WelcomeHubDialog(
            recent_projects=recent,
            active_preset=getattr(self, "active_focus_preset", "full_studio"),
            show_on_startup=show_pref,
            dark=bool(getattr(self, "is_dark_theme", False)),
            mode=getattr(self, "theme_mode", "light"),
            locale=getattr(self, "ui_locale", "en"),
            on_preset_selected=lambda pid: self.apply_focus_preset(pid, persist=True, config_path=config_path),
            on_template_selected=self._on_welcome_template_selected,
            on_open_recent=self._on_welcome_open_recent,
            on_show_on_startup_changed=lambda val: save_welcome_hub_preference(val, config_path=config_path),
            on_open_shortcuts=lambda: self.open_shortcut_cheatsheet(exec_dialog=exec_dialog),
            parent=self,
        )
        self._last_welcome_hub = dlg
        if exec_dialog:
            dlg.exec()
        return dlg

    def open_shortcut_cheatsheet(
        self,
        *,
        exec_dialog: bool = True,
        initial_query: str = "",
    ) -> Any:
        """Open the searchable Keyboard Shortcut Cheat-Sheet dialog (F1 / Ctrl+?)."""
        from .shortcut_cheatsheet import ShortcutCheatSheetDialog

        dlg = ShortcutCheatSheetDialog(
            initial_query=initial_query,
            dark=bool(getattr(self, "is_dark_theme", False)),
            mode=getattr(self, "theme_mode", "light"),
            locale=getattr(self, "ui_locale", "en"),
            parent=self,
        )
        self._last_shortcut_cheatsheet = dlg
        if exec_dialog:
            dlg.exec()
        return dlg

    def apply_compact_viewport_ergonomics(
        self,
        width: int = 1366,
        height: int = 768,
    ) -> Dict[str, Any]:
        """Apply 1366x768 compact laptop display ergonomics to the main window."""
        return _apply_compact_viewport_ergonomics(self, width=width, height=height)

    def _populate_suite_insert_menu(self) -> Any:
        """Locate or create the `&Insert` top-level menu and wire Wave J insert builders cleanly."""
        if not callable(getattr(self, "menuBar", None)):
            return None
        try:
            mb = self.menuBar()
            top_menus: List[Any] = get_direct_child_menus(mb)
            menu_insert = next(
                (
                    m
                    for m in top_menus
                    if str(m.title() if callable(getattr(m, "title", None)) else "")
                    .replace("&", "")
                    .strip()
                    .lower()
                    == "insert"
                ),
                None,
            )
            if menu_insert is None and hasattr(mb, "addMenu"):
                menu_insert = mb.addMenu("&Insert")
        except Exception as exc:
            log_suppressed(_logger, "Failed locating or creating Insert menu", exc)
            return None

        if menu_insert is None:
            return None

        self._menu_insert = menu_insert
        existing_labels: set = set()
        if hasattr(menu_insert, "actions"):
            try:
                existing_labels = {
                    str(a.text() if callable(getattr(a, "text", None)) else "")
                    for a in menu_insert.actions()
                }
            except Exception as exc:
                log_suppressed(_logger, "Failed inspecting Insert menu actions", exc)

        if "Insert Page Numbering Break..." not in existing_labels:
            act_pgnum = QAction("Insert Page Numbering Break...", self)
            act_pgnum.triggered.connect(lambda _c=False: self.open_page_numbering_break_dialog())
            menu_insert.addAction(act_pgnum)
            self._act_insert_page_numbering = act_pgnum

        if "Complex Table Builder..." not in existing_labels:
            act_table = QAction("Complex Table Builder...", self)
            act_table.triggered.connect(lambda _c=False: self.open_complex_table_builder())
            menu_insert.addAction(act_table)
            self._act_complex_table_builder = act_table

        if "SVG Figure Annotator..." not in existing_labels:
            act_svg = QAction("SVG Figure Annotator...", self)
            act_svg.triggered.connect(lambda _c=False: self.open_svg_figure_annotator())
            menu_insert.addAction(act_svg)
            self._act_svg_figure_annotator = act_svg

        if "Insert Smart Diagram..." not in existing_labels:
            act_smart_diag = QAction("Insert Smart Diagram...", self)
            act_smart_diag.triggered.connect(lambda _c=False: self.open_smart_diagram_dialog())
            menu_insert.addAction(act_smart_diag)
            self._act_insert_smart_diagram = act_smart_diag

        if "Insert Image / Picture from File..." not in existing_labels:
            act_img = QAction("Insert Image / Picture from File...", self)
            act_img.triggered.connect(lambda _c=False: self.open_insert_image_dialog())
            menu_insert.addAction(act_img)
            self._act_insert_image_from_file = act_img

        return menu_insert

    # ------------------------------------------------------------------
    # Wave J Handlers (Page Numbering, Complex Table, SVG Annotator,
    # PDF/A Preflight, Encrypted Vault, Privacy Scan, Offline TTS, Plugins)
    # ------------------------------------------------------------------

    def _active_wavej_editor_mode(self) -> str:
        active_id = getattr(self, "active_doc_id", None)
        mode_map = getattr(self, "_doc_editor_modes", None)
        if active_id and isinstance(mode_map, dict):
            return str(mode_map.get(active_id, "markdown") or "markdown").lower()
        return "markdown"

    def _insert_wavej_snippet(self, snippet: str) -> None:
        if not snippet:
            return
        mode = self._active_wavej_editor_mode()
        if mode == "latex" and hasattr(self, "_insert_data_to_latex_editor"):
            self._insert_data_to_latex_editor(snippet)
        elif hasattr(self, "_insert_data_to_markdown_editor"):
            self._insert_data_to_markdown_editor(snippet)
        elif hasattr(self, "editor_tab") and self.editor_tab is not None and hasattr(self.editor_tab, "insert_text_at_cursor"):
            self.editor_tab.insert_text_at_cursor(snippet)

    def insert_page_numbering_break(
        self,
        fmt: str = "arabic",
        start: int = 1,
        *,
        suppress_first_page: bool = False,
    ) -> str:
        """Insert a per-section page numbering break into the active editor (LaTeX or Markdown)."""
        valid_fmts = ("roman", "Roman", "arabic", "alph", "Alph", "none", "gobble")
        norm_fmt = fmt if fmt in valid_fmts else "arabic"
        start_num = max(1, int(start))
        mode = self._active_wavej_editor_mode()

        if mode == "latex":
            if suppress_first_page:
                snippet = "\\thispagestyle{empty}\n"
            elif norm_fmt in ("none", "gobble"):
                snippet = "\\pagenumbering{gobble}\n"
            else:
                snippet = f"\\pagenumbering{{{norm_fmt}}}\n\\setcounter{{page}}{{{start_num}}}\n"
        else:
            if suppress_first_page:
                snippet = "<!-- section:titlepage-unnumbered -->\n"
            else:
                md_fmt = "none" if norm_fmt == "gobble" else norm_fmt
                snippet = f"<!-- section:page-number {md_fmt} start={start_num} -->\n"

        self._insert_wavej_snippet(snippet)
        self._on_suite_status_message(f"Inserted page numbering break ({norm_fmt}, start={start_num})")
        return snippet

    def open_page_numbering_break_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the Insert Page Numbering Break dialog."""
        dlg = _PageNumberingBreakDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def open_complex_table_builder(self, *, exec_dialog: bool = True) -> Any:
        """Launch the visual Complex Table Builder dialog and insert generated LaTeX/Markdown."""
        try:
            from .table_builder_dialog import ComplexTableBuilderDialog
        except Exception as exc:
            log_suppressed(_logger, "ComplexTableBuilderDialog is unavailable", exc)
            self._on_suite_status_message("Complex Table Builder module unavailable")
            return None

        dlg = ComplexTableBuilderDialog(parent=self)
        if hasattr(dlg, "apply_theme"):
            try:
                dlg.apply_theme(getattr(self, "theme_mode", "light"))
            except Exception as exc:
                log_suppressed(_logger, "Failed applying theme to ComplexTableBuilderDialog", exc)

        if hasattr(dlg, "table_inserted"):
            try:
                dlg.table_inserted.connect(self._insert_wavej_snippet)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting table_inserted signal", exc)

        if exec_dialog:
            accepted = dlg.exec()
            if accepted and not hasattr(dlg, "table_inserted"):
                mode = self._active_wavej_editor_mode()
                snippet = ""
                for getter in (
                    ("get_latex", "to_latex") if mode == "latex" else ("get_markdown", "to_markdown")
                ):
                    fn = getattr(dlg, getter, None)
                    if callable(fn):
                        snippet = str(fn() or "")
                        break
                if not snippet and hasattr(dlg, "model"):
                    model = dlg.model
                    mfn = getattr(model, "to_latex" if mode == "latex" else "to_markdown", None)
                    if callable(mfn):
                        snippet = str(mfn() or "")
                if snippet:
                    self._insert_wavej_snippet(snippet)
        return dlg

    def open_svg_figure_annotator(
        self,
        svg_content: Optional[str] = None,
        *,
        exec_dialog: bool = True,
    ) -> Any:
        """Launch the offline SVG Figure Annotator inside a themed dialog."""
        try:
            from ..data_studio.svg_annotator import SvgAnnotatorWidget
        except Exception as exc:
            log_suppressed(_logger, "SvgAnnotatorWidget is unavailable", exc)
            self._on_suite_status_message("SVG Figure Annotator module unavailable")
            return None

        dlg = QDialog(self)
        dlg.setObjectName("SvgAnnotatorHostDialog")
        dlg.setWindowTitle("Offline SVG Figure Annotator")
        dlg.resize(960, 680)
        layout = QVBoxLayout(dlg)
        widget = SvgAnnotatorWidget(parent=dlg)
        dlg.annotator_widget = widget
        if svg_content and hasattr(widget, "load_svg"):
            try:
                widget.load_svg(svg_content)
            except Exception as exc:
                log_suppressed(_logger, "Failed loading initial SVG into SvgAnnotatorWidget", exc)
        if hasattr(widget, "apply_theme"):
            try:
                widget.apply_theme(getattr(self, "theme_mode", "light"))
            except Exception as exc:
                log_suppressed(_logger, "Failed applying theme to SvgAnnotatorWidget", exc)
        if hasattr(widget, "figure_exported"):
            try:
                widget.figure_exported.connect(self._on_svg_figure_exported)
            except Exception as exc:
                log_suppressed(_logger, "Failed connecting SvgAnnotatorWidget.figure_exported", exc)
        layout.addWidget(widget)
        if exec_dialog:
            dlg.exec()
        return dlg

    def _on_svg_figure_exported(self, path_or_svg: str) -> None:
        val = str(path_or_svg or "").strip()
        if not val:
            return
        mode = self._active_wavej_editor_mode()
        if mode == "latex":
            snippet = f"\\includegraphics[width=\\linewidth]{{{val}}}\n"
        else:
            snippet = f"![Annotated Figure]({val})\n"
        self._insert_wavej_snippet(snippet)
        self._on_suite_status_message(f"Inserted annotated figure: {os.path.basename(val)}")

    def open_pdfa_preflight_dialog(
        self,
        pdf_path: Optional[str] = None,
        *,
        exec_dialog: bool = True,
    ) -> Any:
        """Open the PDF/A-2b Archival & Print-Shop Visual Preflight dialog."""
        dlg = _PdfaPreflightDialog(self, pdf_path=pdf_path, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def lock_project_to_vault(self, output_vault_path: str, passphrase: str) -> Dict[str, Any]:
        """Encrypt the active project directory into a portable `.mwvault` archive via `ProjectVault`."""
        from ..core.vault_privacy import ProjectVault

        proj = getattr(self, "project", None)
        proj_root = getattr(proj, "root_dir", None) if proj is not None else None
        if not proj_root or not os.path.isdir(proj_root):
            raise ValueError("No active project directory loaded to lock into a vault.")
        if hasattr(self, "save_project"):
            try:
                self.save_project()
            except Exception as exc:
                log_suppressed(_logger, "Saving project before vault lock raised an exception", exc)
        res = ProjectVault.encrypt_directory(proj_root, output_vault_path, passphrase)
        self._on_suite_status_message(
            f"Locked vault: {os.path.basename(output_vault_path)} ({res.get('file_count', 0)} files)"
        )
        return res

    def unlock_vault_to_directory(
        self,
        vault_path: str,
        output_dir: str,
        passphrase: str,
    ) -> Dict[str, Any]:
        """Decrypt and safely unpack a `.mwvault` archive via `ProjectVault`."""
        from ..core.vault_privacy import ProjectVault

        res = ProjectVault.decrypt_directory(vault_path, output_dir, passphrase)
        self._on_suite_status_message(
            f"Unlocked vault into {os.path.basename(os.path.normpath(output_dir))}"
        )
        return res

    def open_encrypted_vault_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the Encrypted Project Vault (Lock / Unlock) dialog."""
        dlg = _EncryptedVaultDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def run_privacy_preflight_scan(
        self,
        *,
        text: Optional[str] = None,
        project_dir: Optional[str] = None,
        show_dialog: bool = True,
    ) -> Dict[str, Any]:
        """Run a strictly read-only Privacy, PHI & Secret Pre-Flight Scan with full redaction."""
        from ..core.vault_privacy import PrivacyPreflightScanner

        scanner = PrivacyPreflightScanner()
        if text is not None:
            report = scanner.scan_text(text, source="<active document>")
        elif project_dir is not None:
            report = scanner.scan_project(project_dir)
        else:
            active_text = self._get_suite_active_markdown()
            proj_root = getattr(getattr(self, "project", None), "root_dir", None)
            if proj_root and os.path.isdir(proj_root):
                proj_report = scanner.scan_project(proj_root)
                doc_report = scanner.scan_text(active_text, source="<active document>") if active_text else None
                findings = list(proj_report["findings"])
                if doc_report and doc_report["findings"]:
                    findings.extend(doc_report["findings"])
                report = scanner._summarize_findings(
                    findings,
                    files_scanned=proj_report["files_scanned"] + (1 if doc_report else 0),
                )
            else:
                report = scanner.scan_text(active_text, source="<active document>")

        summary_text = PrivacyPreflightScanner.format_report(report)
        self._on_suite_status_message(
            f"Privacy Pre-Flight: {report['status']} ({report['finding_count']} findings)"
        )
        if show_dialog:
            if report["status"] == "BLOCKED":
                QMessageBox.warning(self, "Privacy & Secret Pre-Flight Scan (BLOCKED)", summary_text)
            else:
                QMessageBox.information(self, f"Privacy & Secret Pre-Flight Scan ({report['status']})", summary_text)
        return report

    def _get_tts_reader(self) -> Any:
        reader = getattr(self, "_tts_reader", None)
        if reader is None:
            from ..editors.spellcheck import OfflineTtsReader

            reader = OfflineTtsReader()
            self._tts_reader = reader
        return reader

    def toggle_read_aloud_tts(
        self,
        text: Optional[str] = None,
        *,
        rate_wpm: int = 170,
    ) -> Dict[str, Any]:
        """Toggle 100% offline local OS Read Aloud (TTS) for the active manuscript."""
        reader = self._get_tts_reader()
        if reader.is_speaking():
            reader.stop()
            self._on_suite_status_message("Read Aloud (Offline TTS) stopped")
            return {"speaking": False, "engine": reader.detect_tts_engine(), "status": reader.last_status}

        content = text if text is not None else self._get_suite_active_markdown()
        started = reader.speak_async(content, rate_wpm=rate_wpm)
        self._on_suite_status_message(reader.last_status or ("Reading aloud offline" if started else "Offline TTS unavailable"))
        return {"speaking": started, "engine": reader.detect_tts_engine(), "status": reader.last_status}

    def stop_read_aloud_tts(self) -> bool:
        """Stop any active offline OS TTS read-aloud subprocess cleanly."""
        reader = getattr(self, "_tts_reader", None)
        if reader is None:
            return False
        return bool(reader.stop())

    def get_plugin_manager(self) -> Any:
        """Return (or lazily initialize) the local trust-gated `PluginManager`."""
        from ..core.plugin_sdk import PluginManager

        proj_root = getattr(getattr(self, "project", None), "root_dir", None)
        pm = getattr(self, "_plugin_manager", None)
        if pm is None or (proj_root and pm.project_dir != os.path.abspath(proj_root)):
            pm = PluginManager(project_dir=proj_root)
            self._plugin_manager = pm
        return pm

    def open_plugin_manager_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the Local Plugin Manager dialog (strict SHA-256 trust gate)."""
        dlg = _PluginManagerDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    # ------------------------------------------------------------------
    # Wave K Lazy-Imported Helpers (Smart Diagrams, Grammar, Dictation,
    # Air-Gap TeX Cache Manager & Sanitized Support Diagnostics)
    # ------------------------------------------------------------------

    def open_smart_diagram_dialog(
        self,
        *,
        exec_dialog: bool = True,
        diagram_type: str = "process_chevron",
    ) -> Any:
        """Open the Pure-MIT Smart Diagrams vector generator dialog (lazy-imported)."""
        dlg = _SmartDiagramDialog(self, diagram_type=diagram_type, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def run_offline_grammar_check(
        self,
        *,
        text: Optional[str] = None,
        dialect: str = "en_GB",
        show_dialog: bool = True,
    ) -> Dict[str, Any]:
        """Run the pure-MIT offline grammar checker lazily on active manuscript text."""
        content = text if text is not None else self._get_suite_active_markdown()
        try:
            from ..analysis.grammar_engine import OfflineGrammarEngine
        except ImportError as exc:
            log_suppressed(_logger, "OfflineGrammarEngine module not available", exc)
            msg = "Offline Grammar Engine module is not installed in this environment."
            self._on_suite_status_message(msg)
            return {"ok": False, "dialect": dialect, "issue_count": 0, "issues": [], "error": msg}

        engine = OfflineGrammarEngine()
        raw_issues = engine.check_text(content, dialect=dialect)
        serialized: List[Dict[str, Any]] = []
        for iss in raw_issues:
            if isinstance(iss, dict):
                serialized.append(dict(iss))
            else:
                serialized.append(
                    {
                        "rule_id": getattr(iss, "rule_id", ""),
                        "category": getattr(iss, "category", ""),
                        "severity": getattr(iss, "severity", "WARN"),
                        "message": getattr(iss, "message", str(iss)),
                        "line": getattr(iss, "line", 1),
                        "matched_text": getattr(iss, "matched_text", ""),
                        "suggestions": list(getattr(iss, "suggestions", []) or []),
                    }
                )
        summary = f"Offline Grammar ({dialect}): {len(serialized)} issue(s) found."
        self._on_suite_status_message(summary)
        if show_dialog:
            preview = "\n".join(
                f"  - Line {it['line']} [{it['rule_id']}]: {it['message']}"
                for it in serialized[:25]
            )
            QMessageBox.information(
                self,
                "Offline Grammar Check",
                summary + (f"\n\n{preview}" if preview else "\n\nNo grammar issues detected."),
            )
        return {
            "ok": True,
            "dialect": dialect,
            "issue_count": len(serialized),
            "issues": serialized,
            "engine": "OfflineGrammarEngine",
        }

    def open_offline_dictation(
        self,
        *,
        wav_path: Optional[str] = None,
        show_dialog: bool = True,
    ) -> Dict[str, Any]:
        """Check local offline voice dictation availability or transcribe a WAV file lazily."""
        try:
            from ..core.offline_dictation import OfflineDictationEngine
        except ImportError as exc:
            log_suppressed(_logger, "OfflineDictationEngine module not available", exc)
            msg = "Offline Voice Dictation engine module is not installed."
            self._on_suite_status_message(msg)
            return {"ok": False, "available": False, "error": msg}

        engine = OfflineDictationEngine()
        avail = engine.check_availability()
        result: Dict[str, Any] = {"ok": True, "availability": avail, "transcript": ""}

        if wav_path:
            tr = engine.transcribe_wav(wav_path)
            tr_ok = bool(getattr(tr, "ok", False) if not isinstance(tr, dict) else tr.get("ok", False))
            tr_txt = str(getattr(tr, "text", "") if not isinstance(tr, dict) else tr.get("text", ""))
            tr_err = getattr(tr, "error", None) if not isinstance(tr, dict) else tr.get("error")
            result["ok"] = tr_ok
            result["transcript"] = tr_txt
            result["error"] = tr_err
            if tr_ok and tr_txt:
                self._insert_wavej_snippet(tr_txt + "\n")
                self._on_suite_status_message("Inserted offline dictation transcript")
            else:
                self._on_suite_status_message(f"Offline dictation: {tr_err or 'unavailable'}")
        else:
            status_msg = (
                "Offline Voice Dictation ready"
                if avail.get("available")
                else "Offline Voice Dictation: local whisper binary/model not configured"
            )
            self._on_suite_status_message(status_msg)
            if show_dialog:
                QMessageBox.information(self, "Offline Voice Dictation", status_msg)

        return result

    def open_tex_cache_manager(self, *, show_dialog: bool = True) -> Dict[str, Any]:
        """Inspect offline/air-gap TeX engine & CTAN package cache readiness lazily."""
        try:
            from multiwriter.tex_cache_manager import TexCacheManager
        except ImportError as exc:
            log_suppressed(_logger, "TexCacheManager module not available", exc)
            msg = "Air-Gap TeX Cache Manager module is not installed."
            self._on_suite_status_message(msg)
            return {"ready": False, "engines": {}, "present_packages": [], "missing_packages": [], "error": msg}

        mgr = TexCacheManager()
        report = mgr.verify_airgap_readiness()
        ready = bool(report.get("ready", False))
        present_n = len(report.get("present_packages") or [])
        missing_n = len(report.get("missing_packages") or [])
        summary = (
            f"Offline TeX Cache: {'READY' if ready else 'INCOMPLETE'} "
            f"({present_n} CTAN packages found, {missing_n} missing)"
        )
        self._on_suite_status_message(summary)
        if show_dialog:
            QMessageBox.information(self, "Offline TeX Cache Manager", summary)
        return report

    def export_support_diagnostics(
        self,
        output_zip_path: Optional[str] = None,
        *,
        log_lines: Optional[List[str]] = None,
        extra_info: Optional[Dict[str, Any]] = None,
        show_dialog: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Export a privacy-sanitized offline support diagnostics ZIP with SHA-256 MANIFEST.json."""
        from ..core.commercial_ops import export_sanitized_diagnostics_zip

        path = output_zip_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Sanitized Support Diagnostics (.zip)",
                self._default_suite_export_path("_diagnostics.zip"),
                "ZIP Archives (*.zip);;All Files (*)",
            )
        if not path:
            return None
        if not str(path).lower().endswith(".zip"):
            path = f"{path}.zip"

        res = export_sanitized_diagnostics_zip(
            path,
            log_lines=log_lines,
            extra_info=extra_info,
        )
        msg = (
            f"Exported sanitized diagnostics ({res.get('file_count', 0)} files, "
            f"{res.get('redactions_applied', 0)} redactions)"
        )
        self._on_suite_status_message(msg)
        if show_dialog:
            QMessageBox.information(self, "Support Diagnostics Exported", f"{msg}\n\n{res['output_zip']}")
        return res

    # ------------------------------------------------------------------
    # Wave N Unified Image Insertion, Project Password Gate, Doctor,
    # Anti-Scammer Phishing Scanner & Universal 15-Format Input Router
    # ------------------------------------------------------------------

    def _detect_active_insert_mode(self) -> str:
        """Detect whether the user is currently editing Markdown, LaTeX, or Word."""
        tabs = getattr(self, "tabs", None)
        cur_widget = tabs.currentWidget() if (tabs is not None and callable(getattr(tabs, "currentWidget", None))) else None
        if cur_widget is not None:
            if cur_widget is getattr(self, "latex_editor_tab", None):
                return "latex"
            if cur_widget is getattr(self, "docx_tab", None):
                return "word"
            if cur_widget is getattr(self, "editor_tab", None):
                return "markdown"
        return self._active_wavej_editor_mode()

    def open_insert_image_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the unified Insert Image / Picture from File dialog."""
        dlg = _InsertImageDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def insert_image_from_file(
        self,
        image_path: Optional[str] = None,
        *,
        short_lof_title: Optional[str] = None,
        caption: Optional[str] = None,
        target_mode: Optional[str] = None,
        copy_to_figures: bool = True,
        interactive: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Copy a local image safely into `<project>/figures/` and insert it with
        a short LOF heading and full caption into Markdown, LaTeX, or Word.
        """
        is_interactive = (image_path is None) if interactive is None else bool(interactive)
        chosen_path = image_path
        if not chosen_path:
            chosen_path, _ = QFileDialog.getOpenFileName(
                self,
                "Insert Image / Picture from File",
                "",
                "Images (*.png *.jpg *.jpeg *.svg *.gif *.webp *.bmp *.tif *.tiff);;All Files (*)",
            )
        if not chosen_path:
            return None

        proj = getattr(self, "project", None)
        proj_root = getattr(proj, "root_dir", None) if proj is not None else None
        if copy_to_figures:
            rel_path, copied_abs = _copy_image_into_project_figures(proj_root, chosen_path)
        else:
            copied_abs = os.path.realpath(os.path.abspath(os.path.expanduser(str(chosen_path))))
            if not os.path.isfile(copied_abs):
                raise FileNotFoundError(f"Image file not found: {chosen_path}")
            rel_path = copied_abs.replace("\\", "/")

        mode = str(target_mode or self._detect_active_insert_mode() or "markdown").strip().lower()
        if mode == "docx":
            mode = "word"
        snippet = _format_inserted_image_snippet(
            rel_path,
            short_lof_title=short_lof_title or "",
            caption=caption or "",
            target_mode=mode,
        )

        inserted_into = "markdown"
        if mode == "latex":
            inserted_into = "latex"
            if hasattr(self, "_insert_data_to_latex_editor"):
                self._insert_data_to_latex_editor(snippet)
            elif getattr(self, "latex_editor_tab", None) is not None and hasattr(self.latex_editor_tab, "insert_text_at_cursor"):
                self.latex_editor_tab.insert_text_at_cursor(snippet)
            else:
                self._insert_wavej_snippet(snippet)
        elif mode == "word":
            inserted_into = "word"
            docx_tab = getattr(self, "docx_tab", None)
            if docx_tab is not None and callable(getattr(docx_tab, "insert_image", None)):
                try:
                    docx_tab.insert_image(copied_abs, caption=caption or short_lof_title or "")
                except TypeError:
                    docx_tab.insert_image(copied_abs)
            elif docx_tab is not None and callable(getattr(docx_tab, "insert_text_at_cursor", None)):
                docx_tab.insert_text_at_cursor(snippet)
            elif docx_tab is not None and callable(getattr(docx_tab, "get_text", None)) and callable(getattr(docx_tab, "set_text", None)):
                cur = docx_tab.get_text() or ""
                docx_tab.set_text(cur + snippet)
            else:
                self._insert_wavej_snippet(snippet)
        else:
            inserted_into = "markdown"
            if hasattr(self, "_insert_data_to_markdown_editor"):
                self._insert_data_to_markdown_editor(snippet)
            elif getattr(self, "editor_tab", None) is not None and hasattr(self.editor_tab, "insert_text_at_cursor"):
                self.editor_tab.insert_text_at_cursor(snippet)
            else:
                self._insert_wavej_snippet(snippet)

        # Refresh Project Explorer tree if visible so new figures/ file appears immediately
        explorer = getattr(self, "project_explorer_dock", None)
        if explorer is not None and callable(getattr(explorer, "refresh", None)):
            try:
                explorer.refresh()
            except Exception as exc:
                log_suppressed(_logger, "Failed refreshing Project Explorer after image copy", exc)

        self._on_suite_status_message(f"Inserted image {os.path.basename(copied_abs)} ({inserted_into})")
        if is_interactive:
            QMessageBox.information(
                self,
                "Image Inserted",
                f"Copied image to {rel_path} and inserted into {inserted_into}.",
            )
        return {
            "ok": True,
            "source_path": str(chosen_path),
            "copied_path": copied_abs,
            "relative_path": rel_path,
            "target_mode": inserted_into,
            "short_lof_title": short_lof_title or "",
            "caption": caption or "",
            "snippet": snippet,
        }

    def _resolve_gate_project_dir(self, project_dir: Optional[str] = None) -> Optional[str]:
        target = project_dir or getattr(getattr(self, "project", None), "root_dir", None)
        if target and os.path.isdir(str(target)):
            return os.path.abspath(str(target))
        return None

    def is_project_password_gated(self, *, project_dir: Optional[str] = None) -> bool:
        """Return True if the project directory currently has a ProjectPasswordGate enabled."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return False
        try:
            from ..core.vault_privacy import ProjectPasswordGate

            return bool(ProjectPasswordGate.is_gated(root))
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate unavailable in vault_privacy", exc)
            return os.path.isfile(os.path.join(root, ".mw_access.gate.json"))
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.is_gated failed for {root!r}", exc)
            return False

    def set_project_password(
        self,
        password: str,
        *,
        project_dir: Optional[str] = None,
        encrypt_at_rest: bool = False,
    ) -> Dict[str, Any]:
        """Enable or lock a ProjectPasswordGate on the active project directory."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return {"ok": False, "error": "No active project directory loaded."}
        try:
            from ..core.vault_privacy import ProjectPasswordGate
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate not available yet in vault_privacy", exc)
            return {"ok": False, "error": "ProjectPasswordGate module is not installed in this environment."}
        try:
            res = ProjectPasswordGate.enable_gate(root, password, encrypt_at_rest=encrypt_at_rest)
            self._on_suite_status_message("Project Password Gate enabled")
            return res if isinstance(res, dict) else {"ok": True, "result": res, "message": "Project password gate enabled."}
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.enable_gate failed for {root!r}", exc)
            return {"ok": False, "error": str(exc)}

    def lock_project_password(
        self,
        password: Optional[str] = None,
        *,
        project_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Re-lock an active ProjectPasswordGate (optionally re-encrypting at rest)."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return {"ok": False, "error": "No active project directory loaded."}
        try:
            from ..core.vault_privacy import ProjectPasswordGate
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate not available yet in vault_privacy", exc)
            return {"ok": False, "error": "ProjectPasswordGate module is not installed in this environment."}
        try:
            res = ProjectPasswordGate.lock_gate(root, password=password)
            self._on_suite_status_message("Project locked via KeystoneLock")
            return res if isinstance(res, dict) else {"ok": bool(res), "locked": True, "message": "Project locked."}
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.lock_gate failed for {root!r}", exc)
            return {"ok": False, "error": str(exc)}

    def unlock_project_password(
        self,
        password: str,
        *,
        project_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Verify password and unlock a gated project via `ProjectPasswordGate`."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return {"ok": False, "error": "No active project directory loaded."}
        try:
            from ..core.vault_privacy import ProjectPasswordGate
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate not available yet in vault_privacy", exc)
            return {"ok": False, "error": "ProjectPasswordGate module is not installed in this environment."}
        try:
            res = ProjectPasswordGate.verify_and_unlock(root, password)
            ok = bool(res.get("ok", res.get("unlocked", True))) if isinstance(res, dict) else bool(res)
            self._on_suite_status_message("Project unlocked" if ok else "Project password rejected")
            if isinstance(res, dict):
                return {"ok": ok, **res}
            return {"ok": ok, "message": "Project unlocked." if ok else "Invalid project password."}
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.verify_and_unlock failed for {root!r}", exc)
            return {"ok": False, "error": str(exc)}

    def change_project_password(
        self,
        old_password: str,
        new_password: str,
        *,
        project_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Rotate the project password via `ProjectPasswordGate.change_password`."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return {"ok": False, "error": "No active project directory loaded."}
        try:
            from ..core.vault_privacy import ProjectPasswordGate
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate not available yet in vault_privacy", exc)
            return {"ok": False, "error": "ProjectPasswordGate module is not installed in this environment."}
        try:
            res = ProjectPasswordGate.change_password(root, old_password, new_password)
            self._on_suite_status_message("Project password changed")
            return res if isinstance(res, dict) else {"ok": bool(res), "message": "Project password updated."}
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.change_password failed for {root!r}", exc)
            return {"ok": False, "error": str(exc)}

    def remove_project_password(
        self,
        password: str,
        *,
        project_dir: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Disable and remove the ProjectPasswordGate after password verification."""
        root = self._resolve_gate_project_dir(project_dir)
        if not root:
            return {"ok": False, "error": "No active project directory loaded."}
        try:
            from ..core.vault_privacy import ProjectPasswordGate
        except ImportError as exc:
            log_suppressed(_logger, "ProjectPasswordGate not available yet in vault_privacy", exc)
            return {"ok": False, "error": "ProjectPasswordGate module is not installed in this environment."}
        try:
            res = ProjectPasswordGate.disable_gate(root, password)
            self._on_suite_status_message("Project Password Gate removed")
            return res if isinstance(res, dict) else {"ok": bool(res), "message": "Project password gate removed."}
        except Exception as exc:
            log_suppressed(_logger, f"ProjectPasswordGate.disable_gate failed for {root!r}", exc)
            return {"ok": False, "error": str(exc)}

    def open_project_password_gate_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the Project Password Gate (Set / Lock / Change / Remove) dialog."""
        dlg = _ProjectPasswordGateDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def run_system_doctor(
        self,
        *,
        project_dir: Optional[str] = None,
        repair: bool = False,
        check_ollama: bool = False,
    ) -> Dict[str, Any]:
        """Run `MultiWriterDoctor` offline system/project diagnostics (lazy-imported)."""
        root = self._resolve_gate_project_dir(project_dir)
        try:
            from ..core.doctor import MultiWriterDoctor
        except ImportError as exc:
            log_suppressed(_logger, "MultiWriterDoctor module not available yet", exc)
            return {
                "ok": False,
                "status": "UNAVAILABLE",
                "checks": [],
                "repairs": [],
                "error": "Multi-Writer Doctor module (multi_writer.core.doctor) is not installed in this environment.",
            }

        try:
            doctor = MultiWriterDoctor(project_dir=root) if root else MultiWriterDoctor()
        except TypeError:
            doctor = MultiWriterDoctor()

        report: Dict[str, Any] = {"ok": True, "status": "OK", "checks": [], "repairs": []}
        for runner_name in ("run_environment_checks", "run_all_checks", "run_diagnostics", "diagnose", "check_all"):
            fn = getattr(doctor, runner_name, None)
            if callable(fn):
                try:
                    raw = fn(project_dir=root, check_ollama=check_ollama)
                except TypeError:
                    try:
                        raw = fn(project_dir=root) if root else fn()
                    except TypeError:
                        raw = fn()
                if isinstance(raw, dict):
                    report.update(raw)
                    if "overall_status" in raw and "status" not in raw:
                        report["status"] = str(raw["overall_status"])
                    if int(raw.get("fail_count", 0) or 0) > 0:
                        report["ok"] = False
                elif isinstance(raw, list):
                    report["checks"] = raw
                break

        if root and callable(getattr(doctor, "inspect_project", None)):
            try:
                report["project_inspection"] = doctor.inspect_project(root)
            except Exception as exc:
                log_suppressed(_logger, f"MultiWriterDoctor.inspect_project failed for {root!r}", exc)

        if repair:
            for repair_name in ("repair_project", "safe_repair", "repair"):
                rfn = getattr(doctor, repair_name, None)
                if callable(rfn):
                    try:
                        rep = rfn(root) if root else rfn()
                    except TypeError:
                        rep = rfn()
                    if isinstance(rep, dict):
                        report["repairs"] = rep.get("repairs") or rep.get("actions") or [rep]
                    elif isinstance(rep, list):
                        report["repairs"] = rep
                    break

        self._on_suite_status_message(f"System Doctor: {report.get('status', 'OK')}")
        return report

    def open_doctor_dialog(
        self,
        *,
        exec_dialog: bool = True,
        project_dir: Optional[str] = None,
    ) -> Any:
        """Open the Multi-Writer System Doctor & Offline Troubleshooter dialog."""
        dlg = _MultiWriterDoctorDialog(self, project_dir=project_dir, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def run_phishing_link_scan(
        self,
        *,
        text: Optional[str] = None,
        show_dialog: bool = True,
    ) -> Dict[str, Any]:
        """Scan active manuscript text for phishing/deceptive links via `security.py` (lazy-imported)."""
        content = text if text is not None else self._get_suite_active_markdown()
        scanner_fn = None
        try:
            from ..core.security import scan_phishing_and_scam_links as scanner_fn
        except ImportError as exc:
            log_suppressed(_logger, "scan_phishing_and_scam_links unavailable in core.security", exc)
            try:
                from ..core.vault_privacy import scan_phishing_and_scam_links as scanner_fn
            except ImportError as exc2:
                log_suppressed(_logger, "scan_phishing_and_scam_links unavailable in vault_privacy", exc2)

        if not callable(scanner_fn):
            msg = "Anti-Scammer Phishing Scanner function is not available in this environment."
            self._on_suite_status_message(msg)
            return {"ok": False, "status": "UNAVAILABLE", "finding_count": 0, "findings": [], "error": msg}

        findings = list(scanner_fn(content) or [])
        status = "CLEAN" if not findings else "WARN"
        summary = f"Phishing & Scam Link Scan: {status} ({len(findings)} suspicious link(s))"
        self._on_suite_status_message(summary)
        if show_dialog:
            if findings:
                lines = [summary, ""]
                for f in findings[:20]:
                    if isinstance(f, dict):
                        lines.append(
                            f"  - [{f.get('severity', 'HIGH')}] {f.get('category', 'link')}: "
                            f"{f.get('reason') or f.get('message') or f.get('url', '')}"
                        )
                    else:
                        lines.append(f"  - {f}")
                QMessageBox.warning(self, "Anti-Scammer Phishing Link Scanner", "\n".join(lines))
            else:
                QMessageBox.information(
                    self,
                    "Anti-Scammer Phishing Link Scanner",
                    "No deceptive, homograph, credential-stuffed, IP-literal, or dangerous links detected.",
                )
        return {
            "ok": True,
            "status": status,
            "finding_count": len(findings),
            "findings": findings,
        }

    def open_universal_document(
        self,
        file_path: Optional[str] = None,
        *,
        interactive: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        """Open and route any of 15 supported document formats via `universal_import.import_any_input`."""
        is_interactive = (file_path is None) if interactive is None else bool(interactive)
        chosen = file_path
        if not chosen:
            chosen, _ = QFileDialog.getOpenFileName(
                self,
                "Open / Import Any Document (15 Formats)",
                "",
                "All Supported (*.md *.markdown *.txt *.tex *.ltx *.zip *.docx *.dotx *.dot "
                "*.odt *.ott *.scrivx *.pptx *.potx *.xlsx *.csv *.tsv *.epub *.html *.htm *.rtf *.ipynb *.bib *.ris);;"
                "All Files (*)",
            )
        if not chosen:
            return None

        try:
            from ..core.universal_import import import_any_input
        except ImportError as exc:
            log_suppressed(_logger, "universal_import.import_any_input not available yet", exc)
            msg = "Universal 15-Format Importer (multi_writer.core.universal_import) is not installed."
            self._on_suite_status_message(msg)
            if is_interactive:
                QMessageBox.warning(self, "Universal Import Unavailable", msg)
            return {"ok": False, "path": str(chosen), "error": msg}

        try:
            doc = import_any_input(chosen)
        except Exception as exc:
            log_suppressed(_logger, f"Universal import failed for {chosen!r}", exc)
            if is_interactive:
                QMessageBox.critical(self, "Universal Import Failed", str(exc))
            return {"ok": False, "path": str(chosen), "error": str(exc)}

        if isinstance(doc, dict):
            fmt = str(doc.get("detected_format") or doc.get("format") or doc.get("source_format") or "markdown").lower()
            text_out = str(doc.get("markdown") or doc.get("content") or doc.get("text") or "")
            latex_out = str(doc.get("latex") or "")
            title = str(doc.get("title") or os.path.basename(str(chosen)))
        else:
            fmt = str(
                getattr(doc, "detected_format", None)
                or getattr(doc, "format", None)
                or getattr(doc, "source_format", "markdown")
                or "markdown"
            ).lower()
            text_out = str(getattr(doc, "markdown", None) or getattr(doc, "content", None) or getattr(doc, "text", "") or "")
            latex_out = str(getattr(doc, "latex", "") or "")
            title = str(getattr(doc, "title", None) or os.path.basename(str(chosen)))

        target = "editor_tab"
        if fmt in ("tex", "latex", "overleaf_zip", "ltx") and getattr(self, "latex_editor_tab", None) is not None:
            self._activate_suite_workspace_tab("write", self.latex_editor_tab)
            self._set_editor_text_safely(self.latex_editor_tab, latex_out or text_out)
            target = "latex_editor_tab"
        elif fmt in ("docx", "dotx", "dot", "odt", "ott", "rtf") and getattr(self, "docx_tab", None) is not None:
            self._activate_suite_workspace_tab("write", self.docx_tab)
            self._set_editor_text_safely(self.docx_tab, text_out)
            target = "docx_tab"
        elif fmt in ("csv", "tsv", "xlsx") and getattr(self, "data_studio_tab", None) is not None:
            self._activate_suite_workspace_tab("data", self.data_studio_tab)
            if hasattr(self.data_studio_tab, "load_file") and os.path.isfile(str(chosen)):
                try:
                    self.data_studio_tab.load_file(str(chosen))
                except Exception as exc:
                    log_suppressed(_logger, f"Data Studio load_file failed for {chosen!r}", exc)
            target = "data_studio_tab"
        elif fmt in ("ipynb", "notebook") and getattr(self, "notebook_studio_tab", None) is not None:
            nb = self.open_notebook_studio()
            if nb is not None and hasattr(nb, "load_ipynb") and os.path.isfile(str(chosen)):
                try:
                    nb.load_ipynb(str(chosen))
                except Exception as exc:
                    log_suppressed(_logger, f"Notebook Studio load_ipynb failed for {chosen!r}", exc)
            target = "notebook_studio_tab"
        elif fmt in ("pptx", "potx", "slides") and getattr(self, "slide_studio_tab", None) is not None:
            sl = self.open_slide_studio()
            if sl is not None and hasattr(sl, "load_from_markdown") and text_out:
                try:
                    sl.load_from_markdown(text_out)
                except Exception as exc:
                    log_suppressed(_logger, f"Slide Studio load_from_markdown failed for {chosen!r}", exc)
            target = "slide_studio_tab"
        elif fmt in ("bib", "ris", "bibtex") and getattr(self, "ref_tab", None) is not None:
            self._activate_suite_workspace_tab("cite", self.ref_tab)
            target = "ref_tab"
        elif getattr(self, "editor_tab", None) is not None:
            self._activate_suite_workspace_tab("write", self.editor_tab)
            self._set_editor_text_safely(self.editor_tab, text_out)
            target = "editor_tab"

        self._on_suite_status_message(f"Imported {title} ({fmt}) -> {target}")
        return {
            "ok": True,
            "path": str(chosen),
            "title": title,
            "format": fmt,
            "target": target,
            "content": text_out or latex_out,
        }

    # ------------------------------------------------------------------
    # Wave H Local Git, Encrypted LAN Sync, JSON i18n/RTL & Accessibility
    # ------------------------------------------------------------------

    def open_git_panel(self, repo_path: Optional[str] = None) -> Any:
        """Activate the Local Visual Git Collaboration Panel and sync active project root."""
        panel = getattr(self, "git_collab_panel", None)
        if panel is None:
            return None
        target_root = repo_path or getattr(getattr(self, "project", None), "root_dir", None)
        if target_root and hasattr(panel, "set_repo_path"):
            try:
                panel.set_repo_path(target_root)
            except Exception as exc:
                log_suppressed(_logger, f"Failed binding GitCollabPanel to {target_root!r}", exc)
        if hasattr(self, "_workspace_tabs") and "git" in self._workspace_tabs:
            self.set_workspace("git", target_widget=panel)
        elif hasattr(self, "tabs") and hasattr(self.tabs, "setCurrentWidget"):
            self.tabs.setCurrentWidget(panel)
        return panel

    def start_lan_sync_server(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        pairing_token: Optional[str] = None,
        *,
        allow_public: bool = False,
    ) -> Any:
        """Start an encrypted local-network peer sync server seeded with the active document."""
        from ..core.lan_sync import LanSyncServer

        self.stop_lan_sync_server()
        proj = getattr(self, "project", None)
        peer_name = (getattr(proj, "title", None) or "Multi-Writer") if proj else "Multi-Writer"
        server = LanSyncServer(
            pairing_token=pairing_token,
            host=host,
            port=port,
            allow_public=allow_public,
            peer_name=peer_name,
        )
        # Seed active manuscript snapshot into the server if present
        active_id = str(getattr(self, "active_doc_id", None) or "active_document")
        active_text = self._get_suite_active_markdown()
        if active_text:
            author = (
                self.get_active_author()
                if hasattr(self, "get_active_author")
                else ((getattr(proj, "author", None) or "Local Author") if proj else "Local Author")
            )
            server.seed_document(active_id, peer_name, active_text, author=author)

        bound_host, bound_port = server.start()
        self._lan_sync_server = server
        self._on_suite_status_message(f"Encrypted LAN Sync listening on {bound_host}:{bound_port}")
        return server

    def stop_lan_sync_server(self) -> bool:
        """Cleanly stop any active Encrypted LAN Peer Sync server and join all threads."""
        srv = getattr(self, "_lan_sync_server", None)
        if srv is None:
            return False
        self._lan_sync_server = None
        try:
            srv.stop()
        except Exception as exc:
            log_suppressed(_logger, "Failed stopping Encrypted LAN Sync server cleanly", exc)
        self._on_suite_status_message("Encrypted LAN Sync stopped")
        return True

    def sync_active_document_to_lan_peer(
        self,
        host: str,
        port: int,
        pairing_token: str,
        *,
        allow_public: bool = False,
    ) -> Dict[str, Any]:
        """Push the active manuscript document to an encrypted LAN peer with SHA-256 verification."""
        from ..core.lan_sync import LanSyncClient

        proj = getattr(self, "project", None)
        doc_id = str(getattr(self, "active_doc_id", None) or "active_document")
        title = (getattr(proj, "title", None) or "Active Document") if proj else "Active Document"
        author = (
            self.get_active_author()
            if hasattr(self, "get_active_author")
            else ((getattr(proj, "author", None) or "Local Author") if proj else "Local Author")
        )
        content = self._get_suite_active_markdown()
        client = LanSyncClient(
            host=host,
            port=port,
            pairing_token=pairing_token,
            allow_public=allow_public,
        )
        result = client.push_document(doc_id=doc_id, title=title, content=content, author=author)
        self._on_suite_status_message(f"LAN Peer Sync: {result.get('status', 'ok')}")
        return result

    def open_lan_sync_dialog(self, *, exec_dialog: bool = True) -> Any:
        """Open the offline Encrypted LAN Peer Sync control dialog."""
        dlg = _LanSyncControlDialog(self, parent=self)
        if exec_dialog:
            dlg.exec()
        return dlg

    def _fallback_retranslate_menus_and_tabs(self, locale: str) -> int:
        """Reversible fallback menu/tab retranslator used only if `core.i18n.retranslate_widget_tree` is absent."""
        fallback_map: Dict[str, Dict[str, str]] = {
            "es": {
                "File": "Archivo", "Edit": "Editar", "View": "Ver", "Plan": "Planificar",
                "Review": "Revisar", "Tools": "Herramientas", "Insert": "Insertar", "Help": "Ayuda",
                "Markdown": "Markdown", "LaTeX": "LaTeX", "Word (DOCX)": "Word (DOCX)",
                "Scrivenings": "Escenas", "Corkboard": "Tablero", "Outliner": "Esquema",
                "Timeline": "Cronología", "Characters": "Personajes", "References": "Referencias",
                "Data Studio": "Estudio de Datos", "Diff Viewer": "Comparador",
                "Slide Studio": "Estudio de Diapositivas", "Notebook Studio": "Estudio de Cuadernos",
                "Git Collab": "Colaboración Git",
            },
            "fr": {
                "File": "Fichier", "Edit": "Édition", "View": "Affichage", "Plan": "Planifier",
                "Review": "Révision", "Tools": "Outils", "Insert": "Insertion", "Help": "Aide",
                "Slide Studio": "Studio Diapos", "Notebook Studio": "Studio Carnets",
                "Data Studio": "Studio Données", "Git Collab": "Collab Git",
            },
            "de": {
                "File": "Datei", "Edit": "Bearbeiten", "View": "Ansicht", "Plan": "Planen",
                "Review": "Prüfen", "Tools": "Werkzeuge", "Insert": "Einfügen", "Help": "Hilfe",
                "Slide Studio": "Folienstudio", "Notebook Studio": "Notebook-Studio",
                "Data Studio": "Datenstudio", "Git Collab": "Git-Kollab",
            },
            "ar": {
                "File": "ملف", "Edit": "تحرير", "View": "عرض", "Plan": "تخطيط",
                "Review": "مراجعة", "Tools": "أدوات", "Insert": "إدراج", "Help": "مساعدة",
                "Markdown": "ماركداون", "LaTeX": "لاتك", "Word (DOCX)": "وورد (DOCX)",
                "References": "المراجع", "Data Studio": "استوديو البيانات",
                "Slide Studio": "استوديو الشرائح", "Notebook Studio": "استوديو الدفاتر",
                "Git Collab": "تعاون Git",
            },
            "he": {
                "File": "קובץ", "Edit": "עריכה", "View": "תצוגה", "Plan": "תכנון",
                "Review": "סקירה", "Tools": "כלים", "Insert": "הוספה", "Help": "עזרה",
                "Data Studio": "סטודיו נתונים", "Slide Studio": "סטודיו מצגות",
                "Notebook Studio": "סטודיו מחברות", "Git Collab": "שיתוף Git",
            },
        }
        updated = 0
        loc_dict = fallback_map.get(locale, {})
        # Menus
        if callable(getattr(self, "menuBar", None)):
            try:
                mb = self.menuBar()
                menus = get_direct_child_menus(mb)
                for menu in menus:
                    if not hasattr(menu, "_mw_i18n_orig_title"):
                        orig_t = str(menu.title() if callable(getattr(menu, "title", None)) else "")
                        menu._mw_i18n_orig_title = orig_t
                    orig_t = str(getattr(menu, "_mw_i18n_orig_title", ""))
                    bare = orig_t.replace("&", "").strip()
                    has_amp = orig_t.startswith("&")
                    if locale == "en":
                        new_t = orig_t
                    else:
                        tr = loc_dict.get(bare, bare)
                        new_t = f"&{tr}" if has_amp else tr
                    if hasattr(menu, "setTitle"):
                        menu.setTitle(new_t)
                        updated += 1
                    elif hasattr(menu, "_title"):
                        menu._title = new_t
                        updated += 1
            except Exception as exc:
                log_suppressed(_logger, "Fallback menu retranslation failed", exc)

        # Workspace Tabs
        tabs = getattr(self, "tabs", None)
        if tabs is not None and hasattr(tabs, "count") and hasattr(tabs, "tabText"):
            try:
                if not hasattr(tabs, "_mw_i18n_orig_tabs"):
                    tabs._mw_i18n_orig_tabs = [str(tabs.tabText(i)) for i in range(tabs.count())]
                orig_tabs = list(getattr(tabs, "_mw_i18n_orig_tabs", []))
                for i in range(min(tabs.count(), len(orig_tabs))):
                    orig_lbl = orig_tabs[i]
                    new_lbl = orig_lbl if locale == "en" else loc_dict.get(orig_lbl, orig_lbl)
                    if hasattr(tabs, "setTabText"):
                        tabs.setTabText(i, new_lbl)
                        updated += 1
                    elif hasattr(tabs, "_tabs") and i < len(tabs._tabs):
                        w, _old = tabs._tabs[i]
                        tabs._tabs[i] = (w, new_lbl)
                        updated += 1
            except Exception as exc:
                log_suppressed(_logger, "Fallback tab retranslation failed", exc)
        return updated

    def switch_ui_language(
        self,
        locale: Optional[str] = None,
        *,
        exec_dialog: bool = True,
        persist: bool = True,
    ) -> Optional[str]:
        """Switch UI locale, retranslate menus/tabs/widgets live, persist preference, and apply RTL/LTR."""
        from ..core.i18n import (
            apply_qt_layout_direction,
            get_i18n_manager,
            is_rtl,
            set_locale,
            t,
        )

        if locale is None:
            dlg = _LanguageSwitcherDialog(self, parent=self)
            if exec_dialog:
                dlg.exec()
            return dlg.selected_locale

        resolved = set_locale(locale)
        self.ui_locale = resolved
        direction = apply_qt_layout_direction(self, resolved)

        app = QApplication.instance() if callable(getattr(QApplication, "instance", None)) else None
        if app is not None:
            apply_qt_layout_direction(app, resolved)

        # Live-retranslate menus, actions, workspace tabs, docks, buttons & labels cleanly
        retranslated = False
        try:
            from ..core.i18n import retranslate_widget_tree

            retranslate_widget_tree(self, resolved)
            retranslated = True
        except ImportError as exc:
            log_suppressed(_logger, "retranslate_widget_tree not yet available; using reversible fallback", exc)
        except Exception as exc:
            log_suppressed(_logger, "retranslate_widget_tree failed on MultiWriterApp", exc)

        if not retranslated:
            self._fallback_retranslate_menus_and_tabs(resolved)
            for panel_attr in ("git_collab_panel", "project_explorer_dock"):
                panel_obj = getattr(self, panel_attr, None)
                if panel_obj is not None:
                    apply_qt_layout_direction(panel_obj, resolved)
                    if hasattr(panel_obj, "retranslate_ui"):
                        try:
                            panel_obj.retranslate_ui()
                        except Exception as exc:
                            log_suppressed(_logger, f"Failed retranslating {panel_attr}", exc)
        else:
            explorer_dock = getattr(self, "project_explorer_dock", None)
            if explorer_dock is not None:
                apply_qt_layout_direction(explorer_dock, resolved)
                if hasattr(explorer_dock, "retranslate_ui"):
                    try:
                        explorer_dock.retranslate_ui(resolved)
                    except Exception as exc:
                        log_suppressed(_logger, "Failed retranslating project_explorer_dock", exc)

        # Keep compact status-bar language selector synchronized
        lang_combo = getattr(self, "suite_lang_combo", None)
        if lang_combo is not None and hasattr(lang_combo, "findData"):
            idx = lang_combo.findData(resolved)
            if idx >= 0 and lang_combo.currentIndex() != idx:
                self._syncing_lang_combo = True
                try:
                    lang_combo.setCurrentIndex(idx)
                finally:
                    self._syncing_lang_combo = False

        # Persist locale preference locally (offline JSON) when requested
        if persist:
            try:
                from ..core.i18n import save_locale_preference

                save_locale_preference(resolved)
            except ImportError as exc:
                log_suppressed(_logger, "save_locale_preference not yet available in core.i18n", exc)
            except Exception as exc:
                log_suppressed(_logger, "Failed saving UI locale preference", exc)

        mgr = get_i18n_manager()
        dir_text = t("i18n.rtl_enabled") if is_rtl(resolved) else t("i18n.ltr_enabled")
        self._on_suite_status_message(
            f"{t('i18n.current_language', name=mgr.locale_display_name(resolved))} ({direction.upper()} — {dir_text})"
        )
        return resolved

    def _apply_window_accessibility_pass(self) -> Dict[str, Any]:
        """Run non-invasive Qt accessibility metadata pass across the window widget tree."""
        try:
            from .accessibility import apply_accessibility_metadata

            return apply_accessibility_metadata(self)
        except Exception as exc:
            log_suppressed(_logger, "Accessibility metadata pass failed on MultiWriterApp", exc)
            return {"visited": 0, "updated": 0, "already_labeled": 0, "coverage_pct": 100.0}

    def run_accessibility_audit(self, *, show_dialog: bool = True) -> Dict[str, Any]:
        """Apply accessibility metadata and return a full widget accessibility coverage audit."""
        from ..core.i18n import t
        from .accessibility import apply_accessibility_metadata, audit_widget_accessibility

        apply_accessibility_metadata(self)
        report = audit_widget_accessibility(self)
        summary = t(
            "a11y.coverage_summary",
            coverage=report["coverage_pct"],
            covered=report["fully_accessible_widgets"],
            total=report["total_widgets"],
        )
        self._on_suite_status_message(summary)
        if show_dialog:
            QMessageBox.information(self, t("a11y.audit_title"), summary)
        return report

    # ------------------------------------------------------------------
    # Direct Export Helpers (.pptx, .xlsx, .ipynb)
    # ------------------------------------------------------------------

    def _default_suite_export_path(self, suffix: str) -> str:
        proj = getattr(self, "project", None)
        slug = _safe_slug(getattr(proj, "title", "") if proj else "manuscript")
        root = getattr(proj, "root_dir", None) if proj else None
        if root and os.path.isdir(root):
            return os.path.join(root, "exports", f"{slug}{suffix}")
        return f"{slug}{suffix}"

    def _export_pptx(self, output_path: Optional[str] = None) -> Optional[str]:
        """Export active slide deck or active manuscript to standards-compliant `.pptx`."""
        interactive = output_path is None
        path = output_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export PowerPoint Presentation",
                self._default_suite_export_path(".pptx"),
                "PowerPoint Presentations (*.pptx);;All Files (*)",
            )
        if not path:
            return None
        if not str(path).lower().endswith(".pptx"):
            path = f"{path}.pptx"
        parent_dir = os.path.dirname(os.path.abspath(path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        theme_map = {
            "light": "academic_light",
            "dark": "midnight_dark",
            "sepia": "editorial_sepia",
        }
        pptx_theme = theme_map.get(getattr(self, "theme_mode", "light"), "academic_light")
        proj = getattr(self, "project", None)
        title = (getattr(proj, "title", None) or "Presentation") if proj else "Presentation"
        author = (
            self.get_active_author()
            if hasattr(self, "get_active_author")
            else ((getattr(proj, "author", None) or "") if proj else "")
        )
        base_dir = getattr(proj, "root_dir", None) if proj else None

        try:
            slide_tab = getattr(self, "slide_studio_tab", None)
            if (
                slide_tab is not None
                and hasattr(self, "tabs")
                and hasattr(self.tabs, "currentWidget")
                and self.tabs.currentWidget() is slide_tab
                and hasattr(slide_tab, "export_pptx_to")
            ):
                written = slide_tab.export_pptx_to(path, theme=pptx_theme)
            else:
                from ..export.pptx_export import PptxExporter

                md_text = self._get_suite_active_markdown()
                exporter = PptxExporter()
                written = exporter.export_markdown_to_pptx(
                    md_text,
                    path,
                    title=title,
                    author=author,
                    theme=pptx_theme,
                    base_dir=base_dir,
                )
            self._on_suite_status_message(f"Exported {os.path.basename(str(written or path))}")
            return str(written or path)
        except Exception as exc:
            log_suppressed(_logger, f"PowerPoint (.pptx) export failed for {path!r}", exc)
            if interactive:
                QMessageBox.critical(self, "PowerPoint Export Failed", f"Could not export .pptx:\n{exc}")
            return None

    def _export_xlsx(self, output_path: Optional[str] = None) -> Optional[str]:
        """Export Data Studio workbook/datasets or manuscript summary to native `.xlsx` with formulas."""
        interactive = output_path is None
        path = output_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Excel Workbook",
                self._default_suite_export_path(".xlsx"),
                "Excel Workbooks (*.xlsx);;All Files (*)",
            )
        if not path:
            return None
        if not str(path).lower().endswith(".xlsx"):
            path = f"{path}.xlsx"
        parent_dir = os.path.dirname(os.path.abspath(path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        try:
            from ..data_studio.xlsx_export import XlsxExporter

            ds_tab = getattr(self, "data_studio_tab", None)
            written: Optional[str] = None

            wb = getattr(ds_tab, "workbook", None) or getattr(ds_tab, "calc_workbook", None) if ds_tab is not None else None
            wb_sheets = getattr(wb, "sheets", None) if wb is not None else None

            def _sheet_has_data(sh: Any) -> bool:
                grid = getattr(sh, "_grid", None)
                if isinstance(grid, dict) and bool(grid):
                    return True
                cells = getattr(sh, "cells", None)
                return isinstance(cells, dict) and bool(cells)

            wb_has_cells = bool(
                isinstance(wb_sheets, dict)
                and any(_sheet_has_data(sh) for sh in wb_sheets.values())
            )
            if wb_has_cells:
                written = XlsxExporter.export_workbook_to_xlsx(wb, path)
            else:
                ds_map = None
                if ds_tab is not None:
                    raw_datasets = getattr(ds_tab, "_loaded_datasets", None)
                    if not isinstance(raw_datasets, dict):
                        raw_datasets = getattr(ds_tab, "datasets", None)
                    if isinstance(raw_datasets, dict) and raw_datasets and all(
                        isinstance(getattr(v, "columns", None), list) and isinstance(getattr(v, "rows", None), list)
                        for v in raw_datasets.values()
                    ):
                        ds_map = raw_datasets
                    else:
                        single_ds = getattr(ds_tab, "dataset", None)
                        if (
                            single_ds is not None
                            and isinstance(getattr(single_ds, "columns", None), list)
                            and isinstance(getattr(single_ds, "rows", None), list)
                        ):
                            ds_map = {"Active_Dataset": single_ds}
                if ds_map:
                    written = XlsxExporter.export_datasets_to_xlsx(ds_map, path)
                else:
                    proj = getattr(self, "project", None)
                    rows: List[List[Any]] = []
                    if proj is not None and getattr(proj, "items", None):
                        for iid, item in proj.items.items():
                            if getattr(item, "type", "") == "text":
                                txt = proj.get_text(iid) or ""
                                rows.append([item.title, len(txt.split()), len(txt)])
                    if not rows:
                        md_text = self._get_suite_active_markdown()
                        rows = [["Active Document", len(md_text.split()), len(md_text)]]
                    total_row_idx = len(rows)
                    total_words = sum(r[1] for r in rows)
                    total_chars = sum(r[2] for r in rows)
                    rows.append(["Total", total_words, total_chars])
                    sheets = {
                        "Manuscript_Summary": {
                            "columns": ["Section", "Words", "Characters"],
                            "rows": rows,
                            "formulas": {
                                (total_row_idx, 1): f"=SUM(B2:B{total_row_idx + 1})",
                                (total_row_idx, 2): f"=SUM(C2:C{total_row_idx + 1})",
                            },
                        }
                    }
                    written = XlsxExporter.export_sheets_to_xlsx(sheets, path, freeze_header=True)

            self._on_suite_status_message(f"Exported {os.path.basename(str(written or path))}")
            return str(written or path)
        except Exception as exc:
            log_suppressed(_logger, f"Excel (.xlsx) export failed for {path!r}", exc)
            if interactive:
                QMessageBox.critical(self, "Excel Export Failed", f"Could not export .xlsx:\n{exc}")
            return None

    def _export_ipynb(self, output_path: Optional[str] = None) -> Optional[str]:
        """Export active Notebook Studio session or active Markdown manuscript to `.ipynb` v4."""
        interactive = output_path is None
        path = output_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Jupyter Notebook",
                self._default_suite_export_path(".ipynb"),
                "Jupyter Notebooks (*.ipynb);;All Files (*)",
            )
        if not path:
            return None
        if not str(path).lower().endswith(".ipynb"):
            path = f"{path}.ipynb"
        parent_dir = os.path.dirname(os.path.abspath(path))
        if parent_dir:
            os.makedirs(parent_dir, exist_ok=True)

        try:
            nb_tab = getattr(self, "notebook_studio_tab", None)
            if (
                nb_tab is not None
                and hasattr(self, "tabs")
                and hasattr(self.tabs, "currentWidget")
                and self.tabs.currentWidget() is nb_tab
                and hasattr(nb_tab, "save_ipynb")
            ):
                written = nb_tab.save_ipynb(path)
            else:
                from ..data_studio.notebook_kernel import NotebookDocument

                md_text = self._get_suite_active_markdown()
                nb_doc = NotebookDocument.from_markdown(md_text)
                written = nb_doc.save_ipynb(path)
            self._on_suite_status_message(f"Exported {os.path.basename(str(written or path))}")
            return str(written or path)
        except Exception as exc:
            log_suppressed(_logger, f"Jupyter Notebook (.ipynb) export failed for {path!r}", exc)
            if interactive:
                QMessageBox.critical(self, "Notebook Export Failed", f"Could not export .ipynb:\n{exc}")
            return None

    # ------------------------------------------------------------------
    # Wave G Native Scrivener 2/3 (.scriv) Import & Export Helpers
    # ------------------------------------------------------------------

    def _import_scrivener_project(
        self,
        scriv_dir: Optional[str] = None,
        target_dir: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Import a native Scrivener 2/3 (`.scriv`) bundle into a new or active Multi-Writer project."""
        interactive = scriv_dir is None
        source_dir = scriv_dir
        dest_dir = target_dir

        if not source_dir:
            source_dir = QFileDialog.getExistingDirectory(
                self,
                "Import Scrivener Project (.scriv)",
                "",
            )
        if not source_dir:
            return None

        if interactive and not dest_dir:
            dest_dir = QFileDialog.getExistingDirectory(
                self,
                "Select Directory for Imported Scrivener Project",
                "",
            )
            if not dest_dir:
                return None

        try:
            from ..core.project import MultiWriterProject
            from ..core.scrivener_io import ScrivenerImporter

            if dest_dir:
                proj = MultiWriterProject(dest_dir)
                proj.initialize_new(title="Imported Scrivener Project", template="empty")
                try:
                    summary = ScrivenerImporter.import_scriv(source_dir, proj)
                finally:
                    proj.release_lock()
                if hasattr(self, "open_project"):
                    self.open_project(dest_dir)
            else:
                proj = getattr(self, "project", None)
                if proj is None:
                    if interactive:
                        QMessageBox.warning(
                            self,
                            "Scrivener Import",
                            "No active project or target directory available for Scrivener import.",
                        )
                    return None
                summary = ScrivenerImporter.import_scriv(source_dir, proj)
                binder = getattr(self, "binder", None)
                if binder is not None and hasattr(binder, "load_project"):
                    try:
                        binder.load_project(proj)
                    except Exception as exc:
                        log_suppressed(_logger, "Failed reloading binder after Scrivener import", exc)

            title = str(summary.get("title") or os.path.basename(os.path.normpath(source_dir)))
            scenes = int(summary.get("scenes", 0))
            folders = int(summary.get("folders", 0))
            fmt_ver = str(summary.get("format_version") or "Scrivener")
            self._on_suite_status_message(f"Imported {title} ({scenes} scenes, {folders} folders)")
            if interactive:
                QMessageBox.information(
                    self,
                    "Scrivener Import",
                    f"Imported '{title}' ({fmt_ver}): {folders} folders and {scenes} scenes.",
                )
            return summary
        except Exception as exc:
            log_suppressed(_logger, f"Scrivener (.scriv) import failed for {source_dir!r}", exc)
            if interactive:
                QMessageBox.critical(
                    self,
                    "Scrivener Import Failed",
                    f"Could not import Scrivener (.scriv) project:\n{exc}",
                )
            return None

    def _export_scrivener_project(
        self,
        output_dir: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Export the active Multi-Writer project into a Scrivener 3 (`.scriv`) bundle."""
        interactive = output_dir is None
        proj = getattr(self, "project", None)
        if proj is None:
            if interactive:
                QMessageBox.warning(
                    self,
                    "Scrivener Export",
                    "No active manuscript project loaded to export.",
                )
            return None

        # Flush any pending editor buffers before reading project documents
        scriv_tab = getattr(self, "scrivenings_tab", None)
        is_flag_fn = getattr(self, "_is_flag_true", None)
        save_scriv_fn = getattr(self, "_save_dirty_scrivenings", None)
        if scriv_tab is not None and callable(is_flag_fn) and callable(save_scriv_fn):
            try:
                if is_flag_fn(scriv_tab, "_is_dirty"):
                    save_scriv_fn(scriv_tab)
            except Exception as exc:
                log_suppressed(_logger, "Failed flushing Scrivenings tab before Scrivener export", exc)

        for flush_name in ("_flush_pending_split_doc_write", "_flush_pending_doc_write"):
            flush_fn = getattr(self, flush_name, None)
            if callable(flush_fn):
                try:
                    flush_fn()
                except Exception as exc:
                    log_suppressed(_logger, f"Failed invoking {flush_name} before Scrivener export", exc)

        path = output_dir
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Scrivener Project (.scriv)",
                self._default_suite_export_path(".scriv"),
                "Scrivener Projects (*.scriv);;All Files (*)",
            )
            if not path:
                return None
            if not str(path).lower().endswith(".scriv"):
                path = f"{path}.scriv"

        try:
            from ..core.scrivener_io import ScrivenerExporter

            summary = ScrivenerExporter.export_scriv(proj, path)
            bundle_name = os.path.basename(os.path.normpath(str(summary.get("output_dir") or path)))
            scenes = int(summary.get("scenes", 0))
            folders = int(summary.get("folders", 0))
            self._on_suite_status_message(f"Exported {bundle_name}")
            if interactive:
                QMessageBox.information(
                    self,
                    "Scrivener Export",
                    f"Exported Scrivener 3 bundle '{bundle_name}' ({folders} folders, {scenes} scenes).",
                )
            return summary
        except Exception as exc:
            log_suppressed(_logger, f"Scrivener (.scriv) export failed for {path!r}", exc)
            if interactive:
                QMessageBox.critical(
                    self,
                    "Scrivener Export Failed",
                    f"Could not export Scrivener (.scriv) project:\n{exc}",
                )
            return None
