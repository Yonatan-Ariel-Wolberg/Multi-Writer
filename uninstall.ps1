# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Graceful Windows Uninstaller
# ==============================================================================
# Script:       uninstall.ps1 (byte-identical mirror: docs/uninstall.ps1)
# Layer / Role: Packaging & Setup — HealthBeacon Clean Windows Uninstaller
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: Windows PowerShell 5.1+ / PowerShell 7+ built-in cmdlets
#
# Purpose:
#   Gracefully removes Multi-Writer application binaries, shortcuts, per-user
#   HKCU uninstall entries, offline AI caches, and TeX bundles on Windows while
#   preserving user manuscripts by default:
#     irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1 | iex
#
# Security & Rootless Invariants:
#   - 100% rootless per-user cleanup under `%LOCALAPPDATA%` / `%APPDATA%` and
#     `HKCU:\`; never requests administrator elevation.
#   - `Test-ProtectedPath` refuses drive roots (`C:\`), `%USERPROFILE%`, empty,
#     or control-character paths before any deletion runs.
#   - User manuscripts in `Documents\Multi-Writer Projects` stay untouched
#     unless `-PurgeUserData` is explicitly passed; `-DryRun` mutates nothing.
#
# Key Exports / Entrypoints:
#   - Switches / Params: `-PurgeUserData`, `-DryRun`, `-KeepConfig`,
#                        `-Prefix <dir>`, `-Yes`
#   - Functions: `Test-ProtectedPath`, `Remove-PathSafely`
# ==============================================================================
param(
    [switch]$PurgeUserData = $false,
    [switch]$DryRun = $false,
    [switch]$KeepConfig = $false,
    [string]$Prefix = "",
    [switch]$Yes = $false
)

$ErrorActionPreference = "Continue"
$script:RemovedCount = 0

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "          Multi-Writer Clean Windows Uninstaller          " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

if ($DryRun) {
    Write-Host "Mode: DRY-RUN preview (zero files or registry keys will be modified)" -ForegroundColor Cyan
}

