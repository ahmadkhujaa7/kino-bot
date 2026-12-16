"""Click va Payme webhook'lari (Stars bot balansini avtomatik to'ldirish).

Manzillar (panel → Stars bot → Do'kon sozlamalari'da ko'rsatiladi):
  Payme Merchant API:  POST /pay/payme/<bot_id>
  Click SHOP API:      POST /pay/click/<bot_id>/prepare  va  /pay/click/<bot_id>/complete

To'lov = st_topups jadvalidagi yozuv (bot foydalanuvchi summani kiritganda yaratadi).
Payme'da hisob maydoni: order_id = to'ldirish ID. Click'da merchant_trans_id = to'ldirish ID.
Har bir amal takroriy so'rovga chidamli: pul ikki marta qo'shilmaydi.
"""
import base64
import hashlib
import hmac
import json
import time

from flask import jsonify, request

import database as db
import registry
import stars_db as st
from app import app, tg_call

PAYME_TIMEOUT_MS = 43_200_000  # 12 soat


def _open_bot(bot_id: int):
    b = registry.get_bot(bot_id)
    if not b or b["type"] != "stars" or not b["is_active"]:
        return None, None
    return b, db.use(registry.bot_db_path(b))


def _notify_paid(bot, t) -> None:
    text = (f"✅ <b>Hisobingiz {t['amount']:,} so'mga to'ldirildi!</b>\n\n💰 Balans: {st.balance(t['user_id']):,} so'm"
            "\n\nEndi «⭐ Stars sotib olish» ni bosing.").replace(",", " ")
    tg_call(bot["token"], "sendMessage", chat_id=t["user_id"], text=text, parse_mode="HTML")


def _ext(t) -> dict:
    try:
        return json.loads(t["ext_data"] or "{}")
    except ValueError:
        return {}


# =====================================================================
#                               PAYME
# =====================================================================

def _msg(uz: str, ru: str, en: str) -> dict:
    return {"uz": uz, "ru": ru, "en": en}


class PaymeError(Exception):
    def __init__(self, code: int, message: dict, data: str | None = None):
        self.code, self.message, self.data = code, message, data


ERR_NOT_FOUND = lambda: PaymeError(-31050, _msg("To'lov topilmadi", "Заказ не найден", "Order not found"), "order_id")
ERR_UNAVAILABLE = lambda: PaymeError(-31051, _msg("To'lov allaqachon bajarilgan yoki bekor qilingan",
                                                  "Заказ уже оплачен или отменён", "Order already paid or cancelled"),
                                     "order_id")
ERR_BUSY = lambda: PaymeError(-31052, _msg("Bu to'lov boshqa tranzaksiya bilan kutilmoqda",
                                           "Заказ ожидает оплаты другой транзакцией", "Order is awaiting another transaction"),
                              "order_id")
ERR_AMOUNT = lambda: PaymeError(-31001, _msg("Summa noto'g'ri", "Неверная сумма", "Incorrect amount"))
ERR_TX_NOT_FOUND = lambda: PaymeError(-31003, _msg("Tranzaksiya topilmadi", "Транзакция не найдена", "Transaction not found"))
ERR_CANT = lambda: PaymeError(-31008, _msg("Amalni bajarib bo'lmaydi", "Невозможно выполнить операцию", "Unable to perform operation"))
ERR_CANT_CANCEL = lambda: PaymeError(-31007, _msg("Mablag' ishlatilgan, bekor qilib bo'lmaydi",
                                                  "Невозможно отменить: средства использованы", "Cannot cancel: funds already used"))


def _now_ms() -> int:
    return int(time.time() * 1000)


def _payme_topup(account) -> "sqlite3.Row":
    oid = str((account or {}).get("order_id", ""))
    t = st.get_topup(int(oid)) if oid.isdigit() else None
    if not t or t["method"] != "payme":
        raise ERR_NOT_FOUND()
    return t


def _tx(params):
    t = st.find_ext("payme", params.get("id", ""))
    if not t:
        raise ERR_TX_NOT_FOUND()
    return t


def _payme_cancel_timeout(t) -> None:
    d = _ext(t)
    d.update(cancel_time=_now_ms(), reason=4)
    st.set_ext(t["id"], ext_state=-1, ext_data=d, status="cancelled")


def payme_check_perform(p, bot):
    t = _payme_topup(p.get("account"))
    if t["status"] != "new":
        raise ERR_UNAVAILABLE()
    if int(p.get("amount", 0)) != t["amount"] * 100:
        raise ERR_AMOUNT()
    return {"allow": True}


