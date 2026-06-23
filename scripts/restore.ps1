param([Parameter(Mandatory=$true)][string]$Archive)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw '未找到 uv，请先安装：https://docs.astral.sh/uv/'
}
& uv run python -m scripts.sqlite_storage restore --archive $Archive
if ($LASTEXITCODE -ne 0) { throw '数据库恢复失败' }
& uv run alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw '数据库恢复成功，但迁移失败，请保留恢复前备份并检查日志' }
Write-Host '恢复与数据库迁移完成，请重新启动服务。'
