# Cost model: pre-registration

**Written 18 September 2026, before any measurement was run.** Committed before the first result was
seen. If any condition here is later relaxed, the relaxation gets its own dated entry saying so and
why, and it does not get edited out of this file.

## The problem

`STOP_SLIPPAGE` is a single constant per instrument, 4.0 points on NAS100, measured from real fills
in recent live trading. NAS100 traded near 2,664 in 2012 and near 14,575 in 2021, and the ORB stop
distance grew 6.2x with it. The same 4 points is therefore **46% of risk at the 2012 stop distance
and 7% at the 2021 one**. Cost as a share of risk fell 5.4x across the decade for reasons unrelated
to any strategy, and `corr(cost/R, yearly PF) = -0.753`.

Roughly half the decade-long improvement in ORB profitability disappears when slippage is made
price-proportional instead of fixed. The other half does not, and is unexplained. See
`BACKTEST_LOG.md`, 13 September 2026.

## Why this is dangerous work

**Every plausible fix makes the backtests look better.** A cost model that reduces early-year
slippage raises early-year profit factors, which raises decade averages, which could turn failures
into survivors. That is the direction this project distrusts most, and it is the reason for writing
conditions down in advance rather than judging the output on its merits afterwards.

## Conditions

**1. The model must be allowed to RAISE costs in some eras.**
If the fitted model lowers costs in every single era, it was fitted to flatter and it gets
discarded. A genuine measurement of market conditions across fourteen years should find some periods
worse than the 2026 anchor, 2020 being the obvious candidate. A monotonic improvement in every
direction is a fingerprint of a curve fitted to a desired outcome.

**2. The 2026 end must reproduce the existing measured constant.**
`STOP_SLIPPAGE = 4.0` came from real fills. If the new model evaluates 2026 NAS100 slippage at, say,
1.5 points, **the model is wrong, not the measurement.** Tolerance: the model's 2026 figure must
land within 25% of the measured constant. Outside that, it is rejected and rebuilt.

**3. `nas_orb`'s live stopping rule does not move.**
Below PF 1.00 at 30 clean trades it stops, 1.00 to 1.25 gets one extension to 60, 1.25 or above
continues as a re-validation candidate. **Those thresholds were fixed on 18 September against the
benchmark as it stood then**, and this work may raise nas_orb's backtested figure above 1.25. A
threshold that moves in whichever direction keeps a live strategy alive is not a threshold.

**4. Anything that survives only after this change is a NEW hypothesis.**
It counts against the cumulative trial total for the deflated-Sharpe bar. It is not a vindicated old
result, and the previous failure is not evidence in its favour. Re-running the 730-config campaign
on a corrected cost model is a fresh campaign with a fresh denominator.

**5. The assumption is isolated and named.**
Slippage has two components, and they are not equally knowable:

- **The gap component.** The stop sits at L, the next bar opens beyond L, the fill happens at the
  open, and the slippage IS the gap. **Fully measurable from existing candle data, every era, no
  assumption.**
- **The execution component.** The market traded through L smoothly and the fill was still worse,
  from latency and book depth. **Invisible in OHLC data at any era.** It comes from the 2026
  transaction dump and is the only quantity assumed constant across eras.

The model states both separately. It does not blend them into one fitted number, because that would
hide which part is measured and which part is assumed.

**6. The holdout stays shut.**
All measurement runs on train+validation, through `store.load()`, which cannot return holdout data.
No part of this work justifies an unlock.

## Acceptance

The model is accepted only if conditions 1, 2 and 5 hold. If it fails any of them, the finding is
recorded as "the era problem is real but not correctable with the data available", the fixed
constant stays, and the campaign's early years are documented as pessimistic by an unknown amount.

**That is a permitted outcome and not a failure.** The purpose is to find out whether the bias is
correctable, not to correct it.
