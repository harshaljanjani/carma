import json
import re
from collections import defaultdict
from pathlib import Path

import duckdb
import pandas as pd

from pipelines.nhtsa import recalls

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "recalls.json"
US_NAMES = {
    ("bentley", "continental"): r"continental.*",
    ("bentley", "flying spur"): r".*flying spur.*",
    ("bmw", "3-series"): r"3\d\d.*|m340.*",
    ("lexus", "lx-series"): r"lx.*",
    ("mazda", "3"): r"mazda3",
    ("mclaren", "675lt"): r"675 longtail",
    ("mercedes-benz", "c-class"): r"(amg )?c ?\d.*",
    ("mercedes-benz", "e-class"): r"(amg )?e ?\d.*",
    ("mercedes-benz", "g-class"): r"(amg )?g ?\d.*",
    ("mercedes-benz", "g-class brabus"): r"(amg )?g ?\d.*",
    ("mercedes-benz", "glc coupe"): r"(amg )?glc ?\d.*",
    ("mercedes-benz", "glk-class"): r"glk.*",
    ("mercedes-benz", "gls-class"): r"(amg |maybach )?gls.*",
    ("mercedes-benz", "s-class"): r"(amg |maybach )?s ?\d.*",
    ("mini", "cooper"): r"cooper.*",
    ("toyota", "rav 4"): r"rav4",
}


def tidy(text):
    return re.sub(r"\s+", " ", text or "").strip()


def matching(conn, make, model, year):
    pattern = US_NAMES.get((make, model), re.escape(model))
    return conn.execute(
        "SELECT * FROM recalls WHERE make = ? AND year = ? AND regexp_full_match(trim(model), ?) ORDER BY campaign",
        [make, year, pattern],
    ).df()


def build(conn):
    cars, documents = {}, {}
    for row in pd.read_csv(ROOT / "cleaned_dataset.csv").itertuples():
        found = matching(conn, row.make.lower(), str(row.model).lower(), int(row.year))
        us_names = defaultdict(list)
        for recall in found.itertuples():
            us_names[recall.campaign].append(recall.model.strip())
            documents[recall.campaign] = {
                "component": recall.component,
                "received": f"{recall.received:%Y-%m-%d}",
                "defect": tidy(recall.defect),
                "consequence": tidy(recall.consequence),
                "remedy": tidy(recall.remedy),
                "do_not_drive": bool(recall.do_not_drive),
                "park_outside": bool(recall.park_outside),
            }
        sold_in_us = conn.execute(
            "SELECT count(*) FROM recalls WHERE make = ? AND regexp_full_match(trim(model), ?)",
            [row.make.lower(), US_NAMES.get((row.make.lower(), str(row.model).lower()), re.escape(str(row.model).lower()))],
        ).fetchone()[0] > 0
        cars[str(row.Listing_ID)] = {"known_in_us": sold_in_us, "recalls": dict(us_names)}
    return {"source": "NHTSA recalls, US public domain, https://www.nhtsa.gov/recalls", "cars": cars,
            "recalls": dict(sorted(documents.items()))}


if __name__ == "__main__":
    conn = duckdb.connect()
    conn.execute(f"CREATE TABLE recalls AS {recalls(conn).sql_query()}")
    book = build(conn)
    OUT.write_text(json.dumps(book, indent=1, ensure_ascii=False) + "\n")
    counts = [len(car["recalls"]) for car in book["cars"].values()]
    print(f"{len(book['recalls'])} recalls; {sum(c > 0 for c in counts)} of {len(counts)} cars have one, at most "
          f"{max(counts)}; {sum(not car['known_in_us'] for car in book['cars'].values())} models unknown in the US data")
