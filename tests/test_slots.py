import datetime as dt

import pytest

from assistant.slots import ZONE, SlotError, describe, find_date, find_time, resolve

NOW = dt.datetime(2026, 12, 16, 12, 0, tzinfo=ZONE)
TODAY = NOW.date()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tomorrow at 3", (2026, 12, 17)),
        ("the day after tomorrow", (2026, 12, 18)),
        ("on monday", (2026, 12, 21)),
        ("wednesday works", (2026, 12, 23)),
        ("the 5th of january", (2027, 1, 5)),
        ("dec 20", (2026, 12, 20)),
        ("2026-12-22", (2026, 12, 22)),
        ("the first one please", None),
        ("31 february", None),
    ],
)
def test_dates(text, expected):
    assert find_date(text, TODAY) == (dt.date(*expected) if expected else None)


def test_next_day_moves_from_the_date_under_discussion():
    assert find_date("the next day", TODAY, earlier=dt.date(2026, 12, 21)) == dt.date(2026, 12, 22)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3pm", (15, 0)), ("at 12 pm", (12, 0)), ("12am", (0, 0)), ("15:00", (15, 0)), ("noon", (12, 0)),
     ("10:30 a.m", (10, 30)), ("listing 12", None), ("budget 40k", None), ("30pm", None)],
)
def test_times(text, expected):
    assert find_time(text) == (dt.time(*expected) if expected else None)


@pytest.mark.parametrize(
    ("date", "time", "why"),
    [
        (dt.date(2026, 12, 20), dt.time(10), "Sunday"),
        (dt.date(2026, 12, 21), dt.time(20), "8:00 PM"),
        (dt.date(2026, 12, 21), dt.time(10, 30), "on the hour"),
        (TODAY, dt.time(9), "already passed"),
        (dt.date(2027, 6, 1), dt.time(9), "60 days"),
        (None, dt.time(9), "a day"),
        (TODAY, None, "a time"),
    ],
)
def test_unusable_slots_say_why(date, time, why):
    with pytest.raises(SlotError, match=why):
        resolve(date, time, NOW)


def test_a_usable_slot_is_described_in_full():
    assert describe(resolve(dt.date(2026, 12, 21), dt.time(14), NOW)) == "Monday 21 December at 2:00 PM"


@pytest.mark.parametrize(
    ("text", "days", "hour"),
    [
        ("احجزها غدا الساعة 2 مساء", 1, 14),
        ("بكرة الساعة ١٠ صباحا", 1, 10),
        ("بعد غد 5 عصرا", 2, 17),
        ("الجمعة الساعة 11 صباحاً", 2, 11),
        ("خليها الساعة 12 ظهرا", None, 12),
    ],
)
def test_arabic_days_and_times(text, days, hour):
    wednesday = dt.date(2026, 12, 16)
    assert find_date(text, wednesday) == (wednesday + dt.timedelta(days=days) if days else None)
    assert find_time(text) == dt.time(hour)


@pytest.mark.parametrize(
    ("text", "weekday", "hour"),
    [
        ("10am is a disaster, let's do 3pm on friday", 4, 15),
        ("friday at 3pm instead of 10am", 4, 15),
        ("saturday rather than friday", 5, None),
        ("open fridays or leave it to monday? friday 10am then", 4, 10),
        ("friday at noon", 4, 12),
        ("any time from friday 10am", 4, 10),
        ("move it from friday 10am to saturday 1pm", 5, 13),
    ],
)
def test_the_last_choice_counts_and_replaced_ones_do_not(text, weekday, hour):
    assert find_date(text, TODAY).weekday() == weekday
    assert find_time(text) == (dt.time(hour) if hour else None)
