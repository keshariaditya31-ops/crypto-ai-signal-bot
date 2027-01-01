import pandas as pd

MAX_SL_PER_DAY = 2


def evaluate_unified_signal(multi_tf: dict, symbol: str = "BTCUSDT", sl_hits_today: int = 0) -> dict:
    """
    Unified V7.7 (Gatekeeper) + Trident (Trigger) for BTCUSDT.
    Returns a single signal dict or NO_TRADE.
    """
    if sl_hits_today >= MAX_SL_PER_DAY:
        return {"action": "NO_TRADE", "reason": "PAUSED_SL_CAP", "engine": "V7.7+TRIDENT"}

    df_15m = multi_tf.get("15m")
    df_5m = multi_tf.get("5m")
    df_3m = multi_tf.get("3m")
    if df_15m is None or df_5m is None or df_3m is None or len(df_15m) < 60 or len(df_5m) < 60:
        return {"action": "NO_TRADE", "reason": "INSUFFICIENT_DATA", "engine": "V7.7+TRIDENT"}

    # Layer 1: V7.7 Gatekeeper (15m regime & volatility filter)
    last_15m = df_15m.iloc[-1]
    atr_pct = (last_15m["atr14"] / last_15m["close"]) * 100 if last_15m["close"] else 0.0
    if pd.isna(atr_pct) or atr_pct < 0.08 or atr_pct > 2.50:
        return {"action": "NO_TRADE", "reason": "REGIME_CHOP_OR_SPIKE", "engine": "V7.7"}

    trend_15m = "BULL" if (last_15m["ema9"] > last_15m["ema21"] > last_15m["ema50"]) else (
        "BEAR" if (last_15m["ema9"] < last_15m["ema21"] < last_15m["ema50"]) else "NEUTRAL"
    )
    if trend_15m == "NEUTRAL":
        return {"action": "NO_TRADE", "reason": "NO_15M_ALIGNMENT", "engine": "V7.7"}

    # Layer 2: Trident Trigger (5m structure + 3m momentum)
    last_5m = df_5m.iloc[-1]
    prev_5m = df_5m.iloc[-2]
    last_3m = df_3m.iloc[-1]
    vol_avg_5m = df_5m["volume"].rolling(20).mean().iloc[-1]
    vol_ok = (last_5m["volume"] >= 1.1 * vol_avg_5m) if pd.notna(vol_avg_5m) and vol_avg_5m > 0 else False

    entry = float(last_3m["close"])
    atr = float(last_5m["atr14"]) if pd.notna(last_5m["atr14"]) else entry * 0.004
    sl_dist = max(atr * 1.2, entry * 0.0025)

    if trend_15m == "BULL" and last_5m["close"] > prev_5m["high"] and last_3m["rsi14"] >= 52 and vol_ok:
        sl = round(entry - sl_dist, 2)
        tp1 = round(entry + sl_dist * 1.5, 2)
        tp2 = round(entry + sl_dist * 2.5, 2)
        return {
            "action": "BUY",
            "symbol": symbol,
            "engine": "V7.7+TRIDENT",
            "entry_zone": [round(entry * 0.999, 2), round(entry * 1.001, 2)],
            "entry": round(entry, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rr": "1:1.5 / 1:2.5",
            "reason": "15M_BULL_5M_BREAKOUT_3M_MOM",
        }

    if trend_15m == "BEAR" and last_5m["close"] < prev_5m["low"] and last_3m["rsi14"] <= 48 and vol_ok:
        sl = round(entry + sl_dist, 2)
        tp1 = round(entry - sl_dist * 1.5, 2)
        tp2 = round(entry - sl_dist * 2.5, 2)
        return {
            "action": "SELL",
            "symbol": symbol,
            "engine": "V7.7+TRIDENT",
            "entry_zone": [round(entry * 0.999, 2), round(entry * 1.001, 2)],
            "entry": round(entry, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "rr": "1:1.5 / 1:2.5",
            "reason": "15M_BEAR_5M_BREAKDOWN_3M_MOM",
        }

    return {"action": "NO_TRADE", "reason": "NO_TRIGGER", "engine": "TRIDENT"}
