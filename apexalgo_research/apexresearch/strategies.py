"""Strategy primitives and the config generator.

DEEP, not broad. The generator emits a few hundred configs, each evaluated on a
POOL of instruments in the same family, so a single config is judged on ~1000+
trades instead of 155. At 1000 trades the deflated-Sharpe bar at 9000 trials is
0.121 instead of 0.308, which is the difference between a testable hypothesis
and an untestable one.

Every primitive is a hypothesis someone could state in a sentence. No random
indicator soup: if you can't say why it might work before testing it, it is a
noise generator with extra steps.
"""
from __future__ import annotations

from itertools import product
from typing import Callable

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------
# Indicators, precomputed once per (frame, params) into ctx scratch
# --------------------------------------------------------------------------
def ind_atr(d, n=14):
    return (d["mh"] - d["ml"]).rolling(n).mean()


def ind_ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def ind_rsi(s, n=14):
    delta = s.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def _scratch(d, ctx, key, fn):
    S = ctx["scratch"]
    if key not in S:
        S[key] = fn(d.df if hasattr(d, "df") else d)
    return S[key]


def _minute(tn):
    return tn.hour * 60 + tn.minute


# --------------------------------------------------------------------------
# ENTRY PRIMITIVES
# Each returns an order dict or None. Exits are attached by the exit wrapper.
# --------------------------------------------------------------------------
def entry_session_orb(d, i, ctx, p):
    """Opening range breakout. The first candle of the session sets range and
    direction; enter on the next candle in that direction, stop at the other
    side of the range. This is the family nas_orb/spx_orb belong to."""
    S = ctx["scratch"]
    row = d.iloc[i]
    tn = row.tlocal
    if S.get("_day") != tn.date():
        S.update({"_day": tn.date(), "fh": None, "fl": None, "fdir": None, "done": False})
    if tn.weekday() >= 5 or S.get("done"):
        return None
    hm = _minute(tn)
    open_m = p["open_h"] * 60 + p["open_m"]
    if hm == open_m:
        S["fh"], S["fl"] = row.mh, row.ml
        S["fdir"] = "LONG" if row.mc > row.mo else ("SHORT" if row.mc < row.mo else None)
        return None
    if S.get("fdir") is None or hm != open_m + p.get("bar_min", 15):
        return None
    S["done"] = True
    # The sl >= entry check that used to live here tested the SIGNAL bar's open,
    # not the fill, which is exactly how 49 nas / 64 spx wrong-side trades got
    # through in the notebooks. The engine now rejects on the fill instead.
    if S["fdir"] == "LONG":
        return {"dir": "LONG", "sl": S["fl"], "entry_ref": row.ao}
    return {"dir": "SHORT", "sl": S["fh"], "entry_ref": row.bo}


def _sd_zones(f, p):
    """Precompute every supply/demand zone in a frame, vectorised.

    A ZONE is a consolidation (the base) immediately followed by an impulsive
    move away from it. The claim being tested is that price returning to that
    base tends to continue in the impulse direction, because the move away
    implies unfilled orders left behind.

    NO LOOKAHEAD. The base ends at bar j and the impulse is bar j+1, so the
    zone is only knowable once bar j+1 has CLOSED.

    `ready` is j+2, NOT j+1. The impulse bar begins inside the base, so its own
    low is trivially inside the zone and it would fire the entry immediately.
    That is the DEPARTURE from the zone, not a return to it, and allowing it
    turns the strategy into "buy the impulse" rather than "buy the retest".
    Caught by a test where a zone broken clean through still fired, because it
    had already fired on the impulse bar before the break happened.

    Returns zones sorted by `ready`, which lets the entry keep a cursor instead
    of rescanning the whole list on every bar.
    """
    n = int(p["base_n"])
    atr = ind_atr(f, 14).values
    hi = f["mh"].rolling(n).max().values
    lo = f["ml"].rolling(n).min().values
    mc = f["mc"].values
    N = len(mc)
    j = np.arange(n + 14, N - 1)
    a = atr[j]
    ok = np.isfinite(a) & (a > 0) & np.isfinite(hi[j]) & np.isfinite(lo[j])
    ok &= (hi[j] - lo[j]) <= p["base_atr"] * a              # tight enough to be a base
    move = mc[j + 1] - mc[j]
    ok &= np.abs(move) >= p["impulse_atr"] * a              # and left it impulsively
    j, move = j[ok], move[ok]
    exp = int(p["expiry"])
    return [{"dir": "LONG" if m > 0 else "SHORT", "lo": float(lo[k]), "hi": float(hi[k]),
             "ready": int(k) + 2, "dies": int(k) + 2 + exp, "used": False}
            for k, m in zip(j, move)]


