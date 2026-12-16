"""⭐ Stars sotuvchi bot: Telegram Stars va Telegram Premium.

Foydalanuvchi balansini to'ldiradi (karta + chek, Click yoki Payme), balansdan buyurtma qiladi.
Admin Stars/Premium'ni qo'lda yuboradi va panelda «Bajarildi» bosadi — foydalanuvchiga xabar boradi.
Qo'shimcha: referal (do'stni taklif qilish), promokodlar, yetmagan summani to'ldirgach buyurtma avtomatik davom etadi.
Yangi foydalanuvchi avval telefon raqamini yuborib ro'yxatdan o'tadi (panelda o'chirib qo'yish mumkin).
"""
import html
import logging
import re

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

import database as db
import payments
import stars_db as st
from bots import common
from bots.common import is_admin, local_time, money, require_subscription

log = logging.getLogger("bot.stars")
router = Router(name="stars")

COMMANDS = [
    BotCommand(command="start", description="Bosh menyu"),
    BotCommand(command="buy", description="⭐ Stars sotib olish"),
    BotCommand(command="premium", description="💎 Telegram Premium"),
    BotCommand(command="balance", description="💰 Hisobim"),
    BotCommand(command="promo", description="🎁 Promokod"),
    BotCommand(command="help", description="💬 Yordam"),
]

BTN_BUY, BTN_PREMIUM, BTN_ACCOUNT, BTN_TOPUP = "⭐ Stars sotib olish", "💎 Telegram Premium", "💰 Hisobim", "➕ Hisobni to'ldirish"
BTN_ORDERS, BTN_INVITE, BTN_PROMO, BTN_HELP = "🧾 Buyurtmalarim", "👥 Do'stlarni taklif qilish", "🎁 Promokod", "💬 Yordam"
MENU_BUTTONS = (BTN_BUY, BTN_PREMIUM, BTN_ACCOUNT, BTN_TOPUP, BTN_ORDERS, BTN_INVITE, BTN_PROMO, BTN_HELP)
USERNAME_RE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")
STATUS = {"pending": "⏳ Kutilmoqda", "done": "✅ Bajarildi", "cancelled": "❌ Bekor qilingan"}
MAX_TOPUP = 50_000_000


def menu() -> ReplyKeyboardMarkup:
    row2 = [KeyboardButton(text=BTN_ACCOUNT), KeyboardButton(text=BTN_TOPUP)]
    first = [KeyboardButton(text=BTN_BUY)]
    if st.premium_plans():
        first.append(KeyboardButton(text=BTN_PREMIUM))
    row3 = [KeyboardButton(text=BTN_ORDERS)]
    if st.int_setting("st_ref_percent") > 0:
        row3.append(KeyboardButton(text=BTN_INVITE))
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        first, row2, row3, [KeyboardButton(text=BTN_PROMO), KeyboardButton(text=BTN_HELP)],
    ])


def ikb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(**b) for b in row] for row in rows])


CANCEL_ROW = [{"text": "❌ Bekor qilish", "callback_data": "st:cancel"}]


def item_title(d: dict) -> str:
    if d.get("product") == "premium":
        return f"💎 Telegram Premium {d['months']} oy"
    return f"⭐ {money(d['stars'])} Stars"


class StarsHooks(common.Hooks):
    async def after_subscribed(self, bot, chat_id, user, payload, via_join):
        if via_join:
            await bot.send_message(chat_id, "✅ So'rovingiz qabul qilindi!", reply_markup=menu())
        if payload == "buy":
            await show_buy(bot, chat_id)
        elif payload == "premium":
            await show_premium(bot, chat_id)
        elif payload == "topup":
            await show_topup(bot, chat_id)
        elif not via_join:
            await send_welcome(bot, chat_id, user)


async def send_welcome(bot: Bot, chat_id: int, user) -> None:
    text = st.setting("st_welcome_text").replace("{name}", html.escape(user.first_name or ""))
    await bot.send_message(chat_id, text, reply_markup=menu())


# ---------------- Ro'yxatdan o'tish ----------------

BTN_PHONE = "📱 Raqamni yuborish"


