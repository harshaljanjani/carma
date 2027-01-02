import json
import sys
from pathlib import Path
from typing import List, Literal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import Field, create_model

from assistant.agent import FILTER_SYSTEM, _extract_filter
from assistant.data import all_listings
from assistant.llm import structured
from assistant.memory import Session
from assistant.query import known_makes, known_models, parse_query, with_rules
from assistant.retrieval import search
from assistant.schemas import FilterQuery
from experiments.manifest import save

GOLD_FILE = Path(__file__).resolve().parent / "gold" / "listings.json"
PHOTOS = json.loads((Path(__file__).resolve().parent.parent / "experiments" / "photos" / "labels.json").read_text())["photos"]
GOLD = {row["listing_id"]: row for row in json.loads(GOLD_FILE.read_text())["listings"]}


COLORS = {
    "black", "white", "silver", "gray", "red", "blue", "green", "yellow", "gold", "orange", "brown", "beige",
    "bronze", "burgundy", "purple",
}


def stock_query():
    make = List[Literal[(*sorted(known_makes()), "not stocked")]]
    model = List[Literal[(*sorted(known_models()), "not stocked")]]
    color = List[Literal[tuple(sorted(COLORS))]]
    empty = Field(default_factory=list)
    return create_model(
        "StockQuery", __base__=FilterQuery, make=(make, empty), model=(model, empty), color=(color, empty),
        exclude_make=(make, empty), exclude_model=(model, empty), exclude_color=(color, empty),
    )


def fixed_names(session, query):
    return with_rules(structured(stock_query(), FILTER_SYSTEM, query), query)


def color(listing):
    written = GOLD[listing.listing_id]["color"]
    if written:
        return written
    seen = PHOTOS[str(listing.listing_id)]["color"]
    return listing.color if listing.color in seen else next(iter(seen), None)


def driven(listing, low, high):
    km = GOLD[listing.listing_id]["mileage_km"]
    return km is not None and low <= km <= high


CASES = [
    ("plain", "red cars", lambda x: color(x) == "red"),
    ("plain", "white mercedes", lambda x: x.make == "mercedes-benz" and color(x) == "white"),
    ("plain", "got anything in silver?", lambda x: color(x) == "silver"),
    ("plain", "mercades c class", lambda x: x.make == "mercedes-benz" and x.model == "c-class"),
    ("plain", "any pajero", lambda x: "pajero" in x.model),
    ("either", "mercedes or bmw under 60k km", lambda x: x.make in ("mercedes-benz", "bmw") and driven(x, 0, 60000)),
    ("either", "a toyota, a lexus or an infiniti", lambda x: x.make in ("toyota", "lexus", "infiniti")),
    ("either", "something gold or yellow", lambda x: color(x) in ("gold", "yellow")),
    ("exclude", "nothing german please, just a nissan", lambda x: x.make == "nissan"),
    ("exclude", "a 2014 car that is neither a mini nor a ford", lambda x: x.make not in ("mini", "ford") and x.year == 2014),
    ("exclude", "older than 2010 but not a mitsubishi", lambda x: x.year < 2010 and x.make != "mitsubishi"),
    ("exclude", "a rolls royce except the dawn", lambda x: x.make == "rolls-royce" and x.model != "dawn"),
    ("mileage", "brand new with zero km", lambda x: driven(x, 0, 0)),
    ("mileage", "bentley with less than 60 thousand kilometers", lambda x: x.make == "bentley" and driven(x, 0, 60000)),
    ("mileage", "driven no more than 5,000 km", lambda x: driven(x, 0, 5000)),
    ("typo", "toyta", lambda x: x.make == "toyota"),
    ("typo", "lamborgini or ferarri", lambda x: x.make in ("lamborghini", "ferrari")),
    ("typo", "wite pajero", lambda x: "pajero" in x.model and color(x) == "white"),
    ("arabic", "سيارة بيضاء", lambda x: color(x) == "white"),
    ("arabic", "تويوتا", lambda x: x.make == "toyota"),
    ("arabic", "مرسيدس بعد 2020", lambda x: x.make == "mercedes-benz" and x.year > 2020),
    ("arabic", "نيسان أو مازدا", lambda x: x.make in ("nissan", "mazda")),
    ("arabic", "أريد بنتلي أقدم من 2010", lambda x: x.make == "bentley" and x.year < 2010),
    ("arabic", "باجيرو بيضاء", lambda x: "pajero" in x.model and color(x) == "white"),
]


