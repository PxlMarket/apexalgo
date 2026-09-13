"""Read the campaign denominator.

results.parquet holds EVERY config evaluated, pass or fail. "0 survivors" is one
bit of information. The distribution behind it is the rest, and it is the only
part that tells you whether the space is empty or whether you were close.

THIS IS NOT A SHOPPING LIST. The top of a 730-config PF ranking is the single
most overfit number in the file: it is the maximum of 730 draws, which is high by
construction even when every draw is noise. Reading it is fine. Selecting it,
promoting it, or testing it on the holdout is not, and that is exactly the move
the deflated-Sharpe gate exists to prevent.

  python campaign_report.py
  python campaign_report.py results/results.parquet
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 50)


def band(df: pd.DataFrame, col: str = "pf") -> str:
    v = df[col].replace([np.inf, -np.inf], np.nan).dropna()
    if v.empty:
        return "no data"
    return (f"n={len(v):>4}  min={v.min():.3f}  p25={v.quantile(.25):.3f}  "
            f"med={v.median():.3f}  p75={v.quantile(.75):.3f}  max={v.max():.3f}")


def main():
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "results/results.parquet")
    df = pd.read_parquet(path)
    print(f"{path}: {len(df):,} configs on record")
    print(f"  run(s) between {df.ts.min()[:19]} and {df.ts.max()[:19]}")

    print("\n" + "=" * 70)
    print("CAUSE OF DEATH")
    vc = df.died_at.fillna("SURVIVED").value_counts()
    for k, v in vc.items():
        print(f"  {k:<18} {v:>5}  ({v / len(df) * 100:.1f}%)")

    # Everything below is conditioned on a config having produced a usable
    # sample. Configs that died at min_trades have a PF computed on too few
    # trades to mean anything, so including them would just add noise.
    ok = df[df.trades >= 100].copy()
    print(f"\n  configs with a usable sample (>=100 trades): {len(ok)}")

    print("\n" + "=" * 70)
    print("PROFIT FACTOR, against the 1.25 gate")
    print("  all:            " + band(ok))
    for cut in (1.25, 1.10, 1.00, 0.90):
        n = int((ok.pf >= cut).sum())
        print(f"  PF >= {cut:.2f}:     {n:>4}  ({n / max(len(ok), 1) * 100:.1f}%)")
    gap = 1.25 - ok.pf.max()
    print(f"\n  best config is {ok.pf.max():.3f}, short of the gate by {gap:.3f}")
    if gap < 0:
        print("  ^ something cleared PF but died later. Check cause of death above.")

    print("\n" + "=" * 70)
    print("BY ENTRY  (the structure of the idea, not the tuning)")
    for k, sub in ok.groupby("entry"):
        print(f"  {k:<14} {band(sub)}")

    print("\nBY FAMILY")
    for k, sub in ok.groupby("family"):
        ni = sub.n_instruments.max()
        note = "  <- single instrument, weaker evidence" if ni <= 1 else ""
        print(f"  {k:<14} {band(sub)}{note}")

    print("\nBY GRANULARITY")
    for k, sub in ok.groupby("gran"):
        print(f"  {k:<14} {band(sub)}")

    print("\nBY EXIT")
    for k, sub in ok.groupby("exit"):
        print(f"  {k:<14} {band(sub)}")

    print("\nBY FILTER")
    for k, sub in ok.groupby("filter"):
        print(f"  {k:<14} {band(sub)}")

    print("\n" + "=" * 70)
    print("TOP 10 BY PF  -- READ, DO NOT SELECT")
    print("the maximum of hundreds of draws is high by construction")
    cols = ["entry", "filter", "exit", "family", "gran", "trades", "pf",
            "win_rate", "max_dd_r", "sharpe", "died_at"]
    top = ok.sort_values("pf", ascending=False).head(10)
    print(top[cols].to_string(index=False))

    print("\n" + "=" * 70)
    print("SAMPLE SIZES")
    print("  trades:  " + band(ok, "trades"))
    print(f"  configs trading on all instruments in their family: "
          f"{int((ok.n_instruments == ok.n_instruments.max()).sum())}")

    if "sharpe" in ok:
        print("\n  per-trade Sharpe: " + band(ok, "sharpe"))
        pos = int((ok.sharpe > 0).sum())
        print(f"  positive Sharpe:  {pos} / {len(ok)} ({pos / max(len(ok),1)*100:.1f}%)")

    print("\n" + "=" * 70)
    print("HOW TO READ THIS")
    print("  Best PF well under 1.0 across every entry type  -> costs dominate,")
    print("    the space is empty at this balance, and more search is wasted.")
    print("  Best PF 1.15-1.24 concentrated in one entry type -> possibly a real")
    print("    but thin edge. It is still a FAIL. Do not lower the gate to reach")
    print("    it; the gate was set before the run, which is what makes it mean")
    print("    anything.")
    print("  A wide spread with some entries clearly better   -> the differences")
    print("    are worth understanding, but the holdout stays shut either way.")


if __name__ == "__main__":
    main()
