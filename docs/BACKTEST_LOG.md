# ApexAlgo — Backtest Log

The complete, auditable record of every strategy batch tested through the honest backtest
engine. Each row points at a notebook whose saved outputs reproduce the result. This table is
the denominator: it shows everything tested, not just what survived, which is what keeps the
research honest and not a fishing exercise.

## Survivor bar (applied identically to every strategy)
Profit factor >= 1.25, max drawdown <= 25%, walk-forward >= 4/6 windows positive, then a
locked holdout (out-of-sample data looked at exactly once). Samples under ~30 trades are
rejected as statistically meaningless regardless of their numbers.

## Engine principles
Real Oanda bid/ask data (not mid prices), correct-side fills, stop slippage, overnight
financing. Train (50%) / validation (25%) / holdout (25%) split. Parameter grids are small and
used to check robustness, never to pick the best-looking variant.

## Batches

| # | Date | Batch | Instruments | Tested | Survivors | Notebook (with saved results) |
|---|------|-------|-------------|--------|-----------|-------------------------------|
| 1 | Jun 2026 | Original strategy suite (index/FX/gold ORB, mean-reversion, trend) | XAU, NAS, SPX, EUR | 13 | 2: `nas_orb`, `spx_orb` | apexalgo_strategy_suite.ipynb |
| 2 | Jun 2026 | Second suite (IBS, gaps, time-series momentum, seasonality) | NAS, SPX, XAU, EUR | 12 | 0 | apexalgo_strategy_suite_v2.ipynb |
| 3 | Jun 2026 | IBS / TSMOM on deep 2015+ history | SPX, NAS, others | 10 | 0 | ibs_tsmom_deep_retest.ipynb |
| 4 | Jun 2026 | "Trade With Pat" commercial model (box breakout, retest, supply/demand, EMA, low-RR) | NAS, SPX | 12 | 0 | twp_orb_variations.ipynb |
| 5 | Jun 2026 | Regime-aware custom (dollar>gold lead-lag, vol-fade, turn-of-month, gap-continuation, vol-scaled ORB) | XAU, NAS, SPX, EUR | 9 | 0 | apexalgo_custom_strategies.ipynb |
| 6 | Jun 2026 | Momentum, multi-instrument (London ORB, prior-day break, acceleration, pullback-in-trend) | NAS, SPX, XAU, EUR | 16 | 0 | apexalgo_momentum_batch.ipynb |
| 7 | Jun 2026 | US-index NY-open expansion (US30, US2000 + volume filter) | NAS, SPX, US30, US2000 | 8 | 0 at 1% risk (re-sized in batch 8) | apexalgo_us_index_batch.ipynb |
| 8 | Jun 2026 | US-open risk sweep (Dow/Russell/SPX across risk + target) | US30, SPX, US2000 | re-sizing of batch 7 | 1: `dow_orb` (rr5, 0.25% risk, low-confidence) | apexalgo_us_risk_sweep.ipynb |
| 9 | Sep 2026 | **Engine correction re-test.** Batches 1-8 ran on an engine with four defects, all predating survivor selection. Batch 1 re-run on the corrected engine v3. | NAS, SPX | 13 re-run | **0** | apexalgo_strategy_suite_v3.ipynb |

Casper Gold ORB honest retest (retired the strategy): casper_backtest_engine.ipynb

## Running total

**Strategies tested: 80** (across 8 batches). **Re-tested on the corrected engine: 13** (batch 9).
**Survivors: 0**

On the corrected engine v3 neither of the two high-confidence survivors clears the bar, and
`dow_orb` has not been re-tested at all. Full detail in "Engine correction and re-test" below.

| | trades | win rate | PF | max DD | MC dd95 | worst streak | WF | verdict |
|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | 1.202 | 19.6% | 41.0% | 11 | 4/6 | **FAIL** on PF (bar 1.25); DD and WF pass |
| `spx_orb` | 399 | 27.8% | 0.822 | 44.9% | 79.2% | 18 | 2/6 | **FAIL** on all three |

Train+validation, live-matched sizing. `dow_orb`'s batch-8 figures came from the same defective
engine family *and* from a `metrics()` function whose R multiples never reconciled (PF 3.10 at a
9.9% win rate implies wins 28x losses, impossible against a 5R target). **They are void.**

