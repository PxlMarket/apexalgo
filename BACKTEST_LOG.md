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

Casper Gold ORB honest retest (retired the strategy): casper_backtest_engine.ipynb

## Running total

**Strategies tested: 80** (across 8 batches)
**Survivors: 3**
- `nas_orb`, `spx_orb`: NY-open ORB, higher confidence (larger samples, cleared the full gauntlet).
- `dow_orb`: US30 NY-open ORB, rr5 at 0.25% risk. LOW confidence. Cleared the locked holdout
  (PF ~3, sub-4% drawdown) but on only 101 trades with a ~10% win rate, meaning roughly 10
  winning trades carried it. Needs live forward-testing before it is trusted like the other two.

A ~4% survival rate. The same core edge shows up every time: the US cash-session open. Nothing
else (momentum in general, mean-reversion, cross-market, seasonality) has survived.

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
  holdout, but on just 101 trades with a ~10% win rate. Russell and SPX only cleared the
  drawdown bar at 0.15% risk where returns were trivial (21-50% over ~2.5 years), so they were
  binned.
- **Recurring structural read:** these instruments trend/continue intraday at the US open and
  punish mean-reversion. Every reversion idea has died, often catastrophically. The only
  surviving edge is the opening-range breakout at the New York cash open.

## How to read / verify this log
Open any listed notebook. The code cells carry their saved outputs (league table, sensitivity,
walk-forward, survivor verdict), so the result in this table can be read directly from the file
and, if doubted, reproduced by re-running the notebook against the same data source.