def phone_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True, is_persistent=True,
                               keyboard=[[KeyboardButton(text=BTN_PHONE, request_contact=True)]])


async def ask_phone(bot: Bot, chat_id: int, user) -> None:
    await bot.send_message(
        chat_id,
        f"👋 Assalomu alaykum, <b>{html.escape(user.first_name or '')}</b>!\n\n"
        "Botdan foydalanish uchun ro'yxatdan o'ting: pastdagi <b>«📱 Raqamni yuborish»</b> tugmasini bosing.\n\n"
        "<i>Raqamingiz faqat buyurtmalar bo'yicha bog'lanish uchun kerak.</i>",
        reply_markup=phone_keyboard())


async def registered(bot: Bot, chat_id: int, user) -> bool:
    """Ro'yxatdan o'tmagan bo'lsa — raqam so'raydi va False qaytaradi. Adminlar tekshirilmaydi."""
    if user.id in common.admin_ids() or not st.needs_phone(user.id):
        return True
    await ask_phone(bot, chat_id, user)
    return False


@router.message(F.contact)
async def on_contact(message: Message, bot: Bot):
    u, c = message.from_user, message.contact
    db.add_user(u.id, u.full_name, u.username)
    if c.user_id != u.id:
        await message.answer("❗ Iltimos, boshqa odamning emas, <b>o'zingizning</b> raqamingizni yuboring — "
                             "pastdagi tugmani bosing.", reply_markup=phone_keyboard())
        return
    ok, result = st.save_phone(u.id, c.phone_number)
    if not ok:
        await message.answer("❗ " + result, reply_markup=ReplyKeyboardRemove())
        return
    st.set_state(u.id, None)
    await message.answer(f"✅ Ro'yxatdan o'tdingiz! Raqamingiz: <code>{result}</code>", reply_markup=menu())
    if await require_subscription(bot, message.chat.id, u.id):
        await send_welcome(bot, message.chat.id, u)


# ---------------- Bosh menyu ----------------

@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, command: CommandObject | None = None):
    u = message.from_user
    with db.get_db() as conn:
        is_new = conn.execute("SELECT 1 FROM users WHERE id=?", (u.id,)).fetchone() is None
    db.add_user(u.id, u.full_name, u.username)
    args = (command.args or "") if command else ""
    if is_new and args.startswith("ref_") and args[4:].isdigit():
        if st.set_referrer(u.id, int(args[4:])):
            try:
                await bot.send_message(int(args[4:]), f"👥 Havolangiz orqali yangi do'st qo'shildi: "
                                                      f"<b>{html.escape(u.first_name or '')}</b>")
            except Exception:
                pass
    st.set_state(u.id, None)
    if not await registered(bot, message.chat.id, u):
        return
    if await require_subscription(bot, message.chat.id, u.id):
        await send_welcome(bot, message.chat.id, u)


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(st.setting("st_support_text") + f"\n\n🆔 Sizning ID: <code>{message.from_user.id}</code>")


@router.message(Command("stat"), is_admin)
async def cmd_stat(message: Message):
    s, x = db.stats(), st.stats()
    await message.answer(
        f"📊 <b>Statistika</b>\n\n👥 Foydalanuvchilar: {s['users']} (bugun +{s['today']})\n"
        f"🧾 Kutilayotgan buyurtmalar: {x['pending_orders']}\n💳 Tekshirilmagan cheklar: {x['pending_topups']}\n"
        f"⭐ Sotilgan: {money(x['stars_sold'])} Stars · 💎 Premium: {x['premium_sold']}\n"
        f"💵 Bugungi tushum: {money(x['revenue_today'])} so'm\n📈 Sof foyda: {money(x['sales'] - x['cost'])} so'm"
    )


@router.callback_query(F.data == "st:cancel")
async def cb_cancel(cb: CallbackQuery):
    st.set_state(cb.from_user.id, None)
    await cb.answer("Bekor qilindi")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await cb.message.answer("❌ Bekor qilindi.", reply_markup=menu())


# ---------------- Stars sotib olish ----------------

