"""Phase 2: the pre-registered COT positioning test. Exactly that, nothing else.

Every choice in this file is fixed by docs/COT_PREREG.md, which was committed
before this ran on real prices. Read that first. In short:

  feature   net speculator positioning as a share of open interest, z-scored
            over the TRAILING 156 reports (min 104), never the full sample
  target    log return from the first H1 bar decided after a report becomes
            available, to the first one decided after the NEXT report does
  test      Spearman IC per instrument, two-sided, Bonferroni over three
            instruments at a family-wise 10%: |IC x sqrt(n-1)| > 2.13
  gate      must clear under the primary availability AND under +3 days, with
            the same sign, AND leak_check() must not flag it

What it deliberately does NOT compute: extremes tables, other horizons, other
windows, the commercial-trader version. Each would be a further look at the
same data. Any of them is a new hypothesis needing its own pre-registration.

Train and validation only. Prices come through store.load(), which cannot
return holdout data, and COT rows are cut at SPLIT_DATE as well. Writes nothing.

  python cot_fetch.py      (once)
  python cot_screen.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as st

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, SPLIT_DATE
from apexresearch.features import bar_length, leak_check

INSTRUMENTS = ["NAS100_USD", "SPX500_USD", "XAU_USD"]
WINDOW, MIN_PERIODS = 156, 104
FAMILY_ALPHA = 0.10
ROBUST_LATENCY = pd.Timedelta(days=3)
Z_CRIT = float(st.norm.ppf(1 - FAMILY_ALPHA / (2 * len(INSTRUMENTS))))   # 2.128


def trailing_z(x: pd.Series) -> pd.Series:
    """Z-score against the trailing window ENDING AT this report, inclusive.

    A full-sample mean and standard deviation would let every early value see
    the whole future distribution. rolling() only looks backwards.
    """
    r = x.rolling(WINDOW, min_periods=MIN_PERIODS)
    return (x - r.mean()) / r.std(ddof=1)


def prepare(cot: pd.DataFrame, instrument: str,
            avail_col: str = "avail_time") -> pd.DataFrame:
    """Feature per report, then one report per release instant.

    Ordered by AS-OF date, which is strictly increasing, not by availability,
    which is not: in holiday weeks the availability rule maps a Wednesday as-of
    to the FOLLOWING Friday, the same instant as the next Tuesday report. Real
    data has two such instants per index (Jul 2000, Jan 2007) and three for gold
    (Oct 1992, Jul 2000, Jan 2007). Sorting by availability left their order to
    chance, and features.attach() refused to proceed, which is what crashed the
    first real run on 3 October, before any result had been printed.

    z is computed over EVERY published report, since all of them are genuine
    history. Then, where two reports become public at the same instant, the
    NEWER as-of is kept, because a trader at that instant holds the newer one.
    """
    c = cot[cot.instrument == instrument].copy()
    c = c[c.as_of < pd.Timestamp(SPLIT_DATE)].sort_values("as_of").reset_index(drop=True)
    c["x"] = (c.nc_long - c.nc_short) / c.oi
    c["z"] = trailing_z(c.x)
    c = c.drop_duplicates(avail_col, keep="last")
    return c.sort_values(avail_col).reset_index(drop=True)


def per_report(frame: pd.DataFrame, c: pd.DataFrame, avail_col: str = "avail_time",
               latency: pd.Timedelta = pd.Timedelta(0)) -> pd.DataFrame:
    """One non-overlapping (z, forward return) pair per report.

    Entry is the first bar whose DECISION time (open + bar length) is strictly
    after availability, the same rule features.attach() enforces. Exit is the
    entry bar of the following report.
    """
    bar = bar_length(frame)
    ns = "datetime64[ns, UTC]"
    decide = (frame["time"].dt.tz_convert("UTC").astype(ns) + bar).to_numpy()
    close = frame["mc"].to_numpy(dtype=float)
    eff = (pd.to_datetime(c[avail_col], utc=True).astype(ns) + latency).to_numpy()
    idx = np.searchsorted(decide, eff, side="right")
    n = len(frame)
    out = pd.DataFrame({"z": c["z"].to_numpy()[:-1], "entry": idx[:-1], "exit": idx[1:]})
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


def screen(frame: pd.DataFrame, cot: pd.DataFrame, instrument: str,
           avail_col: str = "avail_time") -> dict:
    """The whole pre-registered test for one instrument."""
    c = prepare(cot, instrument, avail_col)
    prim = ic_test(per_report(frame, c, avail_col))
    rob = ic_test(per_report(frame, c, avail_col, ROBUST_LATENCY))
    pairs = per_report(frame, c, avail_col)
    horizon = int(np.median(pairs.exit - pairs.entry)) if len(pairs) else 1
    feat = c[[avail_col, "z"]].dropna().rename(columns={avail_col: "avail_time", "z": "value"})
    lk = leak_check(frame, feat, horizon=max(horizon, 1))

    g1 = np.isfinite(prim["z"]) and abs(prim["z"]) > Z_CRIT
    g2 = (np.isfinite(rob["z"]) and abs(rob["z"]) > Z_CRIT
          and np.sign(rob["ic"]) == np.sign(prim["ic"]))
    g3 = not lk["suspect_leak"]
    return {"instrument": instrument, "primary": prim, "robust": rob, "leak": lk,
            "horizon_bars": horizon, "gate": {"primary": g1, "robust": g2, "no_leak": g3},
            "passes": bool(g1 and g2 and g3)}


def main():
    cot_path = Path("data") / "cot_legacy.parquet"
    if not cot_path.exists():
        raise SystemExit("data/cot_legacy.parquet not found. Run: python cot_fetch.py")
    cot = pd.read_parquet(cot_path)
    store = DataStore("data")

    print(f"Pre-registered test, docs/COT_PREREG.md. Train+validation only "
          f"(SPLIT_DATE {SPLIT_DATE}).")
    print(f"Bonferroni over {len(INSTRUMENTS)} instruments, family-wise "
          f"{FAMILY_ALPHA:.0%}: |z| must exceed {Z_CRIT:.2f}\n")

    print("POWER, stated before the result: smallest detectable |IC| per instrument")
    results = []
    for inst in INSTRUMENTS:
        frame = store.load(inst, "H1")
        r = screen(frame, cot, inst)
        results.append(r)
        print(f"  {inst:<11} n = {r['primary']['n']:>4} reports   "
              f"smallest detectable |IC| = {r['primary']['mde']:.3f}")
    print("  An IC of 0.05 would be a strong real-world positioning effect. This")
    print("  test can only see one far larger than that.\n")

    print(f"{'instrument':<11}{'rule':<10}{'n':>6}{'IC':>9}{'z':>8}   clears {Z_CRIT:.2f}?")
    print("-" * 58)
    for r in results:
        for lab, key in (("primary", "primary"), ("+3 days", "robust")):
            x = r[key]
            ok = np.isfinite(x["z"]) and abs(x["z"]) > Z_CRIT
            print(f"{r['instrument']:<11}{lab:<10}{x['n']:>6}{x['ic']:>+9.4f}{x['z']:>+8.2f}"
                  f"   {'YES' if ok else 'no'}")
    print("\nleak_check (a real edge decays gradually with delay, a leak collapses):")
    for r in results:
        lk = r["leak"]
        print(f"  {r['instrument']:<11} IC0 {lk['ic0']:+.4f}  at +1 week {lk['ic_at_one_interval']:+.4f}"
              f"  ratio {lk['ratio']:+.2f}  suspect={lk['suspect_leak']}")

    print("\nGATE (all three must hold, per the pre-registration)")
    for r in results:
        g = r["gate"]
        verdict = "PROCEEDS to Phase 4" if r["passes"] else "CLOSES"
        print(f"  {r['instrument']:<11} primary {'Y' if g['primary'] else 'n'}  "
              f"+3 days {'Y' if g['robust'] else 'n'}  no leak {'Y' if g['no_leak'] else 'n'}"
              f"   -> {verdict}")

    if not any(r["passes"] for r in results):
        print("\nVERDICT: no large positioning effect is detectable on any instrument.")
        print("  This rules out a LARGE effect at the stated power, not the hypothesis.")
        print("  Phase 2 closes as pre-registered. Do NOT look for a version that")
        print("  works: any variation is a new hypothesis with its own trial count.")
    else:
        print("\nVERDICT: at least one instrument passes all three gates. That makes it")
        print("  a CANDIDATE for Phase 4, not a strategy. It must still clear the funnel,")
        print("  costs, and one look at a holdout it has never seen.")
    print("\nTrials: 6 real-data evaluations. PRIOR_TRIALS 172 -> 178 before any campaign.")


if __name__ == "__main__":
    main()
