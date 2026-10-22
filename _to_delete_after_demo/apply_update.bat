@echo off
setlocal
set "DEST=C:\AutoIntelAI"
if not "%~1"=="" set "DEST=%~1"
if not exist "%DEST%\frontend" (echo Project not found at %DEST% & pause & exit /b 1)
set "SRC=%~dp0files"
xcopy /Y /Q "%SRC%\frontend\*.py" "%DEST%\frontend\" >nul
xcopy /Y /Q "%SRC%\tests\*.py" "%DEST%\tests\" >nul
echo Language update applied. Restart Streamlit.
pause
