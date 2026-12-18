"""💳 P2P to'ldirish boti.

Mijoz: summa kiritadi → bot karta rekvizitini beradi → «✅ To'ladim» → chek skrinshoti.
Admin: chek bilan xabar oladi va Telegram'da yoki panelda tasdiqlaydi / rad etadi — mijozga natija boradi.
Barcha matnlar, tugmalar va kartalar paneldan sozlanadi (p2p_db.TEXTS, BUTTONS).
"""
import asyncio
import html
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

import database as db
import p2p_db as p
from bots import common
from bots.common import local_time, require_subscription

log = logging.getLogger("bot.p2p")
router = Router(name="p2p")

COMMANDS = [
    BotCommand(command="start", description="Bosh menyu"),
    BotCommand(command="pay", description="Balansni to'ldirish"),
    BotCommand(command="history", description="To'lovlarim"),
    BotCommand(command="help", description="Yordam"),
]
REJECT_REASONS = ("Pul tushmadi", "Chek noto'g'ri", "Summa mos emas")


def ikb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=p.button("btn_topup"))],
        [KeyboardButton(text=p.button("btn_history")), KeyboardButton(text=p.button("btn_help"))],
    ])


def cancel_kb(rid: int | None = None) -> InlineKeyboardMarkup:
    return ikb([InlineKeyboardButton(text=p.button("btn_cancel"), callback_data=f"pp:x:{rid or 0}")])


def pay_kb(rid: int) -> InlineKeyboardMarkup:
    return ikb([InlineKeyboardButton(text=p.button("btn_paid"), callback_data=f"pp:paid:{rid}")],
               [InlineKeyboardButton(text=p.button("btn_cancel"), callback_data=f"pp:x:{rid}")])


