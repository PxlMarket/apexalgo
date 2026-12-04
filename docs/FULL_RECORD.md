# ApexAlgo: the full record

*This was the repository's README until it went public in December 2026. The short version is now
`README.md` at the top level. Section references to "below" mean below in this file.*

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

The only structure that has ever looked like an edge is the New York cash-open Opening Range
Breakout. Three strategies run live, forward-testing on separate sub-accounts:

- **NAS100 ORB** (0.75% risk): running
- ~~SPX500 ORB~~ (1% risk): **stopped 12 September 2026**, fails the survivor bar on the corrected
  engine (PF 0.822, 44.9% DD, 2/6 walk-forward)
- ~~US30 / Dow ORB~~ (0.25% risk, 5R target): **stopped 12 September 2026**, validation void, never
  run on the corrected engine

**These were 3 selected from 80 tested, not 3 survivors. On 11-12 September 2026 four defects were found
in the backtest engine, all of them predating that selection, and on the corrected engine none of
the three clears this project's own bar.** Two were stopped the same day. NAS is left running
because it is marginal rather than dead, and because it is the only evidence source not contaminated
by an engine that has now been rewritten twice. See "Status" below and
`docs/BACKTEST_LOG.md` for the full record. `docs/SYSTEM_OVERVIEW.md` covers how the live system
works.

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

No strategy is running. The last one, `nas-orb`, was stopped on 4 December 2026 at its pre-written
60-trade rule: profit factor 0.902 against a required 1.25, which matches what the research found
about it. It had earned one extension at 30 trades with a profit factor of 1.0035; the reasoning is in
"The 30-trade verdict" below and the 60-trade record is in `docs/BACKTEST_LOG.md`. **1,148 hypotheses tested, 0 survivors of the full process**,
across four structurally different approaches on price data, one on positioning data, and one on
crypto funding data, which became the first idea to pass a pre-registered screen and then closed
when its trading result could not be told apart from luck (see "A first pass, read strictly" and
"The first pass closes" below); the full derivation of
that count lives in the code (`PRIOR_TRIALS` in `discover.py`) and in `docs/BACKTEST_LOG.md`, not
here, because copies of it in documents have drifted before. The live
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

**Final figures at the shutdown (12 September 2026), read off the trade logs:**

| | trades | wins | net | PF | avg win | avg loss | exits (stop/close/target) |
|---|---|---|---|---|---|---|---|
| `spx_orb` | 14 | 4 (28.6%) | −£88.45 | 0.460 | +1.006R | −1.006R | 9 / 5 / 0 |
| `dow_orb` | 14 | 5 (35.7%) | −£13.39 | 0.580 | +0.876R | −0.816R | 5 / 9 / 0 |

Both archived with the broker's own transaction dumps alongside the local logs. Zero targets in 28
trades is exactly what the corrected engine predicts (targets fire on 1.3-1.9% of trades, so about
half of one would be expected).

**Live to 9 September, all three strategies: 38 trades, 11 wins (28.9%), −£129.24, PF 0.56**,
counted from a clean boundary set on 23 August. Against the corrected benchmark (PF 1.202 NAS / 0.822 SPX) this is no longer a puzzle to
explain away; it is roughly what strategies that fail the bar produce. The benchmark of PF 1.59 /
1.39 quoted in earlier versions of this file was defective-engine output.

The win rate itself is within variance: 11 or fewer wins in 38 at a 36% rate is a 23% outcome, and
the longest live losing streak is 9 against a backtest worst of 11-13.

### The one real discrepancy, and what it turned out to be

Across four samples the live **win/loss ratio** came in around 1.4-1.6x against a backtest 2.6-3.9x.
A losing streak is variance; a ratio stuck at half its expected value four times running is a bias.
This project committed in writing to investigating that at 30 trades rather than explaining it away
again, and at 38 trades it was done.

An `exit_type` column was added to the backtest so the two sides could be compared properly:

| | live (n=38) | backtest | verdict |
|---|---|---|---|
| exit mix (stop/close/target) | 55 / 45 / 0 | 60/37/3 and 69/28/3 | matches |
| stop exits | −1.02R | −0.985R / −0.963R | matches |
| average loss | −0.90R | −1.13R / −1.21R | live is better |
| session-close wins | **+1.26R** (n=11) | **+2.32R / +4.20R** | half |

