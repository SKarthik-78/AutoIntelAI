@echo off
setlocal
set "DEST=C:\AutoIntelAI"
if not "%~1"=="" set "DEST=%~1"
if not exist "%DEST%\backend" (echo Project not found at %DEST% & pause & exit /b 1)
set "SRC=%~dp0files"
for %%D in (frontend tests) do xcopy /Y /Q "%SRC%\%%D\*.py" "%DEST%\%%D\" >nul
if not exist "%DEST%\docs" mkdir "%DEST%\docs"
xcopy /Y /Q "%SRC%\docs\*" "%DEST%\docs\" >nul
echo Update applied to %DEST%. Read docs\GOOGLE_LOGIN_SETUP.txt for Google sign-in.
pause
