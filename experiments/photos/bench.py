import json
import sys
from pathlib import Path

from assistant.config import PHOTOS_JSON
from assistant.data import all_listings, car_name
from assistant.enrich import read_enriched
from experiments.manifest import save

LABELS = Path(__file__).with_name("labels.json")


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
    config = {"model": model, "labels_checked_by_a_person": False}
    print(save(f"photos-{name}", config, {"summary": summary, "rows": rows}, [], [LABELS, PHOTOS_JSON]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
