"""Barcha bot turlari uchun umumiy qism: majburiy obuna (zayavka ham), reklama yuborish, yordamchilar."""
import asyncio
import html
import logging
from datetime import datetime, timedelta, timezone

from aiogram import Bot, F, Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import CallbackQuery, ChatJoinRequest, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup

import config
import database as db
from config import BROADCAST_RATE, TZ_OFFSET

log = logging.getLogger("bot")
router = Router(name="common")
BOT_USERNAME = ""

SUBS_TEXT = (
    "❗ Botdan foydalanish uchun quyidagi kanallarga obuna bo'ling.\n\n"
    "Obuna bo'lgach <b>✅ Tekshirish</b> tugmasini bosing."
)
OK_STATUSES = {"creator", "administrator", "member"}
MEMBER_CACHE_TTL = 300  # obuna bo'lganlik natijasi 5 daqiqa eslab qolinadi (Telegram'ga kamroq so'rov)
_member_cache: dict[tuple[str, int], float] = {}


class Hooks:
    """Bot turi (kino, stars...) o'zining xatti-harakatini shu yerga ulaydi."""

    async def after_subscribed(self, bot: Bot, chat_id: int, user, payload: str, via_join: bool) -> None:
        """Foydalanuvchi barcha kanallarga obuna bo'lgach (yoki zayavka yuborgach) nima qilish."""

    def extra_subs_rows(self) -> list[list[InlineKeyboardButton]]:
        """Obuna xabari ostiga qo'shimcha tugmalar (masalan, Premium)."""
        return []


HOOKS = Hooks()


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def chat_ref(chat_id: str):
    return int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id


def local_time(utc_str: str | None) -> str:
    """Bazadagi UTC vaqtni mahalliy ko'rinishga (dd.mm.YYYY HH:MM)."""
    if not utc_str:
        return "—"
    d = datetime.strptime(str(utc_str)[:19], "%Y-%m-%d %H:%M:%S") + timedelta(hours=TZ_OFFSET)
    return d.strftime("%d.%m.%Y %H:%M")


def money(n) -> str:
    return f"{int(n or 0):,}".replace(",", " ")


def admin_ids() -> list[int]:
    """Botning Telegram adminlari (panel → Bot sozlamalari). Bo'sh bo'lsa — .env dagi ADMIN_IDS."""
    raw = db.get_setting("admin_ids")
    ids = [int(x) for x in raw.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()] if raw else []
    return ids or list(config.ADMIN_IDS)


def is_admin(event) -> bool:
    return bool(event.from_user) and event.from_user.id in admin_ids()


async def notify_admins(bot: Bot, text: str, **kwargs) -> None:
    for admin_id in admin_ids():
        try:
            await bot.send_message(admin_id, text, **kwargs)
        except Exception:
            pass


# ---------------- Majburiy obuna ----------------

async def get_unsubscribed(bot: Bot, user_id: int) -> list:
    """Foydalanuvchi obuna bo'lmagan faol kanallar ro'yxati."""
    if user_id in admin_ids() or db.is_premium(user_id):
        return []
    missing = []
    now_ts = asyncio.get_running_loop().time()
    for ch in db.get_active_channels():
        key = (ch["chat_id"], user_id)
        if _member_cache.get(key, 0) > now_ts:
            continue
        # Zayavkali kanal: so'rov yuborgan bo'lsa yetarli (qabul qilinishi shart emas)
        if ch["join_request"] and db.has_join_request(user_id, ch["chat_id"]):
            _member_cache[key] = now_ts + MEMBER_CACHE_TTL
            continue
        try:
            member = await bot.get_chat_member(chat_ref(ch["chat_id"]), user_id)
        except Exception as e:  # bot kanalda admin bo'lmasa — foydalanuvchini to'smaymiz
            log.warning("Kanal %s ni tekshirib bo'lmadi: %s", ch["chat_id"], e)
            continue
        status = getattr(member.status, "value", member.status)
        if status in OK_STATUSES or (status == "restricted" and getattr(member, "is_member", False)):
            _member_cache[key] = now_ts + MEMBER_CACHE_TTL
            continue
        missing.append(ch)
    if len(_member_cache) > 50_000:  # xotira o'smasligi uchun eskilarini tozalash
        for k in [k for k, v in _member_cache.items() if v <= now_ts]:
            _member_cache.pop(k, None)
    return missing


