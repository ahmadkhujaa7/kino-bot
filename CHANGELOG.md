# O'zgarishlar tarixi

## 3.3.2 — Kino kodini admin o'zi tanlaydi
- Bot 5 xonali bo'sh kodni taklif qiladi, lekin admin 1 xonalidan 9 xonagacha istalgan kodni yoza oladi
- Kod yozilayotganda panel darhol ko'rsatadi: bo'sh yoki band (qaysi kino egallagani bilan)
- Boshidagi nollar hisobga olinmaydi: «007» va «7» — bitta kod, foydalanuvchi qanday yozsa ham kino topiladi
- «🎲 Yangi kod» tugmasi ko'p botli panelda ham ishlaydi

## 3.3.1 — Ko'p botlar bilan ishlash
- «Botlar» sahifasida qo'shish formasi barcha bot turlarini ko'rsatadi (P2P to'ldirish ham)
- Yangi bot qo'shishda shu turdagi boshqa botdan sozlamalarni ko'chirish: matnlar, narxlar, kartalar, Telegram adminlari
- Botlar ro'yxatida tur bo'yicha filtr va qidiruv; yon menyuda botlar ko'p bo'lsa qidiruv maydoni

## 3.3.0 — 💳 P2P to'ldirish boti
- Yangi bot turi: mijoz summa kiritadi, karta rekvizitini oladi, «To'ladim» bosib chek skrinshotini yuboradi
- Cheklar adminlarga Telegram'da «Tasdiqlash / Rad etish» tugmalari bilan keladi; panelda ham tasdiqlash mumkin (summani o'zgartirib)
- Bir nechta karta, navbat bilan beriladi; har biriga kunlik limit
- To'lov uchun vaqt, vaqti o'tgan to'lovlar avtomatik yopiladi (chekni 1 kun ichida yuborish mumkin)
- Botdagi barcha matn va tugmalar paneldan tahrirlanadi
- Xabar yuborishda «premiumlarga yubormaslik» tanlovi faqat kino botda ko'rinadi

## 3.2.0 — Stars botda ro'yxatdan o'tish
- 📱 Yangi foydalanuvchi «Raqamni yuborish» tugmasi orqali telefon raqamini yuboradi, shundan keyingina botdan foydalanadi
- Faqat o'z raqami qabul qilinadi; xohlasangiz faqat +998 raqamlar
- Panelda yoqish/o'chirish (Narxlar va to'lov → Ro'yxatdan o'tish)
- Raqam mijozlar ro'yxatida, mijoz sahifasida, buyurtma va to'lovlarda ko'rinadi; raqam bo'yicha qidirish

## 3.1.0 — Stars bot kengaytirildi, panelning yangi dizayni
- 💎 **Telegram Premium sotish** (3, 6, 12 oy): tariflar panelda, buyurtmani admin bajaradi
- 👥 **Referal**: shaxsiy havola, do'st har safar to'ldirganda taklif qilganga % bonus
- 🎁 **Promokodlar**: balansga bonus yoki keyingi buyurtmaga chegirma; limit va muddat bilan
- Balans yetmasa — yetmagan summani to'ldirish tugmasi, to'lov tasdiqlangach buyurtma **avtomatik** yaratiladi
- Buyurtmada navbatdagi o'rin ko'rsatiladi
- **Tannarx va sof foyda**: 1 ⭐ va Premium tannarxi, statistikada sof foyda
- 🎨 **Panel dizayni butunlay yangilandi**: yorug' va qorong'i mavzu (almashtirgich, tizimga moslashadi),
  botlar Telegram'dagi chatlar ro'yxati kabi — kutilayotgan buyurtma va cheklar soni bilan

## 3.0.0 — bir nechta bot bitta panelda
- 🤖 **Ko'p botli platforma**: botlar paneldan token bilan qo'shiladi, har biri alohida jarayonda ishlaydi
- Har bir botning bazasi, foydalanuvchilari, reklamalari, kanallari va fayllari **alohida** saqlanadi
- Sidebar'da bot almashtirgich; sahifalar /b/<id>/... manzilida
- 👥 **Adminlar va ruxsatlar**: bosh admin (hammasi) va oddiy admin (faqat belgilangan botlar)
- ⭐ **Stars sotuvchi bot**: paketlar yoki ixtiyoriy miqdor, qabul qiluvchi @username, balans,
  buyurtmalar (admin qo'lda bajaradi), majburiy obuna va reklama
- 💳 Balansni to'ldirish: karta + chek (panelda tasdiqlash), **Click** va **Payme** (avtomatik, webhook)
- Panel: buyurtmalar navbati, cheklar, mijozlar va balans tarixi, narxlar va to'lov sozlamalari
- Har bir botning Telegram adminlari paneldan belgilanadi (.env dagi ADMIN_IDS — zaxira)
- Zaxira nusxa endi barcha bazalarni bitta zip'ga oladi
- 2.x dan avtomatik ko'chish: mavjud kino bot 1-bot bo'lib qoladi, eski adminlar bosh admin bo'ladi

## 2.3.0
- 📨 **Zayavkali kanallar**: kanal qo'shishda «Zayavka» tanlansa, bot o'zi zayavkali havola yaratadi
- Qo'shilish so'rovi yuborgan foydalanuvchi obuna bo'lgan hisoblanadi (so'rovni qabul qilish shart emas)
- So'rov yuborilishi bilan bot so'ralgan kinoni avtomatik yuboradi
- Har bir havola bo'yicha statistika: jami, bugun, 7 kun, 14 kunlik grafik; yangi havola yaratish, joriy qilish, bekor qilish
- Obuna tekshiruvi natijasi 5 daqiqa eslab qolinadi (bot tezroq, Telegram limitlariga tushmaydi)

## 2.2.0
- 💎 **Premium (Telegram Stars)**: tariflar, /premium menyusi, Stars orqali to'lov, muddatni uzaytirish
- Premium foydalanuvchilar majburiy obunasiz kino oladi va reklama xabarlari ularga yuborilmaydi
- /terms (xariddan oldin rozilik), /paysupport — Telegram talablariga muvofiq
- Admin panelda Premium bo'limi: tariflar, premium foydalanuvchilar, to'lovlar, Stars'ni qaytarish (refund), premium sovg'a qilish, matnlar
- Premium tugashiga 1 kun qolganda eslatma, yangi to'lov haqida adminga xabar

## 2.1.0
- Admin panelda **Yangilanish** bo'limi: GitHub'dagi yangi versiyani bir tugma bilan o'rnatish
- Yangilashdan oldin bazaning zaxira nusxasi, yangi kodni alohida sinash, ishga tushmasa avtomatik eski versiyaga qaytish
- `run.py` — bot va panelni birga ishga tushiradi va kuzatadi (yiqilsa qayta ko'taradi)
- Bot to'xtatilganda reklama yuborish joyi saqlanadi va keyin davom etadi

## 2.0.0
- Kino kanal post linki orqali qo'shiladi, 5 xonali tasodifiy kod
- Reklama va xabarlar: matn, rasm, video, kanal posti, tugmalar, test yuborish, progress
- Yangi dizayn, sozlamalar (start xabari, kontentni himoyalash)

## 1.0.0
- Telegram kino bot, majburiy obuna, login/parolli web admin panel
