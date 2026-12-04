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

**Tally at this stage: 47 strategies tested, 2 survivors.** A ~4% hit rate, which is completely
normal for honest research. (The search later continued to 80 tested / 3 survivors — see Phase 5.)

**The two winners — NY Open ORB (Zarattini style):**
- At 09:30 New York time, the first 15-minute candle sets an "opening range" (its high/low)
  and direction (close above open = long bias, below = short bias).
- Enter on the next candle in that direction.
- Stop at the opposite end of the range; target 10x risk, or close at NY session close.
- One trade per day, Monday-Friday. NY-anchored timing handles US daylight saving.
- Risk: NAS 0.75%, SPX 1.0%.
- Holdout results: both passed on unseen data. (The figures originally recorded here, NAS 2.18 /
  SPX 1.58, were wrong — see Phase 9. The correct holdout figures are **NAS 2.25, SPX 1.41**.)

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
- The strategy itself passed honest validation (holdout profit factors NAS 2.25, SPX 1.41; the
  2.18/1.58 originally written here were transcription errors, see Phase 9).
- The live forward-test effectively restarts now that the bot finally executes the strategy
  correctly. Need ~25-30 clean trades before judging whether live matches backtest.

---

## PHASE 5 — Extending the strategy search (80 tested, 3 selected)

*(Heading corrected 13 September 2026: they were selected, not survivors. On the corrected
engine none of the three clears the bar. The 80 is also batches 1-7 only; batch 8's 24-cell
grid was never counted. See Phase 17.)*
*(1-3 July 2026)*

With the two ORB survivors already live, I kept running new ideas through the honest engine
instead of stopping at 47.

- **Regime-aware custom batch (9 strategies):** dollar-to-gold lead-lag, volatility fade,
  turn-of-month, gap continuation, a volatility-scaled ORB. Zero survivors. The dollar-to-gold
  "lead" turned out to be contemporaneous, not a real lead, so there was nothing to trade. The
  vol-scaled ORB passed walk-forward on one instrument but got killed by a 122% drawdown.
- **Momentum batch, four instruments (16 strategies):** London-open ORB, prior-day break,
  acceleration, pullback-in-trend. All dead, drawdowns from 158% to 2271%. The one useful result:
  the London-open ORB died on NAS and SPX, the exact instruments where the New York-open ORB
  works. That proved the edge is specifically the **US cash open**, not opening-range breakouts in
  general.
- **US-index extension (3 July):** tested the NY-open ORB on US30 (Dow) and US2000 (Russell) plus
  a volume filter. Every US index made money, so the edge generalises, but all failed the 25%
  drawdown bar at full risk. A risk sweep showed profit factor is invariant to risk while drawdown
  scales with it, so the question was whether any could be sized down enough to survive. Only the
  Dow could: 0.25% risk, 5R target, profit factor around 3 and sub-4% drawdown on the locked
  holdout — but on only ~101 trades with a ~10% win rate, meaning roughly ten winners carried the
  whole thing.
- **Final tally: 80 strategies tested across eight batches, three survivors** — NAS100 and SPX500
  ORB with decent confidence, US30 (Dow) ORB flagged low-confidence and live only to forward-test.
- **Engine performance:** while re-running batches for clean saved outputs, the league table hung
  for hours because the engine built a fresh pandas row object on every bar. I rewrote it to
  lightweight row tuples ("FastFrame"), verified byte-for-byte identical output, ~14x faster. A
  second hang from per-date pandas lookups in the prior-day-break strategy was vectorised. Both
  engine problems, not strategy problems; the numbers were unchanged.
- **Security:** found and revoked a leaked Oanda token, regenerated it, and scrubbed it from the
  git history rather than just deleting the file. The whole point of the repo is that it can't be
  faked, so a credential sitting in the history isn't acceptable.

---

## PHASE 6 — The multi-account rebuild
*(4-5 July 2026)*

The old setup was two hardcoded services (`nasbot`, `spxbot`) sharing one £10,000 demo account.
Two problems: both risking a percentage of the same balance meant they could compound losses
against each other, and two strategies on one account doesn't scale to the ten or fifteen I might
eventually run. I rebuilt it into a config-driven, multi-account production line.

- Created Oanda demo sub-accounts (v20, GBP) and mapped them: main kept empty as a "graduation"
  account, then one each for NAS, SPX, Dow, plus a spare.
- Split the single-file bot into parts with one job each: a **broker** (Oanda calls, scoped to one
  account), the **strategy** as pure signal logic with a registry so new types plug in, a
  **runner** (risk sizing, orders, state, kill switches, and the universal risk gates now applied
  to every strategy), and a **manager** that runs every enabled config in the folder as its own
  thread.
- Verified the ORB signal matched the old bot exactly, and tested the full entry-to-close cycle
  against a mock broker so no real orders went out.
- Stopped and disabled the old services, took a final snapshot of the old account (42 trades, the
  endpoint of the dev phase), and brought the new system up with three strategies on their own
  sub-accounts at their validated risk, not the 2% the old bots had drifted to. Treated as a fresh
  forward-test start; the old record is documented as the dev/debugging phase, not carried forward.
- **Universal risk gates** (in the runner, applied to every strategy): skip the trade if the
  risk-based size rounds below one unit (the same fix that stopped oversized live trades in Bug 5),
  cap size by available margin, and reject a stop too tight relative to price.

---

## PHASE 7 — Infrastructure: dashboard, HTTPS, wall
*(5-15 July 2026)*

With the engine and the trading system done, the remaining work was making it controllable,
secure, and visible.

- **Dashboard (5 July):** a Flask app with a per-strategy status view, hashed master-password
  login, and full controls (add via a self-building form, stop, pause, edit, delete), with editing
  and stopping blocked while a trade is open. Per-strategy detail page with stats, equity curve,
  monthly breakdown and recent trades, all from the trade log. Reads local status/trade-log files,
  never Oanda. Runs as a systemd service alongside the manager.
- **Redesign (8 July):** rebuilt the dashboard UI in Claude Design and wired the export back to the
  real Flask endpoints, stripping demo preview data and fixing field-name mismatches. Plain
  HTML/CSS/JS, Chart.js from a CDN, no framework.
- **Drawdown-consistency fix (9 July):** the cards, the detail page and the kill switch were
  measuring drawdown differently (live NAV vs closed-trade), so a strategy's number could disagree
  with itself. Made every *displayed* drawdown use the closed-trade `compute_stats` figure, the
  same calculation the backtest uses, so display matches backtest. The kill switch still uses live
  NAV drawdown internally, because stopping a strategy needs the real-account number including any
  open position.
- **HTTPS + domain (6 July):** bought `<dashboard-domain>` (GoDaddy), pointed an A record at
  the VPS, and put Caddy in front as a reverse proxy with an auto-renewing Let's Encrypt
  certificate. Closed port 8090 to the public in the Hetzner firewall so the only way in is Caddy
  on 443.
- **Wallpaper wall view (11-15 July):** a read-only `/wall` route with URL-key auth and no login,
  for a desktop-background app to load. Reads the same status/trade-log files, never Oanda. Later
  polished into a proper wallpaper (centred band, room for desktop icons) and given a live clock
  and a price ticker. The ticker pulls quotes from Twelve Data through a server-side proxy route so
  the API key stays on the VPS, cached to respect the free tier, and is deliberately cosmetic and
  outside the trading path.

---

## WHERE THINGS STAND (as of 15 July 2026)

- Strategy search complete: 80 tested, 3 survivors, all documented with reproducible notebooks.
- The live system is a config-driven multi-account production line: per-strategy isolation,
  universal risk gates, a control dashboard behind a login, HTTPS on a real domain with the raw
  port closed, a read-only wallpaper view, and drawdown reported consistently against the backtest.
- Three strategies live and forward-testing on their own sub-accounts from a clean start.
- **Live results so far are a bad run:** SPX ~6 losses in a row, NAS 1 loss, Dow not yet traded.
  This is a tiny sample on strategies with known low win rates (the Dow survivor is ~ten winners
  carrying ~101 trades), so it sits within normal variance and is not a proven problem. The honest
  line: if it's still zero wins by 25-30 trades, investigate whether the live edge is real (fills,
  timing, spread, live-vs-backtest match). Until then it's variance, and I'm not panic-tuning a
  validated strategy off six trades.
- The infrastructure is done and good. Whether the strategies actually make money live is still
  open, and the polish is not evidence that the edge works.

---

---

## PHASE 8 — Live operation: incidents, hardening, and the first honest results
*(17 July - 1 August 2026)*

### The Dow "removed account" scare (17-18 July)
A notification claimed the Dow account had been removed, and the dashboard showed `dow-orb` stale.
Diagnosis took three attempts and two of them were wrong:
- **Not removed.** Querying Oanda's `/v3/accounts` listed all five sub-accounts including `-004`.
- **Not the outage.** An Oanda outage (Cloudflare 504, their error page dumped into journald) was
  found in the logs at 22:34 and assumed to be the cause, but the runner had gone silent at 09:20,
  thirteen hours earlier, and both other runners rode through the outage fine.
- **Actual state:** the thread went quiet with no error and no traceback, config still enabled,
  thread slot still occupied. That is a hang, not a crash. **The specific cause is unknown** and
  cannot be recovered, because a hang logs nothing. A restart brought it straight back.

The notification never reconciled with any evidence and is treated as suspect.

### Hardening: request timeouts + manager watchdog (24 July)
The failure mode mattered more than the incident: a runner can stop working and nothing notices.
Harmless on Dow, which holds no positions; not harmless on a strategy holding an open trade, where
a silent stop means no close detection, no NY-close liquidation and no kill switch.
- **Timeout:** every Oanda request now carries a (5, 15) second connect/read timeout on the API
  client. A stalled request raises instead of blocking, is caught by the existing per-method
  handlers, and the poll loop continues.
- **Watchdog:** the manager checks runner health before every scan. Dead thread → dropped and
  recreated from config on the next scan (state reloads from disk), with an alert. Alive but
  heartbeat over three minutes stale → loud alert but deliberately **no** auto-restart, since
  Python cannot kill a live thread and two runners on one account is worse than one stuck runner.
  A normal broker outage does not false-alarm, because the status file is still written each poll
  while disconnected.

### Token rotation (24 July)
Rotated at last, having leaked into chat again while pasting a config during the Dow debugging.
Old token revoked and regenerated, rewritten into the three live configs and the two retired ones,
verified absent afterwards, all three runners reconnected clean. Rule reinforced: never paste a
whole config when debugging, redact the token first.

### Dow takes no trades — a sizing limit, not a bug (24 July)
Investigated expecting a bug, found a structural problem. The logs show `dow-orb` setting its
opening range correctly every session and then skipping for one reason only: the stop is too wide
for one unit to fit the risk budget (observed skips at 270.4, 141.6 and 62.0 points). At 0.25% risk
on £10,000 the budget is £25, and one unit of US30 moves about a dollar per point, so the stop must
be under roughly 31 points before a single unit fits. Dow's ranges are routinely four to nine times
that. **The under-1-unit gate is working exactly as designed and refusing every trade.** Risk was
not raised to force activity: 0.25% is the setting it cleared the holdout at. The honest conclusion
is that US30 may not be sizeable on a retail-sized account, and it gets worse at the £1,500-2,000
balance planned for real money.

### First honest results review (1 August)
**15 live trades, 0 wins.** SPX 0/12 (−£1,121, −11.21%, max drawdown 11.2%), NAS 0/3 (−£206.89,
−2.07%), Dow 0 trades. Combined −£1,327.89.

> **Superseded — see the correction under Bug 6 below.** The win-rate inference in this
> paragraph assumed every win is a full 10R, which is false. The measured holdout win rates
> are 36.8% (NAS) and 35.1% (SPX), so the streak had a ~0.14% probability, not 9.5%, and
> crossed the 5% line at 7 trades rather than 21. The figures below are wrong.

The statistical read, done properly rather than by feel: these are deliberately low-win-rate
strategies. With a 10R target, holdout profit factors of 1.58 (SPX) and 2.18 (NAS) imply expected
win rates of about 13.6% and 17.9%. On those numbers a zero-win run of this length has roughly a
**9.5% chance of occurring even if the edge is entirely real** — unlucky, but above the 5% line
where the streak itself would be evidence of a problem. For SPX alone that line arrives at about 21
trades, which means the pre-committed 25-30 trade threshold was set in roughly the right place. It
is not being moved now that it is uncomfortable, and no parameters are being tuned off it.

What looks correct: losses cluster tightly around the 1% risk budget (roughly £85-100 each), so
sizing and stops are behaving as intended. Broken execution would show ragged oversized losses, as
the old bot did before Bug 5 was fixed. That is not what the log shows.

**Two open execution questions, both more important than the streak**, because either would mean
part of the sample is not the validated strategy:
1. The SPX trade log shows two entries dated 31 July, but the spec is one trade per day. Either the
   date column is the close date and this is a misread, or it is a duplicate entry — and this
   project has had exactly that bug before (Bug 4).
2. Whether the logged entry price is the signal price or the actual fill. If fills are consistently
   worse than signal, that is a live-vs-backtest gap that matters more than the losing run.

---

## WHERE THINGS STAND (as of 4 December 2026)

- **nas-orb stopped at 60 trades (4 December).** PF 0.902 at the decision point, below 1.25, so it was
  stopped as the rule required, 6 trades late because nothing in the code enforced it. **No strategy
  is running.** See Phase 27.
- **Phase 5 data checked, not yet looked at:** Oanda's client position book qualifies under the
  9 October conditions. Pre-registration drafted, not committed. See `docs/ROADMAP.md`, "Update,
  4 December 2026".

### As of 9 October 2026

- **Phase 3 is closed.** The funding signal, traded with measured costs, passed on BTCUSDT (PF 1.306,
  176 trades) and closed on ETHUSDT (PF 0.950). BTCUSDT then failed the first pre-registered Step 4
  check: deflated Sharpe 0.018 against 0.95 at 1,148 trials. Nothing further ran, and the holdout
  was never downloaded. See Phase 26.
- **Cumulative trial count 1,148.** `PRIOR_TRIALS` 184 to 188 (the four Step 3 evaluations).
- **Decided: nas-orb runs to 60, and no new research phase starts without a free, tradeable,
  genuinely different data source** (`docs/ROADMAP.md`, "Decision, 9 October 2026").

### As of 5 October 2026, evening

- **The first pre-registered pass in the project: crypto funding rates.** On BTCUSDT and ETHUSDT
  perpetuals, unusually high funding (relative to 90 days) was followed by weaker eight-hour returns:
  IC -0.040 (z -2.58) and -0.032 (z -2.07), holding one hour later, with no sign of a timestamp leak.
  **It survived the pre-registered price-reversal control** because the signal barely tracks the
  last eight hours of price at all.
- **A screen pass, not an edge.** Marginal, BTC and ETH are close to one observation, it is the sixth
  idea screened (roughly 47% chance one passes by luck), longer trends are untested, and the edge may
  be about the size of the fees. Step 3 (a costed trading rule) is the step most likely to end it.
- **The holdout (2024 onward) has not been downloaded.** Train 2020-2023, a crypto-specific split
  fixed before any data was examined.
- **Cumulative trial count 1,144.** `PRIOR_TRIALS` 178 to 184.
- **nas-orb continues to 60 trades** under the extension decided at 30.

### As of 5 October 2026, earlier

- **nas-orb reached 30 clean trades and extends to 60, under the rule written on 18 September.**
  PF 1.0035, net +GBP 0.78, decided by trade 30 by about 80p. Circuit breaker does not fire (stops
  50% live against ~55% backtest, inside a 37-73% band fixed before computing). At 60: PF below 1.25
  means stop and archive, no further extension. PF 1.0035 is indistinguishable from zero edge and is
  not a pass.
- **A research roadmap now exists** (`docs/ROADMAP.md`), testing only information outside the
  candle, with every stop gate written before its data is seen.
- **Phase 1 complete: external data can be used without lookahead.** `features.attach()` joins a
  series by when it was PUBLISHED, refuses one that does not say, and `leak_check()` catches
  timestamps that are earlier than reality. A planted leak scored PF 2.231 against 2.233 for a
  genuine edge, so profit factor alone cannot tell them apart.
- **Phase 2 closed: no large speculator-positioning (COT) effect on NAS100, SPX500 or XAU.** NAS100
  missed at z -2.06 against 2.13 and closed as pre-registered. All three defects found on the way
  were found before any result existed.
- **Cumulative trial count 1,138.** `PRIOR_TRIALS` 172 to 178 for the six COT evaluations.
- **Next: Phase 3, crypto perpetuals with funding rates and open interest.**

### As of 20 September 2026

- **Four genuinely different axes tested, all empty, each with a working control.** Technical
  signals intraday (zero-cost PF 1.0), supply and demand (mid-pack, best in space did not move),
  cross-sectional momentum on daily bars across 30 instruments (Sharpe -0.125), regime switching
  between strategies (no cell beats a calibrated null on either instrument).
- **Regime switching specifically is answered:** there is nothing to switch between. A large
  regime-dependent edge is ruled out clearly on gold and marginally on NAS100.
- **The honest answer to "profitable traders exist, so why can't we":** mechanical OHLC rules on
  these instruments at these resolutions with this account contain nothing detectable. Profitable
  traders more likely have information outside the candle, capital, an execution edge, or luck.
  Retail CFD providers publish 70 to 80% of accounts losing.
- **It took four attempts to build a trustworthy null for the regime test**, and each broken version
  produced false findings. Principles 25 to 29.
- **Cumulative trial count 1,132.** `PRIOR_TRIALS` 121 to 172 for the cross-sectional screen and
  the 50 regime cells.
- **nas-orb remains live** under the 18 September stopping rule, unchanged.

### As of 19 September 2026, end of day

- **1,081 hypotheses tested, 0 survivors, and the space is measurably empty.** Batch 11 added
  `supply_demand` and 220 configs, a 30% larger search space. The best profit factor did not move
  (1.011, same config), the median moved from 0.576 to 0.577, and per-trade Sharpe is positive on 1
  of 938.
- **Costs are NOT the binding constraint**, correcting the Phase 20 reading. XAU H1 pays 7.4% of
  risk per trade and still produces nothing, and with all costs removed both instruments and both
  strategy families sit at a profit factor of 1.0 with intervals containing it.
- **The conclusion consistent with everything measured:** simple technical signals on liquid index
  CFDs at M15 and H1 are efficiently priced. The untested directions (lead-lag, news calendar,
  richer context) are lower probability than the tested ones and none of them changes the instrument
  set, resolution or holding period.
