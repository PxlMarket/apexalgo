"""The validation funnel.

Gates run in order and are CHEAP FIRST, so most configs die before anything
expensive runs. Every config's result is recorded whether it passes or fails:
the denominator is what keeps this honest. A funnel that only stores survivors
is a fishing report.

Gate order:
  0  costs_measured    are the execution costs measured or guessed
  1  min_trades        statistical floor
  1b concentration     is PF an estimate or a handful of lucky trades
  2  sizeability       does it trade at the real account size and min_units
  3  profit_factor     >= 1.25 on train+validation
  4  max_drawdown      <= 25%
  5  walk_forward      >= 4/6 windows profitable, params fixed
  6  consistency       out-of-sample PF >= 0.6 x in-sample PF
  7  sensitivity       survives neighbouring parameters
  8  bootstrap         5th pct PF > 1.0 over 500 resamples
  9  deflated_sharpe   beats the best-of-N-trials noise bar
 10  fdr               Benjamini-Hochberg across the whole batch
 11  holdout           MANUAL. Not automated. Never in a loop.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import strategies as S
from .engine import simulate, config_hash, SizingSpec
from .metrics import (stats_row, sharpe_per_trade, deflated_sharpe, bootstrap_pf,
                      concurrent_exposure, effective_sample,
                      benjamini_hochberg, pval_from_trades, monte_carlo_dd_p95,
                      concentration)


@dataclass
class Gates:
    min_trades: int = 100
    min_winners: int = 30          # PF built on fewer winners is not an estimate
    max_top1_share: float = 0.25   # no single trade may be >25% of gross profit
    min_pf: float = 1.25
    max_dd_r: float = 40.0   # peak-to-trough in units of risk-per-trade
    wf_windows: int = 6
    wf_min_pass: int = 4
    consistency: float = 0.6
    sens_tolerance: float = 0.25      # neighbour PF may fall at most 25%
    sens_min_pass: float = 0.6        # and 60% of neighbours must stay above 1.0
    boot_n: int = 500
    boot_pf_p05: float = 1.0
    dsr_min: float = 0.95
    fdr_q: float = 0.10
    min_trades_per_instrument: int = 10
    require_measured_costs: bool = True   # see gate_costs_measured


GATE_ORDER = ["costs_measured", "min_trades", "concentration", "sizeability",
              "profit_factor", "max_drawdown",
              "walk_forward", "consistency", "sensitivity", "bootstrap",
              "deflated_sharpe", "fdr"]


# --------------------------------------------------------------------------
# Pooled evaluation
# --------------------------------------------------------------------------
def run_pooled(cfg: dict, frames: dict, specs: dict, sizing: SizingSpec,
               baseline: float) -> tuple[pd.DataFrame, dict]:
    """Run one config across every instrument in its family, pool the trades.

    Pooling is the point of the deep design: a config judged on 4 instruments x
    9 years produces thousands of trades, which is what makes it possible to
    tell an edge from luck once you have run a thousand trials.

    Sizing is applied per instrument on a per-instrument equity so one
    instrument's run does not compound into another's.
    """
    from .data import FAMILIES
    parts, per_inst = [], {}
    strat = S.build(cfg)
    fam_keys = [(i, cfg["gran"]) for i in FAMILIES[cfg["family"]]
                if (i, cfg["gran"]) in frames]
    for inst, gran in fam_keys:
        d = frames[(inst, gran)]
        spec, est = specs[inst]
        tr = simulate(d, strat, cfg["params"], spec, sizing,
                      baseline_equity=baseline, detailed=True)
        if tr.empty:
            per_inst[inst] = 0
            continue
        tr = tr.copy()
        tr["instrument"] = inst
        tr["costs_estimated"] = est
        per_inst[inst] = len(tr)
        parts.append(tr)
    if not parts:
        return pd.DataFrame(), {"per_instrument": per_inst, "n_instruments": 0}
    pooled = pd.concat(parts).sort_values("close_time").reset_index(drop=True)
    meta = {
        "per_instrument": per_inst,
        "n_instruments": int(sum(1 for v in per_inst.values() if v > 0)),
        "costs_estimated": bool(pooled["costs_estimated"].any()),
    }
    return pooled, meta


# --------------------------------------------------------------------------
# Individual gates
# --------------------------------------------------------------------------
def gate_costs_measured(res, g):
    """Are the execution costs MEASURED, or guessed?

    STOP_SLIPPAGE and FIN_PER_UNIT_NIGHT are measured for five instruments:
    NAS100, SPX500, US30, US2000, XAU. Everything else falls back to
    estimate_slippage() at 1.5x the median spread and a flat ~6%/yr carry. Those
    are crude by design and the design was to FLAG them, not to gate on them.

    Flagging is not enough. A survivor priced off a guessed spread is not
    evidence about the market, it is evidence about the guess, and the flag is a
    bracket in a print statement that nobody reads three months later. This
    gate refuses the config instead.

    The cost: DE30 and JP225 are the natural independent test of the ORB idea
    and this defers them. Measure their spread and overnight financing from real
    candles, add them to STOP_SLIPPAGE and FIN_PER_UNIT_NIGHT, then test them.
    Added 13 September 2026.
    """
    est = bool(res["meta"].get("costs_estimated", False))
    if not g.require_measured_costs:
        return True, {"costs_estimated": est, "enforced": False}
    return (not est), {"costs_estimated": est, "enforced": True}


def gate_min_trades(res, g):
    return res["stats"]["trades"] >= g.min_trades, {}


def gate_concentration(res, g):
    """Is the profit factor an estimate, or three lucky trades wearing a suit?

    The bootstrap gate does NOT cover this: resampling with replacement keeps the
    same share of big winners in every draw. Measured directly instead.

    A high-R strategy is ALLOWED to be concentrated, because that is its design.
    What is not allowed is a PF resting on fewer than min_winners observations.
    """
    c = concentration(res["trades"]["pnl"].values) if not res["trades"].empty else \
        {"n_winners": 0, "top5pct_share": 1.0, "pf_ex_top5pct": 0.0, "top1_share": 1.0}
    ok = c["n_winners"] >= g.min_winners and c["top1_share"] <= g.max_top1_share
    return ok, c


def gate_sizeability(res, g):
    """Did it actually trade on more than one instrument, and often enough on
    each? A config carried entirely by one instrument is not a family edge, and
    a config that skipped most signals because size fell under min_units is not
    the strategy that was written."""
    per = res["meta"]["per_instrument"]
    live = [v for v in per.values() if v >= g.min_trades_per_instrument]
    ok = len(live) >= min(2, len(per))
    return ok, {"instruments_trading": len(live), "of": len(per)}


def gate_profit_factor(res, g):
    return res["stats"]["pf"] >= g.min_pf, {}


def gate_max_drawdown(res, g):
    return res["stats"]["max_dd_r"] <= g.max_dd_r, {"max_dd_r": res["stats"]["max_dd_r"]}


def gate_walk_forward(res, g, ctx):
    """Params are FIXED. This asks whether the edge is stable through time, not
    which params fit each window. Refitting per window is how you build a
    strategy that only exists in hindsight."""
    frames, specs, sizing, baseline = ctx["frames"], ctx["specs"], ctx["sizing"], ctx["baseline"]
    from .data import FAMILIES
    strat = S.build(res["cfg"])
    n = g.wf_windows
    wins = 0
    details = []
    pooled_windows = [[] for _ in range(n)]

    # WINDOWS ARE CALENDAR SPANS, NOT ROW COUNTS. `len(d) // (n+1)` cut each
    # instrument by its own bar count, so window w meant 2016 for NAS100 (2012
    # start) and 2018 for US2000 (2014 start), and pooling window w across the
    # family summed unrelated periods. Identical defect to the train/holdout
    # row-fraction split fixed on 12 Sep. Fixed 13 Sep 2026.
    fam = [(i, frames[(i, res["cfg"]["gran"])]) for i in FAMILIES[res["cfg"]["family"]]
           if (i, res["cfg"]["gran"]) in frames]
    if not fam:
        return False, {"wf_windows_positive": 0, "wf_pnl": [], "wf_edges": []}
    t0 = min(d.time.min() for _, d in fam)
    t1 = max(d.time.max() for _, d in fam)
    # n+1 equal spans over the pooled train+validation calendar; spans 1..n are
    # tested, span 0 is skipped, matching the original fit/test structure.
    edges = pd.date_range(t0, t1, periods=n + 2)
    for inst, d in fam:
        spec, _ = specs[inst]
        for w in range(n):
            lo, hi = edges[w + 1], edges[w + 2]
            seg = d[(d.time >= lo) & (d.time < hi)].reset_index(drop=True)
            if len(seg) < 50:
                continue
            tr = simulate(seg, strat, res["cfg"]["params"], spec, sizing,
                          baseline_equity=baseline, detailed=False)
            if not tr.empty:
                pooled_windows[w].append(tr["pnl"].values)
    for w, chunks in enumerate(pooled_windows):
        if not chunks:
            details.append(None)
            continue
        v = np.concatenate(chunks)
        tot = float(v.sum())
        details.append(round(tot, 2))
        if tot > 0:
            wins += 1
    return wins >= g.wf_min_pass, {
        "wf_windows_positive": wins, "wf_pnl": details,
        "wf_edges": [str(e.date()) for e in edges[1:]]}


def gate_consistency(res, g, ctx):
    """In-sample vs out-of-sample. Splits the train+validation range in half by
    time; the second half is data the config's default params were not chosen on.
    Feeds the IS/OOS scatter tile."""
    tr = res["trades"]
    if tr.empty:
        return False, {}
    mid = tr["close_time"].quantile(0.5)
    a, b = tr[tr.close_time <= mid], tr[tr.close_time > mid]
    if len(a) < 20 or len(b) < 20:
        return False, {}
    sa, sb = stats_row(a, baseline=ctx["baseline"]), stats_row(b, baseline=ctx["baseline"])
    ok = sb["pf"] >= g.consistency * sa["pf"] and sb["pf"] > 1.0
    return ok, {"is_pf": sa["pf"], "oos_pf": sb["pf"],
                "is_sharpe": sa["sharpe"], "oos_sharpe": sb["sharpe"]}


def gate_sensitivity(res, g, ctx):
    """Move one parameter at a time. An edge sitting on a knife edge is a
    coincidence. Neighbours are never allowed to REPLACE the config."""
    neigh = S.neighbours(res["cfg"])
    if not neigh:
        return True, {"neighbours": 0, "note": "no tunable params"}
    base_pf = res["stats"]["pf"]
    pfs = []
    for nc in neigh:
        tr, _ = run_pooled(nc, ctx["frames"], ctx["specs"], ctx["sizing"], ctx["baseline"])
        s = stats_row(tr, baseline=ctx["baseline"])
        pfs.append(s["pf"] if s else 0.0)
    pfs = np.array([p if np.isfinite(p) else 10.0 for p in pfs])
    frac_above_1 = float((pfs > 1.0).mean())
    # worst_drop <= 1.0 was VACUOUS: PF cannot go negative, so this ratio never
    # exceeds 1 and the condition was always true. sens_tolerance now actually
    # binds, which is the difference between a gate and a decoration.
    worst_drop = float((base_pf - pfs.min()) / base_pf) if base_pf > 0 else 1.0
    ok = frac_above_1 >= g.sens_min_pass and worst_drop <= g.sens_tolerance
    return ok, {"neighbours": len(neigh), "neighbour_pf_min": round(float(pfs.min()), 3),
                "neighbour_pf_median": round(float(np.median(pfs)), 3),
                "neighbour_frac_above_1": round(frac_above_1, 2),
                "worst_drop": round(worst_drop, 3),
                "sens_tolerance": g.sens_tolerance}


def gate_bootstrap(res, g):
    """CLUSTERED BY DAY. Whole days are resampled, their trades stay together.
    Resampling individual trades treats four indices firing on one 09:30 open as
    four independent draws, which understates the spread and makes the 5th
    percentile too high. Same correction as the p-value. Added 13 Sep 2026."""
    b = bootstrap_pf(res["trades"]["pnl"].values, n=g.boot_n, seed=17,
                     cluster=res["trades"]["close_time"])
    return b["pf_p05"] > g.boot_pf_p05, b


def gate_deflated_sharpe(res, g, ctx):
    """CLUSTERED BY DAY. n_obs is days, not pooled trades. Unclustered, the
    noise bar comes out at half its true value and the z-score at twice, both
    permissive: measured 0.0531 vs 0.1063 and dsr 1.0 vs 0.83 on the same
    Sharpe. Added 13 Sep 2026."""
    d = deflated_sharpe(res["trades"]["pnl"].values, n_trials=ctx["n_trials"],
                        cluster=res["trades"]["close_time"])
    return bool(d.get("pass_")), d


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------
def evaluate(cfg: dict, ctx: dict, g: Gates) -> dict:
    """Run one config through the funnel. Returns a full record either way."""
    trades, meta = run_pooled(cfg, ctx["frames"], ctx["specs"], ctx["sizing"], ctx["baseline"])
    s = stats_row(trades, baseline=ctx["baseline"] * max(1, meta.get("n_instruments", 1))) or {"trades": 0, "pf": 0.0, "max_dd": 100.0, "max_dd_r": 999.0, "dd_abs": 0.0, "sharpe": 0.0,
                              "win_rate": 0.0, "pnl": 0.0, "ret_pct": 0.0,
                              "avg_win": 0.0, "avg_loss": 0.0, "max_loss_streak": 0,
                              "expectancy": 0.0, "avg_dur_h": None}
    res = {"cfg": cfg, "trades": trades, "meta": meta, "stats": s,
           "hash": config_hash(entry=cfg["entry"], filter=cfg["filter"], exit=cfg["exit"],
                               family=cfg["family"], gran=cfg["gran"], params=cfg["params"],
                               sizing=ctx["sizing"].__dict__, data=ctx["data_tag"]),
           "gate_results": {}, "died_at": None, "passed": False}

    # p-value is computed for EVERY config with a usable sample, because the
    # FDR correction below needs the full set of hypotheses, not the survivors.
    #
    # CLUSTERED BY DAY. Pooled trades across a family fire on the same session
    # open and are correlated; an unclustered t-test would treat one morning on
    # four indices as four independent observations and hand BH a p-value that
    # is too small by roughly sqrt(4). `pval_unclustered` is kept alongside so
    # the size of the inflation stays visible.
    if not trades.empty and len(trades) >= 3:
        res["pval"] = pval_from_trades(trades["pnl"].values,
                                       cluster=trades["close_time"])
        res["pval_unclustered"] = pval_from_trades(trades["pnl"].values)
        res["effective_sample"] = effective_sample(trades)
        res["exposure"] = concurrent_exposure(
            trades, abs(s["avg_loss"]) if s.get("avg_loss") else 1.0)

    checks = [
        ("costs_measured", lambda: gate_costs_measured(res, g)),
        ("min_trades", lambda: gate_min_trades(res, g)),
        ("concentration", lambda: gate_concentration(res, g)),
        ("sizeability", lambda: gate_sizeability(res, g)),
        ("profit_factor", lambda: gate_profit_factor(res, g)),
        ("max_drawdown", lambda: gate_max_drawdown(res, g)),
        ("walk_forward", lambda: gate_walk_forward(res, g, ctx)),
        ("consistency", lambda: gate_consistency(res, g, ctx)),
        ("sensitivity", lambda: gate_sensitivity(res, g, ctx)),
        ("bootstrap", lambda: gate_bootstrap(res, g)),
        ("deflated_sharpe", lambda: gate_deflated_sharpe(res, g, ctx)),
    ]
    for name, fn in checks:
        ok, info = fn()
        res["gate_results"][name] = {"pass": bool(ok), **info}
        if not ok:
            res["died_at"] = name
            return res
    res["passed"] = True     # pending batch-level FDR
    return res


def apply_fdr(results: list[dict], g: Gates) -> list[dict]:
    """Batch-level gate. Run AFTER every config, because it depends on the whole
    set of p-values. This is the gate the video's system does not have, and it
    is the one that stops 9,000 coin flips producing 500 'survivors'."""
    # BH must run over EVERY hypothesis tested, not just the ones that survived
    # the earlier gates. Those gates select on the same data, so survivor
    # p-values are not a random draw from the null. Correcting against the
    # survivor count instead of the trial count made the rank-1 threshold q/500
    # rather than q/9000 in a 9,000-config sweep: an 18x weaker correction.
    scored = [r for r in results if r.get("pval") is not None]
    if not scored:
        return results
    pvals = np.array([r["pval"] for r in scored])
    keep = benjamini_hochberg(pvals, q=g.fdr_q)
    keep_by_hash = {r["hash"]: bool(k) for r, k in zip(scored, keep)}
    n_rejected = int(keep.sum())
    for r in results:
        if not r.get("passed"):
            continue
        k = keep_by_hash.get(r["hash"], False)
        r["gate_results"]["fdr"] = {
            "pass": k, "pval": round(r["pval"], 6), "q": g.fdr_q,
            "pval_unclustered": round(r.get("pval_unclustered", float("nan")), 6),
            "n_hypotheses": len(scored), "n_below_threshold": n_rejected}
        if not k:
            r["passed"] = False
            r["died_at"] = "fdr"
    return results


def funnel_counts(results: list[dict]) -> list[dict]:
    """Survivors remaining after each gate, for the funnel tile."""
    total = len(results)
    out = [{"gate": "tested", "remaining": total}]
    remaining = total
    for gname in GATE_ORDER:
        died = sum(1 for r in results if r.get("died_at") == gname)
        remaining -= died
        out.append({"gate": gname, "removed": died, "remaining": remaining})
    return out
