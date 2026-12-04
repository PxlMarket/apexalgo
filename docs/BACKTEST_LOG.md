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
| 8 | Jun 2026 | US-open risk sweep (Dow/Russell/SPX across risk + target) | US30, SPX, US2000 | **24** (3 instruments x 2 rr x 4 risk levels; recorded as "re-sizing of batch 7" with no count until 13 Sep 2026) | 1: `dow_orb` (rr5, 0.25% risk, low-confidence) | apexalgo_us_risk_sweep.ipynb |
| 9 | Sep 2026 | **Engine correction re-test.** Batches 1-8 ran on an engine with four defects, all predating survivor selection. Batch 1 re-run on the corrected engine v3. | NAS, SPX | 13 re-run | **0** | apexalgo_strategy_suite_v3.ipynb |
| 10 | 13 Sep 2026 | **First campaign on the corrected research package.** Pooled funnel, 11 gates, no parameter grid. `us_index` + `metals` only: the other 13 instruments have estimated rather than measured execution costs and are refused by `gate_costs_measured`. | NAS, SPX, US30, US2000, XAU | **730** | **0** | `apexalgo_research/`, `data_tag data@split=2022-01-01@d850cab9` |
| 11 | 19 Sep 2026 | **Supply and demand added, second campaign.** New `supply_demand` entry primitive: a base of `base_n` bars under `base_atr` x ATR, an impulse of `impulse_atr` x ATR away, entered on a return to the zone with the stop beyond its far edge. Added to test whether wider stops shrink cost as a fraction of risk, the binding constraint batch 10 found. | NAS, SPX, US30, US2000, XAU | **950** (220 new) | **0** | `apexalgo_research/`, `data_tag data@split=2022-01-01@d850cab9` |

Casper Gold ORB honest retest (retired the strategy): casper_backtest_engine.ipynb

## Running total

**Hypotheses tested: 1,148. Survivors of the full funnel: 0.** (One idea passed a pre-registered
SCREEN, funding rates on crypto perpetuals in Phase 3, and then closed at Step 4 on 9 October 2026
on the deflated Sharpe check; see below.) One authoritative figure, the one that feeds the
deflated-Sharpe bar; its derivation is directly below and in `PRIOR_TRIALS` in `discover.py`.

*(Until 24 September this line read "Strategies tested: 834", a count of configurations that
predated batch 11 and both of the 20 September axes, and sat directly above a figure of 1,132 that
contradicted it. Two numbers labelled as the total is how a record drifts, so there is now one.)*

**Cumulative hypothesis count feeding the deflated-Sharpe bar: 1,148** (188 counted outside the
funnel, which is 80 + 24 + 13 notebook-era, 4 pre-screens, 1 cross-sectional screen, 50 regime
cells, 6 COT evaluations, 6 funding evaluations and 4 funding-rule evaluations, plus 960 distinct
configs on record in `results.parquet`). Was 1,081 before 20 September, 1,132 before 3 October,
1,138 before the Phase 3 screen and 1,144 before the Phase 3 trading rule. Sensitivity
neighbours are deliberately excluded: they can only reject a config, never be selected as one, so
they carry no selection risk. **Pre-screens ARE counted**: each evaluated a config against this data
and each informed what got tested next, and a screen that changes what gets tested is a trial.

> The count is hash-set based, so re-running configs already on record adds nothing. An estimate of
> 1,811 was made before batch 11 ran by naively adding 950 to the existing total; the real figure is
> 1,081 because 730 of those 950 were already recorded. The idempotency is deliberate and was built
> on 13 September (Bug 16); the estimate simply forgot it.

> The figure "80 tested" appears throughout the earlier entries in this log and in the other docs.
> It was always batches 1-7 only. It is not wrong as a description of those batches, but it is not
> the project's trial count and never was. See batch 8 above.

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

> *Clarifying note added 18 September 2026: the n=21 figures below are ALL THREE STRATEGIES
> POOLED, as the `pooled profit factor` row states. They are not nas-orb alone. Nothing in
> this section is wrong; the header just does not say so, and a later reader took it as a
> single-strategy count. nas-orb alone had 11 trades at this point.*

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

> *Clarifying note added 18 September 2026: as above, n=26 is ALL THREE STRATEGIES POOLED.
> nas-orb alone had 11 trades on this date. Same clarification, same reason.*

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

*(The control now clears **eleven** gates: `costs_measured` was added on 13 September 2026. Its
figures are unchanged, and it still passes the stricter clustered versions of `bootstrap` and
`deflated_sharpe` described below.)*

## Four more defects, and the first honest campaign (13 September 2026)

Three of the four are the same mistake as something already fixed, sitting in a place that was not
checked. **A fix applied in one place is not the bug fixed.**

### Bug 13 — the walk-forward gate still split by row count

The 12 September fix corrected `load()` and `unlock_holdout()`. `gate_walk_forward` was not looked
at and still did `size = len(d) // (n + 1)` per instrument, then pooled window `w` across the
family. NAS100 starts 2012 and US2000 starts 2014, so their window 3 covered different years and
were being summed as though they were the same period. Measured on a fixture: the old cut put
window 3 at **2015-09-23 for the long instrument and 2018-09-25 for the short one**. Windows are
calendar spans now, and `wf_edges` is recorded on every result so the dates are visible.

### Bug 14 — the day-clustering fix reached only one of three places

`pval_from_trades` was clustered on 12 September. `bootstrap_pf` and `deflated_sharpe` take the same
pooled trades, make the same independence assumption, and were not touched. **Both erred permissive.**

Deflated Sharpe uses `n = len(pnl)` and `v = 1/n`. Four indices firing off one 09:30 open inflate
the observation count fourfold, which halves the noise bar and doubles the z-score simultaneously.
On a 1000-day x 4-instrument fixture, the *same* Sharpe:

| | n_obs | noise bar | DSR | gate 9 |
|---|---|---|---|---|
| unclustered | 4000 | 0.0531 | 1.0000 | **PASS** |
| clustered by day | 1000 | 0.1063 | 0.8296 | **FAIL** |

`bootstrap_pf` had the same shape and a smaller effect: `pf_p05` 0.921 resampling trades iid against
0.870 resampling whole day blocks. Both now take a `cluster` argument. The unclustered path is
bit-identical to the original across nine seed/size combinations, verified, so historical figures
stay reproducible.

`monte_carlo_dd_p95` has the same flaw. It is imported into `funnel.py` and never called, so it is
not gated and was left alone.

### Bug 15 — DATA_START was wrong by eight weeks, and sync could never repair it

`assert_real_quotes` fired on NAS100, SPX500 and US30 at 1.1% zero-spread after syncing from
2012-01-03. Scanning the **full files** rather than sampling:

```
first zero-spread bar   2012-01-03 11:00
last zero-spread bar    2012-02-28 21:00
2012: 15.7%             2013 onward: 0.00%
951 H1 bars and 3,683-3,684 M15 bars per instrument
median volume 55 on zero-spread bars vs 786 on real ones
```

Byte-identical boundaries across three separate instruments is a feed switchover, not
microstructure. **Real Oanda bid/ask history for the US index CFDs begins 2012-02-29.**

> **Supersedes the 12 September entry above**, which recorded the boundary as 2012 and described it
> as "eight years of zero-spread candles". It is eight weeks, for three instruments. US2000
> (2014-01-02) and XAU (2006-03-20) scan completely clean.

**The method is the lesson, not the date.** The 12 September measurement sampled 2000 candles per
era. An eight-week block inside a fourteen-year file is invisible to that, and per-era sampling is
exactly the kind of technique that gets reused without being re-examined. Scan the whole file.

