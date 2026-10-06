"""Phase 3: the pre-registered funding-rate test. Exactly that, nothing else.

Every choice here is fixed by docs/FUNDING_PREREG.md, committed before this
ran on real data. In short:

  feature   the funding rate just settled, z-scored over the TRAILING 90 days
            of settlements (min 180); a window with zero spread gives MISSING,
            not infinity, because funding is often pinned at the 0.01% baseline
  target    log return from the first hourly bar decided after a settlement to
            the first one decided after the NEXT settlement
  test      Spearman IC per instrument, two-sided, Bonferroni over two at a
            family-wise 10%: |IC x sqrt(n-1)| > 1.96
  gate      clears under the primary availability AND +1 hour with the same
            sign, AND leak_check() does not flag it

Not computed, deliberately: other horizons, raw funding, other windows, other
coins, open interest, extreme buckets. Each is a new hypothesis.

Train and validation only. Data comes through apexresearch.crypto.load(),
which cannot return anything at or after CRYPTO_SPLIT_DATE, and the holdout
was never downloaded. Writes nothing.

  python crypto_fetch.py    (once)
  python funding_screen.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as st

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.crypto import CRYPTO_SPLIT_DATE, SYMBOLS, load
from apexresearch.features import bar_length, leak_check

WINDOW, MIN_PERIODS = "90D", 180
ZERO_SPREAD = 1e-10          # funding ~1e-4; any genuine spread is far above this
FAMILY_ALPHA = 0.10
ROBUST_LATENCY = pd.Timedelta(hours=1)
Z_CRIT = float(st.norm.ppf(1 - FAMILY_ALPHA / (2 * len(SYMBOLS))))   # 1.96


def trailing_z(f: pd.DataFrame) -> np.ndarray:
    """z over the trailing 90 days of settlements, inclusive. Backwards only.

    rolling() on a time index looks back over (t - 90 days, t], so no value
    ever sees a later settlement. Where the window's standard deviation is
    effectively zero (a long stretch pinned at the baseline rate), z is NaN
    rather than an enormous number produced by dividing by floating-point dust.
    """
    s = pd.Series(f["rate"].to_numpy(), index=pd.DatetimeIndex(f["avail_time"]))
    r = s.rolling(WINDOW, min_periods=MIN_PERIODS)
    sd = r.std(ddof=1)
    z = (s - r.mean()) / sd
    z[(sd.abs() <= ZERO_SPREAD) | ~np.isfinite(z)] = np.nan
    return z.to_numpy()


def per_settlement(frame: pd.DataFrame, f: pd.DataFrame, avail_col: str = "avail_time",
                   latency: pd.Timedelta = pd.Timedelta(0)) -> pd.DataFrame:
    """One non-overlapping (z, forward return) pair per settlement.

    Entry: the first bar whose DECISION time (open + bar length) is strictly
    after availability, the rule features.attach() enforces. Exit: the entry
    bar of the next settlement.
    """
    bar = bar_length(frame)
    ns = "datetime64[ns, UTC]"
    decide = (frame["time"].dt.tz_convert("UTC").astype(ns) + bar).to_numpy()
    close = frame["mc"].to_numpy(dtype=float)
    eff = (pd.to_datetime(f[avail_col], utc=True).astype(ns) + latency).to_numpy()
    idx = np.searchsorted(decide, eff, side="right")
    n = len(frame)
    out = pd.DataFrame({"z": f["z"].to_numpy()[:-1], "entry": idx[:-1], "exit": idx[1:]})
    ok = (out.entry < n) & (out.exit < n) & (out.exit > out.entry) & np.isfinite(out.z)
    out = out[ok].copy()
    out["fwd"] = np.log(close[out.exit.to_numpy()] / close[out.entry.to_numpy()])
    return out.reset_index(drop=True)


def ic_test(pairs: pd.DataFrame) -> dict:
    n = len(pairs)
    if n < 30:
        return {"n": n, "ic": np.nan, "z": np.nan, "mde": np.nan}
    ic = float(pairs["z"].rank().corr(pairs["fwd"].rank()))
    return {"n": n, "ic": ic, "z": ic * np.sqrt(n - 1), "mde": Z_CRIT / np.sqrt(n)}


def screen(frame: pd.DataFrame, funding: pd.DataFrame, symbol: str,
           avail_col: str = "avail_time") -> dict:
    f = funding.sort_values(avail_col).reset_index(drop=True).copy()
    if f[avail_col].duplicated().any():
        raise ValueError(f"{symbol}: two settlements share an instant; refusing to guess")
    # Built directly, NOT by renaming avail_col onto "avail_time": a frame that
    # already has an avail_time column would end up with two of them. Found by
    # the leak control, which passes a deliberately mis-stamped second column.
    f["z"] = trailing_z(pd.DataFrame({"avail_time": f[avail_col].to_numpy(),
                                      "rate": f["rate"].to_numpy()}))
    prim = ic_test(per_settlement(frame, f, avail_col))
    rob = ic_test(per_settlement(frame, f, avail_col, ROBUST_LATENCY))
    pairs = per_settlement(frame, f, avail_col)
    horizon = int(np.median(pairs.exit - pairs.entry)) if len(pairs) else 1
    feat = f[[avail_col, "z"]].dropna().rename(columns={avail_col: "avail_time", "z": "value"})
    lk = leak_check(frame, feat, horizon=max(horizon, 1))
    g1 = bool(np.isfinite(prim["z"]) and abs(prim["z"]) > Z_CRIT)
    g2 = bool(np.isfinite(rob["z"]) and abs(rob["z"]) > Z_CRIT
              and np.sign(rob["ic"]) == np.sign(prim["ic"]))
    g3 = not lk["suspect_leak"]
    return {"symbol": symbol, "primary": prim, "robust": rob, "leak": lk,
            "pinned": int(np.isnan(f["z"]).sum()), "horizon_bars": horizon,
            "gate": {"primary": g1, "robust": g2, "no_leak": g3},
            "passes": bool(g1 and g2 and g3)}


def main():
    print(f"Pre-registered test, docs/FUNDING_PREREG.md. Train+validation only "
          f"(crypto split {CRYPTO_SPLIT_DATE}; the holdout was never downloaded).")
    print(f"Bonferroni over {len(SYMBOLS)} instruments, family-wise {FAMILY_ALPHA:.0%}: "
          f"|z| must exceed {Z_CRIT:.2f}\n")
    results = [screen(load(s, "1h"), load(s, "funding"), s) for s in SYMBOLS]

    print("POWER, stated before the result: smallest detectable |IC| per instrument")
    for r in results:
        print(f"  {r['symbol']:<9} n = {r['primary']['n']:>5} settlements   "
              f"smallest detectable |IC| = {r['primary']['mde']:.3f}   "
              f"(settlements with no z, warm-up or pinned: {r['pinned']})")
    print()
    print(f"{'symbol':<9}{'rule':<10}{'n':>6}{'IC':>9}{'z':>8}   clears {Z_CRIT:.2f}?")
    print("-" * 56)
    for r in results:
        for lab, key in (("primary", "primary"), ("+1 hour", "robust")):
            x = r[key]
            ok = np.isfinite(x["z"]) and abs(x["z"]) > Z_CRIT
            print(f"{r['symbol']:<9}{lab:<10}{x['n']:>6}{x['ic']:>+9.4f}{x['z']:>+8.2f}"
                  f"   {'YES' if ok else 'no'}")
    print("\nleak_check (a real edge decays gradually with delay, a leak collapses):")
    for r in results:
        lk = r["leak"]
        print(f"  {r['symbol']:<9} IC0 {lk['ic0']:+.4f}  later-delay mean {lk['ic_late_mean']:+.4f}"
              f"  ratio {lk['ratio']:+.2f}  suspect={lk['suspect_leak']}")
    print("\nGATE (all three must hold, per the pre-registration)")
    for r in results:
        g = r["gate"]
        v = "PROCEEDS toward Phase 4" if r["passes"] else "CLOSES"
        print(f"  {r['symbol']:<9} primary {'Y' if g['primary'] else 'n'}  "
              f"+1 hour {'Y' if g['robust'] else 'n'}  no leak {'Y' if g['no_leak'] else 'n'}   -> {v}")
    if not any(r["passes"] for r in results):
        print("\nVERDICT: no funding effect detectable on either instrument at this power.")
        print("  Phase 3 closes as pre-registered. Any variation is a NEW hypothesis.")
    else:
        print("\nVERDICT: at least one instrument passes all three gates. A CANDIDATE, not a")
        print("  strategy. Before any campaign it must survive controlling for the previous")
        print("  interval's own return (pre-registered requirement), then costs, then one")
        print("  look at a holdout that has not yet been downloaded.")
    print("\nTrials: 4 real-data evaluations. PRIOR_TRIALS 178 -> 182 before any campaign.")


if __name__ == "__main__":
    main()
