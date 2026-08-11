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

The live forward test **restarted from zero on 5 August 2026**, on three £2,000 Oanda spread bet
sub-accounts (0.01-unit sizing, which the CFD accounts do not allow).

**Live so far (11 August 2026): 12 trades, 4 wins (33.3%), net +£6.42.** Far too small a sample to
judge the edge, but the shape is tracking the backtest:

| metric | live (n=12) | backtest |
|---|---|---|
| win rate | 33.3% | 35-37% |
| avg win | +1.60R | 1.78R (SPX) / 2.73R (NAS) |
| avg loss | −0.86R | 0.68-0.70R |
| profit factor | 1.08 | 1.40 (SPX) / 1.70 (NAS) |
| session-close exits | 6 of 12 | ~half |

Half the exits being at the session close rather than the stop is exactly what the backtest predicts
for a 10R target that rarely fires.

Worth stating plainly: **four of those twelve trades were only recovered by fixing a bug found on
11 August**, and two of them were the largest winners in the sample. Oanda's `/trades` endpoint was
returning `NO_SUCH_TRADE` for trades its own transaction records referenced with a realized P&L, so
completed trades were never logged and the runner retried the lookup indefinitely. Because
stopped-out trades resolved normally while stuck ones skewed toward session-close winners, the bug
was **systematically eating wins and keeping losses**. Before the fix the visible record read 7
trades and −£42.51; after reconciling from the transaction stream it read 12 trades and +£6.42. Left
unfound until the 25-30 trade review it would have shown roughly a 15% win rate against a 35-37%
benchmark, and the honest conclusion would have been that the edge was dead — wrongly.

That is the third exit-path bug in a week, all three found the same way: comparing the broker's own
record against what the bot believed. See `APEXALGO_PROJECT_LOG.md`, Bugs 6, 7 and 8.

Everything before the 5 August restart measured something other than the strategy: first a broken
session-close exit, then a whole-unit sizing constraint the backtest never had. Those 16 trades are
archived with a note on what each phase was actually measuring, rather than deleted.


The benchmark to judge the restart against is measured, taken from the locked holdout re-run at the
sizing the live system actually uses (risk as a % of running equity, 0.01-unit minimum):

| strategy | trades | win rate | PF | max DD | avg win | avg loss | worst losing streak | return |
|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 155 | 36.8% | 1.70 | 11.3% | £268 | £92 | 13 | +63.1% |
| `spx_orb` | 154 | 35.1% | 1.40 | 17.0% | £242 | £93 | 11 | +37.3% |

So: expect roughly one win in three, most wins are partial session-close exits rather than the 10R
target, and **a losing run of up to 11-13 trades is normal behaviour** — the backtest itself
produced runs that long.

### Account size, and why the sizing was wrong

The strategies could not size a position at the £1,000-2,000 balance planned for real money: an
Oanda CFD account trades whole units only (`tradeUnitsPrecision: 0`, `minimumTradeSize: 1`), so at
that balance a single unit exceeds the risk budget on almost every setup. Oanda's own UK **spread
bet sub-accounts** resolve it — `minimumTradeSize: 0.01`, same v20 API, same instruments, and a
same-second pricing check showed an identical spread to the CFD account, so the backtest's cost
assumptions carry over.

Investigating that exposed a larger problem: **the backtest and the live system had never sized
positions the same way.** The backtest risked a flat £200 per trade with 2-decimal precision and a
0.1-unit floor; live risked 0.75-1% of running equity in whole units with a 1-unit floor. The
backtest could afford stops up to ~2,540 points and took every signal; live could only afford stops
under ~93 points and took a narrow tight-stop subset. Live was trading a biased subset of the
strategy that was validated, which explains the low live trade counts far better than the account
being small.

The engine was patched to size off running equity with a configurable minimum (verified to
reproduce prior results exactly when left at its old defaults), and the holdout re-run once at live
settings. Both strategies still clear the survivor bar. The notable change is NAS's profit factor
falling from 2.25 to 1.70 — not scaling, but compounding: sizing off running equity means position
size grows after a winning run, so where losses land in the sequence now matters. Flat-£200 sizing
had been hiding that sequence risk.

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