HELD_OUT = [
    ("plain", "what volvos do you have", lambda x: x.make == "volvo"),
    ("plain", "blue ones only", lambda x: color(x) == "blue"),
    ("plain", "a countryman please", lambda x: x.model == "countryman"),
    ("plain", "range rover sport", lambda x: x.model == "range rover sport"),
    ("plain", "got a black rolls", lambda x: x.make == "rolls-royce" and color(x) == "black"),
    ("either", "a wraith or a ghost", lambda x: x.model in ("wraith", "ghost")),
    ("either", "jaguar or maserati from before 2018", lambda x: x.make in ("jaguar", "maserati") and x.year < 2018),
    ("either", "white or silver, 2020 or newer", lambda x: color(x) in ("white", "silver") and x.year >= 2020),
    ("exclude", "a nissan, not the altima", lambda x: x.make == "nissan" and x.model != "altima"),
    ("exclude", "2022 cars excluding bmw and lincoln", lambda x: x.year == 2022 and x.make not in ("bmw", "lincoln")),
    ("exclude", "a silver car that isn't a mercedes", lambda x: color(x) == "silver" and x.make != "mercedes-benz"),
    ("mileage", "over 150,000 km is fine, show those", lambda x: driven(x, 150000, 10**7)),
    ("mileage", "maximum 12k km and at least a 2020", lambda x: driven(x, 0, 12000) and x.year >= 2020),
    ("mileage", "toyota that did under fifty thousand km", lambda x: x.make == "toyota" and driven(x, 0, 50000)),
    ("typo", "bently contenental", lambda x: x.make == "bentley" and x.model == "continental"),
    ("typo", "hundai or kea", lambda x: x.make in ("hyundai", "kia")),
    ("typo", "mitsubushi bajero", lambda x: "pajero" in x.model),
    ("arabic", "فورد اكسبلورر", lambda x: x.make == "ford" and x.model == "explorer"),
    ("arabic", "سيارة فضية", lambda x: color(x) == "silver"),
    ("arabic", "رولز رويس أقل من 30000 كم", lambda x: x.make == "rolls-royce" and driven(x, 0, 30000)),
    ("arabic", "أي سيارة موديل 2021", lambda x: x.year == 2021),
    ("arabic", "لكزس أو إنفينيتي", lambda x: x.make in ("lexus", "infiniti")),
    ("arabic", "مرسيدس لكن ليس اسود", lambda x: x.make == "mercedes-benz" and color(x) != "black"),
    ("arabic", "لاند روفر بين 2016 و 2018", lambda x: x.make == "land rover" and 2016 <= x.year <= 2018),
]


FRESH = [
    ("plain", "can i see the levante", lambda x: x.model == "levante"),
    ("plain", "flying spur", lambda x: x.model == "flying spur"),
    ("plain", "which cars are gray", lambda x: color(x) == "gray"),
    ("plain", "do you stock any tesla", lambda x: False),
    ("plain", "e class from 2003 or 2004", lambda x: x.model == "e-class" and x.year in (2003, 2004)),
    ("either", "a cayenne or a wrangler", lambda x: x.model in ("cayenne", "wrangler")),
    ("either", "volkswagen or volvo or opel", lambda x: x.make in ("volkswagen", "volvo", "opel")),
    ("either", "subaru or peugeot", lambda x: x.make == "peugeot"),
    ("exclude", "a bentley that is not a continental", lambda x: x.make == "bentley" and x.model != "continental"),
    ("exclude", "2018 models, no mini and no bmw", lambda x: x.year == 2018 and x.make not in ("mini", "bmw")),
    ("exclude", "white car, anything except mitsubishi", lambda x: color(x) == "white" and x.make != "mitsubishi"),
    ("mileage", "a 2022 with under 30,000 km", lambda x: x.year == 2022 and driven(x, 0, 30000)),
    ("mileage", "less than 1000 km on the clock", lambda x: driven(x, 0, 1000)),
    ("mileage", "rolls royce below 45000 km since 2018", lambda x: x.make == "rolls-royce" and x.year >= 2018 and driven(x, 0, 45000)),
    ("typo", "porshe cayene", lambda x: x.model == "cayenne"),
    ("typo", "mazarati", lambda x: x.make == "maserati"),
    ("typo", "chevrolay camero", lambda x: x.model == "camaro"),
    ("typo", "red mitsibushi", lambda x: x.make == "mitsubishi" and color(x) == "red"),
    ("arabic", "كيا سبورتاج", lambda x: x.model == "sportage"),
    ("arabic", "سيارة حمراء", lambda x: color(x) == "red"),
    ("arabic", "بورش أو جيب", lambda x: x.make in ("porsche", "jeep")),
    ("arabic", "هل عندكم هوندا", lambda x: False),
    ("arabic", "نيسان قبل 2020", lambda x: x.make == "nissan" and x.year < 2020),
    ("arabic", "تويوتا كامري", lambda x: x.model == "camry"),
]
SETS = {"tuning": CASES, "held-out": HELD_OUT, "fresh": FRESH}


def run(extract, cases):
    rows = []
    for kind, query, wanted in cases:
        want = {x.listing_id for x in all_listings() if wanted(x)}
        session = Session("eval", "eval")
        got = {x.listing_id for x in search(extract(session, query), limit=200)}
        rows.append({
            "kind": kind, "query": query, "wanted": len(want), "returned": len(got),
            "precision": round(len(got & want) / len(got), 3) if got else None,
            "recall": round(len(got & want) / len(want), 3) if want else None, "exact": got == want, "used_rules": session.degraded,
            "misled": bool(got) and not got & want,
        })
    return rows


if __name__ == "__main__":
    name, which = sys.argv[1], sys.argv[2].split(",")
    model = sys.argv[3] if len(sys.argv) > 3 else None
    extract = fixed_names if name.endswith("fixed-names") else _extract_filter
    results = {}
    for cases in which:
        rows = run(extract if model else lambda session, query: parse_query(query), SETS[cases])
        results[cases] = rows
        for row in rows:
            if not row["exact"]:
                print("  FAIL", cases, row["query"], row["wanted"], row["returned"])
        print(f"{name} {cases}: {sum(r['exact'] for r in rows)}/{len(rows)} exact, {sum(r['used_rules'] for r in rows)} on rules, "
              f"{sum(r['misled'] for r in rows)} showed only wrong cars")
    print(save(f"search-{name}", {"model": model, "sets": which}, results, ["openai"], [GOLD_FILE]))
