<#
.SYNOPSIS
Registers a weekly Windows Task Scheduler task that runs the upstream sync.

.DESCRIPTION
The task runs scripts\upstream_sync\sync.py with the repository's virtual
environment Python, as the current user, only while that user is signed in.
When the repository folder has no .venv (for example a git worktree), the
.venv of another worktree of the same repository is used.
It also runs on battery power and starts as soon as possible after a missed
run. Reports are written to %USERPROFILE%\.openjarvis\upstream-sync\reports.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\upstream_sync\register-task.ps1

.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\upstream_sync\register-task.ps1 -Day Saturday -Time 09:30 -ExtraArguments "--dry-run"
#>
param(
    [string]$RepoPath = "",
    [string]$VenvPath = "",
    [string]$TaskName = "OpenJarvis upstream sync",
    [ValidateSet("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")]
    [string]$Day = "Sunday",
    [string]$Time = "10:00",
    [string]$ExtraArguments = "",
    [switch]$ShowConsole
)

$ErrorActionPreference = "Stop"

if ($RepoPath -eq "") {
    $RepoPath = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
$RepoPath = (Resolve-Path $RepoPath).Path

if ($VenvPath -eq "") {
    $folders = @($RepoPath)
    $folders += git -C $RepoPath worktree list --porcelain |
        Where-Object { $_ -like "worktree *" } |
        ForEach-Object { $_.Substring(9) }
    foreach ($folder in $folders) {
        $candidate = Join-Path $folder ".venv"
        if (Test-Path -LiteralPath (Join-Path $candidate "Scripts\python.exe")) {
            $VenvPath = $candidate
            break
        }
    }
    if ($VenvPath -eq "") {
        throw "No .venv was found in $RepoPath or its other git worktrees. Create the virtual environment first, or pass -VenvPath."
    }
}

if ($ShowConsole) {
    $python = Join-Path $VenvPath "Scripts\python.exe"
} else {
    # pythonw.exe runs without opening a console window.
    $python = Join-Path $VenvPath "Scripts\pythonw.exe"
}
$script = Join-Path $RepoPath "scripts\upstream_sync\sync.py"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python was not found at $python. Create the virtual environment first."
}
if (-not (Test-Path -LiteralPath $script)) {
    throw "The sync script was not found at $script."
}

$arguments = '"' + $script + '"'
if ($ExtraArguments -ne "") {
    $arguments = $arguments + " " + $ExtraArguments
}

$at = [datetime]::ParseExact($Time, "HH:mm", [System.Globalization.CultureInfo]::InvariantCulture)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $RepoPath
$trigger = New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek $Day -At $at
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "Weekly review of upstream OpenJarvis commits for $RepoPath. Reports: $env:USERPROFILE\.openjarvis\upstream-sync\reports" `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Force | Out-Null

Write-Host "Registered '$TaskName': every $Day at $Time, running $python $arguments"
Write-Host "Run it now with: Start-ScheduledTask -TaskName '$TaskName'"
