# pragma pylint: disable=missing-docstring, invalid-name, pointless-string-statement
# flake8: noqa: F401
# isort: skip_file
# --- Do not remove these imports ---
from datetime import datetime
from pandas import DataFrame

from freqtrade.strategy import IStrategy
from freqtrade.persistence import Order, Trade

# --------------------------------
# Indicator libraries (มีติดมากับ freqtrade แล้ว)
# --------------------------------
import talib.abstract as ta
from technical import qtpylib


def _load_telegram_helper():
    """
    โหลด notify_buy / notify_sell จาก telegram_helper.py ที่อยู่ในโฟลเดอร์
    เดียวกับ strategy นี้ โดยใช้ path ของไฟล์โดยตรง (ไม่พึ่ง sys.path)
    เพราะ freqtrade จะลบ strategies dir ออกจาก sys.path หลังโหลด strategy เสร็จ
    -> ทำให้ `from telegram_helper import ...` ตอน runtime ล้มเหลว

    ผลลัพธ์ถูก cache ไว้ที่ระดับฟังก์ชัน (ไม่โหลดไฟล์ซ้ำทุกครั้งที่ order_filled ถูกเรียก)

    :return: (notify_buy, notify_sell) หรือ (None, None) ถ้าโหลดไม่ได้
    """
    cached = getattr(_load_telegram_helper, "_cache", None)
    if cached is not None:
        return cached

    import importlib.util
    from pathlib import Path

    here = Path(__file__).resolve()
    candidate = here.parent / "telegram_helper.py"
    if not candidate.is_file():
        _load_telegram_helper._cache = (None, None)
        return None, None
    spec = importlib.util.spec_from_file_location("telegram_helper", candidate)
    if spec is None or spec.loader is None:
        _load_telegram_helper._cache = (None, None)
        return None, None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception:
        _load_telegram_helper._cache = (None, None)
        return None, None
    result = (
        getattr(module, "notify_buy", None),
        getattr(module, "notify_sell", None),
    )
    _load_telegram_helper._cache = result
    return result


