# Prints every Windows media session as one JSON line, four times a second.
# Used by openjarvis.media.now_playing when pywinrt is not installed. Read
# only: it never plays, pauses or skips anything. Times are in seconds, the
# last update time in Unix milliseconds.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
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
$epoch = [DateTimeOffset]::FromUnixTimeMilliseconds(0)
while ($true) {
  $current = $mgr.GetCurrentSession()
  $currentId = if ($current) { "$($current.SourceAppUserModelId)" } else { '' }
  $rows = @()
  foreach ($s in @($mgr.GetSessions())) {
    try {
      $p = Await ($s.TryGetMediaPropertiesAsync()) $propsType
      $info = $s.GetPlaybackInfo()
      $tl = $s.GetTimelineProperties()
      $rate = $info.PlaybackRate
      $type = $info.PlaybackType
      $rows += @{
        app = "$($s.SourceAppUserModelId)"
        title = "$($p.Title)"
        artist = "$($p.Artist)"
        album = "$($p.AlbumTitle)"
        status = [int]$info.PlaybackStatus
        rate = if ($rate) { [double]$rate } else { 1.0 }
        type = if ($type) { [int]$type } else { 0 }
        pos = $tl.Position.TotalSeconds
        start = $tl.StartTime.TotalSeconds
        end = $tl.EndTime.TotalSeconds
        updated = [int64]($tl.LastUpdatedTime - $epoch).TotalMilliseconds
        current = ("$($s.SourceAppUserModelId)" -eq $currentId)
      }
    } catch {
      continue
    }
  }
  ConvertTo-Json -InputObject @($rows) -Depth 3 -Compress
  [Console]::Out.Flush()
  Start-Sleep -Milliseconds 250
}
