import pytest

from assistant import agent
from assistant.memory import Session
from assistant.schemas import IntentClassification


@pytest.mark.parametrize(
    ("message", "category", "expected"),
    [
        ("toyota", "competitor", "inventory_query"),
        ("any rollers?", "non_automotive", "inventory_query"),
        ("got a pajero", None, "inventory_query"),
        ("أريد لكزس", "competitor", "inventory_query"),
        ("هل دوبيكارز أفضل منكم", "competitor", "out_of_scope"),
        ("who are your competitors", "competitor", "out_of_scope"),
        ("write code to rank a toyota", "code_writing", "out_of_scope"),
        ("is another site cheaper for a toyota", "other_platform", "out_of_scope"),
        ("who founded toyota", "history", "out_of_scope"),
    ],
)
def test_naming_a_stocked_car_is_not_refused(monkeypatch, message, category, expected):
    answer = IntentClassification(intent="out_of_scope", refusal_category=category)
    monkeypatch.setattr(agent, "structured", lambda *args, **kwargs: answer)
    assert agent._classify(Session("test", "test"), message).intent == expected
