"""External data, attached to price bars by AVAILABILITY, never by observation.

WHY THIS MODULE EXISTS
1,132 hypotheses built from price bars have failed. The research points at
information that never appears in a candle: positioning, funding, open
interest, flows. Every one of those datasets carries the same trap, and it is
the most dangerous thing in the whole roadmap:

    A value is OBSERVED at one time and becomes AVAILABLE at a later one.

The CFTC Commitments of Traders report records positions as of a Tuesday and
publishes them on the Friday. A funding rate is known at settlement, not before.
Join a feature to price by its observation time and the strategy trades on
information it could not have had. Because positioning genuinely responds to
price, the value often encodes the very returns between observation and
publication, so the leak does not look like a bug. It looks like a superb edge.

THE RULE THIS MODULE ENFORCES
A value may be used on bar i only once it was available before bar i's
DECISION time. The engine decides on a bar's close and fills on the next bar's
open (engine.simulate), so decision time is `time[i] + bar length`, and Oanda
candle timestamps are the bar's OPEN.

    usable on bar i  <=>  avail_time + latency  <  time[i] + bar_length

Strict inequality, deliberately: a value published at the exact instant of the
decision could not have been acted on.

There is NO default from observation time to availability time. A series
without an availability column is refused. If a source only provides
observation times, the caller must state the publication lag explicitly, which
puts the assumption where it can be seen and reviewed.

WHAT THIS MODULE CANNOT DO
It cannot know whether a supplied availability timestamp is TRUE. If a vendor
labels a Friday release as available on the Tuesday, attach() will faithfully
use it on the Tuesday. `leak_check()` exists for exactly that case: it adds
latency and watches whether the apparent edge collapses, which is the
signature of a timestamp that is earlier than reality.

ALSO ENFORCED
Feature names must be valid Python identifiers. engine.FastFrame builds its
rows with `namedtuple(..., rename=True)`, which SILENTLY renames an invalid
column such as "cot-net" to "_0". A strategy reading `row.cot_net` would then
see nothing, with no error. Refused here instead.

Built 3 October 2026, Phase 1 of docs/ROADMAP.md.
"""
from __future__ import annotations

import keyword

import numpy as np
import pandas as pd


def bar_length(frame: pd.DataFrame) -> pd.Timedelta:
    """The frame's bar spacing. The MODE of consecutive time differences, so
    weekend and holiday gaps do not distort it."""
    d = frame["time"].diff().dropna()
    if d.empty:
        raise ValueError("cannot infer bar length from fewer than two bars")
    return d.mode().iloc[0]


def _check_name(name: str, frame: pd.DataFrame) -> None:
    if not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError(
            f"feature name {name!r} is not a valid Python identifier. "
            f"engine.FastFrame would silently rename it and the strategy would "
            f"read nothing. Use letters, digits and underscores only.")
    for col in (name, f"{name}_age_h"):
        if col in frame.columns:
            raise ValueError(f"column {col!r} already exists; refusing to overwrite it")


def attach(frame: pd.DataFrame, feat: pd.DataFrame, name: str, *,
           value_col: str = "value", avail_col: str = "avail_time",
           latency: pd.Timedelta = pd.Timedelta(0),
           bar: pd.Timedelta | None = None,
           max_age: pd.Timedelta | None = None) -> pd.DataFrame:
    """Return a copy of `frame` with `name` and `name_age_h` columns added.

    frame      price bars with a tz-aware UTC `time` column (bar OPEN times)
    feat       the external series; must carry `avail_col` and `value_col`
    latency    extra delay added to every availability time, for pipeline lag
               or for leak_check()
    bar        bar length; inferred from `frame` if omitted
    max_age    values older than this at decision time become NaN, so a stale
               release is not mistaken for current information

    `name_age_h` is hours between a value becoming usable and the decision
    that uses it, so a strategy can see how stale its information is.
    """
    _check_name(name, frame)
    if avail_col not in feat.columns:
        raise ValueError(
            f"feature series has no {avail_col!r} column. Observation time is NOT "
            f"availability time. Add an availability column, or derive one from "
            f"the observation time plus the source's documented publication lag, "
            f"explicitly, so the assumption is visible.")
    if value_col not in feat.columns:
        raise ValueError(f"feature series has no {value_col!r} column")
    for label, s in (("frame['time']", frame["time"]), (f"feat[{avail_col!r}]", feat[avail_col])):
        if not pd.api.types.is_datetime64_any_dtype(s) or s.dt.tz is None:
            raise ValueError(f"{label} must be a tz-aware datetime column (UTC)")

    bar = bar if bar is not None else bar_length(frame)
    # Both keys are forced to the SAME resolution. Parquet price frames load as
    # datetime64[us, UTC] while most feature sources arrive as [ns, UTC], and
    # merge_asof refuses to join mismatched units. Found by the first fixture.
    _NS = "datetime64[ns, UTC]"
    right = feat[[avail_col, value_col]].dropna().copy()
    right["_eff"] = right[avail_col].dt.tz_convert("UTC").astype(_NS) + latency
    if right["_eff"].duplicated().any():
        raise ValueError(
            "two values share the same availability instant, so which one a bar "
            "sees would depend on sort order. De-duplicate the source first.")
    right = right.sort_values("_eff")[["_eff", value_col]]

    left = pd.DataFrame({
        "_i": np.arange(len(frame)),
        "_decide": frame["time"].dt.tz_convert("UTC").astype(_NS) + bar,
    })
    m = pd.merge_asof(left.sort_values("_decide"), right,
                      left_on="_decide", right_on="_eff",
                      direction="backward", allow_exact_matches=False)
    m = m.sort_values("_i")

    out = frame.copy()
    vals = m[value_col].to_numpy(dtype=float)
    age = (m["_decide"] - m["_eff"]).dt.total_seconds().to_numpy() / 3600.0
    if max_age is not None:
        stale = age > max_age.total_seconds() / 3600.0
        vals = np.where(stale, np.nan, vals)
    out[name] = vals
    out[f"{name}_age_h"] = age
    return out


