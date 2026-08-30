# =============================================================================
# PRODUCTION BOT -- CASPER ORB 15min on GOLD (XAU/USD) via OANDA
# =============================================================================
#
# BROKER:    Oanda v20 REST API (practice or live)
# DATA FEED: TwelveData (15min XAU/USD candles)
#
# STRATEGY:  Casper ORB
#   - Mark ORB high/low from the 13:30 UTC 15min candle
#   - Wait one full candle (until 13:45 UTC) before detecting breakouts
#   - Breakout = confirmed candle CLOSE beyond ORB level (candles[-2], not wick)
#   - EMA(54) trend filter must align with breakout direction
#   - Retest entry within retest_atr_mul x ATR of the ORB level
#   - R2 regime filter: skip session if gold moved > 1.5x ATR in prior 4 hours
#   - Session 13:30-16:00 UTC, Monday-Thursday, max 1 trade per day
#
# FEATURES:
#   - Discord commands: !status !log !pause !resume !stats !help
#   - Discord alerts: signals, fills, outcomes, daily/weekly/monthly reports
#   - Google Sheets dashboard (Trades + Daily tabs)
#   - News filter: blocks 60 mins around high-impact USD/XAU events
#   - LIMIT entry orders with attached SL/TP (GTD auto-expire)
#   - State persisted across restarts (bot_state.json)
#
# SAFETY:
#   - Daily loss limit: -4% halts trading for the day
#   - Max drawdown kill switch: -15% from peak closes positions and pauses
#   - Max 1 trade per day
#   - Pause/resume via PAUSE_BOT file or Discord
#   - Ctrl+C gracefully closes positions
#
# DEPLOY:
#   scp casper_bot_production.py root@<vps>:/root/
#   systemctl restart casperbot
#
# TO PAUSE:  Create file /root/PAUSE_BOT   (or !pause in Discord)
# TO RESUME: Delete file /root/PAUSE_BOT   (or !resume in Discord)
# TO STOP:   Ctrl+C  or  systemctl stop casperbot
# =============================================================================

import os
import csv
import time
import json
import math
import logging
import threading
import requests
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from typing import Optional, List
from pathlib import Path

# =========================
# LOGGING
# =========================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(message)s',
    handlers=[
        logging.FileHandler('/root/casper_bot.log'),
        logging.StreamHandler()
    ]
)
log = logging.getLogger("CasperBot")

# =============================================================================
# CONFIG -- fill in your values here
# =============================================================================

# --- OANDA ------------------------------------------------------------------
OANDA_API_TOKEN  = "YOUR_OANDA_TOKEN_HERE"       # <- fill in
OANDA_ACCOUNT_ID = "101-004-XXXXXXXX-001"      # <- fill in e.g. 101-004-XXXXXXXX-001
OANDA_PRACTICE   = True                          # True = demo, False = live
OANDA_INSTRUMENT = "XAU_USD"
# Account currency -- set to match your Oanda account currency
ACCOUNT_CURRENCY = "GBP"   # "GBP" or "USD"
CURRENCY_SYMBOL  = "Â£"     # "Â£" or "$"

# --- DATA FEED --------------------------------------------------------------
DATA_API_KEY = "<REMOVED>"         # <- fill in
SYMBOL       = "XAU/USD"
INTERVAL     = "15min"

# --- STRATEGY PARAMS (LOCKED -- VALIDATED) ----------------------------------
PARAMS = {
    "atr_period":     21,
    "retest_atr_mul": 1.95,
    "sl_atr_buffer":  1.26,
    "rr":             4.0,    # updated from 3.25 â€” walk-forward validated
    "ema_period":     54,
}

# --- RISK MANAGEMENT --------------------------------------------------------
RISK_PER_TRADE    = 0.02     # 2% of account per trade
MIN_ORDER_OZ      = 1        # minimum 1 troy ounce
MAX_ORDER_OZ      = 50       # safety cap â€” never exceed 50oz per trade
LIMIT_EXPIRY_MINS = 30       # cancel limit order if unfilled after 30 minutes

# --- SAFETY CONTROLS --------------------------------------------------------
MAX_DAILY_LOSS_PCT = 0.04
MAX_DRAWDOWN_PCT   = 0.15
MAX_TRADES_PER_DAY = 1
PAUSE_FILE         = "/root/PAUSE_BOT"

# --- SESSION (UTC) ----------------------------------------------------------
ORB_HOUR          = 13
ORB_MINUTE        = 30
ORB_CANDLE_MINS   = 15   # wait one full candle after ORB before looking for breakouts
SESSION_END       = 16
PRE_SESSION       = 12

# --- R2 REGIME FILTER -------------------------------------------------------
# Skip session if gold has already moved more than R2_MAX_MOVE * ATR
# in the R2_LOOKBACK_BARS (15min bars) before the session open.
# Validated: R2_n16_x1.5 â€” 16 bars (4 hours) lookback, 1.5x ATR threshold
# This raises win rate from ~43% to ~57% by skipping overextended sessions.
R2_FILTER_ENABLED  = True
R2_LOOKBACK_BARS   = 16    # 16 Ã— 15min = 4 hours before session
R2_MAX_MOVE_ATR    = 1.5   # skip if move > 1.5 Ã— ATR(21)

# --- NOTIFICATIONS ----------------------------------------------------------
# Automatic alerts (signals, summaries, win/loss) go here:
DISCORD_WEBHOOK_URL = "https://discord.com/api/webhooks/<REMOVED>"
# Command responses (!status, !log, !stats etc.) go here:
DISCORD_COMMANDS_WEBHOOK_URL = "https://discord.com/api/webhooks/<REMOVED>"

# --- POLLING ----------------------------------------------------------------
POLL_SECONDS = 30

# --- NEWS FILTER ------------------------------------------------------------
# Skip trading on days with high-impact USD/XAU news during the session window
# Uses Forex Factory JSON calendar â€” no API key needed
NEWS_FILTER_ENABLED   = True
NEWS_FILTER_CURRENCIES = ["USD", "XAU"]   # currencies that affect gold
NEWS_FILTER_IMPACT    = ["High"]          # block on High impact events
NEWS_BLACKOUT_MINUTES = 60               # block 60 mins before/after event

# --- STATE FILE -------------------------------------------------------------
STATE_FILE     = "/root/bot_state.json"
TRADE_LOG_FILE = "/root/trade_log.csv"
DASHBOARD_TRADES_FILE = "/root/dashboard_trades.json"   # rich trade records for dashboard
DASHBOARD_DATA_FILE   = "/root/dashboard_data.json"     # exported dashboard payload

# --- BATCH 3: DISCORD BOT COMMANDS ------------------------------------------
DISCORD_BOT_TOKEN          = "<REMOVED>"   # <- fill in
DISCORD_COMMAND_CHANNEL_ID = 1496981629913272461                           # <- fill in

# --- BATCH 3: GOOGLE SHEETS -------------------------------------------------
GSHEET_SERVICE_ACCOUNT_JSON = "/root/gservice_account.json"
GSHEET_SPREADSHEET_NAME     = "Casper ORB Dashboard"
GSHEET_ENABLED              = True   # <- set True once creds are in place

# --- BATCH 3: 1H TREND FILTER -----------------------------------------------
HTF_FILTER_ENABLED = False    # Disabled based on backtest results
HTF_EMA_PERIOD     = 54
HTF_INTERVAL       = "1h"


# =============================================================================
# DATA STRUCTURES
# =============================================================================
@dataclass
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0

@dataclass
class Signal:
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    risk_reward: float
    size_oz: int
    orb_high: float
    orb_low: float
    atr: float
    ema: float
    risk_dollars: float
    timestamp: datetime

    def format_alert(self) -> str:
        return (
            f"\n{'='*55}\n"
            f"  CASPER ORB -- {self.direction} GOLD\n"
            f"{'='*55}\n"
            f"  Entry:       ${self.entry_price:,.2f}\n"
            f"  Stop Loss:   ${self.stop_loss:,.2f}\n"
            f"  Take Profit: ${self.take_profit:,.2f}\n"
            f"  R:R:         1:{self.risk_reward:.2f}\n"
            f"  Size:        {self.size_oz} oz\n"
            f"  Risk:        {CURRENCY_SYMBOL}{self.risk_dollars:,.2f}\n"
            f"{'='*55}\n"
            f"  ORB:  ${self.orb_low:,.2f} - ${self.orb_high:,.2f}\n"
            f"  ATR:  ${self.atr:,.2f}  |  EMA: ${self.ema:,.2f}\n"
            f"  Time: {self.timestamp.strftime('%Y-%m-%d %H:%M UTC')}\n"
            f"{'='*55}\n"
        )


