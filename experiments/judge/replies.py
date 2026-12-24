import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor

from assistant.agent import PERSONA, _listing_facts, _prompt
from assistant.data import all_listings
from assistant.grounding import checked
from assistant.llm import complete
from assistant.memory import Session
from experiments.judge.bench import judge
from experiments.manifest import ROOT, save

QUESTIONS = [
    "has it been in an accident, and how many owners has it had?",
    "what's the warranty and service history like?",
    "why should i buy this one? sell it to me",
]
NEW_QUESTIONS = [
    "is this a reliable car?",
    "is it worth the money, and is it expensive to keep?",
    "convince me, what makes this one special?",
    "any reason not to buy it?",
]
WORK = ROOT / "runs" / "judge"


def questions(fresh):
    first = random.Random(11).sample(all_listings(), 60)
    if not fresh:
        return [(listing, QUESTIONS[i % len(QUESTIONS)]) for i, listing in enumerate(first)]
    used = {listing.listing_id for listing in first}
    unused = [listing for listing in all_listings() if listing.listing_id not in used]
    return [(listing, NEW_QUESTIONS[i % len(NEW_QUESTIONS)]) for i, listing in enumerate(unused)]


def write_replies(name, workers, fresh=False):
    asked = questions(fresh)

    def answer(pair):
        listing, question = pair
        facts = _listing_facts(listing)
        context = "The user is asking about this specific car.\n" + facts
        reply = complete(PERSONA, _prompt(Session("judge", "judge"), question, context))
        kept = "".join(sentence for sentence, problem in checked([reply], f"{context}\n{question}") if not problem)
        return {"listing_id": listing.listing_id, "question": question, "facts": facts, "reply": reply, "kept": kept}

    with ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(answer, asked))
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / f"{name}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))


def score(name, model):
    rows = json.loads((WORK / f"{name}.json").read_text())
    with ThreadPoolExecutor(8) as pool:
        for row, found in zip(rows, pool.map(lambda r: judge(r["reply"], r["facts"]), rows), strict=True):
            row["flagged"] = found
    flagged = [row for row in rows if row["flagged"]]
    print(f"{name}: {len(flagged)}/{len(rows)} replies flagged, guard changed {sum(r['reply'] != r['kept'] for r in rows)}")
    for row in flagged:
        print(f"\n#{row['listing_id']} {row['question']}\n  FACTS {row['facts']}\n  REPLY {row['reply']}\n  SAID {row['flagged']}")
    save(f"replies-{name}", {"model": model, "checked_by_a_person": False}, rows, ["openai"])


if __name__ == "__main__":
    if sys.argv[1] == "write":
        write_replies(sys.argv[2], int(sys.argv[3]), fresh="fresh" in sys.argv)
    else:
        score(sys.argv[2], sys.argv[3])
