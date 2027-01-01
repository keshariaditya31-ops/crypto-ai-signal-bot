<<<<<<< HEAD
﻿import inspect
import json
import os
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, Tuple
from zoneinfo import ZoneInfo

import requests

import data_fetcher
from ai_validator import validate_signal_ai
from strategy_engine import MAX_SL_PER_WINDOW, evaluate_unified_signal
from telegram_notifier import (
    format_daily_12pm_report,
    format_evening_pulse,
    format_glitch_alert,
    format_health_update,
    format_signal_card,
    format_trade_event,
    send_telegram_message,
)

IST = ZoneInfo("Asia/Kolkata")
STATE_PATH = os.getenv("STATE_PATH", "state/bot_state.json")
SYMBOL = os.getenv("SYMBOL", "BTCUSDT")
SAME_DIR_COOLDOWN_SEC = 15 * 60
GLITCH_COOLDOWN_SEC = 5 * 60


def _now_ist() -> datetime:
    return datetime.now(IST)


def _window_id(now_ist: datetime) -> Tuple[str, str]:
    h = now_ist.hour
    d = now_ist.strftime("%Y-%m-%d")
    if 9 <= h < 21:
        return f"{d}_09-21", "09-21"
    if h >= 21:
        return f"{d}_21-09", "21-09"
    prev_d = datetime.fromtimestamp(now_ist.timestamp() - 86400, tz=IST).strftime("%Y-%m-%d")
    return f"{prev_d}_21-09", "21-09"


def _default_state() -> Dict[str, Any]:
    now = _now_ist()
    win_id, _ = _window_id(now)
    return {
        "day_ist": now.strftime("%Y-%m-%d"),
        "window_id": win_id,
        "window_sl_hits": 0,
        "daily_loss_pct": 0.0,
        "status": "ACTIVE",
        "open_trades": [],
        "closed_trades": [],
        "pts_gained": 0.0,
        "pts_lost": 0.0,
        "last_signal_key": "",
        "cooldown_until": {"BUY": 0.0, "SELL": 0.0},
        "last_12pm_report_day": "",
        "last_3pm_health_day": "",
        "last_6pm_pulse_day": "",
        "glitch_strikes": 0,
        "glitch_cooldown_until": 0.0,
        "glitch_active": False,
    }


def _load_state() -> Dict[str, Any]:
    try:
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                base = _default_state()
                base.update(data)
                return base
    except Exception as exc:
        print(f"[state] load error: {exc}")
    return _default_state()


def _save_state(state: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as exc:
        print(f"[state] save error: {exc}")


def _fetch_timeframes_compat(symbol: str) -> Tuple[Dict[str, Any], Dict[str, str]]:
    candidates = (
        "fetch_multi_tf",
        "fetch_all_timeframes",
        "fetch_multi_timeframe_data",
        "get_all_timeframes",
        "fetch_candles_multi_tf",
        "fetch_market_data",
    )
    for fn_name in candidates:
        fn = getattr(data_fetcher, fn_name, None)
        if not callable(fn):
            continue
        params = inspect.signature(fn).parameters
        req_count = sum(
            1
            for p in params.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        )
        res = fn() if req_count == 0 else fn(symbol)
        if isinstance(res, tuple) and len(res) == 2:
            data_map, src_map = res
            if isinstance(data_map, dict):
                sources = src_map if isinstance(src_map, dict) else {k: fn_name for k in data_map}
                return data_map, sources
        if isinstance(res, dict):
            return res, {k: fn_name for k in res}

    available = [name for name in dir(data_fetcher) if not name.startswith("_")]
    raise ImportError(f"No compatible fetcher in data_fetcher. Available: {available}")


def _fetch_news_shield() -> Dict[str, Any]:
    """Fail-open RSS scanner for BTC/macro threats & opportunities."""
    url = os.getenv("NEWS_RSS_URL", "https://cointelegraph.com/rss")
    threat_kw = ("hack", "exploit", "ban", "halt", "lawsuit", "crash", "fomc", "cpi", "liquidat")
    opp_kw = ("etf inflow", "approval", "bullish", "adopt", "rally", "breakout", "record high")
    try:
        r = requests.get(url, timeout=6)
        if r.status_code != 200:
            return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}
        root = ET.fromstring(r.text)
        titles = [el.text.lower() for el in root.findall(".//item/title")[:8] if el.text]
        for t in titles:
            if any(k in t for k in threat_kw):
                return {"status": "THREAT", "summary": t[:90]}
        for t in titles:
            if any(k in t for k in opp_kw):
                return {"status": "OPPORTUNITY", "summary": t[:90]}
        return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}
    except Exception:
        return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}


