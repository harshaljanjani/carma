### Store

**Decision (Postgres with pgvector):** One database holds accounts, sessions, bookings, and the complaint
documents with their vectors. It was not the starting assumption; SQLite was already in place and stayed the
preferred answer until a requirement ruled it out.

### Requirements

| Requirement | Threshold |
|-------------|-----------|
| A car has one viewing per slot, whoever asks first | zero double bookings under concurrent writers |
| A booking write stays invisible to the user | p95 under 50 ms at 100 writes per second |
| Document search keeps its accuracy at every filter width | recall@10 of at least 0.95 against an exact scan |
| Document search stays a small part of a chat turn | p95 under 50 ms |
| Few moving parts | a second service has to earn its place |

### Bookings

`experiments/store/bench.py` runs 32 processes that compete for viewing slots, with one attempt in five aimed at
20 popular cars so that conflicts happen without the slots running out.

| Store | Load | p95 | Slowest write | Double bookings |
|-------|------|-----|---------------|-----------------|
| Original logic (SQLite, check then insert) | 100/s | 39.0 ms | 185 ms | 15 |
| SQLite (WAL, unique index) | 100/s | 0.3 ms | 11 ms | 0 |
| Postgres (unique index) | 100/s | 3.1 ms | 4 ms | 0 |
| SQLite (WAL, unique index) | saturated | 0.06 ms | 6,839 ms | 0 |
| Postgres (unique index) | saturated | 3.6 ms | 27 ms | 0 |

The double booking came from a missing unique index, not from SQLite; adding one line of schema fixes it in
either store, and at a realistic load SQLite is the faster of the two. Its weakness is fairness; when writers
queue, one of them can wait for seconds. On this evidence alone the move would not be justified.

### Documents

`experiments/vectors/bench.py` searches 149,700 real vehicle complaints, using 300 held-out complaints as
queries. Each query runs with no filter, then narrowed by make, by model, and by model year.

| Store | No filter p95 | Make p95 | Vehicle p95 | Lowest recall@10 |
|-------|---------------|----------|-------------|------------------|
| SQLite (sqlite-vec, exact) | 455 ms | 149 ms | 3.0 ms | 0.999 |
| LanceDB (exact, no vector index built) | 383 ms | 241 ms | 11.9 ms | 0.999 |
| Postgres (exact) | 86 ms | 91 ms | 1.9 ms | 0.999 |
| Postgres (HNSW, iterative scan) | 8.3 ms | 22.0 ms | 1.8 ms | 0.985 |
| Qdrant (HNSW, payload index) | 15.6 ms | 11.8 ms | 4.7 ms | 0.997 |

This is the requirement SQLite misses. Two systems pass, and Qdrant is the better of them on broad filters;
Postgres is chosen because it meets every threshold while also holding the bookings, so there is one service to
run, back up, and secure. The gap to revisit is the make-only filter, at 22 ms against 12 ms.

Most questions need no vector index at all. A typical vehicle has four complaints and the busiest has 2,580, so
once a question names the vehicle an exact scan answers in under 2 ms with nothing to tune. The HNSW index costs
40 seconds to build and 194 MB on 167 MB of data, and serves only the broad questions.

### Limits

The vectors cover 150,000 of 432,830 complaints, so exact scans will be roughly three times slower on the full
set; that strengthens the case for the index on broad filters and leaves the vehicle case unchanged. LanceDB was
measured without a vector index, so its broad-filter numbers understate it. All stores ran on one 16-core
machine with the client alongside, and no network between them.

Raw numbers are in `experiments/results/store.json` and `experiments/results/vectors.json`.
