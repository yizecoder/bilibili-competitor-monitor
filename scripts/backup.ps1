param([string]$Destination)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Data = Join-Path $Root 'data'
if (-not $Destination) { $Destination = Join-Path $Root 'backups' }
New-Item -ItemType Directory -Path $Destination -Force | Out-Null
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Archive = Join-Path $Destination "bilibili-monitor-$Stamp.zip"
if (-not (Test-Path (Join-Path $Data 'monitor.db'))) { throw '数据库尚未创建' }
Compress-Archive -Path (Join-Path $Data '*') -DestinationPath $Archive -CompressionLevel Optimal
Write-Host "备份完成：$Archive"

