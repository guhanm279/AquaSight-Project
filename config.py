"""Central settings for AquaSight. Every threshold from the design document lives here."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _f(name, default):
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return float(default)


# ---- paths -------------------------------------------------------------
DB_PATH = ROOT / "database" / "aquasight.db"
UPLOAD_DIR = ROOT / "static" / "uploaded_photos"
DATASET_DIR = ROOT / "dataset"
MODEL_DIR = ROOT / "ai_model" / "model"
LABELS_PATH = ROOT / "ai_model" / "labels.json"
KERAS_MODEL_PATHS = [MODEL_DIR / "aquasight_flood_model.h5", MODEL_DIR / "aquasight_flood_model.keras"]
LITE_MODEL_PATH = MODEL_DIR / "aquasight_lite_model.joblib"

# ---- pilot area (default: Bengaluru) ---------------------
# ---- pilot area: Bengaluru city ----
DEFAULT_LAT = _f("PILOT_LAT", 12.9716)
DEFAULT_LON = _f("PILOT_LON", 77.5946)
PILOT_NAME = os.getenv("PILOT_NAME", "Bengaluru City")
PILOT_RADIUS_KM = _f("PILOT_RADIUS_KM", 30)
APP_TIMEZONE = os.getenv("APP_TIMEZONE", "Asia/Kolkata")
CARTO_API_KEY = os.getenv("CARTO_API_KEY", "cb1_5lii_1_7f4b8ad7c707ccbe3b487d17").strip()

# ---- AI verification (design doc section 8) ---------------------------------
VERIFY_THRESHOLD = 0.70      # Flood >= 70%  -> Verified
REVIEW_THRESHOLD = 0.50      # 50-69%        -> Needs Review
STALE_PHOTO_HOURS = 24       # photo EXIF time older than this -> Needs Review
DUPLICATE_PHOTO_HAMMING = 4  # perceptual-hash distance treated as "same photo"
DUPLICATE_PHOTO_LOOKBACK_H = 48
MAX_UPLOAD_MB = 10
MAX_DESCRIPTION_CHARS = 500
MAX_LANDMARK_CHARS = 120

# ---- hotspots & hazard score (sections 9-10) ---------------------------------
HOTSPOT_RADIUS_M = 100
HOTSPOT_WINDOW_MIN = 60
SEVERITY_SCORE = {"Low": 2, "Medium": 5, "High": 8}
MODERATE_SCORE = 4.0
ALERT_SCORE = 7.0
ALERT_HIGH_REPORTS = 3       # 3+ High reports inside HOTSPOT_WINDOW_MIN -> High alert
ACTIVE_WINDOW_HOURS = _f("ACTIVE_WINDOW_HOURS", 6)  # an alert expires when its newest report is older than this

# ---- rainfall (section 11) -----------------------------------------------------
RAIN_PRESETS = {"No rain": 0.0, "Light rain": 1.0, "Moderate rain": 5.0, "Heavy rain": 10.0}

# ---- secrets (.env) -------------------------------------------------------------
def admin_credentials():
    return (os.getenv("ADMIN_USERNAME", "aquasight_admin"),
            os.getenv("ADMIN_PASSWORD", "change_this_password"))


def admin_password_is_default():
    return admin_credentials()[1] == "change_this_password"


def telegram_credentials():
    return os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), os.getenv("TELEGRAM_CHAT_ID", "").strip()