def _handle_glitch(state: Dict[str, Any], error_msg: str) -> None:
    now_ts = time.time()
    state["glitch_active"] = True
    if now_ts < float(state.get("glitch_cooldown_until", 0.0)):
        return
    strikes = int(state.get("glitch_strikes", 0)) + 1
    state["glitch_strikes"] = strikes
    send_telegram_message(format_glitch_alert("ERROR", error_msg, strikes))
    if strikes >= 2:
        state["glitch_strikes"] = 0
        state["glitch_cooldown_until"] = now_ts + GLITCH_COOLDOWN_SEC


def _handle_recovery(state: Dict[str, Any]) -> None:
    if state.get("glitch_active"):
        send_telegram_message(format_glitch_alert("RECOVERY", "", 0))
        state["glitch_active"] = False
        state["glitch_strikes"] = 0
        state["glitch_cooldown_until"] = 0.0


def _reset_windows_if_needed(state: Dict[str, Any], now_ist: datetime) -> None:
    day_str = now_ist.strftime("%Y-%m-%d")
    win_id, _ = _window_id(now_ist)
    if state.get("window_id") != win_id:
        state["window_id"] = win_id
        state["window_sl_hits"] = 0
        if state.get("status") == "PAUSED_SL_CAP":
            state["status"] = "ACTIVE"
    if state.get("day_ist") != day_str:
        state["day_ist"] = day_str
        state["daily_loss_pct"] = 0.0
        state["last_signal_key"] = ""
        if state.get("status") == "PAUSED_LOSS_CAP":
            state["status"] = "ACTIVE"


def _settle_open_trades(state: Dict[str, Any], price: float, now_ist: datetime) -> None:
    still_open = []
    for t in state.get("open_trades", []):
        side = t["side"]
        entry = float(t["entry"])
        sl = float(t["sl"])
        tp1 = float(t["tp1"])
        tp2 = float(t["tp2"])
        tp3 = float(t["tp3"])

        # SL hit check
        if (side == "BUY" and price <= sl) or (side == "SELL" and price >= sl):
            pts = round((price - entry) if side == "BUY" else (entry - price), 2)
            send_telegram_message(format_trade_event("SL_HIT", t, price))
            if not t.get("be_active"):
                state["window_sl_hits"] = int(state.get("window_sl_hits", 0)) + 1
                risk_pct = float(t.get("risk_pct", 1.5))
                state["daily_loss_pct"] = round(float(state.get("daily_loss_pct", 0.0)) + risk_pct, 2)
                state["pts_lost"] = round(float(state.get("pts_lost", 0.0)) + abs(pts), 2)
                state["cooldown_until"][side] = time.time() + SAME_DIR_COOLDOWN_SEC
            t["status"] = "SL_HIT"
            t["result_label"] = f"🛑 SL HIT ({pts:+.2f})"
            state["closed_trades"].append(t)
            continue

        # T3 final target
        if (side == "BUY" and price >= tp3) or (side == "SELL" and price <= tp3):
            pts = round(abs(tp3 - entry), 2)
            state["pts_gained"] = round(float(state.get("pts_gained", 0.0)) + pts, 2)
            send_telegram_message(format_trade_event("T3_HIT", t, price))
            t["status"] = "T3_HIT"
            t["result_label"] = f"🏆 T3 HIT (+{pts:.2f})"
            state["closed_trades"].append(t)
            continue

        # T2 hit
        if not t.get("t2_hit") and ((side == "BUY" and price >= tp2) or (side == "SELL" and price <= tp2)):
            t["t2_hit"] = True
            t["sl"] = tp1
            send_telegram_message(format_trade_event("T2_HIT", t, price))

        # T1 hit -> trail SL to cost-to-cost
        if not t.get("t1_hit") and ((side == "BUY" and price >= tp1) or (side == "SELL" and price <= tp1)):
            t["t1_hit"] = True
            t["be_active"] = True
            t["sl"] = entry
            send_telegram_message(format_trade_event("T1_HIT", t, price))

        still_open.append(t)

    state["open_trades"] = still_open
    if int(state.get("window_sl_hits", 0)) >= MAX_SL_PER_WINDOW:
        state["status"] = "PAUSED_SL_CAP"


