# ==============================================================================
# Multi-Writer Automated Windows Installer
# Usage in PowerShell:
#   irm https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.ps1 | iex
# ==============================================================================

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "         Multi-Writer Automated Windows Installer         " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host ""

$repo = "Yonatan-Ariel-Wolberg/Multi-Writer"
$downloadUrl = "https://github.com/$repo/releases/latest/download/Multi-Writer-Setup.exe"
$tempPath = [System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), "Multi-Writer-Setup.exe")

Write-Host "Downloading Multi-Writer Graphical Setup Wizard..." -ForegroundColor Yellow
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $downloadUrl -OutFile $tempPath -UseBasicParsing -ErrorAction Stop
    Write-Host "✓ Download complete!" -ForegroundColor Green
    Write-Host "Launching Graphical Setup Wizard..." -ForegroundColor Cyan
    Start-Process -FilePath $tempPath
} catch {
    Write-Host "Notice: Direct binary asset not yet reachable." -ForegroundColor Yellow
    Write-Host "Checking for local Python runtime..." -ForegroundColor Cyan
    if ((Get-Command git -ErrorAction SilentlyContinue) -and (Get-Command python -ErrorAction SilentlyContinue)) {
        $appDir = [System.IO.Path]::Combine($env:LOCALAPPDATA, "Multi-Writer")
        Write-Host "Configuring local environment at $appDir..." -ForegroundColor Yellow
        if (-not (Test-Path $appDir)) {
            git clone "https://github.com/$repo.git" $appDir
        } else {
            Push-Location $appDir
            git pull
            Pop-Location
        }
        python -m pip install -r "$appDir\requirements.txt"
        Write-Host "✓ Configured! Launching Multi-Writer..." -ForegroundColor Green
        Start-Process python -ArgumentList "$appDir\run.py"
    } else {
        Write-Host "Navigating to repository releases portal..." -ForegroundColor Yellow
        Start-Process "https://github.com/$repo/releases"
    }
}
