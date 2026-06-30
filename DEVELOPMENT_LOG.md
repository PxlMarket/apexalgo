# ApexAlgo — Development Log

A dated, first-person build diary of this project from the start. It records the dead ends and
the breakthroughs honestly, including the day I retired my own best-looking strategy because the
data said to. It sits alongside the technical log (`APEXALGO_PROJECT_LOG.md`) and the data table
(`BACKTEST_LOG.md`); together they cross-reference each other and the broker's own records.

---

**Mid September 2025**

I started looking into trading, creating a TradingView account on 11 September 2025. From then
until mid-February 2026 I focused on manual trading practice on TradingView — learning strategy
logic, chart reading, and how trades actually behave — before moving toward automation.

**18 February 2026**

I began converting my manual trading ideas into structured logic for backtesting, translating my
discretionary rules into code, primarily using RealTest and Pine Script concepts.

**20 February 2026**

My focus shifted to debugging execution issues. I needed to ensure trades would actually trigger
in a live-market simulation, so I refined my entry logic and worked out why certain conditions
weren't being met.

**27 February 2026**

I validated my backtesting environments and hit a major hurdle: the strategy appeared to execute
on the data but produced no actual trades. I spent the day trying to identify the disconnect in my
order placement logic.

**1 March 2026**

I moved away from basic experiments toward a more viable, structured approach. I started defining
specific concepts like demand levels and began exploring the 9:30–9:45 Opening Range Breakout
(ORB) strategy.

**15 March 2026**

The scope expanded beyond code into brokers and infrastructure costs. I researched VPS hosting,
data feeds, and automation tools, and built a spreadsheet to estimate realistic monthly operating
expenses including commissions and slippage.

**28 March 2026**

I started integrating more advanced tooling. I worked with Claude via an MCP server to connect my
strategy logic with execution infrastructure, and began building a full automated pipeline
integrating TwelveData for historical data, Backtesting.py for the engine, and Google Sheets for
logging. I started defining core components: execution, data flow, and scripting for a
TradingView-based bot.

**29 March 2026**

I researched scalping strategies for automated bots (EMA crossovers, RSI, VWAP) and set target
stats: 0.02% risk per trade, a 45–60% win rate, ~3 trades per week. I built a Pine Script v1 for
the Nasdaq 100, but it failed immediately — it tried to risk over £450 on a single trade because
the position sizing formula didn't account for the contract's point value.

**30 March 2026**

The data pipeline finally held up; I fetched about 24,000 rows of data and got the Google Sheets
integration working. But the strategy was still a ghost — zero trades, which pointed to a logic
failure rather than a technical one.

**31 March 2026**

I confirmed the engine *can* execute trades, but my entry conditions were too strict — the ORB
timing and EMA alignment filters were so tight no valid signals formed. I also found issues with
hard-coded timestamps not aligning with the data feed.

**1 April 2026**

An intense development day. I explored bridging TradingView via an MCP server, researched the
architecture for a gold bot and a EURUSD scalping bot, and set up a PostgreSQL database to store
candlestick data. I built a cost-tracking plan and spreadsheet — initially I thought I'd need £82
a month, then realized I could cut it to £18–£30 by running locally and using TradingView alerts.
Technically I was still fighting an "ultimate strategy" (ORB + FVG + displacement) that produced
zero trades because it was over-constrained.

**2 April 2026**

I realized the fully autonomous phone-to-PC workflow wasn't possible on my Windows setup, so I
shifted to Google Colab (cloud-based, accessible from my phone). I tested a Bollinger Band Squeeze
strategy on ETH (+10.1% over 60 days), optimized it to +34.5%, but a 2-year test revealed it
struggled in bull markets — so I started adding regime filters.

**7 April 2026**

