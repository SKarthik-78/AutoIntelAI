@echo off
setlocal
cd /d "%~dp0"
if not exist "_update99" (
  echo Run this from the folder that contains _update99 ^(the project folder^).
  pause & exit /b 1
)
set PY=python
if exist "venv\Scripts\python.exe" set PY=venv\Scripts\python.exe
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
%PY% -m pip install --quiet pypdf ruff
%PY% _update99\tools\apply_99.py %*
echo.
pause
