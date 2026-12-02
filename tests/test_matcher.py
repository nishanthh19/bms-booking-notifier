import json
from pathlib import Path
from types import SimpleNamespace
from app.engine.matcher import (
    evaluate_notification,
    matches_theatre,
    matches_format,
    matches_language,
    normalize_text
)

FIXTURES_DIR = Path("tests/fixtures")


def load_fixture(name: str):
    with open(FIXTURES_DIR / name, "r", encoding="utf-8") as f:
        return json.load(f)


def test_normalize_text():
    assert normalize_text("PVR: Vega City, Bannerghatta Road") == "pvr vega city bannerghatta road"
    assert normalize_text("IMAX 3D") == "imax 3d"
    assert normalize_text(None) == ""


def test_matches_theatre():
    target = {"id": "PVVC", "name": "PVR: Vega City, Bannerghatta Road"}
    # ID match
    assert matches_theatre("PVVC", "Anything", target) is True
    # Name match
    assert matches_theatre("OTHER", "PVR Vega City", target) is True
    # Non match
    assert matches_theatre("INXM", "INOX Garuda Mall", target) is False


def test_matches_format():
    assert matches_format("2D", "2D") is True
    assert matches_format("IMAX 2D", "IMAX 2D") is True
    assert matches_format("IMAX", "IMAX 2D") is True
    assert matches_format("IMAX 3D", "IMAX 2D") is False
    assert matches_format("4DX", "4DX 3D") is False
    assert matches_format("Any Format", "2D") is True
    assert matches_format("Any Format", "IMAX 3D") is True
    assert matches_format("Any", "4DX") is True


def test_matches_language():
    assert matches_language("Telugu", "Telugu") is True
    assert matches_language("English", "english") is True
    assert matches_language("Hindi", "English") is False
    assert matches_language("Any Language", "Tamil") is True
    assert matches_language("Any", "Telugu") is True


def test_evaluate_notification_open():
    showtimes = load_fixture("showtimes_open.json")
    notif = SimpleNamespace(
        theatre_id="PVVC",
        theatre_name="PVR Vega City",
        language="Telugu",
        format="IMAX 2D"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is True
    assert len(shows) == 2
    assert "Found 2 bookable show(s)" in reason


def test_evaluate_notification_not_open():
    showtimes = load_fixture("showtimes_not_open.json")
    notif = SimpleNamespace(
        theatre_id="PVVC",
        theatre_name="PVR Vega City",
        language="Telugu",
        format="IMAX 2D"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is False
    assert len(shows) == 0
    assert "Booking not yet open" in reason


def test_evaluate_notification_wrong_format():
    showtimes = load_fixture("showtimes_open.json")
    notif = SimpleNamespace(
        theatre_id="PVVC",
        theatre_name="PVR Vega City",
        language="Telugu",
        format="4DX"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is False
    assert "format '4DX' not available" in reason


def test_evaluate_notification_wrong_language():
    showtimes = load_fixture("showtimes_open.json")
    notif = SimpleNamespace(
        theatre_id="PVVC",
        theatre_name="PVR Vega City",
        language="Hindi",
        format="2D"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is False
    assert "language 'Hindi' not available" in reason


def test_evaluate_notification_different_theatre():
    showtimes = load_fixture("showtimes_open.json")
    notif = SimpleNamespace(
        theatre_id="INXM",
        theatre_name="INOX Garuda Mall",
        language="Telugu",
        format="2D"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is False
    assert "not at chosen theatre" in reason


def test_evaluate_notification_sold_out():
    showtimes = load_fixture("showtimes_sold_out.json")
    notif = SimpleNamespace(
        theatre_id="PVVC",
        theatre_name="PVR Vega City",
        language="Telugu",
        format="2D"
    )
    is_matched, shows, reason = evaluate_notification(notif, showtimes)
    assert is_matched is False
    assert "sold out" in reason.lower()
