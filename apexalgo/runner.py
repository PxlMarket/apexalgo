#!/usr/bin/env python3
"""
Runner: ties ONE broker + ONE strategy to ONE account and owns everything that
is not signal logic.

Responsibilities:
  - risk sizing (risk_pct of live balance)
  - UNIVERSAL risk gates applied to every strategy:
      * under-1-unit skip (stop so wide 1 unit exceeds risk budget)
      * margin safety cap
  - order placement, open-trade tracking, close detection, P&L logging
  - state persistence (per strategy)
  - daily loss limit, drawdown kill switch, pause flag
  - NY-close liquidation (once per day)
  - Discord alerts, smart reconnect handling

The strategy only tells the runner WHAT it wants (an Intent). The runner decides
whether it can afford it, sizes it, places it, and tracks it.

Designed to be driven by a manager (one runner per account, each in its own
thread), but can also run standalone: python3 runner.py <config.json>
"""
import os
import csv
import json
import time
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from broker import OandaBroker, Signal

NY_TZ = ZoneInfo("America/New_York")


class Notifier:
    def __init__(self, webhook, name):
        self.webhook = webhook
        self.name = name

    def embed(self, title, description="", color=0x3498DB, fields=None):
        if not self.webhook:
            return
        try:
            emb = {"title": f"[{self.name}] {title}", "description": description,
                   "color": color}
            if fields:
                emb["fields"] = fields
            requests.post(self.webhook, json={"embeds": [emb]}, timeout=10)
        except Exception:
            pass


