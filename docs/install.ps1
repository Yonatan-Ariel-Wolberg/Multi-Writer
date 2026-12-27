# ==============================================================================
# Multi-Writer — HealthBeacon: Rootless Fail-Closed Windows Installer
# ==============================================================================
# Script:       install.ps1 (byte-identical mirror: docs/install.ps1)
# Layer / Role: Packaging & Setup — HealthBeacon Automated Windows Installer
# License:      MIT — Commercial-Safe, Rootless Open Source
# Dependencies: Windows PowerShell 5.1+ / PowerShell 7+, Expand-Archive,
#               Get-FileHash; optional Python >= 3.9 for `-FromSource`
#
# Purpose:
#   Downloads, SHA-256 verifies, and installs Multi-Writer into per-user space
#   on Windows 10/11 (`%LOCALAPPDATA%\Programs\Multi-Writer` or `-Prefix`),
#   registering per-user HKCU uninstall metadata and optional shortcuts:
#     irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
#
# Security & Rootless Invariants:
#   - 100% rootless per-user installation under `%LOCALAPPDATA%` and `HKCU:\`;
#     never requests UAC administrator elevation or machine-wide registry edits.
#   - Fail-closed SHA-256 verification against `SHA256SUMS.txt` before extracting
#     any binary archive (bypass requires explicit `-SkipChecksum`).
#   - Rejects control characters in path arguments via `Assert-SafePathArg` and
#     uses `return` (safe under `irm | iex`); `-DryRun` performs zero disk writes.
#
# Key Exports / Entrypoints:
#   - Switches / Params: `-SkipChecksum`, `-FromSource`, `-DryRun`,
#                        `-Prefix <dir>`, `-NoShortcuts`
#   - Functions: `Assert-SafePathArg`, `Format-QuotedArg`, `Assert-NativeSuccess`
# ==============================================================================
param(
    [switch]$SkipChecksum,
    [switch]$FromSource,
    [switch]$DryRun,
    [string]$Prefix = "",
    [switch]$NoShortcuts
)

$ErrorActionPreference = "Stop"

# Guard custom path parameters against CR/LF/NUL control-character injection.
function Assert-SafePathArg {
    param([string]$Label, [string]$Value)
    if ($Value -match '[\r\n\x00]') {
        throw "Unsafe control character detected in $Label."
    }
}

function Format-QuotedArg {
    param([string]$Value)
    $escaped = $Value.Replace('"', '\"')
    return '"' + $escaped + '"'
}