def entry_supply_demand(d, i, ctx, p):
    """Supply and demand zones.

    Base: `base_n` bars whose combined range is under `base_atr` x ATR.
    Impulse: the next bar leaves it by more than `impulse_atr` x ATR.
    Entry: price returns and touches the zone, traded in the impulse direction.
    Stop: beyond the FAR edge of the zone, padded by `stop_buf` of its width.
    A zone is used once, dies after `expiry` bars, and is invalidated if price
    closes clean through it.

    NOTE ON STOP WIDTH: the stop is roughly the zone width, which is capped at
    `base_atr` x ATR. At base_atr 1.0 that is TIGHTER than donchian's 1.5 ATR,
    not wider. The claim that supply/demand structurally widens stops, and so
    shrinks cost as a fraction of risk, is therefore NOT free: it depends on
    base_atr. That is why base_atr is a tested variant rather than a default.
    """
    S = ctx["scratch"]
    key = f"sd_{p['base_n']}_{p['base_atr']}_{p['impulse_atr']}_{p['expiry']}"
    if key not in S:
        S[key] = _sd_zones(d.df if hasattr(d, "df") else d, p)
        S[key + "_cur"] = 0
        S[key + "_act"] = []
    zones, act = S[key], S[key + "_act"]
    cur = S[key + "_cur"]
    while cur < len(zones) and zones[cur]["ready"] <= i:
        act.append(zones[cur]); cur += 1
    S[key + "_cur"] = cur
    if not act:
        return None
    row = d.iloc[i]
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    if not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None

    keep, order = [], None
    for z in act:
        if z["used"] or i >= z["dies"]:
            continue
        w = z["hi"] - z["lo"]
        if w <= 0:
            continue
        if z["dir"] == "LONG":
            if row.mc < z["lo"]:                       # broken clean through
                continue
            if order is None and row.ml <= z["hi"]:    # returned and touched
                z["used"] = True
                order = {"dir": "LONG", "sl": z["lo"] - p["stop_buf"] * w,
                         "entry_ref": row.ao}
                continue
        else:
            if row.mc > z["hi"]:
                continue
            if order is None and row.mh >= z["lo"]:
                z["used"] = True
                order = {"dir": "SHORT", "sl": z["hi"] + p["stop_buf"] * w,
                         "entry_ref": row.bo}
                continue
        keep.append(z)
    S[key + "_act"] = keep
    return order


def entry_donchian(d, i, ctx, p):
    """Trend breakout: close above the highest high of the last N bars."""
    n = p["lookback"]
    hi = _scratch(d, ctx, f"dch_h{n}", lambda f: f["mh"].rolling(n).max().shift(1))
    lo = _scratch(d, ctx, f"dch_l{n}", lambda f: f["ml"].rolling(n).min().shift(1))
    atr = _scratch(d, ctx, "atr14", lambda f: ind_atr(f, 14))
    if i < n + 15 or not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None
    row = d.iloc[i]
    if row.mc > hi.iat[i]:
        return {"dir": "LONG", "sl": row.ao - p["stop_atr"] * atr.iat[i], "entry_ref": row.ao}
    if row.mc < lo.iat[i]:
        return {"dir": "SHORT", "sl": row.bo + p["stop_atr"] * atr.iat[i], "entry_ref": row.bo}
    return None


def entry_ema_cross(d, i, ctx, p):
    """Classic trend follow. Included mainly as a control: it is widely known,
    so if it shows a large edge that is evidence of a bug, not of alpha."""
    f, s = p["fast"], p["slow"]
    ef = _scratch(d, ctx, f"ema{f}", lambda x: ind_ema(x["mc"], f))
    es = _scratch(d, ctx, f"ema{s}", lambda x: ind_ema(x["mc"], s))
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    if i < s + 2 or not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None
    row = d.iloc[i]
    up_now, up_prev = ef.iat[i] > es.iat[i], ef.iat[i - 1] > es.iat[i - 1]
    if up_now and not up_prev:
        return {"dir": "LONG", "sl": row.ao - p["stop_atr"] * atr.iat[i], "entry_ref": row.ao}
    if not up_now and up_prev:
        return {"dir": "SHORT", "sl": row.bo + p["stop_atr"] * atr.iat[i], "entry_ref": row.bo}
    return None


