# VektorTrade Dashboard — คู่มือการใช้งาน (Binance Spot + Telegram แจ้งเตือนภาษาไทย)

> โปรเจกต์นี้คือ **VektorTrade Dashboard** (Streamlit) สำหรับควบคุม/ติดตามบอท Freqtrade
> บน Binance Spot พร้อมกลยุทธ์ EMA Cross + RSI และแจ้งเตือนภาษาไทยผ่าน Telegram
>
> **ทุก path ในโค้ดอ้างอิงแบบ relative** (จาก `Path(__file__)`) → clone ไปเครื่องอื่นแล้วรันได้ทันที

โปรเจกต์นี้ตั้งค่าสำหรับ **เทรด Spot บน Binance (Global)** ด้วยกลยุทธ์ EMA Cross + RSI
พร้อมระบบ **แจ้งเตือนภาษาไทยผ่าน Telegram** เมื่อมีการซื้อ/ขาย

---

## 1. ภาพรวมไฟล์ในโปรเจกต์

```
.
├── app.py                        # Web UI / Dashboard (Streamlit) — เมนู 6 หน้า (ภาษาไทย)
├── requirements.txt              # dependencies ทั้งหมด (pip install -r requirements.txt)
├── .env.example                  # ตัวอย่างตัวแปรสภาพแวดล้อม (คัดลอกเป็น .env)
├── .gitignore                    # กัน .env / *.sqlite / logs / data / __pycache__
├── README_TH.md                  # คู่มือการใช้งานภาษาไทย (ไฟล์นี้)
│
├── scripts/
│   └── telegram_notify.py        # ส่งข้อความ Telegram (standalone, ใช้ requests)
│
└── user_data/
    ├── configs/
    │   └── config.json           # config (dry_run: true, BTC/ETH/SHIB, USDT)
    ├── strategies/
    │   ├── MyBaseStrategy.py     # กลยุทธ์หลัก (EMA20/EMA50 + RSI14, SL -3%, Trailing)
    │   ├── telegram_helper.py    # สร้างข้อความแจ้งเตือนไทย + ส่ง Telegram
    │   └── __init__.py
    └── logs/                     # เก็บ log (สร้างอัตโนมัติ, ถูก gitignore)
```

**กลยุทธ์ (MyBaseStrategy) สรุป:**

| รายการ | ค่า |
|---|---|
| Entry (ซื้อ) | EMA20 ตัดขึ้นเหนือ EMA50 **และ** RSI14 อยู่ระหว่าง 40–65 |
| Exit (ขาย) | EMA20 ตัดลงใต้ EMA50 **หรือ** RSI14 > 70 |
| Stop-Loss | −3% |
| Take-Profit | minimal_roi 4%/2%/1% (ตามเวลาถือ) |
| Trailing Stop | เริ่มที่ +2%, ตามที่ +1% |
| Timeframe | 5m |
| คู่เงิน | BTC/USDT, ETH/USDT |

---

## 2. เตรียม Environment (venv / pip) และไฟล์ .env

> **สรุปสั้นสำหรับคนที่ clone ไปใช้:**
> 1. ติดตั้ง **freqtrade** + dependencies: `pip install -r requirements.txt` (ต้องมี TA-Lib ก่อน)
> 2. คัดลอก `.env.example` → `.env` แล้วใส่ **Telegram token/chat_id ของตัวเอง**
> 3. ตรวจ/แก้ **`user_data/configs/config.json`** (คู่เงิน, stake, dry_run) และใส่ **Binance API Key ของตัวเอง** (เฉพาะตอนเทรดจริง)
> 4. รัน: `streamlit run app.py`
>
> ไฟล์ config/.env ในรีโปนี้เป็นเพียง **ตัวอย่าง** — ต้องตั้งค่าใหม่ด้วยข้อมูลของคุณเอง

