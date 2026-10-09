"""Phase 3, Step 4, check 1: does BTCUSDT's Step 3 result clear the deflated Sharpe bar?

Fixed by the Step 4 amendment in docs/FUNDING_PREREG.md, committed before this
file could compute anything on real data:

  function     deflated_sharpe() from apexresearch/metrics.py, the funnel's own
  threshold    DSR above 0.95, the funnel's own
  observations each completed Step 3 trade's net P&L divided by account
               equity at its entry, so compounding equity does not distort it
  trials       1,148: PRIOR_TRIALS 188 plus 960 distinct configs on record
  clustering   none; one instrument, trades never overlap

Checks 2 to 5 run only if this passes. If it fails, Phase 3 closes and the
holdout is never downloaded.

This re-measures the Step 3 strategy, so it adds no trial. Train and validation
only, via apexresearch.crypto.load(). Writes nothing.

  python funding_dsr.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.crypto import CRYPTO_SPLIT_DATE, load
from apexresearch.metrics import deflated_sharpe
from funding_rule import COST_BP, simulate
from funding_screen import trailing_z

SYMBOL = "BTCUSDT"
PRIOR_TRIALS = 188          # must equal PRIOR_TRIALS in apexresearch/discover.py
ON_RECORD = 960             # distinct configs in results.parquet
N_TRIALS = PRIOR_TRIALS + ON_RECORD
DSR_MIN = 0.95


def trade_returns(frame: pd.DataFrame, funding: pd.DataFrame) -> np.ndarray:
    """Step 3's own simulation, at Step 3's own costs; per-trade net return on entry equity."""
    f = funding.sort_values("avail_time").reset_index(drop=True)
    z = trailing_z(f[["avail_time", "rate"]])
    tr = simulate(frame, f, z, COST_BP)["trades"]
    return (tr["pnl"] / tr["entry_eq"]).to_numpy(dtype=float)


def check(frame: pd.DataFrame, funding: pd.DataFrame) -> dict:
    r = trade_returns(frame, funding)
    d = deflated_sharpe(r, n_trials=N_TRIALS)
    d["n_trades"] = len(r)
    d["passes"] = bool(d.get("dsr", 0.0) > DSR_MIN)
    return d


def main():
    print("Pre-registered Step 4 check 1, docs/FUNDING_PREREG.md (Step 4 amendment).")
    print(f"{SYMBOL} only. Train+validation only (crypto split {CRYPTO_SPLIT_DATE}).")
    print(f"Funnel's own deflated_sharpe(), DSR must exceed {DSR_MIN}, trials {N_TRIALS:,}.\n")
    d = check(load(SYMBOL, "1h"), load(SYMBOL, "funding"))
    print(f"  trades                      {d['n_trades']}")
    print(f"  per-trade Sharpe            {d['sharpe']:+.4f}")
    print(f"  luck bar (expected max)     {d['expected_max_sharpe']:.4f}")
    print(f"  skew / kurtosis             {d.get('skew', float('nan')):+.3f} / {d.get('kurtosis', float('nan')):.3f}")
    print(f"  DSR                         {d['dsr']:.4f}")
    print(f"\n  estimate written before this ran: per-trade Sharpe 0.07 to 0.11, DSR about 0.01 to 0.03")
    if d["passes"]:
        print("\nVERDICT: PASSES. Checks 2 to 5 follow, each as pre-registered, in order.")
    else:
        print("\nVERDICT: FAILS. Phase 3 closes as pre-registered. No further checks run and the")
        print("  holdout is not downloaded. The funding signal's Step 3 result is not")
        print("  distinguishable from the best of the hypotheses tested by luck.")
    print("\nTrials: none added; this re-measures the Step 3 strategy.")


if __name__ == "__main__":
    main()