A breakthrough session. I finally diagnosed the "zero-trade" bug: a position sizing error. On
EURUSD the formula was trying to buy $620,000 of units for a $10,000 account, so the engine
silently rejected the orders. After fixing the sizing and testing 1,000 combinations across
assets, Gold emerged as the standout. The Casper ORB on Gold 15m returned 32.49% in-sample. I
validated it out-of-sample, added realistic Interactive Brokers (IBKR) costs, and it showed
+42.89% over six months with zero losing months. I built the production bot with direct IBKR
integration and safety controls including a kill switch, connected it to an IBKR paper account,
and detected my first live signal.

**8 April 2026**

A logistical issue — I forgot to have TWS open, so the bot couldn't connect. I established a daily
routine: log into TWS before school, let the bot run in the afternoon.

**9 April 2026**

First successful bracket order placement. The bot detected a long signal and placed entry,
take-profit, and stop-loss perfectly. The only problem: it used a limit order, and the market
moved past it before it could fill.

**10 April 2026**

I fixed the fill issue by changing the entry to a market order. I also deployed the bot to a
Hetzner VPS in Germany and set up Discord notifications for startups, trades, and errors.

**11 April 2026**

I added auto-reconnect logic to handle mid-session disconnections, and completed "Batch 2" of
features: trade outcome tracking and a persistent CSV trade log that survives restarts.

**12 April 2026**

I finalized "Batch 3": Discord commands (`!status`, `!stats`) and a live Google Sheets dashboard.
I tested a 1-hour EMA filter for extra confirmation, but the backtest showed it reduced
performance, so I left it disabled.

**13 April 2026**

A major roadblock: a long signal fired but didn't fill because my IBKR paper account lacked
permissions for Metals or CFDs. My permission requests were rejected, so I had to reconsider my
broker.

**16 April 2026**

I switched from IBKR to Oanda, rewriting the `IBKRBroker` class into an `OandaBroker` class — much
cleaner, and it runs natively on the Ubuntu VPS. I also fixed persistent bugs around phantom trade
detection and P&L calculations.

**17 April 2026**

My first full session on Oanda went smoothly. No trades taken, but the daily summary arrived
correctly and the duplicate message bug was gone.

**20 April 2026**

My first successful trade on Oanda — a short signal on Gold, with the daily summary correctly
showing the open position.

**21 April 2026**

I fixed a bug where the kill switch triggered incorrectly because of wrong GBP/USD math, and
updated everything to display in £. I added "carried-over position protection" so the bot doesn't
open new trades if a prior day's trade is still active.

**22 April 2026**

I stabilized the VPS setup, creating systemd service files so the VNC server, IB Gateway, and the
bot all start automatically on reboot and self-heal if they crash.

**1 May 2026**

The bot took its first trade on the fully corrected production script — a long on Gold that hit
the stop loss. I verified the R:R was exactly 3.25:1 as intended.

**4 May 2026**

I deployed a major fix to the breakout detection logic, changing it to wait until 13:45 UTC to
prevent false signals on the ORB candle itself. I also fixed position sizing that was still doing
odd GBP/USD division.

**5 May 2026**

I fixed what might be the most important bug yet: the bot was using the still-forming candle
(`candles[-1]`) for detection instead of the last confirmed closed candle (`candles[-2]`). This
ensures the live bot actually follows the backtest.

**7–8 May 2026**

I conducted a full strategy code audit, confirmed all parameters were correctly implemented, and
created a complete strategy analysis document.

**11–12 May 2026**

After continued losses, I questioned whether I needed more confluences. I built a full Confluence
Optimizer in Google Colab, testing 30+ filters. The result: some looked good in-sample but failed
out-of-sample, suggesting the base strategy was still the most robust.

**18 May 2026**

I deployed a strategic improvement after walk-forward validation: an R2 regime filter (skip the
session if Gold moved too much in the prior 4 hours) and an increased RR of 4.0. Walk-forward
showed an average return of +41.8%.

**19 May 2026**

The R2 filter correctly fired, skipping a session because Gold had already moved $39.99 against a
$16.55 threshold. I started assessing how broker costs affect long-term profitability.

**20 May 2026**

