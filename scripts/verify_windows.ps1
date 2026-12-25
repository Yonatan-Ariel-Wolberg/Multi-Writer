# ==============================================================================
# Multi-Writer — HealthBeacon: Windows 10/11 One-Command Self-Certification Verifier
# ==============================================================================
# Script:       scripts/verify_windows.ps1
# Layer / Role: Verification & Operations — HealthBeacon / KeystoneLock / AnchorWAL
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: Windows PowerShell 5.1+ / PowerShell 7+, Python >= 3.9 stdlib
#
# Purpose:
#   Executes an isolated, hermetic 6-check self-certification suite on Windows
#   and writes a deterministic UTF-8 JSON pass/fail report:
#     1. Python >= 3.9 runtime + SQLite PRAGMA & PBKDF2 stdlib verification
#     2. KeystoneLock (600k PBKDF2-HMAC-SHA256, RFC 5869 HKDF-SHA256 Test Case 1,
#        ProjectVault roundtrip + 1-bit tamper rejection, ProjectPasswordGate)
#     3. AnchorWAL WAL mid-write crash injection & bit-exact rollback check
#     4. install.ps1 -DryRun verification (0 disk writes)
#     5. uninstall.ps1 -DryRun verification (sentinel preserved untouched)
#     6. uninstaller_gui.py --cli --dry-run --json contract check
#
# Security & Rootless Invariants:
#   - 100% rootless user-space execution (zero elevation, zero machine registry
#     writes); all temporary files are created under a GUID-scoped temp folder
#     and deleted deterministically in the `finally` block.
#   - Uses `python -B` and `PYTHONDONTWRITEBYTECODE=1` to keep repo clean.
#
# Key Exports / Entrypoints:
#   - Parameters: `-ReportPath <path.json>`, `-Python <python.exe>`
#   - Functions:  `Add-CheckResult`, `Resolve-PythonExecutable`
# ==============================================================================
param(
    [string]$ReportPath = "",
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $ReportPath) {
    $ReportPath = Join-Path $RepoRoot "windows_verification_report.json"
}

# GUID-scoped scratch directory ensures isolated dry-run prefixes and guaranteed cleanup.
$TempWork = Join-Path ([System.IO.Path]::GetTempPath()) ("mw_win_verify_" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TempWork -Force | Out-Null

$Checks = New-Object System.Collections.Generic.List[object]

function Add-CheckResult {
    param(
        [string]$Name,
        [bool]$Passed,
        [string]$Detail
    )
    $Checks.Add([PSCustomObject]@{
        name   = $Name
        passed = $Passed
        detail = $Detail
    }) | Out-Null
    $tag = if ($Passed) { "PASS" } else { "FAIL" }
    $color = if ($Passed) { "Green" } else { "Red" }
    Write-Host ("[{0}] {1}: {2}" -f $tag, $Name, $Detail) -ForegroundColor $color
}

function Resolve-PythonExecutable {
    param([string]$Requested)
    if ($Requested -and (Test-Path -LiteralPath $Requested)) {
        return $Requested
    }
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pyCmd) { return $pyCmd.Source }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) { return $pyLauncher.Source }
    return $null
}

$PyExe = Resolve-PythonExecutable $Python
$PyVersion = "unknown"

