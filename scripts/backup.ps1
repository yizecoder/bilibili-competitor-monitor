param([string]$Destination)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw '未找到 uv，请先安装：https://docs.astral.sh/uv/'
}
$Arguments = @('run', 'python', '-m', 'scripts.sqlite_storage', 'backup')
if ($Destination) { $Arguments += @('--destination', $Destination) }
& uv @Arguments
if ($LASTEXITCODE -ne 0) { throw '数据库备份失败' }
