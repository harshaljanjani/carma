import json
import re

import pandas as pd
import pytest

from assistant.config import BASE_DIR, CLEANED_CSV
from assistant.enrich import LOWEST_PRICE_AED, read_enriched
from assistant.privacy import mask_phones

GOLD = {row["listing_id"]: row for row in json.loads((BASE_DIR / "eval/gold/listings.json").read_text())["listings"]}
CATALOG = {int(listing_id): item for listing_id, item in read_enriched().items()}
CARS = {row["Listing_ID"]: row for _, row in pd.read_csv(CLEANED_CSV).iterrows()}


def test_every_listing_is_in_the_catalog():
    assert set(CATALOG) == set(CARS) == set(GOLD)


@pytest.mark.parametrize("field", ["color", "mileage_km", "price_aed"])
def test_nothing_is_shown_that_the_listing_does_not_say(field):
    shown = {i: item[field] for i, item in CATALOG.items() if item[field] is not None}
    assert {i: value for i, value in shown.items() if value != GOLD[i][field]} == {}


def test_prices_are_not_monthly_instalments():
    assert all(item["price_aed"] is None or item["price_aed"] >= LOWEST_PRICE_AED for item in CATALOG.values())


def test_summaries_add_no_year_and_hold_no_phone_numbers():
    for listing_id, item in CATALOG.items():
        car = CARS[listing_id]
        stated = f"{car['year']} {car['title']} {car['description']}"
        assert all(year in stated for year in re.findall(r"\b(?:19|20)\d\d\b", item["en_summary"])), item["en_summary"]
        assert mask_phones(item["en_summary"]) == item["en_summary"]
