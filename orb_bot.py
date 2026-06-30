#!/usr/bin/env python3
# =============================================================================
# APEXALGO ORB BOT -- NY Open Opening Range Breakout (Zarattini/Aziz style)
# =============================================================================
#
# ONE codebase, runs once per instrument via a config file:
#     python3 orb_bot.py config_nas.json
#     python3 orb_bot.py config_spx.json
#
# DATA + EXECUTION: Oanda v20 REST API (same source used in backtesting).
#                   No third-party data feed.
#
# STRATEGY (exactly as backtested -- do not add filters):
#   - The first 15-min candle of the NY session (09:30 America/New_York)
#     defines the opening range (its high and low) and its direction
#     (close > open = long bias, close < open = short bias).
#   - On the NEXT candle (09:45 NY) enter a MARKET order in the bias direction.
#   - Stop loss at the opposite extreme of the opening-range candle.
#   - Take profit at target_r x risk (default 10), OR liquidate at NY close
#     (15:55 NY) if target not hit -- whichever comes first.
#   - One trade per day. NY-anchored time, so it tracks US daylight saving
#     automatically (this was the flaw that hurt the old gold bot).
#
# RISK:  config-driven (NAS 0.75%, SPX 1.0%).
# SAFETY: daily loss limit, max drawdown kill switch, pause file, 1 trade/day.
# STATE:  persisted per-instrument so restarts are safe.
#
# DEPLOY:
#   scp orb_bot.py config_*.json root@<vps>:/root/
#   systemctl restart nasbot spxbot
# =============================================================================

import sys
import os
import csv
import json
import time
import signal
import logging
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
from typing import List, Optional
from zoneinfo import ZoneInfo

import requests

# ----------------------------------------------------------------------------
# CONFIG LOADING
# ----------------------------------------------------------------------------
if len(sys.argv) < 2:
    print("Usage: python3 orb_bot.py <config_file.json>")
    sys.exit(1)

CONFIG_PATH = sys.argv[1]
with open(CONFIG_PATH) as f:
    CFG = json.load(f)

# --- Identity ---
BOT_NAME        = CFG["bot_name"]                 # e.g. "NAS ORB"
INSTRUMENT      = CFG["instrument"]               # e.g. "NAS100_USD"
STRATEGY_ID     = CFG["strategy_id"]              # e.g. "nas-orb"

# --- Oanda ---
OANDA_API_TOKEN = CFG["oanda_token"]
OANDA_ACCOUNT_ID= CFG["oanda_account_id"]
OANDA_PRACTICE  = CFG.get("oanda_practice", True)
ACCOUNT_CCY     = CFG.get("account_currency", "GBP")
CCY_SYMBOL      = CFG.get("currency_symbol", "£")

# --- Strategy (locked to backtest) ---
TARGET_R        = CFG.get("target_r", 10)         # None = exit at NY close only
RISK_PER_TRADE  = CFG["risk_per_trade"]           # 0.0075 NAS, 0.01 SPX
MIN_UNITS       = CFG.get("min_units", 1)
MAX_UNITS       = CFG.get("max_units", 100)
# Minimum opening-range size as a fraction of price. If the opening range
# candle is tighter than this, the stop would be sub-noise and the position
# size would balloon -> skip the trade entirely.
MIN_OR_FRACTION = CFG.get("min_or_fraction", 0.0010)   # 0.10% of price
# Cap a position so its required margin never exceeds this fraction of the
# account's available margin (prevents a tight stop creating an order the
# account can't afford).
MARGIN_SAFETY_FRACTION = CFG.get("margin_safety_fraction", 0.5)

# --- Session (New York time) ---
NY_TZ           = ZoneInfo("America/New_York")
OR_HOUR         = CFG.get("or_hour", 9)
OR_MINUTE       = CFG.get("or_minute", 30)        # opening range candle starts 09:30 NY
ENTRY_MINUTE    = OR_MINUTE + 15                  # 09:45 NY
NY_CLOSE_HOUR   = CFG.get("ny_close_hour", 15)
NY_CLOSE_MINUTE = CFG.get("ny_close_minute", 55)  # liquidate by 15:55 NY

# --- Safety ---
MAX_DAILY_LOSS_PCT = CFG.get("max_daily_loss_pct", 0.04)
MAX_DRAWDOWN_PCT   = CFG.get("max_drawdown_pct", 0.30)   # higher than gold; ORB DD is larger
BASELINE_EQUITY    = CFG.get("baseline_equity", 10000.0)

# --- Files (per-instrument) ---
STATE_FILE      = CFG.get("state_file",     f"/root/state_{STRATEGY_ID}.json")
TRADE_LOG_FILE  = CFG.get("trade_log_file", f"/root/tradelog_{STRATEGY_ID}.csv")
PAUSE_FILE      = CFG.get("pause_file",      f"/root/PAUSE_{STRATEGY_ID}")
DASHBOARD_TRADES_FILE = "/root/dashboard_trades.json"   # shared across bots
DASHBOARD_DATA_FILE   = "/root/dashboard_data.json"     # shared export

