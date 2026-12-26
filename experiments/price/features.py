import duckdb
import numpy as np
import pandas as pd

from pipelines.listings import LISTINGS

CATEGORIES = ["make", "model", "trim", "fuel", "drivetrain", "body_type"]
NUMBERS = ["year", "miles", "certified"]
FEATURES = [*CATEGORIES, *NUMBERS]


def rows():
    table = duckdb.sql(f"""
        SELECT seller, make, make || ' ' || model AS model, make || ' ' || model || ' ' || trim AS trim, fuel,
               drivetrain, body_type, year, miles, certified::INT AS certified, price_usd,
               hash(seller) % 100 AS bucket
        FROM '{LISTINGS}' ORDER BY car
    """).df()
    table["price"] = np.log(table.price_usd)
    table["part"] = np.select([table.bucket < 70, table.bucket < 85], ["train", "calibration"], "test")
    return table


def known_values(train, smallest=20):
    return {name: sorted(train[name].value_counts().loc[lambda n: n >= smallest].index) for name in CATEGORIES}


def encode(table, known):
    encoded = table[NUMBERS].copy()
    for name in CATEGORIES:
        encoded[name] = pd.Categorical(table[name], categories=known[name])
    return encoded[FEATURES]