async def show_buy(bot: Bot, chat_id: int) -> None:
    rows = [[{"text": f"⭐ {money(p['stars'])} — {money(p['price'])} so'm", "callback_data": f"st:pk:{p['id']}"}]
            for p in st.packages()]
    if st.int_setting("st_price_per_star") > 0:
        rows.append([{"text": "✏️ Boshqa miqdor", "callback_data": "st:pk:custom"}])
    if not rows:
        await bot.send_message(chat_id, "Hozircha sotuvda paket yo'q. Keyinroq urinib ko'ring 🙏")
        return
    await bot.send_message(chat_id, "⭐ <b>Necha Stars kerak?</b>\n\nPaketni tanlang 👇", reply_markup=ikb(*rows))


@router.message(Command("buy"))
async def cmd_buy(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_BUY)


def star_cost(stars: int) -> int:
    return stars * st.int_setting("st_cost_per_star")


@router.callback_query(F.data.startswith("st:pk:"))
async def cb_package(cb: CallbackQuery, bot: Bot):
    if not await registered(bot, cb.message.chat.id, cb.from_user):
        await cb.answer()
        return
    key = cb.data.split(":", 2)[2]
    await cb.answer()
    if key == "custom":
        st.set_state(cb.from_user.id, "custom_amount")
        await cb.message.answer(
            f"✏️ Necha Stars kerak? Raqam yozing.\n\nMinimal: {money(st.int_setting('st_min_stars'))}, "
            f"maksimal: {money(st.int_setting('st_max_stars'))} ⭐", reply_markup=ikb(CANCEL_ROW))
        return
    p = st.get_package(int(key)) if key.isdigit() else None
    if not p or not p["is_active"]:
        await cb.message.answer("Bu paket endi mavjud emas. Qaytadan tanlang.")
        return
    await ask_recipient(cb.message, cb.from_user, {"product": "stars", "stars": p["stars"], "price": p["price"],
                                                   "cost": star_cost(p["stars"])})


# ---------------- Telegram Premium ----------------

async def show_premium(bot: Bot, chat_id: int) -> None:
    plans = st.premium_plans()
    if not plans:
        await bot.send_message(chat_id, "Hozircha Premium sotuvda yo'q. Keyinroq urinib ko'ring 🙏")
        return
    rows = [[{"text": f"💎 {p['months']} oy — {money(p['price'])} so'm", "callback_data": f"st:pp:{p['id']}"}]
            for p in plans]
    await bot.send_message(chat_id, "💎 <b>Telegram Premium</b>\n\nPremium sovg'a sifatida ko'rsatilgan akkauntga "
                                    "yuboriladi. Muddatni tanlang 👇", reply_markup=ikb(*rows))


@router.message(Command("premium"))
async def cmd_premium(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_PREMIUM)


@router.callback_query(F.data.startswith("st:pp:"))
async def cb_premium_plan(cb: CallbackQuery, bot: Bot):
    if not await registered(bot, cb.message.chat.id, cb.from_user):
        await cb.answer()
        return
    key = cb.data.split(":", 2)[2]
    await cb.answer()
    p = st.get_premium_plan(int(key)) if key.isdigit() else None
    if not p or not p["is_active"]:
        await cb.message.answer("Bu tarif endi mavjud emas. Qaytadan tanlang.")
        return
    await ask_recipient(cb.message, cb.from_user, {"product": "premium", "months": p["months"], "stars": 0,
                                                   "price": p["price"], "cost": p["cost"]})


# ---------------- Qabul qiluvchi va tasdiqlash ----------------

async def ask_recipient(message: Message, user, item: dict) -> None:
    st.set_state(user.id, "recipient", item)
    rows = []
    if user.username:
        rows.append([{"text": f"👤 O'zimga (@{user.username})", "callback_data": "st:self"}])
    rows.append(CANCEL_ROW)
    what = "Premium" if item["product"] == "premium" else "Stars"
    await message.answer(
        f"{item_title(item)} — {money(item['price'])} so'm\n\n"
        f"{what} qaysi akkauntga yuborilsin? <b>@username</b> ni yozing"
        + (" yoki pastdagi tugmani bosing 👇" if user.username else ":"),
        reply_markup=ikb(*rows))