def entry_rsi_fade(d, i, ctx, p):
    """Mean reversion: fade an oversold/overbought reading."""
    n = p["rsi_n"]
    r = _scratch(d, ctx, f"rsi{n}", lambda x: ind_rsi(x["mc"], n))
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    if i < n + 15 or not np.isfinite(r.iat[i]) or not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None
    row = d.iloc[i]
    if r.iat[i] < p["lo"]:
        return {"dir": "LONG", "sl": row.ao - p["stop_atr"] * atr.iat[i], "entry_ref": row.ao}
    if r.iat[i] > p["hi"]:
        return {"dir": "SHORT", "sl": row.bo + p["stop_atr"] * atr.iat[i], "entry_ref": row.bo}
    return None


def entry_ibs(d, i, ctx, p):
    """Internal bar strength. Close near the low of its own range tends to
    revert on index products. Cheap, well documented, easy to falsify."""
    def _ibs(f):
        rng = (f["mh"] - f["ml"]).replace(0, np.nan)
        return (f["mc"] - f["ml"]) / rng
    v = _scratch(d, ctx, "ibs", _ibs)
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    if i < 20 or not np.isfinite(v.iat[i]) or not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None
    row = d.iloc[i]
    if v.iat[i] < p["lo"]:
        return {"dir": "LONG", "sl": row.ao - p["stop_atr"] * atr.iat[i], "entry_ref": row.ao}
    if v.iat[i] > p["hi"]:
        return {"dir": "SHORT", "sl": row.bo + p["stop_atr"] * atr.iat[i], "entry_ref": row.bo}
    return None


def entry_gap(d, i, ctx, p):
    """Session gap. mode='fade' bets it closes, 'go' bets it continues."""
    S = ctx["scratch"]
    row = d.iloc[i]
    tn = row.tlocal
    if S.get("_gday") != tn.date():
        S.update({"_gday": tn.date(), "gdone": False, "prev_close": S.get("_lastc")})
    S["_lastc"] = row.mc
    if tn.weekday() >= 5 or S.get("gdone") or S.get("prev_close") is None:
        return None
    if _minute(tn) != p["open_h"] * 60 + p["open_m"]:
        return None
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    if not np.isfinite(atr.iat[i]) or atr.iat[i] <= 0:
        return None
    S["gdone"] = True
    gap = row.mo - S["prev_close"]
    if abs(gap) < p["min_atr"] * atr.iat[i]:
        return None
    up = gap > 0
    long_ = (not up) if p["mode"] == "fade" else up
    if long_:
        return {"dir": "LONG", "sl": row.ao - p["stop_atr"] * atr.iat[i], "entry_ref": row.ao}
    return {"dir": "SHORT", "sl": row.bo + p["stop_atr"] * atr.iat[i], "entry_ref": row.bo}


