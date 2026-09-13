"""Data layer. Fetch, cache, split.

The holdout is not a slice you can accidentally index into. `load()` returns
train+validation only. Getting holdout data requires `unlock_holdout()`, which
appends to an audit file. Every look is counted, because the number of looks
feeds the deflation maths in metrics.deflated_sharpe.

THE SPLIT IS BY DATE, NOT BY ROW COUNT. It used to be `int(len(df) * 0.75)`,
which is fine for one instrument and wrong for a pool. Instruments have
different amounts of history (real index quotes start 2012, US2000 2014, FX
2005), so a fractional cut puts each instrument's boundary on a DIFFERENT
CALENDAR DATE. Pooled, that means one instrument contributing 2023 to training
while another treats 2023 as holdout, and an IS/OOS comparison that does not
mean anything. A fixed date is the same boundary for everything.

EARLY INDEX HISTORY IS SYNTHETIC. Oanda backfilled index CFDs from an index
feed before it carried real quotes, so bid == ask == mid and the spread is zero.
Backtesting on it gives free fills. `DATA_START` is per instrument for that
reason, and `assert_real_quotes()` turns the problem into a loud failure instead
of a silent one.

The boundary was measured twice. On 12 September 2026 by sampling zero-spread
share per era, which put it at 2012-01-03. That was WRONG: the sample of 2000
candles per era could not see an eight-week block inside a fourteen-year file.
On 13 September 2026 the full files were scanned instead, and NAS100, SPX500 and
US30 each carry a backfilled block running 2012-01-03 to 2012-02-28 (951 H1 bars
and 3,683-3,684 M15 bars, byte-identical boundaries across all three, median
volume 55 against 786 on real bars). Real quotes begin 2012-02-29.

Two isolated zero-spread M15 bars survive past that boundary, 2012-06-06 08:15
and 2012-09-20 07:15 UTC, both outside every cash session used here. Two bars in
341,000 is 0.0006%, far under max_zero_pct, and they are deliberately LEFT IN
PLACE: stripping individual rows would break the bar sequence that every rolling
indicator depends on.

US2000 (from 2014-01-02) and XAU (from 2006-03-20) scan completely clean.
See zero_spread_probe.py and docs/BACKTEST_LOG.md.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

from .engine import InstrumentSpec

# Everything strictly BEFORE this date is train+validation. Everything from it
# onward is holdout. One boundary, every instrument, no exceptions.
SPLIT_DATE = "2022-01-01"

# Within train+validation, the train/validation boundary for anything that needs
# one. Kept as a fraction of the pre-SPLIT_DATE range because it is only used
# for walk-forward windowing, which is per-instrument by nature.
SPLIT_TRAIN_FRAC = 0.667

# Legacy fractional split. Kept so pre-September-2026 runs stay reproducible.
# Do not use it for new work.
SPLIT_TRAIN = 0.50
SPLIT_VALID = 0.25


# --------------------------------------------------------------------------
# Universe. Derived from the account's own /instruments response.
# Anything with minimumTradeSize 1 is excluded: at a ~£2k balance one unit
# buys a stop of ~15-20 points, so nothing is tradeable there. See notes.
# --------------------------------------------------------------------------
FAMILIES = {
    "us_index":   ["NAS100_USD", "SPX500_USD", "US30_USD", "US2000_USD"],
    "eu_index":   ["DE30_EUR", "FR40_EUR", "EU50_EUR", "UK100_GBP",
                   "ESPIX_EUR", "NL25_EUR", "CH20_CHF"],
    "apac_index": ["JP225_USD", "AU200_AUD", "HK33_HKD", "CN50_USD",
                   "SG30_SGD", "CHINAH_HKD"],
    "metals":     ["XAU_USD"],
}
UNIVERSE = [i for v in FAMILIES.values() for i in v]

# First date at which Oanda holds REAL bid/ask quotes, per instrument. Earlier
# candles exist but are backfilled mid prices with a zero spread. Verified by
# sampling the zero-spread share of 2000 candles per era.
DATA_START = {
    # Scanned in full 13 Sep 2026. The US index feed switches from backfill to
    # real quotes on 2012-02-29; 2012-01-03 was a sampling artefact.
    "NAS100_USD": "2012-02-29T00:00:00Z", "SPX500_USD": "2012-02-29T00:00:00Z",
    "US30_USD":   "2012-02-29T00:00:00Z", "US2000_USD": "2014-01-02T00:00:00Z",
    # DE30 and JP225 have NOT been scanned. They almost certainly share the US
    # feed's boundary but nobody has checked, so they keep the strict default
    # and will trip assert_real_quotes until someone runs the probe on them.
    "DE30_EUR":   "2012-01-03T00:00:00Z", "JP225_USD":  "2012-01-03T00:00:00Z",
    "XAU_USD":    "2006-03-20T00:00:00Z",
}
# Unverified instruments: be strict. Deliberately left at 2012-01-03, which is
# now KNOWN to be too early for the US index feed. That is the point: a new
# instrument trips the check and gets probed rather than quietly trusted.
DATA_START_DEFAULT = "2012-01-03T00:00:00Z"


def start_for(instrument: str) -> str:
    """Earliest date with real quotes. Unverified instruments get the strict
    default; run the era probe and add them here before trusting anything
    earlier."""
    return DATA_START.get(instrument, DATA_START_DEFAULT)


def assert_real_quotes(df: pd.DataFrame, instrument: str, max_zero_pct: float = 0.5) -> dict:
    """Loud failure on backfilled data. A zero or negative bid/ask spread means
    the candle was reconstructed from an index feed, not quoted, and any fill
    priced off it is free."""
    sp = df["ac"] - df["bc"]
    zero_pct = float((sp <= 0).mean() * 100)
    info = {"instrument": instrument, "zero_spread_pct": round(zero_pct, 3),
            "distinct_spreads": int(sp.round(6).nunique()),
            "median_spread": float(sp.median()), "rows": len(df)}
    if zero_pct > max_zero_pct:
        raise RuntimeError(
            f"{instrument}: {zero_pct:.1f}% of candles have a zero/negative spread. "
            f"That is backfilled synthetic data, not real quotes. Check DATA_START "
            f"(currently {start_for(instrument)}).")
    return info

# Session opens in the instrument's own local market time, for session strategies.
SESSION_TZ = {
    "us_index": ("America/New_York", 9, 30, 16, 0),
    "eu_index": ("Europe/London", 8, 0, 16, 30),
    "apac_index": ("Asia/Tokyo", 9, 0, 15, 0),
    "metals": ("America/New_York", 9, 30, 16, 0),
}


def family_of(instrument: str) -> str:
    for fam, insts in FAMILIES.items():
        if instrument in insts:
            return fam
    return "other"


# --------------------------------------------------------------------------
# Execution cost specs
# --------------------------------------------------------------------------
# Slippage beyond the stop price, in the instrument's own price units.
# MEASURED for the five that have live/backtested history. The rest are
# ESTIMATES and any result on them is flagged `costs_estimated=True`.
STOP_SLIPPAGE = {
    "XAU_USD": 0.30, "SPX500_USD": 1.0, "NAS100_USD": 4.0,
    "US30_USD": 3.0, "US2000_USD": 0.6,
}
SLIPPAGE_MEASURED = set(STOP_SLIPPAGE)

FIN_PER_UNIT_NIGHT = {
    "XAU_USD": -0.25, "SPX500_USD": -0.85, "NAS100_USD": -3.4,
    "US30_USD": -2.5, "US2000_USD": -0.4,
}
UNIT_CAP = {"XAU_USD": 50, "SPX500_USD": 100, "NAS100_USD": 100,
            "US30_USD": 100, "US2000_USD": 200}


def estimate_slippage(df: pd.DataFrame, mult: float = 1.5) -> float:
    """Fallback for instruments without a measured constant: 1.5x the median
    bid/ask spread. Deliberately crude and deliberately conservative. Results
    using this are flagged, never treated as equal to measured ones."""
    spread = (df["ao"] - df["bo"]).median()
    return round(float(spread * mult), 6)


def spec_for(instrument: str, df: pd.DataFrame | None = None,
             fx_gain: float = 1 / 1.27, fx_loss: float = 1 / 1.27) -> tuple[InstrumentSpec, bool]:
    """Returns (spec, costs_estimated)."""
    est = instrument not in SLIPPAGE_MEASURED
    if not est:
        slip = STOP_SLIPPAGE[instrument]
        fin = FIN_PER_UNIT_NIGHT[instrument]
    else:
        if df is None:
            raise ValueError(f"no measured costs for {instrument} and no data to estimate from")
        slip = estimate_slippage(df)
        # crude: financing scales with notional, so scale off a known instrument
        px = float(df["mc"].median())
        fin = -round(px * 0.06 / 365.0, 4)     # ~6%/yr carry, conservative
    return InstrumentSpec(instrument, slip, fin, fx_gain=fx_gain, fx_loss=fx_loss), est


# --------------------------------------------------------------------------
# Fetch
# --------------------------------------------------------------------------
def fetch_oanda(token: str, env: str, instrument: str, gran: str,
                start_iso: str, end_iso: str, sleep: float = 0.12,
                verbose: bool = True) -> pd.DataFrame:
    host = "api-fxpractice.oanda.com" if env == "practice" else "api-fxtrade.oanda.com"
    url = f"https://{host}/v3/instruments/{instrument}/candles"
    hdr = {"Authorization": f"Bearer {token}"}
    rows, frm, page = [], start_iso, 0
    while True:
        p = {"price": "BAM", "granularity": gran, "from": frm, "count": 5000,
             "includeFirst": "true" if not rows else "false"}
        for attempt in range(5):
            try:
                r = requests.get(url, headers=hdr, params=p, timeout=45)
                if r.status_code == 429:
                    time.sleep(2 ** attempt)
                    continue
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)
        candles = r.json().get("candles", [])
        if not candles:
            break
        for c in candles:
            if not c.get("complete"):
                continue
            rows.append({
                "time": c["time"][:19], "volume": c.get("volume", 0),
                "bo": float(c["bid"]["o"]), "bh": float(c["bid"]["h"]),
                "bl": float(c["bid"]["l"]), "bc": float(c["bid"]["c"]),
                "ao": float(c["ask"]["o"]), "ah": float(c["ask"]["h"]),
                "al": float(c["ask"]["l"]), "ac": float(c["ask"]["c"]),
                "mo": float(c["mid"]["o"]), "mh": float(c["mid"]["h"]),
                "ml": float(c["mid"]["l"]), "mc": float(c["mid"]["c"])})
        page += 1
        if verbose and page % 10 == 0:
            print(f"    {instrument} {gran}: {len(rows)} candles...", flush=True)
        last = candles[-1]["time"]
        if last[:19] >= end_iso[:19] or len(candles) < 2:
            break
        frm = last
        time.sleep(sleep)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).drop_duplicates("time").reset_index(drop=True)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    df = df[(df.time >= start_iso) & (df.time <= end_iso)].reset_index(drop=True)
    return df


# --------------------------------------------------------------------------
# Cache + splits
# --------------------------------------------------------------------------
class DataStore:
    def __init__(self, root: str | Path = "data"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.audit = self.root / "holdout_audit.jsonl"

    def path(self, instrument: str, gran: str) -> Path:
        return self.root / f"{instrument}_{gran}.parquet"

    def sync(self, token: str, env: str, instruments: Iterable[str], grans: Iterable[str],
             start: str | None, end: str, verbose: bool = True,
             check_quotes: bool = True) -> dict:
        """Fetch anything missing. Existing files are extended, not refetched.

        start=None uses each instrument's own verified real-quote start date,
        which is what you want: a single global start would pull synthetic
        backfill for whichever instrument has the shortest real history."""
        report = {}
        requested_start = start
        for inst in instruments:
            start = requested_start or start_for(inst)
            for gran in grans:
                p = self.path(inst, gran)
                old = None
                if p.exists():
                    old = pd.read_parquet(p)
                    if old.time.min() > pd.Timestamp(start):
                        if verbose:
                            print(f"  {inst} {gran}: file starts {old.time.min().date()}, "
                                  f"asked for {start[:10]} - refetching in full")
                        old = None
                    else:
                        # A cached file can also start EARLIER than the verified
                        # real-quote date, which happened when DATA_START moved
                        # from 2012-01-03 to 2012-02-29 on 13 Sep 2026. The
                        # check above only caught files that start too LATE, so
                        # the stale synthetic prefix survived every resync and
                        # the file failed assert_real_quotes forever. Trimming a
                        # contiguous prefix is safe: it is the same operation as
                        # having fetched from the later date in the first place,
                        # and unlike dropping interior rows it leaves the bar
                        # sequence intact for rolling indicators.
                        pre = int((old.time < pd.Timestamp(start)).sum())
                        if pre:
                            if verbose:
                                print(f"  {inst} {gran}: dropping {pre:,} cached bars "
                                      f"before the verified start {start[:10]}")
                            old = old[old.time >= pd.Timestamp(start)].reset_index(drop=True)
                            if old.empty:
                                old = None
                if old is not None:
                    last = old.time.max()
                    frm = (last + pd.Timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    if frm >= end:
                        report[(inst, gran)] = ("cached", len(old))
                        continue
                    if verbose:
                        print(f"  extending {inst} {gran} from {frm}", flush=True)
                    new = fetch_oanda(token, env, inst, gran, frm, end, verbose=verbose)
                    df = (pd.concat([old, new]).drop_duplicates("time")
                          .sort_values("time").reset_index(drop=True)) if len(new) else old
                else:
                    if verbose:
                        print(f"  fetching {inst} {gran} {start[:10]}..{end[:10]}", flush=True)
                    df = fetch_oanda(token, env, inst, gran, start, end, verbose=verbose)
                    if df.empty:
                        report[(inst, gran)] = ("EMPTY", 0)
                        continue
                # Write BEFORE checking. A failed quote check used to raise out
                # of the whole sync, discarding the fetched candles AND killing
                # every instrument later in the loop. load() refuses synthetic
                # data anyway, so keeping the file on disk costs nothing.
                df.to_parquet(p, index=False)
                if check_quotes and len(df):
                    try:
                        assert_real_quotes(df, inst)
                    except RuntimeError as e:
                        if verbose:
                            print(f"  !! {inst} {gran}: {e}")
                        report[(inst, gran)] = ("SYNTHETIC", len(df))
                        continue
                report[(inst, gran)] = ("ok", len(df))
        return report

    def _prep(self, df: pd.DataFrame, tz: str) -> pd.DataFrame:
        df = df.copy()
        df["tlocal"] = df.time.dt.tz_convert(tz)
        return df.reset_index(drop=True)

    def load(self, instrument: str, gran: str, tz: str | None = None,
             check_quotes: bool = True) -> pd.DataFrame:
        """TRAIN + VALIDATION ONLY: everything strictly before SPLIT_DATE.

        The holdout is not in the returned frame and cannot be reached by
        indexing past the end of it."""
        p = self.path(instrument, gran)
        if not p.exists():
            raise FileNotFoundError(f"{p} - run sync() first")
        df = pd.read_parquet(p)
        if tz is None:
            tz = SESSION_TZ[family_of(instrument)][0]
        df = self._prep(df, tz)
        if check_quotes and len(df):
            assert_real_quotes(df, instrument)
        cut = pd.Timestamp(SPLIT_DATE, tz="UTC")
        out = df[df.time < cut].reset_index(drop=True)
        if out.empty:
            raise ValueError(f"{instrument} {gran}: nothing before {SPLIT_DATE}. "
                             f"File starts {df.time.min()}.")
        return out

    def walk_windows(self, df: pd.DataFrame, n: int = 6):
        """Yields (fit, test) pairs. Params chosen on window w, judged on w+1."""
        size = len(df) // (n + 1)
        for w in range(n):
            fit = df.iloc[w * size:(w + 1) * size].reset_index(drop=True)
            test = df.iloc[(w + 1) * size:(w + 2) * size].reset_index(drop=True)
            if len(fit) and len(test):
                yield fit, test

    # ---------------- holdout ----------------
    def holdout_look_count(self) -> int:
        if not self.audit.exists():
            return 0
        return sum(1 for _ in self.audit.open())

    def unlock_holdout(self, instrument: str, gran: str, config_hash: str,
                       reason: str, tz: str | None = None) -> pd.DataFrame:
        """Returns the holdout slice AND permanently records that you looked.

        This is deliberately awkward. Every call raises the statistical bar for
        every strategy in the project. If you are calling this in a loop, stop.
        """
        p = self.path(instrument, gran)
        df = pd.read_parquet(p)
        if tz is None:
            tz = SESSION_TZ[family_of(instrument)][0]
        df = self._prep(df, tz)
        cut = pd.Timestamp(SPLIT_DATE, tz="UTC")
        with self.audit.open("a") as f:
            f.write(json.dumps({
                "ts": datetime.now(timezone.utc).isoformat(),
                "instrument": instrument, "gran": gran,
                "config_hash": config_hash, "reason": reason,
                "split_date": SPLIT_DATE,
                "look_number": self.holdout_look_count() + 1,
            }) + "\n")
        return df[df.time >= cut].reset_index(drop=True)
