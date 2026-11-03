"""
European pipeline (UCL + UEL) — one command that runs the standalone copies
in scripts/europe/ in order: Opta -> WhoScored -> FotMob -> identity. It
imports ONLY the europe copies, never the domestic scripts.

Run from the repo root (sincere_fc_dataset/), after the midweek round has
fully finished (UCL Tue/Wed, UEL Thu):

    python scripts/europe/run_europe_pipeline.py                 # everything
    python scripts/europe/run_europe_pipeline.py --steps fotmob  # one step
    python scripts/europe/run_europe_pipeline.py --steps identity
    python scripts/europe/run_europe_pipeline.py --dry-run       # show plan only

`identity` picks up the LATEST europe-parsed folders on disk, so it works
whether or not the scrape steps ran in the same invocation. Each script in
scripts/europe/ can also be run on its own, exactly like the domestic ones.

UECL is excluded: Opta and WhoScored have no UECL player stats (checked
2026-10-13); its IDs are kept, commented out, in the copies.
"""

import argparse
import glob
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

REPO_ROOT_MARKER = Path("reference_data/master_player_table.csv")
EUROPE_SCRIPTS = Path(__file__).resolve().parent  # scripts/europe/ — the standalone copies only
for sub in ("opta", "whoscored", "fotmob", "identity"):
    sys.path.insert(0, str(EUROPE_SCRIPTS / sub))

SEASON_FOTMOB = "2026/2027"
SEASON_SLUG = "2026_2027"

# Opta tmcl values and WhoScored stageIds live in the europe copies themselves
# (scripts/europe/opta/grab_data_from_opta_api_europe.py and
# scripts/europe/whoscored/whoscored_scrape_europe.py) — edit them there.

# Name Opta itself puts in the parsed filename ("<league>_<timestamp>_merged_df_clean.csv")
OPTA_FILE_LEAGUE = {"UCL": "UEFA Champions League", "UEL": "UEFA Europa League"}

# ─── FotMob (names are unique in master_leagues.json — no "(XXX)" needed) ────
FOTMOB_COMPS = {
    "UCL":  {"name": "Champions League",  "key": "int_42"},
    "UEL":  {"name": "Europa League",     "key": "int_73"},
    # "UECL": {"name": "Conference League", "key": "int_10216"},  # FotMob has it, but no stats elsewhere
}

IDENTITY_COMPS = ["UCL", "UEL"]

TODAY = datetime.now().strftime("%Y-%m-%d")


def banner(text):
    print(f"\n{'=' * 70}\n{text}\n{'=' * 70}")


# ─── Steps ───────────────────────────────────────────────────────────────────

def step_opta(dry_run):
    banner("OPTA — UCL, UEL")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    raw_dir = f"data/opta/raw/opta_raw_europe_{ts}"
    parsed_dir = f"data/opta/parsed/opta_parsed_europe_{TODAY}"
    print(f"raw -> {raw_dir}\nparsed -> {parsed_dir}")
    if dry_run:
        return
    from grab_data_from_opta_api_europe import scrape_opta
    from opta_json_to_csv_europe import opta_json_to_csv
    scrape_opta(raw_dir)
    opta_json_to_csv(raw_dir, parsed_dir)


def step_whoscored(dry_run):
    banner("WHOSCORED — UCL, UEL")
    raw_dir = f"data/whoscored/raw/whoscored_raw_json_europe_{TODAY}"
    parsed_dir = f"data/whoscored/parsed/parsed_whoscored_europe_{TODAY}"
    print(f"raw -> {raw_dir}\nparsed -> {parsed_dir}")
    if dry_run:
        return
    from whoscored_scrape_europe import scrape_whoscored
    from parse_whoscored_jsons_europe import parse_whoscored_jsons
    scrape_whoscored(raw_dir)
    parse_whoscored_jsons(raw_dir, parsed_dir)