def subs_keyboard(channels: list, payload: str = "") -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"➕ {ch['title']}", url=ch["invite_link"])] for ch in channels]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data=f"check:{payload}"[:64])])
    rows.extend(HOOKS.extra_subs_rows())
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def require_subscription(bot: Bot, chat_id: int, user_id: int, payload: str = "") -> bool:
    """Obuna bo'lmagan bo'lsa — kanallar ro'yxatini yuboradi va False qaytaradi.
    payload eslab qolinadi: zayavka yoki «Tekshirish»dan keyin shu amal davom ettiriladi."""
    missing = await get_unsubscribed(bot, user_id)
    if not missing:
        return True
    db.set_last_code(user_id, payload or None)
    await bot.send_message(chat_id, SUBS_TEXT, reply_markup=subs_keyboard(missing, payload))
    return False


@router.callback_query(F.data.startswith("check:"))
async def cb_check(cb: CallbackQuery, bot: Bot):
    payload = cb.data.split(":", 1)[1]
    missing = await get_unsubscribed(bot, cb.from_user.id)
    if missing:
        await cb.answer("❗ Hali barcha kanallarga obuna bo'lmadingiz", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=subs_keyboard(missing, payload))
        except TelegramBadRequest:
            pass
        return

    await cb.answer("✅ Rahmat! Obuna tasdiqlandi")
    try:
        await cb.message.delete()
    except TelegramBadRequest:
        pass
    if payload == db.get_last_code(cb.from_user.id):
        db.set_last_code(cb.from_user.id, None)
    await HOOKS.after_subscribed(bot, cb.message.chat.id, cb.from_user, payload, False)


@router.chat_join_request()
async def on_join_request(req: ChatJoinRequest, bot: Bot):
    """Zayavka keldi: qayd qilamiz (qabul qilmaymiz). Hamma kanal bajarilgan bo'lsa — amalni davom ettiramiz."""
    chat_id = str(req.chat.id)
    if chat_id not in {c["chat_id"] for c in db.get_active_channels()}:
        return
    link = req.invite_link.invite_link if req.invite_link else None
    db.add_join_request(req.from_user.id, chat_id, link)
    user_chat = getattr(req, "user_chat_id", None) or req.from_user.id
    try:
        missing = await get_unsubscribed(bot, req.from_user.id)
        if missing:
            await bot.send_message(user_chat, "✅ So'rovingiz qabul qilindi!\n\nYana quyidagi kanallar qoldi 👇",
                                   reply_markup=subs_keyboard(missing, db.get_last_code(req.from_user.id) or ""))
            return
        payload = db.get_last_code(req.from_user.id) or ""
        if payload:
            db.set_last_code(req.from_user.id, None)
        await HOOKS.after_subscribed(bot, user_chat, req.from_user, payload, True)
    except Exception as e:  # foydalanuvchi botni ishga tushirmagan bo'lishi mumkin — muhim emas
        log.info("Zayavkadan keyin xabar yuborilmadi (%s): %s", req.from_user.id, e)


# ---------------- Reklama / xabar yuborish (admin paneldan navbatga qo'yiladi) ----------------

class FatalBroadcastError(Exception):
    """Xabarning o'zida xato (noto'g'ri HTML, post topilmadi...) — yuborishni to'xtatamiz."""


def build_markup(rows: list[list[dict]]) -> InlineKeyboardMarkup | None:
    if not rows:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=b["text"], url=b["url"]) for b in row] for row in rows]
    )


