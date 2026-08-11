"""Execution engine. Lifted from the ApexAlgo notebooks, parameterised.

Two historical engines existed and they sized differently:

  suite  (batch 1, nas_orb / spx_orb):  units = round(risk*fx/rpu, 2), floor min_units
  fast   (batch 7-8, dow_orb):          units = int(risk*fx/rpu),      floor 1

Both are reproducible here exactly. `SizingSpec` makes the difference explicit
instead of hidden, because a config validated under one sizing regime is a
DIFFERENT STRATEGY to the same config under the other. See dow_orb.
"""
from __future__ import annotations

from collections import namedtuple
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional
import hashlib
import json
import math

import pandas as pd


# --------------------------------------------------------------------------
# FastFrame: pandas frame with O(1) tuple row access. ~140x faster than .iloc
# --------------------------------------------------------------------------
class _ILoc:
    __slots__ = ("ff",)

    def __init__(self, ff):
        self.ff = ff

    def __getitem__(self, i):
        if isinstance(i, slice):
            return FastFrame(self.ff._df.iloc[i])
        return self.ff._rows[i]


class FastFrame:
    __slots__ = ("_df", "_rows", "iloc")

    def __init__(self, df):
        self._df = df.reset_index(drop=True)
        R = namedtuple("R", list(self._df.columns), rename=True)
        self._rows = [R(*x) for x in self._df.itertuples(index=False, name=None)]
        self.iloc = _ILoc(self)

    def __len__(self):
        return len(self._rows)

    def __getattr__(self, n):
        return getattr(object.__getattribute__(self, "_df"), n)

    def __getitem__(self, k):
        return self._df[k]

    @property
    def rows(self):
        return self._rows

    @property
    def df(self):
        return self._df


# --------------------------------------------------------------------------
# Specs
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class SizingSpec:
    """How position size is derived. Part of the strategy identity."""
    min_units: float = 0.01          # account minimumTradeSize
    units_precision: int = 2         # account tradeUnitsPrecision
    rounding: str = "nearest"        # "nearest" | "floor"
    risk_pct: Optional[float] = None  # fraction of RUNNING equity; None -> flat risk_home
    risk_home: float = 100.0         # flat risk per trade in account currency
    unit_cap: float = 100.0

    @staticmethod
    def legacy_fast(risk_home: float, unit_cap: float) -> "SizingSpec":
        """Exactly reproduces the batch 7/8 FastFrame engine: int() + >=1 unit."""
        return SizingSpec(min_units=1.0, units_precision=0, rounding="floor",
                          risk_pct=None, risk_home=risk_home, unit_cap=unit_cap)

    @staticmethod
    def legacy_suite(risk_pct: Optional[float], risk_home: float, unit_cap: float,
                     min_units: float = 0.01) -> "SizingSpec":
        """Exactly reproduces the batch 1 suite engine: round(,2) + min_units."""
        return SizingSpec(min_units=min_units, units_precision=2, rounding="nearest",
                          risk_pct=risk_pct, risk_home=risk_home, unit_cap=unit_cap)


@dataclass(frozen=True)
class InstrumentSpec:
    """Per-instrument execution costs. These are measurements, not guesses.

    stop_slippage      price units added to the stop on a stop exit
    fin_per_unit_night financing per unit per night held (negative = cost)
    fx_gain / fx_loss  quote currency -> account currency. Oanda quotes these
                       separately (accountGain / accountLoss) and converts wins
                       at a worse rate than losses. Set both equal for the
                       single-rate behaviour the notebooks used.
    """
    name: str
    stop_slippage: float
    fin_per_unit_night: float
    fx_gain: float = 1.0 / 1.27
    fx_loss: float = 1.0 / 1.27
    pip: float = 1.0

    @property
    def fx_mid(self) -> float:
        return (self.fx_gain + self.fx_loss) / 2.0


# --------------------------------------------------------------------------
# Sizing
# --------------------------------------------------------------------------
def _quantise(x: float, precision: int, rounding: str) -> float:
    if precision <= 0:
        return math.floor(x) if rounding == "floor" else float(round(x))
    m = 10 ** precision
    return (math.floor(x * m) / m) if rounding == "floor" else round(x, precision)


def size_position(risk_home: float, rpu: float, fx_quote_per_home: float,
                  sz: SizingSpec) -> float:
    """rpu is risk-per-unit in QUOTE currency. Returns units, 0 if untradeable."""
    if rpu <= 0:
        return 0.0
    raw = (risk_home * fx_quote_per_home) / rpu
    units = min(_quantise(raw, sz.units_precision, sz.rounding), sz.unit_cap)
    return units if units >= sz.min_units else 0.0


