#!/usr/bin/env python3
"""Save the WhoScored season-stat feeds by driving your own Chrome (Cmd+S).

Replaces the manual "open link, Cmd+S" routine. For each of the 65 feeds
(5 leagues x 13 collections) it opens the URL in Chrome, presses Cmd+S, saves
into data/whoscored/raw/whoscored_raw_json_<date>/ and converts the saved page
to clean JSON (same filenames as whoscored_scrape_update_2.py produces).
Files already in the folder are skipped, so it is safe to stop and re-run.

Usage (from sincere_fc_dataset/):
    python3 scripts/whoscored/whoscored_save_pages.py --dry-run
    python3 scripts/whoscored/whoscored_save_pages.py --limit 1   # test one first
    python3 scripts/whoscored/whoscored_save_pages.py             # all of them
    python3 scripts/whoscored/whoscored_save_pages.py --parse     # ...then parse too
    python3 scripts/whoscored/whoscored_save_pages.py --date 2026-12-04
    python3 scripts/whoscored/whoscored_save_pages.py --leagues EPL LaLiga --parse

One-time setup: System Settings > Privacy & Security > Accessibility -> tick the
app you run this from. Don't touch keyboard/mouse while it runs. Ctrl+C stops it.

If a new season starts: update LEAGUES (stageId, season) below - same values as
whoscored_scrape_update_2.py.
"""
import argparse, json, subprocess, sys, time
from datetime import datetime
from pathlib import Path

DATASET = Path(__file__).resolve().parents[2]          # .../sincere_fc_dataset
RAW_ROOT = DATASET / "data" / "whoscored" / "raw"
PARSE_SCRIPT = Path(__file__).with_name("parse_whoscored_jsons.py")

LEAGUES = {  # same as whoscored_scrape_update_2.py
    "EPL":        {"stageId": 25544, "players": 560, "season": "2026_27"},
    "SerieA":     {"stageId": 25518, "players": 600, "season": "2026_27"},
    "Ligue1":     {"stageId": 25554, "players": 555, "season": "2026_27"},
    "LaLiga":     {"stageId": 25662, "players": 595, "season": "2026_27"},
    "Bundesliga": {"stageId": 25666, "players": 510, "season": "2026_27"},
}
COLLECTIONS = [
    ("goals", "situations"), ("shots", "situations"), ("dribbles", "success"),
    ("possession-loss", "type"), ("passes", "type"), ("key-passes", "type"),
    ("passes", "length"), ("key-passes", "length"), ("tackles", "success"),
    ("interception", "success"), ("blocks", "type"), ("clearances", "success"),
    ("aerial", "success"),
]
BASE_API = (
    "https://www.whoscored.com/statisticsfeed/1/getplayerstatistics"
    "?category={category}&subcategory={subcategory}&statsAccumulationType=2"
    "&isCurrent=true&stageId={stageId}&tournamentOptions=2&sortBy=Rating"
    "&positionOptions=%27FW%27,%27AML%27,%27AMC%27,%27AMR%27,"
    "%27ML%27,%27MC%27,%27MR%27,%27DMC%27,%27DL%27,"
    "%27DC%27,%27DR%27,%27GK%27,%27Sub%27"
    "&timeOfTheGameEnd=5&timeOfTheGameStart=0&page=1"
    "&numberOfPlayersToPick={players}"
)


def all_links(only=None):
    for league, cfg in LEAGUES.items():
        if only and league not in only:
            continue
        for cat, sub in COLLECTIONS:
            url = BASE_API.format(category=cat, subcategory=sub,
                                  stageId=cfg["stageId"], players=cfg["players"])
            yield f"{league}_{cfg['season']}_{cat}_{sub}.json", url


def osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"AppleScript error: {r.stderr.strip()}\n"
                 "(If it mentions 'not allowed to send keystrokes', grant Accessibility access.)")
    return r.stdout.strip()


def convert(out: Path, name: str) -> bool:
    """Chrome saves the feed as <name>.html (JSON wrapped in HTML). Pull the JSON out."""
    src = out / (name + ".html")
    if not src.exists():
        return False
    t = src.read_text(errors="replace")
    i = t.index("{", t.index("<body"))
    data, _ = json.JSONDecoder().raw_decode(t[i:])
    (out / name).write_text(json.dumps(data))
    src.unlink()
    return True