def payme_create(p, bot):
    t = st.find_ext("payme", p.get("id", ""))
    if t:  # takroriy so'rov
        if t["ext_state"] != 1:
            raise ERR_CANT()
        d = _ext(t)
        if _now_ms() - d.get("create_time", 0) > PAYME_TIMEOUT_MS:
            _payme_cancel_timeout(t)
            raise ERR_CANT()
        return {"create_time": d["create_time"], "transaction": str(t["id"]), "state": 1}

    payme_check_perform(p, bot)
    t = _payme_topup(p.get("account"))
    if t["ext_id"] and t["ext_state"] == 1:
        raise ERR_BUSY()
    d = {"create_time": _now_ms(), "time": p.get("time"), "amount": p.get("amount")}
    st.set_ext(t["id"], ext_id=str(p["id"]), ext_state=1, ext_data=d)
    return {"create_time": d["create_time"], "transaction": str(t["id"]), "state": 1}


def payme_perform(p, bot):
    t = _tx(p)
    d = _ext(t)
    if t["ext_state"] == 2:
        return {"transaction": str(t["id"]), "perform_time": d.get("perform_time", 0), "state": 2}
    if t["ext_state"] != 1:
        raise ERR_CANT()
    if _now_ms() - d.get("create_time", 0) > PAYME_TIMEOUT_MS:
        _payme_cancel_timeout(t)
        raise ERR_CANT()
    approved = st.approve_topup(t["id"], "payme")
    d["perform_time"] = _now_ms()
    st.set_ext(t["id"], ext_state=2, ext_data=d)
    if approved:
        _notify_paid(bot, approved)
    return {"transaction": str(t["id"]), "perform_time": d["perform_time"], "state": 2}


def payme_cancel(p, bot):
    t = _tx(p)
    d = _ext(t)
    if t["ext_state"] in (-1, -2):
        return {"transaction": str(t["id"]), "cancel_time": d.get("cancel_time", 0), "state": t["ext_state"]}
    if t["ext_state"] == 1:
        d.update(cancel_time=_now_ms(), reason=p.get("reason"))
        st.set_ext(t["id"], ext_state=-1, ext_data=d, status="cancelled")
        return {"transaction": str(t["id"]), "cancel_time": d["cancel_time"], "state": -1}
    # bajarilgan to'lovni qaytarish: pul hali balansda bo'lsa — yechib olamiz, aks holda rad etamiz
    try:
        st.adjust_balance(t["user_id"], -t["amount"], "refund", f"payme-cancel:{t['id']}")
    except ValueError:
        raise ERR_CANT_CANCEL()
    d.update(cancel_time=_now_ms(), reason=p.get("reason"))
    st.set_ext(t["id"], ext_state=-2, ext_data=d, status="cancelled")
    return {"transaction": str(t["id"]), "cancel_time": d["cancel_time"], "state": -2}


def payme_check(p, bot):
    t = _tx(p)
    d = _ext(t)
    return {"create_time": d.get("create_time", 0), "perform_time": d.get("perform_time", 0),
            "cancel_time": d.get("cancel_time", 0), "transaction": str(t["id"]), "state": t["ext_state"],
            "reason": d.get("reason")}


def payme_statement(p, bot):
    frm, to = int(p.get("from", 0)), int(p.get("to", 0))
    with db.get_db() as conn:
        rows = conn.execute("SELECT * FROM st_topups WHERE method='payme' AND ext_id IS NOT NULL").fetchall()
    out = []
    for t in rows:
        d = _ext(t)
        if frm <= d.get("create_time", 0) <= to:
            out.append({"id": t["ext_id"], "time": d.get("time"), "amount": t["amount"] * 100,
                        "account": {"order_id": str(t["id"])}, "create_time": d.get("create_time", 0),
                        "perform_time": d.get("perform_time", 0), "cancel_time": d.get("cancel_time", 0),
                        "transaction": str(t["id"]), "state": t["ext_state"], "reason": d.get("reason")})
    return {"transactions": out}


PAYME_METHODS = {
    "CheckPerformTransaction": payme_check_perform, "CreateTransaction": payme_create,
    "PerformTransaction": payme_perform, "CancelTransaction": payme_cancel,
    "CheckTransaction": payme_check, "GetStatement": payme_statement,
}


def _rpc_error(rid, code, message, data=None):
    err = {"code": code, "message": message if isinstance(message, dict) else _msg(message, message, message)}
    if data:
        err["data"] = data
    return jsonify({"jsonrpc": "2.0", "id": rid, "error": err})


