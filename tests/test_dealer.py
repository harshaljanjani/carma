import datetime as dt
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from assistant import memory
from assistant.agent import handle_chat
from assistant.slots import ZONE

STAFF = {"X-Staff-Key": "staff-key"}


@pytest.fixture
def viewing(database):
    user = f"user-{uuid.uuid4()}"
    memory.update_user(user, name="Layla")
    start = (dt.datetime.now(ZONE) + dt.timedelta(days=9)).replace(hour=8, minute=0, second=0, microsecond=0)
    booking_id = memory.create_booking(user, 75, start)
    yield user, booking_id
    memory.cancel_booking(user, booking_id)


def test_only_staff_can_see_or_decide(client, viewing):
    assert client.get("/staff/viewings").status_code == 403
    assert client.post(f"/staff/viewings/{viewing[1]}", json={"decision": "confirmed"}).status_code == 403


def test_the_customer_is_told_once(client, viewing):
    user, booking_id = viewing
    assert booking_id in [row["id"] for row in client.get("/staff/viewings", headers=STAFF).json()]
    path = f"/staff/viewings/{booking_id}"
    assert client.post(path, json={"decision": "confirmed"}, headers=STAFF).status_code == 200
    assert client.post(path, json={"decision": "confirmed"}, headers=STAFF).status_code == 200
    assert client.post(path, json={"decision": "declined"}, headers=STAFF).status_code == 409
    assert booking_id not in [row["id"] for row in client.get("/staff/viewings", headers=STAFF).json()]
    first, second = (handle_chat(user, user, "show me my bookings") for _ in range(2))
    assert "the dealer confirmed" in first.reply and "the dealer confirmed" not in second.reply
    assert second.bookings[0].status == "confirmed"


def test_declining_frees_the_slot_and_gives_the_reason(client, viewing):
    user, booking_id = viewing
    memory.decide(booking_id, "declined", "The car was sold this morning.")
    assert memory.list_bookings(user) == []
    assert "sold this morning" in handle_chat(user, user, "hello").reply


def test_a_crash_before_the_reply_is_saved_repeats_the_news(viewing, monkeypatch):
    user, booking_id = viewing
    memory.decide(booking_id, "confirmed")
    with monkeypatch.context() as broken:
        broken.setattr(memory, "save_session", lambda session: (_ for _ in ()).throw(ConnectionError()))
        with pytest.raises(ConnectionError):
            handle_chat(user, user, "hello")
    assert "the dealer confirmed" in handle_chat(user, user, "hello").reply


def test_two_staff_cannot_both_win(viewing):
    def attempt(decision):
        try:
            memory.decide(viewing[1], decision)
            return decision
        except memory.AlreadyDecided:
            return None

    with ThreadPoolExecutor(8) as pool:
        won = [choice for choice in pool.map(attempt, ["confirmed", "declined"] * 8) if choice]
    assert len(set(won)) == 1


def test_a_cancelled_viewing_cannot_be_confirmed(viewing):
    user, booking_id = viewing
    memory.cancel_booking(user, booking_id)
    with pytest.raises(memory.AlreadyDecided):
        memory.decide(booking_id, "confirmed")
    with pytest.raises(memory.NoSuchViewing):
        memory.decide(10**9, "confirmed")
