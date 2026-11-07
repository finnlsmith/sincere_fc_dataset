"""
Build the weekly Opta raw folder from files saved by hand in Chrome.

theanalyst.com now blocks the automated scraper, so each week:
  1. Run:  python scripts/opta/build_opta_raw_from_downloads.py --urls
     and open each printed URL in Chrome, Cmd+S, save to ~/Downloads
     with the name it shows (e.g. epl_player.json, epl_team.json).
  2. Run:  python scripts/opta/build_opta_raw_from_downloads.py
     It combines each league's player + team files into <League>_stats.json
     (same layout the old scraper wrote) in data/opta/raw/opta_raw_<TIMESTAMP>/
     and prints the next command to run.

Options:
  --urls               print the 10 URLs to open and the names to save them as
  --downloads DIR      where the saved files are (default ~/Downloads)
  --delete-downloads   delete the 10 downloaded files after a successful build
"""
import argparse
import json
import os
import sys
from datetime import datetime

# Same tmcl IDs as scripts/opta/grab_data_from_opta_api_2.py
LEAGUES = {
    "EPL":        "6pdwluctev9iebv00r4qqukno",
    "Bundesliga": "8h5xijv2u4mlf5028gso6kw7o",
    "LaLiga":     "830epggffy1nfkfyrtpqdwhlg",
    "Ligue1":     "bqnc4ccgnrp6pb3bktqet0yz8",
    "SerieA":     "60cryos85i4bp5ul34tt0brx0",
}
BASE = "https://dataviz.theanalyst.com/project-data/soccer/{tmcl}/{kind}-stats.json"


def fname(league, kind):
    return f"{league.lower()}_{kind}.json"


def print_urls():
    for league, tmcl in LEAGUES.items():
        print(f"\n{league}")
        for kind in ("player", "team"):
            print(f"  save as {fname(league, kind):<22} {BASE.format(tmcl=tmcl, kind=kind)}")
    print()


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        sys.exit(f"✗ {path} isn't valid JSON ({e}). Was a bot-check page saved instead? Re-save it.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--urls", action="store_true")
    ap.add_argument("--downloads", default=os.path.expanduser("~/Downloads"))
    ap.add_argument("--delete-downloads", action="store_true")
    args = ap.parse_args()

    if args.urls:
        print_urls()
        return

    # Check everything first; write nothing unless all 10 files are present and sane.
    built, problems = {}, []
    for league in LEAGUES:
        paths = {k: os.path.join(args.downloads, fname(league, k)) for k in ("player", "team")}
        p, t = load(paths["player"]), load(paths["team"])
        missing = [os.path.basename(paths[k]) for k, v in (("player", p), ("team", t)) if v is None]
        if missing:
            problems.append(f"{league}: missing {', '.join(missing)}")
            continue
        for kind, d in (("player", p), ("team", t)):
            if "attack" not in d or "lastUpdated" not in d:
                problems.append(f"{league}: {kind} file doesn't look like Opta stats (no attack/lastUpdated)")
        if p.get("league") != t.get("league"):
            problems.append(f"{league}: player file says '{p.get('league')}', team file says '{t.get('league')}' (mixed up?)")
        built[league] = (paths, p, t)

    if problems:
        print("✗ Not building. Fix these first:")
        for pr in problems:
            print("  -", pr)
        print("\nTip: Chrome names a repeat download 'epl_player (1).json'; delete old copies and re-save.")
        sys.exit(1)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join("data", "opta", "raw", f"opta_raw_{ts}")
    os.makedirs(out_dir, exist_ok=False)

    for league, (paths, p, t) in built.items():
        combined = {"player": p, "team": t, "lastUpdated": max(p["lastUpdated"], t["lastUpdated"])}
        out = os.path.join(out_dir, f"{league}_stats.json")
        with open(out, "w") as f:
            json.dump(combined, f, indent=2, ensure_ascii=False)
        n_players = len(p["attack"].get("overall", [])) if isinstance(p["attack"], dict) else "?"
        print(f"✓ {league:<11} {p.get('league'):<26} updated {combined['lastUpdated'][:16]}  "
              f"{n_players} players  {os.path.getsize(out) / 1e6:.1f} MB")

    if args.delete_downloads:
        for paths, _, _ in built.values():
            for path in paths.values():
                os.remove(path)
        print("Deleted the 10 downloaded files.")

    print(f"\nDone. Output in: {out_dir}")
    print(f"Next step:\n  python scripts/opta/opta_json_to_csv.py {out_dir}")


if __name__ == "__main__":
    main()
