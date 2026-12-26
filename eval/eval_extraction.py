import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd

from assistant.config import CLEANED_CSV
from assistant.enrich import _llm_enrich, _regex_enrich, read_enriched
from experiments.manifest import save

GOLD = Path(__file__).resolve().parent / "gold" / "listings.json"
UNUSED_GOLD = GOLD.with_name("unused_listings.json")
RAW_CSV = CLEANED_CSV.with_name("raw_dataset.csv")
FIELDS = ("color", "mileage_km", "price_aed")


def score(extracted, gold, field):
    right = wrong = invented = missed = 0
    errors = []
    for listing_id, truth in gold.items():
        want, got = truth[field], extracted[listing_id].get(field)
        if got is None and want is None:
            continue
        if got == want:
            right += 1
            continue
        errors.append({"listing_id": listing_id, "expected": want, "got": got})
        if got is None:
            missed += 1
        elif want is None:
            invented += 1
        else:
            wrong += 1
    shown = right + wrong + invented
    stated = right + wrong + missed
    return {
        "field": field, "right": right, "wrong": wrong, "invented": invented, "missed": missed,
        "precision": round(right / shown, 3) if shown else None, "recall": round(right / stated, 3), "errors": errors,
    }


def extract(rows, with_model):
    if not with_model:
        return {int(r["Listing_ID"]): _regex_enrich(r).model_dump() for r in rows}, {"regex": len(rows)}
    with ThreadPoolExecutor(8) as pool:
        items = list(pool.map(_llm_enrich, rows))
    sources = {}
    for _, source in items:
        sources[source] = sources.get(source, 0) + 1
    return {item.listing_id: item.model_dump() for item, _ in items}, sources


if __name__ == "__main__":
    unused = "unused" in sys.argv
    if unused:
        gold = {row["row"]: row for row in json.loads(UNUSED_GOLD.read_text())["listings"]}
        table = pd.read_csv(RAW_CSV).fillna("").rename_axis("Listing_ID").reset_index()
        rows = [row for _, row in table.iterrows() if row["Listing_ID"] in gold]
    else:
        gold = {row["listing_id"]: row for row in json.loads(GOLD.read_text())["listings"]}
        rows = [row for _, row in pd.read_csv(CLEANED_CSV).iterrows()]
    results = []
    for method in ("rules", "model") if unused else ("rules", "model", "shipped catalog"):
        if method == "shipped catalog":
            extracted, sources = {int(k): v for k, v in read_enriched().items()}, {}
        else:
            extracted, sources = extract(rows, method == "model")
        print(method, sources)
        for field in FIELDS:
            result = {"method": method, **score(extracted, gold, field)}
            results.append(result)
            print("  ", {k: v for k, v in result.items() if k not in ("errors", "method")})
            print("     ", [(e["listing_id"], e["expected"], e["got"]) for e in result["errors"]])
    files = [UNUSED_GOLD, RAW_CSV] if unused else [GOLD, CLEANED_CSV]
    name = "extraction-unused" if unused else "extraction"
    print(save(name, {"model": sys.argv[1] if len(sys.argv) > 1 else None}, results, ["openai"], files))
