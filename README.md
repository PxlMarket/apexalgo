# ApexAlgo

Automated intraday trading system built in Python on the Oanda v20 API, running live on demo
accounts via systemd on a Linux VPS. Strategies are validated through an honest backtest engine
before going live, and run isolated on separate accounts under a config-driven manager with a
web control dashboard.

This repo is the full record of the project: the code, every strategy tested (including the ones
that failed), and dated logs of how it was built. It is written to be verifiable, the backtest
results reproduce from the committed notebooks, and the dated logs cross-reference the broker's own
records and this repo's git history.

## What it does

- Runs multiple trading strategies at once, each isolated on its own Oanda sub-account (own balance,
  own risk, own P&L).
- Validates every strategy through a strict backtest (real bid/ask data, correct-side fills, stop
  slippage, financing, train/validation/locked-holdout split) before it goes live.
- Controlled from a web dashboard: add, stop, pause, edit, and delete strategies, and view
  per-strategy stats and equity curves.
- Served over HTTPS on its own domain (Caddy reverse proxy, auto-renewing certificate, raw port
  closed to the public), with a read-only "wallpaper" view that shows live strategy state on a
  desktop background.

## Current live strategies

The only edge that survived testing is the New York cash-open Opening Range Breakout. Three
strategies run live, forward-testing on separate sub-accounts:

- NAS100 ORB (0.75% risk)
- SPX500 ORB (1% risk)
- US30 / Dow ORB (0.25% risk, 5R target) — low confidence, forward-testing only

Out of 80 strategies tested across eight batches, these are the three survivors. See
`BACKTEST_LOG.md` for the full record and `SYSTEM_OVERVIEW.md` for how the live system works.

## Repo layout

- `apexalgo/` — the live production system (broker, strategy, runner, manager, dashboard). See
  `SYSTEM_OVERVIEW.md`.
- `*.ipynb` — the backtest notebooks, one per batch, with saved results.
- `BACKTEST_LOG.md` — the auditable table of every strategy tested and which survived.
- `DEVELOPMENT_LOG.md` — a dated, first-person build diary from the start of the project.
- `APEXALGO_PROJECT_LOG.md` — the technical log of systems and fixes.
- `SYSTEM_OVERVIEW.md` — architecture of the current multi-account system.
- `casper_bot_production.py`, `orb_bot.py`, `*.service` — earlier single-account bot and its
  services, kept as the record of the development and debugging phase (now retired).

## Methodology

The core principle is that most strategies fail honest testing, and the job is to find out which
before risking money, not after. Win rate alone is meaningless without profit factor. Parameter
grids are kept small and used to check robustness, not to pick the best-looking result. The holdout
is looked at exactly once. Strategies that only work at trivial risk, or on too few trades to trust,
are flagged or binned rather than sold.

The live system deliberately keeps live execution matched to the backtest: no filters or logic run
live that weren't in the backtest, because a mismatch there is how you end up trading something you
never actually validated.

## Status

Live and forward-testing on demo. Strategy search complete (80 tested, 3 survivors). The live
system is rebuilt into the multi-account production line with dashboard controls, now served over
HTTPS on its own domain with the raw port closed, plus a read-only wallpaper view and drawdown
reported consistently against the backtest (see `SYSTEM_OVERVIEW.md`). Runners have request
timeouts and a manager watchdog that restarts dead threads and alerts on stuck ones.

The infrastructure is done. Whether the strategies make money live is not settled, and so far the
answer is not encouraging. As of 1 August 2026 the live record is **15 trades, 0 wins**: SPX 0/12
(−£1,121, 11.2% drawdown), NAS 0/3 (−£206.89), Dow 0 trades. These are deliberately low-win-rate
strategies (10R target, implied win rates around 14-18%), so a zero-win run of this length has
roughly a 9.5% chance of occurring even with a real edge, which is unlucky rather than damning and
sits above the 5% threshold where the streak would itself be evidence of a problem. That threshold
arrives at about 21 trades for SPX, so the planned 25-30 trade review is roughly the right place to
judge it, and the settings are not being touched before then.

Two execution questions are open and matter more than the streak: whether a duplicate same-day
entry appears in the SPX trade log (the spec is one trade per day), and whether logged entry prices
are signal prices rather than actual fills. Either would mean part of the sample is not the
strategy that was validated.

Separately, Dow has taken no trades at all, and that is not a bug: at 0.25% risk on a £10,000
account the under-1-unit gate correctly refuses every trade, because US30's opening range is
routinely far wider than the ~31-point stop that would let a single unit fit the risk budget. The
honest conclusion is that this survivor may not be sizeable on a retail-sized account.

## A note on the earlier files

Some files here (`casper_bot_production.py`, `orb_bot.py`, the `casper*`/`nasbot`/`spxbot` services,
the Casper gold notebooks) are from earlier phases: the original gold strategy that was honestly
retested and retired, and the first single-account live bots. They are kept on purpose. They are the
record of the real process, including the dead ends and the bugs found and fixed, not just the
polished end state.
