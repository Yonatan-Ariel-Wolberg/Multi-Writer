# Security Policy & Software Supply-Chain Verification

**Multi-Writer** is an offline-first, zero-telemetry academic and creative writing studio engineered with defense-in-depth cryptography, air-gapped local AI isolation, commercial-safe open-source licensing, and verifiable release provenance.

---

## 1. Supported Versions

| Version | Supported | Security & Supply-Chain Controls |
|---|---|---|
| **1.4.x** | :white_check_mark: Active | Fail-closed SHA-256 installers (`--source` / `-FromSource` explicit opt-in), pinned & SHA-256-verified Ollama bundle, component-level ClamAV release gate (`--alert-exceeds-max=yes`), SLSA Build Provenance, accurate SPDX 2.3 SBOM, LGPLv3 `PySide6`, pure Apache-2.0 `smollm2:1.7b`, Dependabot (`.github/dependabot.yml`) |
| `< 1.4.0` | :x: End of Life | Upgrade to `v1.4.0` or newer |

---

## 2. Reporting a Vulnerability

Please **do not** disclose security vulnerabilities in public GitHub Issues.

1. **Preferred Channel (GitHub Private Vulnerability Reporting):**
   Open a confidential security advisory directly at:
   <https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/security/advisories/new>
2. **Maintainer Contact:**
   Yonatan Ariel Wolberg (`@Yonatan-Ariel-Wolberg`, `109481386+Yonatan-Ariel-Wolberg@users.noreply.github.com`)
3. **What to Include:**
   - Affected Multi-Writer version, OS, and distribution type (Lean Installer, All-in-One Offline-AI Bundle, Python package, or Web PWA).
   - Minimal reproducible steps, proof-of-concept input (e.g., malformed `.tex`, `.bib`, `.docx`, `.yw7`, `.csv`, or archive), and observed impact.
   - Any suggested remediation or patch.
4. **Response Targets:**
   - Initial acknowledgement within **72 hours**.
   - Triage and remediation plan within **7 days** for confirmed High/Critical issues.
   - Coordinated disclosure after a patched release and updated `SHA256SUMS.txt` / SLSA attestations are published.

---

## 3. Air-Gapped Offline AI & Application Security Model

Multi-Writer is architected so sensitive manuscripts, clinical/academic datasets, and research notes never leave the user's machine:

- **Strict Loopback Local AI (`127.0.0.1`):** The managed Ollama daemon binds exclusively to `127.0.0.1:11434` (`OLLAMA_HOST=127.0.0.1`) and never exposes a LAN or public socket.
- **Loopback Discard Proxy & Zero Telemetry (`0 B` outbound):** During offline inference, Multi-Writer injects loopback discard proxies (`HTTP_PROXY=http://127.0.0.1:9`, `HTTPS_PROXY=http://127.0.0.1:9`, `ALL_PROXY=http://127.0.0.1:9`) alongside `DO_NOT_TRACK=1` and `OLLAMA_NOHISTORY=1`, guaranteeing **0 B outbound telemetry** and zero prompt/manuscript exfiltration.
- **Thermal & Resource Isolation:** Defaults to CPU-only Eco execution (`num_gpu=0`), bounded thread count (`max_threads=2`, clamping `OMP_NUM_THREADS` / `GGML_NUM_THREADS`), bounded context (`num_ctx=2048`), and automatic idle memory reclamation (`keep_alive=2m`).
- **Opt-In Network & Execution Boundaries:**
  - Optional DOI/PMID/arXiv/ISBN lookup (`fetch_identifier_metadata`) is **strictly disabled by default** (`allow_network=False`).
  - Optional Quarto `{python}` / `{r}` inline code chunk execution (`execute_code_chunks`) is **strictly disabled by default** (`allow_execute=False`).
  - Optional Cloud AI integrations remain disabled unless explicitly enabled and configured by the user.
- **Local Data & Parser Hardening:**
  - Encrypted `.mwvault` archives use **PBKDF2-HMAC-SHA256 + AES-256-GCM** (`cryptography`).
  - LaTeX compilation enforces `-norc -no-shell-escape --`.
  - XML parsing uses `defusedxml` against XXE/entity expansion attacks.
  - Spreadsheet and Data Studio calculated columns evaluate expressions strictly via a depth-bounded `ast.parse(mode="eval")` whitelist — **zero `eval()` or `exec()`**.
  - Archive extraction enforces canonical path-traversal guards (blocking zip-slip, tar-slip, and out-of-root symlinks).
  - Automated installers (`install.ps1`, `install.sh`, Inno Setup `PrivilegesRequired=lowest`) are **100% rootless / zero-admin** (zero `sudo`, zero `HKLM`, zero UAC elevation).

