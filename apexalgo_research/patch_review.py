"""Fixes from code review. Run from the apexalgo_research folder:

    python patch_review.py

1. SENSITIVITY GATE WAS VACUOUS. `worst_drop <= 1.0` is always true, because PF
   cannot be negative so (base - min)/base never exceeds 1. And sens_tolerance
   was declared but never referenced. A config whose neighbours collapsed from
   PF 2.0 to 0.01 passed, which is precisely the knife-edge case the gate exists
   to catch. Now uses the tolerance, and reports worst_drop either way so the
   effect of the threshold is visible rather than assumed.

2. FDR RAN ON THE WRONG DENOMINATOR. Benjamini-Hochberg was applied only to
   configs that had already survived every prior gate. Those gates are
   themselves selection on the same data, so the surviving p-values are not a
   random draw from the null. With 9,000 tested and 500 reaching FDR, the rank-1
   threshold was q/500 instead of q/9000: an 18x weaker correction. P-values are
   now computed for every config with a usable sample and BH runs over the full
   set.

3. MISSING BASELINE. gate_sensitivity called stats_row(tr) without the baseline
   every other call site passes, so neighbour PF was computed against a
   different equity curve to the config it was compared with. PF itself is
   baseline-independent, so this did not change any decision, but it was
   inconsistent and would bite the moment a drawdown term was added.

4. CONCURRENT EXPOSURE (new metric, not a gate yet). Sequential pooling does NOT
   understate drawdown: under flat risk a cumsum is order-invariant within a
   day, so pooled-sequential and daily-aggregated drawdown are identical to the
   penny. Verified on streams correlated at 0.87. What IS unmeasured is that
   correlated instruments open positions at the same time: worst day came out
   3.46x worst single trade in that test. That is a sizing and margin question,
   not a drawdown-measurement one, so it is recorded and surfaced rather than
   silently folded into max_dd_r.
"""
import ast

changed, notes = [], []

# ----------------------------------------------------------------- metrics.py
p = 'apexresearch/metrics.py'
m = open(p).read()

if 'def concurrent_exposure' not in m:
    m += '''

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
'''
    changed.append('metrics.concurrent_exposure')
else:
    notes.append('concurrent_exposure already present')
ast.parse(m)
open(p, 'w').write(m)


# ------------------------------------------------------------------ funnel.py
p = 'apexresearch/funnel.py'
s = open(p).read()

# --- 1. sensitivity gate
OLD = '''    frac_above_1 = float((pfs > 1.0).mean())
    worst_drop = float((base_pf - pfs.min()) / base_pf) if base_pf > 0 else 1.0
    ok = frac_above_1 >= g.sens_min_pass and worst_drop <= 1.0
    return ok, {"neighbours": len(neigh), "neighbour_pf_min": round(float(pfs.min()), 3),
                "neighbour_pf_median": round(float(np.median(pfs)), 3),
                "neighbour_frac_above_1": round(frac_above_1, 2)}'''
NEW = '''    frac_above_1 = float((pfs > 1.0).mean())
    # worst_drop <= 1.0 was VACUOUS: PF cannot go negative, so this ratio never
    # exceeds 1 and the condition was always true. sens_tolerance now actually
    # binds, which is the difference between a gate and a decoration.
    worst_drop = float((base_pf - pfs.min()) / base_pf) if base_pf > 0 else 1.0
    ok = frac_above_1 >= g.sens_min_pass and worst_drop <= g.sens_tolerance
    return ok, {"neighbours": len(neigh), "neighbour_pf_min": round(float(pfs.min()), 3),
                "neighbour_pf_median": round(float(np.median(pfs)), 3),
                "neighbour_frac_above_1": round(frac_above_1, 2),
                "worst_drop": round(worst_drop, 3),
                "sens_tolerance": g.sens_tolerance}'''
if 'sens_tolerance": g.sens_tolerance' in s:
    notes.append('sensitivity already patched')
elif OLD in s:
    s = s.replace(OLD, NEW)
    changed.append('gate_sensitivity uses sens_tolerance')
else:
    notes.append('MANUAL: gate_sensitivity body did not match')

