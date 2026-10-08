"""Controls for funding_rule.py, before it touches real prices.

1. ACCOUNTING, against figures worked out by hand on tiny series with a flat
   price: fees, funding received short, funding paid long, the settlement at
   the entry decision NOT charged, price P&L on a move, flips, missing z,
   and a position still open when the data ends.
2. ALIGNMENT: fills land on the screen's own entry bar.
3. NULL: funding unrelated to price must fail the gates.
4. POSITIVE: funding that genuinely drives price must pass all three,
   at the REAL hourly volatility (a calmer fixture hid the first gate set's flaw).
5. STRESS: doubling costs must lower the profit factor.

Thresholds and hand figures written before the first run.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from funding_rule import simulate, metrics, evaluate, schedule, target, START_EQUITY, GATES
from funding_screen import trailing_z

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


def tiny(prices, rates):
    """Hourly bars from 2021-01-01 00:00 and settlements at 00, 08, 16 UTC."""
    t = pd.date_range("2021-01-01", periods=len(prices), freq="h", tz="UTC")
    frame = pd.DataFrame({"time": t, "mc": np.asarray(prices, dtype=float)})
    st = pd.date_range("2021-01-01", periods=len(rates), freq="8h", tz="UTC")
    return frame, pd.DataFrame({"avail_time": st, "rate": np.asarray(rates, dtype=float)})


print("=== 1. accounting against hand-worked figures ===")
fr, fu = tiny([100.0] * 60, [1e-4] * 7)
r = simulate(fr, fu, np.array([0, 2, 0.5, -0.1, 0, 0, 0]))
# short 100 units at 100: fee 6. Settlements 2 and 3 each pay the short +1. Exit fee 6.
check(np.isclose(r["equity"][-1], START_EQUITY - 6 + 1 + 1 - 6), "short, flat price: 10000 - 6 + 1 + 1 - 6 = 9990")
check(np.isclose(r["funding"], 2.0), "funding received short: exactly +2")
check(np.isclose(r["fees"], 12.0), "fees: exactly 12")
check(len(r["trades"]) == 1 and np.isclose(r["trades"].pnl.iloc[0], -10.0), "one trade, net -10")
check(np.isclose(r["equity"][:9].max(), START_EQUITY), "no funding charged before the entry fill")

r = simulate(fr, fu, np.array([0, -2, -0.5, 0.1, 0, 0, 0]))
check(np.isclose(r["equity"][-1], START_EQUITY - 6 - 1 - 1 - 6), "long pays positive funding: 9986")

fr2, fu2 = tiny([100.0] * 9 + [90.0] * 51, [0.0] * 7)
r = simulate(fr2, fu2, np.array([0, 2, 0.5, -0.1, 0, 0, 0]))
check(np.isclose(r["equity"][-1], START_EQUITY + 1000 - 6 - 100 * 90 * 6e-4),
      "short 100 units from 100 to 90: +1000 - 6 - 5.4 = 10988.6")

r = simulate(fr, fu, np.array([0, 2, -2, 0.1, 0, 0, 0]))
check(len(r["trades"]) == 2 and list(r["trades"].dir) == [-1, 1], "z jumps +2 to -2: exit short, enter long")
check(np.isclose(r["fees"], 6 * 4, rtol=1e-3), "a flip pays both sides: four fees in total")

r = simulate(fr, fu, np.array([0, 2, np.nan, np.nan, -0.5, 0, 0]))
sch = schedule(fr, fu)
check(len(r["trades"]) == 1 and r["trades"].exit_i.iloc[0] == sch["fill"][4], "missing z holds the position")

r = simulate(fr, fu, np.array([0, 2, 2, 2, 2, 2, 2]))
check(len(r["trades"]) == 1 and r["trades"].exit_i.iloc[0] == len(fr) - 1,
      "a position still open at the end is closed on the last bar")
check(np.isclose(r["fees"], 12.0), "...and charged its exit fee")

check([target(0, v) for v in (0.5, 1.01, -1.01, np.nan)] == [0, -1, 1, 0], "flat: enters only beyond +/-1")
check([target(-1, v) for v in (0.01, 0.0, -0.5)] == [-1, 0, 0], "short exits at z <= 0")
check([target(1, v) for v in (-0.01, 0.0, 3.0)] == [1, 0, -1], "long exits at z >= 0, and can flip at once")

print("\n=== 2. alignment with the screen ===")
t = pd.Series(pd.date_range("2021-01-01", periods=48, freq="h", tz="UTC"))
jit = pd.DataFrame({"avail_time": pd.date_range("2021-01-01 08:00", periods=3, freq="8h", tz="UTC")
                    + pd.Timedelta(milliseconds=47), "rate": 0.0})
s2 = schedule(pd.DataFrame({"time": t, "mc": 1.0}), jit)
check(list(t.iloc[s2["fill"]].dt.hour) == [8, 16, 0],
      "settlement at 08:00:00.047 fills on the bar opening 08:00 (closes 09:00)")
check(list(t.iloc[s2["settle"]].dt.hour) == [7, 15, 23],
      "...and its funding is priced on the bar closing at 08:00")

print("\n=== 3-5. synthetic markets at REAL volatility ===")
from funding_fixtures import market
null = evaluate(*market(0.0074, 0.0, 11)[:2], "NULL")
pos = evaluate(*market(0.0074, 0.04, 12)[:2], "POS")
for lab, x in (("null", null), ("positive", pos)):
    m, ms = x["m"], x["stress"]
    print(f"    {lab:<9} trades {m['trades']:>4}  PF {m['pf']:.3f}  DD at 1x {m['max_dd']:.1%}  "
          f"PF@12bp {ms['pf']:.3f}  passes {x['passes']}")
check(not null["passes"], "NULL: unrelated funding fails the gates")
check(null["m"]["pf"] < GATES["pf"], "NULL: its profit factor is below 1.25")
check(pos["passes"], "POSITIVE: genuine funding information passes all three gates")
check(null["stress"]["pf"] < null["m"]["pf"] and pos["stress"]["pf"] < pos["m"]["pf"],
      "STRESS: doubling costs lowers the profit factor in both")
check(set(GATES) == {"pf", "trades", "pf_stress"} and GATES["trades"] == 30,
      "the gates are the revised three (drawdown reported, not gated)")
check(pos["m"]["max_dd"] > 0.25 or pos["m"]["trades"] < 100,
      "the FIRST gate set would have failed this genuine edge (why it was revised)")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for m in fails:
        print("  -", m)
    raise SystemExit(1)
print("ALL FUNDING RULE CHECKS PASS")
raise SystemExit(0)
