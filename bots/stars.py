"""⭐ Stars sotuvchi bot.

Foydalanuvchi balansini to'ldiradi (karta + chek, Click yoki Payme), balansdan Stars buyurtma qiladi.
Admin Stars'ni qo'lda yuboradi va panelda «Bajarildi» bosadi — foydalanuvchiga xabar boradi.
"""
import html
import logging
import re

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
import payments
import stars_db as st
from bots import common
from bots.common import is_admin, local_time, money, require_subscription

log = logging.getLogger("bot.stars")
router = Router(name="stars")

COMMANDS = [
    BotCommand(command="start", description="Bosh menyu"),
    BotCommand(command="buy", description="⭐ Stars sotib olish"),
    BotCommand(command="balance", description="💰 Hisobim"),
    BotCommand(command="help", description="💬 Yordam"),
]

BTN_BUY, BTN_ACCOUNT, BTN_TOPUP, BTN_ORDERS, BTN_HELP = (
    "⭐ Stars sotib olish", "💰 Hisobim", "➕ Hisobni to'ldirish", "🧾 Buyurtmalarim", "💬 Yordam")
USERNAME_RE = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")
STATUS = {"pending": "⏳ Kutilmoqda", "done": "✅ Bajarildi", "cancelled": "❌ Bekor qilingan"}
MAX_TOPUP = 50_000_000


def menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[
        [KeyboardButton(text=BTN_BUY), KeyboardButton(text=BTN_ACCOUNT)],
        [KeyboardButton(text=BTN_TOPUP), KeyboardButton(text=BTN_ORDERS)],
        [KeyboardButton(text=BTN_HELP)],
    ])


def ikb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(**b) for b in row] for row in rows])


CANCEL_ROW = [{"text": "❌ Bekor qilish", "callback_data": "st:cancel"}]


class StarsHooks(common.Hooks):
    async def after_subscribed(self, bot, chat_id, user, payload, via_join):
        if via_join:
            await bot.send_message(chat_id, "✅ So'rovingiz qabul qilindi!", reply_markup=menu())
        if payload == "buy":
            await show_buy(bot, chat_id)
        elif payload == "topup":
            await show_topup(bot, chat_id)
        elif not via_join:
            await send_welcome(bot, chat_id, user)


async def send_welcome(bot: Bot, chat_id: int, user) -> None:
    text = st.setting("st_welcome_text").replace("{name}", html.escape(user.first_name or ""))
    await bot.send_message(chat_id, text, reply_markup=menu())


# ---------------- Bosh menyu ----------------

@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot):
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    st.set_state(u.id, None)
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
        f"⭐ Sotilgan: {money(x['stars_sold'])} Stars\n💵 Bugungi tushum: {money(x['revenue_today'])} so'm"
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
    pkgs = st.packages()
    rows = [[{"text": f"⭐ {money(p['stars'])} — {money(p['price'])} so'm", "callback_data": f"st:pk:{p['id']}"}]
            for p in pkgs]
    if st.int_setting("st_price_per_star") > 0:
        rows.append([{"text": "✏️ Boshqa miqdor", "callback_data": "st:pk:custom"}])
    if not rows:
        await bot.send_message(chat_id, "Hozircha sotuvda paket yo'q. Keyinroq urinib ko'ring 🙏")
        return
    await bot.send_message(chat_id, "⭐ <b>Necha Stars kerak?</b>\n\nPaketni tanlang 👇", reply_markup=ikb(*rows))


@router.message(Command("buy"))
async def cmd_buy(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_BUY)


@router.callback_query(F.data.startswith("st:pk:"))
async def cb_package(cb: CallbackQuery):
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
    await ask_recipient(cb.message, cb.from_user, p["stars"], p["price"])


async def ask_recipient(message: Message, user, stars: int, price: int) -> None:
    st.set_state(user.id, "recipient", {"stars": stars, "price": price})
    rows = []
    if user.username:
        rows.append([{"text": f"👤 O'zimga (@{user.username})", "callback_data": "st:self"}])
    rows.append(CANCEL_ROW)
    await message.answer(
        f"⭐ <b>{money(stars)} Stars</b> — {money(price)} so'm\n\n"
        "Stars qaysi akkauntga yuborilsin? <b>@username</b> ni yozing"
        + (" yoki pastdagi tugmani bosing 👇" if user.username else ":"),
        reply_markup=ikb(*rows))


