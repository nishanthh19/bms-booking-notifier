from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Query, HTTPException
from app.bms.client import bms_client
from app.schemas import (
    CitiesResponse,
    TheatresResponse,
    MoviesGroupedResponse,
    MovieOption,
    DateItem
)
from app.config import settings

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/catalog/cities", response_model=CitiesResponse)
async def get_cities(refresh: bool = Query(default=False)):
    try:
        res = await bms_client.get_cities(force_refresh=refresh)
        return res
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/catalog/theatres", response_model=TheatresResponse)
async def get_theatres(
    city: str = Query(default=settings.DEFAULT_CITY),
    refresh: bool = Query(default=False)
):
    try:
        res = await bms_client.get_theatres(city=city, force_refresh=refresh)
        return res
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/catalog/movies", response_model=MoviesGroupedResponse)
async def get_movies(
    city: str = Query(default=settings.DEFAULT_CITY),
    theatre_id: str = Query(...),
    refresh: bool = Query(default=False)
):
    try:
        res = await bms_client.get_movies_for_theatre(city=city, theatre_id=theatre_id, force_refresh=refresh)
        return res
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/catalog/movies/{movie_id}/options", response_model=MovieOption)
async def get_movie_options(
    movie_id: str,
    city: str = Query(default=settings.DEFAULT_CITY),
    theatre_id: Optional[str] = Query(default=None)
):
    try:
        res = await bms_client.get_movie_options(movie_id=movie_id, city=city, theatre_id=theatre_id)
        return res
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/catalog/dates", response_model=List[DateItem])
async def get_dates(
    city: str = Query(default=settings.DEFAULT_CITY),
    theatre_id: Optional[str] = Query(default=None),
    movie_id: Optional[str] = Query(default=None)
):
    try:
        dates = await bms_client.get_dates(city=city, theatre_id=theatre_id, movie_id=movie_id)
        return dates
    except Exception as e:
        # Failsafe fallback: return 14 days from today
        fallback_dates = []
        today = datetime.now()
        for i in range(14):
            day = today + timedelta(days=i)
            fallback_dates.append({
                "date": day.strftime("%Y-%m-%d"),
                "label": day.strftime("%a, %d %b")
            })
        return fallback_dates


@router.get("/debug/source")
async def get_debug_source():
    """Returns the raw upstream URL, HTTP status, response size, parse counts, and layers for each catalog call."""
    return {
        "status": "ok",
        "mock_mode": settings.MOCK_BMS,
        "default_city": settings.DEFAULT_CITY,
        "sources": bms_client.last_debug_sources
    }
