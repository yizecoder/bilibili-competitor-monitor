param([string]$TaskName = 'BilibiliCompetitorMonitor')
$ErrorActionPreference = 'Stop'
$StartScript = Join-Path $PSScriptRoot 'start.ps1'
$Action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$StartScript`" -NoSync"
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description '本地B站UP主数据监控与内容看板' -Force
Write-Host "已注册开机任务：$TaskName"

