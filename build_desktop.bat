@echo off
REM Build the AutoIntel desktop app into dist\AutoIntelAI\AutoIntelAI.exe  (run on Windows, from the project root)
REM   1) python -m venv .venv  &  .venv\Scripts\activate
REM   2) pip install -r requirements-desktop.txt
REM   3) build_desktop.bat
python -m PyInstaller --noconfirm --clean --windowed --name AutoIntelAI ^
  --paths . ^
  --collect-submodules backend --collect-submodules voice ^
  --hidden-import sqlalchemy.dialects.sqlite ^
  --add-data "dataset;dataset" --add-data "model;model" --add-data "assets;assets" ^
  frontend\pyside_dashboard.py
echo.
echo Done. Run dist\AutoIntelAI\AutoIntelAI.exe  (it uses the database next to the app - copy your database folder and .env beside the exe).
