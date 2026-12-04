#!/usr/bin/env python3
"""Rebuild site/data/hypotheses.json from apexalgo_research/results/results.csv.

The website plots every configuration the funnel tested. This keeps the plot reproducible from
the committed record: run it after a new campaign, then commit both files.

  python site/build_data.py
"""
import json
from pathlib import Path

import pandas as pd

root = Path(__file__).resolve().parent.parent
d = pd.read_csv(root / "apexalgo_research/results/results.csv").sort_values("ts", kind="stable")
cols = ["entry", "family", "gran", "trades", "pf", "died_at"]
out = {
    "source": "apexalgo_research/results/results.csv",
    "columns": cols,
    "rows": [[r.entry, r.family, r.gran, int(r.trades), round(float(r.pf), 3), r.died_at]
             for r in d[cols].itertuples(index=False)],
    "first": d.ts.iloc[0][:10],
    "last": d.ts.iloc[-1][:10],
}
(root / "site/data/hypotheses.json").write_text(json.dumps(out, separators=(",", ":")))
print(f"{len(out['rows'])} configurations, {out['first']} to {out['last']}")
