# Copyist installer for Windows 10 and 11 (experimental).
#
#   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/azurebao/copyist/main/install.ps1 | iex"
#
# Installs Tesseract and Python with winget if they are missing, a private Python
# environment for Copyist in %LOCALAPPDATA%\Copyist, and Start menu and Desktop shortcuts.
$ErrorActionPreference = "Stop"
$Repo = if ($env:COPYIST_REPO) { $env:COPYIST_REPO } else { "https://github.com/azurebao/copyist" }
$Ref = if ($env:COPYIST_REF) { $env:COPYIST_REF } else { "main" }
$Package = if ($env:COPYIST_PACKAGE) { $env:COPYIST_PACKAGE } else { "$Repo/archive/refs/heads/$Ref.zip" }
$Home_ = Join-Path $env:LOCALAPPDATA "Copyist"

function Say($text) { Write-Host $text -ForegroundColor Cyan }
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }

Say "Installing Copyist"
if (-not (Have "winget")) { throw "winget is needed (Windows 10 2004 or later). Install 'App Installer' from the Microsoft Store, then run this again." }

$Tesseract = @("C:\Program Files\Tesseract-OCR\tesseract.exe", "C:\Program Files (x86)\Tesseract-OCR\tesseract.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Tesseract -and -not (Have "tesseract")) {
    Say "Installing Tesseract..."
    winget install --id UB-Mannheim.TesseractOCR -e --accept-source-agreements --accept-package-agreements
}

$Python = $null
foreach ($candidate in @("py", "python")) {
    if (Have $candidate) {
        $version = & $candidate -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
        if ($version -eq "True") { $Python = $candidate; break }
    }
}
if (-not $Python) {
    Say "Installing Python..."
    winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    $Python = if (Have "py") { "py" } else { "python" }
}

Say "Installing Copyist into $Home_ ..."
New-Item -ItemType Directory -Force -Path $Home_ | Out-Null
$Venv = Join-Path $Home_ "venv"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) { & $Python -m venv $Venv }
$VenvPython = Join-Path $Venv "Scripts\python.exe"
& $VenvPython -m pip install --quiet --upgrade pip
& $VenvPython -m pip install --quiet --upgrade $Package
$Exe = Join-Path $Venv "Scripts\copyist.exe"

$Shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
    $Link = $Shell.CreateShortcut((Join-Path $folder "Copyist.lnk"))
    $Link.TargetPath = $Exe
    $Link.WorkingDirectory = $env:USERPROFILE
    $Link.Description = "Copyist: photographs and scans to checked text"
    $Link.Save()
}

& $Exe doctor
Say "Done. Start Copyist from the Start menu or the Desktop icon; it opens in your web browser."
Say "Extra OCR languages: run the Tesseract installer again from https://github.com/UB-Mannheim/tesseract/wiki and tick the languages you need."