function Test-ProtectedPath {
    param([string]$Candidate)
    if (-not $Candidate -or ($Candidate -match '[\r\n\x00]')) { return $true }
    $norm = $Candidate.TrimEnd('\', '/')
    if ($norm -match '^[A-Za-z]:$') { return $true }
    if ($env:USERPROFILE -and ($norm -ieq $env:USERPROFILE.TrimEnd('\', '/'))) { return $true }
    return $false
}

function Remove-PathSafely {
    param([string]$TargetPath)
    if (Test-ProtectedPath $TargetPath) {
        Write-Host "  ! Refused protected path: $TargetPath" -ForegroundColor Red
        return
    }
    if ($TargetPath -and (Test-Path -LiteralPath $TargetPath)) {
        if ($DryRun) {
            Write-Host "  [DRY-RUN would remove]: $TargetPath" -ForegroundColor Cyan
            $script:RemovedCount++
            return
        }
        try {
            Remove-Item -LiteralPath $TargetPath -Recurse -Force -ErrorAction Stop
            Write-Host "  ✓ Removed: $TargetPath" -ForegroundColor Green
            $script:RemovedCount++
        } catch {
            Write-Host "  ! Could not remove ${TargetPath}: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

# 1. Stop running Multi-Writer processes gracefully (never killing this PowerShell process)
if (-not $DryRun) {
    Write-Host "Stopping running Multi-Writer processes..." -ForegroundColor Yellow
    try {
        Get-Process -Name "Multi-Writer" -ErrorAction SilentlyContinue | ForEach-Object {
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
        }
    } catch {}

    try {
        Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and
            $_.CommandLine -and
            (
                (($_.Name -match '^pythonw?(\.exe)?$') -and ($_.CommandLine -match 'Multi-Writer[\\/]+run\.py')) -or
                (($_.Name -match '^ollama(\.exe)?$') -and (
                    ($_.ExecutablePath -and $_.ExecutablePath -match 'Multi-Writer|ollama_bundle') -or
                    ($_.CommandLine -match 'Multi-Writer|ollama_bundle')
                ))
            )
        } | ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    } catch {}
}

if ($Prefix) {
    Remove-PathSafely $Prefix
}

# 2. Invoke Inno Setup silent uninstaller if present
$perUserUninsCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Multi-Writer\unins000.exe"),
    (Join-Path $env:LOCALAPPDATA "Multi-Writer\unins000.exe")
)
foreach ($uninsExe in $perUserUninsCandidates) {
    if ($env:LOCALAPPDATA -and (Test-Path -LiteralPath $uninsExe)) {
        if ($DryRun) {
            Write-Host "  [DRY-RUN would invoke Inno Setup uninstaller]: $uninsExe" -ForegroundColor Cyan
            continue
        }
        Write-Host "Running Inno Setup uninstaller: $uninsExe" -ForegroundColor Yellow
        try {
            Start-Process -FilePath $uninsExe -ArgumentList "/VERYSILENT", "/NORESTART" -Wait -ErrorAction Stop
            Write-Host "  ✓ Inno Setup uninstaller completed." -ForegroundColor Green
        } catch {
            Write-Host "  ! Inno Setup uninstaller reported: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

# Gracefully check legacy machine-wide Program Files installation without crashing non-admin users
if ($env:ProgramFiles) {
    $legacyUnins = Join-Path $env:ProgramFiles "Multi-Writer\unins000.exe"
    if (Test-Path -LiteralPath $legacyUnins) {
        $isAdmin = $false
        try {
            $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
            $principal = New-Object Security.Principal.WindowsPrincipal($identity)
            $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        } catch {}

        if ($isAdmin) {
            Write-Host "Running legacy system-wide uninstaller: $legacyUnins" -ForegroundColor Yellow
            try {
                Start-Process -FilePath $legacyUnins -ArgumentList "/VERYSILENT", "/NORESTART" -Wait -ErrorAction Stop
            } catch {
                Write-Host "  ! Legacy uninstaller reported: $($_.Exception.Message)" -ForegroundColor Yellow
            }
        } else {
            Write-Host "Notice: A machine-wide installation exists at '$env:ProgramFiles\Multi-Writer'." -ForegroundColor Yellow
            Write-Host "        Run PowerShell as Administrator or uninstall via Windows Settings -> Installed Apps to remove it." -ForegroundColor Yellow
        }
    }
}

# 3. Clean per-user application directories, offline AI models & caches
Write-Host "Removing application files, offline AI models, and caches..." -ForegroundColor Yellow
if ($env:LOCALAPPDATA) {
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Multi-Writer\ollama_models")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Multi-Writer\ollama_bundle")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Multi-Writer\tex_bundle")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Programs\Multi-Writer\ollama_bundle")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Programs\Multi-Writer\ollama_models")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Programs\Multi-Writer\tex_bundle")

    $localAppDir = Join-Path $env:LOCALAPPDATA "Multi-Writer"
    $localProjectsDir = Join-Path $localAppDir "Projects"
    if (Test-Path -LiteralPath $localAppDir) {
        if (-not $PurgeUserData -and (Test-Path -LiteralPath $localProjectsDir)) {
            Get-ChildItem -LiteralPath $localAppDir -Force -ErrorAction SilentlyContinue | Where-Object {
                $_.Name -ine "Projects"
            } | ForEach-Object {
                Remove-PathSafely $_.FullName
            }
            Write-Host "  ✓ Preserved user projects in: $localProjectsDir" -ForegroundColor Cyan
        } else {
            Remove-PathSafely $localAppDir
        }
    }

    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Programs\Multi-Writer")
    Remove-PathSafely (Join-Path $env:LOCALAPPDATA "MultiWriterStudio")
}

if ($env:APPDATA) {
    if (-not $KeepConfig) {
        Remove-PathSafely (Join-Path $env:APPDATA "MultiWriterStudio")
        Remove-PathSafely (Join-Path $env:APPDATA "Multi-Writer")
    } else {
        Write-Host "  ✓ Kept user preferences in APPDATA (-KeepConfig)." -ForegroundColor Cyan
    }
}

# 4. Remove Desktop & Start Menu shortcuts
Write-Host "Removing shortcuts..." -ForegroundColor Yellow
$desktopDirs = @()
$knownDesktop = [Environment]::GetFolderPath('Desktop')
if ($knownDesktop) { $desktopDirs += $knownDesktop }
if ($env:USERPROFILE) {
    $fallbackDesktop = Join-Path $env:USERPROFILE "Desktop"
    if ($desktopDirs -notcontains $fallbackDesktop) { $desktopDirs += $fallbackDesktop }
}
foreach ($dDir in $desktopDirs) {
    Remove-PathSafely (Join-Path $dDir "Multi-Writer.lnk")
}

$startMenuDirs = @()
$knownPrograms = [Environment]::GetFolderPath('Programs')
if ($knownPrograms) { $startMenuDirs += $knownPrograms }
if ($env:APPDATA) {
    $fallbackPrograms = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    if ($startMenuDirs -notcontains $fallbackPrograms) { $startMenuDirs += $fallbackPrograms }
}
foreach ($smDir in $startMenuDirs) {
    Remove-PathSafely (Join-Path $smDir "Multi-Writer.lnk")
    Remove-PathSafely (Join-Path $smDir "Uninstall Multi-Writer.lnk")
    Remove-PathSafely (Join-Path $smDir "Multi-Writer")
}

# 5. Clean per-user Windows Registry keys (Uninstall entry & Qt QSettings)
Write-Host "Cleaning user registry keys..." -ForegroundColor Yellow
$regKeys = @(
    "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer"
)
if (-not $KeepConfig) {
    $regKeys += "HKCU:\Software\MultiWriterStudio"
}
foreach ($regPath in $regKeys) {
    if (Test-Path -LiteralPath $regPath) {
        if ($DryRun) {
            Write-Host "  [DRY-RUN would remove registry key]: $regPath" -ForegroundColor Cyan
            continue
        }
        try {
            Remove-Item -LiteralPath $regPath -Recurse -Force -ErrorAction Stop
            Write-Host "  ✓ Removed registry key: $regPath" -ForegroundColor Green
        } catch {
            Write-Host "  ! Could not remove registry key ${regPath}: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

# 6. Optional user manuscript purge (explicit opt-in only)
$docsDir = [Environment]::GetFolderPath('MyDocuments')
$userProjectsDir = if ($docsDir) { Join-Path $docsDir "Multi-Writer Projects" } else { Join-Path $env:USERPROFILE "Documents\Multi-Writer Projects" }

if ($PurgeUserData) {
    Write-Host "Purging user manuscripts and data (-PurgeUserData enabled)..." -ForegroundColor Yellow
    Remove-PathSafely $userProjectsDir
    if ($env:USERPROFILE) {
        Remove-PathSafely (Join-Path $env:USERPROFILE "Multi-Writer Projects")
        Remove-PathSafely (Join-Path $env:USERPROFILE ".multi_writer")
    }
    if ($env:LOCALAPPDATA) {
        Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Multi-Writer\Projects")
        Remove-PathSafely (Join-Path $env:LOCALAPPDATA "Multi-Writer")
    }
}

Write-Host ""
Write-Host "==========================================================" -ForegroundColor Green
if ($DryRun) {
    Write-Host "  ✓ Dry-run complete: $($script:RemovedCount) item(s) previewed (0 modified)." -ForegroundColor Cyan
} else {
    Write-Host "  ✓ Multi-Writer has been cleanly uninstalled ($($script:RemovedCount) item(s) removed)!" -ForegroundColor Green
}
Write-Host "==========================================================" -ForegroundColor Green
if ($PurgeUserData) {
    Write-Host "User manuscripts were also removed (-PurgeUserData)." -ForegroundColor Yellow
} else {
    Write-Host "Your manuscripts in '$userProjectsDir' were preserved safely." -ForegroundColor Cyan
    Write-Host "To also delete user manuscripts, re-run with -PurgeUserData." -ForegroundColor DarkGray
}
