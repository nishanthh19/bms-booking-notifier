import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger("bms_parsers")


def normalize_string(val: Optional[str]) -> str:
    if not val:
        return ""
    return " ".join(val.strip().split()).lower()


def parse_regions_response(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extracts cities from BookMyShow regions response."""
    cities = []
    bms = data.get("BookMyShow", {})
    top_cities = bms.get("TopCities", [])
    other_cities = bms.get("OtherCities", [])

    for c in top_cities:
        code = c.get("RegionCode", "").strip().upper()
        name = c.get("RegionName", "").strip()
        slug = c.get("RegionSlug", "").strip().lower()
        if not code or not name:
            logger.warning(f"Dropping region missing code or name: {c}")
            continue
        cities.append({
            "code": code,
            "name": name,
            "slug": slug or name.lower().replace(" ", "-"),
            "is_top": True
        })

    for c in other_cities:
        code = c.get("RegionCode", "").strip().upper()
        name = c.get("RegionName", "").strip()
        slug = c.get("RegionSlug", "").strip().lower()
        if not code or not name:
            logger.warning(f"Dropping region missing code or name: {c}")
            continue
        cities.append({
            "code": code,
            "name": name,
            "slug": slug or name.lower().replace(" ", "-"),
            "is_top": False
        })

    return cities


def parse_theatres_response(data: Any, city: str = "") -> List[Dict[str, Any]]:
    """
    Extracts authentic venues/theatres from BMS response.
    Drops any item missing an authentic ID or name.
    """
    if not data:
        return []

    venues = []
    if isinstance(data, list):
        venues = data
    elif isinstance(data, dict):
        if "theatres" in data and isinstance(data["theatres"], list):
            venues = data["theatres"]
        elif "BookMyShow" in data and isinstance(data["BookMyShow"], dict):
            venues = data["BookMyShow"].get("arrVenues", [])
        elif "Venues" in data and isinstance(data["Venues"], list):
            venues = data["Venues"]
        elif "cinemas" in data and isinstance(data["cinemas"], list):
            venues = data["cinemas"]

    theatres = []
    seen = set()
    for v in venues:
        v_id = (v.get("VenueCode") or v.get("id") or "").strip().upper()
        v_name = (v.get("VenueName") or v.get("name") or "").strip()
        v_area = (v.get("SubRegionName") or v.get("area") or "").strip()
        v_city = (v.get("city") or city or "").strip().lower()

        # Strict validation: Drop items missing real ID or name
        if not v_id or not v_name:
            logger.warning(f"Dropping invalid theatre item missing authentic ID or Name: {v}")
            continue

        if v_id in seen:
            continue
        seen.add(v_id)

        theatres.append({
            "id": v_id,
            "name": v_name,
            "area": v_area,
            "city": v_city
        })

    return theatres


def parse_movies_response(data: Dict[str, Any], status: str = "now_showing") -> List[Dict[str, Any]]:
    """Extracts authentic movies from explore movies listing payload."""
    movies = []
    seen_ids = set()

    listings = data.get("listings", [])
    for listing in listings:
        cards = listing.get("cards", [])
        for card in cards:
            analytics = card.get("analytics", {})
            event_code = analytics.get("event_code") or card.get("id")
            title = analytics.get("title") or card.get("seoText")

            # Drop items missing real BMS ID or title
            if not event_code or not title:
                logger.warning(f"Dropping movie card missing event_code or title: {card}")
                continue

            event_code = event_code.strip()
            title = title.strip()

            if event_code in seen_ids:
                continue
            seen_ids.add(event_code)

            # Language parsing from actual BMS card metadata
            raw_lang = analytics.get("language") or ""
            langs = []
            if raw_lang:
                langs = [l.strip().capitalize() for l in raw_lang.split("|") if l.strip()]

            # Also check text components for extra actual languages
            for text_obj in card.get("text", []):
                for comp in text_obj.get("components", []):
                    comp_text = comp.get("text", "").strip()
                    # If line has comma-separated languages
                    for part in comp_text.split(","):
                        p = part.strip()
                        if p and p.isalpha() and len(p) >= 3 and p.capitalize() not in langs:
                            if any(known in p.lower() for known in ["tamil", "telugu", "hindi", "english", "kannada", "malayalam", "bengali", "marathi", "gujarati", "punjabi"]):
                                langs.append(p.capitalize())

            # If no language published yet
            if not langs:
                langs = ["Any Language"]

            # Formats from actual BMS tags
            formats = []
            for tag in card.get("tags", []):
                t_label = tag.get("label", "").strip()
                if t_label and t_label not in formats:
                    formats.append(t_label)

            for text_obj in card.get("text", []):
                for comp in text_obj.get("components", []):
                    comp_text = comp.get("text", "").strip()
                    for fmt_cand in ["2D", "3D", "IMAX 2D", "IMAX 3D", "4DX", "4DX 3D", "ICE", "ScreenX", "Dolby Atmos"]:
                        if fmt_cand.lower() in comp_text.lower() and fmt_cand not in formats:
                            formats.append(fmt_cand)

            if not formats:
                formats = ["Any Format"]

            cta_url = card.get("ctaUrl") or ""
            poster_url = card.get("image", {}).get("url") or ""
            release_date = analytics.get("release_date") or None

            movies.append({
                "id": event_code,
                "name": title,
                "status": status,
                "release_date": release_date,
                "languages": langs,
                "formats": formats,
                "poster": poster_url,
                "url": cta_url
            })

    return movies


def parse_showtimes_response(data: Dict[str, Any]) -> Dict[str, Any]:
    """Standardizes showtimes response using authentic BMS data."""
    if not data or not isinstance(data, dict):
        return {"booking_open": False, "theatres": []}

    # If already parsed structure
    if "theatres" in data and isinstance(data["theatres"], list):
        theatres = data["theatres"]
        has_open_shows = False
        for t in theatres:
            for s in t.get("shows", []):
                if s.get("status", "").upper() != "SOLD_OUT":
                    has_open_shows = True
        return {
            "booking_open": data.get("booking_open", has_open_shows),
            "theatres": theatres
        }

    venues = data.get("BookMyShow", {}).get("arrVenues", []) or data.get("Venues", [])
    if not venues:
        return {"booking_open": False, "theatres": []}

    theatres_list = []
    has_bookable = False

    for v in venues:
        venue_id = (v.get("VenueCode") or v.get("id") or "").strip().upper()
        venue_name = (v.get("VenueName") or v.get("name") or "").strip()
        area = (v.get("SubRegionName") or v.get("area") or "").strip()

        if not venue_id or not venue_name:
            continue

        shows_list = []
        raw_shows = v.get("ShowTimes", []) or v.get("shows", [])
        for s in raw_shows:
            show_time = (s.get("ShowTime") or s.get("time") or "").strip()
            fmt = (s.get("Format") or s.get("format") or "2D").strip()
            lang = (s.get("Language") or s.get("language") or "Any Language").strip()
            avail = (s.get("Availability") or s.get("status") or "AVAILABLE").upper().strip()

            if avail != "SOLD_OUT":
                has_bookable = True

            prices = []
            for cat in s.get("Categories", []):
                cat_name = cat.get("CategoryName", "")
                cat_price = cat.get("Price", "")
                if cat_price:
                    prices.append(f"{cat_name}: Rs. {cat_price}" if cat_name else f"Rs. {cat_price}")

            shows_list.append({
                "show_id": s.get("SessionId") or s.get("show_id") or f"{venue_id}-{show_time}",
                "time": show_time,
                "language": lang,
                "format": fmt,
                "status": avail,
                "booking_url": s.get("BookingUrl") or f"https://in.bookmyshow.com/booktickets/{venue_id}",
                "prices": prices
            })

        if shows_list:
            theatres_list.append({
                "id": venue_id,
                "name": venue_name,
                "area": area,
                "shows": shows_list
            })

    return {
        "booking_open": has_bookable and len(theatres_list) > 0,
        "theatres": theatres_list
    }
