"""Where are the zero-spread candles?

assert_real_quotes() fires on the SHARE of zero/negative-spread candles across a
whole file. It cannot tell the difference between:

  (a) a contiguous early era of backfilled synthetic data, which is the thing
      DATA_START exists to exclude, and
  (b) thin overnight/holiday candles scattered through otherwise real data,
      where bid and ask simply never moved apart.

(a) means DATA_START is wrong. (b) means the 0.5% threshold is wrong and the
data is fine. They need completely different fixes, so measure before deciding.

  python zero_spread_probe.py
  python zero_spread_probe.py NAS100_USD M15
"""
import sys
from pathlib import Path

import pandas as pd

SESSION = {"NAS100_USD": ("America/New_York", 9, 30, 16, 0),
           "SPX500_USD": ("America/New_York", 9, 30, 16, 0),
           "US30_USD": ("America/New_York", 9, 30, 16, 0),
           "US2000_USD": ("America/New_York", 9, 30, 16, 0),
           "XAU_USD": ("America/New_York", 9, 30, 16, 0)}


def probe(path: Path):
    inst, gran = path.stem.rsplit("_", 1)
    df = pd.read_parquet(path)
    sp = df["ac"] - df["bc"]
    zero = sp <= 0
    n, z = len(df), int(zero.sum())
    print(f"\n{'=' * 66}\n{inst} {gran}   {n:,} bars   "
          f"{df.time.min().date()} .. {df.time.max().date()}")
    print(f"  zero/negative spread: {z:,} bars ({z / n * 100:.2f}%)")
    if z == 0:
        print("  clean.")
        return
    print(f"  first zero-spread bar: {df.time[zero].min()}")
    print(f"  last  zero-spread bar: {df.time[zero].max()}")
    print(f"  negative (not just zero): {int((sp < 0).sum()):,}")

    yr = df.assign(zero=zero).groupby(df.time.dt.year)["zero"].agg(["sum", "count"])
    yr["pct"] = yr["sum"] / yr["count"] * 100
    print("\n  by year:")
    for y, r in yr.iterrows():
        bar = "#" * int(min(r["pct"], 50))
        flag = "  <-- ERA?" if r["pct"] > 20 else ""
        print(f"    {y}  {int(r['sum']):>6,} / {int(r['count']):>7,}  "
              f"{r['pct']:>6.2f}%  {bar}{flag}")

    tz, oh, om, ch, cm = SESSION.get(inst, ("America/New_York", 9, 30, 16, 0))
    loc = df.time.dt.tz_convert(tz)
    mins = loc.dt.hour * 60 + loc.dt.minute
    in_sess = (mins >= oh * 60 + om) & (mins < ch * 60 + cm) & (loc.dt.weekday < 5)
    for label, mask in (("INSIDE the cash session", in_sess),
                        ("outside it", ~in_sess)):
        sub = zero[mask]
        if len(sub):
            print(f"\n  {label}: {int(sub.sum()):,} / {len(sub):,} "
                  f"({sub.mean() * 100:.2f}%)")

    sess_hours = df[in_sess]
    if len(sess_hours):
        zs = (sess_hours["ac"] - sess_hours["bc"]) <= 0
        by_year = sess_hours.assign(z=zs).groupby(sess_hours.time.dt.year)["z"].mean() * 100
        print("\n  in-session zero-spread % by year (this is what actually trades):")
        print("    " + "  ".join(f"{y}:{v:.1f}" for y, v in by_year.items()))

    print("\n  sample of zero-spread rows:")
    cols = ["time", "bc", "ac", "mc", "volume"]
    print(df.loc[zero, cols].head(5).to_string(index=False))
    print("  ...")
    print(df.loc[zero, cols].tail(5).to_string(index=False))

    vz = df.loc[zero, "volume"]
    vn = df.loc[~zero, "volume"]
    print(f"\n  median volume: zero-spread {vz.median():.0f}  "
          f"vs normal {vn.median():.0f}")


def main():
    root = Path("data")
    if len(sys.argv) == 3:
        probe(root / f"{sys.argv[1]}_{sys.argv[2]}.parquet")
        return
    for p in sorted(root.glob("*.parquet")):
        probe(p)
    print(f"\n{'=' * 66}")
    print("READ IT LIKE THIS:")
    print("  A contiguous early era at 20%+ and ~0% after  -> DATA_START is wrong.")
    print("  Scattered, mostly outside the session, low volume -> real data,")
    print("  and the 0.5% threshold is what needs changing.")


if __name__ == "__main__":
    main()
