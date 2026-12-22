# ==============================================================================
# Multi-Writer Automated Windows Installer (Rootless, Fail-Closed SHA-256)
# Usage in PowerShell:
#   irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
# Optional override (NOT recommended):
#   .\install.ps1 -SkipChecksum
# ==============================================================================
param(
    [switch]$SkipChecksum
)

$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "         Multi-Writer Automated Windows Installer         " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

$repo = "Yonatan-Ariel-Wolberg/Multi-Writer"
$appVersion = "1.3.1"
$artifact = "Multi-Writer-Setup.exe"
$downloadUrl = "https://github.com/$repo/releases/latest/download/$artifact"
$sumsUrl = "https://github.com/$repo/releases/latest/download/SHA256SUMS.txt"
$uninstallScriptUrl = "https://yonatan-ariel-wolberg.github.io/Multi-Writer/uninstall.ps1"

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
} catch {
    Remove-Item -Path $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    if ($_.Exception.Message -like "SHA-256*") {
        Write-Error $_.Exception.Message
        exit 1
    }
    Write-Host "Notice: Direct binary asset not yet reachable ($($_.Exception.Message))." -ForegroundColor Yellow
    Write-Host "Checking for local Git and Python runtime..." -ForegroundColor Cyan
    if ((Get-Command git -ErrorAction SilentlyContinue) -and (Get-Command python -ErrorAction SilentlyContinue)) {
        $InstallDir = [System.IO.Path]::Combine($env:LOCALAPPDATA, "Multi-Writer")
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
            if ($savedProjectsDir -and (Test-Path $savedProjectsDir)) {
                Move-Item -Path $savedProjectsDir -Destination (Join-Path $InstallDir "Projects") -Force
            }
        } else {
            Push-Location $InstallDir
            try {
                git pull --ff-only
            } finally {
                Pop-Location
            }
        }

        $venvDir = Join-Path $InstallDir ".venv"
        python -m venv $venvDir
        $venvPython = Join-Path $venvDir "Scripts\python.exe"
        $venvPythonw = Join-Path $venvDir "Scripts\pythonw.exe"
        & $venvPython -m pip install --upgrade pip
        & $venvPython -m pip install -r (Join-Path $InstallDir "requirements.txt")
        & $venvPython -m pip install -e $InstallDir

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
        $launcherExe = if (Test-Path $venvPythonw) { $venvPythonw } else { $venvPython }
        $runPy = Join-Path $InstallDir "run.py"
        $iconPath = Join-Path $InstallDir "icon.ico"
        $docsDir = [Environment]::GetFolderPath('MyDocuments')
        if (-not $docsDir -or -not (Test-Path $docsDir)) {
            $docsDir = $env:USERPROFILE
        }
        try {
            $wsh = New-Object -ComObject WScript.Shell
            $desktopDir = [Environment]::GetFolderPath('Desktop')
            if ($desktopDir -and (Test-Path $desktopDir)) {
                $desktopLnk = Join-Path $desktopDir "Multi-Writer.lnk"
                $sc = $wsh.CreateShortcut($desktopLnk)
                $sc.TargetPath = $launcherExe
                $sc.Arguments = "`"$runPy`""
                $sc.WorkingDirectory = $docsDir
                if (Test-Path $iconPath) {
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
                if (-not (Test-Path $menuFolder)) {
                    New-Item -ItemType Directory -Path $menuFolder -Force | Out-Null
                }
                $menuLnk = Join-Path $menuFolder "Multi-Writer.lnk"
                $scMenu = $wsh.CreateShortcut($menuLnk)
                $scMenu.TargetPath = $launcherExe
                $scMenu.Arguments = "`"$runPy`""
                $scMenu.WorkingDirectory = $docsDir
                if (Test-Path $iconPath) {
                    $scMenu.IconLocation = "$iconPath,0"
                }
                $scMenu.Save()

                if (Test-Path $uninstallerPath) {
                    $uninsLnk = Join-Path $menuFolder "Uninstall Multi-Writer.lnk"
                    $scUnins = $wsh.CreateShortcut($uninsLnk)
                    $scUnins.TargetPath = "powershell.exe"
                    $scUnins.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$uninstallerPath`""
                    $scUnins.WorkingDirectory = $docsDir
                    if (Test-Path $iconPath) {
                        $scUnins.IconLocation = "$iconPath,0"
                    }
                    $scUnins.Save()
                }
            }
            Write-Host "✓ Created Desktop and Start Menu shortcuts!" -ForegroundColor Green
        } catch {
            Write-Host "Notice: Could not create shortcuts automatically ($($_.Exception.Message))." -ForegroundColor Yellow
        }

        # Register clean per-user Windows Settings -> Installed Apps Uninstall entry
        try {
            $uninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Multi-Writer"
            if (-not (Test-Path $uninstallRegPath)) {
                New-Item -Path $uninstallRegPath -Force | Out-Null
            }
            $uninstallCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstallerPath`""
            New-ItemProperty -Path $uninstallRegPath -Name "DisplayName" -Value "Multi-Writer" -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "DisplayVersion" -Value $appVersion -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "Publisher" -Value "Yonatan Ariel Wolberg" -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "DisplayIcon" -Value $iconPath -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "InstallLocation" -Value $InstallDir -PropertyType String -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "NoModify" -Value 1 -PropertyType DWord -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "NoRepair" -Value 1 -PropertyType DWord -Force | Out-Null
            New-ItemProperty -Path $uninstallRegPath -Name "UninstallString" -Value $uninstallCmd -PropertyType String -Force | Out-Null
            Write-Host "✓ Registered Multi-Writer in Windows Settings -> Installed Apps!" -ForegroundColor Green
        } catch {
            Write-Host "Notice: Could not register Windows Uninstall entry ($($_.Exception.Message))." -ForegroundColor Yellow
        }

        Write-Host "✓ Configured in isolated .venv! Launching Multi-Writer..." -ForegroundColor Green
        Start-Process -FilePath $launcherExe -ArgumentList "`"$runPy`"" -WorkingDirectory $docsDir
    } else {
        Write-Host "Navigating to repository releases portal..." -ForegroundColor Yellow
        Start-Process "https://github.com/$repo/releases"
    }
}
