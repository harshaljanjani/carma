import time

import lightgbm as lgb
import numpy as np
from sklearn.compose import make_column_transformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from experiments.manifest import save
from experiments.price.features import CATEGORIES, encode, known_values, rows
from pipelines.listings import LISTINGS

SETTINGS = {"num_leaves": 127, "learning_rate": 0.08, "n_estimators": 600, "min_child_samples": 40, "cat_smooth": 20,
            "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "n_jobs": 6, "verbose": -1, "seed": 0}
COVERAGE = 0.8


def errors(actual, predicted):
    off = np.abs(np.exp(predicted) / np.exp(actual) - 1)
    return {"median_error": float(np.median(off)), "within_10_percent": float(np.mean(off <= 0.1)),
            "within_20_percent": float(np.mean(off <= 0.2))}


def lookup(train, test):
    guess = np.full(len(test), np.nan)
    for keys in (["trim", "year"], ["model", "year"], ["model"], ["make"]):
        table = train.groupby(keys).price.agg(["median", "size"])
        table = table[table["size"] >= 5]["median"].rename("guess").reset_index()
        found = test[keys].merge(table, on=keys, how="left").guess.to_numpy()
        guess = np.where(np.isnan(guess), found, guess)
    return np.where(np.isnan(guess), train.price.median(), guess)


def linear(train, test):
    def numbers(table):
        shaped = table[CATEGORIES].fillna("unknown").copy()
        shaped["age"], shaped["age_squared"] = 2027 - table.year, (2027 - table.year) ** 2
        shaped["miles"], shaped["certified"] = np.sqrt(table.miles), table.certified
        return shaped

    columns = make_column_transformer(
        (OneHotEncoder(min_frequency=20, handle_unknown="infrequent_if_exist"), CATEGORIES),
        (StandardScaler(), ["age", "age_squared", "miles", "certified"]),
    )
    return make_pipeline(columns, Ridge(1.0)).fit(numbers(train), train.price).predict(numbers(test))


def trees(train, known, **changes):
    model = lgb.LGBMRegressor(**SETTINGS | changes)
    return model.fit(encode(train, known), train.price)


def widen(low, high, actual, coverage=COVERAGE):
    misses = np.maximum(low - actual, actual - high)
    return float(np.quantile(misses, min(1, coverage * (1 + 1 / len(misses)))))


if __name__ == "__main__":
    table = rows()
    parts = {name: part.reset_index(drop=True) for name, part in table.groupby("part")}
    train, calibration, test = parts["train"], parts["calibration"], parts["test"]
    print({name: (len(part), part.seller.nunique()) for name, part in parts.items()})
    known = known_values(train)
    results, predictions = {}, {}
    for name, run in (
        ("median of similar cars", lambda: lookup(train, test)),
        ("linear", lambda: linear(train, test)),
        ("gradient-boosted trees", lambda: trees(train, known, objective="l1").predict(encode(test, known))),
    ):
        start = time.perf_counter()
        predictions[name] = run()
        results[name] = errors(test.price, predictions[name]) | {"seconds": round(time.perf_counter() - start, 1)}
        print(name, {key: round(value, 3) for key, value in results[name].items()}, flush=True)

    low, high = (trees(train, known, objective="quantile", alpha=alpha) for alpha in (0.1, 0.9))
    raw = [model.predict(encode(calibration, known)) for model in (low, high)]
    extra = widen(*raw, calibration.price)
    lows, highs = low.predict(encode(test, known)), high.predict(encode(test, known))
    inside = {shift: (test.price >= lows - shift) & (test.price <= highs + shift) for shift in (0, extra)}
    ranges = {
        "asked_for": COVERAGE, "before_calibration": float(inside[0].mean()), "after_calibration": float(inside[extra].mean()),
        "median_width": float(np.median(np.exp(highs - lows + 2 * extra) - 1)), "extra": extra, "by_group": {},
    }
    groups = {
        "under $10k": test.price_usd < 10000, "$10k to $50k": test.price_usd.between(10000, 50000),
        "$50k to $150k": test.price_usd.between(50001, 150000), "over $150k": test.price_usd > 150000,
        "before 2010": test.year < 2010, "2023 or newer": test.year >= 2023,
        "rare model (under 100 in training)": ~test.model.isin(train.model.value_counts().loc[lambda n: n >= 100].index),
    }
    for name, rows_in in groups.items():
        ranges["by_group"][name] = {"cars": int(rows_in.sum()), "inside": float(inside[extra][rows_in].mean())} | errors(
            test.price[rows_in], predictions["gradient-boosted trees"][rows_in])
    for key, value in ranges.items():
        print(key, value)
    save("price", {"settings": SETTINGS, "split": "by seller, 70/15/15"}, {"point": results, "ranges": ranges},
         ["lightgbm", "scikit-learn"], [LISTINGS])