First trade with the new strategy: a short that hit the stop loss. All calculations verified
correct.

**22 May 2026**

Second trade was a win — it hit take profit overnight for +£707.40. An Oanda server outage
corrupted the P&L display, so I improved my trade lookup and retry logic.

**23 May 2026**

I corrected Oanda display issues and continued planning VPS infrastructure costs.

**25 May 2026**

Third trade hit the stop loss.

**26 May 2026**

Fourth trade hit take profit for another +£707.40.

**27 May 2026**

The R2 filter correctly skipped the session as Gold moved over $84. Running total: +£707.40.

**28 May 2026**

I fixed Discord display bugs that were showing 0.00% total return and resetting my max drawdown
stats.

**29 May 2026**

I fixed a bug where Discord commands showed all trades as losses because the CSV was missing a
header row. After the fix, `!stats` correctly showed a 50% win rate and +£490.87 cumulative P&L. I
also started work on a 12-strategy backtest suite for the ApexAlgo website.

**30–31 May 2026**

I built a dedicated trading P&L spreadsheet to model total profitability including operating
expenses (Claude subscription, VPS hosting). I researched Oanda's pricing for Gold CFDs,
calculating expected trading costs of roughly 0.02%–0.05% of account value per trade, and got a
dashboard tracking everything from win rate to net profit automatically.

**Early June 2026**

I took a step back and looked at the Casper Gold bot honestly. I built a new, strict backtest
engine using Oanda bid/ask data rather than mid-prices. The result was painful: Casper was dead —
a 19.8% win rate and a massive drawdown. I retired it rather than sell a fake strategy. My
principle is now locked in: only trade strategies that survive honest, multi-stage testing.

**June 2026 — Strategy Search Phase**

I ran 47 strategies through the honest engine across four batches.
- Batches 1–3: almost everything failed out-of-sample validation.
- Batch 4: I tested the "Trade With Pat" commercial model — all 12 had a profit factor below 1.0,
  exposing the advertised "74% win rate" as meaningless.

Out of 47, only two survived: the NY-Open ORB for NAS100 and SPX500, which passed on unseen
holdout data with profit factors of 2.18 and 1.58.

**12 June 2026**

I deployed the live bots on a shared engine (`orb_bot.py`) as two independent services — `nasbot`
and `spxbot` — on the Hetzner VPS. Both live on a demo account with £10,000 each. I use Oanda for
both data and execution so the feed matches the backtest exactly.

**19 June 2026**

A major execution bug: the SPX bot spammed 30 orders in 10 minutes because a very tight opening
range ballooned the position size, and the "traded today" flag wasn't setting on failed orders.
Fix: save the flag *before* the order attempt, and cap required margin at 50% of available.

**23–25 June 2026**

I fixed a liquidation spam bug at the NY close. More importantly, I discovered a timezone/polling
bug: the bot was trading the 10:00 NY candle instead of the 09:30 open. I rewrote the logic to
scan specifically for the 09:30 NY candle so it's immune to timing delays.

**26–27 June 2026**

I investigated connection drops — they turned out to be brief Oanda API blips, so I improved the
Discord alerting to only warn me if an outage lasts more than a minute, and to always confirm when
it reconnects.

**30 June 2026**

I found and fixed the final major bugs. I resolved a duplicate 1:00 AM entry caused by a UTC/NY
date mismatch. I also fixed the most damaging bug: the bot was forcing a "minimum 1 unit" trade
when the risk-based size was below 1, causing large unvalidated losses. I synced this with the
backtest — if the size is below 1, the trade is skipped.

**Current status (30 June 2026)**

The bots are finally executing the strategy correctly. The account is down to ~£8,600, but I've
established that the losses came from the execution bugs I've now fixed, not the strategy itself. I
need about 25–30 clean trades before I can fairly judge live performance against the backtest. I'm
keeping risk safe and accepting that my £10k account may be a bit small for NAS100 — I'd rather
skip trades than break my risk budget.
