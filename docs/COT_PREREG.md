# Phase 2 pre-registration: does speculator positioning predict returns?

**Written 3 October 2026, before any COT data was combined with any price data.** Committed to the
repository before `cot_screen.py` runs on real prices. If anything here is changed after a result has
been seen, the change gets its own dated entry saying what changed and why, and this file keeps its
original text.

## Hypothesis

Net positioning of large speculators in a futures market, measured as a share of open interest and
expressed relative to its own recent history, predicts the return of the corresponding instrument
over the following week.

**Two-sided.** Speculators could be right (momentum) or crowded and wrong (contrarian). Either is an
effect. The direction is reported by the test, not chosen in advance, and there is exactly one test
per instrument, so choosing neither direction costs nothing in multiple testing.

## Data

CFTC Commitments of Traders, Legacy, Futures Only, from the CFTC's own Public Reporting API
(`publicreporting.cftc.gov`, dataset `6dca-aqww`). Columns verified against the live API on
3 October 2026, not assumed: the CFTC's schema contains misspelled columns
(`noncomm_postions_spread_all`), so names were checked rather than typed.

| instrument | CFTC code | market |
|---|---|---|
| NAS100_USD | `209742` | Nasdaq-100 E-mini, CME |
| SPX500_USD | `13874A` | S&P 500 E-mini, CME |
| XAU_USD | `088691` | Gold, COMEX |

**Selected by code, never by name.** The CFTC renamed both index contracts on 8 February 2022
("NASDAQ-100 STOCK INDEX (MINI)" became "NASDAQ MINI"). A name filter would split the history at
that date. The E-mini codes were chosen over the "Consolidated" series because the consolidated
history only begins in June 2010, which is too short to warm up the normalisation before the price
data starts in 2012.

## Feature

    x = (non-commercial long - non-commercial short) / open interest
    z = (x - mean of x) / standard deviation of x

over the **156 reports ending at and including** the current one (three years), with a minimum of 104
before any value is produced. **Trailing only.** A full-sample mean or standard deviation would leak
the future into every value.

## Availability, the part that matters most

Positions are measured as of a date (usually a Tuesday) and published later (usually the Friday at
15:30 Eastern). Using a value before its publication is the trap Phase 1 was built to prevent, and on
3 October a planted version of it scored PF 2.231, indistinguishable from a real edge.

**Primary rule:** available at the first Friday at least three days after the as-of date, at 15:30
`America/New_York`, converted to UTC. Verified against the real data before it was written: about
1.5% of as-of dates are not Tuesdays (holiday weeks), and for those this rule never places
availability before the real release.

**Robustness rule:** the primary time plus three days. Holiday weeks sometimes delay publication to
the following Monday; this covers every such case.

**A result must hold under BOTH.** If it holds only under the earlier time, the edge depends on
information that may not have been public yet, and it is rejected.

**Amendment, 3 October 2026, before any result was seen.** The first real run of `cot_screen.py`
crashed on its first instrument, after printing only its header and before any IC, z or verdict.
Cause: the availability rule maps a Wednesday as-of date to the FOLLOWING Friday, which is the same
instant as the next Tuesday report. The real data has two such shared instants per index (July 2000,
January 2007) and three for gold (October 1992, July 2000, January 2007), and `features.attach()`
refused to let sort order decide between them. This file did not specify what happens then.

Resolution: the feature is computed over **every** published report in as-of order, since all of them
are genuine history. Where two reports become public at the same instant, the **newer** as-of is kept,
because a trader at that instant holds the newer one. For the indices both collisions predate the
price data, so no target changes; for gold one observation of roughly 820 is affected. Decided and
committed before any result existed. The fixture that missed this used a perfectly regular Tuesday
schedule; it now contains holiday weeks.

## Target

The log return from the first H1 bar whose decision time falls strictly after a report becomes
available, to the first H1 bar whose decision time falls strictly after the **next** report becomes
available. One non-overlapping observation per report.

## Window

**Train and validation only.** Prices through `store.load()`, which cannot return anything at or
after `SPLIT_DATE` (2022-01-01). COT rows are also restricted to as-of dates before that date. The
holdout is not touched, opened, or approached.

## Test

Spearman rank correlation (IC) between `z` and the target, per instrument.

Significance uses `IC x sqrt(n - 1)` as an approximate standard normal under the null. The target is
close to independent week to week, which is what that approximation needs.

**Multiple testing:** three instruments, Bonferroni, family-wise 10%, two-sided. Each instrument must
clear **|z| > 2.13**.

## Power, stated before any result

The smallest IC this can distinguish from zero is roughly `2.13 / sqrt(n)`:

| instrument | approximate n | smallest detectable IC |
|---|---|---|
| NAS100, SPX500 | ~510 weekly reports | ~0.094 |
| XAU | ~820 weekly reports | ~0.074 |

**Published evidence for positioning effects is weak, and an IC of 0.05 would be a strong real-world
result.** This test can therefore only detect a large effect. A null result rules out a large effect,
not the hypothesis.

## Gate

An instrument proceeds to Phase 4 only if **all three** hold:

1. |IC| clears 2.13 under the **primary** availability rule;
2. the IC has the **same sign** and still clears 2.13 under the **robustness** rule;
3. `features.leak_check()` does **not** flag the attached series as a suspected timestamp leak.

Otherwise Phase 2 closes for that instrument as "no large positioning effect detectable", and is
written up as such.

**Revision to gate 3, 3 October 2026, before any real price data was used.** While building the
controls for this screen, `leak_check()` failed to flag a planted COT leak that the +3-day rule did
catch. Cause: it compared the IC at exactly one release interval of delay, which was calibrated in
Phase 1 on next-hour returns. At a weekly horizon, overlapping returns leave roughly n / 168
independent observations and the IC carries a noise floor near +/-0.04, so a single noisy point read
0.053 after a collapse from 0.146 and the ratio landed at 0.36, just over the 0.25 threshold. It now
averages the IC across all delays of half an interval or more, and requires the undelayed IC to clear
three standard errors of the effective sample before flagging. **The 0.25 threshold is unchanged.**
The Phase 1 test passes with identical verdicts under the revised check. This entry exists so the
change is visible rather than discovered.

## What is deliberately NOT computed

No extreme-percentile tables, no alternative horizons, no alternative normalisation windows, no
commercial-trader version. Each would be a further look at the same data, and an interesting-looking
one after a null primary result is precisely the temptation pre-registration exists to remove. Any of
them would be a **new** hypothesis with its own pre-registration and its own trial count.

## Trial accounting

Six evaluations on real data (three instruments under two availability rules). `PRIOR_TRIALS` goes
from 172 to **178**, recorded before any further campaign runs.
