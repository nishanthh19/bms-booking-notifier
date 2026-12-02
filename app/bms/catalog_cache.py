import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.models import SystemSetting, utc_now

logger = logging.getLogger("bms_catalog_cache")

CATALOG_CACHE_KEY = "sync_catalog_cache"

DEFAULT_FALLBACK_CITIES: List[Dict[str, Any]] = [
    {"code": "COIM", "name": "Coimbatore", "slug": "coimbatore", "is_top": True},
    {"code": "CHEN", "name": "Chennai", "slug": "chennai", "is_top": True},
    {"code": "BANG", "name": "Bengaluru", "slug": "bengaluru", "is_top": True},
    {"code": "MUMBAI", "name": "Mumbai", "slug": "mumbai", "is_top": True},
    {"code": "HYD", "name": "Hyderabad", "slug": "hyderabad", "is_top": True},
    {"code": "NCR", "name": "Delhi-NCR", "slug": "national-capital-region-ncr", "is_top": True},
    {"code": "PUNE", "name": "Pune", "slug": "pune", "is_top": True},
    {"code": "KOLK", "name": "Kolkata", "slug": "kolkata", "is_top": True},
    {"code": "KOCH", "name": "Kochi", "slug": "kochi", "is_top": True},
    {"code": "AHD", "name": "Ahmedabad", "slug": "ahmedabad", "is_top": True},
    {"code": "CHD", "name": "Chandigarh", "slug": "chandigarh", "is_top": True},
    {"code": "MADU", "name": "Madurai", "slug": "madurai", "is_top": False},
    {"code": "TRIC", "name": "Tiruchirappalli", "slug": "tiruchirappalli", "is_top": False},
    {"code": "SALE", "name": "Salem", "slug": "salem", "is_top": False},
    {"code": "EROD", "name": "Erode", "slug": "erode", "is_top": False},
    {"code": "TIRU", "name": "Tiruppur", "slug": "tiruppur", "is_top": False},
    {"code": "VELL", "name": "Vellore", "slug": "vellore", "is_top": False},
    {"code": "POND", "name": "Puducherry", "slug": "puducherry", "is_top": False},
    {"code": "TRIV", "name": "Thiruvananthapuram", "slug": "thiruvananthapuram", "is_top": False},
    {"code": "JAIP", "name": "Jaipur", "slug": "jaipur", "is_top": False},
    {"code": "LUCK", "name": "Lucknow", "slug": "lucknow", "is_top": False},
    {"code": "INDO", "name": "Indore", "slug": "indore", "is_top": False},
    {"code": "BHOP", "name": "Bhopal", "slug": "bhopal", "is_top": False},
    {"code": "VIZA", "name": "Visakhapatnam", "slug": "visakhapatnam", "is_top": False},
    {"code": "VIJW", "name": "Vijayawada", "slug": "vijayawada", "is_top": False},
    {"code": "SURA", "name": "Surat", "slug": "surat", "is_top": False},
    {"code": "NAGP", "name": "Nagpur", "slug": "nagpur", "is_top": False},
    {"code": "VADO", "name": "Vadodara", "slug": "vadodara", "is_top": False},
    {"code": "GOA", "name": "Goa", "slug": "goa", "is_top": False},
    {"code": "BHUB", "name": "Bhubaneswar", "slug": "bhubaneswar", "is_top": False},
    {"code": "MYSR", "name": "Mysuru", "slug": "mysuru", "is_top": False},
    {"code": "MANG", "name": "Mangaluru", "slug": "mangaluru", "is_top": False},
]


def _empty_cache() -> Dict[str, Any]:
    return {
        "cities": None,
        "theatres": {},
        "movies": {},
        "theatre_movies": {},
    }


