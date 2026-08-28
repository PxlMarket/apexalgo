# ---------------------------------------------------------------------------
# margin_rate / margin_safety — give the backtest the margin model it never had
#
# WHY: on 28 Aug 2026 a live SPX trade with a 2.7-point stop was sized at 3.92
# units instead of the risk-based 10.19, logged as "Margin cap: 10.19 -> 3.92".
# That is CORRECT live behaviour: 10.19 units needs ~£2,628 of margin on a
# £2,026 account. But the backtest has no margin model at all, so it assumes the
# full risk-based size is always available. On tight-stop days live therefore
# under-risks relative to the backtest.
#
# R multiples are unaffected (R is normalised), but the MONEY is not. That trade
# risked 39% of budget, so a +10R outcome would pay £78.60 where the backtest
# banks £202.60. And tight-stop days are exactly the ones most likely to reach
# target (see the Bug 9 analysis), so live captures a reduced share of its best
# opportunities.
#
# THE THRESHOLD, which is worth knowing:
#     margin binds when  stop < risk_pct * GBPUSD * price * margin_rate / safety
#   EQUITY CANCELS OUT. It is a fixed point distance at any account size:
#     spx  ~6.9 pts    nas ~19.9 pts    dow ~12.0 pts
#   (at 1.00% / 0.75% / 0.25% risk, margin_rate 1/30, safety 0.5)
#
# HOW TO USE — one comparison, TRAIN+VALIDATION ONLY:
#   no_margin = simulate(tv, cfg["fn"], cfg["p"], inst,
#                        risk_pct=..., min_units=0.01)
#   with_marg = simulate(tv, cfg["fn"], cfg["p"], inst,
#                        risk_pct=..., min_units=0.01,
#                        margin_rate=1/30, margin_safety=0.5)
# Compare profit factor, total P&L and result.attrs["margin_capped"].
#
# This is measuring a MODEL ERROR, not re-testing a strategy. Do not sweep the
# margin parameters; they are properties of the broker account, not tunables.
# margin_rate 1/30 (3.33%) and safety 0.5 are what the live spread-bet accounts
# and runner.py actually use.
#
# VERIFIED: with margin_rate=0.0 (the default) output is identical to the
# current engine across three risk settings, so published results still
# reproduce. result.attrs["margin_capped"] counts how many trades were reduced.
# ---------------------------------------------------------------------------

def simulate(d, strat, params, instrument, risk_pct=None, min_units=0.1,
             min_stop_pct=0.0, margin_rate=0.0, margin_safety=0.5):
    p=dict(params); slip=STOP_SLIPPAGE[instrument]; fin=FIN_PER_UNIT_NIGHT[instrument]
    cap=UNIT_CAP[instrument]; equity=BASELINE_GBP
    trades,pending,pos=[],None,None; ctx={"scratch":{},"pos":None}
    skipped_tight=0; margin_capped=0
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
            elif hit_tp: exit_px,result="", "WIN"; exit_px=pos["tp"]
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
            too_tight = min_stop_pct>0 and fill_px>0 and (rpu/fill_px*100.0)<min_stop_pct
            if too_tight:
                skipped_tight+=1
            elif rpu>0:
                rg=(equity*risk_pct) if risk_pct is not None else RISK_GBP
                u=min(round(rg*GBPUSD_RATE/rpu,2),cap)
                # ---- MARGIN CAP (mirrors runner.py GATE 3) ----
                if margin_rate > 0 and fill_px > 0:
                    per_unit=fill_px*margin_rate
                    affordable=int((equity*margin_safety)/per_unit*100)/100
                    if affordable<u:
                        u=affordable; margin_capped+=1
                # ------------------------------------------------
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
print("Engine ready (min_stop_pct + margin model supported)")
