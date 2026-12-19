import pytest

from assistant.query import parse_query
from assistant.retrieval import search


def makes(message):
    return {listing.make for listing in search(parse_query(message), limit=100)}


def test_alternatives_return_both_makes():
    assert makes("bmw or audi") == {"bmw", "audi"}


@pytest.mark.parametrize("message", ["not a toyota", "anything but a toyota", "any car except toyota"])
def test_excluded_make_is_excluded(message):
    found = makes(message)
    assert found and "toyota" not in found


def test_excluded_color_is_not_a_color_filter():
    query = parse_query("show me a bentley not black")
    assert query.make == ["bentley"]
    assert query.color == []
    assert query.exclude_color == ["black"]


def test_exclusion_stops_at_the_next_clause():
    query = parse_query("not a toyota, show me a bmw")
    assert query.make == ["bmw"]
    assert query.exclude_make == ["toyota"]


@pytest.mark.parametrize(
    ("message", "low", "high"),
    [
        ("toyota after 2020", 2021, None),
        ("toyota since 2020", 2020, None),
        ("toyota 2020 or newer", 2020, None),
        ("toyota newer than 2020", 2021, None),
        ("toyota before 2015", None, 2014),
        ("toyota 2015 or older", None, 2015),
        ("toyota up to 2015", None, 2015),
        ("toyota between 2016 and 2020", 2016, 2020),
        ("toyota from 2016 to 2020", 2016, 2020),
        ("2018 toyota", 2018, 2018),
    ],
)
def test_year_phrases(message, low, high):
    query = parse_query(message)
    assert (query.year_min, query.year_max) == (low, high)


@pytest.mark.parametrize(
    ("message", "limit"),
    [
        ("cars under 80,000 km", 80000),
        ("cars under 100k km", 100000),
        ("toyota with less than 60000 kilometers", 60000),
    ],
)
def test_mileage_limits(message, limit):
    query = parse_query(message)
    assert query.mileage_max == limit
    assert query.year_min is None and query.year_max is None


def test_a_budget_is_not_a_mileage_or_a_year():
    query = parse_query("toyota under 2000 aed a month")
    assert query.mileage_max is None and query.year_max is None
