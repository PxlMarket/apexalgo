# ApexAlgo — Handoff

**Paste this as the first message in a new chat, then add your question.**
Current as of 4 December 2026.

---

## 1. HOW TO WORK WITH ME

- Be direct and concise. Challenge bad ideas, call out bullshit, be honest even when it isn't what
  I want to hear. Talk like a real person, not a corporate assistant. Swearing is fine when it comes
  from actual reason. **No em dashes**, no corporate buzzwords, no dramatic adjectives.
- **Only output code or finished content unless I ask you to explain.** For edits, give the specific
  lines or blocks that change, not a whole-file rewrite. When brainstorming, short bullets.
- **Always give exact step-by-step commands, and always say WHICH MACHINE each runs on.** I mix them
  up constantly. VPS prompt is `root@casper-bot:~#`, my PC is `PS C:\Users\p>`. One command at a
  time where pasting several could tangle them. Assume I may be on my phone with no PC access.
- **Give me commands, not markdown to paste into a terminal.** I have pasted documentation into
  PowerShell more than once because it wasn't clear. If it's file content, hand me a file.
- **Test before you hand it over.** Dry-run or validate code against synthetic data, and tell me
  what you tested AND what you could not. Be explicit about the limits: you can't reach the Oanda
  API or my VPS from your sandbox, so say so and tell me how to verify once deployed.
- **If you don't know why something happened, say so.** "I don't know" is fine. Don't invent a
  plausible cause and present it as the reason. If evidence later contradicts something you told me,
  say that plainly and correct it.

### Core principle: honesty over hope
Only trade strategies that survive honest backtesting. Never fake or flatter results, never paper
over a losing run. If it's a bad run, say so. If it's within normal variance, say that too rather
than inventing a problem.

**Things not to suggest, even if I ask in a weak moment:**
- Don't raise `risk_pct` or loosen a validated parameter to force more trades.
- Don't propose live-only filters that were never backtested (a live/backtest mismatch means
  trading something never validated). **This has already caused Bug 9 — see below.**
- Don't move strategy LOGIC into anything dashboard-editable. Logic lives in version-controlled
  files; config values are editable.
- Small parameter grids are for robustness checks, never for picking winners. Reject samples under
  ~30 trades. Win rate is meaningless without profit factor.

### Security
The Oanda token has leaked into chat more than once.
- **Never ask me to paste a config file.** Tell me to redact first, or better, give me a command
  that reads the value without printing it.
- Before any git commit: `git grep --cached "<first-6-of-token>"` must return nothing. Remind me.
- Secrets are gitignored and stay that way: `apexalgo/configs/`, `apexalgo/data/`, `wall_key`,
  `twelvedata_key`, `dash_auth.json`, `APEXALGO_BOT_REFERENCE.docx`.

---

## 2. WHAT THE PROJECT IS

Automated intraday trading system, Python on the Oanda v20 API, running live on **demo** accounts
via systemd on a Hetzner VPS. UK-based, GBP. I'm 15. Started manual trading Sept 2025, automation
Feb 2026, current multi-account system July 2026.

The one structure that ever looked like an edge is the **New York cash-open Opening Range Breakout
(ORB)**. **1,148 hypotheses tested** (breakdown under "Before any campaign" in section 5), 3 ever
selected, **0 surviving once the backtest engine was
corrected on 12 September 2026** (section 3). It doubles as a CV/portfolio piece, so the GitHub repo must be
honest and unfakeable: dated logs that cross-reference git history and the broker's own records.

Long term I'd like to sell it, but there is nothing for sale and the edge is unproven.

---

## 3. CURRENT STATE (the important part)

### The headline: the validated edge does not survive a corrected engine

On 11-12 September 2026 four defects were found in the backtest engine (`simulate`), all of them
predating survivor selection. Corrected, train+validation, live-matched sizing:

| | trades | win rate | PF | max DD | MC dd95 | worst streak | WF | bar |
|---|---|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | **1.202** | 19.6% | 41.0% | 11 | 4/6 | PF FAIL, DD PASS, WF PASS |
| `spx_orb` | 399 | 27.8% | **0.822** | 44.9% | 79.2% | 18 | 2/6 | all FAIL |