# =============================================================================
# NOTIFICATIONS
# =============================================================================
class Notifier:
    @staticmethod
    def send(message: str):
        Notifier._discord(message)
        log.info(f"[NOTIFY] {message[:100]}...")

    @staticmethod
    def _discord(msg):
        try:
            requests.post(DISCORD_WEBHOOK_URL, json={"content": msg}, timeout=10)
        except Exception as e:
            log.error(f"Discord error: {e}")

    @staticmethod
    def _discord_cmd(msg):
        """Send plain text to the commands channel."""
        try:
            requests.post(DISCORD_COMMANDS_WEBHOOK_URL, json={"content": msg}, timeout=10)
        except Exception as e:
            log.error(f"Discord command channel error: {e}")

    @staticmethod
    def discord_cmd_embed(title, description, color=0x2E75B6, fields=None):
        """Send a rich embed to the commands channel."""
        try:
            embed = {
                "title": title,
                "description": description,
                "color": color,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            if fields:
                embed["fields"] = fields
            requests.post(DISCORD_COMMANDS_WEBHOOK_URL,
                          json={"embeds": [embed]}, timeout=10)
        except Exception as e:
            log.error(f"Discord command embed error: {e}")

    @staticmethod
    def discord_embed(title, description, color=0x2E75B6, fields=None):
        try:
            embed = {
                "title": title,
                "description": description,
                "color": color,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            if fields:
                embed["fields"] = fields
            requests.post(DISCORD_WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
        except Exception as e:
            log.error(f"Discord embed error: {e}")

    @staticmethod
    def send_trade_alert(signal):
        color = 0x27AE60 if signal.direction == "LONG" else 0xE74C3C
        emoji = "BUY" if signal.direction == "LONG" else "SELL"
        fields = [
            {"name": "Direction",   "value": signal.direction,                                  "inline": True},
            {"name": "Size",        "value": f"{signal.size_oz} oz",                            "inline": True},
            {"name": "Entry",       "value": f"${signal.entry_price:,.2f}",                     "inline": True},
            {"name": "Stop Loss",   "value": f"${signal.stop_loss:,.2f}",                       "inline": True},
            {"name": "Take Profit", "value": f"${signal.take_profit:,.2f}",                     "inline": True},
            {"name": "R:R",         "value": f"1:{signal.risk_reward:.2f}",                     "inline": True},
            {"name": "Risk",        "value": f"{CURRENCY_SYMBOL}{signal.risk_dollars:,.2f}",                    "inline": True},
            {"name": "ORB Range",   "value": f"${signal.orb_low:,.2f} - ${signal.orb_high:,.2f}", "inline": True},
            {"name": "ATR / EMA",   "value": f"${signal.atr:,.2f} / ${signal.ema:,.2f}",       "inline": True},
        ]
        Notifier.discord_embed(
            title=f"TRADE SIGNAL: {emoji} GOLD",
            description=f"Casper ORB entry triggered at {signal.timestamp.strftime('%H:%M UTC')}",
            color=color, fields=fields
        )

    @staticmethod
    def send_daily_summary(date_str, equity, peak_equity, daily_pnl, daily_trades,
                           traded_today, trade_details=None, has_open_position=False,
                           trades_closed_today=0, start_equity=10000.0,
                           max_drawdown_pct=0.0):
        if daily_pnl > 0:
            color, pnl_emoji = 0x27AE60, "+"
        elif daily_pnl < 0:
            color, pnl_emoji = 0xE74C3C, ""
        else:
            color, pnl_emoji = 0x95A5A6, ""

        # Current drawdown from peak (for context)
        current_dd = ((peak_equity - equity) / peak_equity * 100) if peak_equity > 0 else 0
        # Total return based on fixed starting balance
        tr = ((equity - start_equity) / start_equity * 100) if start_equity > 0 else 0
        # Use max ever drawdown, not current drawdown
        dd_display = max(max_drawdown_pct, current_dd)

        trades_display = trades_closed_today if trades_closed_today > 0 else daily_trades

        fields = [
            {"name": "Daily P&L",         "value": f"{CURRENCY_SYMBOL}{pnl_emoji}{daily_pnl:,.2f}", "inline": True},
            {"name": "Trades Closed",      "value": str(trades_display),                              "inline": True},
            {"name": "Account Balance",    "value": f"{CURRENCY_SYMBOL}{equity:,.2f}",                "inline": True},
            {"name": "Peak Equity",        "value": f"{CURRENCY_SYMBOL}{peak_equity:,.2f}",           "inline": True},
            {"name": "Max Drawdown",       "value": f"{dd_display:.2f}%",                             "inline": True},
            {"name": "Total Return",       "value": f"{tr:+.2f}%",                                    "inline": True},
        ]
        if has_open_position:
            fields.append({"name": "Open Position", "value": "Yes (SL/TP active)", "inline": True})
        if trade_details:
            fields.append({"name": "Trade Details", "value": trade_details, "inline": False})
        status = "All clear"
        if dd_display >= 10:
            status = "WARNING: Approaching kill switch"
        if dd_display >= MAX_DRAWDOWN_PCT * 100:
            status = "KILLED: Bot shut down"
        fields.append({"name": "Safety Status", "value": status, "inline": False})
        day_name = datetime.strptime(date_str, "%Y-%m-%d").strftime("%A %d %B %Y")
        Notifier.discord_embed(
            title=f"DAILY SUMMARY - {day_name}",
            description="No trades today" if daily_trades == 0 else f"{daily_trades} trade(s) executed",
            color=color, fields=fields
        )

    @staticmethod
    def send_trade_outcome(direction, result, entry_price, exit_price,
                           pnl, cumulative_pnl, size_oz):
        is_win = result.upper() == "WIN"
        color  = 0x27AE60 if is_win else 0xE74C3C
        emoji  = "WIN" if is_win else "LOSS"
        fields = [
            {"name": "Result",        "value": emoji,                                                                         "inline": True},
            {"name": "Direction",     "value": direction,                                                                      "inline": True},
            {"name": "Size",          "value": f"{size_oz} oz",                                                               "inline": True},
            {"name": "Entry",         "value": f"${entry_price:,.2f}",                                                        "inline": True},
            {"name": "Exit",          "value": f"${exit_price:,.2f}",                                                         "inline": True},
            {"name": "P&L",           "value": f"{CURRENCY_SYMBOL}{'+' if pnl >= 0 else ''}{pnl:,.2f}",                      "inline": True},
            {"name": "Running Total", "value": f"{CURRENCY_SYMBOL}{'+' if cumulative_pnl >= 0 else ''}{cumulative_pnl:,.2f}", "inline": True},
        ]
        Notifier.discord_embed(
            title=f"TRADE CLOSED -- {emoji}",
            description="TP hit -- target reached" if is_win else "SL hit -- stopped out",
            color=color, fields=fields
        )

    @staticmethod
    def send_weekly_report(stats: dict, balance: float, week_label: str):
        pnl   = stats["total_pnl"]
        color = 0x27AE60 if pnl >= 0 else 0xE74C3C
        fields = [
            {"name": "Total Trades",    "value": str(stats["trades"]),                                             "inline": True},
            {"name": "Wins",            "value": str(stats["wins"]),                                               "inline": True},
            {"name": "Losses",          "value": str(stats["losses"]),                                             "inline": True},
            {"name": "Win Rate",        "value": f"{stats['win_rate']:.1f}%",                                      "inline": True},
            {"name": "Weekly P&L",      "value": f"{CURRENCY_SYMBOL}{'+' if pnl >= 0 else ''}{pnl:,.2f}",         "inline": True},
            {"name": "Account Balance", "value": f"{CURRENCY_SYMBOL}{balance:,.2f}",                               "inline": True},
        ]
        Notifier.discord_embed(
            title=f"WEEKLY REPORT -- {week_label}",
            description="End-of-week performance summary",
            color=color, fields=fields
        )

    @staticmethod
    def send_monthly_report(stats: dict, balance: float, month_label: str):
        pnl   = stats["total_pnl"]
        color = 0x27AE60 if pnl >= 0 else 0xE74C3C
        fields = [
            {"name": "Total Trades",    "value": str(stats["trades"]),                                            "inline": True},
            {"name": "Wins",            "value": str(stats["wins"]),                                              "inline": True},
            {"name": "Losses",          "value": str(stats["losses"]),                                            "inline": True},
            {"name": "Win Rate",        "value": f"{stats['win_rate']:.1f}%",                                     "inline": True},
            {"name": "Monthly P&L",     "value": f"{CURRENCY_SYMBOL}{'+' if pnl >= 0 else ''}{pnl:,.2f}",        "inline": True},
            {"name": "Account Balance", "value": f"{CURRENCY_SYMBOL}{balance:,.2f}",                              "inline": True},
        ]
        Notifier.discord_embed(
            title=f"MONTHLY REPORT -- {month_label}",
            description="End-of-month performance summary",
            color=color, fields=fields
        )

    @staticmethod
    def send_error(error_msg):
        Notifier.discord_embed(title="BOT ERROR", description=error_msg, color=0xE74C3C)

    @staticmethod
    def send_startup():
        mode = "DEMO" if OANDA_PRACTICE else "LIVE"
        Notifier.discord_embed(
            title="CASPER ORB BOT STARTED",
            description="Bot is online and monitoring for signals",
            color=0x2E75B6,
            fields=[
                {"name": "Broker",      "value": "Oanda",                             "inline": True},
                {"name": "Mode",        "value": mode,                                "inline": True},
                {"name": "Risk",        "value": f"{RISK_PER_TRADE*100:.0f}% per trade", "inline": True},
                {"name": "R:R",         "value": f"1:{PARAMS['rr']}",                "inline": True},
                {"name": "Session",     "value": f"{PRE_SESSION}:00-{SESSION_END}:00 UTC", "inline": True},
                {"name": "Daily Limit", "value": f"-{MAX_DAILY_LOSS_PCT*100:.0f}%",  "inline": True},
                {"name": "Kill Switch", "value": f"-{MAX_DRAWDOWN_PCT*100:.0f}%",    "inline": True},
                {"name": "HTF Filter",  "value": "ON" if HTF_FILTER_ENABLED else "OFF", "inline": True},
            ]
        )


# =============================================================================
# DATA FEED
# =============================================================================
class DataFeed:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def _fetch(self, interval: str, count: int) -> List[Candle]:
        try:
            r = requests.get("https://api.twelvedata.com/time_series", params={
                "apikey": self.api_key, "symbol": SYMBOL, "interval": interval,
                "outputsize": count, "timezone": "UTC", "format": "JSON"
            }, timeout=15)

            # Handle new HTTP status codes (TwelveData change effective May 16 2026)
            # Previously all errors returned HTTP 200 -- now they return 4xx/5xx
            if r.status_code == 401:
                log.error("TwelveData API: unauthorised -- check your API key")
                return []
            elif r.status_code == 429:
                log.warning("TwelveData API: rate limit hit -- will retry next poll")
                return []
            elif r.status_code == 404:
                log.error(f"TwelveData API: symbol not found ({SYMBOL})")
                return []
            elif r.status_code != 200:
                log.error(f"TwelveData API: unexpected status {r.status_code}")
                return []

            data = r.json()

            # Also handle legacy error format (body-level errors, pre May 16)
            if data.get("status") == "error":
                log.error(f"TwelveData API error: {data.get('message', str(data)[:200])}")
                return []

            if "values" not in data:
                log.error(f"API ({interval}): no values -- {str(data)[:200]}")
                return []

            candles = [
                Candle(
                    timestamp=datetime.strptime(
                        v["datetime"], "%Y-%m-%d %H:%M:%S"
                    ).replace(tzinfo=timezone.utc),
                    open=float(v["open"]), high=float(v["high"]),
                    low=float(v["low"]),   close=float(v["close"]),
                    volume=float(v.get("volume", 0))
                )
                for v in data["values"]
            ]
            candles.reverse()
            return candles
        except Exception as e:
            log.error(f"Data fetch error ({interval}): {e}")
            return []

    def get_candles(self, count: int = 100) -> List[Candle]:
        return self._fetch(INTERVAL, count)

    def get_htf_candles(self, count: int = 70) -> List[Candle]:
        return self._fetch(HTF_INTERVAL, count)

    def is_htf_aligned(self, direction: str) -> bool:
        if not HTF_FILTER_ENABLED:
            return True
        candles = self.get_htf_candles(count=HTF_EMA_PERIOD + 10)
        if len(candles) < HTF_EMA_PERIOD:
            log.warning("Not enough 1H candles for HTF filter -- allowing trade")
            return True
        htf_ema = Indicators.ema(candles, HTF_EMA_PERIOD)
        price   = candles[-1].close
        aligned = (price > htf_ema) if direction == "LONG" else (price < htf_ema)
        log.info(f"HTF filter: price=${price:,.2f}  1H-EMA={htf_ema:,.2f}  "
                 f"direction={direction}  aligned={aligned}")
        return aligned


# =============================================================================
# INDICATORS
# =============================================================================
class Indicators:
    @staticmethod
    def atr(candles: List[Candle], period: int) -> float:
        if len(candles) < period:
            return 0
        return sum(c.high - c.low for c in candles[-period:]) / period

    @staticmethod
    def ema(candles: List[Candle], period: int) -> float:
        if len(candles) < period:
            return 0
        closes = [c.close for c in candles]
        m   = 2 / (period + 1)
        val = sum(closes[:period]) / period
        for c in closes[period:]:
            val = (c - val) * m + val
        return val


# =============================================================================
# NEWS FILTER
# =============================================================================
class NewsFilter:
    """
    Checks Forex Factory's calendar for high-impact news events.
    Blocks trading within NEWS_BLACKOUT_MINUTES of any high-impact
    USD or XAU event during the session window.
    No API key required.
    """
    FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

    def __init__(self):
        self._events:     list         = []
        self._last_fetch: Optional[datetime] = None
        self._fetch_date: Optional[str]      = None

    def _fetch(self):
        """Fetch this week's calendar from Forex Factory. Cache for the day."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._fetch_date == today and self._events:
            return  # already fetched today
        try:
            resp = requests.get(self.FF_URL, timeout=10,
                                headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                self._events     = resp.json()
                self._fetch_date = today
                log.info(f"News filter: fetched {len(self._events)} events for this week")
            else:
                log.warning(f"News filter: HTTP {resp.status_code} â€” skipping filter today")
        except Exception as e:
            log.warning(f"News filter fetch failed: {e} â€” trading allowed")

    def is_high_impact_window(self, now: datetime) -> tuple:
        """
        Returns (blocked: bool, reason: str).
        Blocked if a high-impact USD/XAU event falls within
        NEWS_BLACKOUT_MINUTES of the current time.
        """
        if not NEWS_FILTER_ENABLED:
            return False, ""

        self._fetch()

        if not self._events:
            return False, ""  # if fetch failed, don't block trading

        for event in self._events:
            # Check currency
            currency = event.get("currency", "").upper()
            if currency not in NEWS_FILTER_CURRENCIES:
                continue

            # Check impact
            impact = event.get("impact", "").capitalize()
            if impact not in NEWS_FILTER_IMPACT:
                continue

            # Parse event time
            try:
                event_time_str = event.get("date", "")
                # FF format: "2026-04-29T13:30:00-04:00"
                event_time = datetime.fromisoformat(event_time_str).astimezone(timezone.utc)
            except Exception:
                continue

            # Check if within blackout window
            diff_mins = (event_time - now).total_seconds() / 60
            if -NEWS_BLACKOUT_MINUTES <= diff_mins <= NEWS_BLACKOUT_MINUTES:
                event_name = event.get("title", "Unknown event")
                if diff_mins > 0:
                    reason = (f"HIGH IMPACT NEWS in {int(diff_mins)} mins: "
                              f"{currency} {event_name} at "
                              f"{event_time.strftime('%H:%M UTC')}")
                else:
                    reason = (f"HIGH IMPACT NEWS {int(abs(diff_mins))} mins ago: "
                              f"{currency} {event_name} â€” waiting for volatility to settle")
                return True, reason

        return False, ""


# =============================================================================
# RISK MANAGER
# =============================================================================
class RiskManager:
    def __init__(self):
        self.start_of_day_equity: float = 0
        self.peak_equity:         float = 0
        self.max_drawdown_pct:    float = 0   # worst ever drawdown â€” only increases
        self.daily_pnl:           float = 0
        self.daily_trades:        int   = 0
        self.killed:              bool  = False
        self.daily_halted:        bool  = False
        self._last_date: Optional[str]  = None
        self.summary_sent_date:        Optional[str] = None
        self.weekly_report_sent_date:  Optional[str] = None
        self.monthly_report_sent_date: Optional[str] = None
        # Session state persisted across restarts
        self.session_traded_today: bool          = False
        self.session_breakout_dir: Optional[str] = None
        self.session_traded_date:  Optional[str] = None
        self.session_pending_order_id: Optional[str] = None
        self._load_state()

    def _load_state(self):
        try:
            if os.path.exists(STATE_FILE):
                with open(STATE_FILE, 'r') as f:
                    state = json.load(f)
                self.peak_equity              = state.get("peak_equity", 0)
                self.max_drawdown_pct         = state.get("max_drawdown_pct", 0)
                self._last_date               = state.get("last_date", None)
                self.summary_sent_date        = state.get("summary_sent_date", None)
                self.weekly_report_sent_date  = state.get("weekly_report_sent_date", None)
                self.monthly_report_sent_date = state.get("monthly_report_sent_date", None)
                self.session_traded_today  = state.get("session_traded_today", False)
                self.session_breakout_dir  = state.get("session_breakout_dir", None)
                self.session_traded_date   = state.get("session_traded_date", None)
                self.session_pending_order_id = state.get("session_pending_order_id", None)
                open_trade = state.get("session_open_trade", None)
                if open_trade is not None:
                    for field in ["entry_price", "stop_loss", "take_profit", "size_oz"]:
                        if field in open_trade:
                            open_trade[field] = float(open_trade[field])
                self.session_open_trade = open_trade
                self.session_r2_checked_today = state.get("session_r2_checked_today", False)
                self.session_r2_skip_today    = state.get("session_r2_skip_today", False)
                self.session_r2_date          = state.get("session_r2_date", None)
                log.info(f"Loaded state: peak=${self.peak_equity:,.2f} "
                         f"traded_today={self.session_traded_today} "
                         f"breakout_dir={self.session_breakout_dir} "
                         f"pending_order={self.session_pending_order_id} "
                         f"open_trade={'yes' if self.session_open_trade else 'no'} "
                         f"r2_skip={self.session_r2_skip_today}")
        except Exception:
            self.summary_sent_date        = None
            self.weekly_report_sent_date  = None
            self.monthly_report_sent_date = None
            self.session_traded_today     = False
            self.session_breakout_dir     = None
            self.session_traded_date      = None
            self.session_pending_order_id = None
            self.session_open_trade       = None
            self.session_r2_checked_today = False
            self.session_r2_skip_today    = False
            self.session_r2_date          = None

    def _save_state(self):
        try:
            with open(STATE_FILE, 'w') as f:
                json.dump({
                    "peak_equity":              self.peak_equity,
                    "max_drawdown_pct":         getattr(self, "max_drawdown_pct", 0),
                    "last_date":                self._last_date,
                    "summary_sent_date":        getattr(self, "summary_sent_date", None),
                    "weekly_report_sent_date":  getattr(self, "weekly_report_sent_date", None),
                    "monthly_report_sent_date": getattr(self, "monthly_report_sent_date", None),
                    "session_traded_today":     getattr(self, "session_traded_today", False),
                    "session_breakout_dir":     getattr(self, "session_breakout_dir", None),
                    "session_traded_date":      getattr(self, "session_traded_date", None),
                    "session_pending_order_id": getattr(self, "session_pending_order_id", None),
                    "session_open_trade":       getattr(self, "session_open_trade", None),
                    "session_r2_checked_today": getattr(self, "session_r2_checked_today", False),
                    "session_r2_skip_today":    getattr(self, "session_r2_skip_today", False),
                    "session_r2_date":          getattr(self, "session_r2_date", None),
                }, f)
        except Exception:
            pass

    def new_day(self, current_equity: float, today: str):
        if today != self._last_date:
            if self._last_date is not None:
                log.info(f"Day ended: P&L=${self.daily_pnl:,.2f} | "
                         f"Trades={self.daily_trades}")
            self.start_of_day_equity = current_equity
            self.daily_pnl           = 0
            self.daily_trades        = 0
            self.daily_halted        = False
            self._last_date          = today
            if current_equity > self.peak_equity:
                self.peak_equity = current_equity
            self._save_state()
            log.info(f"New day: equity=${current_equity:,.2f} "
                     f"peak=${self.peak_equity:,.2f}")

    def update_equity(self, current_equity: float):
        if self.start_of_day_equity <= 0:
            return
        self.daily_pnl = current_equity - self.start_of_day_equity
        # Update peak equity high watermark
        if current_equity > self.peak_equity:
            self.peak_equity = current_equity
        # Update max drawdown â€” only ever increases, never resets
        if self.peak_equity > 0:
            current_dd = (self.peak_equity - current_equity) / self.peak_equity * 100
            if current_dd > self.max_drawdown_pct:
                self.max_drawdown_pct = current_dd
                self._save_state()   # persist immediately so restarts don't lose it

    def can_trade(self, current_equity: float) -> tuple:
        if self.peak_equity > 0:
            drawdown = (self.peak_equity - current_equity) / self.peak_equity
            if drawdown >= MAX_DRAWDOWN_PCT:
                self.killed = True
                return False, (f"KILL SWITCH: Account down {drawdown*100:.1f}% "
                               f"from peak ${self.peak_equity:,.2f}")
        if self.killed:
            return False, "KILL SWITCH active -- bot shut down"
        if self.start_of_day_equity > 0:
            daily_loss = (self.start_of_day_equity - current_equity) / self.start_of_day_equity
            if daily_loss >= MAX_DAILY_LOSS_PCT:
                self.daily_halted = True
                return False, (f"DAILY LIMIT: Down {daily_loss*100:.1f}% today "
                               f"(limit={MAX_DAILY_LOSS_PCT*100:.0f}%)")
        if self.daily_halted:
            return False, "Daily loss limit reached -- no more trades today"
        if self.daily_trades >= MAX_TRADES_PER_DAY:
            return False, f"Max {MAX_TRADES_PER_DAY} trade(s) per day reached"
        if Path(PAUSE_FILE).exists():
            return False, f"PAUSED -- delete '{PAUSE_FILE}' file to resume"
        return True, "OK"

    def record_trade(self):
        self.daily_trades += 1


# =============================================================================
# TRADE LOGGER (CSV)
# =============================================================================
class TradeLogger:
    COLUMNS = [
        "date", "direction", "entry_price", "stop_loss", "take_profit",
        "exit_price", "pnl", "result", "cumulative_pnl"
    ]

    def __init__(self, filepath: str = TRADE_LOG_FILE):
        self.filepath = filepath
        self._ensure_file()

    def _ensure_file(self):
        # Write header if file doesn't exist, is empty, OR first line isn't the header
        needs_header = True
        if os.path.exists(self.filepath) and os.path.getsize(self.filepath) > 0:
            try:
                with open(self.filepath, 'r', newline='') as f:
                    first_line = f.readline().strip()
                if first_line == ','.join(self.COLUMNS):
                    needs_header = False
            except Exception:
                needs_header = True
        if needs_header:
            try:
                # Preserve existing data if any
                existing = []
                if os.path.exists(self.filepath) and os.path.getsize(self.filepath) > 0:
                    with open(self.filepath, 'r', newline='') as f:
                        content = f.read().strip()
                    if content:
                        existing = content.splitlines()
                with open(self.filepath, 'w', newline='') as f:
                    writer = csv.DictWriter(f, fieldnames=self.COLUMNS)
                    writer.writeheader()
                    for line in existing:
                        f.write(line + '\n')
                log.info(f"Trade log header fixed: {self.filepath}")
            except Exception as e:
                log.error(f"Could not fix trade log header: {e}")

    def get_cumulative_pnl(self) -> float:
        try:
            if not os.path.exists(self.filepath):
                return 0.0
            last_val = 0.0
            with open(self.filepath, "r", newline="") as f:
                for row in csv.DictReader(f):
                    try:
                        last_val = float(row["cumulative_pnl"])
                    except (ValueError, KeyError):
                        pass
            return last_val
        except Exception as e:
            log.error(f"Could not read cumulative P&L: {e}")
            return 0.0

    def count_trades_closed_on(self, date_str: str) -> int:
        """Count how many trades closed on a given date (YYYY-MM-DD)."""
        try:
            if not os.path.exists(self.filepath):
                return 0
            count = 0
            with open(self.filepath, "r", newline="") as f:
                for row in csv.DictReader(f):
                    if row.get("date", "").startswith(date_str):
                        count += 1
            return count
        except Exception as e:
            log.error(f"Could not count trades: {e}")
            return 0

    def log_trade(self, date, direction, entry_price, stop_loss, take_profit,
                  exit_price, pnl, result) -> float:
        cumulative = self.get_cumulative_pnl() + pnl
        row = {
            "date":           date,
            "direction":      direction,
            "entry_price":    f"{entry_price:.2f}",
            "stop_loss":      f"{stop_loss:.2f}",
            "take_profit":    f"{take_profit:.2f}",
            "exit_price":     f"{exit_price:.2f}",
            "pnl":            f"{pnl:.2f}",
            "result":         result,
            "cumulative_pnl": f"{cumulative:.2f}",
        }
        try:
            with open(self.filepath, "a", newline="") as f:
                csv.DictWriter(f, fieldnames=self.COLUMNS).writerow(row)
            log.info(f"Trade logged: {result} | P&L ${pnl:+.2f} | "
                     f"Cumulative ${cumulative:+.2f}")
        except Exception as e:
            log.error(f"Could not write to trade log: {e}")
        return cumulative

    def get_period_stats(self, since: datetime) -> dict:
        trades, wins, losses, total_pnl = 0, 0, 0, 0.0
        try:
            if not os.path.exists(self.filepath):
                return {"trades": 0, "wins": 0, "losses": 0,
                        "win_rate": 0.0, "total_pnl": 0.0}
            with open(self.filepath, "r", newline="") as f:
                for row in csv.DictReader(f):
                    try:
                        row_date = datetime.strptime(
                            row["date"], "%Y-%m-%d"
                        ).replace(tzinfo=timezone.utc)
                    except ValueError:
                        continue
                    if row_date < since:
                        continue
                    trades += 1
                    pnl = float(row["pnl"])
                    total_pnl += pnl
                    if row["result"].upper() == "WIN":
                        wins += 1
                    else:
                        losses += 1
        except Exception as e:
            log.error(f"Period stats error: {e}")
        win_rate = (wins / trades * 100) if trades > 0 else 0.0
        return {"trades": trades, "wins": wins, "losses": losses,
                "win_rate": win_rate, "total_pnl": total_pnl}


# =============================================================================
# GOOGLE SHEETS LOGGER  (Batch 3)
# =============================================================================
class GoogleSheetsLogger:
    TRADE_HEADERS = ["date", "direction", "entry_price", "stop_loss",
                     "take_profit", "exit_price", "pnl", "result", "cumulative_pnl"]
    DAILY_HEADERS = ["date", "equity", "daily_pnl", "trades_taken", "cumulative_pnl"]

    def __init__(self):
        self._gc      = None
        self._sheet   = None
        self._enabled = GSHEET_ENABLED
        if self._enabled:
            self._connect()

    def _connect(self):
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            scopes = ["https://spreadsheets.google.com/feeds",
                      "https://www.googleapis.com/auth/drive"]
            creds       = Credentials.from_service_account_file(
                GSHEET_SERVICE_ACCOUNT_JSON, scopes=scopes)
            self._gc    = gspread.authorize(creds)
            self._sheet = self._gc.open(GSHEET_SPREADSHEET_NAME)
            self._ensure_headers()
            log.info(f"Google Sheets connected: '{GSHEET_SPREADSHEET_NAME}'")
        except ImportError:
            log.error("gspread/google-auth not installed.")
            self._enabled = False
        except Exception as e:
            log.error(f"Google Sheets connection failed: {e}")
            self._enabled = False

    def _ensure_headers(self):
        for tab, headers in [("Trades", self.TRADE_HEADERS),
                              ("Daily",  self.DAILY_HEADERS)]:
            try:
                ws = self._sheet.worksheet(tab)
            except Exception:
                ws = self._sheet.add_worksheet(title=tab, rows=1000, cols=20)
            if not ws.row_values(1):
                ws.append_row(headers)

    def log_trade(self, date, direction, entry_price, stop_loss, take_profit,
                  exit_price, pnl, result, cumulative_pnl):
        if not self._enabled:
            return
        try:
            ws = self._sheet.worksheet("Trades")
            ws.append_row([date, direction,
                           round(float(entry_price), 2), round(float(stop_loss), 2),
                           round(float(take_profit), 2), round(float(exit_price), 2),
                           round(float(pnl), 2), result,
                           round(float(cumulative_pnl), 2)])
        except Exception as e:
            log.error(f"GSheets trade log error: {e}")

    def log_daily(self, date, equity, daily_pnl, trades_taken, cumulative_pnl):
        if not self._enabled:
            return
        try:
            ws = self._sheet.worksheet("Daily")
            try:
                cell = ws.find(date)
                ws.update_cell(cell.row, 2, round(float(equity), 2))
                ws.update_cell(cell.row, 3, round(float(daily_pnl), 2))
                ws.update_cell(cell.row, 4, int(trades_taken))
                ws.update_cell(cell.row, 5, round(float(cumulative_pnl), 2))
            except Exception:
                ws.append_row([date, round(float(equity), 2),
                               round(float(daily_pnl), 2), int(trades_taken),
                               round(float(cumulative_pnl), 2)])
        except Exception as e:
            log.error(f"GSheets daily log error: {e}")


# =============================================================================
# DISCORD COMMAND LISTENER  (Batch 3)
# =============================================================================
class DiscordCommandListener:
    POLL_INTERVAL = 5
    BASE_URL      = "https://discord.com/api/v10"

    def __init__(self, bot_ref):
        self._bot              = bot_ref
        self._last_message_id: Optional[str]         = None
        self._thread:          Optional[threading.Thread] = None
        self._running          = False
        self._headers          = {
            "Authorization": f"Bot {DISCORD_BOT_TOKEN}",
            "Content-Type":  "application/json",
        }

    def start(self):
        if DISCORD_BOT_TOKEN == "YOUR_DISCORD_BOT_TOKEN":
            log.warning("Discord bot token not set -- command listener disabled")
            return
        if DISCORD_COMMAND_CHANNEL_ID == 0:
            log.warning("DISCORD_COMMAND_CHANNEL_ID not set -- command listener disabled")
            return
        self._running = True
        self._seed_last_message()
        self._thread = threading.Thread(
            target=self._poll_loop, daemon=True, name="DiscordCmdListener"
        )
        self._thread.start()
        log.info("Discord command listener started")

    def stop(self):
        self._running = False

    def _seed_last_message(self):
        try:
            r = requests.get(
                f"{self.BASE_URL}/channels/{DISCORD_COMMAND_CHANNEL_ID}/messages",
                headers=self._headers, params={"limit": 1}, timeout=10
            )
            msgs = r.json()
            if msgs and isinstance(msgs, list):
                self._last_message_id = msgs[0]["id"]
        except Exception as e:
            log.warning(f"Discord seed error: {e}")

    def _poll_loop(self):
        while self._running:
            try:
                self._check_for_commands()
            except Exception as e:
                log.error(f"Discord command poll error: {e}")
            time.sleep(self.POLL_INTERVAL)

    def _check_for_commands(self):
        params = {"limit": 10}
        if self._last_message_id:
            params["after"] = self._last_message_id
        try:
            r = requests.get(
                f"{self.BASE_URL}/channels/{DISCORD_COMMAND_CHANNEL_ID}/messages",
                headers=self._headers, params=params, timeout=10
            )
        except Exception:
            return
        if r.status_code != 200:
            return
        msgs = r.json()
        if not msgs or not isinstance(msgs, list):
            return
        for msg in reversed(msgs):
            msg_id  = msg.get("id", "")
            content = msg.get("content", "").strip().lower()
            if msg.get("author", {}).get("bot"):
                continue
            if content.startswith("!"):
                self._handle_command(content, msg)
            if msg_id:
                self._last_message_id = msg_id

    def _handle_command(self, cmd: str, msg: dict):
        author = msg.get("author", {}).get("username", "unknown")
        log.info(f"Discord command: '{cmd}' from {author}")
        dispatch = {
            "!status": self._cmd_status,
            "!log":    self._cmd_log,
            "!pause":  lambda: self._cmd_pause(author),
            "!resume": lambda: self._cmd_resume(author),
            "!stats":  self._cmd_stats,
            "!help":   self._cmd_help,
        }
        fn = dispatch.get(cmd)
        if fn:
            fn()

    def _cmd_status(self):
        bot = self._bot
        try:
            connected = bot.broker.is_alive()
            equity    = bot.broker.get_balance()
            daily_pnl = bot.risk.daily_pnl
            has_pos   = bot.broker.has_open_position()
            paused    = Path(PAUSE_FILE).exists()
            color     = 0x27AE60 if connected else 0xE74C3C
            fields = [
                {"name": "Oanda Connected",  "value": "Yes" if connected else "No",              "inline": True},
                {"name": "Account Balance",  "value": f"{CURRENCY_SYMBOL}{equity:,.2f}",          "inline": True},
                {"name": "Daily P&L",        "value": f"{CURRENCY_SYMBOL}{daily_pnl:+,.2f}",      "inline": True},
                {"name": "Open Position",    "value": "Yes" if has_pos else "No",                 "inline": True},
                {"name": "Bot Status",       "value": "PAUSED" if paused else "Active",           "inline": True},
                {"name": "Mode",             "value": "DEMO" if OANDA_PRACTICE else "LIVE",       "inline": True},
            ]
            Notifier.discord_cmd_embed("BOT STATUS", "Current snapshot", color=color, fields=fields)
        except Exception as e:
            Notifier._discord_cmd(f"!status error: {e}")

    def _cmd_log(self):
        try:
            if not os.path.exists(TRADE_LOG_FILE):
                Notifier._discord_cmd("No trade log file found yet.")
                return
            rows = []
            with open(TRADE_LOG_FILE, "r", newline="") as f:
                for row in csv.DictReader(f):
                    rows.append(row)
            if not rows:
                Notifier._discord_cmd("Trade log is empty -- no trades yet.")
                return
            lines = []
            for r in reversed(rows[-5:]):
                emoji = "WIN" if r.get("result") == "WIN" else "LOSS"
                lines.append(
                    f"{emoji} | {r.get('date')} {r.get('direction')} | "
                    f"Entry ${r.get('entry_price')} -> Exit ${r.get('exit_price')} | "
                    f"P&L {CURRENCY_SYMBOL}{float(r.get('pnl', 0)):+.2f}"
                )
            Notifier.discord_cmd_embed("LAST 5 TRADES", "\n".join(lines), color=0x2E75B6)
        except Exception as e:
            Notifier._discord_cmd(f"!log error: {e}")

    def _cmd_pause(self, author: str):
        try:
            Path(PAUSE_FILE).touch()
            Notifier.discord_cmd_embed(
                "BOT PAUSED",
                f"Trading paused by {author}. Use !resume to restart.",
                color=0xF39C12
            )
        except Exception as e:
            Notifier._discord_cmd(f"!pause error: {e}")

    def _cmd_resume(self, author: str):
        try:
            p = Path(PAUSE_FILE)
            if p.exists():
                p.unlink()
                Notifier.discord_cmd_embed(
                    "BOT RESUMED",
                    f"Trading resumed by {author}. Bot is now active.",
                    color=0x27AE60
                )
            else:
                Notifier._discord_cmd("Bot was not paused.")
        except Exception as e:
            Notifier._discord_cmd(f"!resume error: {e}")

    def _cmd_stats(self):
        try:
            if not os.path.exists(TRADE_LOG_FILE):
                Notifier._discord_cmd("No trade log yet -- no stats available.")
                return
            rows = []
            with open(TRADE_LOG_FILE, "r", newline="") as f:
                for row in csv.DictReader(f):
                    rows.append(row)
            total = len(rows)
            if total == 0:
                Notifier._discord_cmd("No completed trades yet.")
                return
            wins     = sum(1 for r in rows if r.get("result") == "WIN")
            losses   = total - wins
            win_rate = wins / total * 100
            pnls     = [float(r.get("pnl", 0)) for r in rows]
            cum_pnl  = sum(pnls)
            if len(pnls) > 1:
                avg      = sum(pnls) / len(pnls)
                variance = sum((p - avg) ** 2 for p in pnls) / (len(pnls) - 1)
                std      = math.sqrt(variance) if variance > 0 else 1
                sharpe   = (avg / std) * math.sqrt(252)
            else:
                sharpe = 0.0
            color  = 0x27AE60 if cum_pnl >= 0 else 0xE74C3C
            fields = [
                {"name": "Total Trades",   "value": str(total),                                                          "inline": True},
                {"name": "Wins / Losses",  "value": f"{wins} / {losses}",                                                "inline": True},
                {"name": "Win Rate",       "value": f"{win_rate:.1f}%",                                                  "inline": True},
                {"name": "Cumulative P&L", "value": f"{CURRENCY_SYMBOL}{'+' if cum_pnl >= 0 else ''}{cum_pnl:,.2f}",    "inline": True},
                {"name": "Sharpe (est.)",  "value": f"{sharpe:.2f}",                                                     "inline": True},
            ]
            Notifier.discord_cmd_embed("OVERALL STATS", "All-time performance",
                                       color=color, fields=fields)
        except Exception as e:
            Notifier._discord_cmd(f"!stats error: {e}")

    def _cmd_help(self):
        Notifier.discord_cmd_embed(
            "CASPER BOT COMMANDS",
            "!status  -- connection, balance, daily P&L, open position\n"
            "!log     -- last 5 completed trades\n"
            "!stats   -- all-time win rate, P&L, Sharpe estimate\n"
            "!pause   -- pause trading (creates PAUSE_BOT file)\n"
            "!resume  -- resume trading (deletes PAUSE_BOT file)\n"
            "!help    -- this message",
            color=0x2E75B6
        )


# =============================================================================
# OANDA BROKER
# =============================================================================
class OandaBroker:
    """
    Connects to Oanda via the v20 REST API.
    Supports demo (practice) and live accounts.
    Implements the same interface as the old IBKRBroker so the rest of
    the bot needs no changes.
    """
    RECONNECT_DELAYS       = [5, 10, 20, 40, 60, 120, 300]
    MAX_RECONNECT_ATTEMPTS = 10

    def __init__(self):
        self.connected            = False
        self._reconnect_attempt   = 0
        self._last_reconnect_time = 0
        self._api                 = None
        self._open_order_ids: List[str] = []  # track bracket order IDs
        self._connect()

    def _connect(self):
        try:
            import oandapyV20
            import oandapyV20.endpoints.accounts as accounts
            env = "practice" if OANDA_PRACTICE else "live"
            self._api = oandapyV20.API(
                access_token=OANDA_API_TOKEN, environment=env
            )
            # Test connection by fetching account summary
            r = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(r)
            self.connected          = True
            self._reconnect_attempt = 0
            bal = float(r.response["account"]["balance"])
            cur = r.response["account"]["currency"]
            log.info(f"Connected to Oanda ({'practice' if OANDA_PRACTICE else 'live'})")
            log.info(f"   Account: {OANDA_ACCOUNT_ID} | Balance: {cur} {bal:,.2f}")
        except ImportError:
            log.error("oandapyV20 not installed. Run: pip install oandapyV20 --break-system-packages")
            self.connected = False
        except Exception as e:
            log.error(f"Oanda connection failed: {e}")
            self.connected = False

    def is_alive(self) -> bool:
        """Ping Oanda to check connection."""
        try:
            import oandapyV20.endpoints.accounts as accounts
            r = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(r)
            self.connected = True
            return True
        except Exception:
            self.connected = False
            return False

    def try_reconnect(self) -> bool:
        if self._reconnect_attempt >= self.MAX_RECONNECT_ATTEMPTS:
            return False
        delay_idx = min(self._reconnect_attempt, len(self.RECONNECT_DELAYS) - 1)
        delay     = self.RECONNECT_DELAYS[delay_idx]
        now       = time.time()
        if now - self._last_reconnect_time < delay:
            return False
        self._last_reconnect_time = now
        self._reconnect_attempt  += 1
        log.info(f"Reconnect attempt {self._reconnect_attempt}/"
                 f"{self.MAX_RECONNECT_ATTEMPTS}")
        try:
            self._connect()
            if self.connected:
                Notifier.discord_embed(
                    title="AUTO-RECONNECTED",
                    description="Bot reconnected to Oanda.",
                    color=0x27AE60
                )
                return True
            return False
        except Exception as e:
            remaining = self.MAX_RECONNECT_ATTEMPTS - self._reconnect_attempt
            log.warning(f"Reconnect failed: {e} ({remaining} attempts remaining)")
            if self._reconnect_attempt == 1:
                Notifier.discord_embed(
                    title="CONNECTION LOST - AUTO-RECONNECTING",
                    description="Oanda connection lost. Bot attempting to reconnect.",
                    color=0xF39C12
                )
            if remaining == 0:
                Notifier.discord_embed(
                    title="AUTO-RECONNECT FAILED",
                    description="All reconnection attempts exhausted. "
                                "Please restart the bot manually.",
                    color=0xE74C3C,
                    fields=[
                        {"name": "Action", "value": "systemctl restart casperbot", "inline": True},
                    ]
                )
            return False

    def reset_reconnect(self):
        self._reconnect_attempt   = 0
        self._last_reconnect_time = 0

    def get_balance(self) -> float:
        """Returns account NAV in the account's native currency (no conversion)."""
        try:
            import oandapyV20.endpoints.accounts as accounts
            r = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(r)
            nav = float(r.response["account"]["NAV"])
            return nav
        except Exception as e:
            log.error(f"Balance error: {e}")
            return 10_000

    def has_open_position(self) -> Optional[bool]:
        """Check if there is an open XAU_USD position.
        Returns True/False on success, None on API error (caller should skip poll)."""
        try:
            import oandapyV20.endpoints.positions as positions
            r = positions.OpenPositions(OANDA_ACCOUNT_ID)
            self._api.request(r)
            for pos in r.response.get("positions", []):
                if pos["instrument"] == OANDA_INSTRUMENT:
                    long_units  = int(float(pos["long"]["units"]))
                    short_units = int(float(pos["short"]["units"]))
                    if long_units != 0 or short_units != 0:
                        return True
            return False
        except Exception as e:
            log.error(f"Position check error: {e}")
            return None  # None = API error, not confirmed closed -- skip this poll

    def get_open_position_pnl(self) -> Optional[float]:
        """
        Returns the unrealised P&L of the open XAU_USD position in USD,
        or None if no position is open.
        """
        try:
            import oandapyV20.endpoints.positions as positions
            r = positions.OpenPositions(OANDA_ACCOUNT_ID)
            self._api.request(r)
            for pos in r.response.get("positions", []):
                if pos["instrument"] == OANDA_INSTRUMENT:
                    return float(pos["unrealizedPL"])
            return None
        except Exception:
            return None

    def get_gbpusd_rate(self) -> float:
        """Fetch live GBP/USD mid rate from Oanda. Falls back to 1.27 on error."""
        try:
            import oandapyV20.endpoints.pricing as pricing
            r = pricing.PricingInfo(
                OANDA_ACCOUNT_ID,
                params={"instruments": "GBP_USD"}
            )
            self._api.request(r)
            prices = r.response.get("prices", [])
            if prices:
                bid = float(prices[0]["bids"][0]["price"])
                ask = float(prices[0]["asks"][0]["price"])
                mid = (bid + ask) / 2
                log.info(f"GBP/USD rate: {mid:.4f}")
                return mid
        except Exception as e:
            log.warning(f"GBP/USD rate fetch failed: {e} -- using fallback 1.27")
        return 1.27

    def get_closed_trade_by_id(self, trade_id: str) -> Optional[dict]:
        """
        Look up a specific trade by its Oanda trade ID.
        If the ID 404s (Oanda sometimes reassigns IDs when SL/TP attach),
        falls back to searching the most recent closed trades for a match.
        Returns {exit_price, pnl} or None if still open / not found.
        """
        try:
            import oandapyV20.endpoints.trades as trades_ep
            r = trades_ep.TradeDetails(OANDA_ACCOUNT_ID, tradeID=trade_id)
            self._api.request(r)
            t     = r.response.get("trade", {})
            state = t.get("state", "")
            if state != "CLOSED":
                log.info(f"Trade {trade_id} state={state} -- not closed yet")
                return None
            exit_price = float(t.get("averageClosePrice", 0))
            pnl        = float(t.get("realizedPL", 0))
            log.info(f"Trade {trade_id} closed: exit=${exit_price:,.2f} "
                     f"realizedPL={pnl:+.2f} {ACCOUNT_CURRENCY}")
            return {"exit_price": exit_price, "pnl": pnl}
        except Exception as e:
            log.error(f"Trade detail fetch error (id={trade_id}): {e}")
            # Fallback: search recent closed trades for this instrument
            return self._find_recent_closed_trade()

    def _find_recent_closed_trade(self) -> Optional[dict]:
        """
        Searches the 10 most recently closed XAU/USD trades and returns
        the most recent one's exit price and P&L.
        Used as fallback when trade ID lookup fails.
        """
        try:
            import oandapyV20.endpoints.trades as trades_ep
            r = trades_ep.TradesList(OANDA_ACCOUNT_ID, params={
                "instrument": OANDA_INSTRUMENT,
                "state":      "CLOSED",
                "count":      "10"
            })
            self._api.request(r)
            closed = r.response.get("trades", [])
            if not closed:
                log.warning("No closed trades found in fallback search")
                return None
            # Most recent closed trade is first
            t          = closed[0]
            exit_price = float(t.get("averageClosePrice", 0))
            pnl        = float(t.get("realizedPL", 0))
            trade_id   = t.get("id", "?")
            log.info(f"Fallback: found closed trade id={trade_id} "
                     f"exit=${exit_price:,.2f} realizedPL={pnl:+.2f} {ACCOUNT_CURRENCY}")
            return {"exit_price": exit_price, "pnl": pnl}
        except Exception as e:
            log.error(f"Fallback trade search failed: {e}")
            return None

    def execute_trade(self, signal: Signal) -> Optional[str]:
        """
        Places a LIMIT entry order at the signal price with attached TP and SL.
        Returns the Oanda order ID on success (not trade ID yet â€” trade opens on fill).
        Returns None on failure.
        """
        Notifier.send(signal.format_alert())

        if not self.connected:
            log.error("Not connected to Oanda")
            return None

        try:
            import oandapyV20.endpoints.orders as orders

            units = signal.size_oz if signal.direction == "LONG" else -signal.size_oz
            price = signal.entry_price

            order_body = {
                "order": {
                    "type":         "LIMIT",
                    "instrument":   OANDA_INSTRUMENT,
                    "units":        str(units),
                    "price":        f"{price:.2f}",
                    "timeInForce":  "GTD",   # Good Till Date â€” auto-cancels
                    "gtdTime":      (
                        datetime.now(timezone.utc) +
                        timedelta(minutes=LIMIT_EXPIRY_MINS)
                    ).strftime("%Y-%m-%dT%H:%M:%S.000000Z"),
                    "takeProfitOnFill": {
                        "price": f"{signal.take_profit:.2f}",
                        "timeInForce": "GTC"
                    },
                    "stopLossOnFill": {
                        "price": f"{signal.stop_loss:.2f}",
                        "timeInForce": "GTC"
                    },
                }
            }

            r = orders.OrderCreate(OANDA_ACCOUNT_ID, data=order_body)
            self._api.request(r)
            resp = r.response

            # Limit order placed â€” may fill immediately or wait
            if "orderFillTransaction" in resp:
                # Filled immediately (price was already at/past limit)
                fill     = resp["orderFillTransaction"]
                fill_px  = float(fill.get("price", price))
                # tradeOpened contains the new trade ID
                trade_opened = fill.get("tradeOpened", {})
                trade_id     = trade_opened.get("tradeID", None)
                # Also check tradesClosed/tradesReduced in case of netting
                if not trade_id:
                    for t in fill.get("tradesClosed", []):
                        trade_id = t.get("tradeID")
                        break
                log.info(f"Limit order filled immediately: {signal.direction} "
                         f"{units} oz @ ${fill_px:,.2f} tradeID={trade_id}")
                # Return actual fill price alongside trade ID
                return f"FILLED:{trade_id}:{fill_px}"

            elif "orderCreateTransaction" in resp:
                order_id = resp["orderCreateTransaction"].get("id", None)
                log.info(f"Limit order placed: {signal.direction} {units} oz "
                         f"@ ${price:,.2f} orderID={order_id} "
                         f"(expires in {LIMIT_EXPIRY_MINS} mins)")
                Notifier.send(
                    f"Limit order placed: {signal.direction} {signal.size_oz}oz "
                    f"@ ${price:,.2f} â€” waiting up to {LIMIT_EXPIRY_MINS} mins for fill"
                )
                return f"PENDING:{order_id}"

            elif "orderCancelTransaction" in resp:
                reason = resp["orderCancelTransaction"].get("reason", "unknown")
                log.error(f"Order cancelled by Oanda: {reason}")
                Notifier.send(f"ORDER CANCELLED by Oanda: {reason}")
                return None
            else:
                log.warning(f"Unexpected order response: {resp}")
                return None

        except Exception as e:
            log.error(f"Order failed: {e}", exc_info=True)
            Notifier.send(f"ORDER FAILED: {e}")
            return None

    def check_pending_order(self, order_id: str) -> str:
        """
        Checks a pending limit order. Returns:
          - "FILLED:<trade_id>:<fill_price>"  if now filled
          - "PENDING"                          if still waiting
          - "CANCELLED"                        if expired/cancelled
        """
        try:
            import oandapyV20.endpoints.orders as orders
            r = orders.OrderDetails(OANDA_ACCOUNT_ID, orderID=order_id)
            self._api.request(r)
            order    = r.response.get("order", {})
            state    = order.get("state", "")

            if state == "FILLED":
                trade_id  = order.get("tradeOpenedID", None)
                fill_px   = float(order.get("price", 0))
                log.info(f"Limit order {order_id} filled â†’ tradeID={trade_id} @ ${fill_px:,.2f}")
                return f"FILLED:{trade_id}:{fill_px}"
            elif state in ("CANCELLED", "EXPIRED"):
                log.info(f"Limit order {order_id} {state} â€” no fill")
                return "CANCELLED"
            else:
                return "PENDING"
        except Exception as e:
            log.error(f"Order check error: {e}")
            return "PENDING"

    def close_all_gold(self):
        """Close all open XAU_USD positions."""
        try:
            import oandapyV20.endpoints.positions as positions
            # Close long side
            try:
                r = positions.PositionClose(
                    OANDA_ACCOUNT_ID, OANDA_INSTRUMENT,
                    data={"longUnits": "ALL"}
                )
                self._api.request(r)
                log.info("Closed LONG XAU_USD position")
            except Exception:
                pass
            # Close short side
            try:
                r = positions.PositionClose(
                    OANDA_ACCOUNT_ID, OANDA_INSTRUMENT,
                    data={"shortUnits": "ALL"}
                )
                self._api.request(r)
                log.info("Closed SHORT XAU_USD position")
            except Exception:
                pass
        except Exception as e:
            log.error(f"Close all error: {e}")

    def disconnect(self):
        """Oanda is REST-based -- nothing to disconnect."""
        self.connected = False
        log.info("Oanda broker disconnected")


# =============================================================================
# BOT ENGINE
# =============================================================================
class CasperBot:
    def __init__(self, broker: OandaBroker, feed: DataFeed):
        self.broker           = broker
        self.feed             = feed
        self.risk             = RiskManager()
        self.news             = NewsFilter()
        self.trade_logger     = TradeLogger()
        self.gsheets          = GoogleSheetsLogger()
        self.discord_listener = DiscordCommandListener(bot_ref=self)

        # Daily strategy state â€” restored from state file on restart
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.risk.session_traded_date == today_str:
            self.traded_today      = self.risk.session_traded_today
            self.breakout_dir      = self.risk.session_breakout_dir
            self._pending_order_id = self.risk.session_pending_order_id
            self._pending_signal   = None
            log.info(f"Restored session state: traded_today={self.traded_today} "
                     f"breakout_dir={self.breakout_dir} "
                     f"pending_order={self._pending_order_id}")
        else:
            self.traded_today      = False
            self.breakout_dir      = None
            self._pending_order_id = None
            self._pending_signal   = None

        # Restore open trade independently of date -- a trade placed yesterday (or
        # earlier) can close today or later; detect it regardless of when bot restarts
        self._open_trade = self.risk.session_open_trade
        if self._open_trade:
            log.info(f"Restored open trade from state: {self._open_trade}")

        # Restore R2 filter state -- date-dependent, same as session state
        r2_date = getattr(self.risk, "session_r2_date", None)
        if r2_date == today_str:
            self._r2_checked_today = getattr(self.risk, "session_r2_checked_today", False)
            self._r2_skip_today    = getattr(self.risk, "session_r2_skip_today", False)
            if self._r2_skip_today:
                log.info("Restored R2 skip from state -- session will be skipped today")
        else:
            self._r2_checked_today = False
            self._r2_skip_today    = False

        self.orb_high:      Optional[float] = None
        self.orb_low:       Optional[float] = None
        self._last_date:    Optional[str]   = None
        self._carry_over_alerted: bool      = False
        self._had_position_last_poll: bool  = self._open_trade is not None
        self._last_trade_pnl:         Optional[float] = None
        self._pre_session_date:       Optional[str]   = None
        self._equity_at_trade_open:   Optional[float] = None
        self._trade_details:          Optional[str]   = None
        # _r2_checked_today and _r2_skip_today set in R2 restore block above

    def _record_dashboard_trade(self, t: dict, exit_price: float,
                                pnl: float, result: str):
        """Append a rich trade record to the dashboard trades file and
        regenerate the dashboard data export. Never raises."""
        try:
            close_time = datetime.now(timezone.utc).isoformat()
            open_time  = t.get("open_time")
            duration_s = None
            if open_time:
                try:
                    ot = datetime.fromisoformat(open_time)
                    duration_s = int((datetime.now(timezone.utc) - ot).total_seconds())
                except Exception:
                    duration_s = None
            record = {
                "strategy":         "casper-orb-gold",
                "open_time":        open_time,
                "close_time":       close_time,
                "direction":        t["direction"],
                "entry":            t["entry_price"],
                "sl":               t["stop_loss"],
                "tp":               t["take_profit"],
                "exit":             exit_price,
                "size_oz":          t["size_oz"],
                "pnl_gbp":          pnl,
                "result":           result,
                "duration_seconds": duration_s,
            }
            trades = []
            if os.path.exists(DASHBOARD_TRADES_FILE):
                try:
                    with open(DASHBOARD_TRADES_FILE) as f:
                        trades = json.load(f)
                except Exception:
                    trades = []
            trades.append(record)
            with open(DASHBOARD_TRADES_FILE, "w") as f:
                json.dump(trades, f, indent=2)
            self._export_dashboard()
        except Exception as e:
            log.error(f"Dashboard trade record failed: {e}")

    def _export_dashboard(self):
        """Rebuild dashboard_data.json from the dashboard trades file plus
        current account state. Never raises."""
        try:
            trades = []
            if os.path.exists(DASHBOARD_TRADES_FILE):
                try:
                    with open(DASHBOARD_TRADES_FILE) as f:
                        trades = json.load(f)
                except Exception:
                    trades = []

            baseline = 10000.0
            equity_curve = [[None, baseline]]
            running = baseline
            wins, losses = 0, 0
            win_pnls, loss_pnls = [], []
            durations = []
            for tr in trades:
                running += float(tr.get("pnl_gbp", 0))
                point_date = (tr.get("close_time") or tr.get("open_time") or "")[:10]
                equity_curve.append([point_date, round(running, 2)])
                if tr.get("result") == "WIN":
                    wins += 1
                    win_pnls.append(float(tr.get("pnl_gbp", 0)))
                else:
                    losses += 1
                    loss_pnls.append(float(tr.get("pnl_gbp", 0)))
                if tr.get("duration_seconds") is not None:
                    durations.append(tr["duration_seconds"])
            equity_curve[0][0] = (trades[0].get("open_time", "")[:10]
                                  if trades else
                                  datetime.now(timezone.utc).strftime("%Y-%m-%d"))

            total = wins + losses
            try:
                balance = self.broker.get_balance()
            except Exception:
                balance = None

            payload = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "account": {
                    "baseline":         baseline,
                    "balance":          balance,
                    "peak_equity":      self.risk.peak_equity,
                    "max_drawdown_pct": self.risk.max_drawdown_pct,
                },
                "stats": {
                    "total_trades": total,
                    "wins":         wins,
                    "losses":       losses,
                    "win_rate":     round(wins / total, 4) if total else 0,
                    "gross_pnl":    round(sum(win_pnls) + sum(loss_pnls), 2),
                    "avg_win":      round(sum(win_pnls) / len(win_pnls), 2) if win_pnls else 0,
                    "avg_loss":     round(sum(loss_pnls) / len(loss_pnls), 2) if loss_pnls else 0,
                    "profit_factor": round(sum(win_pnls) / abs(sum(loss_pnls)), 2)
                                     if loss_pnls and sum(loss_pnls) != 0 else None,
                    "avg_duration_seconds": int(sum(durations) / len(durations))
                                            if durations else None,
                },
                "strategy": {
                    "id":   "casper-orb-gold",
                    "name": "Casper ORB Gold",
                    "instrument": "XAU/USD",
                    "rr": PARAMS["rr"],
                    "risk_per_trade": RISK_PER_TRADE,
                },
                "equity_curve": equity_curve,
                "trades": trades,
            }
            with open(DASHBOARD_DATA_FILE, "w") as f:
                json.dump(payload, f, indent=2)
            log.info("Dashboard data exported")
        except Exception as e:
            log.error(f"Dashboard export failed: {e}")

    def _reset_daily(self, today: str, equity: float):
        if today != self._last_date:
            self.orb_high             = None
            self.orb_low              = None
            self.breakout_dir         = None
            self.traded_today         = False
            self._carry_over_alerted  = False
            self._last_date           = today
            self._r2_checked_today    = False   # R2 filter: checked once per day
            self._r2_skip_today       = False   # R2 filter: skip flag for today
            # Clear persisted session state for the new day
            self.risk.session_traded_today  = False
            self.risk.session_breakout_dir  = None
            self.risk.session_traded_date   = today
            self.risk.session_r2_checked_today = False
            self.risk.session_r2_skip_today    = False
            self.risk.session_r2_date          = today
            self.risk._save_state()
            self.risk.new_day(equity, today)

    def check(self):
        now   = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")

        equity = self.broker.get_balance()
        self._reset_daily(today, equity)
        self.risk.update_equity(equity)

        if now.weekday() >= 5:
            return
        if now.hour < PRE_SESSION or now.hour >= SESSION_END:
            return

        # --- PENDING LIMIT ORDER CHECK --------------------------------------
        if self._pending_order_id is not None:
            status = self.broker.check_pending_order(self._pending_order_id)
            if status.startswith("FILLED:"):
                parts    = status.split(":")
                trade_id = parts[1]
                fill_px  = float(parts[2]) if len(parts) > 2 else None
                signal   = self._pending_signal
                actual_entry = fill_px if fill_px else signal.entry_price
                self.traded_today = True
                self.risk.session_traded_today = True
                self.risk.session_traded_date  = today
                self.risk._save_state()
                self.risk.record_trade()
                self._open_trade = {
                    "date":        today,
                    "direction":   signal.direction,
                    "entry_price": actual_entry,
                    "stop_loss":   signal.stop_loss,
                    "take_profit": signal.take_profit,
                    "size_oz":     signal.size_oz,
                    "trade_id":    trade_id,
                    "open_time":   datetime.now(timezone.utc).isoformat(),
                }
                self._had_position_last_poll = True
                self._equity_at_trade_open = equity
                self._trade_details = (
                    f"{signal.direction} {signal.size_oz}oz @ ${actual_entry:,.2f} "
                    f"SL=${signal.stop_loss:,.2f} TP=${signal.take_profit:,.2f}"
                )
                self._pending_order_id = None
                self._pending_signal   = None
                self.risk.session_pending_order_id = None
                self.risk.session_open_trade = self._open_trade
                self.risk._save_state()
                log.info(f"Limit order filled: tradeID={trade_id} @ ${actual_entry:,.2f}")
                Notifier.send(f"Limit order filled: {signal.direction} "
                              f"{signal.size_oz}oz @ ${actual_entry:,.2f}")
                # Show actual risk if fill price differs from signal price
                actual_rpu  = abs(actual_entry - signal.stop_loss)
                actual_risk = round(actual_rpu * signal.size_oz / self.broker.get_gbpusd_rate(), 2)
                if abs(actual_entry - signal.entry_price) > 0.01:
                    Notifier.send(
                        f"Actual risk: Â£{actual_risk:,.2f} "
                        f"(signal showed Â£{signal.risk_dollars:,.2f} at ${signal.entry_price:,.2f})"
                    )
            elif status == "CANCELLED":
                log.info("Limit order expired unfilled â€” no trade today")
                Notifier.discord_embed(
                    "LIMIT ORDER EXPIRED",
                    f"Order for {self._pending_signal.direction} "
                    f"{self._pending_signal.size_oz}oz @ "
                    f"${self._pending_signal.entry_price:,.2f} expired unfilled "
                    f"after {LIMIT_EXPIRY_MINS} minutes.",
                    color=0xF39C12
                )
                self._pending_order_id = None
                self._pending_signal   = None
                self.risk.session_pending_order_id = None
                self.risk._save_state()
                # Reset so bot can try again if price retests
                self.traded_today = False
            return  # Don't process new signals while order is pending

        if self.traded_today:
            return

        # --- CARRIED-OVER POSITION CHECK ------------------------------------
        # If there is already an open position from a previous day, block new
        # trades until it closes. Alert once per day so Discord isn't spammed.
        # has_open_position() returns None on API error -- treat that as
        # "position may exist" and skip, never open a second position blind.
        carry_pos = self.broker.has_open_position()
        if carry_pos is None:
            log.warning("Position check returned API error -- skipping session this poll to be safe")
            return
        if carry_pos:
            if not self._carry_over_alerted:
                log.info("Carried-over position still open -- skipping today's session")
                Notifier.discord_embed(
                    title="SESSION SKIPPED -- POSITION STILL OPEN",
                    description=(
                        "A position from a previous session is still running. "
                        "No new trade will be placed today. "
                        "The existing SL/TP orders remain active."
                    ),
                    color=0xF39C12,
                    fields=[
                        {"name": "Action", "value": "None needed -- bot is monitoring", "inline": True},
                    ]
                )
                self._carry_over_alerted = True
            return

        # --- NEWS FILTER ----------------------------------------------------
        news_blocked, news_reason = self.news.is_high_impact_window(now)
        if news_blocked:
            if now.minute == 0 or now.minute == 30:  # log every 30 mins, not every poll
                log.info(f"NEWS FILTER: {news_reason}")
            return

        # --- SAFETY CHECKS --------------------------------------------------
        can_trade, reason = self.risk.can_trade(equity)
        if not can_trade:
            if "KILL" in reason:
                # Kill switch: close positions and halt trading permanently
                # but keep the bot RUNNING so it doesn't restart loop
                if not self.risk.killed:
                    log.critical(f"KILL SWITCH TRIGGERED: {reason}")
                    Notifier.discord_embed(
                        title="KILL SWITCH TRIGGERED",
                        description=(
                            f"{reason}\n\n"
                            f"All positions closed. Bot is staying online but "
                            f"will NOT take any more trades. "
                            f"Use `!resume` to manually re-enable trading after "
                            f"reviewing your account."
                        ),
                        color=0xE74C3C,
                        fields=[
                            {"name": "Action Required", "value": "Review account on Oanda", "inline": True},
                            {"name": "To Re-enable",    "value": "!resume in Discord",       "inline": True},
                        ]
                    )
                    self.broker.close_all_gold()
                    self.risk.killed = True
                    # Create pause file so trading stops even after restart
                    Path(PAUSE_FILE).touch()
                return
            if now.minute == 0 and now.second < POLL_SECONDS:
                log.info(f"Cannot trade: {reason}")
            return

        # --- FETCH 15MIN DATA -----------------------------------------------
        candles = self.feed.get_candles(count=100)
        if len(candles) < PARAMS["ema_period"]:
            return

        atr = Indicators.atr(candles, PARAMS["atr_period"])
        ema = Indicators.ema(candles, PARAMS["ema_period"])
        if atr <= 0:
            return

        latest = candles[-1]

        # --- STEP 1: MARK ORB -----------------------------------------------
        if self.orb_high is None:
            for c in candles:
                if (c.timestamp.date() == now.date() and
                        c.timestamp.hour == ORB_HOUR and
                        c.timestamp.minute == ORB_MINUTE):
                    self.orb_high = c.high
                    self.orb_low  = c.low
                    log.info(f"ORB: ${c.low:,.2f} - ${c.high:,.2f} "
                             f"(range ${c.high - c.low:,.2f})")
                    break

        if self.orb_high is None:
            return

        # --- R2 REGIME FILTER -----------------------------------------------
        # Skip this session if gold has already moved more than 1.5Ã—ATR
        # in the 4 hours (16 bars) before the session open.
        # Validated in walk-forward testing: raises WR from 43% to 57%.
        if R2_FILTER_ENABLED and not self._r2_checked_today:
            self._r2_checked_today = True
            self.risk.session_r2_checked_today = True
            self.risk.session_r2_date = now.strftime("%Y-%m-%d")
            self.risk._save_state()
            # Find the ORB candle index in the candle list
            orb_idx = None
            for idx, c in enumerate(candles):
                if (c.timestamp.date() == now.date() and
                        c.timestamp.hour == ORB_HOUR and
                        c.timestamp.minute == ORB_MINUTE):
                    orb_idx = idx
                    break
            if orb_idx is not None and orb_idx >= R2_LOOKBACK_BARS:
                # Price 16 bars before ORB
                pre_session_candle = candles[orb_idx - R2_LOOKBACK_BARS]
                pre_session_price  = pre_session_candle.close
                orb_open_price     = candles[orb_idx].open
                recent_move        = abs(orb_open_price - pre_session_price)
                threshold          = R2_MAX_MOVE_ATR * atr
                if recent_move > threshold:
                    self._r2_skip_today = True
                    self.risk.session_r2_skip_today = True
                    self.risk._save_state()
                    log.info(
                        f"R2 FILTER: Skipping session â€” pre-session move "
                        f"${recent_move:.2f} > threshold ${threshold:.2f} "
                        f"({R2_MAX_MOVE_ATR}Ã—ATR). Gold already overextended."
                    )
                    Notifier.send(
                        f"R2 filter active â€” session skipped. "
                        f"Gold moved ${recent_move:.2f} in last 4hrs "
                        f"(threshold ${threshold:.2f})"
                    )

        if self._r2_skip_today:
            return

        # Use the last CONFIRMED closed candle (candles[-2]) for breakout/retest
        # candles[-1] is the still-forming candle â€” its close is just the current tick
        # Strategy requires a candle to CLOSE beyond the ORB level, not just touch it
        if len(candles) < 2:
            return
        confirmed = candles[-2]   # last fully closed candle
        price     = confirmed.close

        # --- STEP 2: BREAKOUT -----------------------------------------------
        # Wait for one full 15min candle to close after the ORB candle
        # before looking for breakouts â€” prevents false signals on the ORB candle itself
        orb_close_time = now.replace(
            hour=ORB_HOUR, minute=ORB_MINUTE + ORB_CANDLE_MINS, second=0, microsecond=0
        )
        if now < orb_close_time:
            return  # ORB candle not yet closed â€” wait

        if self.breakout_dir is None:
            if price > self.orb_high and price > ema:
                self.breakout_dir = "long"
                self.risk.session_breakout_dir = "long"
                self.risk.session_traded_date  = today
                self.risk._save_state()
                log.info(f"Breakout UP: confirmed candle closed at ${price:,.2f} above ORB high ${self.orb_high:,.2f}")
                Notifier.send(
                    f"Gold breakout UP at ${price:,.2f} -- watching for retest"
                )
                return
            elif price < self.orb_low and price < ema:
                self.breakout_dir = "short"
                self.risk.session_breakout_dir = "short"
                self.risk.session_traded_date  = today
                self.risk._save_state()
                log.info(f"Breakout DOWN: confirmed candle closed at ${price:,.2f} below ORB low ${self.orb_low:,.2f}")
                Notifier.send(
                    f"Gold breakout DOWN at ${price:,.2f} -- watching for retest"
                )
                return
            return

        # --- STEP 3: RETEST ENTRY -------------------------------------------
        # Also uses confirmed candle: low/high must pull back, close must hold beyond ORB
        retest_zone = PARAMS["retest_atr_mul"] * atr
        signal      = None

        if self.breakout_dir == "long" and price > ema:
            dist = confirmed.low - self.orb_high   # how far low pulled back toward ORB
            if dist <= retest_zone and price > self.orb_high:
                sl  = self.orb_low - PARAMS["sl_atr_buffer"] * atr
                rpu = price - sl
                if rpu > 0:
                    tp         = price + rpu * PARAMS["rr"]
                    risk_gbp   = equity * RISK_PER_TRADE
                    gbpusd     = self.broker.get_gbpusd_rate()
                    risk_usd   = risk_gbp * gbpusd
                    size       = max(MIN_ORDER_OZ, int(risk_usd / rpu))
                    size       = min(size, MAX_ORDER_OZ)
                    if size >= MIN_ORDER_OZ:
                        signal = Signal(
                            direction="LONG", entry_price=round(price, 2),
                            stop_loss=round(sl, 2), take_profit=round(tp, 2),
                            risk_reward=PARAMS["rr"], size_oz=size,
                            orb_high=self.orb_high, orb_low=self.orb_low,
                            atr=round(atr, 2), ema=round(ema, 2),
                            risk_dollars=round(risk_gbp, 2), timestamp=now
                        )

        elif self.breakout_dir == "short" and price < ema:
            dist = self.orb_low - confirmed.high   # how far high pulled back toward ORB
            if dist <= retest_zone and price < self.orb_low:
                sl  = self.orb_high + PARAMS["sl_atr_buffer"] * atr
                rpu = sl - price
                if rpu > 0:
                    tp         = price - rpu * PARAMS["rr"]
                    risk_gbp   = equity * RISK_PER_TRADE
                    gbpusd     = self.broker.get_gbpusd_rate()
                    risk_usd   = risk_gbp * gbpusd
                    size       = max(MIN_ORDER_OZ, int(risk_usd / rpu))
                    size       = min(size, MAX_ORDER_OZ)
                    if size >= MIN_ORDER_OZ:
                        signal = Signal(
                            direction="SHORT", entry_price=round(price, 2),
                            stop_loss=round(sl, 2), take_profit=round(tp, 2),
                            risk_reward=PARAMS["rr"], size_oz=size,
                            orb_high=self.orb_high, orb_low=self.orb_low,
                            atr=round(atr, 2), ema=round(ema, 2),
                            risk_dollars=round(risk_gbp, 2), timestamp=now
                        )

        # --- EXECUTE --------------------------------------------------------
        if signal:
            can_trade, reason = self.risk.can_trade(equity)
            if not can_trade:
                log.warning(f"Signal blocked at execution: {reason}")
                return

            if not self.feed.is_htf_aligned(signal.direction):
                log.info(f"HTF filter blocked {signal.direction}")
                Notifier.discord_embed(
                    title="TRADE SKIPPED -- HTF FILTER",
                    description=(
                        f"15min signal was {signal.direction} but 1H EMA(54) disagrees."
                    ),
                    color=0xF39C12,
                    fields=[
                        {"name": "Signal", "value": signal.direction,              "inline": True},
                        {"name": "Entry",  "value": f"${signal.entry_price:,.2f}", "inline": True},
                    ]
                )
                return

            Notifier.send_trade_alert(signal)
            result = self.broker.execute_trade(signal)
            if result is not None:
                if result.startswith("FILLED:"):
                    parts        = result.split(":")
                    trade_id     = parts[1]
                    fill_px      = float(parts[2]) if len(parts) > 2 else None
                    actual_entry = fill_px if fill_px else signal.entry_price
                    self.traded_today = True
                    self.risk.session_traded_today = True
                    self.risk.session_traded_date  = today
                    self.risk._save_state()
                    self.risk.record_trade()
                    self._open_trade = {
                        "date":        today,
                        "direction":   signal.direction,
                        "entry_price": actual_entry,
                        "stop_loss":   signal.stop_loss,
                        "take_profit": signal.take_profit,
                        "size_oz":     signal.size_oz,
                        "trade_id":    trade_id,
                        "open_time":   datetime.now(timezone.utc).isoformat(),
                    }
                    self._had_position_last_poll = True
                    self._equity_at_trade_open = equity
                    self._trade_details = (
                        f"{signal.direction} {signal.size_oz}oz @ ${actual_entry:,.2f} "
                        f"SL=${signal.stop_loss:,.2f} TP=${signal.take_profit:,.2f}"
                    )
                    self.risk.session_open_trade = self._open_trade
                    self.risk._save_state()
                    log.info(f"Trade executed immediately: {signal.direction} "
                             f"{signal.size_oz}oz @ ${actual_entry:,.2f} "
                             f"tradeID={trade_id}")
                    # Send actual risk based on real fill price
                    actual_rpu  = abs(actual_entry - signal.stop_loss)
                    actual_risk = round(actual_rpu * signal.size_oz / self.broker.get_gbpusd_rate(), 2)
                    if abs(actual_entry - signal.entry_price) > 0.01:
                        Notifier.send(
                            f"Filled @ ${actual_entry:,.2f} "
                            f"(signal was ${signal.entry_price:,.2f}) â€” "
                            f"Actual risk: Â£{actual_risk:,.2f} "
                            f"(signal showed Â£{signal.risk_dollars:,.2f})"
                        )

                elif result.startswith("PENDING:"):
                    order_id = result.split(":", 1)[1]
                    self._pending_order_id = order_id
                    self._pending_signal   = signal
                    self.risk.session_pending_order_id = order_id
                    self.risk._save_state()
                    log.info(f"Limit order pending: orderID={order_id}")

    def run(self):
        log.info("")
        log.info("="*55)
        log.info("  CASPER ORB BOT -- GOLD (Oanda)")
        log.info(f"  Mode:       {'DEMO' if OANDA_PRACTICE else 'LIVE'}")
        log.info(f"  Risk:       {RISK_PER_TRADE*100:.0f}% per trade | R:R {PARAMS['rr']}:1")
        log.info(f"  Session:    {PRE_SESSION}:00-{SESSION_END}:00 UTC")
        log.info(f"  Safety:     Daily limit -{MAX_DAILY_LOSS_PCT*100:.0f}% | "
                 f"Kill switch -{MAX_DRAWDOWN_PCT*100:.0f}%")
        log.info(f"  HTF Filter: {'ON' if HTF_FILTER_ENABLED else 'OFF'}")
        log.info(f"  Pause:      Create '{PAUSE_FILE}' file to pause")
        log.info("="*55)

        if not self.broker.connected:
            log.error("Could not connect to Oanda -- check API token and account ID")
            Notifier.send_error("Bot failed to connect to Oanda on startup. Check API credentials.")
            return

        Notifier.send_startup()
        self.discord_listener.start()

        self._was_connected       = self.broker.connected
        self._disconnect_alerted  = False

        while True:
            try:
                now   = datetime.now(timezone.utc)
                today = now.strftime("%Y-%m-%d")

                # --- CONNECTION MONITORING ----------------------------------
                is_connected = self.broker.is_alive()

                if not is_connected and self._was_connected:
                    log.warning("Oanda connection lost -- attempting reconnect")
                    self.broker.connected = False

                if not is_connected:
                    reconnected = self.broker.try_reconnect()
                    if reconnected:
                        is_connected             = True
                        self._disconnect_alerted = False

                if not is_connected and not self._disconnect_alerted:
                    self._disconnect_alerted = True

                if not self._was_connected and is_connected and not self._disconnect_alerted:
                    Notifier.discord_embed(
                        title="CONNECTION RESTORED",
                        description="Oanda connection restored. Bot is active.",
                        color=0x27AE60
                    )
                    self._disconnect_alerted = False
                    self.broker.reset_reconnect()

                self._was_connected = is_connected

                # --- PRE-SESSION CHECK (12:00 UTC weekdays) -----------------
                if (now.hour == 12 and 0 <= now.minute < 1
                        and now.weekday() < 5
                        and self._pre_session_date != today):
                    self._pre_session_date = today
                    # Check for high-impact news today during session hours
                    self.news._fetch()
                    high_impact_today = []
                    if self.news._events:
                        for event in self.news._events:
                            currency = event.get("currency", "").upper()
                            impact   = event.get("impact", "").capitalize()
                            if currency in NEWS_FILTER_CURRENCIES and impact in NEWS_FILTER_IMPACT:
                                try:
                                    et = datetime.fromisoformat(
                                        event.get("date", "")
                                    ).astimezone(timezone.utc)
                                    if (et.strftime("%Y-%m-%d") == today and
                                            PRE_SESSION <= et.hour < SESSION_END + 2):
                                        high_impact_today.append(
                                            f"{et.strftime('%H:%M')} UTC â€” "
                                            f"{currency} {event.get('title', '')}"
                                        )
                                except Exception:
                                    pass

                    news_warning = ""
                    if high_impact_today:
                        news_warning = "\n\nâš ï¸ HIGH IMPACT NEWS TODAY:\n" + "\n".join(high_impact_today)
                        news_warning += f"\n\nTrading will be paused {NEWS_BLACKOUT_MINUTES} mins before/after each event."

                    if is_connected:
                        Notifier.discord_embed(
                            title="PRE-SESSION CHECK",
                            description=f"Bot connected and ready (13:30-16:00 UTC).{news_warning}",
                            color=0xF39C12 if high_impact_today else 0x27AE60,
                            fields=[
                                {"name": "Status",         "value": "Connected", "inline": True},
                                {"name": "Session Starts", "value": "13:30 UTC", "inline": True},
                                {"name": "News Filter",    "value": f"{len(high_impact_today)} high-impact event(s) today", "inline": True},
                            ]
                        )
                    else:
                        Notifier.discord_embed(
                            title="PRE-SESSION WARNING",
                            description="Bot NOT connected to Oanda. Check API credentials.",
                            color=0xE74C3C,
                            fields=[
                                {"name": "Status", "value": "DISCONNECTED", "inline": True},
                                {"name": "Action", "value": "systemctl restart casperbot", "inline": True},
                            ]
                        )

                # --- DAILY SUMMARY (16:05 UTC) ------------------------------
                if (now.hour == 16 and 5 <= now.minute < 6
                        and now.weekday() < 5
                        and self.risk.summary_sent_date != today):
                    equity  = self.broker.get_balance()
                    self.risk.update_equity(equity)
                    has_pos = self.broker.has_open_position()
                    display_pnl = self.risk.daily_pnl
                    # Count trades closed today from trade logger
                    trades_closed = self.trade_logger.count_trades_closed_on(today)
                    Notifier.send_daily_summary(
                        date_str=today,
                        equity=equity,
                        peak_equity=self.risk.peak_equity,
                        daily_pnl=display_pnl,
                        daily_trades=self.risk.daily_trades,
                        traded_today=self.traded_today,
                        trade_details=self._trade_details,
                        has_open_position=has_pos,
                        trades_closed_today=trades_closed,
                        start_equity=10000.0,
                        max_drawdown_pct=self.risk.max_drawdown_pct
                    )
                    cum_pnl = self.trade_logger.get_cumulative_pnl()
                    self.gsheets.log_daily(
                        date=today, equity=equity,
                        daily_pnl=self.risk.daily_pnl,
                        trades_taken=self.risk.daily_trades,
                        cumulative_pnl=cum_pnl,
                    )
                    self.risk.summary_sent_date = today
                    self.risk._save_state()
                    log.info("Daily summary sent")

                # Reset daily flags at midnight
                if now.hour == 0 and now.minute == 0:
                    self._trade_details  = None
                    self._last_trade_pnl = None

                # --- TRADE OUTCOME TRACKING ---------------------------------
                # Uses specific Oanda trade ID to avoid reading wrong trade
                if self._open_trade is not None:
                    has_position_now = self.broker.has_open_position()
                    if has_position_now is None:
                        # API error -- cannot confirm position state, skip this poll
                        log.warning("Position check returned API error -- skipping outcome detection this poll")
                    elif self._had_position_last_poll and not has_position_now:
                        t        = self._open_trade
                        trade_id = t.get("trade_id")

                        # Look up the specific trade by ID â€” retry up to 3 times
                        # on 504/503 errors before falling back
                        if trade_id:
                            closed = None
                            for attempt in range(3):
                                closed = self.broker.get_closed_trade_by_id(trade_id)
                                if closed is not None:
                                    break
                                if attempt < 2:
                                    log.warning(f"Trade lookup attempt {attempt+1} failed â€” retrying in 5s")
                                    time.sleep(5)
                        else:
                            closed = None

                        if closed:
                            exit_price = closed["exit_price"]
                            pnl        = closed["pnl"]
                        else:
                            # Fallback: estimate from SL/TP rather than broken equity change
                            log.warning("Could not fetch closed trade details after 3 retries "
                                        "-- estimating from SL/TP")
                            # Determine if it was a win or loss based on position direction
                            # by checking which level price was closer to
                            direction  = t["direction"]
                            entry      = t["entry_price"]
                            sl         = t["stop_loss"]
                            tp         = t["take_profit"]
                            # Use equity change as a hint for win/loss direction
                            equity_now = self.broker.get_balance()
                            base_eq    = self._equity_at_trade_open
                            equity_chg = (equity_now - base_eq) if base_eq is not None else 0
                            if equity_chg >= 0:
                                exit_price = tp
                                rpu        = abs(entry - sl)
                                pnl_usd    = rpu * t["size_oz"] * PARAMS["rr"]
                                pnl        = round(pnl_usd / self.broker.get_gbpusd_rate(), 2)
                            else:
                                exit_price = sl
                                rpu        = abs(entry - sl)
                                pnl_usd    = -(rpu * t["size_oz"])
                                pnl        = round(pnl_usd / self.broker.get_gbpusd_rate(), 2)
                            log.info(f"Estimated exit: {exit_price:.2f}, pnl: {pnl:.2f}")

                        result     = "WIN" if pnl >= 0 else "LOSS"
                        self._last_trade_pnl = pnl
                        cumulative = self.trade_logger.log_trade(
                            date=t["date"], direction=t["direction"],
                            entry_price=t["entry_price"], stop_loss=t["stop_loss"],
                            take_profit=t["take_profit"], exit_price=exit_price,
                            pnl=pnl, result=result,
                        )
                        self.gsheets.log_trade(
                            date=t["date"], direction=t["direction"],
                            entry_price=t["entry_price"], stop_loss=t["stop_loss"],
                            take_profit=t["take_profit"], exit_price=exit_price,
                            pnl=pnl, result=result, cumulative_pnl=cumulative,
                        )
                        Notifier.send_trade_outcome(
                            direction=t["direction"], result=result,
                            entry_price=t["entry_price"], exit_price=exit_price,
                            pnl=pnl, cumulative_pnl=cumulative,
                            size_oz=t["size_oz"],
                        )
                        log.info(f"Trade outcome: {result} | exit=${exit_price:,.2f} "
                                 f"| P&L={pnl:+.2f} | cumulative={cumulative:+.2f}")
                        self._record_dashboard_trade(t, exit_price, pnl, result)
                        self._open_trade = None
                        self.risk.session_open_trade = None
                        self.risk._save_state()
                    if has_position_now is not None:  # only update on successful poll
                        self._had_position_last_poll = has_position_now

                # --- WEEKLY REPORT (Friday 17:30 UTC) -----------------------
                # Delayed to 17:30 to capture trades that close after session end
                if (now.weekday() == 4 and now.hour == 17 and now.minute == 30
                        and self.risk.weekly_report_sent_date != today):
                    week_start = (now - timedelta(days=now.weekday())).replace(
                        hour=0, minute=0, second=0, microsecond=0)
                    stats      = self.trade_logger.get_period_stats(since=week_start)
                    balance    = self.broker.get_balance()
                    week_label = (f"{week_start.strftime('%d %b')} - "
                                  f"{now.strftime('%d %b %Y')}")
                    Notifier.send_weekly_report(stats, balance, week_label)
                    self.risk.weekly_report_sent_date = today
                    self.risk._save_state()

                # --- MONTHLY REPORT (last trading day 16:15 UTC) ------------
                if (now.weekday() < 5 and now.hour == 16 and now.minute == 15
                        and self.risk.monthly_report_sent_date != today):
                    next_day = now + timedelta(days=1)
                    while next_day.weekday() >= 5:
                        next_day += timedelta(days=1)
                    if next_day.month != now.month:
                        month_start = now.replace(
                            day=1, hour=0, minute=0, second=0, microsecond=0)
                        stats   = self.trade_logger.get_period_stats(since=month_start)
                        balance = self.broker.get_balance()
                        Notifier.send_monthly_report(stats, balance,
                                                     now.strftime("%B %Y"))
                        self.risk.monthly_report_sent_date = today
                        self.risk._save_state()

                if now.day == 1 and now.hour == 0 and now.minute == 0:
                    self.risk.monthly_report_sent_date = None
                    self.risk._save_state()

                self.check()

            except KeyboardInterrupt:
                log.info("Stopping bot (Ctrl+C)")
                self.discord_listener.stop()
                equity = self.broker.get_balance()
                log.info(f"   Final equity: {CURRENCY_SYMBOL}{equity:,.2f}")
                log.info(f"   Daily P&L: {CURRENCY_SYMBOL}{self.risk.daily_pnl:,.2f}")
                self.broker.close_all_gold()
                self.broker.disconnect()
                break
            except Exception as e:
                log.error(f"Error: {e}", exc_info=True)

            time.sleep(POLL_SECONDS)


# =============================================================================
# ENTRY POINT
# =============================================================================
if __name__ == "__main__":
    feed   = DataFeed(DATA_API_KEY)
    broker = OandaBroker()
    bot    = CasperBot(broker=broker, feed=feed)
    bot.run()
