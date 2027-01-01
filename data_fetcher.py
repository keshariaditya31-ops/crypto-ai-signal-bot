from typing import Dict, List
import numpy as np
import pandas as pd
import requests

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "crypto-ai-signal-bot/1.1"})

_BINANCE_TF = {"3m": "3m", "5m": "5m", "15m": "15m", "1h": "1h"}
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


def _fetch_binance(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    interval = _BINANCE_TF.get(tf, "5m")
    url = "https://api.binance.com/api/v3/klines"
    resp = _SESSION.get(
        url,
        params={"symbol": symbol, "interval": interval, "limit": min(limit, 1000)},
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or not data:
        raise ValueError("empty binance klines")
    rows = [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in data]
    return _normalize_df(rows, "binance", tf)


def _fetch_bybit(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    interval = _BYBIT_TF.get(tf, "5")
    url = "https://api.bybit.com/v5/market/kline"
    resp = _SESSION.get(
        url,
        params={"category": "spot", "symbol": symbol, "interval": interval, "limit": min(limit, 1000)},
        timeout=8,
    )
    resp.raise_for_status()
    payload = resp.json()
    rows_raw = payload.get("result", {}).get("list", [])
    if not rows_raw:
        raise ValueError("empty bybit klines")
    rows_raw = list(reversed(rows_raw))
    rows = [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in rows_raw]
    return _normalize_df(rows, "bybit", tf)


def _fetch_kraken(symbol: str, tf: str, limit: int) -> pd.DataFrame:
    pair = "XBTUSD" if "BTC" in symbol.upper() else symbol.upper()
    interval = _KRAKEN_TF.get(tf, 5)
    source_tag = "kraken_5m_fallback" if tf == "3m" else "kraken"
    url = "https://api.kraken.com/0/public/OHLC"
    resp = _SESSION.get(url, params={"pair": pair, "interval": interval}, timeout=8)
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
    fetchers = (_fetch_binance, _fetch_bybit, _fetch_kraken)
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
    src = df.attrs.get("source", "unknown") if hasattr(df, "attrs") else "unknown"
    tf = df.attrs.get("tf", "unknown") if hasattr(df, "attrs") else "unknown"
    out = df.copy()
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    vol = out["volume"].astype(float)

    out["ema_9"] = close.ewm(span=9, adjust=False).mean()
    out["ema_21"] = close.ewm(span=21, adjust=False).mean()
    out["ema_50"] = close.ewm(span=50, adjust=False).mean()
    out["ema_spread_pct"] = (out["ema_9"] - out["ema_21"]).abs() / close.replace(0, np.nan) * 100.0
    out["ema_spread_pct"] = out["ema_spread_pct"].fillna(0.0)

    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    out["rsi_14"] = (100 - (100 / (1 + rs))).fillna(50.0)

    tr = pd.concat(
        [
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr_14"] = tr.rolling(14).mean().bfill()
    out["vol_ma20"] = vol.rolling(20, min_periods=5).mean().bfill()

    out.attrs["source"] = src
    out.attrs["tf"] = tf
    return out
