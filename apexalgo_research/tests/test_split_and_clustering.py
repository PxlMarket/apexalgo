"""Tests for the two September 2026 corrections to the research layer.

1. The train/holdout split is BY DATE, so every instrument shares one boundary
   regardless of how much history it has.
2. Pooled p-values are CLUSTERED BY DAY, so correlated same-morning trades on
   several instruments count as one observation rather than several.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.data import SPLIT_DATE, DataStore, start_for, assert_real_quotes
from apexresearch.metrics import pval_from_trades, effective_sample

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


def frame(start, n, px=15000.0, seed=0, spread=2.0, zero_spread_first=0):
    rng = np.random.default_rng(seed)
    mc = px + np.cumsum(rng.normal(0, px * 0.0004, n))
    t = pd.date_range(start, periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"time": t, "mo": np.r_[mc[0], mc[:-1]],
                       "mh": mc + 3, "ml": mc - 3, "mc": mc, "volume": 100})
    sp = np.full(n, spread, dtype=float)
    sp[:zero_spread_first] = 0.0
    for s, sg in (("b", -1), ("a", +1)):
        for c in "ohlc":
            df[s + c] = df[{"o": "mo", "h": "mh", "l": "ml", "c": "mc"}[c]] + sg * sp / 2
    return df


print("=== 1. the split is a DATE, not a row fraction ===")
import tempfile, pathlib
tmp = pathlib.Path(tempfile.mkdtemp())
ds = DataStore(tmp)
# Two instruments with very different amounts of history. Under the old
# fractional cut these would have landed on different calendar boundaries.
# NAS100: a long history, 2012 to 2023. US2000: a short one, 2019 to 2023.
# Both straddle SPLIT_DATE, and they have very different row counts, which is
# exactly the situation the old fractional cut got wrong.
long_hist = pd.concat([
    frame("2012-01-03", 120000, seed=1),      # 2012 -> ~2015
    frame("2021-01-04", 40000, seed=3),       # 2021 -> ~2022
]).reset_index(drop=True)
short_hist = pd.concat([
    frame("2019-01-02", 30000, px=5000.0, seed=2),
    frame("2021-01-04", 40000, px=5000.0, seed=4),
]).reset_index(drop=True)
long_hist.to_parquet(ds.path("NAS100_USD", "M15"), index=False)
short_hist.to_parquet(ds.path("US2000_USD", "M15"), index=False)

a = ds.load("NAS100_USD", "M15")
b = ds.load("US2000_USD", "M15")
cut = pd.Timestamp(SPLIT_DATE, tz="UTC")
print(f"    NAS100 train+valid: {a.time.min().date()} .. {a.time.max().date()}  ({len(a)} bars)")
print(f"    US2000 train+valid: {b.time.min().date()} .. {b.time.max().date()}  ({len(b)} bars)")
check(a.time.max() < cut and b.time.max() < cut, "no train+valid bar reaches SPLIT_DATE")
check(len(a) != len(b), "the two instruments legitimately differ in sample size")
# the thing that was broken: both must END at the same boundary
check(abs((a.time.max() - b.time.max()).days) <= 1,
      "both instruments end at the SAME calendar boundary (the old bug)")
old_cut_a = long_hist.time.iloc[int(len(long_hist) * 0.75)]
old_cut_b = short_hist.time.iloc[int(len(short_hist) * 0.75)]
print(f"    under the old row-fraction cut they would have ended "
      f"{old_cut_a.date()} vs {old_cut_b.date()}")
check(abs((old_cut_a - old_cut_b).days) > 30,
      "and the old fractional cut really did put them months apart")

h = ds.unlock_holdout("NAS100_USD", "M15", "testhash", "unit test")
check(h.time.min() >= cut, "holdout starts at SPLIT_DATE")
check(ds.holdout_look_count() == 1, "the look was recorded in the audit file")

print("\n=== 2. synthetic backfill is a loud failure ===")
bad = frame("2010-01-04", 2000, seed=5, zero_spread_first=2000)
try:
    assert_real_quotes(bad, "NAS100_USD")
    check(False, "zero-spread data raises")
except RuntimeError as e:
    check("synthetic" in str(e), "zero-spread data raises with a clear message")
check(assert_real_quotes(frame("2015-01-05", 2000, seed=6), "NAS100_USD")["zero_spread_pct"] == 0.0,
      "real-spread data passes")
check(start_for("US2000_USD") > start_for("NAS100_USD"),
      "US2000 has a later verified start than NAS100")
check(start_for("SOMETHING_NEW") == "2012-01-03T00:00:00Z",
      "an unverified instrument gets the strict default")

print("\n=== 3. p-values are clustered by day ===")
# 4 instruments, one signal per day, all four move TOGETHER. The nominal sample
# is 4x the real one.
rng = np.random.default_rng(11)
days = pd.date_range("2020-01-01", periods=250, freq="D")
daily = rng.normal(6.0, 100.0, len(days))       # small positive drift, noisy
rows = []
for d_, v in zip(days, daily):
    for k in range(4):
        rows.append({"close_time": d_, "pnl": v + rng.normal(0, 3.0)})
tr = pd.DataFrame(rows)

p_naive = pval_from_trades(tr.pnl.values)
p_clust = pval_from_trades(tr.pnl.values, cluster=tr.close_time)
eff = effective_sample(tr)
print(f"    n_trades={eff['n_trades']}  n_days={eff['n_clusters']}  "
      f"eff_ratio={eff['eff_ratio']}")
print(f"    unclustered p={p_naive:.6f}   clustered p={p_clust:.6f}   "
      f"ratio {p_clust / max(p_naive, 1e-12):.1f}x")
check(p_clust > p_naive, "clustering makes the p-value LARGER (more conservative)")
check(eff["eff_ratio"] < 0.30, "effective sample is ~1/4 of the nominal one")

# and it must NOT punish genuinely independent trades
rows2 = [{"close_time": d_, "pnl": v} for d_, v in
         zip(pd.date_range("2020-01-01", periods=1000, freq="D"),
             rng.normal(6.0, 100.0, 1000))]
tr2 = pd.DataFrame(rows2)
p2n = pval_from_trades(tr2.pnl.values)
p2c = pval_from_trades(tr2.pnl.values, cluster=tr2.close_time)
print(f"    one trade per day: unclustered p={p2n:.6f}  clustered p={p2c:.6f}")
check(abs(p2n - p2c) < 1e-9, "one trade per day: clustering changes nothing")

check(pval_from_trades(np.array([1.0, 2.0])) == 1.0, "too few observations returns 1.0")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL SPLIT + CLUSTERING CHECKS PASS")
raise SystemExit(0)