def _pdh_pdl_pdc(df_15m: Any, fallback_price: float) -> Tuple[float, float, float]:
    if df_15m is None or df_15m.empty or len(df_15m) < 20:
        return fallback_price, fallback_price, fallback_price
    tail = df_15m.tail(96)
    return (
        round(float(tail["high"].max()), 2),
        round(float(tail["low"].min()), 2),
        round(float(tail["close"].iloc[-1]), 2),
    )


def _call_ai_validator(sig: Dict[str, Any], price: float, ind_tf: Dict[str, Any]) -> Dict[str, Any]:
    try:
        params = inspect.signature(validate_signal_ai).parameters
        req_count = sum(
            1
            for p in params.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        )
        if req_count <= 1:
            res = validate_signal_ai(sig)
        elif req_count == 2:
            res = validate_signal_ai(sig, price)
        else:
            res = validate_signal_ai(sig, price, ind_tf)
        return res if isinstance(res, dict) else {"confidence": "NA", "note": str(res)}
    except Exception as exc:
        return {"confidence": "NA", "note": f"ai fallback: {exc}"}


def run_cycle() -> Dict[str, Any]:
    run_id = uuid.uuid4().hex[:8]
    now_ist = _now_ist()
    day_str = now_ist.strftime("%Y-%m-%d")
    _, win_label = _window_id(now_ist)
    state = _load_state()
    _reset_windows_if_needed(state, now_ist)

    try:
        ind_tf, sources = _fetch_timeframes_compat(SYMBOL)
        df_3m = ind_tf.get("3m")
        df_15m = ind_tf.get("15m")
        price = float(df_3m.iloc[-1]["close"])
        _handle_recovery(state)
    except Exception as exc:
        _handle_glitch(state, str(exc))
        _save_state(state)
        print(f"[runner] id={run_id} ERROR={exc}")
        return {"ok": False, "error": str(exc), "id": run_id}

    src_str = ",".join(f"{k}:{v}" for k, v in sources.items())
    _settle_open_trades(state, price, now_ist)
    news_meta = _fetch_news_shield()

    # Scheduled daily messages (IST)
    if now_ist.hour == 12 and state.get("last_12pm_report_day") != day_str:
        send_telegram_message(
            format_daily_12pm_report(
                day_str,
                state.get("closed_trades", []),
                float(state.get("pts_gained", 0.0)),
                float(state.get("pts_lost", 0.0)),
                len(state.get("open_trades", [])),
            )
        )
        state["last_12pm_report_day"] = day_str
        state["closed_trades"] = []
        state["pts_gained"] = 0.0
        state["pts_lost"] = 0.0

    if now_ist.hour == 15 and state.get("last_3pm_health_day") != day_str:
        send_telegram_message(
            format_health_update(
                src_str,
                price,
                win_label,
                int(state.get("window_sl_hits", 0)),
                float(state.get("daily_loss_pct", 0.0)),
                len(state.get("open_trades", [])),
            )
        )
        state["last_3pm_health_day"] = day_str

    if now_ist.hour == 18 and state.get("last_6pm_pulse_day") != day_str:
        pdh, pdl, pdc = _pdh_pdl_pdc(df_15m, price)
        send_telegram_message(
            format_evening_pulse(
                day_str,
                price,
                pdh,
                pdl,
                pdc,
                win_label,
                int(state.get("window_sl_hits", 0)),
                news_meta,
            )
        )
        state["last_6pm_pulse_day"] = day_str

    sig = evaluate_unified_signal(
        ind_tf,
        symbol=SYMBOL,
        window_sl_hits=int(state.get("window_sl_hits", 0)),
        daily_loss_pct=float(state.get("daily_loss_pct", 0.0)),
        news_meta=news_meta,
    )

    action = sig.get("action", "NO_TRADE")
    reason = sig.get("reason", "UNKNOWN")
    sent = False

    if action in ("BUY", "SELL"):
        cd_until = float(state.get("cooldown_until", {}).get(action, 0.0))
        sig_key = f"{day_str}:{action}:{round(float(sig['entry']), 0)}"
        if time.time() < cd_until:
            action = "NO_TRADE"
            reason = "SAME_DIR_15M_COOLDOWN"
        elif state.get("last_signal_key") == sig_key:
            action = "NO_TRADE"
            reason = "DUPLICATE_SIGNAL_GUARD"
        else:
            ai_meta = _call_ai_validator(sig, price, ind_tf)
            sent = send_telegram_message(format_signal_card(sig, ai_meta))
            if sent:
                state["last_signal_key"] = sig_key
                state["open_trades"].append(
                    {
                        "symbol": SYMBOL,
                        "side": action,
                        "entry": sig["entry"],
                        "sl": sig["sl"],
                        "tp1": sig["tp1"],
                        "tp2": sig["tp2"],
                        "tp3": sig["tp3"],
                        "risk_pct": sig["risk_pct"],
                        "time_ist": now_ist.strftime("%H:%M"),
                        "t1_hit": False,
                        "t2_hit": False,
                        "be_active": False,
                    }
                )

    _save_state(state)
    print(
        f"[runner] id={run_id} symbol={SYMBOL} src={src_str} price={price:.2f} "
        f"action={action} reason={reason} sent={sent} "
        f"sl={state.get('window_sl_hits', 0)} open={len(state.get('open_trades', []))} "
        f"status={state.get('status', 'ACTIVE')}"
    )
    return {"ok": True, "id": run_id, "action": action, "reason": reason, "sent": sent}
