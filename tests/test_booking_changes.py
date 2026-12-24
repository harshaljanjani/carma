import pytest

from assistant.agent import _is_affirmative, _is_negative, _names_another_car, _plan_inventory
from assistant.data import all_listings
from assistant.memory import Session
from assistant.schemas import IntentClassification


def listing(make):
    return next(car.listing_id for car in all_listings() if car.make == make)


@pytest.mark.parametrize("message", ["i'd rather see the jeep wrangler", "not the porsche, the jeep"])
def test_naming_a_different_car_is_noticed(message):
    assert _names_another_car(message, listing("porsche"))


@pytest.mark.parametrize("message", ["yes", "yes, the porsche", "make it 4pm", "do you have a honda"])
def test_the_chosen_car_stays_otherwise(message):
    assert not _names_another_car(message, listing("porsche"))


def test_arabic_yes_and_no():
    assert _is_affirmative("نعم") and not _is_negative("نعم")
    assert _is_negative("لا شكرا") and not _is_affirmative("لا شكرا")
    assert not _is_affirmative("لا، نعم للسيارة الأخرى")


@pytest.mark.parametrize(("message", "stays"), [("yes i want to see it", True), ("show me that toyota instead", False)])
def test_it_means_the_only_car_on_screen(database, message, stays):
    session = Session("only-car", "only-car", last_results=[listing("maserati")])
    plan = _plan_inventory(session, "only-car", message, IntentClassification(intent="inventory_query"))
    assert ([car.make for car in plan["listings"]] == ["maserati"]) is stays
