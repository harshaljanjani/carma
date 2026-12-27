import datetime as dt
import re
from zoneinfo import ZoneInfo

from .config import BOOKING_CLOSE_HOUR, BOOKING_DAYS, BOOKING_OPEN_HOUR

ZONE = ZoneInfo("Asia/Dubai")
MAX_DAYS_AHEAD = 60
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH = rf"({'|'.join(MONTHS)})[a-z]*"
_DATE_PATTERNS = [
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b", re.I),
    re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I),
]
_CLOCK = re.compile(r"\b(\d{1,2})(?::([0-5]\d))?\s*(a\.?m\b|p\.?m\b)|\b([01]?\d|2[0-3]):([0-5]\d)\b", re.I)


class SlotError(ValueError):
    pass


def now_local():
    return dt.datetime.now(ZONE)


ARABIC_DATES = {
    "بعد غد": "day after tomorrow", "غدا": "tomorrow", "غداً": "tomorrow", "بكرة": "tomorrow", "بكرا": "tomorrow",
    "اليوم": "today", "الاثنين": "monday", "الإثنين": "monday", "الثلاثاء": "tuesday", "الأربعاء": "wednesday",
    "الاربعاء": "wednesday", "الخميس": "thursday", "الجمعة": "friday", "السبت": "saturday", "الأحد": "sunday",
    "الاحد": "sunday",
}
ARABIC_HALVES = {"صباح": "am", "ظهر": "pm", "عصر": "pm", "مساء": "pm", "ليل": "pm"}
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_ARABIC_CLOCK = re.compile(rf"(\d{{1,2}}(?::\d{{2}})?)\s*(?:ال|بال)?({'|'.join(ARABIC_HALVES)})")


_WEEKDAY = re.compile(rf"\b({'|'.join(WEEKDAYS)})s?\b")
_SLOT = rf"(?:on |at |the )?(?:(?:{'|'.join(WEEKDAYS)})(?: at)? ?)?(?:\d{{1,2}}(?::\d{{2}})? ?(?:am|pm))?"
REPLACED = re.compile(rf"\b(?:instead of|rather than|not) {_SLOT}|\bfrom {_SLOT}(?= ?to\b)")


def _in_english(text):
    text = text.lower().translate(ARABIC_DIGITS)
    for phrase, english in ARABIC_DATES.items():
        text = re.sub(rf"(?<!\w){phrase}(?!\w)", english, text)
    return _ARABIC_CLOCK.sub(lambda match: f"{match.group(1)} {ARABIC_HALVES[match.group(2)]} ", text)


def find_date(text, today, earlier=None):
    text = _in_english(text)
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if match:
        return _date(*map(int, match.groups()))
    for pattern in _DATE_PATTERNS:
        match = pattern.search(text)
        if match:
            first, second = match.groups()
            day, month = (first, second) if first.isdigit() else (second, first)
            month = MONTHS.index(month[:3].lower()) + 1
            found = _date(today.year, month, int(day))
            return found if not found or found >= today else _date(today.year + 1, month, int(day))
    if "day after tomorrow" in text:
        return today + dt.timedelta(days=2)
    if re.search(r"\btomorrow\b", text):
        return today + dt.timedelta(days=1)
    if re.search(r"\b(today|tonight)\b", text):
        return today
    if re.search(r"\b(next day|following day|day after)\b", text):
        return (earlier or today) + dt.timedelta(days=1)
    named = find_weekdays(text)
    return today + dt.timedelta(days=(named[-1] - today.weekday()) % 7 or 7) if named else None


def find_weekdays(text):
    return [WEEKDAYS.index(match.group(1)) for match in _WEEKDAY.finditer(REPLACED.sub(" ", _in_english(text)))]


def _date(year, month, day):
    try:
        return dt.date(year, month, day)
    except ValueError:
        return None


def find_time(text):
    times = find_times(text)
    return times[-1] if times else None


def find_times(text):
    text = re.sub(r"\b(?:12 )?noon\b", "12 pm", _in_english(text))
    found = (_time(match) for match in _CLOCK.finditer(REPLACED.sub(" ", text)))
    return [time for time in found if time]


def _time(match):
    hour, minute, half, hour24, minute24 = match.groups()
    if half is None:
        return dt.time(int(hour24), int(minute24))
    if not 1 <= int(hour) <= 12:
        return None
    return dt.time(int(hour) % 12 + (12 if half[0] == "p" else 0), int(minute or 0))


def resolve(date, time, now=None):
    now = now or now_local()
    if date is None or time is None:
        missing = "a day and a time" if date is None and time is None else "a day" if date is None else "a time"
        raise SlotError(f"Please share {missing}. Viewings run Monday to Saturday, 8:00 AM to 8:00 PM.")
    if date.strftime("%A") not in BOOKING_DAYS:
        raise SlotError("Viewings run Monday to Saturday. Sundays aren't available; could you pick another day?")
    if not BOOKING_OPEN_HOUR <= time.hour < BOOKING_CLOSE_HOUR:
        raise SlotError("Viewing slots are between 8:00 AM and 8:00 PM. Could you pick a time in that window?")
    if time.minute:
        raise SlotError(f"Viewings start on the hour. Would {describe_time(time.replace(minute=0))} work?")
    start = dt.datetime.combine(date, time, ZONE)
    if start <= now:
        raise SlotError("That time has already passed. Could you pick a later one?")
    if start > now + dt.timedelta(days=MAX_DAYS_AHEAD):
        raise SlotError(f"I can book up to {MAX_DAYS_AHEAD} days ahead. Could you pick an earlier date?")
    return start


def describe_time(time):
    return time.strftime("%I:%M %p").lstrip("0")


def describe(start):
    local = start.astimezone(ZONE)
    return f"{local:%A} {local.day} {local:%B} at {describe_time(local.time())}"