def _parse_ts(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def load_catalog_cache(db: Optional[Session] = None) -> Dict[str, Any]:
    own_db = db is None
    sess = db or SessionLocal()
    try:
        row = sess.query(SystemSetting).filter(SystemSetting.key == CATALOG_CACHE_KEY).first()
        if not row or not row.value:
            return _empty_cache()
        data = json.loads(row.value)
        if not isinstance(data, dict):
            return _empty_cache()
        base = _empty_cache()
        base["cities"] = data.get("cities")
        for b in ("theatres", "movies", "theatre_movies"):
            if isinstance(data.get(b), dict):
                base[b] = data[b]
        return base
    except Exception as e:
        logger.debug(f"Could not load catalog cache: {e}")
        return _empty_cache()
    finally:
        if own_db:
            sess.close()


def _trim_bucket(bucket_dict: Dict[str, Dict[str, Any]], limit: int) -> Dict[str, Dict[str, Any]]:
    if len(bucket_dict) <= limit:
        return bucket_dict
    ordered = sorted(
        bucket_dict.items(),
        key=lambda kv: (kv[1] or {}).get("updated_at", ""),
        reverse=True,
    )[:limit]
    return dict(ordered)


def save_catalog_cache(cache: Dict[str, Any], db: Optional[Session] = None):
    cache["theatres"] = _trim_bucket(cache.get("theatres") or {}, 30)
    cache["movies"] = _trim_bucket(cache.get("movies") or {}, 30)
    cache["theatre_movies"] = _trim_bucket(cache.get("theatre_movies") or {}, 60)

    own_db = db is None
    sess = db or SessionLocal()
    try:
        serialized = json.dumps(cache)
        row = sess.query(SystemSetting).filter(SystemSetting.key == CATALOG_CACHE_KEY).first()
        if not row:
            sess.add(SystemSetting(key=CATALOG_CACHE_KEY, value=serialized))
        else:
            row.value = serialized
        sess.commit()
    except Exception as e:
        logger.debug(f"Could not save catalog cache: {e}")
        sess.rollback()
    finally:
        if own_db:
            sess.close()


def save_cached_bucket(bucket: str, key: Optional[str], data: Any):
    try:
        cache = load_catalog_cache()
        entry = {
            "updated_at": utc_now().isoformat(),
            "data": data,
        }
        if bucket == "cities":
            cache["cities"] = entry
        elif key:
            cache.setdefault(bucket, {})[key] = entry
        save_catalog_cache(cache)
    except Exception as e:
        logger.debug(f"Failed caching bucket {bucket}/{key}: {e}")


def load_cached_bucket(bucket: str, key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    cache = load_catalog_cache()
    if bucket == "cities":
        entry = cache.get("cities")
    elif key:
        entry = (cache.get(bucket) or {}).get(key)
    else:
        entry = None
    if isinstance(entry, dict) and entry.get("data"):
        return entry
    return None


def merge_catalog_cache(local_cache: Dict[str, Any], incoming_cache: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    if not isinstance(incoming_cache, dict) or not incoming_cache:
        return local_cache, False

    changed = False
    merged = {
        "cities": local_cache.get("cities"),
        "theatres": dict(local_cache.get("theatres") or {}),
        "movies": dict(local_cache.get("movies") or {}),
        "theatre_movies": dict(local_cache.get("theatre_movies") or {}),
    }

    inc_cities = incoming_cache.get("cities")
    if isinstance(inc_cities, dict) and inc_cities.get("data"):
        cur_dt = _parse_ts((merged.get("cities") or {}).get("updated_at"))
        inc_dt = _parse_ts(inc_cities.get("updated_at"))
        if inc_dt and (not cur_dt or inc_dt > cur_dt):
            merged["cities"] = inc_cities
            changed = True

    for bucket in ("theatres", "movies", "theatre_movies"):
        inc_map = incoming_cache.get(bucket) or {}
        if not isinstance(inc_map, dict):
            continue
        cur_map = merged[bucket]
        for k, inc_entry in inc_map.items():
            if not isinstance(inc_entry, dict) or not inc_entry.get("data"):
                continue
            cur_dt = _parse_ts((cur_map.get(k) or {}).get("updated_at"))
            inc_dt = _parse_ts(inc_entry.get("updated_at"))
            if inc_dt and (not cur_dt or inc_dt > cur_dt):
                cur_map[k] = inc_entry
                changed = True

    return merged, changed
