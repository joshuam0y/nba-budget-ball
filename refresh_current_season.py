"""
Pull a season of real per-100-possession stats from stats.nba.com (via the free,
unofficial nba_api package - no key required) in the same column shape as
normalizedstats223.csv, so the existing filter_nba_stats.py pipeline can run on
it unchanged. Meant to run periodically - see .github/workflows/refresh-data.yml.

Run:
  python refresh_current_season.py --season-label 2025-26 --season-year 2026
  python filter_nba_stats.py

Why two separate stats calls: nba_api's per-100-possession mode scales counting
stats (points, rebounds, etc.) but total games/minutes have to come from Totals
mode instead, since filter_nba_stats.py's MIN_GAMES/MIN_MP filters need real
season totals, not stats already normalized to a 100-possession rate.

Position comes from a per-team roster call (commonteamroster), 30 total calls,
since none of the per-league stats endpoints expose it cheaply across the whole
league in one request.
"""
import argparse
import sys
import time
from pathlib import Path

import pandas as pd
from nba_api.stats.endpoints import commonteamroster, leaguedashplayerstats
from nba_api.stats.static import teams

ROOT = Path(__file__).resolve().parent
STATS_FILE = ROOT / "normalizedstats223.csv"

REQUIRED_SOURCE_COLUMNS = [
    "seas_id", "season", "player_id", "player", "birth_year", "pos", "age",
    "experience", "lg", "tm", "g", "gs", "mp",
    "fg_per_100_poss", "fga_per_100_poss", "fg_percent",
    "x3p_per_100_poss", "x3pa_per_100_poss", "x3p_percent",
    "x2p_per_100_poss", "x2pa_per_100_poss", "x2p_percent",
    "ft_per_100_poss", "fta_per_100_poss", "ft_percent",
    "orb_per_100_poss", "drb_per_100_poss", "trb_per_100_poss",
    "ast_per_100_poss", "stl_per_100_poss", "blk_per_100_poss",
    "tov_per_100_poss", "pf_per_100_poss", "pts_per_100_poss", "o_rtg", "d_rtg",
]


def fetch_positions(season_label):
    positions = {}
    for team in teams.get_teams():
        roster = commonteamroster.CommonTeamRoster(
            team_id=team["id"], season=season_label, timeout=20
        ).get_data_frames()[0]
        for row in roster.itertuples():
            positions[row.PLAYER] = row.POSITION
        time.sleep(0.4)  # be polite to the unofficial endpoint
    return positions


def fetch_season_stats(season_label):
    totals = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season_label, per_mode_detailed="Totals", timeout=30
    ).get_data_frames()[0]
    per100 = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season_label, per_mode_detailed="Per100Possessions", timeout=30
    ).get_data_frames()[0]
    return totals, per100


def build_rows(season_year, totals, per100, positions):
    per100_by_id = per100.set_index("PLAYER_ID")
    rows = []
    for t in totals.itertuples():
        if t.PLAYER_ID not in per100_by_id.index:
            continue
        p = per100_by_id.loc[t.PLAYER_ID]
        fg3 = float(p["FG3M"])
        fg3a = float(p["FG3A"])
        fg = float(p["FGM"])
        fga = float(p["FGA"])
        x2p = max(fg - fg3, 0)
        x2pa = max(fga - fg3a, 0)
        rows.append({
            "seas_id": None, "player_id": t.PLAYER_ID, "birth_year": None,
            "age": t.AGE, "experience": None, "lg": "NBA",
            "season": season_year,
            "player": t.PLAYER_NAME,
            "pos": positions.get(t.PLAYER_NAME, ""),
            "tm": t.TEAM_ABBREVIATION,
            "g": t.GP, "gs": None, "mp": t.MIN,
            "fg_per_100_poss": fg, "fga_per_100_poss": fga, "fg_percent": p["FG_PCT"],
            "x3p_per_100_poss": fg3, "x3pa_per_100_poss": fg3a, "x3p_percent": p["FG3_PCT"],
            "x2p_per_100_poss": x2p, "x2pa_per_100_poss": x2pa,
            "x2p_percent": (x2p / x2pa) if x2pa else 0,
            "ft_per_100_poss": p["FTM"], "fta_per_100_poss": p["FTA"], "ft_percent": p["FT_PCT"],
            "orb_per_100_poss": p["OREB"], "drb_per_100_poss": p["DREB"], "trb_per_100_poss": p["REB"],
            "ast_per_100_poss": p["AST"], "stl_per_100_poss": p["STL"], "blk_per_100_poss": p["BLK"],
            "tov_per_100_poss": p["TOV"], "pf_per_100_poss": p["PF"], "pts_per_100_poss": p["PTS"],
            "o_rtg": None, "d_rtg": None,
        })
    return pd.DataFrame(rows, columns=REQUIRED_SOURCE_COLUMNS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--season-label", default="2025-26")
    parser.add_argument("--season-year", type=int, default=2026)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    print(f"Fetching {args.season_label} stats from stats.nba.com...", file=sys.stderr)
    totals, per100 = fetch_season_stats(args.season_label)
    print(f"Got {len(totals)} player rows. Fetching positions from team rosters...", file=sys.stderr)
    positions = fetch_positions(args.season_label)

    if totals.empty:
        print("No rows returned (season likely hasn't started yet). Nothing to merge.")
        sys.exit(0)

    new_rows = build_rows(args.season_year, totals, per100, positions)
    print(f"Built {len(new_rows)} rows for season {args.season_year}.")

    # Append as raw text instead of a pandas round-trip of the whole file: reading
    # 78,000+ historical rows back through pandas and rewriting them upcasts every
    # int column that has a NaN anywhere (including in the brand-new rows, e.g. a
    # blank birth_year) to float for the ENTIRE column, turning every historical
    # "73" into "73.0" and producing a 50,000+ line diff with no real content
    # change. Keeping old lines as untouched text avoids that entirely.
    existing_lines = STATS_FILE.read_text().splitlines()
    header = existing_lines[0]
    season_col = header.split(",").index("season")
    kept_lines = [
        line for line in existing_lines[1:]
        if line.split(",")[season_col] != str(args.season_year)
    ]
    new_lines = new_rows.to_csv(index=False, header=False).strip("\n").split("\n")

    if args.dry_run:
        print("Dry run - not writing file. Sample:")
        print(new_rows.head(5).to_string())
    else:
        STATS_FILE.write_text("\n".join([header] + kept_lines + new_lines) + "\n")
        total = len(kept_lines) + len(new_lines)
        print(f"Wrote {STATS_FILE} ({total} data rows). Now run filter_nba_stats.py.")
