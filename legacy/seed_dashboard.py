#!/usr/bin/env python3
# =============================================================================
# SEED SCRIPT — run ONCE on the VPS to populate dashboard_trades.json
# with the existing trade history, then generate the first dashboard_data.json.
# Usage:  python3 seed_dashboard.py
# =============================================================================

import json
from datetime import datetime, timezone

# Historical trades. Times are known exactly where Oanda confirmed them,
# approximate (session times) otherwise. Unknown durations are null.
TRADES = [
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-05-20T14:00:00+00:00",
        "close_time": "2026-05-20T15:30:00+00:00",
        "direction": "SHORT", "entry": 4489.95, "sl": 4501.40,
        "tp": 4427.99, "exit": 4501.49, "size_oz": 13.0,
        "pnl_gbp": -156.27, "result": "LOSS", "duration_seconds": None,
    },
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-05-25T14:00:00+00:00",
        "close_time": "2026-05-25T15:00:00+00:00",
        "direction": "LONG", "entry": 4562.15, "sl": 4555.56,
        "tp": 4602.13, "exit": 4555.56, "size_oz": 13.0,
        "pnl_gbp": -133.12, "result": "LOSS", "duration_seconds": None,
    },
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-05-26T14:00:00+00:00",
        "close_time": "2026-05-27T02:00:00+00:00",   # TP hit overnight
        "direction": "SHORT", "entry": 4516.01, "sl": 4539.48,
        "tp": 4409.27, "exit": 4409.27, "size_oz": 13.0,
        "pnl_gbp": 707.40, "result": "WIN", "duration_seconds": None,
    },
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-05-29T14:18:00+00:00",
        "close_time": "2026-06-01T04:10:13+00:00",   # SL hit overnight (Oanda ticket 2912)
        "direction": "SHORT", "entry": 4515.64, "sl": 4502.58,
        "tp": 4421.59, "exit": 4515.64, "size_oz": 8.0,
        "pnl_gbp": -159.11, "result": "LOSS", "duration_seconds": None,
    },
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-06-02T15:25:43+00:00",    # Oanda ticket 2915
        "close_time": "2026-06-05T12:52:55+00:00",   # TP hit (ticket 2921)
        "direction": "SHORT", "entry": 4504.25, "sl": 4522.83,
        "tp": 4421.59, "exit": 4421.43, "size_oz": 13.0,
        "pnl_gbp": 794.03, "result": "WIN", "duration_seconds": None,
    },
    {
        "strategy": "casper-orb-gold",
        "open_time": "2026-06-09T13:47:06+00:00",    # Oanda tickets 2923-2927
        "close_time": "2026-06-09T13:47:32+00:00",
        "direction": "SHORT", "entry": 4336.19, "sl": 4339.84,
        "tp": 4287.32, "exit": 4339.95, "size_oz": 27.0,
        "pnl_gbp": -76.52, "result": "LOSS", "duration_seconds": 26,
    },
]


def compute_durations(trades):
    for t in trades:
        if t["duration_seconds"] is None and t["open_time"] and t["close_time"]:
            try:
                ot = datetime.fromisoformat(t["open_time"])
                ct = datetime.fromisoformat(t["close_time"])
                t["duration_seconds"] = int((ct - ot).total_seconds())
            except Exception:
                pass
    return trades


def main():
    trades = compute_durations(TRADES)

    with open("/root/dashboard_trades.json", "w") as f:
        json.dump(trades, f, indent=2)
    print(f"Wrote {len(trades)} trades to /root/dashboard_trades.json")

    # Build initial dashboard_data.json (bot regenerates this on each close)
    baseline = 10000.0
    equity_curve = [[trades[0]["open_time"][:10], baseline]]
    running = baseline
    wins, losses = 0, 0
    win_pnls, loss_pnls, durations = [], [], []
    for tr in trades:
        running += tr["pnl_gbp"]
        equity_curve.append([tr["close_time"][:10], round(running, 2)])
        if tr["result"] == "WIN":
            wins += 1; win_pnls.append(tr["pnl_gbp"])
        else:
            losses += 1; loss_pnls.append(tr["pnl_gbp"])
        if tr["duration_seconds"] is not None:
            durations.append(tr["duration_seconds"])

    total = wins + losses
    state = {}
    try:
        with open("/root/bot_state.json") as f:
            state = json.load(f)
    except Exception:
        pass

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "baseline": baseline,
            "balance": None,   # bot fills this on next export
            "peak_equity": state.get("peak_equity", baseline),
            "max_drawdown_pct": state.get("max_drawdown_pct", 0),
        },
        "stats": {
            "total_trades": total, "wins": wins, "losses": losses,
            "win_rate": round(wins / total, 4) if total else 0,
            "gross_pnl": round(sum(win_pnls) + sum(loss_pnls), 2),
            "avg_win": round(sum(win_pnls) / len(win_pnls), 2) if win_pnls else 0,
            "avg_loss": round(sum(loss_pnls) / len(loss_pnls), 2) if loss_pnls else 0,
            "profit_factor": round(sum(win_pnls) / abs(sum(loss_pnls)), 2)
                             if loss_pnls and sum(loss_pnls) != 0 else None,
            "avg_duration_seconds": int(sum(durations) / len(durations))
                                    if durations else None,
        },
        "strategy": {
            "id": "casper-orb-gold", "name": "Casper ORB Gold",
            "instrument": "XAU/USD", "rr": 4.0, "risk_per_trade": 0.02,
        },
        "equity_curve": equity_curve,
        "trades": trades,
    }
    with open("/root/dashboard_data.json", "w") as f:
        json.dump(payload, f, indent=2)
    print("Wrote /root/dashboard_data.json")
    print(f"Stats: {total} trades, {wins}W/{losses}L, "
          f"gross £{payload['stats']['gross_pnl']:+.2f}")


if __name__ == "__main__":
    main()
