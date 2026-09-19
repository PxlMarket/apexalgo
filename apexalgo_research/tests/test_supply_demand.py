"""Tests for the supply_demand entry primitive.

The claim: a consolidation (base) followed by an impulsive move away leaves
unfilled orders behind, so price returning to that base tends to continue in the
impulse direction.

These tests do NOT ask whether the claim is true. That is the funnel's job.
They ask whether the code implements the claim as stated, and in particular
whether it can see the future.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.strategies import _sd_zones, entry_supply_demand, ind_atr, ENTRIES, build
from apexresearch.engine import InstrumentSpec, SizingSpec, simulate

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


def frame(bars, start="2020-01-06 09:30", spread=1.0):
    """bars: list of (o,h,l,c). Builds a valid OHLC frame with a real spread."""
    t = pd.date_range(start, periods=len(bars), freq="15min", tz="UTC")
    o, h, l, c = map(np.array, zip(*bars))
    assert (h >= np.maximum(o, c)).all() and (l <= np.minimum(o, c)).all(), "invalid OHLC"
    df = pd.DataFrame({"time": t, "volume": 100, "mo": o, "mh": h, "ml": l, "mc": c})
    for s, sg in (("b", -1), ("a", 1)):
        for k, src in zip("ohlc", ("mo", "mh", "ml", "mc")):
            df[s + k] = df[src] + sg * spread / 2
    df["tlocal"] = df.time.dt.tz_convert("America/New_York")
    return df


P = {"base_n": 3, "base_atr": 1.0, "impulse_atr": 2.0, "expiry": 96, "stop_buf": 0.25}

print("=== 1. a base plus an impulse creates a zone; noise does not ===")
# 20 quiet bars (the base region), then one large up bar, then a drift back.
quiet = [(100, 100.4, 99.6, 100)] * 20
impulse = [(100, 106, 99.9, 105.5)]
back = [(105.5 - i * 0.5, 105.7 - i * 0.5, 105.2 - i * 0.5, 105.4 - i * 0.5)
        for i in range(12)]
d = frame(quiet + impulse + back)
z = _sd_zones(d, P)
print(f"    zones found: {len(z)}")
check(len(z) >= 1, "an impulse away from a quiet base creates at least one zone")
if z:
    z0 = z[0]
    print(f"    first zone: {z0['dir']} [{z0['lo']:.2f}, {z0['hi']:.2f}] "
          f"ready={z0['ready']} dies={z0['dies']}")
    check(z0["dir"] == "LONG", "an UP impulse makes a demand (LONG) zone")
    check(z0["lo"] <= 100 <= z0["hi"], "the zone brackets the base price")

flat = frame([(100, 100.4, 99.6, 100)] * 60)
check(len(_sd_zones(flat, P)) == 0, "a flat market with no impulse creates NO zones")

print("\n=== 2. NO LOOKAHEAD: a zone is not usable before its impulse closed ===")
if z:
    # base is bars 17-19 (quiet), impulse is bar 20, so ready must be 21:
    # bar 20 begins INSIDE the base, so letting it trigger would be entering on
    # the departure rather than the retest.
    impulse_bar = 20            # base is bars 17-19, impulse is bar 20
    check(z[0]["ready"] == impulse_bar + 1,
          "ready is the bar AFTER the impulse bar, so the impulse cannot fire it")
    check(entry_supply_demand(d, impulse_bar, {"scratch": {}, "pos": None}, P) is None,
          "the impulse bar itself returns no order even though its low is in the zone")
    ctx = {"scratch": {}, "pos": None}
    early = [entry_supply_demand(d, i, ctx, P) for i in range(0, impulse_bar + 1)]
    check(all(e is None for e in early),
          "no order is returned on any bar before the impulse had closed")

print("\n=== 3. an order fires only when price RETURNS to the zone ===")
ctx = {"scratch": {}, "pos": None}
orders = [(i, entry_supply_demand(d, i, ctx, P)) for i in range(len(d))]
hit = [(i, o) for i, o in orders if o]
print(f"    orders: {len(hit)}")
if hit:
    i0, o0 = hit[0]
    print(f"    first at bar {i0}: {o0['dir']} sl={o0['sl']:.2f}  "
          f"(bar low {d.ml.iat[i0]:.2f}, zone hi {z[0]['hi']:.2f})")
    check(d.ml.iat[i0] <= z[0]["hi"], "the triggering bar actually touched the zone")
    check(o0["sl"] < z[0]["lo"], "the LONG stop sits BEYOND the far edge of the zone")
    zw = z[0]["hi"] - z[0]["lo"]
    check(abs((z[0]["lo"] - o0["sl"]) - P["stop_buf"] * zw) < 1e-9,
          "the pad is exactly stop_buf x zone width")
check(len(hit) <= len(z), "a zone fires at most once (used-once rule)")

print("\n=== 4. a zone expires, and is invalidated if price breaks through ===")
short_exp = dict(P, expiry=2)
ctx = {"scratch": {}, "pos": None}
n_exp = sum(1 for i in range(len(d)) if entry_supply_demand(d, i, ctx, short_exp))
print(f"    orders with expiry=2: {n_exp}  vs expiry=96: {len(hit)}")
check(n_exp <= len(hit), "a short expiry cannot produce MORE orders than a long one")

crash = quiet + impulse + [(105, 105.2, 90, 90.5)] + [(90, 90.4, 89.6, 90)] * 10
dc = frame(crash)
ctx = {"scratch": {}, "pos": None}
n_crash = sum(1 for i in range(len(dc)) if entry_supply_demand(dc, i, ctx, P))
check(n_crash == 0, "a demand zone broken clean through never fires")

print("\n=== 5. base_atr controls the stop distance (the cost-fraction claim) ===")
wide = dict(P, base_atr=3.0)
zw_narrow = [zz["hi"] - zz["lo"] for zz in _sd_zones(d, P)]
zw_wide = [zz["hi"] - zz["lo"] for zz in _sd_zones(d, wide)]
print(f"    zone widths: base_atr=1.0 -> {len(zw_narrow)} zones, "
      f"base_atr=3.0 -> {len(zw_wide)} zones")
check(len(zw_wide) >= len(zw_narrow),
      "a looser base_atr admits at least as many zones")

print("\n=== 6. it runs through the real engine without exploding ===")
rng = np.random.default_rng(3)
n = 4000
sub = np.exp(np.log(100) + np.cumsum(rng.normal(0, 0.0012, n * 8))).reshape(n, 8)
bars = [(r[0], r.max(), r.min(), r[-1]) for r in sub]
big = frame(bars)
cfg = {"entry": "supply_demand", "filter": "none", "exit": "rr_session",
       "family": "us_index", "gran": "M15",
       "params": dict(P, rr=3, open_h=9, open_m=30, close_h=16, close_m=0)}
spec = InstrumentSpec("TEST", 0.05, 0.0, 1.0, 1.0)
sz = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                risk_pct=None, risk_home=15.0, unit_cap=100)
tr = simulate(big, build(cfg), cfg["params"], spec, sz,
              baseline_equity=2000.0, detailed=True)
print(f"    {len(tr)} trades on a 4000-bar random walk")
check(len(tr) > 0, "the primitive produces trades through the engine")
if len(tr):
    ok_geom = (((tr.direction == "LONG") & (tr.sl < tr.entry)) |
               ((tr.direction == "SHORT") & (tr.sl > tr.entry))).all()
    check(bool(ok_geom), "every trade has a stop on the correct side of its entry")

check("supply_demand" in ENTRIES, "the primitive is registered in ENTRIES")
vs = [v.get("base_atr") for v in ENTRIES["supply_demand"]["variants"]]
check(len(vs) == 2 and None not in vs,
      f"base_atr is a variant ({vs[0]} and {vs[1]}), not an assumption")
neigh = ENTRIES["supply_demand"]["neigh"]
print(f"    neighbours: {neigh}")
# A neighbour that produces NO trades scores PF 0 and fails gate_sensitivity,
# which reads as "fragile edge" when it means "undefined neighbour".
rng2 = np.random.default_rng(3)
nb = 20000
sub2 = np.exp(np.log(100) + np.cumsum(rng2.normal(0, 0.0012, nb * 8))).reshape(nb, 8)
probe = pd.DataFrame({"mo": sub2[:, 0], "mh": sub2.max(1),
                      "ml": sub2.min(1), "mc": sub2[:, -1]})
empty = []
for base_atr in vs:
    for k, alts in neigh.items():
        for a in alts:
            q = dict(P, base_atr=base_atr, **{k: a})
            if len(_sd_zones(probe, q)) == 0:
                empty.append(f"base_atr={base_atr} {k}={a}")
check(not empty,
      "every sensitivity neighbour produces at least one zone" +
      (f"  EMPTY: {empty}" if empty else ""))

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL SUPPLY/DEMAND CHECKS PASS")
raise SystemExit(0)
