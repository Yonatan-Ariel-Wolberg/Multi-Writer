# Multi-Writer v1.4.0 — Security, CI/CD Supply Chain & Commercial Licensing Guide

> **Navigation:** [Documentation Index](../DOCUMENTATION_INDEX.md) · [User Guide](USER_GUIDE.md) · [Offline AI & Skills](OFFLINE_AI_AND_SKILLS.md) · [Architecture & API](ARCHITECTURE_AND_API.md)

Multi-Writer v1.4.0 is engineered to meet **commercial open-source redistribution standards** and **verifiable software supply-chain security** out of the box. This guide documents the license matrix, LGPLv3 dynamic-linking obligations, supply-chain hardening controls, GitHub Actions CI & release pipelines, local test execution, and `denet` computational profiling.

---

## 1. Commercial Open-Source License Matrix

No strong-copyleft (`GPLv3` / `AGPLv3`) packages are shipped in official Multi-Writer desktop installers, portable archives, or All-in-One Offline-AI bundles. Full legal texts and attributions live in [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) and [LICENSE](../../LICENSE).

| Component / Layer | Scope | License | Distribution & Commercial Compliance Posture |
|---|---|---|---|
| **Multi-Writer Core & Studio** | `multiwriter/`, `multi_writer/`, `nextgen/`, Web PWA (`docs/`) | **MIT** | Fully permissive commercial & academic use, modification, and redistribution |
| **Desktop GUI Runtime (`PySide6` / Qt 6)** | `PySide6`, `PySide6-Addons`, `shiboken6`, Qt 6 shared libraries | **LGPLv3** | **Dynamically linked** via PyInstaller `--onedir` (`_internal/PySide6/` or `Contents/Frameworks/`), keeping `.dll`/`.dylib`/`.so*` replaceable per LGPLv3 Sections 4(d)(1) & 4(e); `PyQt6` explicitly excluded (`--exclude-module PyQt6`) |
| **Pre-Bundled Offline AI Weights** | `smollm2:1.7b` (default), `smollm2:360m` (Hugging Face USA/France), `granite3.1-dense:2b` (IBM USA) | **Apache-2.0** | Pure Apache-2.0 US/EU provenance with zero commercial field-of-use restrictions |
| **Portable Local LLM Runtime** | Bundled CPU-only Eco **Ollama** (`ollama_bundle/`) | **MIT** | Permissive redistribution alongside `BUNDLE_MANIFEST.json` |
| **Core Python Document Stack** | `python-docx`, `pybtex`, `plotly`, `duckdb` (opt.), Tectonic (opt.) | **MIT** | Permissive |
| **Cryptography** | `cryptography` (AES-256-GCM / PBKDF2-HMAC-SHA256) | **Apache-2.0 OR BSD-3-Clause** | Dual permissive |
| **XML, PDF, Numerics & Packaging** | `pypdf`, `lxml`, `markdown`, `numpy`, `scipy` (**BSD-3-Clause**); `defusedxml` (**PSF-2.0**); `Pillow` (**MIT-CMU**); Inno Setup (**Modified BSD**) | **BSD / PSF-2.0 / MIT-CMU** | Permissive |
| **Optional Legacy Dev Fallback** | `pip install -e ".[pyqt6]"` (`PyQt6` / `PyQt6-WebEngine`) | **GPLv3** | **Never shipped in official releases**; excluded from `requirements.txt`, CI, and build scripts |

### Commercial Distributor Obligations (`THIRD_PARTY_NOTICES.md`)
When redistributing Multi-Writer desktop bundles commercially or internally:
1. **Preserve `--onedir` Dynamic Linking:** Keep `PySide6` and Qt 6 shared libraries dynamically linked and replaceable inside the distribution folder (do not repackage into `--onefile` without providing an LGPLv3 relinking mechanism).
2. **Ship Legal Notices:** Retain `LICENSE`, `THIRD_PARTY_NOTICES.md`, `SECURITY.md`, and the verbatim `licenses/` texts (`LGPL-3.0.txt`, `GPL-3.0.txt`, `APACHE-2.0.txt`) alongside the packaged application (automated by `build_windows.bat`, `build_macos.sh`, `build_unix.sh`, `installer/setup.iss`, `installer_gui.py`, and `.github/workflows/build-release.yml`).
3. **Verify Binding Cleanliness:** Run the runtime audit check before shipping any custom build:
   ```bash
   python3 -c "from multi_writer.ui.qt_compat import get_qt_binding_info; info = get_qt_binding_info(); print(info); assert info['commercial_safe']"
   ```
   Official desktop builds report `binding: "PySide6"`, `license: "LGPLv3"`, and `commercial_safe: True`.

