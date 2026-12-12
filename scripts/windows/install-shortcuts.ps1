<#
.SYNOPSIS
Adds a Jarvis shortcut that starts the server, the dashboard and the buddy.

.DESCRIPTION
The shortcut runs jarvis-launcher.vbs from this folder. It goes in the Start
menu, and optionally on the desktop and in the sign-in startup folder. Running
the script again updates the shortcuts in place, for example after the
repository has moved.

.PARAMETER Desktop
Also put the shortcut on the desktop.

.PARAMETER StartAtSignIn
Also start Jarvis when you sign in to Windows.

.PARAMETER IconPath
An .ico file for the shortcuts. Defaults to koi.ico next to this script.

.PARAMETER Remove
Delete the Jarvis shortcuts that point at this launcher instead.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-shortcuts.ps1 -Desktop -StartAtSignIn
#>
[CmdletBinding()]
param(
    [switch]$Desktop,
    [switch]$StartAtSignIn,
    [string]$IconPath = (Join-Path $PSScriptRoot 'koi.ico'),
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Launcher = Join-Path $PSScriptRoot 'jarvis-launcher.vbs'
$WScript = Join-Path $env:SystemRoot 'System32\wscript.exe'
$Programs = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$Places = [ordered]@{
    'Start menu' = Join-Path $Programs 'Jarvis.lnk'
    'Desktop' = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'
    'Sign-in' = Join-Path $Programs 'Startup\Jarvis.lnk'
}
$shell = New-Object -ComObject WScript.Shell

if ($Remove) {
    foreach ($place in $Places.Keys) {
        $path = $Places[$place]
        if ((Test-Path $path) -and ($shell.CreateShortcut($path).Arguments -like "*$Launcher*")) {
            Remove-Item -Path $path -Force
            Write-Host "Removed the $place shortcut."
        }
    }
    exit 0
}

if (-not (Test-Path (Join-Path $Repo '.venv\Scripts\jarvis.exe'))) {
    Write-Host 'Run scripts\setup.ps1 first; the shortcut needs .venv\Scripts\jarvis.exe.' -ForegroundColor Yellow
    exit 1
}
if (-not (Test-Path $IconPath)) {
    Write-Host "Icon not found: $IconPath" -ForegroundColor Red
    exit 1
}
$IconPath = (Resolve-Path $IconPath).Path

$wanted = @('Start menu')
if ($Desktop) { $wanted += 'Desktop' }
if ($StartAtSignIn) { $wanted += 'Sign-in' }
foreach ($place in $wanted) {
    $path = $Places[$place]
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $WScript
    $link.Arguments = "`"$Launcher`" all"
    $link.WorkingDirectory = $Repo
    $link.IconLocation = "$IconPath,0"
    $link.Description = 'Start Koi-Jarvis'
    $link.Save()
    Write-Host "$place shortcut: $path"
}
