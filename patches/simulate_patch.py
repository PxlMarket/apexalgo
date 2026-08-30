# ---------------------------------------------------------------------------
# Drop-in replacement for `simulate` in apexalgo_strategy_suite.ipynb (cell 6).
#
# WHY: the backtest and the live runner have never sized positions the same way.
#   backtest (before): flat RISK_GBP (£200 = 2% of a £10k baseline), min 0.1 units
#   live CFD account : 0.75%/1% of RUNNING equity, WHOLE units only (min 1)
# The backtest could therefore afford stops up to ~2,540 points and took
# essentially every signal, while live could only afford stops under ~95 points
# and took a narrow tight-stop subset. Different trades, different strategy.
#
# WHAT CHANGED (two things only):
#   1. `risk_pct` — when set, risk is that fraction of RUNNING equity (compounding),
#      exactly as runner.py does it. Leave it None for the original flat-RISK_GBP
#      behaviour.
#   2. `min_units` — the smallest tradeable size. 0.1 was the old hardcoded floor;
#      an Oanda spread-bet sub-account reports minimumTradeSize 0.01 /
#      tradeUnitsPrecision 2, so 0.01 is what live can actually do.
#
# VERIFIED: with defaults (risk_pct=None, min_units=0.1) the output is identical
# to the previous version on synthetic data across several stop widths, so every
# result already published still reproduces.
#
# USAGE for the live-matching re-run:
#   simulate(hold, strat_ny_orb, {"target_r": 10}, "NAS100_USD",
#            risk_pct=0.0075, min_units=0.01)
#   simulate(hold, strat_ny_orb, {"target_r": 10}, "SPX500_USD",
#            risk_pct=0.01,   min_units=0.01)
# ---------------------------------------------------------------------------

def simulate(d, strat, params, instrument, risk_pct=None, min_units=0.1):
    """Generic honest simulator. strat(d, i, ctx, p) returns:
       {"order": {dir, type:limit|market, price?, sl, tp|None, expiry?}} | {"close": True} | None

       risk_pct : None -> flat RISK_GBP per trade (original behaviour).
                  float -> fraction of running equity, matching the live runner.
       min_units: smallest size that may be traded (0.01 on a spread-bet account)."""
    p = dict(params)
    slip   = STOP_SLIPPAGE[instrument]
    fin    = FIN_PER_UNIT_NIGHT[instrument]
    cap    = UNIT_CAP[instrument]
    equity = BASELINE_GBP                     # only used when risk_pct is set
    trades, pending, pos = [], None, None
    ctx = {"scratch": {}, "pos": None}

    for i in range(len(d)):
        row = d.iloc[i]
        # ---- manage open position ----
        if pos:
            if pos["dir"] == "SHORT":
                hit_sl = row.ah >= pos["sl"]
                hit_tp = pos["tp"] is not None and row.al <= pos["tp"]
            else:
                hit_sl = row.bl <= pos["sl"]
                hit_tp = pos["tp"] is not None and row.bh >= pos["tp"]
            exit_px, result = None, None
            if hit_sl:
                exit_px = pos["sl"] + slip if pos["dir"] == "SHORT" else pos["sl"] - slip
                result  = "LOSS"
            elif hit_tp:
                exit_px, result = pos["tp"], "WIN"
            else:
                ctx["pos"] = pos
                act = strat(d, i, ctx, p)
                if act and act.get("close"):
                    exit_px = row.ac if pos["dir"] == "SHORT" else row.bc
                    move0 = (pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                    result = "WIN" if move0 >= 0 else "LOSS"
            if exit_px is not None:
                nights = max(0, (row.time.date() - pos["open_time"].date()).days)
                move = (pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                pnl_usd = move*pos["units"] + nights*pos["units"]*fin
                pnl_gbp = round(pnl_usd/GBPUSD_RATE, 2)
                trades.append({"open_time": pos["open_time"], "close_time": row.time,
                    "direction": pos["dir"], "entry": pos["entry"], "sl": pos["sl"],
                    "tp": pos["tp"], "exit": round(exit_px, 5), "units": pos["units"],
                    "pnl_gbp": pnl_gbp, "result": result,
                    "duration_h": round((row.time-pos["open_time"]).total_seconds()/3600, 1)})
                equity += pnl_gbp                      # compound, as the live runner does
                pos, ctx["pos"] = None, None
            continue
        # ---- pending order ----
        if pending:
            filled, fill_px = False, None
            if pending["type"] == "market":
                fill_px = row.bo if pending["dir"] == "SHORT" else row.ao
                filled = True
            else:
                if pending["dir"] == "SHORT" and row.bh >= pending["price"]:
                    filled, fill_px = True, pending["price"]
                elif pending["dir"] == "LONG" and row.al <= pending["price"]:
                    filled, fill_px = True, pending["price"]
            if filled:
                rpu = abs(fill_px - pending["sl"])
                if rpu > 0:
                    risk_gbp = (equity * risk_pct) if risk_pct is not None else RISK_GBP
                    units = min(round(risk_gbp * GBPUSD_RATE / rpu, 2), cap)
                    if units >= min_units:
                        pos = {"dir": pending["dir"], "entry": fill_px, "sl": pending["sl"],
                               "tp": pending["tp"], "units": units, "open_time": row.time}
                pending = None
            else:
                pending["age"] += 1
                if pending["age"] >= pending.get("expiry", 2):
                    pending = None
            continue
        # ---- ask strategy for new signal ----
        ctx["pos"] = None
        act = strat(d, i, ctx, p)
        if act and "order" in act:
            o = dict(act["order"]); o["age"] = 0
            if o["type"] == "limit" and "price" not in o:
                o["type"] = "market"
            pending = o
    return pd.DataFrame(trades)
print("Engine ready")
