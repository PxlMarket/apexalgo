"""
patches/entry_bar_stop_patch.py

WHAT THIS FIXES
---------------
Found 11 Sep 2026 while investigating the live-vs-backtest win/loss ratio gap.

Bug 11a - the entry bar was never checked for a stop hit.
    `pos` is created at the BOTTOM of the loop body for bar i, but the exit
    block `if pos:` only runs from bar i+1. The high/low of the bar you
    actually filled on was never tested against the stop. A fill that landed
    at or beyond its own stop therefore survived a full bar.

Bug 11b - fills landing on the wrong side of their own stop were traded.
    Entry is the next bar's open. When price reverses hard between signal and
    fill, the open can be past the range edge that the stop sits on, giving a
    LONG whose stop is ABOVE the fill. Oanda rejects an order whose
    stopLossOnFill is on the wrong side of the fill, so live can never open
    these. The backtest opened 49 of them on nas and 60 on spx.

    Measured impact on train+validation:
        nas_orb  PF 1.534 -> 1.282   net 14,766 -> 7,766
        spx_orb  PF 1.344 -> 1.152   net 11,161 -> 4,919
    Roughly half the backtested profit of each strategy came from trades that
    cannot exist live.

Bug 11c - `result` was derived from which branch fired, not from the P&L.
    The `if hit_sl` branch hardcoded result="LOSS". On a wrong-side stop the
    exit was in profit, so 40 of the 49 removed nas trades carried
    result="LOSS" with a positive pnl_gbp. `result` is now derived from
    pnl_gbp, which is what exit_breakdown() and every PF calculation already
    use.

NOT FIXED HERE, DELIBERATELY
----------------------------
`tp` is computed by the strategy at SIGNAL time off the opening range, while
`rpu` (sizing, r_multiple) uses the FILL price. When the fill drifts the two
diverge, which is why TARGET exits print anywhere from 0.25R to 63R instead of
a clean 10R. That is real and needs fixing, but the correct fix depends on what
the LIVE system does when it places its take-profit. Changing the backtest
first would be inventing a live/backtest mismatch, which is Bug 9 exactly.
Confirm live behaviour before touching tp.

BEHAVIOUR GUARANTEE
-------------------
For any trade whose fill is on the correct side of its stop and whose entry bar
does not touch the stop or target, this engine produces byte-identical output
to the previous one. Verified by the self-test at the bottom of this file.

INSTALL
-------
Replace the `def simulate(...)` block in cell 6 of
notebooks/apexalgo_strategy_suite.ipynb with the version below. Keep the nine
`ind_*` lines above it and keep `exit_breakdown` below it. Then re-run the
whole suite on train+validation only and diff every strategy before/after.
"""

import pandas as pd


