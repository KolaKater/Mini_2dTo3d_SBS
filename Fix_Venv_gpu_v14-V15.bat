@echo off
REM ============================================================
REM Mini_2dTo3d_SBS - one-click setup for friends
REM What it does (all inside the install folder, NOTHING
REM is installed into system Python / Windows):
REM   1. Downloads Python 3.12.7 (64-bit) into .python-3.12
REM   2. Creates .venv-gpu with that Python
REM   3. Installs torch (CUDA 12.4 if NVIDIA GPU, else CPU)
REM   4. Installs all other deps ONE BY ONE (one failure
REM      never blocks the others - the old triton bug)
REM Run: double-click this file. If installed in
REM C:\Program Files\..., right-click -> Run as administrator.
REM Log: Fix_Venv-gpu.log in this folder.
REM ============================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set "INSTALL_DIR=%CD%"
REM exe beside -> data folder is .Mini_2dTo3d_SBS_data (launcher looks for venv THERE, not beside exe)
set "DATA_DIR=%INSTALL_DIR%\.Mini_2dTo3d_SBS_data"
if not exist "%DATA_DIR%" set "DATA_DIR=%INSTALL_DIR%"
set "LOG=%INSTALL_DIR%\Fix_Venv-gpu.log"
echo [%date% %time%] setup start dir=%INSTALL_DIR% > "%LOG%"
echo ============================================================
echo  Mini_2dTo3d_SBS - setup .venv-gpu
echo  Install dir: %INSTALL_DIR%
echo  Log: Fix_Venv-gpu.log
echo ============================================================
echo.

REM ---------- 0. self-elevate if not admin (Program Files needs it) ----------
net session >nul 2>&1
if %errorlevel% neq 0 (
  echo [Setup] Not admin, re-running as administrator ...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs -WorkingDirectory '%INSTALL_DIR%'"
  exit /b 0
)

REM ---------- 1. Python 3.12.7 (64-bit) ----------
set "PYVER=3.12.7"
set "PYDIR=%DATA_DIR%\.python-3.12"
set "PYEXE=%PYDIR%\python.exe"
set "PYURL=https://www.python.org/ftp/python/3.12.7/python-3.12.7-amd64.exe"
set "PYSETUP=%DATA_DIR%\.python-setup.exe"

if exist "%PYEXE%" (
  echo [Setup] Python already here: %PYEXE%
  "%PYEXE%" --version >> "%LOG%" 2>&1
) else (
  echo [Setup] Downloading Python %PYVER% (about 25 MB) ...
  echo [Setup] URL: %PYURL%
  powershell -NoProfile -Command "try { Invoke-WebRequest -Uri '%PYURL%' -OutFile '%PYSETUP%' -UseBasicParsing; exit 0 } catch { exit 1 }"
  if not exist "%PYSETUP%" (
    echo [Setup] Download failed with PowerShell, trying curl ...
    curl -L -o "%PYSETUP%" "%PYURL%" >> "%LOG%" 2>&1
  )
  if not exist "%PYSETUP%" (
    echo [ERROR] Could not download Python. Check internet and run again.
    echo [ERROR] Could not download Python. >> "%LOG%"
    goto :END_FAIL
  )
  echo [Setup] Installing Python into %PYDIR% (no system Python touched) ...
  "%PYSETUP%" /quiet InstallAllUsers=0 PrependPath=0 Include_pip=1 Include_test=0 TargetDir="%PYDIR%" >> "%LOG%" 2>&1
  del "%PYSETUP%" >nul 2>&1
  if not exist "%PYEXE%" (
    echo [ERROR] Python install failed. See Fix_Venv-gpu.log
    goto :END_FAIL
  )
  echo [Setup] Python OK:
  "%PYEXE%" --version
)

REM ---------- 2. Create .venv-gpu ----------
set "VENV=%DATA_DIR%\.venv-gpu"
set "VENV_PY=%VENV%\Scripts\python.exe"
set "VENV_PIP=%VENV%\Scripts\pip.exe"
if exist "%VENV_PY%" (
  echo [Setup] .venv-gpu already exists, reusing it.
) else (
  echo [Setup] Creating .venv-gpu ...
  "%PYEXE%" -m venv "%VENV%" >> "%LOG%" 2>&1
  if not exist "%VENV_PY%" (
    echo [ERROR] venv create failed. See Fix_Venv-gpu.log
    goto :END_FAIL
  )
)
"%VENV_PY%" -m pip install --upgrade pip >> "%LOG%" 2>&1

