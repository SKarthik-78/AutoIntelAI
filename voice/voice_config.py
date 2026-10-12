"""
voice_config.py
----------------------------------------------------
AutoIntel AI

Voice Assistant Configuration
----------------------------------------------------
"""

import os

# ====================================================
# FastAPI Backend
# ====================================================

FASTAPI_URL = os.getenv("FASTAPI_URL", "http://127.0.0.1:8000/chat")

# ====================================================
# Whisper Configuration
# ====================================================

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "tiny")
WHISPER_LANGUAGE = os.getenv("WHISPER_LANGUAGE", "en")

# ====================================================
# Microphone Configuration
# ====================================================

SAMPLE_RATE = int(os.getenv("SAMPLE_RATE", 16000))
CHANNELS = 1
RECORD_DURATION = int(os.getenv("RECORD_DURATION", 5))

# ====================================================
# Audio Files
# ====================================================

OUTPUT_AUDIO = "voice/output.wav"

# ====================================================
# Piper Configuration
# ====================================================

PIPER_EXE = os.getenv("PIPER_EXE", r"C:\piper\piper.exe")
_LOCAL_VOICE = os.path.join("voice", "voices", "en_US-lessac-medium.onnx")
_DEFAULT_VOICE = _LOCAL_VOICE if os.path.exists(_LOCAL_VOICE) else r"C:\piper\voices\en_US-lessac-medium.onnx"
VOICE_MODEL = os.getenv("VOICE_MODEL", _DEFAULT_VOICE)

# ====================================================
# AI Assistant
# ====================================================

ASSISTANT_NAME = "AutoIntel AI"

WELCOME_MESSAGE = (
    "Hello! I am AutoIntel AI. "
    "How can I help you with your vehicle today?"
)

NO_SPEECH_MESSAGE = "I couldn't hear you. Please try again."

SERVER_ERROR_MESSAGE = "Unable to connect to the AutoIntel AI server."

# ====================================================
# Debug
# ====================================================

DEBUG = True