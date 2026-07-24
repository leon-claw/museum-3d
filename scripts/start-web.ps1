[CmdletBinding()]
param(
    [int]$Port = 8090,
    [switch]$BindAll,
    [string]$CacheRoot = "D:\museum-3d-cache"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$ModelCache = Join-Path $CacheRoot "model-cache"
$env:UV_CACHE_DIR = Join-Path $CacheRoot "uv-cache"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $CacheRoot "uv-python"
$env:HF_HOME = Join-Path $ModelCache "huggingface"
$env:HF_HUB_DISABLE_XET = "1"
$env:HY3DGEN_MODELS = Join-Path $ModelCache "hy3dgen"
$env:U2NET_HOME = Join-Path $ModelCache "u2net"
$TextureExtensionRoot = Join-Path $ProjectRoot "vendor\Hunyuan3D-2\hy3dgen\texgen\custom_rasterizer"
if (Test-Path $TextureExtensionRoot) {
    $env:PYTHONPATH = "$TextureExtensionRoot;$env:PYTHONPATH"
}
$NvidiaRuntimeDirs = @(
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\torch\lib"),
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\nvidia\cublas\bin"),
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\nvidia\cusparse\bin"),
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\nvidia\cusolver\bin"),
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\nvidia\cuda_nvrtc\bin"),
    (Join-Path $ProjectRoot ".venv\Lib\site-packages\nvidia\nvjitlink\bin")
) | Where-Object { Test-Path $_ }
if ($NvidiaRuntimeDirs) {
    $env:PATH = "$([string]::Join(';', $NvidiaRuntimeDirs));$env:PATH"
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install uv and run .\scripts\setup-hunyuan.ps1 first."
}
if (-not (Test-Path $Python)) {
    throw "Project virtual environment was not found. Run .\scripts\setup-hunyuan.ps1 first."
}

$HostAddress = if ($BindAll) { "0.0.0.0" } else { "127.0.0.1" }
$AppDirectory = Join-Path $ProjectRoot "scripts"
Write-Host "Museum 3D Web: http://${HostAddress}:$Port" -ForegroundColor Cyan
if ($BindAll) {
    Write-Host "Use this computer's LAN IP address and port to access the web app." -ForegroundColor Yellow
}
uv run --no-project --python $Python python -m uvicorn --app-dir $AppDirectory web_server:app --host $HostAddress --port $Port
