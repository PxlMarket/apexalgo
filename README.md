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

The infrastructure is done. Whether the strategies make money live is not settled, and as of
1 August 2026 the live record cannot answer it either way, for a reason worth stating plainly.

The record reads 15 trades, 0 wins (SPX 0/12, −£1,121; NAS 0/3, −£206.89; Dow 0 trades). Auditing
those trades found that **the New York session-close exit had never worked**: `close_position` sent
both position sides to Oanda, which rejects a close naming a side with no units, and the resulting
error was being caught and treated as "already closed". Every position is one-sided, so every close
silently failed. All 12 SPX trades exited on their stop loss, none at the session close, and one
trade stayed open four days and blocked three further sessions from trading.

Since the backtest exits at the session close when the target is not hit, live was doing something
the backtest never did, and trades that would have been scratched near flat became full −1R losses.
**That makes the 0/12 a contaminated sample, not a verdict on the strategy.** The fix (close only
the side holding units, surface failures instead of swallowing them, retry a failed close) was
deployed on 1 August and **confirmed working live on 3 August**: an SPX long still open at the
session close was flattened correctly (`Position closed (longUnits)`) for +£63.98, exiting at
roughly 0.7-1.1R rather than the 10R target, exactly as the strategy specifies. It was the first
trade in the live record that did not exit on its stop.

The live record now stands at 16 trades, 1 win, but only trades from 3 August onward test the
strategy as validated, so the 25-30 trade review starts from there. The benchmark to judge it
against is measured, not estimated — taken from the locked holdout:

| strategy | trades | win rate | avg win | avg loss | expectancy | worst losing streak |
|---|---|---|---|---|---|---|
| `nas_orb` | 155 | 36.8% | 2.73R | 0.70R | +0.56R/trade | 13 |
| `spx_orb` | 154 | 35.1% | 1.78R | 0.68R | +0.18R/trade | 11 |

So: expect roughly one win in three, most wins are partial session-close exits rather than the 10R
target, and **a losing run of up to 11-13 trades is normal behaviour** — the backtest itself
produced runs that long. SPX's +0.18R expectancy is thin and leaves little margin for wider
spreads; NAS at +0.56R is more robust.

These figures also corroborate the execution bug independently. The backtest's average *losing*
trade is 0.68R rather than a full 1R, because many losers are closed at the session close before
reaching the stop. Live losing trades averaged 0.98R — full stops every time, about 45% larger than
the backtest's — which is precisely what a broken session-close exit produces.

### The binding constraint: account size

The most important open problem is not the strategies, it is whether they can be traded at a
retail account size at all. A trade is only taken when one unit fits the risk budget, so the largest
affordable stop scales directly with balance:

| balance | Dow (0.25%) | NAS (0.75%) | SPX (1.0%) |
|---|---|---|---|
| £10,000 | 31.8 pts | 95.2 pts | 127.0 pts |
| £2,000 | 6.3 pts | 19.1 pts | 25.4 pts |
| £1,500 | 4.8 pts | 14.3 pts | 19.1 pts |

Observed live stops run about 46-93 points on NAS and 10-57 on SPX. At the £1,500-2,000 balance
originally planned for real money, NAS would essentially never trade, SPX would trade only on its
tightest days, and Dow never. **The £10,000 demo results do not transfer to a small live account**:
the strategies would not merely underperform, they would barely execute. That needs resolving
(larger account, a broker with smaller or fractional contract sizes, or accepting these strategies
are not viable at retail size) before any real money is committed.

Worth recording plainly, since this repo is meant to show the process rather than a clean story:
two documentation errors were found and corrected on 3 August 2026. First, an earlier version of
these docs estimated the win rate at 14-18% by inferring it from profit factor, assuming every win
was a full 10R. That was wrong — wins are frequently small session-close exits — and the
consequence was that a 12-trade losing streak with a genuine 0.56% probability was written off as
ordinary variance when it was in fact a clear signal of the execution bug above. Second, the
holdout profit factors published here as 2.18 (NAS) and 1.58 (SPX) did not belong to these
strategies at all: 1.58 is US2000 (Russell) at rr=10 / 0.15% risk, a binned variant, and 2.18
appears nowhere in the notebooks. Both are now corrected to the figures the holdout actually
produced. The lesson in both cases is to read numbers off the backtest rather than derive or
transcribe them.

None of this is evidence the edge works — that remains unproven, and one win proves the plumbing
rather than the strategy. It means the earlier losing run was not a fair measurement. The bug
surfaced only from an unrelated question about why Dow had never taken a trade.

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
