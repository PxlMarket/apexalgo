"""Where does the money actually go?

The 13 Sep 2026 campaign returned median PF 0.576 and a negative per-trade Sharpe
on 717 of 718 configs. Two explanations fit that equally well from the outside:

  (a) execution cost genuinely dominates at this account size, especially on
      M15 where the stop is a few multiples of the spread, or
  (b) a cost is being charged twice, or on the wrong side, or in the wrong
      units, and every result in the campaign is wrong.

Staring at the distribution cannot separate them. Re-running one config with
each cost component switched off can, because the components are additive and
independent.

FOUR RUNS PER CONFIG:
  full      as the campaign ran it
  no_slip   stop_slippage = 0
  no_fin    fin_per_unit_night = 0
  mid       bid = ask = mid, i.e. zero spread, AND no slippage, AND no financing

`mid` is the control. With every cost removed the strategy is being judged on
price movement alone. A zero-edge strategy should land near PF 1.0 there. If it
does, the costs are real and the campaign stands. If `mid` is still far below
1.0, the losses are NOT costs and something in the engine or the strategy is
wrong, and the campaign result is void.

  python cost_decomposition.py
  python cost_decomposition.py NAS100_USD M15
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, spec_for, STOP_SLIPPAGE, FIN_PER_UNIT_NIGHT
from apexresearch.engine import InstrumentSpec, SizingSpec, simulate
from apexresearch.metrics import stats_row
from apexresearch import strategies as S

BALANCE = 2000.0
RISK_PCT = 0.0075


def to_mid(df: pd.DataFrame) -> pd.DataFrame:
    """Zero-spread copy: bid and ask both collapse onto mid."""
    out = df.copy()
    for c in "ohlc":
        out["b" + c] = out["m" + c]
        out["a" + c] = out["m" + c]
    return out


def variants(inst: str, base: InstrumentSpec):
    yield "full", base, False
    yield "no_slip", InstrumentSpec(inst, 0.0, base.fin_per_unit_night,
                                    base.fx_gain, base.fx_loss), False
    yield "no_fin", InstrumentSpec(inst, base.stop_slippage, 0.0,
                                   base.fx_gain, base.fx_loss), False
    yield "mid", InstrumentSpec(inst, 0.0, 0.0, base.fx_gain, base.fx_loss), True


def run_one(cfg, df, inst, base, sizing):
    strat = S.build(cfg)
    row = {}
    for label, spec, use_mid in variants(inst, base):
        d = to_mid(df) if use_mid else df
        tr = simulate(d, strat, cfg["params"], spec, sizing,
                      baseline_equity=BALANCE, detailed=True)
        s = stats_row(tr, baseline=BALANCE)
        row[label] = s
    return row


def cost_scale(df: pd.DataFrame, inst: str, trades: pd.DataFrame) -> dict:
    """How big is the cost relative to the risk being taken? This is the number
    that decides whether (a) is plausible: if spread + slippage is 30% of the
    stop distance, no edge of any kind survives."""
    spread = float((df["ac"] - df["bc"]).median())
    slip = STOP_SLIPPAGE.get(inst, float("nan"))
    out = {"median_spread": round(spread, 4), "stop_slippage": slip}
    if trades is not None and not trades.empty and "entry" in trades and "sl" in trades:
        stop_dist = (trades["entry"] - trades["sl"]).abs().median()
        out["median_stop_distance"] = round(float(stop_dist), 4)
        if stop_dist > 0:
            out["spread_as_pct_of_R"] = round(spread / stop_dist * 100, 1)
            out["slip_as_pct_of_R"] = round(slip / stop_dist * 100, 1)
            out["total_cost_pct_of_R"] = round((spread + slip) / stop_dist * 100, 1)
    return out


def main():
    inst = sys.argv[1] if len(sys.argv) > 2 else "NAS100_USD"
    gran = sys.argv[2] if len(sys.argv) > 2 else "M15"
    store = DataStore("data")
    df = store.load(inst, gran)
    print(f"{inst} {gran}: {len(df):,} bars  "
          f"{df.time.min().date()} .. {df.time.max().date()}")

    base, est = spec_for(inst, df)
    print(f"  stop_slippage={base.stop_slippage}  "
          f"fin_per_unit_night={base.fin_per_unit_night}  "
          f"costs_estimated={est}")
    print(f"  median spread: {(df['ac'] - df['bc']).median():.4f}")

    sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                        risk_pct=None, risk_home=BALANCE * RISK_PCT, unit_cap=100)

    fam = "us_index" if inst != "XAU_USD" else "metals"
    cfgs = S.generate(families=(fam,), granularities=(gran,))
    # one representative per entry type, filter=none, first exit
    picked, seen = [], set()
    for c in cfgs:
        if c["entry"] in seen or c["filter"] != "none":
            continue
        seen.add(c["entry"])
        picked.append(c)

    print(f"\n{'entry':<14} {'trades':>7} {'full':>8} {'no_slip':>8} "
          f"{'no_fin':>8} {'mid':>8}   verdict")
    print("-" * 78)
    verdicts = []
    for c in picked:
        r = run_one(c, df, inst, base, sizing)
        full, mid = r["full"], r["mid"]
        if full is None or mid is None:
            print(f"{c['entry']:<14} no trades")
            continue

        def pf(s):
            if s is None:
                return float("nan")
            v = s["pf"]
            return v if np.isfinite(v) else 99.0

        v = ("costs explain it" if pf(mid) >= 0.95
             else "NOT costs" if pf(mid) < 0.85 else "partly")
        verdicts.append(pf(mid))
        print(f"{c['entry']:<14} {full['trades']:>7} {pf(full):>8.3f} "
              f"{pf(r['no_slip']):>8.3f} {pf(r['no_fin']):>8.3f} "
              f"{pf(mid):>8.3f}   {v}")

    print("\n" + "=" * 78)
    if verdicts:
        m = float(np.median(verdicts))
        print(f"median PF with ALL costs removed: {m:.3f}")
        if m >= 0.95:
            print("  -> costs are the whole story. The campaign result stands:")
            print("     no edge survives execution at this account size.")
        elif m < 0.85:
            print("  -> COSTS ARE NOT THE STORY. Zero-cost strategies should not")
            print("     lose money on price movement alone. Something is wrong in")
            print("     the engine or the strategies, and the campaign is VOID.")
        else:
            print("  -> ambiguous. Costs are part of it but not all of it.")

    print("\ncost scale (is (a) even plausible?):")
    strat = S.build(picked[0])
    tr = simulate(df, strat, picked[0]["params"], base, sizing,
                  baseline_equity=BALANCE, detailed=True)
    for k, val in cost_scale(df, inst, tr).items():
        print(f"  {k:<24} {val}")


if __name__ == "__main__":
    main()
