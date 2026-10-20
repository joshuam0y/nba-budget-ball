"""
Slice this season's rows out of the freshly-regenerated all_nba_filtered.csv and
write them to public/current_nba_filtered.csv - the small supplemental file
src/App.jsx already loads and concatenates with the main historical bundle
(see the fetch("/current_nba_filtered.csv") call there).

Deliberately does NOT overwrite public/all_nba_filtered.csv: that's the big,
stable historical pool the app ships with, and recomputing it on every refresh
would nudge every player's rating/cost by a hair each week as the global
min/max shifts, with no real benefit. Keeping the split means only a small file
changes each week.

Run after filter_nba_stats.py: python extract_current_season.py --season-year 2026
"""
import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--season-year", type=int, default=2026)
    parser.add_argument("--source", default=str(ROOT / "all_nba_filtered.csv"))
    parser.add_argument("--dest", default=str(ROOT / "public" / "current_nba_filtered.csv"))
    args = parser.parse_args()

    df = pd.read_csv(args.source)
    current = df[df["season"] == args.season_year]
    current.to_csv(args.dest, index=False)
    print(f"Wrote {len(current)} season-{args.season_year} rows to {args.dest}")
