# Removes one toast notification, on screen or in the notification centre. Used by
# openjarvis.reminders.notify; the placeholders are replaced as in toast.ps1.
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[Windows.UI.Notifications.ToastNotificationManager]::History.Remove('__TAG__', 'reminders', '__APPID__')
'withdrawn'
