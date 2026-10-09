"""Tests for the 13 September 2026 corrections.

1. Walk-forward windows are CALENDAR SPANS, not per-instrument row counts.
2. The deflated-Sharpe gate clusters by day (it did not, and was permissive).
3. The bootstrap gate resamples day BLOCKS (it did not, and was permissive).
4. data_tag fingerprints the data, and the trial count is idempotent.
"""
import sys, os, tempfile, pathlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.data import DataStore, SPLIT_DATE
from apexresearch.engine import SizingSpec
from apexresearch.metrics import deflated_sharpe, bootstrap_pf
from apexresearch import funnel as F
from apexresearch import strategies as S

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


def frame(start, n, px=15000.0, seed=0, spread=2.0):
    rng = np.random.default_rng(seed)
    mc = px + np.cumsum(rng.normal(0, px * 0.0004, n))
    t = pd.date_range(start, periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"time": t, "mo": np.r_[mc[0], mc[:-1]],
                       "mh": mc + px * 0.0006, "ml": mc - px * 0.0006,
                       "mc": mc, "volume": 100})
    for s, sg in (("b", -1), ("a", +1)):
        for c in "ohlc":
            df[s + c] = df[{"o": "mo", "h": "mh", "l": "ml", "c": "mc"}[c]] + sg * spread / 2
    return df


print("=== 1. walk-forward windows are calendar spans ===")
tmp = pathlib.Path(tempfile.mkdtemp())
ds = DataStore(tmp)
# Deliberately unequal history: the long one starts 4 years earlier and has
# ~2.3x the bars. Under the old len(d)//(n+1) cut their window 3 was years apart.
frame("2014-01-06", 140000, seed=1).to_parquet(ds.path("NAS100_USD", "M15"), index=False)
frame("2018-01-01", 60000, px=2000.0, seed=2).to_parquet(ds.path("US2000_USD", "M15"), index=False)

frames = {("NAS100_USD", "M15"): ds.load("NAS100_USD", "M15"),
          ("US2000_USD", "M15"): ds.load("US2000_USD", "M15")}
from apexresearch.data import spec_for
specs = {i: spec_for(i, frames[(i, "M15")]) for i in ("NAS100_USD", "US2000_USD")}
sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                    risk_pct=None, risk_home=15.0, unit_cap=100)
ctx = {"frames": frames, "specs": specs, "sizing": sizing, "baseline": 2000.0,
       "n_trials": 1460, "data_tag": "test"}

cfg = [c for c in S.generate(families=("us_index",), granularities=("M15",))
       if c["entry"] == "session_orb" and c["filter"] == "none"
       and c["exit"] == "session_close"][0]
res = {"cfg": cfg}
ok, info = F.gate_walk_forward(res, F.Gates(), ctx)
print(f"    window edges: {info['wf_edges']}")
print(f"    window pnl  : {info['wf_pnl']}")
check(len(info["wf_edges"]) == 7, "6 test windows, 7 edges")
edges = [pd.Timestamp(e) for e in info["wf_edges"]]
widths = {(edges[i + 1] - edges[i]).days for i in range(len(edges) - 1)}
check(max(widths) - min(widths) <= 1, "every window spans the same number of days")

# the old behaviour, reproduced, to show the two instruments really did diverge
old_cuts = []
for inst in ("NAS100_USD", "US2000_USD"):
    d = frames[(inst, "M15")]
    size = len(d) // 7
    old_cuts.append(d.time.iloc[3 * size].date())
print(f"    old row-count cut put window 3 at {old_cuts[0]} vs {old_cuts[1]}")
check(abs((pd.Timestamp(old_cuts[0]) - pd.Timestamp(old_cuts[1])).days) > 180,
      "the old row-count windows really were misaligned by months")

print("\n=== 2 & 3. DSR and bootstrap cluster by day ===")
rng = np.random.default_rng(3)
days = pd.date_range("2014-01-01", periods=1000, freq="B")
daily = rng.normal(3.0, 30.0, len(days))
tr = pd.DataFrame([{"close_time": d, "pnl": v + rng.normal(0, 4.0)}
                   for d, v in zip(days, daily) for _ in range(4)])