- **Pre-screens now count as trials** (`PRIOR_TRIALS` 117 to 121), because a screen that changes
  what gets tested is a trial.
- **nas-orb remains live at 19 clean trades** under the 18 September stopping rule, unchanged.

### As of 19 September 2026, midday

- **THE HEADLINE: there is no edge in NAS100 session_orb, and there never was.** With every
  execution cost removed, zero-cost profit factor is 1.059 in the early half and 1.066 in the late
  half, both 90% intervals containing 1.0. Zero-cost moves +0.007 across the decade while full-cost
  moves +0.288. **The entire decade-long improvement is the cost drag shrinking, not a signal
  appearing.** `nas_orb`'s 1.202 on 2024-25 is a coin flip surfacing.
- **The era-aware cost model is closed as NOT CORRECTABLE**, the outcome its pre-registration listed
  as permitted. The gap component is smaller than the 4.0 constant in every year (these CFDs barely
  gap), so the measurable half is negligible; a gap-based model fails condition 1 by lowering costs
  everywhere; and the 2026 anchor is 7 fills with a median of 0.40 and a mean of 9.50.
- **The era effect is nonetheless REAL, not an artefact.** Spreads stayed flat in points while
  NAS100 quintupled and its bar range grew 6.2x. Cost genuinely fell relative to risk taken. It
  improved a coin flip's profit factor without ever giving it an edge.
- **Gold is the only place anything pre-cost appears**, at 1.197 [1.070, 1.335] in the late half,
  and it is not evidence: 34% chance of one such exclusion in four intervals under the null, a
  marginal lower bound, and a full-cost PF of 0.585 against a 1.25 gate. A direction for a future
  campaign, not a result.
- **Three measurement tools gave confident wrong answers on fixtures before being fixed.** All
  caught before touching real data. Principles 21 to 23.
- **nas-orb remains live at 19 clean trades** with the stopping rule from 18 September unchanged, as
  pre-registration required. Roughly 11 trades to the decision.

### As of 18 September 2026

- **nas-orb is at 19 clean trades, PF 0.62, and the stopping rule is now written down**: below PF
  1.00 at 30 trades means stop and archive; 1.00 to 1.25 gets one extension to 60; 1.25 or above
  continues as a re-validation candidate. Thresholds fixed, and explicitly do not move if the
  era-aware cost model changes the backtested benchmark. 19 trades decides nothing: breakeven win
  rate is 29.9% and `P(4 or fewer wins in 19) = 28.5%`.
- **Bug 17: every percentage on the dashboard was understated fivefold.** `compute_stats()`
  hardcoded a 10,000 baseline against a real account of 1947.06. Max drawdown read 0.8% and is
  actually 4.30%; gain read -0.68% and is -3.48%. Absolute figures were always correct. **The kill
  switch was not affected** and reads `baseline_equity` from the config, which all three configs set
  properly. Fixed and deployed.
- **Three of the four anomalies raised that day were my own false alarms**, all from asserting a
  discrepancy before reading the record that already answered it. Recorded in Phase 19 because the
  rate matters when weighing anything else asserted the same way.
- **The holdout is burned for part of the config space, not all of it.** `session_orb` on
  `us_index` and `donchian`/`ema_cross`/`rsi_fade` on `metals`. `ibs` and `gap` are clean on both.
  Scope table in `BACKTEST_LOG.md`, to be checked before any unlock.
- **Infrastructure verified**: SSH is key-only (`sshd -T` resolves to `permitrootlogin
  without-password`, `passwordauthentication no`, despite the raw `sshd_config` reading
  `PermitRootLogin yes`), ufw allows only 22/80/443, and the dashboard's port 8090 is not exposed.
  `dow-orb` and `spx-orb` are both `enabled: false`.

### As of 13 September 2026

- **THE HEADLINE (Phase 17): the first honest campaign on a corrected engine returned 0 survivors
  from 730 configs, and a cost decomposition rules out both an engine artefact and an edge hiding
  under the costs.** 697 died at `profit_factor`. Median PF 0.576, best 1.011, negative per-trade
  Sharpe on 717 of 718. With every cost removed, profit factors sit at 1.004-1.070, which is what a
  coin flip returns. There is nothing underneath. **Project total: 834 strategies tested, 857
  hypotheses counting re-tests, 0 validated edges.**
- **Four more defects (Bugs 13-16), all in the research package, three of them the previous day's
  bugs surviving in code that was never checked.** The walk-forward gate still split by row count;
  the day-clustering fix had reached only `pval_from_trades` and not `bootstrap_pf` or
  `deflated_sharpe`, both permissive; `DATA_START` was wrong by eight weeks and `sync` could never
  repair it; `data_tag` was a constant so the trial counter froze.
- **`DATA_START` corrected: real Oanda bid/ask history for NAS100, SPX500 and US30 begins
  2012-02-29, not 2012-01-03.** Eight weeks of backfill, not eight years. Phase 16's "before 2012"
  figure is superseded. US2000 (2014-01-02) and XAU (2006-03-20) are clean. In-session zero-spread
  is now 0.00% on all five instruments across all fifteen years.
- **`PRIOR_TRIALS` is 117, not 80.** Batch 8's 24-cell grid had never been counted. The
  deflated-Sharpe bar had been set from an undercounted denominator every time it was used.
- **Guessed execution costs are now a gate, not a footnote** (`gate_costs_measured`, runs first).
  This drops `eu_index` and `apac_index` and **defers DE30 and JP225**, which were meant to be the
  independent test of the ORB idea. Measure their slippage and financing off real candles, then test.
- **The research holdout was NOT opened by this campaign** and `holdout_audit.jsonl` is untouched.
  It still stands at two looks, both on defective engines.
- **CLOSED the same evening (Phase 18): `nas_orb`'s 1.202 was never comparable.** The v3 notebook
  runs 2024-01-01 to 2026-06-01; the campaign's train+validation is 2012-02-29 to 2021-12-31. Zero
  overlap. Calling it unexplained was a failure to check the date range first.
- **THE RESEARCH HOLDOUT IS NOT CLEAN for NAS100 and SPX500 ORB (Phase 18).** `SPLIT_DATE` is
  2022-01-01 and the entire v2/v3 notebook dataset (2024-01 to 2026-06) sits inside it. The "two
  looks" figure refers to the notebook's own internal holdout, a different window.
  `holdout_audit.jsonl` reads zero and is meaningless for those instruments.
- **The campaign's 2012-2021 average is pessimistic by an unknown amount (Phase 18).**
  `STOP_SLIPPAGE` is 4.0 points fixed, which is 46% of R at 2012's 8.7-point stop and 7% at 2021's
  53.9-point stop. Cost as a share of risk fell 5.4x across the decade for reasons unrelated to the
  strategy. About half the apparent improvement is this artefact; the other half is not explained.
  **`STOP_SLIPPAGE` is NOT being changed on the strength of a diagnostic.**
- **Phrasing correction: "80 tested, 3 survived" is wrong wherever it appears in these docs.** It is
  80 tested, 3 *selected*, 0 survived.

### As of 12 September 2026

- Infrastructure done and hardened: multi-account isolation, universal risk gates, request timeouts,
  manager watchdog, dashboard and wallpaper on HTTPS, token rotated.
- **The NY-close fix is confirmed working live** (3 August: `Position closed (longUnits)`, trade
  flattened at the session close for +£63.98). The system is now executing the exit the strategy
  was validated with, which it was not doing before.
- **THE HEADLINE (Phase 16): the validated edge does not survive a corrected engine.** Four defects
  were found in `simulate` on 11-12 September, all predating survivor selection. Corrected,
  train+validation, live-matched sizing: `nas_orb` PF **1.202**, 19.6% DD, 4/6 WF, which fails the
  1.25 PF bar by 0.048 and passes the other two. `spx_orb` PF **0.822**, 44.9% DD, 2/6 WF, which
  fails all three. `dow_orb` has never been run on this engine and its old figures are void.
  **Survivors: 0 from 80 tested.**
- **Every profit factor published in these docs before 12 September 2026 was produced by a
  defective engine.** They are marked superseded in place rather than deleted.
- **`spx_orb` and `dow_orb` were STOPPED on 12 September 2026** (`"enabled": false`). spx fails all
  three criteria; dow is not failed but unvalidated, having never run on engine v3. Final figures:
  spx 14 trades / 4 wins / −£88.45 / PF 0.460; dow 14 / 5 / −£13.39 / PF 0.580. Neither hit a single
  target in 28 trades, which is what the corrected engine predicts. Both archived with the broker's
  own transaction dumps (165 and 185 transactions) under
  `/root/apexalgo/archive/2026-09-12-post-engine-v3/`.
- **`nas_orb` is left running** as the only evidence source not contaminated by an engine that has
  been rewritten twice. Its clean count is unbroken: no state, log or baseline was touched.
- **The 11 Sep `Insufficient authorization` errors are CLOSED as outage noise.** Both `-007` and
  `-008` dumped their full transaction history with no 403, so it was not a token-scope problem.
- **Forward test at 38 trades, 11 wins (28.9%), −£129.24, PF 0.56** since the 23 August boundary.
  This no longer needs explaining as variance or as a bug: it is what a strategy that does not clear
  the bar on a correct engine does.
- **The win-size investigation is CLOSED, and the answer was not a bias (Phase 16).** The backtest's
  session-close win distribution is right-skewed: nas median 1.206R, spx median 1.453R, with the top
  10% of close-wins carrying ~31% of all close-win R. Live's +1.26R from 11 samples sits on the
  median. Four small samples of a tail-driven population look exactly like a structural ratio
  without being one, and those four overlapped in time anyway. Use the MEDIAN when comparing small
  live samples.
- **The holdout is spent.** Two looks, one on the defective engine and one on the partly-corrected
  one. Train+validation has driven three engine revisions. There is no clean in-sample data left to
  make a decision with, and that is the real cost of this phase.
- **Bug 10 fixed and confirmed:** a close that reported success without closing (MARKET_HALTED on a
  US holiday).
  Six straight losses across 31 Aug and 1 Sep; 16 of the last 18 trades are losers. At n=21 that is
  roughly a 14% outcome against the benchmark, so not yet evidence of anything — but see the
  average-win gap in Phase 14, which is a bias rather than a streak.
- **Bug 9's fix demonstrated twice** (28 Aug 0.035%, 1 Sep 0.050%), both margin-capped as predicted.
  Avg win +1.37R, avg loss −0.88R. Half the sample size needed for a review, and the daily swings
  are large because the three instruments are highly correlated at the US open (27 Aug: three wins;
  26 and 28 Aug: three losses each).
- **Bug 9 fix DEMONSTRATED on 28 August** — an SPX range of 0.035% traded where the old code would
  have skipped it (Phase 12).
- **Benchmark corrected (Phase 13): NAS PF 1.59, SPX PF 1.39**, down from 1.70/1.40, after giving
  the backtest the margin model it never had. The old figures assumed margin a £2,000 account does
  not have. **SUPERSEDED by Phase 16: 1.59 / 1.39 were also defective-engine output. The corrected
  benchmark is NAS 1.202 / SPX 0.822.**
- **Forward test restarted on a clean boundary (23 August).**
  This is the fourth attempt and the first where backtest and live share the same sizing, the same
  exits, the same entry filter and the same risk basis. Baselines were moved to actual balances so
  P&L and drawdown read from a true zero.
- **The Bug 9 fix is deployed but NOT yet demonstrated.** Three sessions, no opening range under
  0.1% of price, so every setup would have been taken under the old code too. No regression shown,
  no benefit proven yet.
- **The 26-trade review (20 August) came back INCONCLUSIVE, not failed.** Headline: 26 trades,
  8 wins (30.8%), net −£9.51, pooled PF 0.93. Win rate (30.8% vs a 35-37% benchmark) and average
  loss (−0.74R vs −0.68 to −0.70R) both tracked. What did not: average win **1.10R against
  1.78-2.73R**, win/loss ratio 1.48x against 2.6-3.9x, and **0 of 26 trades hit target**.
- That divergence was traced to Bug 9: a live-only minimum-stop filter that removed exactly the
  tight-range setups the large R multiples come from. **All 26 trades measured a filtered version
  of the strategy**, so the count restarts (from a clean boundary set on 23 August — see Phase 12).
- Per strategy the samples are far too thin to select on: dow 10/2 wins/−£13.69, nas 10/4/−£38.40,
  spx 6/2/+£42.58. SPX looks best but **one trade is 69% of its gross profit** — the project's own
  funnel concentration gate (`max_top1_share` 0.25, `min_winners` 30) rejects that outright.
- The earlier 16 trades measured a broken session-close exit (Bug 6) and then a whole-unit sizing
  constraint the backtest never had. They are archived, not deleted.
- Dow is not broken: it trades rarely by design (~1 in 6 days in the backtest) and its
  qualifying rate decays as US30 rises. Left running to gather forward-test data.
- **Account size is the binding constraint** (Phase 9): at the £1,500-2,000 live balance
  previously planned, NAS would essentially never trade and SPX only on its tightest days.
  This must be resolved before real money.
- **Live benchmark:** superseded by Phase 13 (PF 1.59 / 1.39), and that in turn superseded by
  Phase 16 (**PF 1.202 / 0.822**, corrected engine). Both older figures are defective-engine output.
  Historical chain kept deliberately. The Phase 10 figures below assumed margin a £2,000 account does not have:
  NAS 36.8% win rate, PF 1.70,
  max DD 11.3%, avg win £268 / avg loss £92, worst streak 13. SPX 35.1%, PF 1.40, max DD 17.0%,
  avg win £242 / avg loss £93, worst streak 11. Expect roughly 1 win in 3, and do not treat a losing
  run shorter than ~11 as evidence of a problem.
- The edge is no longer merely unproven: on a correct engine it does not clear this project's own
  pre-registered bar. The infrastructure works. That was never the question.

---

### Bug 6 — NY-close liquidation never worked (found 1 August 2026, the worst one since Bug 5)
Chasing the two execution questions above answered both and exposed something larger.

**The two audits came back clean.** The "duplicate" 31 July entries were not duplicates: the trade
log's date column is the CLOSE date, and Oanda's `openTime` shows the two trades opened on 31 July
and 27 July. One-trade-per-day is intact. On fills, the logged `entry` is the signal price rather
than the actual fill, so the two differ slightly, but slippage runs in both directions and averages
**+0.32 points**, and using real fill prices every P&L reconciles exactly to Oanda's `realizedPL`.
The entry column is cosmetically wrong; no money is unaccounted for.

**The real finding:** a trade opened 27 July did not close until 31 July, four days later, on its
stop. Checking the rest, **all 12 SPX trades exited at their stop loss and none closed at the New
York session close.** The logs show the close being attempted and failing on four consecutive days:
```
NY close, liquidating.                             <- has_open_position() returned True
Close skipped: no open position (already closed).  <- the close request was rejected
```

**Cause:** `close_position` always sent `{"longUnits": "ALL", "shortUnits": "ALL"}`. Oanda rejects
the entire `PositionClose` request if you name a side holding no units. Every position held is
one-sided, so **every close failed**, returning `CLOSEOUT_POSITION_DOESNT_EXIST` — the exact string
the error handler was catching and treating as "already closed, nothing to do". The failure was
invisible by design.

**Fix (deployed 1 August 2026, CONFIRMED LIVE 3 August 2026):**
- `broker.py`: query the open position first and close only the side(s) actually holding units.
  `close_position` now returns True/False, and a genuine failure logs `CLOSE FAILED, position may
  still be open` instead of being swallowed.
- `runner.py`: the once-per-day flag is only set when the close succeeds, so a failed close retries
  on the next poll instead of being abandoned for the day. A failure also fires a Discord alert.
- Tested against a mock broker (short-only, long-only, hedged, flat, benign race, hard failure) plus
  a replay of the 27 July trade showing the old code rejected and the new code closing it.
- **Live confirmation, 3 August 2026:** an SPX long was still open at the session close and the log
  shows `NY close, liquidating.` → `Position closed (longUnits).` → `Trade closed: WIN
  exit=7605.80 pnl=+63.98`. Note `longUnits` alone, which is the fix: the old code would have sent
  both sides and been rejected. The trade exited at roughly 0.7-1.1R rather than the 10R target,
  i.e. it was flattened at the session close exactly as the strategy specifies. This was also the
  first trade in the live record that did not exit on its stop.

**Consequence — the earlier live sample is contaminated.** The backtest exits at the NY session
close when the target is not hit. Live, that exit never happened, so trades rode overnight to their
stops and trades the backtest would have scratched near flat became full −1R losses. That is a
live-vs-backtest mismatch of exactly the kind the honest engine exists to prevent, so the 0/12 on
SPX **is not a clean test of the strategy** and the 25-30 trade count restarts from the fix. It
also cost trades directly: the position stuck open from 27 July blocked new entries on the 28th,
29th and 30th, because the runner correctly refuses to stack a second trade on an open one.

**Correction to an earlier claim in this log, now resolved with real numbers.** The 1 August entry
stated that holdout profit factors implied win rates of about 13.6% (SPX) and 17.9% (NAS), and that
a zero-win run of 15 had roughly a 9.5% chance with a real edge. That arithmetic assumed every win
is a full 10R, which is false: wins are frequently small session-close exits. The actual figures,
read directly off the locked holdout in `apexalgo_strategy_suite.ipynb`:

| strategy | trades | win rate | PF | max DD | avg hold |
|---|---|---|---|---|---|
| `nas_orb` | 155 | **36.8%** | 2.25 | 9.6% | 3.1h |
| `spx_orb` | 154 | **35.1%** | 1.41 | 19.4% | 3.4h |

So the real win rate is 35-37%, not 14-18%. Derived from those, SPX's average win is about 2.6x its
average loss and NAS's about 3.9x, confirming that the 10R target is a rare tail outcome and most
wins are partial session-close exits.

**This makes the pre-fix streak far more damning than was claimed at the time.** At a 35.1% win
rate, 0 wins in 12 SPX trades has a probability of **0.56%** (about 1 in 179), and 0 in 15 across
both strategies about **0.14%** (1 in 709). The streak crossed the 5% "something is wrong" line at
**7 trades**, not the 21 stated on 1 August. The estimate given at the time understated the signal
by roughly a factor of three and counselled waiting at exactly the point the data was saying to
investigate. The bug was found by direct audit rather than by the statistic, but the statistic
should have raised the alarm first, and would have if the win rate had been measured rather than
inferred. Lesson: read the number off the backtest, never derive it from profit factor alone.

