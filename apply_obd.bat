@echo off
setlocal
cd /d "%~dp0"
if not exist "_update_obd" (
  echo Run this from the folder that contains _update_obd ^(the project folder^).
  pause & exit /b 1
)
set PY=python
if exist "venv\Scripts\python.exe" set PY=venv\Scripts\python.exe
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
%PY% _update_obd\tools\apply_obd.py %*
echo.
pause