def _ic(x: pd.Series, y: pd.Series) -> tuple[float, int]:
    """Spearman rank correlation and the number of pairs it used."""
    ok = x.notna() & y.notna() & np.isfinite(x) & np.isfinite(y)
    n = int(ok.sum())
    if n < 30:
        return np.nan, n
    return float(x[ok].rank().corr(y[ok].rank())), n


def leak_check(frame: pd.DataFrame, feat: pd.DataFrame, *,
               value_col: str = "value", avail_col: str = "avail_time",
               horizon: int = 1, multiples=(0.0, 0.25, 0.5, 1.0, 2.0),
               cliff: float = 0.25, min_ic: float = 0.02) -> dict:
    """Does the apparent edge vanish the moment the data is delayed?

    attach() trusts the availability timestamps it is given. This checks them.
    The feature is re-attached with extra latency in multiples of its own
    release interval, and its rank correlation (IC) with the forward return is
    measured each time.

      A REAL edge decays GRADUALLY: the information is still informative a
        little later, because whatever it measures persists.
      A TIMESTAMP LEAK collapses ABRUPTLY: once the added latency exceeds how
        early the timestamp really was, the stolen information is gone.

    Flags when the AVERAGE IC across delays of half an interval or more falls
    below `cliff` of the undelayed IC, provided the undelayed IC clears BOTH
    `min_ic` and three standard errors.

    REVISED 3 October 2026, before any real data, after a COT fixture exposed a
    flaw. The first version compared IC at exactly one interval of delay. That
    was calibrated on next-bar returns, where IC is precise. At a WEEKLY horizon,
    overlapping week-long returns leave only ~n/horizon independent observations
    and the IC carries a noise floor near +/-0.04. A planted leak collapsed from
    0.146 to 0.049 within 1.75 days, an unmistakable signature, but the single
    one-interval point happened to read 0.053, giving a ratio of 0.36 against a
    0.25 threshold, and it was NOT flagged. Averaging the later delays cuts that
    noise by roughly sqrt(3). The threshold itself is unchanged.

    LIMITATION, stated rather than hidden: a genuinely fast-decaying signal
    looks the same as a leak to this test. It is a warning to go and check the
    source's publication schedule, not a verdict. Every dataset in the roadmap
    (weekly positioning, multi-hour funding) is slow relative to the bars it is
    attached to, which is the case this check is built for.
    """
    rel = feat[avail_col].sort_values().diff().dropna()
    interval = rel.median() if not rel.empty else pd.Timedelta(0)
    if interval <= pd.Timedelta(0):
        raise ValueError("cannot infer the feature's release interval")
    c = frame["mc"].astype(float)
    fwd = np.log(c.shift(-horizon) / c)

    rows = []
    for m_ in multiples:
        f = attach(frame, feat, "_lk", value_col=value_col, avail_col=avail_col,
                   latency=interval * m_)
        ic, n = _ic(f["_lk"], fwd)
        rows.append({"delay_x_interval": m_, "latency": interval * m_, "ic": ic, "n": n})

    ic0 = rows[0]["ic"]
    at1 = next((r["ic"] for r in rows if r["delay_x_interval"] == 1.0), np.nan)
    late = [r["ic"] for r in rows if r["delay_x_interval"] >= 0.5 and np.isfinite(r["ic"])]
    ic_late = float(np.mean(late)) if late else np.nan
    ratio = (ic_late / ic0) if (np.isfinite(ic0) and abs(ic0) > 0 and np.isfinite(ic_late)) else np.nan
    # Noise floor from the EFFECTIVE sample: overlapping horizon-bar returns are
    # not independent, so n bars carry roughly n / horizon observations.
    n_eff = max(rows[0]["n"] / max(horizon, 1), 1.0)
    se = 1.0 / np.sqrt(n_eff)
    floor = max(min_ic, 3.0 * se)
    suspect = bool(np.isfinite(ic0) and abs(ic0) >= floor
                   and np.isfinite(ratio) and ratio < cliff)
    return {"release_interval": interval, "rows": rows, "ic0": ic0,
            "ic_at_one_interval": at1, "ic_late_mean": ic_late, "ratio": ratio,
            "ic_se": se, "floor": floor, "suspect_leak": suspect}
