"""Binance USD-M perpetual futures data: archive formats, and a holdout-safe loader.

One place for every fact about this data that had to be VERIFIED rather than
assumed (5 October 2026, see docs/FUNDING_PREREG.md):

  - The live API refuses some locations (HTTP 451). Only the public archive at
    data.binance.vision is used.
  - History starts January 2020, not at the contracts' launch in late 2019.
  - Older kline files have NO header row; newer ones do.
  - Funding is stamped at settlement (`calc_time`), which is the END of the
    funding period, checked against Binance's own premium index.
  - Settlement stamps carry a few milliseconds of jitter.
  - The funding interval is a COLUMN. Binance has moved some contracts to 4h
    and 1h funding, so it is never assumed to be 8h.
  - Every archive file has a published SHA-256.

THE HOLDOUT
This dataset has its own split, chosen before any data was examined:
CRYPTO_SPLIT_DATE below. The fetch script does not download anything at or
after it, and `load()` refuses to return it. There is no function here that
returns holdout data, mirroring `DataStore.load()` for the CFD instruments.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

CRYPTO_SPLIT_DATE = "2024-01-01"
FIRST_MONTH = "2020-01"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
ARCHIVE = "https://data.binance.vision/data/futures/um/monthly"
DATA_DIR = Path("data") / "crypto"

KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
              "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]


def to_utc(epoch) -> pd.Series:
    """Epoch integers to tz-aware UTC, detecting the unit from the magnitude.

    Binance archive timestamps are milliseconds (~1.6e12 in 2020). Binance has
    moved some SPOT files to microseconds (~1.6e15); not observed in USD-M
    futures, but detected rather than assumed, because a wrong unit lands the
    data in 1970 or the year 50,000 without an error.
    """
    s = pd.Series(epoch).astype("int64")
    hi = s.max()
    if hi > 10 ** 17:
        unit = "ns"
    elif hi > 10 ** 14:
        unit = "us"
    elif hi > 10 ** 11:
        unit = "ms"
    else:
        unit = "s"
    return pd.to_datetime(s, unit=unit, utc=True)


def read_klines(raw: bytes) -> pd.DataFrame:
    """Parse one kline CSV, with or without a header row."""
    text = raw.decode("utf-8")
    first = text.lstrip()[:1]
    if first.isdigit():
        df = pd.read_csv(io.StringIO(text), header=None, names=KLINE_COLS)
    else:
        df = pd.read_csv(io.StringIO(text))
        missing = [c for c in KLINE_COLS[:6] if c not in df.columns]
        if missing:
            raise ValueError(f"kline file has a header but lacks {missing}")
    return pd.DataFrame({
        "time": to_utc(df["open_time"]),
        "mo": df["open"].astype(float), "mh": df["high"].astype(float),
        "ml": df["low"].astype(float), "mc": df["close"].astype(float),
        "volume": df["volume"].astype(float),
    })


def read_funding(raw: bytes) -> pd.DataFrame:
    """Parse one funding CSV. `calc_time` is the settlement, the END of the period."""
    df = pd.read_csv(io.StringIO(raw.decode("utf-8")))
    need = ("calc_time", "funding_interval_hours", "last_funding_rate")
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise ValueError(f"funding file lacks {missing}; columns were {list(df.columns)}")
    return pd.DataFrame({
        "avail_time": to_utc(df["calc_time"]),
        "interval_h": df["funding_interval_hours"].astype(int),
        "rate": df["last_funding_rate"].astype(float),
    })


def load(symbol: str, kind: str, data_dir: Path | str = DATA_DIR) -> pd.DataFrame:
    """Train+validation data ONLY. kind is '1h' or 'funding'.

    Cuts at CRYPTO_SPLIT_DATE and then asserts nothing at or after it remains,
    so a file that somehow contains holdout rows is trimmed AND the trim is
    checked, rather than trusted.
    """
    if kind not in ("1h", "funding"):
        raise ValueError("kind must be '1h' or 'funding'")
    path = Path(data_dir) / f"{symbol}_{kind}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run: python crypto_fetch.py")
    df = pd.read_parquet(path)
    col = "time" if kind == "1h" else "avail_time"
    cut = pd.Timestamp(CRYPTO_SPLIT_DATE, tz="UTC")
    df = df[df[col] < cut].sort_values(col).reset_index(drop=True)
    assert (df[col] < cut).all(), "holdout rows survived the split; refusing"
    return df
