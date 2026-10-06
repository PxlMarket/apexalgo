"""Controls for cot_screen.py, run on synthetic data BEFORE it touches real prices.

Uses the real availability rule from cot_fetch.py on a weekly Tuesday schedule,
and synthetic hourly prices from 2010 to 2021, inside the train window.

  NULL       positioning is a persistent series unrelated to price -> closes
  POSITIVE   positioning genuinely drives the following week's drift -> passes
  LEAK       the value is the Tuesday-to-Friday return, i.e. exactly what a
             COT number would leak if used on its as-of date. Screened with the
             correct Friday availability it must close. Screened with the as-of
             time it must show a large fake IC, and the gate must STILL refuse it.

Thresholds written before the first run.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from cot_fetch import availability
from cot_screen import screen, Z_CRIT

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)

SIGMA = 0.002
t = pd.date_range("2010-01-04", "2021-12-30", freq="h", tz="UTC")
N = len(t)
decide = (t + pd.Timedelta(hours=1)).astype("datetime64[ns, UTC]").to_numpy()

# Weekly Tuesdays, WITH holiday weeks like the real schedule. The first version
# of this fixture used a perfectly regular Tuesday series, so it never produced
# two reports released at the same instant, and the real run crashed on exactly
# that. Shifting a Tuesday to Wednesday maps it to the FOLLOWING Friday, the same
# instant as the next report: the real Jul 2000 / Jan 2007 pattern. Mondays are
# added too, which map to their own Friday and must NOT collide.
_tue = pd.date_range("2004-01-06", "2021-12-28", freq="7D")
_sched = pd.Series(_tue)
_rng = np.random.default_rng(31)
_wed = _rng.choice(np.arange(5, len(_tue) - 5), 12, replace=False)
_mon = _rng.choice(np.setdiff1d(np.arange(5, len(_tue) - 5), np.r_[_wed, _wed + 1]), 12, replace=False)
_sched.iloc[_wed] = _sched.iloc[_wed] + pd.Timedelta(days=1)
_sched.iloc[_mon] = _sched.iloc[_mon] - pd.Timedelta(days=1)
as_of = _sched
avail = availability(as_of)
eff = avail.astype("datetime64[ns, UTC]").to_numpy()
K = len(as_of)


def ar1(seed, phi=0.95):
    g = np.random.default_rng(seed)
    x = np.zeros(K)
    for k in range(1, K):
        x[k] = phi * x[k - 1] + g.normal()
    return x / x.std()


def bars(r):
    c = 100 * np.exp(np.cumsum(r))
    o = np.r_[100.0, c[:-1]]
    w = np.abs(np.random.default_rng(5).normal(0, SIGMA * 0.4, len(r))) * c
    df = pd.DataFrame({"time": t, "mo": o, "mc": c,
                       "mh": np.maximum(o, c) + w, "ml": np.minimum(o, c) - w})
    return df


def cot(x, extra=None):
    d = pd.DataFrame({"instrument": "TEST", "as_of": as_of, "avail_time": avail,
                      "oi": 1.0, "nc_long": x, "nc_short": 0.0})
    if extra is not None:
        d["wrong_avail"] = extra
    return d


def latest_report_at(times):
    """Index of the latest report available strictly before each time."""
    return np.searchsorted(eff, times, side="left") - 1


# ---- NULL
g = np.random.default_rng(11)
px_null = bars(g.normal(0, SIGMA, N))
res_null = screen(px_null, cot(ar1(1)), "TEST")

# ---- POSITIVE: the week after a report drifts with that report's value
x_pos = ar1(2)
k_at = latest_report_at(np.r_[decide[0], decide[:-1]])
drift = np.where(k_at >= 0, 0.0067 * x_pos[np.clip(k_at, 0, None)] / 168, 0.0)
px_pos = bars(drift + g.normal(0, SIGMA, N))
res_pos = screen(px_pos, cot(x_pos), "TEST")

# ---- LEAK: value = return from Tuesday 21:00 UTC to the Friday release
r_lk = g.normal(0, SIGMA, N)
px_lk = bars(r_lk)
lc = px_lk["mc"].to_numpy()
tue = (as_of.dt.tz_localize("UTC") + pd.Timedelta(hours=21)).astype("datetime64[ns, UTC]").to_numpy()
i_tue = np.searchsorted(decide, tue, side="right") - 1
i_fri = np.searchsorted(decide, eff, side="right") - 1
ok = (i_tue >= 0) & (i_fri >= 0)
x_lk = np.where(ok, np.log(lc[np.clip(i_fri, 0, None)] / lc[np.clip(i_tue, 0, None)]), 0.0)
wrong = as_of.dt.tz_localize("UTC") + pd.Timedelta(hours=21)
c_lk = cot(x_lk, extra=wrong)
res_lk_true = screen(px_lk, c_lk, "TEST")
res_lk_wrong = screen(px_lk, c_lk, "TEST", avail_col="wrong_avail")

from cot_screen import prepare
_coll = int(pd.Series(avail).duplicated().sum())
print(f"fixture schedule: {K} reports, {_coll} release instants shared by two reports\n")
print(f"Bonferroni threshold |z| > {Z_CRIT:.2f}\n")
print(f"{'case':<28}{'n':>5}{'IC':>9}{'z':>8}{'IC +3d':>9}{'z +3d':>8}  leak?  passes")
for lab, r in (("null", res_null), ("positive", res_pos),
               ("leak, Friday availability", res_lk_true),
               ("leak, as-of availability", res_lk_wrong)):
    p, b = r["primary"], r["robust"]
    print(f"{lab:<28}{p['n']:>5}{p['ic']:>+9.4f}{p['z']:>+8.2f}{b['ic']:>+9.4f}{b['z']:>+8.2f}"
          f"  {str(r['leak']['suspect_leak']):<6} {r['passes']}")
print()

check(not res_null["passes"], "NULL: unrelated positioning is closed")
check(abs(res_null["primary"]["z"]) < Z_CRIT, "NULL: its IC does not clear the threshold")
check(res_pos["passes"], "POSITIVE: a genuine positioning effect passes all three gates")
check(res_pos["primary"]["z"] > 4.0, "POSITIVE: detected with room to spare")
check(not res_lk_true["passes"], "LEAK with correct Friday availability: closed, no edge")
check(abs(res_lk_true["primary"]["z"]) < Z_CRIT, "LEAK correct: IC does not clear the threshold")
check(res_lk_wrong["primary"]["z"] > 4.0,
      "LEAK used on its as-of date: a large FAKE IC (the trap is real on this schedule)")
check(not res_lk_wrong["passes"],
      "LEAK used on its as-of date: the gate STILL refuses it")
check(not res_lk_wrong["gate"]["robust"],
      "...and it is the +3-day rule that catches it, as designed")
check(res_lk_wrong["leak"]["suspect_leak"],
      "...and leak_check flags it independently")
check(_coll >= 10, "the fixture really does contain shared release instants (holiday weeks)")
# keep-the-newer rule, checked directly
_two = pd.DataFrame({"instrument": "T", "as_of": pd.to_datetime(["2010-01-06", "2010-01-12"]),
                     "avail_time": availability(pd.Series(pd.to_datetime(["2010-01-06", "2010-01-12"]))),
                     "oi": 1.0, "nc_long": [1.0, 2.0], "nc_short": 0.0})
check(_two.avail_time.nunique() == 1, "a Wednesday and the next Tuesday share one release instant")
_hist = pd.concat([pd.DataFrame({"instrument": "T",
                                 "as_of": pd.date_range("2005-01-04", periods=160, freq="7D"),
                                 "oi": 1.0, "nc_long": np.arange(160.0), "nc_short": 0.0}), _two])
_hist["avail_time"] = availability(_hist.as_of.reset_index(drop=True)).values
_p = prepare(_hist, "T")
_kept = _p[_p.as_of.isin(_two.as_of)]
check(len(_kept) == 1 and _kept.as_of.iloc[0] == pd.Timestamp("2010-01-12"),
      "where two reports share an instant, the NEWER as-of is the one kept")
check(_p.avail_time.is_unique, "after prepare(), every release instant is unique")
check(0.05 < res_pos["primary"]["mde"] < 0.15,
      "the stated minimum detectable IC is in the range the pre-registration claims")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL COT SCREEN CONTROLS PASS")
raise SystemExit(0)