So the exit mix isn't the cause, the stops aren't, and the losses aren't. The entire gap sits in the
size of session-close wins, which is precisely where this strategy's edge lives: the backtest's
session-close bucket carries the whole result.

Whether 11 samples could even see a mean of 2.32R was the open question, and answering it broke the
premise. See below.

### The engine was wrong (11-12 September 2026)

Measuring the **actual** distribution of backtest close-win sizes, instead of modelling it, gave a
different answer to the one the question assumed:

| | close-win mean | close-win median | top 10% share of total R |
|---|---|---|---|
| `nas_orb` | 1.749R | **1.206R** | 31.0% |
| `spx_orb` | 1.859R | **1.453R** | 31.8% |

Live's +1.26R is the backtest **median**. Both distributions are right-skewed, so their means sit in
the tail, and four consecutive small samples of such a population look exactly like a structural
ratio without being one. Those four samples also overlapped in time and partly in trades, so they
were never four independent confirmations. **There was no live-side win-size deficit.**

Then the tail turned out to be partly manufactured. The largest pre-correction SPX close-win printed
138R against a 10R target, on a long whose stop sat 0.3 points *above* its own fill. Four defects,
all in the backtest engine, all predating survivor selection:

- **The entry bar was never checked against the stop.** A fill landing past its own stop survived a
  full bar. 93 NAS / 120 SPX trades.
- **Fills on the wrong side of their own stop were traded.** The live strategy file refuses those
  days outright and Oanda rejects the order, so live can never open them. The backtest opened 49 on
  NAS and ~60 on SPX, and they were the most profitable group in the dataset: **+£7,001 and +£6,242
  against total nets of £14,766 and £11,161. Roughly half of each strategy's backtested profit came
  from trades that cannot exist.**
- **The WIN/LOSS label came from which code branch fired, not from the P&L.** 40 of the 49 removed
  NAS trades were labelled LOSS while showing a profit.
- **The take-profit was anchored to a price 15 minutes before the fill**, while position sizing and R
  multiples used the fill. A configured 10R target was landing anywhere from 0.072R to 63.2R. This
  one ran the *opposite* way and had been suppressing results.

Corrected, on train+validation at live-matched sizing:

| | trades | win rate | PF | max DD | WF | verdict (bar: PF ≥ 1.25, DD ≤ 25%, WF ≥ 4/6) |
|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | **1.202** | 19.6% | 4/6 | fails PF by 0.048, passes DD and WF |
| `spx_orb` | 399 | 27.8% | **0.822** | 44.9% | 2/6 | fails all three |

`dow_orb` has never been run on the corrected engine, and its original figures came from a metrics
function whose R multiples never reconciled, so they are void rather than failed.

**Survivors: 0 from 80 tested.** `spx_orb` is dead. `nas_orb` is marginal rather than dead, but its
19.6% drawdown is partly sequence luck: the bootstrap 95th percentile is 41.0%, which is not
something to sit through on a £2,000 account.

The cost of this is that there is no clean in-sample data left: the holdout has been looked at twice
(once on the defective engine, once on the partly-corrected one) and train+validation has now driven
three engine revisions. **Nothing was changed to make a number look better.** No parameter touched,
no target adjusted, no risk raised. `target_r` 5 gives PF 1.06 and no target gives 1.10 against 10's
1.202, so re-picking 10 on this data would be exactly the overfitting the protocol exists to prevent.

The patches, with their test harnesses and what was deliberately *not* done, are in `patches/`. The
dated account of getting it wrong along the way, including three magnitude predictions that missed
and one bug reported that did not exist, is in `docs/DEVELOPMENT_LOG.md` and
`docs/APEXALGO_PROJECT_LOG.md` (Phase 16).

### The first honest campaign (13 September 2026)

Four more defects turned up before a campaign could run, and **three of the four were the previous
day's bugs surviving in code that had not been re-read**: the row-count split was still in the
walk-forward gate, and the day-clustering fix had reached the p-value function but not the bootstrap
or the deflated Sharpe, both of which erred permissive. A fifth problem was in the data rather than
the code: the backfilled zero-spread era in Oanda's index history is **eight weeks** (2012-01-03 to
2012-02-28), not the eight years recorded in September, and the earlier figure came from a
measurement that sampled 2000 candles per era and could not see a block that short.