@app.route("/pay/payme/<int:bot_id>", methods=["GET", "POST"])
def payme_webhook(bot_id):
    if request.method != "POST":
        return _rpc_error(None, -32300, "Faqat POST")
    bot, token = _open_bot(bot_id)
    if not bot:
        return _rpc_error(None, -32400, "Bot topilmadi")
    try:
        req = request.get_json(silent=True, force=True)
        if not isinstance(req, dict):
            return _rpc_error(None, -32700, "JSON xato")
        rid = req.get("id")
        key = st.setting("payme_key")
        expected = "Basic " + base64.b64encode(f"Paycom:{key}".encode()).decode()
        if st.setting("payme_enabled") != "1" or not key or \
                not hmac.compare_digest(request.headers.get("Authorization", ""), expected):
            return _rpc_error(rid, -32504, _msg("Ruxsat yo'q", "Недостаточно привилегий", "Insufficient privilege"))
        handler = PAYME_METHODS.get(req.get("method"))
        if not handler:
            return _rpc_error(rid, -32601, "Metod topilmadi", req.get("method"))
        if not isinstance(req.get("params"), dict):
            return _rpc_error(rid, -32600, "params yo'q")
        try:
            return jsonify({"jsonrpc": "2.0", "id": rid, "result": handler(req["params"], bot)})
        except PaymeError as e:
            return _rpc_error(rid, e.code, e.message, e.data)
        except Exception as e:
            app.logger.exception("Payme xatosi")
            return _rpc_error(rid, -32400, f"Tizim xatosi: {e}")
    finally:
        db.reset(token)


# =====================================================================
#                               CLICK
# =====================================================================

def _click_reply(f, error: int, note: str, **extra):
    return jsonify({"click_trans_id": f.get("click_trans_id"), "merchant_trans_id": f.get("merchant_trans_id"),
                    "error": error, "error_note": note, **extra})


def _click_check(f, with_prepare: bool):
    """Imzo, xizmat va to'lovni tekshiradi. (topup, xato_javobi) qaytaradi."""
    secret = st.setting("click_secret_key")
    if st.setting("click_enabled") != "1" or not secret:
        return None, _click_reply(f, -8, "Click o'chirilgan")
    need = ["click_trans_id", "service_id", "merchant_trans_id", "amount", "action", "sign_time", "sign_string"]
    if with_prepare:
        need.append("merchant_prepare_id")
    if any(f.get(k) in (None, "") for k in need):
        return None, _click_reply(f, -8, "Error in request from click")
    parts = [f["click_trans_id"], f["service_id"], secret, f["merchant_trans_id"]]
    if with_prepare:
        parts.append(f["merchant_prepare_id"])
    parts += [f["amount"], f["action"], f["sign_time"]]
    sign = hashlib.md5("".join(parts).encode()).hexdigest()
    if not hmac.compare_digest(sign, f["sign_string"].lower()):
        return None, _click_reply(f, -1, "SIGN CHECK FAILED!")
    if f["service_id"] != st.setting("click_service_id"):
        return None, _click_reply(f, -8, "Service ID noto'g'ri")
    oid = f["merchant_trans_id"]
    t = st.get_topup(int(oid)) if oid.isdigit() else None
    if not t or t["method"] != "click":
        return None, _click_reply(f, -5, "User does not exist")
    try:
        amount = float(f["amount"])
    except ValueError:
        return None, _click_reply(f, -2, "Incorrect parameter amount")
    if abs(amount - t["amount"]) > 0.01:
        return None, _click_reply(f, -2, "Incorrect parameter amount")
    if t["status"] == "approved":
        return None, _click_reply(f, -4, "Already paid")
    if t["status"] in ("cancelled", "rejected"):
        return None, _click_reply(f, -9, "Transaction cancelled")
    return t, None


@app.route("/pay/click/<int:bot_id>/prepare", methods=["POST"])
def click_prepare(bot_id):
    f = request.form.to_dict()
    bot, token = _open_bot(bot_id)
    if not bot:
        return _click_reply(f, -8, "Bot topilmadi")
    try:
        if f.get("action") != "0":
            return _click_reply(f, -3, "Action not found")
        t, err = _click_check(f, with_prepare=False)
        if err:
            return err
        st.set_ext(t["id"], ext_id=str(f["click_trans_id"]), ext_state=1,
                   ext_data={"click_paydoc_id": f.get("click_paydoc_id"), "prepare_time": int(time.time())})
        return _click_reply(f, 0, "Success", merchant_prepare_id=t["id"])
    finally:
        db.reset(token)


@app.route("/pay/click/<int:bot_id>/complete", methods=["POST"])
def click_complete(bot_id):
    f = request.form.to_dict()
    bot, token = _open_bot(bot_id)
    if not bot:
        return _click_reply(f, -8, "Bot topilmadi")
    try:
        if f.get("action") != "1":
            return _click_reply(f, -3, "Action not found")
        t, err = _click_check(f, with_prepare=True)
        if err:
            return err
        if str(t["id"]) != str(f["merchant_prepare_id"]) or t["ext_id"] != str(f["click_trans_id"]):
            return _click_reply(f, -6, "Transaction does not exist")
        if int(f.get("error") or 0) < 0:  # Click to'lov amalga oshmaganini xabar qildi
            st.set_ext(t["id"], ext_state=-1, status="cancelled")
            return _click_reply(f, -9, "Transaction cancelled")
        approved = st.approve_topup(t["id"], "click")
        st.set_ext(t["id"], ext_state=2)
        if approved:
            _notify_paid(bot, approved)
        return _click_reply(f, 0, "Success", merchant_confirm_id=t["id"])
    finally:
        db.reset(token)
