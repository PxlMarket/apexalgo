"""Phase 3, step 1: does the funding effect survive controlling for price reversal?

Fixed by the 5 October amendment in docs/FUNDING_PREREG.md, written and committed
before this file existed.

WHY THIS TEST EXISTS
Binance's funding rate is built from the perpetual's premium over the previous
eight hours, and that premium moves with price. So "high funding is followed by
weaker returns" could just be "a price rise is followed by a partial reversal",
with funding as a noisy stand-in for the rise. If so, there is no funding effect
at all, only short-term reversal reached by a longer road.

THE TEST
For each settlement: z (the screen's own feature, same function, same values),
the target (the next interval's return, as in the screen), and the PREVIOUS
interval's return (entry of the previous settlement to entry of this one, fully
known at the decision). Partial Spearman correlation of z with the target,
holding the previous return fixed. Pass, per instrument: same sign as the
uncontrolled IC on the same rows, and |r x sqrt(n-2)| > 1.96.

Also reported: corr(z, previous return), which involves no forward return.
NOT computed: the previous return's own correlation with the target. That is a
different hypothesis (8-hour reversal) and would need its own pre-registration.

Train and validation only, via apexresearch.crypto.load(). Writes nothing.

  python funding_control.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.crypto import CRYPTO_SPLIT_DATE, SYMBOLS, load
from apexresearch.features import bar_length
from funding_screen import Z_CRIT, trailing_z


def aligned(frame: pd.DataFrame, funding: pd.DataFrame,
            avail_col: str = "avail_time") -> pd.DataFrame:
    """(z, prev, fwd) per settlement, all on the screen's own entry rule.

    Entry for settlement k is the first bar decided strictly after it, exactly
    as in funding_screen.per_settlement. fwd runs entry k -> entry k+1, prev runs
    entry k-1 -> entry k, so prev ends precisely where fwd begins.
    """
    f = funding.sort_values(avail_col).reset_index(drop=True)
    z = trailing_z(pd.DataFrame({"avail_time": f[avail_col].to_numpy(),
                                 "rate": f["rate"].to_numpy()}))
    bar = bar_length(frame)
    ns = "datetime64[ns, UTC]"
    decide = (frame["time"].dt.tz_convert("UTC").astype(ns) + bar).to_numpy()
    close = frame["mc"].to_numpy(dtype=float)
    idx = np.searchsorted(decide, pd.to_datetime(f[avail_col], utc=True).astype(ns).to_numpy(),
                          side="right")
    n, K = len(frame), len(f)
    k = np.arange(1, K - 1)
    a, b, c = idx[k - 1], idx[k], idx[k + 1]
    ok = (c < n) & (c > b) & (b > a) & np.isfinite(z[k])
    k, a, b, c = k[ok], a[ok], b[ok], c[ok]
    return pd.DataFrame({"z": z[k], "prev": np.log(close[b] / close[a]),
                         "fwd": np.log(close[c] / close[b])})


def _resid(y: np.ndarray, x: np.ndarray) -> np.ndarray:
    X = np.column_stack([np.ones_like(x), x])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return y - X @ beta


def partial_ic(d: pd.DataFrame) -> dict:
    n = len(d)
    rz, rf, rp = (d[c].rank().to_numpy(dtype=float) for c in ("z", "fwd", "prev"))
    raw = float(np.corrcoef(rz, rf)[0, 1])
    part = float(np.corrcoef(_resid(rz, rp), _resid(rf, rp))[0, 1])
    return {"n": n, "raw_ic": raw, "raw_z": raw * np.sqrt(n - 1),
            "partial": part, "partial_z": part * np.sqrt(n - 2),
            "z_vs_prev": float(np.corrcoef(rz, rp)[0, 1])}


def control(frame: pd.DataFrame, funding: pd.DataFrame, symbol: str,
            avail_col: str = "avail_time") -> dict:
    r = partial_ic(aligned(frame, funding, avail_col))
    r["symbol"] = symbol
    r["passes"] = bool(np.isfinite(r["partial_z"]) and abs(r["partial_z"]) > Z_CRIT
                       and np.sign(r["partial"]) == np.sign(r["raw_ic"]))
    return r


def main():
    print(f"Pre-registered control, docs/FUNDING_PREREG.md (5 October amendment).")
    print(f"Train+validation only (crypto split {CRYPTO_SPLIT_DATE}). |z| must exceed {Z_CRIT:.2f},")
    print("same sign as the uncontrolled IC.\n")
    res = [control(load(s, "1h"), load(s, "funding"), s) for s in SYMBOLS]
    print(f"{'symbol':<9}{'n':>6}{'raw IC':>9}{'raw z':>8}{'partial':>10}{'partial z':>11}"
          f"{'corr(z, prev)':>15}")
    print("-" * 68)
    for r in res:
        print(f"{r['symbol']:<9}{r['n']:>6}{r['raw_ic']:>+9.4f}{r['raw_z']:>+8.2f}"
              f"{r['partial']:>+10.4f}{r['partial_z']:>+11.2f}{r['z_vs_prev']:>+15.3f}")
    print("\ncorr(z, prev) is how much the funding signal simply tracks the last 8 hours'")
    print("price. It involves no forward return, so it is description, not a test.\n")
    for r in res:
        v = "SURVIVES: continues to step 3" if r["passes"] else "CLOSES: it was price reversal"
        print(f"  {r['symbol']:<9} -> {v}")
    if not any(r["passes"] for r in res):
        print("\nVERDICT: the funding effect does not survive the control on either instrument.")
        print("  Phase 3 closes as pre-registered.")
    else:
        print("\nVERDICT: funding carries information beyond the last interval's price move on")
        print("  at least one instrument. Next is step 3: a pre-registered trading rule, with")
        print("  fees, funding and slippage charged, before any holdout is touched.")
    print("\nTrials: 2 real-data evaluations. PRIOR_TRIALS 182 -> 184.")


if __name__ == "__main__":
    main()