@router.callback_query(F.data == "st:self")
async def cb_self(cb: CallbackQuery):
    state, data = st.get_state(cb.from_user.id)
    await cb.answer()
    if state != "recipient" or not cb.from_user.username:
        await cb.message.answer("Iltimos, qaytadan boshlang.", reply_markup=menu())
        return
    await ask_confirm(cb.message, cb.from_user.id, {**data, "recipient": cb.from_user.username})


async def ask_confirm(message: Message, user_id: int, item: dict) -> None:
    bal = st.balance(user_id)
    discount, promo = st.pending_discount(user_id, item["price"])
    total = item["price"] - discount
    st.set_state(user_id, "confirm", item)
    text = f"🧾 <b>Buyurtmani tasdiqlang</b>\n\n{item_title(item)} → @{html.escape(item['recipient'])}\n"
    if discount:
        text += (f"💵 Narxi: <s>{money(item['price'])}</s> <b>{money(total)} so'm</b>\n"
                 f"🎁 Chegirma {promo['value']}% ({html.escape(promo['code'])}): −{money(discount)} so'm\n")
    else:
        text += f"💵 Narxi: <b>{money(total)} so'm</b>\n"
    text += f"💰 Balansingiz: {money(bal)} so'm"
    if bal < total:
        missing = total - bal
        fill = max(missing, st.int_setting("st_min_topup"))
        text += (f"\n\n❗ Balans yetarli emas — yana <b>{money(missing)} so'm</b> kerak.\n"
                 "To'ldirsangiz, buyurtma <b>avtomatik</b> rasmiylashtiriladi.")
        kb = ikb([{"text": f"➕ {money(fill)} so'm to'ldirish", "callback_data": "st:fill"}], CANCEL_ROW)
    else:
        kb = ikb([{"text": "✅ Tasdiqlash", "callback_data": "st:ok"}], CANCEL_ROW)
    await message.answer(text, reply_markup=kb)


async def announce_order(bot: Bot, user, oid: int) -> None:
    o = st.get_order(oid)
    await common.notify_admins(
        bot, f"🆕 <b>Buyurtma #{oid}</b>\n{st.order_title(o)} → @{html.escape(o['recipient'])}\n"
             f"💵 {money(o['price'])} so'm" + (f" (chegirma −{money(o['discount'])})" if o["discount"] else "")
             + f"\n👤 {html.escape(user.full_name)} (<code>{user.id}</code>)\n\nPanelda bajaring.")


@router.callback_query(F.data == "st:ok")
async def cb_confirm(cb: CallbackQuery, bot: Bot):
    if not await registered(bot, cb.message.chat.id, cb.from_user):
        await cb.answer()
        return
    state, data = st.get_state(cb.from_user.id)
    if state != "confirm":
        await cb.answer("Buyurtma eskirgan, qaytadan boshlang", show_alert=True)
        return
    oid = st.place_order(cb.from_user.id, data)
    if oid is None:
        await cb.answer("Balans yetarli emas", show_alert=True)
        return
    st.set_state(cb.from_user.id, None)
    st.set_pending_order(cb.from_user.id, None)
    await cb.answer("✅ Qabul qilindi")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    o = st.get_order(oid)
    await cb.message.answer(
        f"✅ <b>Buyurtma #{oid} qabul qilindi!</b>\n\n{st.order_title(o)} → @{html.escape(o['recipient'])}\n"
        f"💵 Balansdan yechildi: {money(o['price'])} so'm\n⏳ Navbatda: <b>{st.queue_position(oid)}-o'rin</b>\n\n"
        "Tayyor bo'lganda xabar beraman.", reply_markup=menu())
    await announce_order(bot, cb.from_user, oid)


@router.callback_query(F.data == "st:fill")
async def cb_fill(cb: CallbackQuery, bot: Bot):
    """Yetmagan summani to'ldirish: buyurtma saqlanadi va to'lov tasdiqlangach avtomatik yaratiladi."""
    state, data = st.get_state(cb.from_user.id)
    await cb.answer()
    if state != "confirm":
        await cb.message.answer("Buyurtma eskirgan, qaytadan boshlang.", reply_markup=menu())
        return
    discount, _ = st.pending_discount(cb.from_user.id, data["price"])
    missing = data["price"] - discount - st.balance(cb.from_user.id)
    st.set_pending_order(cb.from_user.id, data)
    st.set_state(cb.from_user.id, "fill", {"amount": max(missing, st.int_setting("st_min_topup"))})
    await show_topup(bot, cb.message.chat.id)