Two isolated zero-spread M15 bars survive past the boundary, 2012-06-06 08:15 and 2012-09-20 07:15
UTC, both outside every cash session used here. Two bars in 341,000 is 0.0006%. **Deliberately left
in place:** stripping interior rows would break the bar sequence every rolling indicator depends on.

Moving `DATA_START` forward repaired nothing, because `sync()` only refetched when a cached file
started *later* than requested. The synthetic prefix survived every resync and the file failed the
quote check permanently. Confirmed by test before patching. `sync()` now trims a stale prefix, which
repaired all six affected files in seconds with no refetch.

### Bug 16 — `data_tag` was a constant, so the trial counter froze

`data_tag` was `f"{data_dir}@{sorted(frames)[0][1]}"`, which evaluates to the constant string
`data@H1`. `config_hash` could not see `SPLIT_DATE`, the date range, or which instruments loaded, so
a resync produced identical hashes, `drop_duplicates(keep="last")` overwrote the old rows, and the
cumulative trial count never moved. The arithmetic was `prior_rows + len(cfgs)`, which double-counts
the first rerun and then freezes. Now fingerprinted and hash-set based: idempotent on a rerun,
additive after a resync, verified across three runs.

### Also: `sync.py` could not do what the protocol told it to

`--start` defaulted to `2015-01-01` and there was **no `start=None` path at all**; an empty string
produced the literal `"T00:00:00Z"`. Following the written protocol would have silently discarded
2012-2014 for every index and 2006-2014 for gold. Now `--start auto`, the default.
`assert_real_quotes` also ran *before* `df.to_parquet`, so a failure discarded the fetched candles
and killed every instrument later in the loop. It writes first now and reports `SYNTHETIC`. This
earned itself back on the first real sync: six files failed the check and 2.28M bars survived.

### Data as synced, 13 September 2026

| instrument | gran | bars | verified real-quote start |
|---|---|---|---|
| NAS100_USD | M15 / H1 | 340,713 / 86,490 | 2012-02-29 |
| SPX500_USD | M15 / H1 | 338,798 / 86,485 | 2012-02-29 |
| US30_USD | M15 / H1 | 341,043 / 86,511 | 2012-02-29 |
| US2000_USD | M15 / H1 | 294,114 / 73,901 | 2014-01-02 |
| XAU_USD | M15 / H1 | 490,212 / 124,665 | 2006-03-20 |

2,262,932 bars. **In-session zero-spread is 0.00% on all five across all fifteen years.**

### The campaign

Decisions recorded *before* the run, which is what makes them mean anything:

- **`SPLIT_DATE` stays 2022-01-01.** Nothing had been run against it, so there was no result to fit
  it to. Roughly 10 years in and 4.7 out, about 32% held back. It keeps March 2020 inside the
  studied sample, which matters for a breakout strategy because a one-month volatility outlier in a
  one-shot holdout would dominate its PF. The strongest reason is the fourth: every alternative date
  requires reasoning about what the post-2022 data contains, and that is a soft look at the holdout.
- **`PRIOR_TRIALS = 117`**, counted honestly for the first time. See Running total above.
- **Guessed execution costs became a gate.** `gate_costs_measured` runs first and refuses any config
  whose pool contains an instrument without measured slippage and financing. This drops `eu_index`
  and `apac_index` (730 configs instead of 1460) and **defers DE30 and JP225**, which were meant to
  be the independent test of the ORB idea. Testing them on a guessed spread measures the guess.

```
730 configs, 72.5 minutes, data_tag data@split=2022-01-01@d850cab9

tested               730
costs_measured       730   (-0)
min_trades           708   (-22)
concentration        697   (-11)
sizeability          697   (-0)
profit_factor          0   (-697)
max_drawdown           0   (-0)
...every later gate    0   (-0)

SURVIVORS: 0
```

Gates 5 through 11 got **no exercise at all**. They are covered by `test_funnel_controls.py`, whose
planted edge passes all of them, so they work; this campaign says nothing about them either way.

**The holdout was not opened. `holdout_audit.jsonl` is untouched by this campaign.**

### The denominator, which is where the information is

740 rows on record (730 plus 10 from two smoke runs), 718 with a usable sample of >=100 trades.

| | min | p25 | median | p75 | max |
|---|---|---|---|---|---|
| profit factor | 0.169 | 0.462 | **0.576** | 0.667 | **1.011** |

`PF >= 1.25`: **0**. `PF >= 1.10`: **0**. `PF >= 1.00`: **1**. Per-trade Sharpe is **positive on 1
of 718**, median −0.205. By granularity, H1 median 0.634 against M15 0.525, and every one of the top
10 by PF is H1.

Caveat on any per-family reading: `metals` is XAU alone, so **365 of the 730 configs were
single-instrument evidence**, weaker than the pooled `us_index` half. `gate_sizeability` passes a
one-instrument family trivially because of `min(2, len(per))`.

### Why everything failed, measured rather than assumed

Median PF 0.576 with 717 of 718 negative Sharpes is too uniform and too bad to accept at face value.
A zero-edge strategy paying real costs should land near 0.90-0.98. Zero survivors is also what a
broken engine produces and what a broken universe produces, and both had already happened this week.

`cost_decomposition.py` re-runs one config per entry with each cost component switched off. The
`mid` column has zero spread, zero slippage and zero financing, so the strategy is judged on price
movement alone.

| | entry | full | no_slip | no_fin | **mid** |
|---|---|---|---|---|---|
| NAS100 M15 | session_orb | 0.479 | 0.852 | 0.481 | **1.020** |
| NAS100 M15 | donchian | 0.566 | 0.796 | 0.570 | **0.997** |
| NAS100 M15 | rsi_fade | 0.208 | 0.544 | 0.210 | **1.013** |
| NAS100 M15 | ibs | 0.198 | 0.519 | 0.200 | **1.008** |
| NAS100 H1 | donchian | 0.767 | 0.885 | 0.788 | **1.044** |
| NAS100 H1 | ema_cross | 0.765 | 0.907 | 0.782 | **1.085** |
| XAU H1 | donchian | 0.789 | 0.817 | 0.791 | **1.110** |
| XAU H1 | ema_cross | 0.833 | 0.871 | 0.837 | **1.183** |

Cost as a share of the risk taken: **NAS100 M15 30.6%, NAS100 H1 14.8%, XAU H1 7.4%.** That explains
the whole H1-beats-M15 pattern in the campaign.

**Two conclusions, and the second matters more than the first.**

1. **The engine is clean.** `mid` lands at 1.004 to 1.070, which is what a coin flip returns, so
   zero-cost strategies are not losing money on price movement. The 730 results stand.
2. **There is no edge underneath the costs either.** If execution cost were burying a real edge,
   `mid` would sit at 1.3 or 1.5 and `full` would be scraping 1.05. It does not. XAU H1 already pays
   only 7.4% and still cannot clear 1.0 on most entries. **Cutting a 30% drag to 7% on a strategy
   with no raw edge just loses money more slowly. Do not read "trade H1 instead" out of this.**

The only sign of raw predictive content anywhere in three runs is XAU H1 `donchian` at 1.110 and
`ema_cross` at 1.183 **pre-cost**. Both fail the 1.25 bar before paying a penny, and both are the
top of a ranking produced by looking, so neither is a candidate.

Method caveat: `total_cost_pct_of_R` is computed from one config's stop distances and is indicative
for that entry only. `rsi_fade` and `ibs` clearly run much tighter stops, given their trade counts
and their PF of ~0.2.

