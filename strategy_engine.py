<<<<<<< HEAD
﻿import os
from typing import Any, Dict

RISK_PER_TRADE_PCT = min(2.0, max(1.0, float(os.getenv("RISK_PER_TRADE_PCT", "1.5"))))
MAX_DAILY_LOSS_PCT = float(os.getenv("MAX_DAILY_LOSS_PCT", "4.0"))
ACCOUNT_CAPITAL_USD = float(os.getenv("ACCOUNT_CAPITAL_USD", "1000.0"))
MAX_SL_PER_WINDOW = int(os.getenv("MAX_SL_PER_WINDOW", "2"))


def _calc_score(
    side: str,
    last_15: Any,
    last_5: Any,
    last_3: Any,
    rsi_3: float,
    news_status: str,
) -> float:
    score = 50.0
    if side == "BUY":
        if float(last_15["ema_9"]) > float(last_15["ema_21"]):
            score += 12.0
        if float(last_5["ema_9"]) > float(last_5["ema_21"]):
            score += 10.0
        if float(last_3["ema_9"]) > float(last_3["ema_21"]):
            score += 8.0
        if 52.0 <= rsi_3 <= 66.0:
            score += 8.0
    else:
        if float(last_15["ema_9"]) < float(last_15["ema_21"]):
            score += 12.0
        if float(last_5["ema_9"]) < float(last_5["ema_21"]):
            score += 10.0
        if float(last_3["ema_9"]) < float(last_3["ema_21"]):
            score += 8.0
        if 34.0 <= rsi_3 <= 48.0:
            score += 8.0

    if news_status == "OPPORTUNITY":
        score += 7.0
    return round(min(99.0, max(0.0, score)), 1)