**Discrepancy, since resolved (see Phase 9):** these logs elsewhere recorded the holdout PFs as
2.18 (NAS) and 1.58 (SPX). Those figures belong to binned variants from the batch-8 risk sweep, not
to these strategies. The correct holdout figures are **2.25 (NAS) and 1.41 (SPX)**.

**Live benchmark going forward:** expect roughly 1 win in 3. At 25-30 clean trades that is about
9-11 wins. Materially below that warrants investigation rather than patience.

**Not yet measured:** average win and average loss in pounds, and the longest losing streak the
backtest itself produced. The last is the most useful benchmark of all, since it says what a normal
bad patch looks like for these strategies. `stats_row` in the notebooks does not compute any of
them; a patched version that does is committed as `stats_row_patch.py`. That re-run has since
been done — see the measured benchmark under Phase 9.

This says nothing about whether the edge is real — that remains unproven. It says the losing streak
was not a fair measurement of it, and the wrong conclusion would have been drawn at 25 trades. It
surfaced only because of an apparently unrelated question about why Dow had never traded.

---

## PHASE 9 — Reading the real numbers off the backtest
*(3 August 2026)*

Three things were chased down after the Bug 6 fix, all of which came from the same root cause:
figures had been derived or transcribed rather than read off the notebooks.

### The published profit factors were the wrong strategies' numbers
These logs recorded the holdout PFs as 2.18 (NAS) and 1.58 (SPX). Searching all available
notebooks:
- `1.58` does exist, but it is **US2000 (Russell) at rr=10, 0.15% risk** from the batch-8 risk
  sweep — a variant that was explicitly **binned** for trivial returns.
- `2.18` appears in **none** of the notebooks. The nearest value is `2.17`, which is SPX at rr=5 /
  0.15% risk, also binned.

So the figures published for the two strategies actually running live appear to have been lifted
from the risk-sweep table for rejected variants at a different risk level. The authoritative
holdout figures, from `apexalgo_strategy_suite.ipynb`, are **NAS 2.25 / SPX 1.41**. How the
transcription happened is unknown and is not worth inventing an explanation for.

### Dow: an earlier claim in these logs was overstated
The 24 July entry concluded from three observed skips that US30 was "close to untradeable" at this
account size. That was too strong a conclusion from too small a sample and is corrected here.
The backtest took **101 Dow trades over the holdout**, which across roughly 575 holdout weekdays is
about **one trade every six trading days (~18% of days)**. Infrequent trading is the strategy's
normal behaviour, not a fault.

What is real: zero live trades in ~21 trading days is only about **1.7% likely** if the backtest
rate still held, and there is a clear mechanism. The risk budget buys a *fixed number of points*
(£25 at 0.25% risk ≈ 32 points), but US30 has risen from roughly 40,000 to 52,000, so the same
percentage volatility now spans more points and fewer days qualify. A 31.8-point stop was 0.080% of
price at 40,000 and is 0.061% at 52,000. **The qualifying rate decays as the index rises.** Nothing
is being loosened to compensate. Dow is left running to accumulate forward-test data.

### The finding that matters most: account size is the binding constraint
Applying the same one-unit test across all three strategies exposes a problem far larger than Dow.
The maximum affordable stop scales directly with balance:

| balance | Dow (0.25%) | NAS (0.75%) | SPX (1.0%) |
|---|---|---|---|
| £10,000 | 31.8 pts | 95.2 pts | 127.0 pts |
| £2,000 | 6.3 pts | 19.1 pts | 25.4 pts |
| £1,500 | 4.8 pts | 14.3 pts | 19.1 pts |

Observed live stops are roughly 46-93 points on NAS (from 1-2 unit sizings) and 10-57 on SPX (from
2-11 unit sizings). At the £1,500-2,000 balance previously planned for real money, **NAS would
essentially never trade, SPX would trade only on its tightest days, and Dow never**. The £10,000
demo results do not transfer down: the strategies would not underperform, they would barely
execute at all.

This is a viability question, not a tuning one, and it has to be answered before any real money is
committed. The options are a materially larger live account, a broker offering smaller or
fractional contract sizes, or accepting that these strategies are not tradeable at retail size.
Raising `risk_pct` to force activity is not an option: the survivors cleared the holdout at their
current settings.

### The measured benchmark (notebook re-run, 3 August 2026)
`stats_row` was patched to record average win, average loss and the longest losing streak, then
`apexalgo_strategy_suite.ipynb` was re-run. Every pre-existing metric came back identical
(155/36.8/2.25/9.6 and 154/35.1/1.41/19.4), confirming the patch changed nothing it shouldn't.
Expressed in R, where R is the risk budget the holdout ran at:

| strategy | trades | win rate | avg win | avg loss | expectancy | worst losing streak |
|---|---|---|---|---|---|---|
| `nas_orb` | 155 | 36.8% | 2.73R (£545.78) | 0.70R (£140.79) | +0.56R/trade | **13** |
| `spx_orb` | 154 | 35.1% | 1.78R (£356.58) | 0.68R (£136.88) | +0.18R/trade | **11** |

Three things follow.

**The 10R target is a rare tail, not the typical win.** Average wins are 2.73R and 1.78R, so most
winning trades are partial session-close exits. This is what invalidated the earlier win-rate
inference.

**A losing streak of 11-13 is normal for these strategies.** This moderates the claim above that
the live streak "crossed the 5% line at 7 trades". That is correct for a run starting from trade
one, which is what the live record was, but over a long sequence runs of this length occur: the
backtest produced an 11-loss run on SPX and 13 on NAS within ~155 trades. Both facts matter. A cold
start of 0-for-12 was genuinely unusual; a 10-loss run appearing mid-sequence later is not grounds
to change anything.

**Independent corroboration of Bug 6.** The backtest's average *losing* trade is 0.68R, not a full
1R, because many losers are flattened at the session close before reaching the stop. Live losing
trades averaged 0.98R — full stops, every time. Live losses were running about **45% larger than
the backtest's**, which is exactly the fingerprint of a broken session-close exit, reached from a
completely independent direction to the log evidence.

Also worth noting: SPX's expectancy of +0.18R per trade is thin. NAS at +0.56R has considerably
more margin. That is directly relevant to any broker change, since SPX is the strategy most likely
to stop working under wider spreads.

---

## PHASE 10 — The sizing mismatch, and moving to spread bet sub-accounts
*(4 August 2026)*

### The account size problem, and the route out
At the £1,000-2,000 balance actually planned for real money, none of the three strategies could
size a position on an Oanda CFD account, which reports `tradeUnitsPrecision: 0` and
`minimumTradeSize: 1` — whole units only. Research into finer-grained brokers (IG, CMC, Trade
Nation) raised a serious problem: changing broker means changing the price feed, so the entire
backtest would need re-validating against different spreads, and SPX at a thin expectancy might not
survive that.

The resolution was better than switching. **Oanda's own UK spread bet sub-accounts** report
`minimumTradeSize: 0.01` and `tradeUnitsPrecision: 2`, are reachable through the same v20 REST API,
and carry the same instruments. Verified directly against a demo spread bet sub-account:
```
SPX500_USD | minTradeSize=0.01 | unitsPrecision=2 | marginRate=0.05
NAS100_USD | minTradeSize=0.01 | unitsPrecision=2 | marginRate=0.05
US30_USD   | minTradeSize=0.01 | unitsPrecision=2 | marginRate=0.05
```
A same-second pricing comparison on NAS100 showed an **identical 1.00 spread** on the CFD and
spread bet accounts, so the backtest's cost assumptions carry over. Spread betting is also CGT-free
in the UK. One trap worth recording: a token issued *before* a sub-account exists returns
`"The provided request was forbidden."` for that account. The account was briefly believed to be
API-blocked before a freshly issued token proved otherwise.

### The bigger discovery: backtest and live have never sized the same way
Investigating the above exposed that `nas_orb` and `spx_orb` were validated on sizing the live
account could never perform. Cell 6 of the batch-1 notebook reads:
```python
units = min(round(risk_usd / rpu, 2), cap)   # "Oanda CFDs allow fractional units"
if units >= 0.1:
```
That comment is wrong for a CFD account. Three mismatches existed from day one:

| | backtest | live (CFD) |
|---|---|---|
| risk per trade | £200 flat (2% of a £10k baseline) | 0.75% / 1% of running equity |
| unit precision | 2 decimal places | whole units |
| minimum size | 0.1 units | 1 unit |
| session close | 15:45 NY | 15:55 NY |

Compounded, the backtest could afford stops up to ~2,540 points and took every signal; live could
only afford stops under ~93 points on NAS and took a narrow tight-stop subset. **Live was trading a
biased subset of the validated strategy**, which explains the low live trade counts far better than
"the account is too small". This is the same class of fault as Bug 6, present since the beginning,
and larger.

### Re-validation with live-matched sizing
`simulate` was patched to take `risk_pct` (fraction of *running* equity, compounding, as the runner
does) and `min_units`. With defaults it reproduces prior output identically, so published results
still hold. The holdout was re-run once at the live settings (NAS 0.75%, SPX 1.0%, min 0.01):

| | trades | win rate | PF | max DD | avg win | avg loss | streak | MC dd95 | return |
|---|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 155 | 36.8% | **1.70** | 11.3% | £268.11 | £91.51 | 13 | 37.9% | +63.1% |
| `spx_orb` | 154 | 35.1% | **1.40** | 17.0% | £241.79 | £93.22 | 11 | 33.4% | +37.3% |

**Both still clear the survivor bar** (PF ≥ 1.25, max DD ≤ 25%). Notes on what moved:
- **Trade counts, win rates and losing streaks are unchanged** (155/154, 36.8%/35.1%, 13/11). The
  minimum-size gate was never binding *in the backtest* — it took every signal at either floor. The
  whole selection gap was on the live side.
- **NAS's profit factor fell from 2.25 to 1.70**, which is not scaling since PF is a ratio. It is
  compounding: sizing off running equity means position size grows after a winning run, so where
  losses fall in the sequence now matters. Its win/loss ratio dropped from 3.88 to 2.93. Flat-£200
  sizing was hiding real sequence risk. SPX barely moved (1.41 → 1.40) as it compounds far less.
- **Every risk measure improved** (drawdowns, Monte Carlo 95th percentile, average loss), as
  expected when risking 0.75-1% instead of 2%.

Because risk is now a fraction of equity and no trades are filtered, these percentage returns carry
to a £2,000 account unchanged.

### Live changes made
- `runner.py`: `units_precision` and `min_units` config keys (defaulting to 0 and 1, so existing
  CFD configs are untouched); sizing floors to precision rather than truncating to whole units, and
  never rounds up past the risk budget; the session close moved to **15:45 NY** to match the
  backtest, and the check became at-or-after rather than a five-minute window — the old
  `hour == 15 and minute >= 55` gave a second route to riding overnight if the bot disconnected
  across those five minutes.
- `broker.py`: unit comparisons changed from `int(float(...))` to `abs(float(...)) > 0` in
  `has_open_position()` and `close_position()` (see Bug 7).
- Three £2,000 Oanda **spread bet** sub-accounts, one per strategy, each config carrying
  `units_precision: 2` and `min_units: 0.01`. Note a new API token is required after creating
  sub-accounts: a token issued earlier returns 403 for them.

### Bug 7 — fractional positions read as "flat" (found and fixed 4 August 2026)
Introduced by the move to fractional sizing, and caught within hours of it going live.

`has_open_position()` had always tested units with `int(float(...)) != 0`, which was harmless while
every position was a whole number of units. The `close_position()` rewrite for Bug 6 copied the same
pattern when deciding which side to close. Once positions could be fractional,
**`int(float("0.92"))` evaluates to 0**, so any position smaller than one unit was invisible:

- `has_open_position()` returned False while a position was open, so the session close never fired
- `close_position()` built an empty payload and returned True reporting "already flat" without
  closing anything

At a £2,000 balance almost every position is under one unit, so this would have broken the session
close on effectively every trade — Bug 6 again by a different mechanism, with the same symptom of
trades riding to their stops.

**How it surfaced.** The log said `NY close, position already closed.` while a direct query to
Oanda's `/openPositions` showed `"units": "0.92"` open on SPX500. Checking the broker's own record
against what the bot believed is the same technique that exposed Bug 6.

**Fix:** compare units as floats (`abs(float(...)) > 0`) in both places. Verified against the exact
payload the live account returned, plus a 0.02-unit short and a genuinely flat account. Confirmed
live immediately after deploying: `NY close, liquidating.` → `Position closed (longUnits).` →
`Trade closed: WIN exit=7757.90 pnl=+7.99`.

**Lesson:** when a system's assumptions change (whole units → fractional), grep for every place the
old assumption is encoded. `int()` on a quantity is a silent truncation, not a type conversion.

### Incident — restart contamination from wiping state mid-session
Archiving `state_*.json` during an open New York session reset `day_committed` to false. On restart
each runner found that day's 09:30 candle still in its candle history and re-fired the day's entry
at ~20:38 UTC (16:38 NY), hours outside the 09:45 entry window.

- Dow's order was **rejected** by Oanda (`STOP_LOSS_ON_FILL_LOSS` — the stop was already breached by
  current price). The Bug 1 fix meant it committed the day flag before ordering, so it did not
  retry-loop.
- SPX's order **filled**, producing a 0.92-unit long that was not a valid ORB entry. It was later
  flattened for +£7.99 once Bug 7 was fixed.

Neither counts as a live trade. Both were removed from the trade logs. The small residual balance
difference on the SPX account (£1,999.11 rather than £2,000.00) is left as-is and recorded here
rather than reset, since editing a balance to look tidy is exactly what this project exists not to
do.

**Operational rule added:** archive or delete state files **outside market hours only**.
`day_committed` is what prevents a restart re-firing the day's signal; wiping it mid-session makes a
runner act on a stale opening range at whatever time it comes back up.

### The forward test restarts from zero
Everything before this point measured something other than the strategy: first a broken
session-close exit (Bug 6), then a whole-unit sizing constraint the backtest never had. Combined
with the move to £2,000 spread bet sub-accounts, the honest trade count restarts at zero. The
previous 16 trades are archived with a note on what each phase was actually measuring, rather than
deleted.

---

## PHASE 11 — The restarted forward test: first results
*(5-7 August 2026)*

The forward test restarted on the £2,000 spread bet sub-accounts. Trade count and P&L matter far
less at this stage than whether live behaviour matches the backtest, so that is what was checked.

### Trades 1-12 (5-11 August), full detail

| date | strat | dir | R (pts) | result | £ | exit type |
|---|---|---|---|---|---|---|
| 08-05 | dow | LONG | 356.0 | −0.72R | −1.82 | session close |
| 08-06 | dow | SHORT | 219.0 | **+2.04R** | +10.01 | session close |
| 08-07 | dow | LONG | 164.0 | +0.50R | +2.26 | session close |
| 08-10 | dow | SHORT | 78.4 | −1.01R | −4.42 | stop |
| 08-11 | dow | LONG | 169.6 | −1.01R | −3.95 | stop |
| 08-05 | nas | LONG | 138.8 | −1.02R | −12.81 | stop |
| 08-06 | nas | LONG | 286.0 | −0.06R | −1.20 | session close |
| 08-10 | nas | SHORT | 34.3 | −1.01R | −13.14 | stop |
| 08-11 | nas | SHORT | 108.2 | +0.82R | +10.61 | session close |
| 08-05 | spx | LONG | 14.9 | −1.01R | −15.88 | stop |
| 08-06 | spx | LONG | 18.5 | −1.01R | −23.07 | stop |
| 08-11 | spx | SHORT | 10.0 | **+3.05R** | +59.83 | session close |

> **Superseded — see Bug 9.** These 12 trades, and the 26 by 20 August, were all run with a
> live-only minimum-stop filter the backtest never had. The shape comparison below is against a
> filtered variant of the strategy, not the validated one.

**12 trades, 4 wins (33.3%), net +£6.42.** Per strategy: dow 5 trades / 2 wins / +£2.08,
nas 4 / 1 / −£16.54, spx 3 / 1 / +£20.88.

| metric | live (n=12) | backtest |
|---|---|---|
| win rate | 33.3% | 35-37% |
| avg win | +1.60R | 1.78R (SPX) / 2.73R (NAS) |
| avg loss | −0.86R | 0.68-0.70R |
| profit factor | 1.08 | 1.40 (SPX) / 1.70 (NAS) |
| session-close exits | 6/12 | ~half, implied by avg win vs 10R target |

The win rate and the exit-type split are tracking the backtest. Average win is somewhat light and
average loss somewhat heavy, which drags profit factor to 1.08, but all of these sit well inside
what a 12-trade sample can produce. **This is not yet a result**, in either direction.

**Half the exits are at the session close, exactly as the backtest predicted.** Average wins of
1.78-2.73R against a 10R target only make sense if the target rarely fires and most trades are
flattened at the close. Live behaves the same way. Two cases where that exit demonstrably earned
its keep: Dow 08-06 closed at **+2.04R** having never reached its 5R target, and NAS 08-06 closed at
**−0.06R** where a full stop would have cost −1R.

**Four of these twelve trades resolved only because of the Bug 8 fix** (see below), and two of those
were the largest winners in the sample. Before that fix the visible record read 7 trades and
−£42.51.

### Two live-vs-backtest gaps found, neither fixed
- **Dow under-risks badly at £2,000.** Its ideal size on 8 August was 0.019 units, which floors to
  0.01, so it staked **53% of its intended risk**. Under-risking is safe, but Dow's live returns will
  come in materially below its backtest for this reason alone, on top of it already being the
  low-confidence survivor. At a £2,000 balance the 0.01-unit granularity is simply coarse relative
  to Dow's £5 budget.
- **The backtest hardcodes `GBPUSD_RATE = 1.27`** while live uses the real rate (about 1.347 at the
  time of writing). This scales position sizes by roughly 6% and does not affect trade selection or
  percentage returns materially, but it is a real difference and is recorded rather than ignored.

### Batch 9 (exit management) — built, then deliberately deferred
Exit handling is the largest untested lever on the strategy: every one of the 80 tested strategies
varied the *entry*, and the exit has always been a fixed `target_r` or a ride to the close. Code was
written and verified (an engine addition allowing a strategy to move its stop mid-trade, plus
`strat_ny_orb_exit` supporting breakeven, trailing and time-based exits, proven byte-identical to
`strat_ny_orb` when given no exit parameters).

**It was then shelved without being run**, for three reasons:
1. Testing eight variants against the same holdout and adopting the best is picking a winner from a
   grid — the exact practice this project forbids. With eight tries, one would be expected to beat
   the baseline by chance alone.
