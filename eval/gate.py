import contextlib
import datetime as dt
import hashlib
import io
import json
import random
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.sandbox import use_throwaway_database

use_throwaway_database()

from assistant import booking, db, llm, slots
from assistant.agent import _extract_filter
from assistant.gateway import LLMError, Reply
from eval import eval_conversational, eval_search, eval_tasks

RECORDING = Path(__file__).resolve().parent / "gold" / "recorded_answers.json"
WEDNESDAY = dt.datetime(2030, 1, 2, 12, 0, tzinfo=slots.ZONE)


class Recorder:
    def __init__(self, answers, live=None):
        self.answers, self.live, self.used, self.missing = answers, live, {}, []

    def chat(self, messages, step="chat", cache=False, **options):
        key = hashlib.sha256(json.dumps([step, messages, options], sort_keys=True).encode()).hexdigest()[:20]
        if self.live and key not in self.answers:
            reply = self.live.chat(messages, step=step, **options)
            self.answers[key] = {"step": step, "message": messages[-1]["content"], "answer": reply.content}
        if key not in self.answers:
            self.missing.append(f"{step}: {messages[-1]['content']}")
            raise LLMError("no recorded answer")
        self.used[key] = self.answers[key]
        return Reply(self.answers[key]["answer"], [], "stop", None)

    def stream(self, messages, **options):
        return iter(())


def hold_still():
    rng = random.Random(0)
    fixed_ids = SimpleNamespace(uuid4=lambda: uuid.UUID(int=rng.getrandbits(128)))
    eval_conversational.uuid = eval_tasks.uuid = fixed_ids
    slots.now_local = booking.now_local = lambda: WEDNESDAY
    eval_tasks.day = lambda offset: WEDNESDAY.date() + dt.timedelta(days=offset)


def start_empty():
    with db.connect() as conn:
        conn.execute("TRUNCATE bookings RESTART IDENTITY CASCADE")


def run():
    passed = {}
    for title, group in (("tuning", eval_tasks.cases()), ("held-out", eval_tasks.held_out()), ("short", eval_tasks.short())):
        for _, task, turns, expected in group:
            start_empty()
            passed[f"task: {title}: {task}"] = eval_tasks.attempt(turns, expected)["passed"]
    for title, cases in eval_search.SETS.items():
        for row in eval_search.run(_extract_filter, cases):
            passed[f"search: {title}: {row['query']}"] = row["exact"]
    start_empty()
    with contextlib.redirect_stdout(io.StringIO()):
        for part in ("intent", "retrieval", "booking_flows", "manage", "reference", "personal", "grounding", "edge"):
            getattr(eval_conversational, f"run_{part}")()
    for category, title, right, _ in eval_conversational.RESULTS:
        passed[f"{category}: {title}"] = right
    return passed


if __name__ == "__main__":
    recording = "record" in sys.argv
    saved = {"answers": {}, "known_failures": []} if recording else json.loads(RECORDING.read_text())
    recorder = Recorder(saved["answers"], llm.gateway() if recording else None)
    llm.gateway = lambda: recorder
    hold_still()
    passed = run()
    failures = sorted(name for name, right in passed.items() if not right)
    print(f"{len(passed) - len(failures)}/{len(passed)} cases pass")
    if recording:
        saved = {"model": sys.argv[2], "known_failures": failures, "answers": recorder.used}
        RECORDING.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n")
        print(f"recorded {len(recorder.used)} answers, {len(failures)} known failures")
        raise SystemExit
    broken = [name for name in failures if name not in saved["known_failures"]]
    fixed = [name for name in saved["known_failures"] if passed.get(name)]
    for label, names in (("newly broken", broken), ("now fixed", fixed), ("no recorded answer", recorder.missing)):
        print(f"{len(names)} {label}", *names[:15], sep="\n  ")
    if recorder.missing:
        print("A prompt or a question changed. Record again: LLM_PROVIDERS=reader,cpu uv run python eval/gate.py record <model>")
    raise SystemExit(1 if broken or recorder.missing else 0)
