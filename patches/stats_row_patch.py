# ---------------------------------------------------------------------------
# Drop-in replacement for stats_row in the backtest notebooks.
#
# Replace the existing `def stats_row(trades):` block with this one, leave
# monte_carlo_p95 and everything else alone, then re-run the notebook.
#
# Adds three fields and changes NOTHING else. Verified against the old version
# on synthetic data: trades, win_rate, pnl, pf, max_dd and avg_dur_h all come
# out identical, so previously published numbers do not move.
#
#   avg_win          mean P&L of winning trades (£)
#   avg_loss         mean P&L of losing trades (£, negative)
#   max_loss_streak  longest run of consecutive non-winning trades
#
# max_loss_streak is the one that matters for judging live results: it says what
# a normal bad patch actually looked like in the backtest, so a live losing run
# can be compared against something measured instead of a probability estimate.
# ---------------------------------------------------------------------------

def stats_row(trades):
    if trades.empty: return None
    pnl = trades.pnl_gbp
    eq  = BASELINE_GBP + pnl.cumsum()
    dd  = ((eq.cummax() - eq) / eq.cummax() * 100).max()
    wins, losses = trades[trades.result=="WIN"], trades[trades.result=="LOSS"]
    pf = (wins.pnl_gbp.sum() / abs(losses.pnl_gbp.sum())
          if len(losses) and losses.pnl_gbp.sum() != 0 else float("inf"))

    # longest run of consecutive non-winning trades, in close order
    streak = worst = 0
    for r in trades.sort_values("close_time").result:
        if r == "WIN":
            streak = 0
        else:
            streak += 1
            worst = max(worst, streak)

    return {"trades": len(trades), "win_rate": round(len(wins)/len(trades)*100, 1),
            "pnl": round(pnl.sum(), 0), "pf": round(pf, 2), "max_dd": round(dd, 1),
            "avg_dur_h": round(trades.duration_h.mean(), 1),
            "avg_win": round(wins.pnl_gbp.mean(), 2) if len(wins) else 0.0,
            "avg_loss": round(losses.pnl_gbp.mean(), 2) if len(losses) else 0.0,
            "max_loss_streak": worst}