REM ---------- 3. GPU check ----------
set "HAS_GPU=0"
nvidia-smi -L >nul 2>&1
if %errorlevel% equ 0 set "HAS_GPU=1"
if "%HAS_GPU%"=="1" (
  echo [Setup] NVIDIA GPU found - will install CUDA torch.
) else (
  echo [Setup] No NVIDIA GPU - will install CPU torch.
)

REM ---------- 4. torch (skip if already imports) ----------
"%VENV_PY%" -c "import torch; print(torch.__version__)" >nul 2>&1
if %errorlevel% equ 0 (
  echo [Setup] torch already installed in venv, skipping 2.5 GB reinstall.
  "%VENV_PY%" -c "import torch; print('torch', torch.__version__, 'cuda', torch.cuda.is_available())"
) else (
  if "%HAS_GPU%"=="1" (
    echo [Setup] Installing torch 2.6.0+cu124 ... ~2.5 GB, please wait ...
    "%VENV_PIP%" install --timeout 5400 torch==2.6.0+cu124 torchvision==0.21.0+cu124 --index-url https://download.pytorch.org/whl/cu124 >> "%LOG%" 2>&1
  ) else (
    echo [Setup] Installing CPU torch 2.6.0 ... please wait ...
    "%VENV_PIP%" install --timeout 5400 torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu >> "%LOG%" 2>&1
  )
  "%VENV_PY%" -c "import torch; print(torch.__version__)" >nul 2>&1
  if %errorlevel% neq 0 (
    echo [ERROR] torch install failed. See Fix_Venv-gpu.log
    goto :END_FAIL
  )
)

REM ---------- 5. Other deps, ONE BY ONE ----------
echo [Setup] Installing other deps one by one ...
for %%P in (numpy opencv-python Pillow pillow-heif timm einops av huggingface-hub safetensors tkinterdnd2) do (
  echo [Setup] pip install %%P ...
  "%VENV_PIP%" install --timeout 600 %%P >> "%LOG%" 2>&1
  if !errorlevel! neq 0 echo [WARN] %%P failed, continuing (see log).
)

REM ---------- 6. Verify ----------
echo.
echo [Setup] Verifying ...
"%VENV_PY%" -c "import sys; print('python', sys.version)"
"%VENV_PY%" -c "import torch, numpy, cv2, PIL, timm, einops, av, pillow_heif; print('ALL DEPS OK: torch', torch.__version__, 'cuda', torch.cuda.is_available())" >> "%LOG%" 2>&1
if %errorlevel% neq 0 (
  echo [WARN] Some dep import failed - see Fix_Venv-gpu.log, but venv is created.
  "%VENV_PY%" -c "import torch; print('torch', torch.__version__)" 2>&1
) else (
  echo [Setup] ALL DEPS OK.
)

REM ---------- 7. TransNetV2 is NOT pip - check bundled nunif ----------
if exist "%DATA_DIR%\nunif\utils\transnetv2.py" (
  echo [Setup] TransNetV2 OK: bundled nunif\utils\transnetv2.py found.
) else if exist "%INSTALL_DIR%\nunif\utils\transnetv2.py" (
  echo [Setup] TransNetV2 OK: nunif\utils\transnetv2.py found.
) else (
  echo [WARN] TransNetV2 NOT found: nunif\utils\transnetv2.py missing.
  echo [WARN] It is NOT a pip package - it ships inside the installer.
  echo [WARN] Re-run the installer, do not delete the nunif folder.
)

echo.
echo ============================================================
echo  DONE. Now double-click Mini_2dTo3d_SBS.exe
echo  Log: Fix_Venv-gpu.log
echo ============================================================
echo [%date% %time%] setup DONE >> "%LOG%"
pause
exit /b 0

:END_FAIL
echo.
echo [Setup] FAILED - see Fix_Venv-gpu.log
pause
exit /b 1
