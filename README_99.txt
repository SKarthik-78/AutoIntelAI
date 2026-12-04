AutoIntel AI - final update (99%)

1. Unzip INTO C:\AutoIntelAI (you get apply_99.bat and a _update99 folder next to your code).
2. Double-click apply_99.bat. It takes about 10 minutes (it runs your whole test suite at the end).
3. Read the list: ok = applied, done = was already there, skip = not changed.
   If any test fails, that change is undone automatically. If the final full test run fails, everything is rolled back.
4. To undo later: venv\Scripts\python.exe _update99\tools\apply_99.py --undo
5. Then: git add -A ; git commit -m "Final update" ; git push   (check git status first; do not commit .env)