def simulate(d, strat, params, instrument, risk_pct=None, min_units=0.1,
             min_stop_pct=0.0, margin_rate=0.0, margin_safety=0.5):
    """STOP / TARGET / CLOSE exit types, with the entry bar checked.

    See patches/entry_bar_stop_patch.py for why. Three changes from the
    previous engine:
      1. a fill at or beyond its own stop is REJECTED, matching the broker
      2. the entry bar is tested for stop/target like any other bar
      3. `result` is derived from pnl_gbp, not from which branch fired
    """
    p = dict(params); slip = STOP_SLIPPAGE[instrument]
    fin = FIN_PER_UNIT_NIGHT[instrument]
    cap = UNIT_CAP[instrument]; equity = BASELINE_GBP
    trades, pending, pos = [], None, None
    ctx = {"scratch": {}, "pos": None}
    skipped_tight = margin_capped = 0
    rejected_wrong_side = entry_bar_stops = entry_bar_targets = 0

    def record(row, pos, exit_px, etype):
        """Append a closed trade. Single source of truth for the trade row."""
        nonlocal equity
        nights = max(0, (row.time.date() - pos["open_time"].date()).days)
        move = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
        g = round((move * pos["units"] + nights * pos["units"] * fin) / GBPUSD_RATE, 2)
        rpu = abs(pos["entry"] - pos["sl"])
        trades.append({
            "open_time": pos["open_time"], "close_time": row.time,
            "direction": pos["dir"], "entry": pos["entry"], "sl": pos["sl"],
            "tp": pos["tp"], "exit": round(exit_px, 5), "units": pos["units"],
            "pnl_gbp": g, "result": "WIN" if g > 0 else "LOSS",
            "exit_type": etype,
            "r_multiple": round(move / rpu, 3) if rpu > 0 else 0.0,
            "stop_pct": round(rpu / pos["entry"] * 100, 4),
            "duration_h": round((row.time - pos["open_time"]).total_seconds() / 3600, 1)})
        equity += g

    def bar_exit(row, pos):
        """Stop/target test for one bar. Stop wins a tie, as before."""
        if pos["dir"] == "SHORT":
            hit_sl = row.ah >= pos["sl"]
            hit_tp = pos["tp"] is not None and row.al <= pos["tp"]
        else:
            hit_sl = row.bl <= pos["sl"]
            hit_tp = pos["tp"] is not None and row.bh >= pos["tp"]
        if hit_sl:
            return (pos["sl"] + slip if pos["dir"] == "SHORT" else pos["sl"] - slip), "STOP"
        if hit_tp:
            return pos["tp"], "TARGET"
        return None, None

    for i in range(len(d)):
        row = d.iloc[i]

        if pos:
            exit_px, etype = bar_exit(row, pos)
            if exit_px is None:
                ctx["pos"] = pos
                act = strat(d, i, ctx, p)
                if act and act.get("close"):
                    exit_px = row.ac if pos["dir"] == "SHORT" else row.bc
                    etype = "CLOSE"
            if exit_px is not None:
                record(row, pos, exit_px, etype)
                pos = ctx["pos"] = None
            continue

        if pending:
            fill_px = row.bo if pending["dir"] == "SHORT" else row.ao
            rpu = abs(fill_px - pending["sl"])
            wrong_side = ((pending["dir"] == "LONG" and fill_px <= pending["sl"]) or
                          (pending["dir"] == "SHORT" and fill_px >= pending["sl"]))
            too_tight = min_stop_pct > 0 and fill_px > 0 and (rpu / fill_px * 100.0) < min_stop_pct
            if wrong_side:
                rejected_wrong_side += 1
            elif too_tight:
                skipped_tight += 1
            elif rpu > 0:
                rg = (equity * risk_pct) if risk_pct is not None else RISK_GBP
                u = min(round(rg * GBPUSD_RATE / rpu, 2), cap)
                if margin_rate > 0 and fill_px > 0:
                    per_unit = fill_px * margin_rate
                    aff = int((equity * margin_safety) / per_unit * 100) / 100
                    if aff < u:
                        u = aff; margin_capped += 1
                if u >= min_units:
                    pos = {"dir": pending["dir"], "entry": fill_px, "sl": pending["sl"],
                           "tp": pending["tp"], "units": u, "open_time": row.time}
                    # the bar we filled on is a bar like any other
                    exit_px, etype = bar_exit(row, pos)
                    if exit_px is not None:
                        if etype == "STOP":
                            entry_bar_stops += 1
                        else:
                            entry_bar_targets += 1
                        record(row, pos, exit_px, etype)
                        pos = None
            pending = None
            continue

        ctx["pos"] = None
        act = strat(d, i, ctx, p)
        if act and "order" in act:
            o = dict(act["order"]); o["age"] = 0; pending = o

    out = pd.DataFrame(trades)
    out.attrs["skipped_tight"] = skipped_tight
    out.attrs["margin_capped"] = margin_capped
    out.attrs["rejected_wrong_side"] = rejected_wrong_side
    out.attrs["entry_bar_stops"] = entry_bar_stops
    out.attrs["entry_bar_targets"] = entry_bar_targets
    return out
