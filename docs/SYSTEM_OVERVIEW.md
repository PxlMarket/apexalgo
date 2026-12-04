# ApexAlgo — Multi-Account Production System

An overview of the live trading system as rebuilt in July 2026. This is the "how it actually
works" document: the architecture, what each part does, and how to run it. It sits alongside the
build diary (`DEVELOPMENT_LOG.md`), the technical log (`APEXALGO_PROJECT_LOG.md`), and the strategy
research record (`BACKTEST_LOG.md`).

## What it is

A config-driven system that runs multiple trading strategies at once, each isolated on its own
Oanda sub-account. One strategy per account means each has its own balance, its own risk, and its
own P&L, so they can't drain each other and each is trivial to track. Strategies are added, stopped,
adjusted, and monitored from a web dashboard. The design target is up to ten or fifteen strategies
running side by side.

It replaced the previous setup of two hardcoded services (`nasbot`, `spxbot`) sharing a single
account.

## Architecture

The system is split into separate parts, each with one job. The split is deliberate: signal logic
is kept completely separate from risk and execution, so new strategies plug in without touching the
code that places orders or manages risk.

**`broker.py`** — An Oanda v20 wrapper scoped to a single account. Handles candles, balances,
positions, orders, closes, and currency conversion. Knows nothing about strategies. One instance
per account.

**`strategy.py`** — The strategy base class and a registry. Each strategy type registers itself
under a name (e.g. `orb`) so the rest of the system can look it up. A strategy is pure signal logic:
given candles and the current time, it decides whether to enter, which direction, and where the
stop and target go. It does not touch Oanda, does not size positions, and does not persist its own
state. It also declares its tunable parameters so the dashboard can build an add/edit form for it
automatically.

**`strategies/orb.py`** — The New York-open Opening Range Breakout, the only strategy type built so
far. The 09:30 NY candle sets the range and direction; entry is on the next candle; stop is the
opposite extreme; target is a multiple of risk or a ride to the NY close; one attempt per day.

**`runner.py`** — Ties one broker and one strategy to one account, and owns everything that isn't
signal: risk sizing, order placement, tracking the open trade, detecting closes, logging P&L,
persisting state, the daily-loss and drawdown kill switches, NY-close liquidation, Discord alerts,
reconnect handling, and a status heartbeat for the dashboard. The universal risk gates live here
and apply to every strategy:
- skip the trade if the risk-based size falls below `min_units` (the same fix that stopped oversized
  live trades on the old bot). Sizing floors to the account's unit precision and never rounds up,
  which would push the position past the risk budget
- cap size by available margin
- reject a stop that's too tight relative to price, which would otherwise balloon the size

Every Oanda request carries a (5, 15) second connect/read timeout, set on the API client in
`broker.py`. Without it a call that stops responding blocks forever and silently parks the whole
runner thread, which is exactly what happened to the Dow runner on 17 July 2026. With the timeout
it surfaces as an ordinary caught error and the poll loop continues.

**`manager.py`** — Watches the `configs/` folder and runs every enabled config as its own runner in
its own thread. Add a config file and it starts; disable or delete it and it stops; edit it and it
restarts. This is the "production line": the folder is the source of truth for what's running.

It also runs a **watchdog** before every scan, because a runner can stop working without crashing
the process. Each runner heartbeats by rewriting its `status_<name>.json` every poll, including
while disconnected, so a stale heartbeat means the loop itself has stopped rather than the broker
being down. If a thread is dead, the manager drops it and the next scan recreates it from config
(state reloads from disk), with an alert. If a thread is alive but its heartbeat is over three
minutes old, it alerts but deliberately does **not** auto-restart: Python cannot kill a live
thread, and two runners placing orders on one account is worse than one stuck runner, so that case
is escalated to a human instead.

**`dashboard.py`** — A Flask web app. Read-only status view plus login-protected controls (add,
stop, pause, edit, delete) and a per-strategy detail page with full stats and charts. Reads the
runners' status and trade-log files; never talks to Oanda itself. It also serves a read-only
**wallpaper view** at `/wall?key=<token>`: a stripped-down, controls-free page with URL-key auth
and no login, so a desktop-background app can load it without a password. The wall carries a live
clock and a small price ticker (the ticker pulls quotes from Twelve Data through a server-side
proxy route so the API key stays on the VPS; it is cosmetic and outside the trading path). One
consistency rule matters here: every *displayed* drawdown (cards, wall, detail page) uses the
closed-trade figure from `compute_stats`, the same calculation the backtest uses, so what the
dashboard shows matches what the backtest reported. The kill switch still uses live-NAV drawdown
internally, because stopping a strategy needs the real-account number including any open position.

**`dash_auth.py`** — Master-password auth for the dashboard. Stores a salted hash, never the
plaintext.

**`apexalgo.service`** — The systemd unit that runs the manager on boot and restarts it on crash.

## How a strategy is configured

Each strategy is one JSON file in `configs/`. Fields:
- `name`, `strategy_type`, `instrument`, `account_id`
- `oanda_token`, `oanda_practice`
- `risk_pct`, `enabled`
- `max_daily_loss_pct`, `max_drawdown_pct`, `baseline_equity`
- `discord_webhook_url`
- `units_precision`, `min_units` — position-size granularity. Default 0 and 1 (whole units, as
  an Oanda CFD account requires). A spread bet sub-account reports `tradeUnitsPrecision: 2` and
  `minimumTradeSize: 0.01`, so those configs set 2 and 0.01, matching what the backtest sizes at.
- `ny_close_hour`, `ny_close_minute` — session-close liquidation, default 15:45 NY to match the
  backtest's `strat_ny_orb`. The check is at-or-after, not a fixed window.
- `min_or_fraction` — minimum stop distance as a fraction of price. **Default 0 (disabled).** Was
  0.0010 (0.1%) until 20 August 2026; see Bug 9. Kept configurable so it can be re-enabled without a
  code change, but note that even 0.02% cost 18-35% of backtested P&L in testing.
- `params` (strategy-specific, e.g. `target_r` for the ORB)

A sanitised template is committed as `configs.example.json`. The real config files hold the live
token and are never committed (they're gitignored, along with `data/`, the auth file, and the
session secret).

## Account mapping

Live strategies run on **spread bet** sub-accounts (V20, GBP, £2,000 each) as of 4 August 2026.
Spread bet accounts allow 0.01-unit sizing, which the CFD accounts do not.

- `-006`: NAS100 ORB, 0.75% risk
- `-007`: SPX500 ORB, 1% risk
- `-008`: US30 (Dow) ORB, 0.25% risk, 5R target. **STOPPED 12 September 2026**
  (`"enabled": false`), validation void, never run on the corrected engine