---

## 4. Commercial License Boundary

Multi-Writer maintains a strict, auditable commercial open-source boundary (see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full legal texts):

- **Core Codebase (`multiwriter/`, `multi_writer/`, `nextgen/`, Web PWA):** **MIT License** ([LICENSE](LICENSE)).
- **Official Desktop GUI (`PySide6` / `PySide6-Addons` / Qt 6):** **LGPLv3** dynamic linking via PyInstaller `--onedir` so Qt shared libraries remain replaceable per LGPLv3 Section 4(d)(1). Legacy GPLv3 `PyQt6` is explicitly excluded from `requirements.txt` and release builds (`--exclude-module PyQt6`).
- **Pre-Bundled Offline AI Stack:** Portable **Ollama (MIT)** + pure **Apache-2.0** US/European open-weight models — **`smollm2:1.7b`** (Hugging Face, USA/France, default), **`smollm2:360m`** (Hugging Face), and **`granite3.1-dense:2b`** (IBM, USA). Zero untrusted or field-of-use-restricted model weights are shipped.

---

## 5. End-User Download Verification Guide

Every official Multi-Writer GitHub Release publishes:
- Platform binaries (Lean + All-in-One Offline-AI bundles),
- Combined cryptographic digests in `SHA256SUMS.txt`,
- Signed **SLSA Build Provenance** attestations via GitHub Sigstore (`actions/attest-build-provenance`),
- Machine-readable **SPDX 2.3 SBOM** (`Multi-Writer-sbom.spdx.json`), and
- Full **ClamAV** antivirus scan verification before release finalisation.

### A. Fail-Closed Automated Installers
Both `install.ps1` (Windows) and `install.sh` (macOS/Linux) **fail closed by default**: if `SHA256SUMS.txt` cannot be downloaded, lacks an entry for the downloaded package, or fails digest comparison, installation immediately aborts with exit code `1`.
- Override only if you explicitly accept installing an unverified build:
  - Windows PowerShell: `.\install.ps1 -SkipChecksum`
  - macOS / Linux Bash: `bash install.sh --skip-checksum`

### B. Verify SHA-256 Checksum on Windows (PowerShell `Get-FileHash`)
```powershell
# 1. Download the installer and SHA256SUMS.txt from the same release
$file = "Multi-Writer-Setup.exe"
Invoke-WebRequest -Uri "https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases/latest/download/SHA256SUMS.txt" -OutFile "SHA256SUMS.txt"

# 2. Compute local SHA-256 digest and compare with SHA256SUMS.txt
$actual   = (Get-FileHash -Path $file -Algorithm SHA256).Hash.ToUpperInvariant()
$expected = ((Select-String -Path "SHA256SUMS.txt" -Pattern "\s$file$").Line -split "\s+")[0].ToUpperInvariant()

if ($actual -eq $expected) {
    Write-Host "VERIFIED: $file ($actual)" -ForegroundColor Green
} else {
    throw "MISMATCH! Expected $expected, got $actual"
}
```

### C. Verify SHA-256 Checksum on Linux & macOS
```bash
# Download SHA256SUMS.txt alongside your downloaded archive
curl -fsSLO https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases/latest/download/SHA256SUMS.txt

# Linux (GNU coreutils)
sha256sum --ignore-missing -c SHA256SUMS.txt

# macOS (shasum)
grep -E 'Multi-Writer-macOS(\-OfflineAI)?\.zip$' SHA256SUMS.txt | shasum -a 256 -c -
```