async def send_broadcast_message(bot: Bot, b: dict, user_id: int, markup) -> None:
    if b["mode"] == "copy":
        await bot.copy_message(user_id, chat_ref(b["from_chat_id"]), b["message_id"], reply_markup=markup)
        return

    if not b["media_type"]:
        await bot.send_message(user_id, b["text"], reply_markup=markup)
        return

    media = b["media_file_id"] or FSInputFile(b["media_path"])
    caption = b["text"] or None
    if b["media_type"] == "photo":
        msg = await bot.send_photo(user_id, media, caption=caption, reply_markup=markup)
        file_id = msg.photo[-1].file_id
    elif b["media_type"] == "video":
        msg = await bot.send_video(user_id, media, caption=caption, reply_markup=markup, supports_streaming=True)
        file_id = msg.video.file_id
    else:
        msg = await bot.send_document(user_id, media, caption=caption, reply_markup=markup)
        file_id = msg.document.file_id

    if not b["media_file_id"]:  # faylni bir marta yuklaymiz, keyin file_id bilan yuboramiz
        b["media_file_id"] = file_id
        db.update_broadcast(b["id"], media_file_id=file_id)


async def deliver(bot: Bot, b: dict, user_id: int, markup) -> str:
    """'ok' | 'blocked' | 'failed' qaytaradi, xabar xato bo'lsa FatalBroadcastError."""
    for _ in range(3):
        try:
            await send_broadcast_message(bot, b, user_id, markup)
            return "ok"
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except TelegramForbiddenError:
            return "blocked"
        except TelegramBadRequest as e:
            err = str(e).lower()
            if "chat not found" in err or "deactivated" in err or "user not found" in err:
                return "blocked"
            raise FatalBroadcastError(str(e)) from e
        except TelegramNetworkError:
            await asyncio.sleep(3)
    return "failed"


async def run_broadcast(bot: Bot, row) -> None:
    b = dict(row)
    bid = b["id"]
    markup = build_markup(db.parse_buttons(b["buttons"]))

    if b["status"] == "pending":
        total = len(admin_ids()) if b["is_test"] else db.broadcast_audience(bool(b.get("skip_premium")))
        db.update_broadcast(bid, status="running", started_at=now(), total=total)
        log.info("Xabar #%s yuborilmoqda (%s ta)", bid, total)

    sent, failed, last_id = b["sent"], b["failed"], b["last_user_id"]
    delay = 1 / max(BROADCAST_RATE, 1)

    try:
        while True:
            ids = [i for i in admin_ids() if i > last_id] if b["is_test"] else db.broadcast_user_ids(last_id, skip_premium=bool(b.get("skip_premium")))
            if b["is_test"]:
                ids.sort()
            if not ids:
                break
            for n, uid in enumerate(ids, 1):
                result = await deliver(bot, b, uid, markup)
                if result == "ok":
                    sent += 1
                else:
                    failed += 1
                    if result == "blocked" and not b["is_test"]:
                        db.mark_blocked(uid)
                last_id = uid
                if n % 20 == 0:
                    db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
                    if db.get_broadcast(bid)["status"] == "cancelled":
                        log.info("Xabar #%s bekor qilindi", bid)
                        return
                await asyncio.sleep(delay)
            db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
            if db.get_broadcast(bid)["status"] == "cancelled":
                return
        db.update_broadcast(bid, status="done", finished_at=now())
        log.info("Xabar #%s tugadi: %s yuborildi, %s xato", bid, sent, failed)
    except asyncio.CancelledError:
        # bot to'xtatilmoqda (masalan, yangilash) — joyini saqlaymiz, qayta ishga tushganda davom etadi
        db.update_broadcast(bid, sent=sent, failed=failed, last_user_id=last_id)
        log.info("Xabar #%s to'xtatildi, %s-foydalanuvchidan davom etadi", bid, last_id)
        raise
    except FatalBroadcastError as e:
        db.update_broadcast(bid, status="failed", error=str(e)[:500], sent=sent, failed=failed,
                            last_user_id=last_id, finished_at=now())
        log.error("Xabar #%s to'xtatildi: %s", bid, e)
    except Exception as e:
        db.update_broadcast(bid, status="failed", error=f"Kutilmagan xato: {e}"[:500], sent=sent,
                            failed=failed, last_user_id=last_id, finished_at=now())
        log.exception("Xabar #%s da xato", bid)


async def broadcast_worker(bot: Bot) -> None:
    while True:
        try:
            b = db.next_broadcast()
            if b:
                await run_broadcast(bot, b)
                continue
        except Exception:
            log.exception("Broadcast worker xatosi")
        await asyncio.sleep(3)