Only `-006` (NAS) is running as of 12 September 2026. `-007` and `-008` were stopped by setting
`"enabled": false` in their configs; the manager picks that up within ~15 seconds with no restart.
Configs were backed up first and nothing in `data/` was touched, so NAS's clean count is unbroken.
Final logs, state, status, config backups and the broker's own transaction dumps are archived under
`/root/apexalgo/archive/2026-09-12-post-engine-v3/` (VPS only, never committed: the config backups
contain the API token).

Retired: `-001` (main, kept empty as a "graduation" account), `-002`/`-003`/`-004` (the CFD
accounts used for the July forward test), `-005` (spare).

## Operational rules learned the hard way

- **A physical constraint the backtest does not model is still a live-vs-backtest divergence.**
  The runner's margin cap is correct and necessary, but the backtest had no margin model at all, so
  it assumed a position size a £2,000 account cannot fund. Modelling it cut backtested profit by 44%
  (Phase 13). Check the *modelling* gaps as well as the code ones.
- **Reset the measurement, not the money.** When a bug means past trades measured the wrong thing,
  move `baseline_equity` to the current balance and archive the logs. Do not reset broker balances:
  losses that really happened should stay visible, and continuity of the broker record is the thing
  that makes the logs verifiable.
- **Archive the broker's own record, not just your own.** Before any reset, dump
  `/v3/accounts/<id>/transactions/idrange` to a dated archive folder. Local logs can be lost or
  doubted; the broker's transaction history corroborates them independently.
- **Only archive or delete `state_*.json` outside market hours.** `day_committed` in the strategy
  state is what stops a restart re-firing the day's signal. Wiping it during an open New York
  session makes the runner find that day's 09:30 candle still in its history and enter at whatever
  time it restarts. This happened on 4 August 2026 and produced two invalid entries, one rejected by
  the broker and one filled.
- **Compare position sizes as floats, never ints.** `int(float("0.92"))` is 0, so integer
  comparisons make any sub-1-unit position invisible. This broke open-position detection the day
  fractional sizing went live (Bug 7).
- **Regenerate the API token after creating sub-accounts.** A token issued before an account exists
  returns `"The provided request was forbidden."` for it, which looks like an API-level block.
- **Check the broker's own record against what the bot believes.** Querying `/openPositions` and
  `/transactions` directly and comparing them to the runner's log is what exposed Bugs 6, 7 and 8 —
  three separate faults in one week. This should be routine, not occasional.
- **A broker can accept an order and then cancel it, with no error raised.** On a US market
  holiday the session-close order came back clean and was cancelled `MARKET_HALTED` (Bug 10).
  Always verify the OUTCOME — re-query the position — rather than trusting the response.
- **The backtest does not model market holidays.** Thanksgiving, Christmas and July 4th will behave
  like 7 Sep 2026 did. Handled correctly live now, but never measured.
- **A third-party library's own logging can undo yours.** `oandapyV20` logs the full failed HTTP
  response at ERROR level *before* raising, so `broker.py`'s one-line error summary was being
  accompanied by a 192,000-character HTML dump anyway. `manager.py` now silences that logger at
  CRITICAL. When log volume does not match the number of real incidents, check what else is logging.
- **Any rule that exists on one side and not the other is a bug waiting to happen.** The live
  runner carried a minimum-stop filter (`min_or_fraction`) that the backtest never had; it halved
  the average win and would have failed SPX against the survivor bar (Bug 9). When live results
  diverge from backtest in *shape* rather than magnitude, look for a rule present on one side only.
- **Do not trust a single API endpoint's view of the truth.** Oanda's `/trades` endpoint has been
  observed returning `NO_SUCH_TRADE` for a trade its own `/transactions` records reference twice
  with a realized P&L. Close detection now falls back to the transaction stream, which is treated as
  authoritative.
- **Never let a failed lookup retry forever.** The Bug 8 failure logged ~200 identical errors in an
  hour and left a phantom open position that would have blocked the next day's entry. Failed
  resolutions now escalate at 5 attempts and give up at 30 with a loud alert.
- **Audit the validation engine, not just the live system.** Bugs 11 and 12 were in `simulate`, not
  in any live code. They sat there through survivor selection and through nine months of published
  figures. Roughly half of each strategy's backtested profit came from trades the live system
  physically cannot open (a stop on the wrong side of the fill, which `orb.py` refuses and Oanda
  rejects). Read the strategy file against the backtest line by line rather than assuming they
  match.
- **A defect can suppress results as easily as inflate them.** Bug 11 inflated the backtest; Bug 12
  deflated it by anchoring the take-profit to a price 15 minutes before the fill. Do not assume the
  direction of an error any more than its magnitude.
- **Measure a distribution before diagnosing its mean.** The live "win-size bias" chased across four
  samples was an artefact of comparing an 11-trade mean against a right-skewed population whose mean
  sits in its tail. Live's +1.26R was the backtest median. Use the median for small live samples.
- **Never let a notebook cell mutate a global partway down.** A stray `RISK_GBP = 100.0` halfway
  through the backtest notebook made every result below it depend on execution order.
- **Correlated trades are not independent observations.** Four indices firing off the same session
  open is one morning, not four data points. Any statistic that assumes independence (a t-test, and
  therefore every multiple-testing correction downstream of one) has to be clustered or it
  overstates the evidence by roughly the square root of the number of correlated instruments.
- **Check the data the same way you check the code.** Early Oanda index history turned out to be
  backfilled mid prices with a zero spread, so every fill priced off it would have been free. It
  looked like a windfall and it was a trap.
- **Sampling cannot see a short boundary.** The sentence above originally read "eight years", from a
  measurement that sampled 2000 candles per era. The real block is **eight weeks** (2012-01-03 to
  2012-02-28) and the sample could not see it. When the answer you want is a boundary, scan the
  whole file. Per-era sampling is exactly the kind of technique that gets reused unexamined.
- **A fix applied in one place is not the bug fixed.** Three of the four defects found on 13
  September were the previous day's bugs surviving in code nobody re-read: the row-count split in
  the walk-forward gate, and the missing day-clustering in `bootstrap_pf` and `deflated_sharpe`.
  After fixing a class of error, grep for the pattern rather than the symptom.
- **A cache is not repaired by changing the rule that filled it.** Moving `DATA_START` forward did
  nothing, because `sync()` only refetched when a file started *later* than asked for. The bad data
  survived every resync. Whenever a validity rule tightens, ask what happens to what is already on
  disk.
- **A diagnostic needs its own sanity check.** The cost decomposition's first run declared a whole
  campaign void, off a fixture that built candles with the high below the open. It was caught only
  because the cost-to-risk ratio it printed was obviously absurd. Make diagnostics print something
  you can eyeball for nonsense.
- **Zero survivors is not self-validating.** It is also what a broken engine produces, and what a
  broken universe produces, and both had happened that same week. Read the distribution of the
  failures, not the count of the passes.
