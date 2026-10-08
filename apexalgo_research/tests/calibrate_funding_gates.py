"""Reproduce the Step 3 gate calibration recorded in docs/FUNDING_PREREG.md.

Why the first gate set was replaced before any real return was computed: it
could not detect a planted edge even six times the screen's size. This runs the
exact synthetic markets behind that decision, at the REAL hourly volatility
(BTC 0.0074, ETH 0.0093, measured from prices alone), with fixed seeds.

  first  = PF >= 1.25, max DD <= 25%, >= 100 trades, PF@12bp > 1
  revised = PF >= 1.25, >= 30 trades, PF@12bp > 1   (DD reported only)

Slow: each market is a full four-year hourly simulation, run twice. Run one
block at a time if needed:

  python tests/calibrate_funding_gates.py first_edge
  python tests/calibrate_funding_gates.py revised_null
  python tests/calibrate_funding_gates.py revised_power
  python tests/calibrate_funding_gates.py first_null
"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np

from funding_fixtures import market
from funding_rule import evaluate

BTC, ETH = 0.0074, 0.0093


def first(x):
    m, ms = x["m"], x["stress"]
    return m["pf"] >= 1.25 and m["max_dd"] <= 0.25 and m["trades"] >= 100 and ms["pf"] > 1.0


def revised(x):
    m, ms = x["m"], x["stress"]
    return m["pf"] >= 1.25 and m["trades"] >= 30 and ms["pf"] > 1.0


BLOCKS = {
    #  name           sigma  beta  seeds                 judged by
    "first_edge":    [(BTC, 0.08, range(500, 508), first)],
    "first_null":    [(BTC, 0.0, range(900, 914), first), (ETH, 0.0, range(1700, 1714), first)],
    "revised_null":  [(BTC, 0.0, range(900, 914), revised), (ETH, 0.0, range(1700, 1714), revised)],
    "revised_power": [(BTC, 0.01, range(900, 914), revised), (ETH, 0.01, range(1700, 1714), revised)],
}

names = sys.argv[1:] or list(BLOCKS)
for name in names:
    for sigma, beta, seeds, rule in BLOCKS[name]:
        out = []
        for s in seeds:
            fr, fu, ic = market(sigma, beta, s)
            out.append((ic, evaluate(fr, fu, "c")))
        print(f"{name:<14} sigma {sigma}  beta {beta:<5} IC median {np.median([o[0] for o in out]):+.3f}  "
              f"PF median {np.median([o[1]['m']['pf'] for o in out]):6.2f}  "
              f"DD median {np.median([o[1]['m']['max_dd'] for o in out]):4.0%}  "
              f"trades median {np.median([o[1]['m']['trades'] for o in out]):3.0f}  "
              f"PASS {sum(rule(o[1]) for o in out)}/{len(out)}", flush=True)
