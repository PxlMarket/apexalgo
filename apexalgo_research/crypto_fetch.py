"""Fetch Binance USD-M perpetual prices and funding for Phase 3.

Downloads monthly archive files from data.binance.vision for BTCUSDT and
ETHUSDT, January 2020 to the month BEFORE the crypto split date, and writes:

    data/crypto/BTCUSDT_1h.parquet       hourly bars (last-trade prices)
    data/crypto/BTCUSDT_funding.parquet  settlements, stamped when known
    (and the same for ETHUSDT)

What it guarantees:
  - EVERY file is checked against Binance's published SHA-256 before it is
    parsed. A truncated or altered download stops the run.
  - NOTHING at or after the crypto split date is downloaded. The holdout is
    not on disk, so it cannot be looked at by accident.
  - Structure only is reported: row counts, gaps, intervals, timestamps. It
    never combines funding with prices. That is the screen's job, and only
    after docs/FUNDING_PREREG.md is committed.

No account, no key, no token. Uses the public archive, NOT the live API,
which refuses some locations (HTTP 451).

  python crypto_fetch.py
"""
from __future__ import annotations

import hashlib
import io
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.crypto import (ARCHIVE, CRYPTO_SPLIT_DATE, DATA_DIR, FIRST_MONTH,
                                 SYMBOLS, read_funding, read_klines)


def months():
    """FIRST_MONTH up to and including the month BEFORE the split."""
    m = pd.Period(FIRST_MONTH, "M")
    last = pd.Period(CRYPTO_SPLIT_DATE, "M") - 1
    while m <= last:
        yield str(m)
        m += 1


def get(url: str, tries: int = 4) -> bytes:
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 451:
                raise SystemExit(f"HTTP 451 from {url}: this location is refused. "
                                 f"The archive is normally reachable even where the API is not.")
            if e.code == 404:
                raise
            time.sleep(2 * (k + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 * (k + 1))
    raise SystemExit(f"could not fetch {url} after {tries} attempts")


def fetch_verified(url: str) -> bytes:
    """Download a zip and its .CHECKSUM, and refuse on any mismatch."""
    blob = get(url)
    expected = get(url + ".CHECKSUM").decode().split()[0].strip().lower()
    actual = hashlib.sha256(blob).hexdigest()
    if actual != expected:
        raise SystemExit(f"SHA-256 MISMATCH for {url}\n  expected {expected}\n  got      {actual}")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = [n for n in z.namelist() if n.endswith(".csv")]
        if len(names) != 1:
            raise SystemExit(f"{url}: expected one CSV in the zip, found {names}")
        return z.read(names[0])


def check_bars(sym: str, df: pd.DataFrame) -> pd.DataFrame:
    dup = df.time.duplicated(keep=False)
    if dup.any():
        d = df[dup]
        if d.groupby("time")[["mo", "mh", "ml", "mc"]].nunique().max().max() > 1:
            raise SystemExit(f"{sym}: duplicate hours with CONFLICTING prices; refusing to guess")
        df = df.drop_duplicates("time")
    df = df.sort_values("time").reset_index(drop=True)
    bad = ~((df.mh >= df[["mo", "mc"]].max(axis=1)) & (df.ml <= df[["mo", "mc"]].min(axis=1))
            & (df[["mo", "mh", "ml", "mc"]] > 0).all(axis=1))
    if bad.any():
        raise SystemExit(f"{sym}: {int(bad.sum())} bars with impossible OHLC; refusing")
    gaps = df.time.diff().dropna()
    missing = int((gaps / pd.Timedelta(hours=1) - 1).clip(lower=0).sum())
    off_grid = int((df.time.dt.minute != 0).sum() + (df.time.dt.second != 0).sum())
    print(f"  {sym} 1h      {len(df):>6} bars  {df.time.min():%Y-%m-%d} .. {df.time.max():%Y-%m-%d %H:%M}"
          f"   missing hours {missing}  largest gap {gaps.max()}  off-grid {off_grid}")
    return df


def check_funding(sym: str, df: pd.DataFrame) -> pd.DataFrame:
    if df.avail_time.duplicated().any():
        raise SystemExit(f"{sym}: two settlements share a timestamp; refusing to guess")
    df = df.sort_values("avail_time").reset_index(drop=True)
    jitter_ms = (df.avail_time.dt.microsecond // 1000 + df.avail_time.dt.second * 1000).max()
    hours = sorted(df.avail_time.dt.hour.unique())
    iv = df.interval_h.value_counts().sort_index().to_dict()
    spacing = (df.avail_time.diff().dropna().dt.total_seconds() / 3600).round(2).value_counts().sort_index()
    print(f"  {sym} funding {len(df):>6} rows  {df.avail_time.min():%Y-%m-%d} .. "
          f"{df.avail_time.max():%Y-%m-%d %H:%M}   intervals {iv}  UTC hours {hours}  max jitter {jitter_ms} ms")
    print(f"      spacing between settlements (hours: count): {dict(spacing)}")
    return df


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ms = list(months())
    print(f"Fetching {ms[0]} .. {ms[-1]} (stops before the crypto split, {CRYPTO_SPLIT_DATE}).")
    print("Every file is verified against Binance's published SHA-256.\n")
    for sym in SYMBOLS:
        bars, fund = [], []
        for i, m in enumerate(ms, 1):
            bars.append(read_klines(fetch_verified(f"{ARCHIVE}/klines/{sym}/1h/{sym}-1h-{m}.zip")))
            fund.append(read_funding(fetch_verified(f"{ARCHIVE}/fundingRate/{sym}/{sym}-fundingRate-{m}.zip")))
            print(f"  {sym}: {i}/{len(ms)} months verified", end="\r", flush=True)
        print(" " * 50, end="\r")
        b = check_bars(sym, pd.concat(bars, ignore_index=True))
        f = check_funding(sym, pd.concat(fund, ignore_index=True))
        cut = pd.Timestamp(CRYPTO_SPLIT_DATE, tz="UTC")
        if (b.time >= cut).any() or (f.avail_time >= cut).any():
            raise SystemExit("holdout rows present in what was fetched; refusing to save")
        b.to_parquet(DATA_DIR / f"{sym}_1h.parquet", index=False)
        f.to_parquet(DATA_DIR / f"{sym}_funding.parquet", index=False)
    print(f"\nwrote {DATA_DIR}/  (nothing at or after {CRYPTO_SPLIT_DATE} was downloaded)")
    print("Nothing here combines funding with prices. Run funding_screen.py next,")
    print("AFTER docs/FUNDING_PREREG.md is committed.")


if __name__ == "__main__":
    main()
