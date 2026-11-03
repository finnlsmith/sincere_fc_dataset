"""
Make a single-matchday snapshot from the European pipeline's parsed output.

Why: Opta and WhoScored only serve SEASON TOTALS, so a "matchday N only"
snapshot has to be taken before matchday N+1 starts landing. FotMob is
per-match, so it can always be cut back to any round after the fact.

1) FotMob — writes a round-filtered copy of a parsed comp folder next to it:
     python scripts/europe/md_snapshot_europe.py fotmob \
         data/fotmob/parsed/2026-10-13/int_42_2026_2027 --max-round 1
     # -> data/fotmob/parsed/2026-10-13/int_42_2026_2027_md1/  (all CSVs, rounds <= 1)

2) WhoScored — tags teams whose season totals already include a later
   matchday (adds a boolean `includes_later_md` column to the player_meta
   CSV, in place; also writes <League>_contaminated_teams.csv beside it):
     python scripts/europe/md_snapshot_europe.py whoscored \
         data/whoscored/parsed/parsed_whoscored_europe_2026-10-13/UCL_2026_27_player_meta.csv \
         --teams "Sporting" "Lens" "Sabah FK" "Slavia Prague"

   UCL MD1 (scraped 2026-10-13): those 4 teams had already played their MD2
   game (early kickoffs) when WhoScored was scraped. Their WhoScored rows are
   MD1+MD2, every other team is MD1 only. WhoScored's feed ignores matchId,
   so this can't be split; use Opta/FotMob for those 4 teams' MD1.
"""

import argparse
from pathlib import Path

import pandas as pd


def fotmob_snapshot(parsed_dir: str, max_round: int) -> Path:
    src = Path(parsed_dir)
    dst = src.parent / f"{src.name}_md{max_round}"
    dst.mkdir(exist_ok=True)
    for csv in sorted(src.glob("*.csv")):
        df = pd.read_csv(csv, low_memory=False)
        if "match_round" not in df.columns:
            print(f"  skip {csv.name} (no match_round column)")
            continue
        rnd = pd.to_numeric(df["match_round"], errors="coerce")
        kept = df[rnd <= max_round]
        kept.to_csv(dst / csv.name, index=False)
        print(f"  {csv.name}: kept {len(kept)}/{len(df)} rows (rounds <= {max_round})")
    ps = dst / "player_stats.csv"
    if ps.exists():
        d = pd.read_csv(ps, usecols=["match_id", "match_round"])
        print(f"  matches kept: {d.match_id.nunique()}  rounds: {sorted(d.match_round.unique().tolist())}")
    print(f"Saved -> {dst}")
    return dst


def whoscored_flag(meta_csv: str, teams: list[str]) -> Path:
    p = Path(meta_csv)
    df = pd.read_csv(p)
    unknown = [t for t in teams if t not in set(df["teamName"])]
    if unknown:
        raise SystemExit(f"Team name(s) not found in {p.name}: {unknown}. "
                         f"Available: {sorted(df['teamName'].unique())}")
    df["includes_later_md"] = df["teamName"].isin(teams)
    df.to_csv(p, index=False)
    league = p.name.split("_")[0]
    flag_path = p.parent / f"{league}_contaminated_teams.csv"
    pd.DataFrame({"teamName": teams}).to_csv(flag_path, index=False)
    print(f"Flagged {int(df['includes_later_md'].sum())} players on {len(teams)} teams in {p.name}")
    print(f"Saved -> {flag_path}")
    return p


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fotmob"); f.add_argument("parsed_dir"); f.add_argument("--max-round", type=int, required=True)
    w = sub.add_parser("whoscored"); w.add_argument("meta_csv"); w.add_argument("--teams", nargs="+", required=True)
    a = ap.parse_args()
    if a.cmd == "fotmob":
        fotmob_snapshot(a.parsed_dir, a.max_round)
    else:
        whoscored_flag(a.meta_csv, a.teams)
