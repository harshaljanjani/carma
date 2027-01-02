import os
import statistics
import subprocess
import sys
import time
import tomllib

os.environ["LLM_PROVIDERS"] = "cpu"

import openai

from assistant.agent import CLASSIFY_SYSTEM, FILTER_SYSTEM
from assistant.config import BASE_DIR
from assistant.data import all_listings
from assistant.llm import parse, schema_format
from assistant.query import with_rules
from assistant.retrieval import search
from assistant.schemas import FilterQuery, IntentClassification
from eval.eval_conversational import INTENT_CASES
from eval.eval_intent import CASES
from eval.eval_search import SETS
from experiments.cpu.bench import CONTAINER, memory_gb, start
from experiments.manifest import save

LONG = {"intent": CLASSIFY_SYSTEM, "filters": FILTER_SYSTEM}
READER = tomllib.loads((BASE_DIR / "models.toml").read_text())["providers"]["reader"]["prompts"]
SCHEMAS = {"intent": IntentClassification, "filters": FilterQuery}
SHORT = {task: READER[schema.__name__] for task, schema in SCHEMAS.items()}
CLIENT = openai.OpenAI(base_url="http://localhost:8002/v1", api_key="none", timeout=180, max_retries=0)


FOLLOW_UPS = (
    "is it automatic", "how much is it", "what's the mileage on the first one", "tell me more about the second one",
    "does it have any known problems", "has it been in an accident", "who is selling it", "what colour is the inside",
    "can you send me more pictures", "is the price negotiable", "why is it so cheap", "which of these would you pick",
    "compare the first two", "anything else", "what else do you have", "show me something else", "how many owners did it have",
    "is there a warranty", "book it for saturday at 11am", "i'd like to come and see it tomorrow", "can i test drive that one",
    "put me down for tuesday at 5pm, budget 90k", "هل هي أوتوماتيك؟", "كم سعرها؟", "كم ماشية؟", "أخبرني المزيد عن الأولى", "هل عليها حوادث؟",
    "أبي أشوفها باجر", "ممكن أجربها يوم السبت؟", "وش عندكم غيرها؟",
)


def read(prompts, task, message):
    began = time.perf_counter()
    reply = CLIENT.chat.completions.create(
        model="carma", temperature=0, max_tokens=200, response_format=schema_format(SCHEMAS[task]),
        messages=[{"role": "system", "content": prompts[task]}, {"role": "user", "content": message}],
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    took = time.perf_counter() - began
    try:
        return parse(SCHEMAS[task], reply.choices[0].message.content), took
    except RuntimeError:
        return None, took


def score_intents(prompts):
    rows = []
    for message, expected in [*CASES, *[case[1:] for case in INTENT_CASES]]:
        got, took = read(prompts, "intent", message)
        rows.append({"message": message, "expected": expected, "got": got and got.intent, "seconds": round(took, 3)})
    return rows


def score_searches(prompts):
    rows = []
    for name, cases in SETS.items():
        for kind, message, wanted in cases:
            got, took = read(prompts, "filters", message)
            want = {listing.listing_id for listing in all_listings() if wanted(listing)}
            found = {listing.listing_id for listing in search(with_rules(got, message), limit=200)} if got else None
            rows.append({"set": name, "kind": kind, "message": message, "exact": found == want, "seconds": round(took, 3),
                         "read": got and got.model_dump(exclude_defaults=True)})
    return rows


def score_follow_ups(prompts):
    rows = []
    for message in FOLLOW_UPS:
        got, took = read(prompts, "filters", message)
        made_up = with_rules(got, message).model_dump(exclude_defaults=True, exclude={"keywords"}) if got else {}
        rows.append({"message": message, "made_up": made_up, "seconds": round(took, 3)})
    return rows


def main(name, model, style, cores, adapter=None):
    prompts = LONG if style == "long" else SHORT
    start(model, cores, *(["--lora", f"/models/{adapter}.gguf"] if adapter else []))
    for task in SCHEMAS:
        read(prompts, task, "hello")
    intents, searches, follow_ups = score_intents(prompts), score_searches(prompts), score_follow_ups(prompts)
    results = {
        "name": name, "model": model, "adapter": adapter, "prompts": style, "cores": cores, "memory_gb": memory_gb(),
        "intents_right": sum(row["got"] == row["expected"] for row in intents), "intents": len(intents),
        "searches_exact": {name: sum(row["exact"] for row in searches if row["set"] == name) for name in SETS},
        "searches": {name: len(cases) for name, cases in SETS.items()},
        "follow_ups": len(follow_ups), "made_up_filters": sum(bool(row["made_up"]) for row in follow_ups),
        "median_s": {"intent": statistics.median(r["seconds"] for r in intents), "filters": statistics.median(r["seconds"] for r in searches)},
        "slowest_s": {"intent": max(r["seconds"] for r in intents), "filters": max(r["seconds"] for r in searches)},
    }
    print(results, flush=True)
    save(f"reader-{name}", {"prompts": prompts}, results | {"intent_rows": intents, "search_rows": searches, "follow_up_rows": follow_ups}, ["openai"])
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)


if __name__ == "__main__":
    main(*sys.argv[1:4], int(sys.argv[4]), *sys.argv[5:])
