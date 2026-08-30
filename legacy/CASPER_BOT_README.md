# Casper ORB Bot — Full Technical README

**Version:** Production (cleaned June 2026)
**Instrument:** XAU/USD (Gold CFD)
**Broker:** Oanda (practice or live)
**Data Feed:** TwelveData (15min candles)
**Infrastructure:** Hetzner VPS, Ubuntu 24.04, systemd

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [Infrastructure](#2-infrastructure)
3. [File Structure on VPS](#3-file-structure-on-vps)
4. [Strategy Logic](#4-strategy-logic)
5. [Code Architecture](#5-code-architecture)
6. [State Persistence](#6-state-persistence)
7. [Discord Integration](#7-discord-integration)
8. [Google Sheets Integration](#8-google-sheets-integration)
9. [Safety Systems](#9-safety-systems)
10. [Configuration Reference](#10-configuration-reference)
11. [Deployment](#11-deployment)
12. [Common Errors and Fixes](#12-common-errors-and-fixes)
13. [Known Bugs Fixed](#13-known-bugs-fixed)
14. [Trade Lifecycle](#14-trade-lifecycle)
15. [Account and Performance Tracking](#15-account-and-performance-tracking)

---

## 1. Project Overview

Casper ORB is a fully automated intraday gold trading bot. It runs 24/7 on a Hetzner VPS in Germany, connects to Oanda's practice or live API, fetches 15-minute XAU/USD candles from TwelveData, and trades an Opening Range Breakout (ORB) strategy with a retest entry filter.

The bot was built from scratch and has gone through multiple iterations. The current production version includes:
- Walk-forward validated strategy parameters
- R2 regime filter (skips overextended sessions)
- Full state persistence across restarts
- Discord notifications and command interface
- Google Sheets live dashboard
- News filter (Forex Factory)
- Self-healing via systemd

**Account:** Oanda practice account `101-004-XXXXXXXX-001` (GBP, £10,000 baseline)
**Fresh start date:** 18 May 2026 (strategy refresh with R2 filter + RR 4.0)

---

## 2. Infrastructure

### VPS
- **Provider:** Hetzner Cloud
- **IP:** <VPS_IP>
- **OS:** Ubuntu 24.04 LTS
- **Cost:** ~£3.89/month
- **Access:** `ssh root@<VPS_IP>`

### systemd Service
The bot runs as a systemd service called `casperbot`. This means:
- It starts automatically on VPS reboot
- It restarts automatically within 10 seconds if it crashes
- It runs in the background 24/7

**Key commands:**
```bash
systemctl restart casperbot        # restart the bot
systemctl stop casperbot           # stop the bot
systemctl status casperbot         # check if running
journalctl -u casperbot --no-pager | tail -20   # last 20 log lines
journalctl -u casperbot --no-pager | tail -50   # last 50 log lines
journalctl -u casperbot --no-pager --since '2026-06-04 13:00:00'   # logs since a specific time
```

### Service File Location
`/etc/systemd/system/casperbot.service`

Key settings in the service file:
```
Restart=always
RestartSec=10
```
This is what makes the bot self-healing.

### Installed Python Packages
```bash
pip install oandapyV20 requests gspread google-auth --break-system-packages
```

---

## 3. File Structure on VPS

```
/root/
├── casper_bot_production.py    # main bot script
├── bot_state.json              # persistent state (survives restarts)
├── trade_log.csv               # trade history with cumulative P&L
├── casper_bot.log              # full text log file
├── gservice_account.json       # Google Sheets service account credentials
└── PAUSE_BOT                   # create this file to pause trading (delete to resume)
```

### bot_state.json Structure
This file persists all critical state across restarts. If it gets corrupted or lost, the bot will start fresh with zeroed state.

```json
{
  "peak_equity": 10672.02,
  "max_drawdown_pct": 6.16,
  "last_date": "2026-06-05",
  "summary_sent_date": "2026-06-05",
  "weekly_report_sent_date": "2026-06-05",
  "monthly_report_sent_date": null,
  "session_traded_today": false,
  "session_breakout_dir": null,
  "session_traded_date": "2026-06-05",
  "session_pending_order_id": null,
  "session_open_trade": null,
  "session_r2_checked_today": false,
  "session_r2_skip_today": false,
  "session_r2_date": "2026-06-05"
}
```

**Key fields:**
- `peak_equity` — highest ever NAV, used for drawdown calculation. Never resets on recovery.
- `max_drawdown_pct` — worst ever drawdown percentage. Only ever increases.
- `session_open_trade` — full dict of any currently open trade. Set when trade fills, cleared when it closes. If the bot restarts while a trade is open, this ensures outcome detection continues.
- `session_r2_skip_today` — if True, the session is already marked as skipped for today due to R2 filter. Persisted so a mid-session restart can't bypass it.

### trade_log.csv Structure
```
date,direction,entry_price,stop_loss,take_profit,exit_price,pnl,result,cumulative_pnl
```
The `cumulative_pnl` column carries forward from the previous row. This is what the `!stats` command and weekly/monthly reports read from.

---

## 4. Strategy Logic

### Session Window
- **Days:** Monday to Thursday only (Friday excluded)
- **Pre-session check:** 12:00 UTC
- **ORB candle:** 13:30 UTC 15-minute candle
- **Earliest breakout detection:** 13:45 UTC (one full candle after ORB)
- **Session end:** 16:00 UTC
- **Max trades per day:** 1

### Parameters (Locked — Walk-Forward Validated)
```python
atr_period:     21      # ATR lookback period
retest_atr_mul: 1.95    # retest zone = 1.95 × ATR from ORB level
sl_atr_buffer:  1.26    # SL distance = opposite ORB edge + 1.26 × ATR
rr:             4.0     # reward-to-risk ratio (updated from 3.25)
ema_period:     54      # EMA trend filter period
```

### Step-by-Step Logic

**Step 1 — Mark the ORB**
At 13:30 UTC, the bot identifies the 15-minute candle that opened at exactly 13:30. It records its high and low as `orb_high` and `orb_low`.

**Step 2 — Wait for breakout**
After 13:45 UTC, the bot checks the last confirmed closed candle (`candles[-2]` — NOT `candles[-1]` which is still forming). A breakout is confirmed when:
- LONG: `candle_close > orb_high` AND `candle_close > EMA(54)`
- SHORT: `candle_close < orb_low` AND `candle_close < EMA(54)`

The EMA filter ensures breakouts align with the current trend direction.

**Step 3 — Wait for retest**
After a breakout is detected, the bot watches for a retest. Using the confirmed closed candle:
- LONG: `candle.low` pulls back within `1.95 × ATR` of the ORB high, while close still holds above it
- SHORT: `candle.high` pulls back within `1.95 × ATR` of the ORB low, while close still holds below it

**Step 4 — Calculate signal**
On a valid retest:
```
LONG:
  SL = orb_low - (1.26 × ATR)
  RPU = entry_price - SL
  TP = entry_price + (RPU × 4.0)

SHORT:
  SL = orb_high + (1.26 × ATR)
  RPU = SL - entry_price
  TP = entry_price - (RPU × 4.0)

Position size:
  risk_gbp = account_equity × 0.02
  risk_usd = risk_gbp × GBP/USD rate
  size_oz = int(risk_usd / RPU)
  size_oz clamped between 1 and 50
```

**Step 5 — Place LIMIT order**
A LIMIT entry order is placed at the signal price with attached SL and TP (GTD — expires after 30 minutes if unfilled).

### R2 Regime Filter
Before looking for a breakout, the bot runs the R2 check once per day:
- Looks back 16 bars (4 hours) from the ORB candle
- Calculates the price move from 4 hours prior to the ORB open
- If `move > 1.5 × ATR(21)`: session is skipped, Discord alert sent
- This filter raises win rate from ~43% to ~57% by avoiding overextended sessions
- Validated across 6 rolling walk-forward windows

### News Filter
- Fetches Forex Factory calendar once per day (no API key needed)
- Blocks trading 60 minutes before AND after any High-impact USD or XAU event
- If the fetch fails, trading is allowed (fail-safe)

### candles[-2] Rule
This is critical. The bot always uses `candles[-2]` (the last fully closed candle) for all decisions, never `candles[-1]` (the still-forming candle). Using [-1] would mean the bot reacts to intra-candle price movements that don't exist in backtests, making live results diverge from backtested results.

---

## 5. Code Architecture

### Classes

**`Candle`** (dataclass)
Simple OHLCV container. Timestamp is always UTC-aware.

**`Signal`** (dataclass)
Holds all details of a trade signal: direction, entry, SL, TP, size, risk, ORB levels, ATR, EMA, timestamp. Has a `format_alert()` method for plain-text Discord output.

**`Notifier`** (static class)
All Discord communication goes through here. Two webhooks:
- `DISCORD_WEBHOOK_URL` — alerts channel (signals, outcomes, summaries)
- `DISCORD_COMMANDS_WEBHOOK_URL` — commands channel (!status, !stats responses)

Methods: `send()`, `discord_embed()`, `discord_cmd_embed()`, `send_trade_alert()`, `send_trade_outcome()`, `send_daily_summary()`, `send_weekly_report()`, `send_monthly_report()`, `send_startup()`, `send_error()`

**`DataFeed`**
Fetches 15-minute (and optionally 1-hour) candles from TwelveData REST API. Returns a list of `Candle` objects sorted oldest-first. Handles HTTP errors, rate limits, and API format changes (TwelveData changed their error format in May 2026 — the bot handles both old and new formats).

**`Indicators`** (static class)
- `atr(candles, period)` — simple average true range (high - low average)
- `ema(candles, period)` — exponential moving average on closes

**`NewsFilter`**
Fetches and caches Forex Factory calendar. `is_high_impact_window(now)` returns `(blocked: bool, reason: str)`. Cache is per-day.

**`RiskManager`**
Handles all risk calculations, state persistence, and safety checks.
- `new_day()` — resets daily P&L, trades counter, halted flag
- `update_equity()` — updates peak equity and max drawdown
- `can_trade()` — returns `(bool, reason)` — checks kill switch, daily limit, trade count, pause file
- `record_trade()` — increments daily trade counter
- `_save_state()` / `_load_state()` — reads/writes `bot_state.json`

**`TradeLogger`**
CSV read/write for trade history. Handles header validation on startup (rewrites header if missing or corrupt). Key methods: `log_trade()`, `get_cumulative_pnl()`, `get_period_stats()`, `count_trades_closed_on()`.

**`GoogleSheetsLogger`**
Logs trades and daily equity to Google Sheets. Uses service account credentials at `/root/gservice_account.json`. Writes to "Trades" and "Daily" tabs. Silently disabled if credentials are missing or import fails.

**`DiscordCommandListener`**
Runs in a background daemon thread. Polls the Discord commands channel every 5 seconds for new messages. Handles: `!status`, `!log`, `!pause`, `!resume`, `!stats`, `!help`. Uses the Discord REST API with the bot token.

**`OandaBroker`**
All Oanda API interaction. Key methods:
- `_connect()` — creates API instance, tests with AccountSummary
- `is_alive()` — ping test, used every poll cycle
- `try_reconnect()` — exponential backoff reconnect (up to 10 attempts)
- `get_balance()` — returns account NAV in GBP
- `has_open_position()` — returns `True/False/None` (None = API error, caller skips poll)
- `get_gbpusd_rate()` — live GBP/USD mid price, falls back to 1.27
- `execute_trade(signal)` — places LIMIT order, returns `"FILLED:tradeID:fillPrice"` or `"PENDING:orderID"` or `None`
- `check_pending_order(order_id)` — checks fill status of pending limit order
- `get_closed_trade_by_id(trade_id)` — looks up specific closed trade by ID, falls back to `_find_recent_closed_trade()`
- `close_all_gold()` — emergency close of all XAU/USD positions (used by kill switch)

**`CasperBot`**
Main orchestrator. Contains:
- `__init__()` — initialises all components, restores state from RiskManager
- `check()` — called every 30 seconds, runs the full strategy logic
- `run()` — main loop: connection monitoring, pre-session check, daily summary, trade outcome tracking, weekly/monthly reports, calls `check()`
- `_reset_daily()` — resets daily state at midnight and saves to state file

---

## 6. State Persistence

State persistence was a major fix area. The bot needs to survive restarts without losing critical information. Here is what gets persisted and why:

| Field | Why it's persisted |
|---|---|
| `peak_equity` | Drawdown calc needs all-time high, not just current session |
| `max_drawdown_pct` | Never allowed to reset — worst-ever figure |
| `session_traded_today` | Prevents taking a second trade after restart |
| `session_breakout_dir` | Prevents re-detecting the same breakout after restart |
| `session_pending_order_id` | Allows checking fill status of order placed before restart |
| `session_open_trade` | Full trade dict — allows outcome detection after restart even if trade closes overnight |
| `session_r2_checked_today` | Prevents re-running R2 check after restart |
| `session_r2_skip_today` | Prevents bypassing R2 skip after restart (critical — caused a false trade on 2 June 2026) |
| `session_r2_date` | Date-gates R2 restore so it clears correctly at midnight |

### Restore Logic on Startup
In `CasperBot.__init__()`, after `RiskManager` loads state:

1. **Session state** (`traded_today`, `breakout_dir`, `pending_order_id`) — restored only if `session_traded_date == today`. If it's a new day, these reset to defaults.

2. **Open trade** (`_open_trade`) — restored **regardless of date**. A trade placed on Friday can close on Monday; the bot must detect that close whenever it happens.

3. **R2 state** (`_r2_checked_today`, `_r2_skip_today`) — restored only if `session_r2_date == today`. If it's a new day, both reset to False.

---

## 7. Discord Integration

### Two Webhooks
| Webhook | Channel | Purpose |
|---|---|---|
| `DISCORD_WEBHOOK_URL` | trading-bot-summaries | All automated alerts |
| `DISCORD_COMMANDS_WEBHOOK_URL` | commands | Responses to !commands |

### Bot Token
Used by `DiscordCommandListener` to read messages from the commands channel. The token must have "Read Message History" and "Read Messages" permissions on the command channel.

Command channel ID: `1496981629913272461`

### Automatic Notifications Sent
| Trigger | Message |
|---|---|
| Bot starts | CASPER ORB BOT STARTED embed |
| Bot stops | CASPER BOT STOPPED (via ExecStopPost in systemd) |
| 12:00 UTC weekdays | PRE-SESSION CHECK with news events |
| Breakout detected | Plain text: "Gold breakout UP/DOWN at $X — watching for retest" |
| Retest signal | TRADE SIGNAL embed with full details |
| Limit order placed | Plain text confirmation |
| Limit order filled | Fill price vs signal price, actual risk |
| Limit order expired | LIMIT ORDER EXPIRED embed |
| R2 filter fires | Plain text: "R2 filter active — session skipped. Gold moved $X (threshold $Y)" |
| Carried-over position | SESSION SKIPPED — POSITION STILL OPEN embed |
| Trade closes | TRADE CLOSED WIN/LOSS embed with P&L and running total |
| 16:05 UTC weekdays | DAILY SUMMARY embed |
| Friday 17:30 UTC | WEEKLY REPORT embed |
| Last trading day of month 16:15 UTC | MONTHLY REPORT embed |
| Kill switch triggered | KILL SWITCH TRIGGERED embed |
| Connection lost | CONNECTION LOST — AUTO-RECONNECTING embed |
| Reconnected | AUTO-RECONNECTED or CONNECTION RESTORED embed |

### Commands
| Command | Response |
|---|---|
| `!status` | Connection, balance, daily P&L, open position, pause status |
| `!log` | Last 5 completed trades from CSV |
| `!stats` | All-time win rate, P&L, Sharpe estimate |
| `!pause` | Creates PAUSE_BOT file, halts trading |
| `!resume` | Deletes PAUSE_BOT file, resumes trading |
| `!help` | Lists all commands |

---

## 8. Google Sheets Integration

**Spreadsheet name:** "Casper ORB Dashboard"
**Service account file:** `/root/gservice_account.json`
**Enabled flag:** `GSHEET_ENABLED = True`

### Tabs
- **Trades** — one row per closed trade: date, direction, entry, SL, TP, exit, P&L, result, cumulative P&L
- **Daily** — one row per day: date, equity, daily P&L, trades taken, cumulative P&L. Updates existing row if date already exists.

If Google Sheets credentials are missing or the import fails, the bot logs an error and continues without Sheets — it does not crash.

---

## 9. Safety Systems

### Kill Switch (-15% max drawdown)
If account NAV drops 15% below `peak_equity`:
- All XAU/USD positions are closed immediately
- `PAUSE_BOT` file is created (trading halted even after restart)
- Discord alert sent
- Bot continues running but takes no trades

To re-enable after reviewing: delete the PAUSE_BOT file or use `!resume` in Discord.

### Daily Loss Limit (-4%)
If daily P&L hits -4% of start-of-day equity:
- Trading halted for the rest of the day
- Resets automatically at midnight (new day)

### Max 1 Trade Per Day
`MAX_TRADES_PER_DAY = 1`. Enforced via `daily_trades` counter in RiskManager.

### Carried-Over Position Check
Before looking for new trades, the bot checks `has_open_position()`. If True, the session is skipped entirely — no new trade is opened on top of an existing one. Alert sent once per day to avoid Discord spam.

**Important:** `has_open_position()` returns `None` on API error. The bot treats `None` as "assume position exists" and skips the session. This prevents accidentally opening a second position during an API blip.

### Pause File
Create `/root/PAUSE_BOT` to pause. Delete to resume. Works via `!pause`/`!resume` Discord commands or manually via SSH.

### Reconnect Logic
If Oanda API goes down, the bot attempts reconnection with exponential backoff:
- Delays: 5s, 10s, 20s, 40s, 60s, 120s, 300s
- Max 10 attempts
- Discord alert on first failure and on final failure

---

## 10. Configuration Reference

All config is at the top of `casper_bot_production.py`:

```python
# Oanda
OANDA_API_TOKEN  = "..."          # Oanda API token
OANDA_ACCOUNT_ID = "101-004-..."  # account ID
OANDA_PRACTICE   = True           # True = demo, False = live
OANDA_INSTRUMENT = "XAU_USD"
ACCOUNT_CURRENCY = "GBP"
CURRENCY_SYMBOL  = "£"

# Data
DATA_API_KEY = "..."   # TwelveData API key
SYMBOL       = "XAU/USD"
INTERVAL     = "15min"

# Strategy (DO NOT CHANGE — walk-forward validated)
PARAMS = {
    "atr_period":     21,
    "retest_atr_mul": 1.95,
    "sl_atr_buffer":  1.26,
    "rr":             4.0,
    "ema_period":     54,
}

# Risk
RISK_PER_TRADE    = 0.02   # 2% per trade
MIN_ORDER_OZ      = 1
MAX_ORDER_OZ      = 50
LIMIT_EXPIRY_MINS = 30     # cancel unfilled limit after 30 mins

# Safety
MAX_DAILY_LOSS_PCT = 0.04   # -4% daily halt
MAX_DRAWDOWN_PCT   = 0.15   # -15% kill switch
MAX_TRADES_PER_DAY = 1
PAUSE_FILE         = "/root/PAUSE_BOT"

# Session (UTC)
ORB_HOUR        = 13
ORB_MINUTE      = 30
ORB_CANDLE_MINS = 15    # wait until 13:45 before detecting breakouts
SESSION_END     = 16
PRE_SESSION     = 12

# R2 Filter
R2_FILTER_ENABLED = True
R2_LOOKBACK_BARS  = 16     # 16 × 15min = 4 hours
R2_MAX_MOVE_ATR   = 1.5    # skip if move > 1.5 × ATR

# News Filter
NEWS_FILTER_ENABLED    = True
NEWS_FILTER_CURRENCIES = ["USD", "XAU"]
NEWS_FILTER_IMPACT     = ["High"]
NEWS_BLACKOUT_MINUTES  = 60

# Polling
POLL_SECONDS = 30

# Files
STATE_FILE     = "/root/bot_state.json"
TRADE_LOG_FILE = "/root/trade_log.csv"

# Discord
DISCORD_WEBHOOK_URL          = "..."
DISCORD_COMMANDS_WEBHOOK_URL = "..."
DISCORD_BOT_TOKEN            = "..."
DISCORD_COMMAND_CHANNEL_ID   = 1496981629913272461

# Google Sheets
GSHEET_SERVICE_ACCOUNT_JSON = "/root/gservice_account.json"
GSHEET_SPREADSHEET_NAME     = "Casper ORB Dashboard"
GSHEET_ENABLED              = True

# HTF Filter (disabled — backtest showed it reduced performance)
HTF_FILTER_ENABLED = False
HTF_EMA_PERIOD     = 54
HTF_INTERVAL       = "1h"
```

---

## 11. Deployment

### First-Time Setup
```bash
# On VPS
pip install oandapyV20 requests gspread google-auth --break-system-packages
```

### Deploying an Updated Script
From PowerShell on your local machine:
```powershell
scp C:\Users\p\Downloads\casper_bot_production.py root@<VPS_IP>:/root/
ssh root@<VPS_IP> "systemctl restart casperbot && journalctl -u casperbot --no-pager | tail -10"
```

### Checking the Bot is Running
```powershell
ssh root@<VPS_IP> "journalctl -u casperbot --no-pager | tail -20"
```

Healthy startup looks like:
```
INFO | Loaded state: peak=$X traded_today=False ...
INFO | Restored session state: ...
INFO | CASPER ORB BOT -- GOLD (Oanda)
INFO | Discord command listener started
INFO | performing request .../summary
INFO | performing request .../openPositions
INFO | performing request .../summary
```

### Manually Patching bot_state.json
If state needs manual correction (e.g. restoring a missed open trade):
```bash
ssh root@<VPS_IP>
cat /root/bot_state.json   # view current state
python3 - <<'EOF'
import json
with open('/root/bot_state.json', 'r') as f:
    state = json.load(f)
# make changes here e.g.:
state['session_open_trade'] = {
    "date": "2026-06-02",
    "direction": "SHORT",
    "entry_price": 4504.25,
    "stop_loss": 4522.83,
    "take_profit": 4421.59,
    "size_oz": 13.0,
    "trade_id": "2915"
}
with open('/root/bot_state.json', 'w') as f:
    json.dump(state, f)
print(json.dumps(state, indent=2))
EOF
systemctl restart casperbot
```

### Rebuilding the Trade Log CSV
If the CSV gets corrupted or has phantom entries:
```bash
python3 - <<'EOF'
import csv
correct_trades = [
    # add your trades here as dicts
]
columns = ["date","direction","entry_price","stop_loss","take_profit",
           "exit_price","pnl","result","cumulative_pnl"]
cumulative = 0.0
rows = []
for t in correct_trades:
    cumulative += float(t["pnl"])
    t["cumulative_pnl"] = f"{cumulative:.2f}"
    rows.append(t)
with open('/root/trade_log.csv', 'w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
print("Done")
for r in rows:
    print(f"  {r['date']} {r['direction']} {r['pnl']} cumulative={r['cumulative_pnl']}")
EOF
```

---

## 12. Common Errors and Fixes

### Bot restarted mid-session and took a trade when R2 had already skipped
**Cause:** Before fix, `_r2_skip_today` was only held in memory and reset to False on restart.
**Fix:** Already applied. `session_r2_skip_today` is now persisted to `bot_state.json` and restored on startup.
**If it happens again:** Check `bot_state.json` — `session_r2_skip_today` should be `true` for today's date. If it's `false` despite the R2 having fired, patch it manually and restart.

### Trade closed overnight but no Discord notification, not logged in CSV
**Cause:** Before fix, `_open_trade` was not persisted. Bot restart lost the trade reference.
**Fix:** Already applied. `session_open_trade` is now persisted to `bot_state.json`.
**If it happens again:** Check `bot_state.json` — `session_open_trade` should contain the open trade dict. If it's `null`, patch it manually using the trade details from Oanda and restart. Then check the CSV after the trade closes — if still missing, add it manually.

### Bot sent false WIN notification but trade is still open
**Cause:** Oanda returned 401 on the `openPositions` endpoint. The bot treated the error as "no position" and triggered the close detection path, using the estimated P&L from SL/TP.
**Fix:** Already applied. `has_open_position()` now returns `None` on API error. The outcome tracking block skips the poll when `None` is returned.
**If it happens again:** Check logs around the time of the false notification — you'll see `ERROR | Position check error: {"errorMessage":"Insufficient authorization..."}`. Patch `bot_state.json` to restore `session_open_trade` with the correct trade dict, restart the bot. Manually correct the CSV to remove the phantom entry and recalculate cumulative P&L.

### Daily summary shows "Safety Status" field missing or summary not sending
**Cause:** Before fix, `send_daily_summary()` referenced undefined variable `dd` instead of `dd_display`, causing a NameError that silently crashed the function.
**Fix:** Already applied. Variable renamed to `dd_display` throughout.

### CSV cumulative P&L is wrong / running total in Discord is inflated
**Cause:** Usually a double-logged trade (e.g. phantom entry from a false WIN detection).
**Diagnosis:** `cat /root/trade_log.csv` — check for duplicate dates or unexpected rows.
**Fix:** Rebuild the CSV manually using the script in section 11.

### `!stats` shows all trades as losses
**Cause:** CSV was missing the header row (historical bug, now fixed).
**Fix:** Already applied. `TradeLogger._ensure_file()` now validates and rewrites the header on startup if missing or corrupt.

### Bot not taking trades during session window
Check in order:
1. `journalctl -u casperbot --no-pager | tail -30` — look for reason
2. Is `_r2_skip_today` True? (check logs for "R2 filter active")
3. Is there a carried-over position? (check logs for "Carried-over position")
4. Is the news filter blocking? (check logs for "NEWS FILTER")
5. Is the bot paused? (`ls /root/PAUSE_BOT`)
6. Has the kill switch or daily limit fired? (check logs for "KILL" or "DAILY LIMIT")
7. Is there no ORB found? (check logs for "ORB:" — should appear once per day)
8. Has a breakout been detected? (check logs for "Breakout UP/DOWN")
9. Is the retest condition not being met? (no "Retest" log line means price hasn't pulled back)

### TwelveData returning no candles
**Cause:** API key invalid, rate limit hit, or symbol not found.
**Logs will show:** `TwelveData API: unauthorised` or `rate limit hit` or `no values`
**Fix:** Check `DATA_API_KEY` in the script config. TwelveData free tier has 800 requests/day — at 30-second polling during a 4-hour window that's ~480 requests/day, leaving headroom.

### Oanda connection lost
**Logs will show:** `Oanda connection failed: ...` followed by reconnect attempts.
**Bot behaviour:** Exponential backoff reconnect, Discord alert after first failure and after all attempts exhausted.
**Manual fix:** If bot gives up reconnecting, `systemctl restart casperbot`.

---

## 13. Known Bugs Fixed

| Date Fixed | Bug | Impact |
|---|---|---|
| Apr 2026 | Phantom close detection — wrong trade being read | False trade outcomes |
| Apr 2026 | Risk sizing using 2oz instead of 13-18oz | Wrong position size |
| Apr 2026 | GBP/USD kill switch math wrong | Kill switch triggering incorrectly |
| May 2026 | `candles[-1]` instead of `candles[-2]` | Bot trading on unconfirmed candles — live diverged from backtest |
| May 2026 | Breakout detection before 13:45 UTC | False signals on ORB candle itself |
| May 2026 | CSV header missing — !stats showed all losses | Wrong stats in Discord |
| Jun 2026 | `session_open_trade` not persisted | Overnight trade closes not detected after restart |
| Jun 2026 | `session_r2_skip_today` not persisted | R2 skip bypassed on mid-session restart (caused false trade 2 Jun) |
| Jun 2026 | `has_open_position()` returned False on API error | 401 error triggered false WIN detection |
| Jun 2026 | `dd` undefined in `send_daily_summary()` | Daily summary crashed on Safety Status field |
| Jun 2026 | `_equity_at_trade_open` never set | Fallback P&L estimator always assumed WIN |
| Jun 2026 | Dead `self.bot`/`hasattr` branches | Confusing dead code |

---

## 14. Trade Lifecycle

This is the complete sequence of events from signal to logged outcome:

```
1. check() called every 30 seconds
2. Session window check (Mon-Thu, 12:00-16:00 UTC)
3. Pending order check (if order already placed this session)
   └─ FILLED → build _open_trade dict, persist to state, send fill notification
   └─ CANCELLED → log expired, reset traded_today = False
   └─ PENDING → return (wait for fill)
4. traded_today check → return if already traded
5. Carried-over position check → return if position from previous day
6. News filter check → return if within blackout window
7. Safety checks → return if kill switch / daily limit / paused
8. Fetch 100 candles from TwelveData
9. Calculate ATR(21) and EMA(54)
10. Mark ORB (first time only per day)
11. R2 filter check (first time only per day)
    └─ If pre-session move > 1.5×ATR → skip today, persist to state
12. Set confirmed = candles[-2]
13. Breakout detection → if candle closed beyond ORB + EMA aligned
    └─ Set breakout_dir, persist to state, send Discord alert, return
14. Retest detection → if candle low/high pulled back within 1.95×ATR
    └─ Calculate signal (entry, SL, TP, size)
15. Execute trade → OandaBroker.execute_trade(signal)
    └─ FILLED immediately → build _open_trade, persist, send notifications
    └─ PENDING → store order_id and signal, persist, return
    └─ None (failed) → log error, return

--- trade is now open ---

16. Every 30-second poll in run():
    └─ has_open_position() checked
    └─ None (API error) → skip this poll, log warning
    └─ True → update _had_position_last_poll
    └─ False (position gone) → trade closed
        a. Look up trade by ID (3 retries with 5s delay)
        b. If not found → estimate from equity change vs SL/TP
        c. Log to CSV (TradeLogger)
        d. Log to Google Sheets
        e. Send Discord TRADE CLOSED embed
        f. Clear _open_trade, clear session_open_trade in state
```

---

## 15. Account and Performance Tracking

### Baseline
Fixed at £10,000 — set when the strategy refresh went live on 18 May 2026. All percentage returns are calculated against this figure regardless of actual account balance.

### Metrics Tracked
- **Cumulative P&L** — running sum of all logged trade P&Ls (CSV)
- **Peak equity** — highest ever NAV (persisted in state, never resets)
- **Max drawdown** — worst ever drawdown from peak (persisted, only increases)
- **Win rate** — wins / total trades
- **Sharpe estimate** — (avg P&L / std dev P&L) × √252 (calculated in !stats)
- **Total return** — (current equity - 10000) / 10000 × 100

### Cost Structure
- **Spread:** ~£2.50-3.50 per trade (13oz × $0.30 spread × GBP/USD rate)
- **Overnight financing:** varies by direction and interest rate differential — roughly ±£3-4 per night held
- **VPS:** £3.89/month (fixed)
- **Claude subscription:** £18/month (fixed)
- **TwelveData:** free tier (800 req/day)
- **Oanda:** spread only, no commission

### The CSV vs Oanda Balance Gap
The CSV cumulative P&L will always be higher than the actual Oanda balance gain because:
1. The CSV records gross trade P&L only
2. Oanda deducts spread costs and overnight financing from the actual balance
3. Any error or test trades taken before logging was working will not be in the CSV

The gap as of June 2026: CSV shows £+1,052.93, Oanda balance shows £+672. Difference of ~£380 is accounted for by: spread costs (~£52), financing (~£4), and two pre-logging trades on 18 May (-£115.93) and 24 May (-£376.76) which were a pre-refresh trade and a bot error trade respectively — both excluded from strategy stats by design.
