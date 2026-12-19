import datetime as dt
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from assistant import memory
from assistant.slots import ZONE, describe


def unique(prefix="Sara"):
    return prefix + "".join(chr(97 + int(c, 16)) for c in uuid.uuid4().hex[:10])


def sign_up(client, name=None):
    name = name or unique()
    token = client.post("/auth/register", json={"name": name, "passcode": "correct horse"}).json()["token"]
    return name, {"Authorization": f"Bearer {token}"}


def guest(client):
    return {"Authorization": f"Bearer {client.post('/auth/guest').json()['token']}"}


def talk(client, headers, *messages, session=None):
    session = session or str(uuid.uuid4())
    replies = [
        client.post("/chat", json={"session_id": session, "message": m}, headers=headers).json() for m in messages
    ]
    return replies[-1]


def future_slot(days=7, hour=14):
    day = dt.datetime.now(ZONE) + dt.timedelta(days=days)
    while day.weekday() == 6:
        day += dt.timedelta(days=1)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


def test_a_name_alone_does_not_reach_another_users_bookings(client):
    name, sara = sign_up(client)
    booked = talk(client, sara, "show me a toyota", "book the first one for friday at 2pm, budget 40k", "yes")
    assert "You're booked" in booked["reply"]

    stranger = guest(client)
    talk(client, stranger, f"my name is {name}", "cancel my toyota booking")
    assert talk(client, stranger, "cancel all my bookings")["bookings"] == []
    assert client.get("/users/me", headers=stranger).json()["viewings"] == []
    assert len(client.get("/users/me", headers=sara).json()["viewings"]) == 1


def test_bookings_cancel_only_for_their_owner(client):
    owner, other = f"user-{uuid.uuid4()}", f"user-{uuid.uuid4()}"
    booking_id = memory.create_booking(owner, 5001, future_slot())
    assert not memory.cancel_booking(other, booking_id)
    assert memory.cancel_booking(owner, booking_id)


def test_concurrent_bookings_of_one_slot_leave_one_winner(client):
    start = future_slot(hour=9)

    def attempt(i):
        try:
            memory.create_booking(f"racer-{uuid.uuid4()}", 5002, start)
            return True
        except memory.SlotTaken:
            return False

    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(attempt, range(64))) == 1


def test_a_cancelled_slot_can_be_booked_again(client):
    start, user = future_slot(hour=10), f"user-{uuid.uuid4()}"
    memory.cancel_booking(user, memory.create_booking(user, 5003, start))
    assert memory.create_booking(f"user-{uuid.uuid4()}", 5003, start)


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nonsense"}, {"Authorization": "Basic abc"}])
def test_private_routes_need_a_valid_token(client, headers):
    assert client.get("/users/me", headers=headers).status_code == 401
    body = {"session_id": str(uuid.uuid4()), "message": "hi"}
    assert client.post("/chat", json=body, headers=headers).status_code == 401


def test_a_conversation_belongs_to_whoever_started_it(client):
    session = str(uuid.uuid4())
    talk(client, guest(client), "show me a toyota", session=session)
    body = {"session_id": session, "message": "what did I ask?"}
    assert client.post("/chat", json=body, headers=guest(client)).status_code == 404
    assert client.post("/chat/stream", json=body, headers=guest(client)).status_code == 404


def test_login_checks_the_passcode(client):
    name, _ = sign_up(client)
    assert client.post("/auth/login", json={"name": name, "passcode": "wrong passcode"}).status_code == 401
    assert client.post("/auth/login", json={"name": unique(), "passcode": "correct horse"}).status_code == 401
    assert client.post("/auth/login", json={"name": name.upper(), "passcode": "correct horse"}).status_code == 200
    assert client.post("/auth/register", json={"name": name, "passcode": "another one"}).status_code == 409


def test_profile_survives_into_a_new_session(client):
    name, headers = sign_up(client)
    talk(client, headers, "show me a toyota, my budget is 45k")
    token = client.post("/auth/login", json={"name": name, "passcode": "correct horse"}).json()["token"]
    profile = client.get("/users/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert profile["budget_aed"] == 45000 and "interested in toyota" in profile["preferences"]


def test_confirming_after_the_slot_changes_asks_again(client):
    headers, session = guest(client), str(uuid.uuid4())
    talk(client, headers, "my name is Omar", "show me a bmw", session=session)
    talk(client, headers, "book the first one for friday at 11am, budget 40k", session=session)
    changed = talk(client, headers, "yes but make it 4pm", session=session)
    assert "Shall I book" in changed["reply"] and "4:00 PM" in changed["reply"]
    assert "You're booked" in talk(client, headers, "yes", session=session)["reply"]


def test_leads_endpoint_rejects_bad_slots_and_unknown_cars(client):
    headers, good = guest(client), future_slot(hour=16)
    body = {"listing_id": 3, "date": good.date().isoformat(), "time": "16:00"}
    assert client.post("/leads", json=body, headers=headers).status_code == 201
    assert client.post("/leads", json=body, headers=guest(client)).status_code == 409
    assert client.post("/leads", json=body | {"time": "23:00"}, headers=headers).status_code == 422
    assert client.post("/leads", json=body | {"listing_id": 99999}, headers=headers).status_code == 404


def test_lead_export_is_staff_only_and_defuses_formulas(client):
    user = f"user-{uuid.uuid4()}"
    memory.create_booking(user, 5004, future_slot(hour=12), requirements="=HYPERLINK(1)")
    assert client.get("/leads.csv").status_code == 403
    text = client.get("/leads.csv", headers={"X-Staff-Key": "staff-key"}).text
    row = next(line for line in text.splitlines() if user in line)
    assert "'=HYPERLINK(1)" in row


def test_replies_say_when_rules_stood_in_for_the_model(client):
    assert talk(client, guest(client), "show me a toyota")["degraded"] is True


def test_descriptions_name_the_full_date():
    assert describe(dt.datetime(2026, 12, 21, 14, tzinfo=ZONE)) == "Monday 21 December at 2:00 PM"


def test_a_search_that_mentions_a_budget_is_still_a_search(client):
    reply = talk(client, guest(client), "show me a toyota, my budget is 45k")
    assert reply["intent"] == "inventory_query"
    assert {listing["make"] for listing in reply["listings"]} == {"toyota"}