Then the campaign. 730 configs across five instruments with measured execution costs, 72.5 minutes,
pooled across each instrument family, eleven gates:

| | |
|---|---|
| tested | 730 |
| died at `profit_factor` | 697 |
| **survivors** | **0** |
| median profit factor | 0.576 |
| best profit factor | 1.011 (bar is 1.25) |
| positive per-trade Sharpe | 1 of 718 |

Zero survivors proves nothing on its own — it is also what a broken engine produces, and what a
broken universe produces, and both had happened that same week. So each cost component was switched
off in turn. With spread, slippage and financing all zeroed, profit factors come back at
**1.004-1.070**, which is what a coin flip returns.

That says two things. The engine is clean, so the 730 results stand. And **there is no edge
underneath the costs either**: if execution cost were burying a real edge, the zero-cost figure
would be 1.3 or 1.5, not 1.0. Execution cost runs 30.6% of risk-per-trade on NAS100 M15 and 7.4% on
gold H1, which explains why the hourly configs beat the 15-minute ones throughout the results, but
gold H1 still cannot clear 1.0 on most entries. Cutting the drag on a strategy with no raw edge just
loses money more slowly.

**The holdout was not opened.** It remains at two looks, both from before the engine was corrected.

One number looked unexplained and was written up as such: `nas_orb`, the live strategy, measured PF
1.202 while the same family of opening-range breakouts in this campaign tops out at 0.707. **That
was an error, corrected the same evening.** The two figures were never comparable: the notebook that
produced 1.202 runs 2024-01-01 to 2026-06-01, and the campaign's training data is 2012-02-29 to
2021-12-31. No overlap at all. Pooling, parameters and position sizing were each ruled out
individually. It is period, and nothing more.

Two things fell out of checking it, both of which matter more than the number did.

**The held-back data is not clean.** The research package holds back everything from 2022 onward as
a one-shot final test. The notebooks that produced the original strategies ran on 2024-2026
exclusively, which is inside that window. So for the two instruments in question, the "untouched"
data has already been examined dozens of times, and the audit file that counts looks reads zero
because it was created afterwards. A split date chosen retrospectively does not create a clean
holdout.

**An execution cost measured today is wrong for a decade ago.** Slippage is modelled as a fixed
4 points. NAS100 traded near 2,700 in 2012 and near 14,600 in 2021, and the strategy's stop distance
grew with it, so that same 4 points was **46% of the risk taken in 2012 and 7% in 2021**. Cost as a
share of risk fell more than fivefold across the decade for reasons that have nothing to do with any
strategy, and profitability rose steadily in step with it. Re-testing with a cost scaled to price
removes about half that trend and leaves the other half unexplained.

That does not rescue anything: 1.202, and 2021's 1.083, both fail the 1.25 bar.

### And then the question underneath it (19 September 2026)

If execution cost as a share of risk fell from roughly 200% to 39% across the decade, then a
strategy with **no edge at all** would also improve, drifting upward toward the profit factor a coin
flip returns. So each half of the studied period was re-run with every cost switched off.

| half | profit factor, costs removed | 90% confidence interval |
|---|---|---|
| 2012-2016 | 1.059 | 0.911 to 1.221 |
| 2017-2021 | 1.066 | 0.929 to 1.216 |

Both contain 1.0. **With costs removed the profit factor moves by 0.007 across ten years, while the
real-cost figure moves by 0.288.**

There is no edge, and there never was. The decade of apparent improvement was the cost drag
shrinking, and the live strategy's 1.202 is a coin flip surfacing rather than an edge emerging.

That also settles the cost model: it was built, pre-registered, and closed as **not correctable with
the available data**, which the pre-registration had listed in advance as a permitted outcome. The
measurable half of slippage turned out to be negligible, and a better cost model cannot manufacture
an edge that was never there.

The only instrument showing anything before costs is gold, at 1.197 in its later half. Four such
intervals were computed at 90% confidence, so seeing one exclude 1.0 by chance is a 34% event. It is
recorded as a direction for a future test, not as a finding.

### The space is empty (19 September 2026)

