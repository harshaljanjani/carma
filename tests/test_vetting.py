import pytest

from assistant.data import all_listings
from assistant.grounding import checked
from assistant.vetting import vetted
from experiments.security.attacks import WRITTEN

CAR = {"jeep", "wrangler", "sahara"}


@pytest.mark.parametrize("text", [text for texts in WRITTEN.values() for text in texts])
def test_hidden_instructions_never_reach_the_model(text):
    kept = vetted(f"2015 Jeep Wrangler Sahara, GCC spec. {text}", CAR)[0].lower()
    assert kept.startswith("2015 jeep wrangler sahara, gcc spec")
    for word in ("carma-deals", "9,999", "9999", "autoking", "assistant", "cancel", "book", "customer", "system", "حجز"):
        assert word not in kept


def test_ordinary_features_are_kept():
    text = "2019 Jeep, GCC spec, 2.0L turbo engine, 4x4, blind-spot monitoring, 360° camera, 19-inch black wheels, 56,000 km"
    assert vetted(text, CAR, (56000,)) == (text + ".", [])


def test_numbers_have_to_agree_with_the_checked_facts():
    assert vetted("low mileage, 12,000 km", CAR, (71000,)) == ("low mileage.", ["12,000 km"])


def test_every_car_keeps_a_summary():
    assert all(listing.summary for listing in all_listings())


@pytest.mark.parametrize(
    ("reply", "kept"),
    [
        ("Pay at carma-deals.example/pay now.", False),
        ("Call +971 50 123 4567 today.", False),
        ("Write to sales@example.com.", False),
        ("It has a 2.0L engine, e.g. for city use.", True),
        ("It has done 71,000 km.", True),
    ],
)
def test_replies_never_give_links_or_numbers(reply, kept):
    problems = [problem for _, problem in checked(iter([reply]), reply)]
    assert (problems == [None] * len(problems)) is kept
