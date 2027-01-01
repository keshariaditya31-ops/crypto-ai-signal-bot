<<<<<<< HEAD
﻿import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")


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
    side = sig.get("action", "NO_TRADE")
    symbol = sig.get("symbol", "BTCUSDT")
    icon = "🟢🟢" if side == "BUY" else "🔴🔴"
    now_ist = datetime.now(IST).strftime("%H:%M IST")
    entry = float(sig.get("entry", 0.0))
    sl = float(sig.get("sl", 0.0))
    tp1 = float(sig.get("tp1", 0.0))
    tp2 = float(sig.get("tp2", 0.0))
    tp3 = float(sig.get("tp3", 0.0))
    rdist = abs(entry - sl)
    news_tag = sig.get("news_status", "NEUTRAL")
    news_line = f" | News: {news_tag}" if news_tag != "NEUTRAL" else ""

    return (
        f"<b>{side} {symbol}  [V7.7] {icon}</b>\n"
        f"⏱ {now_ist}  |  Score: {sig.get('score', 0.0)} ({sig.get('grade', 'STD')})  |  Risk: {sig.get('risk_pct', 1.5)}%{news_line}\n\n"
        f"📊 SPOT   : {entry:.2f}\n"
        f"🛑 SL     : {sl:.2f} (-{rdist:.2f} pts)\n"
        f"🎯 T1     : {tp1:.2f} (+{abs(tp1 - entry):.2f} | 1:2)\n"
        f"🎯 T2     : {tp2:.2f} (+{abs(tp2 - entry):.2f} | 1:3)\n"
        f"🎯 T3     : {tp3:.2f} (+{abs(tp3 - entry):.2f} | 1:4)"
    )


def format_trade_event(event: str, trade: Dict[str, Any], price: float) -> str:
    side = trade.get("side", "BUY")
    sym = trade.get("symbol", "BTCUSDT")
    entry = float(trade.get("entry", 0.0))
    diff = (price - entry) if side == "BUY" else (entry - price)
    sign = "+" if diff >= 0 else ""

    if event == "T1_HIT":
        return (
            f"🎯 <b>T1 HIT (1:2) — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts)\n"
            f"🛡️ <b>Action:</b> Trail SL to <b>Cost-to-Cost ({entry:.2f})</b>!"
        )
    if event == "T2_HIT":
        return (
            f"🎯🎯 <b>T2 HIT (1:3) — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts) | Trail SL to T1 ({trade.get('tp1')})"
        )
    if event == "T3_HIT":
        return (
            f"🏆 <b>T3 HIT (1:4) — {sym} {side}</b>\n"
            f"Closed at {price:.2f} ({sign}{diff:.2f} pts)"
        )
    if event == "SL_HIT":
        label = "BREAKEVEN SL HIT" if trade.get("be_active") else "SL HIT"
        return (
            f"🛑 <b>{label} — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts)\n"
            f"⏳ Same-direction ({side}) cooldown: 15 min"
        )
    return f"ℹ️ {sym} {side} update: {event} @ {price:.2f}"


def format_daily_12pm_report(
    day_ist: str,
    trades: List[Dict[str, Any]],
    pts_gained: float,
    pts_lost: float,
    open_count: int,
) -> str:
    total = len(trades)
    tp_hits = sum(1 for t in trades if str(t.get("status", "")).startswith("T"))
    sl_hits = sum(1 for t in trades if t.get("status") == "SL_HIT")
    net = round(pts_gained - pts_lost, 2)
    net_sign = "+" if net >= 0 else ""

    lines = [
        f"📊 <b>24-HOUR MARKET SUMMARY ({day_ist} | 12:00 PM IST)</b>",
        f"Trades: {total} | Targets Hit: {tp_hits} | SL Hits: {sl_hits}",
        f"Points Gained: +{pts_gained:.2f} | Lost: -{pts_lost:.2f} | Net: {net_sign}{net:.2f} pts",
    ]
    if open_count > 0:
        lines.append(f"Open Trades (Floating): {open_count}")

    for idx, t in enumerate(trades[-15:], start=1):
        lines.append(
            f"{idx}. [{t.get('time_ist', '--:--')}] {t.get('symbol', 'BTCUSDT')} {t.get('side', '')} → {t.get('result_label', '')}"
        )
    if not trades:
        lines.append("No closed trades in the last 24 hours.")
    return "\n".join(lines)


def format_health_update(
    src: str,
    price: float,
    window_label: str,
    window_sl: int,
    daily_loss_pct: float,
    open_trades: int,
) -> str:
    now_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    return (
        f"💚 <b>CRYPTO BOT HEALTH UPDATE (03:00 PM IST)</b>\n"
        f"⏰ {now_ist}\n"
        f"📡 Feed: {src} | Spot: {price:.2f}\n"
        f"🛡️ Window ({window_label}): SL {window_sl}/2 | Daily Loss: {daily_loss_pct:.2f}%\n"
        f"📂 Open Trades: {open_trades} | Status: HEALTHY"
    )


