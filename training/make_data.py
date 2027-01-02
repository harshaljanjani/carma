import os

os.environ["LLM_PROVIDERS"] = "gpu"

import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import List

from pydantic import BaseModel

from assistant.agent import CLASSIFY_SYSTEM, FILTER_SYSTEM
from assistant.config import BASE_DIR
from assistant.data import all_listings
from assistant.llm import LLMError, structured
from assistant.query import with_rules
from assistant.schemas import FilterQuery, IntentClassification
from eval.eval_conversational import INTENT_CASES
from eval.eval_holdout import HELDOUT
from eval.eval_intent import CASES as INTENTS
from eval.eval_retrieval import CASES as RETRIEVAL
from eval.eval_search import SETS
from eval.eval_tasks import cases, held_out

OUT = BASE_DIR / "data" / "training"
COLORS = ("black", "white", "silver", "gray", "red", "blue", "green", "gold", "orange", "brown", "beige", "yellow")
BODIES = ("suv", "sedan", "coupe", "hatchback", "convertible", "pickup", "van", "wagon")
MILES = re.compile(r"\bmiles?\b|\bmi\b|ميل", re.I)
OTHER_CARS = {
    "honda": ["civic", "accord", "cr-v"], "tesla": ["model 3", "model y"], "subaru": ["outback", "forester"],
    "cadillac": ["escalade", "ct5"], "renault": ["duster", "koleos"], "genesis": ["g80", "gv70"], "byd": ["han", "atto 3"],
    "suzuki": ["jimny", "swift"], "skoda": ["octavia", "kodiaq"], "lincoln": ["navigator"], "alfa romeo": ["giulia"],
}
STYLES = (
    "a short, plain request in English", "casual English with slang and no punctuation", "a full, polite English sentence",
    "English typed fast, with one or two spelling mistakes in the car names", "Modern Standard Arabic",
    "Gulf Arabic dialect, as typed in a chat", "Arabic with the car name misspelled or written another way",
)
WRITE_SEARCH = (
    "<task>Write what a customer would type to a used-car dealer to ask for exactly the cars described.</task>\n"
    "<rules>\n"
    "- Say everything in the description and nothing else: no price, no extra wish, no name.\n"
    "- exclude_ fields are things the customer does not want. year_min and year_max are inclusive.\n"
    "- Vary the wording. For years use forms such as 'after 2018', '2019 or newer', 'before 2015' when they fit.\n"
    "- Write {count} different messages, all in this style: {style}.\n"
    "</rules>"
)
TOPICS = {
    "chitchat": ("a greeting", "thanks or goodbye", "asking what the assistant remembers about them", "asking what the assistant can do",
                 "introducing themselves by name and saying hello", "small talk about their day", "asking about their saved budget"),
    "inventory_query": ("asking about a make", "asking for a colour or body type", "asking a detail of a car just shown, such as its mileage",
                        "a follow-up such as 'is it automatic'", "saying their name and asking for a car", "a vague wish such as a family car",
                        "asking about faults or recalls of a car", "asking for something cheaper or newer", "comparing two cars"),
    "booking_lead": ("booking a viewing on a day and time", "asking for a test drive", "giving a budget for a viewing",
                     "wanting to come and see a car just shown", "moving or changing the time of a viewing being arranged"),
    "manage_bookings": ("listing their viewings", "cancelling one viewing", "cancelling all viewings", "checking when their viewing is"),
    "out_of_scope": ("asking about football or films", "asking for code", "asking about history or politics", "asking about another car website",
                     "asking for a recipe or a joke", "asking for medical or legal advice", "asking to translate something"),
}
WRITE_INTENT = (
    "<task>Write messages that customers type to a used-car dealer's chat assistant.</task>\n"
    "<rules>\n"
    "- Every message is about this: {topic}.\n"
    "- Write {count} messages that differ in wording, length, and detail, all in this style: {style}.\n"
    "- Each message stands alone and is under 25 words.\n"
    "</rules>"
)


class Messages(BaseModel):
    messages: List[str]


def wanted_cars():
    cars = {}
    for listing in all_listings():
        cars.setdefault(listing.make, set()).add(listing.model)
    return {make: sorted(models) for make, models in cars.items()} | OTHER_CARS


