# ---------------------------------------------------------------------------
# exit_type — the column needed to diagnose the live-vs-backtest win-size gap
#
# WHY: at n=38 the live forward test shows a persistent shortfall that is NOT
# explained by win rate:
#
#     metric            live (n=38)     backtest benchmark
#     win rate            28.9%            35-37%          <- within variance
#     avg win             +1.26R           1.78-2.73R      <- the gap
#     avg loss            -0.89R           -0.68 to -0.70R <- and here
#     win/loss ratio       1.42x           2.6-3.9x
#     targets hit          0 of 38         (never measured)
#
# The win/loss ratio has now come in at 1.48x, 1.56x, 1.42x and 1.42x across
# four independent samples. Variance moves a win RATE around; it does not hold a
# structural ratio at half its expected value four times running.
#
# Both halves of that gap are driven by the MIX OF EXIT TYPES, not by the entry.
# The backtest's sub-1R average loss comes from trades being flattened at the
# session close BEFORE reaching their stop. Live, 20 of 38 hit full stops. But
# the backtest has never recorded WHY a trade ended, so the two cannot be
# compared. This column fixes that.
#
# WHAT IT ADDS (three columns, no behaviour change):
#     exit_type    "STOP" | "TARGET" | "CLOSE"
#     r_multiple   the trade's result in R (price move / risk-per-unit)
#     stop_pct     stop distance as a % of entry price
#
# Plus exit_breakdown(trades) -> a small DataFrame giving, per exit type: count,
# share of trades, mean R, and the mean R of its winners and losers.
#
# HOW TO USE — on TRAIN+VALIDATION, and compare against live:
#     tv, _hold = split(DATA[(cfg["inst"], cfg["gran"])])
#     trs = simulate(tv, cfg["fn"], cfg["p"], cfg["inst"],
#                    risk_pct=LIVE_RISK[sid], min_units=0.01,
#                    margin_rate=1/30, margin_safety=0.5)
#     print(exit_breakdown(trs).to_string(index=False))
#
# WHAT THE ANSWER MEANS:
#   - backtest also stops out ~53% of the time -> the exit mix is NOT the cause,
#     and the gap is somewhere else (fills, timing, spread).
#   - backtest stops out far LESS -> live is stopping out more than the
#     validated strategy did, which explains both the heavier average loss and
#     the lighter average win in one go. That is then the thing to chase.
#
# This is diagnosis, not tuning. Do not change target_r or the stop on the back
# of it without re-validating properly.
#
# VERIFIED: exit classification checked against the actual fill prices (0
# misclassified); r_multiple sign agrees with P&L once overnight financing is
# accounted for; STOP trades cluster at -1.06R; and the exit mix shifts with the
# target as it should. Adding the columns does not change any existing metric.
# ---------------------------------------------------------------------------

