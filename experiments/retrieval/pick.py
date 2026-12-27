import json
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import List

import duckdb
from pydantic import BaseModel

from assistant.gateway import LLMError
from assistant.llm import structured
from experiments.manifest import RESULTS, save
from experiments.retrieval.make_questions import QUESTIONS
from pipelines.nhtsa import recalls

SYSTEM = """You match a car owner's description of a fault to safety recalls of that car.
Return the campaign numbers of the recalls whose defect could cause what the owner describes, best match first.
Return an empty list when none of them fits. Do not guess."""
ORDER = "bm25 + embeddings"
MOST = 20


class Match(BaseModel):
    campaigns: List[str]


def ask(question, campaigns, documents):
    listed = "\n\n".join(f"{c}: {documents[c][0]}. {documents[c][1]} {documents[c][2]}" for c in campaigns)
    car = f"{question['year']} {question['make']} {question['model']}"
    started = time.perf_counter()
    try:
        match = structured(Match, SYSTEM, f"Car: {car}\n\nRecalls:\n{listed}\n\nOwner: {question['question']}")
        picked = [c for c in dict.fromkeys(match.campaigns) if c in campaigns]
        invented = [c for c in match.campaigns if c not in campaigns]
    except LLMError as error:
        return {"error": type(error).__name__}
    return {"picked": picked, "invented": invented, "seconds": round(time.perf_counter() - started, 2)}


def run(question, order, documents, shown):
    target = question["campaign"]
    others = [c for c in order if c != target]
    present = ask(question, order[:shown], documents) | {"offered": target in order[:shown]}
    absent = ask(question, others[:shown], documents) if others else None
    return {"complaint": question["complaint"], "campaign": target, "recalls": len(order), "with": present, "without": absent}


def summary(rows):
    present = [row["with"] for row in rows if "error" not in row["with"]]
    absent = [row["without"] for row in rows if row["without"] and "error" not in row["without"]]
    picked = [(row["with"].get("picked") or [], row["campaign"]) for row in rows]
    return {
        "questions": len(rows),
        "first": round(sum(p[:1] == [c] for p, c in picked) / len(rows), 3),
        "among_picked": round(sum(c in p for p, c in picked) / len(rows), 3),
        "average_picked": round(sum(len(p) for p, _ in picked) / len(rows), 2),
        "said_none_though_present": sum(not p for p, _ in picked),
        "said_none_when_removed": f"{sum(not a['picked'] for a in absent)}/{len(absent)}",
        "invented_numbers": sum(len(a["invented"]) for a in present + absent),
        "median_seconds": sorted(a["seconds"] for a in present)[len(present) // 2],
    }


if __name__ == "__main__":
    name, model, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
    conn = duckdb.connect()
    documents = {
        row[0]: row[1:] for row in conn.execute(
            f"SELECT campaign, any_value(component), any_value(defect), any_value(consequence) "
            f"FROM ({recalls(conn).sql_query()}) GROUP BY campaign"
        ).fetchall()
    }
    rankings = {row["complaint"]: row for row in json.loads((RESULTS / "retrieval.json").read_text())["results"]["rankings"]}
    questions = [q for q in json.loads(QUESTIONS.read_text()) if q["split"] == "test"][:count]
    results = defaultdict(dict)
    for shown in (3, MOST):
        with ThreadPoolExecutor(16 if "gpu" in name else 4) as pool:
            rows = list(pool.map(
                lambda q, shown=shown: run(q, rankings[q["complaint"]][ORDER], documents, shown), questions
            ))
        results[f"up to {shown} shown"] = {"summary": summary(rows), "rows": rows}
        print(shown, results[f"up to {shown} shown"]["summary"], flush=True)
    print(save(f"retrieval-pick-{name}", {"model": model, "system": SYSTEM, "order": ORDER}, results, ["openai"], [QUESTIONS]))
