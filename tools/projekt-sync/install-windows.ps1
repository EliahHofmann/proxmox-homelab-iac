# Richtet den Projekt-Sync am PC ein (Aufgabenplanung, alle 2 Minuten, ohne Fenster).
# Aufruf: powershell -ExecutionPolicy Bypass -File install-windows.ps1 [-SyncFolder <Pfad>]
param([string]$SyncFolder = "$env:USERPROFILE\Documents\Projekte\T3")

$ErrorActionPreference = "Stop"
$target = Join-Path $env:LOCALAPPDATA "projekt-sync"
New-Item -ItemType Directory -Force $target | Out-Null
Copy-Item (Join-Path $PSScriptRoot "projekt_sync.py") $target -Force
$pythonw = (Get-Command pythonw.exe).Source
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$target\projekt_sync.py`" `"$SyncFolder`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 2)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask -TaskName "ProjektSync" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Output "ProjektSync eingerichtet: $SyncFolder (Log: $SyncFolder\.projekt-sync\log.txt)"