2. Every exit variant would need implementing in `runner.py`. Two exit-related bugs surfaced in the
   preceding week; adding trailing-stop logic to live trading code now invites a third.
3. The forward test is at trade 7. Changing the strategy before knowing whether the base edge holds
   live would destroy the only clean measurement in progress.

If exits are revisited, the cheap and honest version is a `target_r` sweep alone (3 and 5 against
10), which needs no new code, no engine change and no live changes — `target_r` already exists and
is already config-editable.

### Bug 8 — completed trades silently lost, biased toward winners (11 August 2026)
The most dangerous bug in the project so far, because it corrupted the *measurement* rather than
breaking anything visibly.

**Symptom.** An Oanda push notification reported a stop-loss triggered on the Dow account, but the
dashboard showed no closed trade and the position still open. The runner had been logging
`NO_SUCH_TRADE` every 20 seconds for over an hour (~200 identical errors).

**What the broker actually said.** Oanda's two endpoints disagreed with each other:
- `/v3/accounts/.../transactions/38` → `ORDER_FILL` with `tradeOpened.tradeID = "38"`
- `/v3/accounts/.../transactions/41` → `ORDER_FILL` with `tradesClosed[0].tradeID = "38"`,
  `realizedPL = "-3.9485"`, price 54006.7
- `/v3/accounts/.../trades/38` → **404 `NO_SUCH_TRADE`**
- `/v3/accounts/.../trades?state=ALL` → listed only 8, 16, 24, 32 — no 38

So the transaction stream referenced trade 38 twice with a P&L, while the trades endpoint denied it
existed. **The cause of that disagreement is unknown** and may be a spread-bet-account quirk; it is
not something this project can diagnose from the outside. What is certain is that `TradeDetails`
cannot be relied on, and that the transaction stream is the authoritative record.

**Consequences.** `_check_open_trade` called `get_closed_trade_by_id`, got nothing, and returned
without clearing `open_trade`. That meant: the trade was never written to the trade log, the phantom
open position would have blocked the next day's entry, and the poll loop retried forever.

**Why it was worse than it first appeared.** On restarting with the fix, NAS and SPX immediately
resolved stuck trades too — trade 28 (+£10.61) and trade 31 (+£59.83). So it affected all three
accounts, not just Dow. Critically, **both recovered trades were winners**. Stopped-out trades tend
to resolve normally; the ones that stuck were session-close exits, which skew toward winners. The
bug was therefore **systematically eating wins and keeping losses** — a bias, not just a loss of
data. Left running to the 25-30 trade review it would have produced something like a 15% win rate
against a 35-37% benchmark, and the honest conclusion from that would have been that the edge was
dead. It would have been wrong.

**Fix (deployed and confirmed 11 August 2026):**
- `broker.py`: new `find_trade_close_in_transactions()` scans the transaction stream for
  `tradesClosed[].tradeID` (and `tradeReduced`), returning exit price and realized P&L.
  `get_closed_trade_by_id` still tries `TradeDetails` first and falls back to this on
  `NO_SUCH_TRADE`.
- `runner.py`: a failed close lookup no longer retries indefinitely. It alerts at 5 attempts and
  gives up at 30, clearing the trade with a loud "MISSING from the trade log, reconcile by hand"
  alert, so an unresolvable close can never block trading or flood the log.
- Verified against the exact transaction payload from the live account: resolves to exit 54006.7,
  P&L −3.9485. Confirmed live on restart, which recovered the two stuck winners above.

**Lesson (same as Bugs 6 and 7):** the bot's belief was checked against the broker's own record, and
they disagreed. That check has now found three separate bugs in one week. It should be routine, not
occasional. A secondary lesson: when an external API is the source of truth, do not depend on a
single endpoint's view of it.

**Missing trade recovered by hand.** The 11 August Dow trade predated the fix and was added to
`tradelog_dow-orb.csv` manually from the transaction record
(entry 54178.20, exit 54006.70, 0.03u, −£3.95).

### Bug 9 — a live-only stop filter that halved the average win (20 August 2026)
Found during the 25-30 trade review. The live runner had a gate the backtest did not:

```
Skip: stop too tight (0.020% < 0.100%)
```

`runner.py` skipped any setup whose stop was under 0.1% of price (`min_or_fraction = 0.0010`).
The backtest engine has no such filter — it checks only `rpu > 0` and `units >= min_units`. So
**every live trade since 5 August was a filtered subset of the validated strategy.**

**Origin.** The gate came from the Bug 1 fix (19 June 2026), where a tight opening range ballooned
position size on the old whole-unit bot. Reasonable then; carried into the new runner; never added
to the backtest.

**Why it mattered so much.** R is defined by the stop distance, so a tighter stop produces a larger
R multiple for the same price move and puts a fixed 10R target closer in price terms. Tight-range
days are structurally the ones most likely to run to target. The filter removed exactly those.

**Measured on train+validation** (holdout deliberately not used — it has been opened twice already):

| | no filter | 0.1% filter | change |
|---|---|---|---|
| `nas_orb` PF | 1.83 | **1.43** | −22% |
| `nas_orb` avg win | £374.71 | £180.39 | −52% |
| `nas_orb` total P&L | £26,362 | £7,929 | −70% |
| `spx_orb` PF | 1.51 | **1.13** | −25% |
| `spx_orb` avg win | £456.39 | £201.02 | −56% |
| `spx_orb` total P&L | £19,799 | £2,514 | −87% |

**SPX at PF 1.13 would fail the 1.25 survivor bar.** The filter turned a validated strategy into
one that would not have passed.

Note the trap in those numbers: the filter *improves* win rate (33.3%→38.4% on NAS, 27.9%→34.4% on
SPX) and nearly halves NAS's drawdown. On headline stats it looks like an improvement. It just makes
far less money. A clean demonstration of why win rate is meaningless without profit factor.

**The live evidence agreed.** Across the 26 trades to 20 August: **0 hit target**, average win
1.10R against a backtest 1.78-2.73R, and a win/loss ratio of 1.48x. The filtered backtest's ratios
are 2.29x and 2.16x, against 3.66x and 3.91x unfiltered — live sat closer to the filtered figures,
as it should have, because live *was* the filtered version.

**Fix (deployed 20 August 2026):** `min_or_fraction` default changed from 0.0010 to **0.0**, and the
gate short-circuits when zero. The gate is kept in the code, documented, and still settable from
config, so it can be re-enabled without a code change.

**Why not just soften it to 0.02%?** Tested: 0.02% preserved profit factor (1.78 and 1.47, −3%) but
still cost **18% of NAS's P&L and 35% of SPX's**. Expensive insurance against a risk that no longer
exists: the margin cap now limits a degenerate fill to ~2.6 units on SPX at £2,000, risking under £1
on a 0.5-point stop. Bug 1 was margin *overflow* on a bot with a forced 1-unit minimum and no margin
cap; both of those are gone. One oddity worth recording: at 0.02% SPX's drawdown got *worse*
(27.9%→38.4%) despite removing only 32 of 459 trades, which is sequence noise and a reminder the
filter does nothing reliable for risk.

**Consequence.** All 26 trades measured the filtered strategy, so the forward-test count restarts
again. Third restart, each for a cause established by evidence rather than a guess.

**Pattern worth naming.** This is the fourth live-vs-backtest mismatch (Bugs 6, 7, 8, 9), all found
by the same method: compare what the broker and the backtest actually do against what the bot
believes. None were found by reading code or watching the dashboard. A standing rule now: whenever
live results diverge from backtest in *shape* rather than magnitude, look for a rule that exists on
one side and not the other.

---

## PHASE 12 — Clean measurement boundary, and the fourth restart
*(23-24 August 2026)*

### The reset (23 August)
With Bug 9 fixed, the live figures the dashboard and the P&L projection sheet were reading still
blended the filtered variant's 26 trades with the post-fix ones. A blended number is worse than a
missing one, so the measurement was reset with a hard boundary at 23 August 2026.

Done outside market hours, per the rule learned on 4 August.

**Archived, not deleted** (`archive/2026-08-21-pre-bug9-reset/`):
- Oanda transaction dumps straight from the broker for all three accounts (84 / 67 / 82
  transactions). These corroborate the local logs independently of the accounts themselves.
- All three tradelogs, state files and status files.

**Baselines moved to actual balances** so P&L and drawdown read from a true zero rather than from a
notional £2,000: nas £1,947.06, spx £2,029.60, dow £2,000.36. The balances themselves were **not**
reset — the money lost to the filtered variant was really lost, and continuity of the broker record
is worth more than round numbers.

**Cost of the filtered run: about £9.50** across the three accounts. (An earlier note in this log
put it at £2.39; that was wrong, because spx started from £2,007.11 rather than £2,000 after the
4 August contamination incident.)

### Why the boundary sits where it does
Three trades were taken on 21 August, after the Bug 9 fix but before the reset. They were archived
rather than carried forward, and the reasoning matters: **all three had stops above the old 0.1%
threshold**, so they would have been taken under the old code too. They are the first three trades
that *could* have benefited from the fix, not the first three that did. "Everything after the reset"
is a defensible boundary; "three trades that happened to fall between the fix and the reset" is not.

### First day of the clean count (24 August)

| strat | stop | stop % | R:R | result | £ | exit |
|---|---|---|---|---|---|---|
| spx | 13.8 pts | 0.180% | 10R | −1.00R | −£21.48 | stop |
| nas | 220.4 pts | 0.761% | 10R | **−0.51R** | −£7.65 | session close |
| dow | 193.5 pts | 0.362% | 5R | +0.13R | +£0.44 | session close |

3 trades, 1 win, −£28.69. Sizing landed at 101%, 101% and 86% of budget (dow low because 0.032
units floors to 0.03 — the known under-risking at this balance).

The NAS trade is the session-close exit earning its keep again: flattened at −0.51R where a full
stop would have cost −1R, saving roughly £7.50 on that trade alone. Across the last six non-stopped
trades, that exit has salvaged or improved five of them.

One caution for later: dow's +£0.44 "win" is a scratch. At 0.03 units and 86% of intended risk, its
outcomes at £2,000 are so compressed that the win/loss label carries almost no information. Its win
rate should not be read as meaningful.

### Bug 9 fix — DEMONSTRATED (28 August 2026)
On 28 August, seven sessions after the fix, SPX finally produced a genuinely tight opening range:
**2.7 points, 0.035% of price**, well under the old 0.100% threshold. Under the previous code that
setup would have been skipped with `Skip: stop too tight`. It traded.

The trade lost £33.30. That says nothing about whether taking such setups is profitable — one trade
cannot — only that the mechanism now works as intended.

Before this, five sessions had passed with no sub-0.1% range, reaching the threshold at which this
log had committed to re-checking rather than assuming. That check was done on 26 August:
`min_or_fraction` defaults to `0.0`, the gate is guarded by `> 0` so it cannot fire, and no config
overrides it. The absence of tight ranges was market conditions, not a broken fix.

### Superseded — the original "not yet demonstrated" note
Three sessions since the fix (21, 24 August) and **not one opening range has come in under 0.1% of
price**. Every setup would have been taken under the old code too, so the fix has shown no
regression but has not yet been proven to do anything.

For context, six sub-0.1% setups appeared in the eight sessions *before* the fix, roughly one every
one to two sessions. Three sessions without one is ordinary variance in range width. If it reaches
five or six sessions with none, the gate should be re-checked rather than assumed disabled. **This
section is to be updated when a tight-range session actually occurs.**

---

## PHASE 13 — The backtest had no margin model
*(28 August 2026)*

### How it surfaced
The same 28 August SPX trade that demonstrated the Bug 9 fix also logged:

```
Margin cap: 10.19 -> 3.92
```

The risk-based size was 10.19 units; the runner took 3.92, risking **£7.86 against a £20.26
budget — 39%**. Every other trade in the sample had landed at 99-101% of budget, so this stood out.

**This is correct live behaviour, not a bug.** 10.19 units of SPX at 3.33% margin needs about £2,628
of margin on a £2,026 account. The trade is physically impossible at full size. The runner's margin
gate (added after Bug 1, which was margin overflow) did exactly its job.

**The problem is that the backtest has no margin model at all.** It assumes the risk-based size is
always available. So on tight-stop days live under-risks relative to the backtest — the fifth
live-vs-backtest divergence found, and the first that is a modelling gap rather than a code fault.

### The threshold, which has a useful property
Margin binds when:

```
stop  <  risk_pct × GBPUSD × price × margin_rate / margin_safety
```

**Equity cancels out.** It is a fixed point distance at any account size:

| strategy | risk | margin binds below |
|---|---|---|
| `spx_orb` | 1.00% | ~6.9 pts |
| `nas_orb` | 0.75% | ~19.9 pts |
| `dow_orb` | 0.25% | ~12.0 pts |

(margin_rate 1/30, safety 0.5 — the live spread-bet account values.)

### Measured (train+validation, `margin_model_patch.py`)
`simulate` was given `margin_rate` / `margin_safety`, defaulting to 0 so existing results reproduce
identically. Run on train+validation only — the holdout was **not** re-opened.

| | `nas_orb` | | `spx_orb` | |
|---|---|---|---|---|
| | no margin | with margin | no margin | with margin |
| profit factor | 1.83 | **1.59** (−13%) | 1.51 | **1.39** (−8%) |
| avg win | £374.71 | £255.85 (−32%) | £456.39 | £311.00 (−32%) |
| avg loss | −£102.32 | −£80.29 | −£116.68 | −£86.55 |
| total P&L | £26,362 | £14,766 (**−44%**) | £19,799 | £11,161 (**−44%**) |
| max drawdown | 23.0% | 16.9% | 27.9% | 23.6% |
| trades capped | 0 | **48 (10%)** | 0 | **116 (25%)** |

**Both still clear the survivor bar** (PF ≥ 1.25, max DD ≤ 25%). The edge survives a realistic
margin model at £2,000.

Three things worth drawing out:

- **Margin binds far more often than expected.** A quarter of all SPX trades are capped. This is a
  routine constraint at this account size, not a rare edge case.
- **Total P&L falls 44% while profit factor falls only 8-13%.** That is the honest cost: the edge
  survives, but far less of it is captured. Holdout-equivalent returns of +263% and +198% become
  +148% and +112%.
- **Drawdown improves**, which is the same trap as the Bug 9 filter: capping size on the
  highest-leverage trades reduces variance in both directions. It looks safer and earns less.

### Consequence: the benchmark was overstated
The figures live was being judged against (NAS PF 1.70, SPX 1.40) assumed margin that a £2,000
account does not have. **The realistic benchmark is NAS 1.59 / SPX 1.39.** *(Superseded by Phase 16:
1.59 / 1.39 were themselves defective-engine output. Corrected: NAS 1.202 / SPX 0.822.)* A modest correction, but
it is the difference between a fair comparison and a flattering one.

### What was deliberately NOT done
- **The margin cap was not loosened.** It is a physical constraint, and Bug 1 was margin overflow.
- **The holdout was not re-opened.** It has been looked at twice. Train+validation establishes the
  size and direction of the effect, both strategies clear the bar, and re-opening the holdout to
  shave a benchmark number is not worth the erosion.
- **The margin parameters were not swept.** `margin_rate` 1/30 and `safety` 0.5 are properties of
  the broker account and of `runner.py`, not tunables.

### Open question, not yet acted on
SPX's tight stops are what make it attractive and also what makes margin bind on a quarter of its
trades. Whether it remains the right instrument at £2,000 is a real question, but not one to answer
at n=15 live trades.

---

## PHASE 14 — Six sessions in, and the average-win gap persists
*(24 August - 1 September 2026)*

### The clean forward test so far

| date | trades | wins | net | notes |
|---|---|---|---|---|
| 24 Aug | 3 | 1 | −£28.69 | nas cut to −0.51R by the session close |
| 25 Aug | 3 | 1 | −£12.99 | spx +0.21R at the close |
| 26 Aug | 3 | 0 | −£36.59 | three stops, all ≈ −1.01R |
| 27 Aug | 3 | 3 | **+£87.87** | all three closed at the session close; nas +3.96R |
| 28 Aug | 3 | 0 | −£20.58 | **first sub-0.1% range traded** (spx 0.035%) |
| 31 Aug | 3 | 0 | −£26.21 | all three flattened at the close, none stopped |
| 1 Sep | 3 | 0 | −£23.62 | three stops; **second sub-0.1% range** (spx 0.050%) |

**Running: 21 trades, 5 wins (23.8%), −£95.61.**

| metric | live (n=21) | backtest benchmark |
|---|---|---|
| win rate | 23.8% | 35-37% |
| avg win | **+1.37R** | 1.78R (spx) / 2.73R (nas) |
| avg loss | −0.85R | −0.68 to −0.70R |
| profit factor | 0.55 | 1.39 / 1.59 |

### Bug 9's fix demonstrated twice
- **28 Aug:** spx opening range 2.7 points, **0.035% of price**. Traded; the old code would have
  skipped it.
- **1 Sep:** spx opening range 3.8 points, **0.050%**. Traded.

Both were also margin-capped (54% and 39% of intended risk), exactly as Phase 13 predicted for spx
stops below ~6.9 points. Two of two sub-0.1% setups have hit the margin cap.

Before the first of these, five sessions passed with no tight range, reaching the threshold this log
had committed to. The gate was verified genuinely disabled on 26 August: `min_or_fraction` defaults
to `0.0`, the check is guarded by `> 0`, no config overrides it. The absence was market conditions.

### The log-spam fix was only half a fix
`_err()` in `broker.py` compressed Oanda's HTML error pages (192,114 characters each) to one line.
But the count on 31 August was still **279 lines from 12 real incidents**, because **oandapyV20 logs
the full failed response at ERROR level before raising** the exception `broker.py` then catches.
`manager.py` had that logger at `WARNING`, and ERROR passes a WARNING threshold, so the library's
dump went straight through untouched.

Fixed by silencing it: `logging.getLogger("oandapyV20").setLevel(logging.CRITICAL)`. Since every one
of those errors is caught and summarised by `_err()`, the library's logging is pure duplication.
Verified on a reproduction: 28 log lines per incident down to 3, with the `_err` summary, trade
entries and watchdog alerts all still present.

### Open: the average-win gap
The one number that has not moved. Live average wins have come in at **1.10R (pre-fix, n=26)**,
**1.37R (n=12)** and **1.37R (n=21)** against a backtest 1.78-2.73R. Three separate samples, two of
them after the Bug 9 fix, all showing the same shortfall.

