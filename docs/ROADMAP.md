# ApexAlgo research roadmap

Written 3 October 2026. Dates in the chart are nominal; shift them to whenever work actually starts.

## Status (9 October 2026)

| phase | outcome |
|---|---|
| 0, nas-orb | **stopped at 60 trades (4 December).** PF 0.902 at 60, below 1.25; ran 6 trades past the point before it was checked. PF 1.0035 at 30 had earned one extension |
| 1, external-data plumbing | **complete.** All three controls pass; `features.py`, `tests/test_features.py` |
| 2, COT positioning | **closed.** No large effect on any instrument; NAS100 nearest at z -2.06 against 2.13 |
| 3, crypto perpetuals | **closed at Step 4.** Funding passed the screen and the reversal control; as a costed rule BTCUSDT passed (PF 1.306, 176 trades) and ETHUSDT closed (PF 0.950); BTCUSDT then failed the deflated Sharpe check, DSR 0.018 against 0.95. Holdout never downloaded |
| 4, survivor path | not reached |

Details of each outcome are in `BACKTEST_LOG.md`. The plan below is unchanged from when it was
written, so that it can be read against what actually happened. What happens next is in
"Decision, 9 October 2026" at the end.

*(Phase 3's row read "screen PASSED ... At Step 3" until 9 October.)*

## Where this starts from

1,132 hypotheses have been tested against price bars of liquid index CFDs and gold, across four
structurally different approaches, and none survived. The zero-cost measurements say the failures
are neither a cost artefact nor an engine defect: with every cost removed, these signals return the
profit factor a coin flip returns.

**That closes one door, not the building.** Every approach so far has been a rule applied to OHLC
bars on heavily traded instruments. The consistent reading of the evidence, and of what profitable
operations appear to have that this system does not, is that edges live in **information that never
appears in a candle**: positioning, funding, liquidations, flows. This roadmap tests exactly that,
and nothing else.

**Honest expectation:** each phase below has better prior probability than anything already tested,
and each is still more likely to end in "no" than "yes". The point of the plan is that every "no" is
cheap, fast and final, and a "yes" arrives with a clean holdout behind it.

## Rules for every phase

These are not optional and are not relaxed when a phase looks promising.

1. **Pre-screen before any campaign.** Zero-cost signal test first. If the interval contains the
   null, the phase closes and gets written up. No campaign is run to "see if it improves".
2. **Every screen and every config counts as a trial** in `PRIOR_TRIALS`, before the next campaign.
3. **Every measurement tool gets a null fixture and a planted positive control before it touches
   real data.** Four regime-null attempts in September each produced a false finding; this rule is
   why they were caught.
4. **State each test's power before reading its output**, so a null is read as "ruled out a large
   effect", never as "ruled out the effect".
5. **Stop gates are written before the data is seen** and are not renegotiated afterwards.
6. **Searching harder in a closed space is not a phase.** No new indicator on the same bars, no NAS/SPX
   lead-lag, no extra filters on dead entries, no language model in the live loop.

## Timeline

```mermaid
gantt
    title ApexAlgo research roadmap (nominal dates)
    dateFormat YYYY-MM-DD
    axisFormat %d %b

    section Live
    nas-orb reaches 30, apply 18 Sep rule :a0, 2026-10-05, 10d
    Gate - nas-orb stop, extend or continue :milestone, m0, after a0, 0d

    section Build once, reuse
    External-data plumbing and controls :a1, 2026-10-05, 10d
    Gate - all three controls pass :milestone, m1, after a1, 0d

    section Phase 2, positioning
    COT data, alignment, publication lag :a2, after a1, 4d
    COT pre-screen :a3, after a2, 3d
    Gate - COT closes or continues :milestone, m2, after a3, 0d

    section Phase 3, crypto perps
    Data, funding and fee cost model :a4, after a3, 10d
    Funding and liquidation pre-screens :a5, after a4, 7d
    Gate - crypto closes or continues :milestone, m3, after a5, 0d

    section Only if a pre-screen passes
    Full funnel campaign :a6, after a5, 7d
    Clean holdout, one look :a7, after a6, 2d
    Forward test, 30+ trades, paper :a8, after a7, 42d
```

Roughly **four weeks to answer two genuinely new questions**, and about ten more only if one of them
says yes.

## Phase 0: nas-orb decision

**When:** now. It was at 22 trades on 23 September, so it may already be at or near 30.

**What:** apply the rule written on 18 September exactly as written. Below PF 1.00 stop and archive;
1.00 to 1.25 one extension to 60 trades and no more; 1.25 or above continue as a re-validation
candidate. Circuit breaker at any count if live behaviour diverges from the backtest.

**Bring:** the dashboard screenshot and a freshly pulled `tradelog_nas-orb.csv`.

**Context it gets read in:** its backtest PF of 1.202 was measured on 19 September to be a coin flip
surfacing as costs fell, not an edge. Whatever the live number is, it is not validation.

## Phase 1: external-data plumbing

**When:** weeks 1 to 2, in parallel with Phase 0. **Built once, used by every later phase.**

**The problem:** `simulate()` gives a strategy one OHLC frame. Every hypothesis below needs a second,
non-price series (positioning, funding, open interest) aligned to the bars.

**What gets built:** a way to attach an external feature series to a frame, with **availability
timestamps** rather than observation timestamps, so a strategy can only see a value once it would
actually have been published. This is the single most dangerous part of the whole roadmap, because
every external dataset is a lookahead trap: COT positions are measured on a Tuesday and published
on the Friday; funding rates are known at settlement, not before.

**Controls, all three must pass before any real data is touched:**

| control | fixture | must report |
|---|---|---|
| null | external feature is pure noise, unrelated to price | no signal |
| positive | feature genuinely predicts next-period returns | signal detected |
| lookahead | the positive fixture, but feature shifted ONE period too early | **caught and refused** |

The third control is the important one. A feature that is one period early looks like a superb edge,
and nothing else in the system would notice.

**Gate:** all three pass. If the lookahead control is not caught, nothing downstream can be trusted.

## Phase 2: positioning data (COT)

**When:** week 3. **Cheapest test available**, because the price data already exists.

**Data:** the CFTC Commitments of Traders report. Free, weekly, decades of history, and it shows what
commercial hedgers and speculators actually hold. Nasdaq-100, S&P 500 and gold futures map onto
NAS100, SPX500 and XAU.

**Why it is different:** it is positioning, not price. It is exactly the category the research says
is missing, and it is slow, so execution cost becomes negligible.

**Hypothesis, stated before testing:** extremes in net speculator or commercial positioning predict
the following weeks' returns.

**Lookahead trap to test explicitly:** positions as of Tuesday are released on Friday. Using them on
Tuesday's bar is a guaranteed false edge. Phase 1's lookahead control must already cover this.

**Power:** weekly data over a decade is only a few hundred observations. State the minimum
detectable effect before reading the result.

**Gate:** zero-cost interval contains the null → close, write up, count the trials. Otherwise
continue to Phase 4 for this hypothesis.

## Phase 3: crypto perpetuals

**When:** weeks 4 to 6.

**Data:** public exchange history for the largest perpetual contracts: OHLCV, **funding rates**, and
open interest. All free and historical.

**Why it is different:** two reasons, both structural. Crypto perps are far less efficient than
NAS100, which is one of the most arbitraged instruments in existence. And funding and open interest
are information outside the candle, the same category as COT.

**New work required:**

- **A new cost model.** Taker and maker fees replace spread-plus-slippage, and **funding payments**
  replace overnight financing. Funding is signed (it can pay you or cost you) and settles every one
  to eight hours depending on venue. It must be modelled per settlement, not averaged.
- **A new `DATA_START` check per instrument**, the same discipline that caught eight weeks of
  backfill on NAS100 and nineteen backfilled instruments at daily resolution.

**Hypotheses, stated before testing:**

1. Extreme funding rates mean-revert (crowded positioning unwinds).
2. Funding carry: holding the side that receives funding pays more than price moves cost.
3. Sharp open-interest drops alongside large moves (liquidation cascades) are followed by reversals.

**Gate:** same as Phase 2, per hypothesis. Each one screened counts as a trial whether or not it
continues.

**Note for later, not now:** Oanda does not offer crypto perpetuals, so anything that survives would
need a different venue and a new runner. Exchanges typically require users to be 18 and some do not
serve UK customers; check before choosing one. None of that affects the research phases, which use
public data only.

## Phase 4: only if a pre-screen passes

**Full funnel campaign** with every gate, the deflation bar set by the full cumulative trial count.

**One look at a genuinely clean holdout.** This is a real advantage of the new data: none of it has
been mined by the notebooks, so for the first time in this project the holdout is actually unseen.
The audit file records the look.

**Forward test on paper or a testnet**, at least 30 trades, with a stopping rule written before the
first trade, in the same form as nas-orb's.

## If every phase closes

That is a legitimate result, and by then it would rest on six structurally different approaches
including two new data types. The options at that point are a different data type again (order-book
depth or on-chain flows are the next candidates), or to stop with a documented answer.

**What is not an option at that point:** returning to price-bar rules on the instruments already
tested, under a new name.

## What each phase answers

| phase | question | costs to answer |
|---|---|---|
| 0 | does nas-orb's live record do anything surprising | waiting, no build |
| 1 | can the system use external data without lookahead | the main build, reused by all |
| 2 | does positioning predict index and gold returns | a few days |
| 3 | do funding and open interest predict crypto returns | a new cost model plus a few days |
| 4 | is a survivor real | a campaign, one holdout look, a forward test |

## Decision, 9 October 2026

Both data phases, 2 and 3, have closed and nothing reached Phase 4, so "If every phase closes"
above applies, and it was read before choosing.

**Chosen: finish the live test, and start no new phase without a qualifying data source.**

1. **nas-orb runs to 60 trades** under the rule decided at 30: below PF 1.25 at 60, it stops and is
   archived. That is the next real decision in the project.
2. **No new research phase starts unless a data source is found that is all three of:** free, with
   a long enough history to hold a training window and an unseen holdout; usable on instruments
   that can actually be traded on Oanda; and genuinely different from price bars, positioning and
   funding. Finding one is not a reason to start; it is the condition for considering it.
3. **Stopping with the documented answer remains a legitimate outcome**, as written above.

**Why not the roadmap's own next candidates.** Order-book depth and on-chain flows are both
crypto-shaped. A crypto perpetual edge could not be traded from here even if one passed every check:
the FCA banned the sale of crypto derivatives to UK retail consumers from January 2021, and that ban
stayed in place when the FCA reopened crypto exchange-traded notes to retail in 2025; exchanges also
require users to be 18. Re-check the FCA position before relying on it. Open interest, the third
Phase 3 idea, would be a further look at the same BTC and ETH data that just closed.

**What 1,148 trials now demand.** The deflation bar scales as about 3.3 divided by the square root
of the number of trades. Funding's per-trade Sharpe of 0.12 would have needed about 1,550 trades to
pass; it had 176. Any future idea has to be much stronger or trade far more often, and trading more
often makes costs bite harder. That is the honest price of every hypothesis already tested. Lowering
the trial count, or starting a "fresh" count for a new data type, is not an option: the count is
what makes a pass mean anything.

## Update, 4 December 2026

- **nas-orb stopped under its rule:** PF 0.902 at 60 trades. No strategy is live. Detail in
  `BACKTEST_LOG.md`, "nas-orb at 60 clean trades".
- **A candidate data source has been found and checked,** without looking at any of its values:
  Oanda's own client position book. Free with the existing token; gold, silver and 10 FX pairs
  (not indices); a snapshot every 20 minutes from about 9 August 2017; the API returns only exact
  snapshot times, so it cannot hand back a later one; published about 30 seconds after its stamp;
  about 1.5% of snapshots missing, clustered on outage dates in 2020 and 2021. It meets all three
  conditions of the 9 October decision. A pre-registration is drafted and not yet committed; its power
  and minimum useful effect must be computed on synthetic data before it is.
- **The repository was published,** as a scrubbed copy with its history kept, plus a project website.

