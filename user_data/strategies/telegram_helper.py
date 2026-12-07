#!/usr/bin/env python3
"""
telegram_helper.py - Helper สำหรับส่งแจ้งเตือนภาษาไทยจาก Strategy

โมดูลนี้ห่อหุ้ม `scripts/telegram_notify.send_telegram_message` และมีฟังก์ชัน
สร้างข้อความภาษาไทยสำเร็จรูปสำหรับเหตุการณ์ซื้อ/ขาย

หลักการสำคัญ:
    - ฟังก์ชันทั้งหมด "ไม่ throw exception" (กลืน error แล้ว log) เพื่อไม่ให้
      กระทบการทำงานของบอทเทรด
    - อ่าน TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID จาก environment/.env ผ่าน
      ตัวช่วยใน scripts/telegram_notify.py

หมายเหตุ: ไฟล์นี้อยู่ใน user_data/strategies/ จึงควร import แบบ relative กับ
    path เหล่านั้น หรือเพิ่ม scripts/ เข้า sys.path ตามที่ทำไว้ด้านล่าง
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def _load_notifier():
    """
    โหลดฟังก์ชันส่งข้อความจาก scripts/telegram_notify.py
    คืน (send_fn, send_detailed_fn) — ตัวใดตัวหนึ่งอาจเป็น None
    โดยไม่ผูกกับ package layout ของโปรเจกต์ (ทำงานได้ทั้งตอนรันบอทและสคริปต์)
    """
    # ลอง import ตรง ๆ ก่อน (กรณี scripts/ อยู่ใน sys.path แล้ว)
    try:
        import telegram_notify as _tn  # type: ignore

        return (
            getattr(_tn, "send_telegram_message", None),
            getattr(_tn, "send_telegram_message_detailed", None),
        )
    except ImportError:
        pass

    # หาไฟล์ scripts/telegram_notify.py จากตำแหน่งไฟล์นี้ (user_data/strategies/..)
    here = Path(__file__).resolve()
    candidate = None
    for parent in here.parents:
        p = parent / "scripts" / "telegram_notify.py"
        if p.is_file():
            candidate = p
            break

    if candidate is None:
        logger.warning("ไม่พบ scripts/telegram_notify.py - จะไม่ส่งแจ้งเตือน Telegram")
        return None, None

    spec = importlib.util.spec_from_file_location("telegram_notify", candidate)
    if spec is None or spec.loader is None:
        return None, None
    module = importlib.util.module_from_spec(spec)
    sys.modules["telegram_notify"] = module
    spec.loader.exec_module(module)
    return (
        getattr(module, "send_telegram_message", None),
        getattr(module, "send_telegram_message_detailed", None),
    )


_SEND, _SEND_DETAILED = _load_notifier()


def _send_safe(text: str) -> bool:
    """ส่งข้อความแบบไม่ให้ exception หลุดออกไปกระทบบอท (log รายละเอียด error)"""
    try:
        if _SEND_DETAILED is not None:
            result = _SEND_DETAILED(text)
            if not result.get("ok"):
                logger.warning(
                    "ส่งแจ้งเตือน Telegram ไม่สำเร็จ [%s]: %s",
                    result.get("error_type"),
                    result.get("description"),
                )
            return bool(result.get("ok"))
        if _SEND is not None:
            return _SEND(text)
        return False
    except Exception as err:  # pragma: no cover - safety net
        logger.warning("ส่งแจ้งเตือน Telegram ล้มเหลว: %s", err)
        return False


def _fmt_price(price: float | None) -> str:
    """จัดรูปแบบราคาให้อ่านง่าย"""
    if price is None:
        return "-"
    return f"{price:,.8g}"


def _fmt_percent(ratio: float | None) -> str:
    """แปลง profit ratio (เช่น 0.05) เป็นข้อความเปอร์เซ็นต์ (เช่น +5.00%)"""
    if ratio is None:
        return "-"
    pct = ratio * 100
    sign = "+" if pct >= 0 else ""
    return f"{sign}{pct:.2f}%"


def notify_buy(pair: str, price: float | None, amount: float | None = None) -> bool:
    """
    แจ้งเตือนเมื่อ "สั่งซื้อ" สำเร็จ

    :param pair: คู่เงิน เช่น 'BTC/USDT'
    :param price: ราคาที่เข้าซื้อ
    :param amount: จำนวนที่ซื้อ (ไม่บังคับ)
    :return: True ถ้าส่งสำเร็จ
    """
    lines = [
        "🟢 สั่งซื้อเรียบร้อย!",
        f"คู่เงิน: {pair}",
        f"ราคา: {_fmt_price(price)}",
    ]
    if amount is not None:
        lines.append(f"จำนวน: {_fmt_price(amount)}")
    return _send_safe("\n".join(lines))


def notify_sell(
    pair: str,
    price: float | None = None,
    profit_ratio: float | None = None,
) -> bool:
    """
    แจ้งเตือนเมื่อ "ขาย" สำเร็จ (ทำกำไร/ตัดขาดทุน)

    :param pair: คู่เงิน เช่น 'BTC/USDT'
    :param price: ราคาที่ขายออก (ไม่บังคับ)
    :param profit_ratio: กำไร/ขาดทุนเป็น ratio (เช่น 0.05 = +5%)
    :return: True ถ้าส่งสำเร็จ
    """
    lines = [
        "🔴 ขายทำกำไร/ตัดขาดทุน!",
        f"คู่เงิน: {pair}",
        f"กำไร: {_fmt_percent(profit_ratio)}",
    ]
    if price is not None:
        lines.append(f"ราคา: {_fmt_price(price)}")
    return _send_safe("\n".join(lines))
