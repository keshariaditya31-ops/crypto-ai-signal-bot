import os
from typing import Any, Dict, Optional

import requests


def send_telegram_message(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[telegram] skipped: missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=10)
        if resp.status_code != 200:
            print(f"[telegram] failed status={resp.status_code} body={resp.text[:160]}")
            return False
        return True
    except Exception as exc:
        print(f"[telegram] exception: {exc}")
        return False


def format_signal_card(sig: Dict[str, Any], ai_meta: Optional[Dict[str, Any]] = None) -> str:
    ai = ai_meta or {}
    side = sig.get("action", "NO_TRADE")
    symbol = sig.get("symbol", "BTCUSDT")
    icon = "🟢" if side == "BUY" else "🔴"
    note = ai.get("note", "n/a")
    conf = ai.get("confidence", "NA")

    return (
        f"{icon} <b>{symbol} — {side} SIGNAL</b>\n"
        f"Reason: {sig.get('reason', 'N/A')}\n"
        f"Entry: <code>{sig.get('entry')}</code>\n"
        f"SL: <code>{sig.get('sl')}</code>\n"
        f"TP1: <code>{sig.get('tp1')}</code> | TP2: <code>{sig.get('tp2')}</code>\n"
        f"RSI(3m): {sig.get('rsi_3m', 'N/A')} | ATR(5m): {sig.get('atr_5m', 'N/A')}\n"
        f"AI ({conf}): {note}"
    )


def format_daily_summary(day_utc: str, stats: Dict[str, Any]) -> str:
    return (
        f"📊 <b>Daily UTC Summary ({day_utc})</b>\n"
        f"Signals: {stats.get('signals', 0)}\n"
        f"TP Hits: {stats.get('tp_hits', 0)} | SL Hits: {stats.get('sl_hits', 0)}\n"
        f"Open Trades: {stats.get('open_trades', 0)}\n"
        f"Status: {stats.get('status', 'ACTIVE')}"
    )