**Recorded because it nearly went the other way:** the first version of this decomposition returned
a confident "NOT COSTS, the campaign is void" verdict. The fixture was building bars with the high
below the open, which is an impossible candle. It was caught because a 169% cost-to-R ratio was
obviously nonsense. Rebuilt with a proper intrabar path, the answer reversed. **A diagnostic needs
its own sanity check as much as the thing it diagnoses.**

### The open question this campaign created

`nas_orb` measured PF **1.202** on corrected engine v3. In this campaign `session_orb` tops out at
**0.707** across a pooled family with a median of 0.559. The instrument sets differ, the date ranges
differ, and 1.202 was the survivor of a selection over 80 candidates while 0.707 is an unselected
maximum, so this is not a contradiction. But `nas_orb` is the only uncontaminated live evidence
source in the project and its number sits well outside the distribution its own family produces.
**The reason is not known.** It needs resolving before 25-30 live trades accumulate and get read as
meaningful.

> **CLOSED the same evening. See "The nas_orb gap, closed" below.** Calling it unexplained was an
> error: the two figures were never comparable, because the v3 notebook runs 2024-01-01 to
> 2026-06-01 and the campaign's train+validation is 2012-02-29 to 2021-12-31. Zero overlap. The
> date ranges should have been checked before the gap was written up as an open question.

## The nas_orb gap, closed (13 September 2026, evening)

**There was no gap.** The two numbers measure different decades.

| | window |
|---|---|
| v3 notebook train+validation (first 75% of rows) | 2024-01-01 to ~2025-11 |
| campaign train+validation | 2012-02-29 to 2021-12-31 |

`DATA_START = "2024-01-01T00:00:00Z"` and `DATA_END = "2026-06-01T00:00:00Z"` in both the v2 and v3
notebooks. No overlap with the campaign at all, so no contradiction and no engine defect implied.
**Writing it up as unexplained was a failure to check the date range before comparing.**

### A worse finding fell out of it: the research holdout is not clean

`SPLIT_DATE` is 2022-01-01, so everything from 2022 onward is holdout. **The entire v2 and v3
notebook dataset (2024-01 to 2026-06) sits inside it.** That covers all 13 strategies, the
sensitivity grids, the walk-forward, and batch 9's 13 re-runs.

The "two looks" recorded in these docs and in the notebook's own `RuntimeError` guard refers to the
**notebook's** internal holdout, the last 25% of its own range, roughly 2025-11 to 2026-06. That is
a different window from the research package's holdout.

`SPLIT_DATE` was chosen on 12 September, after all the notebook work, so nothing was violated at the
time. The consequence stands anyway: **for NAS100 and SPX500 opening-range breakouts, the research
holdout has already been mined dozens of times.** `holdout_audit.jsonl` reads zero looks and that
number is meaningless for those two instruments. Anything unlocked there is not out-of-sample.

### Attributing the rest of the difference (`nas_gap.py`)

Four things differ besides period. Each was run separately on NAS100 M15, 2012-2021,
train+validation only:

| variable | result |
|---|---|
| pooled `us_index` vs NAS100 alone | 0.593 pooled vs 0.494 alone. **Pooling HELPED.** Not the cause. |
| rr 3 / 5 / 10 / session_close | 0.479 / 0.499 / 0.494 / 0.480. Flat. **rr=10 is not special.** |
| flat £15 vs 0.75% compounding | 0.494 vs 0.401, but 867 trades vs 2225. **Not like for like:** on a losing series the equity shrinks, size falls under `min_units` and signals get skipped. |

So it is period, and specifically a **monotonic time trend** on the same config:

```
2012  0.515    2017  0.448
2013  0.290    2018  0.631
2014  0.355    2019  0.488
2015  0.436    2020  0.834
2016  0.323    2021  1.083
```

The notebook's 2024-25 figure of 1.202 sits exactly where that line points. The strategy has been
improving for a decade and only crosses 1.0 in 2021.

### Why the trend exists, and the answer is half one thing and half another (`cost_era.py`)

NAS100 went from ~2,664 to ~14,575 across the period, a 5.5x rise, and the ORB stop distance grew
6.2x with it. `STOP_SLIPPAGE` is **4.0 points, fixed**, measured from recent live fills. So:

| year | price | real spread | stop dist | cost as % of R | PF |
|---|---|---|---|---|---|
| 2012 | 2,664 | 1.000 | 8.7 | **57.5%** | 0.515 |
| 2015 | 4,440 | 0.800 | 14.8 | 32.4% | 0.436 |
| 2018 | 6,951 | 2.000 | 24.9 | 24.1% | 0.631 |
| 2021 | 14,575 | 1.700 | 53.9 | **10.6%** | 1.083 |

Cost as a share of risk fell **5.4x** across the decade. `corr(cost/R, PF) = -0.753`.

**At 2012's 8.7-point stop, the 4.0-point slippage constant alone is 46% of R.** That is not a
plausible description of 2012; it is a 2026 measurement applied to a different market.

Re-running each year with slippage held at a fixed *fraction of price* instead (2.74bp, anchored on
2021 so that year is unchanged by construction): **the PF trend retains 46% of its slope.**

So roughly half the decade trend was the fixed-points cost artefact and roughly half survives it.
**Neither explanation wins**, and that is the honest answer rather than a tidy one.

**A premise of mine was wrong and is recorded as such.** I predicted the real quoted spread would be
flat in points. It is not: it steps, ~0.8 to 2017, 2.0 from 2018, 1.7 from 2020. Those are discrete
changes in how Oanda quoted the instrument, which the proportional model does not capture either.

### What this does and does not license

- **It does NOT rescue `nas_orb`.** 1.083 in 2021 and 1.202 in 2024-25 both fail the 1.25 bar, and
  both come from the cheap-cost end of the period where the artefact is smallest.
- **It does NOT justify changing `STOP_SLIPPAGE`.** 4.0 is a measured constant from real fills.
  Replacing it with a price-proportional model on the strength of one diagnostic swaps a measurement
  for a guess, and the guess happens to improve the results, which is the direction to distrust most.
- **It DOES mean the campaign's 2012-2021 average is pessimistic by an unknown amount.** The early
  years are charged a cost measured in a different market. How much is not knowable from this work.
- **The surviving 46% is not evidence the market changed.** It is half a trend measured against a
  counterfactual cost model invented for the purpose, anchored on a single year, on an instrument
  whose real spread moves in steps the model ignores.

**New work this creates:** an era-aware execution cost model for decade-long backtests, built from
measured spread and slippage per era rather than inferred from profit factors. It would raise
early-year results, so it needs doing before it is needed rather than in service of a number.

## nas-orb: live position and the stopping rule (18 September 2026)

**The stopping rule is recorded here BEFORE the remaining trades are observed.** That is the only
thing that makes it worth anything. Arriving at 30 trades without a written rule means negotiating
with yourself once the answer is visible.

### Where it stands, as of 17 September 2026

```
nas-orb   NAS100_USD   account ...-006   risk 0.75%   baseline_equity 1947.06

trades        19            win rate     21%
total P&L     -GBP 67.82    gain         -3.48%
profit factor 0.62          expectancy   -GBP 3.57
avg win       +GBP 28.26    avg loss     -GBP 12.06
best          +GBP 49.14    worst        -GBP 18.39
max drawdown  4.30%         current streak  3 losses
longs won     4/13 (31%)    shorts won   0/6 (0%)
balance       GBP 1,879.25
```

Balance reconciles: `1947.06 - 67.82 = 1879.24` against a displayed 1879.25, one penny of rounding.
The `baseline_equity` of 1947.06 was set at the 21 August reset and carries the post-reset balance,
which is why it is not a round 2000.

