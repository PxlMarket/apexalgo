"""Synthetic markets for the funding rule's tests and its gate calibration.

Funding follows a persistent AR(1); its trailing z (the screen's own function)
drives each interval's drift by -beta x sigma x z, so beta = 0 is pure noise.
Settlement stamps carry 0-47 ms jitter like the real archive. Volatility should
be set to the REAL hourly figure (BTC 0.0074, ETH 0.0093, measured from prices
alone): a calmer fixture is what hid the first gate set's lack of power.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import pandas as pd

from funding_rule import schedule
from funding_screen import trailing_z

T = pd.date_range("2020-01-01", "2023-12-31 23:00", freq="h", tz="UTC")
S0 = pd.date_range("2020-01-01", "2023-12-31 16:00", freq="8h", tz="UTC")


def market(sigma: float, beta: float, seed: int):
    """(prices, funding, ic): ic is the 8-hour rank IC, the screen's own measure."""
    g = np.random.default_rng(seed)
    K, N = len(S0), len(T)
    S = S0 + pd.to_timedelta(g.integers(0, 48, K), unit="ms")
    x = np.zeros(K)
    for k in range(1, K):
        x[k] = 0.97 * x[k - 1] + g.normal()
    fu = pd.DataFrame({"avail_time": S, "rate": 1e-4 + 5e-5 * x / x.std()})
    z = np.nan_to_num(trailing_z(fu))
    fill = schedule(pd.DataFrame({"time": T, "mc": 1.0}), fu)["fill"]
    zh = np.zeros(N)
    for k in range(K - 1):
        zh[fill[k]:fill[k + 1]] = z[k]
    px = 30000 * np.exp(np.cumsum(-beta * sigma * zh + g.normal(0, sigma, N)))
    a, b = fill[:-1], fill[1:]
    ok = (b < N) & (z[:-1] != 0)
    ic = pd.Series(z[:-1][ok]).rank().corr(pd.Series(np.log(px[b[ok]] / px[a[ok]])).rank())
    return pd.DataFrame({"time": T, "mc": px}), fu, float(ic)
