"""Tests for the code-review fixes.

Includes the top1_share rule, which had NO test exercising it: the rigged
8-winner series has top1_share 0.125 and passes that rule, dying only on
n_winners. So the rule was unverified until now.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd
from apexresearch import funnel as F
from apexresearch.metrics import (concentration, concurrent_exposure,
                                  benjamini_hochberg, pval_from_trades, stats_row)

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c: fails.append(m)


print("=== 1. sensitivity gate is no longer vacuous ===")
g = F.Gates()
print(f"     sens_tolerance={g.sens_tolerance}  sens_min_pass={g.sens_min_pass}")
for base, mins, label, kind in [(2.0, 1.9, "neighbours hold (5% drop)", "stable"),
                                (2.0, 1.55, "modest drop (22%)", "modest"),
                                (2.0, 0.01, "KNIFE EDGE (99.5% drop)", "knife")]:
    pfs = np.array([mins, base * 0.98, base * 1.02, base])
    frac = float((pfs > 1.0).mean())
    drop = (base - pfs.min()) / base
    old_ok = frac >= g.sens_min_pass and drop <= 1.0
    new_ok = frac >= g.sens_min_pass and drop <= g.sens_tolerance
    print(f"     {label:<28} drop={drop:.3f}  old={'PASS' if old_ok else 'fail'}"
          f"  new={'PASS' if new_ok else 'fail'}")
    if kind == "knife":
        check(old_ok and not new_ok, "knife-edge config passed before, is rejected now")
    if kind == "stable":
        check(new_ok, "a genuinely stable config still passes")
    if kind == "modest":
        check(new_ok, "a 22% neighbour drop still passes (tolerance is 25%)")

print("\n=== 2. the top1_share rule, previously untested ===")
# rigged 8-winner: dies on n_winners, PASSES top1. So top1 needs its own case.
rigged = np.array([-20.0] * 240 + [1800.0] * 8)
c = concentration(rigged)
print(f"     8-winner rigged : n_winners={c['n_winners']} top1={c['top1_share']}")
check(c["top1_share"] <= g.max_top1_share,
      "8-winner series PASSES top1 (so top1 was never exercised by it)")

# a series that ONLY top1 can catch: plenty of winners, one monster
many = np.concatenate([np.full(300, -20.0), np.full(80, 25.0), [9000.0]])
c2 = concentration(many)
ok2 = c2["n_winners"] >= g.min_winners and c2["top1_share"] <= g.max_top1_share
print(f"     one-monster     : n_winners={c2['n_winners']} top1={c2['top1_share']} -> "
      f"{'PASS' if ok2 else 'KILLED'}")
check(c2["n_winners"] >= g.min_winners, "one-monster series has plenty of winners")
check(not ok2, "top1 rule KILLS a series dominated by a single trade")

healthy = np.concatenate([np.full(300, -20.0), np.random.default_rng(2).normal(45, 12, 120)])
c3 = concentration(healthy)
ok3 = c3["n_winners"] >= g.min_winners and c3["top1_share"] <= g.max_top1_share
print(f"     healthy spread  : n_winners={c3['n_winners']} top1={c3['top1_share']} -> "
      f"{'PASS' if ok3 else 'KILLED'}")
check(ok3, "a healthy spread of winners is not killed")

print("\n=== 3. FDR denominator ===")
rng = np.random.default_rng(11)
# 900 nulls, 100 that got through earlier gates by luck
all_p = np.concatenate([rng.uniform(0, 1, 900), rng.uniform(0, 0.12, 100)])
surv_p = all_p[900:]
k_surv = benjamini_hochberg(surv_p, q=0.10).sum()
k_all = benjamini_hochberg(all_p, q=0.10)[900:].sum()
print(f"     BH over 100 survivors only : {k_surv} pass")
print(f"     BH over all 1000 tested    : {k_all} pass")
print(f"     rank-1 threshold  q/100={0.10/100:.2e}   q/1000={0.10/1000:.2e}")
check(k_all <= k_surv, "correcting against the full set is stricter (or equal)")

print("\n=== 4. concurrent exposure ===")
days = pd.date_range("2020-01-01", periods=400, freq="D")
rng = np.random.default_rng(5)
common = rng.normal(0.3, 1.0, 400)
rows = []
for k in range(4):
    pnl = (common * 0.95 + rng.normal(0, .35, 400)) * 15
    for dd_, pp in zip(days, pnl):
        rows.append({"close_time": dd_ + pd.Timedelta(hours=13 + k),
                     "pnl": round(pp, 2), "duration_h": 6.0})
tr = pd.DataFrame(rows).sort_values("close_time").reset_index(drop=True)
ex = concurrent_exposure(tr, risk_per_trade=15.0)
print(f"     {ex}")
check(ex["max_concurrent"] == 4, "detects 4 instruments firing on the same day")
check(abs(ex["worst_day_r"]) > abs(ex["worst_trade_r"]),
      "worst day is worse than worst single trade")

# and the claim I corrected: sequential pooling does NOT understate drawdown
def dd(v, base=8000.0):
    eq = base + np.cumsum(v); return float((np.maximum.accumulate(eq) - eq).max())
seq = dd(tr.pnl.values)
daily = dd(tr.groupby(pd.to_datetime(tr.close_time).dt.date).pnl.sum().values)
print(f"     pooled-sequential dd £{seq:,.2f} vs daily-aggregated £{daily:,.2f}")
check(abs(seq - daily) < 0.01,
      "sequential pooling does NOT understate drawdown (cumsum is order-invariant)")

print("\n=== 5. baseline is passed consistently ===")
src = open(os.path.join(os.path.dirname(__file__), '..', 'apexresearch', 'funnel.py')).read()
check('stats_row(tr, baseline=' in src, "gate_sensitivity passes baseline")
check('stats_row(tr)\n' not in src, "no bare stats_row(tr) call remains")

print("\n" + "=" * 62)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails: print("  -", f)
    raise SystemExit(1)
print("ALL REVIEW-FIX CHECKS PASS")
