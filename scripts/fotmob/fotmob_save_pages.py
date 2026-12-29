#!/usr/bin/env python3
"""Collect FotMob fixtures + match details by browsing in your own Chrome.

FotMob refuses headless Chromium and replayed requests (HTTP 403 since
2026-12-18) but still serves a normal Chrome window. This works the same way
as whoscored_save_pages.py: it opens each page in YOUR Chrome, like you would,
and reads the data the page itself already holds (the __NEXT_DATA__ block in
the page). No tokens, no replayed requests, no headless browser. If FotMob
shows a "verify you are human" page the script stops and waits for you to
solve it in Chrome - it never tries to get past it.

Output is identical to the old pipeline, so fotmob_json_to_csv.py and identity
need no changes:
    data/fixtures/<key>_2026_2027_fixtures.json
    data/fotmob/raw/<key>_2026_2027/<match_id>.json      ({"pageProps": ...})

One-time setup in Chrome: menu bar View > Developer > "Allow JavaScript from
Apple Events". (No Accessibility permission needed; nothing is typed.)
Leave Chrome alone while it runs. Ctrl+C stops it; re-running skips what is saved.

Usage (from sincere_fc_dataset/):
    python3 scripts/fotmob/fotmob_save_pages.py --probe            # test first
    python3 scripts/fotmob/fotmob_save_pages.py --fixtures         # 5 league pages
    python3 scripts/fotmob/fotmob_save_pages.py --matches          # new finished matches
    python3 scripts/fotmob/fotmob_save_pages.py                    # both
    python3 scripts/fotmob/fotmob_save_pages.py --leagues eng_47 esp_87 --limit 3
Then, as before:
    python3 scripts/fotmob/fotmob_json_to_csv.py data/fotmob/raw/esp_87_2026_2027
"""
import argparse, json, re, subprocess, sys, time
from pathlib import Path

DATASET = Path(__file__).resolve().parents[2]
FIXTURES_DIR = DATASET / "data" / "fixtures"
RAW_DIR = DATASET / "data" / "fotmob" / "raw"
MASTER = DATASET / "reference_data" / "master_leagues.json"
SEASON = "2026/2027"
SEASON_SLUG = SEASON.replace("/", "_")

# key -> (league id, country, name used for the "related competition" label)
COMPETITIONS = {
    "esp_87": (87, "ESP", "LaLiga"),
    "eng_47": (47, "ENG", "Premier League"),
    "ita_55": (55, "ITA", "Serie A"),
    "fra_53": (53, "FRA", "Ligue 1"),
    "ger_54": (54, "GER", "Bundesliga"),
}

CHROME = 'tell application "Google Chrome"'


def osa(script: str) -> str:
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"AppleScript error: {r.stderr.strip()}\n"
                 "If it mentions JavaScript from Apple Events: in Chrome choose "
                 "View > Developer > Allow JavaScript from Apple Events.")
    return r.stdout.rstrip("\n")


def as_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def page_js(js: str) -> str:
    return osa(f"{CHROME} to execute active tab of front window javascript {as_str(js)}")


def open_page(url: str, wait_ready: float = 25.0):
    """Open url in Chrome; return (title, next_data_text or '') once loaded."""
    osa(f"{CHROME}\nactivate\nopen location {as_str(url)}\nend tell")
    time.sleep(1.0)
    for _ in range(60):
        if osa(f"{CHROME} to return loading of active tab of front window") == "false":
            break
        time.sleep(0.5)
    deadline = time.time() + wait_ready
    title, nd = "", ""
    while time.time() < deadline:
        title = page_js("document.title")
        nd = page_js("(document.getElementById('__NEXT_DATA__')||{}).textContent||''")
        if nd:
            break
        time.sleep(1.0)
    return title, nd


def close_tab():
    osa(f"{CHROME} to close active tab of front window")


def looks_like_challenge(title: str) -> bool:
    t = title.lower()
    return any(k in t for k in ("just a moment", "verify", "attention required", "access denied", "403"))


def find_dict(obj, needed):
    """First dict (depth-first) containing all keys in `needed`."""
    if isinstance(obj, dict):
        if all(k in obj for k in needed):
            return obj
        for v in obj.values():
            r = find_dict(v, needed)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_dict(v, needed)
            if r is not None:
                return r
    return None


