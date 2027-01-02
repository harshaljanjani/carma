import json
from collections import Counter
from functools import lru_cache

import pandas as pd

from . import enrich
from .config import CLEANED_CSV, PHOTOS_JSON
from .privacy import mask_phones
from .schemas import Listing
from .text import tokens
from .vetting import vetted

SPELLED_IN_CAPITALS = {"bmw", "gmc", "mg"}


@lru_cache(maxsize=1)
def enriched():
    return enrich.read_enriched()


def vetted_summary(row, facts):
    names = set(tokens(f"{row['year']} {row['make']} {row['model']} {row.get('trim', '')}"))
    return vetted(mask_phones(facts.get("en_summary")), names, (facts.get("mileage_km"), facts.get("price_aed")))


@lru_cache(maxsize=1)
def catalog():
    listings, seen = {}, json.loads(PHOTOS_JSON.read_text())
    for _, row in pd.read_csv(CLEANED_CSV).iterrows():
        lid = int(row["Listing_ID"])
        ext, photo = enriched().get(str(lid), {}), seen.get(str(lid), {})
        listings[lid] = Listing(
            listing_id=lid,
            year=int(row["year"]),
            make=str(row["make"]),
            model=str(row["model"]),
            trim=str(row["trim"]),
            title=mask_phones(str(row["title"])),
            color=ext.get("color") or photo.get("color"),
            body_type=ext.get("body_type") or photo.get("body_type"),
            from_photo=[field for field in ("color", "body_type") if not ext.get(field) and photo.get(field)],
            mileage_km=ext.get("mileage_km"),
            price_aed=ext.get("price_aed"),
            price_is_estimate=ext.get("price_is_estimate", False),
            photo_url=str(row["photo_url"]),
            summary=vetted_summary(row, ext)[0],
        )
    return listings


def all_listings():
    return list(catalog().values())


def get_listing(listing_id):
    return catalog().get(int(listing_id))


def car_name(listing_id):
    listing = get_listing(listing_id)
    if listing is None:
        return "car no longer listed"
    make = listing.make.upper() if listing.make in SPELLED_IN_CAPITALS else listing.make.title()
    return f"{listing.year} {make} {listing.model.title()}"


def summary_text(listing_id):
    listing = get_listing(listing_id)
    return (listing.summary if listing else None) or ""


@lru_cache(maxsize=None)
def search_text(listing_id):
    listing = get_listing(listing_id)
    spec = enriched().get(str(listing_id), {}).get("spec")
    fields = [listing.make, listing.model, listing.trim, listing.title, listing.summary, listing.color,
              listing.body_type, spec]
    return Counter(tokens(" ".join(field for field in fields if field)))