# ---------------- Hisobni to'ldirish ----------------

def topup_methods() -> list[tuple[str, str]]:
    methods = []
    if st.setting("st_card_number"):
        methods.append(("card", "💳 Karta orqali (chek bilan)"))
    if st.setting("click_enabled") == "1" and st.setting("click_service_id") and st.setting("click_merchant_id"):
        methods.append(("click", "🔵 Click"))
    if st.setting("payme_enabled") == "1" and st.setting("payme_merchant_id"):
        methods.append(("payme", "🟢 Payme"))
    return methods


async def show_topup(bot: Bot, chat_id: int) -> None:
    methods = topup_methods()
    if not methods:
        await bot.send_message(chat_id, "To'lov usullari hali sozlanmagan. Adminga murojaat qiling: /help")
        return
    rows = [[{"text": title, "callback_data": f"st:tm:{key}"}] for key, title in methods]
    await bot.send_message(chat_id, "➕ <b>Hisobni to'ldirish</b>\n\nTo'lov usulini tanlang 👇", reply_markup=ikb(*rows))


@router.callback_query(F.data == "st:topup")
async def cb_topup(cb: CallbackQuery, bot: Bot):
    if not await registered(bot, cb.message.chat.id, cb.from_user):
        await cb.answer()
        return
    await cb.answer()
    await show_topup(bot, cb.message.chat.id)


@router.callback_query(F.data.startswith("st:tm:"))
async def cb_topup_method(cb: CallbackQuery, bot: Bot):
    if not await registered(bot, cb.message.chat.id, cb.from_user):
        await cb.answer()
        return
    method = cb.data.split(":", 2)[2]
    await cb.answer()
    if method not in dict(topup_methods()):
        await cb.message.answer("Bu usul hozir mavjud emas.")
        return
    state, data = st.get_state(cb.from_user.id)
    if state == "fill":  # summa allaqachon ma'lum (yetmagan qism)
        await start_topup(cb.message, bot, cb.from_user, method, data["amount"])
        return
    st.set_state(cb.from_user.id, "topup_amount", {"method": method})
    await cb.message.answer(
        f"💵 Qancha summa kiritasiz? (so'mda, raqam bilan)\n\nMinimal: <b>{money(st.int_setting('st_min_topup'))} so'm</b>",
        reply_markup=ikb(CANCEL_ROW))


async def start_topup(message: Message, bot: Bot, user, method: str, amount: int) -> None:
    auto = "\n\n🧾 To'lov tasdiqlangach buyurtmangiz <b>avtomatik</b> rasmiylashtiriladi." \
        if st.get_pending_order(user.id) else ""
    if method == "card":
        tid = st.create_topup(user.id, amount, "card")
        st.set_state(user.id, "cheque", {"topup_id": tid})
        owner = st.setting("st_card_owner")
        await message.answer(
            f"💳 <b>Karta orqali to'lov #{tid}</b>\n\n"
            f"Quyidagi kartaga <b>{money(amount)} so'm</b> o'tkazing:\n\n"
            f"<code>{html.escape(st.setting('st_card_number'))}</code>"
            + (f"\n👤 {html.escape(owner)}" if owner else "")
            + "\n\nTo'lovdan so'ng <b>chek rasmini (skrinshot)</b> shu yerga yuboring 📸" + auto,
            reply_markup=ikb(CANCEL_ROW))
        return

    tid = st.create_topup(user.id, amount, method)
    st.set_state(user.id, None)
    back = f"https://t.me/{common.BOT_USERNAME}" if common.BOT_USERNAME else ""
    if method == "payme":
        url = payments.payme_checkout_url(st.setting("payme_merchant_id"), tid, amount, back,
                                          test=st.setting("payme_test") == "1")
    else:
        url = payments.click_pay_url(st.setting("click_service_id"), st.setting("click_merchant_id"), tid, amount, back)
    await message.answer(
        f"🧾 <b>To'lov #{tid}</b> — {money(amount)} so'm\n\nPastdagi tugma orqali to'lang. "
        "To'lov o'tishi bilan balansingiz <b>avtomatik</b> to'ldiriladi ✅" + auto,
        reply_markup=ikb([{"text": f"💳 {'Payme' if method == 'payme' else 'Click'} orqali to'lash", "url": url}]))


