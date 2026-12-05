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
├── run.py               # Bot + panelni birga ishga tushiradi va kuzatadi (asosiy)
├── bot.py               # Telegram bot + reklama yuboruvchi
├── updater.py           # Paneldan xavfsiz yangilash
├── selftest.py          # Yangi versiyani o'rnatishdan oldingi sinov
├── admin/app.py         # Web admin panel
├── admin/templates/     # Panel sahifalari
├── admin/static/        # Dizayn (CSS) va JS
├── database.py          # Baza (umumiy)
├── config.py            # .env sozlamalari
├── requirements.txt
└── .env.example
```

## O'rnatish (server, Ubuntu)

Repo private bo'lsa, serverga GitHub'dan o'qish huquqini bering (bir marta):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/kino_deploy -N ""
cat ~/.ssh/kino_deploy.pub     # → GitHub: repo → Settings → Deploy keys → Add (Allow write access KERAK EMAS)
printf "Host github.com\n  IdentityFile ~/.ssh/kino_deploy\n" >> ~/.ssh/config
```

So'ng:

```bash
git clone git@github.com:ahmadkhujaa7/kino-bot.git /opt/kino-bot
cd /opt/kino-bot
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp .env.example .env              # .env ni to'ldiring
```

`.env` faylida albatta to'ldiring: `BOT_TOKEN`, `ADMIN_IDS` (o'z Telegram ID'ingiz), `ADMIN_PASSWORD`, `SECRET_KEY`.

> Paneldan yangilash ishlashi uchun loyiha **`git clone` orqali** o'rnatilgan bo'lishi kerak (zip emas).

## Ishga tushirish

Bitta buyruq bilan bot ham, panel ham ishga tushadi:

```bash
venv/bin/python run.py          # panel → http://127.0.0.1:8000
```

Doimiy ishlashi uchun systemd servisi yarating — `/etc/systemd/system/kino.service`:

```ini
[Unit]
Description=Kino bot + admin panel
After=network-online.target

[Service]
User=root
WorkingDirectory=/opt/kino-bot
ExecStart=/opt/kino-bot/venv/bin/python run.py
Restart=always
RestartSec=5
KillSignal=SIGTERM
TimeoutStopSec=60

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kino
journalctl -u kino -f            # loglarni ko'rish
```

`run.py` bot va panelni kuzatadi: biri yiqilsa, avtomatik qayta ko'taradi. Linux'da panel gunicorn bilan ishlaydi.

Panelni tashqariga Nginx orqali chiqaring va **HTTPS** qo'ying (`certbot --nginx`). Nginx'da `client_max_body_size 50M;` yozing.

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
Panel → **Majburiy obuna** → kanal turini tanlaysiz:

- **📨 Zayavka**: foydalanuvchi kanalga *qo'shilish so'rovi* yuborsa yetarli. Bot so'rovni qabul qilmaydi, kanal egasi xohlasa o'zi qabul qiladi.
  - Bot kanal uchun o'zi zayavkali havola yaratadi va foydalanuvchiga shu havolani beradi.
  - So'rov yuborilishi bilan bot so'ralgan kinoni avtomatik jo'natadi.
  - Botga kanalda **admin** huquqi va **«Foydalanuvchilarni taklif qilish» (Invite users via link)** ruxsati kerak.
- **✅ Oddiy obuna**: foydalanuvchi kanalga haqiqatan a'zo bo'lishi kerak. Bot kanalda admin bo'lishi shart.

Zayavkali kanal uchun **«Statistika va havolalar»** sahifasi bor. U yerda:

- jami, bugungi va 7 kunlik zayavkalar hamda 14 kunlik grafik ko'rinadi;
- har bir homiy yoki reklama davri uchun **alohida havola** yaratiladi. Kim qancha zayavka olib kelgani alohida hisoblanadi;
- havolani «joriy» qilish mumkin, shunda bot aynan shu havolani beradi;
- havolani bekor qilish mumkin, uning statistikasi saqlanib qoladi.

