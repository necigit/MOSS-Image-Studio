@echo off
setlocal EnableExtensions
chcp 65001 >nul

for %%I in ("%~dp0.") do set "ROOT_DIR=%%~fI"
cd /d "%ROOT_DIR%"

if not defined PYTHON_EXE (
  where py >nul 2>nul && (
    set "PYTHON_EXE=py -3"
  ) || (
    set "PYTHON_EXE=python"
  )
)

if not exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
  echo [MOSS Windows] Creating virtual environment .venv ...
  %PYTHON_EXE% -m venv "%ROOT_DIR%\.venv"
  if errorlevel 1 (
    echo [ERROR] Failed to create .venv. Please ensure Python 3.10+ is installed and in PATH.
    pause
    exit /b 1
  )
)

set "VENV_PY=%ROOT_DIR%\.venv\Scripts\python.exe"
echo [MOSS Windows] Upgrading pip ...
"%VENV_PY%" -m pip install --upgrade pip

echo.
echo [MOSS Windows] Installing PyTorch with CUDA 12.4 (RTX 50-series users may swap cu124 to cu128) ...
"%VENV_PY%" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124
if errorlevel 1 (
  echo [ERROR] Failed to install PyTorch CUDA wheel.
  pause
  exit /b 1
)

echo.
echo [MOSS Windows] Installing MOSS dependencies from requirements.txt ...
"%VENV_PY%" -m pip install -r "%ROOT_DIR%\requirements.txt"
if errorlevel 1 (
  echo [ERROR] Failed to install requirements.txt.
  pause
  exit /b 1
)

echo.
echo [MOSS Windows] Dependency installation completed! Run start.bat to launch.
pause