### 19 trades cannot decide anything, and the arithmetic says so

Average win 28.26 against average loss 12.06 is a 2.34:1 ratio, so **the breakeven win rate is
29.9%**. Observed is 21%: four wins where 5.7 were expected.

```
P(4 or fewer wins in 19, if the true rate were 29.9%)  =  28.5%
P(0 wins in 6 shorts,    if the true rate were 29.9%)  =  11.9%
```

A 28.5% event is not evidence. The 0/6 on shorts looks alarming and is not: six trades cannot
distinguish a broken short side from ordinary luck. The project's own floor is ~30 trades, and that
floor exists precisely for a moment like this, when the numbers look bad and there is an urge to act.

### The rule

**At exactly 30 clean trades on the current configuration:**

| profit factor | action |
|---|---|
| **below 1.00** | **Stop and archive.** No extension, no discussion. |
| **1.00 to 1.25** | **One extension to 60 trades. Exactly one.** At 60, below 1.25 means stop. |
| **1.25 or above** | Continue, and it becomes a candidate for proper re-validation on the corrected engine, which it has never had. |

**Circuit breaker, at any trade count:** stop immediately if behaviour stops matching the backtest.
Order rejections, config drift, a risk gate failing, or the exit mix diverging from the backtest's
roughly 55% stop / 45% session close / 0% target. That is a "something is broken" test, not a
performance test, and it is independent of P&L.

**The thresholds above are fixed as of today and do not move.** The era-aware cost model (see the
outstanding items) may well raise nas-orb's BACKTESTED profit factor above 1.25. **That must not
change the live rule.** A benchmark that moves in whichever direction keeps a strategy alive is not
a benchmark.

**Win size is deliberately excluded from the rule.** The shortfall in average win was investigated
and closed on 12 September: there was never a live bias, the backtest mean was sitting in a tail.
Re-admitting it here would re-litigate a settled question.

### The framing that makes this easy

**nas-orb's backtest is PF 1.202 against a 1.25 bar. It failed.** It is live because it was selected
before the engine was corrected, not because it passed anything. The live test is therefore not
validating an edge; it is checking whether something that already failed its backtest does anything
surprising. Nothing about a pass at n=30 would make it a validated strategy.

## Which parts of the holdout are actually spent (18 September 2026)

`SPLIT_DATE` is 2022-01-01. The v2 and v3 notebooks ran 2024-01-01 to 2026-06-01, entirely inside
it, and **the live strategies were SELECTED on that window, not merely examined on it**.

But this burns part of the config space, not all of it. Mapping the 13 notebook strategies onto the
campaign's families and entry primitives:

| family | burned on 2024-2026 | still clean |
|---|---|---|
| `us_index` | `session_orb` (nas_orb, spx_orb). Also rsi2, tom and bb_squeeze, which are not campaign primitives but are still looks at that window. | `donchian`, `ema_cross`, `rsi_fade`, `ibs`, `gap` |
| `metals` (XAU alone) | `donchian`, `ema_cross`, `rsi_fade`, plus a London ORB | `session_orb`, `ibs`, `gap` |

The FX strategies in the notebook suite (EUR, GBP) are outside the campaign's instrument universe.

**Check any future holdout unlock against this table first.** An unlock for `session_orb` on
`us_index` is not out-of-sample evidence regardless of what `holdout_audit.jsonl` says, because that
file was created after the data had already been mined.

## The era-aware cost model: NOT CORRECTABLE, and it no longer matters (19 September 2026)

Pre-registered in `docs/COST_MODEL_PREREG.md` and committed before the first measurement was run.
**The outcome is the one that file listed as permitted: the era effect is real but not correctable
with the data available.** Two separate findings got it there, and the second makes the first moot.

### Finding 1: the measurable half of slippage is negligible

The design split slippage into a GAP component (stop at L, next bar opens beyond L, fill at the
open, fully measurable from candles at every era) and an EXECUTION component (filled worse despite
a smooth market, invisible in OHLC, assumed constant). `cost_gaps.py` measured the gap component:

| | NAS100 2012 | NAS100 2021 | XAU 2006 | XAU 2021 |
|---|---|---|---|---|
| price | 2,664 | 14,575 | 623 | 1,794 |
| median spread | 1.000 | 1.700 | 0.800 | 0.311 |
| gap p99 | 0.86 | 2.90 | 1.20 | 0.68 |
| session-open gap p90 | 0.50 | 0.80 | 0.00 | 0.00 |

**The 99th percentile gap is SMALLER than the 4.0 slippage constant in every single year, on both
instruments.** Gold's session-open gap is 0.00 across all sixteen years. These are continuously
traded CFDs; they barely gap. So the component the whole design rested on turns out to be almost
none of the cost, and the part that has to be assumed is nearly all of it.

### Finding 2: no parameterisation of the gap is stable

| parameterisation | 2012 | 2021 | ratio | coef. of variation |
|---|---|---|---|---|
| gap p99 in POINTS | 0.86 | 2.90 | 3.4x | 0.84 |
| gap p99 in BASIS POINTS | 3.23 | 1.99 | 0.6x | 0.43 |
| gap p99 / bar RANGE | 0.36 | 0.20 | 0.5x | **0.26** |

Range-relative is the most stable, which was the outcome predicted before the run. **It still halves
across the decade**, so it is not stable either.

### The pre-registered conditions, checked

- **Condition 1 (must be allowed to raise costs somewhere): FAILED.** A gap-based model lowers
  slippage in every year without exception, because the gap never reaches 4.0. That is precisely the
  fingerprint the condition exists to catch, and it fired on the first result.
- **Condition 2 (2026 end must reproduce the 4.0 constant within 25%): CANNOT BE EVALUATED.** The
  transaction dump yields **7** paired NAS100 stop fills: median adverse slippage 0.40, mean 9.50,
  p90 26.38, max 57.10. Real slippage is near zero most of the time and occasionally enormous, and
  4.0 sits between the median and the mean. Seven observations from a distribution that skewed
  cannot validate anything. The dump also predates the August reset and Bug 9.

**The era effect itself is real and largely NOT an artefact.** Spreads stayed roughly flat in points
while NAS100 quintupled and its bar range grew 6.2x, so cost genuinely shrank relative to the risk
taken, for reasons of market structure rather than modelling error. Cost as a share of risk falls
under every candidate model, and its correlation with yearly profit factor barely moves:

| slippage model | cost/R 2012 | cost/R 2021 | fall | corr with yearly PF |
|---|---|---|---|---|
| fixed 4.0 points | 208% | 39% | 5.4x | -0.745 |
| proportional to price | 72% | 39% | 1.9x | -0.697 |
| equal to measured gap p99 | 78% | 31% | 2.5x | -0.639 |

## Is the decade trend an edge emerging, or a coin flip surfacing? (19 September 2026)

If cost/R fell from roughly 200% to 39%, a **zero-edge** strategy would also improve, drifting up
toward its zero-cost profit factor of about 1.0. `edge_or_cost.py` runs each half of
train+validation with every cost removed, with a day-blocked bootstrap interval.

**NAS100 M15, session_orb/none/rr_session rr=10, halves split 2017-01-29:**

| half | costs | n | PF | 90% CI |
|---|---|---|---|---|
| early | full | 1,100 | 0.375 | [0.319, 0.442] |
| early | **zero** | 1,083 | **1.059** | **[0.911, 1.221]** |
| late | full | 1,125 | 0.663 | [0.574, 0.774] |
| late | **zero** | 1,122 | **1.066** | **[0.929, 1.216]** |

