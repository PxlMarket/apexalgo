"""Verbatim copies of the two notebook engines. DO NOT EDIT.

Only exist so the packaged engine can be proven identical to them.
Globals are module-level exactly as they were in the notebooks.
"""
from collections import namedtuple
import pandas as pd

STOP_SLIPPAGE = {}
FIN_PER_UNIT_NIGHT = {}
UNIT_CAP = {}
GBPUSD_RATE = 1.27
RISK_GBP = 100.0
BASELINE_GBP = 10000.0


# ===== batch 7/8 FastFrame engine, from apexalgo_us_risk_sweep.ipynb =====
class _ILoc:
    __slots__ = ("ff",)
    def __init__(s, ff): s.ff = ff
    def __getitem__(s, i):
        if isinstance(i, slice): return FastFrame(s.ff._df.iloc[i])
        return s.ff._rows[i]


class FastFrame:
    def __init__(s, df):
        s._df = df.reset_index(drop=True)
        R = namedtuple("R", list(s._df.columns), rename=True)
        s._rows = [R(*x) for x in s._df.itertuples(index=False, name=None)]; s.iloc = _ILoc(s)
    def __len__(s): return len(s._rows)
    def __getattr__(s, n): return getattr(object.__getattribute__(s, "_df"), n)
    def __getitem__(s, k): return s._df[k]


def simulate_fast(d, strat, params, instrument, risk_gbp):
    if not isinstance(d, FastFrame): d = FastFrame(d)
    p = dict(params); slip = STOP_SLIPPAGE[instrument]; fin = FIN_PER_UNIT_NIGHT[instrument]
    cap = UNIT_CAP[instrument]; risk_usd = risk_gbp * GBPUSD_RATE
    trades = []; pending = None; pos = None; ctx = {"scratch": {}, "pos": None}; rows = d._rows
    for i in range(len(rows)):
        row = rows[i]
        if pos:
            if pos["dir"] == "SHORT": hit_sl = row.ah >= pos["sl"]; hit_tp = pos["tp"] is not None and row.al <= pos["tp"]
            else: hit_sl = row.bl <= pos["sl"]; hit_tp = pos["tp"] is not None and row.bh >= pos["tp"]
            exit_px = result = None
            if hit_sl: exit_px = pos["sl"] + slip if pos["dir"] == "SHORT" else pos["sl"] - slip; result = "LOSS"
            elif hit_tp: exit_px = pos["tp"]; result = "WIN"
            else:
                ctx["pos"] = pos; act = strat(d, i, ctx, p)
                if act and act.get("close"):
                    exit_px = row.ac if pos["dir"] == "SHORT" else row.bc
                    mv = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"]); result = "WIN" if mv >= 0 else "LOSS"
            if exit_px is not None:
                nights = max(0, (row.time.date() - pos["open_time"].date()).days)
                mv = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
                pnl = mv * pos["units"] + nights * pos["units"] * fin
                trades.append({"close_time": row.time, "pnl_gbp": round(pnl / GBPUSD_RATE, 2), "result": result,
                               "duration_h": round((row.time - pos["open_time"]).total_seconds() / 3600, 1)})
                pos, ctx["pos"] = None, None
            continue
        if pending:
            fpx = row.bo if pending["dir"] == "SHORT" else row.ao; rpu = abs(fpx - pending["sl"])
            if rpu > 0:
                units = min(int(risk_usd / rpu), cap)
                if units >= 1: pos = {"dir": pending["dir"], "entry": fpx, "sl": pending["sl"], "tp": pending["tp"], "units": units, "open_time": row.time, "entry_i": i}
            pending = None; continue
        ctx["pos"] = None; act = strat(d, i, ctx, p)
        if act and "order" in act: pending = dict(act["order"])
    return pd.DataFrame(trades)


# ===== batch 1 suite engine, from apexalgo_strategy_suite.ipynb =====
def simulate_suite(d, strat, params, instrument, risk_pct=None, min_units=0.1):
    p = dict(params)
    slip = STOP_SLIPPAGE[instrument]
    fin = FIN_PER_UNIT_NIGHT[instrument]
    cap = UNIT_CAP[instrument]
    equity = BASELINE_GBP
    trades, pending, pos = [], None, None
    ctx = {"scratch": {}, "pos": None}
    for i in range(len(d)):
        row = d.iloc[i]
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
                result = "LOSS"
            elif hit_tp:
                exit_px, result = pos["tp"], "WIN"
            else:
                ctx["pos"] = pos
                act = strat(d, i, ctx, p)
                if act and act.get("close"):
                    exit_px = row.ac if pos["dir"] == "SHORT" else row.bc
                    move0 = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
                    result = "WIN" if move0 >= 0 else "LOSS"
            if exit_px is not None:
                nights = max(0, (row.time.date() - pos["open_time"].date()).days)
                move = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
                pnl_usd = move * pos["units"] + nights * pos["units"] * fin
                pnl_gbp = round(pnl_usd / GBPUSD_RATE, 2)
                trades.append({"open_time": pos["open_time"], "close_time": row.time,
                               "direction": pos["dir"], "entry": pos["entry"], "sl": pos["sl"],
                               "tp": pos["tp"], "exit": round(exit_px, 5), "units": pos["units"],
                               "pnl_gbp": pnl_gbp, "result": result,
                               "duration_h": round((row.time - pos["open_time"]).total_seconds() / 3600, 1)})
                equity += pnl_gbp
                pos, ctx["pos"] = None, None
            continue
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
        ctx["pos"] = None
        act = strat(d, i, ctx, p)
        if act and "order" in act:
            o = dict(act["order"]); o["age"] = 0
            if o["type"] == "limit" and "price" not in o:
                o["type"] = "market"
            pending = o
    return pd.DataFrame(trades)
