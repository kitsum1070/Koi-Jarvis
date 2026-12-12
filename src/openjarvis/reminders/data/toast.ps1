# Shows one toast notification. Used by openjarvis.reminders.notify; the
# placeholders are replaced with base64 XML, an app id and a short tag.
$ErrorActionPreference = 'Stop'
$xmlText = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__XML__'))
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($xmlText)
$toast = New-Object Windows.UI.Notifications.ToastNotification $doc
$toast.Tag = '__TAG__'
$toast.Group = 'reminders'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('__APPID__').Show($toast)
'shown'