A seventh strategy family was added, supply and demand: a price consolidation followed by a sharp
move away, traded when price returns to it. It was chosen because its stop sits beyond the edge of
the zone, which should make it wider, and a wider stop means execution cost is a smaller share of
what is risked. That was the binding constraint the previous campaign identified.

The stop turned out not to be wider, which the code predicted before the run, so the parameter
controlling it was made something the campaign tested rather than something the design assumed.

**The campaign then said something more useful than its own result.** Adding the new family grew the
search space by 30%, from 730 configurations to 950. The best profit factor found across the whole
space did not move at all: 1.011, the identical configuration as before. The median moved from 0.576
to 0.577. Per-trade Sharpe remained positive on exactly one configuration out of 938.

**When a search space grows by a third and the best thing in it does not move, the space is empty.**

That also corrects the earlier reading that execution cost was the obstacle. Gold at hourly
resolution pays only 7.4% of its risk per trade in costs and still produces nothing, and with every
cost removed everything tested sits at the profit factor a coin flip returns.

Seven strategy families, five filters, three exits, two timeframes, five instruments, fourteen
years, 1,081 counted hypotheses, zero survivors. The conclusion consistent with all of it is the
ordinary one: **simple technical signals on highly liquid index CFDs at fifteen-minute and hourly
resolution are efficiently priced.**

What was built here is the ability to establish that, honestly, and to know the difference between
a strategy that does not work and a measurement that is broken. Both were present at the start.

### Four approaches, all empty (20 September 2026)

The natural objection to all of the above is that profitable traders plainly exist, so something
must work. Rather than argue with that, two further approaches were tested, chosen specifically
because they change something structural rather than adding complexity to what had already failed.

**Ranking instead of timing.** Instead of asking whether to be long one index right now, rank thirty
instruments across stock indices, metals, energy, agriculture and currencies by their strength
relative to each other, hold the strongest, short the weakest, and rebalance monthly on daily data.
This is cross-sectional momentum, one of a handful of effects with decades of independent academic
support. Result: a Sharpe ratio of -0.125, indistinguishable from zero. Nineteen of the thirty
instruments turned out to carry years of fabricated early history, caught and removed per
instrument before the test ran.

**Switching strategies by market condition.** A trader who uses different strategies depending on
how the market is behaving could have a real edge that averages out to nothing overall, profitable
in calm markets and losing in volatile ones. So every strategy was re-measured separately in each
combination of calm or volatile and rising or falling. Result: in no combination, on either
instrument, does any strategy beat what pure noise produces in the same conditions.

That last test took four attempts to build correctly, and **every broken version reported a
discovery.** Comparing against a profit factor of 1.0 found edges in pure random data, because
sizing stops from volatility while also sorting trades by volatility inflates the result on its own.
A replacement comparison built from reshuffled real data accidentally added a small price gap
between every bar, which made the noise look so bad that the real data beat it everywhere. A
statistical threshold was too loose for the sample size. And the corrected version was not delivered
to the machine running it, so two further runs quietly used the broken one.

| approach | result |
|---|---|
| technical signals, fifteen-minute and hourly | profit factor 1.0 with all costs removed |
| supply and demand zones | no improvement; best result in the whole space unchanged |
| ranking thirty instruments, daily | Sharpe -0.125, indistinguishable from zero |
| switching strategies by market condition | nothing beats noise in any condition |

**This does not show that profitable trading is impossible.** It shows that mechanical rules applied
to price charts, on these instruments, at these timeframes, with a small account, contain nothing
this data can detect. What profitable traders more plausibly have is information that never appears
on a chart, such as order flow and market depth; capital that opens different instruments and
structures; faster or cheaper execution; or luck that neither they nor anyone watching can tell apart
from skill over a few hundred trades. Retail CFD providers are required to publish the share of
their clients' accounts that lose money, and it is typically 70 to 80%.

### Looking outside the chart (3 October 2026)

If the edges that exist live in information a price chart cannot show, the next thing to test is
exactly that information. The first candidate was positioning: the US regulator publishes, every
week, what large speculators are holding in each futures market.