### D. Verify SLSA Build Provenance Attestation (`gh attestation verify`)
Confirm cryptographically that your downloaded binary was built directly by GitHub Actions from this repository's unmodified source commit:
```bash
# Linux
gh attestation verify Multi-Writer-Linux.tar.gz -R Yonatan-Ariel-Wolberg/Multi-Writer
gh attestation verify Multi-Writer-Linux-OfflineAI.tar.gz -R Yonatan-Ariel-Wolberg/Multi-Writer

# Windows
gh attestation verify Multi-Writer-Setup.exe -R Yonatan-Ariel-Wolberg/Multi-Writer
gh attestation verify Multi-Writer-Windows.zip -R Yonatan-Ariel-Wolberg/Multi-Writer
gh attestation verify Multi-Writer-Windows-OfflineAI.zip -R Yonatan-Ariel-Wolberg/Multi-Writer

# macOS
gh attestation verify Multi-Writer-macOS.zip -R Yonatan-Ariel-Wolberg/Multi-Writer
gh attestation verify Multi-Writer-macOS-OfflineAI.zip -R Yonatan-Ariel-Wolberg/Multi-Writer

# SBOM & Checksums
gh attestation verify Multi-Writer-sbom.spdx.json -R Yonatan-Ariel-Wolberg/Multi-Writer
gh attestation verify SHA256SUMS.txt -R Yonatan-Ariel-Wolberg/Multi-Writer
```

### E. Inspect the SPDX 2.3 Software Bill of Materials (SBOM)
```bash
curl -fsSLO https://github.com/Yonatan-Ariel-Wolberg/Multi-Writer/releases/latest/download/Multi-Writer-sbom.spdx.json
python3 -c '
import json
sbom = json.load(open("Multi-Writer-sbom.spdx.json", encoding="utf-8"))
print("SPDX:", sbom["spdxVersion"], "| Created:", sbom["creationInfo"]["created"])
for pkg in sbom["packages"]:
    print(f" - {pkg[\"name\"]} ({pkg.get(\"versionInfo\", \"n/a\")}) [{pkg.get(\"licenseConcluded\", \"NOASSERTION\")}]")
'
```

### F. Local ClamAV Malware Scan Verification
CI unpacks and scans every release payload across all platforms with fresh ClamAV signatures and `--alert-exceeds-max=yes` before publishing `SHA256SUMS.txt` so large Offline-AI bundles (~1.25 GB) are never silently skipped. You can independently re-scan any downloaded file locally:
```bash
freshclam
clamscan --infected --alert-exceeds-max=yes --max-filesize=4000M --max-scansize=4000M Multi-Writer-Linux.tar.gz
```

---

## 6. Repository Hardening & Immutable Releases Checklist

Maintainers enforce the following GitHub repository security controls alongside automated CI (`.github/workflows/ci.yml`) and hardened release pipelines (`.github/workflows/build-release.yml`):

- [x] **GitHub Immutable Releases:** Enable *Immutable Releases* in Repository Settings → General → Releases and enforce the `prepare-release` immutability guard in `.github/workflows/build-release.yml` so published `v*` tags, binary installers, `Multi-Writer-sbom.spdx.json`, and `SHA256SUMS.txt` cannot be silently edited or replaced after publication (`allow_overwrite_prerelease` applies strictly to `-rc`/`-beta`/`-alpha` tags).
- [x] **Signed Commits & Tags:** Sign release commits and annotated `v*` tags using GPG or SSH commit signing (`git config commit.gpgsign true`, `git config tag.gpgSign true`) and require verified signatures in branch/tag rulesets.
- [x] **Branch Protection Ruleset (`main`):** Require pull requests, passing status checks (`unit-and-parity-matrix`, `pyside6-gui-smoke`, `performance-and-memory-gate`, `security-sast-and-audit`), `.github/CODEOWNERS` approval, linear history, and disallow force-pushes/deletions.
- [x] **Tag Protection Ruleset (`v*`):** Restrict creation of `v*` release tags strictly to repository administrators and block tag deletion or force-updates.
- [x] **Least-Privilege Workflows:** Top-level `permissions: contents: read` on all workflows; elevate `contents: write`, `id-token: write`, and `attestations: write` strictly on trusted release/attestation jobs; zero Actions artifact storage leakage.
- [x] **Automated SAST, Dependency & Secret Scanning:** Enable GitHub Secret Scanning + Push Protection, Dependabot Security Updates (`.github/dependabot.yml` weekly `pip` + `github-actions`), and CI `bandit` SAST (`multi_writer`, `multiwriter`, `scripts`, `installer_gui.py`) + `pip-audit` CVE auditing (`PySide6`/`plotly` + `requirements.lock`) on every push and pull request.