def repair_truncated(out: Path, name: str) -> bool:
    """If Chrome dropped the first characters of the typed filename, find the
    saved file (name is a tail of the expected one) and rename it."""
    cands = [p for p in out.glob("*.html")
             if (name + ".html").endswith(p.name) and p.name != name + ".html"
             and len(p.name) >= 12]
    if len(cands) != 1:
        return False
    print(f"   (fixing truncated name {cands[0].name} -> {name}.html)")
    cands[0].rename(out / (name + ".html"))
    return True


def save_page(out: Path, url: str, filename: str, load_wait: float):
    chrome = 'tell application "Google Chrome"'
    osa(f'{chrome}\nactivate\nopen location "{url}"\nend tell')
    time.sleep(1.0)
    for _ in range(60):  # wait for the tab to finish loading (max ~30s)
        if osa(f'{chrome} to return loading of active tab of front window') == "false":
            break
        time.sleep(0.5)
    time.sleep(load_wait)
    osa(f'''tell application "System Events" to tell process "Google Chrome"
keystroke "s" using command down
delay 1.5
keystroke "g" using {{command down, shift down}}
delay 0.8
keystroke "{out}"
delay 0.5
key code 36
delay 1.5
keystroke "a" using command down
delay 0.6
keystroke "{filename}"
delay 0.8
key code 36
delay 1.5
end tell''')
    osa(f'{chrome} to close active tab of front window')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"),
                    help="folder date (default: today)")
    ap.add_argument("--leagues", nargs="+", metavar="LEAGUE",
                    help=f"only these leagues (default: all). Choices: {' '.join(LEAGUES)}")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--parse", action="store_true", help="run the parser when finished")
    ap.add_argument("--wait", type=float, default=2.0, help="extra seconds after page load")
    ap.add_argument("--gap", type=float, default=4.0, help="seconds between pages")
    a = ap.parse_args()

    out = RAW_ROOT / f"whoscored_raw_json_{a.date}"
    if a.leagues:
        bad = [l for l in a.leagues if l not in LEAGUES]
        if bad:
            sys.exit(f"unknown league(s) {bad}; choose from {list(LEAGUES)}")
    links = list(all_links(a.leagues))
    if out.exists():
        for f, _ in links:  # convert any pages saved earlier
            try:
                convert(out, f)
            except Exception as e:
                print(f"skip converting {f}: {e}")
    todo = [(f, u) for f, u in links if not (out / f).exists()]
    print(f"{out}\n{len(links)} links, {len(links) - len(todo)} already saved, {len(todo)} to do")
    if a.limit:
        todo = todo[: a.limit]
    if not a.dry_run:
        out.mkdir(parents=True, exist_ok=True)
    for i, (f, u) in enumerate(todo, 1):
        print(f"[{i}/{len(todo)}] {f}")
        if a.dry_run:
            continue
        ok = False
        for attempt in range(1, 4):  # WhoScored sometimes answers 502/Cloudflare errors: retry
            save_page(out, u, f, a.wait)
            try:
                repair_truncated(out, f)
                ok = convert(out, f) or (out / f).exists()
            except Exception as e:
                print(f"   !! could not read JSON from saved page: {e}")
            if ok:
                break
            print(f"   !! attempt {attempt}/3 failed (error page or missed save); "
                  f"waiting 15s then retrying")
            time.sleep(15)
        if not ok:
            print(f"   !! {f} still missing in {out} after 3 attempts - stopping")
            sys.exit(1)
        time.sleep(a.gap)
    print("done")
    if a.parse and not a.dry_run:
        missing = [f for f, _ in links if not (out / f).exists()]
        if missing:
            sys.exit(f"not parsing: {len(missing)} files still missing")
        subprocess.run([sys.executable, str(PARSE_SCRIPT), str(out),
                        str(DATASET / "data" / "whoscored" / "parsed" / f"parsed_whoscored_{a.date}")],
                       check=True)


if __name__ == "__main__":
    main()
