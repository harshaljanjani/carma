import datetime as dt

import pytest

from assistant import agent, booking, memory
from assistant.agent import (
    _is_affirmative,
    _is_negative,
    _names_another_car,
    _plan_booking,
    _plan_inventory,
    _plan_manage_bookings,
    _resolve_reference,
    handle_chat,
)
from assistant.data import all_listings, get_listing
from assistant.memory import Session
from assistant.schemas import CancelSelection, FilterQuery, IntentClassification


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


def book(user, session, make="jeep", when="friday at 1pm"):
    memory.update_user(user, name="Layla")
    for message in (f"show me the {make}", f"book it for {when}, budget 90k", "yes"):
        handle_chat(session, user, message)
    return memory.list_bookings(user)


def test_booking_the_same_viewing_again_changes_nothing(database):
    first = book("again", "again")
    for message in ("book it for friday at 1pm", "book the jeep friday 1pm", "yes"):
        reply = handle_chat("again", "again", message)
        assert "Someone else" not in reply.reply
    assert len(first) == 1 and memory.list_bookings("again") == first


def test_a_new_time_moves_the_viewing(database):
    first = book("moves", "moves", "volvo")
    reply = handle_chat("moves", "moves", "book it for 4pm instead")
    assert "Shall I move" in reply.reply
    handle_chat("moves", "moves", "yes")
    after = memory.list_bookings("moves")
    assert len(after) == 1
    assert (after[0]["starts_at"] - first[0]["starts_at"]).total_seconds() == 3 * 3600


def test_a_move_to_a_taken_slot_keeps_the_old_viewing(database):
    mine = book("keeps", "keeps", "hummer", "friday at 1pm")
    book("rival", "rival", "hummer", "friday at 3pm")
    with pytest.raises(memory.SlotTaken):
        theirs = memory.list_bookings("rival")[0]["starts_at"]
        memory.create_booking("keeps", mine[0]["listing_id"], theirs, instead_of=mine[0]["id"])
    assert memory.list_bookings("keeps") == mine


def test_arabic_cancellation(database):
    book("arabic", "arabic", "opel")
    plan = _plan_manage_bookings(Session("arabic", "arabic"), "arabic", "أريد إلغاء الموعد")
    assert "cancelled" in plan["fallback"] and not memory.list_bookings("arabic")


@pytest.mark.parametrize(
    ("message", "booked"),
    [
        ("yes", True),
        ("yes, the volvo on friday at 10am", True),
        ("let's book the volvo for friday at 3pm instead", False),
        ("yes, the jeep", False),
        ("yes the 2025 volvo please", False),
        ("ok, saturday then", False),
    ],
)
def test_only_what_was_read_back_is_booked(database, message, booked):
    user = f"exact-{message}"
    memory.update_user(user, name="Layla")
    for turn in ("show me the volvo", "book it for friday at 10am, budget 90k", message):
        handle_chat(user, user, turn)
    rows = memory.list_bookings(user)
    assert bool(rows) is booked
    for row in rows:
        memory.cancel_booking(user, row["id"])


def test_arabic_switch_to_another_car(database):
    porsche = listing("porsche")
    assert _names_another_car("لا، احذف حجز البورش. ابدأ بحجز الجيب للجمعة", porsche)
    assert not _names_another_car("نعم، البورش", porsche)
    assert not _names_another_car("is the porsche better than the jeep?", porsche)


@pytest.mark.parametrize(
    ("message", "agrees"),
    [
        ("yes please", True),
        ("okay", True),
        ("perfect, book it", True),
        ("YES!! see you there, is there parking?", True),
        ("Okay, I'll hold off on the booking since I'm still thinking about the price", False),
        ("Actually, scratch that booking, I have a dentist appointment", False),
        ("maybe we should call the booking off? here is my budget", False),
        ("okay so does it have a sunroof and leather seats inside", False),
        ("wait, is that the right one?", False),
    ],
)
def test_what_counts_as_agreeing(message, agrees):
    assert _is_affirmative(message) is agrees


def test_a_recall_question_keeps_the_offer_open(database):
    user = "recall-asker"
    memory.update_user(user, name="Layla")
    for turn in ("show me the jeep wrangler", "book it for monday at 9am, budget 90k"):
        handle_chat(user, user, turn)
    reply = handle_chat(user, user, "does it have any recalls?").reply
    assert "US safety records" in reply and not memory.list_bookings(user)
    handle_chat(user, user, "yes")
    rows = memory.list_bookings(user)
    assert len(rows) == 1
    memory.cancel_booking(user, rows[0]["id"])


