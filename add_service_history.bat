@echo off
rem Adds past service bookings (with bills) for every service centre. Run once; it never doubles the data.
set DEST=C:\AutoIntelAI
if not exist "%DEST%\backend" (echo %DEST% not found - edit DEST in this file & pause & exit /b 1)
if not exist "%DEST%\tools" mkdir "%DEST%\tools"
copy /Y tools\seed_service_history.py "%DEST%\tools\"
copy /Y tests\test_service_history.py "%DEST%\tests\"
cd /d "%DEST%"
python tools\seed_service_history.py %*
echo.
echo Done. Refresh the dashboard: Bookings now lists the past services. The CSV copy is in reports\service_history.csv
echo To remove only this sample history later:  python tools\seed_service_history.py --remove
pause
