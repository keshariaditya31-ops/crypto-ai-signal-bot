import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ai_validator import validate_signal_ai
from data_fetcher import add_indicators, fetch_multi_tf
from strategy_engine import MAX_SL_PER_DAY, evaluate_unified_signal
from telegram_notifier import format_daily_summary, format_signal_card, send_telegram_message

STATE_DIR = Path("state")
STATE_FILE = STATE_DIR / "bot_state.json"
_LOCK = threading.Lock()


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _default_state() -> dict:
    return {
        "day_utc": _utc_day(),
        "signals_today": 0,
        "tp_hits_today": 0,
        "sl_hits_today": 0,
        "open_trades": [],
        "closed_trades": [],
        "last_summary_day": "",
        "last_run_utc": "",
        "last_signal_key": "",
        "status": "ACTIVE",
    }


def load_state() -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not STATE_FILE.exists():
        state = _default_state()
        save_state(state)
        return state
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _default_state()
        base = _default_state()
        base.update(data)
        return base
    except Exception:
        return _default_state()


def save_state(state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file = STATE_FILE.with_suffix(".tmp")
    tmp_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp_file, STATE_FILE)


def _reset_day_if_needed(state: dict, today: str) -> None:
    if state.get("day_utc") != today:
        state["day_utc"] = today
        state["signals_today"] = 0
        state["tp_hits_today"] = 0
        state["sl_hits_today"] = 0
        state["closed_trades"] = []
        state["last_signal_key"] = ""
        state["status"] = "ACTIVE"


def _settle_open_trades(state: dict, price: float) -> None:
    remaining = []
    for trade in state.get("open_trades", []):
        side = trade.get("side")
        sl = float(trade.get("sl", 0))
        tp1 = float(trade.get("tp1", 0))
        tp2 = float(trade.get("tp2", 0))
        outcome = None

        if side == "BUY":
            if price <= sl:
                outcome = "SL"
            elif price >= tp2 or (not trade.get("tp1_hit") and price >= tp1):
                outcome = "TP"
        elif side == "SELL":
            if price >= sl:
                outcome = "SL"
            elif price <= tp2 or (not trade.get("tp1_hit") and price <= tp1):
                outcome = "TP"

        if outcome == "SL":
            trade["status"] = "CLOSED_SL"
            trade["closed_at"] = datetime.now(timezone.utc).isoformat()
            state["sl_hits_today"] = int(state.get("sl_hits_today", 0)) + 1
            state["closed_trades"].append(trade)
        elif outcome == "TP":
            trade["status"] = "CLOSED_TP"
            trade["closed_at"] = datetime.now(timezone.utc).isoformat()
            state["tp_hits_today"] = int(state.get("tp_hits_today", 0)) + 1
            state["closed_trades"].append(trade)
        else:
            remaining.append(trade)

    state["open_trades"] = remaining
    if int(state.get("sl_hits_today", 0)) >= MAX_SL_PER_DAY:
        state["status"] = "PAUSED_SL_CAP"


def _detect_source(ind_tf: dict) -> str:
    sources = []
    for tf, df in ind_tf.items():
        if df is not None and hasattr(df, "attrs"):
            src = df.attrs.get("source")
            if src:
                sources.append(f"{tf}:{src}")
    return ",".join(sources) if sources else "unknown"


def run_cycle() -> dict:
    run_id = str(uuid.uuid4())[:8]
    with _LOCK:
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        summary_hour = int(os.getenv("UTC_SUMMARY_HOUR", "0"))
        symbol = os.getenv("SYMBOL", "BTCUSDT").upper()
        tfs = [x.strip() for x in os.getenv("TIMEFRAMES", "3m,5m,15m").split(",") if x.strip()]

        state = load_state()
        _reset_day_if_needed(state, today)

        # Daily UTC summary sync (once per day)
        if now.hour == summary_hour and state.get("last_summary_day") != today:
            stats = {
                "signals": state.get("signals_today", 0),
                "tp_hits": state.get("tp_hits_today", 0),
                "sl_hits": state.get("sl_hits_today", 0),
                "open_trades": len(state.get("open_trades", [])),
                "status": state.get("status", "ACTIVE"),
            }
            summary_sent = send_telegram_message(format_daily_summary(today, stats))
            print(f"[runner] summary_sent={summary_sent} day={today}")
            state["last_summary_day"] = today

        raw_tf = fetch_multi_tf(symbol=symbol, timeframes=tfs, limit=150)
        ind_tf = {tf: add_indicators(df) for tf, df in raw_tf.items()}
        src = _detect_source(ind_tf)

        df_3m = ind_tf.get("3m")
        if df_3m is None or df_3m.empty:
            df_3m = next(iter(ind_tf.values()))
        last_price = float(df_3m.iloc[-1]["close"])

        _settle_open_trades(state, last_price)

        sl_hits = int(state.get("sl_hits_today", 0))
        sig = evaluate_unified_signal(ind_tf, symbol=symbol, sl_hits_today=sl_hits) or {}

        action = sig.get("action", "NO_TRADE")
        reason = sig.get("reason", "NO_TRIGGER")
        sent = False

        signal_key = f"{today}:{action}:{sig.get('entry')}:{sig.get('sl')}"
        duplicate_guard = action in ("BUY", "SELL") and state.get("last_signal_key") == signal_key

        if action in ("BUY", "SELL") and state.get("status") == "ACTIVE" and not duplicate_guard:
            ai_meta = validate_signal_ai(sig, {"price": last_price, "sl_hits_today": sl_hits})
            msg = format_signal_card(sig, ai_meta)
            sent = send_telegram_message(msg)

            trade_record = {
                "trade_id": str(uuid.uuid4())[:8],
                "side": action,
                "entry": sig["entry"],
                "sl": sig["sl"],
                "tp1": sig["tp1"],
                "tp2": sig["tp2"],
                "tp1_hit": False,
                "opened_at": now.isoformat(),
                "status": "OPEN",
            }
            state["open_trades"].append(trade_record)
            state["signals_today"] = int(state.get("signals_today", 0)) + 1
            state["last_signal_key"] = signal_key
        elif duplicate_guard:
            reason = "DUPLICATE_SIGNAL_GUARD"

        state["last_run_utc"] = now.isoformat()
        save_state(state)

        print(
            f"[runner] id={run_id} symbol={symbol} src={src} price={last_price:.2f} "
            f"action={action} reason={reason} sent={sent} "
            f"sl={state.get('sl_hits_today', 0)} open={len(state.get('open_trades', []))} "
            f"status={state.get('status', 'ACTIVE')}"
        )

        return {
            "ok": True,
            "run_id": run_id,
            "src": src,
            "action": action,
            "reason": reason,
            "sent": sent,
            "sl_hits": state.get("sl_hits_today", 0),
            "open_trades": len(state.get("open_trades", [])),
            "status": state.get("status", "ACTIVE"),
        }
