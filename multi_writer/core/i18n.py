"""
Multi-Writer — Offline JSON i18n & Right-to-Left (RTL) Layout Engine
======================================================================
Module:       multi_writer.core.i18n
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (json, os, threading, typing); optional Qt layout bridge

Purpose:
    Provides a 100% offline, local-first internationalization (i18n) and
    Right-to-Left (RTL) layout engine for Multi-Writer:
      - Complete built-in core UI translation catalogs for 6 locales:
          * `en` — English (LTR)
          * `es` — Español (LTR)
          * `fr` — Français (LTR)
          * `de` — Deutsch (LTR)
          * `ar` — العربية (RTL)
          * `he` — עברית (RTL)
      - Community JSON language-pack loader (`load_locale_json(path)`),
        supporting both flat `{key: translation}` dictionaries and structured
        `{"locale": "...", "name": "...", "rtl": true|false, "strings": {...}}`
        packs with size and schema validation.
      - Automatic Qt layout direction switcher (`apply_qt_layout_direction`)
        setting `Qt.LayoutDirection.RightToLeft` / `LeftToRight` seamlessly in
        both real PySide6/PyQt6 and headless CI stub environments.

Key Invariants & Design Notes:
    - Zero external network requests, zero cloud translation services.
    - Thread-safe active locale state with safe fallback chain:
      requested locale -> active locale -> English (`en`) -> explicit `default` -> `key`.
    - Zero silent `except ...: pass` handlers anywhere in this module.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Callable, Dict, List, Mapping, Optional, Set

from .logging_utils import get_logger, log_suppressed

_logger = get_logger("core.i18n")

MAX_LOCALE_JSON_BYTES: int = 5 * 1024 * 1024  # 5 MB defensive cap for JSON packs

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

# ---------------------------------------------------------------------------
# Built-In Complete Core UI Translation Catalogs (6 Locales)
# ---------------------------------------------------------------------------

BUILTIN_CATALOGS: Dict[str, Dict[str, str]] = {
    "en": {
        "app.title": "Multi-Writer",
        "menu.file": "File",
        "menu.edit": "Edit",
        "menu.view": "View",
        "menu.tools": "Tools",
        "menu.help": "Help",
        "menu.import": "Import",
        "menu.export": "Export",
        "action.new_project": "New Project",
        "action.open_project": "Open Project",
        "action.save": "Save",
        "action.import": "Import",
        "action.export": "Export",
        "action.quit": "Quit",
        "tab.editor": "Markdown Editor",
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
        "theme.light": "Warm Paper (Light)",
        "theme.dark": "Midnight Slate (Dark)",
        "theme.sepia": "Book Sepia (Warm)",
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
        "i18n.switch_language": "Switch UI Language / RTL",
        "i18n.current_language": "Language: {name}",
        "i18n.rtl_enabled": "Right-to-Left (RTL) layout active",
        "i18n.ltr_enabled": "Left-to-Right (LTR) layout active",
        "i18n.load_json": "Load Custom JSON Locale...",
        "a11y.run_audit": "Run Accessibility Audit",
        "a11y.audit_title": "Qt Accessibility Audit",
        "a11y.coverage_summary": "Accessibility coverage: {coverage:.1f}% ({covered}/{total} widgets labeled)",
        "common.ok": "OK",
        "common.cancel": "Cancel",
        "common.close": "Close",
        "common.apply": "Apply",
        "common.search": "Search",
        "status.saved": "Saved",
        "status.unsaved": "Unsaved changes",
        "status.words_count": "{count} words",
    },
    "es": {
        "app.title": "Multi-Writer",
        "menu.file": "Archivo",
        "menu.edit": "Editar",
        "menu.view": "Ver",
        "menu.tools": "Herramientas",
        "menu.help": "Ayuda",
        "menu.import": "Importar",
        "menu.export": "Exportar",
        "action.new_project": "Nuevo proyecto",
        "action.open_project": "Abrir proyecto",
        "action.save": "Guardar",
        "action.import": "Importar",
        "action.export": "Exportar",
        "action.quit": "Salir",
        "tab.editor": "Editor Markdown",
        "tab.latex": "Editor LaTeX",
        "tab.word": "Word (DOCX)",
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
        "theme.light": "Papel cálido (Claro)",
        "theme.dark": "Pizarra nocturna (Oscuro)",
        "theme.sepia": "Sepia de libro (Cálido)",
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
        "i18n.switch_language": "Cambiar idioma de interfaz / RTL",
        "i18n.current_language": "Idioma: {name}",
        "i18n.rtl_enabled": "Diseño de derecha a izquierda (RTL) activo",
        "i18n.ltr_enabled": "Diseño de izquierda a derecha (LTR) activo",
        "i18n.load_json": "Cargar archivo JSON de idioma...",
        "a11y.run_audit": "Ejecutar auditoría de accesibilidad",
        "a11y.audit_title": "Auditoría de accesibilidad Qt",
        "a11y.coverage_summary": "Cobertura de accesibilidad: {coverage:.1f}% ({covered}/{total} controles etiquetados)",
        "common.ok": "Aceptar",
        "common.cancel": "Cancelar",
        "common.close": "Cerrar",
        "common.apply": "Aplicar",
        "common.search": "Buscar",
        "status.saved": "Guardado",
        "status.unsaved": "Cambios sin guardar",
        "status.words_count": "{count} palabras",
    },
    "fr": {
        "app.title": "Multi-Writer",
        "menu.file": "Fichier",
        "menu.edit": "Édition",
        "menu.view": "Affichage",
        "menu.tools": "Outils",
        "menu.help": "Aide",
        "menu.import": "Importer",
        "menu.export": "Exporter",
        "action.new_project": "Nouveau projet",
        "action.open_project": "Ouvrir un projet",
        "action.save": "Enregistrer",
        "action.import": "Importer",
        "action.export": "Exporter",
        "action.quit": "Quitter",
        "tab.editor": "Éditeur Markdown",
        "tab.latex": "Éditeur LaTeX",
        "tab.word": "Word (DOCX)",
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
        "theme.light": "Papier chaud (Clair)",
        "theme.dark": "Ardoise nocturne (Sombre)",
        "theme.sepia": "Sépia livre (Chaud)",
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
        "i18n.switch_language": "Changer la langue / RTL",
        "i18n.current_language": "Langue : {name}",
        "i18n.rtl_enabled": "Disposition droite à gauche (RTL) active",
        "i18n.ltr_enabled": "Disposition gauche à droite (LTR) active",
        "i18n.load_json": "Charger un pack de langue JSON...",
        "a11y.run_audit": "Lancer l'audit d'accessibilité",
        "a11y.audit_title": "Audit d'accessibilité Qt",
        "a11y.coverage_summary": "Couverture d'accessibilité : {coverage:.1f}% ({covered}/{total} widgets étiquetés)",
        "common.ok": "OK",
        "common.cancel": "Annuler",
        "common.close": "Fermer",
        "common.apply": "Appliquer",
        "common.search": "Rechercher",
        "status.saved": "Enregistré",
        "status.unsaved": "Modifications non enregistrées",
        "status.words_count": "{count} mots",
    },
    "de": {
        "app.title": "Multi-Writer",
        "menu.file": "Datei",
        "menu.edit": "Bearbeiten",
        "menu.view": "Ansicht",
        "menu.tools": "Werkzeuge",
        "menu.help": "Hilfe",
        "menu.import": "Importieren",
        "menu.export": "Exportieren",
        "action.new_project": "Neues Projekt",
        "action.open_project": "Projekt öffnen",
        "action.save": "Speichern",
        "action.import": "Importieren",
        "action.export": "Exportieren",
        "action.quit": "Beenden",
        "tab.editor": "Markdown-Editor",
        "tab.latex": "LaTeX-Editor",
        "tab.word": "Word (DOCX)",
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
        "theme.light": "Warmes Papier (Hell)",
        "theme.dark": "Mitternachtsschiefer (Dunkel)",
        "theme.sepia": "Buch-Sepia (Warm)",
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
        "i18n.switch_language": "UI-Sprache / RTL wechseln",
        "i18n.current_language": "Sprache: {name}",
        "i18n.rtl_enabled": "Rechts-nach-links-Layout (RTL) aktiv",
        "i18n.ltr_enabled": "Links-nach-rechts-Layout (LTR) aktiv",
        "i18n.load_json": "Eigene JSON-Sprachdatei laden...",
        "a11y.run_audit": "Barrierefreiheitsprüfung ausführen",
        "a11y.audit_title": "Qt-Barrierefreiheitsprüfung",
        "a11y.coverage_summary": "Barrierefreiheitsabdeckung: {coverage:.1f}% ({covered}/{total} Widgets beschriftet)",
        "common.ok": "OK",
        "common.cancel": "Abbrechen",
        "common.close": "Schließen",
        "common.apply": "Anwenden",
        "common.search": "Suchen",
        "status.saved": "Gespeichert",
        "status.unsaved": "Ungespeicherte Änderungen",
        "status.words_count": "{count} Wörter",
    },
    "ar": {
        "app.title": "Multi-Writer",
        "menu.file": "ملف",
        "menu.edit": "تحرير",
        "menu.view": "عرض",
        "menu.tools": "أدوات",
        "menu.help": "مساعدة",
        "menu.import": "استيراد",
        "menu.export": "تصدير",
        "action.new_project": "مشروع جديد",
        "action.open_project": "فتح مشروع",
        "action.save": "حفظ",
        "action.import": "استيراد",
        "action.export": "تصدير",
        "action.quit": "إنهاء",
        "tab.editor": "محرر ماركداون",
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
        "theme.light": "ورق دافئ (فاتح)",
        "theme.dark": "أردواز ليلي (داكن)",
        "theme.sepia": "سيبيا الكتاب (دافئ)",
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
        "i18n.switch_language": "تبديل لغة الواجهة / RTL",
        "i18n.current_language": "اللغة: {name}",
        "i18n.rtl_enabled": "تخطيط من اليمين إلى اليسار (RTL) مفعّل",
        "i18n.ltr_enabled": "تخطيط من اليسار إلى اليمين (LTR) مفعّل",
        "i18n.load_json": "تحميل ملف لغة JSON مخصص...",
        "a11y.run_audit": "تشغيل تدقيق إمكانية الوصول",
        "a11y.audit_title": "تدقيق إمكانية الوصول في Qt",
        "a11y.coverage_summary": "تغطية إمكانية الوصول: {coverage:.1f}% ({covered}/{total} عناصر موسومة)",
        "common.ok": "موافق",
        "common.cancel": "إلغاء",
        "common.close": "إغلاق",
        "common.apply": "تطبيق",
        "common.search": "بحث",
        "status.saved": "تم الحفظ",
        "status.unsaved": "تغييرات غير محفوظة",
        "status.words_count": "{count} كلمة",
    },
    "he": {
        "app.title": "Multi-Writer",
        "menu.file": "קובץ",
        "menu.edit": "עריכה",
        "menu.view": "תצוגה",
        "menu.tools": "כלים",
        "menu.help": "עזרה",
        "menu.import": "ייבוא",
        "menu.export": "ייצוא",
        "action.new_project": "פרויקט חדש",
        "action.open_project": "פתיחת פרויקט",
        "action.save": "שמירה",
        "action.import": "ייבוא",
        "action.export": "ייצוא",
        "action.quit": "יציאה",
        "tab.editor": "עורך Markdown",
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
        "theme.light": "נייר חם (בהיר)",
        "theme.dark": "צפחה לילית (כהה)",
        "theme.sepia": "ספיה ספרותית (חם)",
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
        "i18n.switch_language": "החלפת שפת ממשק / RTL",
        "i18n.current_language": "שפה: {name}",
        "i18n.rtl_enabled": "פריסה מימין לשמאל (RTL) פעילה",
        "i18n.ltr_enabled": "פריסה משמאל לימין (LTR) פעילה",
        "i18n.load_json": "טעינת חבילת שפה JSON מותאמת...",
        "a11y.run_audit": "הרצת ביקורת נגישות",
        "a11y.audit_title": "ביקורת נגישות Qt",
        "a11y.coverage_summary": "כיסוי נגישות: {coverage:.1f}% ({covered}/{total} פקדים מתויגים)",
        "common.ok": "אישור",
        "common.cancel": "ביטול",
        "common.close": "סגירה",
        "common.apply": "החל",
        "common.search": "חיפוש",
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
        self.set_locale(default_locale)

    @property
    def current_locale(self) -> str:
        with self._lock:
            return self._locale

    def get_locale(self) -> str:
        return self.current_locale

    def available_locales(self) -> List[str]:
        with self._lock:
            return list(self._catalogs.keys())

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


# ---------------------------------------------------------------------------
# Module-Level Singleton & Qt RTL Layout Helper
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


__all__ = [
    "BUILTIN_CATALOGS",
    "DEFAULT_RTL_LOCALES",
    "LOCALE_DISPLAY_NAMES",
    "MAX_LOCALE_JSON_BYTES",
    "I18nManager",
    "normalize_locale_code",
    "get_i18n_manager",
    "t",
    "set_locale",
    "get_locale",
    "is_rtl",
    "load_locale_json",
    "apply_qt_layout_direction",
]
