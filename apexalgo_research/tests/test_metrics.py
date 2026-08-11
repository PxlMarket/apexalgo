"""Validates the stats against data whose truth we know.

The critical test: run N pure-noise strategies through the gates and count
survivors. A naive PF/DD filter should let a big pile through. The deflated
Sharpe + FDR layer should let through roughly none.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd
from apexresearch.metrics import (stats_row, sharpe_per_trade, deflated_sharpe,
                                  benjamini_hochberg, pval_from_trades,
                                  bootstrap_pf, monte_carlo_dd_p95)

fails = []
def check(cond, msg):
    print(f"  {'ok  ' if cond else 'FAIL'}  {msg}")
    if not cond: fails.append(msg)


print("=== hand-computable cases ===")
# 3 wins of 100, 2 losses of 50 -> PF = 300/100 = 3.0, win rate 60%
t = pd.DataFrame({"pnl": [100, -50, 100, -50, 100], "duration_h": [1.0] * 5})
s = stats_row(t)
check(s["pf"] == 3.0, f"PF of [+100,-50,+100,-50,+100] == 3.0 (got {s['pf']})")
check(s["win_rate"] == 60.0, f"win rate == 60.0 (got {s['win_rate']})")
check(s["trades"] == 5, "trade count == 5")
check(s["max_loss_streak"] == 1, f"longest losing streak == 1 (got {s['max_loss_streak']})")

# streak: 4 consecutive losses
t2 = pd.DataFrame({"pnl": [100, -10, -10, -10, -10, 50], "duration_h": [1.0] * 6})
check(stats_row(t2)["max_loss_streak"] == 4, "longest losing streak == 4")

# drawdown: peak 10100, trough 9600 -> 4.95%
t3 = pd.DataFrame({"pnl": [100, -500, 200], "duration_h": [1.0] * 3})
check(abs(stats_row(t3)["max_dd"] - 4.95) < 0.06,
      f"max_dd of known series ~4.95% (got {stats_row(t3)['max_dd']})")

print("\n=== deflated Sharpe: does the bar rise with trial count? ===")
rng = np.random.default_rng(1)
edge = rng.normal(0.15, 1.0, 400)          # genuine small edge, SR ~0.15
d1 = deflated_sharpe(edge, n_trials=1)
d100 = deflated_sharpe(edge, n_trials=1_000)
d10k = deflated_sharpe(edge, n_trials=50_000)
print(f"     SR={d1['sharpe']}  bar@1={d1['expected_max_sharpe']}  "
      f"bar@1k={d100['expected_max_sharpe']}  bar@50k={d10k['expected_max_sharpe']}")
print(f"     DSR:  1 trial={d1['dsr']}   1k trials={d100['dsr']}   50k trials={d10k['dsr']}")
check(d10k["expected_max_sharpe"] > d100["expected_max_sharpe"] > d1["expected_max_sharpe"],
      "expected-max-Sharpe bar rises with trial count")
check(d1["dsr"] > d100["dsr"] > d10k["dsr"], "DSR falls as trial count rises")

print("\n=== FDR control ===")
p = np.array([0.001, 0.008, 0.02, 0.2, 0.5, 0.9])
k = benjamini_hochberg(p, q=0.10)
print(f"     p={list(p)} -> keep={list(k)}")
check(k[0] and k[1] and not k[3] and not k[5], "BH keeps small p, rejects large")
check(benjamini_hochberg(np.full(50, 0.6), q=0.10).sum() == 0,
      "BH rejects everything when all p-values are large")

print("\n=== bootstrap separates lucky sequence from real edge ===")
lucky = np.array([-10.0] * 90 + [900.0] * 3)      # 3 winners carry everything
real = rng.normal(8, 40, 300)                     # broad, consistent edge
bl, br = bootstrap_pf(lucky, n=800, seed=2), bootstrap_pf(real, n=800, seed=2)
print(f"     carried-by-3-winners: pf_p05={bl['pf_p05']}  median={bl['pf_median']}")
print(f"     broad edge:           pf_p05={br['pf_p05']}  median={br['pf_median']}")
check(bl["pf_p05"] < br["pf_p05"], "lucky-sequence PF collapses under bootstrap more than real edge")

print("\n=== THE ONE THAT MATTERS: 2000 pure-noise strategies ===")
rng = np.random.default_rng(42)
N_TRIALS = 2000
naive_pass = fdr_pass = dsr_pass = 0
pnls, pvals, srs = [], [], []
for _ in range(N_TRIALS):
    n = int(rng.integers(60, 400))
    pnl = rng.normal(0.0, 100.0, n)          # zero edge, by construction
    pnls.append(pnl)
    srs.append(sharpe_per_trade(pnl))
    pvals.append(pval_from_trades(pnl))
    s = stats_row(pd.DataFrame({"pnl": pnl, "duration_h": np.ones(n)}))
    if s["pf"] >= 1.25 and s["max_dd"] <= 25 and s["trades"] >= 30:
        naive_pass += 1

srs = np.array(srs)
keep = benjamini_hochberg(np.array(pvals), q=0.10)
fdr_pass = int(keep.sum())
for i in np.flatnonzero(keep):
    if deflated_sharpe(pnls[i], n_trials=N_TRIALS, trial_sharpes=srs).get("pass_"):
        dsr_pass += 1

print(f"     tested:                       {N_TRIALS}")
print(f"     survive naive PF/DD/N gate:   {naive_pass}  ({naive_pass/N_TRIALS*100:.1f}%)")
print(f"     survive + BH-FDR (q=0.10):    {fdr_pass}")
print(f"     survive + deflated Sharpe:    {dsr_pass}")
check(naive_pass > 20, f"naive gate lets noise through as expected (got {naive_pass})")
check(dsr_pass <= 2, f"corrected gate lets through ~none (got {dsr_pass})")

print("\n=== and it must still pass a REAL edge, IF the edge is big enough ===")
# Two genuine edges, same trade count, different strength. The weak one SHOULD
# fail at 2000 trials: that is not a bug, it is statistical power. An SR of
# 0.18/trade over 300 trades is genuinely indistinguishable from the luckiest
# of 2000 coin flips, and claiming otherwise is how fake strategies get born.
rng = np.random.default_rng(9)
for label, mu, expect in [("weak edge  SR~0.18", 18.0, False),
                          ("strong edge SR~0.40", 40.0, True)]:
    g = rng.normal(mu, 100.0, 300)
    dg = deflated_sharpe(g, n_trials=N_TRIALS)
    bg = bootstrap_pf(g, n=800, seed=3)
    sg = stats_row(pd.DataFrame({"pnl": g, "duration_h": np.ones(300)}))
    got = bool(dg.get("pass_"))
    print(f"     {label}: PF={sg['pf']} dd={sg['max_dd']}% SR={dg['sharpe']} "
          f"bar={dg['expected_max_sharpe']} DSR={dg['dsr']} boot_p05={bg['pf_p05']}")
    check(got is expect,
          f"{label}: DSR pass == {expect} at {N_TRIALS} trials (got {got})")
    check(bg["pf_p05"] > 1.0, f"{label}: clears the bootstrap floor")

print("\n=== power table: SR/trade needed to beat the best of N noise trials ===")
print(f"     {'trades':>7} | " + " | ".join(f"{n:>7}" for n in [1, 100, 1000, 9000, 100000]))
for n_obs in [50, 100, 155, 300, 1000]:
    z = np.random.default_rng(0).normal(0, 1, n_obs)
    row = [f"{deflated_sharpe(z, n_trials=N)['expected_max_sharpe']:7.3f}"
           for N in [1, 100, 1000, 9000, 100000]]
    print(f"     {n_obs:>7} | " + " | ".join(row))
bar_155_9k = deflated_sharpe(np.random.default_rng(0).normal(0, 1, 155),
                             n_trials=9000)["expected_max_sharpe"]
check(bar_155_9k > 0.23,
      f"a 155-trade sample needs SR>{bar_155_9k:.3f} at 9000 trials (nas_orb is ~0.236)")

print("\n" + "=" * 62)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails: print("  -", f)
    raise SystemExit(1)
print("ALL METRIC CHECKS PASS")
