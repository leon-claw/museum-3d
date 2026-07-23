[CmdletBinding()]
param(
    [string]$CudaHome
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$SitePackages = Join-Path $ProjectRoot ".venv\Lib\site-packages"
$RasterizerRoot = Join-Path $ProjectRoot "vendor\Hunyuan3D-2\hy3dgen\texgen\custom_rasterizer"
$VsDevCmd = "C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat"
$SdkBin = "C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64"
$MsvcRoot = "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Tools\MSVC"

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install uv and run .\scripts\setup-hunyuan.ps1 first."
}
if (-not (Test-Path $Python)) {
    throw "Project virtual environment was not found. Run .\scripts\setup-hunyuan.ps1 first."
}
if (-not (Test-Path $VsDevCmd)) {
    throw "Visual Studio 2022 C++ Build Tools were not found: $VsDevCmd"
}
$ClPath = Get-ChildItem $MsvcRoot -Directory -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending | Select-Object -First 1 |
    ForEach-Object { Join-Path $_.FullName "bin\Hostx64\x64\cl.exe" }
if (-not $ClPath -or -not (Test-Path $ClPath)) {
    throw "MSVC x64 compiler was not found under: $MsvcRoot"
}
$ClDirectory = Split-Path -Parent $ClPath
if (-not (Test-Path $SdkBin)) {
    throw "Windows SDK tools were not found: $SdkBin"
}
if (-not $CudaHome) {
    $CudaHome = Get-ChildItem "C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA" -Directory -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $CudaHome -or -not (Test-Path (Join-Path $CudaHome "bin\nvcc.exe"))) {
    throw "CUDA Toolkit (including nvcc.exe) was not found. Install CUDA Toolkit 12.8, then run this script again."
}

$NvidiaIncludeDirs = @(
    (Join-Path $SitePackages "nvidia\cublas\include"),
    (Join-Path $SitePackages "nvidia\cusparse\include"),
    (Join-Path $SitePackages "nvidia\cusolver\include")
) | Where-Object { Test-Path $_ }
$NvidiaBinDirs = @(
    (Join-Path $SitePackages "nvidia\cublas\bin"),
    (Join-Path $SitePackages "nvidia\cusparse\bin"),
    (Join-Path $SitePackages "nvidia\cusolver\bin"),
    (Join-Path $SitePackages "nvidia\cuda_nvrtc\bin"),
    (Join-Path $SitePackages "nvidia\nvjitlink\bin")
) | Where-Object { Test-Path $_ }
if ($NvidiaIncludeDirs.Count -lt 3) {
    throw "CUDA math-library headers are unavailable. Run: uv pip install --python .venv\\Scripts\\python.exe nvidia-cublas-cu12 nvidia-cusparse-cu12 nvidia-cusolver-cu12"
}

$torchCuda = & $Python -c "import torch; print(torch.version.cuda)"
if ($torchCuda -ne "12.8") {
    throw "This MVP currently expects PyTorch CUDA 12.8, but this environment reports $torchCuda. Re-run setup-hunyuan.ps1 with a matching Torch build."
}

function Build-Extension([string]$WorkingDirectory) {
    $includePath = [string]::Join(';', $NvidiaIncludeDirs)
    $binPath = [string]::Join(';', $NvidiaBinDirs)
    $command = 'call "' + $VsDevCmd + '" -arch=x64 -host_arch=x64 >nul && set "CUDA_HOME=' + $CudaHome + '" && set "CUDAHOSTCXX=' + $ClDirectory + '" && set "CC=' + $ClPath + '" && set "CXX=' + $ClPath + '" && set "DISTUTILS_USE_SDK=1" && set "INCLUDE=' + $includePath + ';!INCLUDE!" && set "PATH=' + (Join-Path $CudaHome "bin") + ';' + $SdkBin + ';' + $binPath + ';!PATH!" && "' + $Python + '" setup.py build_ext --inplace'
    Push-Location $WorkingDirectory
    try {
        cmd.exe /V:ON /C $command
        if ($LASTEXITCODE -ne 0) { throw "Native extension build failed in $WorkingDirectory" }
    }
    finally {
        Pop-Location
    }
}

# differentiable_renderer/mesh_processor.py is the upstream portable fallback;
# only custom_rasterizer contains the CUDA extension that Paint requires.
Build-Extension $RasterizerRoot

$env:PYTHONPATH = "$RasterizerRoot;$env:PYTHONPATH"
$env:PATH = "$(Join-Path $SitePackages 'torch\lib');$([string]::Join(';', $NvidiaBinDirs));$env:PATH"
& $Python -c "import torch; import custom_rasterizer; print('Hunyuan3D-Paint CUDA rasterizer is ready.')"
if ($LASTEXITCODE -ne 0) { throw "The texture extensions were built but could not be imported." }

Write-Host "Texture support is ready. Example: .\scripts\run-generation.ps1 -InputPath .\images\object.jpg -Texture" -ForegroundColor Green
