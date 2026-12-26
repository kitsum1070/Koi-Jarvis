# Koi-Jarvis launcher, run hidden through jarvis-launcher.vbs (the Jarvis
# shortcut made by install-shortcuts.ps1 points there).
#
#   -Open all        Open the buddy and the dashboard (the Jarvis shortcut). Whatever
#                    is already open is reused, so clicking again reopens only what
#                    you closed and brings the dashboard to the front.
#   -Open dashboard  Open only the dashboard (the buddy's tray menu uses this).
#   -Open koi        Open the buddy again in place of the one that is open (the buddy's
#                    "Restart Jarvis"). That one closes once the new one is there. The
#                    server is started if it is down, unless $env:OPENJARVIS_STARTING
#                    is 1: then it is already on its way.
#   -Open stop       Close the buddy and the dashboard and stop the server
#                    (the buddy's "Quit Jarvis").
#
# When both the buddy and the dashboard window are closed, the server is stopped
# too, but only if this launcher started it.
#
# On a cold start the server, the dashboard and the buddy are started together.
# The buddy appears first and says Jarvis is waking up; the dashboard window
# opens once the server answers. The "Opening Jarvis" window (jarvis-splash.ps1)
# is shown by jarvis-launcher.vbs at the click (-SplashShown) and closes when the
# dashboard window is up.
#
# With Firefox installed, the dashboard opens in its own window (a Firefox
# taskbar tab with a separate profile), and closing it counts as closing the
# dashboard. Otherwise it opens in the default browser, which the launcher
# cannot watch, so the server keeps running until "Quit Jarvis" in the buddy.
#
# State and log: %USERPROFILE%\.openjarvis\launcher (or $env:OPENJARVIS_HOME\launcher)

param(
    [ValidateSet('all', 'dashboard', 'koi', 'stop')]
    [string]$Open = 'all',
    [switch]$SplashShown
)

$ErrorActionPreference = 'Stop'

$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Jarvis = Join-Path $Repo '.venv\Scripts\jarvis.exe'
$JarvisHome = $env:OPENJARVIS_HOME
if (-not $JarvisHome) { $JarvisHome = Join-Path $env:USERPROFILE '.openjarvis' }
$LauncherDir = Join-Path $JarvisHome 'launcher'
$LauncherVbs = Join-Path $PSScriptRoot 'jarvis-launcher.vbs'
$LogFile = Join-Path $LauncherDir 'launcher.log'
# Present while the server is running because this launcher started it.
$ServerMarker = Join-Path $LauncherDir 'server-started-by-launcher'
# Present while a click on the shortcut waits for another launcher step to finish.
$LaunchRequest = Join-Path $LauncherDir 'launch-requested'
$SplashScript = Join-Path $PSScriptRoot 'jarvis-splash.ps1'
$SplashStatus = Join-Path $LauncherDir 'splash-status'
$ApiHealth = 'http://127.0.0.1:8000/health'
$OllamaUrl = 'http://127.0.0.1:11434/api/version'
$OllamaApp = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
$OllamaCli = Get-Command ollama -ErrorAction SilentlyContinue
$FrontendUrl = 'http://127.0.0.1:5173/'
$DashboardUrl = 'http://127.0.0.1:5173/dashboard'
# Separate Firefox profile for the dashboard window: Firefox accounts disabled,
# so it is never signed in and never syncs (the everyday Firefox profile does).
$BrowserProfile = Join-Path $LauncherDir 'dashboard-firefox'
$Browser = @($env:ProgramFiles, ${env:ProgramFiles(x86)}) |
    Where-Object { $_ } |
    ForEach-Object { Join-Path $_ 'Mozilla Firefox\firefox.exe' } |
    Where-Object { Test-Path $_ } |
    Select-Object -First 1
