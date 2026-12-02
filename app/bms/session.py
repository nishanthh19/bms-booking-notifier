import asyncio
import logging
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional
from playwright.async_api import async_playwright, BrowserContext, Playwright
from app.config import settings

logger = logging.getLogger("bms_session")

USER_DATA_DIR = Path(".browser_profile")
USER_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _default_user_agent() -> str:
    if platform.system().lower() == "windows":
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )
    return (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )


class BMSSessionManager:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._playwright: Optional[Playwright] = None
        self._context: Optional[BrowserContext] = None
        self._cookies: Dict[str, str] = {}
        self._headers: Dict[str, str] = {}
        self._last_refresh_at: Optional[datetime] = None
        self._is_initialized = False

    async def initialize(self):
        if self._is_initialized:
            return
        await self.refresh_session()

    async def get_session(self) -> Dict[str, Any]:
        """Returns the current valid headers and cookies. Refreshes if expired."""
        if not self._is_initialized:
            await self.refresh_session()
        elif self._last_refresh_at:
            elapsed_minutes = (datetime.now(timezone.utc) - self._last_refresh_at).total_seconds() / 60
            if elapsed_minutes >= settings.SESSION_REFRESH_MINUTES:
                logger.info(f"Session expired ({elapsed_minutes:.1f}m > {settings.SESSION_REFRESH_MINUTES}m). Refreshing...")
                asyncio.create_task(self.refresh_session())

        return {
            "cookies": self._cookies.copy(),
            "headers": self._headers.copy(),
            "last_refresh_at": self._last_refresh_at
        }

    async def _close_context_unlocked(self):
        """Closes Playwright context and instance cleanly so memory never leaks."""
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    async def _ensure_context(self) -> BrowserContext:
        """Ensures browser persistent context is open and alive."""
        if self._context:
            try:
                # Test if context is still alive
                _ = self._context.pages
            except Exception:
                await self._close_context_unlocked()

        if not self._playwright:
            self._playwright = await async_playwright().start()

        if not self._context:
            # Try connecting to existing Chrome instance on port 9222 first
            try:
                browser = await self._playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")
                self._context = browser.contexts[0] if browser.contexts else await browser.new_context()
                logger.info("Connected to existing Chrome session via CDP on port 9222.")
                return self._context
            except Exception:
                pass

            browser_args = [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-default-apps",
                "--disable-sync",
                "--no-first-run",
                "--mute-audio",
            ]
            if settings.HEADLESS:
                browser_args.extend([
                    "--renderer-process-limit=1",
                    "--js-flags=--max-old-space-size=256",
                ])
            else:
                browser_args.append("--remote-debugging-port=9222")

            launch_kwargs = {
                "user_data_dir": str(USER_DATA_DIR),
                "headless": settings.HEADLESS,
                "viewport": {"width": 1280, "height": 800},
                "locale": "en-IN",
                "timezone_id": "Asia/Kolkata",
                "user_agent": _default_user_agent(),
                "extra_http_headers": {
                    "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
                },
                "args": browser_args,
            }

            # Use installed Google Chrome if available for native TLS fingerprinting
            chrome_path = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
            if chrome_path.exists():
                launch_kwargs["channel"] = "chrome"

            self._context = await self._playwright.chromium.launch_persistent_context(**launch_kwargs)
            try:
                await self._context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
                )
            except Exception:
                pass

        return self._context

    async def refresh_session(self):
        """Single-flight session bootstrap/refresh using Playwright."""
        async with self._lock:
            logger.info("Starting BMS session refresh via Playwright...")
            try:
                context = await self._ensure_context()
                page = context.pages[0] if context.pages else await context.new_page()

                captured_bms_headers = {}

                def on_request(req):
                    if "bookmyshow.com" in req.url:
                        for k, v in req.headers.items():
                            if k.lower().startswith("x-") or k.lower() in ("sec-ch-ua", "user-agent", "accept-language"):
                                captured_bms_headers[k.lower()] = v

                page.on("request", on_request)

                city = settings.DEFAULT_CITY or "coimbatore"
                target_url = f"https://in.bookmyshow.com/explore/movies-{city}"

                try:
                    await page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(2000)
                except Exception as e:
                    logger.warning(f"Error navigating during session refresh: {e}")

                # Extract cookies
                raw_cookies = await context.cookies()
                self._cookies = {c["name"]: c["value"] for c in raw_cookies}

                # Construct realistic headers matching Playwright
                default_headers = {
                    "user-agent": _default_user_agent(),
                    "accept": "application/json, text/plain, */*",
                    "accept-language": "en-IN,en;q=0.9",
                    "x-app-code": "WEB",
                    "x-platform-code": "DESKTOP-WEB",
                    "x-platform": "WEB",
                    "x-location-selection": "manual"
                }
                default_headers.update(captured_bms_headers)
                self._headers = default_headers
                self._last_refresh_at = datetime.now(timezone.utc)
                self._is_initialized = True
                logger.info(f"BMS session refreshed successfully. Captured {len(self._cookies)} cookies.")
            except Exception as e:
                logger.error(f"Failed to refresh BMS session: {e}", exc_info=True)

    async def evaluate_in_page(self, url: str, js_code: str, wait_ms: int = 2000) -> Any:
        """Navigates to URL in the authenticated context and evaluates JS code."""
        async with self._lock:
            for attempt in range(2):
                page = None
                try:
                    context = await self._ensure_context()
                    page = await context.new_page()
                    if settings.HEADLESS:
                        await page.route(
                            "**/*",
                            lambda route: route.abort() if route.request.resource_type in ("media", "font") else route.continue_()
                        )
                    logger.info(f"[Live Browser Navigation] Loading {url}...")
                    resp = await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    if resp and resp.status in (403, 429, 503):
                        raise RuntimeError(f"BookMyShow blocked access (HTTP {resp.status})")
                    if wait_ms > 0:
                        await page.wait_for_timeout(wait_ms)

                    page_title = ""
                    try:
                        page_title = (await page.title()) or ""
                    except Exception:
                        pass
                    if "just a moment" in page_title.lower() or "attention required" in page_title.lower():
                        raise RuntimeError("BookMyShow blocked access (Cloudflare challenge)")

                    res = await page.evaluate(js_code)
                    return res
                except Exception as e:
                    err_str = str(e)
                    logger.warning(f"Error evaluating in page {url} (attempt {attempt+1}): {err_str}")
                    # Never destroy or retry browser on upstream WAF/HTTP block or JS syntax/data error
                    is_browser_crash = any(
                        tok in err_str.lower()
                        for tok in ("target closed", "browser has been closed", "execution context was destroyed", "connection closed")
                    )
                    if not is_browser_crash or attempt == 1:
                        if is_browser_crash:
                            await self._close_context_unlocked()
                        logger.error(f"Final error evaluating in page {url}: {err_str}")
                        raise e
                    await self._close_context_unlocked()
                    await asyncio.sleep(1)
                finally:
                    if page:
                        try:
                            await page.close()
                        except Exception:
                            pass

    async def fetch_page_content(self, url: str) -> Optional[str]:
        """Fallback to Playwright browser context when httpx is blocked."""
        async with self._lock:
            page = None
            try:
                context = await self._ensure_context()
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                await page.wait_for_timeout(2000)
                content = await page.content()
                return content
            except Exception as e:
                logger.error(f"Error fetching page content via Playwright for {url}: {e}")
                return None
            finally:
                if page:
                    try:
                        await page.close()
                    except Exception:
                        pass

    async def close(self):
        """Cleanup browser context and playwright on shutdown."""
        try:
            if self._context:
                await self._context.close()
                self._context = None
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
            logger.info("BMSSessionManager closed cleanly.")
        except Exception as e:
            logger.warning(f"Error closing BMSSessionManager: {e}")


session_manager = BMSSessionManager()
