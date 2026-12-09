# Local Windows build that mirrors .github/workflows/build.yml.
#
# Usage (from the repository root):
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build-windows.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build-windows.ps1 -SkipTests
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build-windows.ps1 -Installer
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build-windows.ps1 -Installer -Version 0.3.0
#
# Outputs:
#   dist\embi\embi.exe          PyInstaller onedir bundle
#   output\embi-setup-<v>.exe   Inno Setup installer (only with -Installer)

[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$Installer,
    [string]$Version,
    [switch]$RefreshFfmpeg
)

$ErrorActionPreference = "Stop"

$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Push-Location $root
try {
    $toolsDir = Join-Path $root "build\tools"
    New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null

    function Invoke-Checked([scriptblock]$Command, [string]$Label) {
        & $Command
        if ($LASTEXITCODE -ne 0) { throw "$Label a Ã©chouÃ© (code $LASTEXITCODE)" }
    }

    # 1. Dependencies (equivalent of "Installer Python et les dÃ©pendances")
    Write-Host "==> uv sync" -ForegroundColor Cyan
    Invoke-Checked { uv sync } "uv sync"

    # 2. Lint and tests (skipped by -SkipTests)
    if (-not $SkipTests) {
        Write-Host "==> ruff check" -ForegroundColor Cyan
        Invoke-Checked { uv run ruff check src tests } "ruff"
        Write-Host "==> pytest" -ForegroundColor Cyan
        Invoke-Checked { uv run pytest --tb=short -q } "pytest"
    }

    # 3. FFmpeg / FFprobe (downloaded once, reused afterwards)
    $ffmpegExe = Join-Path $toolsDir "ffmpeg.exe"
    $ffprobeExe = Join-Path $toolsDir "ffprobe.exe"
    if ($RefreshFfmpeg -or -not (Test-Path $ffmpegExe) -or -not (Test-Path $ffprobeExe)) {
        Write-Host "==> TÃ©lÃ©chargement de FFmpeg" -ForegroundColor Cyan
        $zip = Join-Path $toolsDir "ffmpeg.zip"
        $extract = Join-Path $toolsDir "ffmpeg_temp"
        Invoke-WebRequest -Uri "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $zip
        if (Test-Path $extract) { Remove-Item -Recurse -Force $extract }
        Expand-Archive -Path $zip -DestinationPath $extract -Force
        $ff = Get-ChildItem -Path $extract -Filter "ffmpeg.exe" -Recurse | Select-Object -First 1
        $fp = Get-ChildItem -Path $extract -Filter "ffprobe.exe" -Recurse | Select-Object -First 1
        Copy-Item $ff.FullName -Destination $ffmpegExe -Force
        Copy-Item $fp.FullName -Destination $ffprobeExe -Force
        Remove-Item -Recurse -Force $extract
        Remove-Item -Force $zip
    } else {
        Write-Host "==> FFmpeg dÃ©jÃ  prÃ©sent (utiliser -RefreshFfmpeg pour le retÃ©lÃ©charger)" -ForegroundColor DarkGray
    }

    # 4. PyInstaller (same arguments as the CI, paths adapted for the local tools folder)
    Write-Host "==> PyInstaller (onedir)" -ForegroundColor Cyan
    if (Test-Path "dist\embi") { Remove-Item -Recurse -Force "dist\embi" }
    Invoke-Checked {
        uv run pyinstaller `
            --onedir `
            --console `
            --name "embi" `
            --icon "app-icon.ico" `
            --version-file "version_info.txt" `
            --paths "src" `
            --add-data "src/embi/tui/styles.tcss;embi/tui" `
            --collect-all "curl_cffi" `
            --collect-all "textual" `
            --add-binary "$ffmpegExe;." `
            --add-binary "$ffprobeExe;." `
            src/embi/main.py
    } "PyInstaller"
    # PyInstaller writes embi.spec at the repository root; it is a generated artifact.
    Remove-Item -Force "embi.spec" -ErrorAction SilentlyContinue

    # 5. Smoke test of the generated executable
    Write-Host "==> VÃ©rification de dist\embi\embi.exe" -ForegroundColor Cyan
    Invoke-Checked { & "dist\embi\embi.exe" --help | Out-Null } "embi.exe --help"
    Write-Host "Bundle prÃªt : dist\embi\embi.exe" -ForegroundColor Green

    # 6. Inno Setup installer (optional)
    if ($Installer) {
        if (-not $Version) {
            $Version = (Select-String -Path "pyproject.toml" -Pattern '^version\s*=\s*"(.+)"').Matches[0].Groups[1].Value
        }
        $Version = $Version -replace '^v', ''

        $iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
        if (-not (Test-Path $iscc)) {
            throw "ISCC.exe introuvable ($iscc). Installer Inno Setup 6 : https://jrsoftware.org/isdl.php"
        }
        Write-Host "==> Inno Setup (version $Version)" -ForegroundColor Cyan
        Invoke-Checked { & $iscc "/DMyAppVersion=$Version" "installer\embi.iss" } "ISCC"
        Write-Host "Installateur prÃªt : output\embi-setup-$Version.exe" -ForegroundColor Green
    }
}
finally {
    Pop-Location
}

