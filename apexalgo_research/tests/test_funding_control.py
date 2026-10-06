"""Controls for funding_control.py, on synthetic data, before it touches real prices.

Built at the level the test works on: each interval between entries gets a total
return B_k, spread over its hours, and each settlement's funding rate is built
from the interval that just ended, as Binance's is from the premium.

  NULL            funding unrelated to anything            -> closes
  REVERSAL ONLY   price partly reverses each interval, and funding is merely a
                  noisy copy of the interval that just ended. The UNCONTROLLED
                  IC is strongly significant, which is exactly how the real
                  screen could have passed with no funding effect at all. The
                  control must CLOSE it.
  GENUINE         the same reversal AND funding carries its own persistent
                  information, pushing returns the SAME way as the reversal does
                  (negative, like the real result)          -> must SURVIVE
  SIGN FLIPS      funding's own information pushes the OPPOSITE way to the raw
                  correlation, so the raw IC is all reversal and what is left
                  after the control is a different effect that never passed
                  anything                                    -> must CLOSE

The SIGN FLIPS case was the first "genuine" fixture. It closed, and the gate was
right to close it: the first version of this file expected it to pass because the
fixture had been built with the wrong direction. Kept as a control, with the
expectation corrected, because it proves the same-sign rule does its job. The
test itself was not changed.

Plus: the rows line up with the screen's own entry rule (prev ends exactly where
fwd begins), and the z values are the screen's own.

Thresholds written before the first run.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from funding_control import aligned, control
from funding_screen import Z_CRIT, trailing_z

fails = []
def check(c, m):
    print(f"  {'ok  ' if c else 'FAIL'}  {m}")
    if not c:
        fails.append(m)

g = np.random.default_rng(23)
SD = 0.017                                         # an 8-hour crypto return
t_full = pd.date_range("2020-01-01", "2023-12-31 23:00", freq="h", tz="UTC")
t = t_full.delete(g.choice(np.arange(600, len(t_full) - 600), 25, replace=False))
N = len(t)
decide = (t + pd.Timedelta(hours=1)).astype("datetime64[ns, UTC]").to_numpy()
settle = pd.date_range("2020-01-01", "2023-12-31 16:00", freq="8h", tz="UTC")
settle = settle + pd.to_timedelta(g.integers(0, 48, len(settle)), unit="ms")
K = len(settle)
idx = np.searchsorted(decide, settle.astype("datetime64[ns, UTC]").to_numpy(), side="right")
blk = np.searchsorted(idx, np.arange(N), side="left") - 1      # bar i -> interval it closes in
blen = np.bincount(np.clip(blk, 0, None), minlength=K).astype(float)


def build(rho, beta, w_prev, w_x, seed):
    r = np.random.default_rng(seed)
    x = np.zeros(K)
    for k in range(1, K):
        x[k] = 0.97 * x[k - 1] + r.normal()
    x /= x.std()
    B = np.zeros(K)
    for k in range(1, K):
        B[k] = rho * B[k - 1] + beta * SD * x[k] + r.normal(0, SD)
    # settlement k's rate reflects the interval that ENDED at it (B[k-1]) and its own x[k]
    prev = np.r_[0.0, B[:-1]]
    rate = 1e-4 + 1e-4 * (w_prev * prev / SD + w_x * x + 0.15 * r.normal(size=K))
    hr = np.where(blk >= 0, B[np.clip(blk, 0, None)] / np.maximum(blen[np.clip(blk, 0, None)], 1), 0.0)
    hr = hr + r.normal(0, SD * 0.02, N)
    bars = pd.DataFrame({"time": t, "mc": 30000 * np.exp(np.cumsum(hr))})
    fund = pd.DataFrame({"avail_time": settle, "interval_h": 8, "rate": rate})
    return bars, fund


cases = {
    "null":          build(rho=0.0,   beta=0.0,  w_prev=0.0, w_x=1.0, seed=1),
    "reversal only": build(rho=-0.15, beta=0.0,  w_prev=1.0, w_x=0.0, seed=2),
    "genuine":       build(rho=-0.15, beta=-0.10, w_prev=1.0, w_x=1.0, seed=3),
    "sign flips":    build(rho=-0.15, beta=0.10,  w_prev=1.0, w_x=1.0, seed=3),
}
res = {k: control(b, f, k) for k, (b, f) in cases.items()}

print(f"threshold |z| > {Z_CRIT:.2f}\n")
print(f"{'case':<15}{'n':>6}{'raw IC':>9}{'raw z':>8}{'partial':>10}{'partial z':>11}{'z~prev':>9}  passes")
for k, r in res.items():
    print(f"{k:<15}{r['n']:>6}{r['raw_ic']:>+9.4f}{r['raw_z']:>+8.2f}{r['partial']:>+10.4f}"
          f"{r['partial_z']:>+11.2f}{r['z_vs_prev']:>+9.3f}  {r['passes']}")
print()

check(not res["null"]["passes"], "NULL: unrelated funding is closed")
check(abs(res["reversal only"]["raw_z"]) > 4.0,
      "REVERSAL ONLY: the UNCONTROLLED IC looks strongly significant (the trap is real)")
check(abs(res["reversal only"]["partial_z"]) < Z_CRIT,
      "REVERSAL ONLY: holding the previous return fixed, nothing is left")
check(not res["reversal only"]["passes"], "REVERSAL ONLY: the control CLOSES it")
check(res["reversal only"]["z_vs_prev"] > 0.5,
      "REVERSAL ONLY: and corr(z, prev) shows funding was just lagged price")
check(res["genuine"]["passes"], "GENUINE: funding's own information SURVIVES the control")
check(abs(res["genuine"]["partial_z"]) > 3.0, "GENUINE: with room to spare")
check(abs(res["sign flips"]["partial_z"]) > Z_CRIT and
      np.sign(res["sign flips"]["partial"]) != np.sign(res["sign flips"]["raw_ic"]),
      "SIGN FLIPS: a significant residual exists, but it points the other way")
check(not res["sign flips"]["passes"],
      "SIGN FLIPS: so it CLOSES; the effect that passed the screen was reversal")

# alignment: the rows really are the screen's own, and prev ends where fwd begins
b, f = cases["genuine"]
d = aligned(b, f)
c = b["mc"].to_numpy()
zf = trailing_z(f[["avail_time", "rate"]])
kk = np.arange(1, K - 1)
ok = (idx[kk + 1] < N) & (idx[kk + 1] > idx[kk]) & (idx[kk] > idx[kk - 1]) & np.isfinite(zf[kk])
kk = kk[ok]
check(np.allclose(d["z"].to_numpy(), zf[kk]), "z values are the screen's own trailing_z output")
check(np.allclose(d["prev"].to_numpy(), np.log(c[idx[kk]] / c[idx[kk - 1]])) and
      np.allclose(d["fwd"].to_numpy(), np.log(c[idx[kk + 1]] / c[idx[kk]])),
      "prev runs entry k-1 -> k and fwd runs entry k -> k+1: they meet exactly")

print("\n" + "=" * 60)
if fails:
    print(f"{len(fails)} FAILED")
    for m in fails:
        print("  -", m)
    raise SystemExit(1)
print("ALL FUNDING CONTROL CHECKS PASS")
raise SystemExit(0)
