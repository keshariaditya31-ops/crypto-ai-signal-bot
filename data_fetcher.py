import time
import requests
import pandas as pd

BINANCE_BASE = "https://api.binance.com/api/v3/klines"
BYBIT_BASE = "https://api.bybit.com/v5/market/kline"
KRAKEN_BASE = "https://api.kraken.com/0/public/OHLC"

HEADERS = {"User-Agent": "Mozilla/5.0 (crypto-ai-signal-bot/1.0)"}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)

INTERVAL_MAP_BYBIT = {
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "1h": "60",
}

INTERVAL_MAP_KRAKEN = {
    "1m": 1,
    "3m": 5,  # fallback mapping if Binance & Bybit both fail
    "5m": 5,
    "15m": 15,
    "1h": 60,
}


def fetch_klines_binance(symbol: str = "BTCUSDT", interval: str = "5m", limit: int = 200) -> pd.DataFrame:
    params = {"symbol": symbol.upper(), "interval": interval, "limit": limit}
    resp = SESSION.get(BINANCE_BASE, params=params, timeout=10)
    resp.raise_for_status()
    raw = resp.json()
    if not isinstance(raw, list) or not raw:
        raise ValueError("Binance returned empty klines")

    df = pd.DataFrame(
        raw,
        columns=[
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "quote_volume", "trades", "taker_buy_base",
            "taker_buy_quote", "ignore",
        ],
    )
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df["open_time"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
    return df[["open_time", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def fetch_klines_bybit(symbol: str = "BTCUSDT", interval: str = "5m", limit: int = 200) -> pd.DataFrame:
    bybit_interval = INTERVAL_MAP_BYBIT.get(interval, "5")
    params = {"category": "spot", "symbol": symbol.upper(), "interval": bybit_interval, "limit": limit}
    resp = SESSION.get(BYBIT_BASE, params=params, timeout=10)
    resp.raise_for_status()
    payload = resp.json()

    rows = payload.get("result", {}).get("list", [])
    if not rows:
        raise ValueError("Bybit returned empty klines")

    rows = list(reversed(rows))
    df = pd.DataFrame(rows, columns=["open_time", "open", "high", "low", "close", "volume", "turnover"])
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df["open_time"] = pd.to_datetime(df["open_time"].astype(int), unit="ms", utc=True)
    return df[["open_time", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def fetch_klines_kraken(symbol: str = "BTCUSDT", interval: str = "5m", limit: int = 200) -> pd.DataFrame:
    kraken_interval = INTERVAL_MAP_KRAKEN.get(interval, 5)
    pair = "XBTUSD" if symbol.upper().startswith("BTC") else symbol.upper()
    resp = SESSION.get(
        KRAKEN_BASE,
        params={"pair": pair, "interval": kraken_interval},
        timeout=10,
    )
    resp.raise_for_status()
    result = resp.json().get("result", {})
    rows = next((v for k, v in result.items() if k != "last"), None)
    if not rows:
        raise ValueError("Kraken returned empty klines")

    df = pd.DataFrame(
        rows[-limit:],
        columns=["open_time", "open", "high", "low", "close", "vwap", "volume", "count"],
    )
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df["open_time"] = pd.to_datetime(df["open_time"].astype(int), unit="s", utc=True)
    return df[["open_time", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def fetch_klines(symbol: str = "BTCUSDT", interval: str = "5m", limit: int = 200) -> pd.DataFrame:
    errors = []
    sources = (
        ("binance", fetch_klines_binance),
        ("bybit", fetch_klines_bybit),
    )
    for source_name, fn in sources:
        try:
            df = fn(symbol, interval, limit)
            if df is not None and not df.empty:
                df.attrs["source"] = source_name
                return df
        except Exception as exc:
            errors.append(f"{source_name}: {exc}")

    if interval in INTERVAL_MAP_KRAKEN:
        try:
            df = fetch_klines_kraken(symbol, interval, limit)
            if df is not None and not df.empty:
                df.attrs["source"] = "kraken_5m_fallback" if interval == "3m" else "kraken"
                return df
        except Exception as exc:
            errors.append(f"kraken: {exc}")

    raise RuntimeError(f"All kline sources failed for {symbol} {interval}: " + " | ".join(errors))


def fetch_multi_tf(symbol: str = "BTCUSDT", timeframes=None, limit: int = 200) -> dict:
    if timeframes is None:
        timeframes = ["3m", "5m", "15m"]
    data = {}
    for tf in timeframes:
        data[tf] = fetch_klines(symbol, tf, limit)
        time.sleep(0.15)
    return data


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        raise ValueError("Cannot add indicators to empty DataFrame")

    df = df.copy()
    df["ema9"] = df["close"].ewm(span=9, adjust=False).mean()
    df["ema21"] = df["close"].ewm(span=21, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()

    high_low = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close = (df["low"] - df["close"].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    df["atr14"] = tr.rolling(14).mean()

    delta = df["close"].diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, float("nan"))
    df["rsi14"] = 100 - (100 / (1 + rs))
    return df