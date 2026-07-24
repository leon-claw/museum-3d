[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string[]]$InputPath,

    [ValidateSet("mini-turbo", "mini", "full-turbo", "full")]
    [string]$Model = "mini-turbo",

    [ValidateRange(0, 4294967295)]
    [UInt32]$Seed = 1234,

    [switch]$RemoveBackground,
    [switch]$Texture,
    [ValidateSet(512, 1024, 2048)]
    [int]$TextureResolution = 1024,
    [ValidateRange(1000, 1000000)]
    [int]$TextureMaxFaces = 40000,
    [string]$CacheRoot = "D:\museum-3d-cache",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Generator = Join-Path $PSScriptRoot "generate_models.py"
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

$arguments = @($Generator, "--model", $Model, "--seed", $Seed, "--project-root", $ProjectRoot)
foreach ($path in $InputPath) {
    $arguments += "--input"
    $arguments += (Resolve-Path -LiteralPath $path).Path
}
if ($RemoveBackground) { $arguments += "--remove-background" }
if ($Texture) {
    $arguments += "--texture"
    $arguments += "--texture-resolution"
    $arguments += $TextureResolution
    $arguments += "--texture-max-faces"
    $arguments += $TextureMaxFaces
}
if ($DryRun) { $arguments += "--dry-run" }

uv run --no-project --python $Python python @arguments