Win rate at 23.8% on 21 trades is a ~14% outcome against a 36% benchmark, so the losing run itself
is unremarkable and the backtest's own worst streaks were 11 and 13. But the average-win gap is a
different kind of signal: it is a consistent bias, not a run of bad luck, and the identical
signature is what led to Bug 9. **If it is still present at 30 trades it should be investigated
properly rather than attributed to variance again.**

### Also noted, not acted on
On 1 September all three entries fired at **14:01**, about a minute later than every prior session
(14:00:0X). The backtest fills at the open of the 09:45 candle, so a minute's delay is a different
fill price than was validated. Most likely API retries during the outage delayed the poll. Worth
watching; if it recurs it is a live-vs-backtest gap in its own right.

---

## PHASE 15 — Bug 10, and the win-size investigation
*(2-9 September 2026)*

### Bug 10 — a close that reported success and didn't close
On **7 September 2026 (US Labor Day)** the market was shut at 19:45 UTC. Oanda accepted the
session-close order and then cancelled it. No exception was raised, so `close_position` logged
`Position closed (shortUnits)` and returned True with both positions still open.

The broker's own record is unambiguous:
```
151  2026-09-07T19:45:08  MARKET_ORDER   POSITION_CLOSEOUT
152  2026-09-07T19:45:08  ORDER_CANCEL   MARKET_HALTED
```
SPX's position then ran to its stop at 01:38 the following morning. Dow's was still open the next
day and had to be flattened by hand.

**Same failure family as Bug 6: believing the API instead of checking the outcome.**

**Fix (deployed 8 Sep):**
- `broker.py` now inspects the close response for `*OrderRejectTransaction` and
  `*OrderCancelTransaction`, then **re-queries the broker** to confirm the position is genuinely
  gone before reporting success.
- `runner.py` flattens a position left open from an **earlier day** at the first opportunity rather
  than waiting until 15:45. That gap is why Dow sat open overnight: once the date rolled over, the
  close check would not fire again until the following afternoon.
- The failure alert is throttled to once per 30 minutes, since on a market holiday the close can
  legitimately fail for hours.

Verified against the exact 7 September response shape (created, then `MARKET_HALTED` cancel):
returns False where it used to return True. Confirmed working in the normal case on 9 September.

**Underneath this: the backtest does not model market holidays at all.** Thanksgiving, Christmas
and July 4th will all do the same thing. The fix handles it correctly, but holiday behaviour is a
live-vs-backtest difference that has never been measured.

Cost of the bug, honestly: Dow's stuck trade closed **+£12.18**. The market moved our way overnight.
It happened to pay, and that is worth recording precisely because the instinct is to assume a bug
cost money.

### The win-size investigation (the n=30 commitment, finally done)
Phase 14 committed to investigating the average-win gap at n=30 rather than attributing it to
variance a fourth time. At n=38 it was done, by adding an `exit_type` column to the backtest so the
two sides could be compared properly (`patches/exit_type_patch.py`).

**Backtest, train+validation, live-matched sizing:**

| | n | STOP | TARGET | CLOSE |
|---|---|---|---|---|
| `nas_orb` | 465 | 279 (60%) avg −0.985R | 14 (3.0%) avg 10.12R | 172 (37%) avg **+1.841R**, wins **+2.319R** |
| `spx_orb` | 459 | 317 (69%) avg −0.963R | 13 (2.8%) avg 4.54R | 129 (28%) avg **+3.713R**, wins **+4.204R** |

**Live (n=38):** 21 stop (55%) / 17 close (45%) / 0 target.

| | live | backtest | verdict |
|---|---|---|---|
| exit mix | 55 / 45 / 0 | 60/37/3 and 69/28/3 | **matches** |
| stop exits | −1.02R | −0.985R / −0.963R | **matches** |
| avg loss overall | −0.90R | −1.13R / −1.21R | live is **better** |
| session-close wins | **+1.26R** (n=11) | +2.319R / +4.204R | **HALF** |

**The exit mix is not the cause. Stops are not the cause. Losses are not the cause.** The entire
gap is in the size of session-close wins, which is exactly where this strategy's edge lives: the
backtest's CLOSE bucket averages +1.84R and +3.71R, and carries the whole result.

Zero targets in 38 live trades is unremarkable: the backtest only reaches target on ~3% of trades,
so roughly one would be expected in 38.

**Is 11 samples enough to see a mean of 2.32R?** Modelling close-wins as exponential (a heavy right
tail, which is the shape a small sample will systematically understate), an observed mean of 1.26R
from 11 draws sits at about **4% against nas and 0.1% against spx**. Marginal, not dismissible.

**Status: one step short of a conclusion, and deliberately stopping there.** The exponential is an
assumption, not the data. The decisive test is to pull the actual distribution of backtest close-win
R multiples — median, quartiles, and how much of the mean comes from the top few trades — and
compare the live 11 against it directly rather than against a modelled tail.

- If the mean is carried by a handful of 10R+ outliers, 11 trades genuinely cannot see it and the
  right action is to keep running.
- If there is a fat middle and the live 11 sit below it, that is a real divergence to chase into
  fills, entry timing and spread.

**Nothing was changed.** No parameter touched, no target adjusted. Diagnosis only.

---

## PHASE 16 — The engine was wrong, and it had been wrong since survivor selection
*(11-12 September 2026)*

**What I set out to do:** finish the win-size investigation from Phase 15. The live win/loss ratio
had come in at 1.48x / 1.56x / 1.42x / 1.42x across four samples against a backtest 2.6-3.9x, and
the project had committed in writing to investigating at n=30 rather than calling it variance a
fourth time.

### Step 1 — measure the distribution instead of assuming it

Phase 15 stopped one step short on purpose: the 4% / 0.1% probabilities it quoted came from an
exponential model, not from the data. Pulling the real distribution took ten minutes and changed
the question entirely.

| | close-win mean | close-win median | top 10% share of R | mean excl. top 10% |
|---|---|---|---|---|
| `nas_orb` | 1.749R | **1.206R** | 31.0% | 1.340R |
| `spx_orb` | 1.859R | **1.453R** | 31.8% | 1.416R |

(Pre-correction the means were 2.32R and 4.20R, with spx's top single trade alone carrying 28.5% of
all close-win R.)

Live's session-close wins averaged **1.26R**, which is the backtest **median**. Both distributions
are right-skewed, so their means sit in the tail. **There was never a live-side win-size deficit.**
Comparing an 11-trade mean against a population mean that lives in the tail is what produced four
consecutive false readings, and those four samples overlapped in time and partly in trades, so they
were never four independent confirmations.

**Rule out of this: measure the shape before diagnosing the mean.**

### Step 2 — the tail was partly manufactured

The largest pre-correction spx close-win printed **138R against a 10R target**, on a long whose stop
sat 0.3 points *above* its own fill. That is arithmetically impossible unless the engine is broken.
It was.

### Bug 11 — three defects in `simulate`, all predating survivor selection

**11a, the entry bar was never tested against the stop.** `pos` is created at the bottom of the
loop body for bar *i*, while the exit block `if pos:` only runs from bar *i+1*. The high/low of the
bar a trade actually filled on was never checked, so a fill landing past its own stop survived a
full bar. 93 nas and 120 spx trades affected.

**11b, fills on the wrong side of their own stop were traded.** Entry is the next bar's open; when
price reverses between signal and fill, that open can sit past the range edge the stop is on, giving
a LONG whose stop is ABOVE its fill. `apexalgo/strategies/orb.py` lines 90-99 refuse the day
outright (`bad geometry (long rpu<=0)`) and Oanda rejects an order whose stop-loss is on the wrong
side, so **live can never open these.** The old backtest ran the same geometry check
(`if sl >= entry`) but against the 09:45 bar's OPEN rather than the fill, which is precisely how
they got through. The backtest opened 49 on nas and 60-64 on spx, and they were **the most
profitable cohort in the dataset: +£7,001 and +£6,242 against total nets of £14,766 and £11,161.
Roughly half of each strategy's entire backtested profit came from trades that cannot exist.**

**11c, `result` came from which branch fired, not from the P&L.** The `if hit_sl` branch hardcoded
`result="LOSS"`, so 40 of the 49 removed nas trades carried a LOSS label alongside a positive
`pnl_gbp`. Metrics grouping on `result` were wrong; PF calculations reading `pnl_gbp` were not.

Fixed in `patches/entry_bar_stop_patch.py`, with a test harness that runs the old and new engines
side by side on synthetic bars and asserts identical rows via `DataFrame.equals` for every trade the
defects do not touch. Three identical cases, four behaving as intended.

**Result:** `nas_orb` PF 1.534 → 1.096. `spx_orb` 1.344 → 0.812.

I had predicted 1.282 and 1.152, derived by simply removing the wrong-side trades from the old
results. That ignored the 93 and 120 entry-bar stops, which I had claimed would "barely move PF".
They were most of the damage. Recorded because guessing a magnitude before measuring it is how the
original numbers got published.

### Bug 12 — the take-profit was anchored to the wrong price (and it ran the other way)

Found by reading `orb.py` against the notebook line by line instead of assuming they matched.

Live (`orb.py` lines 86-100):
```
entry = entry_candle.c          # close of the 09:45 NY candle
rpu   = entry - sl
tp    = entry + rpu * target_r
```
Both measured from the execution price.

The backtest built `tp` from the 09:45 bar's **open**, then filled at the next bar's open and
measured `rpu` from that fill. The target was therefore anchored to a price 15 minutes before the
entry. A configured 10R target landed anywhere from **0.072R to 63.2R**, mean 4.44R on nas.

Fixed in `patches/tp_at_fill_patch.py`: the order carries `target_r` and the engine builds the
take-profit from the actual fill. Orders carrying an absolute `tp` are untouched, verified by
diffing all 13 strategies: eleven came out byte-identical, only the two ORBs moved. Every TARGET
exit now prints exactly **10.000R, std 0.0**.

**This defect had been SUPPRESSING results**, cashing winners out early. `nas_orb` went back up
1.096 → **1.202**, average win 1.99R → 2.19R. `spx_orb` 0.812 → **0.822**.

**Lesson: a defect can cut either way.** Bug 11 inflated, Bug 12 deflated. I had assumed the
direction as well as the magnitude.

### A divergence I flagged that did not exist

I reported that the backtest entered 15 minutes late, at 10:00 NY, against a documented 09:45.
Wrong. Live decides on the 09:45 candle and executes at its **close**, which is 10:00 NY; the
backtest signals on the 09:45 bar and fills at the 10:00 open. Same moment. Recorded because a
false alarm costs real time and belongs in the record alongside the real finds.

### Where it landed

| | trades | win rate | PF | max DD | MC dd95 | avg win | avg loss | streak | WF | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | 1.202 | 19.6% | 41.0% | 2.19R | −1.10R | 11 | 4/6 | fails PF (bar 1.25) |
| `spx_orb` | 399 | 27.8% | 0.822 | 44.9% | 79.2% | 2.23R | −1.20R | 18 | 2/6 | fails all three |

- **`spx_orb` is dead.** Dropping its top 3 wins takes PF to 0.720.
- **`nas_orb` is marginal, not dead.** It misses the PF bar by 0.048. But its realised 19.6%
  drawdown is partly sequence luck: the bootstrap 95th percentile is **41.0%**, which is not
  something to sit through on a £2,000 account. Dropping its top 3 wins takes PF to 1.087.
- **`dow_orb` is void**, not failed. It has never been run on this engine, and its batch-8 figures
  came from a `metrics()` function whose R multiples never reconciled (PF 3.10 at a 9.9% win rate
  implies wins 28x losses, impossible against a 5R target).
- **The live −£129.24 over 38 trades at PF 0.56 is consistent with the corrected backtest.** It no
  longer needs a story.

### What it cost, and the unresolved item

The holdout has been looked at twice, once on the defective engine and once on the partly-corrected
one. It is spent. Train+validation has driven three engine revisions. **There is no clean in-sample
data left to make a decision with.** A `raise RuntimeError` now guards the holdout cell, and it
caught the v3 Run All, which is the only reason a third look did not happen.

**Unresolved:** spx had 459 trades pre-correction and 64 rejected as wrong-side, which should leave
395, but v3 reports 399. Four trades are unaccounted for. The candidate explanation is positions
that rode overnight on v1 and blocked the following day's signal, now freed up by earlier exits.
**Not verified, and not to be written up as fact.**

Also cleaned up: a notebook cell had been silently setting `RISK_GBP = 100.0` partway down, so every
result below it depended on execution order. Removed.

`simulate` now reports `rejected_wrong_side`, `entry_bar_stops`, `entry_bar_targets`,
`skipped_tight` and `margin_capped` on every run. On the ORB strategies `rejected_wrong_side`
should read 49 (nas) and 64 (spx); if it reads 0, the correction has not loaded.

**Nothing was changed to make a number look better.** No parameter touched, no target adjusted, no
risk raised. `target_r` 5 gives 1.06 and `None` gives 1.10 against 10's 1.202, so 10 is already the
best of three on this data and re-picking it would be the exact overfitting the protocol exists to
prevent.

### The research package had the same bugs, plus two of its own

`apexalgo_research/` lifted its engine from the notebooks in August, so it inherited Bugs 11a/b/c
and 12 wholesale. Its `results/results.parquet` from 8 August is **void**, not stale, and was
deleted. Patched with a `legacy_bugs=True` flag that reproduces the defects exactly, so the 16
regression checks proving parity with the notebook engines still pass unchanged rather than having
to be thrown away.

**Two further defects, both in the statistics layer:**

- **The train/holdout split was a row-count fraction.** `int(len(df) * 0.75)` is correct for one
  instrument and wrong for a pool, because instruments have different amounts of history and each
  one's boundary therefore lands on a different calendar date. On the test fixture the old cut put
  two instruments eight months apart. Now a fixed `SPLIT_DATE`.
- **p-values assumed independent trades.** A t-test on pooled trades from four indices firing off
  the same 09:30 open treats one morning as four observations. Fixture of 4 instruments x 250 days:
  unclustered p = 0.0106, day-clustered p = 0.1251. **A factor of 11.8.** The FDR gate, the single
  thing in this system designed to stop mass testing manufacturing survivors, was being handed
  p-values an order of magnitude too small on every pooled config. `pval_unclustered` is kept
  alongside so the inflation stays visible rather than being quietly corrected away.

Also added `DATA_START` per instrument and `assert_real_quotes()`, which raises rather than warns,
after finding that Oanda's index CFD history before 2012 is backfilled from an index feed with
bid == ask == mid. Eight years of zero-spread candles. **(Superseded 13 September 2026: the boundary
is 2012-02-29 and the block is eight weeks, not eight years. See Phase 17, Bug 15.)** Syncing the full history and running a
campaign on it would have produced beautifully validated strategies built on free fills, with
nothing in the output to reveal it.

**The number worth keeping:** the funnel's positive control plants a guaranteed ORB edge in
synthetic data. On the corrected engine it still clears all ten gates, but its profit factor fell
from 2.538 / 3.06 / 3.588 to **1.654 / 1.789 / 1.800**. A deliberately-inserted, known-to-exist edge
scores 1.8. `nas_orb` was claiming 1.59 on real market data.

*(The control clears **eleven** gates as of 13 September 2026: `costs_measured` was added. Its
figures are unchanged and it still passes the stricter clustered `bootstrap` and `deflated_sharpe`.
See Phase 17, Bug 14.)*

---

## PHASE 17 — Four more defects, and the first honest campaign
*(13 September 2026)*

**What I set out to do:** write down the `SPLIT_DATE` and trial-count decisions, sync fresh data,
run a campaign. Three lines. Four defects turned up first, and **three of the four were the same
mistake as something fixed the day before, sitting in a place that was not checked.**

### Bug 13 — the walk-forward gate still split by row count

Phase 16 corrected the train/holdout split from `int(len(df) * 0.75)` to a fixed `SPLIT_DATE`, and
that fix landed in `load()` and `unlock_holdout()`. `gate_walk_forward` was never looked at. It
still did `size = len(d) // (n + 1)` per instrument and then pooled window `w` across the family, so
NAS100 (2012) and US2000 (2014) had their window 3 in different years and were being summed as one
period. On a fixture the old cut put window 3 at **2015-09-23 for the long instrument and 2018-09-25
for the short one**. Windows are calendar spans now and `wf_edges` is recorded on every result.

### Bug 14 — the day-clustering fix reached only one of three places

Phase 16's headline statistical fix was clustering p-values by day, the 11.8x one. `bootstrap_pf`
and `deflated_sharpe` consume the same pooled trades, make the same independence assumption, and
were not touched. **Both erred permissive**, which is the direction that matters.

Deflated Sharpe uses `n = len(pnl)` and `v = 1/n`, so four indices firing off one 09:30 open inflate
the observation count fourfold, halving the noise bar and doubling the z-score at the same time. On
a 1000-day x 4-instrument fixture, on an identical Sharpe: unclustered gives a bar of 0.0531 and
DSR 1.0000, a **PASS**; clustered gives 0.1063 and 0.8296, a **FAIL**. Gate 9 is the single gate
built to stop mass testing manufacturing survivors, and it was being handed four times the evidence
that existed. Bootstrap was the same shape with a smaller effect, `pf_p05` 0.921 iid against 0.870
by day block.

Both take a `cluster` argument now. The unclustered path is bit-identical to the original across
nine seed/size combinations, verified, so historical figures stay reproducible.

### Bug 15 — `DATA_START` was wrong by eight weeks, and `sync` could never repair it

Three instruments came back at 1.1% zero-spread after syncing from 2012-01-03. Scanning the **full
files** instead of sampling found the backfill runs 2012-01-03 to 2012-02-28 and stops dead: 951 H1
bars and 3,683-3,684 M15 bars on NAS100, SPX500 and US30, byte-identical boundaries across three
separate instruments, median volume 55 against 786 on the real bars. **Real Oanda bid/ask history
for the US index CFDs begins 2012-02-29.**

> **This supersedes Phase 16**, which recorded the boundary as 2012 and described it as "eight years
> of zero-spread candles". It is eight weeks, for three instruments. US2000 (2014-01-02) and XAU
> (2006-03-20) scan completely clean.

**The method is the lesson, not the date.** Phase 16's measurement sampled 2000 candles per era, and
an eight-week block inside a fourteen-year file is invisible to that. Per-era sampling is exactly
the kind of technique that gets reused without being re-examined.

Two isolated zero-spread M15 bars survive past the boundary, both outside every cash session used
here. Two bars in 341,000. **Left in deliberately:** stripping interior rows would break the bar
sequence every rolling indicator depends on.

