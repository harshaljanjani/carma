import hashlib
import json
import sys
import urllib.request
from pathlib import Path

import duckdb

from pipelines.nhtsa import RAW

SOURCE = RAW / "cars_com.parquet"
CLEAN = RAW.parent / "clean"
LISTINGS = CLEAN / "us_listings.parquet"
REJECTED = CLEAN / "us_rejected.parquet"
REVISION = "eb3dc435dfdcb23eeae258bab115bd04e14a78a7"
URL = (
    "https://huggingface.co/datasets/KTHESAT/usa-used-car-market-cars-com/resolve/"
    f"{REVISION}/usa_used_cars_carscom_1_6m.parquet"
)
SOURCE_SHA256 = "96d2b3f7b1eb4ff12cee22914313ebfe50fba8809e37e4e98389e0aa2b6e43e3"
REPORT = CLEAN / "us_listings_report.json"
REQUIRED = {
    "id": "VARCHAR", "vin": "VARCHAR", "make": "VARCHAR", "model": "VARCHAR", "trim": "VARCHAR", "year": "BIGINT",
    "price_usd": "BIGINT", "mileage_miles": "BIGINT", "fuel": "VARCHAR", "drivetrain": "VARCHAR",
    "body_type": "VARCHAR", "exterior_color": "VARCHAR", "stock_type": "VARCHAR", "cpo": "BIGINT",
    "seller_id": "VARCHAR", "last_checked_at": "TIMESTAMP",
}
RULES = [
    ("not a used car", "stock_type <> 'Used'"),
    ("no usable VIN", "length(vin) <> 17 OR vin ~ '[IOQ]'"),
    ("make or model missing", "make = '' OR model = ''"),
    ("no price", "price_usd <= 0"),
    ("price outside 500 to 3,000,000", "price_usd NOT BETWEEN 500 AND 3000000"),
    ("year outside 1981 to 2027", "year NOT BETWEEN 1981 AND 2027"),
    ("mileage missing or above 500,000", "mileage_miles NOT BETWEEN 1 AND 500000"),
]


class BrokenContract(Exception):
    pass


def check_contract(conn, source):
    found = {name: kind for name, kind, *_ in conn.execute(f"DESCRIBE SELECT * FROM '{source}'").fetchall()}
    wrong = [f"{name}: expected {kind}, found {found.get(name, 'nothing')}" for name, kind in REQUIRED.items()
             if found.get(name) != kind]
    if wrong:
        raise BrokenContract(f"{Path(source).name} does not fit: {'; '.join(wrong)}")


def fingerprint(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch():
    if not SOURCE.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        partial = SOURCE.with_suffix(".part")
        urllib.request.urlretrieve(URL, partial)
        if fingerprint(partial) != SOURCE_SHA256:
            raise BrokenContract("the downloaded file is not the version this pipeline was written for")
        partial.replace(SOURCE)
    return SOURCE


def load(source=SOURCE, folder=CLEAN, threads=4):
    listings, rejected, report_file = (folder / path.name for path in (LISTINGS, REJECTED, REPORT))
    source_hash = fingerprint(source)
    report = json.loads(report_file.read_text()) if report_file.exists() else {"loads": []}
    if any(entry["source_sha256"] == source_hash for entry in report["loads"]):
        return report["loads"][-1] | {"skipped": "this file is already loaded"}
    folder.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect()
    conn.execute(f"SET threads = {threads}")
    check_contract(conn, source)

    reason = " ".join(f"WHEN {test} THEN '{name}'" for name, test in RULES)
    conn.execute(f"""
        CREATE TABLE incoming AS SELECT *, CASE {reason} END AS reason,
            substr(sha256(vin), 1, 16) AS car, substr(sha256(seller_id), 1, 12) AS seller
        FROM '{source}'
    """)
    earlier = f"UNION ALL SELECT * FROM '{listings}'" if listings.exists() else ""
    before = conn.execute(f"SELECT count(*) FROM '{listings}'").fetchone()[0] if earlier else 0
    conn.execute(f"""
        CREATE TABLE merged AS
        SELECT * FROM (
            SELECT car, seller, lower(make) AS make, lower(model) AS model, lower(trim) AS trim, year::INT AS year,
                   price_usd::INT AS price_usd, mileage_miles::INT AS miles, nullif(lower(fuel), '') AS fuel,
                   nullif(lower(drivetrain), '') AS drivetrain, nullif(lower(body_type), '') AS body_type,
                   nullif(lower(exterior_color), '') AS color, cpo::BOOLEAN AS certified, last_checked_at AS seen_at
            FROM incoming WHERE reason IS NULL {earlier}
        ) QUALIFY row_number() OVER (PARTITION BY car ORDER BY seen_at DESC, price_usd, seller) = 1
    """)
    conn.execute(f"COPY (SELECT * FROM merged ORDER BY car) TO '{listings}.new' (FORMAT parquet, COMPRESSION zstd)")
    conn.execute(f"""
        COPY (SELECT id, reason, make, model, year, price_usd, mileage_miles FROM incoming
              WHERE reason IS NOT NULL AND reason <> 'not a used car') TO '{rejected}' (FORMAT parquet, COMPRESSION zstd)
    """)
    Path(f"{listings}.new").replace(listings)

    def one(query):
        return conn.execute(query).fetchone()[0]

    entry = {
        "source": Path(source).name, "source_sha256": source_hash,
        "rows_in": one("SELECT count(*) FROM incoming"),
        "set_aside": dict(conn.execute(
            "SELECT reason, count(*) FROM incoming WHERE reason IS NOT NULL GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "rows_before": before, "rows_after": one("SELECT count(*) FROM merged"),
        "repeat_listings_merged": before + one("SELECT count(*) FROM incoming WHERE reason IS NULL")
        - one("SELECT count(*) FROM merged"),
        "empty": {name: round(one(f"SELECT avg(({name} IS NULL)::INT) FROM merged"), 4)
                  for name in ("fuel", "drivetrain", "body_type", "color")},
        "makes": one("SELECT count(DISTINCT make) FROM merged"),
        "sellers": one("SELECT count(DISTINCT seller) FROM merged"),
        "median_price_usd": one("SELECT median(price_usd) FROM merged"),
        "first_seen": str(one("SELECT min(seen_at) FROM merged")), "last_seen": str(one("SELECT max(seen_at) FROM merged")),
    }
    report["loads"].append(entry)
    report_file.write_text(json.dumps(report, indent=2) + "\n")
    return entry


if __name__ == "__main__":
    print(json.dumps(load(Path(sys.argv[1]) if len(sys.argv) > 1 else fetch()), indent=2))
