#!/usr/bin/env python3
"""
telegram_notify.py - สคริปต์แจ้งเตือนภาษาไทยผ่าน Telegram Bot API

คุณสมบัติ:
    - รับข้อความ (str) แล้วส่งเข้า Telegram Bot API ด้วยไลบรารี `requests`
    - ดึง TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID จาก environment variable
      (ถ้ามีไฟล์ .env ที่ root โปรเจกต์ จะถูกโหลดให้อัตโนมัติ)
    - ใช้แบบ standalone ได้ (ไม่ import อะไรจาก freqtrade) จึงเรียกใช้จาก
      สคริปต์อื่น/Strategy ได้ง่าย

การใช้งาน (CLI):
    python scripts/telegram_notify.py "ข้อความทดสอบ"
    python scripts/telegram_notify.py --text "Hello"

Environment:
    TELEGRAM_BOT_TOKEN : token ของบอท (จาก @BotFather)
    TELEGRAM_CHAT_ID   : chat id ปลายทาง (ผู้ใช้/กลุ่ม/แชนเนล)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import requests

try:  # pragma: no cover - optional dependency
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


logger = logging.getLogger("telegram_notify")

TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"

# ค่า default timeout (วินาที) สำหรับ HTTP request
DEFAULT_TIMEOUT = 10


def _find_project_root() -> Path:
    """
    หา path ของโฟลเดอร์ root โปรเจกต์ (ที่มีไฟล์ .env อยู่)
    เริ่มจากตำแหน่งไฟล์นี้ แล้วไล่ขึ้นไป
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".env").exists() or (parent / "pyproject.toml").exists():
            return parent
    # fallback: สองระดับขึ้นไปจาก scripts/
    return here.parents[1]


def load_env(
    env_path: str | os.PathLike | None = None,
    *,
    override: bool = False,
) -> dict:
    """
    โหลด environment variable จากไฟล์ .env
    ใช้ python-dotenv ถ้ามีติดตั้งไว้ ไม่งั้นใช้ fallback parser

    :param env_path: path ของไฟล์ .env (ถ้าไม่ระบุจะหาให้อัตโนมัติที่ root โปรเจกต์)
    :param override: True = ทับค่าที่มีอยู่ใน os.environ แล้ว (ใช้เมื่อผู้ใช้แก้ .env)
    :return: dict ของค่าที่อ่านได้จากไฟล์ (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)
    """
    path = Path(env_path) if env_path else _find_project_root() / ".env"

    # อ่านค่าจากไฟล์ตรง ๆ เพื่อให้ได้ค่า "ล่าสุด" กลับไปแสดง/ใช้งานเสมอ
    # (แก้ปัญหา: process ที่รันค้างอยู่อาจมีค่าเก่าค้างใน os.environ)
    file_values = _read_env_file(path)

    if load_dotenv is not None:
        load_dotenv(dotenv_path=path, override=override)
    else:
        _apply_env_values(file_values, override=override)

    # ถ้า override=True ให้บังคับค่าใน os.environ ตรงกับไฟล์ .env ล่าสุด
    if override:
        for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
            if key in file_values:
                os.environ[key] = file_values[key]

    return file_values


def _read_env_file(env_path: Path) -> dict:
    """อ่านไฟล์ .env แล้วคืน dict ของ key/value (ไม่แตะ os.environ)"""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key.startswith("export "):
                key = key[len("export ") :].strip()
            value = value.strip().strip('"').strip("'")
            if key:
                values[key] = value
    except OSError as err:  # pragma: no cover
        logger.warning("อ่านไฟล์ .env ไม่สำเร็จ: %s", err)
    return values


def _apply_env_values(values: dict, *, override: bool = False) -> None:
    """ใส่ค่าลง os.environ (fallback เมื่อไม่มี python-dotenv)"""
    for key, value in values.items():
        if override or key not in os.environ:
            os.environ[key] = value


def _parse_dotenv_fallback(env_path: Path) -> None:
    """(คงไว้เพื่อ backward-compat) อ่าน .env แล้วใส่ลง os.environ แบบไม่ทับ"""
    _apply_env_values(_read_env_file(env_path), override=False)