def admin_kb(rid: int) -> InlineKeyboardMarkup:
    return ikb([InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pa:ok:{rid}"),
                InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pa:no:{rid}")])


# ---------------- Ro'yxatdan o'tish (ixtiyoriy) ----------------

def phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True, is_persistent=True,
                               keyboard=[[KeyboardButton(text=p.button("btn_phone"), request_contact=True)]])


async def registered(bot: Bot, chat_id: int, user) -> bool:
    if user.id in common.admin_ids() or not p.needs_phone(user.id):
        return True
    await bot.send_message(chat_id, p.render("ask_phone", name=html.escape(user.first_name or "")),
                           reply_markup=phone_kb())
    return False


@router.message(F.contact)
async def on_contact(message: Message, bot: Bot):
    u, c = message.from_user, message.contact
    db.add_user(u.id, u.full_name, u.username)
    if c.user_id != u.id:
        await message.answer("❗ Iltimos, o'zingizning raqamingizni yuboring — pastdagi tugmani bosing.",
                             reply_markup=phone_kb())
        return
    if not p.save_phone(u.id, c.phone_number):
        await message.answer("❗ Raqam noto'g'ri. Iltimos, tugma orqali yuboring.", reply_markup=phone_kb())
        return
    if await require_subscription(bot, message.chat.id, u.id):
        await send_welcome(bot, message.chat.id, u)


# ---------------- Bosh menyu ----------------

async def send_welcome(bot: Bot, chat_id: int, user) -> None:
    await bot.send_message(chat_id, p.render("welcome", name=html.escape(user.first_name or "")),
                           reply_markup=menu())


class P2PHooks(common.Hooks):
    async def after_subscribed(self, bot, chat_id, user, payload, via_join):
        if payload == "pay":
            await start_topup(bot, chat_id, user)
        elif not via_join:
            await send_welcome(bot, chat_id, user)


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    p.set_state(u.id, None)
    if not await registered(bot, message.chat.id, u):
        return
    if await require_subscription(bot, message.chat.id, u.id):
        await send_welcome(bot, message.chat.id, u)


@router.message(Command("pay"))
async def cmd_pay(message: Message, bot: Bot):
    await on_topup_button(message, bot)


@router.message(Command("history"))
async def cmd_history(message: Message):
    await show_history(message)


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(p.render("help"), reply_markup=menu())


@router.message(Command("stat"))
async def cmd_stat(message: Message):
    if not common.is_admin(message):
        return
    s = p.stats()
    await message.answer(f"📊 <b>Statistika</b>\n\n🔎 Tekshirish kerak: <b>{s['review']}</b>\n"
                         f"⏳ To'lov kutilmoqda: {s['waiting']}\n\nBugun: <b>{p.money(s['today_sum'])} so'm</b> "
                         f"({s['today_count']} ta)\nJami: {p.money(s['total_sum'])} so'm ({s['total_count']} ta)")


async def on_topup_button(message: Message, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    p.set_state(u.id, None)
    if not await registered(bot, message.chat.id, u):
        return
    if await require_subscription(bot, message.chat.id, u.id, "pay"):
        await start_topup(bot, message.chat.id, u)


# ---------------- To'ldirish jarayoni ----------------

async def start_topup(bot: Bot, chat_id: int, user) -> None:
    r = p.open_request(user.id)
    if r:  # bitta ochiq to'lov: avval uni yakunlasin (kartani behuda band qilmaslik uchun)
        await bot.send_message(chat_id, p.render("has_open"))
        await bot.send_message(chat_id, p.render("requisites", **p.request_vals(r)), reply_markup=pay_kb(r["id"]))
        return
    if not p.cards(active_only=True):
        await bot.send_message(chat_id, p.render("no_card"), reply_markup=menu())
        return
    if p.setting("p2p_ask_account") == "1":
        p.set_state(user.id, "account")
        last = p.last_account(user.id)
        rows = []
        if last:
            rows.append([InlineKeyboardButton(text=f"🆔 {last}"[:60], callback_data="pp:acc")])
        rows.append([InlineKeyboardButton(text=p.button("btn_cancel"), callback_data="pp:x:0")])
        await bot.send_message(chat_id, p.render("ask_account"), reply_markup=ikb(*rows))
    else:
        await ask_amount(bot, chat_id, user.id, "")


async def ask_amount(bot: Bot, chat_id: int, user_id: int, account: str) -> None:
    p.set_state(user_id, "amount", {"account": account})
    quick = p.quick_amounts()
    rows = [[InlineKeyboardButton(text=f"{p.money(a)} so'm", callback_data=f"pp:amt:{a}") for a in quick[i:i + 2]]
            for i in range(0, len(quick), 2)]
    rows.append([InlineKeyboardButton(text=p.button("btn_cancel"), callback_data="pp:x:0")])
    await bot.send_message(chat_id, p.render("ask_amount", min=p.money(p.int_setting("p2p_min")),
                                             max=p.money(p.int_setting("p2p_max")), account=html.escape(account)),
                           reply_markup=ikb(*rows))


async def give_requisites(bot: Bot, chat_id: int, user_id: int, account: str, amount: int) -> None:
    r = p.create_request(user_id, account, amount)
    p.set_state(user_id, None)
    if not r:
        await bot.send_message(chat_id, p.render("no_card"), reply_markup=menu())
        return
    await bot.send_message(chat_id, p.render("requisites", **p.request_vals(r)), reply_markup=pay_kb(r["id"]))


@router.callback_query(F.data == "pp:acc")
async def cb_last_account(cb: CallbackQuery, bot: Bot):
    acc = p.last_account(cb.from_user.id)
    await cb.answer()
    if acc and p.get_state(cb.from_user.id)[0] == "account":
        await ask_amount(bot, cb.message.chat.id, cb.from_user.id, acc)


@router.callback_query(F.data.startswith("pp:amt:"))
async def cb_amount(cb: CallbackQuery, bot: Bot):
    state, data = p.get_state(cb.from_user.id)
    await cb.answer()
    amount = p.check_amount(cb.data.split(":")[2])
    if state != "amount" or amount is None:
        return
    await give_requisites(bot, cb.message.chat.id, cb.from_user.id, data.get("account", ""), amount)


@router.callback_query(F.data.startswith("pp:paid:"))
async def cb_paid(cb: CallbackQuery):
    rid = int(cb.data.split(":")[2])
    r = p.get_request(rid)
    if not r or r["user_id"] != cb.from_user.id or r["status"] not in p.OPEN:
        await cb.answer("Bu to'lov allaqachon yakunlangan", show_alert=True)
        return
    p.set_state(cb.from_user.id, "receipt", {"rid": rid})
    await cb.answer()
    await cb.message.answer(p.render("ask_receipt", **p.request_vals(r)), reply_markup=cancel_kb(rid))


@router.callback_query(F.data.startswith("pp:x:"))
async def cb_cancel(cb: CallbackQuery):
    rid = int(cb.data.split(":")[2])
    p.set_state(cb.from_user.id, None)
    if rid:
        p.cancel_request(rid, cb.from_user.id)
    await cb.answer()
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await cb.message.answer(p.render("cancelled"), reply_markup=menu())


@router.message(F.photo | F.document)
async def on_receipt(message: Message, bot: Bot):
    u = message.from_user
    state, data = p.get_state(u.id)
    if state != "receipt":  # «To'ladim» bosilmagan bo'lsa ham — ochiq to'lov bo'lsa, chek shunga
        r = p.latest_open(u.id)
        if not r:
            await message.answer("Avval to'lov oching: menyudagi tugmani bosing 👇", reply_markup=menu())
            return
        data = {"rid": r["id"]}
    if message.photo:
        file_id, kind = message.photo[-1].file_id, "photo"
    elif message.document and (message.document.mime_type or "").startswith(("image/", "application/pdf")):
        file_id, kind = message.document.file_id, "document"
    else:
        await message.answer("Iltimos, chekning <b>rasmini</b> (skrinshot) yuboring 📸")
        return
    r = p.attach_receipt(data.get("rid", 0), u.id, file_id, kind)
    p.set_state(u.id, None)
    if not r:
        await message.answer("Bu to'lov allaqachon yakunlangan.", reply_markup=menu())
        return
    await message.answer(p.render("receipt_received", **p.request_vals(r)), reply_markup=menu())
    phone = None
    with db.get_db() as conn:
        row = conn.execute("SELECT phone FROM users WHERE id=?", (u.id,)).fetchone()
        phone = row["phone"] if row else None
    caption = p.admin_caption(r, u.full_name, u.username, phone)
    sent = []
    for admin_id in common.admin_ids():
        try:
            send = bot.send_photo if kind == "photo" else bot.send_document
            m = await send(admin_id, file_id, caption=caption, reply_markup=admin_kb(r["id"]))
            sent.append([admin_id, m.message_id])
        except Exception as e:
            log.warning("Adminga (%s) chek yuborilmadi: %s", admin_id, e)
    p.set_admin_msgs(r["id"], sent)


# ---------------- Admin: Telegram'dan tasdiqlash ----------------

async def close_admin_msgs(bot: Bot, r) -> None:
    """Natijani barcha adminlardagi xabarga yozib, tugmalarni olib tashlaydi."""
    base = p.admin_caption(r, "", None, None)
    with db.get_db() as conn:
        u = conn.execute("SELECT full_name, username, phone FROM users WHERE id=?", (r["user_id"],)).fetchone()
    if u:
        base = p.admin_caption(r, u["full_name"], u["username"], u["phone"])
    for chat_id, msg_id in p.admin_msgs(r):
        try:
            await bot.edit_message_caption(chat_id=chat_id, message_id=msg_id, caption=base + p.decision_line(r),
                                           reply_markup=None)
        except Exception:
            pass


@router.callback_query(F.data.startswith("pa:"))
async def cb_admin(cb: CallbackQuery, bot: Bot):
    if not common.is_admin(cb):
        await cb.answer("Faqat adminlar uchun", show_alert=True)
        return
    _, action, rid = cb.data.split(":")[:3]
    rid = int(rid)
    who = f"@{cb.from_user.username}" if cb.from_user.username else cb.from_user.full_name
    if action == "ok":
        r = p.approve(rid, who)
        if not r:
            await cb.answer("Allaqachon ko'rib chiqilgan", show_alert=True)
            return
        await cb.answer("Tasdiqlandi ✅")
        await notify_user(bot, r)
        await close_admin_msgs(bot, r)
    elif action == "no":  # sababni tanlash
        r = p.get_request(rid)
        if not r or r["status"] not in ("review", "waiting", "expired"):
            await cb.answer("Allaqachon ko'rib chiqilgan", show_alert=True)
            return
        await cb.answer()
        rows = [[InlineKeyboardButton(text=t, callback_data=f"pa:r{i}:{rid}")] for i, t in enumerate(REJECT_REASONS)]
        rows.append([InlineKeyboardButton(text="✍️ Boshqa sabab yozish", callback_data=f"pa:rw:{rid}")])
        rows.append([InlineKeyboardButton(text="↩️ Orqaga", callback_data=f"pa:back:{rid}")])
        try:
            await cb.message.edit_reply_markup(reply_markup=ikb(*rows))
        except Exception:
            pass
    elif action == "back":
        await cb.answer()
        try:
            await cb.message.edit_reply_markup(reply_markup=admin_kb(rid))
        except Exception:
            pass
    elif action == "rw":
        db.add_user(cb.from_user.id, cb.from_user.full_name, cb.from_user.username)
        p.set_state(cb.from_user.id, "reject_reason", {"rid": rid})
        await cb.answer()
        await cb.message.answer(f"✍️ To'lov #{rid} uchun rad etish sababini yozing:")
    elif action.startswith("r") and action[1:].isdigit() and int(action[1:]) < len(REJECT_REASONS):
        await do_reject(cb.answer, bot, rid, who, REJECT_REASONS[int(action[1:])])


async def do_reject(reply, bot: Bot, rid: int, who: str, reason: str) -> None:
    r = p.reject(rid, who, reason)
    if not r:
        await reply("Allaqachon ko'rib chiqilgan")
        return
    await reply("Rad etildi ❌")
    await notify_user(bot, r)
    await close_admin_msgs(bot, r)


async def notify_user(bot: Bot, r) -> None:
    key = "approved" if r["status"] == "approved" else "rejected"
    try:
        await bot.send_message(r["user_id"], p.render(key, **p.request_vals(r)), reply_markup=menu())
    except Exception:
        pass


# ---------------- To'lovlarim ----------------

async def show_history(message: Message) -> None:
    rows = p.user_requests(message.from_user.id, 10)
    if not rows:
        await message.answer(p.render("history_empty"), reply_markup=menu())
        return
    lines = [f"🧾 <b>Oxirgi to'lovlar</b>\n"]
    for r in rows:
        amount = r["credited"] or r["amount"]
        lines.append(f"#{r['id']} · {p.money(amount)} so'm · {p.STATUS.get(r['status'], r['status'])}\n"
                     f"<i>{local_time(r['created_at'])}</i>")
    await message.answer("\n".join(lines), reply_markup=menu())


# ---------------- Matnli xabarlar ----------------

@router.message(F.text)
async def on_text(message: Message, bot: Bot):
    u, text = message.from_user, message.text.strip()
    db.add_user(u.id, u.full_name, u.username)
    if text == p.button("btn_topup"):
        await on_topup_button(message, bot)
        return
    if text == p.button("btn_history"):
        p.set_state(u.id, None)
        await show_history(message)
        return
    if text == p.button("btn_help"):
        p.set_state(u.id, None)
        await message.answer(p.render("help"), reply_markup=menu())
        return
    state, data = p.get_state(u.id)
    if state == "reject_reason" and common.is_admin(message):
        p.set_state(u.id, None)
        who = f"@{u.username}" if u.username else u.full_name
        await do_reject(message.answer, bot, data.get("rid", 0), who, text[:200])
        return
    if not await registered(bot, message.chat.id, u):
        return
    if state == "account":
        acc = p.check_account(text)
        if acc is None:
            await message.answer(p.render("bad_account"), reply_markup=cancel_kb())
            return
        await ask_amount(bot, message.chat.id, u.id, acc)
    elif state == "amount":
        amount = p.check_amount(text)
        if amount is None:
            await message.answer(p.render("bad_amount", min=p.money(p.int_setting("p2p_min")),
                                          max=p.money(p.int_setting("p2p_max"))), reply_markup=cancel_kb())
            return
        await give_requisites(bot, message.chat.id, u.id, data.get("account", ""), amount)
    elif state == "receipt":
        await message.answer("Iltimos, chekning <b>rasmini</b> (skrinshot) yuboring 📸", reply_markup=cancel_kb(data.get("rid")))
    else:
        await message.answer(p.render("welcome", name=html.escape(u.first_name or "")), reply_markup=menu())


# ---------------- Fon ishi: to'lov vaqti tugashi ----------------

async def expiry_worker(bot: Bot) -> None:
    while True:
        try:
            for r in p.expire_old():
                try:
                    await bot.send_message(r["user_id"], p.render("expired", **p.request_vals(r)),
                                           reply_markup=pay_kb(r["id"]))
                except Exception:
                    pass
        except Exception as e:
            log.warning("Muddati o'tgan to'lovlarni tekshirishda xato: %s", e)
        await asyncio.sleep(60)


def setup() -> tuple[Router, list]:
    common.HOOKS = P2PHooks()
    return router, [expiry_worker]
