# Phase 3 pre-registration: does the funding rate predict the next period's return?

**Written 5 October 2026, before any funding rate was combined with any price.** Committed to the
repository before `funding_screen.py` runs on real data. Any later change gets its own dated entry
in this file saying what changed and why, and the original text stays.

## Hypothesis

On a crypto perpetual future, the funding rate that has just settled, expressed relative to its own
recent history, predicts the price return over the following funding interval.

**Two-sided.** High funding means longs are paying shorts to hold their positions. That could mean
crowded longs about to unwind (contrarian) or real demand that persists (momentum). Either is an
effect; the test reports the direction rather than choosing it, with one test per instrument.

This single test covers two of the three ideas in `docs/ROADMAP.md`. "Collect funding" and "funding
extremes mean-revert" both reduce to whether funding predicts the next price move. The third,
open-interest collapses, needs definitions of "sharp" and "large", each a free parameter, and gets
its own pre-registration later if at all.

## Data

Binance USD-M perpetual futures, public archive at `data.binance.vision`, monthly files, no account
or key. **Not the live API: it refuses some locations outright** (HTTP 451, observed 5 October).

| instrument | prices | funding |
|---|---|---|
| BTCUSDT | 1-hour klines | settlement history |
| ETHUSDT | 1-hour klines | settlement history |

Verified against the archive on 5 October, not assumed:

- **History starts January 2020**, not at the contracts' launch in late 2019 (earlier months 404).
- **Older price files have no header row; newer ones do.** The loader detects which.
- **Funding is stamped at settlement** (`calc_time`, 00:00, 08:00 and 16:00 UTC, with up to a few
  milliseconds of jitter), and the interval is a column, not a constant.
- **`calc_time` is the END of the funding period, when the rate becomes known.** Checked against
  Binance's own premium index: each rate correlates with the premium over the eight hours BEFORE
  its timestamp (0.913 in Mar 2021, 0.586 in May 2023) more than the eight hours after (0.732,
  0.437). Had it been the start, every value would be eight hours early, which is precisely the
  leak Phase 1 showed scores like a real edge.
- **Every file has a published SHA-256.** The fetch verifies each download against it.

**Structure confirmed by the first fetch, 5 October, before any funding met any price:** for each
instrument, 35,064 hourly bars (exactly 1,461 days including the 2020 leap day) with zero missing
hours, and 4,383 settlements (exactly three a day), every one eight hours apart, at most 47 ms of
jitter, and **no change of funding interval anywhere in the training window**. All 192 files passed
their SHA-256 check. The screen was then run on the real settlement schedule against synthetic
prices only, to prove it completes: n = 4,203 per instrument, matching the estimate below.

Prices are last-trade prices, not mid. That is fine for a zero-cost signal test; execution costs
belong to Phase 4 if anything passes.

## Holdout

**A crypto-specific split: train and validation from 1 January 2020 to 31 December 2023; holdout
from 1 January 2024.** Chosen before any data was examined, because the project-wide split (2022)
would leave a test window that is almost entirely the 2020-21 bull market, where "funding predicts
returns" cannot be told apart from "everything went up". Four years covers a boom, the 2022 crash
and the 2023 recovery.

**The holdout is not downloaded.** `crypto_fetch.py` stops at December 2023, so it cannot be looked
at by accident. It is fetched only if a pre-screen passes and Phase 4 begins.

## Feature

    z = (rate - mean of rate) / standard deviation of rate

over the **trailing 90 calendar days of settlements, ending at and including the current one**, with
at least 180 settlements before any value is produced. Trailing only. Funding is often pinned at
Binance's 0.01% baseline for long stretches; where the window's standard deviation is zero, z is
**missing, not infinite**, and that settlement is dropped.

## Availability

**Primary:** the settlement time (`calc_time`). A value may be used only on a bar whose decision time
(open plus one hour) is strictly after it.

**Robustness:** the same plus one hour, to cover any publication lag. **A result must hold under both.**

## Target

The log return from the close of the first hourly bar decided strictly after a settlement, to the
close of the first hourly bar decided strictly after the **next** settlement. One non-overlapping
observation per settlement, about eight hours each.

## Test

Spearman rank correlation (IC) between z and the target, per instrument. `IC x sqrt(n - 1)` as an
approximate standard normal under the null. Two instruments, Bonferroni, family-wise 10%, two-sided:
each must clear **|z| > 1.96**.

## Power, stated before any result

About 1,095 settlements a year over four years, less the warm-up: roughly **4,200 per instrument**.
Smallest distinguishable |IC| is about `1.96 / sqrt(n)`, roughly **0.030**. Far better than Phase 2's
0.074 to 0.094, so a null here says considerably more than Phase 2's did.

## Gate

An instrument proceeds to Phase 4 only if **all three** hold:

1. |IC| clears 1.96 under the **primary** availability;
2. the same sign, still clearing 1.96, under **+1 hour**;
3. `features.leak_check()` does not flag the series.

Otherwise Phase 3 closes for that instrument as "no funding effect detectable at this power".

**Requirement before Phase 4, stated now so it cannot be dropped later:** funding is built from the
perpetual's premium over the previous eight hours, which moves with recent price. A pass could be
short-term price reversal or momentum wearing a funding label. Before any campaign, a passing
instrument must show the effect survives controlling for the previous interval's own return.

## Amendment, 5 October 2026: the price-reversal control, defined before it runs

The primary screen passed on both instruments (BTCUSDT IC -0.040, z -2.58; ETHUSDT IC -0.032,
z -2.07; both held at +1 hour; `leak_check` flagged neither). The gate above requires a passing
instrument to survive controlling for the previous interval's own return before any campaign. That
requirement named the control but not the test, so the test is fixed here, before any code that
computes it exists.

**Control variable:** for each settlement, the log return of the previous non-overlapping interval:
from the entry bar of the previous settlement to the entry bar of this one. It is fully known at the
decision, and it is exactly the observation before the target.

**Test:** the partial Spearman correlation of z with the target, holding the previous return fixed.
All three are rank-transformed; z and the target are each regressed on the previous return's ranks;
the residuals are correlated. Significance uses `r x sqrt(n - 2)`.

**Pass, per instrument:** the partial correlation has the **same sign** as the instrument's own
uncontrolled IC on the same rows, and clears **|z| > 1.96** (unchanged Bonferroni over two).
Primary availability only; the delay has already been tested.

**Fail:** the instrument closes. Its apparent funding effect was ordinary short-term price reversal
reached by a longer road, which is the specific failure this control exists to catch.

**Also reported, because it involves no forward return:** the correlation between z and the
previous return, which measures how much the funding signal is simply lagged price. **Not
computed:** the previous return's own correlation with the target. That would be a look at an 8-hour
reversal hypothesis, which is a different idea with its own pre-registration if anyone wants it.

**Trials:** two more (one per instrument). `PRIOR_TRIALS` 182 to **184**.

## What is deliberately NOT computed

Other horizons, raw (un-normalised) funding, other window lengths, other coins, open interest, and
extreme-bucket tables. Each would be a further look at the same data, and an interesting one after a
null primary result is exactly the temptation this file exists to remove. Any of them is a new
hypothesis with its own pre-registration and trial count.

## Trial accounting

Four evaluations on real data (two instruments under two availability rules). `PRIOR_TRIALS` goes
from 178 to **182**, recorded before any further campaign runs.
