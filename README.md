# Moliya 2.0 — dastlabki MVP

Shaxsiy moliyaviy boshqaruvning dastlabki web-versiyasi: hamyonlar, daromad va xarajat, hamyonlararo pul o'tkazish, debitor/kreditor qarzlar, qarzni qisman qaytarish, aktivlar, UZS asosiy balans va oylik daromad/xarajat.

> Muhim: hozirgi versiya dastlabki MVP. Unda buxgalteriya auditi, CSRF himoyasi, tahrirlash, zaxira tiklash va ishlab chiqarish xavfsizlik tekshiruvlari to'liq amalga oshirilmagan. Real moliyaviy maxfiy ma'lumotlarni kiritishdan oldin xavfsizlikni kuchaytiring. USD summalari asosiy UZS balansiga avtomatik konvertatsiya qilinmaydi.

## Ishga tushirish (Docker va Docker Compose)

1. Serverda Docker va Docker Compose mavjud bo'lsin.
2. Repozitoriyni yuklang:

```bash
git clone https://github.com/Shurik96794/moliya-2.0.git
cd moliya-2.0
cp .env.example .env
```

3. `.env` faylida uzun va maxfiy `ADMIN_PASSWORD` va kamida 24 belgilik tasodifiy `SESSION_SECRET` o'rnating. Misol yaratish:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

4. Ishga tushiring:

```bash
docker compose up -d --build
docker compose ps
curl http://127.0.0.1:8001/health
```

5. Dastur standart sozlamada xavfsizlik uchun **faqat serverning o'zida** `http://127.0.0.1:8001` manzilida ishlaydi. Boshqa kompyuterdan foydalanish uchun HTTPS reverse proxy (Nginx yoki Caddy) sozlang. `.env` da `COOKIE_SECURE=true` qiling va HTTPS orqali kiring.

Login: `ADMIN_USERNAME` (standart `admin`); parol: `.env` da o'zingiz belgilagan `ADMIN_PASSWORD`.

### Tekshiruv

- Hamyon yarating va boshlang'ich qoldiq kiriting.
- Daromad va xarajat qo'shing; qoldiq yangilanishini ko'ring.
- Bir valyutadagi ikki hamyon o'rtasida pul o'tkazing.
- Qarz yozing, qisman to'lang, qoldiqni tekshiring.
- Aktiv qo'shing, bosh sahifada balansni ko'ring.

### Muhim ogohlantirishlar

- `.env`, `*.db`, `backups/` Git'ga tushmaydi. Shaxsiy ma'lumotlarni repozitoriyga yuklamang.
- Docker named volume (`moliya_data`) ma'lumotlarni saqlaydi; uni o'chirmang. Rejali zaxira nusxalari hozircha alohida sozlanishi kerak.
- Ilovani internetga ochishdan oldin xavfsizlik auditi, CSRF himoyasi, doimiy HTTPS, backup va qayta tiklash testi kerak.

## Telegram Mini App (iPhone)

1. Telegramdagi BotFather orqali shaxsiy bot yarating. Serverdagi `.env` fayliga
   `TELEGRAM_BOT_TOKEN` va moliya bazasiga kirishi kerak bo‘lgan egasining raqamli
   `TELEGRAM_OWNER_ID` qiymatini yozing. Bot tokenini maxfiy saqlang.
2. HTTPS sozlangan manzilga dastur yangilanishini joylang. `.env` faylida
   `COOKIE_SECURE=true` qilib, xizmatni `docker compose up -d --build` bilan
   yangilang.
3. BotFather orqali botning menyu tugmasi nomini **Moliya** qilib, URL sifatida
   `https://sizning-domeningiz/telegram` manzilini kiriting.
4. iPhone’da bot suhbatini oching va **Moliya** tugmasini bosing. Birinchi
   foydalanishda hamyon yarating, so‘ng **Kirim qo‘shish** yoki **Chiqim qo‘shish**
   tugmasini tanlang.

Telegram kirishida server bot imzosini, so‘rov vaqtini va egasining Telegram
ID raqamini tekshiradi. Mini App veb-versiya bilan bir xil hamyon va
tranzaksiyalar bazasidan foydalanadi.
