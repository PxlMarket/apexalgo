"""Measure Binance USD-M perpetual spreads from the public archive. Costs only.

Why this exists: the funnel refuses ESTIMATED execution costs, and nothing
crypto has ever been traded here, so the spread had to be MEASURED before any
costed trading rule could pass. Results are recorded in docs/CRYPTO_COSTS.md.

Two measurements:

  validate  One day where both quote data (bookTicker, from May 2023 only) and
            trade data exist. Compares the true quoted spread with a trade-based
            estimate. On 15 June 2023 they matched exactly: BTC median 0.040 bp,
            ETH 0.061 bp. Downloads ~200-230 MB per symbol and streams it.

  days      The trade-based estimate on chosen days, for 2020 to April 2023
            where no quote data exists: consecutive aggregated trades on
            OPPOSITE sides within 100 ms; a taker buy fills at the ask and a
            taker sell at the bid, so buy minus sell estimates the spread.

KNOWN LIMIT, stated rather than hidden: the validation day was calm and the
spread was one tick 99.9% of the time, so only the estimator's MIDDLE has been
checked against truth. On fast days, price moves inside 100 ms inflate the
upper tail, so crash-day tails probably OVERSTATE the spread. That errs towards
higher cost, which is the safe direction.

Every file is verified against Binance's published SHA-256, read straight from
the zip, and deleted afterwards. No account, no key. Touches no funding data
and no forward returns, so it is not a trial.

  python crypto_spread.py validate
  python crypto_spread.py days BTCUSDT 2020-03-12 2021-05-19
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ARCHIVE = "https://data.binance.vision/data/futures/um/daily"
WINDOW_MS = 100
TRADE_HOURS = (1, 9, 17)          # close of the first bar decided after each settlement
VALIDATE_DAY = "2023-06-15"
CRYPTO_SPLIT_DATE = "2024-01-01"


def fetch(kind: str, symbol: str, day: str, folder: Path) -> Path:
    if day >= CRYPTO_SPLIT_DATE:
        raise SystemExit(f"{day} is in the crypto holdout; refusing to download it")
    name = f"{symbol}-{kind}-{day}.zip"
    url = f"{ARCHIVE}/{kind}/{symbol}/{name}"
    dest = folder / name
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            h.update(chunk)
            f.write(chunk)
    with urllib.request.urlopen(url + ".CHECKSUM", timeout=60) as r:
        expected = r.read().decode().split()[0].strip().lower()
    if h.hexdigest() != expected:
        dest.unlink(missing_ok=True)
        raise SystemExit(f"SHA-256 MISMATCH for {name}; refusing to use it")
    return dest


def open_csv(zpath: Path):
    z = zipfile.ZipFile(zpath)
    names = [n for n in z.namelist() if n.endswith(".csv")]
    if len(names) != 1:
        raise SystemExit(f"{zpath.name}: expected one CSV, found {names}")
    return z.open(names[0])


def in_windows(ms: np.ndarray) -> np.ndarray:
    t = pd.to_datetime(ms, unit="ms", utc=True)
    m = np.asarray(t.hour * 60 + t.minute)
    return np.isin(m, [h * 60 + d for h in TRADE_HOURS for d in (-1, 0)])


def trade_based(zpath: Path) -> tuple[np.ndarray, np.ndarray, int]:
    """Spread estimate (bp) and its timestamps, from an aggTrades zip.

    Older files have no header row and newer ones do; detected, not assumed.
    """
    with open_csv(zpath) as f:
        t = pd.read_csv(f, header=None, low_memory=False)
    if not str(t.iat[0, 0]).isdigit():
        t = t.iloc[1:]
    p = t[1].astype(float).to_numpy()
    ms = t[5].astype("int64").to_numpy()
    buy = ~t[6].astype(str).str.lower().eq("true").to_numpy()
    o = np.argsort(ms, kind="stable")
    p, ms, buy = p[o], ms[o], buy[o]
    i = np.nonzero((buy[1:] != buy[:-1]) & ((ms[1:] - ms[:-1]) <= WINDOW_MS))[0]
    bpx = np.where(buy[i + 1], p[i + 1], p[i])
    spx = np.where(buy[i + 1], p[i], p[i + 1])
    return (bpx - spx) / ((bpx + spx) / 2) * 1e4, ms[i + 1], len(t)


def quoted(zpath: Path) -> tuple[np.ndarray, np.ndarray]:
    """True quoted spread (bp): the last quote in each second, streamed in chunks."""
    last = []
    with open_csv(zpath) as f:
        for ch in pd.read_csv(f, usecols=["best_bid_price", "best_ask_price", "transaction_time"],
                              chunksize=5_000_000):
            ch = ch[(ch.best_ask_price > ch.best_bid_price) & (ch.best_bid_price > 0)]
            ch = ch.assign(sec=ch.transaction_time // 1000)
            last.append(ch.groupby("sec").tail(1))
    q = pd.concat(last).drop_duplicates("sec", keep="last")
    mid = (q.best_ask_price + q.best_bid_price) / 2
    return ((q.best_ask_price - q.best_bid_price) / mid * 1e4).to_numpy(), (q.sec * 1000).to_numpy()


def summ(x) -> str:
    x = np.asarray(x, dtype=float)
    return (f"n {len(x):>8,}  median {np.median(x):.3f} bp  p90 {np.percentile(x, 90):.3f}  "
            f"p99 {np.percentile(x, 99):.3f}")


def cmd_validate():
    print(f"Validating the trade-based estimator against quoted spreads, {VALIDATE_DAY}.\n")
    with tempfile.TemporaryDirectory() as d:
        for sym in ("BTCUSDT", "ETHUSDT"):
            qz = fetch("bookTicker", sym, VALIDATE_DAY, Path(d))
            qbp, qms = quoted(qz)
            qz.unlink()
            tz = fetch("aggTrades", sym, VALIDATE_DAY, Path(d))
            tbp, tms, _ = trade_based(tz)
            tz.unlink()
            print(f"{sym}")
            print(f"  quoted (truth), all day       {summ(qbp)}")
            print(f"  quoted, trading windows       {summ(qbp[in_windows(qms)])}")
            print(f"  trade-based, all day          {summ(tbp)}")
            print(f"  trade-based, trading windows  {summ(tbp[in_windows(tms)])}")
            ok = np.isclose(np.median(qbp), np.median(tbp), rtol=0.05)
            print(f"  medians agree within 5%: {'YES' if ok else 'NO, do not use the estimator'}\n")


def cmd_days(symbol: str, days: list[str]):
    print(f"{symbol}: trade-based spread, half of it is the cost paid per side\n")
    print(f"{'day':<12}{'pairs':>10}{'median':>9}{'p90':>9}{'window median':>15}{'half (per side)':>17}")
    with tempfile.TemporaryDirectory() as d:
        for day in days:
            z = fetch("aggTrades", symbol, day, Path(d))
            bp, ms, _ = trade_based(z)
            z.unlink()
            w = in_windows(ms)
            wm = float(np.median(bp[w])) if w.any() else float("nan")
            print(f"{day:<12}{len(bp):>10,}{np.median(bp):>9.3f}{np.percentile(bp, 90):>9.3f}"
                  f"{wm:>15.3f}{wm / 2:>17.3f}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["validate"]:
        cmd_validate()
    elif a[:1] == ["days"] and len(a) >= 3:
        cmd_days(a[1], a[2:])
    else:
        raise SystemExit(__doc__)
