import datetime as dt
import json

import pytest

pytest.importorskip("duckdb")
import duckdb

from pipelines.listings import REQUIRED, BrokenContract, load

NOON = dt.datetime(2026, 10, 17, 12)


def car(number, **changes):
    return {
        "id": f"id-{number}", "vin": f"1HGCM82633A{number:06d}", "make": "Honda", "model": "Accord", "trim": "EX",
        "year": 2020, "price_usd": 20000, "mileage_miles": 30000, "fuel": "Gasoline", "drivetrain": "",
        "body_type": "Sedan", "exterior_color": "black", "stock_type": "Used", "cpo": 0, "seller_id": "dealer",
        "last_checked_at": NOON,
    } | changes


def write(path, rows, skip=()):
    conn = duckdb.connect()
    fields = {name: kind for name, kind in REQUIRED.items() if name not in skip}
    conn.execute(f"CREATE TABLE t ({', '.join(f'{name} {kind}' for name, kind in fields.items())})")
    conn.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(fields))})", [[row[name] for name in fields] for row in rows])
    conn.execute(f"COPY t TO '{path}' (FORMAT parquet)")
    return path


def prices(folder):
    return duckdb.sql(f"SELECT price_usd FROM '{folder / 'us_listings.parquet'}' ORDER BY 1").fetchall()


def test_every_row_is_kept_merged_or_set_aside_with_a_reason(tmp_path):
    rows = [
        car(1), car(2, price_usd=0), car(3, vin="SHORT"), car(4, stock_type="New"), car(5, mileage_miles=0),
        car(6, price_usd=9_000_000), car(1, id="again", price_usd=19000, last_checked_at=NOON + dt.timedelta(hours=1)),
    ]
    entry = load(write(tmp_path / "in.parquet", rows), tmp_path / "out")
    assert entry["set_aside"] == {
        "no price": 1, "no usable VIN": 1, "not a used car": 1, "mileage missing or above 500,000": 1,
        "price outside 500 to 3,000,000": 1,
    }
    assert entry["rows_in"] == entry["rows_after"] + entry["repeat_listings_merged"] + sum(entry["set_aside"].values())
    assert prices(tmp_path / "out") == [(19000,)]


def test_later_files_update_and_older_files_do_not(tmp_path):
    out = tmp_path / "out"
    load(write(tmp_path / "a.parquet", [car(1), car(2)]), out)
    later = [car(1, price_usd=18000, last_checked_at=NOON + dt.timedelta(days=1)), car(3, price_usd=5000)]
    assert load(write(tmp_path / "b.parquet", later), out)["rows_after"] == 3
    load(write(tmp_path / "c.parquet", [car(1, price_usd=99000, last_checked_at=NOON - dt.timedelta(days=9))]), out)
    assert prices(out) == [(5000,), (18000,), (20000,)]
    assert "skipped" in load(tmp_path / "b.parquet", out)
    assert len(json.loads((out / "us_listings_report.json").read_text())["loads"]) == 3


def test_a_file_with_missing_columns_is_refused_and_nothing_is_written(tmp_path):
    with pytest.raises(BrokenContract, match="price_usd"):
        load(write(tmp_path / "bad.parquet", [car(1)], skip=("price_usd",)), tmp_path / "out")
    assert not (tmp_path / "out" / "us_listings.parquet").exists()


def test_no_vin_or_seller_identity_is_kept(tmp_path):
    load(write(tmp_path / "in.parquet", [car(1, seller_id="dealer-name")]), tmp_path / "out")
    kept = str(duckdb.sql(f"SELECT * FROM '{tmp_path / 'out' / 'us_listings.parquet'}'").fetchall())
    assert "1HGCM" not in kept and "dealer" not in kept
