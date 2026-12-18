import subprocess
import urllib.request
from pathlib import Path

import duckdb

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
BASE = "https://static.nhtsa.gov/odi/ffdd"
COMPLAINT_FILES = ("COMPLAINTS_RECEIVED_2020-2024", "COMPLAINTS_RECEIVED_2025-2026")
RECALL_FILE = "FLAT_RCL_POST_2010"


def fetch(name, folder):
    text = RAW / f"{name}.txt"
    if not text.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        archive = RAW / f"{name}.zip"
        if not archive.exists():
            urllib.request.urlretrieve(f"{BASE}/{folder}/{name}.zip", archive)
        subprocess.run(["unzip", "-qo", str(archive), "-d", str(RAW)], check=True)
    return text


def _read(conn, paths, columns):
    files = ", ".join(f"'{p}'" for p in paths)
    picked = ", ".join(f"f.columns[{i}] AS {name}" for name, i in columns.items())
    width = conn.sql(_scan(files) + " LIMIT 1").columns
    names = ", ".join(f'"{c}"' for c in width)
    return f"SELECT {picked} FROM (SELECT [{names}] AS columns FROM ({_scan(files)})) f"


def _scan(files):
    return (
        f"SELECT * FROM read_csv([{files}], delim='\t', header=false, quote='', escape='', all_varchar=true, "
        "null_padding=true, ignore_errors=true, max_line_size=4000000)"
    )


def complaints(conn=None):
    conn = conn or duckdb.connect()
    paths = [fetch(name, "cmpl") for name in COMPLAINT_FILES]
    columns = {
        "odino": 2, "make": 4, "model": 5, "year": 6, "crash": 7, "fire": 9, "component": 12,
        "received": 17, "miles": 18, "text": 20, "product": 46,
    }
    return conn.sql(f"""
        SELECT CAST(odino AS BIGINT) AS doc_id, lower(any_value(make)) AS make,
               lower(any_value(model)) AS model, try_cast(any_value(year) AS INTEGER) AS year,
               list_sort(list_distinct(list(component))) AS components,
               try_strptime(any_value(received), '%Y%m%d')::DATE AS received,
               bool_or(crash = 'Y') AS crash, bool_or(fire = 'Y') AS fire,
               try_cast(any_value(miles) AS INTEGER) AS miles, trim(any_value(text)) AS text
        FROM ({_read(conn, paths, columns)})
        WHERE product = 'V' AND length(trim(text)) >= 40
        GROUP BY odino ORDER BY doc_id
    """)


def recalls(conn=None):
    conn = conn or duckdb.connect()
    columns = {
        "campaign": 2, "make": 3, "model": 4, "year": 5, "component": 7, "kind": 11, "affected": 12,
        "received": 16, "defect": 20, "consequence": 21, "remedy": 22, "do_not_drive": 28, "park_outside": 29,
    }
    return conn.sql(f"""
        SELECT campaign, lower(make) AS make, lower(model) AS model, try_cast(year AS INTEGER) AS year,
               any_value(component) AS component, max(try_cast(affected AS BIGINT)) AS affected,
               try_strptime(any_value(received), '%Y%m%d')::DATE AS received,
               any_value(defect) AS defect, any_value(consequence) AS consequence,
               any_value(remedy) AS remedy, bool_or(do_not_drive = 'Yes') AS do_not_drive,
               bool_or(park_outside = 'Yes') AS park_outside
        FROM ({_read(conn, [fetch(RECALL_FILE, "rcl")], columns)})
        WHERE kind = 'V' GROUP BY campaign, lower(make), lower(model), year
    """)