a = deflated_sharpe(tr.pnl.values, n_trials=1460)
b = deflated_sharpe(tr.pnl.values, n_trials=1460, cluster=tr.close_time)
print(f"    unclustered: n_obs {a['n_obs']}  bar {a['expected_max_sharpe']}  dsr {a['dsr']}")
print(f"    clustered  : n_obs {b['n_obs']}  bar {b['expected_max_sharpe']}  dsr {b['dsr']}")
check(b["n_obs"] == 1000 and a["n_obs"] == 4000, "clustered DSR sees days, not trades")
check(b["expected_max_sharpe"] > a["expected_max_sharpe"], "clustering RAISES the noise bar")
check(b["dsr"] < a["dsr"], "clustering LOWERS the deflated Sharpe (conservative)")
check(bool(a.get("pass_")) and not bool(b.get("pass_")),
      "this fixture passes the gate unclustered and fails it clustered")

ib = bootstrap_pf(tr.pnl.values, n=500, seed=17)
bb = bootstrap_pf(tr.pnl.values, n=500, seed=17, cluster=tr.close_time)
print(f"    bootstrap pf_p05  iid {ib['pf_p05']}   day-blocked {bb['pf_p05']} "
      f"({bb['n_blocks']} blocks)")
check(bb["pf_p05"] < ib["pf_p05"], "block resampling gives a LOWER 5th percentile")
check(bb["n_blocks"] == 1000, "one block per day")

# one trade per day: clustering must change nothing material
solo = pd.DataFrame({"close_time": days, "pnl": daily})
s1 = deflated_sharpe(solo.pnl.values, n_trials=1460)
s2 = deflated_sharpe(solo.pnl.values, n_trials=1460, cluster=solo.close_time)
check(s1["n_obs"] == s2["n_obs"] == 1000, "one trade per day: clustering changes nothing")

print("\n=== 4. data_tag and the trial count ===")
import apexresearch.discover as DIS
check(DIS.PRIOR_TRIALS == 188,
      "PRIOR_TRIALS == 188 (80+24+13 + 4 screens + 1 xsec + 50 regime + 6 COT + 6 funding + 4 rule)")
check(DIS.PRIOR_TRIALS_IS_FLOOR is False, "no uncounted batches remain")
check(DIS.run.__defaults__ is not None, "run() is importable")

print("\n=== 5. guessed execution costs are a GATE, not a footnote ===")
g = F.Gates()
check(g.require_measured_costs is True, "the gate is on by default")

meas = {"cfg": {}, "meta": {"costs_estimated": False}}
est = {"cfg": {}, "meta": {"costs_estimated": True}}
ok_m, info_m = F.gate_costs_measured(meas, g)
ok_e, info_e = F.gate_costs_measured(est, g)
print(f"    measured costs -> pass={ok_m}   estimated costs -> pass={ok_e}")
check(ok_m is True, "a pool with measured costs passes")
check(ok_e is False, "a pool containing ANY estimated-cost instrument is killed")
check(info_e["enforced"] is True, "and the record says the gate was enforced")

off = F.Gates(require_measured_costs=False)
ok_off, info_off = F.gate_costs_measured(est, off)
check(ok_off is True and info_off["enforced"] is False,
      "the gate can be turned off explicitly, and says so in the record")
check(F.GATE_ORDER[0] == "costs_measured",
      "it runs FIRST, before anything expensive")

# the five instruments with measured costs, straight from the source of truth
from apexresearch.data import SLIPPAGE_MEASURED, FIN_PER_UNIT_NIGHT, FAMILIES
print(f"    measured: {sorted(SLIPPAGE_MEASURED)}")
check(SLIPPAGE_MEASURED == set(FIN_PER_UNIT_NIGHT),
      "slippage and financing are measured for exactly the same instruments")
runnable = {i for f in ("us_index", "metals") for i in FAMILIES[f]}
check(runnable <= SLIPPAGE_MEASURED,
      "every instrument in the default families has measured costs")
blocked = {i for f in ("eu_index", "apac_index") for i in FAMILIES[f]}
check(not (blocked & SLIPPAGE_MEASURED),
      "and no instrument in the excluded families does")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL WF + CLUSTERING FIX CHECKS PASS")
raise SystemExit(0)
