import argparse
import math
import sys
from collections import Counter

from . import db

LEAST_TURNS = 30
SLOW_FIRST_TEXT_MS = 8000
BIG_SHIFT = 0.25
SLOWER_THAN_OLD = 1.5
RATES = {"degraded": ("answered by fixed rules", 0.05), "dropped": ("with a dropped sentence", 0.10), "unhelpful": ("rated unhelpful", 0.10)}


def turns_between(start, end, release=None):
    with db.connect() as conn:
        return conn.execute(
            "SELECT intent, degraded, dropped <> '{}' AS dropped, helpful IS FALSE AS unhelpful, first_text_ms FROM turns "
            "WHERE at > now() - %s * interval '1 minute' AND at <= now() - %s * interval '1 minute' "
            "AND (%s::text IS NULL OR release = %s)", (start, end, release, release),
        ).fetchall()


def p95(values):
    ranked = sorted(values)
    return ranked[min(len(ranked) - 1, math.ceil(0.95 * len(ranked)) - 1)]


def shift(before, after):
    total = 0
    for kind in before.keys() | after.keys():
        old = (before[kind] + 0.5) / (before.total() + 0.5 * len(before.keys() | after.keys()))
        new = (after[kind] + 0.5) / (after.total() + 0.5 * len(before.keys() | after.keys()))
        total += (new - old) * math.log(new / old)
    return total


def surprising(hits, total, usual):
    middle = (hits + 2) / (total + 4)
    return middle - 1.64 * math.sqrt(middle * (1 - middle) / (total + 4)) > usual


def problems(now, usual, slowest_allowed=SLOW_FIRST_TEXT_MS, most=2):
    if len(now) < LEAST_TURNS:
        return []
    found = []
    for field, (meaning, allowed) in RATES.items():
        hits = sum(turn[field] for turn in now)
        before = sum(turn[field] for turn in usual) / len(usual) if len(usual) >= LEAST_TURNS else 0
        normal = min(max(allowed, before), most * allowed)
        if surprising(hits, len(now), normal):
            found.append(f"{hits} of {len(now)} replies {meaning} (up to {normal:.0%} is normal)")
    slow = p95([turn["first_text_ms"] for turn in now])
    if slow > slowest_allowed:
        found.append(f"1 reply in 20 takes over {slow / 1000:.1f} s to start (target {slowest_allowed / 1000:.1f} s)")
    if len(usual) >= LEAST_TURNS:
        moved = shift(Counter(turn["intent"] for turn in usual), Counter(turn["intent"] for turn in now))
        if moved > BIG_SHIFT:
            found.append(f"customers ask about different things than usual (shift {moved:.2f}, {BIG_SHIFT} is large)")
    return found


def compare(new, old, minutes):
    now, usual = turns_between(minutes, 0, new), turns_between(minutes, 0, old)
    print(f"{len(now)} turns on {new}, {len(usual)} on {old}")
    if min(len(now), len(usual)) < LEAST_TURNS:
        print(f"too few to judge, each needs {LEAST_TURNS}")
        return 2
    allowed = max(SLOW_FIRST_TEXT_MS, SLOWER_THAN_OLD * p95([turn["first_text_ms"] for turn in usual]))
    found = problems(now, usual, allowed, most=math.inf)
    print("\n".join(f"- {line}" for line in found) or "no worse than the old version")
    return int(bool(found))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--usual-days", type=int, default=7)
    parser.add_argument("--new")
    parser.add_argument("--old")
    args = parser.parse_args()
    if args.new:
        sys.exit(compare(args.new, args.old, args.minutes))
    now, usual = turns_between(args.minutes, 0), turns_between(args.usual_days * 1440 + args.minutes, args.minutes)
    found = problems(now, usual)
    print(f"{len(now)} turns in the last {args.minutes} minutes, {len(usual)} to compare with")
    print("\n".join(f"- {line}" for line in found) or "nothing unusual")
    sys.exit(bool(found))