# Each entry declares three things, and the distinction is the whole design:
#
#   fn        the primitive
#   variants  DIFFERENT HYPOTHESES. Each gets its own config and counts as a
#             separate trial, because "gaps fade" and "gaps continue" are
#             opposite claims about the world.
#   defaults  the ONE parameter set the search runs.
#   neigh     neighbouring values, used ONLY by the sensitivity gate on things
#             that already survived. Never searched, never used to pick a winner.
ENTRIES = {
    "session_orb": dict(
        fn=entry_session_orb, variants=[{}],
        defaults={"bar_min": 15}, neigh={}),
    "supply_demand": dict(
        fn=entry_supply_demand,
        # base_atr is a VARIANT, not a default: it sets the zone width and so
        # the stop distance, which is the whole question about whether this
        # family improves cost as a fraction of risk. Test both, assume neither.
        #
        # These values were chosen on a SYNTHETIC RANDOM WALK, before any real
        # data was touched, on one criterion: every config AND every sensitivity
        # neighbour must produce a testable sample. The first set had
        # base_atr 1.0 with an impulse_atr 3.0 neighbour, which yields ZERO
        # zones in 20,000 bars. A neighbour with no trades scores PF 0 and fails
        # gate_sensitivity, which would have read as "this edge is fragile" when
        # the truth is "that neighbour is undefined". Picking parameters for
        # sample size on synthetic data is not selection on outcome; doing it
        # after seeing real results would be.
        variants=[{"base_atr": 1.5}, {"base_atr": 2.5}],
        defaults={"base_n": 3, "impulse_atr": 2.0, "expiry": 96, "stop_buf": 0.25},
        neigh={"base_n": [2, 5], "impulse_atr": [1.5, 2.5],
               "expiry": [48, 192], "stop_buf": [0.1, 0.5]}),
    "donchian": dict(
        fn=entry_donchian, variants=[{}],
        defaults={"lookback": 40, "stop_atr": 1.5},
        neigh={"lookback": [20, 60], "stop_atr": [1.0, 2.0]}),
    "ema_cross": dict(
        fn=entry_ema_cross, variants=[{}],
        defaults={"fast": 9, "slow": 21, "stop_atr": 2.0},
        neigh={"fast": [12], "slow": [26, 50], "stop_atr": [1.5, 2.5]}),
    "rsi_fade": dict(
        fn=entry_rsi_fade,
        variants=[{"rsi_n": 2}, {"rsi_n": 14}],      # Connors vs classic: different claims
        defaults={"lo": 20, "hi": 80, "stop_atr": 2.0},
        neigh={"lo": [10, 30], "hi": [70, 90], "stop_atr": [1.5, 2.5]}),
    "ibs": dict(
        fn=entry_ibs, variants=[{}],
        defaults={"lo": 0.15, "hi": 0.85, "stop_atr": 2.0},
        neigh={"lo": [0.1, 0.2], "hi": [0.8, 0.9], "stop_atr": [1.5, 2.5]}),
    "gap": dict(
        fn=entry_gap,
        variants=[{"mode": "fade"}, {"mode": "go"}],  # opposite hypotheses
        defaults={"min_atr": 0.75, "stop_atr": 2.0},
        neigh={"min_atr": [0.5, 1.0], "stop_atr": [1.5, 2.5]}),
}


# --------------------------------------------------------------------------
# FILTERS. Applied to a candidate order; return False to veto.
# --------------------------------------------------------------------------
def filt_none(d, i, ctx, p, o):
    return True


def filt_trend(d, i, ctx, p, o):
    n = p.get("trend_n", 200)
    e = _scratch(d, ctx, f"ema{n}", lambda x: ind_ema(x["mc"], n))
    if i < n or not np.isfinite(e.iat[i]):
        return False
    c = d.iloc[i].mc
    return (c > e.iat[i]) if o["dir"] == "LONG" else (c < e.iat[i])


def filt_countertrend(d, i, ctx, p, o):
    return not filt_trend(d, i, ctx, p, o) and i >= p.get("trend_n", 200)


def filt_low_vol(d, i, ctx, p, o):
    """Only trade when current ATR is below its own median. Volatility regime,
    not a market-timing overlay."""
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    med = _scratch(d, ctx, "atr14_med", lambda x: ind_atr(x, 14).rolling(500).median())
    if i < 520 or not np.isfinite(med.iat[i]) or not np.isfinite(atr.iat[i]):
        return False
    return atr.iat[i] <= med.iat[i]


def filt_high_vol(d, i, ctx, p, o):
    atr = _scratch(d, ctx, "atr14", lambda x: ind_atr(x, 14))
    med = _scratch(d, ctx, "atr14_med", lambda x: ind_atr(x, 14).rolling(500).median())
    if i < 520 or not np.isfinite(med.iat[i]) or not np.isfinite(atr.iat[i]):
        return False
    return atr.iat[i] > med.iat[i]


FILTERS = {
    "none": (filt_none, {}),
    "trend": (filt_trend, {"trend_n": 200}),
    "counter": (filt_countertrend, {"trend_n": 200}),
    "lowvol": (filt_low_vol, {}),
    "highvol": (filt_high_vol, {}),
}


