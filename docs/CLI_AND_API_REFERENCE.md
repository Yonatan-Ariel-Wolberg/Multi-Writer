# Multi-Writer CLI & Python API Reference

**Version:** `1.4.0`
**Scope:** Exact command-line interfaces (`multiwriter`, `multi-writer`, `doctor`, installers, uninstallers, build/audit/benchmark scripts) and verified programmatic Python APIs.
**Related Documents:** [README.md](../README.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [MODULES_REFERENCE.md](MODULES_REFERENCE.md) · [SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md](SECURITY_ROOTLESS_AND_TROUBLESHOOTING.md)

---

## 1. Dual-Engine Console CLI (`multiwriter`)

Registered in `pyproject.toml` as `multiwriter = "multiwriter.cli:main"` (also runnable via `python3 -m multiwriter`). Returns exit code `0` on success / certified pass, `1` on compile or audit failure, `2` on invalid CLI arguments.

### 1.1 `multiwriter build`
Compile an Overleaf `.zip`, modular LaTeX project directory, or `.tex` file into native ISO/IEC 29500 `.docx`:
```bash
multiwriter build <input> [-o OUTPUT] [--bib BIB] [--aux AUX] [--title TITLE] [--dpi 300]
```
| Flag | Default | Description |
|---|---|---|
| `input` | *(required)* | Path to Overleaf `.zip`, LaTeX directory, or `.tex` file |
| `-o, --output` | `<stem>.docx` | Destination `.docx` path |
| `--bib` | `None` | Optional extra `.bib` bibliography database |
| `--aux` | `None` | Optional compiled `.aux` file for exact label/section/equation numbering sync |
| `--title` | Auto | Running header title override |
| `--dpi` | `300` | Ghostscript PDF figure rasterization DPI |

### 1.2 `multiwriter dual`
Compile **both** LaTeX PDF and native `.docx` from a single source and write a certified parity JSON report:
```bash
multiwriter dual <input> [-o OUTPUT_DIR] [--stem STEM] [--dpi 300] [--timeout 300] \
  [--pdf-engine {auto,latex,tectonic,docx-exact,builtin}]
```
| Flag | Default | Description |
|---|---|---|
| `input` | *(required)* | Overleaf `.zip`, LaTeX directory, or `.tex` file |
| `-o, --output-dir` | `./multiwriter_dual_output` | Output folder for PDF, DOCX, and parity JSON report |
| `--stem` | Input stem | Output base filename |
| `--dpi` | `300` | Ghostscript figure render DPI |
| `--timeout` | `300` | LaTeX compiler timeout in seconds |
| `--pdf-engine` | `auto` | One of `auto`, `latex`, `tectonic`, `docx-exact`, `builtin` |

### 1.3 `multiwriter audit` & `multiwriter parity`
```bash
# Audit ISO/IEC 29500 OpenXML compliance (0 floating frames, repeating headers, cantSplit, keepNext, OMML, body font)
multiwriter audit output.docx

# Audit structural, numeric, figure/table label, and vocabulary parity between PDF and DOCX
multiwriter parity main.pdf output.docx
```

### 1.4 `multiwriter tex-cache` (Air-Gap Offline TeX Cache Packs)
```bash
# Inspect local TeX/Typst engines and CTAN packages
multiwriter tex-cache inspect [--cache-dir DIR ...] [--json]

# Verify 100% air-gap compilation readiness (--strict exits 1 if incomplete)
multiwriter tex-cache verify [--packages PKG ...] [--cache-dir DIR ...] [--strict] [--json]

# Export local TeX/Tectonic/CTAN cache directories into a SHA-256-manifested .tar.gz bundle
multiwriter tex-cache export --source DIR [DIR ...] --out tex_cache_bundle.tar.gz [--json]

# Verify SHA-256 manifest and safely import a TeX cache bundle into target directory
multiwriter tex-cache import --bundle tex_cache_bundle.tar.gz --target ~/.local/share/multi-writer/tex_cache \
  [--no-verify-sha256] [--json]
```

---

## 2. Desktop Studio Launcher & `HealthBeacon` Doctor CLI

### 2.1 Desktop Launcher (`multi-writer` / `run.py`)
Registered as `multi-writer = "multi_writer.app:main"`:
```bash
multi-writer [project_dir]
python3 run.py [project_dir]
```
Uses `PySide6` (LGPLv3) via `multi_writer.ui.qt_compat`. For headless/CI inspection, set `QT_QPA_PLATFORM=offscreen`.

### 2.2 `HealthBeacon` Offline System Doctor (`multi_writer.core.doctor`)
```bash
python3 -m multi_writer.core.doctor [--guide] [--json] [--project-dir DIR] [--no-ollama]
```
| Flag | Description |
|---|---|
| `--guide` | Inspect optional runtimes (`pdflatex`, `biber`, `python3`, `Rscript`, `ollama`) and print zero-admin user-space install steps for missing runtimes |
| `--json` | Emit structured JSON diagnostics |
| `--project-dir DIR` | Inspect a project workspace strictly read-only (lockfiles, WAL journal, metadata integrity) |
| `--no-ollama` | Skip local `127.0.0.1:11434` Ollama loopback probe |

---

## 3. Rootless Install & Uninstall Wizards CLI

All scripts operate strictly in unprivileged user-space (zero admin elevation).

### 3.1 `install.sh` (macOS & Linux) & `install.ps1` (Windows)
```bash
# macOS / Linux
bash install.sh [--dry-run] [--source] [--prefix DIR] [--no-shortcuts] [--skip-checksum] [--help]
```
```powershell
# Windows PowerShell
.\install.ps1 [-DryRun] [-FromSource] [-Prefix <dir>] [-NoShortcuts] [-SkipChecksum]
```
- **Fail-Closed SHA-256 Verification:** Enabled by default; aborts with exit code `1` if `SHA256SUMS.txt` is unreachable or mismatches unless `--skip-checksum` / `-SkipChecksum` is explicitly supplied.

### 3.2 `uninstall.sh`, `uninstall.ps1`, `installer_gui.py`, `uninstaller_gui.py` & `install_linux_desktop.sh`
```bash
# macOS / Linux clean uninstaller (preserves Documents/Multi-Writer Projects by default)
bash uninstall.sh [--dry-run] [--keep-config] [--prefix DIR] [--purge-user-data] [-y|--yes] [-h|--help]

# Windows PowerShell clean uninstaller
powershell -ExecutionPolicy Bypass -File uninstall.ps1 [-DryRun] [-KeepConfig] [-Prefix <dir>] [-PurgeUserData] [-Yes]

# Graphical / CLI Setup Wizard (LGPLv3 PySide6 or tkinter)
python3 installer_gui.py [--cli] [--no-venv] [--target-dir DIR] [--uninstall] [--dry-run] [--keep-config] [--purge-user-data] [--yes] [--help]

# 4-Step Graceful Uninstall Wizard (GUI or structured JSON CLI)
python3 uninstaller_gui.py [--target-dir DIR] [--dry-run] [--keep-config | --purge-config] [--cli] [-y|--yes] [--json]

# Linux desktop launcher helper
bash install_linux_desktop.sh [--uninstall]
```

---

## 4. Build, Audit, Bundling & Verification Scripts (`scripts/`)

| Script | Exact CLI Usage & Purpose |
|---|---|
| `scripts/audit_zero_gpl_sbom.py` | `python3 scripts/audit_zero_gpl_sbom.py [--check] [--out sbom.cdx.json] [--repo-root DIR] [--quiet]` — Verifies 0 GPL/AGPL/`PyQt6` dependencies and writes a CycloneDX 1.5 SBOM (**27** components). |
| `scripts/build_web_studio.py` | `python3 scripts/build_web_studio.py [--check]` — Deterministically builds byte-identical `docs/index.html` and `index.html` from `web_studio/src/`, enforcing 0 external CDN URLs and 0 `eval`/`new Function`. |
| `scripts/bundle_offline_ollama.py` | `python3 scripts/bundle_offline_ollama.py --out-dir ollama_bundle --model smollm2:1.7b [--cpu-only-eco \| --no-cpu-only-eco] [--ollama-version TAG] [--platform {windows,macos,linux}] [--expected-sha256 HEX] [--dry-run]` — Builds portable air-gapped Ollama bundles with fail-closed SHA-256 verification. |
| `scripts/bundle_tex_engines.py` | `python3 scripts/bundle_tex_engines.py [--engines tectonic,typst] [--target-dir DIR] [--platform {linux,macos,windows}] [--download \| --from-local DIR] [--checksums-file FILE] [--dry-run] [--print-plan]` — Stages pinned Tectonic/Typst binaries with fail-closed SHA-256 verification. |
| `scripts/benchmark_denet.py` | `python3 scripts/benchmark_denet.py [--quick] [--markdown-summary] [--out-json FILE] [--thesis-dir DIR] [--denet-bin PATH]` — Runs performance/memory telemetry using `denet` or stdlib `resource`+`tracemalloc`. |
| `scripts/verify_lockfile.py` | `python3 scripts/verify_lockfile.py [--lockfile requirements.lock] [--requirements requirements.txt] [--python-versions 3.9,3.10,3.11,3.12]` — Validates pinned dependency lockfile consistency. |
| `scripts/verify_macos.sh` | `bash scripts/verify_macos.sh [--dry-run] [--simulate-os darwin] [--report FILE]` — 6-check macOS self-certification (Python/stdlib crypto, install/uninstall dry-run, `KeystoneLock`, `AnchorWAL` WAL crash recovery, `uninstaller_gui.py --json`). |
| `scripts/verify_windows.ps1` | `powershell -ExecutionPolicy Bypass -File scripts/verify_windows.ps1 [-ReportPath FILE] [-Python PATH]` — 6-check Windows 10/11 self-certification producing JSON report. |
| `scripts/run_local_ci.sh` | `bash scripts/run_local_ci.sh` (plus `run_ci_act.sh` and `run_ci_apptainer.sh`) — Runs the offline CI test, SBOM, and parity suite locally. |

---

## 5. Programmatic Python API Cookbook

### 5.1 Bidirectional Multiline `<m:eqArr>` OMML Equations (`TeXAtelier` / `CodexPage`)
```python
from multiwriter.docx_engine.omml_converter import (
    build_display_equation_omml_plan,
    latex_inline_to_omml,
    latex_to_omml_xml,
    omml_eqarr_rows_to_latex,
    omml_to_latex,
)

# Inline math -> native <m:oMath>
inline_elem = latex_inline_to_omml(r"\alpha_i + \frac{\beta^2}{2}")

# Multiline align -> native <m:oMathPara><m:oMath><m:eqArr> with <m:aln/> anchors
multiline_tex = r"""\begin{align}
f(x) &= x^2 + 2x + 1 \tag{1a} \\
     &= (x + 1)^2 \tag{1b}
\end{align}"""
plan = build_display_equation_omml_plan(multiline_tex)
omml_xml = latex_to_omml_xml(multiline_tex, display=True)

# Lossless reverse round-trip: OMML -> LaTeX
recovered_latex = omml_to_latex(omml_xml)
```

### 5.2 `PaperScope` Pure-Python PDF Toolkit
```python
from multi_writer.references.pdf_toolkit import (
    add_pdf_annotations,
    annotations_to_citevault_highlights,
    edit_pdf_metadata,
    extract_pdf_annotations,
    merge_pdfs,
    reorder_delete_rotate_pages,
    scrub_pdf_metadata,
    split_pdf,
    stamp_pdf,
)

merged = merge_pdfs([pdf_a_bytes, pdf_b_bytes], title="Combined Manuscript")
subset = split_pdf(merged, "1-3,5")
rotated = reorder_delete_rotate_pages(subset, page_order=[1, 2, 3], rotations={2: 90})

annotated = add_pdf_annotations(
    rotated,
    [{"page": 1, "subtype": "Text", "rect": [72, 700, 96, 724], "contents": "Check Table 2 CI", "author": "Reviewer"}],
)
notes = extract_pdf_annotations(annotated)
citevault_highlights = annotations_to_citevault_highlights(notes)

stamped = stamp_pdf(annotated, watermark="DRAFT", header="Confidential Review", page_numbers=True)
clean_blind = scrub_pdf_metadata(edit_pdf_metadata(stamped, {"Title": "Blinded Submission"}))
```

### 5.3 `ChromaPlot` Multi-Scale Physical Presets (Business Card → ISO A0 Poster)
```python
from multi_writer.data_studio.vector_scale_presets import (
    audit_svg_optical_legibility,
    check_effective_raster_dpi,
    get_medium_preset,
    scale_svg_for_medium,
)
from multi_writer.data_studio.publication_plotter import PublicationPlotConfig

preset = get_medium_preset("iso_a0_poster")  # 841 x 1,189 mm, 3 mm bleed, >=24 pt body / >=72 pt title
cfg = PublicationPlotConfig(medium_preset="business_card", include_bleed=True)

scaled_svg = scale_svg_for_medium(raw_svg_str, "iso_a0_poster", include_bleed=True)
optical_report = audit_svg_optical_legibility(scaled_svg, "iso_a0_poster")
assert optical_report.passed, optical_report.violations

dpi_report = check_effective_raster_dpi("figure_panel.png", placed_width_mm=85.0, placed_height_mm=55.0, medium_id="business_card")
print(dpi_report.status, dpi_report.min_effective_dpi)
```

### 5.4 `Schematica` 9-Layout Native SVG SmartArt
```python
from multi_writer.export.flowsketch_smartart import (
    list_smartart_layouts,
    parse_smartart_outline,
    render_smartart_svg,
)

items = parse_smartart_outline("- Ingest: Raw data QC\n- Model: Cross-validation\n- Audit: Parity check")
svg = render_smartart_svg(layout="chevron_process", items=items, palette="okabe_ito", title="Analysis Pipeline")
```

### 5.5 `ScribeMind` — 65-Skill Auto-Router, 16 GB Turbo-Eco & Project-Jailed Edits
```python
from multi_writer.ai.offline_ai import (
    LocalAIConfig,
    OfflineAIEngine,
    compute_turbo_eco_profile,
    get_turbo_eco_ollama_env,
)
from multi_writer.ai.skills import (
    ManuscriptEditAction,
    ManuscriptInteraction,
    route_relevant_skills,
    run_auto_routed_skills,
)

# 1. Inspect 16 GB RAM Turbo-Eco settings (q8_0 KV cache, 3m keep-alive, Flash Attention)
profile = compute_turbo_eco_profile("chapter", available_ram_gb=16.0)
env = get_turbo_eco_ollama_env(available_ram_gb=16.0, task_scope="chapter")

# 2. Auto-route top skills across all 65 built-in skills + <project>/ai_skills/*.md
ranked = route_relevant_skills("Audit my RFC normative requirements and SLA units", doc_text=draft, top_k=3)
routed_result = run_auto_routed_skills({"active_text": draft}, prompt="Check statistical rigour", project_root=proj_dir)

# 3. Project-jailed non-destructive CriticMarkup tracked edit (strictly inside proj_dir)
interactor = ManuscriptInteraction(project_root=proj_dir)
res = interactor.rewrite_paragraph(
    rel_path="chapters/ch1.md",
    paragraph_index=0,
    new_text="Tighter academic prose grounded strictly in verified results.",
    mode="tracked",  # emits CriticMarkup; or mode="direct" with atomic snapshot undo
)

# 4. Auto-select backend: mistral.rs (127.0.0.1:1234) -> Ollama (127.0.0.1:11434) -> Zero-LLM fallback
engine = OfflineAIEngine(LocalAIConfig())
selected = engine.select_auto_backend()
```

### 5.6 `BlueprintShelf` 50 Templates & Mail Merge
```python
from multi_writer.core.template_library import TemplateLibrary
from multi_writer.export.docx_export import render_mail_merge

lib = TemplateLibrary()
assert len(lib.get_all_templates()) == 50
tpl = lib.get_template("journal_oxford_bioinformatics")
merged_text = render_mail_merge("Dear {{recipient}}, submission {{id}} is ready.", {"recipient": "Dr. Nkosi", "id": "MS-2027"})
```

### 5.7 `KeystoneLock`, `AnchorWAL`, `SentinelScan`, `HealthBeacon` & `MirrorLink`
```python
from multi_writer.core.vault_privacy import (
    PrivacyPreflightScanner,
    ProjectPasswordGate,
    ProjectVault,
    hkdf_sha256,
)
from multi_writer.core.recovery import WalProjectTransaction, atomic_write, recover_project_wal
from multi_writer.core.security import StrictAirGapPolicy, scan_phishing_and_scam_links
from multi_writer.core.doctor import enforce_rootless_unprivileged
from multi_writer.core.collab_merge import three_way_merge_markdown

# Enforce unprivileged user-space execution
rootless_status = enforce_rootless_unprivileged(raise_on_privileged=True)

# KeystoneLock: 600,000 PBKDF2 + AES-256-GCM .mwvault encryption & RFC 5869 HKDF
vault = ProjectVault()
blob = vault.encrypt_bytes(b"Confidential manuscript payload", passphrase="correct-horse-battery-staple-99")
plain = vault.decrypt_bytes(blob, passphrase="correct-horse-battery-staple-99")

# AnchorWAL: atomic multi-file WAL transaction with automatic rollback on exception
with WalProjectTransaction(project_dir) as tx:
    tx.write_text("chapters/ch1.md", "# Chapter 1\nVerified content.\n")

# SentinelScan: pre-export privacy & phishing scan
privacy_hits = PrivacyPreflightScanner().scan_text(draft_text)
link_warnings = scan_phishing_and_scam_links(draft_text)

# MirrorLink: 3-way Markdown merge
merge_res = three_way_merge_markdown(base_md, ours_md, theirs_md)
```
