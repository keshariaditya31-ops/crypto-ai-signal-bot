import json
import os
from datetime import datetime
from typing import Dict, Optional
from zoneinfo import ZoneInfo
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
_LAST_GOOD_TF: Dict[str, pd.DataFrame] = {}
_LAST_GOOD_FILE = os.path.join("state", "last_good_candles.json")


def is_trading_window_ist(now_ist: Optional[datetime] = None) -> bool:
    t = now_ist or datetime.now(IST)
    minutes = t.hour * 60 + t.minute
    return 16 * 60 <= minutes <= (23 * 60 + 30)


def _save_snapshot_disk(data: Dict[str, pd.DataFrame]) -> None:
    try:
        os.makedirs(os.path.dirname(_LAST_GOOD_FILE), exist_ok=True)
        payload = {}
        for tf, df in data.items():
            if isinstance(df, pd.DataFrame) and not df.empty:
                payload[tf] = df.tail(300).to_dict(orient="records")
        if payload:
            with open(_LAST_GOOD_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f)
    except Exception:
        pass


def _load_snapshot_disk() -> Dict[str, pd.DataFrame]:
    try:
        if not os.path.exists(_LAST_GOOD_FILE):
            return {}
        with open(_LAST_GOOD_FILE, "r", encoding="utf-8") as f:
            payload = json.load(f)
        out: Dict[str, pd.DataFrame] = {}
        for tf, rows in payload.items():
            if isinstance(rows, list) and rows:
                out[tf] = pd.DataFrame(rows)
        return out
    except Exception:
        return {}


def get_safe_multi_tf(fetcher_fn, symbol: str = "BTCUSDT", timeframes=None, limit: int = 300):
    tfs = timeframes or ["5m", "15m"]
    fresh: Dict[str, pd.DataFrame] = {}
    used_fallback = False

    try:
        raw = fetcher_fn(symbol=symbol, timeframes=tfs, limit=limit)
    except TypeError:
        raw = fetcher_fn(symbol, tfs, limit)
    except Exception:
        raw = None

    if isinstance(raw, dict):
        for tf in tfs:
            df = raw.get(tf)
            if isinstance(df, pd.DataFrame) and not df.empty and len(df) >= 30:
                fresh[tf] = df.reset_index(drop=True)
                _LAST_GOOD_TF[tf] = fresh[tf].copy()

    if len(fresh) == len(tfs):
        _save_snapshot_disk(fresh)
        return fresh, False

    # Fallback: memory -> disk snapshot
    disk_snap = _load_snapshot_disk()
    for tf in tfs:
        if tf in fresh:
            continue
        if tf in _LAST_GOOD_TF and not _LAST_GOOD_TF[tf].empty:
            fresh[tf] = _LAST_GOOD_TF[tf].copy()
            used_fallback = True
        elif tf in disk_snap and not disk_snap[tf].empty:
            fresh[tf] = disk_snap[tf].copy()
            _LAST_GOOD_TF[tf] = fresh[tf].copy()
            used_fallback = True

    if len(fresh) == len(tfs):
        return fresh, used_fallback

    return None, True