class Runner:
    def __init__(self, config: dict, strategy, logger=None):
        c = config
        self.cfg = c
        self.name = c["name"]
        self.instrument = c["instrument"]
        self.account_id = c["account_id"]
        self.risk_pct = c["risk_pct"]
        self.max_units = c.get("max_units", 100)
        # Position-size granularity. Defaults reproduce the old whole-unit
        # behaviour, so existing CFD configs are unaffected. An Oanda spread-bet
        # sub-account reports minimumTradeSize 0.01 / tradeUnitsPrecision 2, so
        # those accounts should set units_precision 2 and min_units 0.01 — which
        # is what the backtest sizes at.
        self.units_precision = int(c.get("units_precision", 0))
        self.min_units = float(c.get("min_units", 1.0))
        # Minimum stop distance as a fraction of price. DEFAULT 0 = DISABLED.
        #
        # This was 0.0010 (0.1%), carried over from the Bug 1 fix of 19 June
        # 2026, where a tight range ballooned position size on the old bot. The
        # backtest never had this filter, so live was trading a filtered subset
        # of the validated strategy. Measured on train+validation (20 Aug 2026):
        #
        #            no filter   0.1% filter
        #   nas PF     1.83        1.43     avg win £375 -> £180, P&L -70%
        #   spx PF     1.51        1.13     avg win £456 -> £201, P&L -87%
        #
        # SPX at 1.13 would fail the 1.25 survivor bar: the filter turned a
        # validated strategy into one that would not have passed. It removes
        # tight-range setups, and because R is defined by the stop distance,
        # those are exactly the trades that produce the large R multiples.
        # Live evidence agreed: 0 of the first 26 trades hit target and the
        # average win was 1.10R against a backtest 1.78-2.73R.
        #
        # The original risk no longer needs this gate. A degenerate fill is
        # bounded by the margin cap below (~2.6 units on SPX at £2,000, risking
        # under £1 on a 0.5-point stop). Bug 1 was margin OVERFLOW on a bot with
        # a forced 1-unit minimum and no margin cap; both are gone.
        #
        # Kept configurable so it can be re-enabled without a code change, but
        # note 0.02% still cost 18-35% of P&L in testing for a 3% PF gain.
        self.min_or_fraction = c.get("min_or_fraction", 0.0)
        self.margin_safety_fraction = c.get("margin_safety_fraction", 0.5)
        self.max_daily_loss_pct = c.get("max_daily_loss_pct", 0.04)
        self.max_drawdown_pct = c.get("max_drawdown_pct", 0.30)
        self.baseline_equity = c.get("baseline_equity", 10000.0)
        self.ny_close_hour = c.get("ny_close_hour", 15)
        # 15:45 NY matches the backtest's liquidation point in strat_ny_orb
        # (`if tn.hour*60+tn.minute >= 15*60+45: return {"close": True}`).
        # It was 15:55 live, a 10-minute live/backtest gap.
        self.ny_close_minute = c.get("ny_close_minute", 45)
        self.poll_seconds = c.get("poll_seconds", 20)
        self.account_ccy = c.get("account_currency", "GBP")
        self.ccy_symbol = c.get("currency_symbol", "\u00a3")

        base = c.get("data_dir", "/root/apexalgo/data")
        os.makedirs(base, exist_ok=True)
        sid = c["name"]
        self.state_file = c.get("state_file", f"{base}/state_{sid}.json")
        self.trade_log_file = c.get("trade_log_file", f"{base}/tradelog_{sid}.csv")
        self.pause_file = c.get("pause_file", f"{base}/PAUSE_{sid}")
        self.status_file = c.get("status_file", f"{base}/status_{sid}.json")

        self.log = logger or logging.getLogger(sid)
        self.notifier = Notifier(c.get("discord_webhook_url"), self.name)
        self.strategy = strategy

        self.broker = OandaBroker(
            c["oanda_token"], self.account_id, self.instrument,
            practice=c.get("oanda_practice", True),
            account_ccy=self.account_ccy, logger=self.log)

        # runtime state
        self.strat_state = {}
        self.open_trade = None
        self.peak_equity = self.baseline_equity
        self.max_dd = 0.0
        self.killed = False
        self.last_date = None
        self.daily_start_equity = self.baseline_equity
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.summary_sent_date = None
        self._ny_close_attempted_date = None
        self._was_connected = self.broker.connected
        self._disconnect_started = None
        self._disconnect_alerted = False
        self._stop = False

        self._load_state()
        self._ensure_log()

    # ---- state ----
    def _load_state(self):
        if not os.path.exists(self.state_file):
            return
        try:
            s = json.load(open(self.state_file))
            self.strat_state = s.get("strat_state", {})
            self.open_trade = s.get("open_trade")
            self.peak_equity = s.get("peak_equity", self.baseline_equity)
            self.max_dd = s.get("max_drawdown_pct", 0.0)
            self.killed = s.get("killed", False)
            self.last_date = s.get("last_date")
            self.summary_sent_date = s.get("summary_sent_date")
            self.daily_pnl = s.get("daily_pnl", 0.0)
            self.daily_trades = s.get("daily_trades", 0)
            if self.open_trade:
                for k in ("entry", "stop_loss", "take_profit"):
                    if self.open_trade.get(k) is not None:
                        self.open_trade[k] = float(self.open_trade[k])
            self.log.info(f"Loaded state: peak={self.peak_equity:.2f} "
                          f"open_trade={'yes' if self.open_trade else 'no'} "
                          f"killed={self.killed}")
        except Exception as e:
            self.log.error(f"State load failed: {e}")

    def _save_state(self):
        try:
            json.dump({
                "strat_state": self.strat_state,
                "open_trade": self.open_trade,
                "peak_equity": self.peak_equity,
                "max_drawdown_pct": self.max_dd,
                "killed": self.killed,
                "last_date": self.last_date,
                "summary_sent_date": self.summary_sent_date,
                "daily_pnl": self.daily_pnl,
                "daily_trades": self.daily_trades,
            }, open(self.state_file, "w"), indent=2, default=str)
        except Exception as e:
            self.log.error(f"State save failed: {e}")

    # ---- trade log ----
    COLUMNS = ["date", "direction", "entry", "stop_loss", "take_profit",
               "exit", "units", "pnl", "result", "cumulative_pnl"]

    def _ensure_log(self):
        if not os.path.exists(self.trade_log_file):
            with open(self.trade_log_file, "w", newline="") as f:
                csv.writer(f).writerow(self.COLUMNS)

    def _cumulative(self):
        total = 0.0
        try:
            for row in csv.DictReader(open(self.trade_log_file)):
                try:
                    total += float(row["pnl"])
                except (ValueError, KeyError):
                    pass
        except Exception:
            pass
        return total

    def _log_trade(self, d, entry, sl, tp, exit_price, units, pnl, result):
        cum = self._cumulative() + pnl
        with open(self.trade_log_file, "a", newline="") as f:
            csv.writer(f).writerow([
                datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                d, f"{entry:.2f}", f"{sl:.2f}", f"{tp:.2f}" if tp else "",
                f"{exit_price:.2f}", units, f"{pnl:.2f}", result, f"{cum:.2f}"])
        return cum

    # ---- risk ----
    def _new_day(self, today, equity):
        self.daily_start_equity = equity
        self.daily_pnl = 0.0
        self.daily_trades = 0
        self.last_date = today
        self._save_state()

    def _update_equity(self, equity):
        if equity > self.peak_equity:
            self.peak_equity = equity
        dd = (self.peak_equity - equity) / self.peak_equity * 100 if self.peak_equity else 0
        if dd > self.max_dd:
            self.max_dd = dd
        return dd

    def _can_trade(self, equity):
        if os.path.exists(self.pause_file):
            return False, "paused"
        if self.killed:
            return False, "killed (drawdown limit)"
        dd = (self.peak_equity - equity) / self.peak_equity if self.peak_equity else 0
        if dd >= self.max_drawdown_pct:
            return False, "drawdown kill switch"
        if self.daily_pnl <= -self.max_daily_loss_pct * self.daily_start_equity:
            return False, "daily loss limit"
        return True, "ok"

    # ---- execution ----
    def _floor_units(self, u):
        """Floor a size to the account's unit precision.

        Always floors, never rounds up: rounding up could push the position
        past the risk budget. Returns an int when precision is 0 so the order
        payload serialises as "2" rather than "2.0", which whole-unit
        instruments require.
        """
        if u <= 0:
            return 0 if self.units_precision <= 0 else 0.0
        if self.units_precision <= 0:
            return int(u)
        f = 10 ** self.units_precision
        return int(u * f) / f

    def _size_and_enter(self, intent, equity):
        """Apply universal risk gates, size, place order. intent has direction,
        entry, stop_loss, take_profit already set by the strategy."""
        entry = intent.entry
        sl = intent.stop_loss
        tp = intent.take_profit
        rpu = abs(entry - sl)
        if rpu <= 0:
            self.log.info("Skip: bad stop geometry")
            return

        # GATE 1: min stop distance as fraction of price. Disabled by default
        # (see min_or_fraction in __init__); the margin cap below bounds the
        # degenerate-fill case this used to guard against.
        if self.min_or_fraction > 0 and (rpu / entry) < self.min_or_fraction:
            self.log.info(f"Skip: stop too tight ({rpu/entry*100:.3f}% < "
                          f"{self.min_or_fraction*100:.3f}%)")
            self.notifier.embed("NO TRADE - STOP TOO TIGHT",
                                f"Stop {rpu:.2f} is sub-noise, size would balloon.",
                                0x95A5A6)
            return

        gbp_per_usd = self.broker.gbp_conversion()
        risk_ccy = equity * self.risk_pct
        risk_usd = risk_ccy / gbp_per_usd
        raw_units = self._floor_units(risk_usd / rpu)

        # GATE 2: under-minimum skip (stop so wide the smallest tradeable size
        # would exceed the risk budget). Matches the backtest's min_units gate.
        if raw_units < self.min_units:
            self.log.info(f"Skip: stop too wide ({rpu:.1f} pts), {self.min_units} unit(s) "
                          f"exceeds {self.risk_pct*100:.2f}% risk budget")
            self.notifier.embed("NO TRADE - STOP TOO WIDE",
                                f"{rpu:.0f}-pt stop; minimum size would exceed risk budget. "
                                "Skipped (matches backtest).", 0x95A5A6)
            return

        units = min(raw_units, self.max_units)

        # GATE 3: margin safety cap
        info = self.broker.account_info()
        if info and info["price"] and info["margin_available"] > 0:
            per_unit_margin = info["price"] * (info["margin_rate"] or 0.05)
            if per_unit_margin > 0:
                affordable = self._floor_units((info["margin_available"] *
                                                self.margin_safety_fraction) / per_unit_margin)
                if affordable < units:
                    self.log.info(f"Margin cap: {units} -> {affordable}")
                    units = affordable
        if units < self.min_units:
            self.log.info("Skip: cannot afford minimum size within margin safety")
            self.notifier.embed("NO TRADE - INSUFFICIENT MARGIN",
                                "Size below minimum after margin cap.", 0x95A5A6)
            return

        sig = Signal(intent.direction, entry, sl, tp, units)
        if tp:
            self.log.info(f"Entering {sig.direction} {units}u @ {entry:.2f} "
                          f"SL={sl:.2f} TP={tp:.2f}")
        else:
            self.log.info(f"Entering {sig.direction} {units}u @ {entry:.2f} SL={sl:.2f}")
        self.notifier.embed("TRADE SIGNAL",
                            f"{sig.direction} {self.instrument}\nUnits {units}\n"
                            f"Entry {entry:.2f}\nStop {sl:.2f}\n"
                            f"Target {tp:.2f}" if tp else
                            f"{sig.direction} {self.instrument} {units}u @ {entry:.2f}",
                            0x2ECC71)

        trade_id = self.broker.market_order(sig)
        if not trade_id:
            self.notifier.embed("ORDER FAILED", "Market order did not fill. No retry today.",
                                0xE74C3C)
            return

        self.open_trade = {
            "trade_id": trade_id, "direction": sig.direction, "entry": entry,
            "stop_loss": sl, "take_profit": tp, "units": units,
            "open_time": datetime.now(timezone.utc).isoformat(),
        }
        self.daily_trades += 1
        self._save_state()
        self.notifier.embed("FILLED", f"{sig.direction} {units}u @ {entry:,.2f}", 0x2ECC71)

    def _check_open_trade(self):
        if not self.open_trade:
            return
        pos = self.broker.has_open_position()
        if pos is None or pos:
            return
        t = self.open_trade
        info = self.broker.get_closed_trade_by_id(t["trade_id"])
        if not info:
            # The position is gone at the broker but the close cannot be
            # resolved. Retrying forever leaves a phantom open_trade that
            # blocks the next day's entry and floods the log (seen 11 Aug 2026,
            # ~200 identical errors). Escalate, then give up and clear it so
            # trading continues, recording the trade as unresolved.
            self._close_lookup_fails = getattr(self, "_close_lookup_fails", 0) + 1
            if self._close_lookup_fails == 5:
                self.log.error(f"Cannot resolve close for trade {t['trade_id']} "
                               "after 5 attempts; still trying.")
                self.notifier.embed("TRADE CLOSE UNRESOLVED",
                                    f"Position for trade {t['trade_id']} is gone at the "
                                    "broker but its close cannot be read. Check the "
                                    "account; P&L may be missing from the log.", 0xE67E22)
            if self._close_lookup_fails >= 30:
                self.log.error(f"Giving up on trade {t['trade_id']} after 30 attempts. "
                               "Clearing it so trading is not blocked. THIS TRADE IS "
                               "NOT IN THE TRADE LOG - reconcile it by hand.")
                self.notifier.embed("TRADE DROPPED",
                                    f"Trade {t['trade_id']} could not be resolved and has "
                                    "been cleared. It is MISSING from the trade log and "
                                    "must be added manually.", 0xE74C3C)
                self.open_trade = None
                self._close_lookup_fails = 0
                self._save_state()
            return
        self._close_lookup_fails = 0
        exit_price = info["exit_price"]
        pnl = info["pnl"]
        result = "WIN" if pnl >= 0 else "LOSS"
        cum = self._log_trade(t["direction"], t["entry"], t["stop_loss"],
                              t["take_profit"], exit_price, t["units"], pnl, result)
        self.daily_pnl += pnl
        self.notifier.embed(f"TRADE {result}",
                            f"{t['direction']} exit {exit_price:.2f}\n"
                            f"P&L {self.ccy_symbol}{pnl:+,.2f}\n"
                            f"Total {self.ccy_symbol}{cum:+,.2f}",
                            0x2ECC71 if result == "WIN" else 0xE74C3C)
        self.log.info(f"Trade closed: {result} exit={exit_price:.2f} pnl={pnl:+.2f}")
        self.open_trade = None
        self._save_state()

    def _force_close_at_ny_close(self):
        if not self.open_trade:
            return
        today = self.strat_state.get("or_date")
        if self._ny_close_attempted_date == today:
            return
        now_ny = datetime.now(timezone.utc).astimezone(NY_TZ)
        # A position left open from an EARLIER day should be flattened at the
        # first opportunity, not held until 15:45 today. On 7 Sep 2026 a close
        # was cancelled (MARKET_HALTED, US Labor Day) and the position then sat
        # open through the following morning because this check only fired
        # after 15:45, by which point or_date had already rolled over.
        opened = self.open_trade.get("open_time", "")[:10] if self.open_trade else ""
        stale = bool(opened) and opened < str(today)

        # At-or-after, matching the backtest. The old `hour == 15 and minute >= 55`
        # only fired inside a 5-minute window, so a disconnect across it meant the
        # position rode overnight. Anything at/after the cutoff now closes it.
        if stale or (now_ny.hour * 60 + now_ny.minute) >= (self.ny_close_hour * 60 + self.ny_close_minute):
            if stale:
                self.log.info(f"Position opened {opened} is still open today; flattening now.")
            pos = self.broker.has_open_position()
            if pos is True:
                self.log.info("NY close, liquidating.")
                # Only mark the day done if the close actually worked. A failed
                # close must be retried on the next poll, not silently accepted:
                # that is how trades ended up riding overnight to their stops.
                if self.broker.close_position():
                    self._ny_close_attempted_date = today
                    self._close_fail_alerted = 0
                else:
                    # Throttle: on a market holiday the close can fail for
                    # hours (7 Sep 2026, US Labor Day: MARKET_HALTED). Retrying
                    # every poll is right; alerting every poll is not.
                    now_ts = time.time()
                    if now_ts - getattr(self, "_close_fail_alerted", 0) > 1800:
                        self._close_fail_alerted = now_ts
                        self.log.error("NY close failed; position still open. Will keep "
                                       "retrying. If the market is halted (holiday) this "
                                       "will clear when it reopens.")
                        self.notifier.embed(
                            "NY CLOSE FAILED",
                            "Could not flatten at NY close. Position is still open and "
                            "will be retried. If today is a market holiday this is "
                            "expected and will clear at the next open. Check the account.",
                            0xE74C3C)
            elif pos is False:
                self._ny_close_attempted_date = today
                self.log.info("NY close, position already closed.")

    # ---- main loop ----
    def stop(self):
        self._stop = True

    def _write_status(self, balance, connected):
        try:
            json.dump({
                "name": self.name,
                "instrument": self.instrument,
                "account_id": self.account_id,
                "strategy_type": self.cfg.get("strategy_type"),
                "risk_pct": self.risk_pct,
                "connected": connected,
                "balance": balance,
                "peak_equity": self.peak_equity,
                "max_drawdown_pct": round(self.max_dd, 2),
                "daily_pnl": round(self.daily_pnl, 2),
                "daily_trades": self.daily_trades,
                "killed": self.killed,
                "paused": os.path.exists(self.pause_file),
                "open_trade": self.open_trade,
                "cumulative_pnl": round(self._cumulative(), 2),
                "unrealized_pnl": round((balance - self.baseline_equity - self._cumulative()), 2) if (balance is not None and self.open_trade) else 0.0,
                "last_check": datetime.now(timezone.utc).isoformat(),
            }, open(self.status_file, "w"), indent=2, default=str)
        except Exception as e:
            self.log.error(f"Status write failed: {e}")

    def poll_once(self):
        """One iteration. Returns without sleeping. Manager calls this in a loop."""
        # connection watch
        if not self.broker.is_alive():
            if self._was_connected:
                self.log.warning("Connection lost.")
                self._disconnect_started = time.time()
                self._disconnect_alerted = False
            self._was_connected = False
            down = time.time() - (self._disconnect_started or time.time())
            if not self._disconnect_alerted and down >= 60:
                self.notifier.embed("CONNECTION LOST",
                                    "Down over a minute, still retrying.", 0xF39C12)
                self._disconnect_alerted = True
            self.broker.try_reconnect()
            self._write_status(None, False)
            return
        if not self._was_connected:
            self.broker.reset_reconnect()
            self._was_connected = True
            down = time.time() - (self._disconnect_started or time.time())
            if self._disconnect_alerted:
                m, s = int(down // 60), int(down % 60)
                self.notifier.embed("RECONNECTED - ALL GOOD",
                                    f"Back after {m}m {s}s.", 0x2ECC71)
            self._disconnect_started = None
            self._disconnect_alerted = False

        now_utc = datetime.now(timezone.utc)
        now_ny = now_utc.astimezone(NY_TZ)
        today = now_ny.strftime("%Y-%m-%d")

        if self.last_date != today:
            eq = self.broker.get_balance() or self.peak_equity
            self._new_day(today, eq)

        eq = self.broker.get_balance()
        if eq is not None:
            dd = self._update_equity(eq)
            if dd >= self.max_drawdown_pct * 100 and not self.killed:
                self.killed = True
                self.notifier.embed("KILL SWITCH", f"Drawdown {dd:.1f}% hit limit. Halted.",
                                    0xE74C3C)
                self._save_state()

        # manage open trade first
        self._check_open_trade()
        self._force_close_at_ny_close()

        # ask the strategy what it wants
        candles = self.broker.get_candles(count=60, granularity="M15")
        intent = self.strategy.evaluate(candles, now_ny, self.strat_state)

        if intent.reason and intent.action == "none":
            # log only meaningful notes (OR set etc), not every idle poll
            if "OR set" in intent.reason or "skip" in intent.reason.lower():
                self.log.info(intent.reason)

        if intent.action == "close":
            if self.broker.has_open_position():
                self.broker.close_position()
            self._save_state()
        elif intent.action == "enter":
            if self.open_trade:
                self.log.info("Strategy wants entry but a trade is already open, skipping.")
            else:
                ok, why = self._can_trade(eq if eq is not None else self.peak_equity)
                if not ok:
                    self.log.info(f"Skip entry: {why}")
                else:
                    self._size_and_enter(intent, eq)

        # persist strategy state (day flags etc) and commit
        if intent.day_committed:
            self.strat_state["day_committed"] = True
        self._save_state()
        self._write_status(eq, True)

    def run(self):
        self.log.info("=" * 50)
        self.log.info(f"{self.name} | {self.instrument} | acct {self.account_id} | "
                      f"risk {self.risk_pct*100:.2f}%")
        self.log.info("=" * 50)
        self.notifier.embed("BOT ONLINE",
                            f"{self.instrument} on {self.account_id}, "
                            f"risk {self.risk_pct*100:.2f}%", 0x2ECC71)
        while not self._stop:
            try:
                self.poll_once()
            except Exception as e:
                self.log.error(f"Poll error: {e}")
            time.sleep(self.poll_seconds)


# standalone entrypoint
if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s")
    logging.getLogger("oandapyV20").setLevel(logging.WARNING)
    cfg = json.load(open(sys.argv[1]))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "strategies"))
    import strategy as strat_mod
    import importlib
    importlib.import_module(f"strategies.{cfg['strategy_type']}") if os.path.exists(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "strategies",
                     f"{cfg['strategy_type']}.py")) else None
    StratCls = strat_mod.get_strategy(cfg["strategy_type"])
    strat = StratCls(cfg.get("params", {}))
    Runner(cfg, strat).run()