@router.message(F.photo | F.document)
async def on_cheque(message: Message, bot: Bot):
    state, data = st.get_state(message.from_user.id)
    if state != "cheque":
        return
    if message.photo:
        file_id = message.photo[-1].file_id
    elif message.document and (message.document.mime_type or "").startswith(("image/", "application/pdf")):
        file_id = message.document.file_id
    else:
        await message.answer("Iltimos, chek <b>rasmini</b> yuboring 📸")
        return
    tid = data["topup_id"]
    st.attach_cheque(tid, file_id)
    st.set_state(message.from_user.id, None)
    t = st.get_topup(tid)
    await message.answer(
        f"✅ Chek qabul qilindi (to'lov #{tid}).\n\nAdmin tekshirgach balansingizga <b>{money(t['amount'])} so'm</b> "
        "qo'shiladi va sizga xabar beraman.", reply_markup=menu())
    u = message.from_user
    caption = (f"💳 <b>Chek #{tid}</b> — {money(t['amount'])} so'm\n👤 {html.escape(u.full_name)} (<code>{u.id}</code>)"
               "\n\nPanelda tasdiqlang.")
    for admin_id in common.admin_ids():
        try:
            if message.photo:
                await bot.send_photo(admin_id, file_id, caption=caption)
            else:
                await bot.send_document(admin_id, file_id, caption=caption)
        except Exception:
            pass


# ---------------- Hisob, buyurtmalar, taklif, promokod ----------------

async def show_account(message: Message, user) -> None:
    orders = st.user_orders(user.id, 1000)
    bought = sum(o["stars"] for o in orders if o["status"] == "done" and o["product"] == "stars")
    prem = sum(1 for o in orders if o["status"] == "done" and o["product"] == "premium")
    discount, promo = st.pending_discount(user.id, 100)
    text = (f"💰 <b>Hisobingiz</b>\n\nBalans: <b>{money(st.balance(user.id))} so'm</b>\n"
            f"⭐ Sotib olingan: {money(bought)} Stars" + (f"\n💎 Premium: {prem} marta" if prem else "")
            + (f"\n🎁 Keyingi buyurtmaga chegirma: {promo['value']}%" if promo else "")
            + f"\n🆔 ID: <code>{user.id}</code>")
    await message.answer(text, reply_markup=ikb([{"text": "➕ Hisobni to'ldirish", "callback_data": "st:topup"}]))


async def show_orders(message: Message, user) -> None:
    orders = st.user_orders(user.id, 10)
    if not orders:
        await message.answer("Hali buyurtma yo'q. «⭐ Stars sotib olish» ni bosing.")
        return
    lines = []
    for o in orders:
        status = STATUS.get(o["status"], o["status"])
        if o["status"] == "pending":
            status += f" · navbatda {st.queue_position(o['id'])}-o'rin"
        lines.append(f"#{o['id']} · {st.order_title(o)} → @{html.escape(o['recipient'])}\n"
                     f"     {status} · {local_time(o['created_at'])}")
    await message.answer("🧾 <b>Oxirgi buyurtmalar</b>\n\n" + "\n\n".join(lines))


