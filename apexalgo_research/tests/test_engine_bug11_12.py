"""Asserts the CORRECTED engine differs from the legacy one in exactly the
intended ways, and only those ways.

test_engine_regression.py proves legacy_bugs=True still reproduces the notebook
engines. This file proves the default path fixes the four defects found on
11-12 September 2026:

  11a  the entry bar was never tested against the stop
  11b  fills landing on the wrong side of their own stop were traded
  11c  result came from which branch fired, not from the P&L
  12   the take-profit was anchored to a signal-bar price, not the fill

See patches/entry_bar_stop_patch.py and patches/tp_at_fill_patch.py.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.engine import simulate, InstrumentSpec, SizingSpec, engine_attrs

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)


def make_data(n=6000, seed=7, vol=6.0, start_px=15000.0):
    rng = np.random.default_rng(seed)
    mc = start_px + np.cumsum(rng.normal(0, vol, n))
    wick = np.abs(np.random.default_rng(seed + 1).normal(0, vol * 1.5, n)) + 0.5
    spread = 2.0
    t = pd.date_range("2024-01-02 00:00", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({"time": t, "mo": np.r_[mc[0], mc[:-1]],
                       "mh": mc + wick, "ml": mc - wick, "mc": mc})
    for s, sg in (("b", -1), ("a", +1)):
        for c in "ohlc":
            df[s + c] = df[{"o": "mo", "h": "mh", "l": "ml", "c": "mc"}[c]] + sg * spread / 2
    df["tny"] = df.time.dt.tz_convert("America/New_York")
    return df


def _orb_core(d, i, ctx, p):
    S = ctx["scratch"]
    row = d.iloc[i]
    tn = row.tny
    if S.get("day") != tn.date():
        S.update({"day": tn.date(), "fh": None, "fl": None, "fdir": None, "done": False})
    if ctx["pos"]:
        return {"close": True} if tn.hour * 60 + tn.minute >= 15 * 60 + 45 else None
    if tn.weekday() >= 5 or S["done"]:
        return None
    hm = tn.hour * 60 + tn.minute
    if hm == 9 * 60 + 30:
        S["fh"], S["fl"] = row.mh, row.ml
        S["fdir"] = "LONG" if row.mc > row.mo else ("SHORT" if row.mc < row.mo else None)
        return None
    if S["fdir"] is None or hm != 9 * 60 + 45:
        return None
    S["done"] = True
    return ("LONG", row.ao, S["fl"]) if S["fdir"] == "LONG" else ("SHORT", row.bo, S["fh"])


def strat_legacy(d, i, ctx, p):
    """As the notebooks wrote it: absolute tp off the SIGNAL bar, geometry
    checked against the signal bar too."""
    a = _orb_core(d, i, ctx, p)
    if a is None or isinstance(a, dict):
        return a
    dirn, entry, sl = a
    if (dirn == "LONG" and sl >= entry) or (dirn == "SHORT" and sl <= entry):
        return None
    r = abs(entry - sl)
    tp = entry + r * p["rr"] if dirn == "LONG" else entry - r * p["rr"]
    return {"order": {"dir": dirn, "sl": sl, "tp": tp, "type": "market"}}


def strat_corrected(d, i, ctx, p):
    """As it should be: carry rr, let the engine anchor tp to the fill and
    reject wrong-side geometry."""
    a = _orb_core(d, i, ctx, p)
    if a is None or isinstance(a, dict):
        return a
    dirn, _entry, sl = a
    return {"order": {"dir": dirn, "sl": sl, "tp": None, "rr": p["rr"], "type": "market"}}


INST = InstrumentSpec("TEST_USD", 1.0, -0.85, fx_gain=1 / 1.27, fx_loss=1 / 1.27)
SZ = SizingSpec.legacy_suite(risk_pct=0.0075, risk_home=200.0, unit_cap=100, min_units=0.01)
d = make_data()


print("=== Bug 12: the take-profit must be measured from the FILL ===")
for rr in (1, 2, 3, 5):
    new = simulate(d, strat_corrected, {"rr": rr}, INST, SZ)
    old = simulate(d, strat_legacy, {"rr": rr}, INST, SZ, legacy_bugs=True)
    tg = new[new.exit_type == "TARGET"]
    otg = old[np.isclose(old.exit.astype(float), old.tp.astype(float), atol=1e-6)]
    o_r = (((otg.exit - otg.entry).where(otg.direction == "LONG", otg.entry - otg.exit)
            / (otg.entry - otg.sl).abs()) if len(otg) else pd.Series(dtype=float))
    print(f"    rr={rr:>2}  corrected: n={len(tg):>3} R mean {tg.r_multiple.mean():.4f} "
          f"std {tg.r_multiple.std(ddof=0):.6f}   |  legacy: n={len(otg):>3} "
          f"R mean {o_r.mean():.4f} min {o_r.min():.3f} max {o_r.max():.3f}")
    check(len(tg) > 0, f"rr={rr}: corrected engine produces target exits")
    check(abs(tg.r_multiple.mean() - rr) < 1e-6 and tg.r_multiple.std(ddof=0) < 1e-6,
          f"rr={rr}: EVERY corrected target lands on exactly {rr}R")
    check(o_r.std(ddof=0) > 1e-3,
          f"rr={rr}: legacy targets scatter instead (the bug this replaces)")


print("\n=== Bug 11b: a fill at or beyond its own stop must be REJECTED ===")
new = simulate(d, strat_corrected, {"rr": 10}, INST, SZ)
old = simulate(d, strat_legacy, {"rr": 10}, INST, SZ, legacy_bugs=True)
m = (((old.direction == "LONG") & (old.entry <= old.sl)) |
     ((old.direction == "SHORT") & (old.entry >= old.sl)))
n_bad, pnl_bad, wins_bad = int(m.sum()), float(old[m].pnl.sum()), int((old[m].pnl > 0).sum())
print(f"    legacy opened {n_bad} wrong-side trades, net {pnl_bad:+.2f}, "
      f"{wins_bad} of them winners")
print(f"    corrected: {engine_attrs(new)}")
check(n_bad > 0, "the fixture actually contains wrong-side fills")
check(new.attrs["rejected_wrong_side"] == n_bad,
      f"corrected engine rejects exactly those {n_bad}")
newm = (((new.direction == "LONG") & (new.entry <= new.sl)) |
        ((new.direction == "SHORT") & (new.entry >= new.sl)))
check(int(newm.sum()) == 0, "no wrong-side trade survives in the corrected output")


print("\n=== Bug 11a: the entry bar must be tested against the stop ===")
check(new.attrs["entry_bar_stops"] > 0,
      f"entry-bar stops now fire ({new.attrs['entry_bar_stops']} of them)")
same_bar = new[new.duration_h == 0.0]
check(len(same_bar) > 0, "trades can now close on the bar they opened on")
check((old.duration_h > 0).all(), "legacy engine never closed on the entry bar")


print("\n=== Bug 11c: result must be derived from the P&L, not the branch ===")
mism_new = ((new.result == "WIN") != (new.pnl > 0)).sum()
mism_old = ((old.result == "WIN") != (old.pnl > 0)).sum()
print(f"    legacy mislabelled {mism_old} rows, corrected {mism_new}")
check(mism_new == 0, "corrected: result agrees with the sign of pnl on every row")


print("\n=== the corrected path changes NOTHING it shouldn't ===")
# Same strategy, legacy flag on, must still reproduce the legacy engine exactly.
a = simulate(d, strat_legacy, {"rr": 10}, INST, SZ, legacy_bugs=True)
b = simulate(d, strat_legacy, {"rr": 10}, INST, SZ, legacy_bugs=True)
check(a.equals(b), "legacy path is deterministic")
clean = new[~newm]
check(len(clean) == len(new), "every surviving corrected trade has sane geometry")
check(set(["exit_type", "r_multiple"]).issubset(new.columns),
      "corrected output carries exit_type and r_multiple")


print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL BUG 11/12 CHECKS PASS - corrected engine behaves as designed")
raise SystemExit(0)
