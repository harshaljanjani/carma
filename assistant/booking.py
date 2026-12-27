import csv
import io

from . import memory
from .slots import (
    ARABIC_DIGITS,
    ZONE,
    SlotError,
    describe,
    find_date,
    find_time,
    find_times,
    find_weekdays,
    now_local,
    resolve,
)

__all__ = ["ARABIC_DIGITS", "ZONE", "SlotError", "describe", "export_csv", "find_date", "find_time", "find_times", "find_weekdays", "now_local", "resolve"]

LEADS_HEADER = ["user_id", "name", "listing_id", "budget_aed", "requirements", "starts_at", "created_at"]


def export_csv():
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=LEADS_HEADER)
    writer.writeheader()
    for lead in memory.all_bookings():
        writer.writerow({key: _safe_cell(lead[key]) for key in LEADS_HEADER})
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate()


def _safe_cell(value):
    if value is None:
        return ""
    text = str(value)
    return "'" + text if text[:1] in "=+-@\t\r" else text
