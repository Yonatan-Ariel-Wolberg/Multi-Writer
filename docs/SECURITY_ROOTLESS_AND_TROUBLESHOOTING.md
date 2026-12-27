# Multi-Writer Security, Rootless Architecture & Troubleshooting Guide

**Version:** `1.4.0`
**Scope:** Strictly rootless user-space operations, guided Install/Uninstall Wizards, `KeystoneLock`, `AnchorWAL`, `SentinelScan`, `ScribeMind` air-gap & 16 GB RAM Turbo-Eco isolation, Zero-GPL supply-chain verification, and complete `HealthBeacon` (`MW-E001`–`MW-E020`) troubleshooting playbooks.
**Related Documents:** [CRYPTO_SECURITY_SPEC.md](CRYPTO_SECURITY_SPEC.md) · [SECURITY.md](../SECURITY.md) · [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) · [CLI_AND_API_REFERENCE.md](CLI_AND_API_REFERENCE.md)

---

## 1. Strictly Rootless Architecture (Zero Elevated Privileges)

Multi-Writer is engineered so **no installer, runtime, compiler wrapper, AI daemon, or uninstaller ever requires root or Windows Administrator elevation**:

- **Active Runtime Enforcement (`HealthBeacon` — `multi_writer/core/doctor.py`):**
  - `enforce_rootless_unprivileged()` verifies that Multi-Writer is running strictly as an unprivileged user account.
  - On **Linux / macOS**, it rejects effective UID `0` (`os.geteuid() == 0`) as well as elevation environment markers (`SUDO_UID`, `SUDO_USER`, `DOAS_USER`).
  - On **Windows**, it rejects elevated Administrator tokens (`ctypes.windll.shell32.IsUserAnAdmin()`).
- **Per-User Rootless Directory Map:**

| Platform | Application Install Dir | User Launcher / Shortcuts | App Config & Caches | User Manuscripts (Preserved on Uninstall) |
|---|---|---|---|---|
| **Linux** | `~/.local/share/multi-writer` *(or custom `--prefix`)* | `~/.local/bin/multi-writer`, `~/.local/share/applications/multi-writer.desktop` | `~/.config/MultiWriterStudio`, `~/.cache/Multi-Writer` | `~/Documents/Multi-Writer Projects` |
| **macOS** | `~/Applications/Multi-Writer.app` *(or `~/.local/share/multi-writer`)* | `~/.local/bin/multi-writer`, `~/Applications/` | `~/Library/Preferences/com.MultiWriterStudio.*`, `~/Library/Caches/Multi-Writer` | `~/Documents/Multi-Writer Projects` |
| **Windows** | `%LOCALAPPDATA%\Multi-Writer` *(Inno Setup `PrivilegesRequired=lowest`, `HKCU` only)* | `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Multi-Writer`, Desktop | `%LOCALAPPDATA%\Multi-Writer`, `HKCU\Software\MultiWriterStudio` | `%USERPROFILE%\Documents\Multi-Writer Projects` |

- **Zero-Admin Optional Runtimes (`python3 -m multi_writer.core.doctor --guide`):** `HealthBeacon` provides copy-pasteable user-space installation recipes (under `~/.local` or `%LOCALAPPDATA%`) for optional tools (`pdflatex`, `biber`, `python3`, `Rscript`, `mistral.rs`, `ollama`) without touching system package managers or global system directories.

---

## 2. Rootless Install & Uninstall Wizards

### 2.1 Fail-Closed Installers (`install.sh`, `install.ps1`, `installer_gui.py`)
- **Fail-Closed `SHA256SUMS.txt` Gate:** Both `install.sh` and `install.ps1` fetch `SHA256SUMS.txt` from the matching release, verify the downloaded archive's SHA-256 digest before extraction, and **abort with exit code `1`** if the manifest is missing, unreachable, or mismatched. Bypassing verification requires an explicit opt-out (`--skip-checksum` / `-SkipChecksum`).
- **Path-Injection Defenses:** Both scripts validate custom `--prefix` / `-Prefix` arguments against NUL/CR/LF control characters and refuse protected root/home directories (`/`, `$HOME`, `%USERPROFILE%`, drive roots).
- **Isolated `.venv` Support:** Source installs (`--source` / `-FromSource`) and `installer_gui.py` create a self-contained PEP 668–compliant virtual environment inside the target directory without modifying the host system Python.
- **Dry-Run Auditing:** Run `bash install.sh --dry-run` or `.\install.ps1 -DryRun` to inspect every planned path before writing a single byte.

