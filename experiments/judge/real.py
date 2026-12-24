import dataclasses
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from assistant.llm import gateway
from experiments.judge.bench import judge, judge_thinking, judge_whole, judge_with_rules
from experiments.manifest import RESULTS, ROOT, save

LABELS = ROOT / "experiments" / "judge" / "labels.json"
OUTCOMES = {(True, True): "caught", (True, False): "missed", (False, True): "false alarm", (False, False): "clean"}


def outcomes(name, check=judge_with_rules):
    labels = json.loads(LABELS.read_text())[name]
    rows = json.loads((RESULTS / f"{name}.json").read_text())["results"]
    with ThreadPoolExecutor(8) as pool:
        verdicts = list(pool.map(lambda row: check(row["reply"], row["facts"]), rows))
    return [
        {"set": name, "listing_id": row["listing_id"], "label": labels.get(str(row["listing_id"])),
         "said": said, "flagged": bool(said)}
        for row, said in zip(rows, verdicts, strict=True)
    ]


def compare(check, names):
    rows = [row for name in names for row in outcomes(name, check)]
    for row in rows:
        row["outcome"] = "no verdict" if row["said"] is None else OUTCOMES[bool(row["label"]), row["flagged"]]
    wrong = [row for row in rows if row["outcome"] not in ("caught", "clean")]
    return {"counts": Counter(row["outcome"] for row in rows), "details": wrong}


if __name__ == "__main__":
    title, names = sys.argv[1], sys.argv[2].split(",")
    ways = {"whole reply": judge_whole, "sentence by sentence": judge, "rules, then sentences": judge_with_rules}
    if "thinking" in sys.argv:
        providers = gateway().providers
        providers["gpu"] = dataclasses.replace(providers["gpu"], timeout_s=300)
        ways["thinking first"] = judge_thinking
    results = {way: compare(check, names) for way, check in ways.items()}
    for way, result in results.items():
        print(way, dict(result["counts"]))
    save(f"judge-real-{title}", {"sets": names, "checked_by_a_person": False}, results, ["openai"], [LABELS])
