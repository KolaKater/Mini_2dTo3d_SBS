@echo off
REM Creat_venv.bat - double-click to (re)create .venv-gpu WITHOUT the launcher.
REM Run this on a PC where Mini_2dTo3d_SBS.exe says the venv is broken / never created it.
REM Visible console + Create_venv.log. Do NOT close the window until it says DONE.
title Mini 2D to 3D SBS - Create .venv-gpu
cd /d "%~dp0"
echo ============================================================
echo  Mini 2D to 3D SBS - creating .venv-gpu ...
echo  Folder: %CD%
echo  This downloads ~2.5 GB (torch) on first run. Do NOT close this window.
echo  Log: Create_venv.log
echo ============================================================
echo.

REM --- find a real Python (the frozen exe is NOT Python) ---
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py -3.11"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY if exist "C:\Program Files\Python311\python.exe" set "PY=C:\Program Files\Python311\python.exe"
if not defined PY if exist "C:\Program Files (x86)\Python311\python.exe" set "PY=C:\Program Files (x86)\Python311\python.exe"

if not defined PY (
    echo [Creat_venv] No Python found. Downloading Python 3.11.9 with PowerShell ...
    powershell -NoProfile -Command "Invoke-WebRequest -Uri https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe -OutFile '%TEMP%\python-3.11.9-amd64.exe'"
    if exist "%TEMP%\python-3.11.9-amd64.exe" (
        echo [Creat_venv] Installing Python silently ^(per-user, no admin needed^) ...
        "%TEMP%\python-3.11.9-amd64.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_pip=1
        del "%TEMP%\python-3.11.9-amd64.exe" >nul 2>nul
    )
    if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    if not defined PY (
        echo [Creat_venv] Python auto-install FAILED ^(no internet / python.org blocked^).
        echo [Creat_venv] Install it manually once:
        echo   https://www.python.org/downloads/release/python-3.11.9/
        echo   ^(tick 'Add python.exe to PATH'^)
        echo Press any key to close.
        pause >nul
        exit /b 5
    )
)

%PY% "%~dp0Creat_venv.py" "%CD%"
set "RC=%ERRORLEVEL%"
echo.
if %RC% EQU 0 (
    echo ============================================================
    echo  DONE. .venv-gpu is ready. Now double-click Mini_2dTo3d_SBS.exe
    echo ============================================================
) else (
    echo ============================================================
    echo  FAILED (code %RC%). Do NOT ignore this.
    echo  1) Open Create_venv.log next to this BAT and read the last lines.
    echo  2) Most common cause: no internet / download.pytorch.org blocked / disk full.
    echo  3) Fix the internet, then double-click this BAT again (repair mode).
    echo ============================================================
)
echo Press any key to close.
pause >nul
exit /b %RC%