@router.callback_query(F.data == "st:self")
async def cb_self(cb: CallbackQuery):
    state, data = st.get_state(cb.from_user.id)
    await cb.answer()
    if state != "recipient" or not cb.from_user.username:
        await cb.message.answer("Iltimos, qaytadan boshlang.", reply_markup=menu())
        return
    await ask_confirm(cb.message, cb.from_user.id, data["stars"], data["price"], cb.from_user.username)


async def ask_confirm(message: Message, user_id: int, stars: int, price: int, recipient: str) -> None:
    bal = st.balance(user_id)
    st.set_state(user_id, "confirm", {"stars": stars, "price": price, "recipient": recipient})
    text = (f"🧾 <b>Buyurtmani tasdiqlang</b>\n\n⭐ {money(stars)} Stars → @{html.escape(recipient)}\n"
            f"💵 Narxi: <b>{money(price)} so'm</b>\n💰 Balansingiz: {money(bal)} so'm")
    if bal < price:
        text += f"\n\n❗ Balans yetarli emas — yana <b>{money(price - bal)} so'm</b> kerak."
        kb = ikb([{"text": "➕ Hisobni to'ldirish", "callback_data": "st:topup"}], CANCEL_ROW)
    else:
        kb = ikb([{"text": "✅ Tasdiqlash", "callback_data": "st:ok"}], CANCEL_ROW)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "st:ok")
async def cb_confirm(cb: CallbackQuery, bot: Bot):
    state, data = st.get_state(cb.from_user.id)
    if state != "confirm":
        await cb.answer("Buyurtma eskirgan, qaytadan boshlang", show_alert=True)
        return
    oid = st.create_order(cb.from_user.id, data["recipient"], data["stars"], data["price"])
    if oid is None:
        await cb.answer("Balans yetarli emas", show_alert=True)
        return
    st.set_state(cb.from_user.id, None)
    await cb.answer("✅ Qabul qilindi")
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await cb.message.answer(
        f"✅ <b>Buyurtma #{oid} qabul qilindi!</b>\n\n⭐ {money(data['stars'])} Stars → @{html.escape(data['recipient'])}\n"
        f"💵 Balansdan yechildi: {money(data['price'])} so'm\n\nStars tez orada yuboriladi — tayyor bo'lganda xabar beraman.",
        reply_markup=menu())
    u = cb.from_user
    await common.notify_admins(
        bot, f"🆕 <b>Buyurtma #{oid}</b>\n⭐ {money(data['stars'])} → @{html.escape(data['recipient'])}\n"
             f"💵 {money(data['price'])} so'm\n👤 {html.escape(u.full_name)} (<code>{u.id}</code>)\n\nPanelda bajaring.")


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
    await cb.answer()
    await show_topup(bot, cb.message.chat.id)


@router.callback_query(F.data.startswith("st:tm:"))
async def cb_topup_method(cb: CallbackQuery):
    method = cb.data.split(":", 2)[2]
    await cb.answer()
    if method not in dict(topup_methods()):
        await cb.message.answer("Bu usul hozir mavjud emas.")
        return
    _, prev = st.get_state(cb.from_user.id)
    st.set_state(cb.from_user.id, "topup_amount", {"method": method, "back": prev if prev.get("recipient") else None})
    await cb.message.answer(
        f"💵 Qancha summa kiritasiz? (so'mda, raqam bilan)\n\nMinimal: <b>{money(st.int_setting('st_min_topup'))} so'm</b>",
        reply_markup=ikb(CANCEL_ROW))