def step_fotmob(dry_run):
    banner("FOTMOB — UCL, UEL")
    if not dry_run:
        from fotmob_fetch_fixtures_europe import fetch_fixtures
        from fotmob_scrape_match_details_europe import scrape_match_details
        from fotmob_json_to_csv_europe import fotmob_json_to_csv

    results = {}
    for comp, cfg in FOTMOB_COMPS.items():
        raw_dir = f"data/fotmob/raw/{cfg['key']}_{SEASON_SLUG}"
        print(f"\n--- {comp}: {cfg['name']} (expect key={cfg['key']}) -> {raw_dir}")
        if dry_run:
            continue
        try:
            fixtures_path = fetch_fixtures(cfg["name"], SEASON_FOTMOB)
            if not fixtures_path.name.startswith(cfg["key"] + "_"):
                raise RuntimeError(f"FotMob resolved to {fixtures_path.name}, expected key {cfg['key']} — "
                                   f"check master_leagues.json before trusting this output")
            scrape_match_details(fixtures_path.name, raw_dir, cfg["name"])
            fotmob_json_to_csv(raw_dir)  # also splits out any qualifier rows
            results[comp] = "ok"
        except Exception as e:
            print(f"✗ {comp} failed: {e}")
            results[comp] = f"FAILED: {e}"
    if results:
        print("\nFotMob summary:")
        for k, v in results.items():
            print(f"  {k}: {v}")


def latest(pattern: str) -> str | None:
    hits = sorted(glob.glob(pattern))
    return hits[-1] if hits else None


def step_identity(dry_run):
    banner("IDENTITY — UCL, UEL")
    if not dry_run:
        from match_players_to_master_europe import build_crosswalk
        from reconcile_new_players_europe import reconcile_new_players
        from build_player_legend_europe import build_player_legend

    master = str(REPO_ROOT_MARKER)
    opta_dir = latest("data/opta/parsed/opta_parsed_europe_*")
    ws_dir = latest("data/whoscored/parsed/parsed_whoscored_europe_*")

    for comp in IDENTITY_COMPS:
        key = FOTMOB_COMPS[comp]["key"]
        opta_csv = latest(f"{opta_dir}/{OPTA_FILE_LEAGUE[comp]}_*_merged_df_clean.csv") if opta_dir else None
        ws_csv = latest(f"{ws_dir}/{comp}_*_player_meta.csv") if ws_dir else None
        fm_csv = latest(f"data/fotmob/parsed/*/{key}_{SEASON_SLUG}/player_stats.csv")

        # Date the outputs by the FotMob parse date (the matchday snapshot)
        date = Path(fm_csv).parent.parent.name if fm_csv else TODAY
        crosswalk = f"crosswalk_{comp}_{date}.csv"
        reconciled = f"reconciled_{comp}_{date}.csv"
        legend = f"legend_{comp}_{date}.csv"

        print(f"\n--- {comp}")
        print(f"  opta:      {opta_csv}\n  whoscored: {ws_csv}\n  fotmob:    {fm_csv}")
        print(f"  -> {crosswalk}, {reconciled}, {legend}")
        missing = [n for n, p in [("opta", opta_csv), ("whoscored", ws_csv), ("fotmob", fm_csv)] if not p]
        if missing:
            print(f"  ✗ skipping {comp}: no parsed {', '.join(missing)} file found")
            continue
        if dry_run:
            continue
        build_crosswalk(master, opta_csv, ws_csv, fm_csv, crosswalk, None)
        reconcile_new_players(master, opta_csv, ws_csv, fm_csv, reconciled, None)
        build_player_legend(crosswalk, reconciled, legend, master)


STEPS = {"opta": step_opta, "whoscored": step_whoscored, "fotmob": step_fotmob, "identity": step_identity}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--steps", default="opta,whoscored,fotmob,identity",
                    help="comma-separated subset of: " + ", ".join(STEPS))
    ap.add_argument("--dry-run", action="store_true", help="print the plan and paths without scraping")
    args = ap.parse_args()

    if not REPO_ROOT_MARKER.exists():
        sys.exit("Run this from the repo root (sincere_fc_dataset/) — reference_data/ not found here.")

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    bad = [s for s in steps if s not in STEPS]
    if bad:
        sys.exit(f"Unknown step(s): {bad}. Choose from {list(STEPS)}")

    for s in STEPS:  # always run in pipeline order
        if s in steps:
            STEPS[s](args.dry_run)

    banner("DONE")


if __name__ == "__main__":
    main()