=======
import inspect
import json
import os
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, Tuple
from zoneinfo import ZoneInfo

import requests

import data_fetcher
from ai_validator import validate_signal_ai
from strategy_engine import MAX_SL_PER_WINDOW, evaluate_unified_signal
from telegram_notifier import (
    format_daily_12pm_report,
    format_evening_pulse,
    format_glitch_alert,
    format_health_update,
    format_signal_card,
    format_trade_event,
    send_telegram_message,
)

IST = ZoneInfo("Asia/Kolkata")
STATE_PATH = os.getenv("STATE_PATH", "state/bot_state.json")
SYMBOL = os.getenv("SYMBOL", "BTCUSDT")
SAME_DIR_COOLDOWN_SEC = 15 * 60
GLITCH_COOLDOWN_SEC = 5 * 60


def _now_ist() -> datetime:
    return datetime.now(IST)


def _window_id(now_ist: datetime) -> Tuple[str, str]:
    h = now_ist.hour
    d = now_ist.strftime("%Y-%m-%d")
    if 9 <= h < 21:
        return f"{d}_09-21", "09-21"
    if h >= 21:
        return f"{d}_21-09", "21-09"
    prev_d = datetime.fromtimestamp(now_ist.timestamp() - 86400, tz=IST).strftime("%Y-%m-%d")
    return f"{prev_d}_21-09", "21-09"


def _default_state() -> Dict[str, Any]:
    now = _now_ist()
    win_id, _ = _window_id(now)
    return {
        "day_ist": now.strftime("%Y-%m-%d"),
        "window_id": win_id,
        "window_sl_hits": 0,
        "daily_loss_pct": 0.0,
        "status": "ACTIVE",
        "open_trades": [],
        "closed_trades": [],
        "pts_gained": 0.0,
        "pts_lost": 0.0,
        "last_signal_key": "",
        "cooldown_until": {"BUY": 0.0, "SELL": 0.0},
        "last_12pm_report_day": "",
        "last_3pm_health_day": "",
        "last_6pm_pulse_day": "",
        "glitch_strikes": 0,
        "glitch_cooldown_until": 0.0,
        "glitch_active": False,
    }