def format_evening_pulse(
    day_ist: str,
    price: float,
    pdh: float,
    pdl: float,
    pdc: float,
    window_label: str,
    window_sl: int,
    news_meta: Dict[str, Any],
) -> str:
    n_status = news_meta.get("status", "NEUTRAL")
    n_summary = news_meta.get("summary", "No High-Impact Macro Blackouts Today")
    if n_status == "THREAT":
        shield_line = f"⚠️ Threat: {n_summary} (Entries paused)"
    elif n_status == "OPPORTUNITY":
        shield_line = f"🚀 Opportunity: {n_summary}"
    else:
        shield_line = f"✅ {n_summary}"

    return (
        f"🌆 <b>EVENING PULSE ADI — V7.7 + 🔱 TRIDENT BTC LIVE!</b>\n"
        f"📅 Date: {day_ist} | ⏰ 06:00 PM IST\n"
        f"📡 Mode: 24/7 Spot (Window {window_label} | SL: {window_sl}/2)\n"
        f"📊 BTC Spot: {price:.2f}\n"
        f"🔺 PDH: {pdh:.2f} | 🔻 PDL: {pdl:.2f} | 📌 PDC: {pdc:.2f}\n"
        f"⚙️ Engine: V7.7 (Regime + 4% Cap) + 🔱 Trident (3m/5m/15m)\n"
        f"🛡️ Today's Macro Shield:\n"
        f"  {shield_line}"
    )


def format_glitch_alert(kind: str, error_msg: str, strike: int) -> str:
    now_ist = datetime.now(IST).strftime("%H:%M:%S IST")
    if kind == "RECOVERY":
        return f"✅ <b>BOT RECOVERED</b> ({now_ist})\nFeed & runner are back to normal!"
    return (
        f"🚨 <b>BOT GLITCH ALERT #{strike}</b> ({now_ist})\n"
        f"Issue: <code>{error_msg[:180]}</code>\n"
        f"{'⏳ Entering 5-min alert cooldown...' if strike >= 2 else 'Monitoring next cycle...'}"
    )
=======
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import requests

IST = ZoneInfo("Asia/Kolkata")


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
    side = sig.get("action", "NO_TRADE")
    symbol = sig.get("symbol", "BTCUSDT")
    icon = "🟢🟢" if side == "BUY" else "🔴🔴"
    now_ist = datetime.now(IST).strftime("%H:%M IST")
    entry = float(sig.get("entry", 0.0))
    sl = float(sig.get("sl", 0.0))
    tp1 = float(sig.get("tp1", 0.0))
    tp2 = float(sig.get("tp2", 0.0))
    tp3 = float(sig.get("tp3", 0.0))
    rdist = abs(entry - sl)
    news_tag = sig.get("news_status", "NEUTRAL")
    news_line = f" | News: {news_tag}" if news_tag != "NEUTRAL" else ""

    return (
        f"<b>{side} {symbol}  [V7.7] {icon}</b>\n"
        f"⏱ {now_ist}  |  Score: {sig.get('score', 0.0)} ({sig.get('grade', 'STD')})  |  Risk: {sig.get('risk_pct', 1.5)}%{news_line}\n\n"
        f"📊 SPOT   : {entry:.2f}\n"
        f"🛑 SL     : {sl:.2f} (-{rdist:.2f} pts)\n"
        f"🎯 T1     : {tp1:.2f} (+{abs(tp1 - entry):.2f} | 1:2)\n"
        f"🎯 T2     : {tp2:.2f} (+{abs(tp2 - entry):.2f} | 1:3)\n"
        f"🎯 T3     : {tp3:.2f} (+{abs(tp3 - entry):.2f} | 1:4)"
    )


def format_trade_event(event: str, trade: Dict[str, Any], price: float) -> str:
    side = trade.get("side", "BUY")
    sym = trade.get("symbol", "BTCUSDT")
    entry = float(trade.get("entry", 0.0))
    diff = (price - entry) if side == "BUY" else (entry - price)
    sign = "+" if diff >= 0 else ""

    if event == "T1_HIT":
        return (
            f"🎯 <b>T1 HIT (1:2) — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts)\n"
            f"🛡️ <b>Action:</b> Trail SL to <b>Cost-to-Cost ({entry:.2f})</b>!"
        )
    if event == "T2_HIT":
        return (
            f"🎯🎯 <b>T2 HIT (1:3) — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts) | Trail SL to T1 ({trade.get('tp1')})"
        )
    if event == "T3_HIT":
        return (
            f"🏆 <b>T3 HIT (1:4) — {sym} {side}</b>\n"
            f"Closed at {price:.2f} ({sign}{diff:.2f} pts)"
        )
    if event == "SL_HIT":
        label = "BREAKEVEN SL HIT" if trade.get("be_active") else "SL HIT"
        return (
            f"🛑 <b>{label} — {sym} {side}</b>\n"
            f"Price: {price:.2f} ({sign}{diff:.2f} pts)\n"
            f"⏳ Same-direction ({side}) cooldown: 15 min"
        )
    return f"ℹ️ {sym} {side} update: {event} @ {price:.2f}"


