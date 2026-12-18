import argparse
import shutil
import sqlite3
import statistics
import time
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.manifest import save

DIM, K = 512, 10
WORK = Path("data/vectors/bench")
PG = "postgresql://carma:carma@localhost:55432/carma"
QDRANT = "http://localhost:56333"
FILTERS = {"none": (), "make": ("make",), "model": ("make", "model"), "vehicle": ("make", "model", "year")}


def load(queries):
    meta = pd.read_parquet("data/vectors/complaints_meta.parquet").reset_index(drop=True)
    vectors = np.load("data/vectors/complaints.npy").astype(np.float32)[:, :DIM]
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    meta["year"] = meta["year"].fillna(0).astype(int)
    meta["make"], meta["model"] = meta["make"].fillna(""), meta["model"].fillna("")
    pick = np.zeros(len(meta), bool)
    pick[np.random.default_rng(7).choice(len(meta), queries, replace=False)] = True
    return meta[~pick].reset_index(drop=True), vectors[~pick], meta[pick].reset_index(drop=True), vectors[pick]


class Exact:
    def build(self, meta, vectors):
        self.vectors, self.ids = vectors, meta["doc_id"].to_numpy()
        self.rows = {
            fields: meta.groupby(list(fields)).indices for fields in FILTERS.values() if fields
        }

    def search(self, vector, where):
        if not where:
            scores, ids = self.vectors @ vector, self.ids
        else:
            key = tuple(where.values())
            rows = self.rows[tuple(where)].get(key if len(key) > 1 else key[0], np.array([], int))
            scores, ids = self.vectors[rows] @ vector, self.ids[rows]
        top = np.argpartition(-scores, min(K, len(scores) - 1))[:K] if len(scores) > K else np.arange(len(scores))
        return ids[top[np.argsort(-scores[top])]].tolist()


class SqliteVec:
    def build(self, meta, vectors):
        import sqlite_vec

        self.conn = sqlite3.connect(WORK / "vec.db")
        self.conn.enable_load_extension(True)
        sqlite_vec.load(self.conn)
        self.conn.execute("CREATE TABLE docs (id INTEGER PRIMARY KEY, make, model, year INTEGER, v BLOB)")
        rows = zip(meta.doc_id.tolist(), meta.make, meta.model, meta.year.tolist(), vectors, strict=True)
        self.conn.executemany("INSERT INTO docs VALUES (?,?,?,?,?)", ((*r[:4], r[4].tobytes()) for r in rows))
        self.conn.execute("CREATE INDEX by_vehicle ON docs (make, model, year)")
        self.conn.commit()

    def search(self, vector, where):
        clause = " AND ".join(f"{k} = ?" for k in where) or "1"
        sql = f"SELECT id FROM docs WHERE {clause} ORDER BY vec_distance_cosine(v, ?) LIMIT {K}"
        return [r[0] for r in self.conn.execute(sql, (*where.values(), vector.tobytes()))]


class Postgres:
    def __init__(self, mode):
        self.mode = mode

    def build(self, meta, vectors):
        import psycopg
        from pgvector.psycopg import register_vector

        self.conn = psycopg.connect(PG, autocommit=True)
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(self.conn)
        if self.mode == "exact":
            self.conn.execute("DROP TABLE IF EXISTS docs")
            self.conn.execute(f"CREATE TABLE docs (id BIGINT, make TEXT, model TEXT, year INT, v halfvec({DIM}))")
            with self.conn.cursor().copy("COPY docs FROM STDIN WITH (FORMAT BINARY)") as copy:
                from pgvector import HalfVector

                copy.set_types(["int8", "text", "text", "int4", "halfvec"])
                for r in zip(meta.doc_id.tolist(), meta.make, meta.model, meta.year.tolist(), vectors, strict=True):
                    copy.write_row((*r[:4], HalfVector(r[4])))
            self.conn.execute("CREATE INDEX by_vehicle ON docs (make, model, year)")
        else:
            self.conn.execute("SET maintenance_work_mem = '4GB'")
            self.conn.execute("CREATE INDEX IF NOT EXISTS by_v ON docs USING hnsw (v halfvec_cosine_ops)")
            self.conn.execute("SET hnsw.ef_search = 100")
            if self.mode == "hnsw_iterative":
                self.conn.execute("SET hnsw.iterative_scan = relaxed_order")
        self.conn.execute("VACUUM ANALYZE docs")

    def search(self, vector, where):
        from pgvector import HalfVector

        clause = " AND ".join(f"{k} = %s" for k in where) or "TRUE"
        sql = f"SELECT id FROM docs WHERE {clause} ORDER BY v <=> %s LIMIT {K}"
        return [r[0] for r in self.conn.execute(sql, (*where.values(), HalfVector(vector)))]


