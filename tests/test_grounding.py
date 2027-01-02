import pytest

from assistant import agent
from assistant.grounding import checked, denies_stock, promises_booking, unsupported
from assistant.memory import Session

FACTS = "2018 toyota camry; colour blue; mileage 169859 km; stated price 36999 AED; warranty 150k km"


@pytest.mark.parametrize(
    ("reply", "problems"),
    [
        ("A 2018 Camry in blue with 169,859 km for 36,999 AED.", []),
        ("It has a 150,000 km warranty and 5 seats.", []),
        ("A 2019 Camry.", ["2,019"]),
        ("A red Camry with 100,000 km.", ["100,000", "red"]),
    ],
)
def test_numbers_and_colors_must_come_from_the_facts(reply, problems):
    assert unsupported(reply, FACTS) == problems


@pytest.mark.parametrize(
    ("text", "promise"),
    [
        ("سأقوم بحجز موعد زيارتها لك السبت الساعة 1 ظهراً", True),
        ("تم حجز موعدك يوم السبت", True),
        ("لم يتم حجز أي موعد", False), ("لقد تم حجز موعدك", True), ("سيتم حجز موعدك", True),
        ("هل تريد حجز موعد لزيارة السيارة؟", False),
        ("I'll book a viewing for Friday.", True),
        ("Our team will contact you shortly.", True),
        ("Would you like me to book a viewing?", False),
        ("I can record your budget when we book a viewing.", False),
    ],
)
def test_booking_promises_are_recognised(text, promise):
    assert promises_booking(text) is promise


def test_sentences_survive_any_chunking():
    text = "A 1.6L engine. It is blue!\nWant to see it?"
    for size in (1, 3, 100):
        chunks = [text[i : i + size] for i in range(0, len(text), size)]
        assert "".join(sentence for sentence, _ in checked(chunks, FACTS)) == text


def test_a_wrong_sentence_never_reaches_the_customer(monkeypatch):
    monkeypatch.setattr(agent, "stream_complete", lambda *args: iter(["It is blue. It costs 20,", "000 AED. Interested?"]))
    assert agent._compose(Session("a", "b"), "price?", FACTS, "fallback") == "It is blue. Interested?"
    monkeypatch.setattr(agent, "stream_complete", lambda *args: iter(["I'll book a viewing now."]))
    assert agent._compose(Session("a", "b"), "yes", FACTS, "fallback") == "fallback"


@pytest.mark.parametrize(
    ("text", "false"),
    [
        ("I don't have a Porsche listed in our current inventory.", True),
        ("I don't have any Porsche listings right now!", True),
        ("There are no Porsche cars in stock.", True),
        ("I don't have a Tesla in stock.", False),
        ("I don't have any Porsche listings from 2020 or later.", False),
        ("I do not have a price for the Porsche.", False),
    ],
)
def test_a_stocked_make_is_never_denied(text, false):
    assert denies_stock(text, {"porsche", "jeep"}) is false
