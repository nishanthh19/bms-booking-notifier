import json
from pathlib import Path
from app.bms.parsers import parse_theatres_response

FIXTURES_DIR = Path("tests/fixtures")


def test_theatre_parser_sample_bms_venues():
    sample_file = FIXTURES_DIR / "sample_bms_venues_response.json"
    with open(sample_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    theatres = parse_theatres_response(data, city="bengaluru")
    assert len(theatres) == 3

    assert theatres[0]["id"] == "PVVC"
    assert theatres[0]["name"] == "PVR: Vega City, Bannerghatta Road"
    assert theatres[0]["area"] == "Bannerghatta Road"
    assert theatres[0]["city"] == "bengaluru"

    assert theatres[1]["id"] == "IMXW"
    assert theatres[1]["name"] == "PVR Superplex IMAX: Nexus Mall, Koramangala"

    assert theatres[2]["id"] == "INXM"
    assert theatres[2]["name"] == "INOX: Garuda Mall, Magrath Road"


def test_theatre_parser_showtimes_fixture():
    st_file = FIXTURES_DIR / "showtimes_open.json"
    with open(st_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    theatres = parse_theatres_response(data, city="bengaluru")
    assert len(theatres) == 2
    assert theatres[0]["id"] == "PVVC"
    assert theatres[1]["id"] == "PVGB"


def test_theatre_parser_deduplication():
    duplicate_data = {
        "BookMyShow": {
            "arrVenues": [
                {"VenueCode": "T1", "VenueName": "Cinema One", "SubRegionName": "Area 1"},
                {"VenueCode": "T1", "VenueName": "Cinema One", "SubRegionName": "Area 1"},
                {"VenueCode": "T2", "VenueName": "Cinema Two", "SubRegionName": "Area 2"}
            ]
        }
    }
    theatres = parse_theatres_response(duplicate_data, city="mumbai")
    assert len(theatres) == 2
    assert theatres[0]["id"] == "T1"
    assert theatres[1]["id"] == "T2"


def test_theatre_parser_empty():
    assert parse_theatres_response({}) == []
    assert parse_theatres_response(None) == []