def _load_state() -> Dict[str, Any]:
    try:
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                base = _default_state()
                base.update(data)
                return base
    except Exception as exc:
        print(f"[state] load error: {exc}")
    return _default_state()


def _save_state(state: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as exc:
        print(f"[state] save error: {exc}")


def _fetch_timeframes_compat(symbol: str) -> Tuple[Dict[str, Any], Dict[str, str]]:
    candidates = (
        "fetch_all_timeframes",
        "fetch_multi_timeframe_data",
        "get_all_timeframes",
        "fetch_candles_multi_tf",
        "fetch_market_data",
    )
    for fn_name in candidates:
        fn = getattr(data_fetcher, fn_name, None)
        if not callable(fn):
            continue
        params = inspect.signature(fn).parameters
        req_count = sum(
            1
            for p in params.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        )
        res = fn() if req_count == 0 else fn(symbol)
        if isinstance(res, tuple) and len(res) == 2:
            data_map, src_map = res
            if isinstance(data_map, dict):
                sources = src_map if isinstance(src_map, dict) else {k: "fetcher" for k in data_map}
                return data_map, sources
        if isinstance(res, dict):
            return res, {k: "fetcher" for k in res}

    available = [name for name in dir(data_fetcher) if not name.startswith("_")]
    raise ImportError(f"No compatible fetcher in data_fetcher. Available: {available}")


def _fetch_news_shield() -> Dict[str, Any]:
    """Fail-open RSS scanner for BTC/macro threats & opportunities."""
    url = os.getenv("NEWS_RSS_URL", "https://cointelegraph.com/rss")
    threat_kw = ("hack", "exploit", "ban", "halt", "lawsuit", "crash", "fomc", "cpi", "liquidat")
    opp_kw = ("etf inflow", "approval", "bullish", "adopt", "rally", "breakout", "record high")
    try:
        r = requests.get(url, timeout=6)
        if r.status_code != 200:
            return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}
        root = ET.fromstring(r.text)
        titles = [el.text.lower() for el in root.findall(".//item/title")[:8] if el.text]
        for t in titles:
            if any(k in t for k in threat_kw):
                return {"status": "THREAT", "summary": t[:90]}
        for t in titles:
            if any(k in t for k in opp_kw):
                return {"status": "OPPORTUNITY", "summary": t[:90]}
        return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}
    except Exception:
        return {"status": "NEUTRAL", "summary": "No High-Impact Macro Blackouts Today"}


def _handle_glitch(state: Dict[str, Any], error_msg: str) -> None:
    now_ts = time.time()
    state["glitch_active"] = True
    if now_ts < float(state.get("glitch_cooldown_until", 0.0)):
        return
    strikes = int(state.get("glitch_strikes", 0)) + 1
    state["glitch_strikes"] = strikes
    send_telegram_message(format_glitch_alert("ERROR", error_msg, strikes))
    if strikes >= 2:
        state["glitch_strikes"] = 0
        state["glitch_cooldown_until"] = now_ts + GLITCH_COOLDOWN_SEC


def _handle_recovery(state: Dict[str, Any]) -> None:
    if state.get("glitch_active"):
        send_telegram_message(format_glitch_alert("RECOVERY", "", 0))
        state["glitch_active"] = False
        state["glitch_strikes"] = 0
        state["glitch_cooldown_until"] = 0.0


def _reset_windows_if_needed(state: Dict[str, Any], now_ist: datetime) -> None:
    day_str = now_ist.strftime("%Y-%m-%d")
    win_id, _ = _window_id(now_ist)
    if state.get("window_id") != win_id:
        state["window_id"] = win_id
        state["window_sl_hits"] = 0
        if state.get("status") == "PAUSED_SL_CAP":
            state["status"] = "ACTIVE"
    if state.get("day_ist") != day_str:
        state["day_ist"] = day_str
        state["daily_loss_pct"] = 0.0
        state["last_signal_key"] = ""
        if state.get("status") == "PAUSED_LOSS_CAP":
            state["status"] = "ACTIVE"


