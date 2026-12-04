@echo off
setlocal
cd /d "%~dp0"
if not exist "_update_retrain" (
  echo Run this from the folder that contains _update_retrain ^(the project folder^).
  pause & exit /b 1
)
set PY=python
if exist "venv\Scripts\python.exe" set PY=venv\Scripts\python.exe
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
%PY% _update_retrain\tools\apply_retrain.py %*
echo.
pause
