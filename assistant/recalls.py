import json
import math
import re
from collections import Counter, defaultdict
from functools import lru_cache

import numpy as np

from .config import RECALLS_JSON

MOST_LISTED = 3
K1, B = 1.2, 0.75
CAMPAIGN_URL = "https://www.nhtsa.gov/recalls?nhtsaId={campaign}"
ASKS_RECALLS = re.compile(
    r"\brecall(?:s|ed)?\b|\b(?:known|common|typical|usual) (?:\w+ )?(?:issue|problem|fault|defect)s?\b|"
    r"\b(?:any|what) (?:\w+ )?(?:issues|problems|faults|defects)\b|\bsafety (?:issue|problem|record|notice|defect)s?\b|"
    r"\b(?:is|are)\b[^.?!]*\bsafe\b|\bsafe to (?:drive|buy|own)\b|"
    r"استدعاء|عيوب|مشاكل",
    re.I,
)
ASKING = ("recall know known common typical usual issue problem fault defect safety record notice any what there about tell me "
          "you can show open active do does ever safe drive")
CHECK = (
    "A recall covers only certain cars, so this does not mean that this one is affected or still needs the repair. "
    "Before buying, check its VIN with the official dealer or the UAE Ministry of Economy and Tourism."
)
STOP = set("a an and are as at be been by for from had has have i in is it its my not of on or that the this to was were "
           "when while with which vehicle vehicles car would could there".split())


def words(text):
    return [re.sub(r"(ing|ed|es|e|s)$", "", w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


class BM25:
    def __init__(self, texts):
        docs = [Counter(words(text)) for text in texts]
        self.size = len(docs)
        lengths = np.array([sum(doc.values()) for doc in docs], float)
        self.norm = K1 * (1 - B + B * lengths / lengths.mean())
        self.postings = defaultdict(list)
        for index, doc in enumerate(docs):
            for word, count in doc.items():
                self.postings[word].append((index, count))

    def scores(self, question):
        total = np.zeros(self.size)
        for word in set(words(question)):
            found = self.postings.get(word)
            if found:
                rows, counts = np.array(found).T
                idf = math.log(1 + (self.size - len(rows) + 0.5) / (len(rows) + 0.5))
                total[rows] += idf * counts * (K1 + 1) / (counts + self.norm[rows])
        return total


@lru_cache(maxsize=1)
def book():
    return json.loads(RECALLS_JSON.read_text())


@lru_cache(maxsize=1)
def _index():
    documents = book()["recalls"]
    return list(documents), BM25([f"{r['component']}. {r['defect']} {r['consequence']}" for r in documents.values()])


def recalls_of(listing_id):
    documents = book()["recalls"]
    campaigns = book()["cars"].get(str(listing_id), {}).get("recalls", {})
    return sorted(
        ({"campaign": c, "us_names": names} | documents[c] for c, names in campaigns.items()),
        key=lambda recall: (recall["do_not_drive"] or recall["park_outside"], recall["received"]), reverse=True,
    )


def in_us_records(listing_id):
    return book()["cars"].get(str(listing_id), {}).get("known_in_us", False)


def closest(message, listing, recalls):
    ignored = set(words(f"{ASKING} {listing.make} {listing.model} {listing.year}"))
    asked = " ".join(word for word in words(message) if word not in ignored)
    campaigns, index = _index()
    scores = dict(zip(campaigns, index.scores(asked), strict=True))
    found = [recall for recall in recalls if scores[recall["campaign"]] > 0]
    return sorted(found, key=lambda recall: -scores[recall["campaign"]])


def quoted(recall):
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", recall["defect"])
    fault = " ".join(s for s in sentences if not re.search(r"\b(?:is|are) recalling\b", s, re.I))
    return f"{fault or recall['defect']} {recall['consequence']}".strip()


def _line(recall):
    part = recall["component"].split(":")[0].capitalize()
    link = f"[{recall['campaign']}]({CAMPAIGN_URL.format(campaign=recall['campaign'])})"
    urgent = "**Owners were told not to drive it until repaired.** " if recall["do_not_drive"] else ""
    urgent = urgent or ("**Owners were told to park it outside until repaired.** " if recall["park_outside"] else "")
    return f"- **{part}** ({recall['received'][:4]}, {link}): {urgent}{quoted(recall)}"


def overview(cars):
    lines = []
    for listing, car in cars:
        count = len(recalls_of(listing.listing_id))
        known = f"{count or 'no'} recall{'' if count == 1 else 's'} found" if in_us_records(listing.listing_id) else "not in them"
        lines.append(f"- **{car}**: {known}")
    return "\n".join(["Here is what US safety records show for each, as sold there:", "", *lines, "",
                      "Ask about one of them for the details. " + CHECK])


def answer(message, listing, car):
    recalls = recalls_of(listing.listing_id)
    if not in_us_records(listing.listing_id):
        return (f"The {car} is not in the US safety records I can search, so I can't tell you whether it has recalls. "
                "The official dealer or the UAE Ministry of Economy and Tourism can check its VIN.")
    if not recalls:
        return (f"I found no recall for the {car} in the US safety records. They can list a car under another name and "
                "leave out cars sold only in the Gulf, so check its VIN with the official dealer before buying.")
    matched = closest(message, listing, recalls)
    shown = (matched or recalls)[:MOST_LISTED] if len(recalls) > MOST_LISTED else recalls
    count = f"{len(recalls)} recall{'s' if len(recalls) > 1 else ''}"
    if len(recalls) <= MOST_LISTED:
        opening = f"US safety records list {count} for the {car}, as sold there:"
    elif matched:
        opening = f"US safety records list {count} for the {car}, as sold there. The closest to your question:"
    else:
        opening = f"US safety records list {count} for the {car}, as sold there. The most urgent and recent:"
    return "\n".join([opening, "", *map(_line, shown), "", CHECK])
