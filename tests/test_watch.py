import random
import uuid

from assistant import memory
from assistant.watch import compare, problems


def turns(count, seed=0, **changes):
    rng = random.Random(seed)
    usual = {"degraded": 0.01, "dropped": 0.04, "unhelpful": 0.03, "booking": 0.3, "slow": 900} | changes
    return [
        {"intent": "booking_lead" if rng.random() < usual["booking"] else "inventory_query",
         "degraded": rng.random() < usual["degraded"], "dropped": rng.random() < usual["dropped"],
         "unhelpful": rng.random() < usual["unhelpful"], "first_text_ms": rng.gauss(usual["slow"], 100)}
        for _ in range(count)
    ]


def test_ordinary_traffic_raises_few_alarms():
    usual = turns(2000, seed=999)
    assert sum(bool(problems(turns(80, seed), usual)) for seed in range(200)) <= 4


def test_each_kind_of_trouble_is_noticed():
    usual = turns(2000, seed=999)
    for change, words in (
        ({"degraded": 0.4}, "fixed rules"), ({"dropped": 0.35}, "dropped sentence"), ({"unhelpful": 0.35}, "unhelpful"),
        ({"slow": 9500}, "to start"), ({"booking": 0.85}, "different things"),
    ):
        assert sum(words in " ".join(problems(turns(80, seed, **change), usual)) for seed in range(50)) >= 49


def test_an_outage_does_not_become_the_new_normal():
    assert "fixed rules" in " ".join(problems(turns(80, 1, degraded=0.5), turns(2000, 2, degraded=0.5)))


def test_too_little_traffic_says_nothing():
    assert problems(turns(10, degraded=1), []) == []


def test_a_new_version_is_compared_with_the_old_one_at_the_same_time(database):
    session = uuid.uuid4().hex
    memory.load_session(session, session)
    usual = {"intent": "inventory_query", "degraded": False, "dropped": [], "total_ms": 900, "model_calls": 1,
             "prompt_tokens": 1, "cached_tokens": 0, "written_tokens": 1}
    old, good, bad = (uuid.uuid4().hex for _ in range(3))
    for _ in range(40):
        for release, degraded, first_text_ms in ((old, False, 12000), (good, False, 13000), (bad, True, 13000)):
            memory.record_turn(session, usual | {"release": release, "degraded": degraded, "first_text_ms": first_text_ms})
    assert compare(good, old, 5) == 0
    assert compare(bad, bad, 5) == 0
    assert compare(bad, old, 5) == 1
    assert compare("never deployed", old, 5) == 2