# --- Discord ---
DISCORD_WEBHOOK_URL = CFG["discord_webhook_url"]

# --- Polling ---
POLL_SECONDS    = CFG.get("poll_seconds", 20)

# ----------------------------------------------------------------------------
# LOGGING
# ----------------------------------------------------------------------------
log = logging.getLogger(STRATEGY_ID)
log.setLevel(logging.INFO)
_h = logging.StreamHandler()
_h.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s"))
log.addHandler(_h)


# ----------------------------------------------------------------------------
# DATA STRUCTURES
# ----------------------------------------------------------------------------
@dataclass
class Candle:
    time: datetime          # UTC, candle open time
    o: float
    h: float
    l: float
    c: float

    @property
    def ny(self) -> datetime:
        return self.time.astimezone(NY_TZ)


@dataclass
class Signal:
    direction: str          # LONG or SHORT
    entry: float
    stop_loss: float
    take_profit: Optional[float]
    units: int
    or_high: float
    or_low: float


# ----------------------------------------------------------------------------
# DISCORD NOTIFIER
# ----------------------------------------------------------------------------
class Notifier:
    @staticmethod
    def send(content: str):
        try:
            requests.post(DISCORD_WEBHOOK_URL, json={"content": content}, timeout=10)
        except Exception as e:
            log.warning(f"Discord send failed: {e}")

    @staticmethod
    def embed(title: str, description: str = "", color: int = 0x3498DB,
              fields: Optional[list] = None):
        try:
            emb = {"title": f"[{BOT_NAME}] {title}", "description": description,
                   "color": color}
            if fields:
                emb["fields"] = fields
            requests.post(DISCORD_WEBHOOK_URL, json={"embeds": [emb]}, timeout=10)
        except Exception as e:
            log.warning(f"Discord embed failed: {e}")

    @staticmethod
    def startup():
        Notifier.embed(
            title="BOT STARTED",
            description=f"NY Open ORB on {INSTRUMENT} is live.",
            color=0x2ECC71,
            fields=[
                {"name": "Mode",  "value": "DEMO" if OANDA_PRACTICE else "LIVE", "inline": True},
                {"name": "Risk",  "value": f"{RISK_PER_TRADE*100:.2f}% / trade", "inline": True},
                {"name": "Target","value": f"{TARGET_R}R" if TARGET_R else "NY close", "inline": True},
            ])

    @staticmethod
    def trade_signal(sig: Signal):
        Notifier.embed(
            title="TRADE SIGNAL",
            description=f"{sig.direction} {INSTRUMENT} on NY open breakout.",
            color=0x2ECC71 if sig.direction == "LONG" else 0xE74C3C,
            fields=[
                {"name": "Direction", "value": sig.direction, "inline": True},
                {"name": "Units",     "value": str(sig.units), "inline": True},
                {"name": "Entry",     "value": f"{sig.entry:,.2f}", "inline": True},
                {"name": "Stop",      "value": f"{sig.stop_loss:,.2f}", "inline": True},
                {"name": "Target",    "value": f"{sig.take_profit:,.2f}" if sig.take_profit else "NY close", "inline": True},
                {"name": "OR Range",  "value": f"{sig.or_low:,.2f} - {sig.or_high:,.2f}", "inline": True},
            ])

    @staticmethod
    def trade_outcome(direction, result, entry, exit_price, pnl, running_total, units):
        color = 0x2ECC71 if result == "WIN" else 0xE74C3C
        Notifier.embed(
            title=f"TRADE CLOSED - {result}",
            description="Target reached" if result == "WIN" else "Stopped out / closed at NY close",
            color=color,
            fields=[
                {"name": "Result",    "value": result, "inline": True},
                {"name": "Direction", "value": direction, "inline": True},
                {"name": "Units",     "value": str(units), "inline": True},
                {"name": "Entry",     "value": f"{entry:,.2f}", "inline": True},
                {"name": "Exit",      "value": f"{exit_price:,.2f}", "inline": True},
                {"name": "P&L",       "value": f"{CCY_SYMBOL}{pnl:+,.2f}", "inline": True},
                {"name": "Running Total", "value": f"{CCY_SYMBOL}{running_total:+,.2f}", "inline": False},
            ])

    @staticmethod
    def daily_summary(date_str, equity, daily_pnl, opened_count, dd_pct):
        status = "All clear"
        if dd_pct >= MAX_DRAWDOWN_PCT * 100 * 0.7:
            status = "WARNING: approaching kill switch"
        if dd_pct >= MAX_DRAWDOWN_PCT * 100:
            status = "KILLED: drawdown limit hit"
        if opened_count > 0:
            activity = f"Opened {opened_count} position(s) today"
        else:
            activity = "No position opened today (no breakout / range too tight / already in trade)"
        Notifier.embed(
            title=f"DAILY SUMMARY - {date_str}",
            description=activity,
            color=0x3498DB,
            fields=[
                {"name": "Daily P&L",     "value": f"{CCY_SYMBOL}{daily_pnl:+,.2f}", "inline": True},
                {"name": "Balance",       "value": f"{CCY_SYMBOL}{equity:,.2f}", "inline": True},
                {"name": "Max Drawdown",  "value": f"{dd_pct:.2f}%", "inline": True},
                {"name": "Safety",        "value": status, "inline": False},
            ])


