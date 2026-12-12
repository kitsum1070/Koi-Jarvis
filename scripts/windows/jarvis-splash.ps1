# Small "Opening Jarvis" window. jarvis-launcher.vbs shows it as soon as the
# Jarvis shortcut is clicked, and jarvis-launcher.ps1 keeps it up to date
# through the status file:
#
#   line 1   "starting" or "failed"
#   line 2   optional: what the launcher is doing now, shown under the title
#
# The window closes itself when the status file is deleted. After "failed" it
# shows an error for a while before closing. Only one copy runs at a time.
#
# The icon is icon.ico in the launcher's state folder (next to the status
# file) when there is one, otherwise koi.ico next to this script.

param([Parameter(Mandatory = $true)][string]$StatusFile)

$mutex = New-Object System.Threading.Mutex($false, 'Local\OpenJarvisSplash')
try { $owned = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
if (-not $owned) { $mutex.Dispose(); exit }

# Everything was already open and the launcher finished first: show nothing.
if (-not (Test-Path $StatusFile)) { $mutex.ReleaseMutex(); $mutex.Dispose(); exit }

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type -Namespace OpenJarvisSplash -Name Native -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'
[void][OpenJarvisSplash.Native]::SetProcessDPIAware()
[System.Windows.Forms.Application]::EnableVisualStyles()

$iconPath = Join-Path (Split-Path -Parent $StatusFile) 'icon.ico'
if (-not (Test-Path $iconPath)) { $iconPath = Join-Path $PSScriptRoot 'koi.ico' }
$background = [System.Drawing.Color]::FromArgb(22, 22, 24)
$muted = [System.Drawing.Color]::FromArgb(170, 170, 178)
$defaultDetail = "Checking what is already running$([char]0x2026)"

# Picks the smallest image of at least 48 px from the .ico. Large entries are
# usually stored as PNG, which Icon.ToBitmap() cannot decode, so read those
# directly.
function Get-IconImage([string]$Path) {
    $bytes = [System.IO.File]::ReadAllBytes($Path)
    $count = [BitConverter]::ToUInt16($bytes, 4)
    $best = $null
    for ($i = 0; $i -lt $count; $i++) {
        $entry = 6 + 16 * $i
        $size = [int]$bytes[$entry]
        if ($size -eq 0) { $size = 256 }
        if ($size -ge 48 -and ($null -eq $best -or $size -lt $best.Size)) {
            $best = @{
                Size = $size
                Length = [BitConverter]::ToInt32($bytes, $entry + 8)
                Offset = [BitConverter]::ToInt32($bytes, $entry + 12)
            }
        }
    }
    if ($null -ne $best -and $bytes[$best.Offset] -eq 0x89 -and $bytes[$best.Offset + 1] -eq 0x50) {
        $stream = New-Object System.IO.MemoryStream($bytes, $best.Offset, $best.Length)
        return [System.Drawing.Image]::FromStream($stream)
    }
    return (New-Object System.Drawing.Icon($Path, 48, 48)).ToBitmap()
}

# Returns @{ State = 'starting' | 'failed' | $null; Detail = text or $null }.
function Read-Status {
    $lines = @(Get-Content -ErrorAction SilentlyContinue $StatusFile)
    $state = $null
    $detail = $null
    if ($lines.Count -gt 0 -and $lines[0]) { $state = $lines[0].Trim() }
    if ($lines.Count -gt 1 -and $lines[1]) { $detail = $lines[1].Trim() }
    return @{ State = $state; Detail = $detail }
}

# Laid out at 96 DPI and scaled to the display by AutoScaleMode Dpi.
$form = New-Object System.Windows.Forms.Form
$form.SuspendLayout()
$form.AutoScaleDimensions = New-Object System.Drawing.SizeF(96, 96)
$form.AutoScaleMode = 'Dpi'
$form.FormBorderStyle = 'None'
$form.StartPosition = 'CenterScreen'
$form.ShowInTaskbar = $false
$form.TopMost = $true
$form.BackColor = $background
$form.ClientSize = New-Object System.Drawing.Size(420, 120)
$form.Text = 'Opening Jarvis'

if (Test-Path $iconPath) {
    $picture = New-Object System.Windows.Forms.PictureBox
    $picture.Image = Get-IconImage $iconPath
    $picture.SizeMode = 'Zoom'
    $picture.Location = New-Object System.Drawing.Point(24, 32)
    $picture.Size = New-Object System.Drawing.Size(48, 48)
    $form.Controls.Add($picture)
}

$title = New-Object System.Windows.Forms.Label
$title.Text = "Opening Jarvis$([char]0x2026)"
$title.ForeColor = [System.Drawing.Color]::White
$title.Font = New-Object System.Drawing.Font('Segoe UI Semibold', 13)
$title.AutoSize = $true
$title.Location = New-Object System.Drawing.Point(88, 24)
$form.Controls.Add($title)

$detail = New-Object System.Windows.Forms.Label
$detail.Text = $defaultDetail
$detail.ForeColor = $muted
$detail.Font = New-Object System.Drawing.Font('Segoe UI', 9)
$detail.MaximumSize = New-Object System.Drawing.Size(310, 0)
$detail.AutoSize = $true
$detail.Location = New-Object System.Drawing.Point(90, 54)
$form.Controls.Add($detail)

# Keeps moving while the launcher works, so a long cold start never looks stuck.
$progress = New-Object System.Windows.Forms.ProgressBar
$progress.Style = 'Marquee'
$progress.MarqueeAnimationSpeed = 30
$progress.Location = New-Object System.Drawing.Point(90, 96)
$progress.Size = New-Object System.Drawing.Size(306, 6)
$form.Controls.Add($progress)

$form.ResumeLayout($false)
$form.PerformLayout()

$script:failedAt = $null
$started = Get-Date
$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 250
$timer.Add_Tick({
    if (-not (Test-Path $StatusFile)) { $form.Close(); return }
    if ($null -ne $script:failedAt) {
        if (((Get-Date) - $script:failedAt).TotalSeconds -gt 20) { $form.Close() }
        return
    }
    $status = Read-Status
    if ($status.State -eq 'failed') {
        $script:failedAt = Get-Date
        $progress.Visible = $false
        $title.Text = 'Jarvis could not start'
        $detail.Text = 'Details are in server.log and launcher.log. Click to close.'
        return
    }
    $text = $defaultDetail
    if ($status.Detail) { $text = $status.Detail }
    if ($detail.Text -ne $text) { $detail.Text = $text }
    # Safety net in case the launcher was killed and never removed the file.
    if (((Get-Date) - $started).TotalMinutes -gt 6) { $form.Close() }
})

# Click anywhere to dismiss.
$form.Add_Click({ $form.Close() })
foreach ($control in $form.Controls) { $control.Add_Click({ $form.Close() }) }

$form.Add_Shown({ $timer.Start() })
try {
    [void]$form.ShowDialog()
} finally {
    $timer.Stop()
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