That data has a trap built into it. Positions are measured on a Tuesday and published on the Friday,
and a strategy that uses the number on the Tuesday is trading on something nobody could have known
yet. To show how dangerous that is, the system was tested on invented data where the number
deliberately leaked the next few days' prices: the cheat scored a profit factor of 2.23, effectively
identical to a genuinely predictive signal planted the same way at 2.23. **By results alone, a leak
and a real edge look the same.** So the system now refuses to use any outside data unless it states
when that data was actually published, and checks whether an apparent edge vanishes the moment the
data is delayed, which is what a leak does and a real signal does not.

The test itself was written down and committed before any result existed. It found nothing on the
Nasdaq, the S&P 500 or gold. The Nasdaq came closest, close enough to tempt, and it was closed
exactly as the written rule said, because "nearly significant" on one of three markets is what luck
looks like.

### A first pass, read strictly (5 October 2026)

Crypto perpetual futures, contracts that never expire, use a mechanism called funding: every eight
hours, whichever side is more crowded pays the other. When far more traders want to be long than
short, longs pay shorts. That payment is public, and it is information that never appears on a
price chart.

The test, written down and committed before any result existed, asked whether unusually high
funding predicts the next eight hours. On Bitcoin and Ethereum it did: when longs were paying
heavily, the following period tended to be weaker. It held when the data was delayed, showed none
of the signs of a timing leak, and survived a further check that it was not simply the market
reversing its last move, a check written down before it ran.

**It is the first idea in this project to pass a pre-registered test, and it is still more likely
to be noise than an edge.** The effect is barely above what the test could detect. Bitcoin and
Ethereum move together, so two passes are closer to one. It was the sixth idea tested this way, and
with that many attempts, one passing by luck alone is close to a coin flip. And the advantage is
about the same size as the cost of trading it.

Most of the work, and most of the ways it could still fail, are ahead: turning it into a trading
rule and charging it real costs, testing it year by year, and then one look at nearly three years
of data that has deliberately not even been downloaded yet.

### The first pass closes (9 October 2026)

The funding idea was taken the rest of the way, with every rule written down before its result.
Trading costs were measured from the exchange's own records rather than guessed: almost all of the
cost is the exchange fee. Then it was turned into a simple trading rule, short when funding is
unusually high and long when unusually low, and charged those fees plus every funding payment.

On Bitcoin it made money: a profit factor of 1.31 over 176 trades across four years. On Ethereum it
lost, and Ethereum closed. So Bitcoin went on to the hardest check, the one every idea in this
project faces: given over a thousand ideas tried, is this result better than the best of a thousand
coin flips? It was not. The check scored 0.018 against a pass mark of 0.95, close to the figure
predicted in writing before it ran. Most of the profit came from a handful of large trades.

**So the first idea ever to pass a screen here closed at the next serious test, and the nearly
three years of data held back to judge it were never downloaded.** That does not prove funding carries no
information; it shows this much data cannot separate it from luck. Even a pass would not have been
usable: UK rules bar retail customers from crypto derivatives.

What it leaves is an honest constraint. After 1,148 ideas, anything new has to be much stronger, or
trade far more often, to stand out from chance. That is the cost of having looked so hard, and it is
not waived for a new kind of data. The live strategy runs on to 60 trades, and no new research starts
without a free data source that is genuinely different and tradeable from here.

### The 30-trade verdict (5 October 2026)

The one live strategy reached 30 trades with a net profit of 78 pence on a GBP 2,000 practice account,
a profit factor of 1.0035. The rule, written weeks earlier, said that anything between 1.00 and 1.25
earns one extension to 60 trades. The 30th trade decided which side of 1.00 it landed on, by about
80 pence.

There were two ways to cheat. One was to call it a pass; it is not, because a profit factor of
1.0035 over 30 trades is indistinguishable from no edge at all, which is what the research had
already measured for this strategy. The other was to stop it anyway because it is "basically 1.00",
which sounds prudent and is still a rule being renegotiated after the fact. It extends, as written.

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
settings. Both strategies still cleared the survivor bar *at the time* (superseded: see "The engine
was wrong" above). The notable change was NAS's profit factor falling from 2.25 to 1.70, not
scaling, but compounding: sizing off running equity means position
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
honest conclusion is that this survivor may not be sizeable on a retail-sized account. Its
validation is in any case void as of September 2026.

