import time
from typing import Dict, List
import numpy as np
import pandas as pd
import requests

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "crypto-ai-signal-bot/2.0"})

_DELTA_TF = {"1m": "1m", "3m": "3m", "5m": "5m", "15m": "15m", "1h": "1h"}
_COINDCX_TF = {"1m": "1m", "3m": "5m", "5m": "5m", "15m": "15m", "1h": "1h"}
_BYBIT_TF = {"3m": "3", "5m": "5", "15m": "15", "1h": "60"}
_KRAKEN_TF = {"3m": 5, "5m": 5, "15m": 15, "1h": 60}


def _normalize_df(rows: List[List[float]], source: str, tf: str) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = (
        df.dropna(subset=["timestamp", "open", "high", "low", "close"])
        .drop_duplicates(subset=["timestamp"])
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    df.attrs["source"] = source
    df.attrs["tf"] = tf
    return df


def _fetch_delta_india(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    delta_sym = "BTCUSD" if "BTC" in symbol.upper() else symbol.upper().replace("USDT", "USD")
    resolution = _DELTA_TF.get(tf, "5m")
    tf_sec = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "1h": 3600}.get(resolution, 300)

    end_sec = int(time.time())
    start_sec = end_sec - (limit + 5) * tf_sec

    resp = _SESSION.get(
        "https://cdn.india.deltaex.org/v2/history/candles",
        params={"resolution": resolution, "symbol": delta_sym, "start": start_sec, "end": end_sec},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json().get("result", [])
    if not isinstance(data, list) or not data:
        raise ValueError("empty delta india candles")

    rows = [[int(r["time"]) * 1000, r["open"], r["high"], r["low"], r["close"], r["volume"]] for r in data]
    df = _normalize_df(rows, "delta_india", tf)
    return df.tail(limit).reset_index(drop=True)


def _fetch_coindcx(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    pair = "B-BTC_USDT" if "BTC" in symbol.upper() else f"B-{symbol.upper()}"
    interval = _COINDCX_TF.get(tf, "5m")
    source_tag = "coindcx_5m_fallback" if tf == "3m" else "coindcx"

    resp = _SESSION.get(
        "https://public.coindcx.com/market_data/candles/",
        params={"pair": pair, "interval": interval, "limit": min(limit, 1000)},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data:
        raise ValueError("empty coindcx candles")

    rows = [[r["time"], r["open"], r["high"], r["low"], r["close"], r["volume"]] for r in data]
    return _normalize_df(rows, source_tag, tf)


def _fetch_bybit(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    interval = _BYBIT_TF.get(tf, "5")
    resp = _SESSION.get(
        "https://api.bybit.com/v5/market/kline",
        params={"category": "spot", "symbol": symbol, "interval": interval, "limit": min(limit, 1000)},
        timeout=8,
    )
    resp.raise_for_status()
    rows_raw = resp.json().get("result", {}).get("list", [])
    if not rows_raw:
        raise ValueError("empty bybit klines")
    rows_raw = list(reversed(rows_raw))
    rows = [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in rows_raw]
    return _normalize_df(rows, "bybit", tf)


def _fetch_kraken(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    pair = "XBTUSD" if "BTC" in symbol.upper() else symbol.upper()
    interval = _KRAKEN_TF.get(tf, 5)
    source_tag = "kraken_5m_fallback" if tf == "3m" else "kraken"
    resp = _SESSION.get(
        "https://api.kraken.com/0/public/OHLC",
        params={"pair": pair, "interval": interval},
        timeout=8,
    )
    resp.raise_for_status()
    result = resp.json().get("result", {})
    series = next((v for k, v in result.items() if k != "last" and isinstance(v, list)), None)
    if not series:
        raise ValueError("empty kraken ohlc")
    tail = series[-limit:]
    rows = [[int(r[0]) * 1000, r[1], r[2], r[3], r[4], r[6]] for r in tail]
    return _normalize_df(rows, source_tag, tf)


def fetch_ohlcv(
    symbol: str,
    tf: str,
    limit: int = 300,
    drop_unclosed: bool = True,
) -> pd.DataFrame:
    fetchers = (_fetch_delta_india, _fetch_coindcx, _fetch_bybit, _fetch_kraken)
    last_err = None
    for fn in fetchers:
        try:
            df = fn(symbol, tf, limit)
            if df is not None and not df.empty:
                if drop_unclosed and len(df) > 1:
                    df = df.iloc[:-1].reset_index(drop=True)
                return df
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"All OHLCV providers failed for {symbol} {tf}: {last_err}")


def fetch_multi_tf(
    symbol: str = "BTCUSDT",
    timeframes: List[str] | None = None,
    limit: int = 300,
    drop_unclosed: bool = True,
) -> Dict[str, pd.DataFrame]:
    tfs = timeframes or ["5m", "15m"]
    out: Dict[str, pd.DataFrame] = {}
    for tf in tfs:
        out[tf] = fetch_ohlcv(symbol=symbol, tf=tf, limit=limit, drop_unclosed=drop_unclosed)
    return out


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    src = df
