#!/usr/bin/env python3
"""
Oanda v20 broker wrapper, scoped to ONE account.

Ported from the working orb_bot.py OandaBroker, with every hardcoded global
replaced by instance state so multiple brokers (one per sub-account) can run
side by side under one manager process.

Nothing here knows about strategies. It only does account-specific Oanda calls.
"""
import time
import logging
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import List, Optional
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")


def _err(e, limit: int = 220) -> str:
    """Condense a broker exception into ONE readable log line.

    Oanda returns a full HTML error page during outages. Logging it raw dumped
    ~26 lines of CSS (plus a base64 logo) per incident into journald: a day with
    17 blips produced 450 log lines and buried the errors that mattered. This
    keeps the parts that were ever useful — the HTTP status and any JSON
    errorMessage — and throws away the markup.
    """
    s = str(e).strip()
    low = s.lower()
    if "<!doctype" in low or "<html" in low or "</div>" in low:
        import re
        code = re.search(r"\b([45]\d{2})\b", s)
        return (f"[broker returned an HTML error page, {len(s)} chars"
                + (f", status {code.group(1)}" if code else "")
                + "] likely an outage or gateway error")
    if len(s) > limit:
        import re
        m = re.search(r'"errorMessage"\s*:\s*"([^"]{0,160})"', s)
        if m:
            return f"{m.group(1)} [+{len(s) - len(m.group(1))} chars trimmed]"
        return s[:limit] + f" [+{len(s) - limit} chars trimmed]"
    return s


@dataclass
class Candle:
    time: datetime
    o: float
    h: float
    l: float
    c: float

    @property
    def ny(self) -> datetime:
        return self.time.astimezone(NY_TZ)


@dataclass
class Signal:
    direction: str            # "LONG" or "SHORT"
    entry: float
    stop_loss: float
    take_profit: Optional[float]
    units: int