def get_data(url: str, needed, tries: int = 3):
    """Open url, return the page-data dict that has the `needed` keys, or None."""
    for attempt in range(1, tries + 1):
        title, nd = open_page(url)
        close_tab()
        if looks_like_challenge(title) or (not nd and "verify" in title.lower()):
            input(f"\n!! FotMob is showing a check ({title!r}). Open the page in Chrome, "
                  f"complete it yourself, then press Enter here to retry. ")
            continue
        if nd:
            try:
                found = find_dict(json.loads(nd), needed)
            except json.JSONDecodeError:
                found = None
            if found is not None:
                return found
        print(f"   !! attempt {attempt}/{tries}: page had no usable data (title={title!r}); retrying in 10s")
        time.sleep(10)
    return None


def league_slug(league_id: int) -> str:
    for l in json.loads(MASTER.read_text()):
        if l["id"] == league_id:
            return re.sub(r"[^a-z0-9]+", "-", l["name"].lower()).strip("-")
    sys.exit(f"league id {league_id} not in {MASTER}")


def fixtures_path(key: str) -> Path:
    return FIXTURES_DIR / f"{key}_{SEASON_SLUG}_fixtures.json"


def league_url(league_id: int) -> str:
    return (f"https://www.fotmob.com/leagues/{league_id}/overview/"
            f"{league_slug(league_id)}?season={SEASON.replace('/', '-')}")


def fetch_fixtures(key: str, write: bool = True):
    league_id, country, name = COMPETITIONS[key]
    print(f"{key}: opening league page")
    data = get_data(league_url(league_id), ["details", "fixtures"])
    if data is None:
        sys.exit(f"{key}: could not read league data from the page")
    sel = data.get("details", {}).get("selectedSeason", "")
    allm = data["fixtures"]["allMatches"]
    fin = [m for m in allm if m["status"].get("finished")]
    print(f"   season {sel}: {len(fin)} finished | {len(allm) - len(fin)} upcoming")
    if sel != SEASON:
        sys.exit(f"{key}: page gave season {sel!r}, wanted {SEASON!r} - not saving")
    out = {"meta": {"league_key": key, "league_id": league_id, "league_name": name,
                    "country": country, "requested_season": SEASON, "selected_season": sel,
                    "finished_count": len(fin), "upcoming_count": len(allm) - len(fin)},
           "data": data}
    path = fixtures_path(key)
    if write:
        if path.exists():
            old = json.loads(path.read_text())["meta"]["finished_count"]
            if len(fin) < old:
                sys.exit(f"{key}: page shows {len(fin)} finished but saved file has {old} - not overwriting")
        path.write_text(json.dumps(out))
        print(f"   saved {path.relative_to(DATASET)}")
    return out


KEEP_KEYS = ["general", "header", "nav", "ongoing", "hasPendingVAR", "content", "seo"]


def trim(data):
    """Keep only the keys the old matchDetails files had."""
    return {k: data[k] for k in KEEP_KEYS if k in data}