### 2.2 Manuscript-Safe Uninstallers (`uninstall.sh`, `uninstall.ps1`, `uninstaller_gui.py`)
- Removes binaries, desktop/Start Menu shortcuts, `HKCU` entries, local caches, and bundled `ollama_bundle`/`ollama_models` directories cleanly.
- **Manuscript Safety Guarantee:** `Documents/Multi-Writer Projects` is **never deleted** unless the user explicitly passes `--purge-user-data` (`uninstall.sh` / `installer_gui.py --uninstall`) or `-PurgeUserData` (`uninstall.ps1`).
- Use `python3 uninstaller_gui.py --cli --dry-run --json` for machine-readable pre-removal auditing, or `--keep-config` / `-KeepConfig` to preserve user preferences across reinstalls.

---

## 3. Defense-in-Depth Security Controls

### 3.1 `KeystoneLock` — At-Rest Encryption & Password Lock
*(Full binary header layout, KDF parameters, NIST/RFC test vectors, and threat model are specified in [CRYPTO_SECURITY_SPEC.md](CRYPTO_SECURITY_SPEC.md).)*

- **`ProjectVault` (`.mwvault`, format `MWVAULT1`):**
  - 42-byte big-endian authenticated header (`magic || version || cipher_id || iterations || salt_16b || nonce_12b`).
  - **PBKDF2-HMAC-SHA256** with **600,000** iterations (enforced bounds `10,000..5,000,000`) and fresh OS CSPRNG 128-bit salt + 96-bit nonce per encryption (`secrets.token_bytes`).
  - **Cipher Suite 1 (Primary):** OpenSSL-backed **AES-256-GCM** AEAD binding the full 42-byte header as AAD.
  - **Cipher Suite 2 (Zero-Dependency Stdlib Fallback):** Pure-Python SHA-256-CTR + **Encrypt-then-MAC** (`HMAC-SHA256`, constant-time `hmac.compare_digest` verify-before-decrypt) with independent encryption and MAC subkeys derived via **RFC 5869 HKDF-SHA256** (`MWVAULT1-ENC-KEY`, `MWVAULT1-MAC-KEY`).
- **`ProjectPasswordGate` (`.mw_access.gate.json` + `.mw_access.vault`):**
  - Stores only salted 600,000-iteration PBKDF2 + HKDF-SHA256 verifiers (`MW-ACCESS-GATE-VERIFIER-v1`), never raw passphrases.
  - Enforces **3** free attempts (`FREE_ATTEMPTS_BEFORE_BACKOFF = 3`) followed by exponential lockout backoff up to **300 seconds** (`MAX_BACKOFF_SECONDS = 300`).
- **Web Studio `KeystoneLock`:** Uses native Web Crypto (`crypto.subtle.deriveBits` PBKDF2-HMAC-SHA256, 600,000 iterations + `crypto.getRandomValues`) with constant-time pure-JS fallback for `file://` contexts.

### 3.2 `AnchorWAL` — WAL Crash Recovery & Atomic Persistence
- **Single-File Atomicity (`atomic_write` / `atomic_write_bytes`):** Writes payload to a sibling temporary file (`0o600` for sensitive artifacts), flushes + `os.fsync()`, swaps via atomic `os.replace()`, and `fsync`s the parent directory.
- **Multi-File WAL Transactions (`WalProjectTransaction`):** Records pre-images and operation manifests in `.mw_journal.wal.json` before modifying project files. Any crash or unhandled exception mid-write triggers automatic bit-exact rollback via `recover_project_wal` on next open.
- **Orphan Sweeper & Verified Backups:** `sweep_orphaned_temp_files` cleans incomplete temporary files; `create_project_backup` / `verify_project_backup` / `restore_project_backup` provide SHA-256-verified archive recovery.