async def show_invite(message: Message, user) -> None:
    pct = st.int_setting("st_ref_percent")
    if pct <= 0 or not common.BOT_USERNAME:
        await message.answer("Taklif dasturi hozir faol emas.")
        return
    link = f"https://t.me/{common.BOT_USERNAME}?start=ref_{user.id}"
    r = st.referral_stats(user.id)
    share = f"https://t.me/share/url?url={link}&text=" + "Telegram Stars va Premium'ni shu botdan oling ⭐"
    await message.answer(
        f"👥 <b>Do'stlarni taklif qiling</b>\n\nDo'stingiz havolangiz orqali kelib, hisobini to'ldirsa — "
        f"har bir to'ldirishdan <b>{pct}%</b> sizning balansingizga tushadi.\n\n"
        f"🔗 Havolangiz:\n<code>{link}</code>\n\n👤 Taklif qilganlar: <b>{r['count']}</b>\n"
        f"💰 Ishlangan: <b>{money(r['earned'])} so'm</b>",
        reply_markup=ikb([{"text": "📤 Do'stlarga yuborish", "url": share}]))


@router.message(Command("balance"))
async def cmd_balance(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_ACCOUNT)


@router.message(Command("promo"))
async def cmd_promo(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_PROMO)


async def on_menu(message: Message, bot: Bot, button: str) -> None:
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    st.set_state(u.id, None)
    if button != BTN_HELP and not await registered(bot, message.chat.id, u):
        return
    payload = {BTN_BUY: "buy", BTN_PREMIUM: "premium", BTN_TOPUP: "topup"}.get(button, "")
    if not await require_subscription(bot, message.chat.id, u.id, payload):
        return
    if button == BTN_BUY:
        await show_buy(bot, message.chat.id)
    elif button == BTN_PREMIUM:
        await show_premium(bot, message.chat.id)
    elif button == BTN_TOPUP:
        await show_topup(bot, message.chat.id)
    elif button == BTN_ACCOUNT:
        await show_account(message, u)
    elif button == BTN_ORDERS:
        await show_orders(message, u)
    elif button == BTN_INVITE:
        await show_invite(message, u)
    elif button == BTN_PROMO:
        st.set_state(u.id, "promo")
        await message.answer("🎁 Promokodni yozing:", reply_markup=ikb(CANCEL_ROW))
    else:
        await message.answer(st.setting("st_support_text") + f"\n\n🆔 Sizning ID: <code>{u.id}</code>")


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, bot: Bot):
    text = message.text.strip()
    if text in MENU_BUTTONS:
        await on_menu(message, bot, text)
        return
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    if not await registered(bot, message.chat.id, u):
        return
    state, data = st.get_state(u.id)
    digits = text.replace(" ", "").replace(",", "")

    if state == "custom_amount":
        if not digits.isdigit():
            await message.answer("Iltimos, faqat raqam yozing. Masalan: <code>150</code>")
            return
        stars = int(digits)
        price = st.price_for(stars)
        if price is None:
            await message.answer(f"Miqdor {money(st.int_setting('st_min_stars'))} dan "
                                 f"{money(st.int_setting('st_max_stars'))} gacha bo'lishi kerak.")
            return
        await ask_recipient(message, u, {"product": "stars", "stars": stars, "price": price, "cost": star_cost(stars)})
    elif state == "recipient":
        m = USERNAME_RE.match(text)
        if not m:
            await message.answer("Username noto'g'ri. Masalan: <code>@durov</code>")
            return
        await ask_confirm(message, u.id, {**data, "recipient": m.group(1)})
    elif state == "topup_amount":
        if not digits.isdigit():
            await message.answer("Iltimos, summani raqam bilan yozing. Masalan: <code>50000</code>")
            return
        amount = int(digits)
        if amount < st.int_setting("st_min_topup") or amount > MAX_TOPUP:
            await message.answer(f"Summa kamida {money(st.int_setting('st_min_topup'))} so'm bo'lishi kerak.")
            return
        await start_topup(message, bot, u, data["method"], amount)
    elif state == "promo":
        ok, msg = st.redeem_promo(u.id, text)
        if ok:
            st.set_state(u.id, None)
        await message.answer(msg, reply_markup=menu() if ok else ikb(CANCEL_ROW))
    elif state == "cheque":
        await message.answer("Iltimos, chek <b>rasmini</b> yuboring 📸 yoki «❌ Bekor qilish» ni bosing.")
    else:
        await message.answer("Quyidagi menyudan tanlang 👇", reply_markup=menu())


def setup() -> tuple[Router, list]:
    common.HOOKS = StarsHooks()
    return router, []
