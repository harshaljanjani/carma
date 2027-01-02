import json
import sys
from pathlib import Path

from assistant.config import PHOTOS_JSON
from assistant.data import all_listings, car_name
from assistant.enrich import read_enriched
from assistant.retrieval import search
from assistant.schemas import FilterQuery
from eval.eval_search import color
from experiments.manifest import save

LABELS = Path(__file__).with_name("labels.json")
SEARCHED = ("white", "black", "gray", "silver", "blue", "red")


def searches(written):
    rows = []
    for name in SEARCHED:
        stated = {car.listing_id for car in all_listings() if written[str(car.listing_id)].get("color") == name}
        wanted = {car.listing_id for car in all_listings() if color(car) == name}
        found = {car.listing_id for car in search(FilterQuery(color=[name]), limit=200)}
        rows.append({"color": name, "cars": len(wanted), "found_before": len(stated & wanted), "wrong_before": len(stated - wanted),
                     "found_after": len(found & wanted), "wrong_after": len(found - wanted)})
    return rows


def main(name, model):
    labels, found, written = json.loads(LABELS.read_text())["photos"], json.loads(PHOTOS_JSON.read_text()), read_enriched()
    rows, summary = [], {}
    for field in ("color", "body_type"):
        counts = dict.fromkeys(("written", "filled", "right", "wrong", "left empty", "not labelled"), 0)
        for car in all_listings():
            number = str(car.listing_id)
            if written[number].get(field):
                counts["written"] += 1
                continue
            answer, label = found[number].get(field), labels.get(number, {}).get(field)
            counts["filled"] += bool(answer)
            outcome = "left empty" if not answer else "not labelled" if label is None else "right" if answer in label else "wrong"
            counts[outcome] += 1
            rows.append({"car": f"{number}: {car_name(number)}", "field": field, "answer": answer, "label": label, "outcome": outcome})
        summary[field] = counts
        print(field, counts, [row for row in rows if row["field"] == field and row["outcome"] == "wrong"])
    asked = searches(written)
    print(asked, {key: sum(row[key] for row in asked) for key in asked[0] if key != "color"})
    config = {"model": model, "labels_checked_by_a_person": False}
    print(save(f"photos-{name}", config, {"summary": summary, "searches": asked, "rows": rows}, [], [LABELS, PHOTOS_JSON]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
