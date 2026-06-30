# ApexAlgo Trading Bot — Full Project Log

A complete record of what this project is, what I set out to build, every problem hit,
and how each was fixed. Dates are when the work was done. Use this for your own notes.

---

## THE GOAL (what I'm trying to do)

Build automated trading bots that run on a VPS, trade a genuinely validated strategy,
and prove themselves on a demo account — with the long-term aim of selling them through
the "ApexAlgo" website. The inspiration was a YouTuber ("Trade With Pat") who sells a bot
claiming ~10 strategies with 60-74% win rates. The whole project is built on one principle:
**only trade strategies that survive honest backtesting, and never fool myself with
optimistic numbers.**

---

## PHASE 1 — The Casper gold bot, and learning to test honestly
*(early June 2026)*

**What I had:** an existing gold (XAU/USD) ORB bot called "Casper" with a backtest showing
a 52% win rate.

**The problem:** the live results didn't match (28.6% win rate live vs 52% claimed). The
original backtest was lying — it used mid prices (no spread), had no trading costs, and
was selection-biased.

**What I did:** built an *honest* backtest engine. Key features:
- Real Oanda bid/ask candle data (not mid prices)
- Correct-side fills, stop slippage, overnight financing costs
- A strict 3-way data split: train (50%) / validation (25%) / holdout (25%)
- The holdout is looked at ONCE, only on strategies that already passed everything else
- Small parameter grids used to check robustness, NEVER to pick winners (this is the trap
  that creates fake strategies)

**The result:** the honest engine confirmed Casper was dead — 19.8% win rate, profit factor
0.92, 48% drawdown. **Casper was retired. Do not sell it.** Painful but correct: the live
results were right and the old backtest was a lie.

**Lesson locked in:** a high win rate means nothing without profit factor. Most strategies
fail honest testing, and that's the system working, not a problem.

---

## PHASE 2 — Finding strategies that actually work
*(June 2026, across four test batches)*

Ran 47 strategies total through the honest engine across four batches.

- **Batch 1 (13 strategies):** NAS100 and SPX500 NY-Open ORB survived. Everything else died.
- **Batch 2 (12 strategies):** 0 survivors.
- **Batch 3 (10 strategies, IBS + time-series momentum on deep 2015+ history):** 0 survivors.
  Best candidate (spx_ibs) passed the league table but failed the holdout on a 7-trade
  sample — rejected for being untestable, not for losing.
- **Batch 4 (12 strategies, the "Trade With Pat" model):** ALL 12 DEAD. His box-breakout
  core, his retest entry, his supply/demand zones, his EMA filter — every variation had a
  profit factor below 1.0. His "74% win rate" claim was exposed: even the high-win-rate
  low-target version still lost money (lots of small wins wiped out by occasional big losses).

**Final tally: 47 strategies tested, 2 survivors.** A ~4% hit rate, which is completely
normal for honest research.

**The two winners — NY Open ORB (Zarattini style):**
- At 09:30 New York time, the first 15-minute candle sets an "opening range" (its high/low)
  and direction (close above open = long bias, below = short bias).
- Enter on the next candle in that direction.
- Stop at the opposite end of the range; target 10x risk, or close at NY session close.
- One trade per day, Monday-Friday. NY-anchored timing handles US daylight saving.
- Risk: NAS 0.75%, SPX 1.0%.
- Holdout results: NAS profit factor 2.18, SPX 1.58 — both passed on unseen data.

---

## PHASE 3 — Building the live bots
*(deployed 12 June 2026)*

Built a shared bot engine (`orb_bot.py`) driven by two config files, running as two
independent services on the Hetzner VPS:
- `nasbot` → NAS100, 0.75% risk
- `spxbot` → SPX500, 1.0% risk

Key design decisions:
- **Uses Oanda for BOTH data and execution** (dropped TwelveData) — one source of truth,
  so live signals match the backtest, no feed mismatch.
- Two separate services so they can be sold/run independently.
- Shared dashboard, Discord alerts, state persistence across restarts, kill switches.

Both went live on the demo account with a fresh £10,000 balance each.

---

## PHASE 4 — The live bugs (this is where most of the work went)
*(19-30 June 2026)*

The strategy was validated, but the live bot had execution bugs that the backtest could
never reveal. Each was found by auditing live behaviour against what the strategy should do.

### Bug 1 — Re-entry loop + margin overflow
**Found: 19 June 2026.** The SPX bot fired 30 market orders in 10 minutes (one every poll),
all rejected by Oanda for `INSUFFICIENT_MARGIN`, none filled (no money lost, but dangerous).
**Two causes:** (a) the "traded today" flag wasn't set when an order *failed*, so it retried
every poll forever; (b) a very tight opening range produced a tiny stop, which ballooned the
position size to something unaffordable.
**Fix (deployed 19 June):**
- Commit and save the "traded today" flag BEFORE placing the order, so a rejection can't
  cause a retry loop.
- Skip trades where the opening range is too tight (under 0.10% of price).
- Cap position size so required margin never exceeds 50% of available margin.

### Bug 2 — NY-close liquidation spam
**Found: ~23 June 2026.** At NY close, both bots spammed `CLOSEOUT_POSITION_DOESNT_EXIST`
errors every 20 seconds when the position had already closed earlier.
**Fix (deployed 25 June):** added a once-per-day guard so the close is attempted only once,
and downgraded the expected "position doesn't exist" rejection from an ERROR to a quiet log.

