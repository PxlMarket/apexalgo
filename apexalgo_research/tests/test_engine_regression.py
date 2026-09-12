"""Proves the packaged engine in LEGACY MODE is identical to both notebook engines.

Not "similar metrics". Identical trades, row for row, on synthetic data
designed to hit every branch: stop exits, target exits, session-close exits,
both directions, limit orders that expire, sizes that fall below the floor.

EVERY simulate() call here passes legacy_bugs=True on purpose. That flag
reproduces the four pre-September-2026 defects (Bugs 11a/b/c and 12) so the
historical batch 1-8 results stay reproducible and auditable.

The DEFAULT engine path is corrected and is NOT expected to match. It rejects
fills landing on the wrong side of their own stop and it tests the entry bar
against the stop, so trade counts legitimately differ (44 vs 40 on this
fixture). That divergence is asserted in tests/test_engine_bug11_12.py.

If these checks start failing, the LEGACY path has drifted, which means the
historical record is no longer reproducible. That is a real failure. Do not
"fix" it by relaxing the comparison.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.engine import simulate, InstrumentSpec, SizingSpec
import reference_engines as ref


def make_data(n=6000, seed=7, vol=6.0, start_px=15000.0):
    rng = np.random.default_rng(seed)
    mc = start_px + np.cumsum(rng.normal(0, vol, n))
    rng2 = np.random.default_rng(seed + 1)
    wick = np.abs(rng2.normal(0, vol * 1.5, n)) + 0.5
    spread = 2.0
    t = pd.date_range("2024-01-02 00:00", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame({
        "time": t,
        "mo": np.r_[mc[0], mc[:-1]], "mh": mc + wick, "ml": mc - wick, "mc": mc,
    })
    df["bo"] = df.mo - spread / 2; df["bh"] = df.mh - spread / 2
    df["bl"] = df.ml - spread / 2; df["bc"] = df.mc - spread / 2
    df["ao"] = df.mo + spread / 2; df["ah"] = df.mh + spread / 2
    df["al"] = df.ml + spread / 2; df["ac"] = df.mc + spread / 2
    df["tny"] = df.time.dt.tz_convert("America/New_York")
    return df


# The validated NY-open ORB, verbatim from apexalgo_us_risk_sweep.ipynb
def strat_nyorb(d, i, ctx, p):
    S = ctx["scratch"]
    if "day" not in S: S["day"] = None
    row = d.iloc[i]; tn = row.tny
    if S["day"] != tn.date(): S.update({"day": tn.date(), "fh": None, "fl": None, "fdir": None, "done": False})
    if ctx["pos"]:
        if tn.hour * 60 + tn.minute >= 15 * 60 + 45: return {"close": True}
        return None
    if tn.weekday() >= 5 or S["done"]: return None
    hm = tn.hour * 60 + tn.minute
    if hm == 9 * 60 + 30:
        S["fh"], S["fl"] = row.mh, row.ml
        S["fdir"] = "LONG" if row.mc > row.mo else ("SHORT" if row.mc < row.mo else None); return None
    if S["fdir"] is None or hm != 9 * 60 + 45: return None
    S["done"] = True
    if S["fdir"] == "LONG":
        entry, sl = row.ao, S["fl"]
        if sl >= entry: return None
        return {"order": {"dir": "LONG", "sl": sl, "tp": entry + (entry - sl) * p["rr"]}}
    entry, sl = row.bo, S["fh"]
    if sl <= entry: return None
    return {"order": {"dir": "SHORT", "sl": sl, "tp": entry - (sl - entry) * p["rr"]}}


# suite-engine variant: needs explicit "type", and a limit order path
def strat_nyorb_suite(d, i, ctx, p):
    a = strat_nyorb(d, i, ctx, p)
    if a and "order" in a:
        a["order"] = dict(a["order"], type="market")
    return a


def strat_limit_retest(d, i, ctx, p):
    """Exercises the limit-order fill and expiry branches."""
    a = strat_nyorb(d, i, ctx, p)
    if a and "order" in a:
        row = d.iloc[i]
        px = row.ao - p.get("off", 5.0) if a["order"]["dir"] == "LONG" else row.bo + p.get("off", 5.0)
        a["order"] = dict(a["order"], type="limit", price=px, expiry=3)
    return a


INST = "TEST_USD"
CASES = [
    # (label, risk_gbp, rr, slippage, financing, cap)
    ("dow-like 1.0%", 100.0, 5, 3.0, -2.5, 100),
    ("dow-like 0.25%", 25.0, 5, 3.0, -2.5, 100),
    ("dow-like 0.15%", 15.0, 10, 3.0, -2.5, 100),
    ("tight cap", 50.0, 10, 1.0, -0.85, 3),
    ("no financing", 100.0, 3, 0.0, 0.0, 100),
]


def cmp_frames(a, b, label, cols):
    if len(a) != len(b):
        return f"{label}: TRADE COUNT {len(a)} vs {len(b)}"
    if len(a) == 0:
        return None
    for c in cols:
        x, y = a[c].reset_index(drop=True), b[c].reset_index(drop=True)
        if x.dtype.kind in "fc":
            bad = ~np.isclose(x.astype(float), y.astype(float), rtol=0, atol=1e-9)
        else:
            bad = x.astype(str) != y.astype(str)
        if bad.any():
            j = int(np.argmax(bad.values))
            return f"{label}: col '{c}' row {j}: {x.iloc[j]!r} vs {y.iloc[j]!r} ({int(bad.sum())} rows differ)"
    return None


def main():
    d = make_data()
    fails, checks = [], 0

    print(f"synthetic frame: {len(d)} bars, "
          f"{d.time.min().date()} to {d.time.max().date()}\n")

    # ---------- 1. packaged engine vs FastFrame (batch 7/8) ----------
    print("=== packaged engine (legacy_bugs=True) vs FastFrame engine (batches 7-8, dow_orb) ===")
    for label, risk, rr, slip, fin, cap in CASES:
        ref.STOP_SLIPPAGE = {INST: slip}
        ref.FIN_PER_UNIT_NIGHT = {INST: fin}
        ref.UNIT_CAP = {INST: cap}
        ref.GBPUSD_RATE = 1.27
        exp = ref.simulate_fast(d, strat_nyorb, {"rr": rr}, INST, risk)

        inst = InstrumentSpec(INST, slip, fin, fx_gain=1 / 1.27, fx_loss=1 / 1.27)
        sz = SizingSpec.legacy_fast(risk_home=risk, unit_cap=cap)
        got = simulate(d, strat_nyorb, {"rr": rr}, inst, sz, detailed=False,
                       legacy_bugs=True)
        got = got.rename(columns={"pnl": "pnl_gbp"})

        err = cmp_frames(exp, got, label, ["close_time", "pnl_gbp", "result", "duration_h"])
        checks += 1
        print(f"  {'FAIL' if err else 'ok  '}  {label:16s} trades={len(exp):4d} "
              f"pnl={exp.pnl_gbp.sum() if len(exp) else 0:10.2f}")
        if err: fails.append(err)

    # ---------- 2. packaged engine vs suite engine (batch 1) ----------
    print("\n=== packaged engine (legacy_bugs=True) vs suite engine (batch 1, nas_orb/spx_orb) ===")
    suite_cases = [
        ("flat risk, min 0.1", None, 200.0, 0.1),
        ("risk_pct 0.75%", 0.0075, 200.0, 0.01),
        ("risk_pct 1.0%", 0.01, 200.0, 0.01),
        ("risk_pct 0.25%", 0.0025, 200.0, 0.01),
    ]
    for label, rpct, rgbp, mu in suite_cases:
        ref.STOP_SLIPPAGE = {INST: 1.0}
        ref.FIN_PER_UNIT_NIGHT = {INST: -0.85}
        ref.UNIT_CAP = {INST: 100}
        ref.RISK_GBP = rgbp
        ref.BASELINE_GBP = 10000.0
        exp = ref.simulate_suite(d, strat_nyorb_suite, {"rr": 10}, INST,
                                 risk_pct=rpct, min_units=mu)

        inst = InstrumentSpec(INST, 1.0, -0.85, fx_gain=1 / 1.27, fx_loss=1 / 1.27)
        sz = SizingSpec.legacy_suite(risk_pct=rpct, risk_home=rgbp, unit_cap=100, min_units=mu)
        got = simulate(d, strat_nyorb_suite, {"rr": 10}, inst, sz, baseline_equity=10000.0,
                       legacy_bugs=True)
        got = got.rename(columns={"pnl": "pnl_gbp"})

        err = cmp_frames(exp, got, label,
                         ["close_time", "pnl_gbp", "result", "duration_h",
                          "open_time", "direction", "entry", "sl", "tp", "exit", "units"])
        checks += 1
        print(f"  {'FAIL' if err else 'ok  '}  {label:20s} trades={len(exp):4d} "
              f"pnl={exp.pnl_gbp.sum() if len(exp) else 0:10.2f}")
        if err: fails.append(err)

    # ---------- 3. limit-order path ----------
    print("\n=== limit order fill + expiry path (suite engine only) ===")
    ref.STOP_SLIPPAGE = {INST: 1.0}; ref.FIN_PER_UNIT_NIGHT = {INST: -0.85}
    ref.UNIT_CAP = {INST: 100}; ref.RISK_GBP = 200.0
    exp = ref.simulate_suite(d, strat_limit_retest, {"rr": 5, "off": 8.0}, INST,
                             risk_pct=0.01, min_units=0.01)
    inst = InstrumentSpec(INST, 1.0, -0.85, fx_gain=1 / 1.27, fx_loss=1 / 1.27)
    sz = SizingSpec.legacy_suite(risk_pct=0.01, risk_home=200.0, unit_cap=100, min_units=0.01)
    got = simulate(d, strat_limit_retest, {"rr": 5, "off": 8.0}, inst, sz,
                   legacy_bugs=True).rename(columns={"pnl": "pnl_gbp"})
    err = cmp_frames(exp, got, "limit retest", ["close_time", "pnl_gbp", "result", "entry", "exit", "units"])
    checks += 1
    print(f"  {'FAIL' if err else 'ok  '}  limit retest         trades={len(exp):4d}")
    if err: fails.append(err)

    # ---------- 4. multiple seeds ----------
    print("\n=== 6 more random series, FastFrame parity ===")
    for s in range(11, 17):
        dd = make_data(n=4000, seed=s, vol=4 + s % 5)
        ref.STOP_SLIPPAGE = {INST: 3.0}; ref.FIN_PER_UNIT_NIGHT = {INST: -2.5}
        ref.UNIT_CAP = {INST: 100}
        exp = ref.simulate_fast(dd, strat_nyorb, {"rr": 5}, INST, 25.0)
        inst = InstrumentSpec(INST, 3.0, -2.5, fx_gain=1 / 1.27, fx_loss=1 / 1.27)
        got = simulate(dd, strat_nyorb, {"rr": 5}, inst,
                       SizingSpec.legacy_fast(25.0, 100), detailed=False,
                       legacy_bugs=True).rename(columns={"pnl": "pnl_gbp"})
        err = cmp_frames(exp, got, f"seed {s}", ["close_time", "pnl_gbp", "result", "duration_h"])
        checks += 1
        print(f"  {'FAIL' if err else 'ok  '}  seed {s:2d}              trades={len(exp):4d}")
        if err: fails.append(err)

    print("\n" + "=" * 60)
    if fails:
        print(f"{len(fails)}/{checks} CHECKS FAILED")
        for f in fails: print("  -", f)
        return 1
    print(f"ALL {checks} CHECKS PASS - legacy path is trade-for-trade identical "
          f"to the notebook engines")
    print("(the corrected default path deliberately differs - see test_engine_bug11_12.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
