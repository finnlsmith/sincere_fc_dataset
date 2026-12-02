"""
Scrape match details for all finished matches in a fixture file.

Usage (unchanged):
    python scrape_match_details.py <fixtures_file> <output_dir> <league_name>

Example:
    python scrape_match_details.py esp_87_2024_2025_fixtures.json raw_json/laliga_2024_2025 LaLiga

Can also be imported and called directly:
    from scrape_match_details import scrape_match_details
    result = scrape_match_details("esp_87_2024_2025_fixtures.json", "raw_json/laliga_2024_2025", "LaLiga")
    # result == {"success": n, "failed": n, "skipped": n}
"""

import json
import sys
import time
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright

DELAY = 1.5


def scrape_match_details(fixtures_filename: str, output_dir: str, league_name: str) -> dict:
    """
    Scrape match details for every finished match in data/fixtures/<fixtures_filename>,
    saving each to <output_dir>/<match_id>.json. Skips files that already exist.

    Returns {"success": n, "failed": n, "skipped": n}.
    """
    fixtures_file = Path("data/fixtures") / fixtures_filename
    out_dir       = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ─── Step 1: Load fixtures ─────────────────────────────────────────────────
    with open(fixtures_file) as f:
        fixture_data = json.load(f)

    all_matches = fixture_data["data"]["fixtures"]["allMatches"]
    finished    = [m for m in all_matches if m["status"].get("finished")]
    print(f"Loaded {fixtures_file.name}: {len(finished)} finished matches\n")

    if not finished:
        print("No finished matches to scrape.")
        return {"success": 0, "failed": 0, "skipped": 0}

    # The token is captured by opening one match page and listening for its
    # matchDetails API call. Some pages (e.g. amateur cup ties with no data)
    # never make that call, so try a few spread-out matches before giving up:
    # first, last, then evenly spaced through the list.
    picks = [0, len(finished) - 1] + [len(finished) * k // 6 for k in range(1, 6)]
    candidates = []
    for i in picks:
        if 0 <= i < len(finished) and finished[i] not in candidates:
            candidates.append(finished[i])

    # ─── Step 2: Playwright intercepts token ───────────────────────────────────
    captured = {}

    def handle_request(request):
        if "api/data/matchDetails" in request.url:
            h = request.headers
            if "x-mas" in h and not captured.get("x-mas"):
                print("✓ Intercepted x-mas token")
                captured["x-mas"]      = h["x-mas"]
                captured["cookie"]     = h.get("cookie", "")
                captured["user-agent"] = h.get("user-agent", "")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        for attempt, sample_match in enumerate(candidates, start=1):
            sample_page_url = f"https://www.fotmob.com{sample_match['pageUrl'].split('#')[0]}"
            page = context.new_page()
            page.on("request", handle_request)
            print(f"Opening {sample_page_url} to intercept token ...")
            try:
                page.goto(sample_page_url, wait_until="domcontentloaded", timeout=30000)
            except Exception as e:
                print(f"  (page load issue: {e.__class__.__name__}; checking for token anyway)")
            page.close()
            if captured.get("x-mas"):
                break
            if attempt < len(candidates):
                print(f"  No token from that page, trying another match ({attempt}/{len(candidates)}) ...")
        browser.close()

    if not captured.get("x-mas"):
        raise RuntimeError(f"Failed to capture x-mas token after trying {len(candidates)} match pages")

    def build_headers(referer):
        return {
            "accept":             "*/*",
            "accept-language":    "en-US,en;q=0.9",
            "cache-control":      "no-cache",
            "pragma":             "no-cache",
            "user-agent":         captured["user-agent"],
            "cookie":             captured["cookie"],
            "x-mas":              captured["x-mas"],
            "referer":            referer,
            "sec-ch-ua":          '"Chromium";v="148", "Google Chrome";v="148", "Not/A)Brand";v="99"',
            "sec-ch-ua-mobile":   "?0",
            "sec-ch-ua-platform": '"macOS"',
            "sec-fetch-dest":     "empty",
            "sec-fetch-mode":     "cors",
            "sec-fetch-site":     "same-origin",
        }

    # ─── Browser fetch: FotMob signs each token for one match, so load each ───
    # match's own page and keep the matchDetails response it receives.
    import json as _json, atexit
    _pw      = sync_playwright().start()
    _browser = _pw.chromium.launch(headless=True)
    _context = _browser.new_context()
    atexit.register(lambda: (_browser.close(), _pw.stop()))

    class _Resp:
        def __init__(self, status, body):
            self.status_code = status
            self.text        = body
            self.content     = body.encode("utf-8")
        def json(self):
            return _json.loads(self.text)

    def fetch_via_page(match_page_url, match_id):
        page = _context.new_page()
        try:
            with page.expect_response(
                lambda r: "api/data/matchDetails" in r.url and f"matchId={match_id}" in r.url,
                timeout=30000,
            ) as info:
                page.goto(match_page_url, wait_until="domcontentloaded", timeout=30000)
            resp = info.value
            return _Resp(resp.status, resp.text())
        except Exception as e:
            print(f"  (browser fetch issue: {e.__class__.__name__})")
            return _Resp(0, "")
        finally:
            page.close()

    # ─── Step 3: Scrape match details ──────────────────────────────────────────
    total   = len(finished)
    success = 0
    failed  = 0
    skipped = 0
    related = 0  # matches under a different competition name (playoffs, etc.) - still saved, tracked separately

    print(f"\nScraping {total} matches into {out_dir} ...\n")

    for i, match in enumerate(finished):
        match_id = match["id"]
        out_path = out_dir / f"{match_id}.json"

        if out_path.exists():
            skipped += 1
            continue

        home           = match["home"]["name"]
        away           = match["away"]["name"]
        url            = f"https://www.fotmob.com/api/data/matchDetails?matchId={match_id}"
        match_page_url = f"https://www.fotmob.com{match['pageUrl'].split('#')[0]}"

        try:
            r = fetch_via_page(f"https://www.fotmob.com{match['pageUrl']}", match_id)  # keep #matchId so rematches load the right game

            if r.status_code != 200:
                print(f"[{i+1}/{total}] ✗ HTTP {r.status_code}: {match_id} — {home} vs {away}")
                failed += 1
                continue

            data          = r.json()
            league        = data.get("general", {}).get("leagueName")
            finished_flag = data.get("general", {}).get("finished")

            if not finished_flag:
                print(f"[{i+1}/{total}] ✗ Not actually finished: {match_id} — {home} vs {away}")
                failed += 1
                continue

            with open(out_path, "w") as f:
                json.dump({"pageProps": data}, f)

            if league != league_name:
                print(f"[{i+1}/{total}] ⚑ Related competition saved (league='{league}'): {home} vs {away} ({match_id})")
                related += 1
            else:
                print(f"[{i+1}/{total}] ✓ {home} vs {away} ({match_id})")
                success += 1

        except Exception as e:
            print(f"[{i+1}/{total}] ✗ Error on {match_id}: {e}")
            failed += 1

        time.sleep(DELAY)

    print(f"\nDone. ✓ {success} saved | ⚑ {related} related-competition | ✗ {failed} failed | ⏭ {skipped} skipped")
    return {"success": success, "failed": failed, "skipped": skipped, "related_competition": related}


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: python scrape_match_details.py <fixtures_file> <output_dir> <league_name>")
        sys.exit(1)

    try:
        scrape_match_details(sys.argv[1], sys.argv[2], sys.argv[3])
    except Exception as e:
        print(f"✗ {e}")
        sys.exit(1)