### 3.3 `SentinelScan` — Privacy, Air-Gap, Input & Sandbox Guards
- **Privacy & Secret Pre-Flight (`PrivacyPreflightScanner`):** Scans manuscripts, tables, and project folders before export to detect clinical/subject identifiers (`PAT`/`SUBJ`/`MRN`/`SAMPLE`/`CASE` patterns), South African 13-digit IDs, Luhn-valid credit cards, emails, phone numbers, PEM private key headers/bodies, **8** API/token secret regex families, **2,048-word** BIP-39 cryptocurrency seed phrases, and personal filesystem paths (`/home/<user>`, `/Users/<user>`, `/spaces/<user>`, `C:\Users\<user>`).
- **Phishing & Deceptive Link Guard (`scan_phishing_and_scam_links`):** Flags Unicode homograph/punycode spoofs, mismatched anchor display URLs, dangerous schemes (`javascript:`, `data:`, `vbscript:`), and raw IP credential links.
- **Strict Air-Gap Enforcement (`StrictAirGapPolicy`):** Enabled by default; blocks outbound non-loopback network requests (`AirGapBlockedError`). Optional DOI/PMID/arXiv lookup (`allow_network=False`) and Quarto chunk execution (`allow_execute=False`) remain opt-in and off by default.
- **Parser & Execution Hardening:**
  - **Zero `eval`/`exec`:** `CellMatrix` (`safe_eval_arithmetic`) and `NodeStream` (`safe_eval_row_expression`) evaluate expressions through depth-bounded Python `ast.parse(mode="eval")` whitelists.
  - **XXE & Archive Defenses:** Uses `defusedxml` across XML/OOXML/YW7/SVG parsers; blocks Zip-Slip (`..`, absolute paths, symlinks, NUL bytes) and Zip-Bomb expansion ceilings (`100 MiB` per entry / `500 MiB` total).
  - **Hardened Compilers:** LaTeX runs with `-norc -no-shell-escape --`; `PaperScope` PDF Toolkit rejects encrypted PDFs fail-closed (`PdfEncryptionError`) and enforces a `100 MiB` input cap (`PdfSizeLimitError`); `StrataSQL` opens SQLite databases read-only (`?mode=ro`); `PluginManager` verifies SHA-256 plugin bundle digests before loading (`MW-E020`).

### 3.4 `ScribeMind` Air-Gap, 16 GB RAM Turbo-Eco & Project-Jail Safety
- **Loopback-Only Transport:** Binds strictly to `127.0.0.1:1234` (`mistral.rs`) and `127.0.0.1:11434` (`Ollama`) with HTTP redirect rejection (`_NoRedirectHandler`), loopback discard proxies (`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY=http://127.0.0.1:9`), `DO_NOT_TRACK=1`, and `OLLAMA_NOHISTORY=1` (**0 B** outbound telemetry).
- **16 GB RAM & Thermal Guardrails:** Turbo-Eco enforces `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_KEEP_ALIVE=3m`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `temperature=0.2`, and `>= 4.0 GB` host RAM headroom (hard-blocking 32 GB workstation tiers below 24 GB physical RAM).
- **Project-Root Jailing:** `ManuscriptInteraction` resolves every target file through `PathSecurity.safe_join(project_root, rel_path)` and defaults to reversible CriticMarkup tracked changes or snapshot-backed atomic undo.

---

## 4. Supply-Chain, Commercial Licensing & Self-Certification

