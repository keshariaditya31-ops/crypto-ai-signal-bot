import os
from typing import Any, Dict

MAX_SL_PER_DAY = int(os.getenv("MAX_SL_PER_DAY", "2"))


def evaluate_unified_signal(
    ind_tf: Dict[str, Any],
    symbol: str = "BTCUSDT",
    sl_hits_today: int = 0,
) -> Dict[str, Any]:
    """V7.7 Regime Gatekeeper + Trident multi-TF trigger engine."""
    if sl_hits_today >= MAX_SL_PER_DAY:
        return {"action": "NO_TRADE", "reason": "DAILY_SL_CAP_REACHED"}

    df_3m = ind_tf.get("3m")
    df_5m = ind_tf.get("5m")
    df_15m = ind_tf.get("15m")

    if df_15m is None or df_15m.empty or len(df_15m) < 20:
        return {"action": "NO_TRADE", "reason": "INSUFFICIENT_15M_DATA"}
    if df_5m is None or df_5m.empty or len(df_5m) < 20:
        return {"action": "NO_TRADE", "reason": "INSUFFICIENT_5M_DATA"}
    if df_3m is None or df_3m.empty or len(df_3m) < 20:
        df_3m = df_5m

    last_15 = df_15m.iloc[-1]
    last_5 = df_5m.iloc[-1]
    last_3 = df_3m.iloc[-1]
    prev_3 = df_3m.iloc[-2]

    price = float(last_3["close"])
    atr = float(last_5.get("atr_14", 0.0) or 0.0)
    if atr <= 0:
        atr = price * 0.002

    # V7.7 15m trend regime filter
    bull_regime = float(last_15["ema_9"]) > float(last_15["ema_21"]) and float(last_15["close"]) >= float(last_15["ema_21"])
    bear_regime = float(last_15["ema_9"]) < float(last_15["ema_21"]) and float(last_15["close"]) <= float(last_15["ema_21"])

    if not bull_regime and not bear_regime:
        return {"action": "NO_TRADE", "reason": "V77_CHOP_REGIME"}

    # Trident 5m + 3m momentum trigger
    rsi_3 = float(last_3.get("rsi_14", 50.0))
    bull_trigger = (
        bull_regime
        and float(last_5["ema_9"]) >= float(last_5["ema_21"])
        and float(last_3["ema_9"]) > float(last_3["ema_21"])
        and float(prev_3["close"]) <= float(last_3["close"])
        and 50.0 <= rsi_3 <= 70.0
    )
    bear_trigger = (
        bear_regime
        and float(last_5["ema_9"]) <= float(last_5["ema_21"])
        and float(last_3["ema_9"]) < float(last_3["ema_21"])
        and float(prev_3["close"]) >= float(last_3["close"])
        and 30.0 <= rsi_3 <= 50.0
    )

    if bull_trigger:
        sl = round(price - (1.2 * atr), 2)
        tp1 = round(price + (1.5 * atr), 2)
        tp2 = round(price + (2.5 * atr), 2)
        return {
            "action": "BUY",
            "reason": "V77_BULL_TRIDENT_TRIGGER",
            "symbol": symbol,
            "entry": round(price, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rsi_3m": round(rsi_3, 2),
            "atr_5m": round(atr, 2),
        }

    if bear_trigger:
        sl = round(price + (1.2 * atr), 2)
        tp1 = round(price - (1.5 * atr), 2)
        tp2 = round(price - (2.5 * atr), 2)
        return {
            "action": "SELL",
            "reason": "V77_BEAR_TRIDENT_TRIGGER",
            "symbol": symbol,
            "entry": round(price, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rsi_3m": round(rsi_3, 2),
            "atr_5m": round(atr, 2),
        }

    return {"action": "NO_TRADE", "reason": "NO_TRIDENT_ALIGNMENT"}
