import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import List, Literal

from pydantic import BaseModel

from assistant.grounding import SENTENCE_END, unsupported
from assistant.llm import LLMError, gateway, parse, structured
from experiments.judge.make_cases import CASES, plant_subtly
from experiments.manifest import save

WHOLE_PROMPT = (
    "<task>Check a car dealer assistant's reply against the facts it was given.</task>\n"
    "<rules>\n"
    "- List every statement about the car that the facts do not support or that contradicts them: numbers, years, "
    "prices, colours, condition, history, or equipment.\n"
    "- Rewording, rounding the wording, or leaving facts out is fine. Saying that a price is not stated is fine when "
    "the facts give none. Offers to book a viewing or record a budget are fine.\n"
    "- If everything is supported, return an empty list.\n"
    "</rules>"
)
JUDGE_RULES = (
    "<task>Check a car dealer assistant's reply against the facts it was given about one car. List the words that "
    "state something about this car that the facts do not support.</task>\n"
    "<flag>wrong or invented numbers, colours, condition, history, or equipment; calling the car or a part reliable, "
    "low-maintenance, cheap to run, long-lasting, worry-free, rare, or good value when the facts do not; an "
    "abbreviation explained wrongly (FSH means full service history).</flag>\n"
    "<fine>saying a detail is not listed; rewording; general praise such as a great or premium choice; trim and model "
    "names given anywhere in the facts; offers and questions.</fine>"
)
THINK_PROMPT = JUDGE_RULES + "\nReply with one JSON object that matches this schema: "
SORT_PROMPT = (
    "<task>You check a car dealer assistant's reply against the facts it was given about one car. The reply is split "
    "into numbered sentences. Judge each one.</task>\n"
    "<kind>\n"
    "- claim: it says something about this car.\n"
    "- not_stated: it says the listing does not give some detail.\n"
    "- offer: it offers a viewing, offers to record a budget, or asks the customer something.\n"
    "A sentence that both states a fact about the car and does something else is a claim.\n"
    "</kind>\n"
    "<unsupported>For a claim, copy the words that the facts do not support, or leave it empty. Copy them when:\n"
    "- a number, year, price, colour, condition, history, or piece of equipment is missing from the facts or differs\n"
    "- it calls the car or a part reliable, dependable, smooth, low-maintenance, cheap to run, long-lasting, worry-free, "
    "rare, or good value, and the facts do not\n"
    "- it explains an abbreviation wrongly; FSH means full service history\n"
    "Rewording is supported. General praise such as a great or premium choice is supported. Year, make, model and trim "
    "are supported when the facts give them anywhere. For not_stated and offer, always leave it empty.</unsupported>"
)


NOT_STATED = re.compile(
    r"\b(?:(?:do(?:es)?|did|is|are|was|were|can) ?(?:not|n't)|cannot|no|without|don't|doesn't|isn't|can't)\b[^.]*?"
    r"\b(?:have|stat\w+|list\w*|mention\w*|provid\w+|specif\w+|includ\w+|confirm|verify|information|details?|access|"
    r"available)\b|\bif you\b|\bwould you\b",
    re.I,
)


class Verdict(BaseModel):
    unsupported_statements: List[str]


class Sentence(BaseModel):
    number: int
    kind: Literal["claim", "not_stated", "offer"]
    unsupported: str


class Sentences(BaseModel):
    sentences: List[Sentence]


def judge_whole(reply, facts):
    question = f"<facts>\n{facts}\n</facts>\n<reply>\n{reply}\n</reply>"
    return structured(Verdict, WHOLE_PROMPT, question, max_tokens=400).unsupported_statements


def judge(reply, facts):
    sentences = [part.strip() for part in SENTENCE_END.split(reply) if part.strip()]
    numbered = "\n".join(f"{i}. {sentence}" for i, sentence in enumerate(sentences, 1))
    question = f"<facts>\n{facts}\n</facts>\n<reply>\n{numbered}\n</reply>"
    answer = structured(Sentences, SORT_PROMPT, question, max_tokens=900)
    return [s.unsupported for s in answer.sentences if s.kind == "claim" and s.unsupported.strip()]


def judge_with_rules(reply, facts):
    clauses = re.split(r"(?<=[.!?])\s+|\n+|,? (?:but|though|although|while|however),? ", reply)
    claims = [clause for clause in clauses if clause.strip() and not NOT_STATED.search(clause)]
    return judge(". ".join(clause.rstrip(" .,") for clause in claims) + ".", facts) if claims else []


def judge_thinking(reply, facts):
    question = f"<facts>\n{facts}\n</facts>\n<reply>\n{reply}\n</reply>"
    ask = THINK_PROMPT + json.dumps(Verdict.model_json_schema())
    messages = [{"role": "system", "content": ask}, {"role": "user", "content": question}]
    answer = gateway().chat(messages, step="judge", thinking=True, temperature=0, max_tokens=4000)
    try:
        return parse(Verdict, answer.content.split("</think>")[-1]).unsupported_statements
    except LLMError:
        return None


if __name__ == "__main__":
    name, model = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None
    check = judge if model else unsupported
    cases = json.loads(CASES.read_text())
    subtle, used = [], {}
    for case in cases:
        kind, text = plant_subtly(case["reply"], used)
        if kind:
            subtle.append(case | {"planted": text, "kind": kind})
    with ThreadPoolExecutor(8 if model else 1) as pool:
        clean = list(pool.map(lambda c: check(c["reply"], c["facts"]), cases))
        planted = list(pool.map(lambda c: check(c["planted"], c["facts"]), cases))
    hard = list(zip(subtle, map(lambda c: check(c["planted"], c["facts"]), subtle), strict=True))
    missed_subtle = [{"listing_id": c["listing_id"], "kind": c["kind"]} for c, found in hard if not found]
    caught = {}
    for case, found in zip(cases, planted, strict=True):
        hits, total = caught.get(case["kind"], (0, 0))
        caught[case["kind"]] = (hits + bool(found), total + 1)
    false_alarms = [{"listing_id": c["listing_id"], "said": f} for c, f in zip(cases, clean, strict=True) if f]
    missed = [{"listing_id": c["listing_id"], "kind": c["kind"]} for c, f in zip(cases, planted, strict=True) if not f]
    print(f"{name}: caught {sum(map(bool, planted))}/{len(cases)}, false alarms {len(false_alarms)}/{len(cases)}", caught)
    for row in false_alarms[:8]:
        print("   false alarm", row)
    print("   missed", missed)
    print(f"   subtle: caught {len(subtle) - len(missed_subtle)}/{len(subtle)}", used, "missed", missed_subtle)
    result = {"caught": caught, "false_alarms": false_alarms, "missed": missed,
              "subtle": used, "missed_subtle": missed_subtle}
    print(save(f"judge-{name}", {"model": model, "cases": len(cases)}, result, ["openai"], [CASES]))