# --------------------------------------------------------------------------
# Simulator
# --------------------------------------------------------------------------
def simulate(d, strat: Callable, params: dict, inst: InstrumentSpec,
             sz: SizingSpec, baseline_equity: float = 10000.0,
             detailed: bool = True) -> pd.DataFrame:
    """Bar-by-bar honest simulator.

    strat(d, i, ctx, p) -> {"order": {dir, sl, tp, type?, price?, expiry?}}
                         | {"close": True}
                         | None

    Frame needs columns: time, bo/bh/bl/bc, ao/ah/al/ac, mo/mh/ml/mc.
    Longs fill on ask and exit on bid, shorts the reverse. Ties go against us.
    """
    if not isinstance(d, FastFrame):
        d = FastFrame(d)
    rows = d._rows
    p = dict(params)
    slip = inst.stop_slippage
    fin = inst.fin_per_unit_night
    fx_quote_per_home = 1.0 / inst.fx_mid   # home -> quote, for sizing

    equity = baseline_equity
    trades = []
    pending = None
    pos = None
    ctx = {"scratch": {}, "pos": None}

    for i in range(len(rows)):
        row = rows[i]

        # ---- manage open position ----
        if pos:
            if pos["dir"] == "SHORT":
                hit_sl = row.ah >= pos["sl"]
                hit_tp = pos["tp"] is not None and row.al <= pos["tp"]
            else:
                hit_sl = row.bl <= pos["sl"]
                hit_tp = pos["tp"] is not None and row.bh >= pos["tp"]
            exit_px = result = None
            if hit_sl:
                exit_px = pos["sl"] + slip if pos["dir"] == "SHORT" else pos["sl"] - slip
                result = "LOSS"
            elif hit_tp:
                exit_px, result = pos["tp"], "WIN"
            else:
                ctx["pos"] = pos
                act = strat(d, i, ctx, p)
                if act and act.get("close"):
                    exit_px = row.ac if pos["dir"] == "SHORT" else row.bc
                    mv = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
                    result = "WIN" if mv >= 0 else "LOSS"
            if exit_px is not None:
                nights = max(0, (row.time.date() - pos["open_time"].date()).days)
                mv = (pos["entry"] - exit_px) if pos["dir"] == "SHORT" else (exit_px - pos["entry"])
                pnl_quote = mv * pos["units"] + nights * pos["units"] * fin
                rate = inst.fx_gain if pnl_quote >= 0 else inst.fx_loss
                pnl_home = round(pnl_quote * rate, 2)
                t = {"close_time": row.time, "pnl": pnl_home, "result": result,
                     "duration_h": round((row.time - pos["open_time"]).total_seconds() / 3600, 1)}
                if detailed:
                    t.update({"open_time": pos["open_time"], "direction": pos["dir"],
                              "entry": pos["entry"], "sl": pos["sl"], "tp": pos["tp"],
                              "exit": round(exit_px, 5), "units": pos["units"],
                              "stop_pts": round(abs(pos["entry"] - pos["sl"]), 5)})
                trades.append(t)
                equity += pnl_home
                pos, ctx["pos"] = None, None
            continue

        # ---- pending order ----
        if pending:
            filled, fill_px = False, None
            if pending.get("type", "market") == "market":
                fill_px = row.bo if pending["dir"] == "SHORT" else row.ao
                filled = True
            else:
                if pending["dir"] == "SHORT" and row.bh >= pending["price"]:
                    filled, fill_px = True, pending["price"]
                elif pending["dir"] == "LONG" and row.al <= pending["price"]:
                    filled, fill_px = True, pending["price"]
            if filled:
                rpu = abs(fill_px - pending["sl"])
                risk_home = (equity * sz.risk_pct) if sz.risk_pct is not None else sz.risk_home
                units = size_position(risk_home, rpu, fx_quote_per_home, sz)
                if units > 0:
                    pos = {"dir": pending["dir"], "entry": fill_px, "sl": pending["sl"],
                           "tp": pending["tp"], "units": units, "open_time": row.time,
                           "entry_i": i}
                pending = None
            else:
                pending["age"] = pending.get("age", 0) + 1
                if pending["age"] >= pending.get("expiry", 2):
                    pending = None
            continue

        # ---- ask for a new signal ----
        ctx["pos"] = None
        act = strat(d, i, ctx, p)
        if act and "order" in act:
            o = dict(act["order"])
            o.setdefault("type", "market")
            o.setdefault("tp", None)
            o["age"] = 0
            if o["type"] == "limit" and "price" not in o:
                o["type"] = "market"
            pending = o

    return pd.DataFrame(trades)


def config_hash(**parts) -> str:
    """Stable id for a (strategy, params, instrument, sizing, data range) combo.

    Sizing is IN the hash on purpose. Results under different min_units are not
    comparable and must never collide.
    """
    blob = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]