**`spx_orb` and `dow_orb` were stopped on 12 September 2026.** Only `nas_orb` (`-006`) is live.
Final figures: spx 14 trades / 4 wins / −£88.45 / PF 0.460 / avg win +1.006R; dow 14 / 5 / −£13.39 /
PF 0.580 / avg win +0.876R. Zero targets in 28 trades, which is what the corrected engine predicts.
Archived with the broker's transaction dumps under
`/root/apexalgo/archive/2026-09-12-post-engine-v3/` (VPS only, the config backups carry the token).

Bar is PF >= 1.25, max DD <= 25%, WF >= 4/6.

`spx_orb` is dead (dropping its top 3 wins gives PF 0.720). `nas_orb` is marginal, not dead: it
misses PF by 0.048 and clears the other two, but its 19.6% drawdown is partly sequence luck, with a
bootstrap 95th percentile of 41.0%. `dow_orb` has never been run on this engine and its old figures
are void.

**Survivors of the full funnel: 0 from 1,148 hypotheses tested (one idea passed a SCREEN and closed at Step 4 on 9 Oct, see section 5). The old benchmark (nas PF 1.59, spx 1.39) is void. Do not quote it.**
**"80 tested, 3 survived" is also wrong wherever you see it: 3 were SELECTED, 0 survived.**

### The win-size question is CLOSED, and the answer was not a bias

The backtest's session-close win distribution is right-skewed: nas median 1.206R, spx median
1.453R, with the top 10% of close-wins carrying ~31% of all close-win R. Live's +1.26R from 11
samples sits on the median. Four small samples of a tail-driven population look exactly like a
structural ratio without being one, and those four overlapped in time and partly in trades anyway.

**Use the MEDIAN, not the mean, when comparing small live samples.**

Exit mix matches too: backtest nas 57.0% stop / 41.1% close / 1.9% target, spx 68.4% / 30.3% / 1.3%,
against live 55% / 45% / 0%.

### The four defects (now Bugs 11 and 12, section 6)

Bug 11: (a) the entry bar was never tested against the stop; (b) fills on the wrong side of their
own stop were traded, 49 nas / 60-64 spx, contributing roughly half of each strategy's entire
backtested profit despite being impossible live; (c) `result` came from which branch fired, not the
P&L. Bug 12: the take-profit was anchored to the 09:45 bar's open while sizing and R used the fill,
so a 10R target hit anywhere from 0.072R to 63.2R. Bug 11 inflated, Bug 12 suppressed.

Patches: `patches/entry_bar_stop_patch.py`, `patches/tp_at_fill_patch.py`. Re-run:
`notebooks/apexalgo_strategy_suite_v3.ipynb`.

### Live forward test — 38 trades since the 23 Aug 2026 clean boundary

Net −£129.24, PF 0.56, win rate 28.9%. Per strategy: nas 13 trades / 2 wins / −£54.54,
spx 13 / 4 / −£70.20, dow 12 / 5 / −£4.50.

This no longer needs explaining as variance or as a bug. It is consistent with the corrected
backtest.

### THE OPEN QUESTION — it is now a decision, not a measurement

The holdout has been looked at twice, once on the defective engine and once on the partly-corrected
one. It is spent. Train+validation has driven three engine revisions. **There is no clean in-sample
data left to make a decision with.** The three honest options:

1. Keep `nas_orb` running live as the only uncontaminated evidence source, judged on live trades
   alone with no expectation borrowed from the backtest. At PF 1.20 and a 35% win rate that needs
   far more than 30 trades to separate from noise, so the timeline is months.
2. Retire all three and go back to strategy search with the corrected engine.
3. Fetch genuinely new data (later date range, or a different instrument family) and treat it as a
   fresh holdout.

**Do not** adjust `target_r`, `risk_pct` or the stop to get nas over 1.25. The grid already shows
`target_r` 5 gives 1.06 and `None` gives 1.10, so 10 is the best of three on this data and
re-picking it is the overfitting the protocol exists to prevent.

A `raise RuntimeError` guard now sits at the top of the holdout cell so a Run All cannot burn a
third look. It has already caught one.

