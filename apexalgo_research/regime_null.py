"""Regime-dependent edge, measured against a SURROGATE NULL rather than 1.0.

WHY THE OBVIOUS VERSION OF THIS TEST IS WRONG
The first version asked whether each (entry, regime) cell's zero-cost profit
factor differs from 1.0. On a PURE RANDOM WALK it reported four cells surviving
a Bonferroni correction, reproducibly across seeds, all mean-reversion entries
in high-volatility regimes, with profit factors around 1.2.

The likely mechanism: entries size their stops from ATR, and the regime is
classified from ATR. ATR mean-reverts, so a bar whose ATR sits above its rolling
median is typically followed by a calmer period, which makes a stop sized on
elevated ATR too wide for what follows. Fewer stops are hit, the loss
distribution is truncated differently from the win distribution, and profit
factor rises with no directional edge at all.

**Conditioning on volatility while sizing stops by volatility contaminates the
measurement.** 1.0 is therefore the wrong baseline, and any tool that uses it
will report regime edges that are not there.

WHAT THIS DOES INSTEAD
Generates surrogate price series that preserve everything structural about the
real data (bar ranges, volatility clustering, session layout, the whole ATR
dynamic that causes the artefact) while destroying any predictable direction.
Runs the identical pipeline on each surrogate. The null profit factor for a cell
is then MEASURED, not assumed, and the real data is scored against it.

SURROGATE CONSTRUCTION: per-bar sign flip. Each bar's log return is multiplied
by a random +/-1, and the bar's internal shape (distance from close to high and
to low, and the open offset) is mirrored when flipped. Bar range magnitudes and
their ordering are preserved EXACTLY, so ATR and every volatility regime behave
as they do in the real series. Serial correlation of returns is destroyed, which
is the thing a directional edge would live in.

MULTIPLE TESTING: every (entry, regime) cell is a comparison. The threshold is
Bonferroni at a family-wise 10% across all cells examined, applied to a z-score
against the surrogate distribution. This is stated before any result is read.

EVERY CELL COUNTS AS A TRIAL. Add the cell count to PRIOR_TRIALS before the
next campaign.

Train+validation only. Writes nothing.

  python regime_null.py
  python regime_null.py NAS100_USD M15 --surrogates 20
  python regime_null.py XAU_USD H1 --surrogates 30 --entries donchian,ibs
"""
import argparse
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
MIN_TRADES = 100
FAMILY_ALPHA = 0.10
CELLS = ["highvol/up", "highvol/down", "lowvol/up", "lowvol/down"]


def to_mid(df):
    out = df.copy()
    for c in "ohlc":
        out["b" + c] = out["m" + c]
        out["a" + c] = out["m" + c]
    return out


def surrogate(df, rng):
    """Per-bar sign flip that PRESERVES BAR CONTIGUITY.

    Keeps: the sequence of return magnitudes, hence ATR and every volatility
    regime; wick sizes as a fraction of price; the session layout; and, the part
    that matters most, `open[i] == close[i-1]`.
    Destroys: serial correlation of returns, where a directional edge must live.

    THE FIRST VERSION OF THIS FUNCTION WAS WRONG AND ITS RESULTS WERE VOID.
    It rebuilt each open as `close + (original open - original close)`, which
    carried the original bar's offset onto a new price path and so did NOT land
    on the previous surrogate close. Real Oanda M15 bars are contiguous to the
    tick (measured: median bar-to-bar gap exactly 0.0000), while that surrogate
    produced a median gap of 1.51 points with 32.6% of bars gapping more than a
    tenth of a bar range. The engine fills at the next bar's open, so every
    surrogate trade paid a random jump that does not exist in the real series.
    Null profit factor collapsed to ~0.73 instead of ~1.0, and every cell in the
    real data "beat" it. Found 20 September 2026.
    """
    c = df["mc"].values.astype(float)
    o = df["mo"].values.astype(float)
    r = np.diff(np.log(c), prepend=np.log(c[0]))
    # wicks as a fraction of price, so they rescale with the new path
    uw = (df["mh"].values - np.maximum(o, c)) / c
    lw = (np.minimum(o, c) - df["ml"].values) / c

    s = rng.choice([-1.0, 1.0], size=len(c))
    c2 = np.exp(np.log(c[0]) + np.cumsum(r * s))
    o2 = np.concatenate([[c2[0]], c2[:-1]])      # CONTIGUOUS, as the real data is
    flip = s < 0
    hi_w = np.where(flip, lw, uw) * c2
    lo_w = np.where(flip, uw, lw) * c2
    h2 = np.maximum(o2, c2) + hi_w
    l2 = np.minimum(o2, c2) - lo_w

    out = df.copy()
    out["mo"], out["mh"], out["ml"], out["mc"] = o2, h2, l2, c2
    for a, sg in (("b", -1), ("a", 1)):
        for k, src in zip("ohlc", ("mo", "mh", "ml", "mc")):
            out[a + k] = out[src]          # zero spread: this is the zero-cost test
    return out


