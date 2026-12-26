<#
.SYNOPSIS
Installs everything Koi-Jarvis needs in this folder.

.DESCRIPTION
Run once after cloning, and again after pulling changes. Each run:

  1. checks that uv, Node.js 22.22 or later, Rust with the Visual Studio C++
     build tools, and Ollama are installed
  2. installs the Python packages into .venv and builds the Rust extension
  3. installs the dashboard's and the buddy's packages, and builds the buddy
  4. downloads the model
  5. writes config.toml on the first run and switches on the buddy's tools

Nothing outside this folder, the Python and npm caches, Ollama's models and
the Koi-Jarvis settings folder (~/.openjarvis) is changed. An existing
config.toml is kept as it is.

.PARAMETER Model
The Ollama model to download and set as the default on the first run.

.PARAMETER Extras
More optional extras from pyproject.toml to install, for example browser
(the Chrome automation IG Digest uses).

.PARAMETER SkipModel
Do not download the model. Ollama is then not required.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
#>
[CmdletBinding()]
param(
    [string]$Model = 'qwen3.5:9b',
    [string[]]$Extras = @(),
    [switch]$SkipModel
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Repo '.venv\Scripts\python.exe'
$Jarvis = Join-Path $Repo '.venv\Scripts\jarvis.exe'
# The dashboard's package.json requires this npm (engine-strict in frontend\.npmrc).
$DashboardNpm = 'npm@11.19.0'
$MinimumNode = [version]'22.22'
$OllamaUrl = 'http://127.0.0.1:11434/api/version'
$Vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$FilesInUseHint = 'If a file was in use, stop Jarvis (Quit Jarvis in the buddy''s tray menu) and run this script again.'

function Write-Step([string]$Text) {
    Write-Host ''
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Stop-Setup([string]$Text) {
    Write-Host ''
    Write-Host $Text -ForegroundColor Red
    exit 1
}

# Runs a program and stops the setup when it fails.
function Invoke-Native([string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory = $Repo, [string]$Hint = '') {
    Push-Location $WorkingDirectory
    try {
        & $FilePath @Arguments
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) {
        $message = "'$FilePath $($Arguments -join ' ')' failed with exit code $code."
        if ($Hint) { $message += " $Hint" }
        Stop-Setup $message
    }
}

function Find-Ollama {
    $command = Get-Command ollama -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $installed = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (Test-Path $installed) { return $installed }
    return $null
}

# rustup adds cargo to PATH for new windows only; find it in this one too.
function Find-Cargo {
    if (Get-Command cargo -ErrorAction SilentlyContinue) { return $true }
    $cargoBin = Join-Path $env:USERPROFILE '.cargo\bin'
    if (Test-Path (Join-Path $cargoBin 'cargo.exe')) {
        $env:PATH = "$cargoBin;$env:PATH"
        return $true
    }
    return $false
}

# The Rust extension links with the MSVC tools from Visual Studio or its Build Tools.
function Test-MsvcTools {
    if (-not (Test-Path $Vswhere)) { return $false }
    $found = & $Vswhere -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    return [bool]$found
}

function Test-Ollama {
    try {
        $response = Invoke-WebRequest -Uri $OllamaUrl -UseBasicParsing -TimeoutSec 3
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

# Installs a package folder's dependencies: a clean install the first time,
# an update of the existing folder after that (a clean install fails while the
# dashboard or the buddy is running, because Windows locks their files).
function Install-NodePackages([string]$Folder, [string[]]$Npm) {
    $verb = 'install'
    if (-not (Test-Path (Join-Path $Folder 'node_modules'))) { $verb = 'ci' }
    $program = $Npm[0]
    $arguments = @($Npm | Select-Object -Skip 1) + @($verb, '--no-audit', '--no-fund')
    Invoke-Native $program $arguments $Folder $FilesInUseHint
}

Write-Step 'Checking what is installed'
$missing = @()
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $missing += 'uv: winget install --id astral-sh.uv'
}
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) {
    $missing += 'Node.js 22.22 or later: winget install --id OpenJS.NodeJS.LTS'
} else {
    $nodeVersion = [version]((& node --version).TrimStart('v'))
    if ($nodeVersion -lt $MinimumNode) {
        $missing += "Node.js 22.22 or later (found $nodeVersion): winget upgrade --id OpenJS.NodeJS.LTS"
    }
}
if (-not (Find-Cargo)) {
    $missing += 'Rust: winget install --id Rustlang.Rustup'
}
if (-not (Test-MsvcTools)) {
    $missing += 'Visual Studio C++ build tools: winget install --id Microsoft.VisualStudio.2022.BuildTools --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"'
}
$ollama = $null
if (-not $SkipModel) {
    $ollama = Find-Ollama
    if (-not $ollama) { $missing += 'Ollama: winget install --id Ollama.Ollama' }
}
if ($missing.Count -gt 0) {
    Write-Host 'Install these first, open a new PowerShell window and run this script again:' -ForegroundColor Yellow
    foreach ($item in $missing) { Write-Host "  $item" }
    exit 1
}
Write-Host 'Everything needed is installed.'

Write-Step 'Installing the Python packages into .venv'
# --inexact keeps extras that were added by hand on an earlier run.
# desktop-native builds the Rust extension, which takes a few minutes the first time.
$sync = @('sync', '--inexact', '--group', 'desktop-native', '--extra', 'desktop', '--extra', 'lyrics', '--extra', 'voiceclip', '--extra', 'memory-pdf', '--extra', 'channel-telegram')
foreach ($extra in $Extras) { $sync += @('--extra', $extra) }
Invoke-Native 'uv' $sync $Repo $FilesInUseHint

# npm.cmd and npx.cmd, not the .ps1 versions: those re-read the calling line
# and get the variable names instead of the arguments.
Write-Step 'Installing the dashboard packages'
Install-NodePackages (Join-Path $Repo 'frontend') @('npx.cmd', '-y', $DashboardNpm)

Write-Step 'Installing and building the desktop buddy'
$buddy = Join-Path $Repo 'apps\desktop-buddy'
Install-NodePackages $buddy @('npm.cmd')
Invoke-Native 'npm.cmd' @('run', 'build') $buddy $FilesInUseHint

if (-not $SkipModel) {
    Write-Step "Downloading $Model"
    if (-not (Test-Ollama)) {
        Write-Host 'Starting Ollama.'
        Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
        $deadline = (Get-Date).AddSeconds(30)
        while (-not (Test-Ollama) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
        if (-not (Test-Ollama)) { Stop-Setup 'Ollama did not start. Open the Ollama app, then run this script again.' }
    }
    Invoke-Native $ollama @('pull', $Model)
}

Write-Step 'Settings'
# -I keeps files in the current folder from shadowing Python's own modules.
$configPath = & $Python -I -c 'from openjarvis.core.paths import get_config_path; print(get_config_path())'
if ($LASTEXITCODE -ne 0 -or -not $configPath) { Stop-Setup 'Could not find the settings folder; see the error above.' }
$configPath = "$configPath".Trim()
if (Test-Path $configPath) {
    Write-Host "Keeping your settings in $configPath."
} else {
    Invoke-Native $Jarvis @('init', '--engine', 'ollama', '--no-download', '--no-scan', '--no-analytics')
    # init picks a model from the hardware; use the one downloaded above.
    # 127.0.0.1 rather than localhost: Windows tries localhost as IPv6 first,
    # Ollama only listens on IPv4, and each new connection then waits 2 s.
    # The personal security profile redacts secrets and keeps the server on 127.0.0.1.
    # No double quotes in the code: Windows PowerShell 5.1 does not escape
    # them when it passes an argument to a program.
    $setModel = 'import pathlib, sys, tomlkit; path = pathlib.Path(sys.argv[1]); doc = tomlkit.parse(path.read_text(encoding=''utf-8'')); doc.setdefault(''intelligence'', tomlkit.table())[''default_model''] = sys.argv[2]; doc.setdefault(''engine'', tomlkit.table()).setdefault(''ollama'', tomlkit.table())[''host''] = ''http://127.0.0.1:11434''; doc.setdefault(''security'', tomlkit.table()).setdefault(''profile'', ''personal''); path.write_text(tomlkit.dumps(doc), encoding=''utf-8'')'
    Invoke-Native $Python @('-I', '-c', $setModel, $configPath, $Model)
    Write-Host "Wrote $configPath with $Model as the model."
}
Invoke-Native $Jarvis @('buddy', 'enable-tools')

Write-Host ''
Write-Host 'Koi-Jarvis is ready.' -ForegroundColor Green
Write-Host 'Start the server and dashboard:   .\.venv\Scripts\jarvis.exe gui'
Write-Host 'Start the buddy (second window):  .\.venv\Scripts\jarvis.exe buddy'
Write-Host 'Or add a Jarvis shortcut that starts everything:'
Write-Host '  powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-shortcuts.ps1'