Run these local verification commands at any time:
```bash
# 1. Zero-GPL / Zero-PyQt6 commercial audit + CycloneDX 1.5 SBOM (27 components, 0 violations)
python3 scripts/audit_zero_gpl_sbom.py --check

# 2. Deterministic Web Studio integrity (0 external CDN URLs, 0 eval/Function, byte-identical mirrors)
python3 scripts/build_web_studio.py --check

# 3. Full unit & integration test suite (1,110 / 1,110 PASS)
QT_QPA_PLATFORM=offscreen PYTHONPATH=. python3 -m unittest discover -s tests -p "test_*.py"

# 4. Cross-OS self-certification (KeystoneLock + AnchorWAL WAL + dry-run install/uninstall)
bash scripts/verify_macos.sh --dry-run
# Windows: powershell -ExecutionPolicy Bypass -File scripts/verify_windows.ps1
```
For GitHub Release `SHA256SUMS.txt`, SLSA Build Provenance (`gh attestation verify`), SPDX 2.3 SBOM, and ClamAV verification steps, see [SECURITY.md](../SECURITY.md).

---

## 5. `HealthBeacon` Structured Error Catalog (`MW-E001` – `MW-E020`)

Defined in `multi_writer/core/doctor.py` (`ERROR_CATALOG`). Inspect any live project with `python3 -m multi_writer.core.doctor --project-dir /path/to/project --guide`.

| Code | Title | Root Cause & Recommended Remediation |
|---|---|---|
| **`MW-E001`** | Project Directory Not Found or Inaccessible | Verify the folder exists, is mounted, and your unprivileged user has read/write permissions. |
| **`MW-E002`** | Stale or Active Project Lockfile Conflict | Another Multi-Writer instance holds `.multiwriter.lock`, or a prior process terminated abruptly. Close active windows; if no instance is running, inspect `.multiwriter.lock` and let `HealthBeacon` reclaim stale locks safely. |
| **`MW-E003`** | Unfinished Multi-File WAL Transaction Detected | `.mw_journal.wal.json` was left from an interrupted save. Re-open the project or run `recover_project_wal(project_dir)` to roll back cleanly to pre-transaction bytes. |
| **`MW-E004`** | Orphaned Temporary Files Detected | Stray `.tmp` artifacts remained after power loss. Run `sweep_orphaned_temp_files(project_dir)` to clean them without affecting saved manuscripts. |
| **`MW-E005`** | Corrupt Project JSON Metadata | `project.json` failed JSON validation. Restore from the most recent verified backup (`restore_project_backup`) or WAL pre-image. |
| **`MW-E006`** | Project Password Gate Locked or Rate-Limited | Too many failed `KeystoneLock` unlock attempts (>3 trigger exponential backoff up to 300 s). Wait for cooldown and re-enter the passphrase. |
| **`MW-E007`** | Encrypted Vault Authentication or Tamper Failure | Wrong passphrase or modified ciphertext/header bytes in `.mwvault`. Verify passphrase and archive SHA-256 digest; `KeystoneLock` fails closed without exposing partial data. |
| **`MW-E008`** | Unsafe Archive Blocked (Zip-Slip, Zip-Bomb, or XXE) | Input `.zip`/`.docx`/`.odt`/`.scriv` contained traversal paths (`..`), symlinks, DTD/XXE declarations, or exceeded 100 MiB/entry (500 MiB total). Re-export from a trusted source. |
| **`MW-E009`** | Unsupported, Encrypted, or Corrupted Input Format | File extension is outside the 26 supported formats, or an input PDF/OLE2 `.doc` is password-encrypted. Decrypt externally or convert to an unencrypted supported format first. |
| **`MW-E010`** | Local LaTeX Compiler Not Found | Neither `pdflatex`/`xelatex`/`lualatex`/`latexmk` nor `tectonic` is on `PATH`. Run `python3 -m multi_writer.core.doctor --guide`, stage rootless Tectonic/Typst via `scripts/bundle_tex_engines.py`, or pass `--pdf-engine builtin` / `docx-exact`. |
| **`MW-E011`** | LibreOffice (`soffice`) Not Found | Required only for `--pdf-engine docx-exact` 1:1 DOCX→PDF conversion. Use `--pdf-engine auto`, `latex`, `tectonic`, or `builtin`, or install a user-space LibreOffice build. |
| **`MW-E012`** | Ghostscript (`gs`) or `pdftoppm` Not Found | Needed for PDF-to-PNG figure rasterization and PDF/A-2b preflight (`pdfa_preflight.py`). Install user-space Ghostscript/Poppler or use native SVG vector assets directly. |
| **`MW-E013`** | Qt / PySide6 GUI Runtime Unavailable | `PySide6` is not installed in the active `.venv`. Run `pip install -e ".[gui]"` (CLI `multiwriter` and headless APIs work without Qt). |
| **`MW-E014`** | Local Ollama Loopback Daemon Unreachable | Neither `mistral.rs` (`127.0.0.1:1234`) nor `Ollama` (`127.0.0.1:11434`) responded. Start your local loopback daemon or let `ScribeMind` use the built-in Zero-LLM deterministic engine automatically. |
| **`MW-E015`** | Low Disk Space or Read-Only Workspace Permissions | Free disk space on the workspace volume or move the project into a writable user directory (e.g., `~/Documents/Multi-Writer Projects`). |
| **`MW-E016`** | Low Available System Memory (RAM) | Selected AI model exceeds safe host RAM headroom (`>= 4.0 GB` free required). Switch to `eco` (`smollm2:1.7b`), `smollm2:360m`, or Zero-LLM mode, and ensure Turbo-Eco `q8_0` + `keep_alive=3m` are active. |
| **`MW-E017`** | SQLite Engine or Integrity Check Failure | Database file failed `PRAGMA integrity_check` or is locked. Verify file integrity on a read-only copy before querying in `StrataSQL`. |
| **`MW-E018`** | Privacy, PHI, or Secret Pre-Flight Blocker | `SentinelScan` (`PrivacyPreflightScanner`) flagged personal paths, clinical/ID tokens, keys, or secrets in draft/export content. Redact flagged spans before exporting. |
| **`MW-E019`** | Deceptive Phishing or Dangerous Link Detected | `scan_phishing_and_scam_links` caught a homograph domain, mismatched link text, or `javascript:`/`data:` URI. Inspect and remove or sanitize the link. |
| **`MW-E020`** | Untrusted or SHA-256 Tampered Local Plugin Blocked | A local plugin failed `PluginManager` SHA-256 digest verification. Re-verify the plugin manifest or remove the unverified plugin directory. |