The pre-correction survivor count was 3 from 80, a ~4% survival rate. The corrected count is 0.
The structural read is unchanged. The US cash-session open is the only thing that has ever looked
like an edge, and nothing else (momentum, mean-reversion, cross-market, seasonality) has survived.
But on a correct engine the opening-range breakout does not clear the bar either.

## Survivor detail — measured holdout figures

> **SUPERSEDED (12 September 2026).** Every figure in this section was produced by an engine with
> four defects, all of which predate survivor selection. The corrected figures are in "Engine
> correction and re-test" below. This section is kept because the reasoning it settled (that wins
> are mostly session-close exits, not 10R target hits, and that losing runs of 11-13 are normal)
> still holds and led directly to finding Bugs 6 and 9. The profit factors do not hold.

Read directly off the locked holdout cell of the named notebooks. `avg win`, `avg loss` and
`worst losing streak` were added on 3 August 2026 by patching `stats_row` (`stats_row_patch.py`)
and re-running; every pre-existing metric came back identical, confirming the patch was
non-destructive. R = the risk budget the holdout was run at.

| strategy | notebook | trades | win rate | PF | max DD | avg win | avg loss | expectancy | worst losing streak |
|---|---|---|---|---|---|---|---|---|---|
| `nas_orb` | strategy_suite | 155 | 36.8% | 2.25 | 9.6% | 2.73R | 0.70R | +0.56R/trade | 13 |
| `spx_orb` | strategy_suite | 154 | 35.1% | 1.41 | 19.4% | 1.78R | 0.68R | +0.18R/trade | 11 |
| `dow_orb` | us_risk_sweep | 101 | 9.9% | 3.10 | 3.9% | — | — | — | — |

Things these numbers settle:

- **The 10R target is a rare tail, not the typical win.** Average wins are 2.73R and 1.78R, so
  most winners are partial exits at the New York session close rather than target hits. Any
  reasoning that assumes wins are full 10R events is wrong — including any attempt to infer a
  win rate from profit factor alone, which was done elsewhere in this project and produced an
  estimate less than half the true value.
- **A losing run of 11-13 trades is normal for these strategies.** The holdout itself produced an
  11-loss run on SPX and 13 on NAS. A live losing streak shorter than that is not evidence of a
  fault and is not grounds to change any parameter.
- **Losing trades average ~0.68R, not a full 1R**, because many losers are closed at the session
  close before reaching the stop. This became the independent confirmation of a live execution bug
  (see `APEXALGO_PROJECT_LOG.md`, Bug 6): live losses were averaging 0.98R, about 45% larger than
  the backtest's, because the session-close exit was silently failing.
- **SPX's edge is thin.** +0.18R per trade leaves little margin for wider spreads or worse fills.
  NAS at +0.56R is the more robust of the two. Relevant to any change of broker or instrument.

`dow_orb`'s avg win/loss and streak are not filled in: the batch-8 notebook uses its own
`metrics()` function rather than `stats_row`, so the patch does not drop in. Its 101 trades at a
9.9% win rate remain the reason it is flagged low-confidence.

## Live-matched re-run (4 August 2026)

> **SUPERSEDED (12 September 2026):** defective engine, see "Engine correction and re-test".

The figures above were produced at a flat £200 risk per trade (2% of a £10k baseline) with a
0.1-unit floor. The live runner sizes off a percentage of *running* equity, so the holdout was
re-run once with `simulate(..., risk_pct=..., min_units=0.01)` to match. `simulate` was verified to
reproduce its previous output exactly when left at old defaults, so nothing above is invalidated.

| strategy | trades | win rate | PF | max DD | avg win | avg loss | streak | MC dd95 | return |
|---|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 155 | 36.8% | 1.70 | 11.3% | £268.11 | £91.51 | 13 | 37.9% | +63.1% |
<!-- PF figures in this table assume no margin constraint; see "Margin model added" below -->
| `spx_orb` | 154 | 35.1% | 1.40 | 17.0% | £241.79 | £93.22 | 11 | 33.4% | +37.3% |

**Both still clear the survivor bar.** What moved and why:
- Trade counts, win rates and losing streaks are **unchanged**. The minimum-size gate was never
  binding in the backtest at either floor — it took every signal. The trade-selection gap was
  entirely on the live side, where whole-unit sizing discarded wide-stop setups.