async def start_topup(message: Message, bot: Bot, user, method: str, amount: int) -> None:
    if method == "card":
        tid = st.create_topup(user.id, amount, "card")
        st.set_state(user.id, "cheque", {"topup_id": tid})
        owner = st.setting("st_card_owner")
        await message.answer(
            f"💳 <b>Karta orqali to'lov #{tid}</b>\n\n"
            f"Quyidagi kartaga <b>{money(amount)} so'm</b> o'tkazing:\n\n"
            f"<code>{html.escape(st.setting('st_card_number'))}</code>"
            + (f"\n👤 {html.escape(owner)}" if owner else "")
            + "\n\nTo'lovdan so'ng <b>chek rasmini (skrinshot)</b> shu yerga yuboring 📸",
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
        "To'lov o'tishi bilan balansingiz <b>avtomatik</b> to'ldiriladi ✅",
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


# ---------------- Hisob va buyurtmalar ----------------

async def show_account(message: Message, user) -> None:
    orders = st.user_orders(user.id, 1000)
    bought = sum(o["stars"] for o in orders if o["status"] == "done")
    await message.answer(
        f"💰 <b>Hisobingiz</b>\n\nBalans: <b>{money(st.balance(user.id))} so'm</b>\n"
        f"⭐ Sotib olingan: {money(bought)} Stars\n🆔 ID: <code>{user.id}</code>",
        reply_markup=ikb([{"text": "➕ Hisobni to'ldirish", "callback_data": "st:topup"}]))


async def show_orders(message: Message, user) -> None:
    orders = st.user_orders(user.id, 10)
    if not orders:
        await message.answer("Hali buyurtma yo'q. «⭐ Stars sotib olish» ni bosing.")
        return
    lines = [f"#{o['id']} · ⭐ {money(o['stars'])} → @{html.escape(o['recipient'])}\n"
             f"     {STATUS.get(o['status'], o['status'])} · {local_time(o['created_at'])}" for o in orders]
    await message.answer("🧾 <b>Oxirgi buyurtmalar</b>\n\n" + "\n\n".join(lines))


@router.message(Command("balance"))
async def cmd_balance(message: Message, bot: Bot):
    await on_menu(message, bot, BTN_ACCOUNT)


async def on_menu(message: Message, bot: Bot, button: str) -> None:
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
    st.set_state(u.id, None)
    payload = {BTN_BUY: "buy", BTN_TOPUP: "topup"}.get(button, "")
    if not await require_subscription(bot, message.chat.id, u.id, payload):
        return
    if button == BTN_BUY:
        await show_buy(bot, message.chat.id)
    elif button == BTN_TOPUP:
        await show_topup(bot, message.chat.id)
    elif button == BTN_ACCOUNT:
        await show_account(message, u)
    elif button == BTN_ORDERS:
        await show_orders(message, u)
    else:
        await message.answer(st.setting("st_support_text") + f"\n\n🆔 Sizning ID: <code>{u.id}</code>")


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, bot: Bot):
    text = message.text.strip()
    if text in (BTN_BUY, BTN_ACCOUNT, BTN_TOPUP, BTN_ORDERS, BTN_HELP):
        await on_menu(message, bot, text)
        return
    u = message.from_user
    db.add_user(u.id, u.full_name, u.username)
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
        await ask_recipient(message, u, stars, price)
    elif state == "recipient":
        m = USERNAME_RE.match(text)
        if not m:
            await message.answer("Username noto'g'ri. Masalan: <code>@durov</code>")
            return
        await ask_confirm(message, u.id, data["stars"], data["price"], m.group(1))
    elif state == "topup_amount":
        if not digits.isdigit():
            await message.answer("Iltimos, summani raqam bilan yozing. Masalan: <code>50000</code>")
            return
        amount = int(digits)
        if amount < st.int_setting("st_min_topup") or amount > MAX_TOPUP:
            await message.answer(f"Summa kamida {money(st.int_setting('st_min_topup'))} so'm bo'lishi kerak.")
            return
        await start_topup(message, bot, u, data["method"], amount)
    elif state == "cheque":
        await message.answer("Iltimos, chek <b>rasmini</b> yuboring 📸 yoki «❌ Bekor qilish» ni bosing.")
    else:
        await message.answer("Quyidagi menyudan tanlang 👇", reply_markup=menu())


def setup() -> tuple[Router, list]:
    common.HOOKS = StarsHooks()
    return router, []