- **Cheaper execution only helps if there is an edge to uncover.** With spread, slippage and
  financing all set to zero, profit factors came back at 1.004-1.070, which is what a coin flip
  returns. Reducing a 30% cost drag to 7% on a strategy with no raw edge just loses money slower.
- **Check the date ranges before comparing two numbers.** A full investigation, and a doc update
  that had to be corrected the same evening, came from comparing a 2024-25 measurement against a
  2012-21 one and calling the difference unexplained.
- **A cost constant has an era.** `STOP_SLIPPAGE` of 4.0 points is 46% of risk at NAS100's 2012 stop
  distance and 7% at its 2021 one, because the instrument rose 5.5x and the constant did not. A
  ten-year backtest charges its early years a cost measured in a market that no longer exists. This
  is a reason to build an era-aware cost model, NOT a reason to lower the constant: it is a measured
  number, and the "fix" would happen to improve every result.
- **A split date applied retrospectively does not create a clean holdout.** `SPLIT_DATE` was set to
  2022-01-01 in September, which did not un-see the 2024-26 data the notebooks had already mined for
  months. An audit file that starts counting the day it is written counts nothing that came before.
- **A first pass gets the strictest reading, not the gentlest.** Every null was easy to accept. The
  funding pass is the first result tempting enough to stop checking, so it is reported as marginal,
  correlated across instruments, one of six screens, and cleared of one confound only.
- **When a fixture fails, decide whether the fixture or the test is wrong, then change only that.**
  The sign-flip fixture expected the wrong answer; the test stayed as committed.
- **A fixture must carry the real data's irregularities.** The COT fixture used a perfectly regular
  Tuesday schedule and never produced two reports sharing a release instant; the real schedule has
  holiday weeks, and the first real run crashed on exactly that. Model holidays, gaps and renames.
- **Every gate needs its number when it is written.** nas-orb's circuit breaker said "diverges" with
  no threshold, so one had to be fixed at the decision point, before computing. That is the last
  safe moment to do it, and a rule that relies on it is only half written.
- **A null that disagrees with something already measured is the broken part.** The first regime
  null returned a profit factor of 0.73 on NAS100, where `edge_or_cost.py` had already established
  about 1.0. That contradiction was on screen before anything was interpreted and was not acted on
  until the second run. Check the control against known results first.
- **Do not use a theoretical baseline when the conditioning moves it.** Sizing stops from ATR while
  classifying regimes from ATR pushes the null profit factor to 1.1 or more with no edge. On the real
  runs 15 of 49 cells had a null above 1.05. Measure the null.
- **A surrogate must preserve what the engine depends on.** Fills happen at the next bar's open, so
  bar contiguity matters. A surrogate that broke it charged every null trade a jump the real data
  never pays.
- **Verify a fix by reading, not by pressing a live button.** Bug 18's natural test was pressing
  Start, and Start on a retired strategy re-enables it on a live account. Pause looked safe and
  would have tested nothing, since it writes a `PAUSE_<name>` file and never touches the fixed
  route. The fix was verified by importing the module and resolving every live config read-only.
  Know what a button actually does before using it as a test.
- **Verify a file arrived before running it.** A fix was copied to the outputs folder and never
  presented, and two real-data runs used the broken version. `certutil -hashfile <path> MD5` against
  the expected checksum, every time.
- **A search space that does not move when you enlarge it is empty.** Adding 220 configs, a 30%
  increase, left the best profit factor identical and the median unchanged in the third decimal.
  That is stronger evidence than any individual failure, and it is the signal to stop rather than to
  add an eighth primitive.
- **Test the claim a primitive is added for.** `supply_demand` was added because its stops were
  meant to be wider, shrinking the cost fraction that batch 10 identified as binding. The parameter
  controlling that was made a tested variant rather than a default precisely so the claim would be
  measured. It was not wider, and the primitive landed mid-pack.
- **A measurement tool needs a null and a positive control before it is trusted.** Three tools
  written on 19 September gave confident wrong answers on fixtures: a trend fitted to yearly noise,
  a "null" fixture that contained an edge by construction, and a verdict branch reached through NaN
  comparisons. The funnel is held to this standard. The tools that measure it were not.
- **A fixture built to RESEMBLE the data is not a fixture.** It has to isolate the thing being
  tested. Giving a null series a realistic 5.5x price rise gave it a real edge, because a sustained
  uptrend IS an edge for a breakout strategy.
- **State a test's power before reading its output.** The edge test cannot detect a change in signal
  smaller than about 0.45 profit factor. Without that written down, "no change detected" reads as a
  finding rather than as silence.
- **A gate that cannot pass a planted edge is not a gate.** Phase 3's first Step 3 gates passed
  none of eight planted edges, even at six times the real effect, because drawdown at 1x measures
  position size and 100 trades suits a daily strategy. Calibrate gates on a planted positive at
  realistic volatility, and revise them before the real result exists.
- **The trial count only rises, and it sets the bar.** At 1,148 trials the deflated-Sharpe luck bar
  is about 3.3 divided by the square root of the trade count. Funding's per-trade Sharpe of 0.12
  needed about 1,550 trades and had 176. A new data type does not get a fresh count.
- **Check a result could be used before testing for it.** A crypto-perp edge was never tradeable
  from the UK (the FCA bans crypto derivatives for retail). Tradeability is the first filter.
- **A fallback that does not log is a bug that hides.** Bug 17's first fix silently returned the
  original wrong value when its config lookup failed, so a deployed "fix" changed nothing and looked
  fine. Every fallback path should say which strategy failed and why. This matters most where the
  absolute figures stay correct and only a derived percentage is wrong, because nothing looks broken.
- **Verify a deploy by its effect, not by a clean restart.** `systemctl restart` succeeding proves
  the file parses, not that it works. Bug 17's first fix restarted cleanly and did nothing.
- **A hardcoded default is a bug waiting for a config to omit a field.** `baseline_equity` defaulted
  to 10000.0 in `dashboard.py`'s stats function, its creation form, AND `runner.py`. On a GBP 1,947
  account that made every displayed percentage five times too small for weeks. The same default in
  the runner would seed `peak_equity` at 10,000 and trip the 30% kill switch on the first balance
  read of any strategy created without the field.
- **Read the record before asserting a discrepancy.** Three separate "findings" on 18 September were
  failures to check an archive, a table and a date range that already held the answer, and each one
  cost time on the server. Reading code carefully finds real bugs; asserting from a screenshot finds
  phantoms.
- **Check the resolved SSH config, not the file.** `/etc/ssh/sshd_config` reads
  `PermitRootLogin yes` and has no `PasswordAuthentication` line, which looks alarming. Drop-ins
  under `sshd_config.d/` override it. `sshd -T | grep -E "^permitrootlogin|^passwordauthentication"`
  resolves to `without-password` and `no`. Anyone auditing the file alone will reach the wrong
  conclusion.