def regimes(df):
    """Mutually exclusive (vol, trend) cell per bar, using the same definitions
    as filt_low_vol / filt_high_vol / filt_trend in strategies.py."""
    atr = S.ind_atr(df, 14)
    med = atr.rolling(500).median()
    ema = S.ind_ema(df["mc"], 200)
    ok = np.isfinite(med.values) & np.isfinite(ema.values) & np.isfinite(atr.values)
    vol = np.where(atr.values > med.values, "highvol", "lowvol")
    tr = np.where(df["mc"].values > ema.values, "up", "down")
    return pd.Series(np.where(ok, [f"{v}/{t}" for v, t in zip(vol, tr)], None),
                     index=pd.DatetimeIndex(df["time"]))


def cell_pf(frame, entries, sizing, spec, cells=CELLS):
    """Zero-cost profit factor per (entry, cell) for one price series."""
    lut = regimes(frame)
    out = {}
    for e, params, strat in entries:
        tr = simulate(frame, strat, params, spec, sizing,
                      baseline_equity=BALANCE, detailed=True)
        if tr.empty:
            continue
        idx = pd.DatetimeIndex(pd.to_datetime(tr["open_time"], utc=True))
        cl = lut.reindex(idx).values
        for c in cells:
            v = tr.pnl.values[cl == c]
            if len(v) < MIN_TRADES:
                continue
            gl = abs(v[v <= 0].sum())
            out[(e, c)] = ((v[v > 0].sum() / gl) if gl > 0 else np.nan, len(v))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inst", nargs="?", default="NAS100_USD")
    ap.add_argument("gran", nargs="?", default="M15")
    ap.add_argument("--surrogates", type=int, default=20)
    ap.add_argument("--entries", default=None, help="comma list; default all registered")
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    fam = "metals" if a.inst == "XAU_USD" else "us_index"

    store = DataStore(a.data)
    df = store.load(a.inst, a.gran)
    print(f"{a.inst} {a.gran}: {len(df):,} bars  {df.time.min().date()} .. "
          f"{df.time.max().date()}   (train+validation, SPLIT_DATE={SPLIT_DATE})")

    names = [e.strip() for e in a.entries.split(",")] if a.entries else sorted(S.ENTRIES)
    names = [e for e in names
             if not (e in ("session_orb", "gap") and a.gran not in ("M5", "M15", "M30"))]
    for e in names:
        if e not in S.ENTRIES:
            raise SystemExit(f"unknown entry {e!r}. Registered: {', '.join(sorted(S.ENTRIES))}")

    entries = []
    for e in names:
        spec_e = S.ENTRIES[e]
        params = {"open_h": 9, "open_m": 30, "close_h": 16, "close_m": 0,
                  "bar_min": 15, "rr": 10}
        params.update(spec_e.get("defaults", {}))
        params.update(spec_e.get("variants", [{}])[0])
        cfg = {"entry": e, "filter": "none", "exit": "rr_session",
               "family": fam, "gran": a.gran, "params": params}
        entries.append((e, params, S.build(cfg)))

    base, _ = spec_for(a.inst, df)
    free = InstrumentSpec(a.inst, 0.0, 0.0, base.fx_gain, base.fx_loss)
    sizing = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                        risk_pct=None, risk_home=BALANCE * 0.0075, unit_cap=100)

    print(f"\nentries: {', '.join(names)}")
    print(f"surrogates: {a.surrogates} (per-bar sign flip, bar shapes preserved)")
    print("ALL COSTS ZERO throughout. Baseline is the surrogate, NOT 1.0.\n")

    real = cell_pf(to_mid(df), entries, sizing, free)
    if not real:
        raise SystemExit("no cell had enough trades on the real series.")

    rng = np.random.default_rng(29)
    null = {k: [] for k in real}
    surr_cells = []
    for i in range(a.surrogates):
        s = cell_pf(surrogate(df, rng), entries, sizing, free)
        surr_cells.append(s)
        for k in null:
            if k in s and np.isfinite(s[k][0]):
                null[k].append(s[k][0])
        print(f"  surrogate {i+1}/{a.surrogates}", end="\r", flush=True)
    print(" " * 40, end="\r")

    # HEADLINE TEST IS THE CONTRAST, NOT THE CELL.
    #
    # Scoring each of 28 cells against its own null spends power on 28
    # comparisons when the hypothesis is really "does this entry behave
    # DIFFERENTLY in high versus low volatility", which is one contrast per
    # entry. Measured on a fixture with mean reversion planted at phi=-0.35 in
    # high vol only: the per-cell test reached z 2.20 against a 2.9 threshold
    # and missed a strong, real, planted regime effect. The contrast asks the
    # question directly and spends a seventh of the comparisons.
    def contrast(d):
        """(mean PF in highvol cells) - (mean PF in lowvol cells), per entry."""
        out = {}
        for e in names:
            hi = [v[0] for (ee, c), v in d.items()
                  if ee == e and c.startswith("highvol") and np.isfinite(v[0])]
            lo = [v[0] for (ee, c), v in d.items()
                  if ee == e and c.startswith("lowvol") and np.isfinite(v[0])]
            if hi and lo:
                out[e] = float(np.mean(hi) - np.mean(lo))
        return out

    real_contrast = contrast(real)
    null_contrast = {e: [] for e in real_contrast}
    n_tests = len(real)
    from scipy import stats as st
    # STUDENT-t, NOT NORMAL. The denominator of every z here is a standard
    # deviation ESTIMATED from `--surrogates` samples, and a sample sd from a
    # handful of points is badly noisy. Using a normal critical value treats it
    # as known and inflates every score. Measured: on a true-null fixture with
    # 6 surrogates, one cell scored -3.84 against a normal threshold of 2.50
    # purely because its sd came out at 0.018.
    dfree = max(a.surrogates - 1, 1)
    z_crit = float(st.t.ppf(1 - FAMILY_ALPHA / (2 * n_tests), dfree))
    if a.surrogates < 20:
        print(f"  WARNING: {a.surrogates} surrogates is too few to estimate a")
        print(f"  standard deviation. Use at least 20. Threshold widened to "
              f"{z_crit:.2f} via t({dfree}) to compensate, but the sd itself")
        print("  remains unreliable and the scores should not be trusted.")
    print(f"{n_tests} cells tested. Bonferroni for a family-wise {FAMILY_ALPHA:.0%} "
          f"needs |z| > {z_crit:.2f}.\n")

    print(f"{'entry':<15}{'regime':<14}{'n':>6}{'real PF':>9}{'null mean':>11}"
          f"{'null sd':>9}{'z':>8}")
    print("-" * 72)
    rows = []
    for (e, c), (pf, n) in sorted(real.items()):
        vals = np.array(null[(e, c)], dtype=float)
        if len(vals) < max(5, a.surrogates // 2) or not np.isfinite(pf):
            print(f"{e:<15}{c:<14}{n:>6}{pf:>9.3f}   too few usable surrogates")
            continue
        mu, sd = float(vals.mean()), float(vals.std(ddof=1))
        z = (pf - mu) / sd if sd > 0 else 0.0
        flag = "  <-- BEATS NULL" if z > z_crit else ("  <-- below null" if z < -z_crit else "")
        rows.append({"entry": e, "cell": c, "n": n, "pf": pf, "mu": mu, "sd": sd, "z": z,
                     "sig": z > z_crit})
        print(f"{e:<15}{c:<14}{n:>6}{pf:>9.3f}{mu:>11.3f}{sd:>9.3f}{z:>8.2f}{flag}")

    r = pd.DataFrame(rows)
    if r.empty:
        raise SystemExit("\nno cell produced a usable comparison.")

    print(f"\nHOW BIG IS THE ARTEFACT THE OLD TEST WOULD HAVE READ AS AN EDGE?")
    worst = r.loc[r.mu.idxmax()]
    print(f"  highest null profit factor: {worst.mu:.3f} "
          f"({worst.entry} in {worst.cell})")
    print(f"  cells whose NULL alone exceeds 1.05: "
          f"{int((r.mu > 1.05).sum())} of {len(r)}")
    print("  Any of those would have 'excluded 1.0' in a test that used 1.0 as")
    print("  its baseline, on noise.")

    # ---- the headline contrast, one per entry ----
    for sc in surr_cells:
        for e, v in contrast(sc).items():
            if e in null_contrast:
                null_contrast[e].append(v)
    zc = float(st.t.ppf(1 - FAMILY_ALPHA / (2 * max(len(real_contrast), 1)), dfree))
    # Secondary read. Kept because it is the natural way to phrase the question,
    # and reported because hiding a weaker test would be selective. It is NOT
    # the headline: on the planted fixture it scored 0.48 where the per-cell
    # test scored 2.20, because averaging two high-vol cells dilutes an effect
    # concentrated in one of them.
    print(f"\nSECONDARY: does the entry behave differently in high vs low vol?")
    print("  (less sensitive than the per-cell test above; see MEASURED POWER)")
    print(f"  {len(real_contrast)} contrasts, Bonferroni needs |z| > {zc:.2f}")
    print(f"\n{'entry':<15}{'real hi-lo':>12}{'null mean':>11}{'null sd':>9}{'z':>8}")
    print("-" * 55)
    crows = []
    for e, v in sorted(real_contrast.items()):
        vals = np.array(null_contrast.get(e, []), dtype=float)
        vals = vals[np.isfinite(vals)]
        if len(vals) < 5:
            print(f"{e:<15}{v:>12.3f}   too few usable surrogates")
            continue
        mu, sd = float(vals.mean()), float(vals.std(ddof=1))
        z = (v - mu) / sd if sd > 0 else 0.0
        flag = "  <-- REGIME EFFECT" if abs(z) > zc else ""
        crows.append({"entry": e, "d": v, "mu": mu, "sd": sd, "z": z,
                      "sig": abs(z) > zc})
        print(f"{e:<15}{v:>12.3f}{mu:>11.3f}{sd:>9.3f}{z:>8.2f}{flag}")
    cr = pd.DataFrame(crows)

    # MEASURED POWER, from fixtures, printed before the verdict.
    #
    # A fixture with mean reversion planted at phi=-0.35 in HIGH VOL ONLY, on
    # 120,000 bars, produced z = 2.20 in its strongest cell against a 2.9
    # threshold: a strong, real, deliberately planted regime effect that this
    # test MISSED. The contrast version scored it even lower (0.48), because
    # averaging cells dilutes an effect concentrated in one of them.
    #
    # Null sd scales as roughly 1/sqrt(bars), so on a 230,000-bar frame the same
    # effect would score near z = 3.1 and be marginally detectable. Read the
    # bar count above before reading the verdict.
    print("\nMEASURED POWER (from fixtures, not theory)")
    print("  A planted phi=-0.35 mean reversion in high vol only, on 120k bars,")
    print("  scored z = 2.20 and was MISSED. Null sd scales ~1/sqrt(bars), so")
    print(f"  on this frame's {len(df):,} bars the same effect would score about")
    print(f"  z = {2.20 * np.sqrt(len(df)/120000):.1f}.")
    print("  **This test rules out a LARGE regime effect. It cannot rule out a")
    print("  moderate one, and a null result here is not evidence of absence.**")

    print("\nVERDICT")
    if not cr.empty and cr.sig.any():
        print(f"  {int(cr.sig.sum())} ENTRY(S) SHOW A REAL REGIME EFFECT, measured")
        print("      against surrogates that preserve the volatility structure.")
        print("      This is the first conditional result in this project to")
        print("      survive its own null. Before it means anything: it is zero")
        print("      cost, one instrument, and has to clear the funnel and an")
        print("      unseen holdout. These contrasts count as trials.")
        for _, x in cr[cr.sig].iterrows():
            print(f"        {x.entry}: high-low = {x.d:+.3f} vs null "
                  f"{x.mu:+.3f} +/- {x.sd:.3f}, z = {x.z:+.2f}")
    elif not r.sig.any():
        print("  NO REGIME-DEPENDENT EDGE. After calibrating against surrogates")
        print("      that preserve the volatility structure and destroy only the")
        print("      predictable direction, not one cell beats its own null.")
        print("      **Regime switching has nothing to switch between.** Allocating")
        print("      between strategies by market condition can change variance and")
        print("      cost but cannot create expectancy that is not there.")
    else:
        print(f"  {int(r.sig.sum())} CELL(S) BEAT THEIR OWN NULL. This is the first")
        print("      thing in this project to do so. Before it means anything:")
        print("      - it is ZERO COST; check what survives real execution.")
        print("      - it is one instrument; check the others.")
        print("      - it must clear the funnel and an unseen holdout.")
        print("      - these cells count as trials against the deflation bar.")
        for _, x in r[r.sig].iterrows():
            print(f"        {x.entry} in {x.cell}: PF {x.pf:.3f} vs null "
                  f"{x.mu:.3f} +/- {x.sd:.3f}, z = {x.z:.2f}, n = {int(x.n)}")

    print(f"\n  POWER: with {a.surrogates} surrogates the null sd is itself")
    print(f"  estimated to about {1/np.sqrt(2*(a.surrogates-1))*100:.0f}% relative")
    print("  precision. More surrogates tighten the z, they do not change the")
    print("  real profit factor. Splitting into four cells also divides the")
    print("  sample, so this rules out a LARGE regime effect, not a small one.")


if __name__ == "__main__":
    main()
