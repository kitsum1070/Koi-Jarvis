# Runs one action on the current Windows media session and prints JSON.
# Used by openjarvis.tools.media_control; __ACTION__ is replaced with a value
# from PLAYER_ACTIONS, never with user text.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$action = '__ACTION__'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  [void]$task.Wait(5000)
  $task.Result
}
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$propsType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
function Describe($s) {
  $p = Await ($s.TryGetMediaPropertiesAsync()) $propsType
  $info = $s.GetPlaybackInfo()
  @{ app = "$($s.SourceAppUserModelId)"; title = "$($p.Title)"; artist = "$($p.Artist)"; status = "$($info.PlaybackStatus)" }
}
$sessions = @($mgr.GetSessions())
$target = $null
if ($action -ne 'play') {
  $target = $sessions | Where-Object { "$($_.GetPlaybackInfo().PlaybackStatus)" -eq 'Playing' } | Select-Object -First 1
}
if (-not $target) { $target = $mgr.GetCurrentSession() }
if (-not $target -and $sessions.Count -gt 0) { $target = $sessions[0] }
$out = @{ sessions = $sessions.Count }
if ($target) {
  $before = Describe $target
  $out.before = $before
  $ok = $true
  switch ($action) {
    'play'     { $ok = Await ($target.TryPlayAsync()) ([bool]) }
    'pause'    { $ok = Await ($target.TryPauseAsync()) ([bool]) }
    'toggle'   { $ok = Await ($target.TryTogglePlayPauseAsync()) ([bool]) }
    'next'     { $ok = Await ($target.TrySkipNextAsync()) ([bool]) }
    'previous' { $ok = Await ($target.TrySkipPreviousAsync()) ([bool]) }
    'stop'     { $ok = Await ($target.TryStopAsync()) ([bool]) }
  }
  $out.ok = [bool]$ok
  if ($action -ne 'status' -and $ok) {
    $deadline = (Get-Date).AddMilliseconds(2500)
    do {
      Start-Sleep -Milliseconds 200
      $after = Describe $target
      if ($action -eq 'next' -or $action -eq 'previous') { $changed = $after.title -ne $before.title }
      else { $changed = $after.status -ne $before.status }
    } until ($changed -or (Get-Date) -gt $deadline)
    $out.after = $after
  }
}
$out | ConvertTo-Json -Depth 4 -Compress
