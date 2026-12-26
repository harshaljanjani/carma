import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from pydantic import BaseModel

from assistant.data import all_listings
from assistant.llm import structured
from eval.eval_search import GOLD
from experiments.manifest import save
from experiments.price.bench import errors, lookup, trees
from experiments.price.features import encode, known_values, rows

ASK = (
    "You estimate asking prices of used cars on US dealer websites in October 2026. Reply with your best single "
    "estimate in US dollars for the car described, as JSON on one line.\n"
    "Example: 2016 honda civic lx, 88,000 miles -> {\"price_usd\":13500}"
)
DIRHAMS_PER_DOLLAR = 3.6725
KM_PER_MILE = 1.609


class Estimate(BaseModel):
    price_usd: int


def ask(car):
    return np.log(max(structured(Estimate, ASK, car, max_tokens=40).price_usd, 1))


def describe(row):
    parts = [f"{row.year} {row.trim}", f"{row.miles:,} miles", row.fuel, row.drivetrain, row.body_type]
    return ", ".join(part for part in parts if isinstance(part, str)) + (", certified pre-owned" if row.certified else "")


def dubai(train, known, model):
    cars = [(x, GOLD[x.listing_id]["price_aed"]) for x in all_listings() if GOLD[x.listing_id]["price_aed"]]
    results = []
    for car, dirhams in cars:
        miles = car.mileage_km / KM_PER_MILE if car.mileage_km else np.nan
        row = train.iloc[[0]].copy()
        row["make"], row["model"] = car.make, f"{car.make} {car.model}"
        row["trim"], row["year"], row["miles"] = f"{car.make} {car.model} {car.trim}", car.year, miles
        row["body_type"], row["fuel"], row["drivetrain"], row["certified"] = car.body_type, None, None, 0
        results.append({
            "car": f"{car.year} {car.make} {car.model}", "known_model": row.model.iloc[0] in known["model"],
            "asking_aed": dirhams, "us_estimate_aed": round(float(np.exp(model.predict(encode(row, known))[0])) * DIRHAMS_PER_DOLLAR),
        })
    return results


if __name__ == "__main__":
    name, model_name = sys.argv[1], sys.argv[2]
    table = rows()
    train = table[table.part == "train"].reset_index(drop=True)
    sample = table[table.part == "test"].sample(400, random_state=0).reset_index(drop=True)
    known = known_values(train)
    with ThreadPoolExecutor(8) as pool:
        guesses = np.array(list(pool.map(ask, [describe(row) for row in sample.itertuples()])))
    model = trees(train, known, objective="l1")
    results = {
        "asking the language model": errors(sample.price, guesses),
        "median of similar cars": errors(sample.price, lookup(train, sample)),
        "gradient-boosted trees": errors(sample.price, model.predict(encode(sample, known))),
        "dubai": dubai(train, known, model),
    }
    print(json.dumps(results, indent=1))
    save(f"price-{name}", {"model": model_name, "cars": len(sample)}, results, ["lightgbm", "openai"])
