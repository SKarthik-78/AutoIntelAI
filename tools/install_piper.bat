@echo off
REM Downloads Piper (offline neural voice) to C:\piper. Needs internet once.
if not exist C:\piper mkdir C:\piper
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip' -OutFile C:\piper\piper.zip; Expand-Archive C:\piper\piper.zip C:\piper_tmp -Force; Copy-Item C:\piper_tmp\piper\* C:\piper -Recurse -Force; Remove-Item C:\piper_tmp,C:\piper\piper.zip -Recurse -Force; Invoke-WebRequest 'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx' -OutFile C:\piper\en_US-lessac-medium.onnx; Invoke-WebRequest 'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json' -OutFile C:\piper\en_US-lessac-medium.onnx.json"
if exist C:\piper\piper.exe (echo Piper installed.) else (echo Download failed - check internet.)
pause