## 4. THE STRATEGY

NY-open ORB, Zarattini style. Pure signal logic in `apexalgo/strategies/orb.py` — it knows nothing
about Oanda, sizing or state.

- 09:30 NY 15-minute candle sets the opening range (high/low) and direction (close above open =
  long).
- Enter at market on the next candle, 09:45 NY.
- Stop at the opposite end of the range.
- Target 10R (5R for Dow), **or flatten at the session close, 15:45 NY** — whichever comes first.
- One trade per day, Mon-Fri, NY-anchored so DST is handled.

Universal risk gates live in `runner.py` and apply to every strategy: skip if size < `min_units`;
cap size by available margin; reject a stop too tight relative to price (**this last one is
DISABLED, `min_or_fraction = 0.0` — see Bug 9**).

### Backtest benchmark (engine v3, live-matched sizing, the figures to judge live against)
| | trades | win rate | PF | max DD | avg win | avg loss | worst streak |
|---|---|---|---|---|---|---|---|
| `nas_orb` | 416 | 35.6% | **1.202** | 19.6% | 2.19R | −1.10R | 11 |
| `spx_orb` | 399 | 27.8% | **0.822** | 44.9% | 2.23R | −1.20R | 18 |

Session-close win medians: nas **1.206R**, spx **1.453R**. Use the median, not the mean, for small
live samples: both distributions are right-skewed and the mean sits in the tail.

Superseded, kept so the chain is visible: 1.70 / 1.40 (pre-margin), then 1.59 / 1.39 (margin
modelled, 155/154 trades). Both were produced by the defective engine.

`dow_orb`: never run on engine v3. Its batch-8 figures (101 trades, 9.9% win rate, PF 3.10) came
from a different metrics function and **do not reconcile** (PF 3.10 at 9.9% implies wins 28x losses,
impossible against a 5R target). Void, not failed. Do not project from them.

---

## 5. INFRASTRUCTURE

- **VPS:** Hetzner CX22, Ubuntu 24.04, `ssh root@<VPS_IP>`, hostname `casper-bot`.
  **SSH is KEY-ONLY**, password auth disabled. ufw allows only 22, 80, 443 — anything on a new port
  is unreachable unless proxied through Caddy.
- **Gotcha:** SSH auth settings live in `/etc/ssh/sshd_config.d/50-cloud-init.conf`, NOT the main
  config. Editing `sshd_config` appears to work and changes nothing.
- **Oanda:** practice, GBP, **V20 SPREAD BETTING** accounts (0.01-unit sizing; the CFD accounts only
  did whole units, which is why the strategies were untradeable at £2,000 — see Bug/Phase history).
  Margin rate 1/30 (3.33%).
  - `-006` nas-orb NAS100_USD 0.75% risk: **stopped 4 Dec 2026** at its 60-trade rule (PF 0.902). Nothing is running.
  - `-007` spx-orb SPX500_USD 1.00%: stopped 12 Sep 2026, `"enabled": false`
  - `-008` dow-orb US30_USD 0.25%: stopped 12 Sep 2026, validation void
  - Each funded £2,000. `-001` to `-005` are retired CFD accounts.
  - **Regenerate the API token AFTER creating any sub-account** — a token issued earlier returns 403
    for it.
- **Services (systemd, enabled at boot):** `apexalgo.service` (manager.py, live trading),
  `apexdash.service` (dashboard, port 8090, public via Caddy at
  `https://<dashboard-domain>`), plus caddy, n8n, ffmpeg-server, casperdash, fail2ban, ufw.
- **Disabled, leave off:** `x11vnc.service` (was an unauthenticated root desktop on 0.0.0.0 — found
  and killed 29 Aug), `ibgateway`, `trading-services`, `casper-bot.service` (points at a deleted
  script; **its existence does NOT mean live trading is broken** — a previous chat got this wrong).