# ----------------------------------------------------------------------------
# RISK MANAGER  (state persistence + safety)
# ----------------------------------------------------------------------------
class RiskManager:
    def __init__(self):
        self.peak_equity        = BASELINE_EQUITY
        self.max_drawdown_pct   = 0.0
        self.daily_start_equity = BASELINE_EQUITY
        self.daily_pnl          = 0.0
        self.daily_trades       = 0
        self.halted_today       = False
        self.killed             = False
        self.last_date          = None
        self.summary_sent_date  = None
        # session state
        self.traded_today       = False
        self.traded_date        = None
        self.open_trade         = None     # dict persisted across restarts
        self._load_state()

    def _load_state(self):
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE) as f:
                s = json.load(f)
            self.peak_equity       = s.get("peak_equity", BASELINE_EQUITY)
            self.max_drawdown_pct  = s.get("max_drawdown_pct", 0.0)
            self.killed            = s.get("killed", False)
            self.last_date         = s.get("last_date")
            self.summary_sent_date = s.get("summary_sent_date")
            self.traded_today      = s.get("traded_today", False)
            self.traded_date       = s.get("traded_date")
            self.open_trade        = s.get("open_trade")
            if self.open_trade:
                for k in ("entry", "stop_loss", "take_profit"):
                    if self.open_trade.get(k) is not None:
                        self.open_trade[k] = float(self.open_trade[k])
            log.info(f"Loaded state: peak={self.peak_equity:.2f} "
                     f"traded_today={self.traded_today} open_trade="
                     f"{'yes' if self.open_trade else 'no'} killed={self.killed}")
        except Exception as e:
            log.error(f"State load failed: {e}")

    def save_state(self):
        try:
            with open(STATE_FILE, "w") as f:
                json.dump({
                    "peak_equity": self.peak_equity,
                    "max_drawdown_pct": self.max_drawdown_pct,
                    "killed": self.killed,
                    "last_date": self.last_date,
                    "summary_sent_date": self.summary_sent_date,
                    "traded_today": self.traded_today,
                    "traded_date": self.traded_date,
                    "open_trade": self.open_trade,
                }, f, indent=2)
        except Exception as e:
            log.error(f"State save failed: {e}")

    def new_day(self, today: str, equity: float):
        self.daily_start_equity = equity
        self.daily_pnl          = 0.0
        self.daily_trades       = 0
        self.halted_today       = False
        self.last_date          = today
        self.traded_today       = False
        self.traded_date        = today
        self.save_state()

    def update_equity(self, equity: float):
        if equity > self.peak_equity:
            self.peak_equity = equity
        dd = (self.peak_equity - equity) / self.peak_equity * 100 if self.peak_equity else 0
        if dd > self.max_drawdown_pct:
            self.max_drawdown_pct = dd
        return dd

    def can_trade(self, equity: float):
        if os.path.exists(PAUSE_FILE):
            return False, "paused"
        if self.killed:
            return False, "killed (drawdown limit)"
        dd = (self.peak_equity - equity) / self.peak_equity if self.peak_equity else 0
        if dd >= MAX_DRAWDOWN_PCT:
            return False, "drawdown kill switch"
        if self.daily_pnl <= -MAX_DAILY_LOSS_PCT * self.daily_start_equity:
            return False, "daily loss limit"
        if self.traded_today:
            return False, "already traded today"
        return True, "ok"


# ----------------------------------------------------------------------------
# TRADE LOGGER (per-instrument CSV)
# ----------------------------------------------------------------------------
class TradeLogger:
    COLUMNS = ["date", "direction", "entry", "stop_loss", "take_profit",
               "exit", "units", "pnl", "result", "cumulative_pnl"]

    def __init__(self):
        self._ensure_file()

    def _ensure_file(self):
        if not os.path.exists(TRADE_LOG_FILE):
            with open(TRADE_LOG_FILE, "w", newline="") as f:
                csv.writer(f).writerow(self.COLUMNS)
            return
        with open(TRADE_LOG_FILE) as f:
            first = f.readline().strip()
        if first != ",".join(self.COLUMNS):
            rows = []
            with open(TRADE_LOG_FILE) as f:
                for line in f:
                    if line.strip() and not line.startswith("date,"):
                        rows.append(line)
            with open(TRADE_LOG_FILE, "w", newline="") as f:
                f.write(",".join(self.COLUMNS) + "\n")
                f.writelines(rows)

    def cumulative(self) -> float:
        total = 0.0
        try:
            with open(TRADE_LOG_FILE) as f:
                r = csv.DictReader(f)
                for row in r:
                    try:
                        total += float(row["pnl"])
                    except (ValueError, KeyError):
                        pass
        except Exception:
            pass
        return total

    def log(self, sig_dir, entry, sl, tp, exit_price, units, pnl, result):
        cum = self.cumulative() + pnl
        with open(TRADE_LOG_FILE, "a", newline="") as f:
            csv.writer(f).writerow([
                datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                sig_dir, f"{entry:.2f}", f"{sl:.2f}",
                f"{tp:.2f}" if tp else "", f"{exit_price:.2f}",
                units, f"{pnl:.2f}", result, f"{cum:.2f}"])
        return cum


