"""Umumiy sozlamalar (.env fayldan o'qiladi)."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:  # python-dotenv o'rnatilmagan bo'lsa, oddiy env ishlatiladi
    pass

BOT_TOKEN = os.getenv("BOT_TOKEN", "")

# Telegram ID'lar (vergul bilan): obuna tekshiruvidan o'tmaydi, test-xabarlar shularga boradi
ADMIN_IDS = [
    int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()
]

DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "kino.db"))
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", str(BASE_DIR / "media")))  # reklama uchun yuklangan rasm/videolar

# Web admin panel
SECRET_KEY = os.getenv("SECRET_KEY", "")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
PANEL_HOST = os.getenv("PANEL_HOST", "127.0.0.1")
PANEL_PORT = int(os.getenv("PANEL_PORT", "8000"))

# Paneldagi vaqtlar uchun soat mintaqasi (UTC dan farq, soat). O'zbekiston: 5
TZ_OFFSET = int(os.getenv("TZ_OFFSET", "5"))

# Reklama tezligi (xabar/soniya). Telegram limiti ~30.
BROADCAST_RATE = float(os.getenv("BROADCAST_RATE", "20"))
