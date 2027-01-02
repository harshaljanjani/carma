import pytest

from assistant.query import parse_query, with_rules
from assistant.retrieval import search
from assistant.schemas import FilterQuery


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


def test_a_model_family_is_found_even_when_filed_as_a_make():
    for query in (FilterQuery(model=["pajero"]), FilterQuery(make=["pajero"]), FilterQuery(make=["mitsubishi"], model=["pajero"])):
        assert {listing.model for listing in search(query, limit=100)} == {"pajero", "pajero sport"}


def test_an_unstocked_make_still_finds_nothing():
    assert search(FilterQuery(make=["honda"])) == []


def test_clear_rules_correct_the_model():
    misread = FilterQuery(exclude_make=["mitsubishi"], year_min=2011, year_max=2025)
    fixed = with_rules(misread, "older than 2010 but not a mitsubishi")
    assert (fixed.year_min, fixed.year_max, fixed.exclude_make) == (None, 2009, ["mitsubishi"])
    assert with_rules(FilterQuery(year_min=2021), "مرسيدس حديثة").year_min == 2021
    assert with_rules(FilterQuery(), "brand new with zero km").mileage_max == 0
    assert with_rules(FilterQuery(), "under 60 thousand kilometers").mileage_max == 60000
    assert with_rules(FilterQuery(make=["bmw"]), "anything but a bmw").exclude_make == ["bmw"]
    assert with_rules(FilterQuery(make=["bmw"]), "anything but a bmw").make == []


def test_english_rules_leave_arabic_messages_alone():
    query = FilterQuery(make=["mercedes-benz"], year_min=2021)
    assert with_rules(query, "مرسيدس بعد 2020") == query


def test_a_stock_name_in_the_message_beats_the_model():
    fixed = with_rules(FilterQuery(make=["porsche"]), "any pajero")
    assert (fixed.make, fixed.model) == ([], ["pajero"])
    assert with_rules(FilterQuery(make=["bmw"]), "a bmw or a tyota").make == ["bmw"]


def test_another_makes_model_is_not_offered_instead():
    assert search(with_rules(FilterQuery(make=["bmw"], model=["x7"]), "bmw x7")) == []


def test_contractions_count_as_negation():
    assert parse_query("a silver car that isn't a mercedes").exclude_make == ["mercedes-benz"]


def test_colors_and_body_types_in_the_message_beat_the_model():
    assert with_rules(FilterQuery(exclude_color=["silver"]), "got anything in silver?").color == ["silver"]
    assert with_rules(FilterQuery(exclude_color=["silver"]), "got anything in silver?").exclude_color == []
    assert "convertible" in with_rules(FilterQuery(body_type=["convertibles"]), "convertibles").body_type
    assert with_rules(FilterQuery(make=["not mitsubishi"]), "older than 2010 but not a mitsubishi").make == []


def test_a_budget_is_not_read_as_mileage():
    assert with_rules(FilterQuery(make=["jeep"], mileage_max=90000), "90k, but make it the jeep").mileage_max is None
    assert with_rules(FilterQuery(mileage_max=50000), "driven under fifty thousand").mileage_max == 50000


@pytest.mark.parametrize("message, guessed, expected", [
    ("أريد لكزس", ["cvs"], ["lexus"]), ("أريد أوبل", ["audi"], ["opel"]), ("أريد لكزس", [], ["lexus"]),
    ("لكزس أو مرسيدس", ["lexus", "mercedes-benz"], ["lexus", "mercedes-benz"]), ("أي سيارة غير لكزس", [], []),
    ("أريد سيارة بيضاء", [], []),
    ("جيب لي سيارة بيضاء", [], []), ("أبي جيب تويوتا", ["toyota"], ["toyota"]), ("عندكم جيب؟", [], ["jeep"]),
])
def test_a_make_the_rules_know_in_arabic_beats_a_guess(message, guessed, expected):
    assert with_rules(FilterQuery(make=guessed), message).make == expected


@pytest.mark.parametrize("message", [
    "i'm after a family suv, nothing white", "an suv, i hate white", "suv please, avoid white", "suv, nothing in white",
])
def test_a_colour_nobody_wants_is_left_out(message):
    query = with_rules(FilterQuery(body_type=["suv"]), message)
    assert query.color == [] and query.exclude_color == ["white"]


def test_nothing_but_white_means_white():
    assert with_rules(FilterQuery(), "nothing but white").color == ["white"]


def test_a_placeholder_is_not_a_make():
    query = with_rules(FilterQuery(make=["any"], color=["white"], body_type=["suv"], year_min=2019), "white suvs after 2018?")
    assert (query.make, query.color, query.body_type, query.year_min) == ([], ["white"], ["suv"], 2019)


def test_nothing_but_a_make_asks_for_it():
    for message in ("nothing except a toyota", "nothing other than toyota", "nothing but toyota"):
        query = parse_query(message)
        assert (query.make, query.exclude_make) == (["toyota"], [])
    assert parse_query("i'd hate to miss out on a lexus").exclude_make == []
