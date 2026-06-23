param([Parameter(Mandatory=$true)][string]$Archive)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Data = Join-Path $Root 'data'
if (-not (Test-Path -LiteralPath $Archive)) { throw "备份不存在：$Archive" }
if (Get-Process uvicorn -ErrorAction SilentlyContinue) { throw '请先停止看板服务再恢复数据库' }
$ResolvedData = [System.IO.Path]::GetFullPath($Data)
if (-not $ResolvedData.StartsWith([System.IO.Path]::GetFullPath($Root), [System.StringComparison]::OrdinalIgnoreCase)) { throw '数据目录不在项目内，拒绝恢复' }
New-Item -ItemType Directory -Path $Data -Force | Out-Null
Expand-Archive -LiteralPath $Archive -DestinationPath $Data -Force
Write-Host '恢复完成，请重新启动服务。'

