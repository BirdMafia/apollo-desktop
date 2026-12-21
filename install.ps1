# Apollo setup for Windows.
# Run from the apollo-desktop folder:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# What it does:
#   1. Makes sure Python 3.11 or newer is installed
#   2. Creates a private Python environment in .venv and installs Apollo's packages
#   3. Downloads the small offline wake-word model (about 40 MB)
#   4. Adds Apollo to the Start menu, and to startup so it runs when you sign in
#   5. Asks for your Claude API key and tests it

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Repo

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Yellow }

# Runs a command like "py -3.12" or "python" with extra arguments.
function Invoke-Py($cmd, [string[]]$rest) {
    $parts = @($cmd.Split(" "))
    $args0 = @()
    if ($parts.Length -gt 1) { $args0 = $parts[1..($parts.Length - 1)] }
    & $parts[0] @($args0 + $rest)
}

# 1. Python ------------------------------------------------------------------
Step "Checking for Python 3.11+"
$Python = $null
foreach ($candidate in @("py -3.12", "py -3.13", "py -3.11", "python")) {
    try {
        $ver = Invoke-Py $candidate @("-c", "import sys; print('%d.%d' % sys.version_info[:2])") 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$ver -ge [version]"3.11") { $Python = $candidate; break }
    } catch {}
}
if (-not $Python) {
    Write-Host "Python 3.11+ not found. Installing Python 3.12 with winget..."
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
    $Python = "py -3.12"
}
Write-Host "Using $Python"

# 2. Environment and packages --------------------------------------------------
Step "Installing Apollo's packages (a few minutes the first time)"
if (-not (Test-Path ".venv")) { Invoke-Py $Python @("-m", "venv", ".venv") }
$Py = Join-Path $Repo ".venv\Scripts\python.exe"
$PyW = Join-Path $Repo ".venv\Scripts\pythonw.exe"
& $Py -m pip install --upgrade pip --quiet
& $Py -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) { throw "Package install failed." }

# 3. Wake word model ------------------------------------------------------------
Step "Downloading the wake word model"
$DataDir = Join-Path $env:APPDATA "Apollo"
$ModelDir = Join-Path $DataDir "models"
$ModelName = "vosk-model-small-en-us-0.15"
New-Item -ItemType Directory -Force -Path $ModelDir | Out-Null
if (-not (Test-Path (Join-Path $ModelDir $ModelName))) {
    $Zip = Join-Path $env:TEMP "$ModelName.zip"
    Invoke-WebRequest "https://alphacephei.com/vosk/models/$ModelName.zip" -OutFile $Zip
    Expand-Archive $Zip -DestinationPath $ModelDir -Force
    Remove-Item $Zip
} else {
    Write-Host "Already downloaded."
}

# 4. Shortcuts ---------------------------------------------------------------------
Step "Adding Apollo to the Start menu and startup"
$Shell = New-Object -ComObject WScript.Shell
$Targets = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Apollo.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Startup")) "Apollo.lnk")
)
foreach ($path in $Targets) {
    $lnk = $Shell.CreateShortcut($path)
    $lnk.TargetPath = $PyW
    $lnk.Arguments = "-m apollo"
    $lnk.WorkingDirectory = $Repo
    $lnk.Description = "Apollo voice assistant"
    $lnk.Save()
}
Write-Host "Done. To stop Apollo starting with Windows, delete Apollo from: shell:startup"

# 5. API key -----------------------------------------------------------------------
Step "Connecting to Claude"
& $Py -m apollo --check 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Apollo needs a Claude API key from the Console account that receives your Max plan's API credit."
    Write-Host "Create one at https://platform.claude.com/keys/api-keys"
    & $Py -m apollo --set-key
}
& $Py -m apollo --check

Step "All set"
Write-Host "Start Apollo from the Start menu, or run:  .venv\Scripts\python.exe -m apollo --window"
Write-Host "Then say 'Apollo' or press Ctrl+Alt+Space."