def _settle_open_trades(state: Dict[str, Any], price: float, now_ist: datetime) -> None:
    still_open = []
    for t in state.get("open_trades", []):
        side = t["side"]
        entry = float(t["entry"])
        sl = float(t["sl"])
        tp1 = float(t["tp1"])
        tp2 = float(t["tp2"])
        tp3 = float(t["tp3"])

        # SL hit check
        if (side == "BUY" and price <= sl) or (side == "SELL" and price >= sl):
            pts = round((price - entry) if side == "BUY" else (entry - price), 2)
            send_telegram_message(format_trade_event("SL_HIT", t, price))
            if not t.get("be_active"):
                state["window_sl_hits"] = int(state.get("window_sl_hits", 0)) + 1
                risk_pct = float(t.get("risk_pct", 1.5))
                state["daily_loss_pct"] = round(float(state.get("daily_loss_pct", 0.0)) + risk_pct, 2)
                state["pts_lost"] = round(float(state.get("pts_lost", 0.0)) + abs(pts), 2)
                state["cooldown_until"][side] = time.time() + SAME_DIR_COOLDOWN_SEC
            t["status"] = "SL_HIT"
            t["result_label"] = f"🛑 SL HIT ({pts:+.2f})"
            state["closed_trades"].append(t)
            continue

        # T3 final target
        if (side == "BUY" and price >= tp3) or (side == "SELL" and price <= tp3):
            pts = round(abs(tp3 - entry), 2)
            state["pts_gained"] = round(float(state.get("pts_gained", 0.0)) + pts, 2)
            send_telegram_message(format_trade_event("T3_HIT", t, price))
            t["status"] = "T3_HIT"
            t["result_label"] = f"🏆 T3 HIT (+{pts:.2f})"
            state["closed_trades"].append(t)
            continue

        # T2 hit
        if not t.get("t2_hit") and ((side == "BUY" and price >= tp2) or (side == "SELL" and price <= tp2)):
            t["t2_hit"] = True
            t["sl"] = tp1
            send_telegram_message(format_trade_event("T2_HIT", t, price))

        # T1 hit -> trail SL to cost-to-cost
        if not t.get("t1_hit") and ((side == "BUY" and price >= tp1) or (side == "SELL" and price <= tp1)):
            t["t1_hit"] = True
            t["be_active"] = True
            t["sl"] = entry
            send_telegram_message(format_trade_event("T1_HIT", t, price))

        still_open.append(t)

    state["open_trades"] = still_open
    if int(state.get("window_sl_hits", 0)) >= MAX_SL_PER_WINDOW:
        state["status"] = "PAUSED_SL_CAP"


def _pdh_pdl_pdc(df_15m: Any, fallback_price: float) -> Tuple[float, float, float]:
    if df_15m is None or df_15m.empty or len(df_15m) < 20:
        return fallback_price, fallback_price, fallback_price
    tail = df_15m.tail(96)
    return (
        round(float(tail["high"].max()), 2),
        round(float(tail["low"].min()), 2),
        round(float(tail["close"].iloc[-1]), 2),
    )


def _call_ai_validator(sig: Dict[str, Any], price: float, ind_tf: Dict[str, Any]) -> Dict[str, Any]:
    try:
        params = inspect.signature(validate_signal_ai).parameters
        req_count = sum(
            1
            for p in params.values()
            if p.default is inspect.Parameter.empty
            and p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        )
        if req_count <= 1:
            res = validate_signal_ai(sig)
        elif req_count == 2:
            res = validate_signal_ai(sig, price)
        else:
            res = validate_signal_ai(sig, price, ind_tf)
        return res if isinstance(res, dict) else {"confidence": "NA", "note": str(res)}
    except Exception as exc:
        return {"confidence": "NA", "note": f"ai fallback: {exc}"}


