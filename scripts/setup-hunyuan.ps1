[CmdletBinding()]
param(
    [string]$PythonVersion = "3.10",
    [string]$TorchIndexUrl = "https://download.pytorch.org/whl/cu128",
    [string]$CacheRoot = "D:\museum-3d-cache"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VendorRoot = Join-Path $ProjectRoot "vendor"
$HunyuanRoot = Join-Path $VendorRoot "Hunyuan3D-2"
$VenvRoot = Join-Path $ProjectRoot ".venv"
$ModelCache = Join-Path $CacheRoot "model-cache"
$env:UV_CACHE_DIR = Join-Path $CacheRoot "uv-cache"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $CacheRoot "uv-python"
$env:HF_HOME = Join-Path $ModelCache "huggingface"
$env:HF_HUB_DISABLE_XET = "1"
$env:HY3DGEN_MODELS = Join-Path $ModelCache "hy3dgen"
$env:U2NET_HOME = Join-Path $ModelCache "u2net"

function Require-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found. Install it and reopen PowerShell."
    }
}

Require-Command "uv"
Require-Command "git"

New-Item -ItemType Directory -Force -Path $VendorRoot | Out-Null
New-Item -ItemType Directory -Force -Path $CacheRoot | Out-Null

if (-not (Test-Path (Join-Path $HunyuanRoot ".git"))) {
    git clone https://github.com/Tencent-Hunyuan/Hunyuan3D-2.git $HunyuanRoot
}

uv python install $PythonVersion --no-registry
uv venv --python $PythonVersion $VenvRoot
uv pip install --python "$VenvRoot\Scripts\python.exe" torch torchvision --index-url $TorchIndexUrl

Push-Location $HunyuanRoot
try {
    uv pip install --python "$VenvRoot\Scripts\python.exe" -r requirements.txt
    uv pip install --python "$VenvRoot\Scripts\python.exe" -e .
    uv pip install --python "$VenvRoot\Scripts\python.exe" fastapi uvicorn python-multipart
}
finally {
    Pop-Location
}

Write-Host "Hunyuan3D MVP environment is ready: $VenvRoot" -ForegroundColor Green
Write-Host "Example: .\scripts\run-generation.ps1 -InputPath .\artifact.jpg" -ForegroundColor Cyan