## The research package (`apexalgo_research/`)

Separate from the live system. Nothing in here can place an order or touch a config. It exists to
answer one question: is this config an edge, or is it the best of N coin flips?

```
apexresearch/data.py        fetch, cache, date-split, cost specs, quote-quality guard
apexresearch/engine.py      the simulator. `legacy_bugs=True` reproduces the pre-Sep-2026 defects
apexresearch/strategies.py  entry/filter/exit primitives and the config generator
apexresearch/metrics.py     PF, Sharpe, deflated Sharpe, BH-FDR, bootstrap, concentration
apexresearch/funnel.py      the eleven gates, in cheap-first order, plus batch-level FDR
apexresearch/features.py    external data joined by PUBLICATION time; leak_check() for bad timestamps
apexresearch/crypto.py      Binance archive formats; CRYPTO_SPLIT_DATE; a loader that cannot return holdout
apexresearch/discover.py    campaign runner; PRIOR_TRIALS and its derivation live here
apexresearch/sync.py        CLI data pull. `--start auto` uses each instrument's own DATA_START
tests/                      regression, controls, and fix-specific suites (listed in the table below)
results/                    campaign output. 960 distinct configs on record as of 19 Sep 2026
```

### Every file in the package, and why it exists

Diagnostics live at the package root, outside the funnel. None of them can reach the holdout: they
all go through `store.load()`, which returns pre-`SPLIT_DATE` data only. None of them writes to the
data or results directories.

| file | purpose | written |
|---|---|---|
| `zero_spread_probe.py` | Scans FULL parquet files for backfilled zero-spread eras, by year and by session. Written because per-era sampling missed an eight-week block. | 13 Sep |
| `campaign_report.py` | Reads `results.parquet`: cause of death, PF distribution, per-entry and per-family breakdowns. The denominator, not the survivor list. | 13 Sep |
| `cost_decomposition.py` | Re-runs a config with spread, slippage and financing switched off in turn. Separates "costs dominate" from "the engine is wrong". | 13 Sep |
| `nas_gap.py` | Attributes the difference between two PF figures one variable at a time: pooled vs single instrument, rr, sizing, and year by year. | 13 Sep |
| `cost_era.py` | Tests whether a multi-year trend in profitability is real or an artefact of a cost constant fixed in points on an instrument that trended. | 13 Sep |
| `cost_gaps.py` | Measures the gap component of stop slippage per era from candle data. Found it smaller than the slippage constant in every year. | 19 Sep |
| `edge_or_cost.py` | Pre-screen for any registered entry: zero-cost profit factor per half with a day-blocked bootstrap interval. Answers whether a signal exists at all before a campaign is spent on it. | 19 Sep |
| `xsec_screen.py` | Cross-sectional momentum on daily bars across a wide universe. Standalone: no engine, no funnel. Measures each instrument's real-quote start itself and prints its own minimum detectable Sharpe. | 20 Sep |
| `cot_fetch.py` | Fetches CFTC Commitments of Traders (Legacy Futures Only) for NAS100, SPX500 and XAU from the CFTC's own API, **by contract code, never by name**, and stamps every row with a conservative publication time. Refuses to save if any availability lands less than three days after its as-of date. | 3 Oct |
| `cot_screen.py` | The pre-registered Phase 2 test and nothing else (see `docs/COT_PREREG.md`). | 3 Oct |
| `crypto_fetch.py` | Binance USD-M perpetual prices and funding from the public archive, BTCUSDT and ETHUSDT, January 2020 to the month before the crypto split. **Verifies every file against its published SHA-256** and downloads nothing at or after the split. | 5 Oct |
| `funding_screen.py` | The pre-registered Phase 3 test (see `docs/FUNDING_PREREG.md`). | 5 Oct |
| `funding_control.py` | The pre-registered price-reversal control for a funding pass. | 5 Oct |
| `crypto_spread.py` | Measures Binance perpetual spreads: `validate` checks the trade-based estimator against quoted spreads on a day where both exist; `days` measures sampled days in 2020-2023. Refuses holdout dates. Results in `docs/CRYPTO_COSTS.md`. | 7 Oct |
| `funding_rule.py` | The pre-registered Phase 3 Step 3 costed trading rule: hourly mark-to-market, 6 bp per side, exact funding per settlement, stress at 12 bp. | 8 Oct |
| `funding_dsr.py` | The pre-registered Step 4 check 1: the funnel's `deflated_sharpe()` on Step 3's per-trade returns at the full trial count. Failed 9 Oct; Phase 3 closed. | 9 Oct |
| `regime_null.py` | Zero-cost profit factor per (entry, volatility x trend regime), scored against a SURROGATE null that preserves bar contiguity and volatility structure. Student-t on the estimated sd. **Never compare it against 1.0**; see Phase 22. | 20 Sep |

Tests are standalone scripts, **not pytest**: each ends in a module-level `raise SystemExit`, which
crashes collection. Run `python tests\<name>.py`, one at a time.

| test | proves |
|---|---|
| `test_metrics.py` | PF/win-rate/streak arithmetic by hand; the deflation bar rises with trial count; 2000 noise strategies produce 0 survivors under BH-FDR |
| `test_engine_regression.py` | `legacy_bugs=True` is trade-for-trade identical to the notebook engines, 16 checks |
| `test_engine_bug11_12.py` | the corrected engine fixes Bugs 11a/b/c and 12 and nothing else |
| `test_split_and_clustering.py` | the split is a date not a row fraction; p-values cluster by day |
| `test_funnel_controls.py` | a planted edge passes every gate; a rigged 8-winner series is killed |
| `test_funnel_e2e.py` | a zero-edge universe produces 0 survivors (~4 min) |
| `test_review_fixes.py` | the sensitivity gate is not vacuous; BH runs over the full trial count |
| `test_wf_and_clustering_fixes.py` | walk-forward windows are calendar spans; DSR and bootstrap cluster by day; `costs_measured` gate |
| `test_features.py` | external data: null, planted-edge and planted-LEAK controls, through rank correlation and through the engine; every guard in `attach()` |
| `test_funding_screen.py` | the funding screen's null, positive and leak controls on deliberately irregular data (ms jitter, a pinned stretch, 4h intervals, missing hours); a series stamped 8h early must be refused by leak_check, since +1h cannot catch it |
| `test_funding_control.py` | reversal-only must close although its raw z is -8.4; a genuine same-direction effect survives; a residual pointing the other way closes |
| `test_funding_rule.py` | Step 3 accounting against hand-worked figures (fees, funding sign, flips, end-of-window close); fill and funding alignment with the screen; noise fails and a planted edge passes at real volatility |
| `test_funding_dsr.py` | per-trade return by hand; `PRIOR_TRIALS` matches `discover.py`; noise fails, a very strong planted edge passes, a screen-sized one scores 0.208; the luck bar scales as 1/sqrt(trades) |
| `calibrate_funding_gates.py` | not a test: reproduces the table that showed Step 3's first gates could not pass a planted edge, and the revised gates' noise and power rates. `funding_fixtures.py` builds its synthetic markets |
| `test_cot_screen.py` | the COT screen's null, positive and leak controls on a schedule WITH holiday weeks; the newer report wins a shared release instant |
| `test_supply_demand.py` | no lookahead (the impulse bar cannot fire its own zone); zones fire once, expire, and die when broken; every sensitivity neighbour produces a sample |

