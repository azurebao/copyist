# Copyist installer for Windows 10 and 11.
#
#   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/azurebao/copyist/main/install.ps1 | iex"
#
# Installs Tesseract and Python with winget if they are missing, a private Python
# environment for Copyist in %LOCALAPPDATA%\Copyist, and Start menu and Desktop shortcuts.
# Run it again to update. Nothing is installed for other users of the computer.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Repo = if ($env:COPYIST_REPO) { $env:COPYIST_REPO } else { "https://github.com/azurebao/copyist" }
$Ref = if ($env:COPYIST_REF) { $env:COPYIST_REF } else { "main" }
$Package = if ($env:COPYIST_PACKAGE) { $env:COPYIST_PACKAGE } else { "$Repo/archive/refs/heads/$Ref.zip" }
$Target = if ($env:COPYIST_HOME) { $env:COPYIST_HOME } else { Join-Path $env:LOCALAPPDATA "Copyist" }

function Say($text) { Write-Host $text -ForegroundColor Cyan }
function Have($name) { [bool](Get-Command $name -ErrorAction SilentlyContinue) }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)." } }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Find-Tesseract {
    if (Have "tesseract") { return (Get-Command tesseract).Source }
    foreach ($candidate in @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe",
                             "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe")) {
        if ($candidate -and (Test-Path $candidate)) { return $candidate }
    }
    return $null
}
function Find-Python {
    foreach ($candidate in @("py", "python", "python3")) {
        if (Have $candidate) {
            # The Microsoft Store placeholder "python.exe" prints nothing and fails; the version test catches it.
            $ok = & $candidate -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ok -eq "True") { return $candidate }
        }
    }
    return $null
}
function Need-Winget {
    if (-not (Have "winget")) {
        throw "winget is needed to install the missing parts. Install 'App Installer' from the Microsoft Store (or install Tesseract and Python 3.10+ yourself), then run this again."
    }
}

Say "Installing Copyist"

if (-not (Find-Tesseract)) {
    Need-Winget
    Say "Installing Tesseract..."
    winget install --id UB-Mannheim.TesseractOCR -e --silent --accept-source-agreements --accept-package-agreements
    Check "Installing Tesseract"
    Refresh-Path
}
$Tesseract = Find-Tesseract
if (-not $Tesseract) { throw "Tesseract was not found after installing it. Install it from https://github.com/UB-Mannheim/tesseract/wiki and run this again." }
Write-Host "  Tesseract: $Tesseract"

$Python = Find-Python
if (-not $Python) {
    Need-Winget
    Say "Installing Python..."
    winget install --id Python.Python.3.12 -e --silent --scope user --accept-source-agreements --accept-package-agreements
    Check "Installing Python"
    Refresh-Path
    $Python = Find-Python
    if (-not $Python) { throw "Python was installed but cannot be started yet. Close this window, open a new PowerShell window and run the installer again." }
}
Write-Host "  Python: $(& $Python --version)"

Say "Installing Copyist into $Target ..."
New-Item -ItemType Directory -Force -Path $Target | Out-Null
$Venv = Join-Path $Target "venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VenvPython)) { & $Python -m venv $Venv; Check "Creating the Python environment" }
& $VenvPython -m pip install --quiet --disable-pip-version-check --upgrade pip; Check "Updating pip"
& $VenvPython -m pip install --quiet --disable-pip-version-check --upgrade $Package; Check "Installing Copyist"
$Exe = Join-Path $Venv "Scripts\copyist.exe"
if (-not (Test-Path $Exe)) { throw "Copyist was installed but copyist.exe is missing." }

if (-not $env:COPYIST_NO_SHORTCUTS) {
    $Shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))) {
        if (-not $folder) { continue }
        $Link = $Shell.CreateShortcut((Join-Path $folder "Copyist.lnk"))
        $Link.TargetPath = $Exe
        $Link.WorkingDirectory = $env:USERPROFILE
        $Link.Description = "Copyist: photographs and scans to checked text"
        $Link.Save()
    }
}

& $Exe doctor
Say "Done. Start Copyist from the Start menu or the Desktop icon. It opens in your web browser; keep its window open while you work."
Say "To read other languages, open Settings in Copyist and use 'Add an OCR language'."