Moving `DATA_START` forward repaired nothing, because `sync()` only refetched when a cached file
started *later* than requested. The synthetic prefix therefore survived every resync and the file
failed the quote check permanently. Confirmed by test before patching rather than assumed.

### Bug 16 — `data_tag` was a constant, so the trial counter froze

`data_tag` was `f"{data_dir}@{sorted(frames)[0][1]}"`, which evaluates to the constant string
`data@H1`. `config_hash` could not see `SPLIT_DATE`, the date range, or which instruments loaded, so
a resync produced identical hashes, `drop_duplicates(keep="last")` overwrote the old rows, and the
cumulative trial count never moved. The arithmetic was `prior_rows + len(cfgs)`, which double-counts
the first rerun and then freezes. Fingerprinted and hash-set based now, verified across three runs.

### Also: `sync.py` could not do what the protocol told it to

The written protocol said "sync with `start=None`". There was **no such path**. `--start` defaulted
to `2015-01-01` and an empty string produced the literal `"T00:00:00Z"`. Following the protocol
would have silently discarded 2012-2014 for every index and 2006-2014 for gold.
`assert_real_quotes()` also ran *before* `df.to_parquet`, so a failure binned the fetched candles and
killed every instrument later in the loop. The write-first fix earned itself back on the first real
sync: six files failed the check and 2.28M bars survived.

### The decisions, recorded before anything ran

- **`SPLIT_DATE` stays 2022-01-01.** Nothing had been run against it, so there was no result to fit
  it to. Ten years in, 4.7 out. It keeps March 2020 inside the studied sample, because a one-month
  volatility outlier landing in a one-shot holdout would dominate the holdout PF of every breakout
  config ever tested. The strongest reason is the fourth: every alternative date requires reasoning
  about what the post-2022 data contains, and that reasoning is a soft look at the holdout.
- **`PRIOR_TRIALS = 117`.** Batch 8 was recorded in the backtest log as "re-sizing of batch 7" with
  no number. It was 3 instruments x 2 rr levels x 4 risk levels = **24 grid cells**. So the honest
  prior is 80 + 24 + 13, not 80. All 24 counted even though PF is invariant under risk scaling,
  because selection ran across all 24 rows on drawdown. Sensitivity neighbours excluded and recorded
  as excluded: they can only reject a config, never be selected as one.
- **Guessed execution costs became a gate.** Slippage and financing are measured for five
  instruments and estimated for thirteen, and `costs_estimated=True` was a bracket in a print
  statement. `gate_costs_measured` runs first and refuses. That drops `eu_index` and `apac_index`
  (730 configs instead of 1460) and **defers DE30 and JP225**, which were meant to be the
  independent test of the ORB idea. Testing them on a guessed spread measures the guess.

### The campaign

730 configs, 72.5 minutes, `data_tag data@split=2022-01-01@d850cab9`. **Zero survivors.** 697 died
at `profit_factor`, so gates 5 through 11 got no exercise at all. **The holdout was not opened and
its audit file is untouched.**

Zero survivors is worth nothing on its own, which is the part that nearly went unexamined: it is
also what a broken engine produces and what a broken universe produces, and both had already
happened that week. The denominator is where the information is. Median PF **0.576**, best **1.011**,
and a **negative per-trade Sharpe on 717 of 718 configs**. That is too uniform and too bad: a
zero-edge strategy paying real costs should land near 0.90-0.98.

`cost_decomposition.py` re-runs one config per entry with each cost component switched off, ending
with a `mid` column that has zero spread, zero slippage and zero financing. On the real files `mid`
comes back at **1.004, 1.070 and 1.010** across NAS100 M15, NAS100 H1 and XAU H1. Cost as a share of
risk is 30.6% / 14.8% / 7.4%, which explains the whole H1-beats-M15 pattern.

**Two conclusions, and the second matters more.** The engine is clean: `mid` near 1.0 is what a coin
flip returns, so zero-cost strategies are not losing money on price movement and the 730 results
stand. But **there is no edge underneath the costs either** — if cost were burying a real edge, `mid`
would sit at 1.3 and `full` would be scraping 1.05. XAU H1 already pays only 7.4% and still cannot
clear 1.0 on most entries. **Cutting a 30% drag to 7% on a strategy with no raw edge just loses
money more slowly. "Trade H1 instead" is not a conclusion this supports.**

**Recorded because it nearly went the other way.** The first version of the decomposition returned a
confident "NOT COSTS, the campaign is void" verdict. The fixture was building bars with the high
below the open, which is an impossible candle. It was caught because a 169% cost-to-R ratio was
obviously nonsense. **A diagnostic needs its own sanity check as much as the thing it diagnoses.**

### The open question this created

`nas_orb` measured PF **1.202** on corrected engine v3. Here `session_orb` tops out at **0.707**
across a pooled family with a median of 0.559. The instrument sets and date ranges differ, and 1.202
was the survivor of a selection over 80 candidates while 0.707 is an unselected maximum, so it is
not a contradiction. But `nas_orb` is the only uncontaminated live evidence source in the project
and its number sits well outside the distribution its own family produces. **The reason is not
known.** It needs resolving before 25-30 live trades accumulate and get read as meaningful.

### A phrasing correction that runs through these docs

**"80 tested, 3 survived" is wrong, and appears in several places above.** It is 80 tested, 3
**selected**, and 0 survived. `nas_orb` at 1.202 against a 1.25 bar is a marginal failure kept
running as a live experiment, not a pass. Historical entries are left as written; this is the
correction.

---

## PHASE 18 — The gap that was never a gap, and an era problem in the cost model
*(13 September 2026, evening)*

**What I set out to do:** explain why `nas_orb` measured PF 1.202 while the Phase 17 campaign put
the same entry structure at a 0.559 median. I had written it into five documents as unexplained.

### It was never a gap. The date ranges do not overlap.

```
v3 notebook   DATA_START = "2024-01-01T00:00:00Z"   DATA_END = "2026-06-01T00:00:00Z"
campaign      train+validation                       2012-02-29 .. 2021-12-31
```

Zero overlap, in either direction. Two measurements of different decades. **Calling it unexplained
was a failure to check the date range before comparing two numbers**, and it cost a doc update that
had to be corrected the same evening.

### The finding that actually matters: the research holdout is not clean

`SPLIT_DATE` is 2022-01-01, so everything from 2022 onward is holdout. **The entire v2 and v3
notebook dataset sits inside it** — 13 strategies, the sensitivity grids, the walk-forward, and
batch 9's 13 re-runs, all on data the research package now classifies as holdout.

The "two looks" figure in these docs, and the `RuntimeError` guard in the notebook itself, refer to
the **notebook's own** internal holdout: the last 25% of its range, roughly 2025-11 to 2026-06. A
different window entirely.

`SPLIT_DATE` was chosen on 12 September, after that work, so nothing was violated at the time. The
consequence is unaffected by that: **for NAS100 and SPX500 opening-range breakouts the research
holdout has already been mined dozens of times.** `holdout_audit.jsonl` reads zero and is
meaningless for those instruments. Anything unlocked there is not out-of-sample evidence.

### Attributing the remainder (`nas_gap.py`)

Run on NAS100 M15, 2012-2021, train+validation only, one variable at a time:

- **Pooling is not the cause.** Pooled `us_index` 0.593 vs NAS100 alone 0.494. Pooling *helped*.
- **Parameters are not the cause.** rr 3 / 5 / 10 / session_close gave 0.479 / 0.499 / 0.494 /
  0.480. Flat. `rr=10` is not special, which matches the notebook's own 1.06 / 1.202 / 1.10 grid.
- **Sizing is not comparable.** Flat £15 gave 0.494 on 2,225 trades; 0.75% compounding gave 0.401 on
  **867**. On a losing series the equity shrinks, size falls under `min_units`, and signals get
  skipped. Different samples, so the PF difference cannot be read as a sizing effect.

What is left is a monotonic time trend on an unchanged config: 0.515 in 2012, 0.290 in 2013, rising
to 0.834 in 2020 and **1.083 in 2021**. The notebook's 1.202 sits exactly where that line points.

### Why the trend exists: half cost artefact, half not (`cost_era.py`)

NAS100 rose 5.5x across the period and the ORB stop distance grew 6.2x with it, while
`STOP_SLIPPAGE` is **4.0 points, fixed**, measured from recent live fills. Cost as a share of risk
therefore fell from **57.5% in 2012 to 10.6% in 2021**, a 5.4x fall, with
`corr(cost/R, PF) = -0.753`.

**At 2012's 8.7-point stop, the slippage constant alone is 46% of R.** That is a 2026 measurement
applied to a market that no longer exists.

Re-running each year with slippage as a fixed fraction of price instead (2.74bp, anchored on 2021):
**the trend retains 46% of its slope.** So roughly half was the cost artefact and roughly half
survives it. Neither explanation wins, and that is the answer rather than a failure to find one.

**A prediction of mine was wrong and is recorded as such.** I expected the real quoted spread to be
flat in points. It steps instead: ~0.8 to 2017, 2.0 from 2018, 1.7 from 2020. Discrete changes in
how Oanda quoted the instrument, which the proportional model does not capture either.

### What it licenses, which is very little

`nas_orb` is unmoved: 1.083 and 1.202 both fail the 1.25 bar, and both come from the cheap-cost end
of the period. **`STOP_SLIPPAGE` is not being changed** — it is a measured constant, and replacing
it with a price-proportional model on one diagnostic swaps a measurement for a guess that happens to
improve results. The campaign's decade average is pessimistic by an amount this work cannot
quantify. The surviving 46% is not evidence the market changed; it is half a trend measured against
a counterfactual invented for the purpose.

---

## PHASE 19 — Bug 17, the stopping rule, and three of my own false alarms
*(18 September 2026)*

**What I set out to do:** decide whether to keep nas-orb running or stop it, and document where it
stands. Four anomalies were raised against its dashboard figures. **Three of them were my own
errors.** One was real and is Bug 17.

### Bug 17 — every percentage on the dashboard was understated fivefold

`compute_stats()` in `dashboard.py` built its equity curve from a hardcoded baseline:

```python
# equity curve from baseline
base = 10000.0
```

10000.0 is `runner.py`'s default for an UNCONFIGURED strategy. It has nothing to do with a real
account. nas-orb runs on a `baseline_equity` of 1947.06, so everything divided by that baseline was
out by a factor of 5.14:

| displayed | actual |
|---|---|
| gain -0.68% | **-3.48%** |
| max drawdown 0.8% | **4.30%** |
| monthly -0.1% / -0.57% | **-0.53% / -2.96%** |
| equity curve starting at 10,000 | starting at 1,947.06 |

Absolute figures were never affected, because none of them divide by a baseline: P&L, profit factor,
win rate, expectancy, average win and average loss were all correct throughout.

**The kill switch was NOT affected**, and that was the thing worth checking first. `runner.py` reads
`baseline_equity` from the config for its drawdown calculation, and all three configs set it
correctly (2000.36, 1947.06, 2029.60). The project's rule that displayed drawdown and the kill
switch stay separate numbers held; one of the two was simply dividing by the wrong denominator.

**The first fix was wrong and was deployed before anyone noticed.** It resolved the config through
`config_path(name)`, which builds `<CONFIGS_DIR>/<name>.json`. On this deployment the config
FILENAMES do not match the strategy names: `nas.json` holds `"name": "nas-orb"`. So the lookup found
nothing, and a bare `except Exception` returned the 10000.0 default, meaning **the fix silently
reproduced the exact bug it was meant to repair.** It was caught from a dashboard screenshot still
reading 0.8% after deployment, not by any check built into the patch.

The working fix resolves through `read_configs()`, which globs the directory and keys on the `name`
FIELD INSIDE each file, which is the mapping the rest of the dashboard already used. Every fallback
path now logs a warning naming the strategy and the reason. A silent fallback is what let the
original bug survive for weeks: absolute figures stay correct, so nothing looks broken, and only the
percentages quietly lie.

Tested against a fixture replicating the VPS layout exactly (`configs/nas.json` containing
`"name": "nas-orb"`, plus a stray `.bak` the glob must ignore), plus a strategy with no config and
one with `baseline_equity: 0`. Both fall back and both log. A fake token in the fixture config
confirmed nothing but `baseline_equity` is read and nothing from that file reaches the browser.

Confirmed live on all three strategies: nas-orb 0.8% to **4.3%**, spx-orb 0.9% to **4.4%**, dow-orb
0.2% to **0.8%**, each being the same peak-to-trough over the correct baseline.

**A second, unrelated hazard found in the same code path and deliberately NOT fixed here:** the
config save route still writes to `config_path(name)`. Editing nas-orb through the dashboard would
therefore create `nas-orb.json` alongside the existing `nas.json`, both containing
`"name": "nas-orb"`. `read_configs()` would load both and whichever the glob returns last would
silently win, and the manager watches that directory. Not currently triggered, no `nas-orb.json`
exists, but it is one click away. Left for its own change rather than folded into a display fix.

**Latent version of the same thing:** `dashboard.py`'s strategy-creation form defaults
`baseline_equity` to 10000.0, and `runner.py` defaults to the same. A strategy created without that
field on a small account would have `peak_equity` seeded at 10,000, never exceed it, and compute
drawdown as roughly 80% on the first balance read, tripping the 30% kill switch immediately. Not
currently triggered because every config sets the field. Worth removing the default entirely.

### Three false alarms, recorded because the rate matters

1. **"The balance does not reconcile, GBP 52.93 is missing."** It reconciles. The strategy was reset
   on 21 August with `baseline_equity` carried forward at 1947.06, and `1947.06 - 67.82 = 1879.24`
   against a displayed 1879.25. I raised it before looking at the archived trade logs.
2. **"The n=26 entry in the backtest log is mislabelled."** It is not. The table contains a row
   reading `pooled profit factor | 0.93`, and the section already documented the 23 August clean
   boundary and the Bug 9 reset that caused it. I sent the operator to the server to establish
   something that was already written down. The only real improvement was a clarifying line on the
   header, added as a clarification and explicitly not as a correction.
3. **"nas-orb's 1.202 is unexplained"** (Phase 18, the previous session). A date-range mismatch,
   closed in ten minutes once checked.

A fourth, of a different kind: **the first fix for Bug 17 was shipped broken**, resolving configs by
a filename convention that does not hold on this deployment, and failing silently into the original
wrong value. Assumed rather than verified, and the verification was a screenshot from the operator.

**The pattern in the first three: asserting a discrepancy before reading the available record.** Against
Bugs 13 to 16, which were real and were found by reading code carefully, this is the opposite
failure and it costs the operator time on the server for nothing.

### The nas-orb stopping rule, recorded before the trades are observed

19 trades as of 17 September. Average win 28.26 against average loss 12.06 is 2.34:1, so breakeven
is a **29.9% win rate**. Observed 21% is four wins where 5.7 were expected, and
`P(4 or fewer in 19 | p=0.299) = 28.5%`. That is not evidence of anything. The 0/6 on shorts is an
11.9% event.

**At exactly 30 clean trades: below PF 1.00 stop and archive; 1.00 to 1.25 gets ONE extension to 60
and no more; 1.25 or above continues as a re-validation candidate.** Plus a circuit breaker at any
count if live behaviour stops matching the backtest.

**These thresholds are fixed and do not move**, including if the era-aware cost model raises
nas-orb's backtested figure above 1.25. Full detail in `BACKTEST_LOG.md`.

### Holdout scope

The v2/v3 notebooks ran entirely inside the research holdout window, and the live strategies were
selected on it. But that burns part of the config space, not all: `session_orb` on `us_index` and
`donchian`/`ema_cross`/`rsi_fade` on `metals`. `ibs` and `gap` are clean on both families, and the
crossover cases are clean in the family they were not tested on. Table in `BACKTEST_LOG.md`, and it
should be checked before any future unlock.

---

## PHASE 20 - The cost model dies, and takes the edge question with it
*(19 September 2026)*

**Pre-registered first.** `docs/COST_MODEL_PREREG.md` was written and committed before a single
measurement ran, because every plausible fix to the slippage constant makes backtests look better
and that is the direction this project distrusts most. The outcome is the one that file listed as
permitted.

### The cost model: NOT CORRECTABLE

Slippage was split into a GAP component (measurable from candles at every era) and an EXECUTION
component (invisible in OHLC, assumed constant). Measuring the gap killed the design:

**The 99th percentile gap is smaller than the 4.0 constant in every year, on both instruments.**
Gold's session-open gap is 0.00 across all sixteen years. These are continuously traded CFDs and
they barely gap, so the measurable half is almost none of the cost and the assumed half is nearly
all of it. **That inverts the premise the whole approach rested on.**

**Condition 1 failed on the first result.** A gap-based model lowers slippage in every year without
exception, which is exactly the fingerprint the condition exists to catch.

**Condition 2 could not be evaluated.** The transaction dump yields 7 paired NAS100 stop fills:
median 0.40, mean 9.50, max 57.10. Real slippage is near zero most of the time and occasionally
enormous, and 4.0 sits between median and mean. Seven observations cannot validate a constant.

**The era effect is real and largely not an artefact.** Spreads stayed flat in points while NAS100
quintupled and its bar range grew 6.2x, so cost genuinely shrank relative to risk taken. Cost/R
falls under every candidate model and its correlation with yearly PF barely moves (-0.745 fixed,
-0.697 proportional, -0.639 gap-based).

### The finding that made it moot

If cost/R fell from ~200% to 39%, a zero-edge strategy improves too, drifting toward its zero-cost
profit factor of 1.0. Running each half with every cost removed:

**NAS100, zero-cost PF 1.059 early and 1.066 late, both intervals containing 1.0. Zero-cost moves
+0.007 across the decade while full-cost moves +0.288.**

**There is no edge, there never was, and the whole decade trend is the cost drag shrinking.** That
closes `nas_orb` completely: 1.202 on the 2024-25 window is a coin flip surfacing, not an edge
emerging. And it makes the cost model irrelevant to strategy selection, because a better cost model
changes which years look bad and cannot manufacture an edge that was never there.

XAU's late half came in at 1.197 with a 90% interval of [1.070, 1.335], excluding 1.0. **Not
evidence:** four intervals were computed at 90%, so `1 - 0.9^4 = 34%` chance of at least one
exclusion under the null; the exclusion is marginal; and full-cost is 0.585 against a 1.25 gate.
Recorded as a direction for a future campaign, not as a result.

### Three design errors, and they share a signature

