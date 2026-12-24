@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "from importlib.metadata import version; import sys; sys.exit(version('dig-drink-commerce')!='0.12.0')" 2>nul
  if not errorlevel 1 goto ready
)
python.exe -X utf8 tools\bootstrap.py --fetch --try-rust --try-scan
if errorlevel 1 goto failed
:ready
".venv\Scripts\python.exe" -X utf8 -m dig_drink_commerce --ui
if not errorlevel 1 exit /b 0
:failed
echo Please check Git, Python 3.10+ and uv 0.12.x. See README.md for setup steps.
pause
exit /b 1
