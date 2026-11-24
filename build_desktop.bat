@echo off
REM Builds the Windows desktop app: dist\AutoIntelAI.exe
call .venv\Scripts\activate
pip install pyinstaller
pyinstaller --noconfirm --clean AutoIntel_Desktop.spec
if exist dist\AutoIntelAI.exe (echo BUILD OK: dist\AutoIntelAI.exe) else (echo BUILD FAILED)
pause
