# Ganijanov Shashka — Telegram boti (24/7 bulutda)

Rus shashkasi (8×8) uchun tezkor Telegram boti: internet orqali ikki o'yinchi o'ynaydi, ichida chat bor, har bir duelning **yutgan/yutqazgan hisobi va tarixi** saqlanadi. Telefon ilovasini o'rnatish shart emas — Telegramning o'zida ishlaydi.

> **Doimiy ishlash:** bot Render (yoki Railway) bulutida ishga tushirilgandan keyin kompyuteringizni o'chirsangiz ham, uyda internet uzilsa ham bot ishlayveradi. Faqat telefonda internet kerak bo'ladi.

---

## ⚡ 24/7 ishga tushirish (Render + UptimeRobot, bepul)

Barcha tayyor fayllar: `Procfile`, `render.yaml`, `runtime.txt`, `requirements.txt`, `bot.py`, `server.py`, `checkers.py`, `webapp/`.

### 1-qadam: GitHub'ga yuklash

1. [github.com](https://github.com) → **New repository** → nomi masalan `ganijanov-shashka` → **Create repository**.
2. Kompyuterda shu papkaga kirib, fayllarni yuklang (Git o'rnatilgan bo'lishi kerak):

```bash
cd "C:\Users\Qudrat PC\Documents\Проект по умолчанию\telegram-checkers"
git init
git add .
git commit -m "Ganijanov Shashka bot"
git branch -M main
git remote add origin https://github.com/SIZNING_LOGIN/ganijanov-shashka.git
git push -u origin main
```

> ⚠️ **`token.txt` va `games.json` GitHub'ga yuklanmaydi** — ular `.gitignore` ga kiritilgan. Tokenni hech qachon GitHub'ga yuklamang!
> Agar token avval chatda yuborilgan bo'lsa, xavfsizlik uchun [@BotFather](https://t.me/BotFather) → `/revoke` → yangi token oling va uni faqat Render'dagi `BOT_TOKEN` ga kiriting.

### 2-qadam: Render'da botni yoqish

1. [render.com](https://render.com) → ro'yxatdan o'ting (GitHub bilan kirish qulay).
2. **New + → Blueprint** → GitHub repozitoriyni tanlang → `render.yaml` avtomatik topiladi → **Apply**.
   *Yoki:* **New + → Web Service** → repozitoriyni ulang:
   - Runtime: `Python 3`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python bot.py`
   - Health Check Path: `/health`
3. **Environment Variables** bo'limiga qo'shing:
   - `BOT_TOKEN` = BotFather bergan token (`123456:AAH...`)
4. **Create Web Service** bosing. 2–3 daqiqa ichida bot ishga tushadi.

Mini App HTTPS manzili **avtomatik** aniqlanadi (`RENDER_EXTERNAL_URL`), `webapp_url.txt` yozish shart emas. Loglarda `URL: https://...onrender.com` ko'rinishi kerak.

### 3-qadam: UptimeRobot (muhim — uxlamasligi uchun)

Render'ning bepul rejasi 15 daqiqa so'roq bo'lmasa web xizmatni to'xtatadi (uxlatadi). UptimeRobot har 5 daqiqada `/health` ga so'roq yuborib, botni doim tirik tutadi:

1. [uptimerobot.com](https://uptimerobot.com) → ro'yxatdan o'ting.
2. **Add New Monitor**:
   - Monitor Type: `HTTP(s)`
   - Friendly Name: `Shashka bot`
   - URL: `https://SIZNING_XIZMAT.onrender.com/health`
   - Monitoring Interval: `5 minutes`
3. **Create Monitor** bosing. Tayyor! ✅

Endi kompyuter o'chgan/uzilgan bo'lsa ham bot 24/7 ishlaydi.

### 4-qadam: Tekshirish

1. Telegram'da `@shashka_duel_bot` ga kiring, `/start` yozing.
2. **«🎮 Mini App'da o'ynash»** tugmasi chiqishi kerak — bosing.
3. Mini App ichida `🎲 Random o'yinchi topish` yoki `@username qidirish`, chat va `📊 duel statistikasi` ishlaydi.

---

## Alternativa: Railway (uxlatmaydi, bepul sinov krediti)

1. [railway.app](https://railway.app) → **New Project → Deploy from GitHub Repo**.
2. **Variables** → `BOT_TOKEN` qo'shing.
3. `railway.json` start komandasini (`python bot.py`) va `/health` tekshiruvini o'zi belgilaydi.
4. Chiqqan HTTPS manzili (`RAILWAY_PUBLIC_DOMAIN`) Mini App uchun avtomatik ishlatiladi; UptimeRobot shart emas.

---

## Kompyuterda sinash (faqat lokal uchun)

```bash
pip install -r requirements.txt
python bot.py
```

Windows'da `python` ishlamasa, Python 3.10+ ni [python.org](https://www.python.org/downloads/) dan o'rnating (*Add Python to PATH* ni belgilang).

Mini App'ni local kompyuterda ochish uchun HTTPS tunnel kerak:

```bash
cloudflared tunnel --url http://localhost:8080
```

Kelgan `https://...trycloudflare.com` havolasini `webapp_url.txt` ga yozing (bu **vaqtinchalik**, kompyuter o'chsa o'chadi — 24/7 uchun yuqoridagi Render/Railway kerak).

---

## O'yin buyruqlari

| Buyruq | Vazifasi |
| --- | --- |
| `/start` | Yo'riqnoma va Mini App tugmasi |
| `/newgame` | Guruhda yangi partiya (2-kishi «⚪ Oq bo'lib o'ynash» tugmasini bosadi) |
| `/duel @username` | Shaxsiy chatlarda ikki o'yinchi o'rtasida partiya + xabar almashish |
| `/solo` | AI'ga qarshi yolg'iz o'ynash |
| `/stat` | Yutgan / yutqazgan / durang hisobi |
| `/history` | Oxirgi duellar tarixi |
| `/move c3-d4` yoki `c3-d4` | Kod bilan yurish |
| `/board` | Taxtani qayta yuborish |
| `/restart` | Partiyani qayta boshlash |
| `/rules` | Qoidalar |

Taxtadagi kataklarni bosib ham yurish mumkin: avval o'z shashkangizni, keyin bo'sh katakni tanlang. Ko'p yutishda har bir oraliq katakni bosasiz (yoki `c3:e5:g7` kodini yozasiz).

## Qoidalar (Rus shashkasi 8×8)

- Oddiy shashka faqat oldinga yuradi, lekin oldinga ham, orqaga ham yuta oladi.
- Dama diagonal bo'ylab istalgan masofaga yuradi va uzoqdan yutadi.
- Yutish majburiy; eng ko'p shashka yutadigan yo'l tanlanadi; ko'p yutish oxirigacha davom etadi.
- Oxirgi qatorga yetgan shashka damaga aylanadi va yurish tugaydi.
- Raqib yurish qila olmasa — yutqazdi.

## Telegram Mini App (in-bot ilova)

Bot ichidagi ilovada **random o'yinchi topish** (`🎲 Random o'yinchi topish`) yoki **do'stingizni @username orqali qidirish** mumkin:
- `webapp/index.html` + `webapp/style.css` + `webapp/app.js` — mobil (Telegram WebApp API) interfeysi, katakli taxta, chat va duel statistikasi.
- `server.py` — WebSocket server (`/ws`), `initData` autentifikatsiyasi, `/health`, matchmaking, server-side qoidalari va AI (aiohttp).
- `python bot.py` polling va Mini App serverini (`PORT`, default `8080`) bitta jarayonda ishga tushiradi.
- HTTPS URL: bulutda `RENDER_EXTERNAL_URL` / `RAILWAY_PUBLIC_DOMAIN` orqali avtomatik, lokalda `WEBAPP_URL` yoki `webapp_url.txt`.

## Muammo bo'lsa

| Alomat | Sabab / yechim |
| --- | --- |
| `/start` da Mini App tugmasi yo'q | Logda `URL: sozlanmagan` bo'ladi → `BOT_TOKEN` to'g'riligini yoki URL manzilini tekshiring |
| Render logida `BOT_TOKEN topilmadi` | Environment Variables ga `BOT_TOKEN` qo'shilmagan |
| 15 daqiqadan keyin sekin ishga tushadi | UptimeRobot `/health` pingsini sozlang (yoki Railway'ga o'ting) |
| Mini App ochilib, ulanmaydi | Xizmat HTTPS manzili `https://...` bilan boshlanishi va `/ws` ishlashi kerak |

## Testlar

```bash
python test_checkers.py
python test_bot.py
python test_webapp.py
```

Fayllar:
- `checkers.py` — qoidalar dvigateli va alpha-beta AI (faqat Python standart kutubxonasi).
- `bot.py` — Telegram interfeysi, guruh/duel rejimlari, chat, `/stat`, `/history`, hosting avto-anqlash.
- `server.py` — Mini App WebSocket serveri va `/health`.
- `stats.py` / `stats.json` — duel statistikasi va tarixi (avtomatik yaratiladi, GitHub'ga kirmaydi).
- `games.json` — lokal saqlangan partiyalar (avtomatik yaratiladi, GitHub'ga kirmaydi).