# ----------------------------------------------------------------------------
# OANDA BROKER  (data + execution, one source)
# ----------------------------------------------------------------------------
class OandaBroker:
    RECONNECT_DELAYS = [5, 10, 20, 40, 60, 120, 300]
    MAX_RECONNECT    = 10

    def __init__(self):
        self.connected          = False
        self._reconnect_attempt = 0
        self._last_reconnect    = 0
        self._api               = None
        self._connect()

    def _connect(self):
        try:
            import oandapyV20
            import oandapyV20.endpoints.accounts as accounts
            env = "practice" if OANDA_PRACTICE else "live"
            self._api = oandapyV20.API(access_token=OANDA_API_TOKEN, environment=env)
            r = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(r)
            self.connected = True
            self._reconnect_attempt = 0
            bal = float(r.response["account"]["balance"])
            log.info(f"Connected to Oanda ({env}) | {INSTRUMENT} | "
                     f"{ACCOUNT_CCY} {bal:,.2f}")
        except ImportError:
            log.error("oandapyV20 not installed: pip install oandapyV20 --break-system-packages")
        except Exception as e:
            log.error(f"Oanda connection failed: {e}")
            self.connected = False

    def is_alive(self) -> bool:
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
        if self._reconnect_attempt >= self.MAX_RECONNECT:
            return False
        delay = self.RECONNECT_DELAYS[min(self._reconnect_attempt, len(self.RECONNECT_DELAYS)-1)]
        if time.time() - self._last_reconnect < delay:
            return False
        self._last_reconnect = time.time()
        self._reconnect_attempt += 1
        log.info(f"Reconnect attempt {self._reconnect_attempt}/{self.MAX_RECONNECT}")
        self._connect()
        return self.connected

    def reset_reconnect(self):
        self._reconnect_attempt = 0
        self._last_reconnect    = 0

    def get_candles(self, count: int = 60, granularity: str = "M15") -> List[Candle]:
        """Fetch recent completed mid candles from Oanda (same data as backtest)."""
        try:
            import oandapyV20.endpoints.instruments as instruments
            r = instruments.InstrumentsCandles(
                instrument=INSTRUMENT,
                params={"count": count + 1, "granularity": granularity, "price": "M"})
            self._api.request(r)
            out = []
            for c in r.response.get("candles", []):
                if not c.get("complete"):
                    continue
                t = datetime.fromisoformat(c["time"].replace("Z", "+00:00"))
                m = c["mid"]
                out.append(Candle(t, float(m["o"]), float(m["h"]),
                                  float(m["l"]), float(m["c"])))
            return out
        except Exception as e:
            log.error(f"Candle fetch error: {e}")
            return []

    def get_balance(self) -> Optional[float]:
        try:
            import oandapyV20.endpoints.accounts as accounts
            r = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(r)
            return float(r.response["account"]["NAV"])
        except Exception as e:
            log.error(f"Balance error: {e}")
            return None

    def has_open_position(self) -> Optional[bool]:
        try:
            import oandapyV20.endpoints.positions as positions
            r = positions.OpenPositions(OANDA_ACCOUNT_ID)
            self._api.request(r)
            for pos in r.response.get("positions", []):
                if pos["instrument"] == INSTRUMENT:
                    if int(float(pos["long"]["units"])) != 0 or \
                       int(float(pos["short"]["units"])) != 0:
                        return True
            return False
        except Exception as e:
            log.error(f"Position check error: {e}")
            return None

    def account_info(self) -> Optional[dict]:
        """Return marginAvailable, marginRate, and current instrument price.
        Used to cap position size so an order never exceeds affordable margin."""
        try:
            import oandapyV20.endpoints.accounts as accounts
            import oandapyV20.endpoints.pricing as pricing
            ra = accounts.AccountSummary(OANDA_ACCOUNT_ID)
            self._api.request(ra)
            acc = ra.response["account"]
            margin_available = float(acc.get("marginAvailable", 0))
            # marginRate may be account-wide; instrument-specific rate is safer
            margin_rate = float(acc.get("marginRate", 0.05) or 0.05)
            rp = pricing.PricingInfo(OANDA_ACCOUNT_ID, params={"instruments": INSTRUMENT})
            self._api.request(rp)
            p = rp.response.get("prices", [])
            price = None
            if p:
                bid = float(p[0]["bids"][0]["price"])
                ask = float(p[0]["asks"][0]["price"])
                price = (bid + ask) / 2
            return {"margin_available": margin_available,
                    "margin_rate": margin_rate, "price": price}
        except Exception as e:
            log.error(f"Account info error: {e}")
            return None

    def market_order(self, sig: Signal) -> Optional[str]:
        """Place a market order with attached SL (and TP if set). Returns trade ID."""
        try:
            import oandapyV20.endpoints.orders as orders
            units = sig.units if sig.direction == "LONG" else -sig.units
            order = {
                "order": {
                    "type": "MARKET",
                    "instrument": INSTRUMENT,
                    "units": str(units),
                    "timeInForce": "FOK",
                    "positionFill": "DEFAULT",
                    "stopLossOnFill": {"price": f"{sig.stop_loss:.2f}"},
                }
            }
            if sig.take_profit:
                order["order"]["takeProfitOnFill"] = {"price": f"{sig.take_profit:.2f}"}
            r = orders.OrderCreate(OANDA_ACCOUNT_ID, data=order)
            self._api.request(r)
            fill = r.response.get("orderFillTransaction")
            if fill:
                return fill.get("tradeOpened", {}).get("tradeID") or fill.get("id")
            log.error(f"Order not filled: {r.response}")
            return None
        except Exception as e:
            log.error(f"Market order error: {e}")
            return None

    def get_closed_trade_by_id(self, trade_id: str) -> Optional[dict]:
        try:
            import oandapyV20.endpoints.trades as trades_ep
            r = trades_ep.TradeDetails(OANDA_ACCOUNT_ID, tradeID=trade_id)
            self._api.request(r)
            t = r.response.get("trade", {})
            if t.get("state") == "CLOSED":
                return {"exit_price": float(t.get("averageClosePrice", 0)),
                        "pnl": float(t.get("realizedPL", 0))}
            return None
        except Exception as e:
            log.error(f"Closed trade lookup error: {e}")
            return None

    def close_position(self):
        """Emergency close of any open position on this instrument."""
        try:
            import oandapyV20.endpoints.positions as positions
            r = positions.PositionClose(
                OANDA_ACCOUNT_ID, instrument=INSTRUMENT,
                data={"longUnits": "ALL", "shortUnits": "ALL"})
            self._api.request(r)
            log.info("Position closed.")
        except Exception as e:
            msg = str(e)
            if "CLOSEOUT_POSITION_DOESNT_EXIST" in msg or "does not exist" in msg:
                log.info("Close skipped: no open position (already closed).")
            else:
                log.error(f"Close position error: {e}")

    def gbp_conversion(self) -> float:
        """Return units-of-account-currency per 1 unit instrument price move,
        i.e. converts a price move in the instrument's quote ccy (USD) to GBP.
        For USD-quoted instruments this is GBP per USD = 1 / GBPUSD."""
        try:
            import oandapyV20.endpoints.pricing as pricing
            r = pricing.PricingInfo(OANDA_ACCOUNT_ID, params={"instruments": "GBP_USD"})
            self._api.request(r)
            p = r.response.get("prices", [])
            if p:
                bid = float(p[0]["bids"][0]["price"])
                ask = float(p[0]["asks"][0]["price"])
                gbpusd = (bid + ask) / 2
                return 1.0 / gbpusd
        except Exception as e:
            log.warning(f"GBP rate fetch failed: {e}, using 1/1.27")
        return 1.0 / 1.27