@pytest.mark.parametrize(
    ("phrase", "year"),
    [
        ("the 2023 one", 2023),
        ("book the 2017 one", 2017),
        ("the first one", 2019),
        ("one", 2019),
        ("option one", 2019),
        ("the second one", 2017),
        ("the cheaper one", None),
        ("a different one", None),
        ("the fifth one", None),
    ],
)
def test_which_car_is_meant(phrase, year):
    cars = [next(x for x in all_listings() if x.model.lower() == "c-class" and x.year == y) for y in (2019, 2017, 2023)]
    session = Session("s", "u", last_results=[car.listing_id for car in cars])
    found = _resolve_reference(session, phrase)
    assert (get_listing(found).year if found else None) == year


def test_two_cars_of_the_same_year_are_both_offered(database):
    c_class = [x.listing_id for x in all_listings() if x.model.lower() == "c-class" and x.year == 2019]
    session = Session("s", "year-asker", last_results=[34], pending={"listing_id": 34, "stage": "confirm"})
    plan = _plan_booking(session, "year-asker", "actually the 2019 one")
    assert [x.listing_id for x in plan["listings"]] == c_class


def test_a_stated_year_beats_the_car_on_screen():
    c_class = {x.year: x.listing_id for x in all_listings() if x.model.lower() == "c-class" and x.year != 2020}
    session = Session("s", "u", last_results=[c_class[2023]])
    assert _resolve_reference(session, "book the 2017 one for friday") == c_class[2017]
    assert _resolve_reference(session, "book the 2023 one for friday") == c_class[2023]
    assert _names_another_car("actually the 2017 one", c_class[2023])
    assert not _names_another_car("yes, the 2023 one", c_class[2023])


def offered(user, *turns):
    memory.update_user(user, name="Layla")
    for turn in turns:
        reply = handle_chat(user, user, turn)
    rows = [(get_listing(row["listing_id"]).make, row["starts_at"]) for row in memory.list_bookings(user)]
    for row in memory.list_bookings(user):
        memory.cancel_booking(user, row["id"])
    return reply.reply, [make for make, _ in rows]


@pytest.mark.parametrize(
    ("message", "booked"),
    [
        ("just book the jeep wrangler for saturday at 1pm!", ["jeep"]),
        ("Yes, book it. Now stop asking me the same questions", ["jeep"]),
        ("i said forget the porsche, book the jeep for saturday at 1pm", ["jeep"]),
        ("احجز الجيب يوم السبت الساعة 1 ظهراً", ["jeep"]),
        ("don't book the jeep for saturday at 1pm", []),
        ("did you book the jeep for saturday at 1pm?", []),
        ("book the jeep for saturday at 2pm", []),
        ("book the jeep", []),
    ],
)
def test_restating_the_exact_offer_is_agreeing(database, message, booked):
    user = f"restates-{message}"
    assert offered(user, "show me the jeep wrangler", "book it for saturday at 1pm, budget 90k", message)[1] == booked


def test_a_refused_offer_lists_what_else_there_is(database):
    reply, booked = offered("wants-rx", "show me the lexus", "book it for saturday at 2pm, budget 300k", "no, i meant the rx")
    assert "only Lexus in stock" in reply and booked == []


def test_rejecting_one_car_by_name_keeps_the_other():
    jeep, porsche = listing("jeep"), listing("porsche")
    assert not _names_another_car("i said forget the porsche and switch to the jeep", jeep)
    assert _names_another_car("i said forget the porsche and switch to the jeep", porsche)
    assert not _names_another_car("i want the jeep, not the porsche!", jeep)


def test_arabic_spellings_and_marks(database):
    _, booked = offered("arabic-volvo", "أريد حجز الفولفو يوم السبت الساعة 3 مساءً، الميزانية 120 ألف", "نعم")
    assert booked == ["volvo"]
    memory.create_booking("arabic-cancel", listing("opel"), booking.resolve(*later()))
    memory.update_user("arabic-cancel", name="Layla")
    handle_chat("arabic-cancel", "arabic-cancel", "لا، ألغِ الحجز الآن")
    assert memory.list_bookings("arabic-cancel") == []


