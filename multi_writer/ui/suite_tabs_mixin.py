"""
Multi-Writer — Suite Tabs Mixin (Slide/Notebook/SQL/Scrivener + Wave H/J Shell Wiring)
======================================================================
Module:       multi_writer.ui.suite_tabs_mixin
Layer:        Desktop UI
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (os, re); multi_writer.core.logging_utils;
              multi_writer.ui.{headless_qt,theme}; lazy Wave F/G/H/J modules

Purpose:
    Keeps `multi_writer/ui/main_window.py` strictly modular (< 4,500 LOC) by
    encapsulating all Slide Studio (`.pptx`), Notebook Studio (`.ipynb`),
    SQL Studio shortcut wiring, Scrivener (`.scriv`) import/export, Wave H
    Local Git Collaboration Panel, Encrypted LAN Peer Sync controls, JSON
    i18n/RTL language switching, Qt Accessibility audit/metadata pass,
    Wave J Tools/Insert menu & Command Palette wiring (Complex Table Builder,
    SVG Figure Annotator, PDF/A-2b & Print Preflight, Insert Page Numbering
    Break, Encrypted Vault Lock/Unlock, Privacy & Secret Pre-Flight Scan,
    Read Aloud Offline TTS, and Local Plugin Manager), active-document sync
    hooks, 3-theme propagation (Light / Dark / Book Sepia), quick export
    helpers, and clean shutdown cleanup in a dedicated mixin.

Key Invariants & Design Notes:
    - Uses defensive lazy imports with structured logging (`log_suppressed`) so
      app startup stays fast and never crashes if optional modules are absent.
    - Zero silent `except ...: pass` handlers anywhere in this module.
    - Preserves canonical Activity Rail workspace tab counts (`write`: 4,
      `plan`: 4, `cite`: 1, `data`: 1, `review`: 1) by mounting Slide Studio,
      Notebook Studio, and Local Git Collaboration into dedicated `"slides"`,
      `"notebook"`, and `"git"` tab workspaces reachable from the Command
      Palette, Tools menu, and API.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from ..core.logging_utils import get_logger, log_suppressed
from .headless_qt import (
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    Qt,
    _HeadlessStubWidget,
)
from .theme import get_theme_tokens

_logger = get_logger("ui.suite_tabs_mixin")


def _safe_slug(name: str, fallback: str = "manuscript") -> str:
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", (name or "").strip()).strip("_")
    return slug or fallback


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
            self.slide_studio_tab = _HeadlessStubWidget(self)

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
            self.notebook_studio_tab = _HeadlessStubWidget(self)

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
            self.git_collab_panel = _HeadlessStubWidget(self)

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

        self._apply_window_accessibility_pass()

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
        """Propagate canonical theme name (`'light' | 'dark' | 'sepia'`) to Wave F & Wave H studio tabs."""
        mode = str(getattr(self, "theme_mode", "light") or "light").strip().lower()
        if mode not in ("light", "dark", "sepia"):
            mode = "dark" if getattr(self, "is_dark_theme", False) else "light"
        for attr in ("slide_studio_tab", "notebook_studio_tab", "git_collab_panel"):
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
        self._apply_window_accessibility_pass()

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
                "keywords": "privacy phi popia secret scan redaction luhn egaf api key preflight",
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
                top_menus: List[Any] = []
                if hasattr(mb, "_menus"):
                    top_menus = list(mb._menus)
                elif hasattr(mb, "actions"):
                    top_menus = [
                        act.menu()
                        for act in mb.actions()
                        if hasattr(act, "menu") and act.menu() is not None
                    ]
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
            submenus: List[Any] = []
            if hasattr(file_menu, "_submenus"):
                submenus = list(file_menu._submenus)
            elif hasattr(file_menu, "actions"):
                submenus = [
                    act.menu()
                    for act in file_menu.actions()
                    if hasattr(act, "menu") and act.menu() is not None
                ]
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

        # Wave J Insert menu wiring (added cleanly to menuBar without touching main_window.py)
        self._populate_suite_insert_menu()

    def _populate_suite_insert_menu(self) -> Any:
        """Locate or create the `&Insert` top-level menu and wire Wave J insert builders cleanly."""
        if not callable(getattr(self, "menuBar", None)):
            return None
        try:
            mb = self.menuBar()
            top_menus: List[Any] = []
            if hasattr(mb, "_menus"):
                top_menus = list(mb._menus)
            elif hasattr(mb, "actions"):
                top_menus = [
                    act.menu()
                    for act in mb.actions()
                    if hasattr(act, "menu") and act.menu() is not None
                ]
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

    def switch_ui_language(
        self,
        locale: Optional[str] = None,
        *,
        exec_dialog: bool = True,
    ) -> Optional[str]:
        """Switch UI locale and apply Qt LTR/RTL layout direction cleanly."""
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

        git_panel = getattr(self, "git_collab_panel", None)
        if git_panel is not None:
            apply_qt_layout_direction(git_panel, resolved)
            if hasattr(git_panel, "retranslate_ui"):
                try:
                    git_panel.retranslate_ui()
                except Exception as exc:
                    log_suppressed(_logger, "Failed retranslating GitCollabPanel", exc)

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
