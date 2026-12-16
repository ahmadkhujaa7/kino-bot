"""Click va Payme to'lov havolalari (bot ham, panel ham ishlatadi)."""
import base64
from urllib.parse import urlencode


def payme_checkout_url(merchant_id: str, topup_id: int, amount_sum: int, return_url: str = "", test: bool = False) -> str:
    """Payme to'lov sahifasi. Summa tiyinda yuboriladi (1 so'm = 100 tiyin), hisob: order_id = to'ldirish ID."""
    params = f"m={merchant_id};ac.order_id={topup_id};a={int(amount_sum) * 100}"
    if return_url:
        params += f";c={return_url}"
    host = "https://checkout.test.paycom.uz" if test else "https://checkout.paycom.uz"
    return f"{host}/{base64.b64encode(params.encode()).decode()}"


def click_pay_url(service_id: str, merchant_id: str, topup_id: int, amount_sum: int, return_url: str = "") -> str:
    q = {"service_id": service_id, "merchant_id": merchant_id, "amount": int(amount_sum),
         "transaction_param": topup_id}
    if return_url:
        q["return_url"] = return_url
    return "https://my.click.uz/services/pay?" + urlencode(q)
