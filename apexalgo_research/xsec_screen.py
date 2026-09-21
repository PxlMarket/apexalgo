"""Cross-sectional momentum on daily bars: the cheapest informative thing left.

WHY THIS, AFTER 1,081 FAILED HYPOTHESES
Everything tested so far has been TIME-SERIES ("should I be long NAS100 right
now?") on INTRADAY bars (M15/H1) over SHORT holds (hours). The zero-cost
measurement says those signals return a profit factor of 1.0 with every cost
removed, on both instruments and both strategy families. There is nothing there.

This changes all three axes at once, which is the point. It is not a more
complex version of what already failed:

  CROSS-SECTIONAL, not time-series. The question becomes "of these 30
  instruments, which are strongest RELATIVE TO EACH OTHER?" Rank them, hold the
  top, short the bottom. Far more observations per decision, and a different
  statistical object.

  DAILY bars, MONTHLY rebalance, not 15-minute bars and hourly holds. Cost as a
  fraction of risk collapses from ~30% to well under 2%, because the holding
  period grew by three orders of magnitude while the spread did not.

  A WIDE UNIVERSE across asset classes, not five correlated index CFDs. Momentum
  is a cross-sectional phenomenon; it needs a cross-section.

WHAT HONEST PRIOR PROBABILITY LOOKS LIKE
Cross-sectional momentum is one of about four anomalies that have survived
decades of out-of-sample scrutiny. It is also THIN: published Sharpe is roughly
0.3 to 0.6, not the 2.0 a backtest shows before the bugs are found. If this
screen returns a zero-cost Sharpe of 1.5, the correct reaction is to look for
the defect, not to celebrate.

WHAT THIS IS NOT
Not a campaign, not a funnel run, not a candidate for live trading. It is a
screen, on the same principle as edge_or_cost.py: if the zero-cost result is
indistinguishable from nothing, no amount of engine work will rescue it, and
that conclusion costs an hour instead of a month.

EVERY SCREEN COUNTS AS A TRIAL. Add it to PRIOR_TRIALS in discover.py before
the next campaign runs.

  python xsec_screen.py
  python xsec_screen.py --top 5 --lookback 252 --skip 21
"""
import argparse
import glob
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.data import SPLIT_DATE

TRADING_DAYS = 252


def verified_start(df: pd.DataFrame, max_zero_pct: float = 0.5) -> pd.Timestamp | None:
    """First calendar year from which real quotes are continuous.

    The instruments in this screen have no entry in DATA_START, so the boundary
    is measured per instrument rather than assumed. Walks forward year by year
    and returns the first year whose zero-spread share is under the threshold
    AND whose every later year is too. A single bad year in the middle would
    otherwise be silently skipped.

    Returns None if no such year exists, i.e. the instrument is unusable.
    """
    d = df.copy()
    d["yr"] = d.time.dt.year
    zero = d.assign(z=(d["ac"] - d["bc"]) <= 0).groupby("yr")["z"].mean() * 100
    good = zero[zero <= max_zero_pct]
    if good.empty:
        return None
    for y in good.index:
        if (zero.loc[y:] <= max_zero_pct).all():
            return pd.Timestamp(f"{y}-01-01", tz="UTC")
    return None


def load_daily(data_dir: str, max_zero_pct: float = 0.5):
    """Load every *_D.parquet, trim each to its own measured real-quote start,
    and cut at SPLIT_DATE. Reports every trim and every rejection out loud."""
    cut = pd.Timestamp(SPLIT_DATE, tz="UTC")
    out, notes = {}, []
    for path in sorted(glob.glob(os.path.join(data_dir, "*_D.parquet"))):
        inst = os.path.basename(path)[:-len("_D.parquet")]
        df = pd.read_parquet(path)
        if df.empty:
            notes.append((inst, "EMPTY", 0, ""))
            continue
        start = verified_start(df, max_zero_pct)
        if start is None:
            notes.append((inst, "NO REAL QUOTES", len(df), "rejected"))
            continue
        trimmed = df[(df.time >= start) & (df.time < cut)].reset_index(drop=True)
        if len(trimmed) < TRADING_DAYS * 3:
            notes.append((inst, "TOO SHORT", len(trimmed),
                          f"needs {TRADING_DAYS*3}, rejected"))
            continue
        dropped = int((df.time < start).sum())
        notes.append((inst, "ok", len(trimmed),
                      f"from {start.date()}" + (f", dropped {dropped} synthetic" if dropped else "")))
        out[inst] = trimmed
    return out, notes


