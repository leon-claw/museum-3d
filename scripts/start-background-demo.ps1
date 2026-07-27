[CmdletBinding()]
param(
    [int]$Port = 8091,
    [switch]$BindAll,
    [string]$CacheRoot = "D:\museum-3d-cache"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$WebRoot = Join-Path $ProjectRoot "web"
$env:UV_CACHE_DIR = Join-Path $CacheRoot "uv-cache"
$HostAddress = if ($BindAll) { "0.0.0.0" } else { "127.0.0.1" }

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install uv first."
}
if (-not (Test-Path $Python)) {
    throw "Project virtual environment was not found. Run .\scripts\setup-hunyuan.ps1 first."
}
if (-not (Test-Path (Join-Path $WebRoot "background-demo\index.html"))) {
    throw "Background demo page was not found."
}

Write-Host "Background image demo: http://${HostAddress}:$Port/background-demo/" -ForegroundColor Cyan
uv run --no-project --python $Python python -m http.server --bind $HostAddress --directory $WebRoot $Port