def evaluate_unified_signal(
    ind_tf: Dict[str, Any],
    symbol: str = "BTCUSDT",
    window_sl_hits: int = 0,
    daily_loss_pct: float = 0.0,
    news_meta: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """V7.7 Regime Gatekeeper + Trident Multi-TF + News Shield + 1-2% Risk."""
    news = news_meta or {"status": "NEUTRAL", "summary": "No high-impact blackout"}

    if window_sl_hits >= MAX_SL_PER_WINDOW:
        return {"action": "NO_TRADE", "reason": "WINDOW_SL_CAP_REACHED"}
    if daily_loss_pct >= MAX_DAILY_LOSS_PCT:
        return {"action": "NO_TRADE", "reason": "DAILY_LOSS_PCT_CAP_REACHED"}
    if news.get("status") == "THREAT":
        return {"action": "NO_TRADE", "reason": "NEWS_THREAT_BLACKOUT"}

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

    bull_regime = (
        float(last_15["ema_9"]) > float(last_15["ema_21"])
        and float(last_15["close"]) >= float(last_15["ema_21"])
    )
    bear_regime = (
        float(last_15["ema_9"]) < float(last_15["ema_21"])
        and float(last_15["close"]) <= float(last_15["ema_21"])
    )

    if not bull_regime and not bear_regime:
        return {"action": "NO_TRADE", "reason": "V77_CHOP_REGIME"}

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

    if not bull_trigger and not bear_trigger:
        return {"action": "NO_TRADE", "reason": "NO_TRIDENT_ALIGNMENT"}

    side = "BUY" if bull_trigger else "SELL"
    risk_dist = max(1.2 * atr, price * 0.0015)
    risk_usd = round(ACCOUNT_CAPITAL_USD * (RISK_PER_TRADE_PCT / 100.0), 2)
    qty_btc = round(risk_usd / risk_dist, 5)
    score = _calc_score(side, last_15, last_5, last_3, rsi_3, news.get("status", "NEUTRAL"))
    grade = "HC" if score >= 70.0 else "STD"

    entry = round(price, 2)
    if side == "BUY":
        sl = round(price - risk_dist, 2)
        tp1 = round(price + (2.0 * risk_dist), 2)  # 1:2
        tp2 = round(price + (3.0 * risk_dist), 2)  # 1:3
        tp3 = round(price + (4.0 * risk_dist), 2)  # 1:4
        reason = "V77_BULL_TRIDENT_TRIGGER"
    else:
        sl = round(price + risk_dist, 2)
        tp1 = round(price - (2.0 * risk_dist), 2)  # 1:2
        tp2 = round(price - (3.0 * risk_dist), 2)  # 1:3
        tp3 = round(price - (4.0 * risk_dist), 2)  # 1:4
        reason = "V77_BEAR_TRIDENT_TRIGGER"

    return {
        "action": side,
        "reason": reason,
        "symbol": symbol,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "risk_dist": round(risk_dist, 2),
        "risk_pct": RISK_PER_TRADE_PCT,
        "risk_usd": risk_usd,
        "qty_btc": qty_btc,
        "score": score,
        "grade": grade,
        "news_status": news.get("status", "NEUTRAL"),
        "news_summary": news.get("summary", "No high-impact blackout"),
        "rsi_3m": round(rsi_3, 2),
        "atr_5m": round(atr, 2),
    }
=======
import os
from typing import Any, Dict

RISK_PER_TRADE_PCT = min(2.0, max(1.0, float(os.getenv("RISK_PER_TRADE_PCT", "1.5"))))
MAX_DAILY_LOSS_PCT = float(os.getenv("MAX_DAILY_LOSS_PCT", "4.0"))
ACCOUNT_CAPITAL_USD = float(os.getenv("ACCOUNT_CAPITAL_USD", "1000.0"))
MAX_SL_PER_WINDOW = int(os.getenv("MAX_SL_PER_WINDOW", "2"))


def _calc_score(
    side: str,
    last_15: Any,
    last_5: Any,
    last_3: Any,
    rsi_3: float,
    news_status: str,
) -> float:
    score = 50.0
    if side == "BUY":
        if float(last_15["ema_9"]) > float(last_15["ema_21"]):
            score += 12.0
        if float(last_5["ema_9"]) > float(last_5["ema_21"]):
            score += 10.0
        if float(last_3["ema_9"]) > float(last_3["ema_21"]):
            score += 8.0
        if 52.0 <= rsi_3 <= 66.0:
            score += 8.0
    else:
        if float(last_15["ema_9"]) < float(last_15["ema_21"]):
            score += 12.0
        if float(last_5["ema_9"]) < float(last_5["ema_21"]):
            score += 10.0
        if float(last_3["ema_9"]) < float(last_3["ema_21"]):
            score += 8.0
        if 34.0 <= rsi_3 <= 48.0:
            score += 8.0

    if news_status == "OPPORTUNITY":
        score += 7.0
    return round(min(99.0, max(0.0, score)), 1)


def evaluate_unified_signal(
    ind_tf: Dict[str, Any],
    symbol: str = "BTCUSDT",
    window_sl_hits: int = 0,
    daily_loss_pct: float = 0.0,
    news_meta: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """V7.7 Regime Gatekeeper + Trident Multi-TF + News Shield + 1-2% Risk."""
    news = news_meta or {"status": "NEUTRAL", "summary": "No high-impact blackout"}

    if window_sl_hits >= MAX_SL_PER_WINDOW:
        return {"action": "NO_TRADE", "reason": "WINDOW_SL_CAP_REACHED"}
    if daily_loss_pct >= MAX_DAILY_LOSS_PCT:
        return {"action": "NO_TRADE", "reason": "DAILY_LOSS_PCT_CAP_REACHED"}
    if news.get("status") == "THREAT":
        return {"action": "NO_TRADE", "reason": "NEWS_THREAT_BLACKOUT"}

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

    bull_regime = (
        float(last_15["ema_9"]) > float(last_15["ema_21"])
        and float(last_15["close"]) >= float(last_15["ema_21"])
    )
    bear_regime = (
        float(last_15["ema_9"]) < float(last_15["ema_21"])
        and float(last_15["close"]) <= float(last_15["ema_21"])
    )

    if not bull_regime and not bear_regime:
        return {"action": "NO_TRADE", "reason": "V77_CHOP_REGIME"}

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

    if not bull_trigger and not bear_trigger:
        return {"action": "NO_TRADE", "reason": "NO_TRIDENT_ALIGNMENT"}

    side = "BUY" if bull_trigger else "SELL"
    risk_dist = max(1.2 * atr, price * 0.0015)
    risk_usd = round(ACCOUNT_CAPITAL_USD * (RISK_PER_TRADE_PCT / 100.0), 2)
    qty_btc = round(risk_usd / risk_dist, 5)
    score = _calc_score(side, last_15, last_5, last_3, rsi_3, news.get("status", "NEUTRAL"))
    grade = "HC" if score >= 70.0 else "STD"

    entry = round(price, 2)
    if side == "BUY":
        sl = round(price - risk_dist, 2)
        tp1 = round(price + (2.0 * risk_dist), 2)  # 1:2
        tp2 = round(price + (3.0 * risk_dist), 2)  # 1:3
        tp3 = round(price + (4.0 * risk_dist), 2)  # 1:4
        reason = "V77_BULL_TRIDENT_TRIGGER"
    else:
        sl = round(price + risk_dist, 2)
        tp1 = round(price - (2.0 * risk_dist), 2)  # 1:2
        tp2 = round(price - (3.0 * risk_dist), 2)  # 1:3
        tp3 = round(price - (4.0 * risk_dist), 2)  # 1:4
        reason = "V77_BEAR_TRIDENT_TRIGGER"

    return {
        "action": side,
        "reason": reason,
        "symbol": symbol,
        "entry": entry,
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "risk_dist": round(risk_dist, 2),
        "risk_pct": RISK_PER_TRADE_PCT,
        "risk_usd": risk_usd,
        "qty_btc": qty_btc,
        "score": score,
        "grade": grade,
        "news_status": news.get("status", "NEUTRAL"),
        "news_summary": news.get("summary", "No high-impact blackout"),
        "rsi_3m": round(rsi_3, 2),
        "atr_5m": round(atr, 2),
    }
>>>>>>> origin/main