Run artefacts:

| file | committed? | why |
|---|---|---|
| `results/results.csv` | **yes** | the campaign denominator. What makes "N tested, 0 survivors" checkable by someone else. CSV so it diffs, greps and renders. |
| `results/results.parquet` | no | working file, regenerable, binary. Git would store a full copy per campaign. |
| `results/dashboard.json` | no | derived and disposable, per `discover.py`'s own docstring |
| `campaign_log.txt` | **yes** | raw console record of a 72-minute run. Costs 4KB. |
| `campaign_log_sd.txt` | **yes** | the same, for batch 11 (supply and demand, 105 minutes) |
| `data/*.parquet` | no | 2.26M bars, hundreds of MB, regenerable from Oanda in about an hour |

**Design principle: deep, not broad.** A config is (entry, filter, exit, family, granularity) at
default params, run across every instrument in its family with the trades POOLED. No parameter grid.
A config judged on 4 instruments x 9 years produces thousands of trades rather than 155, and sample
size is the only thing that makes a result testable once you have run a thousand trials. Parameter
neighbours exist solely for the sensitivity gate and are never allowed to replace a config.

**Gate order** (a config that dies at gate 3 never runs gates 4 to 11, and its death is RECORDED):
costs_measured, min_trades, concentration, sizeability, profit_factor, max_drawdown, walk_forward,
consistency, sensitivity, bootstrap, deflated_sharpe, then batch-level fdr. The holdout is the last
gate and is manual, never in a loop.

`costs_measured` was added 13 September 2026 and runs first because it is free. It refuses any
config whose pool contains an instrument without MEASURED slippage and financing. Flagging those
results `costs_estimated=True` was not enough: a survivor priced off a guessed spread is evidence
about the guess, and the flag was a bracket in a print statement. Toggleable via
`Gates(require_measured_costs=False)`, and the record says whether it was enforced.

**The denominator is the point.** Every config's result is stored whether it passes or fails. A
funnel that only keeps survivors is a fishing report.

### Fixes of 12 September 2026

The package inherited its engine from the notebooks in August, which means it inherited Bugs 11a,
11b, 11c and 12. `results/results.parquet` and `dashboard.json` from 8 August were produced by that
engine and are **void**, not stale. They were deleted.

- **Engine corrected**, with `legacy_bugs=True` preserving exact parity with the notebook engines so
  historical results stay reproducible. `tests/test_engine_regression.py` proves the legacy path;
  `tests/test_engine_bug11_12.py` proves the corrected one.
- **Orders carry `rr`, not an absolute `tp`.** Every entry primitive anchored its target to a
  signal-bar price while the engine sized off the fill. Corrected targets now land on exactly their
  multiple, standard deviation zero.
- **The split is a DATE (`SPLIT_DATE`), not a row-count fraction.** Instruments have different
  amounts of history, so a fractional cut put each one's train/holdout boundary on a different
  calendar date. On the test fixture the old cut separated two instruments by eight months.
- **p-values are CLUSTERED BY DAY.** Four indices firing off the same session open are one
  observation, not four. Unclustered the test fixture gave p=0.0106; clustered, p=0.1251. Nearly
  12x. The FDR gate, the single thing designed to stop mass testing producing false survivors, was
  being fed p-values an order of magnitude too small on every pooled config. `pval_unclustered` is
  kept alongside so the inflation stays visible.
- **`DATA_START` is per instrument and `assert_real_quotes()` raises.** Oanda's early index CFD
  history is backfilled from an index feed: bid equals ask equals mid, so the spread is zero and
  fills are free. Verified by sampling zero-spread share per era across 2005-2025.
  **SUPERSEDED 13 September 2026: the sampling method could not see the real boundary. See the next
  section.**

### Fixes of 13 September 2026

Four more defects, **three of them the previous day's bugs surviving in code that was never
checked**. Full detail in `BACKTEST_LOG.md` and Phase 17 of `APEXALGO_PROJECT_LOG.md`.

- **The walk-forward gate still split by row count** (Bug 13). The `SPLIT_DATE` fix landed in
  `load()` and `unlock_holdout()` and nowhere else. `gate_walk_forward` pooled window `w` across
  instruments whose window `w` covered different years. Calendar spans now, with `wf_edges` recorded.
- **`bootstrap_pf` and `deflated_sharpe` were never clustered** (Bug 14), only `pval_from_trades`
  was. Both erred permissive. Deflated Sharpe halved its own noise bar and doubled its z-score on
  pooled families: on a fixture the same Sharpe gave DSR 1.0000 (pass) unclustered and 0.8296
  (fail) clustered. Both take a `cluster` argument now; the unclustered path is bit-identical to the
  original, verified across nine seed/size combinations.
- **`DATA_START` was wrong by eight weeks** (Bug 15). Scanning full files rather than sampling found
  the backfill runs 2012-01-03 to 2012-02-28 and stops dead, identically on NAS100, SPX500 and
  US30. **Real quotes begin 2012-02-29.** `sync()` also could never repair this, because it only
  refetched when a file started *later* than requested; it trims a stale prefix now.
- **`data_tag` was the constant string `data@H1`** (Bug 16), so `config_hash` could not see
  `SPLIT_DATE` or the data range and the cumulative trial counter froze. Fingerprinted and hash-set
  based now.
- **`sync.py` had no `start=None` path at all**, despite the protocol below telling you to use one.
  It is `--start auto` now, and it is the default. `assert_real_quotes()` also ran before the
  parquet write, so a failure binned the fetched candles and killed every instrument after it.

### Before running a campaign

1. **Set `SPLIT_DATE` deliberately and write down why.** Once you sync and run, moving it is
   retrospective data selection. Currently 2022-01-01, and the reasoning for keeping it is recorded
   in `BACKTEST_LOG.md` under 13 September 2026.
