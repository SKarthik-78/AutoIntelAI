@echo off
set DEST=C:\AutoIntelAI
if not exist "%DEST%\backend" (echo %DEST% not found - edit DEST in this file & pause & exit /b 1)
if not exist "%DEST%\tools" mkdir "%DEST%\tools"
if not exist "%DEST%\reports" mkdir "%DEST%\reports"
copy /Y backend\*.py "%DEST%\backend\"
copy /Y frontend\*.py "%DEST%\frontend\"
copy /Y tests\*.py "%DEST%\tests\"
copy /Y tools\*.py "%DEST%\tools\"
copy /Y reports\* "%DEST%\reports\"
copy /Y README.md "%DEST%\"
echo Done. Restart the API and the dashboard.
pause