> **โฟลเดอร์โปรเจกต์นี้** ประกอบด้วย `app.py`, `scripts/`, `user_data/configs/`,
> `user_data/strategies/`, `requirements.txt` — ทุก path ในโค้ดอ้างอิงแบบ **relative**
> จากตำแหน่งไฟล์ (`Path(__file__)` ) จึงย้าย/clone ไปเครื่องอื่นได้ทันที

### 2.1 สร้าง virtual environment และติดตั้ง dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

> ⚠️ **TA-Lib (สำคัญมากบน Windows):** แพ็กเกจ `TA-Lib` (ta-lib) ต้องมี **native C library**
> ติดตั้งในระบบก่อน ไม่งั้น `pip install` จะ error
> - Windows: ดาวน์โหลดไฟล์ wheel จาก https://github.com/cgohlke/talib-build/releases
>   แล้ว `pip install <ไฟล์>.whl` ก่อน `pip install -r requirements.txt`
> - Ubuntu/Debian: `sudo apt-get install build-essential ta-lib`
> - macOS: `brew install ta-lib`
>
> ถ้าเจอ `ModuleNotFoundError: No module named 'talib'` แปลว่ายังไม่ได้ลง native lib

> ⚠️ **เวอร์ชัน Python:** ใช้ **Python 3.10–3.13** (แนะนำ 3.12) — Python 3.14 ยังไม่รองรับ
> เพราะ wheel ของ numpy/pandas/ta-lib อาจยังไม่มี

> ⚠️ **freqtrade:** `requirements.txt` ลง `freqtrade` จาก PyPI (stable) ไว้ให้แล้ว
> ถ้าต้องการเวอร์ชัน dev/แก้ไขเอง ให้ใช้ `pip install -e <path-to-freqtrade-fork>` แทน

> ⚠️ **ต้องรัน Dashboard ด้วย Python ของ venv เดียวกัน** ที่ติดตั้ง dependencies ไว้ ไม่งั้น
> ปุ่ม download/backtest จะ error `No module named 'rapidjson'` (เพราะ freqtrade ไม่ได้อยู่ใน env นั้น)
> ```bash
> # Windows
> .\.venv\Scripts\python.exe -m streamlit run app.py
> # macOS/Linux (หลัง activate venv)
> streamlit run app.py
> ```


### 2.2 สร้างไฟล์ .env (สำหรับ Telegram)

```bash
# คัดลอกตัวอย่าง
cp .env.example .env          # Windows: copy .env.example .env
```

แก้ไข `.env` ใส่ค่าจริง:
```dotenv
TELEGRAM_BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ
TELEGRAM_CHAT_ID=123456789
```

