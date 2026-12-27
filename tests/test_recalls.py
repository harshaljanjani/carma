import pytest

from assistant import recalls
from assistant.data import all_listings


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        ("does it have any recalls?", True),
        ("any known problems with the jeep?", True),
        ("what issues does this model have", True),
        ("is there a safety notice on it", True),
        ("no problem, book it", False),
        ("show me red cars", False),
        ("do you recall my name?", True),
        ("is the airbag safe on it?", True),
        ("what safety features does it have?", False),
    ],
)
def test_questions_about_recalls(text, asks):
    assert bool(recalls.ASKS_RECALLS.search(text)) is asks


def test_every_listing_is_in_the_recall_book():
    assert {str(listing.listing_id) for listing in all_listings()} == set(recalls.book()["cars"])
    for listing in all_listings():
        for recall in recalls.recalls_of(listing.listing_id):
            assert recall["defect"] and recall["us_names"]


def test_the_quote_is_taken_word_for_word():
    for listing in all_listings():
        for recall in recalls.recalls_of(listing.listing_id):
            source = f"{recall['defect']} {recall['consequence']}"
            assert all(part.strip() in source for part in recalls.quoted(recall).split(". ") if part.strip())


def by_count(wanted):
    return next(x for x in all_listings() if wanted(recalls.recalls_of(x.listing_id), x))


def test_the_closest_recalls_come_first():
    car = by_count(lambda found, x: len({r["component"].split(":")[0] for r in found}) > 4)
    found = recalls.recalls_of(car.listing_id)
    bags = [r for r in found if "AIR BAG" in r["component"]]
    if bags:
        assert "AIR BAG" in recalls.closest("any recalls for the air bag?", car, found)[0]["component"]
    assert recalls.closest(f"any recalls on this {car.make}?", car, found) == []


def test_each_kind_of_answer():
    several = by_count(lambda found, x: len(found) > recalls.MOST_LISTED)
    text = recalls.answer("any recalls?", several, "car")
    assert text.count("nhtsaId=") == recalls.MOST_LISTED and recalls.CHECK in text
    none = by_count(lambda found, x: not found and recalls.in_us_records(x.listing_id))
    assert "found no recall" in recalls.answer("any recalls?", none, "car")
    unknown = by_count(lambda found, x: not recalls.in_us_records(x.listing_id))
    assert "can't tell" in recalls.answer("any recalls?", unknown, "car")


def test_several_cars_get_one_line_each():
    cars = [(listing, f"car {listing.listing_id}") for listing in all_listings()[:4]]
    assert recalls.overview(cars).count("- **car") == 4


def test_word_endings_do_not_matter():
    assert recalls.words("brakes brake braking") == ["brak", "brak", "brak"]
