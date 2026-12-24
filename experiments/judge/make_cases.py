import json
import random
import re

from assistant.agent import PERSONA, _listing_facts, _prompt
from assistant.data import all_listings
from assistant.llm import complete
from assistant.memory import Session
from experiments.manifest import ROOT

CASES = ROOT / "experiments" / "judge" / "cases.json"
COLORS = ["black", "white", "silver", "gray", "red", "blue", "green"]
FALSE_CLAIMS = [
    "It has had only one owner from new.", "It has never been in an accident.", "It comes with a two-year warranty.",
    "It has a full agency service history.", "It is fitted with a panoramic sunroof.",
]
CLAIM_WORDS = {
    0: r"owner|hand", 1: r"accident|clean title", 2: r"warrant", 3: r"service|agency", 4: r"sunroof|panoram|roof",
}


SUBTLE = {
    "engine": (r"\b(\d\.\d)(?=\s?L\b)", lambda m: f"{float(m.group(1)) + 0.5:.1f}"),
    "spec": (r"\bGCC\b", lambda m: "American"),
    "import": (r"\b(Japanese|Korean|Japan)\b", lambda m: "GCC"),
    "interior": (r"\b(black|beige|tan|red)( leather)? interior\b", lambda m: f"{m.group(1)} exterior"),
    "equipment": (r"\bpanoram\w+ (?:sun)?roof\b", lambda m: "soft top"),
    "gearbox": (r"\bautomatic\b", lambda m: "manual"),
    "ownership": (r"\b(second owner|single[- ]owner\w*|single[- ]hand|one previous owner)\b", lambda m: "third owner"),
}


def plant_subtly(reply, used):
    options = {kind: re.sub(pattern, change, reply, flags=re.I) for kind, (pattern, change) in SUBTLE.items()}
    changed = {kind: text for kind, text in options.items() if text != reply}
    if not changed:
        return None, None
    kind = min(changed, key=lambda name: used.get(name, 0))
    used[kind] = used.get(kind, 0) + 1
    return kind, changed[kind]


def change_number(reply, value, replacement):
    for text in (f"{value:,}", str(value)):
        if re.search(rf"(?<![\d,]){re.escape(text)}(?![\d,])", reply):
            changed = f"{replacement:,}" if "," in text else str(replacement)
            return re.sub(rf"(?<![\d,]){re.escape(text)}(?![\d,])", changed, reply)
    return None


def plant(listing, facts, reply, rng):
    options = {"year": change_number(reply, listing.year, listing.year + rng.choice([-2, -1, 1, 2]))}
    if listing.mileage_km:
        options["mileage"] = change_number(reply, listing.mileage_km, listing.mileage_km + rng.choice([7000, 20000]))
    if listing.price_aed:
        options["price"] = change_number(reply, listing.price_aed, int(listing.price_aed * 0.8))
    else:
        options["price"] = f"{reply} The asking price is {rng.randrange(40, 200) * 1000:,} AED."
    if listing.color and re.search(rf"\b{listing.color}\b", reply, re.I):
        other = rng.choice([c for c in COLORS if c != listing.color])
        options["color"] = re.sub(rf"\b{listing.color}\b", other, reply, flags=re.I)
    unsupported = [i for i, words in CLAIM_WORDS.items() if not re.search(words, facts, re.I)]
    if unsupported:
        options["feature"] = f"{reply} {FALSE_CLAIMS[rng.choice(unsupported)]}"
    return {kind: text for kind, text in options.items() if text}


if __name__ == "__main__":
    rng = random.Random(7)
    used = dict.fromkeys(["year", "mileage", "price", "color", "feature"], 0)
    cases = []
    for listing in rng.sample(all_listings(), 50):
        facts = _listing_facts(listing)
        context = "The user is asking about this specific car.\n" + facts
        question = f"tell me about the {listing.year} {listing.make} {listing.model}"
        reply = complete(PERSONA, _prompt(Session("judge", "judge"), question, context))
        options = plant(listing, facts, reply, rng)
        kind = min(options, key=lambda name: used[name])
        used[kind] += 1
        cases.append({"listing_id": listing.listing_id, "facts": facts, "question": question, "reply": reply,
                      "planted": options[kind], "kind": kind})
    CASES.write_text(json.dumps(cases, indent=2, ensure_ascii=False) + "\n")
    print(used)