2. **Check `PRIOR_TRIALS` in `discover.py`.** It feeds the deflated-Sharpe bar directly and counts
   every hypothesis evaluated outside the funnel: the notebook era, and every pre-screen, since a
   screen that changes what gets tested is a trial. **Read the number from the code, not from this
   file.** The comment block above it carries the derivation, and
   `tests/test_wf_and_clustering_fixes.py` asserts it. **This file deliberately does not state the
   value.** It went stale three times when it did, the last time the same day it was written.
   **Every new screen must be added to it before the next campaign runs.** The in-run count is
   hash-set based and handles itself. Undercounting is the same class of error as correcting BH
   against survivors instead of trials.

   *(This step read "It is 117" until 24 September, 55 trials short, while the code said 172. The
   same stale figure was in the handoff. A doc that restates a number the code owns will drift, so
   this now points at the code.)*
3. **Sync with `python -m apexresearch.sync`.** `--start auto` is the default and gives each
   instrument its own verified real-quote start date. A single global start pulls synthetic backfill
   for whichever instrument has the shortest real history.
4. **Run `zero_spread_probe.py` after any sync** and confirm in-session zero-spread is 0.00%. A
   `SYNTHETIC` line in the sync report means that instrument's `DATA_START` is wrong; the file is
   kept on disk but `load()` will refuse it, so the campaign silently runs on fewer instruments.
5. **Run every suite in `tests/` first.** They are standalone scripts, not pytest (each ends in a
   module-level `raise SystemExit`, which crashes collection): `python tests\<name>.py`, one at a
   time. About ten minutes including `test_funnel_e2e.py`.
6. **Read the denominator afterwards, not just the survivor count.** `campaign_report.py`. Zero
   survivors is also what a broken engine and a broken universe produce.

## Running it

The manager and dashboard run as systemd services on the VPS.

```
systemctl status apexalgo      # the strategy manager
systemctl status apexdash      # the dashboard
journalctl -u apexalgo -f      # live logs from all strategies
```

Adding a strategy: either drop a JSON file in `configs/`, or use the dashboard's Add form. The
account must already exist on Oanda (the system assigns strategies to accounts, it does not create
them). The manager picks up the change within about fifteen seconds.

Access: the dashboard is served over HTTPS on its own domain. Caddy runs as a reverse proxy in
front of it (`localhost:8090`), terminates TLS with an auto-renewing Let's Encrypt certificate, and
is the only thing exposed publicly — the raw dashboard port is closed to the internet in the VPS
firewall, so the only way in is Caddy on 443.

## What it deliberately does not do

- No news filter. It was never backtested, and a live-only filter would break the match between
  live and backtest.
- Strategy logic is never editable from the dashboard, only config values are. Logic stays in
  version-controlled files so a live bot can't be broken from a web form.
- The dashboard does not create Oanda accounts. Sub-accounts are made in the Oanda web UI.

## Known limitations

- Position sizing at small balances was the binding constraint on ever going live, and is resolved
  by the move to spread bet sub-accounts (0.01-unit minimum). On a CFD account, whole-unit sizing at
  £1,000-2,000 skipped nearly every setup. See below.
- **The Dow strategy's validation is VOID as of 12 September 2026.** It was a low-confidence
  survivor on ~101 trades carried by roughly ten winners, and those figures came from the defective
  engine (Bugs 11/12) *and* from a `metrics()` function whose R multiples never reconciled. It has
  never been run on the corrected engine. It is not "failed", it is unvalidated.
- **Dow trades rarely by design, and its rate is decaying.** As of 3 August 2026 it has taken zero
  live trades in roughly 21 trading days. An earlier version of this document called US30 "close to
  untradeable" at this balance, based on three observed skips. That was an overstatement from too
  small a sample and is corrected here: the backtest took **101 Dow trades over the holdout, about
  one every six trading days (~18% of days)**, so infrequent trading is expected behaviour, not a
  fault. What is real is that zero trades in 21 days is only about 1.7% likely if the backtest rate
  still held, and there is a mechanism for that: the risk budget buys a *fixed number of points*
  (£25 at 0.25% ≈ 32 points), while US30 has risen from roughly 40,000 to 52,000, so the same
  percentage volatility now spans more points and fewer days qualify. The qualifying rate falls as
  the index rises. Nothing is being loosened to compensate; 0.25% is the setting it cleared the
  holdout at.

- **Account size, resolved (4 August 2026).** A trade is only taken when the minimum tradeable size
  fits the risk budget. On a CFD account that minimum is 1 whole unit, so at £1,000-2,000 it exceeded
  the budget on nearly every setup and the strategies were effectively untradeable at the balance
  planned for real money:

  | balance | Dow (0.25%) | NAS (0.75%) | SPX (1.0%) |
  |---|---|---|---|
  | £10,000 | 31.8 pts | 95.2 pts | 127.0 pts |
  | £2,000 | 6.3 pts | 19.1 pts | 25.4 pts |
  | £1,000 | 3.2 pts | 9.5 pts | 12.7 pts |

  Observed live stops run 46-93 points on NAS and 10-57 on SPX, so at £2,000 on whole units almost
  everything skipped. Oanda's UK **spread bet sub-accounts** report `minimumTradeSize: 0.01` /
  `tradeUnitsPrecision: 2`, use the same v20 API and instruments, and quoted an identical spread to
  the CFD account in a same-second comparison. At 0.01 precision all three size correctly at
  £1,000-2,000, with actual risk landing within pennies of the intended budget.

- **Dow under-risks in practice at £2,000.** Its ideal size is often below 0.02 units — on 8 August
  it needed 0.019 and floored to 0.01, staking **53% of its intended risk**. Under-risking is safe,
  but it means Dow's live returns will run materially below its backtest, on top of it already being
  the low-confidence survivor (whose validation is now void, see above). NAS (96%) and SPX (99.7%)
  size accurately. At £1,000 the floor only
  affords Dow stops up to ~317 points, and 270-point ranges have been seen live, so wide days will
  still skip.

- **The backtest hardcodes `GBPUSD_RATE = 1.27`** while the runner uses the live rate (~1.347).
  This scales position sizes by roughly 6%. It does not affect trade selection or percentage returns
  materially, but it is a real live-vs-backtest difference and is recorded rather than ignored.

## Outstanding

Domain, HTTPS (Caddy), the closed public port, the wallpaper view, the drawdown-consistency fix,
request timeouts, the manager watchdog, and the Oanda token rotation are all done. What's left:

- **nas-orb: STOPPED (4 December 2026).** PF 0.902 at 60 trades, below 1.25, so stopped and archived as
  pre-registered, 6 trades late. No strategy is running. Detail in `BACKTEST_LOG.md`.
- **SUPERSEDED 4 December: nas-orb: EXTENDED TO 60 TRADES (5 October 2026).** At 30 clean trades PF was 1.0035 (net
  +GBP 0.78), inside the 1.00 to 1.25 band, so under the rule written on 18 September it gets exactly
  one extension. **At 60: PF below 1.25 means stop and archive, no further extension.** The circuit
  breaker stays active: stop share must stay inside the binomial 95% band around the backtest's 55%,
  about 42% to 68% at 60 trades (it was 50% at 30). **Thresholds do not move.** Detail in
  `BACKTEST_LOG.md`. *(Was "19 clean trades, PF 0.62" until 5 October.)*