### Premium (Telegram Stars)
1. Panel → **Premium** → **Yangi tarif** (masalan: «1 oy», 30 kun, 100 ⭐).
2. **Bot matnlari**da `/paysupport` matnidagi `@admin` ni o'z username'ingizga almashtiring.
3. Shundan keyin botda `/premium` buyrug'i ishlaydi. Majburiy obuna xabarida ham «💎 Premium» tugmasi chiqadi.

Premium foydalanuvchiga beriladigan imkoniyatlar:

- majburiy kanallarga obuna bo'lmasdan kino oladi;
- «Premium foydalanuvchilarga yubormaslik» belgilangan reklama xabarlari unga yuborilmaydi.

Muddat sotib olinganda avvalgi muddat ustiga qo'shiladi. Tugashiga 1 kun qolganda bot eslatadi.

To'lov qanday o'tadi:

1. Foydalanuvchi birinchi xariddan oldin **shartlarga rozilik** bildiradi.
2. To'lov Telegram'ning o'z oynasida Stars bilan amalga oshiriladi.
3. Premium darhol faollashadi, adminlarga xabar boradi.

Paneldagi **To'lovlar** ro'yxatidan Stars'ni foydalanuvchiga qaytarish (refund) mumkin. Bunda premium muddati ham qisqaradi. Istalgan foydalanuvchiga ID orqali premium **sovg'a qilish** ham mumkin.

Yig'ilgan Stars bot hisobida turadi. Ularni @BotFather → Bot → Monetization (yoki Fragment) orqali yechib olasiz.

### Kodni yangilash (paneldan)
Yangi versiya GitHub'ga yuklanganda: panel → **Yangilanish** → **Tekshirish** → **Yangilash**.

Yangilash quyidagi tartibda bajariladi:

1. GitHub'dan yangi versiya yuklab olinadi.
2. Ma'lumotlar bazasining **zaxira nusxasi** olinadi (`backups/` papkasiga, oxirgi 10 tasi saqlanadi, paneldan yuklab olsa bo'ladi).
3. Yangi kod **alohida papkada**, bazaning nusxasida sinovdan o'tadi (`selftest.py`). Shu paytda bot va panel ishlashda davom etadi.
4. Sinov o'tmasa, hech narsa o'zgarmaydi.
5. Sinov o'tsa, kod almashtiriladi va bot hamda panel qayta ishga tushadi. Bunda faqat bir necha soniya uzilish bo'ladi.
6. Yangi versiya ishga tushmasa, **avtomatik eski versiyaga qaytadi**.
7. Kerak bo'lsa, **Oldingi versiyaga qaytish** tugmasi bilan qo'lda ham qaytish mumkin.

`.env`, baza, rasmlar va zaxiralar git'da yo'q, shuning uchun yangilash ularga tegmaydi. Reklama yuborilayotgan paytda yangilansa, bot to'xtagan joyidan davom etadi.

> Serverdagi kod fayllarini qo'lda o'zgartirmang: o'zgartirilgan bo'lsa, xavfsizlik uchun yangilash to'xtatiladi.

### Sozlamalar
- `/start` xabari matni. `{name}` o'rniga foydalanuvchi ismi qo'yiladi.
- **Kinolarni himoyalash**: yoqilsa, foydalanuvchi kinoni forward qila olmaydi va saqlay olmaydi.
- Parolni o'zgartirish, panelga boshqa admin qo'shish.

### Foydali
- Kino havolasi `https://t.me/BOT?start=48213` ko'rinishida bo'ladi. Uni kinolar ro'yxatidagi 📋 tugmasi bilan nusxalaysiz va kanal postlariga qo'yasiz.
- Botda `/stat` buyrug'i adminlarga tezkor statistikani ko'rsatadi.

> Avvalgi versiyani ishga tushirgan bo'lsangiz: eski `movies` jadvali avtomatik `movies_old_v1` deb qayta nomlanadi. Kinolarni yangi usulda (link bilan) qayta qo'shasiz.