### Bug 3 — The timezone / poll-timing bug (the big one)
**Found: 25 June 2026.** Diagnostics proved the bot was setting its opening range at
14:00 UTC = 10:00 New York, NOT 13:30 UTC = 09:30 New York (the real open the backtest
validated). The bot was trading 30 minutes late, on the wrong candle, where the strategy's
edge doesn't exist. **This likely explains the early losing streak** — the bot was trading
an unvalidated half-hour.
**Cause:** the old code required the 09:30 candle to be exactly the "last closed candle" at
the precise moment of polling — fragile, and missed by poll timing and reconnects.
**Fix (deployed 25 June):** rewrote the logic to SCAN the candle list for the candle whose
New York time is 09:30, regardless of when the bot polls. Immune to timing and reconnects.
Verified live afterward: opening range now correctly set at 13:30 UTC (09:30 NY).

### Connection drops — investigated, mostly benign
**25-27 June 2026.** Bots showed "Connection lost" messages. Investigation confirmed these
were normal brief Oanda API blips, reconnecting in ~0.2 seconds. One longer outage on 26 June
(about 4 minutes, recovered fine).
**Fix (deployed 27 June):** improved the Discord alerting so it only warns on outages lasting
over a minute (no more false alarms on tiny blips), and ALWAYS sends a "reconnected — all good"
message so a "connection lost" alert always has a visible resolution.

### Daily summary wording fix
**Deployed 27 June 2026.** The summary said "Traded today" even when the bot had only used
its daily attempt on a *skip*. Changed it to say exactly what happened: "Opened N position(s)
today" or "No position opened today (no breakout / range too tight / already in trade)."

### Bug 4 — Duplicate 1am entry (UTC vs NY day boundary)
**Found: 30 June 2026.** A trade fired at 00:00 UTC (1am local), re-entering the same
position from the previous NY session — not following ORB at all. Seen live in Discord:
an SPX LONG re-fired at 01:00 with the prior day's opening range.
**Cause:** the bot's "new day" reset used UTC midnight, but the opening-range logic uses
New York date. For the ~5 hours between UTC midnight and NY midnight they disagreed, so the
"traded today" flag reset while the old entry candle was still in scope, and it re-fired.
**Fix (deployed 30 June):** made the day rollover use New York date, consistent with the
opening-range logic. The phantom re-entry can no longer happen.

### Bug 5 — Oversized trades from the minimum-units floor (the most damaging)
**Found: 30 June 2026.** The two worst losses (-£598 on 25 June, -£293 on 23 June) were
caused by this. When a stop is very wide, the correct risk-based position size works out to
*less than 1 unit*. The backtest SKIPS those trades (it requires at least 1 unit). But the
live bot had a "minimum 1 unit" rule that FORCED it to take the trade anyway — and 1 unit on
an 877-point stop risked about 8x the intended amount. So the live bot was taking exactly the
oversized, account-damaging trades the backtest would never have taken.
**Fix (deployed 30 June):** if the risk-based size rounds below 1 unit, SKIP the trade,
exactly like the backtest. Verified against the actual bad trades: both -£598 and -£293
trades would now be skipped, while normal trades still go through.

**Important consequence (a real finding, not a bug):** with correct sizing, NAS100 will skip
a lot of trades on a £10k account, because NAS's high price and point values mean a normal
stop often needs less than 1 unit to stay within 0.75% risk. This may mean a £10k account is
simply too small to trade NAS100 ORB properly. SPX (lower price, tighter stops) trades fine.
Chosen approach: keep the safe sizing and accept fewer NAS trades — better to skip than to
take oversized trades that blow the risk budget.

---

## WHERE THINGS STAND (as of 30 June 2026)

- Both bots running on the demo, all five bugs fixed.
- Account down to ~£8,600 from £10,000 — but the biggest losses were from the bugs above
  (oversized trades, wrong-candle timing), not the strategy itself. Those are now fixed.
- The strategy itself passed honest validation (holdout profit factors NAS 2.18, SPX 1.58).
- The live forward-test effectively restarts now that the bot finally executes the strategy
  correctly. Need ~25-30 clean trades before judging whether live matches backtest.

## KEY PRINCIPLES (the things that kept me honest)

1. Small parameter grids are for checking robustness, never for picking winners.
2. The holdout is looked at once. Sample size matters — reject anything under ~30 trades.
3. Win rate is meaningless without profit factor.
4. Most strategies fail honest testing. 2 survivors from 47 is a good, normal result.
5. Live bugs are invisible in backtest — they only show up by auditing live behaviour
   against the strategy spec. Trusting "it feels off" and digging in caught real bugs.
6. Better to skip a trade than to take an oversized one that breaks the risk budget.

## REMAINING / FUTURE

- Let the bots run and accumulate 25-30 clean trades, then review live vs backtest.
- Do NOT go to real money until that review passes.
- Open question to watch: does NAS100 skip too many trades on a £10k account? If so, the
  account may be too small for NAS, or it needs a broker with smaller contract sizes.
- The IBS strategy idea isn't dead forever — it failed on trade frequency, could be revisited
  as a multi-instrument portfolio later.
- Optional: Discord command listener (!status / !pause), per-strategy dashboard view, HTTPS
  on the dashboard before showing buyers.
