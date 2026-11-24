@echo off
REM Adds PDF-manual indexing to the offline RAG. Your own rag_pipeline.py is replaced ONLY if it is the one I wrote earlier.
set DST=C:\AutoIntelAI
if not exist "%DST%\rag\manuals" mkdir "%DST%\rag\manuals"
copy /Y rag\manuals\*.pdf "%DST%\rag\manuals\" >nul
findstr /C:"Offline RAG: retrieves the best passages" "%DST%\rag\AutoIntel_RAG_Files\rag_pipeline.py" >nul
if %errorlevel%==0 (
  copy /Y "%DST%\rag\AutoIntel_RAG_Files\rag_pipeline.py" "%DST%\rag\AutoIntel_RAG_Files\rag_pipeline.bak" >nul
  copy /Y rag\AutoIntel_RAG_Files\rag_pipeline.py "%DST%\rag\AutoIntel_RAG_Files\" >nul
  copy /Y tests\test_rag_manuals.py "%DST%\tests\" >nul
  echo RAG updated: PDF and .txt manuals in rag\manuals are now indexed.
) else (
  echo Your original rag_pipeline.py was kept - not replaced. Only the sample PDF was added.
)
cd /d "%DST%" && call .venv\Scripts\activate
pip install pypdf PySide6 >nul
python -m pytest -q
echo.
echo Put your own vehicle manual PDFs in %DST%\rag\manuals and restart the backend.
pause