**Zero-cost profit factor moves by +0.007 across the decade while full-cost moves by +0.288.** Both
zero-cost intervals contain 1.0, which is what a coin flip returns.

**There is no edge, there never was, and the entire decade-long improvement is the cost drag
shrinking.** That closes the `nas_orb` question completely: its 1.202 on the 2024-25 window is not
an edge that emerged, it is a coin flip surfacing as costs fell relative to a rising index.

**It also makes the cost model moot for strategy selection.** A better cost model would change which
years look bad. It cannot manufacture an edge that was never there.

### XAU_USD M15, same config

| half | costs | n | PF | 90% CI |
|---|---|---|---|---|
| early | zero | 1,761 | 1.054 | [0.928, 1.178] |
| late | **zero** | 1,776 | **1.197** | **[1.070, 1.335]** |

The late half excludes 1.0. **Three reasons this is not evidence:** four intervals were computed
today (two instruments x two halves) at 90%, so under the null the chance of at least one excluding
1.0 is `1 - 0.9^4 = 34%`; the exclusion is marginal at a lower bound of 1.070; and full-cost PF is
0.585 against a 1.25 gate, so even taken at face value it is nowhere near a candidate.

It is consistent with the 13 September decomposition, where XAU H1 `donchian` and `ema_cross` showed
1.110 and 1.183 pre-cost while NAS100 showed nothing. **Recorded as a direction worth a future
campaign, explicitly not as a result.**

### What this test can and cannot do

- **CAN answer:** is there a signal at all. The zero-cost interval either contains 1.0 or it does not.
- **CANNOT answer:** did the signal change across the period. With ~1,100 trades per half the
  interval is about +/-0.22 wide, so halves only separate if they differ by roughly 0.45 in profit
  factor. **A fixture with a strong planted signal strengthening from 1.265 to 1.500 was still
  reported as overlapping.** The change line is reported, never concluded.

### Three design errors on the way, recorded because the pattern repeats

1. **The first version fitted a trend to ten yearly profit factors.** On a fixture built as a true
   null it reported "an edge emerged". Yearly PF from ~200 trades has a year-to-year sd of 0.27,
   the same size as the effect, so a slope fitted to ten such points reports whichever way the noise
   leans. Had it been run on real data first, it would have produced a finding.
2. **The fixture was wrong twice, the same way both times:** built to resemble NAS100 rather than to
   isolate the thing being tested. Giving it a 5.5x price rise made it trend, and **a sustained
   uptrend is a real edge for a breakout strategy**, so the "null" had an edge by construction. The
   correct null holds price flat and ramps volatility.
3. **The verdict logic compared NaNs.** Asking for `session_orb` at H1, where it is not defined,
   produced zero trades, and every NaN comparison being False sent the logic to its most confident
   branch. It printed "a signal is present" on no data. Both now guarded.

**A caveat that survives all of the above:** NAS100 rose 5.5x across the period. A long-biased
breakout on a strongly trending index earns some of that as beta, which is not an edge in any sense
that survives the index going sideways.

## Batch 11: supply and demand, and what an empty space looks like (19 September 2026)

**950 configs, 105.5 minutes, zero survivors.** 927 died at `profit_factor`; nothing reached gate 5.
Cumulative trial count 1,081.

### Why supply and demand was tested

Batch 10 found the binding constraint was cost as a fraction of risk: 30.6% on NAS100 M15 against
7.4% on XAU H1, with the difference being stop width. Supply and demand places its stop beyond the
far edge of a zone, which was expected to be structurally wider than an ATR stop.

**That expectation was wrong, and the code said so before the campaign ran.** The stop is roughly
the zone width, which is capped at `base_atr` x ATR. At `base_atr` 1.0 that is TIGHTER than
donchian's 1.5, not wider. `base_atr` was therefore made a tested variant (1.5 and 2.5) rather than
a default, so the cost-fraction claim was measured instead of assumed.

### The result

| entry | n | median PF | max PF |
|---|---|---|---|
| donchian | 110 | **0.725** | **1.011** |
| ema_cross | 110 | 0.657 | 0.955 |
| **supply_demand** | **220** | **0.580** | **0.935** |
| gap | 120 | 0.579 | 0.767 |
| session_orb | 70 | 0.559 | 0.707 |
| ibs | 110 | 0.508 | 0.756 |
| rsi_fade | 198 | 0.443 | 0.758 |

Supply and demand landed mid-pack, below `donchian` and `ema_cross`, and the wider-stop claim did
not materialise.

**The number that matters most is one that did not change.** Adding 220 configs, a 30% increase in
the search space, left the maximum at **1.011**, the same `donchian/lowvol/time_stop` config as
batch 10, and moved the median from 0.576 to **0.577**. Per-trade Sharpe is positive on **1 of 938**
configs, the same one.

**When a search space grows by 30% and the best result does not move at all, that is what an empty
space looks like.**

### Pre-screened first, and the screen was right

`edge_or_cost.py` was run on `supply_demand` before the campaign, on both instruments:

| instrument | half | zero-cost PF | 90% CI |
|---|---|---|---|
| NAS100 M15 | early | 1.023 | [0.758, 1.318] |
| NAS100 M15 | late | 0.862 | [0.638, 1.098] |
| XAU M15 | early | 1.116 | [0.929, 1.311] |
| XAU M15 | late | 0.960 | [0.760, 1.185] |

All four contain 1.0: a coin flip before a penny of cost. The campaign confirmed it across 220
configs. **The screen cost minutes and the campaign cost 105 minutes**, which is the argument for
screening first, but the campaign is what produced the recorded denominator.

Note the screen's power is weaker here than for `session_orb`: 438 and 444 trades per half against
1,100, so intervals are +/-0.28 wide. **It rules out a large edge, not a modest one.**

### Costs are NOT the binding constraint, which corrects batch 10's reading

Batch 10 concluded that cost as a fraction of risk was what killed everything. Batch 11 plus the
zero-cost measurements say otherwise: **XAU H1 pays only 7.4% of risk per trade and still produces
nothing.** At 7.4% a real edge would show. And with every cost removed, both instruments and both
strategy families sit at a profit factor of 1.0 with intervals containing it.

**There is no edge being eaten by costs. There is no edge.**

### What has now been tested

Seven entry primitives, five filters, three exits, two granularities, five instruments, fourteen
years, 1,081 counted hypotheses, zero survivors. The zero-cost measurement says the failures are not
a cost artefact and not an engine artefact.

The reading consistent with all of it: **simple technical signals on highly liquid index CFDs at
15-minute and hourly resolution are efficiently priced.** That is the mainstream finance answer and
this project's own data now supports it.

**The remaining untested directions are LOWER probability than the ones already tested, not higher.**
Cross-instrument lead-lag between NAS and SPX is the most competed-for signal that exists. A news
calendar filter conditions the same signals on different days. Richer context filters are more
filtering of the same signals. None of them changes the instrument set, the resolution, or the
holding period, which is where the evidence points.

## Four axes, all empty (20 September 2026)

After batch 11 the question was put directly: profitable traders exist, so what is stopping this
system from finding what they have? The honest answer required testing the routes that are
genuinely different from what had already failed, rather than more elaborate versions of it.

### Axis 3: cross-sectional momentum, daily bars (`xsec_screen.py`)

