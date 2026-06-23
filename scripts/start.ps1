param([switch]$NoSync)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw '未找到 uv，请先安装：https://docs.astral.sh/uv/'
}
if (-not (Test-Path '.env')) { Copy-Item '.env.example' '.env' }
if (-not $NoSync) { uv sync --python 3.12 --locked }
uv run alembic upgrade head
uv run python -m app.run
