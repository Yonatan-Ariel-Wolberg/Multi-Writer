/* ============================================================================
 * Multi-Writer Web Studio — 6-Locale Live Offline i18n & BiDi RTL Engine
 * ============================================================================
 * Module:       web_studio/src/wave_k_i18n.js
 * Layer / Role: Web Studio (Offline Localization & RTL BiDi Support)
 * License:      MIT — Commercial-Safe, Rootless Open Source
 * Dependencies: Browser ES2020+ & DOM APIs (zero external CDNs or APIs)
 *
 * Purpose:
 *   Provides a 100% offline 6-locale localization engine (`en`, `es`, `fr`,
 *   `de`, `ar`, `he`) with automatic RTL (`dir="rtl"`) layout switching and
 *   two-layer lossless DOM translation:
 *     - Layer A: explicit `[data-i18n*]` attribute translation.
 *     - Layer B: reversible visible-text phrase translation preserving leading
 *       icon/emoji prefixes and restoring canonical English losslessly.
 *
 * Security & Rootless Invariants:
 *   - Zero external translation APIs, zero network calls, zero dynamic code
 *     evaluation, and zero premature HTML script-close tokens.
 *   - Mutates `textContent` / safe attributes rather than injecting raw HTML.
 *
 * Key Exports (Studio Scope):
 *   - `WEB_I18N_EXPANDED_ENTRIES`, `WEB_I18N_PHRASES`, `WEB_I18N_LOCALE_LIST`,
 *     `WEB_I18N_LAYER_B_SELECTORS`
 *   - `translateWebPhrase`
 * ============================================================================ */
        // =====================================================================
        // Wave K: Full 6-Locale Live Offline i18n Engine (en/es/fr/de/ar/he + RTL)
        // 135+ idiomatic keys + Two-Layer Reversible DOM Translation (Layer A:
        // [data-i18n*] attributes; Layer B: visible text phrase lookup with
        // emoji/icon prefix preservation & 100% lossless English restoration)
        // =====================================================================

        const WEB_I18N_EXPANDED_ENTRIES = Object.freeze([
            // [key, en, es, fr, de, ar, he]
            // Core Wave H keys (preserved verbatim for 100% backwards compatibility)
            ["cmd_palette", "⌘K Commands", "⌘K Comandos", "⌘K Commandes", "⌘K Befehle", "⌘K الأوامر", "⌘K פקודות"],
            ["open_file", "📂 Open File", "📂 Abrir archivo", "📂 Ouvrir fichier", "📂 Datei öffnen", "📂 فتح ملف", "📂 פתח קובץ"],
            ["save_file", "💾 Save File", "💾 Guardar archivo", "💾 Enregistrer", "💾 Speichern", "💾 حفظ الملف", "💾 שמור קובץ"],
            ["save_project", "📦 Save Project (.json)", "📦 Guardar proyecto (.json)", "📦 Projet (.json)", "📦 Projekt (.json)", "📦 حفظ المشروع (.json)", "📦 שמור פרויקט (.json)"],
            ["reset_demo", "↺ Reset Demo", "↺ Restablecer demo", "↺ Réinitialiser", "↺ Zurücksetzen", "↺ إعادة ضبط", "↺ איפוס דמו"],

            // Top Navbar
            ["nav_preview", "Full UI Preview", "Vista previa UI", "Aperçu complet", "UI-Vorschau", "معاينة الواجهة", "תצוגה מקדימה"],
            ["nav_diagnostic", "Live Diagnostic", "Diagnóstico en vivo", "Diagnostic en direct", "Live-Diagnose", "التشخيص المباشر", "אבחון חי"],
            ["nav_downloads", "Downloads", "Descargas", "Téléchargements", "Downloads", "التنزيلات", "הורדות"],
            ["nav_architecture", "Architecture", "Arquitectura", "Architecture", "Architektur", "البنية التقنية", "ארכיטקטורה"],
            ["nav_github", "GitHub Repo ↗", "Repositorio GitHub ↗", "Dépôt GitHub ↗", "GitHub-Repo ↗", "مستودع GitHub ↗", "מאגר GitHub ↗"],
            ["theme_light", "Light", "Claro", "Clair", "Hell", "فاتح", "בהיר"],
            ["theme_dark", "Dark", "Oscuro", "Sombre", "Dunkel", "داكن", "כהה"],
            ["theme_sepia", "Sepia", "Sepia", "Sépia", "Sepia", "بني دافئ", "ספיה"],

            // Hero Section
            ["hero_badge", "100% Offline Desktop • Zero Tracking • Offline-Ready Web PWA", "Escritorio 100% sin conexión • Cero rastreo • Web PWA sin conexión", "Bureau 100 % hors ligne • Zéro suivi • Web PWA hors ligne", "100 % Offline-Desktop • Null Tracking • Offline-Web-PWA", "تطبيق سطح مكتب بدون إنترنت 100% • بلا تتبع • ويب PWA يعمل دون اتصال", "שולחן עבודה 100% לא מקוון • אפס מעקב • אפליקציית רשת PWA לא מקוונת"],
            ["hero_title", "The All-in-One Offline Studio for Serious Academic & Creative Authors", "El estudio sin conexión todo en uno para autores académicos y creativos", "Le studio hors ligne tout-en-un pour auteurs académiques et créatifs", "Das All-in-One-Offline-Studio für akademische und kreative Autoren", "الاستوديو الشامل دون اتصال للمؤلفين الأكاديميين والمبدعين", "הסטודיו הלא מקוון הכול-באחד למחברים אקדמיים ויצירתיים"],
            ["hero_subtitle", "Write in Markdown, LaTeX, or Word (.docx), build publication tables and vector figures, query SQLite databases, and run offline AI in one calm, air-gapped studio across 32 unique modules.", "Redacta en Markdown, LaTeX o Word (.docx), crea tablas y figuras vectoriales, consulta SQLite y usa IA local en un estudio sereno y 100% sin conexión con 32 módulos únicos.", "Rédigez en Markdown, LaTeX ou Word (.docx), créez des tableaux et figures vectorielles, interrogez SQLite et utilisez l'IA locale dans un studio calme et hors ligne de 32 modules uniques.", "Schreiben Sie in Markdown, LaTeX oder Word (.docx), erstellen Sie Tabellen und Vektorgrafiken, fragen Sie SQLite ab und nutzen Sie Offline-KI in einem ruhigen Studio mit 32 eigenen Modulen.", "اكتب بـ Markdown أو LaTeX أو Word (.docx)، وأنشئ جداول ورسوماً متجهة، واستعلم من SQLite مع ذكاء اصطناعي محلي في استوديو هادئ ومعزول يضم 32 وحدة فريدة.", "כתוב ב-Markdown, LaTeX או Word (.docx), הפק טבלאות ותרשימים וקטוריים, הרץ שאילתות SQLite ובינה מלאכותית מקומית בסטודיו רגוע ומבודד עם 32 מודולים ייחודיים."],
            ["detecting_system", "Detecting your system...", "Detectando tu sistema...", "Détection de votre système...", "System wird erkannt...", "جارٍ اكتشاف نظامك...", "מזהה את המערכת שלך..."],
            ["or_select_platform", "Or select platform:", "O selecciona plataforma:", "Ou choisissez la plateforme :", "Oder Plattform wählen:", "أو اختر المنصة:", "או בחר פלטפורמה:"],
            ["one_line_install", "1-Line Install", "Instalación en 1 línea", "Installation en 1 ligne", "1-Zeilen-Installation", "تثبيت بسطر واحد", "התקנה בשורה אחת"],
            ["clean_uninstall", "Clean Uninstall", "Desinstalación limpia", "Désinstallation propre", "Saubere Deinstallation", "إزالة نظيفة", "הסרה נקייה"],
            ["copy_command", "Copy Command", "Copiar comando", "Copier la commande", "Befehl kopieren", "نسخ الأمر", "העתק פקודה"],

            // Showcase Presets & Preview Header
            ["showcase_heading", "Full Interactive Desktop UI Preview", "Vista previa interactiva completa del escritorio", "Aperçu interactif complet de l'interface bureau", "Vollständige interaktive Desktop-UI-Vorschau", "معاينة تفاعلية كاملة لواجهة سطح المكتب", "תצוגה מקדימה אינטראקטיבית מלאה של שולחן העבודה"],
            ["preset_minimalist", "Minimalist Chrome", "Interfaz minimalista", "Interface minimaliste", "Minimalistische Oberfläche", "واجهة مبسطة", "ממשק מינימליסטי"],
            ["preset_fullchrome", "Full Studio Chrome", "Interfaz completa", "Interface complète", "Vollständiges Studio", "واجهة الاستوديو الكاملة", "ממשק סטודיו מלא"],
            ["preset_warm_paper", "Warm Paper", "Papel cálido", "Papier chaud", "Warmes Papier", "ورق دافئ", "נייר חם"],
            ["preset_midnight", "Midnight Slate", "Pizarra nocturna", "Ardoise nocturne", "Mitternachtsblau", "داكن ليلي", "צפחה לילית"],
            ["preset_book_sepia", "Book Sepia", "Sepia libro", "Sépia livre", "Buch-Sepia", "ورق كتاب بني", "ספיה ספר"],
            ["preset_ai_inspector", "Offline AI & Inspector", "IA local e inspector", "IA locale et inspecteur", "Offline-KI & Inspektor", "الذكاء المحلي والفاحص", "בינה מקומית ומפקח"],
            ["preset_cmd_palette", "Command Palette", "Paleta de comandos", "Palette de commandes", "Befehlspalette", "لوحة الأوامر", "לוח פקודות"],

            // Titlebar, Shell, Activity Rail & Binder
            ["autosave_active", "Local Auto-Save Active", "Autoguardado local activo", "Sauvegarde auto locale active", "Lokales Auto-Speichern aktiv", "الحفظ التلقائي المحلي نشط", "שמירה אוטומטית מקומית פעילה"],
            ["btn_binder", "Binder", "Archivador", "Classeur", "Mappe", "المجلد", "קלסר"],
            ["btn_idb_save", "IndexedDB Save", "Guardar en IndexedDB", "Sauvegarde IndexedDB", "IndexedDB speichern", "حفظ IndexedDB", "שמור ב-IndexedDB"],
            ["btn_privacy_scan", "Privacy Scan", "Escaneo privacidad", "Analyse vie privée", "Datenschutz-Scan", "فحص الخصوصية", "סריקת פרטיות"],
            ["btn_read_aloud", "Read Aloud", "Leer en voz alta", "Lire à voix haute", "Vorlesen", "قراءة بصوت عالٍ", "הקראה בקול"],
            ["rail_write", "Write", "Escribir", "Écrire", "Schreiben", "كتابة", "כתיבה"],
            ["rail_plan", "Plan", "Planear", "Planifier", "Planen", "تخطيط", "תכנון"],
            ["rail_cite", "Cite", "Citar", "Citer", "Zitieren", "توثيق", "ציטוט"],
            ["rail_data", "Data", "Datos", "Données", "Daten", "بيانات", "נתונים"],
            ["rail_diff", "Diff", "Cambios", "Diff", "Diff", "مقارنة", "השוואה"],
            ["project_binder", "PROJECT BINDER", "CARPETA DEL PROYECTO", "CLASSEUR DU PROJET", "PROJEKTMAPPE", "مجلد المشروع", "קלסר הפרויקט"],
            ["filter_binder", "Filter binder...", "Filtrar carpeta...", "Filtrer le classeur...", "Mappe filtern...", "تصفية المجلد...", "סנן קלסר..."],
            ["folder_manuscript", "Manuscript", "Manuscrito", "Manuscrit", "Manuskript", "المخطوطة", "כתב יד"],
            ["folder_research", "Research & Data", "Investigación y datos", "Recherche et données", "Forschung & Daten", "البحث والبيانات", "מחקר ונתונים"],
            ["sync_views", "Sync Views", "Sincronizar vistas", "Synchroniser vues", "Ansichten synchronisieren", "مزامنة العروض", "סנכרן תצוגות"],
            ["five_way_synced", "5-Way Synced", "Sincronizado en 5 vías", "Synchronisé sur 5 vues", "5-fach synchronisiert", "مزامنة خماسية", "מסונכרן ב-5 תצוגות"],
            ["mobile_editor", "Editor", "Editor", "Éditeur", "Editor", "المحرر", "עורך"],
            ["mobile_preview", "Preview", "Vista previa", "Aperçu", "Vorschau", "معاينة", "תצוגה"],
            ["mobile_drawer", "Drawer", "Panel", "Tiroir", "Leiste", "القائمة", "מגירה"],

            // Inspector Tabs
            ["insp_inspector", "Inspector", "Inspector", "Inspecteur", "Inspektor", "الفاحص", "מפקח"],
            ["insp_entities", "Entities", "Entidades", "Entités", "Entitäten", "الكيانات", "ישויות"],
            ["insp_ai", "Offline AI", "IA sin conexión", "IA hors ligne", "Offline-KI", "الذكاء المحلي", "בינה מקומית"],
            ["insp_assets", "Assets", "Recursos", "Ressources", "Dateien", "الأصول", "נכסים"],

            // ALL 14 Workspace Sub-Tabs (Proprietary Module Taxonomy — Localized Across All 6 Locales)
            ["tab_markdown", "VellumMark", "Editor VellumMark", "Éditeur VellumMark", "InkFlow-Editor", "محرر VellumMark", "עורך VellumMark"],
            ["tab_latex", "TeXAtelier", "Estudio Typeset", "Studio Typeset", "Typeset-Studio", "استوديو Typeset", "סטודיו Typeset"],
            ["tab_docx", "CodexPage", "Lienzo Folio", "Toile Folio", "Folio-Leinwand", "لوحة Folio", "קנבס Folio"],
            ["tab_chapters", "PersonaIndex", "Escenas PersonaIndex", "Scènes PersonaIndex", "CastBook-Szenen", "سجل PersonaIndex", "ספר PersonaIndex"],
            ["tab_slides", "PodiumStage", "Diapos PodiumStage", "Diapos PodiumStage", "SlideCraft-Folien", "استوديو PodiumStage", "סטודיו PodiumStage"],
            ["tab_corkboard", "BookSpine", "Tablero BookSpine", "Tableau BookSpine", "QuillBinder-Pinnwand", "لوحة BookSpine", "לוח BookSpine"],
            ["tab_plottr", "ThreadLine", "Tablero ThreadLine", "Tableau ThreadLine", "ArcBoard-Zeitachse", "لوحة ThreadLine", "ציר ThreadLine"],
            ["tab_snowflake", "SeedOutline", "Guía SeedOutline", "Plan SeedOutline", "FractalPlan-Assistent", "مخطط SeedOutline", "תכנון SeedOutline"],
            ["tab_zotero", "BiblioDesk", "Bóveda BiblioDesk", "Coffre BiblioDesk", "CiteVault-Bibliothek", "خزنة BiblioDesk", "כספת BiblioDesk"],
            ["tab_datastudio", "CellMatrix & ChromaPlot", "CellMatrix y ChromaPlot", "CellMatrix et ChromaPlot", "CellMatrix & VectorPlot-Daten", "CellMatrix وChromaPlot", "CellMatrix ו-VectorPlot"],
            ["tab_notebook", "KernelPad", "Cuaderno KernelPad", "Carnet KernelPad", "LabBench-Notizbuch", "مختبر KernelPad", "מעבדת KernelPad"],
            ["tab_knime", "NodeStream", "Flujo NodeStream", "Pipeline NodeStream", "DataLoom-Pipeline", "خط NodeStream", "צינור NodeStream"],
            ["tab_assetshelf", "Tabularium Shelf", "Estante Tabularium", "Étagère Tabularium", "TabulaPress-Ablage", "رف Tabularium", "מדף Tabularium"],
            ["tab_diff", "DeltaTrace", "Cambios DeltaTrace", "Versions DeltaTrace", "ChronoDiff-Verlauf", "سجل DeltaTrace", "היסטוריית DeltaTrace"],
            // Backward-compatible phrase aliases for legacy labels in translateWebPhrase()
            ["alias_datastudio", "Data Studio & Plots", "Datos y gráficos", "Données et graphes", "Daten & Diagramme", "البيانات والرسوم", "נתונים ותרשימים"],
            ["alias_chapters", "Scrivenings & Scenes", "Escenas y capítulos", "Scènes et chapitres", "Szenen & Kapitel", "المشاهد والفصول", "סצנות ופרקים"],
            ["alias_slides", "Slides (.pptx)", "Diapositivas (.pptx)", "Diapos (.pptx)", "Folien (.pptx)", "الشرائح (.pptx)", "שקופיות (.pptx)"],
            ["alias_notebook", "Notebook (.ipynb)", "Cuaderno (.ipynb)", "Carnet (.ipynb)", "Notizbuch (.ipynb)", "دفتر الكود (.ipynb)", "מחברת (.ipynb)"],

            // Editor Toolbars (Markdown, LaTeX, Word, Wave K)
            ["tb_bold", "Bold", "Negrita", "Gras", "Fett", "عريض", "מודגש"],
            ["tb_italic", "Italic", "Cursiva", "Italique", "Kursiv", "مائل", "נטוי"],
            ["tb_underline", "Underline", "Subrayado", "Souligné", "Unterstrichen", "تسطير", "קו תחתון"],
            ["tb_inline_code", "Inline Code", "Código en línea", "Code en ligne", "Inline-Code", "كود مضمّن", "קוד מוטבע"],
            ["tb_code_block", "Code Block", "Bloque de código", "Bloc de code", "Codeblock", "كتلة كود", "בלוק קוד"],
            ["tb_symbols", "Symbols (350+)", "Símbolos (350+)", "Symboles (350+)", "Symbole (350+)", "الرموز (+350)", "סמלים (350+)"],
            ["tb_smart_diagrams", "Smart Diagrams", "Diagramas inteligentes", "Diagrammes intelligents", "Smart-Diagramme", "مخططات ذكية", "תרשימים חכמים"],
            ["tb_grammar", "Grammar", "Gramática", "Grammaire", "Grammatik", "التدقيق النحوي", "דקדוק"],
            ["tb_mermaid", "Mermaid Diagram", "Diagrama Mermaid", "Diagramme Mermaid", "Mermaid-Diagramm", "مخطط Mermaid", "תרשים Mermaid"],
            ["tb_landscape_break", "Landscape Break", "Salto horizontal", "Saut paysage", "Querformat-Umbruch", "فاصل أفقي", "מעבר לרוחב"],
            ["tb_portrait_break", "Portrait Break", "Salto vertical", "Saut portrait", "Hochformat-Umbruch", "فاصل عمودي", "מעבר לאורך"],
            ["tb_landscape", "Landscape", "Horizontal", "Paysage", "Querformat", "أفقي", "לרוחב"],
            ["tb_portrait", "Portrait", "Vertical", "Portrait", "Hochformat", "عمودي", "לאורך"],
            ["tb_page_numbering", "Page Numbering", "Numeración páginas", "Numérotation", "Seitennummern", "ترقيم الصفحات", "מספור עמודים"],
            ["tb_table_builder", "Table Builder", "Constructor tablas", "Générateur tableaux", "Tabellen-Editor", "منشئ الجداول", "בונה טבלאות"],
            ["tb_complex_table", "Complex Table Builder", "Constructor tablas avanzadas", "Tableaux complexes", "Komplexe Tabellen", "منشئ الجداول المعقدة", "בונה טבלאות מורכבות"],
            ["tb_svg_annotator", "SVG Annotator", "Anotador SVG", "Annotateur SVG", "SVG-Annotator", "محرر تعليقات SVG", "מעיר איורי SVG"],
            ["tb_equation", "Equation", "Ecuación", "Équation", "Gleichung", "معادلة", "משוואה"],
            ["tb_figure", "Figure", "Figura", "Figure", "Abbildung", "شكل", "איור"],
            ["tb_subfigures", "Subfigures", "Subfiguras", "Sous-figures", "Teilabbildungen", "أشكال فرعية", "תתי-איורים"],
            ["tb_autocorrect_table", "Auto-Correct Table", "Autocorregir tabla", "Corriger tableau", "Tabelle korrigieren", "تصحيح الجدول تلقائياً", "תיקון טבלה אוטומטי"],
            ["tb_send_markdown", "Send to Markdown", "Enviar a Markdown", "Envoyer vers Markdown", "An Markdown senden", "إرسال إلى ماركداون", "שלח ל-Markdown"],
            ["tb_bullet", "Bullet", "Viñeta", "Puce", "Aufzählung", "تعداد نقطي", "תבליט"],
            ["tb_number", "Number", "Numerada", "Numérotée", "Nummerierung", "تعداد رقمي", "מספור"],
            ["tb_table", "Table", "Tabla", "Tableau", "Tabelle", "جدول", "טבלה"],
            ["tb_page_break", "Page Break", "Salto de página", "Saut de page", "Seitenumbruch", "فاصل صفحة", "מעבר עמוד"],
            ["tb_paginated_on", "Paginated Print: ON", "Impresión paginada: SÍ", "Impression paginée : OUI", "Seitenansicht: EIN", "معاينة الطباعة: مفعّل", "תצוגת הדפסה: פעיל"],
            ["tb_track_off", "Track Changes: OFF", "Control cambios: NO", "Suivi modif. : NON", "Änderungen: AUS", "تتبع التغييرات: متوقف", "עקוב אחר שינויים: כבוי"],
            ["tb_accept_all", "Accept All", "Aceptar todo", "Tout accepter", "Alle annehmen", "قبول الكل", "קבל הכול"],
            ["tb_reject_all", "Reject All", "Rechazar todo", "Tout rejeter", "Alle ablehnen", "رفض الكل", "דחה הכול"],
            ["tb_mail_merge", "Mail Merge", "Combinar correo", "Publipostage", "Serienbrief", "دمج المراسلات", "מיזוג דואר"],
            ["tb_readability", "Readability Inspector", "Inspector legibilidad", "Lisibilité", "Lesbarkeitsprüfung", "فاحص المقروئية", "מפקח קריאות"],
            ["tb_export_docx", "Export Word (.docx)", "Exportar Word (.docx)", "Exporter Word (.docx)", "Word (.docx) exportieren", "تصدير Word (.docx)", "ייצא Word (.docx)"],
            ["tb_export_odt", "Export LibreOffice (.odt)", "Exportar LibreOffice (.odt)", "Exporter LibreOffice (.odt)", "LibreOffice (.odt) exportieren", "تصدير LibreOffice (.odt)", "ייצא LibreOffice (.odt)"],
            ["lbl_template", "Template:", "Plantilla:", "Modèle :", "Vorlage:", "القالب:", "תבנית:"],
            ["lbl_symbols", "Symbols:", "Símbolos:", "Symboles :", "Symbole:", "الرموز:", "סמלים:"],
            ["pane_md_input", "Markdown & LaTeX Input", "Entrada Markdown y LaTeX", "Saisie Markdown et LaTeX", "Markdown- & LaTeX-Eingabe", "إدخال ماركداون ولاتك", "קלט Markdown ו-LaTeX"],
            ["pane_rendered_preview", "Rendered Preview", "Vista previa renderizada", "Aperçu rendu", "Gerenderte Vorschau", "المعاينة الفورية", "תצוגה מקדימה מעובדת"],
            ["pane_latex_preview", "Compiled Overleaf Preview", "Vista previa Overleaf", "Aperçu Overleaf compilé", "Kompilierte Overleaf-Vorschau", "معاينة Overleaf المجمّعة", "תצוגת Overleaf מקומפלת"],

            // Data Studio, Captions, SQL, Pivot, Slides, Notebook
            ["ds_dataset", "Dataset:", "Conjunto de datos:", "Jeu de données :", "Datensatz:", "مجموعة البيانات:", "מערך נתונים:"],
            ["ds_pivot_gen", "Pivot Table Generator", "Tabla dinámica", "Tableau croisé", "Pivot-Tabelle", "منشئ الجدول المحوري", "מחולל טבלת ציר"],
            ["ds_goal_seek", "Goal Seek Solver", "Buscar objetivo", "Valeur cible", "Zielwertsuche", "حل البحث عن الهدف", "פותר חתירה למטרה"],
            ["ds_export_md", "Export Markdown Table", "Exportar tabla Markdown", "Exporter tableau Markdown", "Markdown-Tabelle exportieren", "تصدير جدول ماركداون", "ייצא טבלת Markdown"],
            ["ds_export_latex", "Export LaTeX Table", "Exportar tabla LaTeX", "Exporter tableau LaTeX", "LaTeX-Tabelle exportieren", "تصدير جدول LaTeX", "ייצא טבלת LaTeX"],
            ["ds_copy_svg", "Copy Chart SVG", "Copiar gráfico SVG", "Copier graphique SVG", "Diagramm-SVG kopieren", "نسخ الرسم SVG", "העתק תרשים SVG"],
            ["ds_annotate_svg", "Annotate SVG Figure", "Anotar figura SVG", "Annoter figure SVG", "SVG-Grafik beschriften", "تعليق على شكل SVG", "הוסף הערות ל-SVG"],
            ["ds_export_xlsx", "Export .xlsx (Formulas)", "Exportar .xlsx (Fórmulas)", "Exporter .xlsx (Formules)", "Export .xlsx (Formeln)", "تصدير .xlsx (معادلات)", "ייצא .xlsx (נוסחאות)"],
            ["ds_evaluate", "Evaluate", "Evaluar", "Évaluer", "Berechnen", "حساب", "חשב"],
            ["ds_chart_type", "Chart Type:", "Tipo gráfico:", "Type graphique :", "Diagrammtyp:", "نوع الرسم:", "סוג תרשים:"],
            ["ds_palette", "Palette:", "Paleta:", "Palette :", "Palette:", "الألوان:", "פלטה:"],
            ["ds_add_composite", "Add Chart to Composite", "Añadir al compuesto", "Ajouter au composite", "Zur Komposition hinzufügen", "إضافة إلى الشكل المركب", "הוסף לקומפוזיט"],
            ["ds_compose_multi", "Compose Multi-Panel (A/B/C/D)", "Componer multipanel (A/B/C/D)", "Composer multi-panneaux", "Mehrpanel erstellen (A/B/C/D)", "تجميع متعدد اللوحات", "הרכב רב-פאנל (A/B/C/D)"],
            ["ds_clear", "Clear", "Limpiar", "Effacer", "Leeren", "مسح", "נקה"],
            ["ds_lof_lot_lbl", "LOF/LOT Short Heading + Full Detailed Caption:", "Título corto LOF/LOT + Leyenda completa:", "Titre court LOF/LOT + Légende complète :", "LOF/LOT-Kurztitel + Vollständige Bildunterschrift:", "العنوان المختصر للفهرس + التسمية الكاملة:", "כותרת קצרה LOF/LOT + כיתוב מפורט מלא:"],
            ["ds_emit_latex", "Emit LaTeX", "Insertar LaTeX", "Insérer LaTeX", "LaTeX einfügen", "إدراج LaTeX", "הוסף LaTeX"],
            ["ds_emit_md", "Emit MD", "Insertar MD", "Insérer MD", "MD einfügen", "إدراج MD", "הוסף MD"],
            ["ds_emit_word_tc", "Emit Word TC", "Insertar Word TC", "Insérer Word TC", "Word-TC einfügen", "إدراج Word TC", "הוסף Word TC"],
            ["ds_sql_title", "Offline SQL Studio (Read-Only)", "Estudio SQL sin conexión (Solo lectura)", "Studio SQL hors ligne (Lecture seule)", "Offline-SQL-Studio (Schreibgeschützt)", "استوديو SQL دون اتصال (للقراءة فقط)", "סטודיו SQL לא מקוון (לקריאה בלבד)"],
            ["ds_run_sql", "Run SQL Query", "Ejecutar consulta SQL", "Exécuter SQL", "SQL ausführen", "تشغيل استعلام SQL", "הרץ שאילתת SQL"],
            ["ds_reset_sql", "Reset Query", "Restablecer consulta", "Réinitialiser", "Zurücksetzen", "إعادة تعيين", "אפס שאילתה"],
            ["ds_pivot_title", "Live Pivot Table Builder", "Constructor de tabla dinámica", "Générateur de tableau croisé", "Live-Pivot-Tabellen-Editor", "منشئ الجداول المحورية", "בונה טבלאות ציר חי"],
            ["ds_build_pivot", "Build Pivot", "Crear tabla", "Construire", "Erstellen", "بناء الجدول", "בנה ציר"],

            // Slides & Notebook
            ["sl_sync_md", "Sync from Markdown", "Sincronizar desde Markdown", "Synchro depuis Markdown", "Aus Markdown laden", "مزامنة من ماركداون", "סנכרן מ-Markdown"],
            ["sl_add", "+ Slide", "+ Diapositiva", "+ Diapo", "+ Folie", "+ شريحة", "+ שקופית"],
            ["sl_dup", "Duplicate", "Duplicar", "Dupliquer", "Duplizieren", "تكرار", "שכפל"],
            ["sl_del", "Delete", "Eliminar", "Supprimer", "Löschen", "حذف", "מחק"],
            ["sl_apply_all", "Apply to All", "Aplicar a todas", "Appliquer à tout", "Auf alle anwenden", "تطبيق على الكل", "החל על הכול"],
            ["sl_export_pptx", "Export .pptx", "Exportar .pptx", "Exporter .pptx", "Export .pptx", "تصدير .pptx", "ייצא .pptx"],
            ["sl_push_md", "Push to Markdown", "Enviar a Markdown", "Envoyer vers Markdown", "An Markdown senden", "دفع إلى ماركداون", "שלח ל-Markdown"],
            ["nb_run_all", "Run All", "Ejecutar todo", "Tout exécuter", "Alle ausführen", "تشغيل الكل", "הרץ הכול"],
            ["nb_reset", "Reset Kernel", "Reiniciar núcleo", "Réinitialiser noyau", "Kernel zurücksetzen", "إعادة تشغيل النواة", "אפס קרנל"],
            ["nb_import", "Import .ipynb", "Importar .ipynb", "Importer .ipynb", "Import .ipynb", "استيراد .ipynb", "ייבא .ipynb"],
            ["nb_export", "Export .ipynb", "Exportar .ipynb", "Exporter .ipynb", "Export .ipynb", "تصدير .ipynb", "ייצא .ipynb"],

            // Modals, Test Suite, Downloads, Security, Architecture, Features & Footer
            ["modal_close", "Close", "Cerrar", "Fermer", "Schließen", "إغلاق", "סגור"],
            ["modal_done", "Done", "Listo", "Terminé", "Fertig", "تم", "סיום"],
            ["modal_copy_svg", "Copy SVG", "Copiar SVG", "Copier SVG", "SVG kopieren", "نسخ SVG", "העתק SVG"],
            ["modal_download_svg", "Download .svg", "Descargar .svg", "Télécharger .svg", "Download .svg", "تنزيل .svg", "הורד .svg"],
            ["modal_insert_editor", "Insert into Editor", "Insertar en el editor", "Insérer dans l'éditeur", "In Editor einfügen", "إدراج في المحرر", "הוסף לעורך"],
            ["modal_check_grammar", "Check Active Editor", "Revisar editor activo", "Vérifier l'éditeur", "Aktiven Editor prüfen", "فحص المحرر النشط", "בדוק עורך פעיל"],
            ["modal_rescan", "Re-Scan Now", "Volver a escanear", "Réanalyser", "Neu scannen", "إعادة الفحص", "סרוק שוב"],
            ["modal_copy_redacted", "Copy Redacted Text", "Copiar texto redactado", "Copier texte masqué", "Geschwärzten Text kopieren", "نسخ النص المنقّح", "העתק טקסט מושחר"],
            ["diag_heading", "Real-Time Architectural Verification", "Verificación arquitectónica en tiempo real", "Vérification architecturale en temps réel", "Echtzeit-Architekturprüfung", "التحقق المعماري الفوري", "אימות ארכיטקטוני בזמן אמת"],
            ["diag_runner_title", "Multi-Writer Diagnostic Test Runner", "Ejecutor de pruebas de diagnóstico", "Exécuteur de tests de diagnostic", "Multi-Writer Diagnosetest-Runner", "مشغّل اختبارات التشخيص", "מריץ בדיקות אבחון"],
            ["diag_run_all", "Run All Tests", "Ejecutar todas las pruebas", "Lancer tous les tests", "Alle Tests ausführen", "تشغيل جميع الاختبارات", "הרץ את כל הבדיקות"],
            ["dl_heading", "Direct Package Downloads", "Descargas directas de paquetes", "Téléchargements directs", "Direkte Paket-Downloads", "تنزيل الحزم المباشر", "הורדות חבילות ישירות"],
            ["dl_setup_exe", "Setup Wizard (.exe)", "Asistente de instalación (.exe)", "Assistant d'installation (.exe)", "Installationsassistent (.exe)", "معالج التثبيت (.exe)", "אשף התקנה (.exe)"],
            ["dl_macos", "Download for macOS (.zip)", "Descargar para macOS (.zip)", "Télécharger pour macOS (.zip)", "Für macOS laden (.zip)", "تنزيل لنظام macOS (.zip)", "הורד ל-macOS (.zip)"],
            ["dl_linux", "Download for Linux (.tar.gz)", "Descargar para Linux (.tar.gz)", "Télécharger pour Linux (.tar.gz)", "Für Linux laden (.tar.gz)", "تنزيل لنظام Linux (.tar.gz)", "הורד ל-Linux (.tar.gz)"],
            ["dl_view_src", "View Source Repository", "Ver código fuente", "Voir le code source", "Quellcode ansehen", "عرض الشيفرة المصدرية", "צפה בקוד המקור"],
            ["dl_unins_win", "Copy Windows Uninstall Command", "Copiar comando desinstalación Windows", "Copier désinstallation Windows", "Windows-Deinstallation kopieren", "نسخ أمر إزالة Windows", "העתק פקודת הסרה ל-Windows"],
            ["dl_unins_mac", "Copy macOS Uninstall Command", "Copiar comando desinstalación macOS", "Copier désinstallation macOS", "macOS-Deinstallation kopieren", "نسخ أمر إزالة macOS", "העתק פקודת הסרה ל-macOS"],
            ["dl_unins_lin", "Copy Linux Uninstall Command", "Copiar comando desinstalación Linux", "Copier désinstallation Linux", "Linux-Deinstallation kopieren", "نسخ أمر إزالة Linux", "העתק פקודת הסרה ל-Linux"],
            ["sec_heading", "Security, Verification & Immutability", "Seguridad, verificación e inmutabilidad", "Sécurité, vérification et immuabilité", "Sicherheit, Verifizierung & Unveränderlichkeit", "الأمان والتحقق وعدم القابلية للتغيير", "אבטחה, אימות ובלתי-ניתנות לשינוי"],
            ["arch_heading", "Commercial-Ready Dual-Engine Core & Next-Gen Cross-Platform Stack", "Núcleo dual comercial y pila multiplataforma de nueva generación", "Moteur double commercial et pile multiplateforme nouvelle génération", "Kommerzieller Dual-Engine-Kern & Next-Gen-Plattform-Stack", "محرك مزدوج جاهز تجارياً وبنية متعددة المنصات", "ליבת מנוע כפול מסחרית ומחסנית רב-פלטפורמית"],
            ["arch_layer1", "Dual-Engine & Commercial Desktop GUI", "Motor dual e interfaz de escritorio comercial", "Double moteur et interface bureau commerciale", "Dual-Engine & kommerzielle Desktop-GUI", "المحرك المزدوج وواجهة سطح المكتب", "מנוע כפול וממשק שולחן עבודה מסחרי"],
            ["arch_layer2", "Offline AI & 7 Built-in + Custom Skills", "IA sin conexión y 7 habilidades integradas + personalizadas", "IA hors ligne et 7 compétences intégrées + personnalisées", "Offline-KI & 7 integrierte + eigene Skills", "ذكاء محلي و7 مهارات مدمجة ومخصصة", "בינה מקומית ו-7 מיומנויות מובנות ומותאמות"],
            ["arch_layer3", "Next-Gen Cross-Platform Core", "Núcleo multiplataforma de nueva generación", "Noyau multiplateforme nouvelle génération", "Next-Gen-Plattformkern", "نواة الجيل القادم متعددة المنصات", "ליבת הדור הבא רב-פלטפורמית"],
            ["feat_heading", "Comprehensive Studio Capabilities", "Capacidades integrales del estudio", "Capacités complètes du studio", "Umfassende Studio-Funktionen", "القدرات الشاملة للاستوديو", "יכולות סטודיו מקיפות"],
            ["footer_credit", "Multi-Writer is an offline-first studio created by Yonatan Ariel Wolberg.", "Multi-Writer es un estudio sin conexión creado por Yonatan Ariel Wolberg.", "Multi-Writer est un studio hors ligne créé par Yonatan Ariel Wolberg.", "Multi-Writer ist ein Offline-First-Studio von Yonatan Ariel Wolberg.", "Multi-Writer هو استوديو يعمل دون اتصال من تطوير يوناتان أرييل وولبرغ.", "Multi-Writer הוא סטודיו לא מקוון שנוצר על ידי יונתן אריאל וולברג."],
            ["locale_status_prefix", "Language", "Idioma", "Langue", "Sprache", "اللغة", "שפה"],

            // Wave I: Workspace Focus Presets, Full-Screen Focus, Quick-Start Welcome Hub & Keyboard Shortcut Cheat-Sheet
            ["wi_focus_label", "Workspace:", "Espacio:", "Espace :", "Arbeitsbereich:", "مساحة العمل:", "סביבת עבודה:"],
            ["wi_preset_academic_focus", "Academic Focus", "Enfoque académico", "Focus académique", "Akademischer Fokus", "التركيز الأكاديمي", "מיקוד אקדמי"],
            ["wi_preset_zen_writer", "Zen Writer", "Escritura Zen", "Écriture Zen", "Zen-Schreiben", "كتابة هادئة", "כתיבה רגועה"],
            ["wi_preset_academic_latex", "Academic+", "Académico+", "Académique+", "Akademisch+", "أكاديمي+", "אקדמי+"],
            ["wi_preset_novel_scrivener", "Fiction & BookSpine", "Ficción y BookSpine", "Fiction & BookSpine", "Fiktion & BookSpine", "الخيال وBookSpine", "בדיון ו-BookSpine"],
            ["wi_preset_data_sql_notebooks", "Data & KernelPad", "Datos y KernelPad", "Données & KernelPad", "Daten & KernelPad", "البيانات وKernelPad", "נתונים ו-KernelPad"],
            ["wi_preset_office_suite", "CodexPage & Decks", "CodexPage y Diapositivas", "CodexPage & Diapos", "CodexPage & Folien", "CodexPage والشرائح", "CodexPage ושקופיות"],
            ["wi_preset_full_studio", "Full Suite", "Suite completa", "Suite complète", "Komplette Suite", "الحزمة الكاملة", "חבילה מלאה"],
            ["wi_focus_mode_enter", "Full-Screen Focus", "Modo enfoque completo", "Focus plein écran", "Vollbild-Fokus", "تركيز ملء الشاشة", "מיקוד מסך מלא"],
            ["wi_focus_mode_exit", "Exit Focus Mode", "Salir del modo enfoque", "Quitter le mode focus", "Fokusmodus beenden", "إنهاء وضع التركيز", "צא ממצב מיקוד"],
            ["wi_collapse_hero", "Collapse Hero", "Ocultar portada", "Masquer l'en-tête", "Hero ausblenden", "طي الواجهة", "כווץ פתיח"],
            ["wi_show_hero", "Show Hero", "Mostrar portada", "Afficher l'en-tête", "Hero anzeigen", "إظهار الواجهة", "הצג פתיח"],
            ["wi_quick_start_btn", "Quick-Start", "Inicio rápido", "Démarrage rapide", "Schnellstart", "بدء سريع", "התחלה מהירה"],
            ["wi_welcome_title", "Quick-Start Focus Launcher", "Lanzador de inicio rápido", "Lanceur de démarrage rapide", "Schnellstart-Fokus-Launcher", "مشغّل البدء السريع", "משגר התחלה מהירה"],
            ["wi_welcome_subtitle", "Pick a distraction-free workspace focus or launch a starter template — 100% offline, zero telemetry.", "Elige un enfoque sin distracciones o inicia una plantilla — 100% sin conexión y cero telemetría.", "Choisissez un espace sans distraction ou un modèle de départ — 100 % hors ligne, zéro télémétrie.", "Wähle einen ablenkungsfreien Fokus oder starte eine Vorlage — 100 % offline, ohne Telemetrie.", "اختر تركيز مساحة عمل بلا تشتيت أو ابدأ من قالب جاهز — 100% دون اتصال وبلا تتبع.", "בחר מיקוד ללא הסחות או פתח תבנית התחלה — 100% לא מקוון, אפס טלמטריה."],
            ["wi_welcome_offline_ready", "100% Offline Ready · Zero CDN · Local Auto-Save", "100% listo sin conexión · Cero CDN · Autoguardado local", "100 % prêt hors ligne · Zéro CDN · Sauvegarde locale", "100 % Offline-bereit · Null CDN · Lokales Auto-Speichern", "جاهز 100% دون اتصال · بلا CDN · حفظ تلقائي محلي", "מוכן 100% לא מקוון · אפס CDN · שמירה אוטומטית מקומית"],
            ["wi_welcome_step_presets", "1. Choose Workspace Focus", "1. Elegir enfoque de trabajo", "1. Choisir un mode de focus", "1. Arbeitsfokus wählen", "1. اختر تركيز مساحة العمل", "1. בחר מיקוד סביבת עבודה"],
            ["wi_welcome_step_templates", "2. Or Start from a Template", "2. O empezar desde una plantilla", "2. Ou démarrer depuis un modèle", "2. Oder mit einer Vorlage starten", "2. أو ابدأ من قالب جاهز", "2. או התחל מתבנית"],
            ["wi_tpl_phd_thesis", "PhD Thesis", "Tesis doctoral", "Thèse de doctorat", "Doktorarbeit", "أطروحة دكتوراه", "עבודת דוקטורט"],
            ["wi_tpl_journal_ms", "Journal Manuscript", "Manuscrito de revista", "Manuscrit scientifique", "Fachartikel-Manuskript", "مخطوطة مجلة علمية", "כתב יד לכתב עת"],
            ["wi_tpl_novel_ch", "Novel Chapter", "Capítulo de novela", "Chapitre de roman", "Romankapitel", "فصل رواية", "פרק ברומן"],
            ["wi_tpl_data_sql", "Data & SQL Analysis", "Análisis de datos y SQL", "Analyse Données & SQL", "Daten- & SQL-Analyse", "تحليل البيانات وSQL", "ניתוח נתונים ו-SQL"],
            ["wi_tpl_slide_deck", "Slide Deck", "Presentación de diapositivas", "Jeu de diapositives", "Folienpräsentation", "عرض شرائح", "מצגת שקופיות"],
            ["wi_welcome_open_shortcuts", "Keyboard Shortcuts (?)", "Atajos de teclado (?)", "Raccourcis clavier (?)", "Tastenkürzel (?)", "اختصارات لوحة المفاتيح (?)", "קיצורי מקלדת (?)"],
            ["wi_welcome_dismiss", "Dismiss", "Ocultar", "Masquer", "Ausblenden", "إخفاء", "הסתר"],
            ["wi_shortcuts_btn", "? Help", "? Ayuda", "? Aide", "? Hilfe", "? مساعدة", "? עזרה"],
            ["wi_shortcuts_title", "ScribeMind AI Help, Prompt Cookbook & Shortcuts", "Ayuda ScribeMind IA, Recetario de Prompts y Atajos", "Aide ScribeMind IA, Recettes de Prompts et Raccourcis", "ScribeMind KI-Hilfe, Prompt-Kochbuch & Tastenkürzel", "مساعدة ScribeMind AI وكتاب الأوامر والاختصارات", "עזרת ScribeMind AI, ספר פרומפטים וקיצורי מקלדת"],
            ["wi_shortcuts_subtitle", "Press ? anywhere outside text fields to toggle this 3-tab guide. 100% Offline · Suite A App Mastery + 36 Prompts (A–K).", "Pulsa ? fuera de cuadros de texto para abrir esta guía de 3 pestañas. 100% sin conexión · Suite A + 36 Prompts (A–K).", "Appuyez sur ? hors des champs texte pour ouvrir ce guide à 3 onglets. 100 % hors ligne · Suite A + 36 Prompts (A–K).", "Drücke ? außerhalb von Textfeldern für diese 3-Tab-Hilfe. 100 % offline · Suite A + 36 Prompts (A–K).", "اضغط ? خارج حقول النص لفتح هذا الدليل ذي 3 تبويبات. 100% دون اتصال · Suite A + 36 أمراً (A–K).", "לחץ ? מחוץ לשדות טקסט לפתיחת מדריך 3 הלשוניות. 100% לא מקוון · Suite A + 36 פרומפטים (A–K)."],
            ["wi_shortcuts_search_placeholder", "Search 36 shortcuts by key, action, or category...", "Buscar 36 atajos por tecla, acción o categoría...", "Rechercher 36 raccourcis par touche, action ou catégorie...", "36 Tastenkürzel nach Taste, Aktion oder Kategorie durchsuchen...", "ابحث في 36 اختصاراً بالمفتاح أو الإجراء أو الفئة...", "חפש 36 קיצורים לפי מקש, פעולה או קטגוריה..."],
            ["wi_shortcuts_cat_all", "All Categories", "Todas las categorías", "Toutes les catégories", "Alle Kategorien", "جميع الفئات", "כל הקטגוריות"],
            ["wi_shortcuts_cat_navigation", "Navigation & Focus", "Navegación y enfoque", "Navigation & Focus", "Navigation & Fokus", "التنقل والتركيز", "ניווט ומיקוד"],
            ["wi_shortcuts_cat_file_io", "File & Project I/O", "Archivos y proyectos", "Fichiers & Projets", "Datei & Projekt-I/O", "الملفات والمشاريع", "קבצים ופרויקטים"],
            ["wi_shortcuts_cat_editing", "Writing & Formatting", "Escritura y formato", "Écriture & Mise en forme", "Schreiben & Formatierung", "الكتابة والتنسيق", "כתיבה ועיצוב"],
            ["wi_shortcuts_cat_workspace_views", "Workspace & Layout", "Espacio y diseño", "Espace & Disposition", "Arbeitsbereich & Layout", "مساحة العمل والتخطيط", "סביבת עבודה ופריסה"],
            ["wi_shortcuts_cat_research_data", "Citations, Data & Diagrams", "Citas, datos y diagramas", "Citations, Données & Diagrammes", "Zitate, Daten & Diagramme", "الاستشهادات والبيانات والمخططات", "ציטוטים, נתונים ותרשימים"],
            ["wi_shortcuts_cat_accessibility_theme", "Themes & Accessibility", "Temas y accesibilidad", "Thèmes & Accessibilité", "Designs & Barrierefreiheit", "السمات وإمكانية الوصول", "ערכות נושא ונגישות"],
            ["wi_shortcuts_no_matches", "No shortcuts match your search.", "Ningún atajo coincide con tu búsqueda.", "Aucun raccourci ne correspond à votre recherche.", "Keine Tastenkürzel entsprechen deiner Suche.", "لا توجد اختصارات مطابقة لبحثك.", "אין קיצורים התואמים לחיפוש שלך."],
            ["wi_preset_desc_academic", "TeXAtelier, VellumMark, BiblioDesk, CellMatrix, Tabularium & DeltaTrace", "TeXAtelier, VellumMark, BiblioDesk, CellMatrix, Tabularium y DeltaTrace", "TeXAtelier, VellumMark, BiblioDesk, CellMatrix, Tabularium & DeltaTrace", "TeXAtelier, VellumMark, BiblioDesk, CellMatrix, Tabularium & DeltaTrace", "TeXAtelier وVellumMark وBiblioDesk وCellMatrix وDeltaTrace", "TeXAtelier, VellumMark, BiblioDesk, CellMatrix, Tabularium ו-DeltaTrace"],
            ["wi_preset_desc_novel", "BookSpine, Corkboard, ThreadLine, SeedOutline & DeltaTrace", "BookSpine, Tarjetas, ThreadLine, SeedOutline y DeltaTrace", "BookSpine, Tableau liège, ThreadLine, SeedOutline & DeltaTrace", "BookSpine, Pinnwand, ThreadLine, SeedOutline & DeltaTrace", "BookSpine وThreadLine وSeedOutline وDeltaTrace", "BookSpine, לוח שעם, ThreadLine, SeedOutline ו-DeltaTrace"],
            ["wi_preset_desc_data", "CellMatrix, StrataSQL, KernelPad (.ipynb), NodeStream & Tabularium", "CellMatrix, StrataSQL, KernelPad (.ipynb), NodeStream y Tabularium", "CellMatrix, StrataSQL, KernelPad (.ipynb), NodeStream & Tabularium", "CellMatrix, StrataSQL, KernelPad (.ipynb), NodeStream & Tabularium", "CellMatrix وStrataSQL وKernelPad وNodeStream وTabularium", "CellMatrix, StrataSQL, KernelPad (.ipynb), NodeStream ו-Tabularium"],
            ["wi_preset_desc_office", "CodexPage (.docx), PodiumStage (.pptx), CellMatrix, VellumMark & DeltaTrace", "CodexPage (.docx), PodiumStage (.pptx), CellMatrix, VellumMark y DeltaTrace", "CodexPage (.docx), PodiumStage (.pptx), CellMatrix, VellumMark & DeltaTrace", "CodexPage (.docx), PodiumStage (.pptx), CellMatrix, VellumMark & DeltaTrace", "CodexPage وPodiumStage وCellMatrix وVellumMark وDeltaTrace", "CodexPage (.docx), PodiumStage (.pptx), CellMatrix, VellumMark ו-DeltaTrace"],
            ["wi_preset_desc_full", "All 14 integrated writing, planning, data & review modules", "Los 14 módulos integrados de escritura, diseño, datos y revisión", "Les 14 modules intégrés d'écriture, planification, données et révision", "Alle 14 integrierten Schreib-, Planungs-, Daten- & Review-Module", "جميع الوحدات الـ14 المتكاملة للكتابة والتخطيط والبيانات والمراجعة", "כל 14 המודולים המשולבים לכתיבה, תכנון, נתונים וסקירה"],

            // Wave M2: Overleaf / VS Code-Style Physical Project Files & Nested Directory Tree Explorer
            ["m2_tab_binder", "Binder", "Archivador", "Classeur", "Mappe", "المجلد", "קלסר"],
            ["m2_tab_project_files", "Project Files", "Archivos del proyecto", "Fichiers du projet", "Projektdateien", "ملفات المشروع", "קובצי הפרויקט"],
            ["m2_topbar_files", "🗂 Project Files", "🗂 Archivos del proyecto", "🗂 Fichiers du projet", "🗂 Projektdateien", "🗂 ملفات المشروع", "🗂 קובצי הפרויקט"],
            ["m2_explorer_heading", "PROJECT FILES", "ARCHIVOS DEL PROYECTO", "FICHIERS DU PROJET", "PROJEKTDATEIEN", "ملفات المشروع", "קובצי הפרויקט"],
            ["m2_search_placeholder", "Search project files...", "Buscar archivos del proyecto...", "Rechercher des fichiers...", "Projektdateien durchsuchen...", "البحث في ملفات المشروع...", "חפש בקובצי הפרויקט..."],
            ["m2_btn_new_file", "+ File", "+ Archivo", "+ Fichier", "+ Datei", "+ ملف", "+ קובץ"],
            ["m2_btn_new_dir", "+ Dir", "+ Carpeta", "+ Dossier", "+ Ordner", "+ مجلد", "+ תיקייה"],
            ["m2_btn_toggle_collapse", "Collapse / Expand All", "Contraer / Expandir todo", "Réduire / Développer tout", "Alle einklappen / ausklappen", "طي / توسيع الكل", "כווץ / הרחב הכול"],
            ["m2_btn_open_folder", "📂 Open Folder", "📂 Abrir carpeta", "📂 Ouvrir dossier", "📂 Ordner öffnen", "📂 فتح مجلد", "📂 פתח תיקייה"],
            ["m2_count_dirs", "dirs", "carpetas", "dossiers", "Ordner", "مجلدات", "תיקיות"],
            ["m2_count_files", "files", "archivos", "fichiers", "Dateien", "ملفات", "קבצים"],
            ["m2_root_virtual", "Virtual Project (LocalStorage)", "Proyecto virtual (LocalStorage)", "Projet virtuel (LocalStorage)", "Virtuelles Projekt (LocalStorage)", "مشروع افتراضي (التخزين المحلي)", "פרויקט וירטואלי (אחסון מקומי)"],
            ["m2_root_local", "Local Folder", "Carpeta local", "Dossier local", "Lokaler Ordner", "مجلد محلي", "תיקייה מקומית"],
            ["m2_btn_create", "Create", "Crear", "Créer", "Erstellen", "إنشاء", "צור"],
            ["m2_btn_cancel", "Cancel", "Cancelar", "Annuler", "Abbrechen", "إلغاء", "ביטול"],
            ["m2_no_matches", "No matching project files.", "No se encontraron archivos.", "Aucun fichier correspondant.", "Keine passenden Dateien.", "لا توجد ملفات مطابقة.", "לא נמצאו קבצים תואמים."],
            ["m2_rail_files_tooltip", "FileCompass — Project Files (Ctrl+Alt+E)", "FileCompass — Archivos del proyecto (Ctrl+Alt+E)", "FileCompass — Fichiers du projet (Ctrl+Alt+E)", "FileCompass — Projektdateien (Ctrl+Alt+E)", "FileCompass — ملفات المشروع (Ctrl+Alt+E)", "FileCompass — קובצי הפרויקט (Ctrl+Alt+E)"],

            // Wave N: HealthBeacon Setup/Uninstall Wizard, Insert Image, KeystoneLock, SentinelScan & Offline Doctor
            ["wn_wizard_btn", "🧙 HealthBeacon Setup & Uninstall Wizard", "🧙 Asistente HealthBeacon de instalación", "🧙 Assistant HealthBeacon d'installation", "🧙 HealthBeacon Installations-Assistent", "🧙 معالج HealthBeacon للتثبيت والإزالة", "🧙 אשף HealthBeacon להתקנה והסרה"],
            ["wn_wizard_title", "HealthBeacon Interactive Setup & Graceful Uninstall Wizard", "Asistente interactivo HealthBeacon de instalación y desinstalación", "Assistant interactif HealthBeacon d'installation et désinstallation", "Interaktiver HealthBeacon Installations- & Deinstallations-Assistent", "معالج HealthBeacon التفاعلي للتثبيت والإزالة الآمنة", "אשף HealthBeacon אינטראקטיבי להתקנה והסרה בטוחה"],
            ["wn_insert_image_btn", "🖼 Insert Image", "🖼 Insertar imagen", "🖼 Insérer image", "🖼 Bild einfügen", "🖼 إدراج صورة", "🖼 הוסף תמונה"],
            ["wn_insert_image_title", "Insert Image / Picture with LOF Header & Caption", "Insertar imagen con título LOF y leyenda", "Insérer une image avec titre LOF et légende", "Bild mit LOF-Kurztitel & Bildunterschrift einfügen", "إدراج صورة مع عنوان فهرس وتسمية توضيحية", "הוסף תמונה עם כותרת LOF וכיתוב"],
            ["wn_ciphergate_btn", "🔒 KeystoneLock", "🔒 Bloqueo KeystoneLock", "🔒 Verrou KeystoneLock", "🔒 CipherGate-Sperre", "🔒 قفل KeystoneLock", "🔒 נעילת KeystoneLock"],
            ["wn_ciphergate_title", "KeystoneLock — Project Password Gate (PBKDF2-SHA256)", "KeystoneLock — Contraseña de proyecto (PBKDF2-SHA256)", "KeystoneLock — Mot de passe projet (PBKDF2-SHA256)", "KeystoneLock — Projekt-Passwortsperre (PBKDF2-SHA256)", "KeystoneLock — بوابة كلمة مرور المشروع (PBKDF2-SHA256)", "KeystoneLock — נעילת סיסמת פרויקט (PBKDF2-SHA256)"],
            ["wn_shieldscan_btn", "🎣 SentinelScan", "🎣 Escáner SentinelScan", "🎣 Analyse SentinelScan", "🎣 SentinelScan Phishing", "🎣 فاحص SentinelScan", "🎣 סורק SentinelScan"],
            ["wn_shieldscan_title", "SentinelScan — Anti-Scammer Phishing & Deceptive Link Scanner", "SentinelScan — Escáner antiphishing y enlaces engañosos", "SentinelScan — Détecteur de liens malveillants et hameçonnage", "SentinelScan — Anti-Phishing- & Link-Scanner", "SentinelScan — فاحص الروابط الخادعة والتصيد الاحتيالي", "SentinelScan — סורק פישינג וקישורים מטעים"],
            ["wn_doctor_btn", "🩺 HealthBeacon Doctor", "🩺 Doctor HealthBeacon", "🩺 Docteur HealthBeacon", "🩺 CareKit-Doktor", "🩺 فاحص HealthBeacon", "🩺 דוקטור HealthBeacon"],
            ["wn_doctor_title", "HealthBeacon Offline Self-Troubleshooter & System Doctor", "Diagnóstico y doctor sin conexión HealthBeacon", "Docteur hors ligne et dépannage HealthBeacon", "HealthBeacon Offline-Systemdoktor & Diagnose", "طبيب النظام HealthBeacon للتشخيص دون اتصال", "דוקטור מערכת HealthBeacon לאבחון לא מקוון"],
            ["wn_copy_cmd", "📋 Copy Safe Command", "📋 Copiar comando seguro", "📋 Copier la commande sûre", "📋 Sicheren Befehl kopieren", "📋 نسخ الأمر الآمن", "📋 העתק פקודה בטוחה"],
            ["wn_download_script", "⬇ Download Ready-to-Run Script", "⬇ Descargar script listo para ejecutar", "⬇ Télécharger le script prêt à l'emploi", "⬇ Fertiges Skript herunterladen", "⬇ تنزيل سكربت جاهز للتشغيل", "⬇ הורד סקריפט מוכן להרצה"],
            ["wn_dry_run", "Dry-Run Preview (zero disk changes)", "Vista previa Dry-Run (sin cambios)", "Mode Dry-Run (aucune modification)", "Dry-Run-Vorschau (keine Änderungen)", "معاينة تجريبية (دون تعديل القرص)", "תצוגת ניסיון Dry-Run (ללא שינויים)"],
            ["wn_keep_config", "Keep user config preferences on uninstall", "Conservar preferencias de usuario al desinstalar", "Conserver les préférences lors de la désinstallation", "Benutzerkonfiguration bei Deinstallation behalten", "الاحتفاظ بإعدادات المستخدم عند الإزالة", "שמור העדפות משתמש בעת ההסרה"],
            ["wn_manuscript_safe", "Manuscript Safety Guarantee: Documents/Multi-Writer Projects is NEVER deleted.", "Garantía de manuscritos: Documents/Multi-Writer Projects NUNCA se elimina.", "Garantie manuscrits : Documents/Multi-Writer Projects n'est JAMAIS supprimé.", "Manuskript-Garantie: Documents/Multi-Writer Projects wird NIEMALS gelöscht.", "ضمان سلامة المخطوطات: لن يُحذف مجلد Documents/Multi-Writer Projects أبداً.", "התחייבות לבטיחות כתבי יד: התיקייה Documents/Multi-Writer Projects לעולם לא תימחק."],
            // UK English UI Terms (Commonwealth Default en-GB / en-IN / en-AU / en-ZA)
            ["uk_colour", "Colour", "Color", "Couleur", "Farbe", "اللون", "צבע"],
            ["uk_centre", "Centre", "Centro", "Centre", "Zentrum", "المركز", "מרכז"],
            ["uk_analyse", "Analyse", "Analizar", "Analyser", "Analysieren", "تحليل", "נתח"],
            ["uk_summarise", "Summarise", "Resumir", "Résumer", "Zusammenfassen", "تلخيص", "סכם"],
            ["uk_optimise", "Optimise", "Optimizar", "Optimiser", "Optimieren", "تحسين", "מטב"],
            ["uk_customise", "Customise", "Personalizar", "Personnaliser", "Anpassen", "تخصيص", "התאם אישית"],
            ["uk_visualise", "Visualise", "Visualizar", "Visualiser", "Visualisieren", "تصور", "הצג חזותית"],
            ["uk_organise", "Organise", "Organizar", "Organiser", "Organisieren", "تنظيم", "ארגן"],
            ["uk_humaniser", "Humaniser", "Humanizador", "Humaniseur", "Humanisierer", "أنسنة النص", "האנשת טקסט"]
        ]);

        // Hydrate WEB_I18N_CATALOG (all 5 regional English variants + backwards-compat en + 5 international locales)
        const WEB_I18N_PHRASES = { en: {}, "en-GB": {}, "en-US": {}, "en-IN": {}, "en-AU": {}, "en-ZA": {}, es: {}, fr: {}, de: {}, ar: {}, he: {} };
        const WEB_I18N_LOCALE_LIST = ["en", "es", "fr", "de", "ar", "he"];
        const WEB_I18N_ALL_LOCALES = Object.freeze(["en-GB", "en-US", "en-IN", "en-AU", "en-ZA", "es", "fr", "de", "ar", "he"]);
        const WEB_I18N_EN_US_OVERRIDES = Object.freeze({
            name: "American English (en-US)",
            hero_subtitle: "Write in Markdown, LaTeX, or Word (.docx), build publication tables and vector figures, query SQLite databases, and run offline AI in one calm, air-gapped studio across 32 unique modules.",
            uk_colour: "Color",
            uk_centre: "Center",
            uk_analyse: "Analyze",
            uk_summarise: "Summarize",
            uk_optimise: "Optimize",
            uk_customise: "Customize",
            uk_visualise: "Visualize",
            uk_organise: "Organize",
            uk_humaniser: "Humanizer"
        });
        const WEB_I18N_LEADING_ICON_RE = /^((?:[\u2600-\u27BF\u2300-\u23FF\u25A0-\u25FF\u2190-\u21FF\u2B00-\u2BFF\u2900-\u297F]|[\uD83C-\uDBFF][\uDC00-\uDFFF]\uFE0F?|[<>/{}\[\]Ω⬡◌⊞◨◧⌘↺⇄↕▦∑•●✓✕⚡\-+]+)\s+)(.+)$/;

        function normalizeEnglishLocale(locale, defaultLoc = "en-GB") {
            if (locale === null || locale === undefined) return defaultLoc;
            const raw = String(locale).trim().toLowerCase().replace(/_/g, "-");
            if (!raw || raw === "en" || raw === "default" || raw === "english" || raw === "en-gb" || raw === "gb" || raw === "uk" || raw === "en-uk" || raw === "british") return "en-GB";
            if (raw === "en-us" || raw === "us" || raw === "usa" || raw === "american") return "en-US";
            if (raw === "en-in" || raw === "in" || raw === "ind" || raw === "india" || raw === "indian") return "en-IN";
            if (raw === "en-au" || raw === "au" || raw === "aus" || raw === "australia" || raw === "australian") return "en-AU";
            if (raw === "en-za" || raw === "za" || raw === "zaf" || raw === "sa" || raw === "south-africa" || raw === "south-african") return "en-ZA";
            return defaultLoc;
        }

        function _normalizeWebUiLocale(locale) {
            if (locale === null || locale === undefined) return "en-GB";
            const raw = String(locale).trim();
            if (!raw) return "en-GB";
            const low = raw.toLowerCase().replace(/_/g, "-");
            if (low === "en") return "en";
            if (low === "en-gb" || low === "gb" || low === "uk" || low === "en-uk") return "en-GB";
            if (low === "en-us" || low === "us" || low === "usa") return "en-US";
            if (low === "en-in" || low === "in" || low === "india") return "en-IN";
            if (low === "en-au" || low === "au" || low === "australia") return "en-AU";
            if (low === "en-za" || low === "za" || low === "south-africa") return "en-ZA";
            if (Object.prototype.hasOwnProperty.call(WEB_I18N_CATALOG, low)) return low;
            return "en-GB";
        }

        function _isEnglishWebLocale(loc) {
            return loc === "en" || loc === "en-GB" || loc === "en-US" || loc === "en-IN" || loc === "en-AU" || loc === "en-ZA";
        }

        function _normalizeI18nPhrase(str) {
            return String(str == null ? "" : str).replace(/\s+/g, " ").trim();
        }

        function _stripLeadingIconPrefix(str) {
            const norm = _normalizeI18nPhrase(str);
            const m = norm.match(WEB_I18N_LEADING_ICON_RE);
            if (m) return { prefix: m[1], core: m[2].trim() };
            return { prefix: "", core: norm };
        }

        (function hydrateWaveKI18nCatalog() {
            const enVariantMeta = {
                "en-GB": "British English (en-GB)",
                "en-US": "American English (en-US)",
                "en-IN": "Indian English (en-IN)",
                "en-AU": "Australian English (en-AU)",
                "en-ZA": "South African English (en-ZA)"
            };
            Object.keys(enVariantMeta).forEach((vLoc) => {
                if (!WEB_I18N_CATALOG[vLoc]) {
                    WEB_I18N_CATALOG[vLoc] = Object.assign({}, WEB_I18N_CATALOG.en || {}, { name: enVariantMeta[vLoc] });
                } else {
                    WEB_I18N_CATALOG[vLoc].name = enVariantMeta[vLoc];
                }
            });

            WEB_I18N_EXPANDED_ENTRIES.forEach((row) => {
                const key = row[0];
                const enRaw = row[1];
                const enNorm = _normalizeI18nPhrase(enRaw);
                const enStripped = _stripLeadingIconPrefix(enRaw).core;
                WEB_I18N_LOCALE_LIST.forEach((loc, idx) => {
                    const val = row[idx + 1];
                    if (WEB_I18N_CATALOG[loc]) {
                        WEB_I18N_CATALOG[loc][key] = val;
                    }
                    const valStripped = _stripLeadingIconPrefix(val).core;
                    WEB_I18N_PHRASES[loc][enNorm] = val;
                    if (enStripped && !WEB_I18N_PHRASES[loc][enStripped]) {
                        WEB_I18N_PHRASES[loc][enStripped] = valStripped;
                    }
                });
                Object.keys(enVariantMeta).forEach((vLoc) => {
                    const val = (vLoc === "en-US" && Object.prototype.hasOwnProperty.call(WEB_I18N_EN_US_OVERRIDES, key))
                        ? WEB_I18N_EN_US_OVERRIDES[key]
                        : enRaw;
                    WEB_I18N_CATALOG[vLoc][key] = val;
                    const valStripped = _stripLeadingIconPrefix(val).core;
                    WEB_I18N_PHRASES[vLoc][enNorm] = val;
                    if (enStripped && !WEB_I18N_PHRASES[vLoc][enStripped]) {
                        WEB_I18N_PHRASES[vLoc][enStripped] = valStripped;
                    }
                });
            });
        })();

        const WEB_I18N_LAYER_B_SELECTORS = [
            "header a",
            "nav a",
            ".nav-links a",
            ".nav-links button",
            ".hero h1",
            ".hero p",
            ".hero-badge",
            ".hero .btn",
            ".hero .smart-btn",
            ".hero .platform-chip",
            ".preview-controls-bar button",
            ".studio-tab-btn",
            ".rail-ws-btn span",
            ".studio-io-btn",
            ".copy-btn",
            ".section-break-btn",
            ".inspector-tab-btn",
            ".pane-header span",
            ".binder-title-row span",
            ".binder-folder-lbl",
            ".btn-card-dl",
            ".btn-run-tests",
            "button",
            "h2",
            "h3",
            "h4",
            "label",
            "th",
            "footer p"
        ].join(", ");

        function _hasComplexChildElements(el) {
            if (!el || !el.children || el.children.length === 0) return false;
            for (let i = 0; i < el.children.length; i++) {
                const ch = el.children[i];
                const tag = String(ch && ch.tagName || "").toUpperCase();
                if (["INPUT", "SELECT", "TEXTAREA", "BUTTON", "DIV", "TABLE", "UL", "OL", "SVG", "A"].includes(tag)) {
                    return true;
                }
            }
            return el.children.length > 2;
        }

        function translateWebPhrase(englishText, locale) {
            const loc = Object.prototype.hasOwnProperty.call(WEB_I18N_PHRASES, locale) ? locale : "en";
            const norm = _normalizeI18nPhrase(englishText);
            if (!norm) return null;
            const table = WEB_I18N_PHRASES[loc];
            if (Object.prototype.hasOwnProperty.call(table, norm)) {
                return table[norm];
            }
            const split = _stripLeadingIconPrefix(norm);
            if (split.core && Object.prototype.hasOwnProperty.call(table, split.core)) {
                return split.prefix ? `${split.prefix}${table[split.core]}` : table[split.core];
            }
            return null;
        }

        // Upgrade applyWebLocale with Full Two-Layer Reversible 10-Locale Translation (5 English variants + 5 international)
        let webSpellingLocale = "en-GB";

        applyWebLocale = function applyWebLocaleTwoLayer(locale, persist = false) {
            const safeLoc = _normalizeWebUiLocale(locale);
            const isEnglish = _isEnglishWebLocale(safeLoc);
            const isUkStyleEnglish = isEnglish && safeLoc !== "en-US";
            const rtl = isWebLocaleRtl(safeLoc);
            const dir = rtl ? "rtl" : "ltr";
            webCurrentLocale = safeLoc;
            if (isEnglish) {
                webSpellingLocale = safeLoc === "en" ? "en-GB" : safeLoc;
                const gramSel = document.getElementById("wk-grammar-dialect-select");
                if (gramSel && gramSel.value !== "auto") gramSel.value = webSpellingLocale;
                const wmSel = document.getElementById("mw-wm-locale-select");
                if (wmSel) wmSel.value = webSpellingLocale;
            }

            if (document.documentElement) {
                if (typeof document.documentElement.setAttribute === "function") {
                    document.documentElement.setAttribute("lang", safeLoc);
                    document.documentElement.setAttribute("dir", dir);
                }
                document.documentElement.dir = dir;
            }
            const sel = document.getElementById("web-locale-select");
            if (sel) sel.value = safeLoc === "en" ? "en-GB" : safeLoc;
            const badge = document.getElementById("web-rtl-badge");
            if (badge) badge.textContent = rtl ? "RTL" : "LTR";

            const dict = WEB_I18N_CATALOG[safeLoc] || WEB_I18N_CATALOG["en-GB"] || WEB_I18N_CATALOG.en;
            let translatedCount = 0;
            let restoredCount = 0;
            const visited = new Set();

            const origNodesMap = (applyWebLocaleTwoLayer._origNodesMap =
                applyWebLocaleTwoLayer._origNodesMap || (typeof WeakMap === "function" ? new WeakMap() : null));

            if (typeof document.querySelectorAll === "function") {
                // Layer A1: [data-i18n] textContent (preserving rich inline DOM nodes via WeakMap when switching back to UK English / en)
                document.querySelectorAll("[data-i18n]").forEach((el) => {
                    visited.add(el);
                    const key = el.getAttribute ? el.getAttribute("data-i18n") : null;
                    if (!key) return;
                    const hasInlineChildren = el.children && el.children.length > 0;
                    if (el.getAttribute && el.setAttribute && el.getAttribute("data-i18n-orig") === null) {
                        el.setAttribute("data-i18n-orig", el.textContent || "");
                        if (hasInlineChildren) {
                            el.setAttribute("data-i18n-has-children", "1");
                            if (
                                origNodesMap &&
                                el.childNodes &&
                                typeof el.replaceChildren === "function"
                            ) {
                                const clones = Array.from(el.childNodes, (n) =>
                                    typeof n.cloneNode === "function" ? n.cloneNode(true) : n
                                );
                                origNodesMap.set(el, clones);
                            }
                        }
                    }
                    if (isUkStyleEnglish) {
                        const savedNodes = origNodesMap ? origNodesMap.get(el) : null;
                        const origTxt = el.getAttribute ? el.getAttribute("data-i18n-orig") : null;
                        const hadChildren =
                            (el.getAttribute && el.getAttribute("data-i18n-has-children") === "1") || hasInlineChildren;
                        if (savedNodes && typeof el.replaceChildren === "function") {
                            el.replaceChildren(
                                ...savedNodes.map((n) => (typeof n.cloneNode === "function" ? n.cloneNode(true) : n))
                            );
                            if (origTxt !== null && el.textContent !== origTxt) {
                                el.textContent = origTxt;
                            }
                        } else if (hadChildren && origTxt !== null) {
                            el.textContent = origTxt;
                        } else if (Object.prototype.hasOwnProperty.call(dict, key)) {
                            el.textContent = dict[key];
                        } else if (origTxt !== null) {
                            el.textContent = origTxt;
                        }
                        restoredCount++;
                    } else if (Object.prototype.hasOwnProperty.call(dict, key)) {
                        const origText = el.getAttribute ? el.getAttribute("data-i18n-orig") : (WEB_I18N_CATALOG.en[key] || "");
                        el.textContent = dict[key];
                        if (_normalizeI18nPhrase(dict[key]) !== _normalizeI18nPhrase(origText)) {
                            translatedCount++;
                        }
                    }
                });

                // Layer A2: [data-i18n-placeholder], [data-i18n-title], [data-i18n-aria]
                [
                    ["data-i18n-placeholder", "placeholder", "data-i18n-placeholder-orig"],
                    ["data-i18n-title", "title", "data-i18n-title-orig"],
                    ["data-i18n-aria", "aria-label", "data-i18n-aria-orig"]
                ].forEach(([attrKey, targetAttr, origAttr]) => {
                    document.querySelectorAll(`[${attrKey}]`).forEach((el) => {
                        const key = el.getAttribute ? el.getAttribute(attrKey) : null;
                        if (!key) return;
                        if (el.getAttribute && el.setAttribute && el.getAttribute(origAttr) === null) {
                            const curVal = el.getAttribute(targetAttr) || el[targetAttr] || "";
                            el.setAttribute(origAttr, curVal);
                        }
                        if (Object.prototype.hasOwnProperty.call(dict, key)) {
                            if (el.setAttribute) el.setAttribute(targetAttr, dict[key]);
                            if (targetAttr === "placeholder" || targetAttr === "title") el[targetAttr] = dict[key];
                            if (isUkStyleEnglish) restoredCount++;
                            else translatedCount++;
                        } else if (isUkStyleEnglish && el.getAttribute && el.getAttribute(origAttr) !== null) {
                            const origVal = el.getAttribute(origAttr);
                            if (el.setAttribute) el.setAttribute(targetAttr, origVal);
                            if (targetAttr === "placeholder" || targetAttr === "title") el[targetAttr] = origVal;
                            restoredCount++;
                        }
                    });
                });

                // Layer B: Walk visible DOM text nodes/elements without [data-i18n] and translate via WEB_I18N_PHRASES
                let layerBNodes = [];
                try {
                    layerBNodes = Array.from(document.querySelectorAll(WEB_I18N_LAYER_B_SELECTORS));
                } catch (_err) {
                    layerBNodes = [];
                }
                layerBNodes.forEach((el) => {
                    if (!el || visited.has(el)) return;
                    if (el.getAttribute && el.getAttribute("data-i18n")) return;
                    if (_hasComplexChildElements(el)) return;
                    visited.add(el);
                    let origText = el.getAttribute ? el.getAttribute("data-i18n-orig") : null;
                    if (origText === null) {
                        const rawTxt = String(el.textContent || "");
                        if (!rawTxt.trim()) return;
                        if (translateWebPhrase(rawTxt, "es") === null && translateWebPhrase(rawTxt, "fr") === null) {
                            return;
                        }
                        origText = rawTxt;
                        if (el.setAttribute) el.setAttribute("data-i18n-orig", origText);
                    }
                    if (isUkStyleEnglish) {
                        el.textContent = origText;
                        restoredCount++;
                    } else {
                        const translated = translateWebPhrase(origText, safeLoc);
                        if (translated && translated !== _normalizeI18nPhrase(origText)) {
                            el.textContent = translated;
                            translatedCount++;
                        }
                    }
                });
            }

            if (persist) {
                safeStorageSet("mw_web_locale", safeLoc);
                if (typeof setAutosaveStatus === "function") {
                    const lbl = dict.locale_status_prefix || "Language";
                    setAutosaveStatus(`● ${lbl}: ${dict.name} (${dir.toUpperCase()})`);
                }
            }
            return { locale: safeLoc, spellingLocale: webSpellingLocale, dir, isRtl: rtl, translatedCount, restoredCount };
        };
