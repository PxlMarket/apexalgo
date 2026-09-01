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
  `docs/SYSTEM_OVERVIEW.md`. This maps directly to `/root/apexalgo/` on the VPS.
- `apexalgo_research/` — the automated validation funnel: cheap-first gates, walk-forward,
  bootstrap, deflated Sharpe and a Benjamini-Hochberg FDR correction across the whole batch,
  with positive and negative controls.
- `docs/` — the dated logs:
  - `docs/BACKTEST_LOG.md` — the auditable table of every strategy tested and which survived.
  - `docs/DEVELOPMENT_LOG.md` — a dated, first-person build diary from the start of the project.
  - `docs/APEXALGO_PROJECT_LOG.md` — the technical log of systems, bugs and fixes.
  - `docs/SYSTEM_OVERVIEW.md` — architecture of the current multi-account system.
- `notebooks/` — the backtest notebooks, one per batch, with saved results.
- `patches/` — engine patches applied to those notebooks, each carrying its reasoning, what it
  was verified against, and what was deliberately not done.
- `legacy/` — the retired gold bot and the first single-account ORB bots, kept on purpose as the
  record of the development phase. Nothing in there runs. See `legacy/README.md`.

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

**The 25-30 trade review (20 August 2026) came back inconclusive, and found a fourth bug.**

The headline was 26 trades, 8 wins (30.8%), net −£9.51. Win rate tracked the 35-37% benchmark and
the average loss tracked too (−0.74R vs −0.68 to −0.70R). But the average win was **1.10R against a
backtest 1.78-2.73R**, and **not one of the 26 trades reached its target**. Win rate right, losses
right, wins half the size they should be — a specific enough signature to chase.

The cause was a filter that existed in the live runner and not in the backtest: any setup whose stop
was under 0.1% of price was skipped. Since R is defined by the stop distance, tight-range days are
structurally the ones most likely to run to target, so the filter was removing exactly the trades
the big wins come from. Re-running train+validation with the filter applied reproduced the live
shape:

| | no filter | 0.1% filter |
|---|---|---|
| `nas_orb` profit factor | 1.83 | **1.43** |
| `nas_orb` average win | £374.71 | £180.39 |
| `spx_orb` profit factor | 1.51 | **1.13** |
| `spx_orb` average win | £456.39 | £201.02 |

SPX at 1.13 would fail this project's own 1.25 survivor bar. Worth noting the filter *improved* win
rate and cut drawdown while destroying profitability — a clean illustration of why win rate means
nothing without profit factor.

**Live now (1 September 2026): 21 trades, 5 wins (23.8%), −£95.61, PF 0.55**, counted from a clean
boundary set on 23 August, against a benchmark of PF 1.59 (NAS) / 1.39 (SPX). Daily swings are large
because the three instruments are highly correlated at the US open: 27 August produced three wins,
26 and 31 August and 1 September three losses each.

The losing run itself is unremarkable — 5 or fewer wins in 21 has a ~14% probability at a 36% win
rate, and the backtest's own worst streaks were 11 and 13 trades. What is worth watching is the
**average win: 1.37R live against 1.78-2.73R in the backtest**. That gap has now shown up in three
separate samples, two of them after the Bug 9 fix. A losing streak is variance; a consistent
shortfall in win size is a bias, and the same signature is what led to Bug 9. If it persists at 30
trades it gets investigated rather than explained away. This is the fourth restart and the first where the backtest and the live system share the
same sizing, exits, entry filter and risk basis. The earlier trades are archived — along with
transaction dumps taken straight from the broker — rather than deleted.

The Bug 9 fix was **demonstrated on 28 August**, seven sessions later: an SPX opening range of
2.7 points (0.035% of price) traded, where the old code would have skipped it. It lost £33.30, which
proves the mechanism works and nothing at all about whether such trades are profitable.

**A fifth live-vs-backtest divergence surfaced on the same trade**, and this one is a modelling gap
rather than a code fault. The runner logged `Margin cap: 10.19 -> 3.92`: the risk-based size needed
about £2,628 of margin on a £2,026 account, so it was physically impossible and the margin gate
correctly reduced it. But **the backtest has no margin model at all**, so it assumes full size is
always available.

Giving the backtest a margin model (train+validation only — the holdout was not re-opened) shows the
cost:

| | `nas_orb` | `spx_orb` |
|---|---|---|
| profit factor | 1.83 → **1.59** | 1.51 → **1.39** |
| total P&L | −44% | −44% |
| trades margin-capped | 48 (10%) | **116 (25%)** |

Both still clear the survivor bar, so the edge holds at £2,000. But a quarter of SPX trades are
capped, total profit falls 44% while profit factor falls only 8-13%, and drawdown *improves* — the
same trap as the Bug 9 filter, where constraining the highest-leverage trades looks safer and earns
less. The benchmark live is judged against is now **NAS 1.59 / SPX 1.39**, not 1.70 / 1.40.

**So all 26 trades measured a filtered version of the strategy, and the count restarts again.** That
is the third restart, each one for a cause established from evidence rather than a guess. It is also
the fourth live-vs-backtest mismatch found (see `APEXALGO_PROJECT_LOG.md`, Bugs 6, 7, 8 and 9), all
four discovered the same way: comparing what the broker and the backtest actually do against what
the bot believed.

None of the per-strategy results are selectable on yet. SPX shows the best figures, but a single
trade is 69% of its gross profit — the concentration gate in this project's own research code
(`max_top1_share` 0.25, `min_winners` 30) rejects that outright.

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