class MyBaseStrategy(IStrategy):
    """
    MyBaseStrategy - กลยุทธ์ EMA Cross + RSI Filter (Spot / Long only)

    Logic สรุป:
        Entry (Buy) : EMA20 ตัดขึ้นเหนือ EMA50 (cross above) และ RSI14 อยู่ระหว่าง 40-65
        Exit  (Sell): EMA20 ตัดลงใต้ EMA50 (cross below) หรือ RSI14 > 70
        Risk        : Stoploss -3% และ Take-Profit / Trailing Stop-loss เบื้องต้น

    หลักการป้องกัน Lookahead Bias:
        - Indicator ทุกตัว (EMA/RSI) คำนวณจากข้อมูล OHLCV ย้อนหลังใน dataframe
          ปกติ (ไม่มีการ shift(-n) ไปข้างหน้าหรือใช้ข้อมูลอนาคต)
        - การตรวจจับ "ตัดกัน" ใช้ qtpylib.crossed_above / crossed_below ซึ่งพิจารณา
          เฉพาะแท่งปัจจุบันเทียบกับแท่งก่อนหน้า (t และ t-1) เท่านั้น
        - ตั้ง startup_candle_count ให้ >= คาบของ EMA ที่ยาวที่สุด (50) เพื่อให้ค่า
          indicator ที่จุดตัดสินใจเสถียร ไม่ติดช่วง NaN/ยังไม่นิ่งตอนเริ่มต้น

    ชื่อคลาส (MyBaseStrategy) ต้องตรงกับชื่อไฟล์ (MyBaseStrategy.py)
    เอกสาร: https://www.freqtrade.io/en/stable/strategy-customization/
    """

    # Strategy interface version
    INTERFACE_VERSION = 3

    # กลยุทธ์นี้เทรดแบบ Spot (long only) จึงปิดการเปิด short
    can_short: bool = False

    # --- Take-Profit (Minimal ROI) ---
    # คีย์ = นาทีที่ถือไม้, ค่า = % กำไรขั้นต่ำที่จะปิดไม้
    # ถือสั้น (0 นาที) ปิดที่ +4%, ผ่านไป 30 นาที ลดเหลือ +2%, 60 นาที +1%
    minimal_roi = {
        "60": 0.01,
        "30": 0.02,
        "0": 0.04,
    }

    # --- Stop-Loss: -3% ---
    # ค่านี้จะถูก override หากใน config มีการตั้ง "stoploss"
    stoploss = -0.03

    # --- Trailing Stop-loss เบื้องต้น ---
    # เริ่มเลื่อน stop ตามราคาเมื่อกำไรถึง +2% (offset) แล้วเลื่อนตามที่ +1%
    trailing_stop = True
    trailing_stop_positive = 0.01
    trailing_stop_positive_offset = 0.02
    trailing_only_offset_is_reached = True

    # Timeframe ที่ใช้วิเคราะห์
    timeframe = "5m"

    # ประมวลผล populate_indicators เฉพาะแท่งเทียนใหม่ (ลด lookahead/bug)
    process_only_new_candles = True

    # ค่าเหล่านี้สามารถ override ได้จาก config
    use_exit_signal = True
    exit_profit_only = False
    ignore_roi_if_entry_signal = False

    # จำนวนแท่งเทียนขั้นต่ำก่อนสร้างสัญญาณ (>= EMA ที่ยาวสุด = 50)
    startup_candle_count: int = 50

    # ชนิดคำสั่งซื้อขาย (order types)
    order_types = {
        "entry": "limit",
        "exit": "limit",
        "stoploss": "market",
        "stoploss_on_exchange": False,
    }

    # Time in force ของคำสั่ง
    order_time_in_force = {"entry": "GTC", "exit": "GTC"}

    def informative_pairs(self):
        """
        (ไม่บังคับ) ระบุคู่เงิน/ไทม์เฟรมเพิ่มเติมสำหรับ informative pairs
        กลยุทธ์นี้ใช้เฉพาะข้อมูลของคู่ที่เทรด จึงคืน list ว่าง
        """
        return []

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        คำนวณ EMA20, EMA50 และ RSI14 เก็บลงใน DataFrame
        (ทุกค่าคำนวณจากข้อมูลย้อนหลังเท่านั้น -> ไม่มี lookahead bias)

        :param dataframe: DataFrame ข้อมูลราคา (OHLCV) จาก Exchange
        :param metadata: ข้อมูลเพิ่มเติม เช่น {"pair": "BTC/USDT", "timeframe": "5m"}
        :return: DataFrame ที่มี Indicator ครบตามที่กลยุทธ์ต้องการ
        """
        # EMA 20 (เส้นเร็ว)
        dataframe["ema20"] = ta.EMA(dataframe, timeperiod=20)

        # EMA 50 (เส้นช้า)
        dataframe["ema50"] = ta.EMA(dataframe, timeperiod=50)

        # RSI 14
        dataframe["rsi"] = ta.RSI(dataframe, timeperiod=14)

        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        สร้างสัญญาณเข้าซื้อ (Long entry):
            EMA20 ตัดขึ้นเหนือ EMA50 และ RSI อยู่ระหว่าง 40 ถึง 65

        :param dataframe: DataFrame ที่ผ่าน populate_indicators แล้ว
        :param metadata: ข้อมูลเพิ่มเติม
        :return: DataFrame ที่มีคอลัมน์สัญญาณ enter_long
        """
        dataframe.loc[
            (
                # Signal: EMA20 ตัดขึ้นเหนือ EMA50 (ใช้แท่งปัจจุบันเทียบแท่งก่อนหน้า)
                qtpylib.crossed_above(dataframe["ema20"], dataframe["ema50"])
                # Filter: RSI อยู่ระหว่าง 40 ถึง 65 (โซนโมเมนตัมกลาง ๆ)
                & (dataframe["rsi"].between(40, 65))
                # Guard: แท่งนี้ต้องมี volume (กันข้อมูลผิดปกติ)
                & (dataframe["volume"] > 0)
            ),
            "enter_long",
        ] = 1

        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        """
        สร้างสัญญาณขายออก (Long exit):
            EMA20 ตัดลงใต้ EMA50 หรือ RSI สูงกว่า 70 (overbought)

        :param dataframe: DataFrame ที่ผ่าน populate_indicators แล้ว
        :param metadata: ข้อมูลเพิ่มเติม
        :return: DataFrame ที่มีคอลัมน์สัญญาณ exit_long
        """
        dataframe.loc[
            (
                # Signal 1: EMA20 ตัดลงใต้ EMA50
                (qtpylib.crossed_below(dataframe["ema20"], dataframe["ema50"]))
                # Signal 2: RSI > 70 (overbought)
                | (dataframe["rsi"] > 70)
            )
            # Guard: แท่งนี้ต้องมี volume
            & (dataframe["volume"] > 0),
            "exit_long",
        ] = 1

        return dataframe

    def order_filled(
        self, pair: str, trade: Trade, order: Order, current_time: datetime, **kwargs
    ) -> None:
        """
        เรียกหลังจาก order ถูก fill จริงแล้ว (entry/exit/stoploss ฯลฯ)
        ใช้จุดนี้ส่งแจ้งเตือน Telegram เพราะต้องการยืนยันว่า "สั่งซื้อ/ขายเรียบร้อย"

        - ฝั่งซื้อ (buy)   -> แจ้งเตือน "🟢 สั่งซื้อเรียบร้อย!"
        - ฝั่งขาย (sell/stoploss) -> แจ้งเตือน "🔴 ขายทำกำไร/ตัดขาดทุน!"

        ข้อควรระวัง: ฟังก์ชันนี้ไม่ควร throw exception (helper กลืน error ไว้แล้ว)
        """
        # โหลด telegram_helper จากไฟล์ข้าง ๆ strategy (โฟลเดอร์เดียวกัน)
        # หมายเหตุสำคัญ: freqtrade ลบ strategies dir ออกจาก sys.path หลังโหลด strategy
        # เสร็จแล้ว ดังนั้นการ `from telegram_helper import ...` ตอน runtime จะล้มเหลว
        # เราจึงโหลดผ่าน path ของไฟล์นี้โดยตรงเพื่อให้ทำงานได้เสมอ
        try:
            notify_buy, notify_sell = _load_telegram_helper()
        except Exception:
            return
        if notify_buy is None or notify_sell is None:
            return

        # side ของ order: 'buy' หรือ 'sell' (stoploss จะเป็น 'sell' เช่นกัน)
        side = order.ft_order_side
        price = order.safe_price

        if side == "buy":
            # buy = entry (สำหรับ spot long)
            notify_buy(pair=pair, price=price, amount=order.safe_filled)
        else:
            # sell = exit (รวมถึง stoploss / roi / exit_signal / trailing)
            # คำนวณกำไร/ขาดทุน ณ ราคาที่ขาย (ratio เช่น 0.05 = +5%)
            profit_ratio = None
            try:
                if price is not None and trade.amount:
                    profit_ratio = trade.calc_profit_ratio(price)
            except Exception:
                profit_ratio = trade.close_profit
            notify_sell(pair=pair, price=price, profit_ratio=profit_ratio)