---

## 2. Software Supply-Chain Security & Verification Controls

Every tagged release (`v*`) passes through defense-in-depth supply-chain gates documented in [SECURITY.md](../../SECURITY.md):

```mermaid
flowchart LR
    DEV["Signed Commit and PR (CODEOWNERS + Branch Ruleset)"] --> CI["ci.yml 4 Gates (Tests + PySide6 + Perf + Bandit/pip-audit)"]
    CI --> TAG["Signed Tag v* (Tag Protection Ruleset)"]
    TAG --> BUILD["build-release.yml (Win / macOS / Linux Lean + Offline-AI)"]
    BUILD --> CLAM["ClamAV Antivirus Gate (freshclam + clamscan --infected)"]
    CLAM --> SBOM["SPDX 2.3 SBOM (Multi-Writer-sbom.spdx.json)"]
    SBOM --> SUMS["Combined SHA256SUMS.txt (Fail-Closed Installers)"]
    SUMS --> SLSA["SLSA Build Provenance (actions/attest-build-provenance@v4)"]
    SLSA --> IMM["Immutable GitHub Release (0 B Actions Artifact Storage)"]
```

### Summary of Active Controls
| Security Control | Implementation | Verification Command / Policy |
|---|---|---|
| **ClamAV Malware Scan Gate** | Runs `freshclam` (failing closed if no valid local ClamAV DB exists) + `clamscan --recursive --infected --alert-exceeds-max=yes --max-filesize=4000M --max-scansize=4000M` on uncompressed Linux lean/Offline-AI staging trees BEFORE archiving AND on unpacked cross-platform release payloads in `publish-checksums` | Release job fails immediately on any signature match or scan-cap exceedance |
| **SLSA Build Provenance** | `actions/attest-build-provenance@v4` (`id-token: write`, `attestations: write`) attests all platform Lean + Offline-AI archives, `Multi-Writer-Setup.exe`, `Multi-Writer-sbom.spdx.json`, and `SHA256SUMS.txt` | `gh attestation verify <asset> -R Yonatan-Ariel-Wolberg/Multi-Writer` |
| **SPDX 2.3 SBOM** | Pure-Python CI generator installs `requirements.lock` and emits `Multi-Writer-sbom.spdx.json` with exact installed `PySide6`/`PySide6-Addons`/`shiboken6`/`plotly` versions, pinned `PINNED_OLLAMA_VERSION`, valid SPDX license expressions, valid `ReleaseAsset GENERATED_FROM Multi-Writer` relationships, and SHA-256 digests of every release binary | Download `Multi-Writer-sbom.spdx.json` from GitHub Releases |
| **Fail-Closed Checksum & Arch-Safe Installers** | `install.ps1` and `install.sh` (mirrored byte-for-byte in `docs/`) check CPU architecture before downloading binaries, verify installers against `SHA256SUMS.txt`, refuse automatic unverified `git clone` fallback (requiring explicit `--source` / `-FromSource`), and abort on missing/mismatched checksums unless `-SkipChecksum` / `--skip-checksum` is explicitly passed | `sha256sum --ignore-missing -c SHA256SUMS.txt` or PowerShell `Get-FileHash` |
| **Immutable GitHub Releases & Signed Commits** | Repository rulesets protect `main` and `v*` tags, require signed commits/tags, and `prepare-release` aborts if an existing stable release tag would be overwritten (`allow_overwrite_prerelease` applies strictly to `-rc`/`-beta`/`-alpha` tags) | See [SECURITY.md](../../SECURITY.md) Section 6 |
| **Code Ownership & Dependabot** | `.github/CODEOWNERS` protects critical workflows/installers/scripts/notices; `.github/dependabot.yml` enforces weekly `pip` + `github-actions` security update PRs | Enforced on PR merges |
| **SAST, CVE & Secret Scanning** | `bandit -r multi_writer multiwriter scripts installer_gui.py -lll -ii -s B324` + `bandit -r scripts installer_gui.py -ll -ii -s B310`, `pip-audit` across the locked `PySide6`/`plotly` environment AND `requirements.lock`, `scripts/verify_lockfile.py` PEP 508 Python 3.9–3.12 verification, and regex secret scan across all `git ls-files` | Runs on every push/PR in `ci.yml` (`security-sast-and-audit`) |
| **Zero Actions Artifact Storage** | Neither `ci.yml` nor `build-release.yml` uses `actions/upload-artifact`; release binaries stream directly via `gh release upload` | Prevents GitHub Free-tier 500 MB storage exhaustion |

