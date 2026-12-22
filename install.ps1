# ==============================================================================
# Multi-Writer Automated Windows Installer
# Usage in PowerShell:
#   irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
# ==============================================================================
$ErrorActionPreference = "Stop"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "         Multi-Writer Automated Windows Installer         " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

$repo = "Yonatan-Ariel-Wolberg/Multi-Writer"
$artifact = "Multi-Writer-Setup.exe"
$downloadUrl = "https://github.com/$repo/releases/latest/download/$artifact"
$sumsUrl = "https://github.com/$repo/releases/latest/download/SHA256SUMS.txt"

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

    # Verify SHA-256 checksum if SHA256SUMS.txt is published for this release
    try {
        Invoke-WebRequest -Uri $sumsUrl -OutFile $sumsPath -UseBasicParsing -ErrorAction Stop
        $match = Select-String -Path $sumsPath -Pattern ("\s" + [Regex]::Escape($artifact) + "$") | Select-Object -First 1
        if ($match) {
            $expectedHash = ($match.Line -split "\s+")[0].Trim().ToUpperInvariant()
            $actualHash = (Get-FileHash -Path $tempPath -Algorithm SHA256).Hash.ToUpperInvariant()
            if ($actualHash -ne $expectedHash) {
                throw "SHA-256 checksum mismatch for $artifact (expected $expectedHash, got $actualHash)."
            }
            Write-Host "✓ SHA-256 checksum verified!" -ForegroundColor Green
        }
    } catch {
        if ($_.Exception.Message -like "SHA-256 checksum mismatch*") {
            throw
        }
        Write-Host "Notice: SHA256SUMS.txt unavailable for this release; skipping checksum verification." -ForegroundColor Yellow
    }

    Write-Host "✓ Download complete!" -ForegroundColor Green
    Write-Host "Launching Graphical Setup Wizard..." -ForegroundColor Cyan
    Start-Process -FilePath $tempPath -Wait
    Remove-Item -Path $tempDir -Recurse -Force -ErrorAction SilentlyContinue
} catch {
    Remove-Item -Path $tempDir -Recurse -Force -ErrorAction SilentlyContinue
    if ($_.Exception.Message -like "SHA-256 checksum mismatch*") {
        Write-Error $_.Exception.Message
        exit 1
    }
    Write-Host "Notice: Direct binary asset not yet reachable ($($_.Exception.Message))." -ForegroundColor Yellow
    Write-Host "Checking for local Git and Python runtime..." -ForegroundColor Cyan
    if ((Get-Command git -ErrorAction SilentlyContinue) -and (Get-Command python -ErrorAction SilentlyContinue)) {
        $appDir = [System.IO.Path]::Combine($env:LOCALAPPDATA, "Programs", "Multi-Writer")
        Write-Host "Configuring isolated virtual environment at $appDir..." -ForegroundColor Yellow
        if (-not (Test-Path (Join-Path $appDir ".git"))) {
            git clone "https://github.com/$repo.git" $appDir
        } else {
            Push-Location $appDir
            try {
                git pull --ff-only
            } finally {
                Pop-Location
            }
        }
        $venvDir = Join-Path $appDir ".venv"
        python -m venv $venvDir
        $venvPython = Join-Path $venvDir "Scripts\python.exe"
        & $venvPython -m pip install --upgrade pip
        & $venvPython -m pip install -r (Join-Path $appDir "requirements.txt")
        & $venvPython -m pip install -e $appDir
        Write-Host "✓ Configured in isolated .venv! Launching Multi-Writer..." -ForegroundColor Green
        Start-Process -FilePath $venvPython -ArgumentList (Join-Path $appDir "run.py")
    } else {
        Write-Host "Navigating to repository releases portal..." -ForegroundColor Yellow
        Start-Process "https://github.com/$repo/releases"
    }
}