def later():
    day = booking.now_local().date() + dt.timedelta(days=3)
    return (day if day.weekday() != 6 else day + dt.timedelta(days=1)), dt.time(11)


def test_the_same_question_is_not_asked_a_third_time(database):
    memory.update_user("circles", name="Layla")
    for message in ("show me the porsche", "book it for saturday at 1pm, budget 90k"):
        handle_chat("circles", "circles", message)
    replies = [handle_chat("circles", "circles", "would that fit my budget though").reply for _ in range(2)]
    assert "Shall I book" in replies[0] and "Shall I book" not in replies[1]
    handle_chat("circles", "circles", "yes")
    assert memory.list_bookings("circles") == []


@pytest.mark.parametrize("message", ["skip that cayenne u got anything else", "skipping booking on that cayenne it's way over budget"])
def test_skipping_a_car_declines_the_viewing(database, message):
    memory.update_user("skips", name="Layla")
    for earlier in ("show me the porsche", "book it for saturday at 1pm, budget 90k"):
        handle_chat("skips", "skips", earlier)
    assert "won't book" in handle_chat("skips", "skips", message).reply


@pytest.mark.parametrize("message, cancels", [
    ("cancel it please", True), ("أريد إلغاء هذا الموعد", True), ("cancel my opel viewing", True), ("cancel all", True),
    ("cancel the jeep viewing", False), ("cancel my tesla viewing", False), ("how do i cancel?", False),
    ("don't cancel anything", False), ("لا تلغي الحجز", False), ("لا، ألغي الحجز", True), ("cancel my monday booking", False),
])
def test_the_only_booking_goes_only_when_the_words_fit_it(message, cancels, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: CancelSelection())
    opel = {"id": 1, "car": "2024 Opel Grandland X", "when": "Saturday 19 December at 10:00 AM"}
    assert agent._select_cancellations(None, message, [opel]) == ([opel] if cancels else [])


@pytest.mark.parametrize("message, intent", [
    ("أريد لكزس", "inventory_query"), ("porsche?", "inventory_query"), ("thanks a lot", "chitchat"),
    ("thanks for fixing my old ford", "chitchat"),
    ("got a genesis g90", "inventory_query"), ("what budget did i save for the lambo", "chitchat"),
])
def test_a_stocked_name_outside_small_talk_is_a_search(message, intent, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: IntentClassification(intent="chitchat"))
    assert agent._classify(None, message).intent == intent


@pytest.mark.parametrize("message", [
    "cancel my mercedes viewing", "cancel one of them, that's all", "cancel my jeep compass viewing",
    "cancel my tesla viewing on saturday", "what happens if i cancel the opel?",
])
def test_an_unclear_cancellation_removes_nothing(message, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: CancelSelection())
    cars = ["2015 Jeep Wrangler", "2024 Mercedes-Benz G-Class", "2024 Mercedes-Benz GLS-Class", "2024 Opel Grandland X"]
    booked = [{"id": n, "car": car, "when": "Saturday 19 December at 10:00 AM"} for n, car in enumerate(cars)]
    assert agent._select_cancellations(None, message, booked) == []
    assert agent._select_cancellations(None, message, booked[:1]) == []
    if "opel" in message:
        assert agent._select_cancellations(None, message, booked[3:]) == []


@pytest.mark.parametrize("message, yes, no", [
    ("yes, skip the small talk", True, False), ("book it and skip the paperwork", True, False), ("skip the viewing", False, True),
    ("skip it", False, True), ("proceed", True, False), ("just book already", True, False), ("👍", True, False),
    ("how do we proceed?", False, False), ("don't proceed", False, True),
])
def test_yes_and_no(message, yes, no):
    assert (_is_affirmative(message), _is_negative(message)) == (yes, no)


def test_turning_small_talk_into_a_search_keeps_the_name(monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: IntentClassification(intent="chitchat", user_name="Omar"))
    found = agent._classify(None, "hi i'm omar, i drive a toyota today")
    assert (found.intent, found.user_name) == ("inventory_query", "Omar")


@pytest.mark.parametrize("message, same_car", [
    ("كم ماشية؟", True), ("mileage?", True), ("how old", True), ("what else", False), ("show me some", False),
    ("any suggestions?", False), ("وش عندكم غيرها؟", False), ("all cars", False),
])
def test_a_short_question_after_one_car_is_about_that_car(message, same_car, database, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: FilterQuery())
    porsche = listing("porsche")
    session = Session("detail", "detail", last_results=[porsche])
    plan = _plan_inventory(session, "detail", message, IntentClassification(intent="inventory_query"))
    assert ([car.listing_id for car in plan["listings"]] == [porsche]) is same_car