1. **A trend fitted to ten yearly profit factors reported "an edge emerged" on a true null.** Yearly
   PF from ~200 trades has an sd of 0.27, the same size as the effect being looked for.
2. **The fixture was wrong twice, both times built to resemble NAS100 rather than to isolate the
   thing being tested.** A 5.5x price rise makes the series trend, and a sustained uptrend IS a real
   edge for a breakout strategy, so the "null" had an edge by construction.
3. **The verdict logic compared NaNs** and printed "a signal is present" on zero trades, because
   every NaN comparison is False and the logic fell through to its most confident branch.

All three were caught by testing against fixtures before running on real data. **The general lesson
is that a measurement tool needs a null and a positive control before it is trusted**, the same
standard the funnel itself is held to, and two of the three errors were in the control rather than
the tool.

---

## PHASE 21 - Supply and demand, and the shape of an empty space
*(19 September 2026)*

**950 configs, 105.5 minutes, zero survivors.** Cumulative trial count 1,081.

### The hypothesis and why it was worth testing

Phase 20 found cost as a fraction of risk was the binding constraint: 30.6% on NAS100 M15 against
7.4% on XAU H1, the difference being stop width. Supply and demand stops beyond a zone edge, which
should be structurally wider.

**The expectation was wrong and the code recorded that before the run.** The stop is roughly the
zone width, capped at `base_atr` x ATR, which at 1.0 is TIGHTER than donchian's 1.5. `base_atr`
became a tested variant rather than a default, so the claim was measured instead of assumed. It did
not hold: `supply_demand` landed mid-pack at a median PF of 0.580, below `donchian` at 0.725.

### The finding

**Adding 220 configs, a 30% larger search space, left the maximum PF at 1.011, the same config as
before, and moved the median from 0.576 to 0.577.** Per-trade Sharpe positive on 1 of 938.

When a space grows by 30% and the best result does not move at all, the space is empty.

### Two things the primitive's tests caught before any campaign

1. **The zone fired on the impulse bar itself.** The impulse begins inside the base, so its low is
   trivially in the zone. That is the departure, not the retest, and it turned "buy the retest" into
   "buy the impulse". Found because a zone broken clean through still fired: it had already
   triggered. `ready` moved to j+2.
2. **A sensitivity neighbour produced ZERO zones.** `impulse_atr` 3.0 at `base_atr` 1.0 yields
   nothing in 20,000 bars. A neighbour with no sample scores PF 0 and fails `gate_sensitivity`,
   which would have read as "this edge is fragile" when it meant "that neighbour is undefined".
   Parameters were rechosen on a synthetic random walk, before any real data, on the single
   criterion that every config and every neighbour produces a testable sample. **Choosing parameters
   for sample size on synthetic data is not selection on outcome; doing it after seeing real results
   would be**, and the distinction is written into the code.

### Pre-screens now count as trials

`PRIOR_TRIALS` went 117 to 121. Four `edge_or_cost.py` screens were run on real train+validation
data, and each evaluated a config against this data and informed what got tested next. **A screen
that changes what gets tested is a trial.** Four against 950 is negligible, which is precisely the
point: there is no cost to counting them and a real cost to the habit of not.

An estimate of 1,811 for the cumulative count was made before the run and was wrong; the real figure
is 1,081, because the counter is hash-set based and 730 of the 950 configs were already on record.
That idempotency was built deliberately in Phase 17 (Bug 16). The estimate forgot it.

### Costs are not the binding constraint, correcting Phase 20

Phase 20 read the campaign as cost-dominated. Phase 21 plus the zero-cost measurements say
otherwise: **XAU H1 pays only 7.4% of risk per trade and still produces nothing**, and with every
cost removed both instruments and both strategy families sit at a profit factor of 1.0 with
intervals containing it. There is no edge being eaten by costs. There is no edge.

### Where this leaves the project

Seven entry primitives, five filters, three exits, two granularities, five instruments, fourteen
years, 1,081 counted hypotheses, zero survivors, and direct measurement saying the failures are
neither a cost artefact nor an engine artefact.

**The reading consistent with all of it is that simple technical signals on highly liquid index CFDs
at 15-minute and hourly resolution are efficiently priced.** That is the mainstream finance answer,
and this project's own data now supports it rather than contradicting it.

**The untested directions are lower probability than the tested ones, not higher.** Cross-instrument
lead-lag is the most competed-for signal in existence. A news calendar conditions the same signals
on different days. Context filters are more filtering. None changes the instrument set, the
resolution, or the holding period, which is where the evidence points.

**What was actually built is the ability to find this out.** Eight test suites, a funnel with
working positive and negative controls, verified data with a measured real-quote boundary, honest
trial accounting, and a pre-screen that costs minutes instead of hours. An idea can now be tested
properly, which was not true a month ago. That holds regardless of the answer it returned.

---

## PHASE 22 - Four axes, all empty, and a null that took four attempts
*(20 September 2026)*

**The question:** profitable traders exist, so what stops this system finding what they have? And a
trader was described who switches strategies by market condition: is that workable?

The honest route was to test what is genuinely DIFFERENT from what had failed, not more elaborate
versions of it. Two more axes were tested, making four in all.

### Cross-sectional momentum on daily bars

Time-series to cross-sectional, intraday to daily with a monthly rebalance, five instruments to
thirty across five asset classes. One of about four anomalies with decades of out-of-sample support,
published Sharpe 0.3 to 0.6.

**Zero-cost Sharpe -0.125, interval [-0.533, 0.288].** Nothing. Nineteen of the thirty instruments
carried backfilled synthetic history, caught and trimmed per instrument by measuring each one's
zero-spread share. Cost fell to 10.4 bp per rebalance, about 1.25% a year, so the daily axis does
collapse the cost problem, just not to zero.

**Measured limits:** a planted Sharpe of 0.30 was not detected, so the screen resolves only about 0.43
and above; the lower half of the plausible range is below its resolution. And eighteen instruments
start in 2013, so the first third of the sample is really a nine-name currency test.

### Regime switching

Everything measured so far was unconditional. A strategy with an edge in one regime and an equal
disadvantage in another averages to exactly 1.0, so the unconditional result did not rule regime
dependence out. Seven entries, costs zero, four mutually exclusive volatility-by-trend cells, scored
against a calibrated surrogate null.

**No cell beats its null on either instrument.** Largest |z| 2.43 on NAS against 3.29 needed, 2.71 on
gold against 3.25. Regime switching has nothing to switch between.

Planted phi -0.35 mean reversion was missed at z 2.20 on 120,000 bars; scaled to these frames it
would score ~3.0 on NAS and ~3.9 on gold. So a large regime effect is ruled out clearly on gold and
marginally on NAS, and a moderate one is not.

### Four attempts to build a null worth trusting

**Every one of these produced a false finding before it was caught.**

1. **Baseline of 1.0.** On a pure random walk, four cells passed Bonferroni at profit factors near 1.2,
   reproducibly. Stops sized from ATR plus regimes classified from ATR, with ATR mean-reverting, means
   stops set in elevated volatility are too wide for what follows. On the real runs, 15 of 49 cells
   had a NULL profit factor above 1.05. The naive test would have flagged all of them.
2. **Contiguity.** Real M15 bars have `open[i] == close[i-1]` to the tick. The surrogate put a gap in
   32.6% of bars averaging 3 points; the engine fills at the next open; null PF collapsed to 0.73 and
   **real data "beat" it in eight cells across two instruments.** The 0.73 was visible in the output
   and should have stopped interpretation on sight. It did not, the first time.
3. **Normal instead of Student-t.** With 6 surrogates a true-null cell scored -3.84 on an sd of 0.018.
4. **Never delivered.** The fixed file was copied to outputs but never presented for download, so two
   further real-data runs used the broken version. Caught from a threshold still reading 2.89 and null
   means still reading 0.73. **Deploys are now checked by checksum before running.**

### What four empty axes are evidence of

Technical signals intraday, supply and demand, cross-sectional momentum daily, regime switching. Each
chosen because it differed from what had already failed, each with a working control, each empty.
**The remaining routes are lower probability than these.** Lead-lag between NAS and SPX is the most
competed-for signal that exists. News calendars and context filters condition the same signals.

This does not show profitable trading is impossible. It shows mechanical OHLC rules on these
instruments at these resolutions with this account contain nothing detectable. What profitable
traders more likely have is information outside the candle (order flow, depth, positioning), capital
that opens other instruments and structures, an execution edge, or luck indistinguishable from skill
over a few hundred trades. **Retail CFD providers publish that typically 70 to 80% of accounts lose
money.**

---

## PHASE 23 - Bug 18, and a button that would have been the wrong test
*(23 September 2026)*

Clearing the two live hazards left outstanding at the end of Phase 22.

### Bug 18 - Start, Stop and Delete returned 404 on every strategy

Phase 19 recorded that `config_path(name)` assumes the config filename equals the strategy name,
which is false here (`nas.json` holds `"name": "nas-orb"`), and that the Save route would therefore
create a duplicate. It was logged as **"not triggered today, one click away."**

**That understated it.** Every route used the same function behind an existence check:

```python
def _set_enabled(name, val):
    p = config_path(name)          # -> configs/nas-orb.json, which does not exist
    if not os.path.exists(p):
        abort(404)
```

So `/api/enable`, `/api/disable` and `/api/delete` had been returning 404 on every strategy, and
`/api/save` computed `editing = os.path.exists(config_path(name))` as always False, so editing an
existing strategy would have written `nas-orb.json` beside `nas.json` with the same `name`. The
manager watches that directory, and `read_configs()` keys by name, so glob order would have silently
decided which config ran.

Fixed by `resolve_config_path()`, which resolves by the `name` field inside each file (the mapping
`read_configs()` already used) and falls back to `<name>.json` only for a genuinely new strategy.
Tested on a fixture matching the live layout: a save wrote into `nas.json` and created no duplicate.
Verified read-only on the VPS against the real configs.

### The test that should not have been run

The first suggested verification was to press Pause then Resume on `dow-orb`, reasoning that it was
already stopped. **Checked before it was run, and it was wrong twice.** Pause writes a
`PAUSE_<name>` file in the data directory and never touches the fixed route, so it would have
tested nothing. The route it would actually exercise is Start, and Start on `dow-orb` sets
`enabled: true` on a strategy retired on 12 September, which the manager would then launch on a
live account.

Verified instead by importing the module and resolving every live config without writing anything.
**Know what a button actually does before using it as a test.**

### Also

`apexalgo_us_risk_sweep.ipynb` cell 14 had `RUN_HOLDOUT=True`, burning a holdout look on every Run
All. It now opens with the same `raise RuntimeError` guard as v3 cell 25. **The commit shows ~480
changed lines for a six-line change**, because the notebook was re-serialised with different JSON
indentation. Harmless to the code, but it makes that diff and `git blame` on the notebook
uninformative.

nas-orb reached 22 trades on 23 September. **Deliberately not recorded here**: interim readings
invite exactly the reading-into-noise the stopping rule exists to prevent. It gets written up at 30.

---

## PHASE 24 - Information outside the candle: plumbing built, positioning tested, nas-orb extends
*(3 to 5 October 2026)*

Four structurally different approaches on price bars had come back empty, and the reading that fit
all of them was that edges live in information that never appears in a candle. `docs/ROADMAP.md`
was written to test exactly that and nothing else, with every gate set before its data.

### Phase 1: a way to use external data without seeing the future

Every non-price dataset carries the same trap: a value is OBSERVED at one time and PUBLISHED at a
later one. The CFTC measures positions on a Tuesday and publishes them on the Friday. Used on the
Tuesday, the number often encodes the very returns between the two dates, and it does not look like
a bug. It looks like an edge.