class OandaBroker:
    RECONNECT_DELAYS = [5, 10, 20, 40, 60, 120, 300]
    MAX_RECONNECT = 10

    def __init__(self, token: str, account_id: str, instrument: str,
                 practice: bool = True, account_ccy: str = "GBP",
                 logger: Optional[logging.Logger] = None):
        self.token = token
        self.account_id = account_id
        self.instrument = instrument
        self.practice = practice
        self.account_ccy = account_ccy
        self.log = logger or logging.getLogger(f"broker.{account_id}")

        self.connected = False
        self._reconnect_attempt = 0
        self._last_reconnect = 0
        self._api = None
        self._connect()

    def _connect(self):
        try:
            import oandapyV20
            import oandapyV20.endpoints.accounts as accounts
            env = "practice" if self.practice else "live"
            # (connect, read) timeout on every Oanda request. Without this a call
            # can block forever if Oanda stops responding mid-request, which parks
            # the whole runner thread silently (no heartbeat, no error). A timeout
            # turns that into a normal caught exception so the poll loop keeps going.
            self._api = oandapyV20.API(access_token=self.token, environment=env,
                                       request_params={"timeout": (5, 15)})
            r = accounts.AccountSummary(self.account_id)
            self._api.request(r)
            self.connected = True
            self._reconnect_attempt = 0
            bal = float(r.response["account"]["balance"])
            self.log.info(f"Connected ({env}) | {self.account_id} | "
                          f"{self.instrument} | {self.account_ccy} {bal:,.2f}")
        except ImportError:
            self.log.error("oandapyV20 not installed: "
                           "pip install oandapyV20 --break-system-packages")
        except Exception as e:
            self.log.error(f"Connection failed: {_err(e)}")
            self.connected = False

    def is_alive(self) -> bool:
        try:
            import oandapyV20.endpoints.accounts as accounts
            r = accounts.AccountSummary(self.account_id)
            self._api.request(r)
            self.connected = True
            return True
        except Exception:
            self.connected = False
            return False

    def try_reconnect(self) -> bool:
        if self._reconnect_attempt >= self.MAX_RECONNECT:
            return False
        delay = self.RECONNECT_DELAYS[min(self._reconnect_attempt,
                                          len(self.RECONNECT_DELAYS) - 1)]
        if time.time() - self._last_reconnect < delay:
            return False
        self._last_reconnect = time.time()
        self._reconnect_attempt += 1
        self.log.info(f"Reconnect attempt {self._reconnect_attempt}/{self.MAX_RECONNECT}")
        self._connect()
        return self.connected

    def reset_reconnect(self):
        self._reconnect_attempt = 0
        self._last_reconnect = 0

    def get_candles(self, count: int = 60, granularity: str = "M15") -> List[Candle]:
        try:
            import oandapyV20.endpoints.instruments as instruments
            r = instruments.InstrumentsCandles(
                instrument=self.instrument,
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
            self.log.error(f"Candle fetch error: {_err(e)}")
            return []

    def get_balance(self) -> Optional[float]:
        try:
            import oandapyV20.endpoints.accounts as accounts
            r = accounts.AccountSummary(self.account_id)
            self._api.request(r)
            return float(r.response["account"]["NAV"])
        except Exception as e:
            self.log.error(f"Balance error: {_err(e)}")
            return None

    def has_open_position(self) -> Optional[bool]:
        try:
            import oandapyV20.endpoints.positions as positions
            r = positions.OpenPositions(self.account_id)
            self._api.request(r)
            for pos in r.response.get("positions", []):
                if pos["instrument"] == self.instrument:
                    # float, NOT int: a spread-bet position of 0.92 units
                    # truncates to 0 under int() and reads as "flat".
                    if abs(float(pos["long"]["units"])) > 0 or \
                       abs(float(pos["short"]["units"])) > 0:
                        return True
            return False
        except Exception as e:
            self.log.error(f"Position check error: {_err(e)}")
            return None

    def account_info(self) -> Optional[dict]:
        try:
            import oandapyV20.endpoints.accounts as accounts
            import oandapyV20.endpoints.pricing as pricing
            ra = accounts.AccountSummary(self.account_id)
            self._api.request(ra)
            acc = ra.response["account"]
            margin_available = float(acc.get("marginAvailable", 0))
            margin_rate = float(acc.get("marginRate", 0.05) or 0.05)
            rp = pricing.PricingInfo(self.account_id,
                                     params={"instruments": self.instrument})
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
            self.log.error(f"Account info error: {_err(e)}")
            return None

    def market_order(self, sig: Signal) -> Optional[str]:
        try:
            import oandapyV20.endpoints.orders as orders
            units = sig.units if sig.direction == "LONG" else -sig.units
            order = {
                "order": {
                    "type": "MARKET",
                    "instrument": self.instrument,
                    "units": str(units),
                    "timeInForce": "FOK",
                    "positionFill": "DEFAULT",
                    "stopLossOnFill": {"price": f"{sig.stop_loss:.2f}"},
                }
            }
            if sig.take_profit:
                order["order"]["takeProfitOnFill"] = {"price": f"{sig.take_profit:.2f}"}
            r = orders.OrderCreate(self.account_id, data=order)
            self._api.request(r)
            fill = r.response.get("orderFillTransaction")
            if fill:
                return fill.get("tradeOpened", {}).get("tradeID") or fill.get("id")
            self.log.error(f"Order not filled: {_err(r.response, 400)}")
            return None
        except Exception as e:
            self.log.error(f"Market order error: {_err(e)}")
            return None

    def find_trade_close_in_transactions(self, trade_id, since_id=None):
        """Find a trade's close in the TRANSACTION stream.

        Oanda's /trades endpoint has been observed not returning a trade that
        its own transaction records reference: on 11 Aug 2026 a US30 spread-bet
        trade closed with `tradesClosed[].tradeID = "38"` and realizedPL
        -3.9485, while /trades?state=ALL listed only 8/16/24/32 and
        /trades/38 returned NO_SUCH_TRADE. The transaction stream is therefore
        treated as the authoritative record.
        """
        try:
            import oandapyV20.endpoints.transactions as trans
            start = int(since_id or trade_id)
            r = trans.TransactionsSinceID(self.account_id, params={"id": start})
            self._api.request(r)
            for t in r.response.get("transactions", []):
                if t.get("type") != "ORDER_FILL":
                    continue
                for c in (t.get("tradesClosed") or []):
                    if str(c.get("tradeID")) == str(trade_id):
                        return {"exit_price": float(c.get("price") or t.get("price") or 0),
                                "pnl": float(c.get("realizedPL") or 0)}
                tr = t.get("tradeReduced") or {}
                if str(tr.get("tradeID")) == str(trade_id):
                    return {"exit_price": float(tr.get("price") or t.get("price") or 0),
                            "pnl": float(tr.get("realizedPL") or 0)}
            return None
        except Exception as e:
            self.log.error(f"Transaction scan error: {_err(e)}")
            return None

    def get_closed_trade_by_id(self, trade_id: str) -> Optional[dict]:
        try:
            import oandapyV20.endpoints.trades as trades_ep
            r = trades_ep.TradeDetails(self.account_id, tradeID=trade_id)
            self._api.request(r)
            t = r.response.get("trade", {})
            if t.get("state") == "CLOSED":
                return {"exit_price": float(t.get("averageClosePrice", 0)),
                        "pnl": float(t.get("realizedPL", 0))}
            return None
        except Exception as e:
            msg = str(e)
            if "NO_SUCH_TRADE" in msg or "does not exist" in msg:
                # /trades can disagree with the transaction record (see
                # find_trade_close_in_transactions). Fall back rather than
                # retrying a lookup that will never succeed.
                self.log.warning(f"Trade {trade_id} not on /trades; "
                                 "reconciling from the transaction stream.")
                return self.find_trade_close_in_transactions(trade_id)
            self.log.error(f"Closed trade lookup error: {_err(e)}")
            return None

    def close_position(self) -> bool:
        """Close any open position for this instrument.

        Returns True if the instrument is flat afterwards, False if the close
        FAILED and a position may still be open.

        Oanda rejects the WHOLE PositionClose request if you name a side that has
        no units. The old code always sent {"longUnits": "ALL", "shortUnits":
        "ALL"}, so closing a one-sided position always failed with
        CLOSEOUT_POSITION_DOESNT_EXIST, which was then misread as "already
        closed". That silently defeated the NY-close liquidation: trades rode
        overnight to their stops instead of closing at the session close, which
        is a live-vs-backtest mismatch. So: look first, close only the side(s)
        that actually hold units, and never treat a failed close as a success.
        """
        try:
            import oandapyV20.endpoints.positions as positions
            data = {}
            rp = positions.OpenPositions(self.account_id)
            self._api.request(rp)
            for pos in rp.response.get("positions", []):
                if pos["instrument"] != self.instrument:
                    continue
                # float, NOT int: 0.92 units truncates to 0 under int(), which
                # would build an empty payload and wrongly report "already flat".
                if abs(float(pos["long"]["units"])) > 0:
                    data["longUnits"] = "ALL"
                if abs(float(pos["short"]["units"])) > 0:
                    data["shortUnits"] = "ALL"

            if not data:
                self.log.info("Close skipped: no open position for this instrument.")
                return True   # already flat, nothing to do

            r = positions.PositionClose(
                self.account_id, instrument=self.instrument, data=data)
            self._api.request(r)

            # DO NOT trust a 2xx here. Oanda accepts a closeout and can then
            # cancel it without raising: on 7 Sep 2026 (US Labor Day) the
            # response came back clean while transaction 152 was
            # ORDER_CANCEL / MARKET_HALTED. The old code logged "Position
            # closed" and returned True with the position still open, which
            # then rode overnight to its stop. Same failure family as Bug 6:
            # believing the API instead of checking the outcome.
            resp = r.response or {}
            rejects = []
            for side in ("long", "short"):
                rt = resp.get(f"{side}OrderRejectTransaction")
                if rt:
                    rejects.append(f"{side}:{rt.get('rejectReason', 'REJECTED')}")
                ct = resp.get(f"{side}OrderCancelTransaction")
                if ct:
                    rejects.append(f"{side}:{ct.get('reason', 'CANCELLED')}")
            if rejects:
                self.log.error(f"CLOSE REJECTED BY BROKER ({', '.join(rejects)}); "
                               "position is still open.")
                return False

            # Belt and braces: ask the broker what it actually holds now. This
            # catches any rejection shape not covered above.
            still = self.has_open_position()
            if still is True:
                self.log.error("CLOSE DID NOT TAKE EFFECT: broker still reports an "
                               "open position for this instrument.")
                return False

            self.log.info(f"Position closed ({', '.join(sorted(data))}).")
            return True
        except Exception as e:
            msg = str(e)
            if "CLOSEOUT_POSITION_DOESNT_EXIST" in msg or "does not exist" in msg:
                # We only ever name a side we just observed as non-zero, so this
                # now means it closed between the check and the close request.
                self.log.info("Close: position closed between check and request.")
                return True
            self.log.error(f"CLOSE FAILED, position may still be open: {_err(e)}")
            return False

    def gbp_conversion(self) -> float:
        """Account-ccy units per 1 unit of instrument quote-ccy (USD) move.
        For USD-quoted instruments and a GBP account this is 1 / GBPUSD."""
        try:
            import oandapyV20.endpoints.pricing as pricing
            r = pricing.PricingInfo(self.account_id, params={"instruments": "GBP_USD"})
            self._api.request(r)
            p = r.response.get("prices", [])
            if p:
                bid = float(p[0]["bids"][0]["price"])
                ask = float(p[0]["asks"][0]["price"])
                gbpusd = (bid + ask) / 2
                return 1.0 / gbpusd
        except Exception as e:
            self.log.warning(f"GBP rate fetch failed: {_err(e)}, using 1/1.27")
        return 1.0 / 1.27