### Repo: `github.com/PxlMarket/apexalgo-trading-bot` (private)
Local `C:\Users\p\Downloads\Trading_Bot\`, branch `main`.
```
apexalgo/            live system -> maps to /root/apexalgo/ on the VPS
apexalgo_research/   automated validation funnel (gates, FDR, controls)
docs/                the four dated logs
notebooks/           backtest notebooks with saved results
patches/             engine patches, each with reasoning + test notes
legacy/              retired bots, kept deliberately (has its own README)
README.md            at root
```

### Research package: `apexalgo_research/`
Separate from the live system, cannot place orders. Config = (entry, filter, exit, family,
granularity) at DEFAULT params, run across every instrument in a family with trades POOLED. No
parameter grid. Ten gates, cheap first, every result recorded pass or fail. Batch-level BH-FDR over
EVERY hypothesis tested, not just survivors.

Patched 12 Sep 2026: it had inherited Bugs 11a/b/c and 12 from the notebooks (`legacy_bugs=True`
reproduces them for regression parity), plus two of its own. The split was a row-count fraction and
is now a fixed `SPLIT_DATE`. p-values assumed independent trades and are now clustered by day:
unclustered 0.0106 vs clustered 0.1251 on the test fixture, a factor of 11.8, so the FDR gate was
being fed p-values an order of magnitude too small. `results/results.parquet` from 8 Aug is void.

Patched again 13 Sep 2026, four more defects, **three of them the 12 Sep bugs surviving in code that
was never re-read**: the walk-forward gate still split by row count; `bootstrap_pf` and
`deflated_sharpe` were never day-clustered and both erred permissive (same Sharpe, DSR 1.0000 pass
unclustered vs 0.8296 fail clustered); `DATA_START` was wrong by eight weeks and `sync` could never
repair it; `data_tag` was a constant so the trial counter froze. A `costs_measured` gate now runs
first and refuses any pool containing an instrument with estimated rather than measured costs.

**First campaign, 13 Sep 2026: 730 configs, 0 survivors, 697 dead at `profit_factor`.** Median PF
0.576, best 1.011, positive Sharpe on 1 of 718. A cost decomposition (zero spread, zero slippage,
zero financing) returns PF 1.004-1.070, which means the engine is clean AND there is no edge under
the costs.

**nas-orb (18 Sep): 19 clean trades, PF 0.62, STOPPING RULE IS WRITTEN AND FIXED.** At exactly 30 clean
trades: below PF 1.00 stop and archive; 1.00 to 1.25 gets ONE extension to 60 and no more; 1.25+
continues as a re-validation candidate. Circuit breaker at any count if live behaviour diverges from
the backtest. **These thresholds do not move even if the era-aware cost model raises the backtested
benchmark.** 19 trades decides nothing: breakeven win rate is 29.9% and P(4 or fewer wins in 19) is
28.5%. *(Superseded 5 Oct: at 30 trades PF was 1.0035 and it extended to 60. See section 7.)*

**Bug 17 (18 Sep): the dashboard understated every percentage fivefold.** `compute_stats()`
hardcoded a 10,000 baseline against a real `baseline_equity` of 1947.06. Max DD read 0.8%, actually
4.30%. Gain read -0.68%, actually -3.48%. Absolute figures were always right. **The kill switch was
NOT affected.** Fixed and deployed. Do not trust any percentage screenshotted before this date.

**THE RESEARCH HOLDOUT IS NOT CLEAN for NAS100 and SPX500 ORB.** `SPLIT_DATE` is 2022-01-01 and the
v2/v3 notebooks ran 2024-01 to 2026-06, entirely inside it. The "two looks" figure refers to the
NOTEBOOK's own internal holdout, a different window. `holdout_audit.jsonl` reads zero and means
nothing for those instruments. Unlocking it there is not out-of-sample evidence.

**`nas_orb`'s 1.202 is explained and closed.** It was measured on 2024-25, the campaign on 2012-21,
zero overlap. Pooling, rr and sizing each ruled out separately. It still fails the 1.25 bar.

**PHASE 3 IS CLOSED (9 Oct). Do not reopen it.** Costs measured (`docs/CRYPTO_COSTS.md`): 6 bp per
side plus exact funding, stress 12 bp. Step 3 costed rule (gates revised BEFORE any real return,
because calibration showed the first set could not pass a planted edge six times the screen's size):
BTCUSDT PF 1.306 on 176 trades, passed; ETHUSDT PF 0.950, closed. Step 4 check 1, the funnel's own
deflated Sharpe at 1,148 trials: **DSR 0.018 against 0.95, fail**, inside the estimate written before
it ran. Checks 2 to 5 never ran, the holdout was never downloaded, and nothing else (other windows,
coins, open interest, maker fees) is tried in its place. **Even a pass was untradeable here: the FCA
bans crypto derivatives for UK retail, and exchanges need users to be 18.** Full record in
`docs/FUNDING_PREREG.md` (result section) and `BACKTEST_LOG.md`.

**PHASE 3: THE FIRST PRE-REGISTERED PASS (5 Oct evening).** *(Superseded 9 Oct by the block above.)* Funding rates on Binance BTCUSDT and
ETHUSDT perpetuals, z-scored over 90 days, predict weaker next-8-hour returns when high: IC -0.040
(z -2.58) and -0.032 (z -2.07). Held at +1 hour, no leak signature, and survived the
pre-registered price-reversal control. **A screen pass, not an edge**: marginal, BTC and ETH are
correlated, sixth idea screened (~47% chance one passes by luck), longer trends untested, and the
effect is about fee-sized. **Data facts:** only the public archive works (the API returns HTTP 451);
`calc_time` is the END of the funding period, verified against the premium index; crypto split is
2024-01-01 and the holdout is NOT downloaded. All in `apexresearch/crypto.py`.

**EXTERNAL DATA, PHASES 1 AND 2 OF THE ROADMAP (3-5 Oct).** `features.attach()` joins a non-price
series by PUBLICATION time and refuses one that does not state it; `leak_check()` catches timestamps
earlier than reality. **A planted leak scored PF 2.231 against 2.233 for a real edge: profit factor
cannot tell them apart.** COT speculator positioning then closed on all three instruments (NAS100
nearest at z -2.06 against 2.13, closed as pre-registered; see `docs/COT_PREREG.md`). **Any COT work
must select by contract code, never name** (the CFTC renamed `209742` five times).

**nas-orb extended to 60 trades (5 Oct)**: PF 1.0035 at 30. Not a pass. See section 7.

**Bug 18 (23 Sep): the dashboard's Start, Stop and Delete returned 404 on every strategy**, because
`config_path(name)` builds `<name>.json` and the files are `nas.json` etc. Fixed with
`resolve_config_path()`. **Never verify a dashboard fix by pressing Start on a stopped strategy**: it
re-enables it on a live account. Verify read-only by importing the module on the VPS.

**FOUR AXES TESTED, ALL EMPTY (20 Sep).** Added: cross-sectional momentum on daily bars across 30
instruments (Sharpe -0.125, CI contains 0), and regime switching between strategies (no cell beats a
calibrated surrogate null on NAS100 or XAU). Cumulative trial count at that date **1,132** (`PRIOR_TRIALS` 172); read the current value from the code.

**If you touch `regime_null.py`: NEVER compare its cells against 1.0.** Stops sized from ATR plus
regimes classified from ATR inflate null PF to 1.1+ with no edge. The surrogate MUST keep
`open[i] == close[i-1]` (real M15 bars are contiguous to the tick) or the null collapses to ~0.73
and everything beats it. **Sanity check: null means must sit near 1.0.** If they don't, stop.

**Verify every delivered file by checksum before running it.** Two regime runs used a broken version
because the fix was never presented for download.

**THE SEARCH SPACE IS EMPTY, MEASURED (19 Sep evening).** Batch 11 added `supply_demand` and grew
the space 30% (730 -> 950 configs). **The best PF did not move: 1.011, same config. Median 0.576 ->
0.577. Sharpe positive on 1 of 938.** 1,081 hypotheses tested at that date (1,132 from 20 Sep), 0 survivors. **Costs are NOT the
constraint**: XAU H1 pays 7.4% of risk and still produces nothing. The top item is now a DECISION
(change the space / finish the live test / stop), not a task. **"Search harder" is not an option.**

**THERE IS NO EDGE IN NAS100 session_orb, MEASURED DIRECTLY (19 Sep).** With every cost removed,
zero-cost PF is 1.059 early and 1.066 late, both 90% intervals containing 1.0. Zero-cost moves
+0.007 across the decade while full-cost moves +0.288. The decade improvement is the cost drag
shrinking, not a signal appearing, and `nas_orb`'s 1.202 is a coin flip surfacing. **Do not treat
the live forward test as capable of validating an edge.** The stopping rule from 18 Sep is unchanged
regardless, because pre-registration means thresholds do not move when the story changes.

**The era-aware cost model is CLOSED as not correctable** (19 Sep), the outcome
`docs/COST_MODEL_PREREG.md` listed as permitted. Gap component smaller than the 4.0 constant in
every year, gap-based model fails condition 1, 2026 anchor is 7 fills. Moot anyway given the above.

**Gold is the only instrument showing anything pre-cost**, 1.197 [1.070, 1.335] in its late half.
34% chance of one such exclusion in four intervals under the null. A direction, not a result.

**`STOP_SLIPPAGE` has an era problem, and it is REAL rather than an artefact.** 4.0 points fixed is 46% of risk at NAS100's 2012 stop and 7%
at its 2021 one. Cost as a share of risk fell 5.4x across the decade, `corr(cost/R, PF) = -0.753`,
and about half the apparent improvement in ORB profitability is that artefact. **Do NOT lower the
constant**: it is measured, and the change would flatter every result. Build an era-aware model
from measured per-era spread and slippage instead.

**Before any campaign:** set `SPLIT_DATE` deliberately and write down why (moving it later is
retrospective data selection; currently 2022-01-01 and the reasoning is in `BACKTEST_LOG.md`);
check `PRIOR_TRIALS` in `discover.py` (derivation in the comment above it, value asserted in
`tests/test_wf_and_clustering_fixes.py`); it feeds the deflated-Sharpe bar. **Read the number from
the code. This file deliberately does not state it**: copies of it here went stale twice, reading 117
until 24 Sep and then 172 until 5 Oct, the second time in a sentence that said the code was the
source of truth; sync with `python -m apexresearch.sync` (`--start auto` is the
default, and `start=None` had NO code path until 13 Sep); run `zero_spread_probe.py` after the sync
and confirm 0.00% in-session zero-spread; run every suite in `tests/` first (standalone scripts, not
pytest: `python tests\<name>.py`, one at a time); read `campaign_report.py` afterwards, because
zero survivors is also what a broken engine produces.

**Data:** real Oanda bid/ask quotes start **2012-02-29** for NAS100/SPX500/US30, 2014-01-02 for
US2000, 2006-03-20 for XAU, and 2005 for FX. Anything earlier is backfilled mid prices with a ZERO
SPREAD, i.e. free fills. `assert_real_quotes()` raises on it. *(The "2012" in earlier versions of
this file came from a per-era sample that could not see an eight-week block. Scan whole files.)*
Six index CFDs are tradeable at £2,000 (`min_size` 0.01): NAS100, SPX500, US30, US2000, DE30,
JP225. **DE30 and JP225 have estimated, not measured, execution costs, so `gate_costs_measured`
refuses them.** They remain the real independent test of the ORB idea; measure their slippage and
financing off real candles first, and note each would be a family of one, which defeats pooling.

### Deploy loop
Edit on PC → `scp` to VPS → syntax check → `systemctl restart apexalgo` → verify it came up →
copy into repo → token scan → commit → push. Optionally `md5sum` vs `Get-FileHash` to confirm repo
and VPS match. **Never edit via the GitHub web interface** (has caused merge conflicts).

---

## 6. BUG HISTORY — read this before diagnosing anything

Eighteen bugs found. **Five were live-vs-backtest divergences** (6 to 10): the live system doing
something the backtest never did. Every one of those five was found the same way: **comparing what
the broker actually says against what the bot believes.** Not by reading code, not by watching the
dashboard. Bugs 11 to 16 were in the backtest engine and research package and were found by reading
code and testing against fixtures. Bugs 17 and 18 were in the dashboard. *(This line read "Ten bugs
found" until 24 September, eight behind.)*

| # | what |
|---|---|
| 1-5 | Early execution bugs on the retired bot: re-entry loop, margin overflow, NY-close spam, a timezone bug trading the wrong candle, and a forced 1-unit minimum causing oversized trades. |
| 6 | **Session close never worked.** `close_position` sent both position sides; Oanda rejects a close naming a side with no units, and the rejection was caught and logged as success. Every trade rode to its stop. |
| 7 | **`int(float("0.92")) == 0`** — sub-1-unit positions read as flat, so the close never fired. Appeared the day fractional sizing went live. |
| 8 | **Completed trades silently lost, biased toward WINS.** Oanda's `/trades` returned NO_SUCH_TRADE for a trade its own transaction stream referenced with a P&L. Fixed by reconciling from transactions. Recovered record went from "7 trades, −£42" to "12 trades, +£6". |
| 9 | **A live-only 0.1% minimum-stop filter the backtest never had.** Halved the average win; spx PF 1.51 → 1.13, which would have FAILED the survivor bar. Disabled 20 Aug. |
| 10 | **Close reported success but didn't close.** 7 Sep (US Labor Day) the closeout was accepted then cancelled `MARKET_HALTED`, no exception raised. Position rode overnight. Now verifies the response for rejects AND re-queries the broker. |
| 11 | **Three defects in the BACKTEST engine, all predating survivor selection.** (a) the entry bar was never checked against the stop (93 nas / 120 spx trades); (b) fills on the wrong side of their own stop were traded and were the most profitable cohort in the dataset, +£7,001 and +£6,242 against total nets of £14,766 and £11,161, despite `orb.py` refusing those days and Oanda rejecting the order; (c) `result` came from which branch fired, not the P&L. nas PF 1.534 -> 1.096, spx 1.344 -> 0.812. |
| 12 | **Take-profit anchored to the wrong price.** `strat_ny_orb` built `tp` from the 09:45 bar's open while the engine filled at the next bar's open and measured `rpu` from the fill. A 10R target hit anywhere from 0.072R to 63.2R. `orb.py` measures both from the execution price. **This one SUPPRESSED results**: fixing it moved nas 1.096 -> 1.202. Every TARGET exit now prints exactly 10.000R. |
| 13 | **Walk-forward gate still split by row count.** The 12 Sep split fix reached `load()` and `unlock_holdout()` but not `gate_walk_forward`, which pooled window `w` across instruments whose window `w` covered different years. |
| 14 | **Day-clustering reached one of three places.** `pval_from_trades` was clustered; `bootstrap_pf` and `deflated_sharpe` were not, and both erred PERMISSIVE. Same Sharpe: DSR 1.0000 pass unclustered, 0.8296 fail clustered. |
| 15 | **`DATA_START` wrong by eight weeks, and `sync` could never repair it.** Real US-index quotes begin 2012-02-29, not 2012-01-03; per-era sampling could not see the block. `sync` only refetched files starting too LATE, so a start date moved forward left the synthetic prefix in place forever. |
| 16 | **`data_tag` was the constant string `data@H1`.** `config_hash` could not see `SPLIT_DATE` or the data range, so a resync overwrote old rows and the cumulative trial counter froze. |
| 17 | **Every dashboard percentage understated fivefold.** `compute_stats()` hardcoded a 10,000 baseline against a real 1,947. Max DD read 0.8%, actually 4.30%. **The kill switch was NOT affected.** The first fix shipped broken and silently reproduced the bug. |
| 18 | **Dashboard Start, Stop and Delete returned 404 on every strategy.** `config_path(name)` builds `<name>.json` but the files are `nas.json` etc. Save's `editing` check was always False, so Edit would have written a duplicate config the manager watches. Logged a week earlier as a latent hazard when it was already live. |

**Standing rules:**
- When live diverges from backtest in *shape* rather than magnitude, look for a rule that exists on
  one side and not the other.
- **Audit the validation engine, not just the live system.** Bugs 11 and 12 were in `simulate`.
  Read the live strategy file against the backtest line by line rather than assuming they match.
- **A defect can suppress results as easily as inflate them.** 11 inflated, 12 deflated. Don't
  assume the direction any more than the magnitude.
- **Measure a distribution before diagnosing its mean.** Repeated small samples of a right-skewed
  population look exactly like a structural bias.
- **Never let a notebook cell mutate a global partway down.** A stray `RISK_GBP = 100.0` made
  results depend on execution order.

**Also learned:** the backtest had **no margin model** (Phase 13). Adding one cut backtested P&L by
44% and corrected the benchmark from 1.70/1.40 to 1.59/1.39 *(both since superseded by the engine
correction: 1.202/0.822)*. A quarter of spx trades get margin-capped at £2,000, and that is true at
any account size because equity cancels out of the margin-binding condition. The backtest also **does not model market holidays**, which is now known
and unmeasured.

**Operational rules learned the hard way:**
- Never touch `state_*.json` during market hours — `day_committed` is what stops a restart
  re-firing the day's signal. Wiping it mid-session caused two invalid trades on 4 Aug.
- Reset the measurement, not the money. Move `baseline_equity` to current balance and archive the
  logs; don't reset broker balances.
- Archive the broker's own transaction dumps, not just local logs.
- Don't trust one API endpoint's view of the truth.
- Never let a failed lookup retry forever.

---

## 7. WHAT'S OUTSTANDING

1. **nas-orb is STOPPED (4 Dec).** PF 0.902 at 60 trades, below 1.25, so stopped and archived as the
   rule required. It ran 6 trades past the point because the rule was not in code (principle 43). **Do
   not restart it.** Next: Phase 5, Oanda client positioning. The data checks are done (`book_probe.py`,
   `book_timing.py`, see `docs/ROADMAP.md` "Update, 4 December 2026"); the pre-registration is drafted
   and needs its power and minimum useful effect computed on synthetic data before it is committed.
   *(This item read "nas-orb is EXTENDED TO 60 TRADES" until 4 Dec.)*
2. **No new research phase without a qualifying data source** (decided 9 Oct, `docs/ROADMAP.md`,
   "Decision, 9 October 2026"). Phase 3 is closed. A new phase needs a data source that is free, has
   enough history for a training window AND an unseen holdout, is usable on instruments Oanda
   actually offers, and is genuinely different from price bars, positioning and funding. **No more
   crypto-perp work**: untradeable from the UK. **The trial count is never reset or lowered for a new
   data type.** At 1,148 trials the deflation bar is about 3.3 divided by the square root of the trade
   count, so a new idea must be much stronger or much more frequent than funding was. *(This item read
   "Phase 3, Step 3: a costed trading rule" until 9 Oct.)*
3. **The broader decision the research has earned** (section 3): six structurally different
   approaches, two of them on outside data, all closed. Chosen 9 Oct: finish the live test (item 1)
   and decide from there. Stopping with the documented answer stays legitimate. Searching harder is
   not an option. *(This item listed the options without a choice until 9 Oct.)*
4. **dow and spx are stopped (12 Sep, `enabled: false`)** and are not to be restarted without
   re-validation on the corrected engine. dow also under-risks at £2,000 (the 0.01-unit floor means
   it can stake ~53% of intended risk). *(This item read "re-validate or retire dow" until 24 Sep.)*
5. 6 apt updates pending on the VPS, non-urgent.
6. A "how this is built" page drafted for the website (`website_how_this_is_built.md`) — not
   published. It sells nothing, and must not start to: selling at 15 raises real issues (contracts
   with minors are voidable; FCA financial promotion rules). Get legal advice before any money
   changes hands.

**The goal, unchanged:** find out honestly whether this makes money. On the backtest side the answer
is no, across four structurally different approaches on price data and 1,148 counted hypotheses,
with one pre-registered screen passed since on crypto funding data, which then closed when its
trading result could not be told apart from luck. `nas_orb`'s PF
1.202 was measured on 19 Sep to be a coin flip surfacing as costs fell relative to a rising index
(zero-cost PF 1.059 and 1.066 in the two halves of a decade), not an edge, so the live test is
checking for surprises rather than validating anything. The polished dashboard was never evidence
the edge is real, and neither, it turns out, was the backtest.

*(Superseded 24 Sep: this paragraph previously framed nas_orb at 1.202 as "worth forward-testing for
months on the only evidence source that isn't contaminated", which predated the zero-cost
measurement.)*
