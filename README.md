# 🤖 Telegram botlar platformasi: bir nechta bot bitta admin panelda

Bitta web panel (Flask) orqali bir nechta Telegram botni boshqarasiz. Botlar paneldan token bilan qo'shiladi.
Har bir botning bazasi, foydalanuvchilari, reklamalari va kanallari **alohida** saqlanadi.

Hozircha ikki xil bot bor:

- **🎬 Kino bot**: foydalanuvchi kino kodini yuboradi, bot kinoni jo'natadi. Premium obuna (Telegram Stars) bor.
- **⭐ Stars sotuvchi bot**: foydalanuvchi balansini to'ldiradi (karta + chek, Click, Payme) va Telegram Stars yoki Telegram Premium buyurtma qiladi. Buyurtmani admin bajaradi. Referal dasturi va promokodlar ham bor.
- **💳 P2P to'ldirish boti**: mijoz biror xizmatdagi (masalan, sayt) balansini to'ldirmoqchi bo'ladi: summa kiritadi, bot karta rekvizitini beradi, mijoz «To'ladim» bosib chek skrinshotini yuboradi, admin tasdiqlaydi.

Ikkala turda ham bor: majburiy obuna (zayavkali kanallar bilan), tugmali reklama va xabarlar, statistika.

Panelda adminlar ikki xil bo'ladi:

- **Bosh admin** — barcha botlar, adminlar va yangilash;
- **oddiy admin** — faqat unga biriktirilgan botlar.

## Tuzilishi