def send_telegram_message_detailed(
    text: str,
    token: str | None = None,
    chat_id: str | None = None,
    parse_mode: str | None = "HTML",
    timeout: int = DEFAULT_TIMEOUT,
) -> dict:
    """
    ส่งข้อความเข้า Telegram ด้วย Bot API (คืนรายละเอียดผลลัพธ์ครบถ้วน)

    :return: dict ที่มีคีย์:
        ok          (bool)   - True ถ้าส่งสำเร็จ
        status_code (int|None) - HTTP status (None ถ้ามี network error)
        description (str)    - ข้อความอธิบายผล/ error จาก Telegram
        error_type  (str)    - 'none' | 'missing_credentials' | 'empty_text'
                               | 'network' | 'telegram_api' | 'unexpected'
    """
    result = {
        "ok": False,
        "status_code": None,
        "description": "",
        "error_type": "unexpected",
    }

    # ถ้าไม่ได้ส่ง token/chat_id มา ให้อ่านจาก environment/_env โดยตรง
    if not token or not chat_id:
        env_vals = load_env(override=False)
        token = token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or env_vals.get(
            "TELEGRAM_BOT_TOKEN", ""
        )
        chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID", "").strip() or env_vals.get(
            "TELEGRAM_CHAT_ID", ""
        )

    if not token or not chat_id:
        msg = (
            "ไม่พบ TELEGRAM_BOT_TOKEN หรือ TELEGRAM_CHAT_ID — "
            "ตรวจสอบไฟล์ .env (หรือตั้งค่าในหน้า ⚙️ ตั้งค่า)"
        )
        logger.error(msg)
        result.update({"description": msg, "error_type": "missing_credentials"})
        return result

    if not text:
        result.update({"error_type": "empty_text", "description": "ข้อความว่าง"})
        logger.warning("ข้ามการส่ง: ข้อความว่าง")
        return result

    url = TELEGRAM_API_URL.format(token=token)
    payload: dict[str, str] = {"chat_id": str(chat_id), "text": str(text)}
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        response = requests.post(url, data=payload, timeout=timeout)
    except requests.RequestException as err:
        msg = f"เชื่อมต่อ Telegram ไม่ได้ (network error): {err}"
        logger.error(msg)
        result.update({"error_type": "network", "description": msg})
        return result

    # วิเคราะห์ผลลัพธ์จาก Telegram
    result["status_code"] = response.status_code
    try:
        body = response.json()
    except ValueError:
        body = {}

    if response.status_code == 200 and body.get("ok", False):
        logger.info("ส่งข้อความ Telegram สำเร็จ")
        result.update({"ok": True, "error_type": "none", "description": "ส่งสำเร็จ"})
        return result

    # ดึง description จาก Telegram (เช่น "Bad Request: chat not found")
    detail = body.get("description") or response.text or "ไม่ทราบสาเหตุ"
    error_code = body.get("error_code", response.status_code)
    msg = f"Telegram ปฏิเสธการส่ง (HTTP {error_code}): {detail}"
    logger.error(msg)
    result.update({"error_type": "telegram_api", "description": detail})
    return result


def send_telegram_message(
    text: str,
    token: str | None = None,
    chat_id: str | None = None,
    parse_mode: str | None = "HTML",
    timeout: int = DEFAULT_TIMEOUT,
) -> bool:
    """
    ส่งข้อความเข้า Telegram ด้วย Bot API (คืน bool — backward compatible)

    :param text: ข้อความที่ต้องการส่ง (ภาษาไทยได้)
    :param token: bot token (ถ้าไม่ระบุจะอ่านจาก TELEGRAM_BOT_TOKEN)
    :param chat_id: chat id ปลายทาง (ถ้าไม่ระบุจะอ่านจาก TELEGRAM_CHAT_ID)
    :param parse_mode: 'HTML', 'MarkdownV2' หรือ None (plain text)
    :param timeout: timeout ของ HTTP request (วินาที)
    :return: True ถ้าส่งสำเร็จ, False ถ้าไม่สำเร็จ/ตั้งค่าไม่ครบ
    """
    return send_telegram_message_detailed(
        text, token=token, chat_id=chat_id, parse_mode=parse_mode, timeout=timeout
    )["ok"]



def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ส่งข้อความแจ้งเตือนภาษาไทยเข้า Telegram",
    )
    parser.add_argument(
        "text",
        nargs="?",
        help="ข้อความที่ต้องการส่ง (ถ้าไม่ระบุจะใช้ --text)",
    )
    parser.add_argument(
        "--text",
        dest="text_opt",
        help="ข้อความที่ต้องการส่ง (ทางเลือกแทน positional argument)",
    )
    parser.add_argument(
        "--env",
        dest="env_path",
        help="path ของไฟล์ .env (default: หาอัตโนมัติที่ root โปรเจกต์)",
    )
    parser.add_argument(
        "--no-html",
        action="store_true",
        help="ส่งแบบ plain text (ปิด parse_mode=HTML)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="เปิด log แบบละเอียด",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    load_env(args.env_path)

    message = args.text_opt or args.text
    if not message:
        parser.error('ต้องระบุข้อความ เช่น: python scripts/telegram_notify.py "hello"')

    ok = send_telegram_message(message, parse_mode=None if args.no_html else "HTML")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
