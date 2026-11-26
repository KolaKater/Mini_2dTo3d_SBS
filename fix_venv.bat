@echo off
REM Fix broken .venv-gpu: delete it and recreate with system python
REM Run this ONLY if you want to run the app locally from source.
REM The installer does NOT need this - it creates .venv-gpu fresh on the user's PC.
chcp 65001 >nul
cd /d "%~dp0"
echo Deleting broken .venv-gpu ...
rmdir /s /q .venv-gpu
echo Recreating .venv-gpu with system python ...
python -m venv .venv-gpu
".venv-gpu\Scripts\python.exe" --version
echo If this still says "Diese App kann nicht...", your system python is 32-bit or blocked by Defender.
echo Install Python 3.11 64-bit from python.org and retry.
pause
