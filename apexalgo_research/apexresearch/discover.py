"""The discovery runner.

Writes two things:
  results.parquet   EVERY config ever evaluated, pass or fail. The denominator.
  dashboard.json    what the dashboard tiles read. Derived, disposable.

The trial counter is cumulative and persistent. It lives in results.parquet and
it feeds the deflated-Sharpe bar, so running this more times makes the bar
higher for everything. That is correct and it is the point.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import funnel as F
from . import strategies as S
from .data import DataStore, FAMILIES, UNIVERSE, spec_for, family_of, SPLIT_DATE
from .engine import SizingSpec, config_hash


# --------------------------------------------------------------------------
# PRIOR_TRIALS: hypotheses tested against this data BEFORE the research package
# existed. It feeds the deflated-Sharpe bar, so undercounting it makes every
# gate easier. Derived from docs/BACKTEST_LOG.md, 13 September 2026:
#
#   batches 1-7   80   13+12+10+12+9+16+8, the "80 strategies tested" figure
#   batch 8       24   US-open risk sweep. Counted 13 Sep 2026 from
#                      apexalgo_us_risk_sweep.ipynb: INSTRUMENTS (3) x RR_LEVELS
#                      (10, 5) x RISK_LEVELS_GBP (100, 50, 25, 15) = 24 grid
#                      cells, all evaluated in cell 10. All 24 are counted even
#                      though PF is invariant under risk scaling, because
#                      selection ran across all 24 rows on drawdown. The log
#                      recorded this batch as "re-sizing of batch 7" with no
#                      number, which is how it went missing.
#   batch 9       13   batch 1 re-run on corrected engine v3. A different engine
#                      on the same data is a different test, so these count.
#   screens        4   edge_or_cost.py pre-screens run on real train+validation
#                      data, 19 September 2026: session_orb on NAS100 M15 and
#                      XAU M15, supply_demand on NAS100 M15 and XAU M15.
#                      THESE COUNT. Each was an evaluation of a config against
#                      this data, and each informed the decision about what to
#                      test next. A screen that changes what gets tested is a
#                      trial, and uncounted selection is exactly what the
#                      deflated-Sharpe bar exists to catch. Four is negligible
#                      against 950, which is the point: there is no cost to
#                      counting them and a real cost to the habit of not.
#   xsec           1   xsec_screen.py, 20 September 2026: cross-sectional
#                      12-1 momentum, monthly rebalance, top/bottom 5, on 30
#                      daily instruments. One config, run once.
#   regime        50   regime_null.py, 20 September 2026: every (entry,
#                      volatility x trend regime) cell evaluated on real
#                      train+validation data, 26 on NAS100 M15 and 24 on
#                      XAU M15. The one NAS cell reported "too few usable
#                      surrogates" STILL COUNTS: its real profit factor was
#                      computed and printed, which is a look at the data.
#                      The high-vs-low contrasts are derived from these same
#                      cells and are NOT counted again. regime_null.py ran on
#                      real data three times (twice with a broken surrogate,
#                      once fixed); the real-data side was identical every
#                      time, so these are 50 looks, not 150.
#   cot            6   cot_screen.py, 3 October 2026, Phase 2 of docs/ROADMAP.md:
#                      one pre-registered test (docs/COT_PREREG.md) on three
#                      instruments, each under two availability rules (the
#                      primary Friday release and +3 days). Every evaluation on
#                      real data counts, including the robustness reruns.
#   funding        6   Phase 3, 5 October 2026 (docs/FUNDING_PREREG.md): the
#                      funding screen on BTCUSDT and ETHUSDT under two
#                      availability rules (4), plus the pre-registered
#                      price-reversal control on both (2).
#   funding rule   4   Phase 3 Step 3, 8 October 2026 (docs/FUNDING_PREREG.md):
#                      the costed trading rule on BTCUSDT and ETHUSDT, each at
#                      6 and 12 bp per side.
#   ------------------
#   total        188
#
# The counting rule: one trial is one (entry, filter, exit, family, gran,
# params) evaluated against a given dataset, or in the notebook era one
# strategy/parameter combination. Pre-screens count, on the reasoning above.
# Sensitivity NEIGHBOURS ARE EXCLUDED: they can only reject a config, never be
# selected as one, so they carry no selection risk. Holdout looks are counted
# separately in holdout_audit.jsonl.
#
# EVERY FUTURE SCREEN GETS ADDED HERE BEFORE THE NEXT CAMPAIGN RUNS.
# --------------------------------------------------------------------------
PRIOR_TRIALS = 188
PRIOR_TRIALS_IS_FLOOR = False    # every batch in BACKTEST_LOG.md is now counted.


def load_frames(store: DataStore, families, grans) -> tuple[dict, dict]:
    frames, specs = {}, {}
    for fam in families:
        for inst in FAMILIES[fam]:
            for gran in grans:
                p = store.path(inst, gran)
                if not p.exists():
                    continue
                try:
                    frames[(inst, gran)] = store.load(inst, gran)
                except Exception as e:
                    print(f"  skip {inst} {gran}: {e}")
                    continue
            if inst not in specs:
                any_df = next((frames[(inst, g)] for g in grans if (inst, g) in frames), None)
                if any_df is not None:
                    specs[inst] = spec_for(inst, any_df)
    return frames, specs


def _row(r: dict) -> dict:
    c, s, gr = r["cfg"], r["stats"], r["gate_results"]
    out = {
        "hash": r["hash"], "entry": c["entry"], "filter": c["filter"], "exit": c["exit"],
        "family": c["family"], "gran": c["gran"], "params": json.dumps(c["params"]),
        "died_at": r["died_at"], "passed": bool(r["passed"]),
        "n_instruments": r["meta"].get("n_instruments", 0),
        "costs_estimated": r["meta"].get("costs_estimated", False),
    }
    out.update({k: s.get(k) for k in ("trades", "win_rate", "pnl", "ret_pct", "pf",
                                      "max_dd", "max_dd_r", "dd_abs", "avg_win", "avg_loss",
                                      "max_loss_streak", "expectancy", "sharpe")})
    ds = gr.get("deflated_sharpe", {})
    out["dsr"] = ds.get("dsr")
    out["sr_bar"] = ds.get("expected_max_sharpe")
    cons = gr.get("consistency", {})
    out["is_pf"] = cons.get("is_pf")
    out["oos_pf"] = cons.get("oos_pf")
    out["is_sharpe"] = cons.get("is_sharpe")
    out["oos_sharpe"] = cons.get("oos_sharpe")
    wf = gr.get("walk_forward", {})
    out["wf_positive"] = wf.get("wf_windows_positive")
    bt = gr.get("bootstrap", {})
    out["boot_pf_p05"] = bt.get("pf_p05")
    cc = gr.get("concentration", {})
    out["n_winners"] = cc.get("n_winners")
    out["top5pct_share"] = cc.get("top5pct_share")
    ex = r.get("exposure") or {}
    out["worst_day_r"] = ex.get("worst_day_r")
    out["worst_trade_r"] = ex.get("worst_trade_r")
    out["max_concurrent"] = ex.get("max_concurrent")
    out["pval"] = r.get("pval")
    out["ts"] = datetime.now(timezone.utc).isoformat()
    return out


def run(out_dir="results", data_dir="data", balance=2000.0, risk_pct=0.0075,
        families=("us_index", "metals"),
        grans=("M15", "H1"), min_units=0.01, units_precision=2,
        limit=None, workers=1, gates: F.Gates | None = None):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    store = DataStore(data_dir)
    g = gates or F.Gates()

    print("loading frames (train+validation only, holdout is locked)...")
    frames, specs = load_frames(store, families, grans)
    if not frames:
        raise SystemExit(f"no data in {data_dir}/. Run: python -m apexresearch.sync")
    bars = sum(len(v) for v in frames.values())
    print(f"  {len(frames)} instrument/granularity frames, {bars:,} bars total")
    est = [i for i, (_, e) in specs.items() if e]
    if est:
        print(f"  WARNING costs ESTIMATED (not measured) for: {', '.join(est)}")
        print("           results on these are flagged costs_estimated=True")

    cfgs = S.generate(families=families, granularities=grans)
    if limit:
        cfgs = cfgs[:limit]

    # FLAT risk, not % of running equity. Compounding over 9 years makes a 2024
    # trade hundreds of times larger than a 2016 one, which lets the last year
    # dominate profit factor and makes pooled drawdown meaningless.
    sizing = SizingSpec(min_units=min_units, units_precision=units_precision,
                        rounding="nearest", risk_pct=None,
                        risk_home=balance * risk_pct, unit_cap=100)

    # data_tag used to be f"{data_dir}@{sorted(frames)[0][1]}", which evaluates
    # to the constant "data@H1" and tells config_hash nothing. SPLIT_DATE and
    # the actual loaded range were invisible, so re-running after a resync
    # produced identical hashes, drop_duplicates(keep="last") overwrote the old
    # rows, and the trial count never moved. It now fingerprints the data.
    fp = hashlib.sha1(json.dumps(
        sorted((i, gr, int(len(v)), str(v.time.min()), str(v.time.max()))
               for (i, gr), v in frames.items()),
        default=str).encode()).hexdigest()[:8]
    data_tag = f"{data_dir}@split={SPLIT_DATE}@{fp}"

    # Cumulative trial count. Hash-set based, so re-running the same campaign on
    # the same data adds nothing, and re-running it on RESYNCED data adds
    # everything (which is correct: that is a fresh look at each hypothesis).
    # The old arithmetic was prior_rows + len(cfgs), which double-counted the
    # first re-run and then froze.
    hist_path = out / "results.parquet"
    prior_hashes = (set(pd.read_parquet(hist_path)["hash"])
                    if hist_path.exists() else set())
    this_hashes = {config_hash(entry=c["entry"], filter=c["filter"], exit=c["exit"],
                               family=c["family"], gran=c["gran"], params=c["params"],
                               sizing=sizing.__dict__, data=data_tag)
                   for c in cfgs}
    n_trials = PRIOR_TRIALS + len(prior_hashes | this_hashes)
    print(f"  configs this run: {len(cfgs)}  ({len(this_hashes - prior_hashes)} new)")
    print(f"  prior trials on record: {len(prior_hashes)}")
    print(f"  notebook-era prior trials: {PRIOR_TRIALS}"
          f"{'  (FLOOR - batch 8 uncounted)' if PRIOR_TRIALS_IS_FLOOR else ''}")
    print(f"  CUMULATIVE trial count for deflation: {n_trials}")
    print(f"  data_tag: {data_tag}")

    ctx = {"frames": frames, "specs": specs, "sizing": sizing, "baseline": balance,
           "n_trials": n_trials, "data_tag": data_tag}

    print(f"\nevaluating {len(cfgs)} configs...")
    t0 = time.time()
    results = []
    for i, c in enumerate(cfgs):
        results.append(F.evaluate(c, ctx, g))
        if (i + 1) % 25 == 0:
            el = time.time() - t0
            eta = el / (i + 1) * (len(cfgs) - i - 1)
            alive = sum(1 for r in results if r["passed"])
            print(f"  {i+1}/{len(cfgs)}  {el/60:.1f}m elapsed, "
                  f"{eta/60:.1f}m left, {alive} still alive", flush=True)
    results = F.apply_fdr(results, g)
    el = time.time() - t0
    print(f"done in {el/60:.1f} minutes\n")

    rows = pd.DataFrame([_row(r) for r in results])
    if hist_path.exists():
        rows = pd.concat([pd.read_parquet(hist_path), rows], ignore_index=True)
        rows = rows.drop_duplicates("hash", keep="last")
    rows.to_parquet(hist_path, index=False)

    counts = F.funnel_counts(results)
    print("FUNNEL")
    print(f"  {'tested':<18} {len(results):>5}")
    for r in counts[1:]:
        print(f"  {r['gate']:<18} {r['remaining']:>5}   (-{r['removed']})")

    surv = [r for r in results if r["passed"]]
    print(f"\nSURVIVORS: {len(surv)}")
    for r in sorted(surv, key=lambda x: -x["stats"]["pf"]):
        c, s = r["cfg"], r["stats"]
        flag = "  [COSTS ESTIMATED]" if r["meta"].get("costs_estimated") else ""
        print(f"  {c['family']:<10} {c['gran']:<4} {c['entry']}/{c['filter']}/{c['exit']} "
              f"rr={c['params'].get('rr')}  n={s['trades']} pf={s['pf']} "
              f"dd={s['max_dd']}% dsr={r['gate_results']['deflated_sharpe']['dsr']}{flag}")
    if not surv:
        print("  none. That is a result, not a failure. Do not loosen the gates.")

    export_dashboard(out, results, counts, n_trials, store, balance, risk_pct)
    print(f"\nwrote {hist_path} and {out/'dashboard.json'}")
    return results


def export_dashboard(out: Path, results, counts, n_trials, store, balance, risk_pct):
    surv = [r for r in results if r["passed"]]
    by_fam = {}
    for r in results:
        f = r["cfg"]["family"]
        by_fam.setdefault(f, {"tested": 0, "survived": 0})
        by_fam[f]["tested"] += 1
        by_fam[f]["survived"] += int(r["passed"])
    by_entry = {}
    for r in results:
        e = r["cfg"]["entry"]
        by_entry.setdefault(e, {"tested": 0, "survived": 0})
        by_entry[e]["tested"] += 1
        by_entry[e]["survived"] += int(r["passed"])

    scatter = [{"is": r["gate_results"].get("consistency", {}).get("is_sharpe"),
                "oos": r["gate_results"].get("consistency", {}).get("oos_sharpe"),
                "passed": r["passed"], "entry": r["cfg"]["entry"],
                "family": r["cfg"]["family"], "n": r["stats"]["trades"]}
               for r in results
               if r["gate_results"].get("consistency", {}).get("is_sharpe") is not None]

    doc = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "cumulative_trials": n_trials,
        "prior_trials": PRIOR_TRIALS,
        "prior_trials_is_floor": PRIOR_TRIALS_IS_FLOOR,
        "holdout_looks": store.holdout_look_count(),
        "balance": balance, "risk_pct": risk_pct,
        "funnel": counts,
        "by_family": by_fam,
        "by_entry": by_entry,
        "scatter": scatter,
        "survivors": [{
            "entry": r["cfg"]["entry"], "filter": r["cfg"]["filter"],
            "exit": r["cfg"]["exit"], "family": r["cfg"]["family"],
            "gran": r["cfg"]["gran"], "rr": r["cfg"]["params"].get("rr"),
            "trades": r["stats"]["trades"], "pf": r["stats"]["pf"],
            "max_dd": r["stats"]["max_dd"], "win_rate": r["stats"]["win_rate"],
            "sharpe": r["stats"]["sharpe"],
            "dsr": r["gate_results"]["deflated_sharpe"]["dsr"],
            "sr_bar": r["gate_results"]["deflated_sharpe"]["expected_max_sharpe"],
            "boot_pf_p05": r["gate_results"]["bootstrap"]["pf_p05"],
            "wf_positive": r["gate_results"]["walk_forward"]["wf_windows_positive"],
            "costs_estimated": r["meta"].get("costs_estimated", False),
            "hash": r["hash"],
        } for r in sorted(surv, key=lambda x: -x["stats"]["pf"])],
        "sr_bar_note": ("The Sharpe bar rises with every trial ever run. "
                        "A survivor list is a list of candidates, not of edges. "
                        "Nothing here has touched the holdout."),
    }
    (out / "dashboard.json").write_text(json.dumps(doc, indent=1, default=str))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="results")
    ap.add_argument("--balance", type=float, default=2000.0)
    ap.add_argument("--risk", type=float, default=0.0075)
    ap.add_argument("--min-units", type=float, default=0.01)
    ap.add_argument("--precision", type=int, default=2)
    # Default is the families whose execution costs are MEASURED. eu_index and
    # apac_index run on estimate_slippage() guesses and gate_costs_measured
    # kills them, so testing them is wasted time until their costs are measured.
    ap.add_argument("--families", default="us_index,metals")
    ap.add_argument("--grans", default="M15,H1")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    run(out_dir=a.out, data_dir=a.data, balance=a.balance, risk_pct=a.risk,
        families=tuple(a.families.split(",")), grans=tuple(a.grans.split(",")),
        min_units=a.min_units, units_precision=a.precision, limit=a.limit)


if __name__ == "__main__":
    main()
