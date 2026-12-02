import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from playwright.async_api import async_playwright

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("bms_discovery")

LOGS_DIR = Path("logs/discovery")
FIXTURES_DIR = Path("tests/fixtures")
USER_DATA_DIR = Path(".browser_profile")

LOGS_DIR.mkdir(parents=True, exist_ok=True)
FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
USER_DATA_DIR.mkdir(parents=True, exist_ok=True)


async def run_discovery(city="bengaluru", headless=True):
    logger.info(f"Starting BookMyShow discovery for city '{city}', headless={headless}")
    captured_calls = []

    async with async_playwright() as p:
        # Launch persistent context
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            headless=headless,
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            locale="en-IN",
            timezone_id="Asia/Kolkata",
            args=["--disable-blink-features=AutomationControlled"]
        )

        page = context.pages[0] if context.pages else await context.new_page()

        async def handle_response(response):
            try:
                url = response.url
                status = response.status
                ct = response.headers.get("content-type", "")
                
                # Check for XHR / fetch / json / api responses
                if any(x in url for x in ["api", "bms", "gateway", "showtimes", "quickbook", "synopsis"]) or "json" in ct:
                    try:
                        body_json = await response.json()
                        req = response.request
                        captured_calls.append({
                            "url": url,
                            "method": req.method,
                            "status": status,
                            "headers": dict(req.headers),
                            "post_data": req.post_data,
                            "response_type": "json",
                            "data": body_json
                        })
                        logger.info(f"[Captured API] {req.method} {url} -> {status}")
                    except Exception:
                        pass
            except Exception as e:
                logger.debug(f"Error reading response: {e}")

        page.on("response", handle_response)

        # 1. Visit Explore Movies for the city
        explore_url = f"https://in.bookmyshow.com/explore/movies-{city}"
        logger.info(f"Navigating to {explore_url}...")
        try:
            await page.goto(explore_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(5000)
        except Exception as e:
            logger.warning(f"Error navigating to {explore_url}: {e}")

        # Check for __NEXT_DATA__
        try:
            next_data = await page.evaluate("() => window.__NEXT_DATA__ || null")
            if next_data:
                logger.info("Found __NEXT_DATA__ on explore movies page!")
                with open(LOGS_DIR / "next_data_movies.json", "w", encoding="utf-8") as f:
                    json.dump(next_data, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed extracting __NEXT_DATA__: {e}")

        # 2. Visit Upcoming Movies
        upcoming_url = f"https://in.bookmyshow.com/explore/upcoming-movies-{city}"
        logger.info(f"Navigating to {upcoming_url}...")
        try:
            await page.goto(upcoming_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(5000)
            next_data_upcoming = await page.evaluate("() => window.__NEXT_DATA__ || null")
            if next_data_upcoming:
                logger.info("Found __NEXT_DATA__ on upcoming movies page!")
                with open(LOGS_DIR / "next_data_upcoming.json", "w", encoding="utf-8") as f:
                    json.dump(next_data_upcoming, f, indent=2)
        except Exception as e:
            logger.warning(f"Error navigating to {upcoming_url}: {e}")

        # 3. Try to click or navigate to a movie's booking page
        # Find any movie card link
        try:
            movie_links = await page.evaluate("""() => {
                const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
                return anchors.map(a => a.href).filter(href => href.includes('bengaluru') || href.includes('movies'));
            }""")
            logger.info(f"Found {len(movie_links)} movie links on page")
            if movie_links:
                first_movie = movie_links[0]
                logger.info(f"Navigating to movie detail: {first_movie}")
                await page.goto(first_movie, wait_until="domcontentloaded", timeout=30000)
                await page.wait_for_timeout(5000)
                detail_next_data = await page.evaluate("() => window.__NEXT_DATA__ || null")
                if detail_next_data:
                    with open(LOGS_DIR / "next_data_movie_detail.json", "w", encoding="utf-8") as f:
                        json.dump(detail_next_data, f, indent=2)

                # Look for 'Book tickets' button or link
                book_link = await page.evaluate("""() => {
                    const btn = Array.from(document.querySelectorAll('a, button')).find(el => 
                        (el.textContent || '').toLowerCase().includes('book tickets')
                    );
                    return btn ? (btn.href || null) : null;
                }""")
                if book_link:
                    logger.info(f"Navigating to showtimes page: {book_link}")
                    await page.goto(book_link, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(5000)
                    showtimes_next = await page.evaluate("() => window.__NEXT_DATA__ || null")
                    if showtimes_next:
                        with open(LOGS_DIR / "next_data_showtimes.json", "w", encoding="utf-8") as f:
                            json.dump(showtimes_next, f, indent=2)
        except Exception as e:
            logger.warning(f"Error exploring movie detail/showtimes: {e}")

        # Extract cookies and headers
        cookies = await context.cookies()
        with open(LOGS_DIR / "session_cookies.json", "w", encoding="utf-8") as f:
            json.dump(cookies, f, indent=2)

        # Save all captured API calls
        with open(LOGS_DIR / "captured_calls.json", "w", encoding="utf-8") as f:
            json.dump(captured_calls, f, indent=2)

        logger.info(f"Discovery complete! Captured {len(captured_calls)} calls. Saved to {LOGS_DIR}")
        await context.close()


if __name__ == "__main__":
    headed = "--headed" in sys.argv
    city_arg = "bengaluru"
    for arg in sys.argv:
        if arg.startswith("--city="):
            city_arg = arg.split("=")[1]
    asyncio.run(run_discovery(city=city_arg, headless=not headed))
