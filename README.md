# VektorTrade Dashboard

A **Streamlit** dashboard (Thai UI) to control and monitor a **Freqtrade** bot on **Binance Spot**,
with an EMA-cross + RSI strategy and Thai **Telegram** trade notifications.

> 📖 **คู่มือภาษาไทยฉบับเต็ม → [README_TH.md](README_TH.md)** (installation, `.env`, config, usage)

## Features
- 📊 Dashboard / bot status (running / stopped, trade history, PnL & win rate)
- 🧪 **Dry-run** monitor — start/stop, candlestick chart (EMA20/50 + buy/sell markers), realtime pulse, auto-refresh
- 🚨 **Live trading** (`dry_run: false`) — safety banner, type-`LIVE` confirmation, Binance API-key check
- 🧪 Backtest runner (download-data + backtesting, start/stop)
- 📲 Telegram test (Thai messages)
- ⚙️ Settings — edit `config.json`, API key, and `.env`

## Quick start
```bash
# 1) ติดตั้ง (แนะนำ Python 3.10–3.13; TA-Lib native lib ต้องมีก่อน)
python -m venv .venv
# Windows:  .\.venv\Scripts\Activate.ps1   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2) ตั้งค่า .env (Telegram)
cp .env.example .env          # Windows: copy .env.example .env
#   ใส่ TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID

# 3) รัน Dashboard
streamlit run app.py
```

## Project layout
```
app.py                     # Streamlit dashboard
requirements.txt
user_data/configs/config.json
user_data/strategies/      # MyBaseStrategy.py + telegram_helper.py
scripts/telegram_notify.py # Telegram sender (standalone)
.env.example
```

All paths are **relative** to the project (`Path(__file__)`), so the repo runs after cloning on any machine.

## Requirements
- Python 3.10–3.13 (3.12 recommended)
- TA-Lib native library (Windows: wheel from https://github.com/cgohlke/talib-build/releases)
- Internet access for live prices / Telegram / downloads

> ⚠️ **Risk:** Live mode uses real money. Test with Dry-run + Backtest first.
> Never enable **Withdraw** on your Binance API key — only **Read + Spot Trading**.

## License
Built on top of open-source [Freqtrade](https://github.com/freqtrade/freqtrade).
