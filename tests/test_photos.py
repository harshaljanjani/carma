import json

from assistant.config import PHOTOS_JSON
from assistant.data import all_listings, get_listing
from assistant.enrich import read_enriched


def test_what_the_dealer_wrote_wins():
    written, seen = read_enriched(), json.loads(PHOTOS_JSON.read_text())
    both = [car for car in all_listings() if written[str(car.listing_id)].get("color") and seen[str(car.listing_id)].get("color")]
    assert len(both) > 10
    assert all(car.color == written[str(car.listing_id)]["color"] and "color" not in car.from_photo for car in both)


def test_gaps_are_filled_and_marked():
    beetle = get_listing(60)
    assert (beetle.color, beetle.body_type) == ("red", "hatchback") and "color" in beetle.from_photo


def test_an_inside_view_gives_no_colour():
    assert json.loads(PHOTOS_JSON.read_text())["31"] == {} and get_listing(31).color is None