- NAS's PF fell 2.25 → 1.70. Not scaling (PF is a ratio) but **compounding**: sizing off running
  equity means position size grows after a winning run, so where losses land in the sequence
  matters. Its win/loss ratio fell 3.88 → 2.93. Flat-£200 sizing was hiding that sequence risk.
  SPX barely moved (1.41 → 1.40) as it compounds far less.
- Every risk measure improved, as expected at 0.75-1% risk rather than 2%.

Since risk is a fraction of equity and no trades are filtered, these percentage returns carry to a
£2,000 account unchanged. **These are the figures to judge the live forward test against.**

### Exit-type breakdown (9 September 2026) — train+validation, live-matched sizing

> **PARTLY SUPERSEDED (12 September 2026).** The trade counts and R figures here are pre-correction.
> The *conclusion* survived the correction: exit mix, stops and average loss all match live, and
> the gap is session-close win size. The explanation did not. The gap turned out to
> be the backtest's mean sitting in a tail, not a live deficit. See below.

Added via `patches/exit_type_patch.py` to make live and backtest exits comparable.

| | n | STOP | TARGET | CLOSE |
|---|---|---|---|---|
| `nas_orb` | 465 | 279 (60%) −0.985R | 14 (3.0%) +10.12R | 172 (37%) **+1.841R**, wins +2.319R |
| `spx_orb` | 459 | 317 (69%) −0.963R | 13 (2.8%) +4.54R | 129 (28%) **+3.713R**, wins +4.204R |

Overall: nas win rate 41.1%, avg win 2.59R, avg loss −1.13R. spx 37.9%, +3.31R, −1.21R.

**The session-close bucket carries the entire edge.** Targets are hit on only ~3% of trades, so a
live sample of 38 with zero targets is unremarkable.

Live at n=38 for comparison: 55% stop / 45% close / 0% target, stop exits −1.02R, average loss
−0.90R, **session-close wins +1.26R from 11 samples**. Exit mix, stops and losses all match; the
gap is entirely the size of session-close wins.

### Live comparison, clean count (1 September 2026, n=21)

| metric | live (n=21) | backtest |
|---|---|---|
| win rate | 23.8% | 35-37% |
| avg win | **+1.37R** | 1.78R (spx) / 2.73R (nas) |
| avg loss | −0.85R | −0.68 to −0.70R |
| profit factor | 0.55 | 1.39 / 1.59 |

Net −£95.61. The win rate is a ~14% outcome at the benchmark rate, so the losing run is within
what variance produces. **The average win is the number to watch**: 1.10R (pre-fix n=26), 1.37R
(n=12) and 1.37R (n=21), a shortfall that has now survived three samples and two bug fixes. A
streak is variance; a persistent gap in win size is a bias. To be investigated at n=30 if unchanged.

### Live comparison at the 26-trade review (20 August 2026)

| metric | live (n=26) | backtest |
|---|---|---|
| win rate | 30.8% (8/26) | 35-37% |
| avg win | **+1.10R** | 1.78R (SPX) / 2.73R (NAS) |
| avg loss | −0.74R | 0.68-0.70R |
| win/loss ratio | **1.48x** | 2.6-3.9x |
| targets hit | **0 of 26** | — |
| pooled profit factor | 0.93 | 1.40-1.70 |

Win rate and average loss tracked; the average win did not, and no trade reached target. That
signature led to **Bug 9**: the live runner skipped any setup with a stop under 0.1% of price, a
filter the backtest never had. Re-running train+validation with the filter applied reproduced the
live shape:

| | no filter | 0.1% filter |
|---|---|---|
| `nas_orb` PF / avg win | 1.83 / £374.71 | 1.43 / £180.39 |
| `spx_orb` PF / avg win | 1.51 / £456.39 | **1.13** / £201.02 |

SPX at 1.13 fails the 1.25 survivor bar — the filter turned a survivor into a non-survivor. Note it
*raised* win rate (27.9%→34.4%) and cut NAS's drawdown while destroying profitability, which is the
clearest example in this project of why win rate is meaningless without profit factor.

The filter was disabled on 20 August. The live count restarts from a clean boundary set on
**23 August 2026**; the 26 trades are archived (with transaction dumps taken straight from the
broker) as a record of what the filtered variant produced, not as a test of the strategy.

