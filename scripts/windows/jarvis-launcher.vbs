' Runs jarvis-launcher.ps1 (in the same folder) without any window.
' Usage: wscript.exe jarvis-launcher.vbs [all|dashboard|koi|stop]
Option Explicit
Dim mode, folder, fso, shell, powershell, statusFile, status, splashArg, home, stateFolder
mode = "all"
If WScript.Arguments.Count > 0 Then mode = WScript.Arguments(0)
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
' The launcher keeps its state in the Koi-Jarvis settings folder, not here.
home = shell.ExpandEnvironmentStrings("%OPENJARVIS_HOME%")
If home = "%OPENJARVIS_HOME%" Or home = "" Then home = shell.ExpandEnvironmentStrings("%USERPROFILE%") & "\.openjarvis"
stateFolder = home & "\launcher"
If Not fso.FolderExists(home) Then fso.CreateFolder home
If Not fso.FolderExists(stateFolder) Then fso.CreateFolder stateFolder
powershell = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "
splashArg = ""

' Show the "Opening Jarvis" window straight away, before the launcher has
' checked anything, so a click always gets a visible answer. The launcher
' closes it by deleting the status file once the windows are open, and only
' one copy of the window runs at a time. Koi says herself that she restarts.
If mode <> "stop" And mode <> "koi" Then
    statusFile = stateFolder & "\splash-status"
    Set status = fso.CreateTextFile(statusFile, True)
    status.WriteLine "starting"
    status.Close
    shell.Run powershell & """" & folder & "\jarvis-splash.ps1"" -StatusFile """ & statusFile & """", 0, False
    splashArg = " -SplashShown"
End If

shell.Run powershell & """" & folder & "\jarvis-launcher.ps1"" -Open " & mode & splashArg, 0, False
