# ApexAlgo — NY-Open ORB Trading Bots

Automated intraday trading bots for NAS100 and SPX500, built in Python on the Oanda v20 API,
running live on a demo account via systemd on a Linux VPS.

This project is as much about **how to test a trading strategy honestly** as it is about the
bots themselves. The central discipline: only trade a strategy that survives out-of-sample
validation, and never let an optimistic backtest talk you into something that doesn't work.

---

## What's here

| File | What it is |
|------|-----------|
| `orb_bot.py` | The live bot engine. Shared by both instruments, driven by a config file. Handles data, signal, execution, risk sizing, safety guards, state persistence, Discord alerts. |
| `casper_backtest_engine.ipynb` | The honest backtest engine. Oanda bid/ask data, real costs, train/validation/holdout split, walk-forward, Monte Carlo. |
| `casper_bot_production.py` | The original gold (XAU/USD) bot, retired after honest testing showed it had no edge. Kept for history. |
| `config_*.example.json` | Configuration templates (real configs with credentials are git-ignored). |
| `dashboard.html`, `dashboard_api.py` | A live performance dashboard (Flask + HTML). |
| `*.service` | systemd unit files for deployment as always-on services. |

---

## The methodology (the important part)

Most retail trading strategies look profitable in a naive backtest and lose money live.
The reason is almost always the same: the backtest used mid prices (no spread), ignored
trading costs, and was tuned until it looked good. This project was built specifically to
avoid that.

The backtest engine enforces:

- **Real broker data** — Oanda bid/ask candles, not mid prices.
- **Real costs** — correct-side fills, stop slippage, overnight financing.
- **A locked holdout** — data is split into train (50%) / validation (25%) / holdout (25%).
  The holdout is examined exactly once, only on strategies that already passed everything
  else. No tuning after looking.
- **Capped parameter grids** — small parameter sweeps used to check robustness, never to
  pick the best-looking variant. (Testing thousands of variations and keeping the winner is
  how fake strategies are born.)
- **Walk-forward and sample-size discipline** — parameters chosen on one window, tested on
  the next; results below ~30 trades are rejected as statistically meaningless.

### Results of applying it

**47 strategies were tested across four batches. 2 survived.**

| Batch | Tested | Survived |
|-------|--------|----------|
| 1 — index/FX/gold ORB, mean-reversion, trend | 13 | NAS100 ORB, SPX500 ORB |
| 2 — IBS, gaps, time-series momentum, seasonality | 12 | 0 |
| 3 — IBS + TSMOM on deep (2015+) history | 10 | 0 |
| 4 — a commercial bot's advertised model | 12 | 0 |

A ~4% survival rate is normal for honest research. Two findings worth highlighting:

- The original gold strategy this project started with showed a 52% win rate in its old
  backtest. The honest engine showed its real performance: ~20% win rate, profit factor
  below 1. **It was retired rather than sold.**
- Batch 4 tested the strategies advertised by a commercial trading bot (sold on the claim of
  ~10 strategies at 60-74% win rates). All 12 variations lost money under honest costs. The
  high "win rate" came from low reward-to-risk targets — many small wins erased by occasional
  large losses, with a profit factor below 1.

### The surviving strategy

NY-Open Opening Range Breakout (Zarattini style):
- The first 15-minute candle of the New York session (09:30 NY) defines an opening range and
  a direction.
- Enter on the next candle in that direction; stop at the opposite end of the range; target
  10× risk, or liquidate at the session close.
- One trade per day, NY-anchored (handles US daylight saving automatically).
- Holdout profit factors: **NAS100 2.18, SPX500 1.58** — both on data never used for tuning.

---

## Engineering: bugs found and fixed live

Backtests can't reveal execution bugs. These were found by auditing live behaviour against
the strategy specification — and several were causing real losses on the demo account.

1. **Re-entry loop + margin overflow** — the bot retried a failed order every poll cycle, and
   tight opening ranges produced oversized positions. Fixed by committing the daily-trade flag
   before ordering, skipping sub-noise ranges, and capping size to available margin.
2. **Timezone / poll-timing bug** — the bot was setting its opening range 30 minutes after the
   real NY open, trading a candle the strategy was never validated on. Fixed by scanning the
   candle list for the correct timestamp instead of relying on poll timing.
3. **Duplicate entry at the UTC/NY day boundary** — a trade re-fired at midnight UTC because
   the day-reset used UTC while the strategy used New York dates. Fixed by aligning both to
   New York time.
4. **Oversized trades from a minimum-position floor** — when a stop was very wide, correct
   risk sizing called for less than one unit; the backtest skips these, but the live bot was
   forcing a minimum position, risking several times the intended amount. This caused the two
   largest losses. Fixed by skipping the trade, matching backtest behaviour.

Each fix is a separate, dated commit in this repository's history.

---

## Tech stack

- **Python** — bot engine, backtest engine, dashboard backend
- **Oanda v20 REST API** — market data and order execution (single source of truth)
- **Jupyter / Google Colab** — strategy research and backtesting
- **systemd on Ubuntu (Hetzner VPS)** — deployment as resilient, auto-restarting services
- **Discord webhooks** — live trade and status alerts
- **pandas / numpy / matplotlib** — data handling and analysis

---

## Status

Both bots run live on a **demo** account. The strategy passed honest validation; the live
forward-test is ongoing to confirm live execution matches the backtest before any real capital
is considered. No real money is traded.

---

## A note on what this project demonstrates

The headline result isn't "a profitable bot." It's a working discipline: building a test
harness honest enough to kill your own ideas, running dozens of strategies through it,
accepting that most fail, and debugging the gap between backtest and live execution. The two
strategies that survived did so because they passed tests designed to make them fail.