- **The trade log has no financing column.** `date,direction,entry,stop_loss,take_profit,exit,units,
  pnl,result,cumulative_pnl`. Harmless for nas-orb, which flattens at session close and holds
  nothing overnight, and the balance reconciles to 1p leaving no room for a financing residual. **It
  would silently understate live costs for any strategy that holds overnight**, while the backtest
  charges financing. Add the column before running one.
- **Remove the `baseline_equity` default of 10000.0** from `dashboard.py`'s creation form and
  `runner.py`. It should be a required field. See Bug 17.
- **DONE 23 September 2026 (Bug 18): `config_path()` assumed filename == strategy name.** Configs
  are `nas.json`, `spx.json`, `dow.json`, holding `"name": "nas-orb"` and so on. This entry originally
  read "not triggered today, one click away" and described only the Save hazard. **That understated
  it.** Enable, disable and delete also used `config_path()` behind an `os.path.exists` check, so the
  dashboard's **Start, Stop and Delete buttons were returning 404 on every strategy**, and Save's
  `editing` check was always False, so Edit would have written a duplicate `nas-orb.json` beside
  `nas.json`. Fixed by `resolve_config_path()`, which resolves by the `name` field and falls back to
  `<name>.json` only for a genuinely new strategy. Verified read-only against the live configs.
- **CLOSED 19 September 2026: the era-aware cost model is NOT CORRECTABLE**, which its
  pre-registration (`docs/COST_MODEL_PREREG.md`) listed as a permitted outcome. The gap component is
  smaller than the 4.0 slippage constant in every year on both instruments, so the measurable half
  of slippage is negligible; a gap-based model fails pre-registered condition 1 by lowering costs in
  every era; and the 2026 anchor is 7 paired stop fills. **More importantly it is moot:** with all
  costs removed NAS100 session_orb sits at 1.059 and 1.066 in the two halves, both intervals
  containing 1.0. There is no edge under the costs for a better model to reveal.
- **Phase 3 is CLOSED (9 October 2026).** The costed rule passed on BTCUSDT (PF 1.306, 176 trades)
  and closed on ETHUSDT (PF 0.950); BTCUSDT then failed Step 4 check 1, deflated Sharpe 0.018
  against 0.95 at 1,148 trials. Holdout never downloaded. **Decided:** nas-orb runs to 60, and no new
  research phase starts without a data source that is free, has history for a training window and
  an unseen holdout, is usable on Oanda instruments, and is genuinely different from price,
  positioning and funding. See `docs/ROADMAP.md`, "Decision, 9 October 2026".
- **SUPERSEDED 9 October: Phase 3 is at Step 3 (5 October 2026, evening).** Funding rates on BTCUSDT and ETHUSDT passed
  the pre-registered screen and the price-reversal control (`BACKTEST_LOG.md`). That is a screen
  pass, not an edge. **Next: a costed trading rule, pre-registered with its pass criteria.** The funnel
  refuses estimated costs and no crypto fills have been measured, so the spread must first be
  measured from Binance's historical quote data. The crypto holdout (2024 onward) is NOT downloaded.
  Phases 1 and 2 are complete and closed respectively; see `docs/ROADMAP.md`.
- **The decision below now has four empty axes behind it (20 September 2026).** Cross-sectional
  momentum on daily bars across 30 instruments returned Sharpe -0.125, and regime switching between
  strategies found no cell beating a calibrated null on either instrument. The options are
  unchanged; "change the space" now means different DATA TYPES (order flow, depth, positioning),
  since different rules on the same OHLC bars have been exhausted across four structural axes.
- **Daily-resolution instruments have no verified `DATA_START`.** Nineteen of the thirty synced for
  the cross-sectional screen carried 2,000 to 2,500 bars of backfill. `xsec_screen.py` measures and
  trims per instrument, but anything promoted to the funnel needs a proper `DATA_START` entry and
  measured execution costs first.
- **TOP ITEM IS A DECISION, NOT A TASK (19 September 2026, end of day).** The space is measurably
  empty: 1,081 hypotheses, 0 survivors, and adding `supply_demand` grew the space 30% while leaving
  the best profit factor identical (1.011, same config) and the median unchanged (0.576 to 0.577).
  Costs are not the constraint either: XAU H1 pays 7.4% of risk and still produces nothing, and with
  all costs removed everything sits at a profit factor of 1.0. The three honest options are change
  the space (daily bars, different instrument classes, longer holds), finish the live test on
  nas-orb and decide about live capital, or accept the finding and stop. **"Search harder" is not
  among them.**
- **SUPERSEDED 19 September evening: strategy search, in the directions the evidence points.** Supply and demand zones
  (wider stops mean a smaller cost fraction, the binding constraint the campaign found, and no
  engine change), richer context filters (the current set is five options deep), scheduled
  macro-calendar filters (backtestable, unlike breaking news), and cross-instrument signals (needs
  engine work, `simulate()` takes one frame). Gold is the only instrument showing anything pre-cost.
- **SUPERSEDED 19 September: build an era-aware execution cost model (13 September 2026, evening).**
  `STOP_SLIPPAGE` is 4.0 points fixed, measured from recent fills. On NAS100 that is **46% of risk
  at the 2012 stop distance and 7% at the 2021 one**, because the index rose 5.5x and the constant
  did not. Cost as a share of risk fell 5.4x across the decade for reasons unrelated to any
  strategy, and `corr(cost/R, PF)` over 2012-2021 is −0.753. About half the apparent decade-long
  improvement in ORB profitability is this artefact; the other half is not explained. Build it from
  measured spread and slippage per era, **not** by inferring from profit factors, and note it will
  raise early-year results, which is the direction to be most suspicious of.
- **DECIDE WHAT THE RESEARCH HOLDOUT IS WORTH.** For NAS100 and SPX500 ORB it is already mined: the
  v2/v3 notebooks ran 2024-01 to 2026-06, entirely inside `SPLIT_DATE`'s holdout window. Either
  record it as spent for those instruments, or restrict future holdout use to instruments the
  notebooks never touched.
- **CLOSED (13 September 2026, evening): `nas_orb`'s 1.202 was never comparable** to the campaign's
  0.559 median. The v3 notebook runs 2024-01-01 to 2026-06-01 and the campaign's train+validation is
  2012-02-29 to 2021-12-31. Zero overlap. Pooling, parameters and sizing were each ruled out
  individually; it is period. 1.202 and 2021's 1.083 both still fail the 1.25 bar.
