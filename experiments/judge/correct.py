import random

from experiments.judge.real import LABELS, outcomes
from experiments.manifest import save

CALIBRATION = ["replies-gpu-9b", "replies-cpu-4b"]
DRAWS = 5000


def corrected(flagged, caught, clean):
    sensitivity, specificity = sum(caught) / len(caught), sum(clean) / len(clean)
    if sensitivity + specificity <= 1:
        return None
    rate = (sum(flagged) / len(flagged) + specificity - 1) / (sensitivity + specificity - 1)
    return min(max(rate, 0), 1)


def interval(flagged, caught, clean, rng):
    def resample(values):
        return rng.choices([1, *values, 0], k=len(values))

    draws = [corrected(resample(flagged), resample(caught), resample(clean)) for _ in range(DRAWS)]
    draws = sorted(draw for draw in draws if draw is not None)
    return draws[int(len(draws) * 0.025)], draws[int(len(draws) * 0.975)]


if __name__ == "__main__":
    rng = random.Random(0)
    known = [row for name in CALIBRATION for row in outcomes(name)]
    caught = [row["flagged"] for row in known if row["label"]]
    clean = [not row["flagged"] for row in known if not row["label"]]
    results = {}
    for name in ("replies-fresh-old-cpu-4b", "replies-fresh-cpu-4b"):
        rows = outcomes(name)
        flagged = [row["flagged"] for row in rows]
        low, high = interval(flagged, caught, clean, rng)
        results[name] = {
            "judge_says": sum(flagged) / len(rows), "corrected": corrected(flagged, caught, clean),
            "low": low, "high": high, "labels_say": sum(bool(row["label"]) for row in rows) / len(rows),
        }
        print(name, {key: round(value, 3) for key, value in results[name].items()})
    save("judge-corrected", {"calibration": CALIBRATION, "checked_by_a_person": False}, results, ["openai"], [LABELS])