def diff_paths(a, b, path="", out=None, limit=25):
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a: out.append(f"{path}/{k}: only in new")
            elif k not in b: out.append(f"{path}/{k}: only in old")
            else: diff_paths(a[k], b[k], f"{path}/{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b): out.append(f"{path}: list length old {len(a)} new {len(b)}")
        else:
            for i, (x, y) in enumerate(zip(a, b)): diff_paths(x, y, f"{path}[{i}]", out, limit)
    elif a != b:
        out.append(f"{path}: old {str(a)[:60]!r} new {str(b)[:60]!r}")
    return out[:limit]


def match_urls(match):
    """Addresses to try, in order. The plain #id form is served the page's default
    game for the pair (two legs share one address); the ?matchId= form tells
    the server which game we want."""
    base = "https://www.fotmob.com" + match["pageUrl"].split("#")[0]
    mid = match["id"]
    return [base + "#" + mid, f"{base}?matchId={mid}#{mid}"]


def fetch_match(match, out_dir: Path, write: bool = True):
    mid = match["id"]
    why = "no data"
    for n, url in enumerate(match_urls(match), 1):
        data = get_data(url, ["general", "content"])
        if data is None:
            why = "no data"
            continue
        g = data.get("general", {})
        if str(g.get("matchId")) != str(mid):
            why = f"page was for match {g.get('matchId')}, wanted {mid} (address form {n} of 2)"
            continue
        if not g.get("finished"):
            return None, "not finished"
        if write:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{mid}.json").write_text(json.dumps({"pageProps": trim(data)}))
        if n > 1:
            print(f"   (needed address form {n})")
        return data, g.get("leagueName")
    return None, why


def run_matches(keys, limit, gap):
    done = 0
    for key in keys:
        fx = fixtures_path(key)
        if not fx.exists():
            print(f"{key}: no fixtures file - run --fixtures first")
            continue
        out_dir = RAW_DIR / f"{key}_{SEASON_SLUG}"
        name = COMPETITIONS[key][2]
        fin = [m for m in json.loads(fx.read_text())["data"]["fixtures"]["allMatches"]
               if m["status"].get("finished")]
        todo = [m for m in fin if not (out_dir / f"{m['id']}.json").exists()]
        print(f"{key}: {len(fin)} finished, {len(fin) - len(todo)} already saved, {len(todo)} to do")
        for i, m in enumerate(todo, 1):
            if limit and done >= limit:
                print("limit reached"); return
            label = f"{m['home']['name']} v {m['away']['name']} ({m['id']})"
            data, info = fetch_match(m, out_dir)
            if data is None:
                print(f"[{i}/{len(todo)}] !! {label}: {info} - stopping")
                sys.exit(1)
            flag = "" if info == name else f"  [related competition: {info}]"
            print(f"[{i}/{len(todo)}] {label}{flag}")
            done += 1
            time.sleep(gap)


def probe():
    """Read-only test: nothing is written into data/."""
    key = "esp_87"
    out = fetch_fixtures(key, write=False)
    fin = [m for m in out["data"]["fixtures"]["allMatches"] if m["status"].get("finished")]
    old = fixtures_path(key)
    if old.exists():
        print(f"   saved file has {json.loads(old.read_text())['meta']['finished_count']} finished")
    have = [m for m in fin if (RAW_DIR / f"{key}_{SEASON_SLUG}" / f"{m['id']}.json").exists()]
    # Test against the most recent match collected by the OLD route (saved before
    # today): FotMob serves the leg of a pair closest to today, so old games fail.
    import datetime as _dt
    today = _dt.date.today()
    def saved_before_today(x):
        f = RAW_DIR / f"{key}_{SEASON_SLUG}" / f"{x['id']}.json"
        return f.exists() and _dt.date.fromtimestamp(f.stat().st_mtime) < today
    old_route = [x for x in fin if saved_before_today(x)]
    m = max(old_route, key=lambda x: x["status"]["utcTime"]) if old_route else fin[-1]
    print(f"match page test: {m['home']['name']} v {m['away']['name']} ({m['id']})")
    data, info = fetch_match(m, RAW_DIR, write=False)
    if data is None:
        sys.exit(f"   match page failed: {info}")
    print(f"   page data keys: {sorted(data.keys())}")
    ref = RAW_DIR / f"{key}_{SEASON_SLUG}" / f"{m['id']}.json"
    if ref.exists():
        old_d = json.loads(ref.read_text())["pageProps"]
        print("   same keys after trimming:", sorted(old_d) == sorted(trim(data)))
        for sec in ("playerStats", "shotmap", "stats"):
            dd = diff_paths(old_d["content"].get(sec), data["content"].get(sec), "/" + sec)
            print(f"   parser section {sec}: {'IDENTICAL' if not dd else str(len(dd)) + ' differences'}")
            for line in dd[:8]:
                print("      ", line)
        d = diff_paths(old_d, trim(data))
        print(f"   {len(d)}{'+' if len(d) >= 25 else ''} differences between saved file and new page:")
        for line in d:
            print("    ", line)
    print("probe done - nothing was written to data/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="read-only test on LaLiga")
    ap.add_argument("--fixtures", action="store_true")
    ap.add_argument("--matches", action="store_true")
    ap.add_argument("--leagues", nargs="+", choices=list(COMPETITIONS))
    ap.add_argument("--limit", type=int, help="max matches to save this run")
    ap.add_argument("--gap", type=float, default=3.0, help="seconds between pages")
    a = ap.parse_args()
    if a.probe:
        return probe()
    keys = a.leagues or list(COMPETITIONS)
    both = not (a.fixtures or a.matches)
    if a.fixtures or both:
        for k in keys:
            fetch_fixtures(k)
            time.sleep(a.gap)
    if a.matches or both:
        run_matches(keys, a.limit, a.gap)
    print("done")


if __name__ == "__main__":
    main()
