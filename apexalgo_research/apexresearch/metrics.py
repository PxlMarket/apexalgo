"""Metrics, and the corrections that stop mass testing from manufacturing edges.

The whole reason this module exists: if you test 9,000 strategies with a filter
that lets 5% of noise through, you get ~450 "survivors" from pure luck. Anything
that doesn't account for the number of trials is measuring luck.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats as _st


# --------------------------------------------------------------------------
# Basic trade stats. Read off the trades, never derived from other metrics.
# --------------------------------------------------------------------------
def stats_row(trades: pd.DataFrame, baseline: float = 10000.0,
              pnl_col: str = "pnl") -> dict | None:
    if trades is None or trades.empty:
        return None
    pnl = trades[pnl_col].astype(float)
    eq = baseline + pnl.cumsum()
    peak = eq.cummax()
    dd = ((peak - eq) / peak * 100).max()
    # R-multiple drawdown: baseline-independent, comparable across configs.
    # Percent-of-equity drawdown on a POOLED curve is meaningless because the
    # pooled baseline is an arbitrary number, and it can exceed 100%.
    avg_risk = abs(pnl[pnl <= 0].mean()) if (pnl <= 0).any() else 1.0
    dd_abs = (peak - eq).max()
    dd_r = dd_abs / avg_risk if avg_risk > 0 else 999.0

    wins = pnl[pnl > 0]
    losses = pnl[pnl <= 0]
    gross_w = wins.sum()
    gross_l = abs(losses.sum())
    pf = (gross_w / gross_l) if gross_l > 0 else float("inf")

    # longest losing streak, read not derived
    streak = best = 0
    for v in pnl:
        if v <= 0:
            streak += 1
            best = max(best, streak)
        else:
            streak = 0

    return {
        "trades": int(len(pnl)),
        "win_rate": round(len(wins) / len(pnl) * 100, 1),
        "pnl": round(float(pnl.sum()), 2),
        "ret_pct": round(float(pnl.sum()) / baseline * 100, 1),
        "pf": round(float(pf), 3) if np.isfinite(pf) else float("inf"),
        "max_dd": round(float(dd), 1),
        "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "max_loss_streak": int(best),
        "expectancy": round(float(pnl.mean()), 2),
        "avg_dur_h": round(float(trades["duration_h"].mean()), 1) if "duration_h" in trades else None,
        "sharpe": round(sharpe_per_trade(pnl.values), 3),
        "max_dd_r": round(float(dd_r), 1),
        "dd_abs": round(float(dd_abs), 2),
    }


def sharpe_per_trade(pnl: np.ndarray, periods_per_year: float | None = None) -> float:
    """Sharpe on the trade return series. If periods_per_year is given it is
    annualised, otherwise it is per-trade (which is what we compare across
    strategies with different trade frequencies, so keep it consistent)."""
    pnl = np.asarray(pnl, dtype=float)
    if len(pnl) < 2 or pnl.std(ddof=1) == 0:
        return 0.0
    s = pnl.mean() / pnl.std(ddof=1)
    if periods_per_year:
        s *= np.sqrt(periods_per_year)
    return float(s)


# --------------------------------------------------------------------------
# Multiple testing
# --------------------------------------------------------------------------
def deflated_sharpe(pnl: np.ndarray, n_trials: int,
                    trial_sharpes: np.ndarray | None = None,
                    cluster=None) -> dict:
    """Bailey & Lopez de Prado's Deflated Sharpe Ratio.

    Answers: given that I tried n_trials strategies, and given this one's
    skew and kurtosis, what is the probability its true Sharpe is above zero?

    trial_sharpes: the Sharpes of all trials in the batch, used to estimate the
    variance of the trial distribution. Falls back to a conservative default.

    cluster: PASS THIS WHENEVER THE TRADES ARE POOLED ACROSS INSTRUMENTS.

    Both terms of this test scale with the number of observations, and both
    move in the PERMISSIVE direction if that number is inflated. The noise bar
    sr0 scales with sqrt(v) where v defaults to 1/n, so four correlated trades
    per morning halve the bar. The z-score scales with sqrt(n-1), so the same
    inflation doubles it. Measured on a 1000-day x 4-instrument fixture: bar
    0.0531 vs 0.1063, dsr 1.0 vs 0.83 on an identical Sharpe. That is the
    difference between a pass and a fail at gate 9.

    This is the same correction already applied to pval_from_trades. It was
    missing here and in bootstrap_pf. Found 13 September 2026.

    Returns dict with expected_max_sharpe (the bar luck alone would clear),
    dsr (probability true SR > 0), and pass_ (dsr > 0.95).
    """
    pnl = np.asarray(pnl, dtype=float)
    if cluster is not None:
        pnl = cluster_sum(pnl, cluster)
    n = len(pnl)
    out = {"sharpe": 0.0, "expected_max_sharpe": float("nan"), "dsr": 0.0,
           "n_trials": int(n_trials), "n_obs": int(n),
           "clustered": cluster is not None}
    if n < 10 or pnl.std(ddof=1) == 0:
        return out

    sr = pnl.mean() / pnl.std(ddof=1)
    g3 = float(_st.skew(pnl))
    g4 = float(_st.kurtosis(pnl, fisher=False))
    out["sharpe"] = round(float(sr), 4)
    out["skew"] = round(g3, 3)
    out["kurtosis"] = round(g4, 3)

    # variance of the trial Sharpe distribution
    if trial_sharpes is not None and len(trial_sharpes) > 2:
        v = float(np.var(np.asarray(trial_sharpes, dtype=float), ddof=1))
    else:
        v = 1.0 / n          # conservative: SR of a zero-edge strategy ~ N(0, 1/n)
    if v <= 0:
        v = 1.0 / n

    # expected maximum Sharpe across n_trials draws from N(0, v)
    N = max(int(n_trials), 2)
    e = np.euler_gamma
    z1 = _st.norm.ppf(1 - 1.0 / N)
    z2 = _st.norm.ppf(1 - 1.0 / (N * np.e))
    sr0 = np.sqrt(v) * ((1 - e) * z1 + e * z2)
    out["expected_max_sharpe"] = round(float(sr0), 4)

    denom = 1 - g3 * sr + (g4 - 1) / 4.0 * sr ** 2
    if denom <= 0:
        return out
    z = (sr - sr0) * np.sqrt(n - 1) / np.sqrt(denom)
    out["dsr"] = round(float(_st.norm.cdf(z)), 4)
    out["pass_"] = bool(out["dsr"] > 0.95)
    return out


def benjamini_hochberg(pvals: np.ndarray, q: float = 0.10) -> np.ndarray:
    """Returns a boolean mask of which hypotheses are rejected controlling FDR at q.

    FDR, not FWER: we accept that ~q of our survivors are false, which is the
    right trade when hunting for a handful of real edges among thousands of tests.
    """
    p = np.asarray(pvals, dtype=float)
    n = len(p)
    if n == 0:
        return np.zeros(0, dtype=bool)
    order = np.argsort(p)
    ranked = p[order]
    thresh = q * (np.arange(1, n + 1) / n)
    below = ranked <= thresh
    keep = np.zeros(n, dtype=bool)
    if below.any():
        cut = np.max(np.flatnonzero(below))
        keep[order[:cut + 1]] = True
    return keep


def _cluster_key(cluster) -> pd.Series:
    """Normalise a cluster label into something groupby can use. Datetime-like
    labels are floored to the DATE, which is the cluster that matters: trades
    fired by the same session open on several instruments."""
    key = pd.Series(cluster).reset_index(drop=True)
    if pd.api.types.is_datetime64_any_dtype(key):
        key = pd.to_datetime(key).dt.date
    return key


def cluster_sum(pnl: np.ndarray, cluster) -> np.ndarray:
    """Per-cluster PnL totals. One observation per day instead of one per trade."""
    pnl = np.asarray(pnl, dtype=float)
    return pd.Series(pnl).groupby(_cluster_key(cluster).values).sum().values


def cluster_blocks(pnl: np.ndarray, cluster) -> list:
    """The trades of each cluster, kept together. For block resampling."""
    pnl = np.asarray(pnl, dtype=float)
    return [v.values for _, v in pd.Series(pnl).groupby(_cluster_key(cluster).values)]


def pval_from_trades(pnl: np.ndarray, cluster=None) -> float:
    """One-sided p-value that mean PnL > 0. t-test, no distributional heroics.

    CLUSTER BY DAY WHENEVER THE TRADES ARE POOLED ACROSS INSTRUMENTS.

    A t-test assumes independent observations. Four US indices firing off the
    same 09:30 open are not four observations; they are one morning, and they
    win or lose together. Treating them as independent inflates the effective
    sample size by roughly the number of correlated instruments, shrinks the
    p-value by about sqrt(that), and every downstream correction inherits it.
    The whole point of the FDR gate is defeated if the p-values going into it
    are too small to begin with.

    Passing `cluster` (a per-trade day, timestamp or instrument-group label)
    aggregates PnL within each cluster first and runs the test on the cluster
    totals. That is the standard cluster-robust fix, and it is deliberately the
    conservative direction: it can only make a result harder to believe.

    `cluster` accepts anything pandas can group on. `close_time` is the usual
    argument; it is floored to the date automatically.
    """
    pnl = np.asarray(pnl, dtype=float)
    if cluster is not None:
        # is_datetime64_any_dtype handles tz-aware columns; np.issubdtype does
        # not and raises on datetime64[us, UTC]. See _cluster_key.
        pnl = cluster_sum(pnl, cluster)
    if len(pnl) < 3 or pnl.std(ddof=1) == 0:
        return 1.0
    t = pnl.mean() / (pnl.std(ddof=1) / np.sqrt(len(pnl)))
    return float(1 - _st.t.cdf(t, df=len(pnl) - 1))


def effective_sample(trades, cluster_col: str = "close_time") -> dict:
    """How much of the nominal sample is real once same-day trades are pooled.

    Reported so the inflation is visible rather than assumed. A ratio near 1
    means the trades really are spread out; near 0.25 on a four-instrument pool
    means every signal fires on all four at once and you have a quarter of the
    sample you thought you had.
    """
    if trades is None or len(trades) == 0 or cluster_col not in trades:
        return {"n_trades": 0, "n_clusters": 0, "eff_ratio": 0.0}
    n = len(trades)
    k = int(pd.to_datetime(trades[cluster_col]).dt.date.nunique())
    return {"n_trades": n, "n_clusters": k,
            "eff_ratio": round(k / n, 3) if n else 0.0}


# --------------------------------------------------------------------------
# Robustness
# --------------------------------------------------------------------------
def concentration(pnl: np.ndarray) -> dict:
    """How much of the gross profit rests on a handful of trades.

    The iid bootstrap does NOT catch this. Resampling with replacement keeps the
    same proportion of big winners in every draw, so a series carried by 8 giant
    trades out of 248 bootstraps to a healthy PF. Concentration has to be
    measured directly.

    Note that some concentration is by DESIGN: a 10R-target strategy is supposed
    to have few large winners. So this is reported alongside n_winners rather
    than used as a standalone kill switch. Few winners AND high concentration is
    the dangerous combination, because then PF is an estimate built on almost no
    observations.
    """
    pnl = np.asarray(pnl, dtype=float)
    wins = pnl[pnl > 0]
    gross = wins.sum()
    if len(pnl) == 0 or gross <= 0:
        return {"n_winners": int(len(wins)), "top1_share": 1.0, "top5pct_share": 1.0,
                "pf_ex_top5pct": 0.0}
    losses = abs(pnl[pnl <= 0].sum())
    k = max(1, int(np.ceil(0.05 * len(pnl))))
    top = np.sort(wins)[::-1][:k]
    rest = gross - top.sum()
    return {
        "n_winners": int(len(wins)),
        "top1_share": round(float(wins.max() / gross), 3),
        "top5pct_share": round(float(top.sum() / gross), 3),
        "pf_ex_top5pct": round(float(rest / losses), 3) if losses > 0 else float("inf"),
    }


def _pf_dd(samp: np.ndarray) -> tuple[float, float]:
    """PF and max drawdown % of one resampled equity path."""
    gw = samp[samp > 0].sum()
    gl = abs(samp[samp <= 0].sum())
    pf = (gw / gl) if gl > 0 else np.inf
    eq = 10000.0 + np.cumsum(samp)
    peak = np.maximum.accumulate(eq)
    dd = ((peak - eq) / peak * 100).max()
    return float(pf), float(dd)


def bootstrap_pf(pnl: np.ndarray, n: int = 500, seed: int = 0,
                 pct: float = 5.0, cluster=None) -> dict:
    """Resample trades with replacement. Kills strategies carried by a lucky
    sequence: if the 5th percentile PF is under 1.0, the result is not robust
    to the order and selection of trades that happened to occur.

    cluster: PASS THIS WHENEVER THE TRADES ARE POOLED ACROSS INSTRUMENTS.
    Resampling individual trades iid breaks the same-morning correlation and
    understates the spread, so the 5th percentile comes out too high and the
    gate is too easy. With a cluster label the resampling is by DAY BLOCK: whole
    days are drawn with replacement and their trades stay together. Measured on
    a 1000-day x 4-instrument fixture: pf_p05 0.921 iid vs 0.870 blocked.

    Same correction as pval_from_trades and deflated_sharpe. Found 13 Sep 2026.
    """
    pnl = np.asarray(pnl, dtype=float)
    if len(pnl) < 10:
        return {"pf_p05": 0.0, "pf_median": 0.0, "dd_p95": 100.0, "n_boot": 0,
                "n_blocks": None}
    rng = np.random.default_rng(seed)
    pf = np.empty(n)
    dd = np.empty(n)
    n_blocks = None
    if cluster is not None:
        blocks = cluster_blocks(pnl, cluster)
        n_blocks = len(blocks)
        if n_blocks < 5:
            return {"pf_p05": 0.0, "pf_median": 0.0, "dd_p95": 100.0,
                    "n_boot": 0, "n_blocks": n_blocks}
        bidx = rng.integers(0, n_blocks, size=(n, n_blocks))
        for k in range(n):
            pf[k], dd[k] = _pf_dd(np.concatenate([blocks[j] for j in bidx[k]]))
    else:
        idx = rng.integers(0, len(pnl), size=(n, len(pnl)))
        for k in range(n):
            pf[k], dd[k] = _pf_dd(pnl[idx[k]])
    finite = pf[np.isfinite(pf)]
    if len(finite) == 0:
        finite = np.array([np.inf])
    return {
        "pf_p05": round(float(np.percentile(finite, pct)), 3),
        "pf_median": round(float(np.percentile(finite, 50)), 3),
        "dd_p95": round(float(np.percentile(dd, 95)), 1),
        "n_boot": int(n),
        "n_blocks": n_blocks,
    }


def monte_carlo_dd_p95(pnl: np.ndarray, n: int = 500, seed: int = 0) -> float:
    """Shuffle trade ORDER (not selection). Answers 'how bad could the ride have
    been if the same trades had arrived in a different sequence'."""
    pnl = np.asarray(pnl, dtype=float)
    if len(pnl) < 5:
        return 100.0
    rng = np.random.default_rng(seed)
    out = np.empty(n)
    for k in range(n):
        s = rng.permutation(pnl)
        eq = 10000.0 + np.cumsum(s)
        peak = np.maximum.accumulate(eq)
        out[k] = ((peak - eq) / peak * 100).max()
    return round(float(np.percentile(out, 95)), 1)


