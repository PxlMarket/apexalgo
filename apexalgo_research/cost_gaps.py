"""Era 1 of the cost model: measure the GAP component of stop slippage.

WHY THIS EXISTS
`STOP_SLIPPAGE` is a single constant, 4.0 points on NAS100, measured from real
fills in 2026. NAS100 traded near 2,664 in 2012 and near 14,575 in 2021. Applied
across that whole range, the same 4 points is 46% of risk at the 2012 stop
distance and 7% at the 2021 one, and roughly half the decade-long "improvement"
in ORB profitability turned out to be that artefact rather than the market. See
BACKTEST_LOG.md, 13 September 2026.

WHAT SLIPPAGE ACTUALLY IS, AND WHICH HALF IS MEASURABLE
A stop sits at level L. Two separate things make the fill worse than L:

  (a) THE GAP. The next bar opens beyond L, so the fill happens at the open and
      the slippage IS the gap. This is fully visible in OHLC data, for every era,
      with no assumption. That is what this script measures.

  (b) EXECUTION. The market traded smoothly through L and the fill was still a
      little worse, because of latency and book depth. This is INVISIBLE in OHLC
      data at any era. It has to come from real fills, which means the 2026
      transaction dump, and it is the only part assumed constant across eras.

Keeping them separate is the point. It isolates the assumption in one term
instead of smearing it across the whole model.

WHAT THIS SCRIPT DOES NOT DO
It does not produce a cost model, it does not touch the engine, and it does not
re-run anything. It measures and prints. Train+validation only: `store.load()`
cannot return holdout data.

PRE-REGISTERED, BEFORE ANY OUTPUT WAS SEEN (see docs/COST_MODEL_PREREG.md):
  1. The model must be allowed to RAISE costs in some eras. If it lowers them
     everywhere, it was fitted to flatter and gets discarded.
  2. The 2026 end must reproduce the measured 4.0 constant within tolerance.
  3. nas_orb's live stopping rule does not move whatever this does.
  4. Any strategy that only survives after this change is a NEW hypothesis.

  python cost_gaps.py
  python cost_gaps.py NAS100_USD M15
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, SESSION_TZ, family_of, STOP_SLIPPAGE, SPLIT_DATE


def measure(df: pd.DataFrame, inst: str) -> pd.DataFrame:
    """Per-year gap and spread statistics, in points and in basis points.

    The gap is `open(t) - close(t-1)`, measured on MID so it is not
    contaminated by the spread, which is reported separately. Only bars that
    actually move the price are of interest, so zero gaps (a dead market, or
    consecutive bars inside one quiet session) are counted but reported apart.
    """
    d = df.copy()
    d["gap"] = (d["mo"] - d["mc"].shift(1)).abs()
    d["rng"] = d["mh"] - d["ml"]
    d["spread"] = d["ac"] - d["bc"]
    d["yr"] = d["time"].dt.year

    # Session-open bars deserve their own row: they carry the overnight gap,
    # which is where the worst fills actually happen for a session strategy.
    tz = SESSION_TZ[family_of(inst)][0]
    oh, om = SESSION_TZ[family_of(inst)][1], SESSION_TZ[family_of(inst)][2]
    loc = d["time"].dt.tz_convert(tz)
    d["is_open_bar"] = (loc.dt.hour == oh) & (loc.dt.minute == om) & (loc.dt.weekday < 5)

    rows = []
    for yr, g in d.groupby("yr"):
        gaps = g["gap"].dropna()
        nz = gaps[gaps > 0]
        ob = g.loc[g["is_open_bar"], "gap"].dropna()
        px = float(g["mc"].median())
        rows.append({
            "year": yr,
            "bars": len(g),
            "price": px,
            "spread": float(g["spread"].median()),
            "spread_bp": float(g["spread"].median()) / px * 1e4,
            "range": float(g["rng"].median()),
            "gap_p50": float(nz.median()) if len(nz) else 0.0,
            "gap_p90": float(nz.quantile(0.90)) if len(nz) else 0.0,
            "gap_p99": float(nz.quantile(0.99)) if len(nz) else 0.0,
            "gap_p99_bp": (float(nz.quantile(0.99)) / px * 1e4) if len(nz) else 0.0,
            "open_gap_p50": float(ob.median()) if len(ob) else 0.0,
            "open_gap_p90": float(ob.quantile(0.90)) if len(ob) else 0.0,
            "zero_gap_pct": float((gaps == 0).mean() * 100),
        })
    return pd.DataFrame(rows)


def main():
    inst = sys.argv[1] if len(sys.argv) > 2 else "NAS100_USD"
    gran = sys.argv[2] if len(sys.argv) > 2 else "M15"
    store = DataStore("data")
    df = store.load(inst, gran)
    print(f"{inst} {gran}: {len(df):,} bars  {df.time.min().date()} .. "
          f"{df.time.max().date()}   (train+validation, SPLIT_DATE={SPLIT_DATE})")
    slip = STOP_SLIPPAGE.get(inst)
    print(f"current fixed STOP_SLIPPAGE: {slip} points\n")

    r = measure(df, inst)

    print("MEASURED PER YEAR. gap = |open(t) - close(t-1)| on mid, zero gaps excluded")
    print(f"{'year':<6}{'price':>8}{'spread':>8}{'sprd bp':>9}{'range':>8}"
          f"{'gap p50':>9}{'gap p90':>9}{'gap p99':>9}{'p99 bp':>8}{'openp90':>9}")
    print("-" * 83)
    for _, x in r.iterrows():
        print(f"{int(x.year):<6}{x.price:>8.0f}{x.spread:>8.3f}{x.spread_bp:>9.2f}"
              f"{x['range']:>8.1f}{x.gap_p50:>9.2f}{x.gap_p90:>9.2f}"
              f"{x.gap_p99:>9.2f}{x.gap_p99_bp:>8.2f}{x.open_gap_p90:>9.2f}")

    first, last = r.iloc[0], r.iloc[-1]
    print(f"\nPOINTS (what a fixed constant assumes is stable):")
    for k, lab in (("spread", "spread"), ("gap_p90", "gap p90"), ("gap_p99", "gap p99"),
                   ("range", "bar range")):
        a, b = float(first[k]), float(last[k])
        print(f"  {lab:<12} {a:>8.2f} -> {b:>8.2f}   {b/max(a,1e-9):>5.1f}x")
    print(f"  {'price':<12} {first.price:>8.0f} -> {last.price:>8.0f}   "
          f"{last.price/first.price:>5.1f}x")

    print(f"\nBASIS POINTS (what a proportional model assumes is stable):")
    for k, lab in (("spread_bp", "spread"), ("gap_p99_bp", "gap p99")):
        a, b = float(first[k]), float(last[k])
        print(f"  {lab:<12} {a:>8.2f} -> {b:>8.2f}   {b/max(a,1e-9):>5.1f}x")

    print("\nHOW TO READ IT")
    print("  Gaps roughly CONSTANT in basis points across the decade")
    print("    -> a price-proportional slippage term is the right shape, and the")
    print("       fixed-points constant really was wrong for the early years.")
    print("  Gaps roughly CONSTANT in points")
    print("    -> the fixed constant was right all along and the era problem is")
    print("       smaller than it looked. That outcome is allowed and would mean")
    print("       the whole exercise ends here.")
    print("  Neither, e.g. gaps tracking the bar RANGE instead")
    print("    -> slippage should be expressed relative to volatility, not price.")
    print("       That is a third answer and it is the one I would bet on.")
    print("\n  NOTE: this is the GAP component only. The execution component is")
    print("  not in OHLC data at any era and comes from the 2026 transaction")
    print("  dump. Neither number is a cost model on its own.")


if __name__ == "__main__":
    main()
