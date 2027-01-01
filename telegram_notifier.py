<<<<<<< HEAD
=======
import os
import requests


def send_telegram_message(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[telegram] missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:3900],
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=8)
        if not resp.ok:
            print(f"[telegram] HTTP {resp.status_code}: {resp.text[:300]}")
            return False
        return True
    except Exception as exc:
        print(f"[telegram] request failed: {exc}")
        return False


def format_signal_card(signal: dict, ai_meta: dict | None = None) -> str:
    ez = signal.get("entry_zone") or [signal.get("entry"), signal.get("entry")]
    ai_line = ""
    if ai_meta and ai_meta.get("status") not in (None, "SKIPPED"):
        ai_line = f"\nAI: {ai_meta.get('status')} ({ai_meta.get('note', '')})"

    return (
        f"CRYPTO AI SIGNAL | {signal.get('symbol', 'BTCUSDT')}\n"
        f"Side: {signal.get('action')} | Engine: {signal.get('engine')}\n"
        f"Entry Zone: {ez[0]} - {ez[1]}\n"
        f"SL: {signal.get('sl')} | TP1: {signal.get('tp1')} | TP2: {signal.get('tp2')}\n"
        f"R:R: {signal.get('rr')} | Tag: {signal.get('reason')}"
        f"{ai_line}\n"
        f"Mode: Manual Alert Only"
    )


def format_daily_summary(day_utc: str, stats: dict) -> str:
    return (
        f"BTC BOT DAILY SUMMARY ({day_utc} UTC)\n"
        f"Total Signals: {stats.get('signals', 0)}\n"
        f"TP1/TP2 Hits: {stats.get('tp_hits', 0)}\n"
        f"SL Hits: {stats.get('sl_hits', 0)} (Cap: 2/day)\n"
        f"Open Trades: {stats.get('open_trades', 0)}\n"
        f"Status: {stats.get('status', 'ACTIVE')}"
    )
>>>>>>> 0d3be15bb9f43f1a67ac142e9949d064fe830cc8
