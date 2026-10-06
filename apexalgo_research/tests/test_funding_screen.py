"""Controls for funding_screen.py, on synthetic data, BEFORE it touches real prices.

The fixture is deliberately MESSIER than the real data, because Phase 2's fixture
was cleaner than reality and the first real run crashed on what it lacked:

  - settlement stamps carry random 0-47 ms jitter (the real maximum seen)
  - funding pinned at the 0.01% baseline for 120 days, so a 90-day window has
    ZERO spread: z must come out missing, never infinite
  - a stretch of 4-hour funding intervals (Binance has moved contracts to 4h)
  - 40 missing price hours scattered through the series

  NULL       funding persistent, unrelated to price             -> closes
  POSITIVE   funding genuinely drives the next interval's drift  -> passes
  LEAK       each value is the return over the period it settles, stamped at the
             START of that period instead of the end. This is exactly the error
             the premium-index check ruled out in the real data, and +1 hour
             does NOT fix it (seven of eight hours still leak), so leak_check is
             the only thing standing between it and a pass. It must refuse.

Thresholds written before the first run.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from funding_screen import screen, trailing_z, Z_CRIT

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)

g = np.random.default_rng(17)
SIG = 0.006
t_full = pd.date_range("2020-01-01", "2023-12-31 23:00", freq="h", tz="UTC")
drop = g.choice(np.arange(500, len(t_full) - 500), 40, replace=False)
t = t_full.delete(drop)                                   # missing price hours
N = len(t)
decide = (t + pd.Timedelta(hours=1)).astype("datetime64[ns, UTC]").to_numpy()

# settlements every 8h, with a 4h stretch in the middle, plus ms jitter
s8a = pd.date_range("2020-01-01", "2021-06-30 16:00", freq="8h", tz="UTC")
s4 = pd.date_range("2021-07-01", "2021-09-30 20:00", freq="4h", tz="UTC")
s8b = pd.date_range("2021-10-01", "2023-12-31 16:00", freq="8h", tz="UTC")
settle = s8a.append(s4).append(s8b)
settle = settle + pd.to_timedelta(g.integers(0, 48, len(settle)), unit="ms")
K = len(settle)
eff = settle.astype("datetime64[ns, UTC]").to_numpy()


def ar1(seed, phi=0.97):
    r = np.random.default_rng(seed)
    x = np.zeros(K)
    for k in range(1, K):
        x[k] = phi * x[k - 1] + r.normal()
    return 1e-4 + 1e-4 * x / x.std()                     # funding-sized numbers


def pin(x):
    """120 days at exactly the baseline, so some 90-day windows have zero spread."""
    y = x.copy()
    m = (settle >= pd.Timestamp("2022-06-01", tz="UTC")) & (settle < pd.Timestamp("2022-09-29", tz="UTC"))
    y[np.asarray(m)] = 1e-4
    return y


def bars(r):
    c = 30000 * np.exp(np.cumsum(r))
    return pd.DataFrame({"time": t, "mc": c})


def funding(x, avail=None):
    return pd.DataFrame({"avail_time": settle if avail is None else avail,
                         "interval_h": 8, "rate": x})


k_at = np.searchsorted(eff, np.r_[decide[0], decide[:-1]], side="left") - 1

# NULL
x_null = pin(ar1(1))
res_null = screen(bars(g.normal(0, SIG, N)), funding(x_null), "NULL")

# POSITIVE: each hour drifts with the latest settled rate
x_pos = pin(ar1(2))
z_drive = (x_pos - x_pos.mean()) / x_pos.std()
drift = np.where(k_at >= 0, 0.11 * SIG * np.sqrt(8) * z_drive[np.clip(k_at, 0, None)] / 8, 0.0)
res_pos = screen(bars(drift + g.normal(0, SIG, N)), funding(x_pos), "POS")

# LEAK: value = return over the period it settles, stamped at the period START
r_lk = g.normal(0, SIG, N)
px = bars(r_lk)
lc = px["mc"].to_numpy()
start = (settle - pd.Timedelta(hours=8)).astype("datetime64[ns, UTC]").to_numpy()
i_end = np.searchsorted(decide, eff, side="right") - 1
i_start = np.searchsorted(decide, start, side="right") - 1
okk = (i_start >= 0) & (i_end >= 0)
x_lk = np.where(okk, np.log(lc[np.clip(i_end, 0, None)] / lc[np.clip(i_start, 0, None)]), 0.0)
res_lk_true = screen(px, funding(x_lk), "LEAK-OK")
wrong = pd.DataFrame({"avail_time": settle, "early": settle - pd.Timedelta(hours=8),
                      "interval_h": 8, "rate": x_lk})
res_lk_wrong = screen(px, wrong, "LEAK-EARLY", avail_col="early")

print(f"Bonferroni threshold |z| > {Z_CRIT:.2f}\n")
print(f"{'case':<26}{'n':>6}{'IC':>9}{'z':>8}{'IC +1h':>9}{'z +1h':>8}  leak?  passes")
for lab, r in (("null", res_null), ("positive", res_pos),
               ("leak, stamped at the end", res_lk_true),
               ("leak, stamped 8h early", res_lk_wrong)):
    p, b = r["primary"], r["robust"]
    print(f"{lab:<26}{p['n']:>6}{p['ic']:>+9.4f}{p['z']:>+8.2f}{b['ic']:>+9.4f}{b['z']:>+8.2f}"
          f"  {str(r['leak']['suspect_leak']):<6} {r['passes']}")
print()

check(not res_null["passes"], "NULL: unrelated funding is closed")
check(res_pos["passes"], "POSITIVE: a genuine funding effect passes all three gates")
check(res_pos["primary"]["z"] > 4.0, "POSITIVE: detected with room to spare")
check(not res_lk_true["passes"], "LEAK stamped correctly at settlement: closed, no edge")
check(res_lk_wrong["primary"]["z"] > 4.0, "LEAK stamped 8h early: a large FAKE IC (the trap is real)")
check(res_lk_wrong["gate"]["robust"],
      "...and +1 hour does NOT catch it, as expected (seven of eight hours still leak)")
check(res_lk_wrong["leak"]["suspect_leak"], "...so leak_check MUST, and does, flag it")
check(not res_lk_wrong["passes"], "...and the gate refuses it")

z_null = trailing_z(funding(x_null)[["avail_time", "rate"]])
check(np.isinf(z_null).sum() == 0, "a 120-day pinned stretch never produces an infinite z")
check(np.isnan(z_null).sum() > 200, "pinned windows come out MISSING (warm-up plus zero-spread)")
check(res_null["pinned"] > 200 and res_pos["pinned"] > 200, "the screen reports how many had no z")
check(0.02 < res_pos["primary"]["mde"] < 0.045,
      "stated minimum detectable IC is in the range the pre-registration claims")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("ALL FUNDING SCREEN CONTROLS PASS")
raise SystemExit(0)
