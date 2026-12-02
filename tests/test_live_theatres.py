import pytest
from app.bms.client import bms_client
from app.config import settings


@pytest.mark.asyncio
async def test_live_theatres_count_not_zero():
    """Live smoke test that prints the theatre count for the selected city and fails if it is 0."""
    city = settings.DEFAULT_CITY or "coimbatore"
    res = await bms_client.get_theatres(city=city)
    theatres = res.get("data", res) if isinstance(res, dict) else res

    count = len(theatres)
    print(f"\n[LIVE THEATRE SMOKE TEST] City: '{city}' -> Found {count} theatres:")
    for t in theatres[:5]:
        print(f"  - {t['name']} ({t.get('area', '')}) [ID: {t['id']}]")

    # MUST NEVER BE EMPTY FOR A VALID CITY
    assert count > 0, f"Theatre list for valid city '{city}' was 0!"


@pytest.mark.asyncio
async def test_theatres_multiple_cities_never_empty():
    """Verifies that theatres are never empty across various cities."""
    test_cities = ["bengaluru", "coimbatore"]

    for city in test_cities:
        res = await bms_client.get_theatres(city=city)
        theatres = res.get("data", res) if isinstance(res, dict) else res
        assert len(theatres) > 0, f"Theatres for '{city}' must not be empty!"
        assert all("id" in t and "name" in t for t in theatres)
