"""One-time / nightly data pull.

The token is read from the environment or prompted for with no echo. It is
never a command-line argument, because arguments end up in shell history and
in `ps` output.

  export OANDA_TOKEN=...       (or just run it and paste at the prompt)
  python -m apexresearch.sync --start 2015-01-01
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from .data import DataStore, UNIVERSE, FAMILIES


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--start", default="auto",
                    help="ISO date, or 'auto' to use each instrument's own "
                         "verified real-quote start from DATA_START")
    ap.add_argument("--end", default=None)
    ap.add_argument("--grans", default="M15,H1")
    # Measured-cost families only by default. Syncing eu_index/apac_index pulls
    # 13 instruments the funnel will refuse to use (gate_costs_measured).
    ap.add_argument("--families", default="us_index,metals")
    # --instruments bypasses FAMILIES entirely, for exploratory work on a
    # universe the funnel does not (yet) know about. Nothing fetched this way is
    # usable by discover.py: it has no family, no measured costs, and no
    # verified DATA_START, so gate_costs_measured would refuse it anyway. It
    # exists so a cheap screen can be run before deciding whether a universe is
    # worth building properly.
    ap.add_argument("--instruments", default=None,
                    help="comma list, e.g. EUR_USD,BCO_USD. Overrides --families.")
    ap.add_argument("--env", default="practice", choices=["practice", "live"])
    a = ap.parse_args()

    token = os.environ.get("OANDA_TOKEN")
    if not token:
        token = getpass.getpass("Oanda token (not echoed): ").strip()
    if not token:
        sys.exit("no token")

    import datetime as _dt
    end = a.end or _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if a.start.strip().lower() in ("auto", "none", ""):
        start = None          # DataStore.sync falls back to start_for(inst)
    else:
        start = a.start if "T" in a.start else a.start + "T00:00:00Z"
    if a.instruments:
        insts = [i.strip() for i in a.instruments.split(",") if i.strip()]
        print("  NOTE: --instruments bypasses FAMILIES. These are for screening")
        print("        only; they have no verified DATA_START and no measured")
        print("        execution costs, so the funnel will refuse them.")
    else:
        insts = [i for f in a.families.split(",") for i in FAMILIES[f]]
    grans = a.grans.split(",")

    print(f"syncing {len(insts)} instruments x {len(grans)} granularities")
    shown = "per-instrument DATA_START" if start is None else start[:10]
    print(f"  {shown} -> {end[:10]}  env={a.env}  dir={a.data}/")
    store = DataStore(a.data)
    rep = store.sync(token, a.env, insts, grans, start, end)

    print("\nresult:")
    total = 0
    for (inst, gran), (status, n) in sorted(rep.items()):
        total += n
        flag = "" if status == "ok" or status == "cached" else "  <-- CHECK"
        print(f"  {inst:<12} {gran:<4} {status:<7} {n:>8,} bars{flag}")
    print(f"\n{total:,} bars total")
    synth = [k for k, (s, _) in rep.items() if s == "SYNTHETIC"]
    if synth:
        print(f"\nSYNTHETIC (zero-spread backfill, file kept but load() will "
              f"refuse it - fix DATA_START before using): {synth}")
    empty = [k for k, (s, _) in rep.items() if s == "EMPTY"]
    if empty:
        print(f"\nEMPTY (instrument may not exist on this account, or no history "
              f"that far back): {empty}")


if __name__ == "__main__":
    main()