if ($Prefix) {
    Assert-SafePathArg "Prefix" $Prefix
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "         Multi-Writer Automated Windows Installer         " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

$repo = "Yonatan-Ariel-Wolberg/Multi-Writer"
$appVersion = "1.4.0"
$artifact = "Multi-Writer-Setup.exe"
$downloadUrl = "https://github.com/$repo/releases/latest/download/$artifact"
$sumsUrl = "https://github.com/$repo/releases/latest/download/SHA256SUMS.txt"
$uninstallScriptUrl = "https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1"

$InstallDir = if ($Prefix) { $Prefix } else { [System.IO.Path]::Combine($env:LOCALAPPDATA, "Multi-Writer") }

if ($DryRun) {
    Write-Host "[DRY-RUN] Windows rootless installation plan (zero files modified):" -ForegroundColor Cyan
    Write-Host ("  Mode:        " + $(if ($FromSource) { "Source (.venv)" } else { "Verified Setup Wizard (.exe)" }))
    Write-Host "  Install Dir: $InstallDir"
    Write-Host ("  Shortcuts:   " + $(if ($NoShortcuts) { "Disabled (-NoShortcuts)" } else { "Desktop & Start Menu" }))
    Write-Host ("  Checksum:    " + $(if ($SkipChecksum) { "Bypassed (-SkipChecksum)" } else { "Fail-closed SHA-256" }))
    Write-Host "  HKCU Apps:   HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer"
    return
}

function Assert-NativeSuccess {
    param(
        [string]$StepName
    )
    if ($LASTEXITCODE -ne 0) {
        throw "Source installation step failed ($StepName exited with code $LASTEXITCODE). Aborting before creating shortcuts or registry entries."
    }
}

if (-not $FromSource) {
    $tempDir = [System.IO.Path]::Combine(
        [System.IO.Path]::GetTempPath(),
        "multi-writer-" + [System.Guid]::NewGuid().ToString("N")
    )
    New-Item -ItemType Directory -Path $tempDir -Force | Out-Null
    $tempPath = [System.IO.Path]::Combine($tempDir, $artifact)
    $sumsPath = [System.IO.Path]::Combine($tempDir, "SHA256SUMS.txt")

    Write-Host "Downloading Multi-Writer Graphical Setup Wizard..." -ForegroundColor Yellow
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $downloadUrl -OutFile $tempPath -UseBasicParsing -ErrorAction Stop

        # Fail-closed SHA-256 checksum verification (refuses unverified binaries unless -SkipChecksum is passed)
        if ($SkipChecksum) {
            Write-Host "WARNING: -SkipChecksum specified; bypassing mandatory fail-closed SHA-256 verification!" -ForegroundColor Yellow
        } else {
            # Fail-closed SHA-256 verification: abort unless SHA256SUMS.txt yields a
            # valid 64-hex digest matching Get-FileHash -Algorithm SHA256 byte-for-byte.
            try {
                Invoke-WebRequest -Uri $sumsUrl -OutFile $sumsPath -UseBasicParsing -ErrorAction Stop
            } catch {
                throw "SHA-256 verification failed: unable to download SHA256SUMS.txt ($($_.Exception.Message)). Refusing to install unverified binary. Re-run with -SkipChecksum only if you explicitly accept installing without checksum verification."
            }

            $match = Select-String -Path $sumsPath -Pattern ("\s\*?" + [Regex]::Escape($artifact) + "$") | Select-Object -First 1
            if (-not $match) {
                throw "SHA-256 verification failed: no checksum entry found for $artifact in SHA256SUMS.txt. Refusing to install unverified binary. Re-run with -SkipChecksum only if you explicitly accept installing without checksum verification."
            }

            $expectedHash = ($match.Line -split "\s+")[0].Trim().ToUpperInvariant()
            if ($expectedHash -notmatch '^[0-9A-F]{64}$') {
                throw "SHA-256 verification failed: malformed SHA-256 digest '$expectedHash' for $artifact in SHA256SUMS.txt. Refusing to install unverified binary."
            }

            $actualHash = (Get-FileHash -Path $tempPath -Algorithm SHA256).Hash.ToUpperInvariant()
            if ($actualHash -ne $expectedHash) {
                throw "SHA-256 checksum mismatch for $artifact (expected $expectedHash, got $actualHash)."
            }

            Write-Host "✓ SHA-256 verified ($artifact): $actualHash" -ForegroundColor Green
        }

        Write-Host "✓ Download complete!" -ForegroundColor Green
        Write-Host "Launching Graphical Setup Wizard..." -ForegroundColor Cyan
        Start-Process -FilePath $tempPath -Wait
        Remove-Item -Path $tempDir -Recurse -Force -ErrorAction SilentlyContinue
        return
    } catch {
        Remove-Item -Path $tempDir -Recurse -Force -ErrorAction SilentlyContinue
        if ($_.Exception.Message -like "SHA-256*") {
            Write-Error $_.Exception.Message
            return
        }
        Write-Error ("Installation did not complete: $($_.Exception.Message). Refusing automatic unverified git clone fallback. Download from https://github.com/$repo/releases or re-run explicitly with -FromSource.")
        return
    }
}

# Explicit opt-in source installation path (-FromSource)
Write-Host "Explicit -FromSource requested: checking for local Git and Python runtime..." -ForegroundColor Cyan
if (-not ((Get-Command git -ErrorAction SilentlyContinue) -and (Get-Command python -ErrorAction SilentlyContinue))) {
    Write-Error "Both 'git' and 'python' must be available in PATH for -FromSource installation. Otherwise download the verified installer from https://github.com/$repo/releases"
    return
}

