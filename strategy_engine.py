from typing import Any, Dict

MAX_SL_PER_WINDOW = 2
MAX_DAILY_LOSS_PCT = 3.0


def evaluate_unified_signal(
    ind_tf: Dict[str, Any],
    symbol: str = "BTCUSDT",
    window_sl_hits: int = 0,
    daily_loss_pct: float = 0.0,
    news_meta: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    # 1. Risk / Macro Gates
    if window_sl_hits >= MAX_SL_PER_WINDOW:
        return {"action": "NO_TRADE", "reason": "WINDOW_SL_CAP_REACHED"}

    if daily_loss_pct >= MAX_DAILY_LOSS_PCT:
        return {"action": "NO_TRADE", "reason": "DAILY_LOSS_CAP_REACHED"}

    if news_meta and news_meta.get("status") == "THREAT":
        return {"action": "NO_TRADE", "reason": f"MACRO_THREAT: {news_meta.get('summary', '')}"}

    df_5m = ind_tf.get("5m")
    df_15m = ind_tf.get("15m")

    if df_5m is None or df_15m is None or len(df_5m) < 50 or len(df_15m) < 50:
        return {"action": "NO_TRADE", "reason": "INSUFFICIENT_CANDLE_DATA"}

    last_5 = df_5m.iloc[-1]
    prev_5 = df_5m.iloc[-2]
    last_15 = df_15m.iloc[-1]

    price = float(last_5["close"])
    open_5 = float(last_5["open"])
    high_5 = float(last_5["high"])
    low_5 = float(last_5["low"])
    atr_5 = float(last_5["atr_14"])
    vol_5 = float(last_5["volume"])
    vol_ma20 = float(last_5["vol_ma20"])
    rsi_5 = float(last_5["rsi_14"])

    if atr_5 <= 0 or (atr_5 / price) < 0.0007:
        return {"action": "NO_TRADE", "reason": "LOW_VOLATILITY_CHOP"}

    if vol_ma20 > 0 and vol_5 < (1.10 * vol_ma20):
        return {"action": "NO_TRADE", "reason": "LOW_VOLUME_FILTER"}

    # 2. Higher Timeframe (15m) Trend Filter
    ema9_15 = float(last_15["ema_9"])
    ema21_15 = float(last_15["ema_21"])
    ema50_15 = float(last_15["ema_50"])
    close_15 = float(last_15["close"])

    htf_bull = (ema9_15 > ema21_15) and (close_15 > ema50_15)
    htf_bear = (ema9_15 < ema21_15) and (close_15 < ema50_15)

    # 3. 5m EMA Pullback + Rejection Candle Confirmation
    ema9_5 = float(last_5["ema_9"])
    ema21_5 = float(last_5["ema_21"])
    body_5 = abs(price - open_5)
    candle_range = max(high_5 - low_5, 1e-6)
    strong_body = (body_5 / candle_range) >= 0.45

    # Recent swing levels for cleaner SL
    recent_low = float(df_5m["low"].iloc[-6:].min())
    recent_high = float(df_5m["high"].iloc[-6:].max())

    # --- BUY SETUP ---
    pullback_buy = (low_5 <= ema21_5 * 1.0015) or (float(prev_5["low"]) <= float(prev_5["ema_21"]) * 1.0015)
    if htf_bull and pullback_buy and (price > open_5) and (price > ema9_5) and strong_body and (48.0 <= rsi_5 <= 68.0):
        risk = max(price - recent_low, 1.3 * atr_5)
        risk = min(risk, 2.2 * atr_5)  # cap overly wide SL
        sl = round(price - risk, 2)
        tp1 = round(price + (1.2 * risk), 2)
        tp2 = round(price + (2.0 * risk), 2)
        tp3 = round(price + (3.2 * risk), 2)
        return {
            "action": "BUY",
            "symbol": symbol,
            "setup": "HTF_TREND_PULLBACK_LONG",
            "entry": round(price, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "risk_pct": 1.5,
            "reason": f"15m Bull + 5m EMA21 Pullback | RSI {rsi_5:.1f}",
        }

    # --- SELL SETUP ---
    pullback_sell = (high_5 >= ema21_5 * 0.9985) or (float(prev_5["high"]) >= float(prev_5["ema_21"]) * 0.9985)
    if htf_bear and pullback_sell and (price < open_5) and (price < ema9_5) and strong_body and (32.0 <= rsi_5 <= 52.0):
        risk = max(recent_high - price, 1.3 * atr_5)
        risk = min(risk, 2.2 * atr_5)  # cap overly wide SL
        sl = round(price + risk, 2)
        tp1 = round(price - (1.2 * risk), 2)
        tp2 = round(price - (2.0 * risk), 2)
        tp3 = round(price - (3.2 * risk), 2)
        return {
            "action": "SELL",
            "symbol": symbol,
            "setup": "HTF_TREND_PULLBACK_SHORT",
            "entry": round(price, 2),
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "risk_pct": 1.5,
            "reason": f"15m Bear + 5m EMA21 Pullback | RSI {rsi_5:.1f}",
        }

    return {"action": "NO_TRADE", "reason": "NO_CLEAN_PULLBACK_SETUP"}