# ----------------------------------------------------------------------------
# THE BOT
# ----------------------------------------------------------------------------
class ORBBot:
    def __init__(self):
        self.broker = OandaBroker()
        self.risk   = RiskManager()
        self.logger = TradeLogger()

        # intraday session state (rebuilt each day)
        self.or_high      = None
        self.or_low       = None
        self.or_dir       = None
        self.or_date      = None
        self._open_trade  = self.risk.open_trade
        self._ny_close_attempted_date = None
        self._was_connected = self.broker.connected
        self._disconnect_started = None
        self._disconnect_alerted = False

    # ---- dashboard export (shared file, multi-strategy) ----
    def _record_dashboard_trade(self, t, exit_price, pnl, result):
        try:
            close_time = datetime.now(timezone.utc).isoformat()
            open_time  = t.get("open_time")
            dur = None
            if open_time:
                try:
                    dur = int((datetime.now(timezone.utc) -
                               datetime.fromisoformat(open_time)).total_seconds())
                except Exception:
                    pass
            record = {
                "strategy": STRATEGY_ID, "open_time": open_time, "close_time": close_time,
                "direction": t["direction"], "entry": t["entry"],
                "sl": t["stop_loss"], "tp": t["take_profit"], "exit": exit_price,
                "units": t["units"], "pnl_gbp": pnl, "result": result,
                "duration_seconds": dur,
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
            self._export_dashboard(trades)
        except Exception as e:
            log.error(f"Dashboard record failed: {e}")

    def _export_dashboard(self, trades):
        try:
            baseline = BASELINE_EQUITY
            # group by strategy for per-strategy stats, but keep a global curve too
            equity_curve = [[None, baseline]]
            running = baseline
            wins = losses = 0
            win_p, loss_p, durs = [], [], []
            for tr in trades:
                running += float(tr.get("pnl_gbp", 0))
                pd = (tr.get("close_time") or tr.get("open_time") or "")[:10]
                equity_curve.append([pd, round(running, 2)])
                if tr.get("result") == "WIN":
                    wins += 1; win_p.append(float(tr.get("pnl_gbp", 0)))
                else:
                    losses += 1; loss_p.append(float(tr.get("pnl_gbp", 0)))
                if tr.get("duration_seconds") is not None:
                    durs.append(tr["duration_seconds"])
            if trades:
                equity_curve[0][0] = (trades[0].get("open_time", "")[:10]
                                      or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
            total = wins + losses
            bal = self.broker.get_balance()
            payload = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "account": {"baseline": baseline, "balance": bal,
                            "peak_equity": self.risk.peak_equity,
                            "max_drawdown_pct": self.risk.max_drawdown_pct},
                "stats": {"total_trades": total, "wins": wins, "losses": losses,
                          "win_rate": round(wins/total, 4) if total else 0,
                          "gross_pnl": round(sum(win_p)+sum(loss_p), 2),
                          "avg_win": round(sum(win_p)/len(win_p), 2) if win_p else 0,
                          "avg_loss": round(sum(loss_p)/len(loss_p), 2) if loss_p else 0,
                          "profit_factor": round(sum(win_p)/abs(sum(loss_p)), 2)
                                           if loss_p and sum(loss_p) != 0 else None,
                          "avg_duration_seconds": int(sum(durs)/len(durs)) if durs else None},
                "equity_curve": equity_curve,
                "trades": trades,
            }
            with open(DASHBOARD_DATA_FILE, "w") as f:
                json.dump(payload, f, indent=2)
        except Exception as e:
            log.error(f"Dashboard export failed: {e}")

    # ---- core per-poll logic ----
    def check(self):
        candles = self.broker.get_candles(count=60, granularity="M15")
        if len(candles) < 3:
            return
        now_utc = datetime.now(timezone.utc)
        now_ny  = now_utc.astimezone(NY_TZ)
        today_ny = now_ny.date().isoformat()

        # reset opening range each NY day
        if self.or_date != today_ny:
            self.or_high = self.or_low = self.or_dir = None
            self.or_date = today_ny

        # weekends off
        if now_ny.weekday() >= 5:
            return

        # Find TODAY's opening-range candle (09:30 NY) and entry candle (09:45 NY)
        # by scanning the candle list, not by relying on which candle happens to
        # be candles[-2] at poll time. This is immune to poll timing / lag /
        # reconnects -- it always uses the correct candle once it has closed.
        or_candle = None
        entry_candle = None
        for c in candles:
            cny = c.ny
            if cny.date().isoformat() != today_ny:
                continue
            if cny.hour == OR_HOUR and cny.minute == OR_MINUTE:
                or_candle = c
            elif cny.hour == OR_HOUR and cny.minute == ENTRY_MINUTE:
                entry_candle = c

        # --- mark the opening range from the 09:30 NY candle ---
        if or_candle is not None and self.or_high is None:
            self.or_high = or_candle.h
            self.or_low  = or_candle.l
            if or_candle.c > or_candle.o:
                self.or_dir = "LONG"
            elif or_candle.c < or_candle.o:
                self.or_dir = "SHORT"
            else:
                self.or_dir = None
            log.info(f"OR set: {self.or_low:.2f}-{self.or_high:.2f} dir={self.or_dir} "
                     f"(09:30 NY candle, UTC {or_candle.time:%H:%M})")
            return

        # --- entry once the 09:45 NY candle has closed ---
        if (self.or_dir and not self.risk.traded_today and entry_candle is not None):
            equity = self.broker.get_balance()
            if equity is None:
                return
            ok, reason = self.risk.can_trade(equity)
            if not ok:
                log.info(f"Skip entry: {reason}")
                self.risk.traded_today = True
                self.risk.traded_date  = self.or_date
                self.risk.save_state()
                return
            # carried-over position guard
            pos = self.broker.has_open_position()
            if pos is None:
                return            # API error, skip this poll, try again
            if pos:
                log.info("Existing position open, skipping.")
                self.risk.traded_today = True
                self.risk.traded_date  = self.or_date
                self.risk.save_state()
                return
            # Skip ultra-tight opening ranges: stop would be sub-noise and
            # position size would balloon. This is the day's single attempt.
            or_size = self.or_high - self.or_low
            ref_price = (self.or_high + self.or_low) / 2
            if ref_price <= 0 or (or_size / ref_price) < MIN_OR_FRACTION:
                log.info(f"Skip entry: opening range too tight "
                         f"({or_size:.2f} = {or_size/ref_price*100:.3f}% < "
                         f"{MIN_OR_FRACTION*100:.3f}%)")
                Notifier.embed(title="NO TRADE - RANGE TOO TIGHT",
                               description=f"Opening range {or_size:.2f} too small to trade safely.",
                               color=0x95A5A6)
                self.risk.traded_today = True
                self.risk.traded_date  = self.or_date
                self.risk.save_state()
                return
            # COMMIT: mark the day's attempt used and persist BEFORE ordering,
            # so a rejected or failed order can never re-trigger on the next poll.
            self.risk.traded_today = True
            self.risk.traded_date  = self.or_date
            self.risk.save_state()
            self._enter(entry_candle, equity)
            return

    def _enter(self, candle: Candle, equity: float):
        gbp_per_usd = self.broker.gbp_conversion()
        if self.or_dir == "LONG":
            entry = candle.c
            sl    = self.or_low
            rpu   = entry - sl
            if rpu <= 0:
                return
            tp = entry + rpu * TARGET_R if TARGET_R else None
        else:
            entry = candle.c
            sl    = self.or_high
            rpu   = sl - entry
            if rpu <= 0:
                return
            tp = entry - rpu * TARGET_R if TARGET_R else None

        risk_ccy = equity * RISK_PER_TRADE          # in GBP
        risk_usd = risk_ccy / gbp_per_usd           # convert GBP risk to USD price terms
        raw_units = int(risk_usd / rpu)

        # CRITICAL: if the risk-based size rounds below 1 unit, the stop is so wide
        # that even a single unit would blow well past the risk budget. The backtest
        # SKIPS these trades (it requires units >= 1). The live bot must do the same,
        # otherwise MIN_UNITS forces an oversized position -- this caused the worst
        # losses (e.g. a 877-point stop risking ~8x the intended amount).
        if raw_units < 1:
            stop_pts = rpu
            log.info(f"Skip entry: stop too wide ({stop_pts:.1f} pts) -- 1 unit would "
                     f"exceed the {RISK_PER_TRADE*100:.2f}% risk budget. Backtest skips these.")
            Notifier.embed(title="NO TRADE - STOP TOO WIDE",
                           description=f"Opening range / entry gives a {stop_pts:.0f}-point stop. "
                                       "A single unit would exceed the risk budget, so the trade "
                                       "is skipped (matches backtest behaviour).",
                           color=0x95A5A6)
            return    # traded_today already committed in check(); no loop

        units = min(raw_units, MAX_UNITS)

        # --- margin safety cap ---
        # Never size a position whose required margin exceeds a safe fraction of
        # available margin. Required margin ~= units * price * marginRate.
        info = self.broker.account_info()
        if info and info["price"] and info["margin_available"] > 0:
            price = info["price"]
            rate  = info["margin_rate"] or 0.05
            per_unit_margin = price * rate
            if per_unit_margin > 0:
                max_affordable = int(
                    (info["margin_available"] * MARGIN_SAFETY_FRACTION) / per_unit_margin)
                if max_affordable < units:
                    log.info(f"Margin cap: {units} -> {max_affordable} units "
                             f"(avail margin {info['margin_available']:.2f})")
                    units = max_affordable
        if units < 1:
            log.info("Skip entry: cannot afford even 1 unit within margin safety.")
            Notifier.embed(title="NO TRADE - INSUFFICIENT MARGIN",
                           description="Position size below minimum after margin safety cap.",
                           color=0x95A5A6)
            return    # traded_today already committed in check(); no loop

        sig = Signal(self.or_dir, entry, sl, tp, units, self.or_high, self.or_low)
        Notifier.trade_signal(sig)
        if tp:
            log.info(f"Entering {sig.direction} {units}u @ {entry:.2f} SL={sl:.2f} TP={tp:.2f}")
        else:
            log.info(f"Entering {sig.direction} {units}u @ {entry:.2f} SL={sl:.2f}")

        trade_id = self.broker.market_order(sig)
        if not trade_id:
            Notifier.embed(title="ORDER FAILED",
                           description="Market order did not fill (see logs). "
                                       "No retry today.", color=0xE74C3C)
            return    # traded_today already committed; will not retry this poll cycle

        self._open_trade = {
            "trade_id": trade_id, "direction": sig.direction,
            "entry": entry, "stop_loss": sl, "take_profit": tp,
            "units": units, "open_time": datetime.now(timezone.utc).isoformat(),
        }
        self.risk.open_trade   = self._open_trade
        self.risk.daily_trades += 1
        self.risk.save_state()
        Notifier.embed(title="FILLED",
                       description=f"{sig.direction} {units}u @ {entry:,.2f}",
                       color=0x2ECC71)

    def _check_open_trade(self):
        if not self._open_trade:
            return
        pos = self.broker.has_open_position()
        if pos is None or pos:
            return                    # still open or API error
        # position gone -> closed
        t = self._open_trade
        info = self.broker.get_closed_trade_by_id(t["trade_id"])
        if not info:
            return
        exit_price = info["exit_price"]
        pnl_usd    = info["pnl"]       # Oanda realizedPL is in account ccy already (GBP)
        pnl        = pnl_usd
        result     = "WIN" if pnl >= 0 else "LOSS"
        cum = self.logger.log(t["direction"], t["entry"], t["stop_loss"],
                              t["take_profit"], exit_price, t["units"], pnl, result)
        self.risk.daily_pnl += pnl
        Notifier.trade_outcome(t["direction"], result, t["entry"], exit_price,
                               pnl, cum, t["units"])
        self._record_dashboard_trade(t, exit_price, pnl, result)
        log.info(f"Trade closed: {result} exit={exit_price:.2f} pnl={pnl:+.2f}")
        self._open_trade = None
        self.risk.open_trade = None
        self.risk.save_state()

    def _force_close_at_ny_close(self):
        """If a position is still open at NY close, liquidate once.
        Guarded so it never retries on every poll through the close window."""
        if not self._open_trade:
            return
        if getattr(self, "_ny_close_attempted_date", None) == self.or_date:
            return    # already attempted liquidation today, don't spam
        now_ny = datetime.now(timezone.utc).astimezone(NY_TZ)
        if now_ny.hour == NY_CLOSE_HOUR and now_ny.minute >= NY_CLOSE_MINUTE:
            pos = self.broker.has_open_position()
            # mark attempted regardless, so we never loop on rejects
            self._ny_close_attempted_date = self.or_date
            if pos is True:
                log.info("NY close reached, liquidating position.")
                self.broker.close_position()
            elif pos is False:
                # position already gone (hit stop/target earlier); let the
                # normal close-detection path log the outcome, just stop trying
                log.info("NY close reached, position already closed.")

    def run(self):
        log.info("=" * 55)
        log.info(f"{BOT_NAME} -- NY OPEN ORB on {INSTRUMENT}")
        log.info(f"Risk {RISK_PER_TRADE*100:.2f}% | Target {TARGET_R}R | "
                 f"{'DEMO' if OANDA_PRACTICE else 'LIVE'}")
        log.info("=" * 55)
        Notifier.startup()

        while True:
            try:
                # connection watch
                if not self.broker.is_alive():
                    if self._was_connected:
                        log.warning("Connection lost.")
                        self._disconnect_started = time.time()
                        self._disconnect_alerted = False
                    self._was_connected = False
                    # Only alert Discord if the outage is sustained (not a brief blip),
                    # so routine sub-minute reconnects don't cry wolf.
                    down_for = time.time() - (self._disconnect_started or time.time())
                    if (not self._disconnect_alerted and down_for >= 60):
                        Notifier.embed(title="CONNECTION LOST",
                                       description="Oanda connection has been down over a minute. "
                                                   "Still retrying.", color=0xF39C12)
                        self._disconnect_alerted = True
                    self.broker.try_reconnect()
                    time.sleep(POLL_SECONDS)
                    continue
                if not self._was_connected:
                    self.broker.reset_reconnect()
                    self._was_connected = True
                    # Confirm recovery. Always send if we had alerted a loss, so a
                    # "CONNECTION LOST" message always gets a visible resolution.
                    down_for = time.time() - (self._disconnect_started or time.time())
                    if self._disconnect_alerted:
                        mins = int(down_for // 60); secs = int(down_for % 60)
                        Notifier.embed(title="RECONNECTED - ALL GOOD",
                                       description=f"Back online after {mins}m {secs}s. "
                                                   "Bot is running normally.", color=0x2ECC71)
                    self._disconnect_started = None
                    self._disconnect_alerted = False

                now_utc = datetime.now(timezone.utc)
                # Use NEW YORK date for the day boundary, matching the opening-range
                # logic. Using UTC here caused a duplicate entry: at 00:00 UTC the day
                # rolled over and reset traded_today, but in NY it was still the same
                # session (8pm), so the prior session's entry candle re-fired.
                now_ny_for_day = now_utc.astimezone(NY_TZ)
                today   = now_ny_for_day.strftime("%Y-%m-%d")

                # new day rollover
                if self.risk.last_date != today:
                    eq = self.broker.get_balance() or self.risk.peak_equity
                    self.risk.new_day(today, eq)

                # update equity + drawdown
                eq = self.broker.get_balance()
                if eq is not None:
                    dd = self.risk.update_equity(eq)
                    if dd >= MAX_DRAWDOWN_PCT * 100 and not self.risk.killed:
                        self.risk.killed = True
                        self.risk.save_state()
                        self.broker.close_position()
                        open(PAUSE_FILE, "w").close()
                        Notifier.embed(title="KILL SWITCH TRIGGERED",
                                       description=f"Drawdown {dd:.1f}% hit limit. "
                                                   "Position closed, bot paused.",
                                       color=0xE74C3C)

                # manage any open trade
                self._check_open_trade()
                self._force_close_at_ny_close()

                # look for new entry
                self.check()

                # daily summary at 16:10 NY (after close)
                now_ny = now_utc.astimezone(NY_TZ)
                if (now_ny.hour == 16 and now_ny.minute >= 10 and
                        self.risk.summary_sent_date != today):
                    eq2 = self.broker.get_balance() or self.risk.peak_equity
                    dd  = self.risk.update_equity(eq2)
                    Notifier.daily_summary(now_ny.strftime("%A %d %b %Y"), eq2,
                                           self.risk.daily_pnl,
                                           self.risk.daily_trades, dd)
                    self.risk.summary_sent_date = today
                    self.risk.save_state()

                time.sleep(POLL_SECONDS)

            except KeyboardInterrupt:
                log.info("Shutting down (Ctrl+C).")
                Notifier.embed(title="BOT STOPPED",
                               description="Manual shutdown.", color=0x95A5A6)
                break
            except Exception as e:
                log.error(f"Loop error: {e}")
                time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    ORBBot().run()
