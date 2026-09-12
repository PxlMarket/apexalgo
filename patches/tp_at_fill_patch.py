"""
patches/tp_at_fill_patch.py   (apply AFTER entry_bar_stop_patch.py / engine v2)

WHY
---
Confirmed 12 Sep 2026 by reading /root/apexalgo/strategies/orb.py against the
notebook's strat_ny_orb. The two anchor the take-profit to different prices.

LIVE (orb.py lines 86-100):
    entry = entry_candle.c          # close of the 09:45 NY candle
    rpu   = entry - sl
    tp    = entry + rpu * target_r
  The target is measured from the SAME price the stop distance is measured from,
  and that price is the moment of execution.

BACKTEST (strat_ny_orb, before this patch):
    entry = row.ao                  # OPEN of the 09:45 bar
    tp    = entry + (entry - sl) * target_r
  but simulate() then fills at the NEXT bar's open and sizes off
  rpu = abs(fill - sl). So `tp` is anchored to a price 15 minutes before the
  fill, while `r_multiple` is anchored to the fill. A "10R target" is therefore
  not 10R. Measured on train+validation, TARGET exits printed 0.737R to 63.2R
  (nas) and 0.252R to 12.2R (spx), mean 4.54R on spx.

FIX
---
The order may now carry `target_r` instead of an absolute `tp`. When present,
simulate() computes the take-profit from the actual fill:
    tp = fill +/- abs(fill - sl) * target_r
which is what live does. Orders that carry an absolute `tp` are untouched, so
the other twelve strategies are unaffected.

EXPECTED EFFECT
---------------
Every TARGET exit should print ~target_r. Targets that were sitting far too
close vanish, so a few current TARGET exits become CLOSE or STOP exits, and a
few trades that never reached a too-far target may now reach a correct one.
n is small (14 nas / 13 spx) so the headline PF should barely move. If it moves
a lot, something else is wrong and you should stop and say so.

NOT A TIMING BUG
----------------
I previously flagged the backtest as entering at 10:00 NY while the handoff said
09:45. That was wrong and I'm correcting it. Live decides on the 09:45 candle and
executes at its CLOSE, which is 10:00 NY. The backtest signals on the 09:45 bar
and fills at the next bar's open, also 10:00 NY. Same moment. No divergence.

ALSO CONFIRMED
--------------
orb.py lines 90-99 refuse the day outright when rpu <= 0. That is the live
equivalent of engine v2's `rejected_wrong_side`, so the Bug 11b reject is
correct behaviour, not an assumption about what Oanda would do. The old
backtest ran its geometry check (`if sl >= entry`) against the 09:45 OPEN
rather than the fill, which is exactly how 49 nas and 60 spx wrong-side trades
got through.

INSTALL
-------
Two edits, both in the notebook.

1. In cell 6 (engine), inside `if pending:`, AFTER the `wrong_side` guard and
   BEFORE `pos = {...}` is built, insert the tp_px block below, then use
   `tp_px` in place of `pending["tp"]` when creating `pos`.

2. In cell 8, replace the last 10 lines of `strat_ny_orb` with the version below.

Then re-run sections 6 to 10 and diff.
"""

# ---------------------------------------------------------------- engine edit
ENGINE_BEFORE = '''                if u >= min_units:
                    pos = {"dir": pending["dir"], "entry": fill_px, "sl": pending["sl"],
                           "tp": pending["tp"], "units": u, "open_time": row.time}'''

ENGINE_AFTER = '''                if u >= min_units:
                    # take-profit measured from the FILL, matching orb.py.
                    # orders carrying an absolute "tp" are left alone.
                    tp_px = pending["tp"]
                    if pending.get("target_r"):
                        tp_px = (fill_px + rpu * pending["target_r"]
                                 if pending["dir"] == "LONG"
                                 else fill_px - rpu * pending["target_r"])
                    pos = {"dir": pending["dir"], "entry": fill_px, "sl": pending["sl"],
                           "tp": tp_px, "units": u, "open_time": row.time}'''


# ------------------------------------------------------------- strategy edit
STRAT_BEFORE = '''    S["done"] = True
    if S["fdir"] == "LONG":
        entry, sl = row.ao, S["fl"]
        if sl >= entry: return None
        tp = entry + (entry-sl)*p["target_r"] if p["target_r"] else None
        return {"order": {"dir": "LONG", "type": "market", "sl": sl, "tp": tp}}
    else:
        entry, sl = row.bo, S["fh"]
        if sl <= entry: return None
        tp = entry - (sl-entry)*p["target_r"] if p["target_r"] else None
        return {"order": {"dir": "SHORT", "type": "market", "sl": sl, "tp": tp}}'''

STRAT_AFTER = '''    S["done"] = True
    # The engine fills at the next bar's open and builds tp from that fill, so
    # the order carries target_r rather than an absolute price. orb.py does the
    # same thing: rpu and tp both come from the execution price.
    # The geometry check also moves to the engine (rejected_wrong_side), because
    # checking it here would test the wrong bar.
    if S["fdir"] == "LONG":
        return {"order": {"dir": "LONG", "type": "market", "sl": S["fl"],
                          "tp": None, "target_r": p["target_r"]}}
    else:
        return {"order": {"dir": "SHORT", "type": "market", "sl": S["fh"],
                          "tp": None, "target_r": p["target_r"]}}'''
