# BookMyShow (BMS) API & Endpoint Architecture

This document documents the discovered endpoints, network patterns, data models, headers, and bot protection behavior of BookMyShow.

---

## 1. Discovery Overview & Architecture

BookMyShow operates on a modern Next.js/React web stack backed by internal JSON discovery APIs and CDN-cached static and dynamic endpoints.

### Core Endpoints

#### 1. Regions / Cities
- **URL**: `https://in.bookmyshow.com/api/explore/v1/discover/regions`
- **Method**: `GET`
- **Headers**:
  - `x-app-code`: `WEB`
  - `x-platform-code`: `DESKTOP-WEB`
  - `x-platform`: `WEB`
  - `user-agent`: Standard desktop browser User-Agent
- **Response Structure**:
  - `BookMyShow.TopCities`: Array of top cities (`RegionCode`, `RegionName`, `RegionSlug`, `Alias`, `SubRegions`).
  - `BookMyShow.OtherCities`: Array of other tier-2/tier-3 cities.
- **Key Codes**:
  - `BANG` -> Bengaluru (`bengaluru`)
  - `MUMBAI` -> Mumbai (`mumbai`)
  - `NCR` -> National Capital Region (`ncr`)
  - `HYD` -> Hyderabad (`hyderabad`)
  - `CHEN` -> Chennai (`chennai`)
  - `PUNE` -> Pune (`pune`)
  - `KOLK` -> Kolkata (`kolkata`)

#### 2. Now Showing Movies
- **URL**: `https://in.bookmyshow.com/api/explore/v1/discover/movies-{region_slug}?embedded=true`
- **Method**: `GET`
- **Required Headers**:
  - `x-app-code`: `WEB`
  - `x-platform-code`: `DESKTOP-WEB`
  - `x-platform`: `WEB`
  - `x-bms-id`: Cookie/Session identifier
  - `referer`: `https://in.bookmyshow.com/explore/movies-{region_slug}`
- **Response Structure**:
  - `listings[]`: Contains array of UI widgets (`listing-desktop-1` through `listing-desktop-N`).
  - Each listing has `cards[]`:
    - `analytics.event_code`: Event code identifier (e.g. `ET00521157`).
    - `analytics.title`: Movie title (e.g. `DNK`, `Bouma`, `Ghost Soldier`).
    - `analytics.language`: Primary language (e.g. `telugu`, `hindi`, `english`).
    - `analytics.genre`: Genre string (e.g. `comedy|crime`).
    - `ctaUrl`: Deep link to movie or booking (e.g. `https://in.bookmyshow.com/movies/bengaluru/dnk/ET00521157`).
    - `image.url`: Poster URL.
  - `filters[]`:
    - `Languages`: Available language filters and counts (`items[].label`).
    - `Format`: Available format filters (`2D`, `3D`, `IMAX 2D`, `4DX`, etc.).
    - `Genres`: Action, Comedy, Drama, etc.

#### 3. Upcoming Movies ("Coming Soon")
- **URL**: `https://in.bookmyshow.com/api/explore/v1/discover/upcoming-movies-{region_slug}?embedded=true`
- **Method**: `GET`
- **Web URL**: `https://in.bookmyshow.com/explore/upcoming-movies-{region_slug}`
- **Response Structure**:
  - Mirrors the structure of now showing movies, with cards containing upcoming release dates (`release_date`, `expected_date`) and `status: "upcoming"`.
  - Also embedded directly in the initial page via `window.__NEXT_DATA__` (`props.pageProps.initialState.explore`).

#### 4. Showtimes / Theatres & Schedules
- **URL Pattern**:
  - QuickBook / Showtimes API: `https://in.bookmyshow.com/serv/getData?cmd=GETSHOWTIMESBYEVENT&f=json&vc={region_code}&ec={event_code}&dc={date_yyyymmdd}`
  - Or web showtimes page: `https://in.bookmyshow.com/buytickets/{movie_slug}-{region_slug}/movie-{region_code}-{event_code}-MT/{date_yyyymmdd}`
- **Payload Data Mappings**:
  - `Venues[]`: List of cinema theatres/venues.
    - `VenueCode`: Unique theatre ID (e.g. `PVRV`, `CPKT`, `IMXW`).
    - `VenueName`: Full cinema name (e.g. `PVR: Vega City, Bannerghatta Road`).
    - `SubRegionName`: Area / Locality.
    - `ShowTimes[]`:
      - `ShowTime`: Formatted time (e.g. `04:15 PM`).
      - `Format`: `2D`, `3D`, `IMAX 2D`, `4DX`, `ICE`, etc.
      - `Language`: `Hindi`, `English`, `Telugu`, etc.
      - `Availability`: `AVAILABLE`, `FAST_FILLING`, `ALMOST_FULL`, `SOLD_OUT`.
      - `Categories[]`: Seat pricing tiers and prices.

---

## 2. Bot Protection & Cloudflare WAF Detection

BookMyShow employs Cloudflare WAF protection with TLS fingerprinting (JA3/JA4) and behavioral heuristics:

### Signals of Bot Blocking
1. **HTTP 403 Forbidden**:
   - Title: `<title>Attention Required! | Cloudflare</title>` or `<title>Just a moment...</title>`.
   - Content: "Sorry, you have been blocked", Cloudflare Ray ID footer.
   - Missing expected JSON keys (`listings`, `filters`, `BookMyShow`).
2. **HTTP 429 Too Many Requests**:
   - Rate limit reached from high-frequency polling from a single IP.
3. **Challenge / Turnstile Page**:
   - A Cloudflare interstitial waiting for Turnstile resolution.

### Mitigation Strategy (Hybrid Architecture)
- **Playwright Persistent Context**:
  - Runs in `.browser_profile/` with realistic browser fingerprints, disabling automation indicators (`--disable-blink-features=AutomationControlled`).
  - Bootstraps cookies (`bm_sz`, `_cfuvid`, `bms-id`, etc.) and tokens.
- **Block Fallback**:
  - If lightweight `httpx` encounters a 403, 429, or HTML block response, the engine marks the session stale.
  - Automatically triggers `session.refresh_session()`.
  - Falls back to Playwright page fetch for reliable extraction.
- **Scraper Health Monitoring**:
  - Tracks consecutive failures. If 5 consecutive failures occur, flags "scraper unhealthy", shows an alert banner in the UI, and sends a rate-limited email notification to the user.
- **Polite Polling**:
  - Grouping requests by `(city, movie_id, date)` so that 10 users watching the same movie only generate 1 BMS request per interval.
  - Request jitter (±10-15%) to avoid uniform periodic patterns.
  - Connection pooling with HTTP/2 reuse.