def run_cycle() -> Dict[str, Any]:
    run_id = uuid.uuid4().hex[:8]
    now_ist = _now_ist()
    day_str = now_ist.strftime("%Y-%m-%d")
    _, win_label = _window_id(now_ist)
    state = _load_state()
    _reset_windows_if_needed(state, now_ist)

    try:
        ind_tf, sources = _fetch_timeframes_compat(SYMBOL)
        df_3m = ind_tf.get("3m")
        df_15m = ind_tf.get("15m")
        price = float(df_3m.iloc[-1]["close"])
        _handle_recovery(state)
    except Exception as exc:
        _handle_glitch(state, str(exc))
        _save_state(state)
        print(f"[runner] id={run_id} ERROR={exc}")
        return {"ok": False, "error": str(exc), "id": run_id}

    src_str = ",".join(f"{k}:{v}" for k, v in sources.items())
    _settle_open_trades(state, price, now_ist)
    news_meta = _fetch_news_shield()

    # Scheduled daily messages (IST)
    if now_ist.hour == 12 and state.get("last_12pm_report_day") != day_str:
        send_telegram_message(
            format_daily_12pm_report(
                day_str,
                state.get("closed_trades", []),
                float(state.get("pts_gained", 0.0)),
                float(state.get("pts_lost", 0.0)),
                len(state.get("open_trades", [])),
            )
        )
        state["last_12pm_report_day"] = day_str
        state["closed_trades"] = []
        state["pts_gained"] = 0.0
        state["pts_lost"] = 0.0

    if now_ist.hour == 15 and state.get("last_3pm_health_day") != day_str:
        send_telegram_message(
            format_health_update(
                src_str,
                price,
                win_label,
                int(state.get("window_sl_hits", 0)),
                float(state.get("daily_loss_pct", 0.0)),
                len(state.get("open_trades", [])),
            )
        )
        state["last_3pm_health_day"] = day_str

    if now_ist.hour == 18 and state.get("last_6pm_pulse_day") != day_str:
        pdh, pdl, pdc = _pdh_pdl_pdc(df_15m, price)
        send_telegram_message(
            format_evening_pulse(
                day_str,
                price,
                pdh,
                pdl,
                pdc,
                win_label,
                int(state.get("window_sl_hits", 0)),
                news_meta,
            )
        )
        state["last_6pm_pulse_day"] = day_str

    sig = evaluate_unified_signal(
        ind_tf,
        symbol=SYMBOL,
        window_sl_hits=int(state.get("window_sl_hits", 0)),
        daily_loss_pct=float(state.get("daily_loss_pct", 0.0)),
        news_meta=news_meta,
    )

    action = sig.get("action", "NO_TRADE")
    reason = sig.get("reason", "UNKNOWN")
    sent = False

    if action in ("BUY", "SELL"):
        cd_until = float(state.get("cooldown_until", {}).get(action, 0.0))
        sig_key = f"{day_str}:{action}:{round(float(sig['entry']), 0)}"
        if time.time() < cd_until:
            action = "NO_TRADE"
            reason = "SAME_DIR_15M_COOLDOWN"
        elif state.get("last_signal_key") == sig_key:
            action = "NO_TRADE"
            reason = "DUPLICATE_SIGNAL_GUARD"
        else:
            ai_meta = _call_ai_validator(sig, price, ind_tf)
            sent = send_telegram_message(format_signal_card(sig, ai_meta))
            if sent:
                state["last_signal_key"] = sig_key
                state["open_trades"].append(
                    {
                        "symbol": SYMBOL,
                        "side": action,
                        "entry": sig["entry"],
                        "sl": sig["sl"],
                        "tp1": sig["tp1"],
                        "tp2": sig["tp2"],
                        "tp3": sig["tp3"],
                        "risk_pct": sig["risk_pct"],
                        "time_ist": now_ist.strftime("%H:%M"),
                        "t1_hit": False,
                        "t2_hit": False,
                        "be_active": False,
                    }
                )

    _save_state(state)
    print(
        f"[runner] id={run_id} symbol={SYMBOL} src={src_str} price={price:.2f} "
        f"action={action} reason={reason} sent={sent} "
        f"sl={state.get('window_sl_hits', 0)} open={len(state.get('open_trades', []))} "
        f"status={state.get('status', 'ACTIVE')}"
    )
    return {"ok": True, "id": run_id, "action": action, "reason": reason, "sent": sent}
>>>>>>> origin/main