---

## 6. Common Operational Playbooks

### Headless / CI / Remote SSH Testing (`QT_QPA_PLATFORM=offscreen`)
Always export `QT_QPA_PLATFORM=offscreen` when running tests or scripts on Linux servers without an X11/Wayland display. `qt_compat.py` automatically disables `QtWebEngine` under offscreen mode to prevent Chromium GPU crashes.

### Air-Gapped LaTeX Compilation (Zero Internet Access)
1. On a connected staging machine, export your local CTAN/Tectonic cache:
   `multiwriter tex-cache export --source ~/.cache/Tectonic --out tex_cache.tar.gz`
2. Transfer `tex_cache.tar.gz` to the air-gapped machine and import with SHA-256 verification:
   `multiwriter tex-cache import --bundle tex_cache.tar.gz --target ~/.local/share/multi-writer/tex_cache`
3. Confirm readiness: `multiwriter tex-cache verify --strict --cache-dir ~/.local/share/multi-writer/tex_cache`.

### Fixing Optical Legibility Failures on Business Cards or ISO A0 Posters
If `audit_svg_optical_legibility` flags text `< 6.5 pt` (Business Card) or `< 24 pt` (ISO A0 Poster) or hairline strokes, instantiate `PublicationPlotConfig(medium_preset="iso_a0_poster", include_bleed=True)` so `ChromaPlot` automatically raises Matplotlib font sizes, linewidths, and Type-42 font settings to meet physical viewing-distance floors before rendering SVG/PDF/600-DPI PNG.