def test_naming_the_same_car_again_keeps_the_booking_going(database):
    memory.update_user("skipper", name="Layla")
    said = ("show me the porsche", "book it for saturday at 1pm", "skip, but make it the jeep wrangler for saturday at 1pm",
            "skip. how about booking the jeep wrangler for saturday at 1pm?")
    replies = [handle_chat("skipper", "skipper", message).reply for message in said]
    assert "budget" in replies[1] and "Shall I book the 2015 Jeep Wrangler" in replies[3]


@pytest.mark.parametrize("message, same_cars", [
    ("is it automatic?", True), ("mileage?", True), ("which one has the lowest mileage of these", True), ("what else", False),
    ("what do you have", False), ("show me some different ones", False),
])
def test_a_question_after_several_cars_is_about_those_cars(message, same_cars, database, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: FilterQuery())
    shown = [listing("toyota"), listing("lexus")]
    session = Session("several", "several", last_results=list(shown))
    plan = _plan_inventory(session, "several", message, IntentClassification(intent="inventory_query"))
    assert ([car.listing_id for car in plan["listings"]] == shown) is same_cars
    assert (session.last_results == shown) is same_cars


@pytest.mark.parametrize("message, intent", [
    ("what else do you have?", "inventory_query"), ("عندكم غيرها؟", "inventory_query"), ("any other cars?", "inventory_query"),
    ("what do you remember about me", "chitchat"), ("thanks, nothing else", "chitchat"), ("how are you", "chitchat"),
])
def test_asking_for_more_cars_is_not_small_talk(message, intent, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: IntentClassification(intent="chitchat"))
    assert agent._classify(None, message).intent == intent


def test_the_model_is_told_how_old_a_car_is():
    car = get_listing(listing("porsche"))
    assert f"about {booking.now_local().year - car.year} years old" in agent._listing_facts(car)


@pytest.mark.parametrize("message", ["cancel it", "cancel", "no, cancel that", "cancel this one please", "cancel my viewing"])
def test_declining_a_new_car_keeps_the_viewing_already_booked(message, database, monkeypatch):
    monkeypatch.setattr(agent, "_classify", lambda *args: IntentClassification(intent="manage_bookings"))
    user = f"keeps-opel-{abs(hash(message))}"
    memory.update_user(user, name="Layla")
    memory.create_booking(user, listing("opel"), booking.resolve(*later()))
    try:
        session = Session(user, user)
        session.pending = {"listing_id": listing("jeep"), "stage": "confirm"}
        plan = agent._plan(session, user, message)
        assert "won't book that" in plan["fallback"] and session.pending is None
        assert [row["listing_id"] for row in memory.list_bookings(user)] == [listing("opel")]
    finally:
        for row in memory.list_bookings(user):
            memory.cancel_booking(user, row["id"])


@pytest.mark.parametrize("message", [
    "can i cancel?", "could i cancel it?", "can i cancel my booking?", "would i need to cancel", "don't cancel my viewing",
    "how do i cancel?", "what happens if i cancel the opel?",
])
def test_a_question_about_cancelling_cancels_nothing(message, database, monkeypatch):
    monkeypatch.setattr(agent, "structured", lambda *args: CancelSelection(ids=[n for n in range(500)]))
    user = f"asks-{abs(hash(message))}"
    memory.create_booking(user, listing("opel"), booking.resolve(*later()))
    try:
        plan = _plan_manage_bookings(Session(user, user), user, message)
        assert len(memory.list_bookings(user)) == 1 and "Done" not in plan["fallback"]
    finally:
        for row in memory.list_bookings(user):
            memory.cancel_booking(user, row["id"])


@pytest.mark.parametrize("message, yes", [
    ("did you book already?", False), ("did i book already?", False), ("is that correct?", False),
    ("can you confirm the mileage?", False), ("when can you confirm?", False), ("can you book it?", True),
    ("yes, is it confirmed?", True), ("do it", True), ("confirm the booking", True), ("correct", True),
])
def test_a_question_is_not_a_yes(message, yes):
    assert _is_affirmative(message) is yes
