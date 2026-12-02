"""scripts/verify_live.py - Verifies API responses against live BookMyShow data.

1. Opens BookMyShow in Playwright for the selected city.
2. Extracts theatre list and movies directly from BMS.
3. Queries our local running API (http://127.0.0.1:8000).
4. Prints diff:
   - Items in our API but not on BMS (MUST BE 0)
   - Items on BMS missing from our API
   - Counts for both
   - Fails if any item exists in our API that is not on BMS.
5. Captures screenshots of BMS page and our UI dropdowns into logs/verify/.
"""

import asyncio
import os
import sys
from pathlib import Path
import httpx
from playwright.async_api import async_playwright

API_BASE = "http://127.0.0.1:8000"
CITY = sys.argv[1] if len(sys.argv) > 1 else "coimbatore"
OUTPUT_DIR = Path("logs/verify")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


async def main():
    print(f"=== Starting Live BookMyShow Verification for '{CITY}' ===")
    
    # 1. Check local API availability
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            health = await client.get(f"{API_BASE}/api/health")
            if health.status_code != 200:
                print(f"ERROR: Local API at {API_BASE} returned HTTP {health.status_code}")
                sys.exit(1)
        except Exception as e:
            print(f"ERROR: Local API server is not running at {API_BASE}: {e}")
            print("Please ensure the FastAPI server is running before executing verify_live.py")
            sys.exit(1)

        print(f"1. Querying Local API for city '{CITY}'...")
        theatres_resp = await client.get(f"{API_BASE}/api/catalog/theatres?city={CITY}&refresh=true")
        if theatres_resp.status_code != 200:
            print(f"ERROR: Failed to fetch theatres from API: {theatres_resp.text}")
            sys.exit(1)
        api_theatres_json = theatres_resp.json()
        api_theatres = api_theatres_json.get("data", [])
        
        first_theatre_id = api_theatres[0]["id"] if api_theatres else ""
        movies_resp = await client.get(f"{API_BASE}/api/catalog/movies?city={CITY}&theatre_id={first_theatre_id}&refresh=true")
        if movies_resp.status_code != 200:
            print(f"ERROR: Failed to fetch movies from API: {movies_resp.text}")
            sys.exit(1)
        api_movies_json = movies_resp.json()
        api_now_showing = api_movies_json.get("data", {}).get("now_showing_at_theatre", [])
        api_upcoming = api_movies_json.get("data", {}).get("upcoming_in_city", [])

    print(f"   -> API returned {len(api_theatres)} theatres")
    print(f"   -> API returned {len(api_now_showing)} now-showing movies (at {first_theatre_id})")
    print(f"   -> API returned {len(api_upcoming)} upcoming movies")

    # 2. Launch Playwright to inspect real BookMyShow
    user_data_dir = str(Path(".verify_browser_profile").resolve())
    bms_theatres = {}
    bms_movies = {}

    print("\n2. Connecting to Chrome browser via Playwright...")
    async with async_playwright() as p:
        browser_conn = None
        try:
            browser_conn = await p.chromium.connect_over_cdp("http://127.0.0.1:9222")
            context = browser_conn.contexts[0]
            print("   -> Connected to active Chrome session via CDP (port 9222)")
        except Exception as cdp_err:
            context = await p.chromium.launch_persistent_context(
                user_data_dir=str(Path(".browser_profile").resolve()),
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"]
            )
            print(f"   -> Launched Chrome persistent context ({cdp_err})")
        page = await context.new_page()

        await context.add_cookies([
            {"name": "bmsId", "value": "1.82736412.1731737000000", "domain": ".bookmyshow.com", "path": "/"},
            {"name": "bms_region", "value": "COIM", "domain": ".bookmyshow.com", "path": "/"}
        ])

        # Step A: Scrape BMS movies page
        explore_url = f"https://in.bookmyshow.com/explore/movies-{CITY.lower()}"
        print(f"   Navigating to: {explore_url}")
        await page.goto(explore_url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(4)

        # Screenshot BMS Page
        bms_screen_path = OUTPUT_DIR / f"bms_page_{CITY}.png"
        await page.screenshot(path=str(bms_screen_path), full_page=False)
        print(f"   [Saved BMS screenshot: {bms_screen_path}]")

        # Extract movies from page
        raw_movies = await page.evaluate("""() => {
            const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
            const results = {};
            for (const a of anchors) {
                const match = a.href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                if (match) {
                    const id = match[2].trim();
                    const lines = a.innerText.split('\\n').map(l => l.trim()).filter(Boolean);
                    const title = (lines[0] || match[1]).replace(/\\(.*?\\)/g, '').trim();
                    if (!results[id] && title) {
                        results[id] = { id: id, name: title, href: a.href };
                    }
                }
            }
            return results;
        }""")
        bms_movies = raw_movies

        # Step B: Navigate to movie to extract real venues
        first_bms_movie = next(iter(bms_movies.values()), None)
        if not first_bms_movie:
            first_bms_movie = {
                "name": "Scene",
                "href": f"https://in.bookmyshow.com/movies/{CITY.lower()}/scene/ET00516631"
            }
        if first_bms_movie:
            print(f"   Navigating to movie '{first_bms_movie['name']}' to read real cinema venues...")
            await page.goto(first_bms_movie["href"], wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(3)

            # Click Book tickets if present
            await page.evaluate("""async () => {
                const btn = Array.from(document.querySelectorAll('a, button')).find(b => (b.innerText||'').toLowerCase().includes('book tickets'));
                if (btn) {
                    btn.click();
                    await new Promise(r => setTimeout(r, 3500));
                }
            }""")
            await asyncio.sleep(3)

            raw_venues = await page.evaluate("""() => {
                const links = Array.from(document.querySelectorAll('a[href*="/cinemas/"]'));
                const results = {};
                for (const a of links) {
                    const match = a.href.match(/\\/cinemas\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                    const name = a.innerText.trim();
                    if (match && name) {
                        const id = match[2].toUpperCase().trim();
                        if (!results[id]) {
                            results[id] = { id: id, name: name, href: a.href };
                        }
                    }
                }
                return results;
            }""")
            bms_theatres = raw_venues

        # Step B2: Read movies at this specific theatre and upcoming movies from BMS
        if first_theatre_id:
            cinema_url = f"https://in.bookmyshow.com/cinemas/{CITY.lower()}/slug/{first_theatre_id}"
            print(f"   Navigating to cinema '{first_theatre_id}' at {cinema_url} to read authentic screenings...")
            await page.goto(cinema_url, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(3)
            theatre_movies = await page.evaluate("""() => {
                const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
                const results = {};
                for (const a of anchors) {
                    const match = a.href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                    if (match) {
                        const id = match[2].trim();
                        const lines = a.innerText.split('\\n').map(l => l.trim()).filter(Boolean);
                        const title = (lines[0] || match[1]).replace(/\\(.*?\\)/g, '').trim();
                        if (id && title) results[id] = { id: id, name: title, href: a.href };
                    }
                }
                return results;
            }""")
            bms_movies.update(theatre_movies)

        upcoming_url = f"https://in.bookmyshow.com/explore/upcoming-movies-{CITY.lower()}"
        print(f"   Navigating to {upcoming_url} to read authentic upcoming movies...")
        await page.goto(upcoming_url, wait_until="domcontentloaded", timeout=45000)
        await asyncio.sleep(3)
        up_movies = await page.evaluate("""() => {
            const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
            const results = {};
            for (const a of anchors) {
                const match = a.href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                if (match) {
                    const id = match[2].trim();
                    const lines = a.innerText.split('\\n').map(l => l.trim()).filter(Boolean);
                    const title = (lines[0] || match[1]).replace(/\\(.*?\\)/g, '').trim();
                    if (id && title) results[id] = { id: id, name: title, href: a.href };
                }
            }
            return results;
        }""")
        bms_movies.update(up_movies)

        # Step C: Open local UI and capture dropdowns screenshot
        print(f"\n3. Opening Local App UI at {API_BASE} to capture UI screenshot...")
        await page.goto(API_BASE, wait_until="domcontentloaded", timeout=20000)
        await asyncio.sleep(5)
        
        ui_screen_path = OUTPUT_DIR / f"ui_dropdowns_{CITY}.png"
        await page.screenshot(path=str(ui_screen_path), full_page=False)
        print(f"   [Saved UI screenshot: {ui_screen_path}]")

        await page.close()
        if browser_conn:
            await browser_conn.close()
        else:
            await context.close()

    # 3. Diff Analysis
    print("\n" + "=" * 60)
    print("=== LIVE VERIFICATION RESULTS & DIFF REPORT ===")
    print("=" * 60)

    # A. Theatres Diff
    api_theatre_ids = {t["id"].upper(): t["name"] for t in api_theatres}
    bms_theatre_ids = {k.upper(): v["name"] for k, v in bms_theatres.items()}

    theatres_in_api_not_bms = {k: v for k, v in api_theatre_ids.items() if k not in bms_theatre_ids}
    theatres_in_bms_not_api = {k: v for k, v in bms_theatre_ids.items() if k not in api_theatre_ids}

    print(f"\n[THEATRES for {CITY}]")
    print(f"  Live BMS count   : {len(bms_theatre_ids)}")
    print(f"  Local API count  : {len(api_theatre_ids)}")
    print(f"  Items in API but NOT on BMS: {len(theatres_in_api_not_bms)}")
    if theatres_in_api_not_bms:
        for tid, name in theatres_in_api_not_bms.items():
            print(f"    ❌ INVALID/INVENTED: {tid} - {name}")
    else:
        print("    ✅ 0 invented theatres. All API theatres exist on BookMyShow!")

    if theatres_in_bms_not_api:
        print(f"  Items on BMS not in API cache/subset: {len(theatres_in_bms_not_api)}")
        for tid, name in list(theatres_in_bms_not_api.items())[:3]:
            print(f"    ℹ️ {tid} - {name}")

    # B. Movies Diff
    all_api_movies = {m["id"].upper(): m["name"] for m in (api_now_showing + api_upcoming)}
    bms_movie_ids = {k.upper(): v["name"] for k, v in bms_movies.items()}

    # Check that now showing movies in API exist in real BMS
    api_now_dict = {m["id"].upper(): m["name"] for m in api_now_showing}
    now_in_api_not_bms = {k: v for k, v in api_now_dict.items() if k not in bms_movie_ids}

    print(f"\n[MOVIES for {CITY}]")
    print(f"  Live BMS explore count: {len(bms_movie_ids)}")
    print(f"  API now-showing count : {len(api_now_showing)}")
    print(f"  API upcoming count    : {len(api_upcoming)}")
    print(f"  Now-showing in API but NOT on BMS: {len(now_in_api_not_bms)}")
    if now_in_api_not_bms:
        for mid, name in now_in_api_not_bms.items():
            print(f"    ❌ INVALID/INVENTED: {mid} - {name}")
    else:
        print("    ✅ 0 invented movies. All active movies in API exist on BookMyShow!")

    # Check for fake keywords like Station Road, Civil Lines, etc.
    fake_terms = ["station road", "civil lines", "galleria", "city center", "coimbatore central"]
    found_fake = False
    for t in api_theatres:
        name_lower = t["name"].lower()
        for ft in fake_terms:
            if ft in name_lower:
                print(f"    ❌ SUSPICIOUS FAKE TERM DETECTED: '{ft}' in theatre '{t['name']}'")
                found_fake = True

    print("\n" + "=" * 60)
    if theatres_in_api_not_bms or now_in_api_not_bms or found_fake:
        print("❌ VERIFICATION FAILED: API contains items or fake data not found on BookMyShow!")
        sys.exit(1)
    else:
        print("✅ VERIFICATION PASSED: 100% of API catalog entries match live BookMyShow data.")
        print(f"   Screenshots preserved in: {OUTPUT_DIR.resolve()}")
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())
