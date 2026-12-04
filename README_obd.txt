AutoIntel AI - OBD-II live device stream

1. Unzip INTO C:\AutoIntelAI, then double-click apply_obd.bat (tests run; any failure undoes the change).
2. Demo with no car:   python tools\obd_stream.py --customer-id 1 --mock --once --dry-run
3. Real car (ELM327 USB/Bluetooth adapter):  pip install obd
   python tools\obd_stream.py --customer-id 1 --key YOUR_DEVICE_API_KEY --port COM4
   (DEVICE_API_KEY must also be set in the API's .env)
Sends: engine temperature (exact), battery health (ESTIMATED from voltage), fuel efficiency (if the car reports fuel rate).
Tyre pressure, brake wear and odometer are not standard OBD-II readings, so they are not sent.
Undo: venv\Scripts\python.exe _update_obd\tools\apply_obd.py --undo
