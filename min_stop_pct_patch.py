# ---------------------------------------------------------------------------
# min_stop_pct — align the backtest with the live runner's minimum-stop gate
#
# WHY: the live runner skips any setup whose stop is under 0.1% of price
# ("Skip: stop too tight (0.020% < 0.100%)"). The backtest has NO such filter.
# So live has been trading a filtered subset of the validated strategy.
#
# The gate came from the Bug 1 fix (19 June 2026), where a fill that gapped
# toward the stop left an almost-zero risk-per-unit and ballooned position size.
# That risk is real (verified: a 0.0007% stop drives size straight to the unit
# cap), but 0.1% is a very blunt instrument for it.
#
# WHY IT MATTERS: R is defined by the stop distance, so tighter stops produce
# larger R multiples for the same price move and put a fixed 10R target closer
# in price terms. Tight-range days are structurally the ones most likely to run
# to target. Live has excluded them. Observed live: 0 of 26 trades hit target,
# average win 1.10R against a backtest 1.78-2.73R, and the single biggest winner
# had a 0.129% stop — barely above the cutoff.
#
# HOW TO USE IT — one comparison, on TRAIN+VALIDATION ONLY:
#   unfiltered = simulate(tv, strat_ny_orb, cfg["p"], inst,
#                         risk_pct=0.01, min_units=0.01)
#   filtered   = simulate(tv, strat_ny_orb, cfg["p"], inst,
#                         risk_pct=0.01, min_units=0.01, min_stop_pct=0.1)
# Compare profit factor, average win and target-hit count.
#   - PF collapses with the filter -> the filter is the problem; remove it from
#     runner.py (margin cap + min_units + fractional sizing already cover the
#     Bug 1 risk), or lower it to something like 0.02%.
#   - PF unaffected -> the filter is innocent and the small live wins are
#     something else.
#
# DO NOT run this on the holdout. It has been opened twice already.
# DO NOT sweep the threshold looking for the best number. That is fitting.
#
# VERIFIED: with min_stop_pct=0.0 (the default) output is identical to the
# current engine across three risk/min_units combinations, so every published
# result still reproduces. `result.attrs["skipped_tight"]` reports how many
# setups the filter removed.
# ---------------------------------------------------------------------------

def simulate(d, strat, params, instrument, risk_pct=None, min_units=0.1,
             min_stop_pct=0.0):
    p=dict(params); slip=STOP_SLIPPAGE[instrument]; fin=FIN_PER_UNIT_NIGHT[instrument]
    cap=UNIT_CAP[instrument]; equity=BASELINE_GBP
    trades,pending,pos=[],None,None; ctx={"scratch":{},"pos":None}
    skipped_tight=0
    for i in range(len(d)):
        row=d.iloc[i]
        if pos:
            if pos["dir"]=="SHORT":
                hit_sl=row.ah>=pos["sl"]; hit_tp=pos["tp"] is not None and row.al<=pos["tp"]
            else:
                hit_sl=row.bl<=pos["sl"]; hit_tp=pos["tp"] is not None and row.bh>=pos["tp"]
            exit_px=result=None
            if hit_sl:
                exit_px=pos["sl"]+slip if pos["dir"]=="SHORT" else pos["sl"]-slip; result="LOSS"
            elif hit_tp: exit_px,result=pos["tp"],"WIN"
            else:
                ctx["pos"]=pos; act=strat(d,i,ctx,p)
                if act and act.get("close"):
                    exit_px=row.ac if pos["dir"]=="SHORT" else row.bc
                    m0=(pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                    result="WIN" if m0>=0 else "LOSS"
            if exit_px is not None:
                nights=max(0,(row.time.date()-pos["open_time"].date()).days)
                move=(pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                g=round((move*pos["units"]+nights*pos["units"]*fin)/GBPUSD_RATE,2)
                trades.append({"open_time":pos["open_time"],"close_time":row.time,
                    "direction":pos["dir"],"entry":pos["entry"],"sl":pos["sl"],"tp":pos["tp"],
                    "exit":round(exit_px,5),"units":pos["units"],"pnl_gbp":g,"result":result,
                    "duration_h":round((row.time-pos["open_time"]).total_seconds()/3600,1)})
                equity+=g; pos=ctx["pos"]=None
            continue
        if pending:
            fill_px=row.bo if pending["dir"]=="SHORT" else row.ao
            rpu=abs(fill_px-pending["sl"])
            # MIN STOP DISTANCE — mirrors the live runner's gate. Default 0.0
            # disables it, reproducing the original engine exactly.
            too_tight = min_stop_pct > 0 and fill_px > 0 and \
                        (rpu / fill_px * 100.0) < min_stop_pct
            if too_tight:
                skipped_tight += 1
            elif rpu>0:
                rg=(equity*risk_pct) if risk_pct is not None else RISK_GBP
                u=min(round(rg*GBPUSD_RATE/rpu,2),cap)
                if u>=min_units:
                    pos={"dir":pending["dir"],"entry":fill_px,"sl":pending["sl"],
                         "tp":pending["tp"],"units":u,"open_time":row.time}
            pending=None; continue
        ctx["pos"]=None; act=strat(d,i,ctx,p)
        if act and "order" in act:
            o=dict(act["order"]); o["age"]=0; pending=o
    out=pd.DataFrame(trades)
    out.attrs["skipped_tight"]=skipped_tight
    return out
print("Engine ready (min_stop_pct supported)")
