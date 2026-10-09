"""Controls for funding_dsr.py, before it touches real prices.

1. The per-trade return is net P&L over equity at entry, checked by hand.
2. The trial count matches PRIOR_TRIALS in discover.py plus the configs on record.
3. NULL market: must fail.
4. A planted edge far stronger than anything real: must pass, so the check can pass.
5. A screen-sized planted edge: reported, to show what a real but modest effect
   scores against 1,148 trials.

Thresholds written before the first run.
"""
import os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from funding_dsr import check, trade_returns, N_TRIALS, PRIOR_TRIALS, DSR_MIN
from funding_fixtures import market

fails = []
def ok(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


print("=== 1. per-trade return by hand ===")
t = pd.date_range("2021-01-01", periods=60, freq="h", tz="UTC")
st = pd.date_range("2021-01-01", periods=7, freq="8h", tz="UTC")
fu = pd.DataFrame({"avail_time": st, "rate": 1e-4})
import funding_rule as FR
r = FR.simulate(pd.DataFrame({"time": t, "mc": 100.0}), fu, np.array([0, 2, 0.5, -0.1, 0, 0, 0]))
tr = r["trades"]
ok(np.isclose(tr.entry_eq.iloc[0], 10_000.0), "entry equity recorded: 10,000")
ok(np.isclose((tr.pnl / tr.entry_eq).iloc[0], -10.0 / 10_000.0), "per-trade return = -10 / 10,000 = -0.001")

print("\n=== 2. trial count ===")
disc = os.path.join(os.path.dirname(__file__), "..", "apexresearch", "discover.py")
if os.path.exists(disc):
    m = re.search(r"^PRIOR_TRIALS = (\d+)", open(disc, encoding="utf-8").read(), re.M)
    ok(m is not None and int(m.group(1)) == PRIOR_TRIALS,
       f"PRIOR_TRIALS here ({PRIOR_TRIALS}) equals discover.py ({m.group(1) if m else 'missing'})")
else:
    print("    (discover.py not alongside; skipped)")
ok(N_TRIALS == 1148, "trials used: 1,148")

print("\n=== 3-5. synthetic markets at real BTC volatility ===")
res = {}
for lab, beta, seed in (("null", 0.0, 11), ("very strong edge", 0.08, 500), ("screen-sized edge", 0.01, 900)):
    fr, fu, ic = market(0.0074, beta, seed)
    d = check(fr, fu)
    res[lab] = d
    print(f"    {lab:<18} IC {ic:+.3f}  trades {d['n_trades']:>3}  per-trade Sharpe {d['sharpe']:+.3f}  "
          f"bar {d['expected_max_sharpe']:.3f}  DSR {d['dsr']:.3f}  passes {d['passes']}")
ok(not res["null"]["passes"], "NULL: fails")
ok(res["very strong edge"]["passes"], "a very strong planted edge passes, so the check CAN pass")
# The bar scales as 1/sqrt(trades); the first version of this check compared raw
# bars across markets with 88 and 66 trades and failed for that reason alone.
k = [res[x]["expected_max_sharpe"] * np.sqrt(res[x]["n_trades"]) for x in res]
ok(np.ptp(k) / np.mean(k) < 0.01,
   f"the luck bar is the same once scaled by sqrt(trades): {', '.join(f'{v:.3f}' for v in k)}")
ok(abs(0.248 - k[0] / np.sqrt(176)) < 0.002,
   "at 176 trades the bar is 0.248, as the pre-registration states")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for m in fails:
        print("  -", m)
    raise SystemExit(1)
print("ALL FUNDING DSR CHECKS PASS")
raise SystemExit(0)