**The fix was demonstrated on 28 August 2026**: an SPX opening range of 2.7 points (0.035% of
price) traded, where the old code would have skipped it.

### Margin model added (28 August 2026)

The engine had **no margin model**, so it assumed the risk-based position size is always affordable.
Live it is not: a £2,000 account cannot fund the size a very tight stop implies, and `runner.py`
correctly caps it. `simulate` was given `margin_rate` / `margin_safety` (default 0, so prior results
reproduce identically) and re-run on **train+validation only** — the holdout was not re-opened.

| | `nas_orb` no margin | with margin | `spx_orb` no margin | with margin |
|---|---|---|---|---|
| profit factor | 1.83 | **1.59** | 1.51 | **1.39** |
| avg win | £374.71 | £255.85 | £456.39 | £311.00 |
| total P&L | £26,362 | £14,766 | £19,799 | £11,161 |
| max drawdown | 23.0% | 16.9% | 27.9% | 23.6% |
| trades capped | 0 | 48 (10%) | 0 | **116 (25%)** |

Both still clear the survivor bar. Margin binds when
`stop < risk_pct × GBPUSD × price × margin_rate / safety`, and **equity cancels**, so it is a fixed
point distance at any account size (~6.9 pts spx, ~19.9 nas, ~12.0 dow).

**The benchmark for judging live results is therefore NAS PF 1.59 / SPX 1.39**, not the 1.70 / 1.40
recorded above. *(Superseded 12 September 2026: 1.59 / 1.39 were also produced by the defective
engine. The corrected benchmark is NAS 1.202 / SPX 0.822.)* Those earlier figures assumed margin a £2,000 account does not have. Note also that
profit factor falls only 8-13% while total P&L falls 44%: the edge survives, far less of it is
captured.

## Engine correction and re-test (11-12 September 2026)

Four defects were found in `simulate`. All four predate survivor selection, so every result in
batches 1-8 is affected. Patches and test harnesses are in `patches/entry_bar_stop_patch.py` and
`patches/tp_at_fill_patch.py`; the re-run is `notebooks/apexalgo_strategy_suite_v3.ipynb`.

The investigation started as the win-size follow-up committed to at n=30, and the first step was
the one that had been deferred: measure the actual distribution of backtest session-close wins
instead of assuming its shape.

| | close-win mean | close-win median | top 10% share of total R | mean excl. top 10% |
|---|---|---|---|---|
| `nas_orb` | 1.749R | **1.206R** | 31.0% | 1.340R |
| `spx_orb` | 1.859R | **1.453R** | 31.8% | 1.416R |

Live's session-close wins averaged 1.26R from 11 samples. **That is the backtest median.** Both
distributions are right-skewed, so their means sit in the tail, and four consecutive small samples
of a tail-driven population look exactly like a structural ratio without being one. Those four
samples also overlapped in time and partly in trades, so they were never four independent
confirmations. **There was no live-side win-size deficit.** The pre-correction figures the live
numbers were being judged against were the problem.

Then the tail turned out to be partly manufactured. The largest pre-correction spx close-win printed
138R against a 10R target, on a trade whose stop was 0.3 points *above* its own long entry.

**Bug 11a, the entry bar was never tested against the stop.** The position was created at the
bottom of the loop body for bar *i* while the exit block only ran from bar *i+1*, so the high/low of
the bar a trade actually filled on was never checked. 93 nas and 120 spx trades affected. These had
been surviving a full bar before their stop could fire.

**Bug 11b, fills on the wrong side of their own stop were traded.** Entry is the next bar's open;
when price reverses between signal and fill, that open can sit past the range edge the stop is on,
giving a long whose stop is above its fill. `apexalgo/strategies/orb.py` refuses the day outright in
that case (`bad geometry (long rpu<=0)`), and Oanda rejects an order whose stop-loss is on the wrong
side anyway, so **live can never open these.** The backtest opened 49 on nas and 60-64 on spx, and
they were the most profitable cohort in the dataset: **+£7,001 and +£6,242 against total nets of
£14,766 and £11,161, so roughly half of each strategy's entire backtested profit.**

**Bug 11c, `result` was set by which branch fired, not by the P&L.** The stop branch hardcoded
`result="LOSS"`, so 40 of the 49 removed nas trades carried a LOSS label alongside a positive
`pnl_gbp`. Any metric grouping on `result` was wrong; PF calculations reading `pnl_gbp` were not.