def monthly_panel(frames: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Month-end mid prices and median relative spread, per instrument."""
    px, sp = {}, {}
    for inst, d in frames.items():
        d = d.set_index("time")
        px[inst] = d["mc"].resample("ME").last()
        sp[inst] = ((d["ac"] - d["bc"]) / d["mc"]).resample("ME").median()
    return pd.DataFrame(px), pd.DataFrame(sp)


def run(px: pd.DataFrame, sp: pd.DataFrame, lookback: int, skip: int, top: int):
    """12-1 style cross-sectional momentum, monthly rebalance, long/short.

    Signal at month t: total return from t-lookback to t-skip, in TRADING DAYS
    converted to months. The skip is standard and not optional: the most recent
    month reverses, and including it is a well-documented way to destroy the
    effect.

    NO LOOKAHEAD: the signal uses returns up to and including month t, and the
    position earns month t+1's return.
    """
    lb_m = max(1, round(lookback / 21))
    sk_m = max(0, round(skip / 21))
    ret = px.pct_change()
    # cumulative return over the formation window, ending sk_m months ago
    sig = (px.shift(sk_m) / px.shift(sk_m + lb_m)) - 1.0
    fwd = ret.shift(-1)                      # next month's return: the payoff

    rows = []
    for t in sig.index:
        s = sig.loc[t].dropna()
        f = fwd.loc[t]
        s = s[[i for i in s.index if np.isfinite(f.get(i, np.nan))]]
        if len(s) < 2 * top:
            continue
        r = s.rank(ascending=False)
        longs = list(r[r <= top].index)
        shorts = list(r[r > len(s) - top].index)
        gross = float(f[longs].mean() - f[shorts].mean())
        # Cost: every rebalance pays a full spread on each leg that changes.
        # Assumed 100% turnover, which is the pessimistic end for a monthly
        # long/short and keeps this from flattering itself.
        c = float(np.nanmean([sp.loc[t, i] for i in longs + shorts
                              if i in sp.columns and np.isfinite(sp.loc[t, i])]))
        c = 0.0 if not np.isfinite(c) else c
        rows.append({"t": t, "gross": gross, "net": gross - c,
                     "n": len(s), "cost": c})
    return pd.DataFrame(rows)


def stats(r: np.ndarray, n_boot: int = 2000, seed: int = 7) -> dict:
    """Annualised Sharpe, profit factor, and a bootstrap CI over MONTHS."""
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 24:
        return {"n": len(r), "sharpe": np.nan, "lo": np.nan, "hi": np.nan, "pf": np.nan}
    def sh(x):
        return x.mean() / x.std(ddof=1) * np.sqrt(12) if x.std(ddof=1) > 0 else 0.0
    rng = np.random.default_rng(seed)
    bs = np.array([sh(r[rng.integers(0, len(r), len(r))]) for _ in range(n_boot)])
    gl = abs(r[r <= 0].sum())
    return {"n": len(r), "sharpe": float(sh(r)),
            "lo": float(np.percentile(bs, 5)), "hi": float(np.percentile(bs, 95)),
            "pf": float(r[r > 0].sum() / gl) if gl > 0 else np.inf,
            "ann_ret": float(r.mean() * 12 * 100)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--lookback", type=int, default=252, help="formation window, trading days")
    ap.add_argument("--skip", type=int, default=21, help="skip window, trading days")
    ap.add_argument("--top", type=int, default=5, help="instruments held long and short")
    a = ap.parse_args()

    frames, notes = load_daily(a.data)
    print(f"UNIVERSE (train+validation only, SPLIT_DATE={SPLIT_DATE})")
    for inst, status, n, extra in notes:
        flag = "" if status == "ok" else "   <-- EXCLUDED"
        print(f"  {inst:<14}{status:<16}{n:>6} days  {extra}{flag}")
    if len(frames) < 2 * a.top + 2:
        raise SystemExit(f"\nonly {len(frames)} usable instruments; need at least "
                         f"{2*a.top+2} for a top/bottom {a.top} split. Sync more, or "
                         f"lower --top. Refusing to run on a universe this thin.")
    print(f"\n{len(frames)} usable instruments")

    px, sp = monthly_panel(frames)
    r = run(px, sp, a.lookback, a.skip, a.top)
    if r.empty or len(r) < 24:
        raise SystemExit(f"only {len(r)} rebalances with a full cross-section; "
                         f"not enough to say anything.")

    print(f"\n{len(r)} monthly rebalances, {r.t.min().date()} .. {r.t.max().date()}")
    print(f"formation {a.lookback}d skipping {a.skip}d, long/short top {a.top}")
    print(f"median cross-section {int(r.n.median())} instruments, "
          f"median round-trip cost {r.cost.median()*1e4:.1f} bp of notional")

    g, nt = stats(r.gross.values), stats(r.net.values)
    print(f"\n{'':12}{'Sharpe':>9}{'90% CI':>18}{'ann ret':>10}{'PF':>8}")
    print("-" * 58)
    for lab, s in (("zero-cost", g), ("net of cost", nt)):
        print(f"{lab:<12}{s['sharpe']:>9.3f}   [{s['lo']:>6.3f}, {s['hi']:>6.3f}]"
              f"{s['ann_ret']:>10.1f}%{s['pf']:>8.3f}")

    # MINIMUM DETECTABLE EFFECT, printed BEFORE the verdict so the result gets
    # read against it. The standard error of an annualised Sharpe is roughly
    # sqrt(12/n_months), so a 90% interval only excludes zero above about
    # 1.645 x that. Measured on a fixture: a PLANTED Sharpe of 0.30 returned
    # [-0.122, 0.760] and would have been called "nothing" at this sample size.
    mde = 1.645 * np.sqrt(12.0 / max(g["n"], 1))
    print(f"\nPOWER: with {g['n']} months, the smallest Sharpe this screen can")
    print(f"  separate from zero is about {mde:.2f}. Published cross-sectional")
    print("  momentum is 0.3 to 0.6, so THE LOWER HALF OF THE PLAUSIBLE RANGE IS")
    print("  BELOW THIS SCREEN'S RESOLUTION. A null here does not rule the effect")
    print("  out. It rules out a LARGE version of it.")

    print("\nVERDICT")
    if not np.isfinite(g["sharpe"]):
        print("  NOT ENOUGH DATA.")
    elif g["lo"] <= 0.0 and g["sharpe"] < 0.15:
        print("  NOTHING HERE. The zero-cost Sharpe is near zero AND its interval")
        print("      contains zero, so there is no sign of the effect at any size")
        print("      this sample could see. Combined with the intraday results,")
        print("      that is a broad finding rather than one about a timeframe.")
    elif g["lo"] <= 0.0:
        print(f"  UNDERPOWERED, NOT NEGATIVE. The point estimate is {g['sharpe']:.2f},")
        print("      inside the published range, but the interval contains zero")
        print("      because this sample cannot resolve an effect that small.")
        print("      THIS IS NOT EVIDENCE OF ABSENCE. Do not record it as a failure")
        print("      and do not record it as a success. The honest options are a")
        print("      wider universe (more instruments, more independent names per")
        print("      cross-section), a longer history, or accepting that an effect")
        print("      this thin cannot be verified with the data available and so")
        print("      should not be traded on faith.")
    elif g["sharpe"] > 1.2:
        print("  TOO GOOD. A zero-cost Sharpe above 1.2 for cross-sectional")
        print("      momentum is far outside the published range of 0.3 to 0.6.")
        print("      LOOK FOR THE DEFECT before anything else: survivorship in the")
        print("      instrument list, a lookahead in the signal, or a currency")
        print("      effect being read as a return.")
    else:
        print(f"  PLAUSIBLE. Zero-cost Sharpe {g['sharpe']:.2f} sits in or near the")
        print("      published 0.3 to 0.6 range, and the interval excludes 0.")
        print("      This is the first thing in this project to clear that bar.")
        print(f"      Net of cost it is {nt['sharpe']:.2f}, so costs take "
              f"{(1 - nt['sharpe']/g['sharpe'])*100:.0f}% of it.")
        print("      NEXT: it still has to survive the funnel, a holdout it has")
        print("      never seen, and a trial count that now includes this screen.")

    print("\n  CAVEATS THAT APPLY WHATEVER IT SAYS")
    print("  - The universe is whatever synced. If dead instruments were never")
    print("    listed, that is survivorship bias and it flatters the result.")
    print("  - Cost assumes 100% monthly turnover and charges a full spread on")
    print("    every leg. Real turnover is lower, so this is pessimistic, but it")
    print("    ignores financing on held positions, which is not.")
    print("  - Sharpe on monthly returns with fewer than ~120 months is noisy.")
    print("    Read the interval, not the point estimate.")
    print("  - The POWER line above is not a formality. A planted Sharpe of 0.30")
    print("    was NOT detected by this screen on a fixture. It answers a yes/no")
    print("    question only for effects above its resolution.")


if __name__ == "__main__":
    main()