# --------------------------------------------------------------------------
# EXITS. Wrap an entry into a full strategy fn the engine can call.
# --------------------------------------------------------------------------
def make_strategy(entry_fn: Callable, filter_fn: Callable, exit_mode: str) -> Callable:
    def strat(d, i, ctx, p):
        row = d.iloc[i]
        # ---- manage an open position ----
        if ctx["pos"]:
            if exit_mode in ("session_close", "rr_session"):
                tn = row.tlocal
                if _minute(tn) >= p["close_h"] * 60 + p["close_m"]:
                    return {"close": True}
            if exit_mode == "time_stop":
                held = i - ctx["pos"].get("entry_i", i)
                if held >= p.get("max_bars", 32):
                    return {"close": True}
            return None
        # ---- look for an entry ----
        o = entry_fn(d, i, ctx, p)
        if not o:
            return None
        if not filter_fn(d, i, ctx, p, o):
            return None
        # entry_ref is the SIGNAL bar's price. The engine fills on the NEXT bar
        # and sizes off abs(fill - sl), so anchoring the target here would put tp
        # and rpu on two different prices. That is Bug 12: it made a configured
        # 10R target land anywhere from 0.072R to 63R in the notebooks. The order
        # carries rr and the engine builds tp from the actual fill, which is what
        # apexalgo/strategies/orb.py does.
        #
        # The wrong-side geometry check also belongs to the engine now, for the
        # same reason: checking it here tests the wrong bar (Bug 11b).
        entry = o.pop("entry_ref")
        if abs(entry - o["sl"]) <= 0:
            return None
        o["tp"] = None
        rr = p.get("rr")
        if rr:
            o["rr"] = rr
        o["type"] = "market"
        return {"order": o}
    return strat


# Exit variants are also hypotheses: "let it run to 10R" and "take 3R" are
# different claims about the shape of the return distribution.
EXITS = {
    "rr_session":    dict(variants=[{"rr": 3}, {"rr": 5}, {"rr": 10}], defaults={},
                          neigh={"rr": [4, 8]}),
    "session_close": dict(variants=[{"rr": None}], defaults={}, neigh={}),
    "time_stop":     dict(variants=[{"rr": 3}, {"rr": 5}],
                          defaults={"max_bars": 32}, neigh={"max_bars": [16, 64]}),
}


# --------------------------------------------------------------------------
# Generator
# --------------------------------------------------------------------------
def generate(families=("us_index", "eu_index", "apac_index", "metals"),
             granularities=("M15", "H1"),
             entries=None, filters=None, exits=None) -> list[dict]:
    """Emit one config per HYPOTHESIS. No parameter grid.

    A config is (entry, filter, exit, family, granularity) at default params.
    The INSTRUMENT is not part of a config: each is run across every instrument
    in its family and the trades are pooled. That is what buys the sample size,
    and sample size is the only thing that makes a result testable once you
    have run more than a handful of trials.
    """
    from .data import SESSION_TZ
    entries = entries or list(ENTRIES)
    filters = filters or list(FILTERS)
    exits = exits or list(EXITS)
    out = []
    for fam, gran, ename, fname, xname in product(families, granularities,
                                                  entries, filters, exits):
        # session-anchored ideas need intraday bars
        if ename in ("session_orb", "gap") and gran not in ("M5", "M15", "M30"):
            continue
        if xname == "session_close" and gran == "H1":
            continue
        _, oh, om, ch, cm = SESSION_TZ[fam]
        E, F, X = ENTRIES[ename], FILTERS[fname], EXITS[xname]
        for ev, xv in product(E["variants"], X["variants"]):
            params = {**E["defaults"], **ev, **F[1], **X["defaults"], **xv,
                      "open_h": oh, "open_m": om, "close_h": ch, "close_m": cm}
            out.append({"entry": ename, "filter": fname, "exit": xname,
                        "family": fam, "gran": gran, "params": params})
    return out


def neighbours(cfg: dict) -> list[dict]:
    """Neighbouring parameter sets for the SENSITIVITY GATE only.

    One parameter moved at a time. An edge that dies when lookback goes 40 -> 60
    was a coincidence at 40. These are never used to select a config, only to
    reject one that already passed everything else.
    """
    out = []
    for src in (ENTRIES[cfg["entry"]]["neigh"], EXITS[cfg["exit"]]["neigh"]):
        for k, vals in src.items():
            for v in vals:
                if cfg["params"].get(k) == v:
                    continue
                out.append({**cfg, "params": {**cfg["params"], k: v}})
    return out


def build(cfg: dict) -> Callable:
    return make_strategy(ENTRIES[cfg["entry"]]["fn"], FILTERS[cfg["filter"]][0], cfg["exit"])