**Bug 12, the take-profit was anchored to the wrong price.** `strat_ny_orb` built `tp` from the
09:45 bar's *open*, while the engine filled at the next bar's open and measured `rpu` from that
fill. A configured 10R target therefore landed anywhere from 0.072R to 63.2R, mean 4.44R on nas.
`orb.py` measures `rpu` and `tp` from the same execution price. **This defect ran the opposite way
to Bug 11: it suppressed results**, cashing winners out early. After the fix every TARGET exit
prints exactly 10.000R (std 0.0).

Effect on the two high-confidence survivors, train+validation, live-matched sizing:

| | PF v1 (defective) | PF v2 (Bug 11 fixed) | PF v3 (Bug 12 fixed) |
|---|---|---|---|
| `nas_orb` | 1.534 | 1.096 | **1.202** |
| `spx_orb` | 1.344 | 0.812 | **0.822** |

Corrected detail (engine v3, the figures to judge live against):

| | trades | win rate | PF | max DD | MC dd95 | avg win | avg loss | streak | net |
|---|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | 1.202 | 19.6% | 41.0% | 2.19R | −1.10R | 11 | +£4,641 |
| `spx_orb` | 399 | 27.8% | 0.822 | 44.9% | 79.2% | 2.23R | −1.20R | 18 | −£3,518 |

Corrected exit mix, against live at n=38 (55% stop / 45% close / 0% target):

| | STOP | TARGET | CLOSE |
|---|---|---|---|
| `nas_orb` | 237 (57.0%) −1.200R | 8 (1.9%) +10.000R | 171 (41.1%) +1.372R, wins +1.749R |
| `spx_orb` | 273 (68.4%) −1.244R | 5 (1.3%) +10.000R | 121 (30.3%) +1.588R, wins +1.859R |

Things this settles:

- **`spx_orb` is dead.** PF 0.822, 44.9% drawdown, 2/6 walk-forward windows. Dropping its top 3
  wins takes PF to 0.720.
- **`nas_orb` is marginal, not dead.** It misses the 1.25 PF bar by 0.048 and clears drawdown
  (19.6%) and walk-forward (4/6). But its realised 19.6% drawdown is partly sequence luck: the
  bootstrap 95th percentile is 41.0%, which a £2,000 account would not sit through. Dropping its
  top 3 wins takes PF to 1.087, top 5 to 1.019.
- **Use the MEDIAN, not the mean, when comparing small live samples.** Both close-win distributions
  are right-skewed. Comparing an 11-trade mean against a population mean that lives in the tail is
  what produced a year of false "win-size bias" readings.
- **The live −£129.24 over 38 trades at PF 0.56 no longer needs explaining** as variance or as a
  bug. It is what strategies that do not clear the bar on a correct engine do.
- **The holdout is spent.** It has been looked at twice, once on the defective engine and once on
  the partly-corrected one. A `raise RuntimeError` guard now sits at the top of the holdout cell so
  a Run All cannot burn a third look. Any further parameter work on this dataset is overfitting.
  `target_r` 5 gives PF 1.06 and `None` gives 1.10 against 10's 1.202, so 10 is already the best of
  three on this data and re-picking it is exactly the trap the protocol exists to prevent.

**Unresolved and recorded as such:** spx had 459 trades pre-correction and 64 rejected as
wrong-side, which should leave 395, but v3 reports 399. Four trades are unaccounted for. The
candidate explanation is positions that rode overnight on v1 and blocked the following day's signal,
now freed up by the earlier exits. **This has not been verified and is not to be written up as
fact.**

**Engine auditability.** `simulate` now reports `rejected_wrong_side`, `entry_bar_stops`,
`entry_bar_targets`, `skipped_tight` and `margin_capped` on every run, via `out.attrs` and the
`engine_attrs()` helper. Check them after every backtest. On the ORB strategies
`rejected_wrong_side` should be non-zero (49 nas / 64 spx); if it reads 0 the correction has not
loaded.

### The research package had the same defects (12 September 2026)

`apexalgo_research/` lifted its engine from the notebooks in August, so it inherited all four. Its
`results/results.parquet` and `dashboard.json` from 8 August are **void**, not stale, and were
deleted. The package was patched the same way, with `legacy_bugs=True` preserving exact parity with
the notebook engines so the historical record stays reproducible.