**วิธีเอา token / chat_id:**
1. สร้างบอทกับ [@BotFather](https://t.me/BotFather) → ได้ `TELEGRAM_BOT_TOKEN`
   (ตรวจ token ว่าถูกด้วย `https://api.telegram.org/bot<TOKEN>/getMe`)
2. **ทักบอทแล้วกด Start อย่างน้อย 1 ครั้ง** แล้วเปิด
   `https://api.telegram.org/bot<TOKEN>/getUpdates` → หาค่า `chat.id`

> ⚠️ **ระวัง chat_id พิมพ์ผิด/ขาดตัวเลข!** นี่คือสาเหตุอันดับ 1 ของ error
> `Bad Request: chat not found` — ให้ copy ตัวเลขจาก `getUpdates` มาตรง ๆ
> ถ้าเป็นกลุ่ม chat_id มักขึ้นต้นด้วย `-` (เช่น `-1001234567890`)

> `.env` ถูก gitignore ไว้แล้ว (ไม่หลุดเข้า git)
> `python-dotenv` เป็น optional — ถ้าไม่ติดตั้ง สคริปต์จะใช้ fallback parser อ่าน `.env` เอง
> (`pip install python-dotenv` ถ้าต้องการ)

**ทดสอบส่งข้อความ:**
```bash
python scripts/telegram_notify.py "ทดสอบระบบแจ้งเตือน ✅"
```
> ถ้าส่งไม่สำเร็จ สคริปต์/หน้า UI จะแสดง **description จาก Telegram โดยตรง** เช่น
> `Bad Request: chat not found`, `Unauthorized` (token ผิด) เป็นต้น

### 2.3 ตั้งค่า `config.json` (และ API Key)

ไฟล์: `user_data/configs/config.json` — แก้ได้ 2 ทาง:
1. **แก้ด้วย editor** โดยตรง หรือ
2. **ผ่าน UI** ที่หน้า **⚙️ ตั้งค่า** (แนะนำ — มี validation + บันทึกกลับไฟล์ให้)

ค่าที่สำคัญ:
| คีย์ | ความหมาย | ค่าเริ่มต้น |
|---|---|---|
| `dry_run` | `true` = เทรดจำลอง (ไม่ใช้เงินจริง), `false` = เทรดจริง | `true` |
| `dry_run_wallet` | ยอดเงินจำลอง (USDT) | `1000` |
| `stake_amount` | เงินต่อไม้ (USDT) | `100` |
| `max_open_trades` | จำนวนไม้เปิดสูงสุด | `3` |
| `timeframe` | ไทม์เฟรม | `5m` |
| `exchange.pair_whitelist` | คู่เงินที่เฝ้าระวัง | `BTC/USDT, ETH/USDT, SHIB/USDT` |
| `exchange.key` / `exchange.secret` | **Binance API Key** (ต้องใช้เฉพาะเทรดจริง) | ว่าง |

> 🔑 **API Key (สำหรับเทรดจริง/Live เท่านั้น):** กรอกที่หน้า **⚙️ ตั้งค่า → 🔑 Exchange API Key**
> (หรือแก้ `exchange.key`/`exchange.secret` ใน config)
> - เปิดสิทธิ์เฉพาะ **Read + Spot Trading** — **ห้ามเปิด Withdraw**
> - Dry-run / download-data / backtest **ไม่ต้องใช้** API key
>
> ⚠️ `config.json` ที่ commit ขึ้น git จะไม่มี key/secret (เป็นค่าว่าง) — ใส่ค่าเองในเครื่องที่รัน

---

## 3. ดาวน์โหลดข้อมูลย้อนหลัง (download-data)

```bash
freqtrade download-data \
  --config user_data/configs/config.json \
  --timeframes 5m \
  --days 90
```
- `--days 90` = ดาวน์โหลดข้อมูล 90 วันย้อนหลัง (ปรับได้)
- เพิ่ม `--pairs BTC/USDT ETH/USDT` ถ้าต้องการระบุเฉพาะ
- ถ้าข้อมูลมีอยู่แล้ว freqtrade จะข้าม/อัปเดตให้อัตโนมัติ

---

## 4. ทดสอบย้อนหลัง (backtesting)

```bash
freqtrade backtesting \
  --config user_data/configs/config.json \
  --strategy MyBaseStrategy \
  --timerange 20240101-20240301
```
- `--timerange` ไม่บังคับ (ถ้าไม่ระบุจะเทสทั้งหมดที่มีข้อมูล)
- `--timeframe-detail 1m` เพิ่มความละเอียด (ถ้าต้องการ)
- ผลลัพธ์จะแสดงกำไร/ขาดทุน, จำนวนไม้, win rate, max drawdown
- ดูรายละเอียดผล: `freqtrade backtesting-show`

> เคล็ดลับ: ก่อนใช้เงินจริง **ควร backtest และ dry-run ให้เห็นผลบวกสม่ำเสมอ** ก่อน

---

## 5. รันเทรดจำลอง (dry_run: true)

config ตั้ง `"dry_run": true` ไว้แล้ว → เทรดด้วยเงินสมมติ (`dry_run_wallet: 1000`) ไม่ใช้เงินจริง

```bash
freqtrade trade \
  --config user_data/configs/config.json \
  --strategy MyBaseStrategy
```
- เมื่อมีสัญญาณซื้อ/ขาย จะได้แจ้งเตือน Telegram ภาษาไทยอัตโนมัติ
- หยุดด้วย `Ctrl+C`

### 5.1 รันเบื้องหลัง (background)

**Linux / macOS (systemd):** freqtrade มี service ให้ — แก้ path ใน `freqtrade.service` แล้ว
```bash
sudo systemctl start freqtrade
sudo systemctl status freqtrade
journalctl -u freqtrade -f      # ดู log สด
```

**ทางอื่น (nohup / tmux):**
```bash
# nohup
nohup freqtrade trade --config user_data/configs/config.json --strategy MyBaseStrategy \
  > user_data/logs/freqtrade.log 2>&1 &

# หรือ tmux (แนะนำ)
tmux new -s ft
freqtrade trade --config user_data/configs/config.json --strategy MyBaseStrategy
# กด Ctrl+B แล้ว D เพื่อออก (โปรเซสยังรันอยู่), กลับเข้า: tmux attach -t ft
```

**Windows:** ใช้ Task Scheduler หรือ `Start-Process` / เทอร์มินัลแยก

### 5.2 รันด้วย Docker

โปรเจกต์มี `docker-compose.yml` อยู่แล้ว:
```bash
docker compose up -d
docker compose logs -f          # ดู log
docker compose down             # หยุด
```
> ต้องแก้ `docker-compose.yml` ให้ชี้ `--strategy MyBaseStrategy` และ mount
> `user_data/` ให้ถูก (volume) รวมถึงใส่ `.env` (หรือ environment) สำหรับ Telegram

### 5.3 Web UI / Dashboard (Streamlit) 🖥️

โปรเจกต์มีหน้า Dashboard สำหรับควบคุม/ติดตามบอทด้วย Streamlit (`app.py`) เป็นภาษาไทย

**ติดตั้ง dependency ของ UI (ครั้งแรกครั้งเดียว):**
```bash
pip install -r requirements.txt
# (streamlit/pandas/plotly/ccxt/freqtrade รวมอยู่ใน requirements.txt แล้ว)
```

**รันหน้า Dashboard:**
```bash
# ใช้ Python ของ venv ที่ติดตั้ง freqtrade ไว้ (สำคัญ! ไม่งั้นคำสั่ง download/backtest จะ error)
# Windows:
.\.venv\Scripts\python.exe -m streamlit run app.py
# macOS/Linux (หลัง activate venv):
streamlit run app.py
```
จากนั้นเปิดเบราว์เซอร์ที่ URL ที่แสดง (ปกติ http://localhost:8501)

**เมนูใน Sidebar:**
| เมนู | รายละเอียด |
|---|---|
| 📊 หน้าแรก / สถานะบอท | สถานะ Running/Stopped, ประวัติเทรดจาก SQLite (tradesv3*.sqlite) หรือ Log, คู่เงินที่เฝ้าระวัง, ยอดเงินจำลอง, win rate |
| 🧪 เทรดจำลอง (Dry-run) | **หน้าติดตามการเทรด** อ่านจาก `tradesv3.dryrun.sqlite` (read-only) — ปุ่ม ▶️ เริ่ม / ⏹️ หยุด / 🔄 รีเฟรช, **Auto-refresh (10/15/30/60 วิ)**, การ์ดสรุปยอดเงิน+กำไร/ขาดทุน, **🕯️ กราฟ Candlestick + EMA20/50 + จุดซื้อ/ขาย (เลือกคู่เงินได้)**, ตารางสรุปแยกรายคู่ (ไม้เปิด+ปิด), ตารางไม้เปิด + ประวัติปิดไม้ (log ดิบซ่อนใน expander) |
| 🚨 เทรดจริง (Live) | **ใช้เงินจริง (dry_run=false)** — มีข้อความเตือน + **กล่องยืนยัน (พิมพ์ LIVE)** ก่อนเริ่ม, **ตรวจว่ามี Binance API Key/Secret** ก่อนเปิด (ไม่ผ่าน = ไม่เริ่ม), ปุ่ม 🔎 ทดสอบเชื่อมต่อ Binance, ปุ่ม ▶️ เริ่ม / ⏹️ หยุด + หน้าติดตามเทรดจริง (อ่าน `tradesv3.sqlite`) |
| 🧪 ทดสอบย้อนหลัง | มีปุ่ม **⬇ โหลดข้อมูลราคาย้อนหลัง** (`freqtrade download-data`) + **▶️ เริ่ม / ⏹️ หยุด Backtest** (รัน `freqtrade backtesting` เป็น background — หยุดได้ระหว่างรัน + 🔄 รีเฟรชผล), แจ้งเตือนถ้ายังไม่มีข้อมูลก่อนรัน, แสดงกำไร/ขาดทุน + win rate |
| 📲 ทดสอบแจ้งเตือน | พิมพ์ข้อความไทย แล้วกดส่งทดสอบเข้า Telegram (ใช้ `scripts/telegram_notify.py`) |
| ⚙️ ตั้งค่า | ดู/แก้ `config.json` (dry_run, stake_amount ฯลฯ), กรอก **API Key ของ Binance** (สำหรับเทรดจริง), และ **กรอก/แก้ `.env` (TELEGRAM_BOT_TOKEN / CHAT_ID) ได้จากหน้า UI เลย** (ไม่ต้องเปิด editor) |

> **หมายเหตุ:** 
> - UI ถูกออกแบบให้ **ไม่ crash** แม้ยังไม่มี database / ยังไม่ได้รันบอท / ยังไม่ได้ติดตั้ง freqtrade
>   (ทุกจุดอ่านไฟล์/รัน subprocess มี try/except)
> - หน้า Backtest ต้องติดตั้ง dependencies + ดาวน์โหลดข้อมูลก่อน (ดูข้อ 3)
> - หน้า Telegram ต้องตั้งค่า `.env` ให้เรียบร้อยก่อน (ดูข้อ 2.2)

---

## 6. ⚠️ ข้อควรระวังด้านความเสี่ยงและ API Key

> **อ่านให้ครบก่อนไป Live (ใช้เงินจริง)**

- **ห้ามเปิดสิทธิ์ Withdraw บน API Key เด็ดขาด** — เปิดเฉพาะ Spot Trading (และอ่านข้อมูล) เท่านั้น
  freqtrade ไม่จำเป็นต้องใช้สิทธิ์ถอนเงิน
- **จำกัด IP (IP Whitelist)** ของ API Key ให้เป็น IP เครื่องที่รันบอท (ถ้าทำได้)
- **ทดสอบ Dry-run ก่อนใช้เงินจริงเสมอ** — อย่างน้อย 2–4 สัปดาห์ ให้เห็นผลลัพธ์ที่น่าพอใจ
  ก่อนเปลี่ยน `"dry_run": false`
- **เข้าใจความเสี่ยงกลยุทธ์นี้:** EMA Cross + RSI เป็นกลยุทธ์ trend-following เบื้องต้น
  อาจขาดทุนช่วงตลาด sideway — backtest หลายช่วงตลาดก่อน
- **ตั้ง `stake_amount` ให้เหมาะสม** — config ใช้ 100 USDT/ไม้, max 3 ไม้ = ใช้สูงสุด ~300 USDT
  อย่าใช้เงินที่ยอมเสียไม่ได้
- **ตรวจสอบ Stop-Loss / Trailing ให้ทำงานจริง** — บน Binance บางกรณี stoploss_on_exchange
  ต้องตั้งค่าเพิ่ม
- **สำรองข้อมูล** — ไฟล์ `.sqlite` (ประวัติไม้) และ `.env` ควร backup
- **ระวัง token รั่ว** — อย่า commit `.env` ขึ้น git (gitignore กันไว้แล้ว)

### เปลี่ยนจาก Dry-run → Live (เมื่อพร้อมจริง ๆ)
1. ใส่ `exchange.key` / `exchange.secret` ใน config (หรือใช้ไฟล์ config แยกสำหรับ live)
2. เปลี่ยน `"dry_run": false`
3. **ระวัง:** จะใช้เงินจริงทันที — เริ่มด้วย `stake_amount` น้อย ๆ ก่อน

---

## 7. คำสั่งที่มีประโยชน์อื่น ๆ

```bash
# ดูรายชื่อกลยุทธ์ที่โหลดได้
freqtrade list-strategies --config user_data/configs/config.json

# ตรวจสอบ config ว่าถูกต้อง
freqtrade show-config --config user_data/configs/config.json

# Plot ผล backtest
freqtrade plot-dataframe --config user_data/configs/config.json --strategy MyBaseStrategy -p BTC/USDT

# ดาวน์โหลดข้อมูล + backtest แบบเร็ว
freqtrade download-data --config user_data/configs/config.json -t 5m --days 90
freqtrade backtesting --config user_data/configs/config.json -s MyBaseStrategy
```

---

## 8. หมายเหตุทางเทคนิค (สำหรับผู้พัฒนา)

- **ระบบแจ้งเตือน** ใช้ hook `order_filled()` ในกลยุทธ์ (เรียกหลัง order fill จริง)
  → โหลด `telegram_helper` ผ่าน path ของไฟล์โดยตรง (ไม่พึ่ง `sys.path` เพราะ freqtrade
  จะลบ strategies dir ออกจาก sys.path หลังโหลด strategy เสร็จ)
- **ไม่ throw exception** ในเส้นทางแจ้งเตือน → ถ้า Telegram ล่ม/ไม่มี token จะไม่กระทบการเทรด
- **Lookahead-safe:** Indicator คำนวณจากข้อมูลย้อนหลังแท่งต่อแท่ง, การจับ cross ใช้
  `qtpylib.crossed_above/below` (เทียบแท่งปัจจุบันกับแท่งก่อนหน้า), มี `startup_candle_count=50`
- **Telegram แยกจาก RPC ของ freqtrade:** ระบบนี้ยิง Bot API ตรงด้วย `requests`
  จึงไม่ต้องเปิด `telegram.enabled` ใน config (แต่จะใช้ร่วมกันก็ได้)

---

## 9. การแก้ปัญหาเบื้องต้น (Troubleshooting)

| อาการ | สาเหตุ/วิธีแก้ |
|---|---|
| `ModuleNotFoundError: No module named 'talib'` | ยังไม่ลง TA-Lib native lib (ดูข้อ 2.1) |
| `No module named 'technical'` / `'rapidjson'` | ยังไม่ `pip install -r requirements.txt` (freqtrade ยังไม่ติดตั้ง) |
| แจ้งเตือน Telegram ไม่มา | ตรวจ `.env` ว่าใส่ token/chat_id ถูก, ลองรัน `scripts/telegram_notify.py` |
| Telegram error `chat not found` (HTTP 400) | **chat_id ผิด/ขาดตัวเลข** หรือยังไม่ได้ `/start` บอท — copy จาก `getUpdates` มาตรง ๆ |
| Telegram error `Unauthorized` (HTTP 401) | **BOT_TOKEN ผิด/ถูกเพิกถอน** — ตรวจด้วย `getMe` / ขอใหม่จาก @BotFather |
| `Could not import ... telegram_helper` | ต้องมี `telegram_helper.py` อยู่โฟลเดอร์เดียวกับ strategy |
| `freqtrade: command not found` | activate venv ก่อน หรือใช้ `python -m freqtrade` |
| ข้อมูลไม่พอ backtest | รัน `download-data` ให้ครอบช่วง `--timerange` |
| `streamlit: command not found` | `pip install -r requirements.txt` (หรือ `python -m streamlit run app.py`) |
| Dashboard ไม่แสดงประวัติเทรด | ยังไม่มี `tradesv3*.sqlite` — เริ่มรันบอทก่อน, หรือดู Log แทน |
| หน้า Backtest ขึ้น "ไม่พบคำสั่ง freqtrade" | `pip install -r requirements.txt` และ activate venv ให้ตรงกับที่รัน streamlit |