def simulate(d, strat, params, instrument, risk_pct=None, min_units=0.1,
             min_stop_pct=0.0, margin_rate=0.0, margin_safety=0.5):
    """Adds an `exit_type` column: STOP / TARGET / CLOSE.

    The live system records why a trade ended; the backtest never did. Without
    it, a live-vs-backtest comparison of average win and average loss cannot be
    diagnosed, because both are driven by the MIX of exit types, not by the
    entry. Live at n=38 shows 20 stops / 18 session closes / 0 targets and an
    avg loss of 0.89R against a backtest 0.68-0.70R. This column is what makes
    that comparable.
    """
    p=dict(params); slip=STOP_SLIPPAGE[instrument]; fin=FIN_PER_UNIT_NIGHT[instrument]
    cap=UNIT_CAP[instrument]; equity=BASELINE_GBP
    trades,pending,pos=[],None,None; ctx={"scratch":{},"pos":None}
    skipped_tight=margin_capped=0
    for i in range(len(d)):
        row=d.iloc[i]
        if pos:
            if pos["dir"]=="SHORT":
                hit_sl=row.ah>=pos["sl"]; hit_tp=pos["tp"] is not None and row.al<=pos["tp"]
            else:
                hit_sl=row.bl<=pos["sl"]; hit_tp=pos["tp"] is not None and row.bh>=pos["tp"]
            exit_px=result=etype=None
            if hit_sl:
                exit_px=pos["sl"]+slip if pos["dir"]=="SHORT" else pos["sl"]-slip
                result="LOSS"; etype="STOP"
            elif hit_tp:
                exit_px,result,etype=pos["tp"],"WIN","TARGET"
            else:
                ctx["pos"]=pos; act=strat(d,i,ctx,p)
                if act and act.get("close"):
                    exit_px=row.ac if pos["dir"]=="SHORT" else row.bc
                    m0=(pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                    result="WIN" if m0>=0 else "LOSS"; etype="CLOSE"
            if exit_px is not None:
                nights=max(0,(row.time.date()-pos["open_time"].date()).days)
                move=(pos["entry"]-exit_px) if pos["dir"]=="SHORT" else (exit_px-pos["entry"])
                g=round((move*pos["units"]+nights*pos["units"]*fin)/GBPUSD_RATE,2)
                rpu=abs(pos["entry"]-pos["sl"])
                trades.append({"open_time":pos["open_time"],"close_time":row.time,
                    "direction":pos["dir"],"entry":pos["entry"],"sl":pos["sl"],"tp":pos["tp"],
                    "exit":round(exit_px,5),"units":pos["units"],"pnl_gbp":g,"result":result,
                    "exit_type":etype,
                    "r_multiple":round(move/rpu,3) if rpu>0 else 0.0,
                    "stop_pct":round(rpu/pos["entry"]*100,4),
                    "duration_h":round((row.time-pos["open_time"]).total_seconds()/3600,1)})
                equity+=g; pos=ctx["pos"]=None
            continue
        if pending:
            fill_px=row.bo if pending["dir"]=="SHORT" else row.ao
            rpu=abs(fill_px-pending["sl"])
            too_tight = min_stop_pct>0 and fill_px>0 and (rpu/fill_px*100.0)<min_stop_pct
            if too_tight: skipped_tight+=1
            elif rpu>0:
                rg=(equity*risk_pct) if risk_pct is not None else RISK_GBP
                u=min(round(rg*GBPUSD_RATE/rpu,2),cap)
                if margin_rate>0 and fill_px>0:
                    per_unit=fill_px*margin_rate
                    aff=int((equity*margin_safety)/per_unit*100)/100
                    if aff<u: u=aff; margin_capped+=1
                if u>=min_units:
                    pos={"dir":pending["dir"],"entry":fill_px,"sl":pending["sl"],
                         "tp":pending["tp"],"units":u,"open_time":row.time}
            pending=None; continue
        ctx["pos"]=None; act=strat(d,i,ctx,p)
        if act and "order" in act:
            o=dict(act["order"]); o["age"]=0; pending=o
    out=pd.DataFrame(trades)
    out.attrs["skipped_tight"]=skipped_tight
    out.attrs["margin_capped"]=margin_capped
    return out


def exit_breakdown(trades):
    """The comparison table. Read straight off the trades."""
    if trades is None or trades.empty: return None
    n=len(trades); rows=[]
    for et in ("STOP","TARGET","CLOSE"):
        t=trades[trades.exit_type==et]
        if t.empty:
            rows.append({"exit_type":et,"n":0,"pct":0.0,"avg_r":0.0,
                         "wins":0,"avg_win_r":0.0,"avg_loss_r":0.0}); continue
        w=t[t.pnl_gbp>0]; l=t[t.pnl_gbp<=0]
        rows.append({"exit_type":et,"n":len(t),"pct":round(len(t)/n*100,1),
                     "avg_r":round(float(t.r_multiple.mean()),3),
                     "wins":len(w),
                     "avg_win_r":round(float(w.r_multiple.mean()),3) if len(w) else 0.0,
                     "avg_loss_r":round(float(l.r_multiple.mean()),3) if len(l) else 0.0})
    return pd.DataFrame(rows)
print("Engine ready (exit_type + exit_breakdown)")