`features.attach()` joins a series to bars only once each value was published before the bar's
decision time, strictly. **There is no default from observation time**: a series that does not
state its publication time is refused, so the assumption has to be written where it can be read.
It also refuses names that the engine's `FastFrame` would silently rename (`namedtuple(...,
rename=True)` turns `cot-net` into `_0`, and a strategy would read nothing, with no error).

**The result that justifies the whole phase:** a planted timestamp leak scored PF **2.231** through
the engine, against **2.233** for a genuinely predictive planted feature. Profit factor cannot tell a
leak from an edge, and the funnel would have passed both. `leak_check()` separates them by adding
delay: the real edge kept 96% of its signal one release later, the leak kept 2%.

### Phase 2: speculator positioning closes

Pre-registered and committed before any COT value met any price. Net large-speculator positioning
as a share of open interest, trailing three-year z-score, against the following week's return.
**No instrument passed.** NAS100 came closest at z -2.06 against 2.13, with the three-day version at
-2.29. It closed, because those are one measurement taken twice rather than a result and its
confirmation, and because one of three instruments landing that far out happens about 11% of the
time by chance. All three ICs were negative (contrarian); NAS and SPX are close to one observation,
so that is noted and not acted on. Spending the holdout on a near-miss was considered and rejected.

**Three defects, every one found before any result:** `leak_check()` was calibrated on next-hour
returns and missed a planted leak at a weekly horizon, where IC has a noise floor near +/-0.04;
`df.asof` is a pandas method that shadowed a column; and the conservative availability rule put two
holiday-week reports on one release instant, which crashed the first real run on its header line.
That last one was missed because **the fixture used a perfectly regular Tuesday schedule and the
real one is not regular.**

### nas-orb at 30: extend, as written

PF 1.0035, net +GBP 0.78, decided by trade 30 by 80p. The 18 September rule says one extension to
60, and that is what happens. Two opposite temptations were both refused: calling it a pass, and
stopping anyway because it is "basically 1.00". The circuit breaker needed a number the rule never
gave it, so one was fixed before the exit mix was computed, and it did not fire. The trade log also
showed that the 10R target has never been reached in 30 live trades or the backtest: the strategy
is, in practice, "stop at -1R or close at the session end". Recorded, not acted on.

---

## PHASE 25 - Funding rates pass a screen, and the most important thing about that is what it isn't
*(5 October 2026)*

Phase 3 of the roadmap: crypto perpetual futures, where funding (what longs pay shorts, or the
reverse, every eight hours) is information that never appears on a price chart.

### Verifying the data before designing around it

Every assumption was checked against the source first, and several would have been wrong. Binance's
live API refused the request outright (HTTP 451), so only the public archive is used. The archive
starts in January 2020, not at the contracts' launch. Old price files have no header row. Every file
has a published SHA-256, now checked on every download. **And the one that mattered most: whether a
funding rate's timestamp is the start or the end of its period.** Stamped at the start, every value
would be eight hours early, which is the leak that Phase 1 showed scores like a real edge. Checked
against Binance's own premium index: each rate tracks the eight hours before its stamp more than the
eight after, so it is the end.

**The split was fixed before any data was looked at.** Train 2020-2023 covers a boom, a crash and a
recovery; the project-wide 2022 split would have tested on one long bull market where "funding
predicts returns" and "everything went up" cannot be told apart. The holdout from 2024 is not even
downloaded.

### The result

Both instruments passed: negative, consistent one hour later, no leak signature. Then the
pre-registered control, built because funding comes from the last eight hours' premium and could
simply be price reversal: **both survived, because the signal barely tracks the previous interval's
price at all** (correlations -0.005 and 0.07). Its fixtures had shown pure reversal can manufacture a
raw z of -8.42 with no funding information, so the risk was real and is now ruled out.

**One fixture expected the wrong answer and the gate was right.** The first "genuine effect" fixture
had funding's own information pushing returns the opposite way to the raw correlation. It closed,
under the pre-registered same-sign rule, and that is correct: what passed the screen would then have
been reversal, and the leftover a different effect that never passed anything. The test was left
untouched; the case was kept as a control with its expectation corrected, and the intended case
(same direction) was added beside it.

### Why it is still more likely noise than edge

Marginal, especially ETH. BTC and ETH are nearer one observation than two. Sixth idea screened,
roughly 47% chance at least one passes by luck. Only the previous interval was controlled, not
longer trends. And the effect is about the size of a fee round trip. **This is the first idea that
has earned a Step 3, not the first edge.**

### A practical obstacle surfaced

The funnel refuses estimated execution costs. No crypto fills have ever been measured here, so before
any costed rule can pass, the spread has to be measured, from Binance's historical quote data if it
exists for this period.

---

## PHASE 26 - The first pass meets the trial count, and closes
*(6 to 9 October 2026)*

### Costs, measured before anything was designed

The funnel refuses estimated execution costs, and nothing crypto had ever been traded here. Binance
publishes best bid and ask quotes only from May 2023, so earlier years were measured from trades: a
taker buy fills at the ask and a taker sell at the bid, so opposite-side trades within 100 ms bracket
the spread. **Validated on the one kind of day where both exist, it matched the quoted median
exactly** (BTC 0.040 bp, ETH 0.061 bp). Across fifteen sampled days, including both crashes in the
window, the half-spread at the strategy's trading times peaked at 0.72 bp. **The cost is the fee.**
Charged 6 bp per side (the current 5 bp taker fee throughout, although it was 4 bp for part of the
period, plus 1 bp of spread) and every funding payment exactly. Recorded in `docs/CRYPTO_COSTS.md`.

### Step 3: a gate that could not pass anything

The rule was simple and fixed in advance: short above a funding z of +1, long below -1, flat at zero,
1x notional, no stop. The gates were agreed as PF 1.25, 100 trades, drawdown at most 25%, and PF
above 1 at doubled costs.

**Before any real return was computed, the gates were run on synthetic markets at the real
volatility, and they could not detect a real edge.** Zero of eight planted edges passed, even at six
times the screen's size. Drawdown at 1x with no stop was 70 to 90% on pure noise: it measured the
position size, not the signal. And a slow 90-day z-score made about 82 trades in four years, so a
100-trade minimum belonged to a daily strategy. Both were replaced, drawdown deferred to a sizing
check, 100 trades to the project's own 30. Revised, the gates passed 1 of 28 noise runs and 18 of 28
screen-sized edges. The change was agreed and committed before the real run.

| | trades | PF | PF at 12 bp | DD at 1x | verdict |
|---|---|---|---|---|---|
| BTCUSDT | 176 | 1.306 | 1.227 | 46.3% | passes |
| ETHUSDT | 200 | 0.950 | 0.901 | 81.4% | closes |

### Step 4, check 1: the bar every idea faces

Five robustness checks were pre-registered in order, stopping at the first fail, starting with the
funnel's own deflated Sharpe at the full 1,148 trials. **The expected result was written down first:
very likely a fail, DSR about 0.01 to 0.03**, and its power stated: a planted edge the size of the
screen's scored 0.208 and failed too.

**DSR 0.0179.** Per-trade Sharpe 0.118 against a luck bar of 0.248. Inside the prediction. A few large
trades carried the profit factor (skew +3.6, kurtosis 30.7). Checks 2 to 5 did not run, and the
holdout was never downloaded.

### What it means

Not that funding carries no information. That with four years of one coin and 1,148 hypotheses
behind it, this result is indistinguishable from the best of a thousand coin flips, which is the bar
every earlier idea was held to. At these tails the same per-trade Sharpe would have needed about
1,550 trades.

**The miss worth owning.** The roadmap noted in passing that exchanges need users to be 18 and some
do not serve the UK, and said to check later. The larger fact was that the FCA bans crypto
derivatives for UK retail outright, so a crypto-perp edge was never tradeable from here. The research
was still a valid test of "outside the candle", but tradeability should be the first filter on a
data source, not a footnote.

---

## PHASE 27 - The live test ends where the research said it would
*(24 November to 4 December 2026)*

nas-orb reached 60 clean trades on 24 November with PF 0.902, below the 1.25 the rule required, and
was stopped on 4 December, six trades late, when the dashboard was next checked. The rule was in the
docs and nowhere in the code. The verdict is taken at trade 60 as written.

The one bright spot is instructive: on 17 November the 10R target was hit for the first time ever,
live or in backtest, +GBP 129.99 in one trade. Without it, PF at 60 would have been 0.63. A 10R
strategy lives on rare tails, and 60 trades held exactly one. The live record agrees with the corrected
backtest and the zero-cost measurement: no edge after costs.

---

## KEY PRINCIPLES (the things that kept me honest)

1. Small parameter grids are for checking robustness, never for picking winners.
2. The holdout is looked at once. Sample size matters — reject anything under ~30 trades.
3. Win rate is meaningless without profit factor.
4. Most strategies fail honest testing. 0 survivors of the full funnel from 1,148 hypotheses
   tested, once the engine was correct, is the system working rather than a failure of it. One
   pre-registered SCREEN was passed (Phase 25) and closed at Step 4 (Phase 26); a screen pass was a
   narrowing, never a survivor. (Was "0 from 80" before Phase 17, then "0 from 834" until 24
   September, then 1,132, 1,138 and 1,144.)
5. Live bugs are invisible in backtest — they only show up by auditing live behaviour
   against the strategy spec. Trusting "it feels off" and digging in caught real bugs.
6. Better to skip a trade than to take an oversized one that breaks the risk budget.
7. **Audit the validation engine, not just the live system.** Bugs 11 and 12 were in the backtest,
   sat there through survivor selection, and inflated then partly suppressed every published figure.
8. **Measure a distribution before diagnosing its mean.** Repeated small samples of a right-skewed
   population look exactly like a structural bias.
9. **A defect can suppress results as easily as inflate them.** Do not assume the direction any more
   than the magnitude.
10. **A fix applied in one place is not the bug fixed.** Three of the four defects in Phase 17 were
    the previous day's bugs surviving in code that was never checked. After fixing a class of error,
    grep for the pattern rather than the symptom.
11. **Sampling cannot see a short boundary.** Eight weeks of synthetic data hid inside a fourteen-year
    file from a per-era sample of 2000 candles. Scan the whole file when the answer is a boundary.
12. **A diagnostic needs its own sanity check.** The cost decomposition's first run declared an
    entire campaign void, off a fixture that built candles with the high below the open.
13. **Zero survivors is not self-validating.** It is also what a broken engine and a broken universe
    produce. Read the denominator: the distribution of the failures is the evidence, not the count.
14. **Cheaper execution only helps if there is an edge to uncover.** Removing every cost left profit
    factors at ~1.0, which is what a coin flip returns.
15. **Check the date ranges before comparing two numbers.** A whole investigation, and a doc update
    that had to be corrected, came from comparing a 2024-25 measurement against a 2012-21 one.
16. **A cost constant has an era.** 4.0 points of slippage is 46% of risk at a 2012 stop distance and
    7% at a 2021 one. Applying a recent measurement across a decade of a trending instrument
    punishes the early years for nothing the strategy did.
17. **A split date applied retrospectively does not create a clean holdout.** Setting `SPLIT_DATE` to
    2022 in September did not un-see the 2024-26 data the notebooks had already mined. An audit file
    that counts looks from the day it was written counts nothing.
18. **Read the record before asserting a discrepancy.** Three "findings" on 18 September were my own
    failure to check archives, tables and date ranges that already held the answer. Reading code
    carefully found four real bugs; asserting from a dashboard screenshot found three phantoms.
19. **A default is a bug waiting for a config to omit a field.** `baseline_equity` defaulting to
    10000.0 in two separate places produced a fivefold display error, and would trip the kill switch
    instantly on any strategy created without it.
20. **Write the stopping rule before the data arrives.** A rule decided at 30 trades, with the result
    visible, is not a rule. And a threshold that moves when a cost model changes is not a benchmark.
21. **A measurement tool needs a null and a positive control before it is trusted.** Three tools
    written on 19 September gave confident wrong answers on fixtures: a trend fitted to noise, a
    "null" that contained an edge by construction, and a verdict branch reached through NaN
    comparisons. The funnel is held to this standard; the tools that measure it were not.
22. **A fixture built to RESEMBLE the data is not a fixture.** It has to isolate the thing being
    tested. Giving a null a realistic 5.5x price rise gave it a real edge, because a sustained trend
    is an edge for a breakout strategy.
23. **A search space that does not move when you enlarge it is empty.** Adding 220 configs, a 30%
    increase, left the best profit factor identical and the median unchanged in the third decimal.
    That is stronger evidence than any single failure.
24. **Test the claim a primitive is added for, do not assume it.** Supply and demand was added
    because its stops were supposed to be wider, shrinking the cost fraction. They were not wider,
    the parameter controlling it was made a variant precisely so this would be measured, and the
    answer was no.
25. **A null that disagrees with a measurement you already trust is the thing that is broken.**
    `edge_or_cost.py` had established zero-cost PF near 1.0 on NAS100. The first surrogate null came
    back at 0.73. That contradiction was visible before any interpretation and should have stopped
    it. Check the control against what is already known before reading anything scored against it.
26. **Never compare against a theoretical baseline when conditioning changes the baseline.**
    Conditioning on volatility while sizing stops from volatility moves the null profit factor to
    1.1 or more with no edge present. Measure the null; do not assume it.
27. **A surrogate must preserve every structural property the engine depends on.** The engine fills
    at the next bar's open, so bar contiguity is not a detail. A surrogate that broke it charged
    every null trade a cost the real series never pays.
28. **Verify a file reached the machine before running it.** Two runs on a broken tool happened
    because a fix was copied to an outputs folder and never presented. A checksum costs seconds.
29. **Test what is genuinely different, not what is more elaborate.** Four axes were each chosen to
    change something structural: horizon, cross-section, conditioning, stop geometry. Adding
    conditions to the same signal on the same bars would have raised the trial count and lowered
    the evidence per hypothesis.
30. **Know what a button does before using it as a test.** Verifying Bug 18 by pressing Start on a
    retired strategy would have re-enabled it on a live account; Pause looked safe and tested
    nothing. Read-only verification first, live actions never as a test.
31. **Do not record interim readings of a pre-registered test.** They invite reading into noise,
    which is what the stopping rule exists to prevent. Record at the decision point.
32. **A fixture must carry the irregularities of the real data, not an idealised version.** The COT
    fixture used a perfectly regular Tuesday schedule, so it never produced two reports sharing a
    release instant, and the first real run crashed on exactly that. Model holidays, gaps and
    renames, or the test only proves the code works on data that does not exist.
33. **A rule with no number is not finished.** The circuit breaker said "diverges" and named no
    threshold. One had to be fixed at the decision point, before computing, which is the last safe
    moment to do it. Every gate should carry its number when it is written.
34. **A near-miss is the case pre-registration exists for.** NAS100 at z -2.06 against 2.13 is
    exactly where "it's basically there" sounds reasonable. The gate decided before the result, so
    the result does not get to argue with it.
35. **A pass is the most dangerous result.** Every null in this project was easy to accept. The first
    pass is where the temptation to stop checking is strongest, so it gets the strictest reading:
    marginal, correlated across instruments, one of several ideas screened, and only one confound
    ruled out.
36. **When a fixture fails, ask whether the fixture or the test is wrong, and change only the one
    that is.** The sign-flip fixture failed because it was built expecting the wrong answer. The test
    stayed untouched and the case became a control. Changing the test to make a fixture pass would
    have been tuning the instrument to the answer.
37. **Fix the holdout before looking, and where possible, do not download it.** Data that is not on
    disk cannot be looked at by accident.
38. **State a test's power before reading its output.** The edge test cannot detect a change in
    signal smaller than about 0.45 in profit factor. Without that written down, its "no change"
    result reads as a finding rather than as silence.
39. **A gate that cannot pass a planted edge is not a gate.** Step 3's first gates passed nothing,
    not even an edge six times the size of the real one. Calibrate a gate against a planted
    positive at realistic volatility before trusting what it rejects, and revise it before the real
    result exists, never after.
40. **Write the expected result before running.** Check 1's DSR was predicted at 0.01 to 0.03 and came
    in at 0.018. A prediction on record makes a surprise visible and makes rationalising the
    outcome afterwards much harder.
41. **The trial count is the price of every look, and it only rises.** At 1,148 trials the luck bar
    is about 3.3 divided by the square root of the trade count. A new kind of data does not get a
    fresh count; resetting it would make a pass mean nothing.
42. **Check that a result could be used before spending weeks testing for it.** A crypto-perp edge
    could not have been traded from the UK at all. Tradeability is the first filter on a data source.
43. **A stopping rule that only lives in a document will be overrun.** nas-orb's 60-trade rule was
    written down and agreed, and the strategy still ran six trades past it because nothing counted.
    The verdict held, but the next live test gets its stop in code, or at least an alert.

## REMAINING / FUTURE

**As of 4 December 2026, nas-orb is stopped (PF 0.902 at 60) and no strategy is live.** The next
step is Phase 5, Oanda client positioning: finish the pre-registration's power and minimum-effect
numbers on synthetic data, commit it, and only then download any positioning value.

*(Superseded 4 December: the paragraph below was written before the 60-trade verdict.)*

**As of 9 October 2026, Phase 3 is closed and the next decision is nas-orb at 60.** Below PF 1.25 at
60 trades it stops and is archived. No new research phase starts unless a data source turns up that
is free, has the history for a training window and an unseen holdout, is usable on instruments Oanda
offers, and is genuinely different from price, positioning and funding. Crypto perpetual work is
over: an edge there could not be traded from the UK. Stopping with the documented answer remains a
legitimate outcome.

*(Superseded 9 October: the paragraph below described Steps 3 to 6. Steps 3 and 4 ran; Phase 3
closed at Step 4, check 1.)*

**As of 5 October 2026 evening, Phase 3 is at Step 3.** The funding screen passed on BTCUSDT and
ETHUSDT and survived the price-reversal control. **Step 3:** a trading rule pre-registered with its
pass criteria, charged exchange fees, funding paid or received at every settlement, and slippage. The
first job is measuring the spread from Binance's historical quote data, because the funnel refuses
estimated costs. **Step 4:** per-year robustness, parameter sensitivity, deflated Sharpe at the full
trial count, and whether funding is just tracking a longer price trend. **Step 5:** download the
holdout and look once. **Step 6:** paper forward test, which needs a venue the user can legally use.
Each step is more likely to close it than pass it.

*(Superseded 5 October evening: Phase 3 was "next", needing data, a cost model and a
pre-registration. The cost model is deferred until a screen passes, and one now has.)*

**As of 5 October 2026, the work followed `docs/ROADMAP.md`.** Phase 0 (nas-orb) extended to 60;
Phase 1 (external-data plumbing) complete; Phase 2 (COT positioning) closed with no large effect.

**As of 20 September 2026, the decision stood and had more evidence behind it.** Two further axes
(cross-sectional momentum, regime switching) were tested after it was written and both came back
empty. The three options are unchanged: change the space more radically than any axis tested so far
(different data types, not different rules on the same bars), finish the live test on nas-orb, or
accept the finding and stop.

**As of 19 September 2026 end of day, the top item was a DECISION, not a task.** The search space
has been measured and it is empty: 1,081 hypotheses, zero survivors, and a 30% enlargement that
moved nothing. Three honest options, and none of them is "search harder":

1. **Change the space.** Daily bars, different instrument classes, longer holding periods. Cost as a
   fraction of risk collapses and the signals are genuinely different rather than variations on the
   tested ones. Needs new data, new primitives, and a new campaign.
2. **Stop searching and finish the live test.** Let nas-orb reach 30 clean trades under the rule
   written on 18 September, close it out honestly, and decide whether to run live capital at all.
3. **Accept the finding and stop.** 1,081 tested, nothing found, infrastructure documented and
   working. That is a real answer and not a failure.

*(Superseded 19 September evening: the paragraph below made a strategy search the top item, with
supply and demand first. It was built, tested and run. It landed mid-pack, the wider-stop claim it
was added to test did not hold, and the best result in the whole space did not move.)*

**As of 19 September 2026 midday, the top item was a strategy search, not a measurement job.** The cost
model is closed and the no-edge finding makes it irrelevant to selection. What is left is that the
campaign's 730 configs were six thin entry primitives on five instruments, all single-instrument
signals, and the binding constraint it found was cost as a fraction of risk. The directions that
follow from the evidence: **supply and demand zones** (structurally wider stops, so a smaller cost
fraction, and no engine change needed), **richer context filters** (the current set is five options
deep), **scheduled macro-calendar filters** (backtestable, unlike breaking news), and
**cross-instrument signals** (needs engine work, since `simulate()` takes one frame).

*(Superseded 19 September: the paragraph below made the cost model the top item. It was built,
pre-registered, and closed as not correctable, and the no-edge finding made it moot for selection.)*

**As of 13 September 2026 evening, the top item was a measurement job.** Build an era-aware execution
cost model for decade-long backtests, from measured spread and slippage per era rather than inferred
from profit factors. `STOP_SLIPPAGE` at 4.0 points fixed is 46% of R in 2012 and 7% in 2021 on the
same instrument, so a ten-year average charges the early years a cost from a market that no longer
exists. **This raises early-year results, which is the direction to be most suspicious of, so it
needs doing carefully and on its own terms rather than while trying to rescue a number.**

Second: **decide what the research holdout is worth.** For NAS100 and SPX500 ORB it has already been
mined by the notebooks and is not out-of-sample. Either record it as spent for those instruments and
stop treating an unlock as meaningful, or restrict future holdout use to instruments the notebooks
never touched.

*(The previous top item, `nas_orb`'s unexplained 1.202, was closed in Phase 18 the same evening. It
was a date-range mismatch, not a mystery.)*

Also outstanding from Phase 17:

- **Measure DE30 and JP225 execution costs off real candles** and add them to `STOP_SLIPPAGE` and
  `FIN_PER_UNIT_NIGHT`, then run the probe on their history and set their `DATA_START`. They are the
  independent test of the ORB idea and `gate_costs_measured` correctly refuses them until this is
  done. Note each would also be a family of one, which defeats the pooling the design exists for.
- **DONE 23 September 2026: `apexalgo_us_risk_sweep.ipynb` had `RUN_HOLDOUT=True` in cell 14.**
  Every Run All burned a holdout look. Cell 14 now opens with the same guard as v3 cell 25.
- **`UNIT_CAP` in `data.py` is dead config.** `discover.py` hardcodes `unit_cap=100` for every
  instrument. At £15 flat risk the cap never binds, so it is inert, but it reads as live.
- **The research engine has no margin model.** The notebook engine had none until Phase 13, where
  adding one cut backtested profit by 44%. At £15 flat risk margin does not bind, so Phase 17 is
  unaffected, but no survivor could be sized up without it.
- **`metals` is a family of one.** 365 of the 730 configs were single-instrument XAU evidence, and
  `gate_sizeability` passes a one-instrument family trivially because of `min(2, len(per))`. Either
  accept it as weaker evidence or make the gate say so.

**Superseded 13 September 2026: the paragraph below said the top item was a decision about clean
in-sample data.** The Phase 17 campaign ran on train+validation with the holdout shut, and returned
0 from 730, so option 2 has now been exercised once and returned nothing. The three options are kept
as written because the decision they describe is still live.

**As of 12 September 2026, the top item is a decision, not a task.** The holdout is spent and
train+validation has driven three engine revisions, so there is no clean in-sample data left. The
three honest options:

1. Keep `nas_orb` running live as the only uncontaminated evidence source, judged on live trades
   alone with no expectation borrowed from the backtest. At PF 1.20 and a 35% win rate this needs
   far more than 30 trades to separate from noise, so the timeline is months.
2. Retire all three and go back to strategy search with the corrected engine.
3. Fetch genuinely new data (a later date range, or a different instrument family) and treat it as a
   fresh holdout.

Do **not** adjust `target_r`, `risk_pct` or the stop to get `nas_orb` over 1.25.

Also outstanding: re-validate or retire `dow_orb`, which has never run on engine v3.

*(Note as of 13 September 2026: option 2, "go back to strategy search with the corrected
engine", was exercised. 730 configs, 0 survivors, and the cost decomposition says there is no
edge under the costs to find. Broadening the search is not obviously the next move.)*

Older items below, some now closed by the above.

- Audit the two open execution questions (possible duplicate same-day SPX entry; logged entry price
  vs actual fill) before the 25-30 trade review, since either would dirty the sample.
- Let the bots run and accumulate 25-30 clean trades, then review live vs backtest.
- Do NOT go to real money until that review passes.
- Decide what to do about Dow: at 0.25% risk it cannot size a trade on a £10k account, and the
  problem worsens at a smaller live balance. Either accept it as a documented limit or shelve it.
- Open question to watch: does NAS100 skip too many trades on a £10k account? If so, the
  account may be too small for NAS, or it needs a broker with smaller contract sizes.
- Worth checking against the notebooks: whether the backtest's trade counts assumed equity that
  allowed sizing the live system now refuses. If so, live will always trade less than backtest
  across all three strategies, which is a real live-vs-backtest gap.
- The IBS strategy idea isn't dead forever — it failed on trade frequency, could be revisited
  as a multi-instrument portfolio later.
- Optional: a Discord command listener (!status / !pause). The per-strategy dashboard view and
  HTTPS on the dashboard are both done. Note `dow-orb` has a null `discord_webhook_url`, so
  watchdog alerts for it currently log but do not reach Discord.