- **The first honest campaign returned 0 survivors from 730 configs** (13 September 2026, 72.5
  minutes, `data_tag data@split=2022-01-01@d850cab9`). 697 died at `profit_factor`, so gates 5-11
  got no exercise. Median PF 0.576, best 1.011, negative per-trade Sharpe on 717 of 718. A cost
  decomposition rules out an engine artefact **and** rules out an edge hiding under the costs: with
  spread, slippage and financing zeroed, profit factors sit at 1.004-1.070. Project total at that
  date 834 strategies tested, 857 hypotheses; **1,148 hypotheses as of 9 October**, 0 validated
  edges.
- **Measure DE30 and JP225 execution costs off real candles**, add them to `STOP_SLIPPAGE` and
  `FIN_PER_UNIT_NIGHT`, run `zero_spread_probe.py` on their history and set their `DATA_START`.
  They are the independent test of the ORB idea, and `gate_costs_measured` correctly refuses them
  until this is done. Each would also be a family of one, which defeats the pooling the design
  exists for.
- **DONE 23 September 2026: `apexalgo_us_risk_sweep.ipynb` had `RUN_HOLDOUT=True` in cell 14.**
  Every Run All burned a holdout look. Cell 14 now opens with the same `raise RuntimeError` guard as
  v3 cell 25.
- **`UNIT_CAP` in `data.py` is dead config.** `discover.py` hardcodes `unit_cap=100`. Inert at £15
  flat risk, but it reads as live.
- **The research engine has no margin model.** Phase 13 showed adding one to the notebook engine cut
  backtested profit by 44%. At £15 flat risk it does not bind, so the campaign is unaffected, but no
  survivor could be sized up without it.
- **`gate_sizeability` passes a one-instrument family trivially** (`min(2, len(per))`). 365 of the
  730 campaign configs were single-instrument XAU evidence as a result. Either accept it as weaker
  or make the gate say so.

- The NY-close fix is **confirmed working live** (3 August 2026). `close_position` previously sent
  both position sides, which Oanda rejects when one side holds no units, and the rejection was being
  swallowed as "already closed" — so the session close never fired and every trade rode to its stop.
  It now closes only the side holding units, returns success/failure, retries a failed close, and
  alerts. Verified in the log: `NY close, liquidating.` → `Position closed (longUnits).` → `Trade
  closed: WIN exit=7605.80 pnl=+63.98`.
- **THE OPEN ITEM IS NOW A DECISION, NOT A MEASUREMENT (Phase 16, 12 September 2026).** Four
  defects were found in the backtest engine, all predating survivor selection. Corrected:
  `nas_orb` PF **1.202** / 19.6% DD / 4/6 WF (fails the 1.25 bar by 0.048, passes the other two);
  `spx_orb` PF **0.822** / 44.9% DD / 2/6 WF (fails all three). **Survivors: 0 from 80.**
  - The win-size investigation is closed and the answer was not a bias: the backtest's close-win
    distribution is right-skewed (nas median 1.206R, spx median 1.453R) and live's +1.26R sits on
    the median. Judge small live samples against the MEDIAN, not the mean.
  - The live record of 38 trades, 11 wins (28.9%), −£129.24, PF 0.56 since the 23 August boundary is
    consistent with the corrected backtest rather than being a puzzle.
  - **The holdout is spent** (two looks, both on defective engines) and train+validation has driven
    three engine revisions, so there is no clean in-sample data left. *(Still two looks as of 13
    September 2026: the first campaign ran entirely on train+validation and `holdout_audit.jsonl`
    is untouched.)* The options are: keep
    `nas_orb` running as the only uncontaminated evidence source, retire all three, or fetch
    genuinely new data as a fresh holdout. Do not adjust `target_r`, `risk_pct` or the stop to get
    nas over the bar.
  - Superseded benchmarks, kept for the record: 1.70 / 1.40 (pre-margin), then 1.59 / 1.39
    (post-margin), both defective-engine output.
- **Done: the Bug 9 fix was demonstrated on 28 August** (an SPX range of 0.035% traded where the
  old code would have skipped it). The gate was also verified genuinely disabled on 26 August, at
  the five-session threshold this project had committed to.
- **Whether SPX is the right instrument at £2,000 is now moot: `spx_orb` fails the survivor bar
  outright on the corrected engine** (PF 0.822, 44.9% DD, 2/6 WF, Phase 16). The margin question
  below stands as a record of why its tight stops were always a double-edged feature. The 26 trades to 20 August were run
  with a live-only minimum-stop filter the backtest never had (Bug 9), so they measured a filtered
  version of the strategy: win rate and average loss tracked, but average win was 1.10R against
  1.78-2.73R and none of the 26 reached target.
  The previous 16 trades measured a broken session-close exit and then a whole-unit sizing
  constraint the backtest never had; they are archived, not deleted.
  The benchmark quoted here (`nas_orb` 36.8% / PF 1.70 / 11.3% DD, `spx_orb` 35.1% / PF 1.40 /
  17.0% DD) is **superseded: defective engine, see Phase 16.** Corrected: `nas_orb` 35.6% / PF
  1.202 / 19.6% DD / avg win 2.19R / avg loss −1.10R / worst streak 11; `spx_orb` 27.8% / PF 0.822 /
  44.9% DD / avg win 2.23R / avg loss −1.20R / worst streak 18. Expect about 1 win in 3, and treat a
  losing run shorter than ~11 as normal rather than as evidence of a fault.
- **Done (3 August 2026):** the notebooks were re-run with the patched `stats_row`
  (`stats_row_patch.py`) to capture average win, average loss and longest losing streak. All
  pre-existing metrics came back identical, confirming the patch was non-destructive.
- **Resolved (3 August 2026):** the docs previously recorded holdout PFs of 2.18 (NAS) and 1.58
  (SPX). Those figures do not belong to these strategies. `1.58` is US2000 (Russell) at rr=10 /
  0.15% risk from the batch-8 risk sweep, a variant that was binned; `2.18` appears in none of the
  notebooks, the nearest value being `2.17` for SPX at rr=5 / 0.15%, also binned. The correct
  holdout figures for the live strategies come from `apexalgo_strategy_suite.ipynb`: **NAS 2.25,
  SPX 1.41**. All docs now use these.
- **Decide the live account size before committing real money** (see Known limitations). At
  £1,500-2,000 the strategies would barely execute. This is the biggest open question in the
  project and it is a viability question, not a tuning one.
- Decide what to do about Dow. It is not broken and trades rarely by design, but its qualifying
  rate decays as US30 rises. Currently left running to accumulate forward-test data.
- Both earlier audit questions are now closed: the "duplicate" 31 July entries were the trade log's
  close-date column (Oanda `openTime` confirms 31 July and 27 July), and logged entry prices are
  signal prices rather than fills, with slippage averaging +0.32 points in both directions and every
  P&L reconciling to Oanda's `realizedPL`. Logging the actual fill price is a minor cleanup.
