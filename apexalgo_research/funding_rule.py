"""Phase 3, Step 3: does the funding signal survive being traded, with real costs?

Every choice is fixed by the 8 October amendment in docs/FUNDING_PREREG.md,
written and committed before this file could compute a return. In short:

  signal    the screen's own z (same trailing_z), one decision per settlement
  rule      short above +1, long below -1, flat when z crosses zero; a jump
            straight through both exits and re-enters in one decision
  fill      market, at the close of the first hourly bar decided strictly
            after the settlement (the price the screen measured from)
  size      1x notional, no leverage, no stop; units fixed for the whole trade
  costs     6 bp of notional per side, and EXACT funding at every settlement
            strictly after the entry fill and at or before the exit fill,
            priced at the close of the bar ending at that settlement
  pass      PF >= 1.25 net, >= 30 trades, and PF > 1.00 with fees and spread
            doubled (12 bp per side). Drawdown at 1x is REPORTED, not gated:
            it depends on size, not edge, and gets its limit at Step 4. See
            the revision in the amendment, and tests/calibrate_funding_gates.py
            for why the first gate set (DD <= 25%, >= 100 trades) was replaced
            before any real return was computed: it could not detect even a
            planted edge six times the screen's size.

Fail closes the instrument. Nothing else is tried in its place.

Train and validation only, via apexresearch.crypto.load(); the holdout was
never downloaded. Writes nothing.

  python crypto_fetch.py    (once)
  python funding_rule.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))

from apexresearch.crypto import CRYPTO_SPLIT_DATE, SYMBOLS, load
from apexresearch.features import bar_length
from funding_screen import trailing_z

COST_BP = 6.0
STRESS_BP = 12.0
ENTER = 1.0
START_EQUITY = 10_000.0
GATES = {"pf": 1.25, "trades": 30, "pf_stress": 1.00}


def schedule(frame: pd.DataFrame, funding: pd.DataFrame) -> dict:
    """Bar indices for every settlement: where its funding is priced, where it fills."""
    ns = "datetime64[ns, UTC]"
    decide = (frame["time"].dt.tz_convert("UTC").astype(ns) + bar_length(frame)).to_numpy()
    t = pd.to_datetime(funding["avail_time"], utc=True).astype(ns).to_numpy()
    return {
        "fill": np.searchsorted(decide, t, side="right"),        # first bar decided AFTER it
        "settle": np.searchsorted(decide, t, side="right") - 1,  # bar whose close is AT or before it
    }


def target(s: int, z: float) -> int:
    """The pre-registered state machine. Missing z changes nothing."""
    if not np.isfinite(z):
        return s
    if (s == -1 and z <= 0) or (s == 1 and z >= 0):
        s = 0
    if s == 0:
        if z > ENTER:
            return -1
        if z < -ENTER:
            return 1
    return s


def simulate(frame: pd.DataFrame, funding: pd.DataFrame, z: np.ndarray,
             cost_bp: float = COST_BP) -> dict:
    """Hourly mark-to-market simulation of the rule on given z values."""
    close = frame["mc"].to_numpy(dtype=float)
    n = len(close)
    rate = funding["rate"].to_numpy(dtype=float)
    sch = schedule(frame, funding)
    c = cost_bp / 1e4

    fund_at, fill_at = {}, {}
    for k in range(len(rate)):
        if 0 <= sch["settle"][k] < n:
            fund_at.setdefault(int(sch["settle"][k]), []).append(k)
        if sch["fill"][k] < n:
            fill_at.setdefault(int(sch["fill"][k]), []).append(k)

    cash, units, s = START_EQUITY, 0.0, 0
    entry_i, entry_eq = None, None
    fees = funding_cash = 0.0
    trades = []
    eq = np.empty(n)

    def close_out(i):
        nonlocal cash, units, s, fees, entry_i, entry_eq
        px = close[i]
        fee = abs(units) * px * c
        cash += units * px - fee
        fees += fee
        trades.append({"entry_i": entry_i, "exit_i": i, "dir": s, "pnl": cash - entry_eq,
                       "entry_eq": entry_eq})
        units, s, entry_i, entry_eq = 0.0, 0, None, None

    def open_pos(i, new_s):
        nonlocal cash, units, s, fees, entry_i, entry_eq
        px = close[i]
        entry_eq = cash                              # flat, so equity is cash
        notional = cash
        units = new_s * notional / px
        cash -= units * px
        fee = notional * c
        cash -= fee
        fees += fee
        s, entry_i = new_s, i

    for i in range(n):
        for k in fund_at.get(i, ()):                 # settlement k happens at the close of bar i
            if s != 0 and entry_i is not None and i > entry_i:
                f = units * close[i] * rate[k]
                cash -= f
                funding_cash -= f
        for k in fill_at.get(i, ()):                 # the decision for settlement k fills here
            new_s = target(s, z[k])
            if new_s != s:
                if s != 0:
                    close_out(i)
                if new_s != 0:
                    open_pos(i, new_s)
        eq[i] = cash + units * close[i]

    if s != 0:                                       # still open at the end of the window
        close_out(n - 1)
        eq[n - 1] = cash

    tr = pd.DataFrame(trades)
    return {"equity": eq, "trades": tr, "fees": fees, "funding": funding_cash,
            "in_market": float(np.mean([t_ for t_ in _held(tr, n)])) if len(tr) else 0.0}


def _held(tr: pd.DataFrame, n: int) -> np.ndarray:
    h = np.zeros(n, dtype=bool)
    for a, b in zip(tr.entry_i, tr.exit_i):
        h[a:b] = True
    return h


def metrics(r: dict, frame: pd.DataFrame) -> dict:
    eq, tr = r["equity"], r["trades"]
    peak = np.maximum.accumulate(eq)
    dd = float(np.max(1 - eq / peak))
    if len(tr):
        gw, gl = tr.pnl[tr.pnl > 0].sum(), -tr.pnl[tr.pnl <= 0].sum()
        pf = float(gw / gl) if gl > 0 else np.inf
        hold_h = float((tr.exit_i - tr.entry_i).mean())
    else:
        pf, hold_h = np.nan, np.nan
    daily = pd.Series(eq, index=pd.DatetimeIndex(frame["time"])).resample("D").last().dropna()
    dr = daily.pct_change().dropna()
    sharpe = float(dr.mean() / dr.std() * np.sqrt(365)) if dr.std() > 0 else np.nan
    total = eq[-1] - START_EQUITY
    return {"trades": len(tr), "pf": pf, "max_dd": dd, "net_ret": total / START_EQUITY,
            "sharpe": sharpe, "in_market": r["in_market"], "hold_h": hold_h,
            "funding": r["funding"], "fees": r["fees"],
            "price": total - r["funding"] + r["fees"]}


def evaluate(frame: pd.DataFrame, funding: pd.DataFrame, symbol: str) -> dict:
    f = funding.sort_values("avail_time").reset_index(drop=True)
    z = trailing_z(f[["avail_time", "rate"]])
    m = metrics(simulate(frame, f, z, COST_BP), frame)
    ms = metrics(simulate(frame, f, z, STRESS_BP), frame)
    gate = {"pf": bool(m["pf"] >= GATES["pf"]),
            "trades": bool(m["trades"] >= GATES["trades"]),
            "pf_stress": bool(ms["pf"] > GATES["pf_stress"])}
    return {"symbol": symbol, "m": m, "stress": ms, "gate": gate, "passes": all(gate.values())}


def main():
    print("Pre-registered Step 3, docs/FUNDING_PREREG.md (8 October amendment).")
    print(f"Train+validation only (crypto split {CRYPTO_SPLIT_DATE}). 1x notional, no stop.")
    print(f"Costs: {COST_BP:.0f} bp per side plus exact funding; stress {STRESS_BP:.0f} bp.\n")
    res = [evaluate(load(s, "1h"), load(s, "funding"), s) for s in SYMBOLS]
    for r in res:
        m, ms = r["m"], r["stress"]
        print(f"{r['symbol']}")
        print(f"  trades {m['trades']}   PF {m['pf']:.3f}   max DD {m['max_dd']:.1%}   "
              f"net return {m['net_ret']:+.1%}   Sharpe {m['sharpe']:+.2f}")
        print(f"  in market {m['in_market']:.0%} of hours   average hold {m['hold_h']:.0f} h")
        print(f"  P&L split, USDT on {START_EQUITY:,.0f}:  price {m['price']:+,.0f}   "
              f"funding {m['funding']:+,.0f}   fees -{m['fees']:,.0f}")
        print(f"  at {STRESS_BP:.0f} bp per side: PF {ms['pf']:.3f}   net return {ms['net_ret']:+.1%}\n")
    print("GATE (all three must hold, per the pre-registration; drawdown is reported only)")
    for r in res:
        g = r["gate"]
        yn = lambda b: "Y" if b else "n"
        v = "PASSES: continues to Step 4" if r["passes"] else "CLOSES"
        print(f"  {r['symbol']:<9} PF>=1.25 {yn(g['pf'])}  >=30 trades {yn(g['trades'])}  "
              f"PF@12bp>1 {yn(g['pf_stress'])}   (DD at 1x {r['m']['max_dd']:.0%}, not gated)   -> {v}")
    if not any(r["passes"] for r in res):
        print("\nVERDICT: the funding signal does not survive being traded on either instrument.")
        print("  Phase 3 closes as pre-registered. No other threshold, exit or size is tried.")
    else:
        print("\nVERDICT: at least one instrument passes. Step 4 next: per-year robustness,")
        print("  parameter sensitivity, deflated Sharpe at the full trial count, and whether")
        print("  funding is just tracking a longer trend. Then one look at the holdout.")
    print("\nTrials: 4 real-data evaluations. PRIOR_TRIALS 184 -> 188.")


if __name__ == "__main__":
    main()
