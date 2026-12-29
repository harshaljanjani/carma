import uuid

import pytest

from assistant import db, memory
from assistant.agent import FORGET, handle_chat


@pytest.fixture
def user(database):
    user = f"user-{uuid.uuid4()}"
    memory.update_user(user, name="Layla", budget_aed=90000)
    memory.add_preference(user, "interested in jeep")
    memory.add_liked(user, 75)
    return user


def age(user, days):
    with db.connect() as conn:
        conn.execute("UPDATE users SET budget_at = budget_at - %s * interval '1 day' WHERE user_id = %s", (days, user))
        conn.execute(
            "UPDATE preferences SET last_said_at = last_said_at - %s * interval '1 day' WHERE user_id = %s", (days, user)
        )


def test_old_budgets_and_preferences_are_not_used(user):
    age(user, 91)
    profile = memory.get_profile(user)
    assert (profile.name, profile.budget_aed, profile.preferences) == ("Layla", None, [])


def test_saying_it_again_keeps_it_fresh(user):
    age(user, 91)
    memory.update_user(user, budget_aed=90000)
    memory.add_preference(user, "interested in jeep")
    assert memory.get_profile(user).budget_aed == 90000
    assert memory.get_profile(user).preferences == ["interested in jeep"]


def test_a_new_name_does_not_refresh_the_budget(user):
    age(user, 91)
    memory.update_user(user, name="Layla")
    assert memory.get_profile(user).budget_aed is None


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("forget me", True),
        ("please delete my data", True),
        ("can you erase everything about me?", True),
        ("delete all my personal details", True),
        ("احذف بياناتي", True),
        ("forget it", False),
        ("forget the jeep, show me a volvo", False),
        ("cancel my booking", False),
        ("remove my booking for friday", False),
        ("don't forget my budget", False),
    ],
)
def test_what_counts_as_asking_to_be_forgotten(text, asked):
    assert bool(FORGET.search(text)) is asked


def test_forgetting_clears_everything_said(user):
    other = uuid.uuid4().hex
    handle_chat(other, user, "show me the jeep, my number is 0501234567")
    assert "deleted" in handle_chat(uuid.uuid4().hex, user, "please delete my data").reply
    profile = memory.get_profile(user)
    assert (profile.name, profile.budget_aed, profile.preferences, profile.liked_listings) == (None, None, [], [])
    assert memory.load_session(other, user).history == []


def test_an_account_can_be_deleted(client):
    name = f"Sam {uuid.uuid4().hex[:6]}".translate(str.maketrans("0123456789", "ghijklmnop"))
    details = {"name": name, "passcode": "correct horse"}
    token = client.post("/auth/register", json=details).json()["token"]
    assert client.delete("/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    assert client.post("/auth/login", json=details).status_code == 401
