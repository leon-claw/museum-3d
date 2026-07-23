[CmdletBinding()]
param(
    [string]$InputPath = "C:\Users\29270\Documents\museum-3d\images\637983456971568878.jpg",
    [int]$TextureResolution = 1024
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogPath = Join-Path $ProjectRoot "runs\texture-job.log"
$env:Path = "C:\Users\29270\.local\bin;$env:Path"

& (Join-Path $PSScriptRoot "run-generation.ps1") `
    -InputPath $InputPath `
    -Texture `
    -TextureResolution $TextureResolution *>&1 | Tee-Object -FilePath $LogPath

exit $LASTEXITCODE