---

## 3. GitHub Actions Workflows Guide

### 3.1 Continuous Integration (`.github/workflows/ci.yml`)
Triggered on `push` to `main`, `pull_request` to `main`, and `workflow_dispatch`, with strict top-level `permissions: contents: read` and concurrency cancellation:

1. **`unit-and-parity-matrix` (`ubuntu-latest`, `windows-latest`, `macos-latest` × Python `3.10` & `3.12`):**
   - Compiles every `.py` source via `py_compile`.
   - Executes the full `python -m unittest discover -s tests -v` suite (`PYTHONUTF8=1`).
   - Validates Web PWA JavaScript (`node --check docs/sw.js` + all inline `<script>` blocks in `docs/index.html` and `index.html`).
   - Runs `bash -n` across all 7 shell scripts on Linux/macOS.
   - Verifies **5/5 root ↔ `docs/` SHA-256 mirror parity** (`install.sh`, `install.ps1`, `uninstall.sh`, `uninstall.ps1`, `index.html`).
   - Enforces the **Commercial License & Trusted Model Gate** (`PySide6` required, zero `PyQt6` in `requirements.txt`, `THIRD_PARTY_NOTICES.md` & `SECURITY.md` present, `DEFAULT_OFFLINE_MODEL = "smollm2:1.7b"`, zero untrusted model tokens).
2. **`pyside6-gui-smoke` (`ubuntu-latest` with `xvfb-run`):**
   - Installs official `requirements.txt` (`PySide6` + `PySide6-Addons`) and asserts `PyQt6` is absent (`importlib.util.find_spec("PyQt6") is None`).
   - Runs offscreen GUI/integration tests (`QT_QPA_PLATFORM=offscreen`) and launches `MultiWriterApp` in a smoke project directory, toggling Dark/Light themes and closing cleanly.
3. **`performance-and-memory-gate` (`ubuntu-latest`):**
   - Runs `tests/test_computational_performance.py`.
   - Executes `python scripts/benchmark_denet.py --quick --markdown-summary` and appends the live latency/RSS table to `$GITHUB_STEP_SUMMARY`.
4. **`security-sast-and-audit` (`ubuntu-latest`):**
   - Runs `bandit` high-severity SAST, `pip-audit` dependency CVE check, tracked-file leaked-secret scan (private keys, GitHub/AWS/Google/OpenAI/Anthropic/Slack tokens), and `tests/test_ci_and_security_contract.py`.

### 3.2 Release Packaging & Attestation (`.github/workflows/build-release.yml`)
Triggered on `push` (`main` & `v*` tags), `pull_request`, and `workflow_dispatch` with top-level `permissions: contents: read` (elevating `contents: write`, `id-token: write`, and `attestations: write` strictly inside trusted release jobs):

