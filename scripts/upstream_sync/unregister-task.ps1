<#
.SYNOPSIS
Removes the weekly upstream sync task created by register-task.ps1.

.DESCRIPTION
Only the scheduled task is removed. State, config and reports in
%USERPROFILE%\.openjarvis\upstream-sync are left in place.
#>
param(
    [string]$TaskName = "OpenJarvis upstream sync"
)

$ErrorActionPreference = "Stop"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "No task named '$TaskName' is registered."
    return
}
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Removed '$TaskName'."
