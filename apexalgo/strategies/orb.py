#!/usr/bin/env python3
"""
NY-Open Opening Range Breakout (Zarattini/Aziz style). PURE signal logic.

Ported verbatim in behaviour from the validated orb_bot.py, minus everything
that isn't signal (no balance calls, no sizing, no margin cap, no OR-too-tight
skip - those are risk gates that now live in the runner and apply to all
strategies).

Logic:
  - Scan candles for today's 09:30 NY candle -> sets opening range + direction
    (close > open = LONG bias, close < open = SHORT bias).
  - On today's 09:45 NY candle (once closed) -> enter market in bias direction.
    Stop at opposite extreme of the OR candle. Target = target_r * risk, or None
    (ride to NY close) if target_r is null.
  - One entry attempt per day. NY-anchored so it tracks US DST automatically.

State keys used (owned/persisted by runner): or_date, or_high, or_low, or_dir,
day_committed.
"""
from strategy import Strategy, Intent, register


@register("orb")
class ORB(Strategy):

    param_schema = [
        ("target_r", "Target (R multiple, blank = ride to NY close)", "float", 10),
        ("or_hour", "Opening range hour (NY)", "int", 9),
        ("or_minute", "Opening range minute (NY)", "int", 30),
    ]

    def evaluate(self, candles, now_ny, state):
        or_hour   = self.p.get("or_hour", 9)
        or_minute = self.p.get("or_minute", 30)
        entry_min = or_minute + 15
        target_r  = self.p.get("target_r", 10)   # None -> ride to NY close

        if len(candles) < 3:
            return Intent("none", reason="not enough candles")

        today_ny = now_ny.date().isoformat()

        # reset opening range at the start of a new NY day
        if state.get("or_date") != today_ny:
            state["or_date"] = today_ny
            state["or_high"] = None
            state["or_low"]  = None
            state["or_dir"]  = None
            state["day_committed"] = False

        # weekends off
        if now_ny.weekday() >= 5:
            return Intent("none", reason="weekend")

        # find today's OR candle (09:30) and entry candle (09:45) by scanning,
        # immune to poll timing / lag / reconnects
        or_candle = entry_candle = None
        for c in candles:
            cny = c.ny
            if cny.date().isoformat() != today_ny:
                continue
            if cny.hour == or_hour and cny.minute == or_minute:
                or_candle = c
            elif cny.hour == or_hour and cny.minute == entry_min:
                entry_candle = c

        # set the opening range from the 09:30 candle
        if or_candle is not None and state.get("or_high") is None:
            state["or_high"] = or_candle.h
            state["or_low"]  = or_candle.l
            if or_candle.c > or_candle.o:
                state["or_dir"] = "LONG"
            elif or_candle.c < or_candle.o:
                state["or_dir"] = "SHORT"
            else:
                state["or_dir"] = None
            return Intent("none",
                          reason=f"OR set {state['or_low']:.2f}-{state['or_high']:.2f} "
                                 f"dir={state['or_dir']} (UTC {or_candle.time:%H:%M})")

        # entry once the 09:45 candle has closed
        if (state.get("or_dir") and not state.get("day_committed")
                and entry_candle is not None):
            direction = state["or_dir"]
            entry = entry_candle.c
            if direction == "LONG":
                sl = state["or_low"]
                rpu = entry - sl
                if rpu <= 0:
                    return Intent("none", reason="bad geometry (long rpu<=0)",
                                  day_committed=True)
                tp = entry + rpu * target_r if target_r else None
            else:
                sl = state["or_high"]
                rpu = sl - entry
                if rpu <= 0:
                    return Intent("none", reason="bad geometry (short rpu<=0)",
                                  day_committed=True)
                tp = entry - rpu * target_r if target_r else None

            return Intent("enter", direction=direction, entry=entry,
                          stop_loss=sl, take_profit=tp,
                          reason=f"{direction} ORB entry", day_committed=True)

        return Intent("none")