class Qdrant:
    def build(self, meta, vectors):
        from qdrant_client import QdrantClient, models

        self.m, self.client = models, QdrantClient(url=QDRANT, timeout=600)
        if self.client.collection_exists("docs"):
            self.client.delete_collection("docs")
        params = models.VectorParams(size=DIM, distance=models.Distance.COSINE)
        self.client.create_collection("docs", vectors_config=params)
        for field, kind in (("make", "keyword"), ("model", "keyword"), ("year", "integer")):
            self.client.create_payload_index("docs", field, field_schema=kind, wait=True)
        for i in range(0, len(meta), 2000):
            part = meta.iloc[i : i + 2000]
            self.client.upsert("docs", models.Batch(
                ids=part.doc_id.tolist(), vectors=vectors[i : i + 2000].tolist(),
                payloads=part[["make", "model", "year"]].to_dict("records"),
            ), wait=True)
        while self.client.get_collection("docs").status != models.CollectionStatus.GREEN:
            time.sleep(1)

    def search(self, vector, where):
        must = [self.m.FieldCondition(key=k, match=self.m.MatchValue(value=v)) for k, v in where.items()]
        found = self.client.query_points("docs", query=vector.tolist(), limit=K, query_filter=self.m.Filter(must=must))
        return [p.id for p in found.points]


class Lance:
    def build(self, meta, vectors):
        import lancedb
        import pyarrow as pa

        table = pa.table({
            "id": meta.doc_id.to_numpy(), "make": meta.make.tolist(), "model": meta.model.tolist(),
            "year": meta.year.to_numpy(),
            "vector": pa.FixedSizeListArray.from_arrays(pa.array(vectors.ravel()), DIM),
        })
        self.table = lancedb.connect(WORK / "lance").create_table("docs", table)
        for field in ("make", "model", "year"):
            self.table.create_scalar_index(field)

    def search(self, vector, where):
        query = self.table.search(vector).metric("cosine").limit(K).select(["id"])
        if where:
            quoted = {k: "'" + str(v).replace("'", "''") + "'" if k != "year" else v for k, v in where.items()}
            query = query.where(" AND ".join(f"{k} = {v}" for k, v in quoted.items()), prefilter=True)
        return query.to_arrow()["id"].to_pylist()


def measure(store, truth, questions, vectors):
    rows = []
    for name, fields in FILTERS.items():
        recalls, times, short = [], [], 0
        for (_, q), v in zip(questions.iterrows(), vectors, strict=True):
            where = {f: (int(q[f]) if f == "year" else q[f]) for f in fields}
            want = truth.search(v, where)
            if not want:
                continue
            start = time.perf_counter()
            got = store.search(v, where)
            times.append((time.perf_counter() - start) * 1000)
            recalls.append(len(set(got) & set(want)) / len(want))
            short += len(got) < len(want)
        cut = statistics.quantiles(times, n=100)
        rows.append({
            "filter": name, "queries": len(times), "recall_at_10": round(float(np.mean(recalls)), 4),
            "returned_too_few": short, "p50_ms": round(cut[49], 2), "p95_ms": round(cut[94], 2),
        })
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", type=int, default=300)
    args = parser.parse_args()
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    meta, vectors, q_meta, q_vectors = load(args.queries)
    truth = Exact()
    truth.build(meta, vectors)
    stores = {
        "numpy in memory": Exact(), "sqlite-vec": SqliteVec(), "postgres exact": Postgres("exact"),
        "postgres hnsw": Postgres("hnsw"), "postgres hnsw iterative": Postgres("hnsw_iterative"),
        "qdrant": Qdrant(), "lancedb": Lance(),
    }
    results = []
    for name, store in stores.items():
        start = time.perf_counter()
        store.build(meta, vectors)
        built = round(time.perf_counter() - start, 1)
        for row in measure(store, truth, q_meta, q_vectors):
            results.append({"store": name, "build_s": built, **row})
            print(results[-1], flush=True)
    config = {"documents": len(meta), "dim": DIM, "k": K, "queries": args.queries}
    packages = ["pgvector", "sqlite-vec", "qdrant-client", "lancedb", "numpy"]
    print(save("vectors", config, results, packages, ["data/vectors/complaints_meta.parquet"]))
