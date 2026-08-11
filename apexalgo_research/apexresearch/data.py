"""Data layer. Fetch, cache, split.

The holdout is not a slice you can accidentally index into. `load()` returns
train+validation only. Getting holdout data requires `unlock_holdout()`, which
appends to an audit file. Every look is counted, because the number of looks
feeds the deflation maths in metrics.deflated_sharpe.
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

SPLIT_TRAIN = 0.50
SPLIT_VALID = 0.25   # holdout is the remaining 0.25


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
             start: str, end: str, verbose: bool = True) -> dict:
        """Fetch anything missing. Existing files are extended, not refetched."""
        report = {}
        for inst in instruments:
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
                df.to_parquet(p, index=False)
                report[(inst, gran)] = ("ok", len(df))
        return report

    def _prep(self, df: pd.DataFrame, tz: str) -> pd.DataFrame:
        df = df.copy()
        df["tlocal"] = df.time.dt.tz_convert(tz)
        return df.reset_index(drop=True)

    def load(self, instrument: str, gran: str, tz: str | None = None) -> pd.DataFrame:
        """TRAIN + VALIDATION ONLY. The holdout is not in the returned frame."""
        p = self.path(instrument, gran)
        if not p.exists():
            raise FileNotFoundError(f"{p} - run sync() first")
        df = pd.read_parquet(p)
        if tz is None:
            tz = SESSION_TZ[family_of(instrument)][0]
        df = self._prep(df, tz)
        cut = int(len(df) * (SPLIT_TRAIN + SPLIT_VALID))
        return df.iloc[:cut].reset_index(drop=True)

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
        cut = int(len(df) * (SPLIT_TRAIN + SPLIT_VALID))
        with self.audit.open("a") as f:
            f.write(json.dumps({
                "ts": datetime.now(timezone.utc).isoformat(),
                "instrument": instrument, "gran": gran,
                "config_hash": config_hash, "reason": reason,
                "look_number": self.holdout_look_count() + 1,
            }) + "\n")
        return df.iloc[cut:].reset_index(drop=True)