```
kino-bot/
├── run.py               # Panel + har bir botni alohida jarayonda ishga tushiradi va kuzatadi (asosiy)
├── bot.py               # Bitta botni ishga tushirish: python bot.py --bot ID
├── bots/                # Bot turlari: common.py (obuna, reklama), kino.py, stars.py, p2p.py
├── registry.py          # Platforma: botlar ro'yxati, adminlar, ruxsatlar (panel.db)
├── database.py          # Har bir botning bazasi (alohida fayl)
├── stars_db.py          # Stars bot: balans, buyurtmalar, to'lovlar
├── p2p_db.py            # P2P bot: kartalar, to'lovlar, matnlar
├── payments.py          # Click/Payme to'lov havolalari
├── updater.py           # Paneldan xavfsiz yangilash
├── selftest.py          # Yangi versiyani o'rnatishdan oldingi sinov
├── admin/app.py         # Web admin panel (+ platform_views, stars_views, p2p_views, payment_api)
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

### Botlar
Panel → **Botlar** → **Bot qo'shish**:

1. Bot turini tanlang (🎬 Kino yoki ⭐ Stars).
2. @BotFather'dan olingan tokenni kiriting.
3. Bot bir necha soniyada o'zi ishga tushadi.

Har bir bot alohida jarayonda ishlaydi: biri xato qilsa, boshqalariga ta'sir qilmaydi. Botlar yon menyuning tepasida Telegram'dagi chatlar kabi ro'yxat bo'lib turadi: bosib o'tasiz, Stars botida kutilayotgan buyurtma va cheklar soni belgida ko'rinadi.

Panelda yorug' va qorong'i mavzu bor (yon menyudagi 🌙/☀️ tugma). Birinchi kirishda telefon yoki kompyuterning o'z sozlamasiga moslashadi.

Ma'lumotlar quyidagicha saqlanadi:

- 2.x dan qolgan kino bot — `kino.db`;
- yangi botlar — `data/bots/<ID>/bot.db`;
- adminlar va botlar ro'yxati — `panel.db`.

Botni to'xtatish yoki paneldan o'chirish uning ma'lumotlarini o'chirmaydi.

### Adminlar va ruxsatlar
Panel → **Adminlar** (faqat bosh admin uchun). Yangi admin qo'shasiz va u boshqaradigan botlarni belgilaysiz.

Oddiy admin faqat belgilangan botlarni ko'radi. Bot qo'shish, adminlar va yangilash bo'limlari unga yopiq.

Har bir botning **Telegram adminlari** alohida, panel → **Bot sozlamalari** bo'limida beriladi. Ular:

- majburiy obunasiz foydalanadi;
- test xabarlarni oladi;
- yangi buyurtma va cheklar haqida xabar oladi.

### ⭐ Stars sotuvchi bot
Foydalanuvchi tomonida jarayon:

1. **⭐ Stars sotib olish** → paketni yoki ixtiyoriy miqdorni tanlaydi.
2. Stars qaysi @username'ga yuborilishini yozadi.
3. Buyurtmani tasdiqlaydi, pul balansdan yechiladi.

Admin tomonida: panel → **Buyurtmalar**. Stars'ni (masalan, Fragment orqali) yuborib, **Bajarildi** ni bosasiz. Mijozga xabar boradi. **Bekor** qilinsa, pul mijozning balansiga qaytadi.

Balansni to'ldirish usullari (panel → **Narxlar va to'lov**):

- **Karta + chek**: karta raqamini kiritasiz. Mijoz chek rasmini yuboradi, siz **To'lovlar** bo'limida tasdiqlaysiz. Summani o'zgartirish ham mumkin.
- **Click**: Service ID, Merchant ID va Secret key'ni kiritasiz. Sahifadagi Prepare va Complete URL'larini Click kabinetiga qo'yasiz.
- **Payme**: Merchant ID va kalitni kiritasiz. Endpoint URL'ni Payme kassa sozlamalariga qo'yasiz. Hisob maydoni nomi: `order_id`.

Click va Payme to'lovlari webhook orqali **avtomatik** tasdiqlanadi. Takroriy so'rovda pul ikki marta qo'shilmaydi. Har bir so'm **Mijozlar** bo'limidagi balans tarixida ko'rinadi.

Qo'shimcha imkoniyatlar:

- **Telegram Premium** (panel → Narxlar va to'lov): 3, 6, 12 oylik tariflar. Tarif qo'shilgach, botda «💎 Telegram Premium» tugmasi chiqadi.
- **Tannarx**: 1 ⭐ va har bir Premium tarifi sizga necha so'mga tushishini kiritasiz. Statistikada **sof foyda** ko'rinadi.
- **Referal** (panel → Referal va promokod): foizni kiritasiz. Har bir mijozning o'z havolasi bo'ladi, do'sti har safar balansini to'ldirganda shu foiz taklif qilganning balansiga tushadi.
- **Promokodlar**: bonus (balansga so'm) yoki chegirma (keyingi buyurtmaga %). Necha marta ishlatilishi va muddatini belgilash mumkin. Har mijoz bir kodni bir marta ishlatadi.
- Balans yetmasa, bot **yetmagan summani to'ldirishni** taklif qiladi. To'lov tasdiqlangach, buyurtma **avtomatik** yaratiladi.
- Mijoz buyurtmasining navbatda nechanchi ekanini ko'radi.
- **Ro'yxatdan o'tish**: yangi foydalanuvchi «📱 Raqamni yuborish» tugmasi orqali o'z raqamini yubormaguncha botdan foydalana olmaydi. Panel → Narxlar va to'lov → Ro'yxatdan o'tish bo'limida o'chirib qo'yish yoki faqat +998 raqamlarni qabul qilishni yoqish mumkin. Raqamlar **Mijozlar** bo'limida ko'rinadi.

> Click va Payme ishlashi uchun panel **https** manzilda ochiq bo'lishi va `.env` da `PUBLIC_URL` yozilgan bo'lishi kerak. `/pay/...` manzillari login so'ramaydi, ular imzo yoki kalit bilan himoyalangan.
> Haqiqiy to'lovlarni yoqishdan oldin Payme test kassasida (Test rejimi) va Click test muhitida sinab ko'ring.

### 💳 P2P to'ldirish boti

Paneldagi **Botlar** sahifasida bot qo'shayotganda turini «P2P to'ldirish» qilib tanlang. Shu turdagi bot allaqachon bo'lsa, «Sozlamalarni ko'chirish» dan uni tanlang: kartalar, matnlar, to'lov sozlamalari va Telegram adminlari yangi botga ko'chadi.

Mijoz uchun jarayon:

1. «💳 Balansni to'ldirish» tugmasini bosadi.
2. Xizmatdagi ID raqamini yozadi (bu qadamni o'chirib qo'yish mumkin).
3. Summani yozadi yoki tezkor tugmadan tanlaydi.
4. Bot karta raqamini, egasini va summani yuboradi. Karta raqami bosilganda nusxalanadi.
5. Mijoz pulni o'tkazadi, «✅ To'ladim» ni bosadi va chek skrinshotini yuboradi.

Admin uchun:

- Chek **botning Telegram adminlariga** keladi. Ular «Bot sozlamalari» bo'limida kiritiladi. Chek ostida «✅ Tasdiqlash» va «❌ Rad etish» tugmalari bo'ladi. Rad etishda tayyor sababni tanlash yoki o'z sababini yozish mumkin.
- Xuddi shu chekni panelning **To'lovlar** bo'limida ham ko'rasiz. Tasdiqlashda summani chekdagi haqiqiy summaga o'zgartirish mumkin.
- Qaysi joyda tasdiqlansa ham, mijozga natija boradi. Boshqa adminlardagi chek xabaridan tugmalar olib tashlanadi, o'rniga natija yoziladi.

Pulni xizmatdagi hisobga (masalan, saytdagi balansga) admin o'zi tushiradi, keyin «Tasdiqlash» ni bosadi. Bot pul ushlamaydi va saytga ulanmaydi.

Panelda quyidagilar sozlanadi:

- **Kartalar**: bir nechta karta qo'shish mumkin. Mijozga navbat bilan, eng uzoq ishlatilmagan faol karta beriladi. Har bir kartaga kunlik limit qo'yish mumkin: limitga yetgan karta o'sha kuni berilmaydi.
- **To'lov sozlamalari**: xizmat nomi, ID so'rash, eng kam va eng ko'p summa, tezkor summalar, to'lov uchun vaqt, telefon raqami majburiyligi.
  - Belgilangan vaqtda chek yuborilmasa, to'lov «vaqti tugagan» bo'ladi va karta limiti bo'shaydi.
  - Mijoz kech to'lagan bo'lsa, chekni 1 kun ichida baribir yubora oladi.
- **Matnlar va tugmalar**: bot yozadigan har bir xabar va menyu tugmalarining nomi. Maydonni bo'sh qoldirsangiz, standart matn ishlatiladi.

> Shaxsiy kartaga tadbirkorlik to'lovlarini qabul qilish bank shartlari va soliq qoidalariga zid bo'lishi mumkin. Bu masalani bankingiz bilan aniqlashtiring.

### Kino qo'shish (link orqali)
1. Kinolar uchun kanal oching (maxfiy bo'lgani yaxshi) va **botni admin qiling**.
2. Kinoni shu kanalga video qilib yuklang.
3. Postni bosib turing → **«Havolani nusxalash»** (`https://t.me/c/123.../45`).
4. Panel → **Kino qo'shish**. Bot 5 xonali bo'sh kodni o'zi taklif qiladi (🎲 tugmasi bilan almashtirasiz). Xohlasangiz, kodni o'zingiz yozing: 1 xonalidan 9 xonagacha. Yozayotganingizda panel kod band yoki bo'sh ekanini darhol ko'rsatadi. Keyin linkni, nomni va tavsifni kiriting.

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

### Bot sozlamalari
- `/start` xabari matni. `{name}` o'rniga foydalanuvchi ismi qo'yiladi.
- Botning Telegram adminlari (ID).
- **Kinolarni himoyalash** (faqat kino bot): yoqilsa, foydalanuvchi kinoni forward qila olmaydi va saqlay olmaydi.
- O'z parolingizni yon menyuning pastidagi ismingizni bosib (**Profil**) o'zgartirasiz.

### Foydali
- Kino havolasi `https://t.me/BOT?start=48213` ko'rinishida bo'ladi. Uni kinolar ro'yxatidagi 📋 tugmasi bilan nusxalaysiz va kanal postlariga qo'yasiz.
- Botda `/stat` buyrug'i adminlarga tezkor statistikani ko'rsatadi.

> **2.x dan 3.0 ga yangilash** paneldagi «Yangilash» tugmasi bilan bajariladi. Bunda:
> - mavjud kino bot o'z bazasi bilan **1-bot** bo'lib qoladi;
> - eski adminlar **bosh admin** bo'ladi;
> - hech qanday ma'lumot o'chirilmaydi.
