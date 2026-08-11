"""End-to-end funnel test on synthetic data.

Two questions:
  1. does the whole pipeline run without falling over
  2. on data with NO edge by construction (random walk), does the funnel
     correctly produce ~no survivors
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import time
import numpy as np
import pandas as pd

from apexresearch import strategies as S
from apexresearch import funnel as F
from apexresearch.engine import SizingSpec, InstrumentSpec
from apexresearch.data import FAMILIES


def synth(inst, n=30000, seed=1, px=15000.0, vol=6.0):
    """Random walk. No edge exists here. Anything that 'works' is luck."""
    rng = np.random.default_rng(seed)
    mc = px + np.cumsum(rng.normal(0, vol, n))
    wick = np.abs(np.random.default_rng(seed + 99).normal(0, vol * 1.4, n)) + 0.5
    spread = px * 0.00008
    t = pd.date_range("2018-01-01 00:00", periods=n, freq="15min", tz="UTC")
    d = pd.DataFrame({"time": t, "mo": np.r_[mc[0], mc[:-1]],
                      "mh": mc + wick, "ml": mc - wick, "mc": mc, "volume": 100})
    for s, sg in (("b", -1), ("a", +1)):
        for c in "ohlc":
            src = {"o": "mo", "h": "mh", "l": "ml", "c": "mc"}[c]
            d[s + c] = d[src] + sg * spread / 2
    d["tlocal"] = d.time.dt.tz_convert("America/New_York")
    return d


print("building synthetic frames (random walk, zero edge by construction)")
frames, specs = {}, {}
for k, inst in enumerate(FAMILIES["us_index"]):
    frames[(inst, "M15")] = synth(inst, seed=k + 1, px=[15000, 4500, 35000, 2000][k],
                                  vol=[6, 1.5, 12, 1.0][k])
    specs[inst] = (InstrumentSpec(inst, stop_slippage=[4.0, 1.0, 3.0, 0.6][k],
                                  fin_per_unit_night=[-3.4, -0.85, -2.5, -0.4][k],
                                  fx_gain=1 / 1.349, fx_loss=1 / 1.349), False)
print(f"  {len(frames)} frames, {len(frames[('NAS100_USD','M15')])} bars each\n")

cfgs = [c for c in S.generate(families=("us_index",), granularities=("M15",))]
print(f"configs for us_index/M15: {len(cfgs)}")

sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                    risk_pct=0.0075, unit_cap=100)
ctx = {"frames": frames, "specs": specs, "sizing": sizing, "baseline": 2000.0,
       "n_trials": len(cfgs), "data_tag": "synth-v1"}
g = F.Gates()

# time one config to size the real run
t0 = time.time()
r0 = F.evaluate(cfgs[0], ctx, g)
dt = time.time() - t0
print(f"one config (4 instruments x {len(frames[('NAS100_USD','M15')])} bars, "
      f"all gates): {dt:.2f}s  -> died at {r0['died_at']}, "
      f"{r0['stats']['trades']} pooled trades\n")

SUBSET = 120
print(f"running {SUBSET} configs...")
t0 = time.time()
results = []
for i, c in enumerate(cfgs[:SUBSET]):
    results.append(F.evaluate(c, ctx, g))
    if (i + 1) % 30 == 0:
        print(f"  {i+1}/{SUBSET}  {time.time()-t0:.0f}s", flush=True)
results = F.apply_fdr(results, g)
el = time.time() - t0
print(f"done in {el:.0f}s ({el/SUBSET:.2f}s per config)\n")

print("FUNNEL")
print(f"  {'tested':<18} {len(results):>5}")
for row in F.funnel_counts(results)[1:]:
    print(f"  {row['gate']:<18} {row['remaining']:>5}   (-{row['removed']})")

surv = [r for r in results if r["passed"]]
print(f"\nsurvivors on zero-edge data: {len(surv)}")
for r in surv:
    c = r["cfg"]
    print(f"  {c['entry']}/{c['filter']}/{c['exit']} rr={c['params'].get('rr')} "
          f"pf={r['stats']['pf']} dd={r['stats']['max_dd']} n={r['stats']['trades']}")

# how many would a naive PF/DD filter have passed?
naive = sum(1 for r in results
            if r["stats"]["trades"] >= 100 and r["stats"]["pf"] >= 1.25
            and r["stats"]["max_dd"] <= 25)
print(f"\nnaive PF>=1.25 / DD<=25% / N>=100 would have passed: {naive}")
print(f"full funnel passed: {len(surv)}")

ok = len(surv) <= 1
print("\n" + "=" * 60)
print("PASS - funnel rejects a zero-edge universe" if ok
      else f"FAIL - {len(surv)} survivors on random-walk data")
raise SystemExit(0 if ok else 1)
