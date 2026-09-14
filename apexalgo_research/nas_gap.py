"""Why is nas_orb 1.202 when the campaign's session_orb family medians 0.559?

Answered in part already: the v3 notebook runs 2024-01-01 to 2026-06-01, while
the campaign's train+validation is 2012-02-29 to 2021-12-31. ZERO OVERLAP. They
are measurements of different decades, so there is no contradiction and no
engine bug implied. See docs/BACKTEST_LOG.md, 13 September 2026.

What is left to attribute is everything OTHER than period. Four things differ
between the two numbers, and this walks them one at a time so the gap gets
accounted for rather than guessed at:

  A  pooled family of 4 US indices      vs  NAS100 alone
  B  every filter/exit combination      vs  filter=none, exit=rr_session
  C  rr 3 / 5 / 10 across the family    vs  rr=10 specifically (nas_orb's param)
  D  flat GBP 15 risk per trade         vs  0.75% compounding off running equity

EVERY RUN HERE IS INSIDE TRAIN+VALIDATION (pre-SPLIT_DATE). `store.load()`
cannot return holdout data, so this script cannot touch it even by mistake. It
does not call unlock_holdout() and it writes nothing.

WHAT THIS IS NOT: a search. Nothing here gets tuned, and if some combination
happens to produce a better number it is not a candidate for anything. The only
question is where the 1.202 came from.

  python nas_gap.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, FAMILIES, spec_for, SPLIT_DATE
from apexresearch.engine import SizingSpec, simulate
from apexresearch.metrics import stats_row, concentration
from apexresearch import strategies as S

BALANCE = 2000.0
NOTEBOOK_RISK_PCT = 0.0075          # LIVE_RISK["nas_orb"] in the v3 notebook
CAMPAIGN_RISK_HOME = BALANCE * 0.0075   # the flat GBP 15 the campaign used


def cfg_for(rr, exit_mode="rr_session", filt="none"):
    """A session_orb config in the campaign's own shape."""
    return {"entry": "session_orb", "filter": filt, "exit": exit_mode,
            "family": "us_index", "gran": "M15",
            "params": {"open_h": 9, "open_m": 30, "close_h": 16, "close_m": 0,
                       "bar_min": 15, "rr": rr}}


def run(cfg, frames, specs, sizing, insts):
    parts = []
    strat = S.build(cfg)
    for inst in insts:
        key = (inst, "M15")
        if key not in frames:
            continue
        spec, _ = specs[inst]
        tr = simulate(frames[key], strat, cfg["params"], spec, sizing,
                      baseline_equity=BALANCE, detailed=True)
        if not tr.empty:
            tr = tr.copy()
            tr["instrument"] = inst
            parts.append(tr)
    if not parts:
        return None, pd.DataFrame()
    pooled = pd.concat(parts).sort_values("close_time").reset_index(drop=True)
    s = stats_row(pooled, baseline=BALANCE * max(1, len(parts)))
    return s, pooled


def line(label, s, extra=""):
    if s is None:
        print(f"  {label:<44} no trades")
        return
    print(f"  {label:<44} n={s['trades']:>5}  PF {s['pf']:>6.3f}  "
          f"dd {s['max_dd_r']:>5.1f}R  SR {s['sharpe']:>6.3f}{extra}")