1. **`test`:** Cross-version Python `3.10` / `3.12` unit test gate.
2. **`prepare-release`:** Enforces the immutable release guard and creates the target GitHub Release (`v*` tag or `inputs.release_tag`, defaulting to `v1.4.0` on manual dispatch; aborts if an existing stable release tag would be overwritten).
3. **`build` (`windows-latest`, `macos-latest`, `ubuntu-latest`):**
   - Installs `requirements.lock` (`PySide6`), runs platform unit tests under `QT_QPA_PLATFORM=offscreen`, generates platform icons (`scripts/generate_icons.py`), packages `--onedir` standalone binaries (including `markdown.extensions`, `pybtex`, and `plotly` data, excluding `PyQt6`), and executes a real **Frozen Binary Launch Smoke Test**.
   - On Windows, compiles `dist/Multi-Writer-Setup.exe` with Inno Setup (`installer/setup.iss`).
   - Bundles `LICENSE`, `THIRD_PARTY_NOTICES.md`, `SECURITY.md`, `licenses/`, and platform `uninstall.{ps1,sh}` into each archive (preserving macOS `.framework` symlinks via `zip -y`), scans uncompressed Linux staging trees with ClamAV `--alert-exceeds-max=yes`, and uploads Lean archives directly via `gh release upload`.
   - Runs `scripts/bundle_offline_ollama.py --model smollm2:1.7b --cpu-only-eco` (pinned to `PINNED_OLLAMA_VERSION` with fail-closed SHA-256 verification against Ollama's `sha256sum.txt`), re-signs macOS `.app` ad-hoc (`codesign --force --deep --sign -`), scans the uncompressed Linux Offline-AI tree with ClamAV `--alert-exceeds-max=yes`, verifies archive size `< 2,000,000,000` bytes, and uploads `*-OfflineAI.{zip,tar.gz}`.
   - Generates **SLSA Build Provenance** attestations for all platform binaries via `actions/attest-build-provenance@v4`.
4. **`publish-checksums` (`ubuntu-latest`):**
   - Installs `requirements.lock`, downloads all built Windows/macOS/Linux assets, safely unpacks archives into component trees, and runs a **full cross-platform ClamAV scan gate (`--alert-exceeds-max=yes`)**.
   - Generates and uploads accurate `Multi-Writer-sbom.spdx.json` (SPDX 2.3), merges per-platform hashes into combined `SHA256SUMS.txt`, deletes temporary `SHA256SUMS-<platform>.txt` fragments, and generates final SLSA attestations for `Multi-Writer-sbom.spdx.json` and `SHA256SUMS.txt`.

---

## 4. Running Tests & Computational Benchmarks Locally

### 4.1 Local Unit, Integration & Security Contract Test Suites
```bash
# 1. Full repository test suite (headless-safe)
PYTHONUTF8=1 python3 -m unittest discover -s tests -v

# 2. Targeted suites
PYTHONUTF8=1 python3 -m unittest \
  tests/test_offline_ollama_ai.py \
  tests/test_commercial_and_ai_skills.py \
  tests/test_overleaf_and_style_parity.py \
  tests/test_obsidian_quarto_datascience.py \
  tests/test_computational_performance.py \
  tests/test_ci_and_security_contract.py -v

# 3. Offscreen PySide6 GUI smoke tests (Linux with Xvfb)
QT_QPA_PLATFORM=offscreen PYTHONUTF8=1 xvfb-run -a python3 -m unittest \
  tests/test_ui_ux_overhaul.py \
  tests/test_phase0_gui_data_hardening.py \
  tests/test_v130_full_integration.py -v

# 4. Local SAST, lockfile & CVE checks (matches ci.yml)
python3 scripts/verify_lockfile.py
bandit -r multi_writer multiwriter scripts installer_gui.py -lll -ii -s B324
bandit -r scripts installer_gui.py -ll -ii -s B310
pip-audit --local --skip-editable
pip-audit -r requirements.lock
```

### 4.2 Computational Health Profiling with `denet` & `scripts/benchmark_denet.py`
Multi-Writer ships a dedicated profiling harness (`scripts/benchmark_denet.py`) that measures cold startup import time, readability/spellcheck throughput, Knowledge Graph indexing, multi-format export (EPUB/Fountain/Typst/Slides/DOCX), Data Studio 10k-row wrangling + biostatistics, and a 15-iteration memory-leak loop.

- When the `denet` process-tree telemetry CLI is installed, `scripts/benchmark_denet.py` captures native wall time, CPU utilization, peak RSS, and thread counts via `denet` (configurable via `--denet-bin`).
- On systems or CI runners without `denet`, it seamlessly falls back to Python stdlib `resource` + `tracemalloc` telemetry.

```bash
# Fast regression sweep with Markdown report (as executed in ci.yml)
python3 scripts/benchmark_denet.py --quick --markdown-summary

# Full thesis & workload profile saving structured JSON telemetry
python3 scripts/benchmark_denet.py \
  --thesis-dir /path/to/latex_thesis \
  --out-json /tmp/multiwriter_denet_report.json \
  --markdown-summary
```

> **Vulnerability Disclosure:** To report any security issue privately, follow the coordinated disclosure workflow in [SECURITY.md](../../SECURITY.md) rather than opening a public issue.
