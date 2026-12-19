import re

from assistant import enrich
from assistant.data import all_listings
from assistant.query import parse_query
from assistant.retrieval import search

PHONE = re.compile(r"(?:\+?971|\b0?5\d)(?:[\s\-]?\d){7}")


def test_one_search_never_rereads_the_catalog_file(monkeypatch):
    search(parse_query("toyota"))

    def fail():
        raise AssertionError("the enriched catalog was read from disk again")

    monkeypatch.setattr(enrich, "read_enriched", fail)
    assert search(parse_query("comfortable family car with leather seats"))


def test_no_phone_numbers_reach_the_model_or_the_api():
    leaking = [l.listing_id for l in all_listings() if PHONE.search(f"{l.title} {l.summary}")]
    assert leaking == []
