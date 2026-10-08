# Crypto execution costs: measured, not estimated

**Measured 6 to 7 October 2026**, for Phase 3 Step 3 of `docs/ROADMAP.md`. The funnel refuses
estimated execution costs, and nothing crypto had ever been traded here, so every component of the
cost of trading Binance USD-M perpetuals was established from a primary source before any costed
trading rule was designed. Reproducible with `apexalgo_research/crypto_spread.py`.

**This touched no funding data and no forward returns, so it is not a trial** and does not change
`PRIOR_TRIALS`.

## The conclusion first

**The cost is almost entirely the exchange fee.** On the worst sampled day of the March 2020 crash,
half the spread was a seventh of the fee; on a typical day since mid-2021 it is under a hundredth.

**Cost to charge in Step 3: 6 bp per side** (5 bp taker fee + 1 bp spread allowance), **plus the
exact historical funding** paid or received at every settlement held through. **Stress test: 12 bp
per side.**

## Fees

Every source agrees the standard (VIP 0) USD-M maker fee is **0.02%**. The standard taker fee was
**0.04%** at some point in the period and is **0.05%** now; the date of the change could not be
established reliably. Rather than guess, **0.05% taker is applied throughout 2020-2023**, which can
only make results worse. BNB fee discounts and VIP tiers are ignored for the same reason.

A maker (limit order) version would cost 2 bp per side but may not fill. It is not assumed. If ever
tested, it needs its own fill model and pre-registration.

## Spread

### What data exists

| data | archive coverage | size per day, BTC |
|---|---|---|
| best bid/ask quotes (`bookTicker`) | **May 2023 onward only** | 230 MB compressed, 2.2 GB unzipped |
| individual trades (`aggTrades`) | January 2020 onward | 16 to 530 MB unzipped |

So quotes cover only the last eight months of the training window. Earlier years have to be measured
from trades.

### The estimator, and its validation

Consecutive aggregated trades on **opposite sides** within 100 ms. A taker buy fills at the ask and a
taker sell at the bid, so the buy price minus the sell price estimates the spread.

Validated on **15 June 2023**, the one kind of day where both exist:

| | quoted median (truth) | trade-based median | agree |
|---|---|---|---|
| BTCUSDT | 0.040 bp | 0.040 bp | **yes, exactly** |
| ETHUSDT | 0.061 bp | 0.061 bp | **yes, exactly** |

The quoted spread was exactly one tick for 99.9% of seconds.

**Limit of this validation, stated plainly:** because the spread was almost always one tick, only the
estimator's middle was checked against truth. On fast days, prices move within 100 ms and inflate the
upper tail, so the crash-day figures below probably **overstate** the real spread. That errs toward
higher cost.

### Measured, 2020-2023

One day per quarter plus the two largest crash days in the window. Spread in bp of mid; "window" is
the minute either side of 01:00, 09:00 and 17:00 UTC, when the strategy would trade. **Cost per side
is half the window figure.**

| day | BTC median | BTC p90 | BTC window | ETH median | ETH p90 | ETH window |
|---|---|---|---|---|---|---|
| **2020-03-12 (crash)** | 3.476 | 17.362 | **0.855** | 4.886 | 24.694 | **1.443** |
| 2020-05-15 | 0.510 | 2.469 | 0.386 | 0.510 | 2.559 | 0.507 |
| 2020-08-15 | 0.008 | 1.116 | 0.008 | 0.684 | 2.078 | 0.230 |
| 2020-11-15 | 0.006 | 0.623 | 0.006 | 0.224 | 1.358 | 0.221 |
| 2021-02-15 | 0.002 | 1.394 | 0.002 | 0.168 | 2.022 | 0.055 |
| **2021-05-19 (crash)** | 0.228 | 3.122 | 0.138 | 0.553 | 4.183 | 0.381 |
| 2021-08-15 | 0.002 | 0.153 | 0.002 | 0.032 | 0.334 | 0.032 |
| 2021-11-15 | 0.002 | 0.227 | 0.002 | 0.021 | 0.417 | 0.022 |
| 2022-02-15 | 0.023 | 0.207 | 0.023 | 0.032 | 0.581 | 0.033 |
| 2022-05-15 | 0.033 | 0.436 | 0.033 | 0.049 | 0.825 | 0.049 |
| 2022-08-15 | 0.041 | 0.083 | 0.041 | 0.053 | 0.354 | 0.052 |
| 2022-11-15 | 0.059 | 0.060 | 0.059 | 0.079 | 0.236 | 0.079 |
| 2023-02-15 | 0.044 | 0.173 | 0.044 | 0.063 | 0.444 | 0.063 |
| 2023-06-15 | 0.040 | 0.040 | 0.040 | 0.061 | 0.061 | 0.061 |
| 2023-11-15 | 0.027 | 0.299 | 0.028 | 0.050 | 0.149 | 0.050 |

Every one of the 30 files was verified against Binance's published SHA-256. Nothing at or after
1 January 2024 was downloaded; the script refuses those dates.

**The 1 bp per-side spread allowance exceeds the half-spread in the trading window on every sampled
day, including both crashes** (largest: ETH on 12 March 2020, 0.72 bp per side). It does not cover the
all-day p90 on that crash day (about 12 bp per side for ETH); the 12 bp stress test does.

## Funding

Not estimated at all. The exact historical rate is in the data already downloaded by
`crypto_fetch.py`, and a position held through a settlement pays or receives it at that settlement.
For a short position into positive funding, it is income.

## Slippage beyond the spread

For an account of a few thousand pounds, an order is a tiny fraction of the size resting at the best
price (about 13 BTC at the bid at the start of 15 June 2023), so walking the book is negligible.

**What this cannot measure:** latency between the decision and the fill, partial fills, and how an
exchange treats a real account. Those are measurable only by trading, which is what Step 6 (paper
forward test) exists for. The gap is named here so it is not forgotten.
