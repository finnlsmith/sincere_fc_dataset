"""
EUROPEAN PIPELINE COPY of scripts/opta/grab_data_from_opta_api_2.py.
Scrape Opta stats (via theanalyst.com's public API) for the UCL and UEL.

Usage (from repo root):
    python scripts/europe/opta/grab_data_from_opta_api_europe.py
    # -> data/opta/raw/opta_raw_europe_<YYYYMMDD_HHMMSS>/
"""

import json
import sys
from datetime import datetime
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

URL = "https://theanalyst.com/wp-json/sdapi/v1/soccerdata/tournamentstats"

# EUROPEAN COPY — tmcl values confirmed live 2026-10-13 (36 teams each =
# league phase only; qualifiers not included). Only tmcl is sent, same as
# the domestic version.
LEAGUES = {
    "UCL": ("99jev9kv55deht65t6myggxlg", "https://theanalyst.com/competition/uefa-champions-league/stats"),
    "UEL": ("1rpi0q64a7kut2wiuvecmgbv8", "https://theanalyst.com/competition/uefa-europa-league/stats"),
    # UECL: page exposes this tmcl but the API returns an EMPTY player list
    # (which would also crash opta_json_to_csv_europe.py). Leave off unless
    # that changes.
    # "UECL": ("acatl9aedc5l4im3r8l890y6s", "https://theanalyst.com/competition/uefa-conference-league/stats"),
}


def scrape_opta(output_dir: str | None = None) -> Path:
    if output_dir is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = f"data/opta/raw/opta_raw_europe_{timestamp}"

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()  # shared across all leagues

        for league_name, (tmcl_id, league_url) in LEAGUES.items():
            print(f"Getting data for {league_name}...")
            page = context.new_page()

            try:
                # Use "domcontentloaded" instead of "networkidle" — this page
                # carries heavy continuous ad-tech traffic (prebid, tracking
                # pixels) that may never go fully idle within the timeout.
                # wait_for_selector below is the real signal that the page
                # (and its API call) actually finished loading.
                page.goto(league_url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_selector("table", timeout=20000)
            except Exception as e:
                print(f"  ✗ Page load failed: {e}")
                results[league_name] = f"failed (page load: {e})"
                page.close()
                continue

            cookies = {c["name"]: c["value"] for c in context.cookies() if "theanalyst.com" in c["domain"]}
            user_agent = page.evaluate("() => navigator.userAgent")
            page.close()

            headers = {
                "accept": "application/json, text/plain, */*",
                "accept-language": "en-US,en;q=0.9",
                "user-agent": user_agent,
                "referer": league_url,
                "sec-fetch-dest": "empty",
                "sec-fetch-mode": "cors",
                "sec-fetch-site": "same-origin",
            }

            # Only tmcl, nothing else (same as domestic).
            params = {"tmcl": tmcl_id}

            try:
                r = requests.get(URL, params=params, cookies=cookies, headers=headers, timeout=30)
            except requests.RequestException as e:
                print(f"  ✗ Request failed: {e}")
                results[league_name] = f"failed ({e})"
                continue

            if r.status_code == 200:
                data = r.json()
                if "player" not in data:
                    print(f"  ⚠️  200 OK but response missing 'player' key")
                filename = out_dir / f"{league_name}_stats.json"
                with open(filename, "w") as f:
                    json.dump(data, f, indent=2)
                print(f"  ✓ Saved: {filename}")
                results[league_name] = "success"
            else:
                print(f"  ✗ HTTP {r.status_code}")
                results[league_name] = f"failed (HTTP {r.status_code})"

        browser.close()

    print("\nSummary:")
    for league, status in results.items():
        print(f"  {league}: {status}")

    return out_dir


if __name__ == "__main__":
    output_dir = sys.argv[1] if len(sys.argv) > 1 else None
    scrape_opta(output_dir)