try {
    $appDir = $InstallDir
    Write-Host "Configuring isolated virtual environment at $InstallDir..." -ForegroundColor Yellow

    # Preserve any existing local Projects folder if a prior non-git directory exists
    $savedProjectsDir = $null
    if (-not (Test-Path (Join-Path $InstallDir ".git"))) {
        if (Test-Path $InstallDir) {
            $existingProjects = Join-Path $InstallDir "Projects"
            if (Test-Path $existingProjects) {
                $savedProjectsDir = "$InstallDir.projects.tmp.$(Get-Date -Format 'yyyyMMddHHmmss')"
                Move-Item -Path $existingProjects -Destination $savedProjectsDir -Force
            }
            $existingItems = @(Get-ChildItem -Path $InstallDir -Force -ErrorAction SilentlyContinue)
            if ($existingItems.Count -gt 0) {
                $timestamp = Get-Date -Format "yyyyMMddHHmmss"
                $backupDir = "$InstallDir.bak.$timestamp"
                Write-Host "Existing non-git installation detected at $InstallDir; moving aside to $backupDir..." -ForegroundColor Yellow
                Move-Item -Path $InstallDir -Destination $backupDir -Force
            } else {
                Remove-Item -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
        $parentDir = Split-Path -Parent $InstallDir
        if ($parentDir -and -not (Test-Path $parentDir)) {
            New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
        }
        git clone "https://github.com/$repo.git" $InstallDir
        Assert-NativeSuccess "git clone"
        if ($savedProjectsDir -and (Test-Path $savedProjectsDir)) {
            Move-Item -Path $savedProjectsDir -Destination (Join-Path $InstallDir "Projects") -Force
        }
    } else {
        Push-Location $InstallDir
        try {
            git symbolic-ref -q HEAD *> $null
            if ($LASTEXITCODE -eq 0) {
                git pull --ff-only
                Assert-NativeSuccess "git pull --ff-only"
            } else {
                $headRev = (git rev-parse --short HEAD 2>$null)
                Write-Host "Detached HEAD checkout preserved at $headRev."
            }
        } finally {
            Pop-Location
        }
    }

    $venvDir = Join-Path $InstallDir ".venv"
    python -m venv $venvDir
    Assert-NativeSuccess "python -m venv"

    $venvPython = Join-Path $venvDir "Scripts\python.exe"
    $venvPythonw = Join-Path $venvDir "Scripts\pythonw.exe"
    if (-not (Test-Path $venvPython)) {
        throw "Virtual environment interpreter not found at $venvPython."
    }

    & $venvPython -m pip install --upgrade pip
    Assert-NativeSuccess "pip install --upgrade pip"

    $lockPath = Join-Path $InstallDir "requirements.lock"
    $reqPath = Join-Path $InstallDir "requirements.txt"
    if (Test-Path $lockPath) {
        & $venvPython -m pip install -r $lockPath
        Assert-NativeSuccess "pip install -r requirements.lock"
    } else {
        & $venvPython -m pip install -r $reqPath
        Assert-NativeSuccess "pip install -r requirements.txt"
    }

    & $venvPython -m pip install --no-deps -e $InstallDir
    Assert-NativeSuccess "pip install --no-deps -e"

    # Ensure uninstall.ps1 is present in $InstallDir\uninstall.ps1
    $uninstallerPath = Join-Path $InstallDir "uninstall.ps1"
    if (-not (Test-Path $uninstallerPath)) {
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $uninstallScriptUrl -OutFile $uninstallerPath -UseBasicParsing -ErrorAction Stop
        } catch {
            Write-Host "Notice: Could not fetch uninstall.ps1 ($($_.Exception.Message))." -ForegroundColor Yellow
        }
    }

    # Create Desktop & Start Menu shortcuts (including Uninstall Multi-Writer.lnk)
    $launcherExe = if (Test-Path -LiteralPath $venvPythonw) { $venvPythonw } else { $venvPython }
    $runPy = Join-Path $InstallDir "run.py"
    $uninstallerGuiPy = Join-Path $InstallDir "uninstaller_gui.py"
    $iconPath = Join-Path $InstallDir "icon.ico"
    $docsDir = [Environment]::GetFolderPath('MyDocuments')
    if (-not $docsDir -or -not (Test-Path -LiteralPath $docsDir)) {
        $docsDir = $env:USERPROFILE
    }
    if (-not $NoShortcuts) {
        try {
            $wsh = New-Object -ComObject WScript.Shell
            $desktopDir = [Environment]::GetFolderPath('Desktop')
            if ($desktopDir -and (Test-Path -LiteralPath $desktopDir)) {
                $desktopLnk = Join-Path $desktopDir "Multi-Writer.lnk"
                $sc = $wsh.CreateShortcut($desktopLnk)
                $sc.TargetPath = $launcherExe
                $sc.Arguments = (Format-QuotedArg $runPy)
                $sc.WorkingDirectory = $docsDir
                if (Test-Path -LiteralPath $iconPath) {
                    $sc.IconLocation = "$iconPath,0"
                }
                $sc.Save()
            }

            $startMenuPrograms = [Environment]::GetFolderPath('Programs')
            if (-not $startMenuPrograms -and $env:APPDATA) {
                $startMenuPrograms = [System.IO.Path]::Combine($env:APPDATA, "Microsoft", "Windows", "Start Menu", "Programs")
            }
            if ($startMenuPrograms) {
                $menuFolder = Join-Path $startMenuPrograms "Multi-Writer"
                if (-not (Test-Path -LiteralPath $menuFolder)) {
                    New-Item -ItemType Directory -Path $menuFolder -Force | Out-Null
                }
                $menuLnk = Join-Path $menuFolder "Multi-Writer.lnk"
                $scMenu = $wsh.CreateShortcut($menuLnk)
                $scMenu.TargetPath = $launcherExe
                $scMenu.Arguments = (Format-QuotedArg $runPy)
                $scMenu.WorkingDirectory = $docsDir
                if (Test-Path -LiteralPath $iconPath) {
                    $scMenu.IconLocation = "$iconPath,0"
                }
                $scMenu.Save()

                if (Test-Path -LiteralPath $uninstallerGuiPy) {
                    $uninsLnk = Join-Path $menuFolder "Uninstall Multi-Writer.lnk"
                    $scUnins = $wsh.CreateShortcut($uninsLnk)
                    $scUnins.TargetPath = $launcherExe
                    $scUnins.Arguments = (Format-QuotedArg $uninstallerGuiPy) + " --target-dir " + (Format-QuotedArg $InstallDir)
                    $scUnins.WorkingDirectory = $docsDir
                    if (Test-Path -LiteralPath $iconPath) {
                        $scUnins.IconLocation = "$iconPath,0"
                    }
                    $scUnins.Save()
                } elseif (Test-Path -LiteralPath $uninstallerPath) {
                    $uninsLnk = Join-Path $menuFolder "Uninstall Multi-Writer.lnk"
                    $scUnins = $wsh.CreateShortcut($uninsLnk)
                    $scUnins.TargetPath = "powershell.exe"
                    $scUnins.Arguments = "-NoProfile -ExecutionPolicy Bypass -File " + (Format-QuotedArg $uninstallerPath)
                    $scUnins.WorkingDirectory = $docsDir
                    if (Test-Path -LiteralPath $iconPath) {
                        $scUnins.IconLocation = "$iconPath,0"
                    }
                    $scUnins.Save()
                }
            }
            Write-Host "✓ Created Desktop and Start Menu shortcuts!" -ForegroundColor Green
        } catch {
            Write-Host "Notice: Could not create shortcuts automatically ($($_.Exception.Message))." -ForegroundColor Yellow
        }
    }

    # Register clean per-user Windows Settings -> Installed Apps Uninstall entry
    # Points cleanly to uninstaller_gui.py when present, or uninstall.ps1 with safe quoting
    try {
        $uninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer"
        if (-not (Test-Path -LiteralPath $uninstallRegPath)) {
            New-Item -Path $uninstallRegPath -Force | Out-Null
        }
        $psUninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File " + (Format-QuotedArg $uninstallerPath)
        $uninstallCmd = if ((Test-Path -LiteralPath $uninstallerGuiPy) -and (Test-Path -LiteralPath $launcherExe)) {
            (Format-QuotedArg $launcherExe) + " " + (Format-QuotedArg $uninstallerGuiPy) + " --target-dir " + (Format-QuotedArg $InstallDir)
        } else {
            $psUninstallCmd
        }
        New-ItemProperty -Path $uninstallRegPath -Name "DisplayName" -Value "Multi-Writer" -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "DisplayVersion" -Value $appVersion -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "Publisher" -Value "Yonatan Ariel Wolberg" -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "DisplayIcon" -Value $iconPath -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "InstallLocation" -Value $InstallDir -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "NoModify" -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "NoRepair" -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "UninstallString" -Value $uninstallCmd -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $uninstallRegPath -Name "QuietUninstallString" -Value ($psUninstallCmd + " -Yes") -PropertyType String -Force | Out-Null
        Write-Host "✓ Registered Multi-Writer in Windows Settings -> Installed Apps!" -ForegroundColor Green
    } catch {
        Write-Host "Notice: Could not register Windows Uninstall entry ($($_.Exception.Message))." -ForegroundColor Yellow
    }

    Write-Host "✓ Configured in isolated .venv! Launching Multi-Writer..." -ForegroundColor Green
    Start-Process -FilePath $launcherExe -ArgumentList "`"$runPy`"" -WorkingDirectory $docsDir
} catch {
    Write-Error "Source installation failed: $($_.Exception.Message)"
    return
}