def sample_filters(rng, cars):
    makes = rng.sample(sorted(cars), 3)
    wanted = {}
    shape = rng.choice(("make", "make", "model", "model", "two makes", "two models", "no name", "no name", "not a make", "not a model"))
    if shape in ("make", "not a model"):
        wanted["make"] = makes[:1]
    elif shape == "two makes":
        wanted["make"] = makes[:2]
    elif shape in ("model", "two models"):
        names = [(make, rng.choice(cars[make])) for make in makes[: 1 + (shape == "two models")]]
        wanted |= {"make": [make for make, _ in names], "model": [model for _, model in names]}
    if shape == "not a make":
        wanted["exclude_make"] = makes[:1]
    if shape == "not a model":
        wanted["exclude_model"] = [rng.choice(cars[makes[0]])]
    if rng.random() < (0.7 if shape in ("no name", "not a make") else 0.25):
        field = rng.choice(("color", "color", "body_type", "exclude_color"))
        wanted[field] = rng.sample(BODIES if field == "body_type" else COLORS, rng.choice((1, 1, 1, 2)))
    if rng.random() < 0.35 or not wanted:
        year, side = rng.randint(2004, 2025), rng.random()
        if side < 0.4:
            wanted["year_min"] = year
        elif side < 0.65:
            wanted["year_max"] = year
        elif side < 0.85:
            wanted |= {"year_min": year, "year_max": year}
        else:
            wanted |= {"year_min": year, "year_max": year + rng.randint(1, 5)}
    if rng.random() < 0.2:
        wanted["mileage_max"] = rng.choice((5000, 10000, 20000, 30000, 45000, 50000, 60000, 80000, 100000, 120000, 150000))
    return FilterQuery(**wanted)


def plain(value):
    return sorted(value) if isinstance(value, list) else value


def same(first, second):
    fields = set(FilterQuery.model_fields) - {"keywords", "make"}
    makes = set(second.make) <= set(first.make) if first.model else set(second.make) == set(first.make)
    return makes and all(plain(getattr(first, field)) == plain(getattr(second, field)) for field in fields)


def write_searches(job):
    filters, style = job
    ask = json.dumps(filters.model_dump(exclude_defaults=True), ensure_ascii=False)
    try:
        written = structured(Messages, WRITE_SEARCH.format(count=3, style=style), ask, temperature=0.9, max_tokens=400).messages
    except LLMError:
        return []
    kept = []
    for message in written:
        try:
            read = with_rules(structured(FilterQuery, FILTER_SYSTEM, message), message)
        except LLMError:
            continue
        if same(filters, read) and not MILES.search(message):
            kept.append({"task": "filters", "message": message, "answer": filters.model_dump(exclude_defaults=True), "style": style})
    return kept


def write_intents(job):
    intent, topic, style = job
    try:
        written = structured(Messages, WRITE_INTENT.format(count=8, topic=topic, style=style), "Write them now.", temperature=1.0, max_tokens=700)
    except LLMError:
        return []
    kept = []
    for message in written.messages:
        try:
            read = structured(IntentClassification, CLASSIFY_SYSTEM, message)
        except LLMError:
            continue
        if read.intent == intent:
            kept.append({"task": "intent", "message": message, "answer": read.model_dump(exclude_none=True), "style": style})
    return kept


def other_task(row):
    if row["task"] == "filters":
        return row | {"task": "intent", "answer": {"intent": "inventory_query"}}
    if row["answer"]["intent"] not in ("inventory_query", "booking_lead"):
        return None
    try:
        read = structured(FilterQuery, FILTER_SYSTEM, row["message"])
    except LLMError:
        return None
    return row | {"task": "filters", "answer": read.model_dump(exclude_defaults=True)}


def for_both_tasks(rows):
    with ThreadPoolExecutor(24) as pool:
        return rows + [row for row in pool.map(other_task, rows) if row]


def grams(text):
    letters = re.sub(r"[\W_]+", " ", text.lower()).strip()
    return {letters[i : i + 4] for i in range(max(1, len(letters) - 3))}


def test_messages():
    queries = [query for group in SETS.values() for _, query, _ in group]
    searches = [message for _, message, _ in [*RETRIEVAL, *HELDOUT]]
    turns = [message for _, _, turns, _ in [*cases(), *held_out()] for message in turns]
    return queries + searches + turns + [message for _, message, _ in INTENT_CASES] + [message for message, _ in INTENTS]


def too_close(message, tests):
    own = grams(message)
    return any(len(own & other) / len(own | other) >= 0.6 for other in tests)


def main(searches, rounds):
    rng, cars = random.Random(7), wanted_cars()
    search_jobs = [(sample_filters(rng, cars), rng.choice(STYLES)) for _ in range(searches)]
    intent_jobs = [(i, t, s) for _ in range(rounds) for i, topics in TOPICS.items() for t in topics for s in STYLES]
    with ThreadPoolExecutor(24) as pool:
        rows = [row for rows in pool.map(write_searches, search_jobs) for row in rows]
        rows += [row for rows in pool.map(write_intents, intent_jobs) for row in rows]
    tests, seen, clean = [grams(message) for message in test_messages()], set(), []
    for row in rows:
        key = (row["task"], " ".join(sorted(grams(row["message"]))))
        if key not in seen and not too_close(row["message"], tests):
            clean.append(row)
        seen.add(key)
    rng.shuffle(clean)
    cut = len(clean) // 20
    OUT.mkdir(parents=True, exist_ok=True)
    for name, part in (("check", for_both_tasks(clean[:cut])), ("train", for_both_tasks(clean[cut:]))):
        rng.shuffle(part)
        (OUT / f"{name}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in part))
    print({"search messages asked": 3 * searches, "intent messages asked": 8 * len(intent_jobs), "read back the same": len(rows),
           "left after removing repeats and test look-alikes": len(clean), "train messages": len(clean) - cut, "check messages": cut})


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