Everything before this was TIME-SERIES ("should I be long NAS100 now?") on INTRADAY bars. This
changes all three at once: CROSS-SECTIONAL ranking ("which of 30 instruments are strongest relative
to each other?"), DAILY bars with a MONTHLY rebalance, across FIVE asset classes. Cross-sectional
momentum is one of about four anomalies that have survived decades of out-of-sample scrutiny, with a
published Sharpe of roughly 0.3 to 0.6.

Thirty instruments synced at daily resolution via the new `sync.py --instruments`. **Nineteen of the
thirty carried backfilled synthetic history**, 2,000 to 2,500 daily bars each; the screen measured
each instrument's real-quote start from its own zero-spread share and trimmed accordingly.

| | Sharpe | 90% CI | ann. return | PF |
|---|---|---|---|---|
| zero cost | -0.125 | [-0.533, 0.288] | -2.5% | 0.906 |
| net of cost | -0.189 | [-0.598, 0.218] | -3.8% | 0.861 |

176 monthly rebalances, 2007-04 to 2021-11, median cross-section 28 instruments, median round-trip
cost **10.4 bp**, so the daily axis does collapse the cost problem (from ~30% of risk to ~1.25% a
year) but not to zero.

**Two limits, both measured before the result was read:**

- **Power.** A planted Sharpe of 0.30, the LOW end of the published range, returned an interval of
  [-0.122, 0.760] on a fixture and was not detected. With 176 months the smallest Sharpe this screen
  can separate from zero is about 0.43. **The lower half of the plausible range is below its
  resolution**, so this rules out a large momentum effect, not the effect.
- **The universe is lopsided in time.** Eighteen instruments begin in 2013 and only nine reach 2005,
  almost all FX. The first third of the sample is therefore a currency-momentum test with a
  cross-section of about nine, not a cross-asset one.

### Axis 4: regime switching between strategies (`regime_null.py`)

The question behind it: a discretionary trader switches strategies by market condition. Everything
measured so far was UNCONDITIONAL, and a strategy with a real edge in one regime and an equal
disadvantage in another averages to exactly the profit factor of 1.0 that was observed. So the
unconditional result does not rule regime dependence out, and it is the most plausible untested
idea, since volatility-regime dependence is a documented phenomenon.

Each of seven entries, costs zero, split into four mutually exclusive cells (ATR above or below its
rolling 500-bar median, close above or below EMA(200), matching `filt_high_vol`, `filt_low_vol` and
`filt_trend`), then **scored against a surrogate null rather than against 1.0**.

| | cells | largest absolute z | Bonferroni threshold | cells beating null |
|---|---|---|---|---|
| NAS100 M15 | 26 | 2.43 (rsi_fade lowvol/down) | 3.29 | **0** |
| XAU M15 | 24 | 2.71 (ema_cross lowvol/down) | 3.25 | **0** |

The spread of z-scores across all cells is centred near zero with a couple above 2, which is what
chance produces in that many looks. **No regime-dependent edge.** Regime switching has nothing to
switch between: allocating among strategies by condition can change variance and cost, but cannot
create expectancy that is not present in any of them.

One footnote, not acted on: on gold, 15 of 24 cells have positive z, mostly the mean-reversion
entries. Not significant, and the cells are not independent. It is the third separate time gold has
hinted at something pre-cost, so if another campaign is ever run, gold is where it goes.

**Power, measured:** a planted mean reversion at phi -0.35 in high volatility only scored z 2.20 on
120,000 bars and was MISSED. Scaled to these frames that effect would score about 3.0 on NAS
(marginal) and 3.9 on gold (detectable). **This rules out a large regime effect, clearly on gold and
marginally on NAS. A moderate one is not excluded.**

### It took four fixes to get a null worth trusting

This is recorded in full because every one of them produced a false finding before it was caught.

1. **Comparing against 1.0 was structurally wrong.** On a PURE RANDOM WALK the first version reported
   four cells surviving Bonferroni, reproducibly across seeds, all mean-reversion entries in high
   volatility, at profit factors of about 1.2. Entries size stops from ATR and regimes are
   classified from ATR; ATR mean-reverts, so a stop sized on elevated ATR is too wide for the calmer
   period that follows, fewer stops are hit, and profit factor rises with no directional edge.
   **Conditioning on volatility while sizing stops by volatility contaminates the measurement.** On
   the final real-data runs, 6 of 25 NAS cells and 9 of 24 gold cells have a NULL profit factor above
   1.05, peaking at 1.116. Every one of those would have "beaten 1.0" in the naive test.
2. **The surrogate broke bar contiguity.** Real Oanda M15 bars satisfy `open[i] == close[i-1]` to the
   tick (measured median gap 0.0000). The first surrogate rebuilt each open from the original bar's
   offset, producing a median gap of 1.51 points with 32.6% of bars gapping more than a tenth of a
   bar range. The engine fills at the next bar's open, so every surrogate trade paid a jump the real
   series never pays, null profit factor collapsed to ~0.73, and **the real data "beat" it in eight
   cells across two instruments.** Visible in the output before anyone interpreted it, and not
   caught until the second run.
3. **z-scores used a normal critical value on an estimated standard deviation.** With 6 surrogates a
   true-null cell scored -3.84 because its sd came out at 0.018. Now Student-t with
   `surrogates - 1` degrees of freedom, plus a warning below 20.
4. **The fixed file was never delivered.** After fixes 2 and 3 it was copied to the outputs folder but
   never presented for download, so the next two real-data runs used the broken version and produced
   byte-identical void results. Caught because the threshold still read 2.89 and the null means still
   read 0.73. **Now verified by checksum before every run.**

A per-cell versus a high-minus-low contrast was also tested as the headline. The contrast was LESS
sensitive (z 0.48 against the per-cell 2.20 on the planted fixture), because averaging two cells
dilutes an effect concentrated in one. It is still reported as a secondary read rather than deleted,
since hiding a test that disagreed would be selective.

### What four empty axes add up to

| axis | what changed | result |
|---|---|---|
| 1. technical signals | seven primitives, intraday, time-series | zero-cost PF 1.0 on both instruments |
| 2. supply and demand | wider stops, to shrink cost as a share of risk | mid-pack; best in the space did not move |
| 3. cross-sectional momentum | daily, cross-asset, relative strength | Sharpe -0.125, CI contains 0 |
| 4. regime switching | conditional on volatility and trend | no cell beats a calibrated null |

Each axis was chosen because it was genuinely different from the ones already tested, and each came
back empty with a working control. **The routes left (lead-lag between NAS and SPX, news-calendar
filters, richer context filters) are all lower prior probability than these, not higher.**

That does not show profitable trading is impossible. It shows that mechanical rules on OHLC bars, on
these instruments, at these resolutions, with a GBP 2,000 account, contain no exploitable structure at
any size this data can detect. What profitable traders have that this system does not is most likely
one of: information that never appears in a candle (order flow, depth, positioning), capital that
opens different instruments and structures, an execution edge, or luck that is indistinguishable
from skill over a few hundred trades. **Retail CFD providers are required to publish the share of
accounts that lose money, and it is typically 70 to 80%.**

## Phase 2: speculator positioning (COT) closes, with one near-miss (3 October 2026)

The first test of information outside the candle. Pre-registered in `docs/COT_PREREG.md` and
committed before any COT data met any price data; the pre-registration was amended twice, both
times before any result existed, and each amendment is dated in that file.

**Hypothesis:** large-speculator net positioning, as a share of open interest and z-scored against
its own trailing three years, predicts the following week's return. Two-sided, one test per
instrument, Bonferroni over three at a family-wise 10%: |z| > 2.13. It must also clear with
availability delayed three days, and `leak_check()` must not flag it.

| instrument | n | IC | z | +3 days IC | +3 days z | leak? | gate |
|---|---|---|---|---|---|---|---|
| NAS100 | 514 | -0.0908 | -2.06 | -0.1011 | -2.29 | no | **closes** (primary fails) |
| SPX500 | 514 | -0.0398 | -0.90 | -0.0447 | -1.01 | no | closes |
| XAU | 823 | -0.0308 | -0.88 | -0.0315 | -0.90 | no | closes |

Smallest detectable |IC| was stated before the result: 0.094 for the indices, 0.074 for gold.
**No large positioning effect is detectable on any instrument.** That rules out a large effect at
this power, not the hypothesis.

### The NAS100 near-miss, recorded because it is the case pre-registration exists for

Primary z was -2.06 against 2.13, and the three-day version cleared at -2.29. Without a committed
gate the natural reading is "it is basically there and the robust version passes". It closes, for
three reasons that are about the evidence rather than the rule:

- the two NAS numbers are 513 near-identical observations measured twice with a three-day shift,
  so they are one result, not a result and its confirmation;
- with three instruments, the chance at least one lands at |z| of 2.06 or more under pure noise is
  about 11%;
- an IC of -0.091 against a smallest detectable effect of 0.094 is what a borderline noise draw at
  the edge of a test's resolution looks like.

**Noted, not acted on:** all three ICs are negative, which would be contrarian (heavily long
speculators, weaker following week). NAS100 and SPX500 move together and so do their positioning
series, so that is nearer two independent signs than three, and two agreeing signs is a coin flip.

**Not taken: a confirmatory look at the 2022-2026 holdout.** The roadmap reserves the holdout for
results that PASS a screen; spending the only clean data on a near-miss is how a project loses it.
And at roughly 245 weekly reports it could not resolve an effect this size either way.

### Three defects found on the way, all before any result

1. **`leak_check()` missed a planted leak at a weekly horizon.** Built in Phase 1 on next-hour
   returns, it compared IC at one point. At a weekly horizon the IC carries a noise floor of about
   +/-0.04, and a leak that collapsed from 0.146 to 0.049 within 1.75 days scored a ratio of 0.36
   against a 0.25 threshold. It now averages the later delays and requires three standard errors of
   the effective sample. Threshold unchanged; Phase 1 verdicts identical.
2. **`df.asof` is a pandas method.** The fetch script's as-of column shadowed it. Renamed `as_of`.
3. **Two reports could share one release instant.** The conservative availability rule maps a
   Wednesday as-of date to the FOLLOWING Friday, the same instant as the next Tuesday report: two
   such instants per index (Jul 2000, Jan 2007), three for gold. The first real run crashed on its
   first instrument after printing only its header, before any result. The newer report now wins a
   shared instant. **The fixture missed it because it used a perfectly regular Tuesday schedule.**

### Data facts established, worth keeping

The CFTC renamed contract `209742` five times over its life and renamed both index contracts on
8 February 2022, so **COT data must be selected by code, never by name**. The CFTC's own API schema
contains misspelled column names (`noncomm_postions_spread_all`), so names must be read from the
API, not typed. About 1.5% of as-of dates are not Tuesdays.

## nas-orb at 30 clean trades: one extension to 60 (5 October 2026)

| | value |
|---|---|
| trades | 30 (11 wins, 19 losses) |
| net P&L | **+GBP 0.78** |
| profit factor | **1.0035** |
| exit mix, live | stop 50%, session close 50%, target 0% |
| exit mix, backtest | stop ~55%, session close ~45%, target 0% |

**Under the rule written on 18 September, before the data: PF in 1.00-1.25 means one extension to
60, and no more.** The dashboard rounds to 1.00; PF exceeds 1.00 exactly when net P&L is positive,
and +GBP 0.78 is positive. **Decided by trade 30, by about 80p:** it needed a win of about GBP 24.50
and got GBP 25.31.

**Circuit breaker: does not fire.** The rule named no numeric threshold, so one was fixed before the
exit mix was computed: a true 55% stop rate lands between 37% and 73% in 95% of 30-trade samples.
Observed 50%.

**PF 1.0035 over 30 trades is indistinguishable from zero edge**, which is what the 19 September
zero-cost measurement found for this strategy. It is not a pass. Nor is stopping now because it is
"basically 1.00": that is renegotiating in the direction that feels prudent.

**From the trade log:** all 15 stops filled between -1.00R and -1.07R, median slippage 0.007R; every
take-profit sits at exactly 10.00R from entry, so Bug 12's fix holds live; the cumulative column is an
exact running sum. **The 10R target has never been reached**, live or in backtest; the best trade
reached 3.96R and all 11 wins exited at the session close at about 1.7R on average. In practice the
strategy is "stop at -1R or exit at the close". Noted, not acted on: changing a parameter mid-test
because of what the test showed is exactly what the rules forbid.

**At 60 trades: PF below 1.25 means stop and archive, no further extension.** The circuit breaker
stays active, and its 95% band narrows to roughly 42% to 68% by then.

## nas-orb at 60 clean trades: stopped (4 December 2026)

| | at 60 (the decision) | at 66 (when stopped) |
|---|---|---|
| trades | 60 (18 wins, 42 losses) | 66 (20 wins, 46 losses) |
| net P&L | **-GBP 46.66** | -GBP 81.80 |
| profit factor | **0.902** | 0.846 |
| exit mix | stop 53%, session close 45%, target 2% | stop 55%, close 44%, target 2% |

**Under the rule written on 18 September and confirmed at 30 trades: below PF 1.25 at 60 means stop
and archive, no further extension. PF was 0.902. Stopped.** Trades 31 to 60 alone made PF 0.812.

**It ran 6 trades past the decision point** (trade 60 was 24 November; it was stopped on 4 December).
The rule lived in the docs, not the code, and nobody checked at 60. Recorded as it happened. The
verdict is taken at trade 60 as written; the extra six do not change it in either direction.

**Circuit breaker: never fired.** Stop share 53% at 60, inside the 42% to 68% band fixed in advance.

**The 10R target was reached once, for the first time live or in backtest:** 17 November, a short,
+10.02R, +GBP 129.99. Without that one trade, PF at 60 would have been 0.63. That is the shape of a
10R strategy: long runs of -1R and session-close exits, carried or not by a rare tail. One tail in 60
trades was not enough.

**An interim reading was taken at 47 trades on 3 November** (PF 0.73), against principle 31. It was
used only to confirm the rule would be followed, and nothing was changed. Noted because it happened.

**What it means:** the live record agrees with the 19 September zero-cost measurement and the
corrected backtest (PF 1.202 against a 1.25 bar): no edge after costs. **No strategy is running.**
The trade log is kept as the record; the config stays with `"enabled": false`.

## Phase 3: crypto funding rates pass the screen and the reversal control (5 October 2026)

**The first result in the project to pass a pre-registered test.** Read what follows as exactly
that and no more: a screen pass narrows the search, it does not establish an edge.

Pre-registered in `docs/FUNDING_PREREG.md`, committed before any funding rate met any price, with
the control test added by a dated amendment before it ran.

### Data, verified rather than assumed

Binance USD-M perpetuals, BTCUSDT and ETHUSDT, from the public archive at `data.binance.vision`
(the live API returned HTTP 451, "restricted location"). Every one of 192 files was checked against
its published SHA-256. History starts January 2020, not at the contracts' launch. Old price files
have no header row. **`calc_time` was verified to be the END of each funding period** by comparing
each rate with Binance's premium index: it tracks the eight hours before its stamp (0.913, 0.586)
more than the eight after (0.732, 0.437). Each instrument: 35,064 hourly bars with zero missing
hours and 4,383 settlements, every one eight hours apart, at most 47 ms of jitter.

**A crypto-specific split, fixed before any data was examined:** train 2020-2023 (boom, crash,
recovery), holdout from 1 January 2024. The project-wide 2022 split would have left a test window
that is almost entirely the 2020-21 bull market. **The holdout has not been downloaded.**

### The screen

Funding just settled, z-scored over its trailing 90 days, against the return over the next funding
interval. Two-sided, Bonferroni over two, |z| > 1.96; must also hold one hour later; `leak_check`
must not flag it. Smallest detectable |IC| stated in advance: 0.030.

| instrument | n | IC | z | +1 hour IC | +1 hour z | leak_check ratio | gate |
|---|---|---|---|---|---|---|---|
| BTCUSDT | 4,203 | -0.0398 | -2.58 | -0.0319 | -2.07 | 0.73 | **passes** |
| ETHUSDT | 4,203 | -0.0319 | -2.07 | -0.0387 | -2.51 | 0.97 | **passes** |

Negative on both: when funding is unusually high relative to the last 90 days (longs paying shorts
heavily), the next eight hours tend to be weaker. `leak_check` shows the gradual decay of a real
signal, not the collapse of a leak.

### The price-reversal control

Funding is built from the perpetual's premium over the previous eight hours, so a pass could have
been ordinary short-term reversal. The pre-registered control holds the previous interval's return
fixed:

| instrument | raw z | partial z | corr(z, previous return) | gate |
|---|---|---|---|---|
| BTCUSDT | -2.58 | -2.58 | -0.005 | **survives** |
| ETHUSDT | -2.07 | -2.08 | +0.072 | **survives** |

**The control had almost nothing to remove**: the funding z-score barely tracks the previous eight
hours of price. Its fixtures had shown that pure reversal with no funding information can produce a
raw z of -8.42, so this was a real risk, now ruled out for that specific explanation.

### Why this is still more likely noise than edge

- **It is marginal.** ETH cleared 1.96 by about 0.1, and both effects sit just above the smallest
  detectable 0.030.
- **BTC and ETH are not two independent confirmations.** Prices and funding both move together.
- **It is the sixth structurally different idea screened.** Each was allowed roughly a 10% chance of
  a false pass, so across six the chance of at least one by luck alone is roughly 47%.
- **The control only ruled out the previous interval.** Funding high against a 90-day baseline could
  coincide with a multi-day rally that then fades; that remains open for Step 4.
- **The edge may be the size of the fees.** An IC near 0.04 implies a few hundredths of a percent per
  eight hours, the order of a round trip. Shorting into high funding collects funding, and the
  signal is persistent so positions would not flip every period, but whether that is enough is
  Step 3's question.

### What happens next, in order

*(Superseded 9 October 2026: Steps 3 and 4 ran and Phase 3 closed. See the next section.)*

Step 3: a trading rule, pre-registered with its pass criteria, charged fees, funding and slippage.
**The funnel refuses estimated execution costs**, and no crypto fills have ever been measured here,
so the spread must be measured from Binance's historical quote data before Step 3 can pass anything.
Step 4: per-year robustness, parameter sensitivity, deflated Sharpe at the full trial count, and the
longer-trend question above. Step 5: download the holdout and look once. Step 6: paper forward test,
which needs a venue the user can legally use.

## Phase 3 closes: costed, traded, and deflated (6 to 9 October 2026)

**The funding signal is closed.** As a costed trading rule it passed on Bitcoin and failed on
Ethereum, and the Bitcoin result then failed the deflated Sharpe check at the full trial count by a
wide margin. Every rule, gate and expectation below was committed before the result it governs.
Full text: `docs/CRYPTO_COSTS.md` and the 8 and 9 October entries in `docs/FUNDING_PREREG.md`.

### Costs, measured first (6 to 7 October)

The funnel refuses estimated execution costs, so they were measured before any rule was designed.
**The cost is almost entirely the exchange fee.** A trade-based spread estimator matched quoted
spreads exactly on 15 June 2023 (BTC 0.040 bp, ETH 0.061 bp). Across fifteen sampled days in
2020-2023, the worst half-spread in the strategy's trading window was 0.72 bp (ETH, 12 March 2020).
Charged: **6 bp per side** (5 bp taker fee, applied throughout although it was 4 bp for part of the
period, plus 1 bp spread allowance), **plus exact historical funding** at every settlement held
through. Stress: 12 bp per side. Not a trial.

### Step 3: the trading rule (8 October)

Short when the funding z is above +1, long below -1, flat when z crosses zero; one decision per
settlement; filled at the first hourly close after it; 1x notional, no stop.

**The gates were revised before any real return existed.** As first agreed (PF 1.25, at least 100
trades, drawdown at most 25%, PF above 1 at doubled costs), calibration on synthetic markets at the
real volatility showed they passed 0 of 8 planted edges even at six times the screen's size. Two
causes: drawdown at 1x size measures size, not edge (noise alone ran 70 to 90% median drawdown), and
a 90-day z-score moves slowly and made about 82 trades in four synthetic years, so 100 trades suited
a daily strategy, not this one.
Revised to PF 1.25 net, at least 30 trades, PF above 1.00 at 12 bp; drawdown reported and deferred
to a sizing check. Revised gates: 1 of 28 noise runs passed (about 4%), 18 of 28 screen-sized edges
(about 64%). Reproducible from `tests/calibrate_funding_gates.py`.

| instrument | trades | PF net | PF at 12 bp | max DD at 1x | net return, 4 years | annualised Sharpe | gate |
|---|---|---|---|---|---|---|---|
| BTCUSDT | 176 | 1.306 | 1.227 | 46.3% | +182.2% | 0.76 | **passes** |
| ETHUSDT | 200 | 0.950 | 0.901 | 81.4% | -19.1% | 0.28 | **closes** |

BTCUSDT P&L on 10,000 USDT: price +16,959, funding +7,014, fees -5,753; in the market 51% of hours,
average hold 102 hours. ETHUSDT: price -3,479, funding +3,550, fees -1,984. Four trials,
`PRIOR_TRIALS` 184 to 188.

### Step 4, check 1: deflated Sharpe (pre-registered 8 October, run 9 October)

Five checks in a fixed order, stopping at the first fail. Check 1 used the funnel's own
`deflated_sharpe()` and threshold on each trade's net return over equity at entry, at 1,148 trials.
**Written before it ran:** very likely to fail; expected DSR about 0.01 to 0.03; power stated as a
screen-sized planted edge scoring 0.208 and failing, so a fail means "indistinguishable from luck",
not "absent".

| trades | per-trade Sharpe | luck bar | skew | kurtosis | DSR | needs |
|---|---|---|---|---|---|---|
| 176 | +0.1181 | 0.2483 | +3.639 | 30.675 | **0.0179** | above 0.95 |

**Fails. Phase 3 closes.** Checks 2 to 5 not run, holdout not downloaded, no trial added (it
re-measured Step 3). The result landed inside its pre-written estimate. A few large winners carried
the profit factor (skew +3.6), and positive skew helps the DSR, so this is not a tail penalty. At the
same per-trade Sharpe and tails it would have needed about 1,550 trades to clear the bar.

### Read strictly

- **It was never an edge.** Six structurally different ideas screened, one passed marginally, and
  the deflation bar at 1,148 trials put it back among the luck.
- **It is not proven absent either.** At this trial count, only a strong effect can be confirmed.
- **It could not have been traded from the UK anyway.** The FCA bans the sale of crypto derivatives
  to retail consumers. This was known in outline when Phase 3 started ("check before choosing a
  venue") and should have been weighed then rather than deferred.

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
