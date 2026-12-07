#!/usr/bin/env python3
"""
app.py - VektorTrade Dashboard (Streamlit) สำหรับควบคุม/ติดตาม Freqtrade บอท

รันด้วยคำสั่ง:
    streamlit run app.py

หน้าเมนู (Sidebar):
    📊 หน้าแรก / สถานะบอท   - สถานะ, ประวัติเทรดจาก SQLite/log, คู่เงิน, ยอดเงิน
    🧪 เทรดจำลอง (Dry-run)  - เริ่ม/หยุดบอทจำลอง + กราฟ Candlestick + EMA20/50 + PnL
    🚨 เทรดจริง (Live)      - เทรดจริง (dry_run=false) มี warning/ยืนยัน/เช็ค API key
    🧪 ทดสอบย้อนหลัง        - download-data + backtesting (เริ่ม/หยุดได้)
    📲 ทดสอบแจ้งเตือน        - ยิงข้อความทดสอบเข้า Telegram
    ⚙️ ตั้งค่า              - ดู/แก้ config.json, API key และไฟล์ .env

หมายเหตุความปลอดภัย:
    - ทุกจุดที่อ่านไฟล์/เปิด DB/รัน subprocess ถูกครอบด้วย try/except
      เพื่อไม่ให้ UI crash เมื่อยังไม่มี database หรือยังไม่ได้ติดตั้ง freqtrade
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    import plotly.graph_objects as go

    _PLOTLY_OK = True
except Exception:  # noqa: BLE001 - plotly เป็น optional (สำหรับกราฟเท่านั้น)
    go = None  # type: ignore
    _PLOTLY_OK = False

# ---------------------------------------------------------------------------
# Path / ค่าคงที่ของโปรเจกต์
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_ROOT / "user_data" / "configs" / "config.json"
ENV_PATH = PROJECT_ROOT / ".env"
LOG_DIR = PROJECT_ROOT / "user_data" / "logs"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"

# ตำแหน่งไฟล์ database ที่เป็นไปได้ (dry-run / live)
DB_CANDIDATES = [
    PROJECT_ROOT / "user_data" / "tradesv3.dryrun.sqlite",
    PROJECT_ROOT / "user_data" / "tradesv3.sqlite",
    PROJECT_ROOT / "tradesv3.dryrun.sqlite",
    PROJECT_ROOT / "tradesv3.sqlite",
]

# DB แยกตามโหมด (live = tradesv3.sqlite ไม่ใช่ dryrun)
DRYRUN_DB_CANDIDATES = [
    PROJECT_ROOT / "user_data" / "tradesv3.dryrun.sqlite",
    PROJECT_ROOT / "tradesv3.dryrun.sqlite",
]
LIVE_DB_CANDIDATES = [
    PROJECT_ROOT / "user_data" / "tradesv3.sqlite",
    PROJECT_ROOT / "tradesv3.sqlite",
]

DEFAULT_PAIRS = ["BTC/USDT", "ETH/USDT"]

# โฟลเดอร์เก็บข้อมูล OHLCV ย้อนหลัง (freqtrade จะเก็บที่ user_data/data/<exchange>)
DATA_ROOT = PROJECT_ROOT / "user_data" / "data"



# ---------------------------------------------------------------------------
# Helper functions (ทุกตัวปลอดภัย ไม่ throw)
# ---------------------------------------------------------------------------
def load_config() -> dict:
    """อ่าน config.json แบบปลอดภัย คืน dict (ว่างถ้าอ่านไม่ได้)"""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        st.warning(f"ไม่พบไฟล์ config: {CONFIG_PATH}")
    except json.JSONDecodeError as err:
        st.error(f"config.json ผิดรูปแบบ JSON: {err}")
    except OSError as err:
        st.error(f"อ่าน config ไม่ได้: {err}")
    return {}


def find_db_file() -> Path | None:
    """หาไฟล์ SQLite ของ freqtrade ที่มีอยู่จริง (คืน None ถ้าไม่มี)"""
    for db in DB_CANDIDATES:
        try:
            if db.is_file() and db.stat().st_size > 0:
                return db
        except OSError:
            continue
    return None


def read_trades(db_path: Path, limit: int = 50) -> pd.DataFrame:
    """
    อ่านประวัติการเทรดจากตาราง `trades` ใน SQLite
    ครอบ try/except เพื่อรองรับกรณี DB ยังไม่ถูกสร้าง/ตารางยังไม่มี
    """
    query = f"""
        SELECT
            id, pair,
            CASE WHEN is_open = 1 THEN 'เปิดอยู่' ELSE 'ปิดแล้ว' END AS status,
            open_date, close_date, open_rate, close_rate,
            stake_amount, amount, close_profit, close_profit_abs, exit_reason
        FROM trades
        ORDER BY id DESC
        LIMIT {int(limit)}
    """
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            df = pd.read_sql_query(query, conn)
        return df
    except sqlite3.OperationalError as err:
        st.info(f"ยังอ่านตาราง trades ไม่ได้ (อาจยังไม่มีข้อมูล): {err}")
    except Exception as err:  # noqa: BLE001 - กัน UI crash
        st.warning(f"อ่านฐานข้อมูลไม่สำเร็จ: {err}")
    return pd.DataFrame()


def find_dryrun_db() -> Path | None:
    """หาไฟล์ DB (ให้ความสำคัญ dry-run ก่อน = tradesv3.dryrun.sqlite)"""
    for db in DB_CANDIDATES:
        try:
            if db.is_file() and db.stat().st_size > 0:
                return db
        except OSError:
            continue
    return None


def find_live_db() -> Path | None:
    """หาไฟล์ DB ของโหมดเทรดจริง (tradesv3.sqlite — ไม่ใช่ dryrun)"""
    for db in LIVE_DB_CANDIDATES:
        try:
            if db.is_file() and db.stat().st_size > 0:
                return db
        except OSError:
            continue
    return None


def get_bot_db_path(mode: str = "dryrun", config: dict | None = None) -> Path:
    """
    คำนวณ path ของ DB ที่ 'บอทจริง' ใช้ โดยอิงวิธีเดียวกับ freqtrade:
      - ถ้า config มี db_url (sqlite:///...) -> ใช้ path นั้น (relative ต่อ cwd = PROJECT_ROOT)
      - ไม่งั้น default: dry-run = tradesv3.dryrun.sqlite, live = tradesv3.sqlite (relative ต่อ cwd)
    """
    cfg = config if config is not None else load_config()
    db_url = str((cfg or {}).get("db_url", "") or "").strip()
    if db_url.startswith("sqlite:///"):
        p = db_url[len("sqlite:///"):]
        # sqlite:////abs/path (4 slashes) = absolute; sqlite:///rel = relative
        pp = Path(p)
        return pp if pp.is_absolute() else (PROJECT_ROOT / pp)
    fname = "tradesv3.dryrun.sqlite" if mode == "dryrun" else "tradesv3.sqlite"
    return PROJECT_ROOT / fname


def get_db_diagnostic(mode: str = "dryrun", config: dict | None = None, app_db: Path | None = None) -> dict:
    """
    ตรวจสอบว่า DB ที่แอปอ่าน ตรงกับ DB ที่บอทใช้จริงหรือไม่
    คืน dict: {bot_path, app_reads, exists, match, warn}
    """
    cfg = config if config is not None else load_config()
    bot_path = get_bot_db_path(mode, cfg)
    app_reads = app_db
    warn = ""
    exists = bool(bot_path and Path(bot_path).is_file())
    match = (
        app_reads is not None
        and Path(app_reads).resolve() == Path(bot_path).resolve()
    )
    if app_reads is None:
        warn = f"ไม่พบไฟล์ DB ที่บอทควรใช้: {bot_path} (จะสร้างเมื่อเริ่มเทรด)"
    elif not match:
        warn = (
            f"⚠️ แอปอ่าน DB: {app_reads} แต่บอทใช้: {bot_path} "
            "→ path ไม่ตรงกัน (อาจอ่านไฟล์เก่า/ผิดไฟล์)"
        )
    return {
        "bot_path": str(bot_path),
        "app_reads": str(app_reads) if app_reads else None,
        "exists": exists,
        "match": match,
        "warn": warn,
    }


def check_api_keys(config: dict | None = None, verify: bool = False) -> dict:
    """
    ตรวจสอบว่ามี Binance API Key/Secret ใน config หรือไม่
    (ถ้า verify=True จะลองเชื่อมต่อ Binance แบบอ่านอย่างเดียวเพื่อยืนยันคีย์จริง)

    คืน dict: {ok, has_key, has_secret, key_hint, verified, message}
    """
    cfg = config if config is not None else load_config()
    ex = (cfg or {}).get("exchange", {}) or {}
    key = str(ex.get("key", "") or "").strip()
    secret = str(ex.get("secret", "") or "").strip()
    has_key = bool(key)
    has_secret = bool(secret)
    key_hint = (f"{key[:4]}…{key[-4:]}" if len(key) > 8 else ("(ตั้งค่าแล้ว)" if key else ""))

    result = {
        "ok": has_key and has_secret,
        "has_key": has_key,
        "has_secret": has_secret,
        "key_hint": key_hint,
        "verified": None,
        "message": "",
    }
    if not has_key or not has_secret:
        result["message"] = (
            "ยังไม่พบ Binance API Key/Secret — ไปกรอกที่หน้า ⚙️ ตั้งค่า "
            "(หัวข้อ 🔑 Exchange API Key)"
        )
        return result

    if verify:
        # ตรวจกับ Binance แบบ read-only (fetch_balance) เพื่อยืนยันว่าคีย์ใช้ได้
        try:
            import ccxt  # type: ignore

            ex_name = str(ex.get("name", "binance"))
            ex_class = getattr(ccxt, ex_name, None) or getattr(ccxt, "binance")
            client = ex_class({"apiKey": key, "secret": secret, "enableRateLimit": True})
            client.load_markets()
            client.fetch_balance()
            result["verified"] = True
            result["message"] = "ยืนยัน API Key กับ Binance สำเร็จ ✅"
        except Exception as err:  # noqa: BLE001
            result["verified"] = False
            result["message"] = f"ตรวจสอบคีย์กับ Binance ไม่สำเร็จ: {err}"
    else:
        result["message"] = "พบ API Key/Secret ใน config แล้ว"
    return result


def read_dryrun_data(
    db_path: Path,
    whitelist: list[str],
    initial_wallet: float = 1000.0,
    closed_limit: int = 20,
) -> dict:
    """
    อ่านข้อมูลเทรดจาก SQLite แบบ read-only สำหรับหน้าติดตาม dry-run
    คืน dict: {ok, error, open_trades, closed_trades, per_pair, totals}
    ปลอดภัยกรณีไฟล์ DB ยังไม่ถูกสร้าง/ตารางยังไม่มี
    """
    result = {
        "ok": False, "error": "",
        "open_trades": pd.DataFrame(),
        "closed_trades": pd.DataFrame(),
        "per_pair": pd.DataFrame(),
        "totals": {},
    }
    if db_path is None or not Path(db_path).is_file():
        result["error"] = "ยังไม่พบไฟล์ฐานข้อมูล (tradesv3.dryrun.sqlite)"
        return result

    open_query = """
        SELECT id, pair, is_short, open_date, open_rate, amount, stake_amount,
               COALESCE(close_profit, 0) AS close_profit,
               COALESCE(close_profit_abs, 0) AS close_profit_abs,
               exit_reason
        FROM trades
        WHERE is_open = 1
        ORDER BY open_date DESC
    """
    closed_query = f"""
        SELECT id, pair, is_short, open_date, close_date, open_rate, close_rate,
               amount, stake_amount, close_profit, close_profit_abs, exit_reason
        FROM trades
        WHERE is_open = 0
        ORDER BY close_date DESC
        LIMIT {int(closed_limit)}
    """
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            open_df = pd.read_sql_query(open_query, conn)
            closed_df = pd.read_sql_query(closed_query, conn)
        finally:
            conn.close()
    except sqlite3.OperationalError as err:
        result["error"] = f"อ่านตาราง trades ไม่ได้ (อาจยังไม่มีข้อมูล): {err}"
        return result
    except Exception as err:  # noqa: BLE001
        result["error"] = f"อ่านฐานข้อมูลไม่สำเร็จ: {err}"
        return result

    closed_abs = pd.to_numeric(closed_df.get("close_profit_abs", pd.Series(dtype=float)),
                               errors="coerce").fillna(0.0)
    closed_ratio = pd.to_numeric(closed_df.get("close_profit", pd.Series(dtype=float)),
                                 errors="coerce").fillna(0.0)
    total_profit_abs = float(closed_abs.sum()) if len(closed_df) else 0.0
    unrealized = 0.0
    if len(open_df):
        unrealized = float(pd.to_numeric(open_df["close_profit_abs"], errors="coerce")
                            .fillna(0.0).sum())
    current_balance = float(initial_wallet) + total_profit_abs + unrealized

    n_closed = len(closed_df)
    n_win = int((closed_ratio > 0).sum()) if n_closed else 0
    win_rate = (n_win / n_closed * 100.0) if n_closed else 0.0
    total_profit_pct = (total_profit_abs / initial_wallet * 100.0) if initial_wallet else 0.0

    result["totals"] = {
        "initial_wallet": float(initial_wallet),
        "current_balance": current_balance,
        "total_profit_abs": total_profit_abs,
        "total_profit_pct": total_profit_pct,
        "unrealized_abs": unrealized,
        "n_open": len(open_df),
        "n_closed": n_closed,
        "n_win": n_win,
        "win_rate": win_rate,
    }
    result["open_trades"] = open_df
    result["closed_trades"] = closed_df

    # ---- สรุปแยกตามรายคู่ (ตาม whitelist + คู่ที่เทรดจริงถ้ามี) ----
    def _pair_row(pair, pf_open, pf_closed):
        c_abs = pd.to_numeric(pf_closed.get("close_profit_abs", pd.Series(dtype=float)),
                              errors="coerce").fillna(0.0)
        c_ratio = pd.to_numeric(pf_closed.get("close_profit", pd.Series(dtype=float)),
                                errors="coerce").fillna(0.0)
        o_abs = pd.to_numeric(pf_open.get("close_profit_abs", pd.Series(dtype=float)),
                              errors="coerce").fillna(0.0)
        n_total = len(pf_closed)
        n_win_p = int((c_ratio > 0).sum()) if n_total else 0
        pnl_closed = round(float(c_abs.sum()), 4)
        pnl_open = round(float(o_abs.sum()), 4)
        return {
            "คู่เงิน": pair,
            "ไม้เปิด": int(len(pf_open)),
            "ไม้ปิด": n_total,
            "ชนะ": n_win_p,
            "แพ้": n_total - n_win_p,
            "Win rate (%)": round((n_win_p / n_total * 100.0) if n_total else 0.0, 1),
            "กำไรไม้ปิด": pnl_closed,
            "กำไรไม้เปิด": pnl_open,
            "กำไร/ขาดทุนรวม": round(pnl_closed + pnl_open, 4),
        }

    rows = []
    for pair in whitelist:
        pf_closed = closed_df[closed_df["pair"] == pair] if len(closed_df) else closed_df
        pf_open = open_df[open_df["pair"] == pair] if len(open_df) else open_df
        rows.append(_pair_row(pair, pf_open, pf_closed))
    extra = sorted(set(closed_df["pair"].tolist() if len(closed_df) else [])
                   | set(open_df["pair"].tolist() if len(open_df) else []))
    for pair in extra:
        if pair not in whitelist:
            rows.append(_pair_row(pair,
                                  open_df[open_df["pair"] == pair],
                                  closed_df[closed_df["pair"] == pair]))

    result["per_pair"] = pd.DataFrame(rows)
    result["ok"] = True
    return result


def read_latest_log(lines: int = 40, newest_first: bool = True) -> str:
    """อ่าน log ล่าสุดจาก user_data/logs/*.log (ค่าเริ่มต้น = ใหม่สุดขึ้นก่อน)"""
    try:
        if not LOG_DIR.is_dir():
            return ""
        log_files = sorted(LOG_DIR.glob("*.log"), key=lambda p: p.stat().st_mtime)
        if not log_files:
            return ""
        latest = log_files[-1]
        with open(latest, encoding="utf-8", errors="replace") as f:
            content = f.readlines()
        tail = content[-lines:]
        if newest_first:
            tail = list(reversed(tail))
        return "".join(tail)
    except Exception as err:  # noqa: BLE001
        return f"[อ่าน log ไม่ได้: {err}]"


def read_env_file(path: Path | None = None) -> dict:
    """
    อ่านไฟล์ .env แล้วคืน dict ของ key/value (ไม่แตะ os.environ, ปลอดภัย)
    รองรับรูปแบบ KEY=VALUE, คอมเมนต์ (#), export, และเครื่องหมายคำพูด
    """
    env_path = path or ENV_PATH
    values: dict[str, str] = {}
    try:
        if env_path.is_file():
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                if key.startswith("export "):
                    key = key[len("export "):].strip()
                value = value.strip().strip('"').strip("'")
                if key:
                    values[key] = value
    except Exception:  # noqa: BLE001
        pass
    return values


def write_env_values(updates: dict[str, str], path: Path | None = None) -> None:
    """
    อัปเดตค่าในไฟล์ .env โดยคงคีย์/คอมเมนต์อื่นไว้
    - คีย์ที่มีอยู่แล้ว -> แทนค่า
    - คีย์ใหม่ -> ต่อท้าย
    ค่า '' (สตริงว่าง) จะถูกเขียนเป็นค่าว่าง (ล้างค่า) ไม่ลบคีย์
    """
    env_path = path or ENV_PATH
    try:
        lines = (
            env_path.read_text(encoding="utf-8").splitlines()
            if env_path.is_file() else []
        )
        remaining = dict(updates)
        out_lines: list[str] = []
        for raw in lines:
            stripped = raw.strip()
            # คงคอมเมนต์/บรรทัดว่างไว้
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                out_lines.append(raw)
                continue
            rawkey = stripped.partition("=")[0].strip()
            if rawkey.startswith("export "):
                rawkey = rawkey[len("export "):].strip()
            if rawkey in remaining:
                out_lines.append(f"{rawkey}={remaining.pop(rawkey)}")
            else:
                out_lines.append(raw)
        # คีย์ใหม่ที่ยังไม่มีในไฟล์
        for key, value in remaining.items():
            out_lines.append(f"{key}={value}")
        env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    except Exception as err:  # noqa: BLE001
        raise RuntimeError(f"เขียนไฟล์ .env ไม่สำเร็จ: {err}") from err


def is_bot_running() -> bool:
    """
    ตรวจคร่าว ๆ ว่ามีโปรเซส freqtrade trade รันอยู่หรือไม่
    (ใช้ tasklist บน Windows / ps บน Unix) - ครอบ try/except
    """
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(
                ["tasklist"], capture_output=True, text=True, timeout=5
            ).stdout.lower()
            return "freqtrade" in out
        out = subprocess.run(
            ["ps", "-ef"], capture_output=True, text=True, timeout=5
        ).stdout.lower()
        return ("freqtrade trade" in out) or ("-m freqtrade trade" in out)
    except Exception:  # noqa: BLE001
        return False


def get_trading_status() -> dict:
    """
    สถานะบอทแบบแม่นยำ (ใช้ร่วมกันทั้งหน้า Dashboard และ Dry-run/Live)
    ตรวจจาก PID ของโปรเซสจริง (dry-run และ live) ไม่ใช่ grep tasklist
    คืน dict: {running, mode, pid}
      - mode: 'Live' | 'Dry-run' | None
    """
    dry_pid = get_dryrun_pid()
    live_pid = get_live_pid()
    if live_pid is not None:
        return {"running": True, "mode": "Live", "pid": live_pid}
    if dry_pid is not None:
        return {"running": True, "mode": "Dry-run", "pid": dry_pid}
    return {"running": False, "mode": None, "pid": None}


def build_freqtrade_cmd(args: list[str]) -> list[str]:
    """
    สร้างคำสั่งรัน freqtrade: ใช้ `python -m freqtrade`
    (ทำงานได้ทั้งกรณีติดตั้งแบบ editable และ pip)
    """
    return [sys.executable, "-m", "freqtrade", *args]


# ---------------------------------------------------------------------------
# Dry-run trading process management (เริ่ม/หยุดบอทเทรดจำลองจาก UI)
# ---------------------------------------------------------------------------
DRYRUN_PID_FILE = PROJECT_ROOT / "user_data" / "logs" / "dryrun_trade.pid"
DRYRUN_LOG_FILE = PROJECT_ROOT / "user_data" / "logs" / "dryrun_trade.log"


def _pid_alive(pid: int) -> bool:
    """ตรวจว่า PID ยังรันอยู่จริงหรือไม่ (Windows: tasklist, Unix: os.kill 0)"""
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}"],
                capture_output=True, text=True, timeout=5,
            ).stdout
            return str(pid) in out
        import os

        os.kill(pid, 0)
        return True
    except Exception:  # noqa: BLE001
        return False


def get_dryrun_pid() -> int | None:
    """อ่าน PID ของบอท dry-run ที่บันทึกไว้ (คืน None ถ้าไม่มี/ตายแล้ว)"""
    try:
        if DRYRUN_PID_FILE.is_file():
            pid = int(DRYRUN_PID_FILE.read_text(encoding="utf-8").strip())
            if _pid_alive(pid):
                return pid
            # PID ตายแล้ว -> ล้างไฟล์ทิ้ง
            DRYRUN_PID_FILE.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return None


def start_dryrun(strategy: str, timeframe_detail: str = "") -> dict:
    """
    เริ่มบอทเทรดจำลอง (dry-run) เป็นโปรเซสแยก (detached)
    บังคับ dry_run=true เสมอเพื่อความปลอดภัย (ไม่ใช้เงินจริง)
    คืน dict: {ok, pid, cmd, error}
    """
    existing = get_dryrun_pid()
    if existing is not None:
        return {"ok": False, "pid": existing, "cmd": "",
                "error": f"บอท dry-run รันอยู่แล้ว (PID {existing})"}

    args = [
        "trade",
        "--config", str(CONFIG_PATH),
        "--strategy", strategy,
        "--dry-run",  # บังคับโหมดจำลองเสมอ
    ]
    if timeframe_detail.strip():
        args += ["--timeframe-detail", timeframe_detail.strip()]
    cmd = build_freqtrade_cmd(args)
    cmd_str = " ".join(cmd)

    try:
        DRYRUN_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        logf = open(DRYRUN_LOG_FILE, "w", encoding="utf-8")  # noqa: SIM115
        if sys.platform.startswith("win"):
            creationflags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        else:
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        DRYRUN_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        return {"ok": True, "pid": proc.pid, "cmd": cmd_str, "error": ""}
    except FileNotFoundError:
        return {"ok": False, "pid": None, "cmd": cmd_str,
                "error": "ไม่พบคำสั่ง freqtrade — ตรวจสอบ venv/dependencies"}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "pid": None, "cmd": cmd_str, "error": str(err)}


def stop_dryrun() -> dict:
    """หยุดบอท dry-run ที่บันทึกไว้ (kill process + ลบไฟล์ PID)"""
    pid = get_dryrun_pid()
    if pid is None:
        return {"ok": True, "error": "", "pid": None}
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, text=True, timeout=10)
        else:
            import signal

            import os

            os.kill(pid, signal.SIGTERM)
        DRYRUN_PID_FILE.unlink(missing_ok=True)
        return {"ok": True, "error": "", "pid": pid}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "error": str(err), "pid": pid}


# ---------------------------------------------------------------------------
# LIVE trading process management (เทรดจริง dry_run=false) — ใช้เงินจริง!
# ---------------------------------------------------------------------------
LIVE_PID_FILE = PROJECT_ROOT / "user_data" / "logs" / "live_trade.pid"
LIVE_LOG_FILE = PROJECT_ROOT / "user_data" / "logs" / "live_trade.log"
# config สำหรับเทรดจริง (dry_run=false) แยกจาก config เดิม (คงค่า dry-run ไว้)
LIVE_CONFIG_PATH = PROJECT_ROOT / "user_data" / "configs" / "config_live.json"


def get_live_pid() -> int | None:
    """อ่าน PID ของบอทเทรดจริง (None ถ้าไม่มี/ตายแล้ว)"""
    try:
        if LIVE_PID_FILE.is_file():
            pid = int(LIVE_PID_FILE.read_text(encoding="utf-8").strip())
            if _pid_alive(pid):
                return pid
            LIVE_PID_FILE.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return None


def build_live_config(base_config: dict) -> dict:
    """
    สร้าง config สำหรับเทรดจริงจาก config เดิม: ตั้ง dry_run=false
    (ไม่แก้ไฟล์ config เดิมของผู้ใช้ — เขียนเป็น config_live.json แยก)
    """
    live_cfg = json.loads(json.dumps(base_config))  # deep copy
    live_cfg["dry_run"] = False
    return live_cfg


def start_live(strategy: str, timeframe_detail: str = "") -> dict:
    """
    เริ่มบอทเทรดจริง (dry_run=false) — ใช้เงินจริง!
    - ตรวจว่ามี API Key/Secret ก่อน (ถ้าไม่มี -> ไม่เริ่ม)
    - เขียน config_live.json (dry_run=false) แล้วรัน `freqtrade trade --config config_live.json`
    คืน dict: {ok, pid, cmd, error}
    """
    existing = get_live_pid()
    if existing is not None:
        return {"ok": False, "pid": existing, "cmd": "",
                "error": f"บอทเทรดจริงรันอยู่แล้ว (PID {existing})"}

    base = load_config()
    if not base:
        return {"ok": False, "pid": None, "cmd": "",
                "error": "อ่าน config.json ไม่ได้"}

    # ตรวจ API key ก่อน (ต้องมี)
    keycheck = check_api_keys(base, verify=False)
    if not keycheck["ok"]:
        return {"ok": False, "pid": None, "cmd": "", "error": keycheck["message"]}

    try:
        live_cfg = build_live_config(base)
        LIVE_CONFIG_PATH.write_text(
            json.dumps(live_cfg, indent=4, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "pid": None, "cmd": "",
                "error": f"เขียน config_live.json ไม่สำเร็จ: {err}"}

    args = [
        "trade",
        "--config", str(LIVE_CONFIG_PATH),
        "--strategy", strategy,
    ]
    if timeframe_detail.strip():
        args += ["--timeframe-detail", timeframe_detail.strip()]
    cmd = build_freqtrade_cmd(args)
    cmd_str = " ".join(cmd)

    try:
        LIVE_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        logf = open(LIVE_LOG_FILE, "w", encoding="utf-8")  # noqa: SIM115
        if sys.platform.startswith("win"):
            creationflags = 0x00000008 | 0x00000200
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        else:
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        LIVE_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        return {"ok": True, "pid": proc.pid, "cmd": cmd_str, "error": ""}
    except FileNotFoundError:
        return {"ok": False, "pid": None, "cmd": cmd_str,
                "error": "ไม่พบคำสั่ง freqtrade — ตรวจสอบ venv/dependencies"}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "pid": None, "cmd": cmd_str, "error": str(err)}


def stop_live() -> dict:
    """หยุดบอทเทรดจริงที่บันทึกไว้ (kill process + ลบไฟล์ PID)"""
    pid = get_live_pid()
    if pid is None:
        return {"ok": True, "error": "", "pid": None}
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True, timeout=10)
        else:
            import os
            import signal

            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        LIVE_PID_FILE.unlink(missing_ok=True)
        return {"ok": True, "error": "", "pid": pid}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "error": str(err), "pid": pid}


def read_live_log(max_lines: int = 60, newest_first: bool = True) -> str:
    """อ่าน log ของบอทเทรดจริง (ค่าเริ่มต้น = ใหม่สุดขึ้นก่อน)"""
    try:
        if LIVE_LOG_FILE.is_file():
            with open(LIVE_LOG_FILE, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            tail = lines[-max_lines:]
            if newest_first:
                tail = list(reversed(tail))
            return "".join(tail)
    except Exception as err:  # noqa: BLE001
        return f"[อ่าน log ไม่ได้: {err}]"
    return ""


def read_log_file_newest_first(path: Path, max_lines: int = 60) -> str:
    """
    อ่านไฟล์ log แบบ general — คืน 'ใหม่สุดขึ้นก่อน' (newest first) เสมอ
    บรรทัดที่อ่านจากท้ายไฟล์ล่าสุดจะอยู่บนสุด ปลอดภัยถ้าไฟล์ไม่มี
    """
    try:
        if Path(path).is_file():
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            tail = lines[-max_lines:]
            return "".join(reversed(tail))
    except Exception as err:  # noqa: BLE001
        return f"[อ่าน log ไม่ได้: {err}]"
    return ""


# ---------------------------------------------------------------------------
# Backtest background process management (รัน/หยุด backtest ได้จาก UI)
# ---------------------------------------------------------------------------
BT_PID_FILE = PROJECT_ROOT / "user_data" / "logs" / "backtest.pid"
BT_LOG_FILE = PROJECT_ROOT / "user_data" / "logs" / "backtest.log"


def _parse_pid_file(path: Path) -> int | None:
    """อ่าน PID จากไฟล์ (คืน None ถ้าไม่มี/อ่านไม่ได้/process ตายแล้ว)"""
    try:
        if path.is_file():
            pid = int(path.read_text(encoding="utf-8").strip())
            if _pid_alive(pid):
                return pid
            path.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return None


def get_backtest_pid() -> int | None:
    """คืน PID ของ backtest ที่กำลังรันอยู่ (None ถ้าไม่มี)"""
    return _parse_pid_file(BT_PID_FILE)


def start_backtest(timerange: str, strategy: str, timeframe_detail: str = "") -> dict:
    """
    เริ่มรัน freqtrade backtesting เป็นโปรเซสเบื้องหลัง (background)
    เพื่อให้ UI ไม่ค้างและกดหยุดได้ระหว่างรัน
    คืน dict: {ok, pid, cmd, error}
    """
    existing = get_backtest_pid()
    if existing is not None:
        return {"ok": False, "pid": existing, "cmd": "",
                "error": f"backtest รันอยู่แล้ว (PID {existing})"}

    args = ["backtesting", "--config", str(CONFIG_PATH), "--strategy", strategy]
    if timerange.strip():
        args += ["--timerange", timerange.strip()]
    if timeframe_detail.strip():
        args += ["--timeframe-detail", timeframe_detail.strip()]
    cmd = build_freqtrade_cmd(args)
    cmd_str = " ".join(cmd)

    try:
        BT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        # เขียน marker ว่า "กำลังเริ่ม" (process อาจใช้เวลาโหลด)
        logf = open(BT_LOG_FILE, "w", encoding="utf-8")  # noqa: SIM115
        logf.write(f"$ {cmd_str}\n\n")
        logf.flush()
        if sys.platform.startswith("win"):
            creationflags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
        else:
            proc = subprocess.Popen(
                cmd, cwd=str(PROJECT_ROOT),
                stdout=logf, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        BT_PID_FILE.write_text(str(proc.pid), encoding="utf-8")
        return {"ok": True, "pid": proc.pid, "cmd": cmd_str, "error": ""}
    except FileNotFoundError:
        return {"ok": False, "pid": None, "cmd": cmd_str,
                "error": "ไม่พบคำสั่ง freqtrade — ตรวจสอบ venv/dependencies"}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "pid": None, "cmd": cmd_str, "error": str(err)}


def stop_backtest() -> dict:
    """หยุด backtest ที่กำลังรันอยู่ (kill process + ลบไฟล์ PID)"""
    pid = get_backtest_pid()
    if pid is None:
        return {"ok": True, "error": "", "pid": None}
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, text=True, timeout=10)
        else:
            import os
            import signal

            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        BT_PID_FILE.unlink(missing_ok=True)
        return {"ok": True, "error": "", "pid": pid}
    except Exception as err:  # noqa: BLE001
        return {"ok": False, "error": str(err), "pid": pid}


def read_backtest_log(max_lines: int = 120, newest_first: bool = False) -> str:
    """อ่าน log ของ backtest ที่กำลัง/เพิ่งรัน (ค่าเริ่มต้น = ตามลำดับเวลา เพื่อ parse ผล)"""
    try:
        if BT_LOG_FILE.is_file():
            with open(BT_LOG_FILE, encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            tail = lines[-max_lines:]
            if newest_first:
                tail = list(reversed(tail))
            return "".join(tail)
    except Exception as err:  # noqa: BLE001
        return f"[อ่าน log ไม่ได้: {err}]"
    return ""




def run_backtest(timerange: str, strategy: str, timeframe_detail: str) -> dict:
    """
    รัน freqtrade backtesting ผ่าน subprocess
    คืน dict: {ok, returncode, stdout, stderr, cmd}
    ครอบ try/except ทั้งหมด
    """
    args = ["backtesting", "--config", str(CONFIG_PATH), "--strategy", strategy]
    if timerange.strip():
        args += ["--timerange", timerange.strip()]
    if timeframe_detail.strip():
        args += ["--timeframe-detail", timeframe_detail.strip()]

    cmd = build_freqtrade_cmd(args)
    cmd_str = " ".join(cmd)
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=1800,
            cwd=str(PROJECT_ROOT),
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "cmd": cmd_str,
        }
    except FileNotFoundError:
        return {
            "ok": False, "returncode": -1, "cmd": cmd_str, "stdout": "",
            "stderr": "ไม่พบคำสั่ง freqtrade — ตรวจสอบว่าติดตั้ง dependencies แล้ว "
                      "(pip install -r requirements.txt) และ activate venv",
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False, "returncode": -2, "cmd": cmd_str,
            "stdout": "", "stderr": "backtest ใช้เวลานานเกิน 30 นาที (timeout)",
        }
    except Exception as err:  # noqa: BLE001
        return {
            "ok": False, "returncode": -3, "cmd": cmd_str,
            "stdout": "", "stderr": f"เกิดข้อผิดพลาดขณะรัน: {err}",
        }


def parse_backtest_summary(stdout: str) -> dict:
    """
    ดึงตัวเลขสรุป (กำไร/ขาดทุน, win rate, จำนวนไม้) จากผลลัพธ์ backtesting
    รองรับตารางของ freqtrade ที่ใช้ตัวคั่น `│` (box) หรือ `|` (ascii)
    แบบ best-effort — คืน dict ค่าว่างถ้าหาไม่ได้
    """
    summary: dict[str, str] = {}
    if not stdout:
        return summary

    # จับคู่ metric ที่ต้องการ: (substring ที่ต้องเจอในชื่อ, label ที่แสดง)
    want = [
        ("total profit %", "Total Profit %"),
        ("absolute profit", "Absolute Profit"),
        ("winrate", "Win Rate"),
        ("win rate", "Win Rate"),
        ("total/daily avg trades", "Total Trades"),
        ("total trades", "Total Trades"),
        ("total trade", "Total Trades"),
    ]

    def split_row(line: str) -> list[str]:
        # ตาราง freqtrade ใช้ │ คั่น, บางที่ใช้ | ; ตัดขอบแล้ว split
        for sep in ("\u2502", "|"):  # │ , |
            if sep in line:
                return [c.strip() for c in line.split(sep) if c.strip()]
        return []

    for raw in stdout.splitlines():
        cells = split_row(raw)
        if len(cells) < 2:
            continue
        metric_name = cells[0].lower()
        value = cells[1]
        for match_key, label in want:
            if label in summary:
                continue
            if match_key in metric_name:
                summary[label] = value
    return summary


def _pair_to_filename(pair: str) -> str:
    """แปลงชื่อคู่เงินเป็นรูปแบบไฟล์ของ freqtrade เช่น BTC/USDT -> BTC_USDT"""
    return pair.replace("/", "_").replace(":", "_")


def has_ohlcv_data(pair: str, timeframe: str, config: dict | None = None) -> bool:
    """
    ตรวจว่ามีไฟล์ข้อมูล OHLCV ของคู่เงิน+timeframe นี้อยู่บนดิสก์หรือไม่
    (ค้นหาใน user_data/data/<exchange>/ รองรับ .feather/.json/.json.gz/.parquet)
    """
    try:
        exchange = (config or {}).get("exchange", {}).get("name", "binance")
        search_dirs = [DATA_ROOT / exchange, DATA_ROOT]
        stem = f"{_pair_to_filename(pair)}-{timeframe}"
        exts = (".feather", ".json", ".json.gz", ".parquet", ".h5")
        for d in search_dirs:
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if not f.is_file():
                    continue
                name = f.name
                if name.startswith(stem + ".") or name.startswith(stem + "-"):
                    # ตรวจส่วนขยายให้ตรง (รองรับ .json.gz)
                    if any(name.endswith(ext) for ext in exts):
                        return True
        return False
    except Exception:  # noqa: BLE001
        return False


def get_missing_data(pairs: list[str], timeframe: str, config: dict | None = None) -> list[str]:
    """คืนรายชื่อคู่เงินที่ 'ยังไม่มี' ข้อมูลของ timeframe ที่ระบุ"""
    return [p for p in pairs if not has_ohlcv_data(p, timeframe, config)]


def run_download_data(
    timeframe: str,
    timerange: str,
    pairs: list[str] | None = None,
) -> dict:
    """
    รัน freqtrade download-data ผ่าน subprocess โดยใช้ config.json
    คืน dict: {ok, returncode, stdout, stderr, cmd}
    ครอบ try/except ทั้งหมด
    """
    args = ["download-data", "--config", str(CONFIG_PATH), "--timeframes", timeframe]
    if timerange.strip():
        # download-data รับ --timerange ได้ (รูปแบบ YYYYMMDD-YYYYMMDD)
        args += ["--timerange", timerange.strip()]
    if pairs:
        args += ["--pairs", *pairs]

    cmd = build_freqtrade_cmd(args)
    cmd_str = " ".join(cmd)
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=1800,
            cwd=str(PROJECT_ROOT),
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "cmd": cmd_str,
        }
    except FileNotFoundError:
        return {
            "ok": False, "returncode": -1, "cmd": cmd_str, "stdout": "",
            "stderr": "ไม่พบคำสั่ง freqtrade — ตรวจสอบว่าติดตั้ง dependencies แล้ว "
                      "(pip install -r requirements.txt) และ activate venv",
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False, "returncode": -2, "cmd": cmd_str,
            "stdout": "", "stderr": "ดาวน์โหลดข้อมูลใช้เวลานานเกิน 30 นาที (timeout)",
        }
    except Exception as err:  # noqa: BLE001
        return {
            "ok": False, "returncode": -3, "cmd": cmd_str,
            "stdout": "", "stderr": f"เกิดข้อผิดพลาดขณะรัน: {err}",
        }


# ---------------------------------------------------------------------------
# OHLCV + กราฟแท่งเทียน (Candlestick) พร้อม EMA20/50 และจุดซื้อ/ขาย
# ---------------------------------------------------------------------------
def fetch_live_ohlcv(
    pair: str,
    timeframe: str,
    limit: int = 500,
    exchange_name: str = "binance",
) -> pd.DataFrame | None:
    """
    ดึงแท่งเทียนล่าสุดของตลาดจริงผ่าน ccxt (Binance public klines — ไม่ต้องใช้ API key)
    คืน DataFrame [date,open,high,low,close,volume] หรือ None ถ้าดึงไม่ได้
    """
    try:
        import ccxt  # type: ignore

        ex_class = getattr(ccxt, exchange_name) or ccxt.binance
        client = ex_class({"enableRateLimit": True})
        # binance spot ใช้ symbol แบบ BTC/USDT ปกติ
        raw = client.fetch_ohlcv(pair, timeframe=timeframe, limit=limit)
        if not raw:
            return None
        df = pd.DataFrame(raw, columns=["ts", "open", "high", "low", "close", "volume"])
        df["date"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        df = df.drop(columns=["ts"])
        return df[["date", "open", "high", "low", "close", "volume"]]
    except Exception:  # noqa: BLE001
        return None


def load_ohlcv(
    pair: str,
    timeframe: str,
    config: dict | None = None,
    limit: int = 500,
    prefer_live: bool = True,
) -> pd.DataFrame | None:
    """
    โหลดข้อมูล OHLCV ของคู่เงิน/ไทม์เฟรม — **ให้ความสำคัญกับข้อมูลตลาดจริงล่าสุด**
      1) ถ้า prefer_live=True จะดึงแท่งล่าสุดผ่าน ccxt (Binance public) ก่อน
      2) ถ้าดึงสดไม่ได้ -> fallback ไปอ่านไฟล์ย้อนหลังบนดิสก์ (user_data/data/<exchange>/)
    คืน DataFrame [date,open,high,low,close,volume] + EMA20/EMA50 หรือ None
    """
    exchange = (config or {}).get("exchange", {}).get("name", "binance")

    # 1) ลองดึงข้อมูลตลาดจริงล่าสุดก่อน
    if prefer_live:
        live_df = fetch_live_ohlcv(pair, timeframe, limit=limit, exchange_name=exchange)
        if live_df is not None and not live_df.empty:
            live_df = live_df.copy()
            live_df["date"] = pd.to_datetime(live_df["date"], utc=True, errors="coerce")
            live_df = live_df.dropna(subset=["date"]).sort_values("date")
            live_df["ema20"] = live_df["close"].ewm(span=20, adjust=False).mean()
            live_df["ema50"] = live_df["close"].ewm(span=50, adjust=False).mean()
            if limit and len(live_df) > limit:
                live_df = live_df.tail(limit).reset_index(drop=True)
            live_df.attrs["source"] = "live"
            return live_df

    # 2) fallback: อ่านไฟล์ย้อนหลังบนดิสก์
    try:
        stem = f"{_pair_to_filename(pair)}-{timeframe}"
        search_dirs = [DATA_ROOT / exchange, DATA_ROOT]
        exts = (".feather", ".parquet", ".json", ".json.gz")

        target = None
        for d in search_dirs:
            if not d.is_dir():
                continue
            for f in d.iterdir():
                if not f.is_file():
                    continue
                name = f.name
                if name.startswith(stem + ".") and any(name.endswith(e) for e in exts):
                    target = f
                    break
            if target:
                break
        if target is None:
            return None

        if target.name.endswith(".feather"):
            df = pd.read_feather(target)
        elif target.name.endswith(".parquet"):
            df = pd.read_parquet(target)
        else:  # .json / .json.gz
            df = pd.read_json(target)

        if df is None or df.empty:
            return None
        for col in ("date", "open", "high", "low", "close"):
            if col not in df.columns:
                return None
        df = df.copy()
        df["date"] = pd.to_datetime(df["date"], utc=True, errors="coerce")
        df = df.dropna(subset=["date"]).sort_values("date")
        df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
        df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
        if limit and len(df) > limit:
            df = df.tail(limit).reset_index(drop=True)
        df.attrs["source"] = f"file:{target.name}"
        return df
    except Exception:  # noqa: BLE001
        return None


def build_candlestick_chart(
    df: pd.DataFrame | None,
    pair: str,
    open_trades: pd.DataFrame | None = None,
    closed_trades: pd.DataFrame | None = None,
):
    """
    สร้าง Plotly candlestick + EMA20/EMA50 + จุดซื้อ/ขายจากข้อมูลเทรด
    คืน plotly Figure หรือ None ถ้าไม่มีข้อมูล/ไม่มี plotly
    """
    if not _PLOTLY_OK or df is None or df.empty:
        return None
    try:
        fig = go.Figure()
        fig.add_trace(go.Candlestick(
            x=df["date"], open=df["open"], high=df["high"],
            low=df["low"], close=df["close"], name="ราคา",
            increasing_line_color="#26a69a", decreasing_line_color="#ef5350",
        ))
        if "ema20" in df.columns:
            fig.add_trace(go.Scatter(
                x=df["date"], y=df["ema20"], name="EMA20",
                line=dict(color="#f39c12", width=1.4),
            ))
        if "ema50" in df.columns:
            fig.add_trace(go.Scatter(
                x=df["date"], y=df["ema50"], name="EMA50",
                line=dict(color="#2980b9", width=1.4),
            ))

        t0, t1 = df["date"].min(), df["date"].max()

        def _collect(trades, is_open):
            if trades is None or len(trades) == 0 or "pair" not in trades.columns:
                return [], [], [], []
            sub = trades[trades["pair"] == pair]
            buy_x, buy_y, sell_x, sell_y = [], [], [], []
            for _, row in sub.iterrows():
                od = pd.to_datetime(row.get("open_date"), utc=True, errors="coerce")
                if pd.notna(od) and t0 <= od <= t1:
                    buy_x.append(od)
                    buy_y.append(row.get("open_rate"))
                if not is_open:
                    cd = pd.to_datetime(row.get("close_date"), utc=True, errors="coerce")
                    if pd.notna(cd) and t0 <= cd <= t1:
                        sell_x.append(cd)
                        sell_y.append(row.get("close_rate"))
            return buy_x, buy_y, sell_x, sell_y

        b1, by1, s1, sy1 = _collect(open_trades, is_open=True)
        b2, by2, s2, sy2 = _collect(closed_trades, is_open=False)
        buy_x, buy_y = b1 + b2, by1 + by2
        sell_x, sell_y = s1 + s2, sy1 + sy2

        if buy_x:
            fig.add_trace(go.Scatter(
                x=buy_x, y=buy_y, mode="markers", name="ซื้อ (Buy)",
                marker=dict(symbol="triangle-up", size=13, color="#2ecc71",
                            line=dict(color="white", width=1)),
            ))
        if sell_x:
            fig.add_trace(go.Scatter(
                x=sell_x, y=sell_y, mode="markers", name="ขาย (Sell)",
                marker=dict(symbol="triangle-down", size=13, color="#e74c3c",
                            line=dict(color="white", width=1)),
            ))

        # ---- ข้อมูลแท่งเทียนล่าสุด (ราคา + เวลา) ----
        try:
            last = df.iloc[-1]
            last_close = float(last["close"])
            last_time = pd.to_datetime(last["date"], utc=True)
            last_time_str = last_time.strftime("%Y-%m-%d %H:%M UTC")
            _title_text = (
                f"{pair} — Candlestick + EMA20/50"
                f"<br><span style='font-size:12px;color:#0f766e'>"
                f"ล่าสุด: {last_close:,.4f} | {last_time_str}</span>"
            )
        except Exception:  # noqa: BLE001
            _title_text = f"{pair} — Candlestick + EMA20/50"

        fig.update_layout(
            title=dict(text=_title_text, y=0.98, yanchor="top",
                       x=0, xanchor="left"),
            xaxis_title="เวลา", yaxis_title="ราคา",
            xaxis_rangeslider_visible=False,
            height=560, margin=dict(l=10, r=10, t=70, b=10),
            # legend ไว้ด้านล่าง เพื่อไม่ทับ title ด้านบน
            legend=dict(orientation="h", yanchor="top", y=-0.15, x=0),
            template="plotly_white", hovermode="x unified",
        )
        return fig
    except Exception:  # noqa: BLE001
        return None
def build_realtime_figure(df: pd.DataFrame | None, pair: str):
    """
    กราฟเส้นเรียลไทม์: ราคา close + EMA20 + EMA50 (เบา ๆ สำหรับอัปเดตถี่)
    คืน plotly Figure หรือ None
    """
    if not _PLOTLY_OK or df is None or df.empty:
        return None
    try:
        fig = go.Figure()
        fig.add_trace(go.Scatter(
            x=df["date"], y=df["close"], name="ราคา",
            line=dict(color="#22d3ee", width=1.6),
        ))
        if "ema20" in df.columns:
            fig.add_trace(go.Scatter(
                x=df["date"], y=df["ema20"], name="EMA20",
                line=dict(color="#f39c12", width=1.3),
            ))
        if "ema50" in df.columns:
            fig.add_trace(go.Scatter(
                x=df["date"], y=df["ema50"], name="EMA50",
                line=dict(color="#2980b9", width=1.3),
            ))
        fig.update_layout(
            title=dict(text=f"{pair} — เรียลไทม์ (close + EMA20/50)",
                       y=0.97, yanchor="top", x=0, xanchor="left",
                       font=dict(size=14)),
            xaxis_title=None, yaxis_title="ราคา",
            height=300, margin=dict(l=10, r=10, t=40, b=10),
            legend=dict(orientation="h", yanchor="top", y=-0.2, x=0),
            template="plotly_white", hovermode="x unified",
        )
        return fig
    except Exception:  # noqa: BLE001
        return None


def render_realtime_pulse(
    pair: str, timeframe: str, config: dict | None = None, bars: int = 120
) -> None:
    """
    แสดงความเคลื่อนไหวแบบกราฟิกเรียลไทม์ของคู่เงิน (ไม่ขึ้นกับว่ามีไม้หรือไม่)
    + เวลาอัปเดตล่าสุด + สถานะ heartbeat
    ออกแบบให้เรียกซ้ำได้ผ่าน st.fragment(run_every=...) เพื่ออัปเดตต่อเนื่อง
    """
    import datetime as _dt

    st.subheader("📡 ความเคลื่อนไหวเรียลไทม์")
    ohlcv = load_ohlcv(pair, timeframe, config, limit=bars)
    now_str = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    if ohlcv is None or ohlcv.empty:
        st.error(f"🔴 ไม่ได้รับข้อมูลราคาของ {pair} — heartbeat: {now_str} (ตรวจสอบอินเทอร์เน็ต)")
        return

    src = (ohlcv.attrs or {}).get("source", "")
    is_live = src == "live"
    try:
        last = ohlcv.iloc[-1]
        last_close = float(last["close"])
        last_time = pd.to_datetime(last["date"], utc=True)
        last_time_str = last_time.strftime("%Y-%m-%d %H:%M UTC")
        age_s = (_dt.datetime.now(_dt.UTC) - last_time.to_pydatetime()).total_seconds()
    except Exception:  # noqa: BLE001
        last_close, last_time_str, age_s = 0.0, "-", None

    # heartbeat / สถานะ
    hb1, hb2, hb3 = st.columns(3)
    hb1.metric("ราคาล่าสุด", f"{last_close:,.4f}")
    hb2.metric("แท่งล่าสุด", last_time_str)
    stale = age_s is not None and age_s > 3 * 60
    beat = "🟢 สด" if (is_live and not stale) else ("🟡 ดีเลย์" if is_live else "⚪ ไฟล์เก่า")
    hb3.metric("Heartbeat", beat, delta_color="off")
    st.caption(
        f"⏱️ อัปเดตล่าสุด: {now_str} · แหล่งข้อมูล: "
        f"{'🌐 ตลาดจริง (ccxt/Binance)' if is_live else f'🗄️ ไฟล์ ({src})'}"
        + (f" · อายุแท่ง {age_s:.0f}s" if age_s is not None else "")
    )

    fig = build_realtime_figure(ohlcv, pair)
    if fig is not None:
        st.plotly_chart(fig, use_container_width=True, key="realtime_pulse_chart")
    else:
        st.info("ยังวาดกราฟเรียลไทม์ไม่ได้")





# ---------------------------------------------------------------------------
# Page: 📊 หน้าแรก / สถานะบอท (Dashboard)
# ---------------------------------------------------------------------------
def page_dashboard() -> None:
    st.header("📊 หน้าแรก / สถานะบอท")

    config = load_config()
    status = get_trading_status()
    running = status["running"]

    col1, col2, col3 = st.columns(3)
    with col1:
        if status["mode"] == "Live":
            st.metric("สถานะบอท", "🟢 กำลังทำงาน (Live)")
        elif status["mode"] == "Dry-run":
            st.metric("สถานะบอท", "🟢 กำลังทำงาน (Dry-run)")
        else:
            st.metric("สถานะบอท", "🔴 หยุดอยู่")
    with col2:
        if status["mode"] == "Live":
            mode = "Live (เงินจริง)"
        elif status["mode"] == "Dry-run":
            mode = "Dry-run (จำลอง)"
        else:
            mode = "Dry-run (จำลอง)" if config.get("dry_run") else "Live (เงินจริง)"
        st.metric("โหมดเทรด", mode)
    with col3:
        wallet = config.get("dry_run_wallet", config.get("stake_amount", "-"))
        st.metric("ยอดเงินจำลอง (USDT)", wallet)
    if status["running"] and status.get("pid"):
        st.caption(f"🟢 บอทกำลังรัน (PID {status['pid']}) — สถานะตรงกับหน้า Dry-run/Live")


    # คู่เงินที่เฝ้าระวัง
    st.subheader("คู่เงินที่เฝ้าระวัง")
    pairs = config.get("exchange", {}).get("pair_whitelist") or DEFAULT_PAIRS
    if pairs:
        st.write("\n".join(f" • {p}" for p in pairs))
    else:
        st.write("ยังไม่ได้ตั้งค่า")

    st.caption(
        f"max_open_trades: {config.get('max_open_trades', '-')} | "
        f"stake_amount: {config.get('stake_amount', '-')} "
        f"{config.get('stake_currency', '')} | "
        f"timeframe: {config.get('timeframe', '-')}"
    )

    # ประวัติการเทรดจาก SQLite
    st.subheader("ประวัติการเทรดล่าสุด")
    db_file = find_db_file()
    if db_file is None:
        st.info(
            "ยังไม่พบไฟล์ database (tradesv3*.sqlite) — "
            "ปกติจะถูกสร้างเมื่อเริ่มรันบอท (`freqtrade trade`)"
        )
    else:
        st.caption(f"อ่านจาก: {db_file.name}")
        df = read_trades(db_file, limit=50)
        if df.empty:
            st.info("ยังไม่มีรายการเทรดในฐานข้อมูล")
        else:
            # แสดงสรุปสั้น ๆ
            closed = df[df["status"] == "ปิดแล้ว"]
            total_profit = pd.to_numeric(
                closed["close_profit_abs"], errors="coerce"
            ).sum()
            win = (pd.to_numeric(closed["close_profit"], errors="coerce") > 0).sum()
            win_rate = (win / len(closed) * 100) if len(closed) else 0.0
            c1, c2, c3 = st.columns(3)
            c1.metric("จำนวนไม้ทั้งหมด", len(df))
            c2.metric("กำไรสุทธิรวม (abs)", f"{total_profit:,.4f}")
            c3.metric("Win rate (ไม้ปิด)", f"{win_rate:.1f}%")
            st.dataframe(df, use_container_width=True, hide_index=True)

    # Log ล่าสุด (ทางเลือกสำรอง)
    with st.expander("📄 ดู Log ล่าสุด (สำรอง)"):
        log_text = read_latest_log(lines=40)
        if log_text.strip():
            st.code(log_text, language="text")
        else:
            st.info("ยังไม่พบไฟล์ log ใน user_data/logs/")

    if st.button("🔄 รีเฟรชข้อมูล"):
        st.rerun()

# ---------------------------------------------------------------------------
# Monitor renderer (แยกเป็นฟังก์ชันเพื่อใช้กับ st.fragment + auto-refresh)
# ---------------------------------------------------------------------------
def render_dryrun_monitor(
    pairs: list[str],
    initial_wallet: float,
    config: dict | None = None,
    db_path: Path | None = None,
    mode_label: str = "จำลอง",
) -> None:
    """
    วาดส่วนติดตามการเทรด (อ่าน DB ใหม่ทุกครั้งที่ถูกเรียก)
    - การ์ดสรุปยอดเงิน/กำไร-ขาดทุน
    - กราฟแท่งเทียน (Candlestick) + EMA20/50 + จุดซื้อ/ขาย
    - ตารางสรุปแยกรายคู่
    - ตารางไม้เปิด + ประวัติปิดไม้ล่าสุด
    ออกแบบให้เรียกซ้ำได้ (ใช้กับ st.fragment run_every สำหรับ auto-refresh)
    :param db_path: ระบุ DB ที่จะอ่านเอง (ถ้า None จะใช้ find_dryrun_db())
    :param mode_label: ชื่อโหมดที่แสดง ("จำลอง" / "จริง")
    """
    config = config or {}
    timeframe = str(config.get("timeframe", "5m"))
    if db_path is None:
        db_path = find_dryrun_db()
    data = read_dryrun_data(db_path, pairs, initial_wallet=initial_wallet)
    totals = data.get("totals", {})

    # แหล่งข้อมูล DB + ตรวจสอบว่า path ตรงกับที่บอทใช้จริง
    mode_key = "live" if mode_label == "จริง" else "dryrun"
    diag = get_db_diagnostic(mode_key, config, app_db=db_path)
    if db_path is not None:
        st.caption(f"📂 แหล่งข้อมูล: `{db_path.name}` (โหมด{mode_label})")
    else:
        st.warning(
            f"ยังไม่พบไฟล์ฐานข้อมูลของโหมด{mode_label} — จะถูกสร้างเมื่อเริ่มเทรด "
            "และมีไม้เทรดครั้งแรก"
        )
    # banner ตรวจ path ตรงกันหรือไม่
    if db_path is not None and not diag["match"]:
        st.error(diag["warn"])
    else:
        st.caption(f"✅ DB path ตรงกับบอท (`{diag['bot_path']}`)")
    with st.expander("🔍 ตรวจสอบ path ฐานข้อมูล (บอท vs แอป)"):
        st.write(f"- บอทใช้: `{diag['bot_path']}` (มีไฟล์: {diag['exists']})")
        st.write(f"- แอปอ่าน: `{diag['app_reads']}`")
        st.write(f"- ตรงกัน: {'✅' if diag['match'] else '❌'}")
    if data.get("error"):
        st.caption(f"ℹ️ {data['error']}")

    # 1) การ์ดสรุปภาพรวม (Total Wallet / Realized / Unrealized / Win Rate / Open Trades)
    st.subheader("💰 ภาพรวมพอร์ตและกำไร/ขาดทุน")
    cur_bal = totals.get("current_balance", initial_wallet)
    prof_abs = totals.get("total_profit_abs", 0.0)   # realized (closed)
    prof_pct = totals.get("total_profit_pct", 0.0)
    unreal = totals.get("unrealized_abs", 0.0)        # unrealized (open)
    win_rate = totals.get("win_rate", 0.0)

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Total Wallet (USDT)", f"{cur_bal:,.2f}")
    m2.metric("Realized PnL (USDT)", f"{prof_abs:+,.2f}", delta=f"{prof_pct:+.2f}%")
    m3.metric("Unrealized PnL (USDT)", f"{unreal:+,.2f}",
              delta_color="inverse" if unreal < 0 else "normal")
    m4.metric("Win Rate", f"{win_rate:.1f}%",
              delta=f"{totals.get('n_win', 0)}/{totals.get('n_closed', 0)} ไม้")
    m5.metric("Active Open Trades", f"{totals.get('n_open', 0)} ไม้",
              delta_color="off")

    # 2) สรุปกำไร-ขาดทุน/สถานะ แยกตามรายคู่ (pair_whitelist)
    st.subheader("📊 สรุปตามรายคู่ (pair_whitelist)")
    per_pair = data.get("per_pair", pd.DataFrame())
    if per_pair is not None and not per_pair.empty:
        st.dataframe(
            per_pair, use_container_width=True, hide_index=True,
            column_config={
                "กำไรไม้ปิด": st.column_config.NumberColumn(format="%.4f"),
                "กำไรไม้เปิด": st.column_config.NumberColumn(format="%.4f"),
                "กำไร/ขาดทุนรวม": st.column_config.NumberColumn(format="%.4f"),
                "Win rate (%)": st.column_config.NumberColumn(format="%.1f%%"),
            },
        )
    else:
        st.info("ยังไม่มีข้อมูลสรุปตามรายคู่")

    st.divider()

    # 2.5) กราฟแท่งเทียน (Candlestick) + EMA20/50 + จุดซื้อ/ขาย
    st.subheader("🕯️ กราฟราคา (Candlestick + EMA20/50)")
    if not _PLOTLY_OK:
        st.warning(
            "ยังไม่ได้ติดตั้ง Plotly สำหรับวาดกราฟ Candlestick — "
            "รัน `pip install plotly` ใน venv แล้วรีสตาร์ท"
        )
    elif not pairs:
        st.info("ยังไม่มีคู่เงินใน pair_whitelist")
    else:
        chart_pair = st.selectbox(
            "เลือกคู่เงิน", options=list(pairs), index=0, key="dryrun_chart_pair",
        )
        ohlcv = load_ohlcv(chart_pair, timeframe, config, limit=500)
        if ohlcv is None or ohlcv.empty:
            st.info(
                f"ยังไม่มีข้อมูล OHLCV ของ {chart_pair} ({timeframe}) — "
                "ลองเชื่อมต่ออินเทอร์เน็ตเพื่อดึงราคาล่าสุด หรือไปที่หน้า "
                "🧪 ทดสอบย้อนหลัง กด ⬇ โหลดข้อมูลราคาย้อนหลังก่อน"
            )
        else:
            src = (ohlcv.attrs or {}).get("source", "")
            is_live = src == "live"
            fig = build_candlestick_chart(
                ohlcv, chart_pair,
                open_trades=data.get("open_trades"),
                closed_trades=data.get("closed_trades"),
            )
            if fig is not None:
                st.plotly_chart(fig, use_container_width=True)
                # ---- แหล่งข้อมูล + แท่งล่าสุด (ราคา/เวลา) ----
                try:
                    last = ohlcv.iloc[-1]
                    last_close = float(last["close"])
                    last_time = pd.to_datetime(last["date"], utc=True).strftime("%Y-%m-%d %H:%M UTC")
                    src_txt = "🌐 ตลาดจริง (ccxt/Binance)" if is_live else f"🗄️ ไฟล์ย้อนหลัง ({src})"
                    st.caption(
                        f"แหล่งข้อมูล: {src_txt} · แท่งล่าสุด: **{last_close:,.4f}** เวลา {last_time} · "
                        f"แสดง {len(ohlcv)} แท่ง ({timeframe})"
                    )
                except Exception:  # noqa: BLE001
                    st.caption(f"แหล่งข้อมูล: {src or '-'} · {len(ohlcv)} แท่ง ({timeframe})")
                if not is_live:
                    st.warning(
                        "⚠️ ตอนนี้ใช้ข้อมูลย้อนหลังจากไฟล์ (ดึงตลาดจริงไม่สำเร็จ) — "
                        "ราคาอาจไม่ใช่ราคาปัจจุบัน ตรวจสอบการเชื่อมต่ออินเทอร์เน็ต"
                    )
                n_markers = 0
                for _df, _io in ((data.get("open_trades"), True),
                                 (data.get("closed_trades"), False)):
                    if _df is not None and len(_df) and "pair" in _df.columns:
                        n_markers += int((_df["pair"] == chart_pair).sum())
                st.caption(f"จุดซื้อ/ขายของคู่นี้: {n_markers} รายการ")
            else:
                st.info("วาดกราฟไม่สำเร็จ")

    st.divider()

    # 3) ไม้ที่เปิดอยู่ + ประวัติปิดไม้ล่าสุด
    st.subheader("📈 ไม้ที่เปิดอยู่")
    open_df = data.get("open_trades", pd.DataFrame())
    if open_df is not None and not open_df.empty:
        show_open = open_df.copy()
        show_open["ทิศทาง"] = show_open["is_short"].apply(
            lambda v: "Short" if int(v or 0) == 1 else "Long")
        show_open = show_open.rename(columns={
            "id": "ID", "pair": "คู่เงิน", "open_date": "วันเปิด",
            "open_rate": "ราคาเข้า", "amount": "จำนวน",
            "stake_amount": "เงินที่ใช้", "close_profit_abs": "กำไร/ขาดทุน (abs)",
            "close_profit": "กำไร/ขาดทุน (%)",
        })
        try:
            show_open["กำไร/ขาดทุน (%)"] = (
                pd.to_numeric(show_open["กำไร/ขาดทุน (%)"], errors="coerce")
                .fillna(0.0) * 100).round(2)
        except Exception:  # noqa: BLE001
            pass
        cols_show = [c for c in [
            "ID", "คู่เงิน", "ทิศทาง", "วันเปิด", "ราคาเข้า", "จำนวน",
            "เงินที่ใช้", "กำไร/ขาดทุน (abs)", "กำไร/ขาดทุน (%)",
        ] if c in show_open.columns]
        st.dataframe(show_open[cols_show], use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีไม้ที่เปิดอยู่ (บอทอาจยังไม่เจอสัญญาณ หรือยังไม่ได้เริ่ม)")

    st.subheader("📜 ประวัติปิดไม้ล่าสุด")
    closed_df = data.get("closed_trades", pd.DataFrame())
    if closed_df is not None and not closed_df.empty:
        show_closed = closed_df.copy()
        show_closed["ทิศทาง"] = show_closed["is_short"].apply(
            lambda v: "Short" if int(v or 0) == 1 else "Long")
        show_closed = show_closed.rename(columns={
            "id": "ID", "pair": "คู่เงิน", "open_date": "วันเปิด",
            "close_date": "วันปิด", "open_rate": "ราคาเข้า",
            "close_rate": "ราคาออก", "amount": "จำนวน",
            "stake_amount": "เงินที่ใช้",
            "close_profit_abs": "กำไร/ขาดทุน (abs)",
            "close_profit": "กำไร/ขาดทุน (%)", "exit_reason": "เหตุผลปิด",
        })
        try:
            show_closed["กำไร/ขาดทุน (%)"] = (
                pd.to_numeric(show_closed["กำไร/ขาดทุน (%)"], errors="coerce")
                .fillna(0.0) * 100).round(2)
        except Exception:  # noqa: BLE001
            pass
        cols_c = [c for c in [
            "ID", "คู่เงิน", "ทิศทาง", "วันเปิด", "วันปิด", "ราคาเข้า",
            "ราคาออก", "กำไร/ขาดทุน (abs)", "กำไร/ขาดทุน (%)", "เหตุผลปิด",
        ] if c in show_closed.columns]
        st.dataframe(show_closed[cols_c], use_container_width=True, hide_index=True)
    else:
        st.info("ยังไม่มีประวัติปิดไม้")



# ---------------------------------------------------------------------------
# Page: 🧪 เทรดจำลอง (Dry-run) — เริ่ม/หยุดบอทเทรดแบบไม่ใช้เงินจริง
# ---------------------------------------------------------------------------
def page_dryrun() -> None:
    st.header("🧪 เทรดจำลอง (Dry-run) — ติดตามสถานะ")
    st.caption(
        "ติดตามผลเทรดจำลองจากฐานข้อมูล `tradesv3.dryrun.sqlite` (อ่านแบบ read-only) — "
        "**ไม่ใช้เงินจริง** ไม่ต้องใช้ API key"
    )

    config = load_config()
    default_strategy = config.get("strategy", "MyBaseStrategy")
    pairs = config.get("exchange", {}).get("pair_whitelist") or DEFAULT_PAIRS
    cfg_dry = bool(config.get("dry_run", True))
    initial_wallet = float(config.get("dry_run_wallet", 1000) or 1000)

    pid = get_dryrun_pid()
    running = pid is not None

    # =====================================================================
    # แถบควบคุม (เริ่ม/หยุด + รีเฟรช)
    # =====================================================================
    ctl1, ctl2, ctl3, ctl4 = st.columns([1.1, 1.1, 1.1, 2.2])
    with ctl1:
        start_clicked = st.button(
            "▶️ เริ่มเทรดจำลอง", type="primary", disabled=running,
            use_container_width=True,
        )
    with ctl2:
        stop_clicked = st.button(
            "⏹️ หยุดเทรดจำลอง", disabled=not running, use_container_width=True,
        )
    with ctl3:
        refresh_clicked = st.button("🔄 รีเฟรชข้อมูล", use_container_width=True)
    with ctl4:
        if running:
            st.success(f"🟢 กำลังรัน (PID {pid})")
        else:
            st.info("🔴 บอทหยุดอยู่ (กด ▶️ เพื่อเริ่ม)")

    # ---- Auto-refresh ----
    ar1, ar2, ar3 = st.columns([1.4, 1.6, 3.0])
    with ar1:
        auto_on = st.checkbox(
            "🔄 เปิด Auto-refresh", value=False,
            help="อัปเดตตัวเลข/ตารางอัตโนมัติโดยไม่ต้องกดรีเฟรช",
        )
    with ar2:
        interval = st.selectbox(
            "ทุก (วินาที)", options=[10, 15, 30, 60], index=1,
            disabled=not auto_on,
        )
    with ar3:
        if auto_on:
            st.caption(f"⏱️ กำลังอัปเดตอัตโนมัติทุก {interval} วินาที")
        else:
            st.caption("กด 🔄 รีเฟรชข้อมูล เพื่ออัปเดตด้วยตนเอง")

    if not cfg_dry:
        st.error(
            "⚠️ config ตั้ง `dry_run: false` — ปุ่ม ▶️ จะบังคับ `--dry-run` ให้เสมอ "
            "เพื่อความปลอดภัย (จะไม่ใช้เงินจริง)"
        )

    # ค่า strategy/tfd (ซ่อนใน expander เพื่อไม่เกะกะหน้าติดตาม)
    with st.expander("⚙️ ตัวเลือกก่อนเริ่มบอท"):
        strategy = st.text_input(
            "ชื่อ Strategy", value=default_strategy or "MyBaseStrategy",
            key="dryrun_strategy",
        )
        timeframe_detail = st.text_input(
            "Timeframe detail (ไม่บังคับ)", value="",
            placeholder="เช่น 1m", key="dryrun_tfd",
        )

    if start_clicked:
        if not strategy.strip():
            st.error("กรุณาระบุชื่อ Strategy")
        else:
            with st.spinner("กำลังเริ่มบอทเทรดจำลอง..."):
                res = start_dryrun(strategy.strip(), timeframe_detail)
            if res["ok"]:
                st.success(f"เริ่มบอทเทรดจำลองแล้ว (PID {res['pid']}) ✅")
                st.caption(f"คำสั่ง: `{res.get('cmd', '')}`")
            else:
                st.error(f"เริ่มไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
            st.rerun()

    if stop_clicked:
        with st.spinner("กำลังหยุดบอท..."):
            res = stop_dryrun()
        if res["ok"]:
            st.success("หยุดบอทเทรดจำลองแล้ว ⏹️")
        else:
            st.error(f"หยุดไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
        st.rerun()

    if refresh_clicked:
        st.rerun()

    st.divider()

    # =====================================================================
    # ส่วนติดตามการเทรด (render ผ่าน st.fragment เพื่อรองรับ auto-refresh)
    # =====================================================================
    _run_every = f"{interval}s" if auto_on else None
    _monitor = st.fragment(render_dryrun_monitor, run_every=_run_every)
    _monitor(pairs, initial_wallet, config)

    st.divider()

    # =====================================================================
    # ความเคลื่อนไหวเรียลไทม์ (fragment อัปเดตเองทุก 5 วิ — เห็นแม้ยังไม่มีไม้)
    # =====================================================================
    rt_pair = st.selectbox(
        "คู่เงิน (เรียลไทม์)", options=list(pairs), index=0, key="dryrun_rt_pair",
    )
    _rt = st.fragment(render_realtime_pulse, run_every="5s")
    _rt(rt_pair, str(config.get("timeframe", "5m")), config, bars=120)

    st.divider()

    # ---- Log สำรอง (ซ่อนไว้ด้านล่าง — ไม่รบกวนหน้าหลัก, เรียงล่าสุดขึ้นก่อน) ----
    with st.expander("🗒️ Log สำรอง (ล่าสุดขึ้นก่อน)"):
        log_text = read_log_file_newest_first(DRYRUN_LOG_FILE, max_lines=60)

        if log_text.strip():
            st.code(log_text, language="text")
        else:
            st.info(
                "ยังไม่มี log — กด ▶️ เริ่มเทรดจำลอง แล้วรอสักครู่ "
                "(บอทจะเริ่มสแกนตลาดและบันทึก log ที่นี่)"
            )



# ---------------------------------------------------------------------------
# Page: 🚨 เทรดจริง (Live) — dry_run=false ใช้เงินจริง! (มี warning + ยืนยัน + เช็ค API key)
# ---------------------------------------------------------------------------
def page_live() -> None:
    st.header("🚨 เทรดจริง (Live) — ใช้เงินจริง!")
    st.error(
        "⚠️ **โหมดนี้ใช้เงินจริงจากบัญชี Binance ของคุณ** — คำสั่งซื้อขายจะถูกส่งจริง "
        "และเงินอาจสูญได้ทันที\n\n"
        "- ตรวจสอบให้แน่ใจว่าได้ **ทดสอบ Dry-run + Backtest** จนพอใจแล้ว\n"
        "- API Key ต้องเปิดเฉพาะ **Read + Spot Trading** (ห้ามเปิด Withdraw)\n"
        "- เริ่มด้วย `stake_amount` น้อย ๆ และจำนวนคู่เงินที่ต้องการจริง ๆ"
    )

    config = load_config()
    default_strategy = config.get("strategy", "MyBaseStrategy")
    pairs = config.get("exchange", {}).get("pair_whitelist") or DEFAULT_PAIRS
    # ยอดเงินจริง: ใช้ stake_amount*k หรือค่าเริ่มต้น—ใช้ initial wallet สำหรับคำนวณ % (best-effort)
    initial_wallet = float(config.get("dry_run_wallet", 1000) or 1000)

    live_pid = get_live_pid()
    live_running = live_pid is not None
    # เตือนถ้า dry-run ก็กำลังรันอยู่ (ไม่ควรเปิดพร้อมกัน—ชน DB/ออเดอร์)
    dry_running = get_dryrun_pid() is not None

    # ---- สถานะ + API key ----
    st.subheader("✅ การตรวจสอบก่อนเริ่ม")
    keyinfo = check_api_keys(config, verify=False)
    c1, c2, c3 = st.columns(3)
    c1.metric("สถานะบอทเทรดจริง", "🟢 กำลังรัน" if live_running else "🔴 หยุดอยู่")
    c2.metric("API Key", "✅ พบ" if keyinfo["ok"] else "❌ ไม่พบ")
    c3.metric("คู่เงิน", f"{len(pairs)} คู่")

    if keyinfo["ok"]:
        st.success(
            f"พบ Binance API Key/Secret ใน config แล้ว (key: `{keyinfo['key_hint']}`)"
        )
        if st.button("🔎 ทดสอบเชื่อมต่อ Binance ด้วย API Key นี้"):
            with st.spinner("กำลังตรวจสอบกับ Binance..."):
                v = check_api_keys(config, verify=True)
            if v.get("verified"):
                st.success(v["message"])
            else:
                st.error(v["message"])
    else:
        st.warning(keyinfo["message"])
        st.info("ไปกรอกคีย์ที่เมนู **⚙️ ตั้งค่า → 🔑 Exchange API Key** ก่อน")

    if dry_running:
        st.warning(
            "มีบอท **Dry-run** กำลังรันอยู่ — แนะนำให้หยุด Dry-run ก่อนเปิดเทรดจริง "
            "เพื่อไม่ให้เกิดความสับสน/ชนกัน"
        )

    st.divider()

    # ---- กล่องยืนยันก่อนเริ่มเทรดจริง ----
    st.subheader("🔐 ยืนยันก่อนเริ่มเทรดจริง")
    with st.form("live_confirm_form"):
        st.markdown(
            "พิมพ์คำว่า **LIVE** (ตัวพิมพ์ใหญ่) ในช่องด้านล่างเพื่อยืนยัน "
            "ว่าคุณเข้าใจความเสี่ยงและต้องการใช้เงินจริง"
        )
        confirm_txt = st.text_input("พิมพ์ LIVE เพื่อยืนยัน", value="", key="live_confirm")
        strategy = st.text_input(
            "ชื่อ Strategy", value=default_strategy or "MyBaseStrategy", key="live_strategy",
        )
        timeframe_detail = st.text_input(
            "Timeframe detail (ไม่บังคับ)", value="", key="live_tfd",
            placeholder="เช่น 1m",
        )
        submitted = st.form_submit_button(
            "🚨 เริ่มเทรดจริง (ใช้เงินจริง)", type="primary",
            disabled=live_running or not keyinfo["ok"],
        )

    if submitted:
        if confirm_txt.strip() != "LIVE":
            st.error("ยังไม่ได้ยืนยัน — กรุณาพิมพ์ LIVE ให้ถูกต้อง")
        elif not strategy.strip():
            st.error("กรุณาระบุชื่อ Strategy")
        else:
            with st.spinner("กำลังเริ่มบอทเทรดจริง..."):
                res = start_live(strategy.strip(), timeframe_detail)
            if res["ok"]:
                st.success(f"เริ่มบอทเทรดจริงแล้ว (PID {res['pid']}) — ใช้เงินจริง!")
                st.caption(f"คำสั่ง: `{res.get('cmd', '')}`")
            else:
                st.error(f"เริ่มไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
            st.rerun()

    # ---- ปุ่มหยุด ----
    stop_col1, stop_col2 = st.columns([1.2, 3])
    with stop_col1:
        stop_clicked = st.button(
            "⏹️ หยุดเทรดจริง", disabled=not live_running, use_container_width=True,
        )
    with stop_col2:
        if live_running:
            st.caption(f"🟢 กำลังรันเทรดจริง (PID {live_pid})")
        else:
            st.caption("🔴 บอทเทรดจริงหยุดอยู่")

    if stop_clicked:
        with st.spinner("กำลังหยุดบอทเทรดจริง..."):
            res = stop_live()
        if res["ok"]:
            st.success("หยุดบอทเทรดจริงแล้ว ⏹️")
        else:
            st.error(f"หยุดไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
        st.rerun()

    st.divider()

    # =====================================================================
    # ติดตามการเทรดจริง (อ่าน tradesv3.sqlite — read-only)
    # =====================================================================
    st.subheader("📈 ติดตามการเทรดจริง")
    mon_c1, mon_c2 = st.columns([1, 3])
    with mon_c1:
        refresh_live = st.button("🔄 รีเฟรชข้อมูลจริง", use_container_width=True)
    with mon_c2:
        st.caption("อ่านจาก `tradesv3.sqlite` (read-only) — ไม่กระทบการทำงานของบอท")
    if refresh_live:
        st.rerun()

    live_db = find_live_db()
    render_dryrun_monitor(
        pairs, initial_wallet, config,
        db_path=live_db, mode_label="จริง",
    )

    st.divider()

    # ---- ความเคลื่อนไหวเรียลไทม์ (อัปเดตเองทุก 5 วิ) ----
    rt_pair = st.selectbox(
        "คู่เงิน (เรียลไทม์)", options=list(pairs), index=0, key="live_rt_pair",
    )
    _rt = st.fragment(render_realtime_pulse, run_every="5s")
    _rt(rt_pair, str(config.get("timeframe", "5m")), config, bars=120)

    st.divider()

    with st.expander("🗒️ Log สำรอง (ล่าสุดขึ้นก่อน)"):
        log_text = read_live_log(max_lines=60)
        if log_text.strip():
            st.code(log_text, language="text")
        else:
            st.info(
                "ยังไม่มี log — จะเริ่มมีเมื่อกดเริ่มเทรดจริง "
                "(บันทึกที่ user_data/logs/live_trade.log)"
            )



# ---------------------------------------------------------------------------
# Page: 🧪 ทดสอบย้อนหลัง (Backtest Runner)
# ---------------------------------------------------------------------------
def page_backtest() -> None:
    st.header("🧪 ทดสอบย้อนหลัง (Backtest)")
    st.caption(
        "สั่งรัน `freqtrade download-data` และ `freqtrade backtesting` ผ่าน subprocess — "
        "ต้องติดตั้ง dependencies ก่อน"
    )

    config = load_config()
    default_strategy = config.get("strategy", "MyBaseStrategy")
    pairs = config.get("exchange", {}).get("pair_whitelist") or DEFAULT_PAIRS

    # --- ช่องกรอกข้อมูลที่ใช้ร่วมกันทั้ง download และ backtest ---
    col1, col2 = st.columns(2)
    with col1:
        strategy = st.text_input("ชื่อ Strategy", value=default_strategy or "MyBaseStrategy")
        timerange = st.text_input(
            "Timerange (YYYYMMDD-YYYYMMDD)", value="",
            placeholder="เช่น 20240101-20240301 (เว้นว่าง = ทั้งหมด)",
        )
    with col2:
        timeframe = st.text_input(
            "Timeframe (เช่น 5m, 1h)", value=str(config.get("timeframe", "5m")),
            help="ใช้ทั้งตอนดาวน์โหลดข้อมูลและตรวจสอบความพร้อมของข้อมูล",
        )
        timeframe_detail = st.text_input(
            "Timeframe detail (ไม่บังคับ)", value="",
            placeholder="เช่น 1m",
        )

    st.divider()

    # ------------------------------------------------------------------
    # ส่วนที่ 1: ⬇ โหลดข้อมูลราคาย้อนหลัง (download-data)
    # ------------------------------------------------------------------
    st.subheader("⬇ โหลดข้อมูลราคาย้อนหลัง")

    # แสดงสถานะความพร้อมของข้อมูล
    tf = timeframe.strip() or "5m"
    missing = get_missing_data(pairs, tf, config)
    if not missing:
        st.success(f"✅ มีข้อมูลครบทุกคู่ ({tf}) แล้ว: {', '.join(pairs)}")
    else:
        st.warning(
            f"⚠️ ยังขาดข้อมูล timeframe {tf} สำหรับ: {', '.join(missing)}\n\n"
            "กดปุ่มด้านล่างเพื่อดาวน์โหลดก่อนรัน Backtest"
        )

    dl_col1, dl_col2 = st.columns([1, 2])
    with dl_col1:
        download_clicked = st.button("⬇ โหลดข้อมูลราคาย้อนหลัง", type="secondary")
    with dl_col2:
        st.caption(
            f"คำสั่งที่จะรัน: `download-data --config {CONFIG_PATH.name} "
            f"--timeframes {tf}"
            + (f" --timerange {timerange.strip()}" if timerange.strip() else "")
            + "`"
        )

    if download_clicked:
        if not tf:
            st.error("กรุณาระบุ Timeframe")
        else:
            progress = st.progress(0, text="กำลังเตรียมการ...")
            status = st.empty()
            progress.progress(10, text="กำลังดาวน์โหลดข้อมูลจาก Exchange...")
            with st.spinner(f"กำลังรัน download-data ({tf}) ... อาจใช้เวลาสักครู่"):
                result = run_download_data(tf, timerange, pairs=pairs)
            progress.progress(100, text="เสร็จสิ้น")

            st.caption(f"คำสั่ง: `{result.get('cmd', '')}`")
            if result["ok"]:
                status.success("✅ ดาวน์โหลดข้อมูลสำเร็จ")
            else:
                status.error(f"❌ ดาวน์โหลดไม่สำเร็จ (returncode={result.get('returncode')})")
                if result.get("stderr"):
                    st.code(result["stderr"], language="text")

            with st.expander("📄 Log การดาวน์โหลด", expanded=not result["ok"]):
                st.code(
                    (result.get("stdout", "") + "\n" + result.get("stderr", "")).strip()
                    or "(ไม่มี output)",
                    language="text",
                )

            # ตรวจซ้ำหลังดาวน์โหลด
            if result["ok"]:
                still_missing = get_missing_data(pairs, tf, config)
                if still_missing:
                    st.warning(
                        f"ยังไม่พบไฟล์ข้อมูลของ: {', '.join(still_missing)} "
                        "(อาจได้ข้อมูลมาเพียงบางส่วน/ช่วงเวลาไม่พอ)"
                    )
                else:
                    st.success("ตรวจสอบแล้ว: มีไฟล์ข้อมูลครบทุกคู่ ✅")

    st.divider()

    # ------------------------------------------------------------------
    # สถานะ backtest ปัจจุบัน (จาก PID file)
    bt_pid = get_backtest_pid()
    bt_running = bt_pid is not None

    # แถบปุ่ม: เริ่ม / หยุด / รีเฟรช + สถานะ
    bt_c1, bt_c2, bt_c3, bt_c4 = st.columns([1.1, 1.1, 1.1, 2.2])
    with bt_c1:
        run = st.button(
            "▶️ เริ่มรัน Backtest", type="primary",
            disabled=bt_running, use_container_width=True,
        )
    with bt_c2:
        stop_bt = st.button(
            "⏹️ หยุด Backtest", disabled=not bt_running, use_container_width=True,
        )
    with bt_c3:
        refresh_bt = st.button("🔄 รีเฟรชผล", use_container_width=True)
    with bt_c4:
        if bt_running:
            st.warning(f"⏳ กำลังรัน backtest... (PID {bt_pid})")
        else:
            st.caption("พร้อมรัน (กด ▶️ เพื่อเริ่ม)")

    if run:
        if not strategy.strip():
            st.error("กรุณาระบุชื่อ Strategy")
        else:
            # แจ้งเตือนถ้ายังไม่มีข้อมูลก่อนรัน Backtest
            missing_now = get_missing_data(pairs, tf, config)
            if missing_now:
                st.error(
                    "❌ ยังไม่มีข้อมูลราคาย้อนหลังสำหรับ: "
                    f"{', '.join(missing_now)} (timeframe {tf})\n\n"
                    "กรุณากด **⬇ โหลดข้อมูลราคาย้อนหลัง** ด้านบนก่อนรัน Backtest"
                )
            else:
                with st.spinner("กำลังเริ่ม backtest..."):
                    res = start_backtest(timerange, strategy.strip(), timeframe_detail)
                if res["ok"]:
                    st.success(f"เริ่ม backtest แล้ว (PID {res['pid']}) ✅ — กด 🔄 รีเฟรชผล เพื่อดูความคืบหน้า")
                    st.caption(f"คำสั่ง: `{res.get('cmd', '')}`")
                else:
                    st.error(f"เริ่มไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
                st.rerun()

    if stop_bt:
        with st.spinner("กำลังหยุด backtest..."):
            res = stop_backtest()
        if res["ok"]:
            st.success("หยุด backtest แล้ว ⏹️")
        else:
            st.error(f"หยุดไม่สำเร็จ: {res.get('error', 'ไม่ทราบสาเหตุ')}")
        st.rerun()

    if refresh_bt:
        st.rerun()

    # ---- แสดง log / ผลลัพธ์จาก process ที่รันเบื้องหลัง ----
    bt_log = read_backtest_log(max_lines=200)
    if bt_log.strip() or bt_running:
        st.divider()
        if bt_running:
            st.info("⏳ บอทกำลังประมวลผล — กด 🔄 รีเฟรชผล เป็นระยะเพื่อดูความคืบหน้า")
        else:
            st.success("Backtest สิ้นสุดแล้ว (process หยุดทำงาน)")

        summary = parse_backtest_summary(bt_log)
        if summary:
            st.subheader("สรุปผลลัพธ์")
            cols = st.columns(len(summary))
            for col, (label, line) in zip(cols, summary.items()):
                with col:
                    st.metric(label, line.replace(label, "").strip(" :|"))
        elif not bt_running:
            st.info("ไม่พบตัวเลขสรุปใน log — ดู Output ด้านล่าง (อาจรันไม่สำเร็จ/ข้อมูลไม่พอ)")

        with st.expander("📄 ดู Output/Log ของ Backtest", expanded=not bt_running):
            st.code(bt_log or "(ไม่มี output)", language="text")
    else:
        st.caption("ยังไม่มีผล backtest — กด ▶️ เริ่มรัน Backtest เพื่อเริ่ม")



# ---------------------------------------------------------------------------
# Page: 📲 ทดสอบแจ้งเตือน (Telegram Test)
# ---------------------------------------------------------------------------
def _load_telegram_notifier():
    """
    โหลด send_telegram_message / load_env จาก scripts/telegram_notify.py
    ด้วย path ของไฟล์โดยตรง (คืน None ถ้าโหลดไม่ได้)
    """
    import importlib.util

    candidate = SCRIPTS_DIR / "telegram_notify.py"
    if not candidate.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location("telegram_notify", candidate)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception as err:  # noqa: BLE001
        st.warning(f"โหลด telegram_notify ไม่สำเร็จ: {err}")
        return None


def page_telegram() -> None:
    st.header("📲 ทดสอบแจ้งเตือน Telegram")
    st.caption(
        "ยิงข้อความทดสอบเข้า Telegram โดยใช้ฟังก์ชันจาก `scripts/telegram_notify.py` "
        "(ต้องตั้งค่า TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID ใน .env)"
    )

    notifier = _load_telegram_notifier()
    if notifier is None:
        st.error("ไม่พบ/โหลด scripts/telegram_notify.py ไม่ได้")
        return

    # อ่านค่า .env ตรง ๆ (override=True) เพื่อให้ได้ค่าล่าสุดเสมอ แม้แก้ไฟล์ระหว่างรัน
    import os

    env_vals: dict = {}
    try:
        if not ENV_PATH.is_file():
            st.warning(f"ไม่พบไฟล์ .env ที่ {ENV_PATH} — คัดลอกจาก .env.example ก่อน")
        env_vals = notifier.load_env(str(ENV_PATH), override=True) or {}
    except Exception as err:  # noqa: BLE001
        st.warning(f"โหลด .env ไม่สำเร็จ: {err}")

    token = (os.getenv("TELEGRAM_BOT_TOKEN") or env_vals.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or env_vals.get("TELEGRAM_CHAT_ID") or "").strip()

    # แสดงสถานะการตั้งค่า (ไม่โชว์ token จริง)
    col_a, col_b = st.columns(2)
    with col_a:
        if token:
            st.success(f"✅ BOT_TOKEN: โหลดแล้ว ({token[:8]}…)")
        else:
            st.error("❌ BOT_TOKEN: ไม่พบ")
    with col_b:
        if chat_id:
            st.success(f"✅ CHAT_ID: {chat_id}")
        else:
            st.error("❌ CHAT_ID: ไม่พบ")

    if not token or not chat_id:
        st.info(
            "กรอกค่าในไฟล์ `.env` (ที่ root โปรเจกต์) แล้วกดรีเฟรช:\n"
            "```\nTELEGRAM_BOT_TOKEN=123456:ABC...\nTELEGRAM_CHAT_ID=123456789\n```\n"
            "หาค่า chat_id ได้จาก `https://api.telegram.org/bot<TOKEN>/getUpdates` "
            "หลังทักบอท 1 ครั้ง"
        )
        if st.button("🔄 โหลด .env ใหม่"):
            st.rerun()
        return

    default_msg = "ทดสอบแจ้งเตือนจาก Dashboard ✅ ระบบทำงานปกติ"
    message = st.text_area("ข้อความที่ต้องการส่ง (ภาษาไทย)", value=default_msg, height=120)

    parse_mode = st.selectbox(
        "Parse mode", options=[None, "HTML", "MarkdownV2"], index=0,
        help="เลือก None สำหรับข้อความธรรมดา (ปลอดภัยสุดถ้ามีอักขระพิเศษ)",
    )

    if st.button("📤 ส่งข้อความทดสอบ", type="primary"):
        if not message.strip():
            st.error("กรุณากรอกข้อความ")
            return

        fn_detailed = getattr(notifier, "send_telegram_message_detailed", None)
        with st.spinner("กำลังส่ง..."):
            try:
                if fn_detailed is not None:
                    result = fn_detailed(
                        message, token=token, chat_id=chat_id, parse_mode=parse_mode
                    )
                else:
                    # fallback (เวอร์ชันเก่า): คืน bool
                    ok = notifier.send_telegram_message(
                        message, token=token, chat_id=chat_id, parse_mode=parse_mode
                    )
                    result = {
                        "ok": ok, "status_code": None,
                        "description": "ส่งสำเร็จ" if ok else "ส่งไม่สำเร็จ",
                        "error_type": "none" if ok else "telegram_api",
                    }
            except Exception as err:  # noqa: BLE001
                st.error(f"เกิดข้อผิดพลาดขณะส่ง: {err}")
                return

        if result.get("ok"):
            st.success("✅ ส่งข้อความสำเร็จ! ตรวจสอบในแอป Telegram")
            st.balloons()
        else:
            # แสดง error จาก Telegram ให้ชัดเจน
            err_type = result.get("error_type", "unexpected")
            desc = result.get("description", "ไม่ทราบสาเหตุ")
            status = result.get("status_code")

            st.error(f"❌ ส่งไม่สำเร็จ — {desc}")
            st.markdown(f"**ประเภทข้อผิดพลาด:** `{err_type}`")
            if status is not None:
                st.markdown(f"**HTTP status:** `{status}`")

            # คำแนะนำเฉพาะเจาะจงตามชนิด error
            if "chat not found" in str(desc).lower():
                st.warning(
                    "🔎 **สาเหตุ:** ไม่พบ chat_id ปลายทาง\n\n"
                    "- ต้อง **ทักบอทก่อน** (กด Start) อย่างน้อย 1 ครั้ง\n"
                    "- ค่า `TELEGRAM_CHAT_ID` ต้องเป็น id ของคุณ/กลุ่มนั้น "
                    "(ดูได้จาก `getUpdates`)\n"
                    "- ถ้าเป็นกลุ่ม ต้องเชิญบอทเข้ากลุ่มก่อน และ chat_id "
                    "อาจขึ้นต้นด้วย `-` (เช่น `-100...`)"
                )
            elif err_type == "missing_credentials":
                st.warning("🔎 ตรวจสอบว่าไฟล์ `.env` มี TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID ครบ")
            elif "unauthorized" in str(desc).lower() or status == 401:
                st.warning("🔎 **BOT_TOKEN ไม่ถูกต้อง/ถูกเพิกถอน** — ตรวจ token จาก @BotFather อีกครั้ง")
            elif err_type == "network":
                st.warning("🔎 ตรวจสอบการเชื่อมต่ออินเทอร์เน็ต / proxy / firewall")

            with st.expander("🧾 รายละเอียดผลลัพธ์ (JSON)"):
                st.json(result)

    if st.button("🔄 โหลด .env ใหม่"):
        st.rerun()



# ---------------------------------------------------------------------------
# Page: ⚙️ ตั้งค่า (Settings)
# ---------------------------------------------------------------------------
def page_settings() -> None:
    st.header("⚙️ ตั้งค่า")

    st.subheader("config.json")
    st.caption(f"ไฟล์: {CONFIG_PATH}")
    config = load_config()

    if config:
        # ฟิลด์ที่ปรับบ่อย (แก้ได้จาก UI)
        col1, col2, col3 = st.columns(3)
        with col1:
            dry_run = st.checkbox("dry_run (โหมดจำลอง)", value=bool(config.get("dry_run", True)))
            max_open = st.number_input(
                "max_open_trades", min_value=1, max_value=100,
                value=int(config.get("max_open_trades", 3) or 3),
            )
        with col2:
            stake_amount = st.number_input(
                "stake_amount", min_value=0.0, value=float(config.get("stake_amount", 100) or 100),
                step=10.0,
            )
            wallet_default = float(config.get("dry_run_wallet", 1000) or 1000)
        with col3:
            dry_wallet = st.number_input(
                "dry_run_wallet", min_value=0.0, value=wallet_default, step=100.0,
            )
            timeframe = st.text_input("timeframe", value=str(config.get("timeframe", "5m")))

        st.caption("คู่เงิน (pair_whitelist) — คั่นด้วยจุลภาค")
        pairs_str = st.text_input(
            "pair_whitelist",
            value=", ".join(config.get("exchange", {}).get("pair_whitelist", DEFAULT_PAIRS)),
        )

        if st.button("💾 บันทึกการตั้งค่า (config.json)", type="primary"):
            try:
                pairs = [p.strip() for p in pairs_str.split(",") if p.strip()]
                config["dry_run"] = dry_run
                config["max_open_trades"] = int(max_open)
                config["stake_amount"] = stake_amount
                config["dry_run_wallet"] = dry_wallet
                config["timeframe"] = timeframe
                config.setdefault("exchange", {})["pair_whitelist"] = pairs
                with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                    json.dump(config, f, indent=4, ensure_ascii=False)
                st.success("บันทึก config.json สำเร็จ ✅")
            except Exception as err:  # noqa: BLE001
                st.error(f"บันทึกไม่สำเร็จ: {err}")

        with st.expander("👀 ดู config.json ทั้งไฟล์"):
            st.json(config)
    else:
        st.info("ยังไม่มี/อ่าน config ไม่ได้ — จะสร้างใหม่เมื่อกดบันทึก")

    st.divider()

    # ------------------------------------------------------------------
    # Exchange API Key (Binance) — สำหรับเทรดจริง/ดูยอดเงินจริง
    # ------------------------------------------------------------------
    st.subheader("🔑 Exchange API Key (Binance)")
    st.info(
        "**ต้องใช้เมื่อไหร่?**\n"
        "- 📥 ดาวน์โหลดข้อมูลย้อนหลัง (download-data) / backtest → **ไม่ต้องใช้ API key** "
        "(ใช้ข้อมูล public ของ Binance)\n"
        "- 🧪 Dry-run → **ไม่ต้องใช้** (ใช้เงินจำลอง)\n"
        "- 💰 เทรดจริง (live) / ดูยอดเงินจริง → **ต้องใช้** API key ของ Binance"
    )
    st.warning(
        "⚠️ **ความปลอดภัย:** เปิด API key เฉพาะสิทธิ์ **Read + Spot Trading** เท่านั้น — "
        "**ห้ามเปิดสิทธิ์ Withdraw (ถอนเงิน) เด็ดขาด** และแนะนำจำกัด IP (IP whitelist)"
    )

    ex = (config or {}).get("exchange", {}) if config else {}
    cur_key = ex.get("key", "") or ""
    cur_secret = ex.get("secret", "") or ""
    key_mask = f"{cur_key[:4]}…{cur_key[-2:]}" if len(cur_key) > 6 else ("(ยังไม่ตั้งค่า)" if not cur_key else "****")

    st.caption(
        f"สถานะปัจจุบัน: key = `{key_mask}` | secret = "
        f"`{'ตั้งค่าแล้ว' if cur_secret else '(ยังไม่ตั้งค่า)'}`"
    )

    with st.form("exchange_api_form"):
        st.caption("วาง API Key / Secret ของ Binance (ช่องจะถูกซ่อน)")
        input_key = st.text_input("API Key", value="", type="password",
                                  placeholder="ปล่อยว่าง = ไม่เปลี่ยนค่าเดิม")
        input_secret = st.text_input("API Secret", value="", type="password",
                                     placeholder="ปล่อยว่าง = ไม่เปลี่ยนค่าเดิม")
        col_btn1, col_btn2 = st.columns(2)
        save_api = col_btn1.form_submit_button("💾 บันทึก API Key ลง config.json", type="primary")
        clear_api = col_btn2.form_submit_button("🗑️ ลบ API Key (ตั้งเป็นค่าว่าง)")

    if save_api:
        try:
            cfg2 = load_config()
            cfg2.setdefault("exchange", {})
            if input_key.strip():
                cfg2["exchange"]["key"] = input_key.strip()
            if input_secret.strip():
                cfg2["exchange"]["secret"] = input_secret.strip()
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg2, f, indent=4, ensure_ascii=False)
            st.success("บันทึก API Key ลง config.json สำเร็จ ✅")
            st.caption("หมายเหตุ: ไฟล์ config.json มีความลับ — อย่า commit ขึ้น git (มี .gitignore กันไว้)")
        except Exception as err:  # noqa: BLE001
            st.error(f"บันทึก API Key ไม่สำเร็จ: {err}")

    if clear_api:
        try:
            cfg2 = load_config()
            cfg2.setdefault("exchange", {})
            cfg2["exchange"]["key"] = ""
            cfg2["exchange"]["secret"] = ""
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg2, f, indent=4, ensure_ascii=False)
            st.success("ลบ API Key ออกจาก config.json แล้ว (ตั้งเป็นค่าว่าง) ✅")
        except Exception as err:  # noqa: BLE001
            st.error(f"ลบ API Key ไม่สำเร็จ: {err}")

    st.divider()

    st.subheader("📲 .env (ข้อมูลลับ Telegram)")

    st.caption(f"ไฟล์: {ENV_PATH}")
    st.warning(
        "⚠️ ไฟล์ .env ใช้เก็บ token/ความลับ — ถูก gitignore ไว้แล้ว "
        "ไม่ควร commit หรือแชร์ไฟล์นี้"
    )

    env_vals = read_env_file()
    cur_token = env_vals.get("TELEGRAM_BOT_TOKEN", "")
    cur_chat = env_vals.get("TELEGRAM_CHAT_ID", "")
    token_mask = (
        f"{cur_token[:8]}…{cur_token[-4:]}" if len(cur_token) > 14
        else ("(ตั้งค่าแล้ว)" if cur_token else "(ยังไม่ตั้งค่า)")
    )

    st.caption(
        f"สถานะปัจจุบัน: BOT_TOKEN = `{token_mask}` | "
        f"CHAT_ID = `{cur_chat or '(ยังไม่ตั้งค่า)'}`"
    )
    st.info(
        "วิธีเอา chat_id: ทักบอทแล้วกด Start → เปิด "
        "`https://api.telegram.org/bot<TOKEN>/getUpdates` → ค่า chat.id"
    )

    with st.form("telegram_env_form"):
        st.caption("กรอกค่า Telegram (ช่องจะถูกซ่อน) — ปล่อยว่าง = ไม่เปลี่ยนค่าเดิม")
        in_token = st.text_input(
            "TELEGRAM_BOT_TOKEN", value="", type="password", key="env_token",
            placeholder="ปล่อยว่าง = ไม่เปลี่ยนค่าเดิม",
        )
        in_chat = st.text_input(
            "TELEGRAM_CHAT_ID", value="", key="env_chat",
            placeholder="ปล่อยว่าง = ไม่เปลี่ยนค่าเดิม",
        )
        ef1, ef2 = st.columns(2)
        save_env = ef1.form_submit_button(
            "💾 บันทึก .env", type="primary", use_container_width=True,
        )
        clear_env = ef2.form_submit_button(
            "🗑️ ล้างค่า Telegram (ตั้งเป็นว่าง)", use_container_width=True,
        )

    if save_env:
        updates: dict[str, str] = {}
        if in_token.strip():
            updates["TELEGRAM_BOT_TOKEN"] = in_token.strip()
        if in_chat.strip():
            updates["TELEGRAM_CHAT_ID"] = in_chat.strip()
        if not updates:
            st.info("ไม่ได้แก้ไขค่าใด (ปล่อยว่างทั้งสองช่อง)")
        else:
            try:
                write_env_values(updates)
                # sync เข้า os.environ ทันที เพื่อให้หน้า Telegram ใช้งานได้เลย
                import os as _os
                for _k, _v in updates.items():
                    _os.environ[_k] = _v
                st.success("บันทึก .env สำเร็จ ✅ (มีผลทันทีกับหน้า Telegram)")
            except Exception as err:  # noqa: BLE001
                st.error(f"บันทึก .env ไม่สำเร็จ: {err}")

    if clear_env:
        try:
            write_env_values({"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""})
            import os as _os
            _os.environ.pop("TELEGRAM_BOT_TOKEN", None)
            _os.environ.pop("TELEGRAM_CHAT_ID", None)
            st.success("ล้างค่า Telegram ใน .env แล้ว ✅")
        except Exception as err:  # noqa: BLE001
            st.error(f"ล้างค่าไม่สำเร็จ: {err}")

    with st.expander("👀 ดูเนื้อหา .env ทั้งไฟล์ (raw)"):
        try:
            if ENV_PATH.is_file():
                st.code(ENV_PATH.read_text(encoding="utf-8"), language="text")
            else:
                st.info("ยังไม่มีไฟล์ .env")
        except Exception as err:  # noqa: BLE001
            st.warning(f"อ่าน .env ไม่ได้: {err}")



# ---------------------------------------------------------------------------
# Main: Sidebar menu + dispatch
# ---------------------------------------------------------------------------
def main() -> None:
    st.set_page_config(
        page_title="VektorTrade Dashboard",
        page_icon="📈",
        layout="wide",
    )

    # ---- Modern clean styling (VektorTrade) ----
    st.markdown(
        """
        <style>
        .vt-brand {
            font-size: 1.55rem; font-weight: 800; letter-spacing: .3px;
            background: linear-gradient(90deg,#22d3ee,#6366f1);
            -webkit-background-clip: text; -webkit-text-fill-color: transparent;
            margin-bottom: 0;
        }
        .vt-sub { color:#94a3b8; font-size:.82rem; margin-top:-2px; }
        section[data-testid="stSidebar"] { border-right: 1px solid rgba(120,120,120,.2); }
        div[data-testid="stMetric"] {
            background: rgba(99,102,241,.06);
            border: 1px solid rgba(120,120,120,.18);
            border-radius: 12px; padding: 12px 14px;
        }
        /* ป้องกันตัวเลข metric ถูกตัดเป็น "..." — ลดฟอนต์ value + label เล็กน้อย + อนุญาตตัดบรรทัด */
        div[data-testid="stMetricValue"] {
            font-size: 1.35rem !important;
            white-space: normal !important;
            overflow-wrap: anywhere;
            line-height: 1.15;
        }
        div[data-testid="stMetricLabel"] {
            font-size: 0.78rem !important;
            white-space: normal !important;
            line-height: 1.1;
        }
        div[data-testid="stMetricValue"] > div { overflow: visible !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.markdown('<div class="vt-brand">📈 VektorTrade</div>', unsafe_allow_html=True)
        st.markdown('<div class="vt-sub">Dashboard · ควบคุมและติดตามบอท (ภาษาไทย)</div>',
                    unsafe_allow_html=True)

    menu = st.sidebar.radio(
        "เมนู",
        options=[
            "📊 หน้าแรก / สถานะบอท",
            "🧪 เทรดจำลอง (Dry-run)",
            "🚨 เทรดจริง (Live)",
            "🧪 ทดสอบย้อนหลัง",
            "📲 ทดสอบแจ้งเตือน",
            "⚙️ ตั้งค่า",
        ],
    )

    st.sidebar.divider()
    st.sidebar.caption(
        f"โฟลเดอร์โปรเจกต์:\n`{PROJECT_ROOT}`\n\n"
        "รัน UI: `streamlit run app.py`"
    )

    if menu == "📊 หน้าแรก / สถานะบอท":
        page_dashboard()
    elif menu == "🧪 เทรดจำลอง (Dry-run)":
        page_dryrun()
    elif menu == "🚨 เทรดจริง (Live)":
        page_live()
    elif menu == "🧪 ทดสอบย้อนหลัง":
        page_backtest()
    elif menu == "📲 ทดสอบแจ้งเตือน":
        page_telegram()
    elif menu == "⚙️ ตั้งค่า":
        page_settings()


if __name__ == "__main__":
    main()





