"""Phase 1 of docs/ROADMAP.md: can the system use external data without lookahead?

Three controls, as the roadmap requires, all on synthetic hourly bars with a
feature released every 24 bars and published 18 bars after it is observed:

  NULL       the feature is noise unrelated to price          -> no signal
  POSITIVE   the feature measures a persistent driver of price -> signal found
  LOOKAHEAD  the feature encodes the returns BETWEEN observing
             and publishing it, which is the CFTC Tuesday-to-
             Friday trap                                      -> joined correctly,
                                                                 no edge; joined by
                                                                 observation time,
                                                                 a large fake one,
                                                                 which leak_check
                                                                 must flag

Each is checked twice: as a rank correlation, and end to end through
engine.simulate with a strategy that reads the feature from its bar, at zero
cost. Thresholds were written before the first run and were not adjusted
afterwards.

Plus the guards: no availability column, invalid names, duplicate release
instants, naive timestamps, overwriting, the strict-inequality boundary, and
max_age.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from apexresearch.features import attach, leak_check, bar_length, _ic
from apexresearch.engine import InstrumentSpec, SizingSpec, simulate
from apexresearch import strategies as S

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)

R, LAG = 24, 18          # release every 24 bars, published 18 bars after observation
N = 24 * 365 * 4         # four years of hourly bars
SIGMA = 0.002


def bars(r, seed_px=100.0):
    """Valid, contiguous, zero-spread hourly bars from a vector of log returns."""
    t = pd.date_range("2018-01-01", periods=len(r), freq="h", tz="UTC")
    c = seed_px * np.exp(np.cumsum(r))
    o = np.r_[seed_px, c[:-1]]
    w = np.abs(np.random.default_rng(99).normal(0, SIGMA * 0.4, len(r))) * c
    df = pd.DataFrame({"time": t, "volume": 100, "mo": o, "mc": c,
                       "mh": np.maximum(o, c) + w, "ml": np.minimum(o, c) - w})
    for s in "ba":
        for k, src in zip("ohlc", ("mo", "mh", "ml", "mc")):
            df[s + k] = df[src]
    df["tlocal"] = df.time.dt.tz_convert("America/New_York")
    return df


def releases(t, values, lag_bars):
    """One row per release: observed at bar o, available lag_bars later."""
    obs = t.iloc[::R].reset_index(drop=True)
    return pd.DataFrame({"obs_time": obs,
                         "avail_time": obs + pd.Timedelta(hours=lag_bars),
                         "value": values})


def fwd(frame):
    c = frame["mc"].astype(float)
    return np.log(c.shift(-1) / c)


# --------------------------------------------------------------------- fixtures
rng = np.random.default_rng(7)

# NULL: price is a random walk, feature is independent noise
r_null = rng.normal(0, SIGMA, N)
px_null = bars(r_null)
idx = np.arange(0, N, R)
f_null = releases(px_null.time, rng.normal(0, 1, len(idx)), LAG)

# POSITIVE: a slow latent drift mu (half-life ~30 days) drives returns; the
# feature measures mu at observation, published LAG bars later. mu persists, so
# it is still informative after publication.
phi = 0.5 ** (1 / 720)
mu = np.zeros(N)
e_sd = 0.15 * SIGMA * np.sqrt(1 - phi ** 2)
for j in range(1, N):
    mu[j] = phi * mu[j - 1] + rng.normal(0, e_sd)
r_pos = mu + rng.normal(0, SIGMA, N)
px_pos = bars(r_pos)
f_pos = releases(px_pos.time, mu[idx], LAG)

# LOOKAHEAD: price is a pure random walk, and each value is the SUM OF THE
# RETURNS between observing and publishing it. No information survives
# publication. Used at observation time, it is a perfect cheat.
r_lk = rng.normal(0, SIGMA, N)
px_lk = bars(r_lk)
leak_vals = np.array([r_lk[o:o + LAG].sum() for o in idx])
f_lk_true = releases(px_lk.time, leak_vals, LAG)
f_lk_wrong = f_lk_true.copy()
f_lk_wrong["avail_time"] = f_lk_wrong["obs_time"]          # the mistake


print("=== the three controls, as rank correlation with next-bar return ===")
cases = [("null", px_null, f_null), ("positive", px_pos, f_pos),
         ("leak, correct timestamps", px_lk, f_lk_true),
         ("leak, WRONG timestamps", px_lk, f_lk_wrong)]
ic = {}
for label, px, f in cases:
    a = attach(px, f, "feat")
    ic[label], n = _ic(a["feat"], fwd(a))
    print(f"    {label:<26} IC {ic[label]:+.4f}  on {n:,} bars")

check(abs(ic["null"]) < 0.03, "NULL: an unrelated feature shows no signal")
check(ic["positive"] > 0.05, "POSITIVE: a genuinely predictive feature is detected")
check(abs(ic["leak, correct timestamps"]) < 0.03,
      "LOOKAHEAD: joined by availability, the leaked information is unusable")
check(ic["leak, WRONG timestamps"] > 0.10,
      "LOOKAHEAD: joined by observation time it is a large fake edge (the trap is real)")

print("\n=== leak_check: does the edge vanish once the data is delayed? ===")
lc = {}
for label, px, f in cases:
    lc[label] = leak_check(px, f)
    x = lc[label]
    print(f"    {label:<26} IC0 {x['ic0']:+.4f}  at +1 interval {x['ic_at_one_interval']:+.4f}"
          f"  ratio {x['ratio']:+.2f}  suspect={x['suspect_leak']}")
check(lc["leak, WRONG timestamps"]["suspect_leak"],
      "leak_check FLAGS a timestamp that is earlier than reality")
check(not lc["positive"]["suspect_leak"],
      "leak_check does NOT flag a genuine, persistent edge")
check(not lc["leak, correct timestamps"]["suspect_leak"],
      "leak_check does not flag correctly timestamped data")
check(not lc["null"]["suspect_leak"], "leak_check does not flag noise")

print("\n=== end to end through engine.simulate, zero cost ===")


def feat_entry(d, i, ctx, p):
    """Reads the feature straight off the bar, as a real strategy will."""
    row = d.iloc[i]
    v = getattr(row, "feat")
    if v is None or not np.isfinite(v) or v == 0:
        return None
    stop = row.mc * SIGMA * 8          # wide: let the signal, not the stop, decide
    if v > 0:
        return {"dir": "LONG", "sl": row.mc - stop, "entry_ref": row.mc}
    return {"dir": "SHORT", "sl": row.mc + stop, "entry_ref": row.mc}


strat = S.make_strategy(feat_entry, S.FILTERS["none"][0], "time_stop")
spec = InstrumentSpec("TEST", 0.0, 0.0, 1.0, 1.0)
size = SizingSpec(min_units=0.01, units_precision=2, rounding="nearest",
                  risk_pct=None, risk_home=15.0, unit_cap=1000)
params = {"rr": None, "max_bars": 6}
pf = {}
for label, px, f in cases[1:]:
    a = attach(px, f, "feat")
    tr = simulate(a, strat, params, spec, size, baseline_equity=2000.0, detailed=True)
    gw, gl = tr.pnl[tr.pnl > 0].sum(), abs(tr.pnl[tr.pnl <= 0].sum())
    pf[label] = gw / gl if gl > 0 else np.inf
    print(f"    {label:<26} {len(tr):>5} trades  PF {pf[label]:.3f}")

check(pf["leak, WRONG timestamps"] > 1.20,
      "engine: the observation-time join produces a large fake profit factor")
check(0.80 <= pf["leak, correct timestamps"] <= 1.20,
      "engine: the availability join leaves a coin flip, as it should")
check(pf["positive"] > 1.05, "engine: the genuine feature carries through to profit")
check("feat" in a.columns and "feat_age_h" in a.columns,
      "the strategy read the feature from the bar via FastFrame")

print("\n=== guards ===")
def raises(fn, needle):
    try:
        fn()
    except ValueError as e:
        return needle in str(e)
    return False

check(raises(lambda: attach(px_null, f_null.drop(columns="avail_time"), "x"),
             "Observation time is NOT availability time"),
      "a series with no availability column is REFUSED, not defaulted")
check(raises(lambda: attach(px_null, f_null, "cot-net"), "not a valid Python identifier"),
      "an invalid name is refused (FastFrame would silently rename it)")
check(raises(lambda: attach(px_null, f_null, "class"), "not a valid Python identifier"),
      "a Python keyword is refused")
dup = pd.concat([f_null.iloc[:3], f_null.iloc[:1]])
check(raises(lambda: attach(px_null, dup, "x"), "same availability instant"),
      "two values released at the same instant are refused")
naive = f_null.copy(); naive["avail_time"] = naive["avail_time"].dt.tz_localize(None)
check(raises(lambda: attach(px_null, naive, "x"), "tz-aware"),
      "naive timestamps are refused")
once = attach(px_null, f_null, "x")
check(raises(lambda: attach(once, f_null, "x"), "already exists"),
      "an existing column is never overwritten")
check(bar_length(px_null) == pd.Timedelta(hours=1), "bar length inferred as 1 hour")

# STRICT boundary: a value available EXACTLY at bar i's decision time is not
# used on bar i, only from bar i+1.
t = px_null.time
edge = pd.DataFrame({"avail_time": [t.iloc[10] + pd.Timedelta(hours=1)], "value": [5.0]})
b = attach(px_null, edge, "edge")
check(np.isnan(b["edge"].iloc[10]) and b["edge"].iloc[11] == 5.0,
      "available exactly at decision time -> unusable on that bar, usable on the next")

stale = attach(px_null, f_null, "fresh", max_age=pd.Timedelta(hours=6))
check(stale["fresh"].isna().any() and stale["fresh"].notna().any(),
      "max_age blanks values older than the limit and keeps the rest")
check((stale["fresh_age_h"].dropna() > 0).all(),
      "every attached value has a strictly positive age (it predates the decision)")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL FEATURE PLUMBING CHECKS PASS")
raise SystemExit(0)
