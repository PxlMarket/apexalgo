#!/usr/bin/env python3
"""
Strategy base class + registry.

A Strategy is PURE signal logic. Given the current candles and NY time, it
decides whether to enter, which direction, at what price, and where the stop
and target go. It does NOT:
  - talk to Oanda
  - size the position (that is risk, done in the runner)
  - place or track orders
  - persist state to disk (the runner passes state in and out)

This separation is what lets the runner apply universal risk gates
(under-1-unit skip, margin cap, min stop distance) to EVERY strategy, and lets
new strategy types be added without touching execution code.

To add a new strategy: subclass Strategy, implement evaluate(), and register it
with @register("your_name").
"""
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any


@dataclass
class Intent:
    """What the strategy wants to do this poll."""
    action: str                        # "enter", "close", "none"
    direction: Optional[str] = None     # "LONG" / "SHORT" for enter
    entry: Optional[float] = None       # reference entry price
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    reason: str = ""                    # human-readable note for logs/skips
    day_committed: bool = False         # strategy used its attempt for the day


# --- registry ---------------------------------------------------------------
_REGISTRY: Dict[str, type] = {}


def register(name: str):
    def deco(cls):
        _REGISTRY[name] = cls
        cls.strategy_type = name
        return cls
    return deco


def get_strategy(name: str):
    if name not in _REGISTRY:
        raise KeyError(f"Unknown strategy_type '{name}'. "
                       f"Registered: {list(_REGISTRY)}")
    return _REGISTRY[name]


def available() -> List[str]:
    return list(_REGISTRY)


# --- base -------------------------------------------------------------------
class Strategy:
    """
    Base class. Subclasses implement evaluate().

    State model: the runner owns persistence. It passes a mutable `state` dict
    into evaluate() each poll; the strategy reads/writes it freely. The runner
    saves it to disk. This keeps the strategy stateless on disk but stateful
    within a trading day.
    """
    strategy_type = "base"

    # Declares the tunable params for this strategy so the dashboard can build
    # an add/edit form automatically. Each entry: (key, label, type, default).
    # type is one of: float, int, bool, str. Runner-level fields (risk, account,
    # instrument, kill switches) are NOT here; they're universal, added by the UI.
    param_schema = []

    def __init__(self, params: Dict[str, Any]):
        self.p = params

    def evaluate(self, candles: List, now_ny, state: Dict[str, Any]) -> Intent:
        raise NotImplementedError
