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
    Invoke-WebRequest -Uri $downloadUrl -OutFile $tempPath -UseBasicParsing
    Write-Host "✓ Download complete!" -ForegroundColor Green
    Write-Host "Launching Graphical Setup Wizard..." -ForegroundColor Cyan
    Start-Process -FilePath $tempPath
} catch {
    Write-Host "Notice: Release asset not reachable via direct link. Launching browser download..." -ForegroundColor Yellow
    Start-Process "https://github.com/$repo/releases"
}