if (-not $Browser) {
    $command = Get-Command firefox -ErrorAction SilentlyContinue
    if ($command) { $Browser = $command.Source }
}
# Without Firefox the dashboard opens in the default browser instead.
$UseAppWindow = [bool]$Browser
$BrowserProcess = 'firefox.exe'
# The dashboard opens as a Firefox web app (taskbar tab) with this ID. Firefox
# uses it as the window's taskbar ID, and the Jarvis shortcuts carry the same
# ID, so a pinned Jarvis shortcut and the dashboard window share one taskbar
# button with the Jarvis icon.
$TaskbarTabId = 'e6f7a119-02da-444d-921e-b20ae24d66d6'
$JarvisShortcuts = @(
    (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Jarvis.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk')
)
# How long both windows must stay closed before the server is stopped.
$IdleStopSeconds = 10

function Write-Log([string]$Message) {
    $line = '{0}  [{1}] {2}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Open, $Message
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

# Windows refuses a connection to a closed local port only after about two
# seconds, so look for a listener with a short timeout first. A listening
# local port accepts at once.
function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $connect = $client.ConnectAsync('127.0.0.1', $Port)
        return ($connect.Wait(300) -and $client.Connected)
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Test-Url([string]$Url) {
    if (-not (Test-Port ([Uri]$Url).Port)) { return $false }
    try {
        $request = [System.Net.WebRequest]::Create($Url)
        $request.Proxy = $null
        $request.Timeout = 3000
        $response = $request.GetResponse()
        $ok = ([int]$response.StatusCode -eq 200)
        $response.Close()
        return $ok
    } catch {
        return $false
    }
}

function Wait-Url([string]$Url, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Url $Url) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

# Start-Process -Wait would also wait for the server it starts, which never exits.
function Invoke-Jarvis([string[]]$Arguments) {
    $process = Start-Process -FilePath $Jarvis -ArgumentList $Arguments -WorkingDirectory $Repo -WindowStyle Hidden -PassThru
    $process.WaitForExit()
}

function Get-ProcessesLike([string]$Name, [string]$Pattern) {
    Get-CimInstance Win32_Process -Filter "Name='$Name'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -like $Pattern }
}

# Also counts `jarvis buddy` itself: Electron takes a few seconds to appear after
# it, and a second launch in that gap would otherwise open a second buddy.
function Get-BuddyProcesses {
    @(Get-ProcessesLike 'electron.exe' '*desktop-buddy*') + @(Get-ProcessesLike 'jarvis.exe' '* buddy*')
}
function Get-DashboardWindowProcesses {
    if (-not $UseAppWindow) { return @() }
    Get-ProcessesLike $BrowserProcess "*$BrowserProfile*"
}

function Lock-Launcher([System.Threading.Mutex]$Mutex, [int]$Milliseconds) {
    try { return $Mutex.WaitOne($Milliseconds) } catch [System.Threading.AbandonedMutexException] { return $true }
}

# The "Opening Jarvis" window (jarvis-splash.ps1) stays up while this file
# exists. jarvis-launcher.vbs normally shows it at the click; this covers the
# launcher being run directly. The window keeps to one copy by itself.
function Show-Splash {
    Set-Content -Path $SplashStatus -Value 'starting' -Encoding Ascii
    Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
        '-File', "`"$SplashScript`"", '-StatusFile', "`"$SplashStatus`""
    )
}

# Shows what is happening under the splash title, while the splash is up.
function Set-SplashStep([string]$Text) {
    if (Test-Path $SplashStatus) {
        # UTF8 (with a BOM in PowerShell 5.1) keeps the ellipsis intact.
        Set-Content -Path $SplashStatus -Value @('starting', $Text) -Encoding UTF8
    }
}

function Hide-Splash { Remove-Item -Path $SplashStatus -Force -ErrorAction SilentlyContinue }

function Show-SplashFailure {
    if (Test-Path $SplashStatus) { Set-Content -Path $SplashStatus -Value 'failed' -Encoding Ascii }
}

# The server picks its engine once, when it starts. If Ollama is not answering
# yet (right after login its tray app is still loading), the server would fall
# back to another engine for the whole session, so Ollama comes first.
function Start-Ollama {
    if (Test-Url $OllamaUrl) { return }
    Set-SplashStep "Starting Ollama$([char]0x2026)"
    if (-not (Get-Process -Name 'ollama app', 'ollama' -ErrorAction SilentlyContinue)) {
        if (Test-Path $OllamaApp) {
            Write-Log 'Starting Ollama'
            Start-Process -FilePath $OllamaApp -WindowStyle Hidden
        } elseif ($OllamaCli) {
            Write-Log 'Starting ollama serve'
            Start-Process -FilePath $OllamaCli.Source -ArgumentList 'serve' -WindowStyle Hidden
        } else {
            Write-Log "Ollama not found at $OllamaApp or on PATH"
            return
        }
    }
    if (-not (Wait-Url $OllamaUrl 45)) {
        Write-Log 'Ollama did not answer within 45 seconds'
    }
}

# Not waited for: `jarvis start` only spawns the server, and Wait-Api watches
# /health anyway, so the dashboard and the buddy can start in the meantime.
function Start-Api {
    Write-Log 'Starting the Jarvis server'
    Set-Content -Path $ServerMarker -Value (Get-Date -Format o) -Encoding Ascii
    Start-Process -FilePath $Jarvis -ArgumentList 'start' -WorkingDirectory $Repo -WindowStyle Hidden
}

function Wait-Api {
    if (Wait-Url $ApiHealth 240) { return $true }
    Write-Log 'The server did not answer within 4 minutes; see server.log'
    return $false
}

function Start-Frontend {
    if (Test-Url $FrontendUrl) { return }
    Write-Log 'Starting the dashboard'
    Start-Process -FilePath $Jarvis -ArgumentList 'gui', '--no-server', '--no-browser' -WorkingDirectory $Repo -WindowStyle Hidden
}

function Open-DashboardWindow {
    if (-not (Wait-Url $FrontendUrl 120)) {
        Write-Log 'The dashboard did not start within 2 minutes'
        return
    }
    if (-not $UseAppWindow) {
        Write-Log 'Opening the dashboard in the default browser'
        Start-Process $DashboardUrl
        $script:BrowserOpened = $true
        return
    }
    # A window that was opened moments ago (e.g. by a quick second click) can take
    # a few seconds to appear, so keep trying before opening another. Activating
    # by process id: Firefox adds its own text around the page title.
    if (Get-DashboardWindowProcesses) {
        $shell = New-Object -ComObject WScript.Shell
        $deadline = (Get-Date).AddSeconds(15)
        while ((Get-Date) -lt $deadline) {
            $window = @(Get-DashboardWindowProcesses) | Where-Object { $_.CommandLine -notlike '*-contentproc*' } | Select-Object -First 1
            if (-not $window) { break }
            if ($shell.AppActivate([int]$window.ProcessId)) { return }
            Start-Sleep -Seconds 1
        }
    }
    Write-Log 'Opening the dashboard window'
    Initialize-BrowserProfile
    Set-ShortcutAppIds
    Start-Process -FilePath $Browser -ArgumentList @(
        '-taskbar-tab', $TaskbarTabId,
        '-new-window', $DashboardUrl,
        '-profile', "`"$BrowserProfile`"",
        '-container', '0'
    )
}

# Creates the dashboard's Firefox profile on first use: no account sign-in, no
# telemetry or first-run pages, and the taskbar tab registered for the dashboard.
function Initialize-BrowserProfile {
    New-Item -ItemType Directory -Force -Path $BrowserProfile | Out-Null
    $prefs = @(
        'user_pref("identity.fxaccounts.enabled", false);',
        'user_pref("browser.taskbarTabs.enabled", true);',
        'user_pref("browser.shell.checkDefaultBrowser", false);',
        'user_pref("browser.aboutwelcome.enabled", false);',
        'user_pref("trailhead.firstrun.didSeeAboutWelcome", true);',
        'user_pref("browser.startup.homepage_override.mstone", "ignore");',
        'user_pref("startup.homepage_welcome_url", "");',
        'user_pref("datareporting.policy.dataSubmissionEnabled", false);',
        'user_pref("datareporting.healthreport.uploadEnabled", false);',
        'user_pref("toolkit.telemetry.enabled", false);',
        'user_pref("app.shield.optoutstudies.enabled", false);',
        'user_pref("app.normandy.enabled", false);'
    )
    Set-Content -Path (Join-Path $BrowserProfile 'user.js') -Value $prefs -Encoding Ascii

    $tabsDir = Join-Path $BrowserProfile 'taskbartabs'
    $tabsFile = Join-Path $tabsDir 'taskbartabs.json'
    if ((Test-Path $tabsFile) -and ((Get-Content -Raw $tabsFile) -like "*$TaskbarTabId*")) { return }
    New-Item -ItemType Directory -Force -Path $tabsDir | Out-Null
    $registry = '{"version":1,"taskbarTabs":[{"id":"' + $TaskbarTabId + '","scopes":[{"hostname":"127.0.0.1"}],"userContextId":0,"startUrl":"' + $DashboardUrl + '","name":"Jarvis"}]}'
    Set-Content -Path $tabsFile -Value $registry -Encoding Ascii
}

# Gives the Jarvis shortcuts the dashboard window's taskbar ID (see $TaskbarTabId).
function Set-ShortcutAppIds {
    $shell = New-Object -ComObject Shell.Application
    $pending = @($JarvisShortcuts | Where-Object {
        (Test-Path $_) -and
        ($shell.NameSpace((Split-Path $_)).ParseName((Split-Path $_ -Leaf)).ExtendedProperty('System.AppUserModel.ID') -ne $TaskbarTabId)
    })
    if ($pending.Count -eq 0) { return }
    if (-not ('OpenJarvisLauncher.ShortcutAppId' -as [type])) {
        Add-Type -TypeDefinition $ShortcutAppIdSource
    }
    foreach ($path in $pending) {
        [OpenJarvisLauncher.ShortcutAppId]::Set($path, $TaskbarTabId)
        Write-Log "Set the taskbar ID on $path"
    }
}

$ShortcutAppIdSource = @'
using System;
using System.Runtime.InteropServices;
namespace OpenJarvisLauncher {
    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    public struct PropertyKey { public Guid fmtid; public uint pid; }

    [StructLayout(LayoutKind.Sequential)]
    public struct PropVariant {
        public ushort vt; public ushort r1, r2, r3; public IntPtr p; public IntPtr p2;
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        void GetCount(out uint count);
        void GetAt(uint index, out PropertyKey key);
        void GetValue(ref PropertyKey key, out PropVariant value);
        void SetValue(ref PropertyKey key, ref PropVariant value);
        void Commit();
    }

    [ComImport, Guid("0000010b-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPersistFile {
        void GetClassID(out Guid id);
        [PreserveSig] int IsDirty();
        void Load([MarshalAs(UnmanagedType.LPWStr)] string file, uint mode);
        void Save([MarshalAs(UnmanagedType.LPWStr)] string file, bool remember);
        void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string file);
        void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string file);
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink {}

    public static class ShortcutAppId {
        public static void Set(string path, string appId) {
            object link = new ShellLink();
            try {
                ((IPersistFile)link).Load(path, 2);
                PropertyKey key = new PropertyKey();
                key.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");
                key.pid = 5;
                PropVariant value = new PropVariant();
                value.vt = 31;
                value.p = Marshal.StringToCoTaskMemUni(appId);
                try {
                    IPropertyStore store = (IPropertyStore)link;
                    store.SetValue(ref key, ref value);
                    store.Commit();
                } finally {
                    Marshal.FreeCoTaskMem(value.p);
                }
                ((IPersistFile)link).Save(path, true);
            } finally {
                Marshal.ReleaseComObject(link);
            }
        }
    }
}
'@

# With -ServerStarting the buddy says Jarvis is waking up and holds messages
# until the server answers, instead of offering to start a second one.
# With -Replace it opens next to the one that is open, which then makes way.
function Start-Buddy([switch]$ServerStarting, [switch]$Replace) {
    if (-not $Replace -and (Get-BuddyProcesses)) { return }
    Write-Log 'Starting the desktop buddy'
    # Lets the buddy's tray offer "Open dashboard", "Restart Jarvis" and "Quit Jarvis".
    $env:OPENJARVIS_LAUNCHER = $LauncherVbs
    if ($ServerStarting) { $env:OPENJARVIS_STARTING = '1' }
    try {
        Start-Process -FilePath $Jarvis -ArgumentList 'buddy', '--no-server' -WorkingDirectory $Repo -WindowStyle Hidden
    } finally {
        Remove-Item Env:\OPENJARVIS_STARTING -ErrorAction SilentlyContinue
    }
}

# True once a dashboard Firefox process has a window on screen, so the splash
# does not vanish before the dashboard appears.
function Wait-DashboardWindow([int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        foreach ($p in @(Get-DashboardWindowProcesses)) {
            $process = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
            if ($process -and $process.MainWindowHandle -ne [IntPtr]::Zero) { return $true }
        }
        Start-Sleep -Milliseconds 300
    }
    return $false
}

function Stop-All {
    Write-Log 'Closing the buddy and the dashboard and stopping the server'
    foreach ($p in @(Get-BuddyProcesses) + @(Get-DashboardWindowProcesses)) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Invoke-Jarvis @('stop')
    Remove-Item -Path $ServerMarker -Force -ErrorAction SilentlyContinue
}

# Runs after a launch and keeps running (hidden) while the buddy or the dashboard
# window is open. Only one watcher runs at a time.
function Watch-Windows([System.Threading.Mutex]$LaunchMutex) {
    $watchMutex = New-Object System.Threading.Mutex($false, 'Local\OpenJarvisWatcher')
    if (-not (Lock-Launcher $watchMutex 0)) { $watchMutex.Dispose(); return }
    try {
        $closedSince = $null
        while ($true) {
            Start-Sleep -Seconds 5
            if ((Get-BuddyProcesses) -or (Get-DashboardWindowProcesses)) {
                $closedSince = $null
                continue
            }
            if ($null -eq $closedSince) { $closedSince = Get-Date; continue }
            if (((Get-Date) - $closedSince).TotalSeconds -lt $IdleStopSeconds) { continue }

            # Don't race a click on the shortcut that is reopening things right now.
            [void](Lock-Launcher $LaunchMutex 300000)
            try {
                if ((Get-BuddyProcesses) -or (Get-DashboardWindowProcesses)) {
                    $closedSince = $null
                    continue
                }
                # A click is waiting to reopen Jarvis: leave the server running for it.
                # (Older than the launch wait means a leftover from a crashed launch.)
                if ((Test-Path $LaunchRequest) -and
                    ((Get-Item $LaunchRequest).LastWriteTime -gt (Get-Date).AddMinutes(-6))) { return }
                if (Test-Path $ServerMarker) {
                    Write-Log 'Buddy and dashboard closed; stopping the server'
                    Invoke-Jarvis @('stop')
                    Remove-Item -Path $ServerMarker -Force -ErrorAction SilentlyContinue
                }
                return
            } finally {
                $LaunchMutex.ReleaseMutex()
            }
        }
    } finally {
        $watchMutex.ReleaseMutex()
        $watchMutex.Dispose()
    }
}

New-Item -ItemType Directory -Force -Path $LauncherDir | Out-Null
if (-not (Test-Path $Jarvis)) {
    Write-Log "Not set up yet: $Jarvis is missing. Run scripts\setup.ps1 first."
    if ($Open -ne 'stop' -and -not $SplashShown) { Show-Splash }
    Show-SplashFailure
    exit 1
}

# One launch at a time, so the sign-in start and a quick click don't race.
$launchMutex = New-Object System.Threading.Mutex($false, 'Local\OpenJarvisLauncher')
$opensDashboard = $Open -in 'all', 'dashboard'
$serverComing = $Open -eq 'koi' -and $env:OPENJARVIS_STARTING -eq '1'
if ($Open -ne 'stop') {
    Set-Content -Path $LaunchRequest -Value (Get-Date -Format o) -Encoding Ascii
}
try {
    if ($opensDashboard -and -not $SplashShown) { Show-Splash }
    # Another launch or a stop is still running: the splash stays up meanwhile.
    if (-not (Lock-Launcher $launchMutex 0)) {
        if ($Open -ne 'stop') { Set-SplashStep "Waiting for the previous launch to finish$([char]0x2026)" }
        [void](Lock-Launcher $launchMutex 300000)
    }
    Remove-Item -Path $LaunchRequest -Force -ErrorAction SilentlyContinue
    $watch = $false
    $script:BrowserOpened = $false
    try {
        $apiUp = Test-Url $ApiHealth
        if (-not $apiUp -and -not $serverComing) {
            Remove-Item -Path $ServerMarker -Force -ErrorAction SilentlyContinue
        }
        if ($Open -ne 'stop') {
            # The server is the slow part, so it starts first and everything
            # else starts while it loads.
            if (-not $apiUp -and -not $serverComing) {
                Start-Ollama
                Set-SplashStep "Starting the Jarvis server$([char]0x2026)"
                Start-Api
            }
            Start-Frontend
            if ($Open -ne 'dashboard') {
                Start-Buddy -ServerStarting:(-not $apiUp) -Replace:($Open -eq 'koi')
            }
        }
        switch ($Open) {
            'stop' {
                Stop-All
            }
            'koi' {
                $watch = $UseAppWindow -and ($apiUp -or (Wait-Api))
            }
            default {
                if ($apiUp -or (Wait-Api)) {
                    Set-SplashStep "Opening the dashboard$([char]0x2026)"
                    Open-DashboardWindow
                    # The default browser cannot be watched, so nothing would
                    # tell the server to stop; "Quit Jarvis" in the buddy does.
                    $watch = $UseAppWindow
                }
            }
        }
        if ($opensDashboard) {
            if ($script:BrowserOpened) {
                Hide-Splash
            } elseif ($watch -and ((Wait-DashboardWindow 20) -or (Get-DashboardWindowProcesses))) {
                Hide-Splash
            } else {
                Show-SplashFailure
            }
        }
    } finally {
        $launchMutex.ReleaseMutex()
    }
    if ($watch) { Watch-Windows $launchMutex }
} catch {
    Write-Log ("Error: " + $_.Exception.Message)
    Show-SplashFailure
    exit 1
} finally {
    $launchMutex.Dispose()
}
