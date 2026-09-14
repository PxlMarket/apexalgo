"""Is the 2012-2021 trend in ORB profitability real, or is it the cost model?

nas_gap.py section E found NAS100 session_orb rising monotonically from PF 0.290
in 2013 to 1.083 in 2021, with the notebook's 2024-25 window at 1.202. Pooling,
rr and sizing were all ruled out. Period is the cause. The question is WHICH
period effect.

TWO CANDIDATES, and they have opposite implications:

  (a) The market changed. The opening-range breakout genuinely works better now
      than it did in 2013. Then the campaign's decade-average PF understates
      what the strategy does today, and the early years are dragging down a
      figure that is not representative.

  (b) The cost model is wrong for old data. STOP_SLIPPAGE is 4.0 POINTS and the
      spread is ~1.0 POINT, both fixed, both measured from recent live trading.
      NAS100 traded near 2,300 in 2012 and near 16,000 in 2021. If the ORB range
      scales with price (volatility is roughly proportional to level) while the
      cost stays fixed in points, then cost as a share of R fell by ~7x across
      the decade for reasons that have nothing to do with the strategy. The
      "improvement" would be an artefact of applying a 2026 constant to 2012
      prices.

These are distinguishable by measurement. (b) predicts that cost/R falls roughly
in proportion to 1/price and that the ACTUAL quoted spread in the data is flat in
points. (a) predicts the strategy improves even after cost/R is held constant.

The script reports, per year: price level, the REAL quoted spread read off the
bid/ask columns, the ORB stop distance, cost as a percentage of R, and then the
same strategy re-run with a PRICE-PROPORTIONAL cost model instead of a fixed one.

That last run is a diagnostic, NOT a proposed cost model and NOT a result. It
answers one question: how much of the trend survives when the cost stops being
an artefact? Nothing here is a candidate for anything and no gate is involved.

Train+validation only. `store.load()` cannot return holdout data.

  python cost_era.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, spec_for, STOP_SLIPPAGE, SPLIT_DATE
from apexresearch.engine import InstrumentSpec, SizingSpec, simulate
from apexresearch.metrics import stats_row
from apexresearch import strategies as S

INST, GRAN = "NAS100_USD", "M15"
BALANCE = 2000.0

CFG = {"entry": "session_orb", "filter": "none", "exit": "rr_session",
       "family": "us_index", "gran": GRAN,
       "params": {"open_h": 9, "open_m": 30, "close_h": 16, "close_m": 0,
                  "bar_min": 15, "rr": 10}}


def main():
    store = DataStore("data")
    d = store.load(INST, GRAN)
    print(f"{INST} {GRAN}: {len(d):,} bars  {d.time.min().date()} .. "
          f"{d.time.max().date()}   (train+validation, SPLIT_DATE={SPLIT_DATE})")

    spec, est = spec_for(INST, d)
    slip = STOP_SLIPPAGE[INST]
    sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                        risk_pct=None, risk_home=BALANCE * 0.0075, unit_cap=100)
    strat = S.build(CFG)

    # ---- the fixed-cost run, i.e. what the campaign did ----
    tr = simulate(d, strat, CFG["params"], spec, sizing,
                  baseline_equity=BALANCE, detailed=True)
    tr = tr.copy()
    tr["yr"] = pd.to_datetime(tr["close_time"]).dt.year
    tr["stop_dist"] = (tr["entry"] - tr["sl"]).abs()

    d = d.copy()
    d["yr"] = d.time.dt.year
    d["spread"] = d["ac"] - d["bc"]

    print(f"\nfixed cost model: stop_slippage {slip} pts, spread read from data")
    print(f"{'year':<6}{'price':>9}{'real spread':>13}{'stop dist':>11}"
          f"{'cost/R':>9}{'n':>6}{'PF':>8}")
    print("-" * 62)
    rows = []
    for yr, sub in tr.groupby("yr"):
        bars = d[d.yr == yr]
        px = float(bars["mc"].median())
        sp = float(bars["spread"].median())
        sd = float(sub["stop_dist"].median())
        cost_r = (sp + slip) / sd * 100 if sd > 0 else float("nan")
        st = stats_row(sub, baseline=BALANCE)
        rows.append({"yr": yr, "px": px, "sp": sp, "sd": sd,
                     "cost_r": cost_r, "pf": st["pf"], "n": st["trades"]})
        print(f"{yr:<6}{px:>9.0f}{sp:>13.3f}{sd:>11.1f}{cost_r:>8.1f}%"
              f"{st['trades']:>6}{st['pf']:>8.3f}")

    r = pd.DataFrame(rows)
    print(f"\n  price          {r.px.iloc[0]:.0f} -> {r.px.iloc[-1]:.0f}"
          f"   ({r.px.iloc[-1]/r.px.iloc[0]:.1f}x)")
    print(f"  real spread    {r.sp.iloc[0]:.3f} -> {r.sp.iloc[-1]:.3f}"
          f"   ({r.sp.iloc[-1]/max(r.sp.iloc[0],1e-9):.1f}x)")
    print(f"  stop distance  {r.sd.iloc[0]:.1f} -> {r.sd.iloc[-1]:.1f}"
          f"   ({r.sd.iloc[-1]/r.sd.iloc[0]:.1f}x)")
    print(f"  cost as % of R {r.cost_r.iloc[0]:.1f}% -> {r.cost_r.iloc[-1]:.1f}%")
    if r.cost_r.iloc[0] > 0:
        print(f"                 a {r.cost_r.iloc[0]/max(r.cost_r.iloc[-1],1e-9):.1f}x fall")
    print(f"  corr(cost/R, PF)  {r.cost_r.corr(r.pf):+.3f}   "
          f"(strongly negative = the trend tracks the cost artefact)")

    # ---- the diagnostic run: cost proportional to price, not fixed ----
    # Anchored so the LAST year is unchanged, because that is the year the 4.0
    # constant was actually measured in. Earlier years get a proportionally
    # smaller slippage, which is what a fixed BASIS-POINT cost would have been.
    anchor_px = float(r.px.iloc[-1])
    print(f"\ndiagnostic: slippage held at {slip/anchor_px*1e4:.2f} bp of price "
          f"instead of {slip} points")
    print("(anchored on the final year, so that year is unchanged by construction)")
    print(f"{'year':<6}{'slip pts':>10}{'fixed PF':>10}{'prop PF':>10}{'delta':>9}")
    print("-" * 45)
    prop_rows = []
    for yr in r.yr:
        bars = d[d.yr == yr]
        if bars.empty:
            continue
        px = float(bars["mc"].median())
        yslip = slip * px / anchor_px
        yspec = InstrumentSpec(INST, yslip, spec.fin_per_unit_night,
                               spec.fx_gain, spec.fx_loss)
        ytr = simulate(bars.reset_index(drop=True), strat, CFG["params"], yspec,
                       sizing, baseline_equity=BALANCE, detailed=True)
        st = stats_row(ytr, baseline=BALANCE)
        fixed_pf = float(r.loc[r.yr == yr, "pf"].iloc[0])
        if st is None or st["trades"] < 20:
            continue
        prop_rows.append({"yr": yr, "prop_pf": st["pf"], "fixed_pf": fixed_pf})
        print(f"{yr:<6}{yslip:>10.2f}{fixed_pf:>10.3f}{st['pf']:>10.3f}"
              f"{st['pf'] - fixed_pf:>+9.3f}")

    if len(prop_rows) >= 3:
        pr = pd.DataFrame(prop_rows)
        sf = float(np.polyfit(pr.yr, pr.fixed_pf, 1)[0])
        sp_ = float(np.polyfit(pr.yr, pr.prop_pf, 1)[0])
        print(f"\n  PF trend per year, fixed cost:        {sf:+.4f}")
        print(f"  PF trend per year, proportional cost: {sp_:+.4f}")
        if abs(sf) > 1e-9:
            print(f"  the trend retains {sp_/sf*100:.0f}% of its slope once cost "
                  f"stops being a fixed-points artefact")
        print("  CAUTION: every pre-anchor year gets a positive delta BY")
        print("  CONSTRUCTION, so some flattening is guaranteed and means nothing.")
        print("  The number to read is the SLOPE RATIO above, not the deltas.")

    print("\n" + "=" * 62)
    print("HOW TO READ IT")
    print("  Real spread roughly FLAT in points while price rises many-fold, and")
    print("  the proportional-cost column FLATTENS the year-on-year trend")
    print("    -> the improvement was mostly the cost model. The campaign's early")
    print("       years were punished by a constant measured in 2026, and the")
    print("       decade average is not a fair test of the strategy.")
    print("  Trend SURVIVES the proportional-cost run")
    print("    -> the market changed and the strategy really does work better now.")
    print("       That is a claim about regime, and it needs out-of-sample")
    print("       evidence, which this project does not currently have.")
    print("\n  EITHER WAY: 1.083 in 2021 and 1.202 in 2024-25 are both under the")
    print("  1.25 bar. Nothing here promotes anything, and this is a diagnostic,")
    print("  not a proposed cost model. Changing STOP_SLIPPAGE on the strength of")
    print("  one script would be replacing a measured constant with a guess.")


if __name__ == "__main__":
    main()
