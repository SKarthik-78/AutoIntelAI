AutoIntel AI - automatic retraining trigger

1. Unzip INTO C:\AutoIntelAI (you get apply_retrain.bat and a _update_retrain folder).
2. Double-click apply_retrain.bat (runs your tests; any failure undoes the change).
3. To switch it on, add to .env:  RETRAIN_AUTO=1   then restart the API.
   RETRAIN_DAYS=7  RETRAIN_ONLY_ON_DRIFT=1  RETRAIN_APPLY=0 (preview only; admin approves)
4. Admin endpoints: GET /model/auto-retrain (status), POST /model/auto-retrain/run (run now).
Undo: venv\Scripts\python.exe _update_retrain\tools\apply_retrain.py --undo