def format_daily_12pm_report(
    day_ist: str,
    trades: List[Dict[str, Any]],
    pts_gained: float,
    pts_lost: float,
    open_count: int,
) -> str:
    total = len(trades)
    tp_hits = sum(1 for t in trades if str(t.get("status", "")).startswith("T"))
    sl_hits = sum(1 for t in trades if t.get("status") == "SL_HIT")
    net = round(pts_gained - pts_lost, 2)
    net_sign = "+" if net >= 0 else ""

    lines = [
        f"📊 <b>24-HOUR MARKET SUMMARY ({day_ist} | 12:00 PM IST)</b>",
        f"Trades: {total} | Targets Hit: {tp_hits} | SL Hits: {sl_hits}",
        f"Points Gained: +{pts_gained:.2f} | Lost: -{pts_lost:.2f} | Net: {net_sign}{net:.2f} pts",
    ]
    if open_count > 0:
        lines.append(f"Open Trades (Floating): {open_count}")

    for idx, t in enumerate(trades[-15:], start=1):
        lines.append(
            f"{idx}. [{t.get('time_ist', '--:--')}] {t.get('symbol', 'BTCUSDT')} {t.get('side', '')} → {t.get('result_label', '')}"
        )
    if not trades:
        lines.append("No closed trades in the last 24 hours.")
    return "\n".join(lines)


def format_health_update(
    src: str,
    price: float,
    window_label: str,
    window_sl: int,
    daily_loss_pct: float,
    open_trades: int,
) -> str:
    now_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    return (
        f"💚 <b>CRYPTO BOT HEALTH UPDATE (03:00 PM IST)</b>\n"
        f"⏰ {now_ist}\n"
        f"📡 Feed: {src} | Spot: {price:.2f}\n"
        f"🛡️ Window ({window_label}): SL {window_sl}/2 | Daily Loss: {daily_loss_pct:.2f}%\n"
        f"📂 Open Trades: {open_trades} | Status: HEALTHY"
    )


def format_evening_pulse(
    day_ist: str,
    price: float,
    pdh: float,
    pdl: float,
    pdc: float,
    window_label: str,
    window_sl: int,
    news_meta: Dict[str, Any],
) -> str:
    n_status = news_meta.get("status", "NEUTRAL")
    n_summary = news_meta.get("summary", "No High-Impact Macro Blackouts Today")
    if n_status == "THREAT":
        shield_line = f"⚠️ Threat: {n_summary} (Entries paused)"
    elif n_status == "OPPORTUNITY":
        shield_line = f"🚀 Opportunity: {n_summary}"
    else:
        shield_line = f"✅ {n_summary}"

    return (
        f"🌆 <b>EVENING PULSE ADI — V7.7 + 🔱 TRIDENT BTC LIVE!</b>\n"
        f"📅 Date: {day_ist} | ⏰ 06:00 PM IST\n"
        f"📡 Mode: 24/7 Spot (Window {window_label} | SL: {window_sl}/2)\n"
        f"📊 BTC Spot: {price:.2f}\n"
        f"🔺 PDH: {pdh:.2f} | 🔻 PDL: {pdl:.2f} | 📌 PDC: {pdc:.2f}\n"
        f"⚙️ Engine: V7.7 (Regime + 4% Cap) + 🔱 Trident (3m/5m/15m)\n"
        f"🛡️ Today's Macro Shield:\n"
        f"  {shield_line}"
    )


def format_glitch_alert(kind: str, error_msg: str, strike: int) -> str:
    now_ist = datetime.now(IST).strftime("%H:%M:%S IST")
    if kind == "RECOVERY":
        return f"✅ <b>BOT RECOVERED</b> ({now_ist})\nFeed & runner are back to normal!"
    return (
        f"🚨 <b>BOT GLITCH ALERT #{strike}</b> ({now_ist})\n"
        f"Issue: <code>{error_msg[:180]}</code>\n"
        f"{'⏳ Entering 5-min alert cooldown...' if strike >= 2 else 'Monitoring next cycle...'}"
    )
>>>>>>> origin/main
