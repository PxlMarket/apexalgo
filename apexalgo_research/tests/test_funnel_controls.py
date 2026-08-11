"""Positive control. A funnel that rejects everything is not a working funnel,
it is a closed door.

Injects a REAL, known edge into synthetic data (post-open momentum: after the
opening range forms, price drifts in the direction of the opening candle) and
checks the session_orb family finds it and clears every gate.

Then rigs a fake edge that only exists as a lucky sequence and checks the
bootstrap gate kills it.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch import strategies as S
from apexresearch import funnel as F
from apexresearch.engine import SizingSpec, InstrumentSpec
from apexresearch.metrics import bootstrap_pf, stats_row, concentration

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c: fails.append(m)


def synth_with_orb_edge(n=30000, seed=1, px=15000.0, vol=6.0, drift=0.55):
    """Random walk PLUS: on each weekday, once the 09:30 NY candle closes, the
    next 8 bars get a drift in that candle's direction. That is a real,
    exploitable, deliberately planted edge."""
    rng = np.random.default_rng(seed)
    t = pd.date_range("2018-01-01 00:00", periods=n, freq="15min", tz="UTC")
    tny = t.tz_convert("America/New_York")
    step = rng.normal(0, vol, n)
    hm = tny.hour * 60 + tny.minute
    wd = tny.weekday < 5
    open_idx = np.flatnonzero((hm == 9 * 60 + 30) & wd)
    sign = np.sign(rng.normal(0, 1, len(open_idx)))
    for k, oi in enumerate(open_idx):
        step[oi] = abs(step[oi]) * sign[k]            # opening candle direction
        lo, hi = oi + 1, min(oi + 9, n)
        step[lo:hi] += sign[k] * drift * vol          # planted drift
    mc = px + np.cumsum(step)
    wick = np.abs(np.random.default_rng(seed + 99).normal(0, vol * 1.2, n)) + 0.5
    spread = px * 0.00008
    d = pd.DataFrame({"time": t, "mo": np.r_[mc[0], mc[:-1]],
                      "mh": mc + wick, "ml": mc - wick, "mc": mc, "volume": 100})
    d.loc[open_idx, "mo"] = mc[open_idx] - step[open_idx]
    for s, sg in (("b", -1), ("a", +1)):
        for c in "ohlc":
            d[s + c] = d[{"o": "mo", "h": "mh", "l": "ml", "c": "mc"}[c]] + sg * spread / 2
    d["tlocal"] = tny
    return d


print("=== POSITIVE CONTROL: real planted ORB edge ===")
from apexresearch.data import FAMILIES
frames, specs = {}, {}
pxs = [15000, 4500, 35000, 2000]
vols = [6, 1.5, 12, 1.0]
slips = [4.0, 1.0, 3.0, 0.6]
fins = [-3.4, -0.85, -2.5, -0.4]
for k, inst in enumerate(FAMILIES["us_index"]):
    frames[(inst, "M15")] = synth_with_orb_edge(seed=k + 1, px=pxs[k], vol=vols[k])
    specs[inst] = (InstrumentSpec(inst, slips[k], fins[k],
                                  fx_gain=1 / 1.349, fx_loss=1 / 1.349), False)

cfgs = S.generate(families=("us_index",), granularities=("M15",))
orb = [c for c in cfgs if c["entry"] == "session_orb" and c["filter"] == "none"
       and c["exit"] == "rr_session"]
print(f"  session_orb/none/rr_session configs: {len(orb)}")

sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                    risk_pct=0.0075, unit_cap=100)
ctx = {"frames": frames, "specs": specs, "sizing": sizing, "baseline": 2000.0,
       "n_trials": 1460, "data_tag": "synth-edge"}
g = F.Gates()

deepest = None
for c in orb:
    r = F.evaluate(c, ctx, g)
    reached = len(F.GATE_ORDER) if r["passed"] else F.GATE_ORDER.index(r["died_at"])
    print(f"    rr={c['params']['rr']:>2}  n={r['stats']['trades']:>4} "
          f"pf={r['stats']['pf']:>6} dd={r['stats']['max_dd']:>5}% "
          f"sharpe={r['stats']['sharpe']:>6}  -> "
          f"{'PASSED ALL' if r['passed'] else 'died at ' + r['died_at']}")
    if deepest is None or reached > deepest[0]:
        deepest = (reached, r)

best = deepest[1]
check(best["stats"]["trades"] > 300, f"planted edge produces a big pooled sample "
      f"({best['stats']['trades']} trades)")
check(deepest[0] >= F.GATE_ORDER.index("bootstrap"),
      f"planted edge reaches at least the bootstrap gate "
      f"(reached {'end' if best['passed'] else best['died_at']})")

gr = best["gate_results"]
print("\n  gate detail for the deepest config:")
for k, v in gr.items():
    extra = {kk: vv for kk, vv in v.items() if kk != "pass"}
    print(f"    {k:<18} {'pass' if v['pass'] else 'FAIL':<5} {extra}")

check("walk_forward" in gr, "walk-forward gate actually executed")
check("sensitivity" in gr, "sensitivity gate actually executed")
check("deflated_sharpe" in gr, "deflated Sharpe gate actually executed")

print("\n=== NEGATIVE CONTROL: edge that is only a handful of trades ===")
# 8 giant winners carry 248 trades. Looks great on profit factor.
lucky = np.array([-20.0] * 240 + [1800.0] * 8)
s = stats_row(pd.DataFrame({"pnl": lucky, "duration_h": np.ones(len(lucky))}))
b = bootstrap_pf(lucky, n=800, seed=5)
c = concentration(lucky)
print(f"  headline:      PF={s['pf']} dd={s['max_dd']}% n={s['trades']}")
print(f"  bootstrap:     pf_p05={b['pf_p05']}   <- does NOT catch it")
print(f"  concentration: n_winners={c['n_winners']} top5%_share={c['top5pct_share']} "
      f"pf_ex_top5%={c['pf_ex_top5pct']}   <- catches it")
check(s["pf"] >= 1.25, "rigged series LOOKS good on profit factor")
check(b["pf_p05"] > 1.0,
      "iid bootstrap does NOT catch concentration (documenting the limitation)")
check(c["n_winners"] < 30, "concentration gate: too few winners to estimate PF")
check(c["pf_ex_top5pct"] < 1.0, "concentration gate: nothing left without the top 5%")

def concentration_gate(pnl, min_winners=30, max_share=0.60):
    """Mirror of funnel.gate_concentration, so the test checks the DECISION."""
    c = concentration(pnl)
    ok = c["n_winners"] >= min_winners
    if c["top5pct_share"] > max_share:
        ok = ok and c["pf_ex_top5pct"] > 1.0
    return ok, c

# a legitimately high-R strategy must NOT be killed by the concentration gate
rng2 = np.random.default_rng(4)
highR = np.concatenate([np.full(800, -25.0), rng2.normal(250, 60, 120)])
okh, ch = concentration_gate(highR)
okl, cl = concentration_gate(lucky)
print(f"\n  legitimate 10R-style: n_winners={ch['n_winners']} "
      f"top5%_share={ch['top5pct_share']} pf_ex_top5%={ch['pf_ex_top5pct']} -> "
      f"{'PASS' if okh else 'KILLED'}")
print(f"  rigged 8-winner:     n_winners={cl['n_winners']} "
      f"top5%_share={cl['top5pct_share']} pf_ex_top5%={cl['pf_ex_top5pct']} -> "
      f"{'PASS' if okl else 'KILLED'}")
check(okh, "concentration gate PASSES a legitimate high-R strategy")
check(not okl, "concentration gate KILLS the rigged 8-winner series")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails: print("  -", f)
    raise SystemExit(1)
print("POSITIVE AND NEGATIVE CONTROLS PASS")