def concurrent_exposure(trades, risk_per_trade: float) -> dict:
    """How much risk is open at once when correlated instruments fire together.

    Pooled drawdown already captures the SIZE of correlated losses: summing is
    summing, and under flat risk the order within a day does not matter. What it
    does not capture is that four instruments each risking 1R on the same
    morning is a 4R position, and the account has to carry that margin and
    survive that day.

    Returns the worst aggregated day in R, and how many instruments were
    typically live together. This is reported, not gated: the right response is
    usually to size for the concurrency, not to discard the strategy.
    """
    import numpy as np
    import pandas as pd
    if trades is None or len(trades) == 0 or risk_per_trade <= 0:
        return {"worst_day_r": 0.0, "max_concurrent": 0, "mean_concurrent": 0.0}
    t = trades.copy()
    day = pd.to_datetime(t["close_time"]).dt.date
    by_day = t.groupby(day)["pnl"].agg(["sum", "count"])
    worst = float(by_day["sum"].min())
    return {
        "worst_day_r": round(worst / risk_per_trade, 2),
        "worst_trade_r": round(float(t["pnl"].min()) / risk_per_trade, 2),
        "max_concurrent": int(by_day["count"].max()),
        "mean_concurrent": round(float(by_day["count"].mean()), 2),
    }
