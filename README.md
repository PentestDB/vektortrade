<div align="center">

# 📈 VektorTrade Dashboard

**A clean, Thai-language Streamlit dashboard to control & monitor a [Freqtrade](https://github.com/freqtrade/freqtrade) bot on Binance Spot** — with an EMA-cross + RSI strategy, live candlestick charts, and Thai Telegram trade alerts.

![Python](https://img.shields.io/badge/Python-3.10–3.13-blue?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.40%2B-FF4B4B?logo=streamlit&logoColor=white)
![Freqtrade](https://img.shields.io/badge/Freqtrade-2024.1%2B-1f6feb)
![Plotly](https://img.shields.io/badge/Plotly-5.20%2B-3F4F75?logo=plotly&logoColor=white)
![Exchange](https://img.shields.io/badge/Binance-Spot-F0B90B?logo=binance&logoColor=black)

![VektorTrade Dashboard — Dry-run](assets/dashboard-dryrun.png)

</div>

> ### 📖 คู่มือภาษาไทยฉบับเต็ม → **[README_TH.md](README_TH.md)**
> (ขั้นตอนติดตั้ง, ตั้งค่า `.env` / config, API key, การใช้งานทุกหน้า)

---

## ✨ Features

| | หน้า | รายละเอียด |
|---|------|-----------|
| 📊 | **หน้าแรก / สถานะบอท** | สถานะบอท (Running/Stopped), ประวัติเทรด, PnL & win rate |
| 🧪 | **เทรดจำลอง (Dry-run)** | เริ่ม/หยุดบอทจำลอง, **กราฟ Candlestick + EMA20/50 + จุดซื้อ/ขาย**, realtime pulse, auto-refresh, PnL ตามรายคู่ |
| 🚨 | **เทรดจริง (Live)** | `dry_run: false` — warning banner, ยืนยันด้วยการพิมพ์ `LIVE`, **ตรวจ Binance API Key ก่อนเริ่ม** |
| 🧪 | **ทดสอบย้อนหลัง** | `download-data` + `backtesting` (เริ่ม/หยุดได้), สรุปกำไร/win rate |
| 📲 | **ทดสอบแจ้งเตือน** | ส่งข้อความทดสอบเข้า Telegram (ภาษาไทย) |
| ⚙️ | **ตั้งค่า** | แก้ `config.json`, Binance API Key, และ `.env` ได้จาก UI |

- 🕯️ **Candlestick chart** — ดึงราคาล่าสุดจากตลาดจริง (ccxt / Binance public klines), EMA20/50, จุด buy/sell จากฐานข้อมูล
- 📡 **Realtime pulse** — กราฟเส้นราคา + heartbeat อัปเดตอัตโนมัติแม้ยังไม่มีไม้
- 🇹🇭 UI ภาษาไทยทั้งหมด · ธีมทันสมัย · ทุก path เป็น **relative** (clone แล้วรันได้ทันที)

---

## 🚀 Quick start

```bash
# 1) ติดตั้ง (ต้องมี TA-Lib native lib ก่อน — ดู README_TH.md)
python -m venv .venv
# Windows:  .\.venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2) ตั้งค่า .env (Telegram) ของตัวเอง
cp .env.example .env          # Windows: copy .env.example .env
#   ใส่ TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID

# 3) ตรวจ/แก้ config (คู่เงิน, stake, dry_run) + ใส่ Binance API Key (เฉพาะเทรดจริง)
#    ไฟล์: user_data/configs/config.json

# 4) รัน Dashboard
streamlit run app.py
```
เปิดเบราว์เซอร์ที่ `http://localhost:8501`

---

## 🗂️ Project layout

```
app.py                     # Streamlit dashboard (6 หน้า)
requirements.txt           # dependencies ทั้งหมด
assets/                    # รูปภาพประกอบ README
user_data/
  configs/config.json      # config (dry_run: true, BTC/ETH/SHIB, USDT)
  strategies/              # MyBaseStrategy.py + telegram_helper.py
scripts/telegram_notify.py # Telegram sender (standalone, ใช้ requests)
.env.example               # ตัวอย่างตัวแปรสภาพแวดล้อม
README_TH.md               # คู่มือไทยฉบับเต็ม
```

> ทุก path อ้างอิงแบบ **relative** จาก `Path(__file__)` → clone ไปเครื่องอื่นรันได้ทันที
> ไฟล์ `config.json` / `.env` ในรีโปเป็นเพียง **ตัวอย่าง** (ไม่มี key/secret จริง)

---

## ⚙️ Requirements

- **Python 3.10–3.13** (แนะนำ 3.12)
- **TA-Lib native library** — Windows: wheel จาก https://github.com/cgohlke/talib-build/releases · Ubuntu: `apt-get install build-essential ta-lib` · macOS: `brew install ta-lib`
- Internet สำหรับราคาเรียลไทม์ / Telegram / download-data

## ⚠️ ความเสี่ยง (Risk)

> **Live mode ใช้เงินจริง** — ทดสอบ Dry-run + Backtest ให้แน่ใจก่อน
> **ห้ามเปิดสิทธิ์ Withdraw** บน Binance API Key — เปิดแค่ **Read + Spot Trading**

---

<div align="center">

Built on top of open-source **[Freqtrade](https://github.com/freqtrade/freqtrade)** · Made with ❤️ and Streamlit

</div>

