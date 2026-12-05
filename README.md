# 🎬 Telegram kino bot + web admin panel

- **Bot** (aiogram 3): foydalanuvchi 5 xonali kino kodini yuboradi va bot kinoni jo'natadi. Avval majburiy kanallarga obuna tekshiriladi.
- **Admin panel** (Flask) login/parol bilan kiriladi. Undagi bo'limlar:
  - kinolar;
  - reklama va xabarlar (tugmali);
  - majburiy obuna;
  - statistika;
  - sozlamalar.
- Ikkalasi bitta SQLite bazadan (`kino.db`) ishlaydi.

## Tuzilishi

```
kino-bot/
├── bot.py               # Telegram bot + reklama yuboruvchi
├── admin/app.py         # Web admin panel
├── admin/templates/     # Panel sahifalari
├── admin/static/        # Dizayn (CSS) va JS
├── database.py          # Baza (umumiy)
├── config.py            # .env sozlamalari
├── requirements.txt
└── .env.example
```

## O'rnatish

```bash
cd kino-bot
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # keyin .env ni to'ldiring
```

`.env` faylida albatta to'ldiring:

- `BOT_TOKEN`
- `ADMIN_IDS` — o'z Telegram ID'ingiz
- `ADMIN_PASSWORD`
- `SECRET_KEY`

## Ishga tushirish

Ikkita alohida terminalda ishga tushiring:

```bash
python bot.py           # bot (reklamani ham shu yuboradi — doim ishlab tursin)
python admin/app.py     # panel → http://127.0.0.1:8000
```

## Qanday ishlaydi

### Kino qo'shish (link orqali)
1. Kinolar uchun kanal oching (maxfiy bo'lgani yaxshi) va **botni admin qiling**.
2. Kinoni shu kanalga video qilib yuklang.
3. Postni bosib turing → **«Havolani nusxalash»** (`https://t.me/c/123.../45`).
4. Panel → **Kino qo'shish**. 5 xonali tasodifiy kod avtomatik beriladi (🎲 tugmasi bilan almashtirasiz). Linkni, nomni va tavsifni kiriting.

Panel bot kanalda admin ekanini va post mavjudligini tekshiradi. Bot foydalanuvchiga postni nusxa qilib yuboradi (`copyMessage`). Shuning uchun video hajmiga cheklov yo'q va «Forwarded from» yozuvi chiqmaydi.

### Reklama va xabarlar
Panel → **Reklama va xabarlar → Yangi xabar**. Ikki xil usul bor:

- **Yozish**: matn, ixtiyoriy rasm/video/fayl (50 MB gacha). Formatlash tugmalari bor: qalin, kursiv, spoiler, havola va boshqalar.
- **Kanal postidan**: bot admin bo'lgan kanaldagi postning linki. Post qanday bo'lsa, shunday nusxalanadi.

Ikkala usulda ham **tugmalar** qo'shish mumkin. Bir qatorga bir nechta tugma qo'yiladi. O'ng tomonda Telegram ko'rinishidagi jonli preview turadi.

Yuborish tartibi:

1. **Test (o'zimga)** — xabar faqat `ADMIN_IDS` dagi akkauntlarga boradi.
2. Natijani ko'rib, **Hammaga yuborish** ni bosasiz.
3. Yuborish jarayoni progress bar bilan ko'rinadi. Istalgan payt **To'xtatish** mumkin.

Bot xabarni ~20 ta/soniya tezlikda yuboradi. Botni bloklaganlar avtomatik belgilanadi va keyingi reklamalarda o'tkazib yuboriladi. Bot qayta ishga tushsa, yuborish to'xtagan joyidan davom etadi.

### Majburiy obuna
1. Botni kanalga **admin** qiling.
2. Panel → **Majburiy obuna** → `@kanal` yoki `-100...` ni kiriting. Nom va havola avtomatik olinadi.

### Sozlamalar
- `/start` xabari matni. `{name}` o'rniga foydalanuvchi ismi qo'yiladi.
- **Kinolarni himoyalash**: yoqilsa, foydalanuvchi kinoni forward qila olmaydi va saqlay olmaydi.
- Parolni o'zgartirish, panelga boshqa admin qo'shish.

### Foydali
- Kino havolasi `https://t.me/BOT?start=48213` ko'rinishida bo'ladi. Uni kinolar ro'yxatidagi 📋 tugmasi bilan nusxalaysiz va kanal postlariga qo'yasiz.
- Botda `/stat` buyrug'i adminlarga tezkor statistikani ko'rsatadi.

## Serverga joylash (Ubuntu, qisqacha)

`/etc/systemd/system/kino-bot.service`:

```ini
[Unit]
Description=Kino bot
After=network.target

[Service]
WorkingDirectory=/opt/kino-bot
ExecStart=/opt/kino-bot/venv/bin/python bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/kino-panel.service` ham xuddi shunday yoziladi. Faqat `ExecStart` qatori boshqacha:

```ini
ExecStart=/opt/kino-bot/venv/bin/gunicorn -w 2 -b 127.0.0.1:8000 --chdir admin app:app
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kino-bot kino-panel
```

Panelni tashqariga Nginx orqali chiqaring va **HTTPS** qo'ying (`certbot --nginx`). Nginx'da `client_max_body_size 50M;` yozing, aks holda katta rasm/video yuklanmaydi.

> Avvalgi versiyani ishga tushirgan bo'lsangiz: eski `movies` jadvali avtomatik `movies_old_v1` deb qayta nomlanadi. Kinolarni yangi usulda (link bilan) qayta qo'shasiz.
