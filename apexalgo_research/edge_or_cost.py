"""Is the decade-long trend an edge emerging, or a cost drag shrinking?

THE QUESTION
NAS100 session_orb, unchanged config, runs 0.290 in 2013 to 1.083 in 2021 and
1.202 on the 2024-25 notebook window. Cost as a share of risk fell from roughly
200% to 39% over the same period, because spreads stayed nearly flat in points
while the index quintupled and its bar range grew 6.2x. See cost_gaps.py output
and BACKTEST_LOG.md, 19 September 2026.

Two readings fit that equally well from outside:

  (a) AN EDGE EMERGED. The opening-range breakout genuinely works better now.
      Then the campaign's decade average understates what it does today.

  (b) A COIN FLIP SURFACED. There was never an edge. The strategy has always
      been worth a profit factor of about 1.0 before costs, and what changed is
      that the cost drag pulling it below 1.0 shrank. Under this reading the
      rise to 1.083 is not an edge appearing; it is a zero-edge strategy
      asymptotically approaching its own zero-cost value from below.

These are distinguishable. Run each year with every cost set to zero. Under (a)
the zero-cost profit factor RISES across the decade, because the underlying
signal got better. Under (b) it is FLAT near 1.0 in every year, because a coin
flip is a coin flip, and only the full-cost line moves.

WHY IT MATTERS MORE THAN THE COST MODEL
If (b) holds, an era-aware cost model changes which years look bad but cannot
produce an edge that was never there, and strategy selection is unaffected by
it. The cost-model question becomes a documentation issue rather than a blocker.

Train+validation only. `store.load()` cannot return holdout data. Nothing is
written and no gate is involved.

  python edge_or_cost.py
  python edge_or_cost.py NAS100_USD M15
  python edge_or_cost.py NAS100_USD M15 supply_demand

USED AS A PRE-SCREEN: run this on a new primitive BEFORE putting it through the
funnel. If the zero-cost interval contains 1.0 there is no signal to find and a
full campaign would confirm that expensively. EVERY primitive screened counts as
a trial, whether or not it goes on to the funnel: screening several and running
only the best one is selection, and uncounted selection is how the
deflated-Sharpe bar gets quietly undermined.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import DataStore, spec_for, SPLIT_DATE
from apexresearch.engine import InstrumentSpec, SizingSpec, simulate
from apexresearch.metrics import stats_row
from apexresearch import strategies as S

BALANCE = 2000.0

SESSION = {"open_h": 9, "open_m": 30, "close_h": 16, "close_m": 0}


def cfg_for(entry: str, gran: str, family: str, rr: int = 10) -> dict:
    """Build a config for ANY registered entry primitive, using its own declared
    defaults and its FIRST variant.

    Taking the first variant rather than the best one is deliberate. This is a
    pre-screen, and screening several and keeping the best is selection. Every
    primitive screened gets counted as a trial regardless of what it shows.
    """
    if entry not in S.ENTRIES:
        raise SystemExit(f"unknown entry {entry!r}. Registered: "
                         f"{', '.join(sorted(S.ENTRIES))}")
    e = S.ENTRIES[entry]
    params = dict(SESSION, rr=rr, bar_min=15)
    params.update(e.get("defaults", {}))
    params.update(e.get("variants", [{}])[0])
    return {"entry": entry, "filter": "none", "exit": "rr_session",
            "family": family, "gran": gran, "params": params}


def to_mid(df: pd.DataFrame) -> pd.DataFrame:
    """Zero-spread copy: bid and ask both collapse onto mid."""
    out = df.copy()
    for c in "ohlc":
        out["b" + c] = out["m" + c]
        out["a" + c] = out["m" + c]
    return out


def main():
    inst = sys.argv[1] if len(sys.argv) > 1 else "NAS100_USD"
    gran = sys.argv[2] if len(sys.argv) > 2 else "M15"
    entry = sys.argv[3] if len(sys.argv) > 3 else "session_orb"
    fam = "metals" if inst == "XAU_USD" else "us_index"
    cfg = cfg_for(entry, gran, fam)

    store = DataStore("data")
    df = store.load(inst, gran)
    print(f"{inst} {gran}: {len(df):,} bars  {df.time.min().date()} .. "
          f"{df.time.max().date()}   (train+validation, SPLIT_DATE={SPLIT_DATE})")

    base, est = spec_for(inst, df)
    free = InstrumentSpec(inst, 0.0, 0.0, base.fx_gain, base.fx_loss)
    sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                        risk_pct=None, risk_home=BALANCE * 0.0075, unit_cap=100)
    # session_orb only exists on intraday granularities (see strategies.py
    # generate(): M5/M15/M30). Asking for it at H1 silently produces zero trades
    # and every downstream statistic becomes NaN, which an earlier version of
    # this script then compared against 1.0 and reported as a finding.
    if cfg["entry"] in ("session_orb", "gap") and gran not in ("M5", "M15", "M30"):
        raise SystemExit(
            f"{cfg['entry']} is not defined at {gran} (see strategies.generate). "
            f"Use M15. Refusing to run rather than return NaN.")
    strat = S.build(cfg)
    print(f"  costs: stop_slippage {base.stop_slippage}, "
          f"financing {base.fin_per_unit_night}, estimated={est}")
    print(f"  config: {cfg['entry']}/{cfg['filter']}/{cfg['exit']} rr={cfg['params']['rr']}\n")

    df = df.copy()
    df["yr"] = df.time.dt.year
    mid = to_mid(df)

    # TWO HALVES, NOT TEN YEARS.
    #
    # The first version of this script fitted a trend to yearly profit factors.
    # On a fixture built as a TRUE null (no price drift, volatility ramping so
    # cost/R shrinks) it reported "an edge emerged": yearly PF from ~200 trades
    # has a year-to-year sd of about 0.27, which is the same size as the effect,
    # so a slope fitted to ten such points reports whichever way the noise leans.
    #
    # Two halves give ~1,100 trades each, and the bootstrap gives an interval
    # instead of a point estimate. Resampling is BY DAY, matching the funnel's
    # own bootstrap gate, because trades on one session are not independent.
    cut = df.time.min() + (df.time.max() - df.time.min()) / 2
    print(f"halves split at {cut.date()}\n")

    def run(frame, spec):
        tr = simulate(frame.reset_index(drop=True), strat, cfg["params"], spec,
                      sizing, baseline_equity=BALANCE, detailed=True)
        return tr

    def pf_ci(tr, n=2000, seed=11):
        """Day-blocked bootstrap CI for profit factor."""
        if tr.empty:
            return (np.nan, np.nan, np.nan, 0)
        d = pd.to_datetime(tr["close_time"]).dt.date
        blocks = [v.values for _, v in tr["pnl"].groupby(d.values)]
        k = len(blocks)
        rng = np.random.default_rng(seed)
        out = np.empty(n)
        for i in range(n):
            v = np.concatenate([blocks[j] for j in rng.integers(0, k, k)])
            gl = abs(v[v <= 0].sum())
            out[i] = (v[v > 0].sum() / gl) if gl > 0 else np.inf
        out = out[np.isfinite(out)]
        s0 = stats_row(tr, baseline=BALANCE)
        return (s0["pf"], float(np.percentile(out, 5)),
                float(np.percentile(out, 95)), s0["trades"])

    res = {}
    for label, frame, midframe in (("early", df[df.time < cut], mid[mid.time < cut]),
                                   ("late", df[df.time >= cut], mid[mid.time >= cut])):
        res[label] = {"full": pf_ci(run(frame, base)),
                      "zero": pf_ci(run(midframe, free))}

    # Refuse to interpret an empty or tiny sample. NaN comparisons are all False
    # in Python, so without this guard the verdict logic below silently falls
    # through to its most confident branch on no data at all.
    bad = [f"{l}/{k} n={res[l][k][3]}" for l in ("early", "late")
           for k in ("full", "zero")
           if res[l][k][3] < 100 or not np.isfinite(res[l][k][0])]
    if bad:
        print(f"{'half':<8}{'costs':<7}{'n':>6}{'PF':>9}")
        for l in ("early", "late"):
            for k in ("full", "zero"):
                print(f"{l:<8}{k:<7}{res[l][k][3]:>6}{res[l][k][0]:>9.3f}")
        raise SystemExit(
            "\nNOT ENOUGH TRADES to say anything: " + ", ".join(bad) +
            "\nThis config produces (almost) no trades on this instrument and "
            "granularity.\nNo verdict is printed, because a verdict on this "
            "sample would be noise.")

    print(f"{'half':<8}{'costs':<7}{'n':>6}{'PF':>9}{'5th':>9}{'95th':>9}")
    print("-" * 48)
    for label in ("early", "late"):
        for kind in ("full", "zero"):
            pf, lo, hi, n = res[label][kind]
            print(f"{label:<8}{kind:<7}{n:>6}{pf:>9.3f}{lo:>9.3f}{hi:>9.3f}")

    ze, zl = res["early"]["zero"], res["late"]["zero"]
    fe, fl = res["full" if False else "early"]["full"], res["late"]["full"]
    print(f"\nfull-cost  early {fe[0]:.3f}  ->  late {fl[0]:.3f}   "
          f"change {fl[0]-fe[0]:+.3f}")
    print(f"zero-cost  early {ze[0]:.3f}  ->  late {zl[0]:.3f}   "
          f"change {zl[0]-ze[0]:+.3f}")

    # WHAT THIS TEST CAN AND CANNOT DO, measured on fixtures before use:
    #
    #   CAN answer: "is there a signal at all?" The zero-cost interval either
    #   contains 1.0, which is what a coin flip returns, or it does not.
    #
    #   CANNOT answer: "did the signal change across the period?" With ~730
    #   trades per half the interval is about +/-0.22 wide, so two halves only
    #   separate if they differ by roughly 0.45 in profit factor. A fixture with
    #   a STRONG planted signal that strengthened from 1.265 to 1.500 was still
    #   reported as overlapping. Do not read the change line as a finding.
    print("\nIS THERE A SIGNAL AT ALL?  (judge the zero-cost interval against 1.0)")
    for label in ("early", "late"):
        pf, lo, hi, n = res[label]["zero"]
        verdict = ("consistent with a coin flip" if lo <= 1.0 <= hi
                   else "ABOVE 1.0, a signal is present" if lo > 1.0
                   else "BELOW 1.0, actively loses before costs")
        print(f"  {label:<6} zero-cost PF {pf:.3f}  90% CI [{lo:.3f}, {hi:.3f}]"
              f"   {verdict}")

    both_coin = all(res[l]["zero"][1] <= 1.0 <= res[l]["zero"][2]
                    for l in ("early", "late"))
    print("\nVERDICT")
    if both_coin:
        print("  NO EDGE DETECTABLE. With every cost removed, both halves are")
        print("      statistically indistinguishable from a coin flip. The")
        print("      full-cost improvement across the period is the cost drag")
        print("      shrinking, not a signal appearing.")
        print("      An era-aware cost model cannot manufacture an edge that was")
        print("      never there, so it does not block strategy selection.")
    else:
        print("  A SIGNAL IS PRESENT in at least one half before costs. That is")
        print("      worth understanding, but note it still has to clear the 1.25")
        print("      gate AFTER costs to be a candidate, and note the caveat below.")

    print("\n  CHANGE ACROSS THE PERIOD: NOT ANSWERABLE with this sample. The")
    print("  intervals are ~+/-0.22 wide and would need to differ by ~0.45 to")
    print("  separate. The change line above is reported, not concluded.")
    print("\n  CAVEAT FOR EITHER READING: this instrument rose 5.5x across the")
    print("  period. A long-biased breakout on a strongly trending index earns")
    print("  some of that as beta, which is not an edge in any sense that")
    print("  survives the index going sideways.")


if __name__ == "__main__":
    main()