Two further defects were found in its statistics layer, neither of which exists in the notebooks:

- **The train/holdout split was a row-count fraction**, `int(len(df) * 0.75)`. Correct for one
  instrument and wrong for a pool: instruments have different amounts of history, so each one's
  boundary fell on a different calendar date. On the test fixture the old cut separated two
  instruments by eight months. It is a fixed date (`SPLIT_DATE`) now.
- **p-values assumed independent trades.** A t-test on pooled trades from four indices that all fire
  off the same 09:30 open treats one morning as four observations. On a fixture of 4 instruments x
  250 days the unclustered p-value was 0.0106 and the day-clustered one 0.1251, a factor of 11.8.
  The FDR gate was therefore being fed p-values an order of magnitude too small on every pooled
  config, which defeats the one gate in the system designed to stop mass testing manufacturing
  survivors.

Worth recording what the funnel's own positive control does on the corrected engine. The planted,
guaranteed, deliberately-inserted ORB edge still clears all ten gates, but its profit factor fell
from 2.538 / 3.06 / 3.588 to **1.654 / 1.789 / 1.800**. A real edge, known to exist because it was
put there on purpose, comes in at 1.8. `nas_orb` was claiming 1.59 on live market data.

## Notes on specific results worth remembering

- **The original gold ("Casper") strategy** showed a 52% win rate in its naive backtest. Under
  honest costs it was ~20% win rate, profit factor below 1. Retired, not sold.
- **The commercial "Trade With Pat" model (batch 4):** all 12 advertised variations lost money
  under honest costs. The marketed "74% win rate" came from very low reward-to-risk targets:
  many small wins erased by occasional large losses, profit factor below 1.
- **Vol-scaled ORB (batch 5)** was profitable-ish and even passed walk-forward (4/6) on one
  instrument, but was rejected on a 122% drawdown. Scaling the target to the opening-range size
  made the ride far more violent than the original fixed-target ORB. The existing validated
  version was the better build.
- **Momentum batch (batch 6):** all 16 dead. Best PF 0.81, drawdowns from 158% to 2271%.
  London-open ORB died on NAS and SPX, the same instruments where the NY-open ORB works, which
  proved the edge is specific to the US cash open and not session-opens in general.
- **The US-open edge generalises but only the Dow sizes well (batch 7-8).** NY-open ORB made
  money on all four US indices (Dow PF 1.74, Russell 1.20, SPX 1.19 at 1% risk), but all failed
  the 25% drawdown bar at full risk. A risk sweep showed only US30 (Dow) stays profitable and
  survivable when sized down: at 0.25% risk it held PF ~3 with sub-4% drawdown on the locked
  holdout, but on just 101 trades with a ~10% win rate. *(Those Dow figures are void as of
  12 September 2026: defective engine plus an unreconcilable metrics function.)* Russell and SPX only cleared the
  drawdown bar at 0.15% risk where returns were trivial (21-50% over ~2.5 years), so they were
  binned.
- **Recurring structural read:** these instruments trend/continue intraday at the US open and
  punish mean-reversion. Every reversion idea has died, often catastrophically. The only
  surviving edge is the opening-range breakout at the New York cash open.
- **Audit note (3 August 2026):** this log was checked against the notebooks' saved outputs and
  found accurate, including the batch 7-8 figures and the reasons Russell and SPX were binned at
  0.15% risk. Other project docs were not: `README.md`, `SYSTEM_OVERVIEW.md` and
  `APEXALGO_PROJECT_LOG.md` had been publishing holdout profit factors of 2.18 (NAS) and 1.58
  (SPX) for the two live survivors. Those figures belong to binned batch-8 variants — 1.58 is
  US2000 (Russell) at rr=10 / 0.15% risk, and 2.18 appears in no notebook at all (nearest is 2.17,
  SPX at rr=5 / 0.15%). The correct survivor figures are in the table above and all docs have been
  corrected. The lesson recorded elsewhere applies here too: read figures off the notebook, never
  transcribe them between documents.

## How to read / verify this log
Open any listed notebook. The code cells carry their saved outputs (league table, sensitivity,
walk-forward, survivor verdict), so the result in this table can be read directly from the file
and, if doubted, reproduced by re-running the notebook against the same data source.
