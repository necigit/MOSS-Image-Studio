$ErrorActionPreference = 'Stop'
$RootDir = $PSScriptRoot
Set-Location $RootDir

if (-not $env:PYTHON_EXE) {
    $venvPy = Join-Path $RootDir '.venv\Scripts\python.exe'
    if (Test-Path $venvPy) {
        $env:PYTHON_EXE = $venvPy
    } else {
        $env:PYTHON_EXE = 'python'
    }
}

$DataDir = Join-Path $RootDir 'data'
if (-not (Test-Path $DataDir)) {
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
}

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
if (-not $env:HF_HUB_OFFLINE) { $env:HF_HUB_OFFLINE = '1' }
if (-not $env:TRANSFORMERS_OFFLINE) { $env:TRANSFORMERS_OFFLINE = '1' }
if (-not $env:PYTORCH_CUDA_ALLOC_CONF) { $env:PYTORCH_CUDA_ALLOC_CONF = 'expandable_segments:True' }
if (-not $env:MOSS_MODELS) { $env:MOSS_MODELS = Join-Path $RootDir 'models' }
if (-not $env:MOSS_LIBRARY) { $env:MOSS_LIBRARY = Join-Path $RootDir 'library' }
if (-not $env:MOSS_DATA) { $env:MOSS_DATA = $DataDir }
if (-not $env:MOSS_CONFIG) { $env:MOSS_CONFIG = Join-Path $DataDir 'config.json' }

Write-Host "[MOSS Windows] Starting server on http://127.0.0.1:8804 ..."
& $env:PYTHON_EXE (Join-Path $RootDir 'server.py')
