"""When the prayers are. The app must work out exactly the same."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from we_ip_changer import prayers
from we_ip_changer.prayers import CITIES, METHODS, NAMES, OFF, ON, PRAYERS, Place

VECTORS = json.loads((Path(__file__).parent / "fixtures" / "prayer_vectors.json").read_text(encoding="utf-8"))
CAIRO = Place()


def shown(day, place=CAIRO):
    return {name: f"{prayers.wall(at, place):%H:%M}" for name, at in prayers.times(day, place)[0].items()}


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda case: json.dumps(case["place"]))
def test_the_same_as_in_the_app(case):
    place = Place(**{k: tuple(v) if k == "adjust" else v for k, v in case["place"].items()})
    for day, (moments, guessed, walls) in case["days"].items():
        found, unsure = prayers.times(date.fromisoformat(day), place)
        assert [found.get(name) for name in NAMES] == moments and sorted(unsure) == guessed
        if walls:
            assert [f"{prayers.wall(at, place):%Y-%m-%d %H:%M}" for at in moments] == walls


def test_the_file_has_every_city():
    assert VECTORS["cities"] == {name: list(point) for name, point in CITIES.items()} and len(CITIES) == 27
    assert VECTORS["names"] == list(NAMES)
    for day, minute, moment in VECTORS["clocks"]:
        assert prayers.at(date.fromisoformat(day), minute, CAIRO) == moment


# As the Egyptian General Authority of Survey gives them for Cairo.
OFFICIAL = {
    date(2026, 12, 28): ("05:17", "06:50", "11:56", "14:45", "17:03", "18:26"),
    date(2026, 6, 21): ("04:08", "05:54", "12:57", "16:32", "19:59", "21:33"),
}


@pytest.mark.parametrize("day", OFFICIAL)
def test_a_minute_from_the_official_times_at_most(day):
    for found, official in zip(shown(day).values(), OFFICIAL[day], strict=True):
        found, official = (datetime.strptime(at, "%H:%M") for at in (found, official))
        assert abs(found - official) <= timedelta(minutes=1)


@pytest.mark.parametrize("city", CITIES)
def test_in_order_on_every_day_of_a_year(city):
    for n in range(0, 365, 5):
        found, unsure = prayers.times(date(2026, 1, 1) + timedelta(days=n), Place(city=city))
        assert list(found) == list(NAMES) and list(found.values()) == sorted(found.values()) and not unsure
        assert all(at % 60 == 0 for at in found.values())


def test_the_other_choices():
    day = date(2026, 12, 28)
    assert shown(day, Place(asr=2))["asr"] > shown(day)["asr"]
    assert prayers.times(day, Place(method="makkah"))[0]["isha"] - prayers.times(day, Place(method="makkah"))[0]["maghrib"] == 90 * 60
    long = prayers.times(day, Place(method="makkah", ramadan=True))[0]
    assert long["isha"] - long["maghrib"] == 120 * 60
    assert len({shown(day, Place(method=method))["fajr"] for method in METHODS}) == 4, "mwl and karachi are the same"
    moved = Place(adjust=(1, -2, 3, 0, 30))
    plain, other = (prayers.times(day, place)[0] for place in (CAIRO, moved))
    assert [other[name] - plain[name] for name in PRAYERS] == [60, -120, 180, 0, 1800] and other["sunrise"] == plain["sunrise"]


@pytest.mark.parametrize("year, begin, end", [(2026, (4, 24), (10, 29)), (2027, (4, 30), (10, 28)), (2030, (4, 26), (10, 31))])
def test_the_nights_of_the_law(year, begin, end):
    zero = datetime(year, *begin, tzinfo=timezone(timedelta(hours=2))).timestamp()
    assert not prayers.egypt_summer(zero - 1) and prayers.egypt_summer(zero)
    last = datetime(year, *end, tzinfo=timezone(timedelta(hours=3))).timestamp() + 24 * 3600
    assert prayers.egypt_summer(last - 1) and not prayers.egypt_summer(last)


def test_summer_time_can_be_forced():
    winter, summer = date(2026, 12, 28), date(2026, 6, 21)
    assert shown(winter, Place(summer=ON))["dhuhr"] == "12:57" and shown(summer, Place(summer=OFF))["dhuhr"] == "11:57"
    assert prayers.times(winter, Place(summer=ON)) == prayers.times(winter, CAIRO), "only the clock on the wall"


def test_a_time_on_the_wall_is_that_time():
    for day in (date(2026, 4, 23), date(2026, 4, 24), date(2026, 10, 29), date(2026, 10, 30)):
        for minute in range(60, 23 * 60, 7):
            found = prayers.wall(prayers.at(day, minute, CAIRO), CAIRO)
            assert (found.date(), found.hour * 60 + found.minute) == (day, minute)


def test_far_in_the_north():
    oslo, pole = Place("", 59.9, 10.75, "mwl"), Place("", 78.0, 15.0)
    found, unsure = prayers.times(date(2026, 6, 21), oslo)
    assert unsure == {"fajr", "isha"} and list(found.values()) == sorted(found.values())
    assert not prayers.times(date(2026, 12, 21), oslo)[1]
    assert set(prayers.times(date(2026, 6, 21), pole)[0]) == {"dhuhr", "asr"}, "the sun does not set"
    assert "maghrib" not in prayers.times(date(2026, 12, 21), pole)[0]


@pytest.mark.parametrize("lat, lon", [(90, 0), (-90, 180), (0, -180), (0, 180), (66.5, 25), (-66.5, -70)])
def test_no_place_breaks_it(lat, lon):
    for month in range(1, 13):
        prayers.times(date(2026, month, 15), Place("", float(lat), float(lon)))
