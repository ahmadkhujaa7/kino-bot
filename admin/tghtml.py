"""Telegram HTML formatini tekshirish va panelda xavfsiz ko'rsatish."""
import html
from html.parser import HTMLParser

ALLOWED = {
    "b": "b", "strong": "b", "i": "i", "em": "i", "u": "u", "ins": "u",
    "s": "s", "strike": "s", "del": "s", "code": "code", "pre": "pre",
    "a": "a", "tg-spoiler": "span", "blockquote": "blockquote", "span": "span",
}


class _TgParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in ALLOWED:
            self.errors.append(f"<{tag}> tegi Telegram'da ishlamaydi")
            return
        attrs = dict(attrs)
        if tag == "a":
            href = (attrs.get("href") or "").strip()
            if not href.startswith(("http://", "https://", "tg://")):
                self.errors.append("Havola (<a href>) http:// yoki https:// bilan boshlanishi kerak")
                href = "#"
            self.out.append(f'<a href="{html.escape(href)}" target="_blank" rel="noopener">')
        elif tag in ("tg-spoiler", "span"):
            self.out.append('<span class="spoiler">')
        else:
            self.out.append(f"<{ALLOWED[tag]}>")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag not in ALLOWED:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> tegi noto'g'ri yopilgan")
            return
        self.stack.pop()
        self.out.append("</a>" if tag == "a" else f"</{ALLOWED[tag]}>")

    def handle_data(self, data):
        self.out.append(html.escape(data).replace("\n", "<br>"))


def check(text: str) -> list[str]:
    """Xatolar ro'yxati (bo'sh bo'lsa — matn to'g'ri)."""
    p = _TgParser()
    p.feed(text or "")
    p.close()
    errors = list(dict.fromkeys(p.errors))
    if p.stack:
        errors.append(f"<{p.stack[-1]}> tegi yopilmagan")
    return errors


def render(text: str) -> str:
    """Panelda ko'rsatish uchun xavfsiz HTML."""
    p = _TgParser()
    p.feed(text or "")
    p.close()
    out = "".join(p.out)
    for tag in reversed(p.stack):
        out += "</a>" if tag == "a" else f"</{ALLOWED[tag]}>"
    return out


def visible_length(text: str) -> int:
    """Teglarsiz matn uzunligi (Telegram limiti shu bo'yicha hisoblanadi)."""
    class _Len(HTMLParser):
        n = 0
        def handle_data(self, d):
            self.n += len(d)
    p = _Len(convert_charrefs=True)
    p.feed(text or "")
    p.close()
    return p.n
