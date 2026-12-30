import json
import sys

import pandas as pd

from assistant.data import vetted_summary
from assistant.enrich import _llm_enrich, read_enriched
from eval.eval_extraction import RAW_CSV, UNUSED_GOLD
from experiments.manifest import save

if __name__ == "__main__":
    shown = [(row, read_enriched()[str(row["Listing_ID"])]) for _, row in pd.read_csv(RAW_CSV.with_name("cleaned_dataset.csv")).iterrows()]
    table = pd.read_csv(RAW_CSV).fillna("").rename_axis("Listing_ID").reset_index()
    unseen = {row["row"] for row in json.loads(UNUSED_GOLD.read_text())["listings"]}
    fresh = [(row, _llm_enrich(row)[0].model_dump()) for _, row in table.iterrows() if row["Listing_ID"] in unseen]
    results = {}
    for name, pairs in (("shown in the app", shown), ("never seen", fresh)):
        kept, dropped = 0, []
        for row, facts in pairs:
            text, lost = vetted_summary(row, facts)
            kept += len(text.split(", ")) if text else 0
            dropped += lost
        results[name] = {"listings": len(pairs), "phrases_kept": kept, "phrases_dropped": len(dropped), "dropped": dropped}
        print(name, len(pairs), "listings, kept", kept, "dropped", len(dropped))
        print("  ", dropped[:60])
    print(save("security-filter-cost", {"model": sys.argv[1]}, results, ["openai"], [UNUSED_GOLD]))