try {
    # ------------------------------------------------------------------
    # Check 1: Python Runtime & Core Stdlib Capabilities
    # ------------------------------------------------------------------
    if (-not $PyExe) {
        Add-CheckResult "python_environment" $false "No Windows 'python' executable found on PATH."
    } else {
        $pyCheckCode = @'
import hashlib, json, platform, secrets, sqlite3, sys
assert sys.version_info >= (3, 9), f"Python >= 3.9 required, got {sys.version}"
conn = sqlite3.connect(":memory:")
try:
    row = conn.execute("PRAGMA integrity_check").fetchone()
    assert row and str(row[0]).lower() == "ok"
finally:
    conn.close()
assert len(hashlib.pbkdf2_hmac("sha256", b"pw", b"salt", 1, dklen=32)) == 32
assert len(secrets.token_bytes(16)) == 16
print(json.dumps({
    "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    "platform": platform.platform(),
    "sqlite": sqlite3.sqlite_version
}))
'@
        $out = & $PyExe -B -c $pyCheckCode 2>&1
        if ($LASTEXITCODE -eq 0) {
            $parsed = ($out | Select-Object -Last 1) | ConvertFrom-Json
            $PyVersion = $parsed.version
            Add-CheckResult "python_environment" $true ("Python {0} / SQLite {1}" -f $parsed.version, $parsed.sqlite)
        } else {
            Add-CheckResult "python_environment" $false ("Python probe failed: " + ($out -join " "))
        }
    }

    # ------------------------------------------------------------------
    # Check 2: KeystoneLock (600k PBKDF2-HMAC-SHA256 + RFC 5869 HKDF + Tamper)
    # ------------------------------------------------------------------
    if ($PyExe) {
        $cipherCode = @'
import json, os, sys, tempfile
sys.path.insert(0, os.environ["MW_REPO_ROOT"])
from multi_writer.core.vault_privacy import (
    ProjectPasswordGate,
    ProjectVault,
    VaultError,
    derive_domain_subkeys,
    hkdf_sha256,
)

# Verify RFC 5869 Test Case 1 exact output
okm = hkdf_sha256(
    bytes([0x0B] * 22),
    42,
    salt=bytes.fromhex("000102030405060708090a0b0c"),
    info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"),
)
assert okm.hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"

# Verify 600,000-iteration PBKDF2-HMAC-SHA256 default + domain separation
assert ProjectVault.PBKDF2_ITERATIONS == 600_000
assert ProjectPasswordGate.PBKDF2_ITERATIONS == 600_000
subkeys = derive_domain_subkeys(b"K" * 32, salt=b"S" * 16)
assert len({subkeys["encryption_key"], subkeys["mac_key"], subkeys["verifier_key"]}) == 3

# Full 600k-iteration vault roundtrip + 1-bit tamper rejection
payload = b"Multi-Writer Windows KeystoneLock Self-Certification Payload"
blob = ProjectVault.encrypt_bytes(payload, "WinCert!StrongPass2026", iterations=600_000)
assert ProjectVault.decrypt_bytes(blob, "WinCert!StrongPass2026") == payload
tampered = bytearray(blob)
tampered[-1] ^= 0x01
tamper_rejected = False
try:
    ProjectVault.decrypt_bytes(bytes(tampered), "WinCert!StrongPass2026")
except VaultError:
    tamper_rejected = True
assert tamper_rejected, "1-bit vault tamper must fail closed"

# ProjectPasswordGate lifecycle with zero plaintext stored
with tempfile.TemporaryDirectory() as td:
    en = ProjectPasswordGate.enable_gate(td, "GateCert!2026", iterations=600_000)
    assert en["ok"]
    raw_gate = open(os.path.join(td, ProjectPasswordGate.GATE_FILENAME), "r", encoding="utf-8").read()
    assert "GateCert!2026" not in raw_gate
    assert ProjectPasswordGate.verify_and_unlock(td, "GateCert!2026")["ok"]
    assert ProjectPasswordGate.disable_gate(td, "GateCert!2026")["ok"]

print(json.dumps({"ok": True, "iterations": 600000, "hkdf_rfc5869": True, "tamper_rejected": True}))
'@
        $env:MW_REPO_ROOT = $RepoRoot
        $env:PYTHONDONTWRITEBYTECODE = "1"
        $out = & $PyExe -B -c $cipherCode 2>&1
        if ($LASTEXITCODE -eq 0) {
            Add-CheckResult "ciphergate_600k_pbkdf2_hkdf" $true "600k PBKDF2 + RFC 5869 HKDF + AES/EtM tamper check + ProjectPasswordGate passed."
        } else {
            Add-CheckResult "ciphergate_600k_pbkdf2_hkdf" $false ("KeystoneLock failed: " + ($out -join " "))
        }
    } else {
        Add-CheckResult "ciphergate_600k_pbkdf2_hkdf" $false "Skipped (Python unavailable)."
    }

    # ------------------------------------------------------------------
    # Check 3: AnchorWAL WAL Mid-Write Crash Recovery
    # ------------------------------------------------------------------
    if ($PyExe) {
        $walCode = @'
import json, os, sys, tempfile
sys.path.insert(0, os.environ["MW_REPO_ROOT"])
from multi_writer.core.recovery import WalProjectTransaction, WalTransactionError, recover_project_wal

with tempfile.TemporaryDirectory() as td:
    chap = os.path.join(td, "chapter1.md")
    original = "# AnchorWAL Original Manuscript\nVerified baseline content.\n"
    with open(chap, "w", encoding="utf-8") as fh:
        fh.write(original)

    tx = WalProjectTransaction(td, auto_rollback=False)
    tx.stage_write_text("chapter1.md", "# CORRUPTED PARTIAL WRITE\n")
    tx.stage_write_text("partial_new.md", "should be rolled back\n")
    crashed = False
    try:
        tx.commit(fail_after_steps=1)
    except WalTransactionError:
        crashed = True
    assert crashed, "Simulated WAL crash must raise WalTransactionError"

    rec = recover_project_wal(td)
    assert rec["recovered"] is True and rec["action"] == "rolled_back"
    restored = open(chap, "r", encoding="utf-8").read()
    assert restored == original, "WAL rollback must restore original file bit-for-bit"
    assert not os.path.exists(os.path.join(td, "partial_new.md"))
    print(json.dumps({"ok": True, "action": rec["action"], "restored": rec["restored_files"]}))
'@
        $env:MW_REPO_ROOT = $RepoRoot
        $out = & $PyExe -B -c $walCode 2>&1
        if ($LASTEXITCODE -eq 0) {
            Add-CheckResult "safeledger_wal_crash_recovery" $true "Mid-write crash rolled back cleanly to bit-exact original bytes."
        } else {
            Add-CheckResult "safeledger_wal_crash_recovery" $false ("AnchorWAL WAL test failed: " + ($out -join " "))
        }
    } else {
        Add-CheckResult "safeledger_wal_crash_recovery" $false "Skipped (Python unavailable)."
    }

    # ------------------------------------------------------------------
    # Check 4: install.ps1 -DryRun
    # ------------------------------------------------------------------
    $InstallPs1 = Join-Path $RepoRoot "install.ps1"
    $DryPrefix = Join-Path $TempWork "prefix_install"
    if (Test-Path -LiteralPath $InstallPs1) {
        $out = & $InstallPs1 -DryRun -Prefix $DryPrefix *>&1
        $outStr = ($out | Out-String)
        $okInstall = ($LASTEXITCODE -eq 0 -or $null -eq $LASTEXITCODE) -and ($outStr -match "DRY-RUN") -and (-not (Test-Path -LiteralPath $DryPrefix))
        Add-CheckResult "install_ps1_dry_run" $okInstall ($(if ($okInstall) { "install.ps1 -DryRun previewed plan with zero disk writes." } else { "Unexpected install.ps1 -DryRun output: $outStr" }))
    } else {
        Add-CheckResult "install_ps1_dry_run" $false "install.ps1 not found at $InstallPs1"
    }

    # ------------------------------------------------------------------
    # Check 5: uninstall.ps1 -DryRun
    # ------------------------------------------------------------------
    $UninstallPs1 = Join-Path $RepoRoot "uninstall.ps1"
    $SentinelDir = Join-Path $TempWork "prefix_uninstall"
    New-Item -ItemType Directory -Path $SentinelDir -Force | Out-Null
    $SentinelFile = Join-Path $SentinelDir "sentinel.txt"
    Set-Content -LiteralPath $SentinelFile -Value "must_remain" -Encoding UTF8
    if (Test-Path -LiteralPath $UninstallPs1) {
        $out = & $UninstallPs1 -DryRun -KeepConfig -Prefix $SentinelDir *>&1
        $outStr = ($out | Out-String)
        $okUninst = ($outStr -match "DRY-RUN") -and (Test-Path -LiteralPath $SentinelFile)
        Add-CheckResult "uninstall_ps1_dry_run" $okUninst ($(if ($okUninst) { "uninstall.ps1 -DryRun previewed removal with zero deletions." } else { "Unexpected uninstall.ps1 -DryRun output: $outStr" }))
    } else {
        Add-CheckResult "uninstall_ps1_dry_run" $false "uninstall.ps1 not found at $UninstallPs1"
    }

    # ------------------------------------------------------------------
    # Check 6: uninstaller_gui.py --cli --dry-run --json
    # ------------------------------------------------------------------
    $UninstallerGui = Join-Path $RepoRoot "uninstaller_gui.py"
    if ($PyExe -and (Test-Path -LiteralPath $UninstallerGui)) {
        $env:QT_QPA_PLATFORM = "offscreen"
        $env:PYTHONDONTWRITEBYTECODE = "1"
        $out = & $PyExe -B $UninstallerGui --cli --dry-run --json --keep-config --target-dir $SentinelDir 2>&1
        if ($LASTEXITCODE -eq 0) {
            try {
                $payload = ($out | Out-String) | ConvertFrom-Json
                $okGui = ([bool]$payload.dry_run) -and ($null -ne $payload.plan) -and (Test-Path -LiteralPath $SentinelFile)
                Add-CheckResult "uninstaller_gui_cli_dry_run_json" $okGui ($(if ($okGui) { "uninstaller_gui.py --cli --dry-run --json returned valid JSON with zero deletions." } else { "Invalid JSON payload from uninstaller_gui.py" }))
            } catch {
                Add-CheckResult "uninstaller_gui_cli_dry_run_json" $false ("JSON parse error: " + $_.Exception.Message)
            }
        } else {
            Add-CheckResult "uninstaller_gui_cli_dry_run_json" $false ("uninstaller_gui.py failed: " + ($out -join " "))
        }
    } else {
        Add-CheckResult "uninstaller_gui_cli_dry_run_json" $false "Python or uninstaller_gui.py unavailable."
    }
} finally {
    Remove-Item -LiteralPath $TempWork -Recurse -Force -ErrorAction SilentlyContinue
}