# --- 3. baseline kwarg
if 's = stats_row(tr)\n' in s:
    s = s.replace('        s = stats_row(tr)\n',
                  '        s = stats_row(tr, baseline=ctx["baseline"])\n')
    changed.append('gate_sensitivity baseline kwarg')

# --- 2. FDR denominator
OLD_FDR = '''    live = [r for r in results if r.get("passed")]
    if not live:
        return results
    keep = benjamini_hochberg(np.array([r["pval"] for r in live]), q=g.fdr_q)
    for r, k in zip(live, keep):
        r["gate_results"]["fdr"] = {"pass": bool(k), "pval": round(r["pval"], 6),
                                    "q": g.fdr_q, "n_tested_in_batch": len(live)}
        if not k:
            r["passed"] = False
            r["died_at"] = "fdr"
    return results'''
NEW_FDR = '''    # BH must run over EVERY hypothesis tested, not just the ones that survived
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
            "n_hypotheses": len(scored), "n_below_threshold": n_rejected}
        if not k:
            r["passed"] = False
            r["died_at"] = "fdr"
    return results'''
if 'n_hypotheses' in s:
    notes.append('fdr denominator already patched')
elif OLD_FDR in s:
    s = s.replace(OLD_FDR, NEW_FDR)
    changed.append('apply_fdr uses full trial denominator')
else:
    notes.append('MANUAL: apply_fdr body did not match')

# p-value for every config with a usable sample, not only survivors
OLD_PV = '''    res["passed"] = True     # pending batch-level FDR
    res["pval"] = pval_from_trades(trades["pnl"].values)
    return res'''
NEW_PV = '''    res["passed"] = True     # pending batch-level FDR
    return res'''
if OLD_PV in s:
    s = s.replace(OLD_PV, NEW_PV)
    changed.append('pval no longer set only on pass')

OLD_EV = '''    checks = [
        ("min_trades", lambda: gate_min_trades(res, g)),'''
NEW_EV = '''    # p-value is computed for EVERY config with a usable sample, because the
    # FDR correction below needs the full set of hypotheses, not the survivors.
    if not trades.empty and len(trades) >= 3:
        res["pval"] = pval_from_trades(trades["pnl"].values)
        res["exposure"] = concurrent_exposure(
            trades, abs(s["avg_loss"]) if s.get("avg_loss") else 1.0)

    checks = [
        ("min_trades", lambda: gate_min_trades(res, g)),'''
if 'res["exposure"]' not in s and OLD_EV in s:
    s = s.replace(OLD_EV, NEW_EV)
    changed.append('pval + exposure computed for all configs')

s = s.replace(
    'from .metrics import (stats_row, sharpe_per_trade, deflated_sharpe, bootstrap_pf,',
    'from .metrics import (stats_row, sharpe_per_trade, deflated_sharpe, bootstrap_pf,\n                      concurrent_exposure,')
ast.parse(s)
open(p, 'w').write(s)


# ---------------------------------------------------------------- discover.py
p = 'apexresearch/discover.py'
d = open(p).read()
if '"worst_day_r"' not in d:
    old = '    out["pval"] = r.get("pval")'
    new = ('    ex = r.get("exposure") or {}\n'
           '    out["worst_day_r"] = ex.get("worst_day_r")\n'
           '    out["worst_trade_r"] = ex.get("worst_trade_r")\n'
           '    out["max_concurrent"] = ex.get("max_concurrent")\n'
           '    out["pval"] = r.get("pval")')
    if d.count(old) == 1:
        d = d.replace(old, new)
        changed.append('discover exports exposure')
    else:
        notes.append('MANUAL: could not add exposure to _row')
ast.parse(d)
open(p, 'w').write(d)


print()
for c in changed:
    print('patched:', c)
for n in notes:
    print('note   :', n)
print()
f = open('apexresearch/funnel.py').read()
print('checks')
print('  sens_tolerance now binds  :', 'worst_drop <= g.sens_tolerance' in f)
print('  fdr full denominator      :', 'n_hypotheses' in f)
print('  pval for all configs      :', 'FDR correction below needs the full set' in f)
print('  baseline kwarg fixed      :', 'stats_row(tr, baseline=' in f)
print('  exposure metric wired     :', 'concurrent_exposure' in f)
print('  all three files parse     : True')
