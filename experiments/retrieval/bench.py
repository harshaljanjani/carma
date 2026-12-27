import json
import time
from collections import Counter, defaultdict

import duckdb
import numpy as np
import torch
from sentence_transformers import CrossEncoder, SentenceTransformer

from assistant.recalls import BM25, K1, B, words
from experiments.manifest import ROOT, save
from experiments.retrieval.make_questions import QUESTIONS
from pipelines.nhtsa import recalls

EMBEDDER, RERANKER = "Qwen/Qwen3-Embedding-0.6B", "Qwen/Qwen3-Reranker-0.6B"
ASK = "Given a car owner's description of a fault, find the safety recall that covers it"
RRF, RERANKED = 60, 20
VECTORS = ROOT / "data" / "vectors"
class Overlap:
    def __init__(self, texts):
        self.docs = [set(words(text)) for text in texts]

    def scores(self, question):
        asked = set(words(question))
        return np.array([len(asked & doc) for doc in self.docs], float)


def fused(*all_scores):
    total = 0
    for scores in all_scores:
        ranks = np.empty(len(scores))
        ranks[np.argsort(-scores, kind="stable")] = np.arange(len(scores))
        total = total + 1 / (RRF + 1 + ranks)
    return total


def rank_of(target, order):
    return order.index(target) + 1 if target in order else None


def summary(ranks, groups):
    hits = {k: np.array([rank is not None and rank <= k for rank in ranks], float) for k in (1, 3, 5)}
    reciprocal = np.array([1 / rank if rank else 0 for rank in ranks])
    rng, by_group = np.random.default_rng(0), defaultdict(list)
    for index, group in enumerate(groups):
        by_group[group].append(index)
    members = list(by_group.values())
    draws = []
    for _ in range(2000):
        picked = [i for g in rng.integers(len(members), size=len(members)) for i in members[g]]
        draws.append(hits[3][picked].mean())
    return {
        "first": round(hits[1].mean(), 3), "top_3": round(hits[3].mean(), 3), "top_5": round(hits[5].mean(), 3),
        "mrr": round(reciprocal.mean(), 3), "top_3_range": [round(x, 3) for x in np.percentile(draws, [2.5, 97.5])],
    }


if __name__ == "__main__":
    conn = duckdb.connect()
    rows = conn.execute(f"""
        SELECT campaign, any_value(component), any_value(defect), any_value(consequence), any_value(received),
               list(DISTINCT make || ' ' || model), list(DISTINCT {{'make': make, 'model': model, 'year': year}})
        FROM ({recalls(conn).sql_query()}) GROUP BY campaign ORDER BY campaign
    """).fetchall()
    campaigns = [row[0] for row in rows]
    faults = [f"{row[1]}. {row[2]} {row[3]}" for row in rows]
    texts = [f"{', '.join(sorted(row[5])[:12])}. {fault}" for row, fault in zip(rows, faults, strict=True)]
    newest = np.array([row[4].toordinal() if row[4] else 0 for row in rows], float)
    of_car = defaultdict(list)
    for index, row in enumerate(rows):
        for car in row[6]:
            of_car[car["make"], car["model"], car["year"]].append(index)

    questions = json.loads(QUESTIONS.read_text())
    plain = [q["question"] for q in questions]
    named = [f"{q['year']} {q['make']} {q['model']}: {q['question']}" for q in questions]
    embedder = SentenceTransformer(EMBEDDER, device="cuda", model_kwargs={"dtype": torch.float16})
    embedder.max_seq_length = 384
    prompt = f"Instruct: {ASK}\nQuery:"
    encode = {"normalize_embeddings": True, "batch_size": 32}
    started = time.perf_counter()
    vectors = {}
    for setting, corpus in (("all", texts), ("car", faults)):
        kept = VECTORS / f"recalls-{setting}.npy"
        if not kept.exists():
            np.save(kept, embedder.encode(corpus, **encode))
        vectors[setting] = np.load(kept)
    print(f"embedded {2 * len(texts)} texts in {time.perf_counter() - started:.0f}s", flush=True)
    asked = {"all": embedder.encode(named, prompt=prompt, **encode), "car": embedder.encode(plain, prompt=prompt, **encode)}
    reranker = CrossEncoder(RERANKER, device="cuda", model_kwargs={"dtype": torch.float16}, max_length=512)

    results, picks = [], []
    for setting, corpus, queries in (("all", texts, named), ("car", faults, plain)):
        overlap, bm25 = Overlap(corpus), BM25(corpus)
        ranks, spent = defaultdict(list), Counter()
        for index, question in enumerate(questions):
            rowset = (
                np.arange(len(corpus)) if setting == "all"
                else np.array(of_car[question["make"], question["model"], question["year"]])
            )
            target = question["campaign"]
            scores = {"newest recall first": newest[rowset]}
            started = time.perf_counter()
            scores["shared words"] = overlap.scores(queries[index])[rowset]
            spent["shared words"] += time.perf_counter() - started
            started = time.perf_counter()
            scores["bm25"] = bm25.scores(queries[index])[rowset]
            spent["bm25"] += time.perf_counter() - started
            started = time.perf_counter()
            scores["embeddings"] = (vectors[setting] @ asked[setting][index])[rowset]
            spent["embeddings"] += time.perf_counter() - started
            scores["bm25 + embeddings"] = fused(scores["bm25"], scores["embeddings"])
            orders = {m: [campaigns[rowset[i]] for i in np.argsort(-s, kind="stable")] for m, s in scores.items()}
            best = orders["bm25 + embeddings"][:RERANKED]
            started = time.perf_counter()
            judged = reranker.predict(
                [(queries[index], corpus[campaigns.index(c)]) for c in best], prompt=ASK, batch_size=20,
                show_progress_bar=False,
            )
            spent["bm25 + embeddings, reranked"] += time.perf_counter() - started
            orders["bm25 + embeddings, reranked"] = [best[i] for i in np.argsort(-judged, kind="stable")]
            for method, order in orders.items():
                ranks[method].append(rank_of(target, order))
            if setting == "car":
                picks.append({"complaint": question["complaint"]} | {m: o[:RERANKED] for m, o in orders.items()})
        for method, found in ranks.items():
            for split in ("tuning", "test"):
                keep = [i for i, q in enumerate(questions) if q["split"] == split]
                result = summary([found[i] for i in keep], [questions[i]["campaign"] for i in keep])
                results.append({"searched": setting, "method": method, "split": split, "questions": len(keep),
                                "ms": round(1000 * spent[method] / len(questions), 2)} | result)
                if split == "test":
                    print(setting, "|", method, results[-1], flush=True)
    config = {"embedder": EMBEDDER, "reranker": RERANKER, "k1": K1, "b": B, "rrf": RRF, "reranked": RERANKED,
              "recalls": len(campaigns)}
    print(save("retrieval", config, {"scores": results, "rankings": picks}, ["sentence-transformers", "torch"], [QUESTIONS]))
