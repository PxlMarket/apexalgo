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

## Amendment, 8 October 2026: Step 3, the costed trading rule, defined before it runs

The price-reversal control passed on both instruments (BTCUSDT partial z -2.58, ETHUSDT -2.08). Step 3
asks whether the signal survives being traded. Everything below was fixed, and agreed with the user,
before any strategy return was computed. Costs are from `docs/CRYPTO_COSTS.md`.

**Signal:** the screen's own z, from the same `trailing_z` function, at each settlement, primary
availability only.

**State machine,** one decision per settlement, position `s` in {-1, 0, +1}:

1. if `s = -1` and `z <= 0`, or `s = +1` and `z >= 0`: go flat;
2. then, if flat: `z > +1` goes short, `z < -1` goes long.

Both steps apply in the same decision, so a jump from above +1 to below -1 while short exits and
re-enters long at once (two sides of fees). A missing z (warm-up or a pinned window) changes nothing.

**Execution:** a market order filled at the close of the first hourly bar whose decision time is
strictly after the settlement, the same price the screen measured from. A position open at the end
of the training window is closed at the last bar's close and charged its exit fee.

**Size:** 1x notional, no leverage, no stop. On entry, notional equals current equity. Units are then
held unchanged until exit, so the position is marked to market every hour and is not rebalanced.

**Costs:**

- **6 bp of notional per side** (5 bp taker fee plus 1 bp spread allowance), on every entry and exit;
- **funding, exact:** at every settlement strictly after the entry fill and at or before the exit
  fill, the position pays `units x price x rate` if long and receives it if short (negative rates
  reverse this). The price is the close of the hourly bar ending at the settlement.

**Accounting:** equity is marked every hour. A trade is one entry to its exit; its net P&L includes
both fees and all funding during the hold. Profit factor is gross winning trades over gross losing
trades.

**Pass, per instrument, all three:**

| gate | threshold |
|---|---|
| profit factor, net of all costs | at least 1.25 |
| completed trades | at least 30 |
| profit factor with fees and spread doubled (12 bp per side) | above 1.00 |

**Also reported, not gated:** maximum drawdown of hourly equity at 1x, net return, annualised Sharpe
of daily equity changes, time in market, average hold, and how much of the P&L came from funding as
against price.

**Revision, 8 October 2026, before any strategy return was computed.** The gates were first agreed as
four: the three above with at least 100 trades, plus maximum drawdown at most 25%. Calibration on
synthetic markets at the real volatility (hourly sd 0.0074 BTC, 0.0093 ETH, measured from prices
alone) showed that test could not detect a real edge:

| gate set | noise passes | screen-sized edge passes (IC about -0.03) |
|---|---|---|
| as first agreed | 0 of 28 | 0 of 8 even at **six times** that size (IC -0.25, PF 21) |
| as revised | 1 of 28 (about 4%) | 18 of 28 (about 64%) |

Two gates caused it. **Drawdown at 1x depends on size, not edge**: at 70 to 90% annual volatility and
no stop it ran 31 to 48% even with a very large planted edge, and any size small enough to pass would
be a size chosen to pass. **100 trades suited strategies that trade daily**: a 90-day z-score moves
slowly, and four years produced about 82 trades. 30 is the project's own minimum sample. Drawdown
still matters for real money; it gets a limit at Step 4, applied to the position size chosen there.
**No real-data return existed when this was decided**, and every figure in the table reproduces
exactly from `tests/calibrate_funding_gates.py` with fixed seeds. Under noise at 1x the median
drawdown was 70% (BTC volatility) and 90% (ETH): that is what the size, not the signal, does.

**If it fails on an instrument, that instrument closes.** No other threshold, exit rule, size or cost
assumption is tried in its place: those are Step 4 robustness checks on a rule that has PASSED, never
a search for one that does.

**Trials:** four (two instruments, each at normal and doubled costs). `PRIOR_TRIALS` 184 to **188**.

## Amendment, 8 October 2026: Step 4, ordered robustness checks, defined before any runs

**Step 3 result,** under the gates committed at `21fed37` before it ran: BTCUSDT PF 1.306, 176 trades,
PF 1.227 at 12 bp, drawdown at 1x 46%: **passes, continues to Step 4.** ETHUSDT PF 0.950, PF 0.901 at
12 bp, drawdown 81%: **closes.** P&L split for BTCUSDT on 10,000: price +16,959, funding +7,014,
fees -5,753. Four trials: `PRIOR_TRIALS` 184 to 188, cumulative 1,148.

**Step 4 applies to BTCUSDT only.** The checks run **in this order and stop at the first fail**,
because a later check cannot rescue an earlier failure and every extra computation is another look:

1. **Deflated Sharpe.** `deflated_sharpe()` from `apexresearch/metrics.py`, the funnel's own function,
   with its own threshold: **DSR above 0.95**. Observations: each completed Step 3 trade's net P&L
   divided by account equity at its entry, so compounding equity does not distort the result. Trials:
   **1,148**, the full cumulative count. One instrument and non-overlapping trades, so no clustering.
   This re-measures the Step 3 strategy and adds no trial.
2. **Not just market exposure.** Daily strategy returns regressed on Bitcoin's daily close-to-close
   returns over the same days. **Pass: intercept (alpha) above zero with Newey-West t at least 1.96**
   (5 lags).
3. **Per year.** Net profit factor above 1.00 in **at least three** of 2020, 2021, 2022 and 2023,
   each trade assigned to the year it closed in.
4. **Sensitivity.** All four neighbours, entry threshold 0.75 and 1.25 and z window 60 and 120 days,
   one change at a time, keep **net PF above 1.00**. Each neighbour is a new configuration and counts
   as a trial.
5. **Sizing.** The largest fixed fraction of equity, in steps of 0.05x up to 1x, whose hourly drawdown
   stays **at or under 25%**, must still show a **positive net return**.

**Expectation, stated before running:** check 1 is very likely to fail. With 176 trades and 1,148
trials, `deflated_sharpe()` puts the luck bar at a per-trade Sharpe of 0.248, and passing needs about
0.37, roughly a profit factor of 2.5. A PF of 1.306 implies about 0.07 to 0.11. Those figures come
from the funnel's function on synthetic series only. They are an estimate; the measured value decides.

**Power, stated before running.** On synthetic markets at Bitcoin's real volatility, through Step 3's
own simulation (`tests/test_funding_dsr.py`): pure noise scored DSR 0.000; a planted edge far stronger
than anything seen (IC -0.27) scored 0.991 and passed; **a planted edge the size of the screen's
(IC -0.045) scored 0.208 and failed.** So at 1,148 trials this check can only confirm a strong edge.
**A fail means the result cannot be told apart from the best of 1,148 hypotheses by luck. It does not
prove the funding effect absent**, and it is the bar this project set for every idea before this one.

**If check 1 fails, Phase 3 closes** with no further checks run and no holdout downloaded.

## What is deliberately NOT computed

Other horizons, raw (un-normalised) funding, other window lengths, other coins, open interest, and
extreme-bucket tables. Each would be a further look at the same data, and an interesting one after a
null primary result is exactly the temptation this file exists to remove. Any of them is a new
hypothesis with its own pre-registration and trial count.

## Trial accounting

Four evaluations on real data (two instruments under two availability rules). `PRIOR_TRIALS` goes
from 178 to **182**, recorded before any further campaign runs.

## Result, 9 October 2026: Step 4 check 1 fails, Phase 3 closes

Run once, after the Step 4 amendment above was committed and pushed (`051b5ff`), with
`python funding_dsr.py` on BTCUSDT train and validation data:

| measure | value |
|---|---|
| completed trades | 176 |
| per-trade Sharpe (net return over entry equity) | +0.1181 |
| luck bar: expected maximum Sharpe at 1,148 trials | 0.2483 |
| skew / kurtosis | +3.639 / 30.675 |
| **DSR** | **0.0179** (must exceed 0.95) |

**Check 1 fails. Phase 3 closes as pre-registered.** Checks 2 to 5 were not run. The holdout (2024
onward) was not downloaded and will not be for this hypothesis.

**Against the expectation written before it ran:** DSR landed inside the estimated 0.01 to 0.03. The
per-trade Sharpe came in slightly above the estimated 0.07 to 0.11, not by enough to matter.

**Reading it, as the power statement above requires:** the Step 3 result cannot be told apart from
the best of 1,148 hypotheses by luck. That does not prove the funding effect absent; a planted edge
the size of the screen's also failed this check.

**Two facts worth keeping:**

- **The profit sat in a few trades.** Skew +3.6 and kurtosis 30.7 mean a handful of large winners
  carried PF 1.306. Positive skew RAISES the DSR in this formula, so the fail is not a tail penalty.
- **What clearing the bar would have taken.** With the funnel's own formula at 1,148 trials and these
  tails, the same per-trade Sharpe would need about 1,550 trades (this rule made 176), or at 176
  trades a per-trade Sharpe of about 0.35. Computed from `metrics.deflated_sharpe`'s formula with the
  measured skew and kurtosis held fixed; it reproduces the 0.0179 above exactly.

**Trials:** none added; this re-measured the Step 3 strategy. `PRIOR_TRIALS` stays **188**, cumulative
**1,148**.

**Not tried in its place, per "What is deliberately NOT computed":** other windows, thresholds,
coins, open interest, a maker-fee version, or a smaller trial count. Each would be a new hypothesis
with its own pre-registration and trial count, and none is planned.
