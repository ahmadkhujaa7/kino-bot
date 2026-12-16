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

# Birinchi (kino) botning bazasi va media papkasi — 2.x versiyadan qolgan joyida ishlatiladi
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "kino.db"))
MEDIA_DIR = Path(os.getenv("MEDIA_DIR", str(BASE_DIR / "media")))  # reklama uchun yuklangan rasm/videolar

# Platforma: adminlar, botlar ro'yxati, ruxsatlar
PANEL_DB = os.getenv("PANEL_DB", str(BASE_DIR / "panel.db"))
# Paneldan qo'shilgan har bir botning alohida bazasi va fayllari: BOTS_DIR/<id>/bot.db, BOTS_DIR/<id>/media
BOTS_DIR = Path(os.getenv("BOTS_DIR", str(BASE_DIR / "data" / "bots")))

# Panelning tashqi manzili (Click/Payme qaytish havolalari va webhook manzillari uchun), masalan https://panel.example.uz
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")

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
