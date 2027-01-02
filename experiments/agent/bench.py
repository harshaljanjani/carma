import re
import sys
import time
import uuid

from assistant import memory
from assistant.agent import handle_chat
from assistant.data import get_listing
from assistant.llm import gateway
from eval.eval_tasks import cases, held_out, matches
from experiments.agent.loop import ToolAgent
from experiments.manifest import save

EXTRA = 2
AGREES = ("yes", "ok", "sure", "confirm", "نعم")
WAITING = re.compile(r"\b(?:shall|should|would you like|do you want|want me)\b[^?]*\b(?:book|proceed|confirm|go ahead)\w*\b[^?]*\?", re.I)


def current(session, user, message):
    return handle_chat(session, user, message).reply


def play(answer, turns, expected, calls):
    user, session = f"agent-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    memory.update_user(user, name="Layla")
    transcript, left = [], [*turns]
    while left:
        turn = left.pop(0)
        calls.clear()
        started = time.perf_counter()
        reply = answer(session, user, turn)
        transcript.append({
            "customer": turn, "assistant": reply, "seconds": round(time.perf_counter() - started, 2),
            "model_calls": len(calls), "prompt_tokens": sum(c.prompt_tokens for c in calls),
            "written_tokens": sum(c.completion_tokens for c in calls),
        })
        agreeing = turns[-1].strip().lower().startswith(AGREES)
        if not left and agreeing and len(transcript) < len(turns) + EXTRA and WAITING.search(reply):
            left.append("yes")
    rows = memory.list_bookings(user)
    passed = len(rows) == len(expected) and all(any(matches(row, want) for row in rows) for want in expected)
    unwanted = [row for row in rows if not any(matches(row, want) for want in expected)]
    booked = [f"{get_listing(r['listing_id']).make} {r['starts_at']:%A %H:%M} UTC" for r in rows]
    for row in rows:
        memory.cancel_booking(user, row["id"])
    return {"passed": passed, "wrong_bookings": len(unwanted), "booked": booked, "transcript": transcript}


def summary(results):
    tries = [t for r in results for t in r["tries"]]
    turns = sorted(turn["seconds"] for t in tries for turn in t["transcript"])
    count = len(turns)
    return {
        "attempts_right": f"{sum(t['passed'] for t in tries)}/{len(tries)}",
        "tasks_always_right": f"{sum(all(t['passed'] for t in r['tries']) for r in results)}/{len(results)}",
        "wrong_bookings": sum(t["wrong_bookings"] for t in tries),
        "median_seconds": turns[count // 2], "p95_seconds": turns[int(count * 0.95)],
    } | {
        f"{field}_per_turn": round(sum(turn[field] for t in tries for turn in t["transcript"]) / count, 1)
        for field in ("model_calls", "prompt_tokens", "written_tokens")
    }


if __name__ == "__main__":
    name, model, repeats = sys.argv[1], sys.argv[2], int(sys.argv[3])
    wanted = sys.argv[4:] or ["current", "agent", "guarded agent"]
    calls = []
    gateway().listeners.append(calls.append)
    results = {}
    for design in wanted:
        answer = current if design == "current" else ToolAgent(guarded=design == "guarded agent").reply
        rows = []
        for group, tasks in (("tuning", cases()), ("held out", held_out())):
            for kind, title, turns, expected in tasks:
                tries = [play(answer, turns, expected, calls) for _ in range(repeats)]
                rows.append({"set": group, "kind": kind, "task": title, "tries": tries})
                if not all(t["passed"] for t in tries):
                    print("  ", design, "|", title, [t["booked"] for t in tries], flush=True)
        results[design] = {"summary": summary(rows), "tasks": rows}
        print(design, results[design]["summary"], flush=True)
    print(save(f"agent-{name}", {"model": model, "repeats": repeats}, results, ["openai"]))
