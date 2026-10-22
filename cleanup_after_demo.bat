@echo off
setlocal
cd /d "%~dp0"
set "PY=venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
echo This will turn DEMO_LOGIN off and move demo leftovers into _to_delete_after_demo (nothing is deleted).
echo.
"%PY%" tools\cleanup_after_demo.py
echo.
set /p GO=Type YES to do it, anything else to cancel: 
if /i "%GO%"=="YES" (
  "%PY%" tools\cleanup_after_demo.py --apply
) else (
  echo Cancelled. Nothing was changed.
)
pause