$PassedCount = @($Checks | Where-Object { $_.passed }).Count
$FailedCount = @($Checks | Where-Object { -not $_.passed }).Count
$OverallPassed = ($FailedCount -eq 0) -and ($PassedCount -gt 0)

$Report = [PSCustomObject]@{
    tool           = "Multi-Writer Windows Self-Certification Verifier"
    platform       = "Windows"
    os_version     = [System.Environment]::OSVersion.VersionString
    python_version = $PyVersion
    timestamp_utc  = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    overall_passed = $OverallPassed
    passed_count   = $PassedCount
    failed_count   = $FailedCount
    checks         = $Checks
}

$ReportDir = Split-Path -Parent $ReportPath
if ($ReportDir -and -not (Test-Path -LiteralPath $ReportDir)) {
    New-Item -ItemType Directory -Path $ReportDir -Force | Out-Null
}
$Report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ReportPath -Encoding UTF8

Write-Host ""
Write-Host ("Windows Self-Certification Report written to: {0}" -f $ReportPath) -ForegroundColor Cyan
Write-Host ("Summary: {0} passed, {1} failed (overall_passed={2})" -f $PassedCount, $FailedCount, $OverallPassed) -ForegroundColor $(if ($OverallPassed) { "Green" } else { "Red" })

if (-not $OverallPassed) {
    exit 1
}
exit 0
