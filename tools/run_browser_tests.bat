@echo off
REM Installs Playwright once, then runs the browser test so it is no longer skipped.
call .venv\Scripts\activate
pip install playwright pytest-playwright
python -m playwright install chromium
python -m pytest tests\test_e2e_browser.py -q -rs
pause
