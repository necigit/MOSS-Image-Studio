@echo off
setlocal EnableExtensions
chcp 65001 >nul

for %%I in ("%~dp0.") do set "ROOT_DIR=%%~fI"
cd /d "%ROOT_DIR%"

if not defined PYTHON_EXE (
  if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%ROOT_DIR%\.venv\Scripts\python.exe"
  ) else (
    set "PYTHON_EXE=python"
  )
)

if not exist "%ROOT_DIR%\data" mkdir "%ROOT_DIR%\data"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
if not defined HF_HUB_OFFLINE set "HF_HUB_OFFLINE=1"
if not defined TRANSFORMERS_OFFLINE set "TRANSFORMERS_OFFLINE=1"
if not defined PYTORCH_CUDA_ALLOC_CONF set "PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True"
if not defined MOSS_MODELS set "MOSS_MODELS=%ROOT_DIR%\models"
if not defined MOSS_LIBRARY set "MOSS_LIBRARY=%ROOT_DIR%\library"
if not defined MOSS_DATA set "MOSS_DATA=%ROOT_DIR%\data"
if not defined MOSS_CONFIG set "MOSS_CONFIG=%ROOT_DIR%\data\config.json"

echo [MOSS Windows] Models  : %MOSS_MODELS%
echo [MOSS Windows] Library : %MOSS_LIBRARY%
echo [MOSS Windows] Data    : %MOSS_DATA%
echo [MOSS Windows] Starting server on http://127.0.0.1:8804 ...
"%PYTHON_EXE%" "%ROOT_DIR%\server.py"
if errorlevel 1 (
  echo [MOSS Windows] Server exited abnormally.
  pause
)
