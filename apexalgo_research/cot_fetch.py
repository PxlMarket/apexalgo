"""Fetch CFTC Commitments of Traders for the three instruments Phase 2 tests.

Writes data/cot_legacy.parquet: one row per weekly report per instrument, with
the raw positions AND an availability timestamp, computed here so nothing
downstream can quietly use the as-of date instead.

See docs/COT_PREREG.md for why every choice below is what it is. In short:

  - The CFTC's own Public Reporting API, Legacy Futures Only, dataset 6dca-aqww.
    Column names verified against the live API, not assumed: the schema contains
    misspellings, so a guessed name would silently return nothing.
  - Selected by CONTRACT CODE, never by name. The CFTC renamed both index
    contracts on 8 February 2022; a name filter would split the history.
  - Availability = the first Friday at least three days after the as-of date,
    15:30 America/New_York. About 1.5% of as-of dates are not Tuesdays, and for
    those this never lands before the real release.

No token, no account: the CFTC data is public and needs no key.

The as-of column is named `as_of`, NOT `asof`. `DataFrame.asof` is a built-in
pandas method, so `df.asof` returns the method instead of the column. The first
version of this script fell into exactly that.

  python cot_fetch.py
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import pandas as pd

DATASET = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
CODES = {"NAS100_USD": "209742", "SPX500_USD": "13874A", "XAU_USD": "088691"}
FIELDS = ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code",
          "market_and_exchange_names", "open_interest_all",
          "noncomm_positions_long_all", "noncomm_positions_short_all"]
RELEASE_TZ = "America/New_York"
RELEASE_AT = pd.Timedelta(hours=15, minutes=30)


def availability(as_of: pd.Series) -> pd.Series:
    """First Friday at least three days after the as-of date, 15:30 New York.

    Tuesday as-of  -> that Friday            (the normal schedule)
    Monday as-of   -> that Friday            (Thursday + 1)
    Wednesday      -> the FOLLOWING Friday   (conservative: never early)
    Friday as-of   -> the following Friday

    Converted from New York local time, so daylight saving is handled by the
    timezone database rather than by a fixed UTC offset that would be an hour
    out for half the year.
    """
    d = pd.to_datetime(as_of).dt.normalize() + pd.Timedelta(days=3)
    to_friday = (4 - d.dt.dayofweek) % 7
    local = d + pd.to_timedelta(to_friday, unit="D") + RELEASE_AT
    return local.dt.tz_localize(RELEASE_TZ).dt.tz_convert("UTC")


def fetch(code: str) -> pd.DataFrame:
    q = {"cftc_contract_market_code": code, "$select": ",".join(FIELDS),
         "$order": "report_date_as_yyyy_mm_dd", "$limit": "50000"}
    url = DATASET + "?" + urllib.parse.urlencode(q)
    with urllib.request.urlopen(url, timeout=90) as r:
        rows = json.load(r)
    if not rows:
        raise SystemExit(f"code {code}: the API returned NO rows. Refusing to continue.")
    df = pd.DataFrame(rows)
    missing = [f for f in FIELDS if f not in df.columns]
    if missing:
        raise SystemExit(f"code {code}: expected columns missing from the API: {missing}")
    return df


def main():
    out = Path("data") / "cot_legacy.parquet"
    out.parent.mkdir(exist_ok=True)
    frames = []
    for inst, code in CODES.items():
        raw = fetch(code)
        df = pd.DataFrame({
            "instrument": inst,
            "code": raw["cftc_contract_market_code"],
            "name": raw["market_and_exchange_names"],
            "as_of": pd.to_datetime(raw["report_date_as_yyyy_mm_dd"]).dt.normalize(),
            "oi": pd.to_numeric(raw["open_interest_all"], errors="coerce"),
            "nc_long": pd.to_numeric(raw["noncomm_positions_long_all"], errors="coerce"),
            "nc_short": pd.to_numeric(raw["noncomm_positions_short_all"], errors="coerce"),
        })
        df = df.dropna(subset=["oi", "nc_long", "nc_short"])
        df = df[df.oi > 0].sort_values("as_of").reset_index(drop=True)
        if df.as_of.duplicated().any():
            raise SystemExit(f"{inst}: duplicate as-of dates; refusing to guess which is right")
        df["avail_time"] = availability(df.as_of)

        wd = df.as_of.dt.day_name().value_counts()
        nontue = int((df.as_of.dt.dayofweek != 1).sum())
        print(f"{inst:<11} code {code}  {len(df):>5} reports  "
              f"{df.as_of.min().date()} .. {df.as_of.max().date()}")
        for nm in df.name.unique():
            print(f"    name seen: {nm}")
        print(f"    as-of weekdays: {dict(wd)}   non-Tuesday: {nontue}")
        early = (df.avail_time.dt.tz_convert(RELEASE_TZ).dt.normalize().dt.tz_localize(None)
                 < df.as_of + pd.Timedelta(days=3))
        if early.any():
            raise SystemExit(f"{inst}: {int(early.sum())} availability times fall less than three "
                             f"days after their as-of date. The rule is broken; refusing to save.")
        frames.append(df)

    allf = pd.concat(frames, ignore_index=True)
    allf.to_parquet(out, index=False)
    print(f"\nwrote {out}  ({len(allf):,} rows)")
    print("Every availability time is at least three days after its as-of date, checked.")
    print("Nothing here touches price data. Run cot_screen.py next.")


if __name__ == "__main__":
    main()