def main():
    store = DataStore("data")
    us = FAMILIES["us_index"]
    frames, specs = {}, {}
    for inst in us:
        try:
            frames[(inst, "M15")] = store.load(inst, "M15")
            specs[inst] = spec_for(inst, frames[(inst, "M15")])
        except Exception as e:
            print(f"  skip {inst}: {e}")
    if ("NAS100_USD", "M15") not in frames:
        raise SystemExit("NAS100_USD M15 not loaded. Run the sync first.")

    d = frames[("NAS100_USD", "M15")]
    print(f"train+validation only, SPLIT_DATE={SPLIT_DATE}")
    print(f"NAS100 M15: {len(d):,} bars  {d.time.min().date()} .. {d.time.max().date()}")
    print(f"instruments loaded: {', '.join(sorted(i for i, g in frames))}")
    print("\nthe notebook figure being explained: nas_orb PF 1.202, n=416, "
          "NAS100 alone, 2024-01-01..~2025-11\n")

    flat = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                      risk_pct=None, risk_home=CAMPAIGN_RISK_HOME, unit_cap=100)
    comp = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                      risk_pct=NOTEBOOK_RISK_PCT, risk_home=None, unit_cap=100)

    print("A. POOLED FAMILY vs NAS100 ALONE   (rr=10, filter=none, flat risk)")
    c10 = cfg_for(10)
    s_pool, _ = run(c10, frames, specs, flat, us)
    s_nas, tr_nas = run(c10, frames, specs, flat, ["NAS100_USD"])
    line("pooled us_index (what the campaign ran)", s_pool)
    line("NAS100 alone (what the notebook ran)", s_nas)

    print("\nB+C. rr, NAS100 ALONE, flat risk")
    for rr in (3, 5, 10):
        s, _ = run(cfg_for(rr), frames, specs, flat, ["NAS100_USD"])
        line(f"rr={rr}", s, "   <- nas_orb's param" if rr == 10 else "")
    s, _ = run(cfg_for(None, exit_mode="session_close"), frames, specs, flat,
               ["NAS100_USD"])
    line("session_close (no target)", s)

    print("\nD. SIZING, NAS100 ALONE, rr=10")
    line("flat GBP 15 per trade (campaign)", s_nas)
    s_comp, _ = run(c10, frames, specs, comp, ["NAS100_USD"])
    line("0.75% compounding (notebook)", s_comp)
    print("     compounding lets the last years dominate PF; the campaign uses flat")
    print("     risk deliberately for that reason (see discover.py).")
    if s_nas and s_comp and s_comp["trades"] != s_nas["trades"]:
        drop = s_nas["trades"] - s_comp["trades"]
        print(f"     NOT LIKE FOR LIKE: {drop} fewer trades under compounding "
              f"({s_comp['trades']} vs {s_nas['trades']}).")
        print("     On a losing series the equity shrinks, size falls under min_units")
        print("     and signals get SKIPPED. The two rows are different samples, so")
        print("     do not read the PF difference as a sizing effect alone.")

    print("\nE. IS THE NAS100 RESULT STABLE THROUGH TIME?")
    print("     the notebook measured 1.8 years. this is the same config by year.")
    if s_nas is not None and not tr_nas.empty:
        tr_nas["yr"] = pd.to_datetime(tr_nas.close_time).dt.year
        for yr, sub in tr_nas.groupby("yr"):
            st = stats_row(sub, baseline=BALANCE)
            if st and st["trades"] >= 20:
                print(f"     {yr}   n={st['trades']:>4}  PF {st['pf']:>6.3f}  "
                      f"net {st['pnl']:>9.2f}")
        c = concentration(tr_nas["pnl"].values)
        print(f"     whole period: {c['n_winners']} winners, "
              f"top trade {c['top1_share']*100:.1f}% of gross profit, "
              f"top 5% = {c['top5pct_share']*100:.1f}%")

    print("\n" + "=" * 70)
    print("HOW TO READ IT")
    print("  NAS100-alone rr=10 near 0.6  -> period is the whole story. The 1.202")
    print("    is a 2024-25 regime figure that does not hold over a decade, and")
    print("    there is nothing further to investigate.")
    print("  NAS100-alone rr=10 near 1.2  -> pooling the family is what killed it,")
    print("    which is a finding about the campaign's design, not about nas_orb.")
    print("  Per-year PF swinging widely  -> 1.8 years was never enough to")
    print("    establish 1.202 either way, whatever the decade average says.")


if __name__ == "__main__":
    main()
