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
| 1 | Jun 2026 | Original strategy suite (index/FX/gold ORB, mean-reversion, trend) | XAU, NAS, SPX, EUR | 13 | 2 — `nas_orb`, `spx_orb` | casper_backtest_engine.ipynb |
| 2 | Jun 2026 | Second suite (IBS, gaps, time-series momentum, seasonality) | NAS, SPX, XAU, EUR | 12 | 0 | (batch 2 notebook) |
| 3 | Jun 2026 | IBS / TSMOM on deep 2015+ history | SPX, NAS, others | 10 | 0 | ibs_tsmom_deep_retest.ipynb |
| 4 | Jun 2026 | "Trade With Pat" commercial model (box breakout, retest, supply/demand, EMA, low-RR) | NAS, SPX | 12 | 0 | twp_orb_variations.ipynb |
| 5 | Jun 2026 | Regime-aware custom (dollar→gold lead-lag, vol-fade, turn-of-month, gap-continuation, vol-scaled ORB) | XAU, NAS, SPX, EUR | 9 | 0 | apexalgo_custom_strategies.ipynb |
| 6 | Jun 2026 | Momentum, multi-instrument (London ORB, prior-day break, acceleration, pullback-in-trend) | NAS, SPX, XAU, EUR | 16 | TBD | apexalgo_momentum_batch.ipynb |

## Running total

**Strategies tested: 72** (across 6 batches)
**Survivors: 2** (`nas_orb`, `spx_orb` — NY-open opening-range breakout)

A ~3% survival rate. This is normal for honest strategy research and is the expected outcome
when costs and out-of-sample testing are applied properly. The two survivors passed the same
bar that rejected all 70 others, including a commercial product's advertised strategies and
our own custom ideas.

## Notes on specific results worth remembering

- **The original gold ("Casper") strategy** showed a 52% win rate in its naive backtest. Under
  honest costs it was ~20% win rate, profit factor below 1. Retired, not sold.
- **The commercial "Trade With Pat" model (batch 4)** — all 12 advertised variations lost money
  under honest costs. The marketed "74% win rate" came from very low reward-to-risk targets:
  many small wins erased by occasional large losses, profit factor below 1.
- **Vol-scaled ORB (batch 5)** was profitable-ish and even passed walk-forward (4/6) on one
  instrument, but was rejected on a 122% drawdown. Scaling the target to the opening-range size
  made the ride far more violent than the original fixed-target ORB — the existing validated
  version was the better build.
- **Recurring structural read:** across all batches, these instruments trend/continue intraday
  and punish mean-reversion. Every reversion idea (vol-fade, gap-fade) has died, often
  catastrophically. The surviving edge is momentum at the session open.

## How to read / verify this log
Open any listed notebook. The code cells carry their saved outputs (league table, sensitivity,
walk-forward, survivor verdict), so the result in this table can be read directly from the file
and, if doubted, reproduced by re-running the notebook against the same data source.
