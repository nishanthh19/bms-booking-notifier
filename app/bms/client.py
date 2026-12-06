import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional
from zoneinfo import ZoneInfo
import httpx
from app.config import settings
from app.bms.session import session_manager
from app.bms.catalog_cache import (
    DEFAULT_FALLBACK_CITIES,
    load_cached_bucket,
    save_cached_bucket,
)
from app.bms.parsers import (
    parse_regions_response,
    parse_movies_response,
    parse_theatres_response,
    parse_showtimes_response
)

logger = logging.getLogger("bms_client")
LOGS_DIR = Path("logs")
LOGS_DIR.mkdir(parents=True, exist_ok=True)


class BMSClient:
    def __init__(self):
        self._client: Optional[httpx.AsyncClient] = None
        self._consecutive_failures = 0
        self._last_success_at: Optional[datetime] = None
        self._last_failure_at: Optional[datetime] = None
        self._last_error_message: Optional[str] = None
        self._last_alert_sent_at: Optional[datetime] = None

        # In-memory caches with 60-second TTL: key -> (timestamp, data, metadata)
        self._cache_movies: Dict[str, tuple[float, List[Dict[str, Any]], Dict[str, Any]]] = {}
        self._cache_theatres: Dict[str, tuple[float, List[Dict[str, Any]], Dict[str, Any]]] = {}
        self._cache_theatre_movies: Dict[str, tuple[float, Dict[str, Any], Dict[str, Any]]] = {}
        self._cache_upcoming_movies: Dict[str, tuple[float, List[Dict[str, Any]]]] = {}
        self._cache_movie_details: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._cache_cities: Optional[tuple[float, List[Dict[str, Any]], Dict[str, Any]]] = None

        # Region codes map learned dynamically from BMS
        self._region_codes: Dict[str, str] = {}

        # Debug source tracker for GET /api/debug/source
        self.last_debug_sources: Dict[str, Dict[str, Any]] = {}

        # Mock mode poll counter for (city, movie_id, date)
        self._mock_poll_counts: Dict[str, int] = {}

    @staticmethod
    def _clean_title_for_match(title: Optional[str]) -> str:
        """Strips censor/year parenthetical tags and normalizes punctuation to spaces."""
        if not title:
            return ""
        stripped = re.sub(r"\((?:U|UA|UA\d+\+|A|S|PG|PG-13|R|G|\d{4})\)", " ", title, flags=re.IGNORECASE)
        stripped = re.sub(r"\(.*?\)", " ", stripped)
        cleaned = re.sub(r"[^\w\s]", " ", stripped.lower())
        return " ".join(cleaned.split())

    async def get_http_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                http2=True,
                timeout=12.0,
                follow_redirects=True,
                limits=httpx.Limits(max_keepalive_connections=5, max_connections=10)
            )
        return self._client

    @property
    def is_healthy(self) -> bool:
        return self._consecutive_failures < 5

    @property
    def status(self) -> Dict[str, Any]:
        return {
            "is_healthy": self.is_healthy,
            "consecutive_failures": self._consecutive_failures,
            "last_success_at": self._last_success_at,
            "last_failure_at": self._last_failure_at,
            "last_error_message": self._last_error_message,
            "session_active": bool(session_manager._last_refresh_at)
        }

    def _record_success(self):
        self._consecutive_failures = 0
        self._last_success_at = datetime.now(timezone.utc)
        self._last_error_message = None

    async def _record_failure(self, err_msg: str):
        self._consecutive_failures += 1
        self._last_failure_at = datetime.now(timezone.utc)
        self._last_error_message = err_msg
        logger.warning(f"BMS Scraper failure ({self._consecutive_failures}/5): {err_msg}")

    def _record_debug(self, endpoint: str, url: str, status_code: int, size: int, count: int, city: str, region: str, cached: bool, mock: bool):
        self.last_debug_sources[endpoint] = {
            "endpoint": endpoint,
            "upstream_url": url,
            "http_status": status_code,
            "response_size": size,
            "parse_count": count,
            "city": city,
            "region_code": region,
            "cached": cached,
            "mock": mock,
            "fetched_at": datetime.now(timezone.utc).isoformat()
        }

    async def get_region_code(self, city_slug: str) -> str:
        """Resolves region code dynamically from BMS regions data."""
        city_slug = city_slug.lower().strip()
        if city_slug in self._region_codes:
            return self._region_codes[city_slug]

        # Ensure cities are loaded to populate region codes map
        await self.get_cities()
        if city_slug in self._region_codes:
            return self._region_codes[city_slug]

        # Common known direct codes fallback
        known = {
            "coimbatore": "COIM",
            "bengaluru": "BANG",
            "bangalore": "BANG",
            "mumbai": "MUMBAI",
            "delhi": "NCR",
            "national-capital-region-ncr": "NCR",
            "ncr": "NCR",
            "hyderabad": "HYD",
            "chennai": "CHEN",
            "pune": "PUNE",
            "kolkata": "KOLK",
            "chandigarh": "CHD",
            "ahmedabad": "AHD",
            "kochi": "KOCH"
        }
        return known.get(city_slug, city_slug.upper()[:4])

    # 1. Cities
    async def get_cities(self, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.time()
        if not force_refresh and self._cache_cities:
            ts, data, meta = self._cache_cities
            if (now - ts) < 60:
                self._record_debug("cities", meta.get("request_url", ""), 200, 0, len(data), "", "", True, settings.MOCK_BMS)
                return {"data": data, "metadata": meta}

        # Handle Mock Mode only when MOCK_BMS is true
        if settings.MOCK_BMS:
            mock_cities = [
                {"code": "COIM", "name": "Coimbatore", "slug": "coimbatore", "is_top": True},
                {"code": "BANG", "name": "Bengaluru", "slug": "bengaluru", "is_top": True},
                {"code": "MUMBAI", "name": "Mumbai", "slug": "mumbai", "is_top": True},
                {"code": "NCR", "name": "Delhi-NCR", "slug": "national-capital-region-ncr", "is_top": True}
            ]
            for c in mock_cities:
                self._region_codes[c["slug"]] = c["code"]
            meta = {
                "source": "mock_provider",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "city": "all",
                "request_url": "mock://regions"
            }
            self._record_debug("cities", "mock://regions", 200, 0, len(mock_cities), "", "", False, True)
            return {"data": mock_cities, "metadata": meta}

        # Fast-path DB-cached cities when not forcing a live refresh
        if not force_refresh:
            cached_entry = load_cached_bucket("cities")
            if cached_entry and isinstance(cached_entry.get("data"), list):
                cached_cities = cached_entry["data"]
                for c in cached_cities:
                    self._region_codes[c["slug"]] = c["code"]
                    self._region_codes[c["name"].lower()] = c["code"]
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": "all",
                    "request_url": "https://in.bookmyshow.com/api/explore/v1/discover/regions",
                }
                self._cache_cities = (now, cached_cities, meta)
                self._record_debug("cities", meta["request_url"], 200, 0, len(cached_cities), "all", "all", True, False)
                return {"data": cached_cities, "metadata": meta}

        url = "https://in.bookmyshow.com/api/explore/v1/discover/regions"
        client = await self.get_http_client()
        raw_data = None
        status = 0
        last_err: Optional[str] = None

        try:
            headers = session_manager._headers.copy() or {"accept": "application/json", "user-agent": "Mozilla/5.0"}
            cookies = session_manager._cookies.copy()
            resp = await client.get(url, headers=headers, cookies=cookies, timeout=5.0)
            status = resp.status_code
            if status == 200:
                raw_data = resp.json()
        except Exception as e:
            last_err = str(e)
            logger.warning(f"HTTP GET error for {url}: {e}")

        # Fallback to browser evaluate if blocked (bounded to 8s so HTTP never times out)
        if not raw_data:
            try:
                js_fetch = """async () => {
                    const r = await fetch('https://in.bookmyshow.com/api/explore/v1/discover/regions');
                    const txt = await r.text();
                    try {
                        return { ok: r.ok, status: r.status, data: JSON.parse(txt) };
                    } catch (err) {
                        return { ok: false, status: r.status, non_json: true };
                    }
                }"""
                eval_res = await asyncio.wait_for(
                    session_manager.evaluate_in_page("https://in.bookmyshow.com", js_fetch),
                    timeout=8.0,
                )
                if isinstance(eval_res, dict) and eval_res.get("ok") and eval_res.get("data"):
                    raw_data = eval_res["data"]
                    status = eval_res.get("status", 200)
                elif isinstance(eval_res, dict) and eval_res.get("data") is None:
                    last_err = f"BookMyShow blocked access (HTTP {eval_res.get('status', status)})"
                else:
                    raw_data = eval_res
                    status = 200
            except Exception as e:
                last_err = str(e)
                logger.warning(f"Failed to fetch live regions ({last_err}); using cached/fallback Indian cities.")

        cities = parse_regions_response(raw_data) if raw_data else []
        if cities:
            for c in cities:
                self._region_codes[c["slug"]] = c["code"]
                self._region_codes[c["name"].lower()] = c["code"]

            meta = {
                "source": "bookmyshow_live",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "city": "all",
                "request_url": url
            }
            self._cache_cities = (now, cities, meta)
            save_cached_bucket("cities", None, cities)
            self._record_success()
            self._record_debug("cities", url, status, len(str(raw_data)), len(cities), "all", "all", False, False)
            return {"data": cities, "metadata": meta}

        # Fallback to DB-cached (synced) cities or built-in Indian cities list so UI stays operational
        cached_entry = load_cached_bucket("cities")
        if cached_entry and isinstance(cached_entry.get("data"), list):
            fallback_cities = cached_entry["data"]
            fallback_source = "synced_cache"
            fetched_at = cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat()
        else:
            fallback_cities = list(DEFAULT_FALLBACK_CITIES)
            fallback_source = "cached_fallback"
            fetched_at = datetime.now(timezone.utc).isoformat()

        for c in fallback_cities:
            self._region_codes[c["slug"]] = c["code"]
            self._region_codes[c["name"].lower()] = c["code"]

        meta = {
            "source": fallback_source,
            "fetched_at": fetched_at,
            "city": "all",
            "request_url": url,
            "upstream_warning": last_err or f"HTTP {status or 403}",
        }
        self._cache_cities = (now, fallback_cities, meta)
        self._record_debug("cities", url, status or 403, 0, len(fallback_cities), "all", "all", True, False)
        return {"data": fallback_cities, "metadata": meta}

    # 2. Live Movies for City
    async def get_movies(self, city: str, force_refresh: bool = False) -> Dict[str, Any]:
        city_slug = city.lower().strip()
        now = time.time()

        if not force_refresh and city_slug in self._cache_movies:
            ts, data, meta = self._cache_movies[city_slug]
            if (now - ts) < 60:
                self._record_debug("movies", meta.get("request_url", ""), 200, 0, len(data), city_slug, "", True, settings.MOCK_BMS)
                return {"data": data, "metadata": meta}

        # Mock Mode
        if settings.MOCK_BMS:
            mock_movies = [
                {"id": "ET00516631", "name": "Scene", "status": "now_showing", "languages": ["Tamil"], "formats": ["2D"], "poster": ""},
                {"id": "ET00525702", "name": "John Doe", "status": "now_showing", "languages": ["Tamil"], "formats": ["2D"], "poster": ""},
                {"id": "ET00451914", "name": "Ramayana", "status": "upcoming", "languages": ["Any Language"], "formats": ["Any Format"], "poster": "", "tag": "Booking not open yet"}
            ]
            meta = {
                "source": "mock_provider",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "city": city_slug,
                "request_url": f"mock://movies-{city_slug}"
            }
            self._record_debug("movies", f"mock://movies-{city_slug}", 200, 0, len(mock_movies), city_slug, "", False, True)
            return {"data": mock_movies, "metadata": meta}

        explore_url = f"https://in.bookmyshow.com/explore/movies-{city_slug}"
        if not force_refresh:
            cached_entry = load_cached_bucket("movies", city_slug)
            if cached_entry and isinstance(cached_entry.get("data"), list):
                cached_movies = cached_entry["data"]
                region_code = await self.get_region_code(city_slug)
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": city_slug,
                    "region_code": region_code,
                    "request_url": explore_url,
                }
                self._cache_movies[city_slug] = (now, cached_movies, meta)
                return {"data": cached_movies, "metadata": meta}

        logger.info(f"Fetching real BMS movies for {city_slug} via Playwright...")

        js_extract = """async () => {
            for (let i = 0; i < 2; i++) {
                window.scrollBy(0, 1200);
                await new Promise(r => setTimeout(r, 450));
            }
            const KNOWN_LANGS = [
                'tamil', 'telugu', 'hindi', 'english', 'kannada', 'malayalam',
                'bengali', 'marathi', 'punjabi', 'gujarati', 'manipuri', 'assamese',
                'bhojpuri', 'odia', 'oriya', 'konkani', 'urdu', 'nepali', 'rajasthani',
                'haryanvi', 'japanese', 'korean', 'french', 'spanish', 'silent'
            ];
            const KNOWN_FMTS = [
                '2d', '3d', 'imax 2d', 'imax 3d', '4dx', '4dx 3d', 'ice', 'ice 3d',
                'screenx', '2d screen x', '3d screen x', 'dolby atmos', 'dolby cinema 2d',
                'dolby cinema 3d', 'epiq', 'epiq 3d', 'hdr by barco', 'mx4d', 'mx4d 3d'
            ];
            const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
            const results = [];
            const seen = new Set();
            for (const a of anchors) {
                if (a.closest('footer') || a.closest('header') || a.closest('nav')) continue;
                const href = a.href;
                const match = href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                if (!match) continue;
                const id = match[2].trim().toUpperCase();
                if (seen.has(id)) continue;
                seen.add(id);

                const lines = (a.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                let title = (lines[0] || match[1]).replace(/\\((?:U|UA|UA\\d+\\+|A|S|PG|PG-13|R|G|\\d{4})\\)/gi, '').replace(/\\(.*?\\)/g, '').trim();
                if (!title) title = match[1].replace(/-/g, ' ').replace(/\\b\\w/g, l => l.toUpperCase());

                const img = a.querySelector('img');
                const poster = img ? (img.src || img.getAttribute('data-src') || '') : '';

                let langs = [];
                let fmts = [];
                let genres = '';
                for (const line of lines.slice(1)) {
                    if (/^(U|UA|UA\\d+\\+|A|S)$/i.test(line)) continue;
                    const parts = line.split(',').map(s => s.trim()).filter(Boolean);
                    let matchedMeta = false;
                    for (const p of parts) {
                        const pLow = p.toLowerCase();
                        if (KNOWN_LANGS.includes(pLow)) {
                            const cap = p.charAt(0).toUpperCase() + p.slice(1).toLowerCase();
                            if (!langs.includes(cap)) langs.push(cap);
                            matchedMeta = true;
                        }
                        if (KNOWN_FMTS.includes(pLow)) {
                            const fmtUpper = p.toUpperCase();
                            if (!fmts.includes(fmtUpper)) fmts.push(fmtUpper);
                            matchedMeta = true;
                        }
                    }
                    if (!matchedMeta && line.includes('/') && !genres) {
                        genres = line;
                    }
                }

                results.push({
                    id: id,
                    name: title,
                    status: "now_showing",
                    languages: langs.length > 0 ? langs : ["Any Language"],
                    formats: fmts.length > 0 ? fmts : ["Any Format"],
                    poster: poster,
                    genres: genres,
                    url: href
                });
            }
            return results;
        }"""

        live_err: Optional[str] = None
        movies_list = []
        try:
            movies_list = await session_manager.evaluate_in_page(explore_url, js_extract, wait_ms=2500)
        except Exception as e:
            live_err = str(e)
            await self._record_failure(live_err)

        # Validate: Drop items missing real BMS ID or name
        validated_movies = []
        for m in (movies_list or []):
            if m.get("id") and m.get("name"):
                validated_movies.append(m)
            else:
                logger.warning(f"Dropping invalid movie missing ID or Name: {m}")

        region_code = await self.get_region_code(city_slug)
        if not validated_movies:
            cached_entry = load_cached_bucket("movies", city_slug)
            if cached_entry and isinstance(cached_entry.get("data"), list):
                cached_movies = cached_entry["data"]
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": city_slug,
                    "region_code": region_code,
                    "request_url": explore_url,
                    "upstream_warning": live_err or "BookMyShow returned empty response",
                }
                self._cache_movies[city_slug] = (now, cached_movies, meta)
                self._record_debug("movies", explore_url, 200, 0, len(cached_movies), city_slug, region_code, True, False)
                return {"data": cached_movies, "metadata": meta}
            if live_err:
                raise RuntimeError(f"Could not load movies from BookMyShow for {city_slug}: {live_err}")
            raise RuntimeError(f"Could not load movies from BookMyShow: No valid movies found for {city_slug}.")

        meta = {
            "source": "bookmyshow_live",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "city": city_slug,
            "region_code": region_code,
            "request_url": explore_url
        }
        self._cache_movies[city_slug] = (now, validated_movies, meta)
        save_cached_bucket("movies", city_slug, validated_movies)
        self._record_success()
        self._record_debug("movies", explore_url, 200, 0, len(validated_movies), city_slug, region_code, False, False)
        return {"data": validated_movies, "metadata": meta}

    # 3. Live Theatres for City
    async def get_theatres(self, city: str, force_refresh: bool = False) -> Dict[str, Any]:
        city_slug = city.lower().strip()
        now = time.time()

        if not force_refresh and city_slug in self._cache_theatres:
            ts, data, meta = self._cache_theatres[city_slug]
            if (now - ts) < 60 and len(data) > 0:
                self._record_debug("theatres", meta.get("request_url", ""), 200, 0, len(data), city_slug, "", True, settings.MOCK_BMS)
                return {"data": data, "metadata": meta}

        # Mock Mode
        if settings.MOCK_BMS:
            mock_theatres = [
                {"id": "PFSC", "name": "PVR: Alveal Fun Savvy Mall, Coimbatore", "area": "PN Pudur", "city": city_slug},
                {"id": "BWCB", "name": "Broadway Cinemas: Coimbatore", "area": "Coimbatore", "city": city_slug},
                {"id": "KOVI", "name": "Kovai Shanti Complex 4K 3D: Coimbatore", "area": "Coimbatore", "city": city_slug}
            ]
            meta = {
                "source": "mock_provider",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "city": city_slug,
                "request_url": f"mock://theatres-{city_slug}"
            }
            self._record_debug("theatres", f"mock://theatres-{city_slug}", 200, 0, len(mock_theatres), city_slug, "", False, True)
            return {"data": mock_theatres, "metadata": meta}

        # Real Live BMS Extraction:
        # Step A: Direct city cinemas directory page (complete list in a single page load)
        cinemas_dir_url = f"https://in.bookmyshow.com/{city_slug}/cinemas"
        js_dir_venues = """async () => {
            for (let i = 0; i < 2; i++) {
                window.scrollBy(0, 1200);
                await new Promise(r => setTimeout(r, 400));
            }
            const links = Array.from(document.querySelectorAll('a[href*="/cinemas/"]'));
            const results = [];
            const seen = new Set();
            for (const a of links) {
                const href = a.href;
                const match = href.match(/\\/cinemas\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                const rawLines = (a.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                const name = rawLines[0] || '';
                if (match && name) {
                    const id = match[2].toUpperCase().trim();
                    if (!seen.has(id)) {
                        seen.add(id);
                        results.push({ id: id, name: name, href: href });
                    }
                }
            }
            return { url: window.location.href, venues: results };
        }"""

        # Fast-path DB-cached theatres when not forcing refresh (prevents cloud timeouts & speeds up UI)
        if not force_refresh:
            cached_entry = load_cached_bucket("theatres", city_slug)
            if cached_entry and isinstance(cached_entry.get("data"), list):
                cached_theatres = cached_entry["data"]
                region_code = await self.get_region_code(city_slug)
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": city_slug,
                    "region_code": region_code,
                    "request_url": cinemas_dir_url,
                }
                self._cache_theatres[city_slug] = (now, cached_theatres, meta)
                return {"data": cached_theatres, "metadata": meta}

        venues_result = None
        theatres = []
        live_err: Optional[str] = None
        try:
            logger.info(f"Fetching live BookMyShow cinemas directory from {cinemas_dir_url}...")
            venues_result = await asyncio.wait_for(
                session_manager.evaluate_in_page(cinemas_dir_url, js_dir_venues, wait_ms=2500),
                timeout=15.0,
            )
            raw_venues = venues_result.get("venues", []) if isinstance(venues_result, dict) else []
            theatres = parse_theatres_response(raw_venues, city=city_slug)
        except Exception as e:
            live_err = str(e)
            logger.warning(f"Direct cinemas directory fetch failed for {city_slug}: {live_err}")

        # Step B: Fallback to extracting venues from active movie showtimes page (skip if BMS blocked cloud IP)
        is_waf_blocked = live_err and any(tok in live_err.lower() for tok in ("blocked access", "403", "cloudflare"))
        if not theatres and not is_waf_blocked:
            try:
                movies_res = await self.get_movies(city_slug)
                now_movies = [m for m in movies_res["data"] if m["status"] == "now_showing"]
            except Exception as e:
                now_movies = []
                if not live_err:
                    live_err = str(e)

            if now_movies:
                js_extract_venues = """async () => {
                    const btn = Array.from(document.querySelectorAll('a, button')).find(b => (b.innerText||'').toLowerCase().includes('book tickets'));
                    if (btn) {
                        btn.click();
                        await new Promise(r => setTimeout(r, 3500));
                    }
                    const links = Array.from(document.querySelectorAll('a[href*="/cinemas/"]'));
                    const results = [];
                    const seen = new Set();
                    for (const a of links) {
                        if (a.closest('header')) continue;
                        const href = a.href;
                        const match = href.match(/\\/cinemas\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                        const name = (a.innerText || '').split('\\n')[0].trim();
                        if (match && name) {
                            const id = match[2].toUpperCase().trim();
                            if (!seen.has(id)) {
                                seen.add(id);
                                results.push({ id: id, name: name, href: href });
                            }
                        }
                    }
                    return { url: window.location.href, venues: results };
                }"""

                for cand in now_movies[:2]:
                    movie_url = cand.get("url")
                    if not movie_url:
                        continue
                    logger.info(f"Fallback: Navigating to {movie_url} to resolve BookMyShow cinemas for {city_slug}...")
                    try:
                        venues_result = await session_manager.evaluate_in_page(movie_url, js_extract_venues, wait_ms=2500)
                        raw_venues = venues_result.get("venues", []) if isinstance(venues_result, dict) else []
                        theatres = parse_theatres_response(raw_venues, city=city_slug)
                        if theatres:
                            break
                    except Exception as e:
                        logger.warning(f"Fallback venue extraction failed for {movie_url}: {e}")

        region_code = await self.get_region_code(city_slug)

        # Fallback to synced catalog cache from local PC if BookMyShow blocked cloud IP
        if not theatres:
            cached_entry = load_cached_bucket("theatres", city_slug)
            if cached_entry and isinstance(cached_entry.get("data"), list):
                cached_theatres = cached_entry["data"]
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_entry.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": city_slug,
                    "region_code": region_code,
                    "request_url": cinemas_dir_url,
                    "upstream_warning": live_err or "Cloud IP blocked by BookMyShow",
                }
                self._cache_theatres[city_slug] = (now, cached_theatres, meta)
                self._record_debug("theatres", cinemas_dir_url, 200, 0, len(cached_theatres), city_slug, region_code, True, False)
                return {"data": cached_theatres, "metadata": meta}

            await self._record_failure(live_err or f"No authentic venues detected for {city_slug}")
            raise RuntimeError(
                f"Could not load theatres from BookMyShow for {city_slug}. "
                f"({live_err or 'No venues returned — keep local BMS Radar running once to sync live theatres here'})"
            )

        resolved_url = (venues_result or {}).get("url", cinemas_dir_url)
        meta = {
            "source": "bookmyshow_live",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "city": city_slug,
            "region_code": region_code,
            "request_url": resolved_url
        }
        self._cache_theatres[city_slug] = (now, theatres, meta)
        save_cached_bucket("theatres", city_slug, theatres)
        self._record_success()
        self._record_debug("theatres", resolved_url, 200, 0, len(theatres), city_slug, region_code, False, False)
        return {"data": theatres, "metadata": meta}

    # 4. Live Movies for Theatre (Grouped)
    async def get_movies_for_theatre(self, city: str, theatre_id: str, force_refresh: bool = False) -> Dict[str, Any]:
        city_slug = city.lower().strip()
        theatre_id_clean = theatre_id.strip().upper()
        cache_key = f"{city_slug}:{theatre_id_clean}"
        now = time.time()

        if not force_refresh and cache_key in self._cache_theatre_movies:
            ts, data, meta = self._cache_theatre_movies[cache_key]
            if (now - ts) < 60:
                self._record_debug("theatre_movies", meta.get("request_url", ""), 200, 0, len(data.get("now_showing_at_theatre", [])), city_slug, "", True, settings.MOCK_BMS)
                return {"data": data, "metadata": meta}

        # Mock Mode
        if settings.MOCK_BMS:
            mock_data = {
                "now_showing_at_theatre": [
                    {"id": "ET00516631", "name": "Scene", "status": "now_showing", "languages": ["Tamil"], "formats": ["2D"], "poster": "", "booking_open": True},
                    {"id": "ET00525702", "name": "John Doe", "status": "now_showing", "languages": ["Tamil"], "formats": ["2D"], "poster": "", "booking_open": True}
                ],
                "upcoming_in_city": [
                    {"id": "ET00451914", "name": "Ramayana", "status": "upcoming", "languages": ["Any Language"], "formats": ["Any Format"], "poster": "", "booking_open": False, "tag": "Booking not open yet"}
                ]
            }
            meta = {
                "source": "mock_provider",
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "city": city_slug,
                "theatre_id": theatre_id_clean,
                "request_url": f"mock://theatre-{theatre_id_clean}"
            }
            self._record_debug("theatre_movies", f"mock://theatre-{theatre_id_clean}", 200, 0, len(mock_data["now_showing_at_theatre"]), city_slug, "", False, True)
            return {"data": mock_data, "metadata": meta}

        # 1. Fetch movies actively screening at this specific theatre directly
        cinema_url = f"https://in.bookmyshow.com/cinemas/{city_slug}/slug/{theatre_id_clean}"
        logger.info(f"Fetching active screenings for theatre {theatre_id_clean} from {cinema_url}...")

        js_cinema_screenings = """() => {
            const movieLinks = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
            const results = [];
            const seen = new Set();

            for (const a of movieLinks) {
                if (a.closest('footer') || a.closest('header') || a.closest('nav')) continue;
                const href = a.href;
                const match = href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                if (!match) continue;

                const id = match[2].trim().toUpperCase();

                // Walk up strictly within a single movie screening row (movieLinkCount <= 1)
                let cur = a;
                let rowContainer = null;
                for (let depth = 0; depth < 5 && cur && cur !== document.body; depth++) {
                    const mCount = cur.querySelectorAll('a[href*="/movies/"]').length;
                    if (mCount > 1) break;
                    if (/\\b\\d{1,2}:\\d{2}\\s*(?:AM|PM)\\b/i.test(cur.innerText || '')) {
                        rowContainer = cur;
                    }
                    cur = cur.parentElement;
                }

                // Only accept as now_showing_at_theatre if this row actually has showtimes at this cinema
                if (!rowContainer) continue;

                const headerContainer = a.parentElement || rowContainer;
                const lines = (headerContainer.innerText || a.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);

                let title = (lines[0] || match[1]).replace(/\\((?:U|UA|UA\\d+\\+|A|S|PG|PG-13|R|G|\\d{4})\\)/gi, '').replace(/\\(.*?\\)/g, '').trim();
                if (!title) title = match[1].replace(/-/g, ' ').replace(/\\b\\w/g, l => l.toUpperCase());

                // Extract language and format dynamically from row metadata lines
                let langs = [];
                let fmts = [];
                for (const line of lines.slice(1, 5)) {
                    const cleanedLine = line.replace(/^,+/, '').trim();
                    if (!cleanedLine) continue;
                    const parts = cleanedLine.split(',').map(s => s.trim()).filter(Boolean);
                    for (const p of parts) {
                        if (/^(2D|3D|4DX|4DX 2D|4DX 3D|IMAX|IMAX 2D|IMAX 3D|ICE|ICE 3D|SCREEN\\s*X|2D SCREEN\\s*X|3D SCREEN\\s*X|DOLBY\\s*ATMOS|DOLBY\\s*CINEMA(?:\\s*[23]D)?|EPIQ(?:\\s*3D)?|MX4D(?:\\s*3D)?|HDR\\s*BY\\s*BARCO)$/i.test(p)) {
                            const fmtUpper = p.toUpperCase();
                            if (!fmts.includes(fmtUpper)) fmts.push(fmtUpper);
                        } else if (/^[A-Za-z][A-Za-z\\s-]{1,20}$/.test(p) && !/^(U|UA|A|S|NEW|AVAILABLE|FAST\\s*FILLING)$/i.test(p)) {
                            const cap = p.charAt(0).toUpperCase() + p.slice(1).toLowerCase();
                            if (!langs.includes(cap)) langs.push(cap);
                        }
                    }
                }

                const key = id + ':' + langs.join(',') + ':' + fmts.join(',');
                if (seen.has(key)) continue;
                seen.add(key);

                results.push({
                    id: id,
                    name: title,
                    status: "now_showing",
                    booking_open: true,
                    languages: langs.length > 0 ? langs : ["Any Language"],
                    formats: fmts.length > 0 ? fmts : ["Any Format"],
                    url: href
                });
            }
            return results;
        }"""

        now_showing_movies = []
        cinema_err: Optional[str] = None
        if not force_refresh:
            cached_tm = load_cached_bucket("theatre_movies", cache_key)
            if cached_tm and isinstance(cached_tm.get("data"), dict) and cached_tm["data"].get("now_showing_at_theatre"):
                cached_grouped = cached_tm["data"]
                region_code = await self.get_region_code(city_slug)
                meta = {
                    "source": "synced_cache",
                    "fetched_at": cached_tm.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "city": city_slug,
                    "region_code": region_code,
                    "theatre_id": theatre_id_clean,
                    "request_url": cinema_url,
                }
                self._cache_theatre_movies[cache_key] = (now, cached_grouped, meta)
                return {"data": cached_grouped, "metadata": meta}

        try:
            now_showing_movies = await asyncio.wait_for(
                session_manager.evaluate_in_page(cinema_url, js_cinema_screenings, wait_ms=2500),
                timeout=12.0,
            )
        except Exception as e:
            cinema_err = str(e)
            logger.warning(f"Error fetching cinema screenings directly: {cinema_err}")

        # 2. Fetch all active movies in the city (e.g. explore/movies-{city})
        all_city_movies = []
        try:
            city_movies_res = await self.get_movies(city_slug, force_refresh=force_refresh)
            all_city_movies = city_movies_res.get("data", [])
        except Exception as e:
            logger.warning(f"Could not load city active movies for {city_slug}: {e}")

        # 3. Fetch upcoming movies for the city (cached for 180s per city unless forced; skip if WAF blocked)
        upcoming_movies = []
        if not force_refresh and city_slug in self._cache_upcoming_movies:
            up_ts, up_list = self._cache_upcoming_movies[city_slug]
            if (now - up_ts) < 180:
                upcoming_movies = up_list

        is_waf_blocked = cinema_err and any(tok in cinema_err.lower() for tok in ("blocked access", "403", "cloudflare"))
        if not upcoming_movies and not is_waf_blocked:
            up_url = f"https://in.bookmyshow.com/explore/upcoming-movies-{city_slug}"
            js_upcoming = """async () => {
                for (let i = 0; i < 3; i++) {
                    window.scrollBy(0, 1200);
                    await new Promise(r => setTimeout(r, 500));
                }
                const anchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
                const results = [];
                const seen = new Set();
                for (const a of anchors) {
                    if (a.closest('footer') || a.closest('header') || a.closest('nav')) continue;
                    const href = a.href;
                    const match = href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                    if (!match) continue;
                    const id = match[2].trim().toUpperCase();
                    if (seen.has(id)) continue;
                    seen.add(id);

                    const lines = (a.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                    let title = (lines[0] || match[1]).replace(/\\((?:U|UA|UA\\d+\\+|A|S|PG|PG-13|R|G)\\)/gi, '').trim();
                    if (!title) title = match[1].replace(/-/g, ' ').replace(/\\b\\w/g, l => l.toUpperCase());

                    const img = a.querySelector('img');
                    const poster = img ? (img.src || img.getAttribute('data-src') || '') : '';
                    let genres = '';
                    for (const line of lines.slice(1)) {
                        if (line.includes('/') && !line.toLowerCase().includes('like')) {
                            genres = line;
                            break;
                        }
                    }

                    results.push({
                        id: id,
                        name: title,
                        status: "upcoming",
                        languages: ["Any Language"],
                        formats: ["Any Format"],
                        poster: poster,
                        genres: genres,
                        booking_open: false,
                        tag: "Booking not open yet",
                        url: href
                    });
                }
                return results;
            }"""
            try:
                upcoming_movies = await session_manager.evaluate_in_page(up_url, js_upcoming, wait_ms=2000)
                if upcoming_movies:
                    self._cache_upcoming_movies[city_slug] = (now, upcoming_movies)
            except Exception as e:
                logger.warning(f"Could not load upcoming movies: {e}")

        # Drop invalid items missing ID or name
        valid_now = [m for m in now_showing_movies if m.get("id") and m.get("name")]
        valid_city = [m for m in all_city_movies if m.get("id") and m.get("name")]
        valid_up = [m for m in upcoming_movies if m.get("id") and m.get("name")]

        # Build lookup maps from city movies for poster/genres enrichment
        city_meta_by_key = {
            self._clean_title_for_match(m["name"]): m for m in valid_city
        }

        # Deduplicate Now Showing movies by normalized title so each movie appears EXACTLY ONCE
        deduped_now: Dict[str, Dict[str, Any]] = {}
        for m in valid_now:
            title_clean = m["name"].strip()
            title_key = self._clean_title_for_match(title_clean) or title_clean.lower()
            m_langs = m.get("languages") or []
            m_fmts = m.get("formats") or []
            city_match = city_meta_by_key.get(title_key, {})

            if title_key not in deduped_now:
                fmt_by_lang: Dict[str, List[str]] = {}
                ids_by_opt: Dict[str, str] = {}
                for l in m_langs:
                    fmt_by_lang[l] = [f for f in m_fmts if f != "Any Format"]
                    for f in m_fmts:
                        ids_by_opt[f"{l}:{f}"] = m["id"]

                deduped_now[title_key] = {
                    "id": m["id"],
                    "name": title_clean,
                    "status": "now_showing",
                    "booking_open": True,
                    "event_ids": [m["id"]],
                    "languages": [l for l in m_langs if l != "Any Language"],
                    "formats": [f for f in m_fmts if f != "Any Format"],
                    "formats_by_language": fmt_by_lang,
                    "event_ids_by_option": ids_by_opt,
                    "poster": city_match.get("poster") or m.get("poster") or "",
                    "genres": city_match.get("genres") or m.get("genres") or "",
                    "url": m.get("url")
                }
            else:
                existing = deduped_now[title_key]
                if m["id"] not in existing["event_ids"]:
                    existing["event_ids"].append(m["id"])

                for l in m_langs:
                    if l not in existing["languages"] and l != "Any Language":
                        existing["languages"].append(l)
                    if l not in existing["formats_by_language"]:
                        existing["formats_by_language"][l] = []
                    for f in m_fmts:
                        if f not in existing["formats_by_language"][l] and f != "Any Format":
                            existing["formats_by_language"][l].append(f)
                        opt_key = f"{l}:{f}"
                        if opt_key not in existing["event_ids_by_option"]:
                            existing["event_ids_by_option"][opt_key] = m["id"]

                for f in m_fmts:
                    if f not in existing["formats"] and f != "Any Format":
                        existing["formats"].append(f)

        # Deduplicate Upcoming movies by title:
        # 1. City active movies whose advance booking has not yet opened at this theatre
        deduped_up: Dict[str, Dict[str, Any]] = {}
        for m in valid_city:
            title_clean = m["name"].strip()
            title_key = self._clean_title_for_match(title_clean) or title_clean.lower()
            if title_key in deduped_now:
                existing = deduped_now[title_key]
                for l in (m.get("languages") or []):
                    if l not in existing["languages"] and l != "Any Language":
                        existing["languages"].append(l)
                for f in (m.get("formats") or []):
                    if f not in existing["formats"] and f != "Any Format":
                        existing["formats"].append(f)
                continue

            if title_key not in deduped_up:
                c_langs = [l for l in (m.get("languages") or []) if l != "Any Language"] or ["Any Language"]
                c_fmts = [f for f in (m.get("formats") or []) if f != "Any Format"] or ["Any Format"]
                fmt_by_lang = {l: [f for f in c_fmts] for l in c_langs}
                deduped_up[title_key] = {
                    "id": m["id"],
                    "name": title_clean,
                    "status": "upcoming",
                    "booking_open": False,
                    "tag": "Booking not open yet at this theatre",
                    "event_ids": [m["id"]],
                    "languages": c_langs,
                    "formats": c_fmts,
                    "formats_by_language": fmt_by_lang,
                    "event_ids_by_option": {f"{l}:{f}": m["id"] for l in c_langs for f in c_fmts},
                    "poster": m.get("poster") or "",
                    "genres": m.get("genres") or "",
                    "url": m.get("url")
                }

        # 2. Upcoming coming-soon movies in this city
        for m in valid_up:
            title_clean = m["name"].strip()
            title_key = self._clean_title_for_match(title_clean) or title_clean.lower()
            if title_key in deduped_now or title_key in deduped_up:
                continue
            deduped_up[title_key] = {
                "id": m["id"],
                "name": title_clean,
                "status": "upcoming",
                "booking_open": False,
                "tag": "Booking not open yet",
                "event_ids": [m["id"]],
                "languages": m.get("languages", ["Any Language"]),
                "formats": m.get("formats", ["Any Format"]),
                "formats_by_language": {"Any Language": m.get("formats", ["Any Format"])},
                "event_ids_by_option": {},
                "poster": m.get("poster") or "",
                "genres": m.get("genres") or "",
                "url": m.get("url")
            }

        grouped = {
            "now_showing_at_theatre": list(deduped_now.values()),
            "upcoming_in_city": list(deduped_up.values())
        }

        region_code = await self.get_region_code(city_slug)
        total_items = len(grouped["now_showing_at_theatre"]) + len(grouped["upcoming_in_city"])
        if len(grouped["now_showing_at_theatre"]) == 0:
            cached_tm = load_cached_bucket("theatre_movies", cache_key)
            if cached_tm and isinstance(cached_tm.get("data"), dict):
                cached_grouped = cached_tm["data"]
                if cached_grouped.get("now_showing_at_theatre") or total_items == 0:
                    meta = {
                        "source": "synced_cache",
                        "fetched_at": cached_tm.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                        "city": city_slug,
                        "region_code": region_code,
                        "theatre_id": theatre_id_clean,
                        "request_url": cinema_url,
                    }
                    self._cache_theatre_movies[cache_key] = (now, cached_grouped, meta)
                    return {"data": cached_grouped, "metadata": meta}

        meta = {
            "source": "bookmyshow_live",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "city": city_slug,
            "region_code": region_code,
            "theatre_id": theatre_id_clean,
            "request_url": cinema_url
        }
        self._cache_theatre_movies[cache_key] = (now, grouped, meta)
        if len(grouped["now_showing_at_theatre"]) > 0 or total_items > 0:
            if len(grouped["now_showing_at_theatre"]) > 0 or not load_cached_bucket("theatre_movies", cache_key):
                save_cached_bucket("theatre_movies", cache_key, grouped)
            self._record_success()
        self._record_debug("theatre_movies", cinema_url, 200, 0, total_items, city_slug, region_code, False, False)
        return {"data": grouped, "metadata": meta}

    # 4b. Fetch Movie Detail Page Metadata (languages, formats, release date, poster)
    async def get_movie_detail_metadata(self, movie_id: str, city_slug: str, movie_url: Optional[str] = None) -> Dict[str, Any]:
        """Fetches full BMS movie detail metadata (languages, dimensions, releaseDate, poster) from synopsis page."""
        cache_key = f"{city_slug}:{movie_id.upper()}"
        now = time.time()
        if cache_key in self._cache_movie_details:
            ts, cached_meta = self._cache_movie_details[cache_key]
            if (now - ts) < 120:
                return cached_meta

        target_url = movie_url or f"https://in.bookmyshow.com/movies/{city_slug}/movie/{movie_id.upper()}"
        js_detail = """() => {
            const state = window.__INITIAL_STATE__ || {};
            const queries = (state.synopsisMoviesApi && state.synopsisMoviesApi.queries) || {};
            let langs = [];
            let fmts = [];
            let releaseDate = null;
            let poster = '';
            let genres = '';
            let bookButton = false;

            for (const qVal of Object.values(queries)) {
                const d = qVal && qVal.data;
                if (!d) continue;
                const ev = (d.meta && d.meta.event) || d.eventState;
                if (ev) {
                    if (Array.isArray(ev.eventLanguage)) {
                        for (const l of ev.eventLanguage) {
                            const clean = String(l || '').trim();
                            if (clean) {
                                const cap = clean.charAt(0).toUpperCase() + clean.slice(1).toLowerCase();
                                if (!langs.includes(cap)) langs.push(cap);
                            }
                        }
                    }
                    if (ev.eventDimension) {
                        for (const f of String(ev.eventDimension).split(',')) {
                            const fClean = f.trim().toUpperCase();
                            if (fClean && !fmts.includes(fClean)) fmts.push(fClean);
                        }
                    }
                    if (ev.releaseDate && !releaseDate) releaseDate = ev.releaseDate;
                    if (ev.eventGenre && !genres) genres = String(ev.eventGenre).replace(/\\|/g, ' / ');
                    if (ev.bookButton) bookButton = true;
                }
                if (d.meta && d.meta.releaseDate && !releaseDate) {
                    releaseDate = String(d.meta.releaseDate).slice(0, 10);
                }
                if (d.bannerWidget && d.bannerWidget.multimedia && d.bannerWidget.multimedia.objectData) {
                    const obj = d.bannerWidget.multimedia.objectData;
                    if (obj.imageUrl && !poster) poster = obj.imageUrl;
                }
            }

            // Fallback / supplement from application/ld+json
            const ldScripts = Array.from(document.querySelectorAll('script[type="application/ld+json"]'));
            for (const s of ldScripts) {
                try {
                    const obj = JSON.parse(s.textContent);
                    if (obj && obj['@type'] === 'Movie') {
                        if (Array.isArray(obj.inLanguage)) {
                            for (const l of obj.inLanguage) {
                                const clean = String(l || '').trim();
                                if (clean) {
                                    const cap = clean.charAt(0).toUpperCase() + clean.slice(1).toLowerCase();
                                    if (!langs.includes(cap)) langs.push(cap);
                                }
                            }
                        }
                        if (!releaseDate && obj.releasedEvent && obj.releasedEvent.startDate) {
                            releaseDate = obj.releasedEvent.startDate;
                        } else if (!releaseDate && obj.datePublished) {
                            releaseDate = obj.datePublished;
                        }
                        if (!poster && obj.image) poster = obj.image;
                        if (!genres && Array.isArray(obj.genre)) genres = obj.genre.join(' / ');
                    }
                } catch {}
            }

            return {
                languages: langs,
                formats: fmts,
                release_date: releaseDate,
                poster: poster,
                genres: genres,
                book_button: bookButton
            };
        }"""

        try:
            res = await session_manager.evaluate_in_page(target_url, js_detail, wait_ms=1800)
            if isinstance(res, dict):
                # Normalize release_date into YYYY-MM-DD if human formatted (e.g. "Nov 05, 2026" or "3 Dec, 2026")
                raw_rd = res.get("release_date")
                if raw_rd and not re.match(r"^\d{4}-\d{2}-\d{2}$", str(raw_rd)):
                    for date_fmt in ("%Y-%m-%dT%H:%M:%S", "%b %d, %Y", "%d %b, %Y", "%d %B, %Y"):
                        try:
                            res["release_date"] = datetime.strptime(str(raw_rd).strip(), date_fmt).strftime("%Y-%m-%d")
                            break
                        except ValueError:
                            pass
                self._cache_movie_details[cache_key] = (now, res)
                return res
        except Exception as e:
            logger.warning(f"Failed fetching movie detail metadata for {movie_id}: {e}")

        return {}

    # 5. Movie Options (Languages and Formats)
    async def get_movie_options(self, movie_id: str, city: str, theatre_id: Optional[str] = None) -> Dict[str, Any]:
        city_slug = city.lower().strip()
        movie_id_clean = movie_id.strip().upper()

        target_movie = None
        is_upcoming = False

        if theatre_id and not settings.MOCK_BMS:
            grouped = await self.get_movies_for_theatre(city_slug, theatre_id)
            for m in grouped["data"].get("now_showing_at_theatre", []):
                all_ids = [m["id"].upper()] + [eid.upper() for eid in m.get("event_ids", [])]
                if movie_id_clean in all_ids:
                    target_movie = m
                    break
            if not target_movie:
                for m in grouped["data"].get("upcoming_in_city", []):
                    all_ids = [m["id"].upper()] + [eid.upper() for eid in m.get("event_ids", [])]
                    if movie_id_clean in all_ids:
                        target_movie = m
                        is_upcoming = True
                        break
        elif theatre_id and settings.MOCK_BMS:
            grouped = await self.get_movies_for_theatre(city_slug, theatre_id)
            for m in grouped["data"].get("now_showing_at_theatre", []):
                if movie_id_clean == m["id"].upper():
                    target_movie = m
                    break
            if not target_movie:
                for m in grouped["data"].get("upcoming_in_city", []):
                    if movie_id_clean == m["id"].upper():
                        target_movie = m
                        is_upcoming = True
                        break

        if not target_movie:
            all_movies = await self.get_movies(city_slug)
            target_movie = next(
                (m for m in all_movies["data"] if m["id"].upper() == movie_id_clean or movie_id_clean in [eid.upper() for eid in m.get("event_ids", [])]),
                None
            )

        raw_langs = [l for l in ((target_movie or {}).get("languages") or []) if l not in ("Any Language", "Not published yet")]
        raw_fmts = [f for f in ((target_movie or {}).get("formats") or []) if f not in ("Any Format", "Not published yet")]
        release_date = (target_movie or {}).get("release_date")
        poster = (target_movie or {}).get("poster") or ""
        genres = (target_movie or {}).get("genres") or ""

        # For upcoming or incomplete movies in live mode, enrich/merge from the BMS movie detail page
        if not settings.MOCK_BMS and (is_upcoming or not target_movie or not raw_langs or not raw_fmts or not release_date):
            detail = await self.get_movie_detail_metadata(movie_id_clean, city_slug, (target_movie or {}).get("url"))
            if detail:
                for l in (detail.get("languages") or []):
                    if l not in raw_langs:
                        raw_langs.append(l)
                for f in (detail.get("formats") or []):
                    if f not in raw_fmts:
                        raw_fmts.append(f)
                if not release_date and detail.get("release_date"):
                    release_date = detail["release_date"]
                if not poster and detail.get("poster"):
                    poster = detail["poster"]
                if not genres and detail.get("genres"):
                    genres = detail["genres"]

        metadata_unpublished = (len(raw_langs) == 0 and len(raw_fmts) == 0)
        langs = raw_langs + ["Any Language"] if raw_langs else ["Any Language"]
        fmts = raw_fmts + ["Any Format"] if raw_fmts else ["Any Format"]

        raw_fmt_map = (target_movie or {}).get("formats_by_language") or {}
        if is_upcoming or not target_movie or not raw_fmt_map:
            fmt_by_lang = {l: list(fmts) for l in langs}
        else:
            fmt_by_lang = {}
            for l in langs:
                if l == "Any Language":
                    fmt_by_lang[l] = list(fmts)
                else:
                    lang_fmts = [f for f in (raw_fmt_map.get(l) or []) if f != "Any Format"]
                    if lang_fmts:
                        fmt_by_lang[l] = lang_fmts + ["Any Format"]
                    else:
                        fmt_by_lang[l] = list(fmts)

        return {
            "languages": langs,
            "formats": fmts,
            "formats_by_language": fmt_by_lang,
            "event_ids_by_option": (target_movie or {}).get("event_ids_by_option") or {},
            "release_date": release_date,
            "poster": poster,
            "genres": genres,
            "metadata_unpublished": metadata_unpublished
        }

    # 5b. Live Movie Search (for any upcoming / new release not yet in top viewport)
    async def search_movies(self, city: str, query: str) -> List[Dict[str, Any]]:
        city_slug = city.lower().strip()
        q_clean = query.strip()
        if not q_clean:
            return []

        if settings.MOCK_BMS:
            movies_res = await self.get_movies(city_slug)
            return [m for m in movies_res["data"] if q_clean.lower() in m["name"].lower()]

        region_code = await self.get_region_code(city_slug)
        search_results: List[Dict[str, Any]] = []
        seen_ids = set()

        # 1. Check BMS quick-search endpoint inside browser context (bypasses Cloudflare cleanly)
        try:
            js_search = """async () => {
                const q = encodeURIComponent(__QUERY__);
                const rgn = encodeURIComponent(__RGN__);
                const resp = await fetch(`https://in.bookmyshow.com/api/explore/v1/discover/search?q=${q}&rgn=${rgn}&type=MT`);
                if (!resp.ok) return [];
                const data = await resp.json();
                const items = [];
                const hits = (data && (data.hits || data.results || (data.BookMyShow && data.BookMyShow.arrResult))) || [];
                for (const h of hits) {
                    const code = (h.eventCode || h.id || h.code || '').trim().toUpperCase();
                    const title = (h.title || h.eventName || h.name || '').trim();
                    if (code && title && code.startsWith('ET')) {
                        items.push({
                            id: code,
                            name: title,
                            status: 'upcoming',
                            languages: ['Any Language'],
                            formats: ['Any Format'],
                            tag: 'Found via BMS Search',
                            url: h.url || ''
                        });
                    }
                }
                return items;
            }""".replace("__QUERY__", json.dumps(q_clean)).replace("__RGN__", json.dumps(region_code))
            api_hits = await session_manager.evaluate_in_page(f"https://in.bookmyshow.com/explore/movies-{city_slug}", js_search, wait_ms=500)
            for h in (api_hits or []):
                if h.get("id") and h["id"] not in seen_ids:
                    seen_ids.add(h["id"])
                    search_results.append(h)
        except Exception as e:
            logger.debug(f"BMS discover search query skipped/failed: {e}")

        # 2. Also match across already cached city + upcoming movies
        q_norm = self._clean_title_for_match(q_clean)
        for source_list in [
            (self._cache_movies.get(city_slug) or (0, [], {}))[1],
            (self._cache_upcoming_movies.get(city_slug) or (0, []))[1],
        ]:
            for m in source_list:
                mid = (m.get("id") or "").upper()
                if mid and mid not in seen_ids and q_norm in self._clean_title_for_match(m.get("name")):
                    seen_ids.add(mid)
                    search_results.append({
                        "id": mid,
                        "name": m["name"],
                        "status": m.get("status", "upcoming"),
                        "languages": m.get("languages", ["Any Language"]),
                        "formats": m.get("formats", ["Any Format"]),
                        "poster": m.get("poster", ""),
                        "genres": m.get("genres", ""),
                        "tag": m.get("tag") or "Booking not open yet",
                        "url": m.get("url", "")
                    })

        return search_results[:20]

    # 6. Selectable Dates (always Asia/Kolkata IST for cloud consistency)
    async def get_dates(self, city: str, theatre_id: Optional[str] = None, movie_id: Optional[str] = None) -> List[Dict[str, str]]:
        dates = []
        today = datetime.now(ZoneInfo("Asia/Kolkata"))
        for i in range(14):
            day = today + timedelta(days=i)
            dates.append({
                "date": day.strftime("%Y-%m-%d"),
                "label": day.strftime("%a, %d %b")
            })
        return dates

    # 7. Showtimes check
    async def get_showtimes(
        self,
        city: str,
        movie_id: str,
        date: str,
        theatre_id: Optional[str] = None,
        movie_name: Optional[str] = None
    ) -> Dict[str, Any]:
        group_key = f"{city}:{movie_id}:{date}"

        if settings.MOCK_BMS:
            self._mock_poll_counts[group_key] = self._mock_poll_counts.get(group_key, 0) + 1
            count = self._mock_poll_counts[group_key]
            logger.info(f"[MOCK BMS] Checking showtimes for {group_key} (Poll #{count})")
            if count == 1:
                return {"booking_open": False, "theatres": []}
            else:
                return {
                    "booking_open": True,
                    "theatres": [
                        {
                            "id": "PVVC",
                            "name": "PVR: Vega City, Bannerghatta Road",
                            "area": "Bannerghatta Road",
                            "shows": [
                                {
                                    "show_id": "SH1",
                                    "time": "10:30 AM",
                                    "language": "Telugu",
                                    "format": "IMAX 2D",
                                    "status": "AVAILABLE",
                                    "booking_url": "https://in.bookmyshow.com/booktickets/PVVC/SH1",
                                    "prices": ["Rs. 250", "Rs. 350"]
                                },
                                {
                                    "show_id": "SH2",
                                    "time": "02:15 PM",
                                    "language": "Telugu",
                                    "format": "IMAX 2D",
                                    "status": "AVAILABLE",
                                    "booking_url": "https://in.bookmyshow.com/booktickets/PVVC/SH2",
                                    "prices": ["Rs. 250", "Rs. 350"]
                                }
                            ]
                        },
                        {
                            "id": "PFSC",
                            "name": "PVR: Alveal Fun Savvy Mall, Coimbatore",
                            "area": "PN Pudur",
                            "shows": [
                                {
                                    "show_id": "SH3",
                                    "time": "10:30 AM",
                                    "language": "Tamil",
                                    "format": "2D",
                                    "status": "AVAILABLE",
                                    "booking_url": "https://in.bookmyshow.com/booktickets/PFSC/SH3",
                                    "prices": ["Rs. 190", "Rs. 250"]
                                }
                            ]
                        }
                    ]
                }

        # Real Live BMS showtimes extraction
        date_yyyymmdd = date.replace("-", "")
        city_slug = city.lower().strip()
        region_code = await self.get_region_code(city_slug)

        # 1. If theatre_id is provided, query cinema buytickets page directly (comprehensive & exact)
        cinema_error: Optional[str] = None
        if theatre_id:
            try:
                cinema_url = f"https://in.bookmyshow.com/cinemas/{city_slug}/slug/buytickets/{theatre_id.upper()}/{date_yyyymmdd}"
                js_cinema = """() => {
                    const targetDate = '__TARGET_DATE__';
                    const currentUrl = window.location.href;
                    const urlDateMatch = currentUrl.match(/\\/(\\d{8})(?:[/?#]|$)/);
                    const pageDate = urlDateMatch ? urlDateMatch[1] : null;

                    // If BookMyShow redirected to a different date (e.g. today's date), booking is NOT open for targetDate
                    if (pageDate && pageDate !== targetDate) {
                        return {
                            redirected: true,
                            page_date: pageDate,
                            target_date: targetDate,
                            cinema_name: "",
                            movies: []
                        };
                    }

                    const movieAnchors = Array.from(document.querySelectorAll('a[href*="/movies/"]'));
                    const movies = [];
                    const seen = new Set();

                    for (const a of movieAnchors) {
                        if (a.closest('footer') || a.closest('header') || a.closest('nav')) continue;
                        const href = a.href;
                        const match = href.match(/\\/movies\\/[^\\/]+\\/([^\\/]+)\\/([A-Z0-9]+)/i);
                        if (!match) continue;

                        const eventId = match[2].trim().toUpperCase();

                        // Walk up strictly within a single movie screening row (movieLinkCount <= 1)
                        let cur = a;
                        let rowContainer = null;
                        for (let depth = 0; depth < 5 && cur && cur !== document.body; depth++) {
                            const mCount = cur.querySelectorAll('a[href*="/movies/"]').length;
                            if (mCount > 1) break;
                            if (/\\b\\d{1,2}:\\d{2}\\s*(?:AM|PM)\\b/i.test(cur.innerText || '')) {
                                rowContainer = cur;
                            }
                            cur = cur.parentElement;
                        }
                        if (!rowContainer) continue;

                        const headerEl = a.parentElement || rowContainer;
                        const headerLines = (headerEl.innerText || a.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                        let title = headerLines[0] || match[1];
                        title = title.replace(/\\((?:U|UA|UA\\d+\\+|A|S|PG|PG-13|R|G|\\d{4})\\)/gi, '').replace(/\\(.*?\\)/g, '').trim();

                        let lang = "";
                        let fmt = "";
                        for (const line of headerLines.slice(1, 5)) {
                            const cleanedLine = line.replace(/^,+/, '').trim();
                            if (!cleanedLine) continue;
                            const parts = cleanedLine.split(',').map(p => p.trim()).filter(Boolean);
                            for (const p of parts) {
                                if (/^(2D|3D|4DX|4DX 2D|4DX 3D|IMAX|IMAX 2D|IMAX 3D|ICE|ICE 3D|SCREEN\\s*X|2D SCREEN\\s*X|3D SCREEN\\s*X|DOLBY\\s*ATMOS|DOLBY\\s*CINEMA(?:\\s*[23]D)?|EPIQ(?:\\s*3D)?|MX4D(?:\\s*3D)?|HDR\\s*BY\\s*BARCO)$/i.test(p)) {
                                    fmt = p.toUpperCase();
                                } else if (/^[A-Za-z][A-Za-z\\s-]{1,20}$/.test(p) && !/^(U|UA|A|S|NEW|AVAILABLE|FAST\\s*FILLING)$/i.test(p)) {
                                    lang = p.charAt(0).toUpperCase() + p.slice(1).toLowerCase();
                                }
                            }
                        }

                        const key = eventId + ':' + lang + ':' + fmt;
                        if (seen.has(key)) continue;
                        seen.add(key);

                        const times = rowContainer.innerText.match(/\\b\\d{1,2}:\\d{2}\\s*(?:AM|PM)\\b/gi) || [];
                        if (times.length === 0) continue;

                        movies.push({
                            event_id: eventId,
                            title: title,
                            language: lang || "Any Language",
                            format: fmt || "2D",
                            times: times,
                            href: href
                        });
                    }

                    let cinemaName = "";
                    const h1 = document.querySelector('h1');
                    if (h1 && h1.innerText) {
                        cinemaName = h1.innerText.trim();
                    } else {
                        const titleParts = document.title.split('|');
                        cinemaName = titleParts[0].trim();
                    }

                    return { redirected: false, cinema_name: cinemaName, movies: movies };
                }""".replace("__TARGET_DATE__", date_yyyymmdd)
                raw_cinema = await session_manager.evaluate_in_page(cinema_url, js_cinema, wait_ms=2000)

                if raw_cinema.get("redirected"):
                    logger.info(
                        f"BookMyShow cinema page redirected from {date_yyyymmdd} to {raw_cinema.get('page_date')}. "
                        f"Bookings for {date} at {theatre_id} are not yet open."
                    )
                    return {"booking_open": False, "theatres": []}

                cinema_name = raw_cinema.get("cinema_name") or theatre_id
                all_movies = raw_cinema.get("movies", [])

                shows_list = []
                norm_target_name = self._clean_title_for_match(movie_name)
                target_tokens = set(norm_target_name.split())

                for m in all_movies:
                    m_id = m["event_id"]
                    m_title = m["title"]
                    norm_title = self._clean_title_for_match(m_title)

                    # Match by event_id or normalized movie title
                    is_match = False
                    if movie_id and m_id.upper() == movie_id.upper():
                        is_match = True
                    elif norm_target_name and norm_title:
                        if norm_target_name == norm_title or norm_target_name in norm_title or norm_title in norm_target_name:
                            is_match = True
                        else:
                            title_tokens = set(norm_title.split())
                            if target_tokens and title_tokens:
                                overlap = len(target_tokens & title_tokens) / max(len(target_tokens), len(title_tokens))
                                if overlap >= 0.75:
                                    is_match = True

                    if not is_match:
                        continue

                    for t in m["times"]:
                        shows_list.append({
                            "show_id": f"{theatre_id}-{m_id}-{t}",
                            "time": t,
                            "language": m["language"],
                            "format": m["format"],
                            "status": "AVAILABLE",
                            "booking_url": m["href"],
                            "movie_name": m_title,
                            "movie_id": m_id
                        })

                if shows_list:
                    return {
                        "booking_open": True,
                        "theatres": [
                            {
                                "id": theatre_id.upper(),
                                "name": cinema_name,
                                "shows": shows_list
                            }
                        ]
                    }
            except Exception as e:
                cinema_error = str(e)
                logger.warning(f"Cinema buytickets extraction failed for {theatre_id}: {cinema_error}")

        # 2. Check movie buytickets page (shows across all theatres in city)
        movie_error: Optional[str] = None
        try:
            movie_url = f"https://in.bookmyshow.com/movies/{city_slug}/slug/buytickets/{movie_id}/{date_yyyymmdd}"
            js_movie = """() => {
                const targetDate = '__TARGET_DATE__';
                const currentUrl = window.location.href;
                const urlDateMatch = currentUrl.match(/\\/(\\d{8})(?:[/?#]|$)/);
                const pageDate = urlDateMatch ? urlDateMatch[1] : null;

                // If BookMyShow redirected to a different date (e.g. today's date), booking is NOT open for targetDate
                if (pageDate && pageDate !== targetDate) {
                    return {
                        redirected: true,
                        page_date: pageDate,
                        target_date: targetDate,
                        venues: []
                    };
                }

                // Extract active language-format badge (e.g. "Tamil - 2D" or "Hindi - IMAX 3D")
                let pageLang = '';
                let pageFmt = '';
                const bodyLines = (document.body.innerText || '').split('\\n').map(l => l.trim()).filter(Boolean);
                for (const line of bodyLines.slice(0, 60)) {
                    const lfMatch = line.match(/^([A-Za-z]+)\\s*-\\s*(2D|3D|4DX(?:\\s*[23]D)?|IMAX(?:\\s*[23]D)?|ICE(?:\\s*3D)?|DOLBY[^\\n]*|EPIQ[^\\n]*|SCREEN\\s*X[^\\n]*)$/i);
                    if (lfMatch) {
                        pageLang = lfMatch[1].charAt(0).toUpperCase() + lfMatch[1].slice(1).toLowerCase();
                        pageFmt = lfMatch[2].toUpperCase();
                        break;
                    }
                }

                const buyticketLinks = Array.from(document.querySelectorAll('a[href*="/cinemas/"][href*="/buytickets/"]'));
                const venues = [];
                const seenTheatres = new Set();

                for (const a of buyticketLinks) {
                    if (a.closest('footer') || a.closest('header') || a.closest('nav')) continue;
                    const href = a.href;
                    const m = href.match(/\\/buytickets\\/([A-Z0-9]{3,})\\b/i);
                    if (!m) continue;
                    const tId = m[1].toUpperCase();
                    if (seenTheatres.has(tId)) continue;
                    seenTheatres.add(tId);

                    let cur = a;
                    let rowContainer = null;
                    for (let depth = 0; depth < 6 && cur && cur !== document.body; depth++) {
                        const vCount = cur.querySelectorAll('a[href*="/cinemas/"][href*="/buytickets/"]').length;
                        if (vCount > 1) break;
                        if (/\\b\\d{1,2}:\\d{2}\\s*(?:AM|PM)\\b/i.test(cur.innerText || '')) {
                            rowContainer = cur;
                        }
                        cur = cur.parentElement;
                    }
                    if (!rowContainer) continue;

                    const lines = rowContainer.innerText.split('\\n').map(l => l.trim()).filter(Boolean);
                    const tName = lines[0] || a.innerText || tId;
                    const times = rowContainer.innerText.match(/\\b\\d{1,2}:\\d{2}\\s*(?:AM|PM)\\b/gi) || [];
                    if (times.length === 0) continue;

                    venues.push({
                        id: tId,
                        name: tName,
                        href: href,
                        times: times,
                        language: pageLang || 'Any Language',
                        format: pageFmt || '2D'
                    });
                }
                return { redirected: false, venues: venues };
            }""".replace("__TARGET_DATE__", date_yyyymmdd)
            raw_movie = await session_manager.evaluate_in_page(movie_url, js_movie, wait_ms=2500)
            if isinstance(raw_movie, dict) and raw_movie.get("redirected"):
                logger.info(
                    f"BookMyShow movie page redirected from {date_yyyymmdd} to {raw_movie.get('page_date')}. "
                    f"Bookings for {date} for movie {movie_id} are not yet open."
                )
                return {"booking_open": False, "theatres": []}

            venues = raw_movie.get("venues", []) if isinstance(raw_movie, dict) else (raw_movie if isinstance(raw_movie, list) else [])
            if venues:
                theatres_list = []
                has_any_shows = False
                for v in venues:
                    t_shows = []
                    for t in v.get("times", []):
                        has_any_shows = True
                        t_shows.append({
                            "show_id": f"{v['id']}-{t}",
                            "time": t,
                            "language": v.get("language") or "Any Language",
                            "format": v.get("format") or "2D",
                            "status": "AVAILABLE",
                            "booking_url": v.get("href", movie_url)
                        })
                    if t_shows:
                        theatres_list.append({
                            "id": v["id"],
                            "name": v["name"],
                            "shows": t_shows
                        })
                if has_any_shows:
                    return {
                        "booking_open": True,
                        "theatres": theatres_list
                    }
        except Exception as e:
            movie_error = str(e)
            logger.warning(f"Movie buytickets extraction failed for {movie_id}: {movie_error}")

        if (theatre_id and cinema_error and movie_error) or (not theatre_id and movie_error):
            raise RuntimeError(cinema_error or movie_error)

        return {"booking_open": False, "theatres": []}

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None


bms_client = BMSClient()
