"""
backend/config.py
AutoIntel AI Configuration File
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATASET_FOLDER = PROJECT_ROOT / "dataset"
MODEL_FOLDER = PROJECT_ROOT / "model"
DATABASE_FOLDER = PROJECT_ROOT / "database"
UPLOAD_FOLDER = PROJECT_ROOT / "uploads"
REPORT_FOLDER = PROJECT_ROOT / "reports"
ASSET_FOLDER = PROJECT_ROOT / "assets"

DATASET_FOLDER.mkdir(exist_ok=True)
MODEL_FOLDER.mkdir(exist_ok=True)
DATABASE_FOLDER.mkdir(exist_ok=True)
UPLOAD_FOLDER.mkdir(exist_ok=True)
REPORT_FOLDER.mkdir(exist_ok=True)
ASSET_FOLDER.mkdir(exist_ok=True)

EXCEL_DATASET = DATASET_FOLDER / "AutoIntelAI_250_User_Vehicle_Details.xlsx"
CSV_DATASET = DATASET_FOLDER / "vehicle_dataset.csv"

MODEL_PATH = MODEL_FOLDER / "vehicle_model.pkl"
LABEL_ENCODER_PATH = MODEL_FOLDER / "label_encoders.pkl"
TARGET_ENCODER_PATH = MODEL_FOLDER / "target_encoder.pkl"

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATABASE_FOLDER / 'autointel.db'}")

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

# SMTP_HOST / SMTP_PORT are accepted as aliases (a common .env naming).
EMAIL_HOST = os.getenv("EMAIL_HOST") or os.getenv("SMTP_HOST") or "smtp.gmail.com"
EMAIL_PORT = int(os.getenv("EMAIL_PORT") or os.getenv("SMTP_PORT") or 587)
EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS", "autointelai.project@gmail.com")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
DEFAULT_EMAIL_TO = os.getenv("DEFAULT_EMAIL_TO", EMAIL_ADDRESS)

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE = os.getenv("TWILIO_PHONE") or os.getenv("TWILIO_NUMBER") or ""

# No hard-coded default: a public default key would let anyone forge tokens.
SECRET_KEY = os.getenv("SECRET_KEY", "")
TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", 8 * 3600))

VOICE_LANGUAGE = os.getenv("VOICE_LANGUAGE", "en")
VOICE_RATE = int(os.getenv("VOICE_RATE", 170))
VOICE_VOLUME = float(os.getenv("VOICE_VOLUME", 1.0))

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", 8000))
API_URL = os.getenv("API_URL", f"http://{API_HOST}:{API_PORT}")

APP_NAME = "AutoIntel AI"
APP_VERSION = "1.0.0"
COMPANY = "AutoIntel AI"

SUPPORTED_COMPANIES = ["BMW", "Mercedes-Benz"]
RISK_LEVELS = ["Low", "Medium", "High"]

DEFAULT_CONFIDENCE = 95
DEFAULT_RECOMMENDATION = "Schedule preventive maintenance."