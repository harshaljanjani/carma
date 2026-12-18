import argparse
import multiprocessing as mp
import os
import random
import sqlite3
import statistics
import tempfile
import time

from experiments.manifest import save

PG_DSN = os.getenv("BENCH_DATABASE_URL", "postgresql://carma:carma@localhost:55432/carma")
CARS, HOT_CARS, SLOTS, USERS = 200_000, 20, 72, 50_000

DDL = """CREATE TABLE bookings (
    id {pk}, user_id INTEGER NOT NULL, listing_id INTEGER NOT NULL, slot INTEGER NOT NULL{unique}
)"""


def sqlite_connect(path, durable):
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    if durable != "default":
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA synchronous={durable}")
    return conn


def sqlite_book(conn, user, car, slot):
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("SELECT id FROM bookings WHERE user_id = ?", (user,)).fetchall()
    try:
        conn.execute("INSERT INTO bookings (user_id, listing_id, slot) VALUES (?, ?, ?)", (user, car, slot))
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK")
        return False
    conn.execute("COMMIT")
    return True


def legacy_book(conn, user, car, slot):
    if conn.execute("SELECT id FROM bookings WHERE user_id = ? AND slot = ?", (user, slot)).fetchone():
        return False
    conn.execute("INSERT INTO bookings (user_id, listing_id, slot) VALUES (?, ?, ?)", (user, car, slot))
    return True


def pg_book(conn, user, car, slot):
    with conn.transaction():
        conn.execute("SELECT id FROM bookings WHERE user_id = %s", (user,)).fetchall()
        row = conn.execute(
            "INSERT INTO bookings (user_id, listing_id, slot) VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING RETURNING id",
            (user, car, slot),
        ).fetchone()
    return row is not None


def worker(kind, target, seconds, seed, rate, barrier, out):
    rng = random.Random(seed)
    if kind == "postgres":
        import psycopg

        conn, book = psycopg.connect(target, autocommit=True), pg_book
    elif kind == "legacy":
        conn, book = sqlite_connect(target, "default"), legacy_book
    else:
        conn, book = sqlite_connect(target, kind.split("_")[1].upper()), sqlite_book
    latencies, rejected, errors = [], 0, 0
    barrier.wait()
    begin = time.perf_counter()
    due = begin + (rng.expovariate(rate) if rate else 0)
    while True:
        now = time.perf_counter()
        if now >= begin + seconds:
            break
        if rate:
            if due > begin + seconds:
                break
            time.sleep(max(0, due - now))
            start, due = due, due + rng.expovariate(rate)
        else:
            start = now
        car = rng.randrange(HOT_CARS) if rng.random() < 0.2 else rng.randrange(CARS)
        try:
            if book(conn, rng.randrange(USERS), car, rng.randrange(SLOTS)):
                latencies.append((time.perf_counter() - start) * 1000)
            else:
                rejected += 1
        except Exception:
            errors += 1
    conn.close()
    out.put((latencies, rejected, errors))


def prepare(kind, directory):
    if kind == "postgres":
        import psycopg

        with psycopg.connect(PG_DSN, autocommit=True) as conn:
            conn.execute("DROP TABLE IF EXISTS bookings")
            conn.execute(DDL.format(pk="BIGSERIAL PRIMARY KEY", unique=", UNIQUE (listing_id, slot)"))
            conn.execute("CREATE INDEX ON bookings (user_id)")
        return PG_DSN
    path = os.path.join(directory, f"{kind}.db")
    conn = sqlite_connect(path, "default" if kind == "legacy" else kind.split("_")[1].upper())
    unique = "" if kind == "legacy" else ", UNIQUE (listing_id, slot)"
    conn.execute(DDL.format(pk="INTEGER PRIMARY KEY", unique=unique))
    conn.execute("CREATE INDEX by_user ON bookings (user_id)")
    conn.close()
    return path


def double_booked(kind, target):
    sql = (
        "SELECT COALESCE(SUM(n - 1), 0) FROM "
        "(SELECT COUNT(*) AS n FROM bookings GROUP BY listing_id, slot HAVING COUNT(*) > 1) AS d"
    )
    if kind == "postgres":
        import psycopg

        with psycopg.connect(target) as conn:
            return int(conn.execute(sql).fetchone()[0])
    conn = sqlite3.connect(target)
    try:
        return int(conn.execute(sql).fetchone()[0])
    finally:
        conn.close()


def run(kind, writers, seconds, rate=None):
    with tempfile.TemporaryDirectory(dir=os.getenv("BENCH_DIR")) as directory:
        target = prepare(kind, directory)
        ctx = mp.get_context("spawn")
        barrier, out = ctx.Barrier(writers), ctx.Queue()
        procs = [
            ctx.Process(
                target=worker, args=(kind, target, seconds, i, rate and rate / writers, barrier, out)
            )
            for i in range(writers)
        ]
        for p in procs:
            p.start()
        parts = [out.get() for _ in procs]
        for p in procs:
            p.join()
        latencies = sorted(x for part in parts for x in part[0])
        cut = statistics.quantiles(latencies, n=100)
        return {
            "store": kind,
            "load": f"steady {rate}/s" if rate else "saturated",
            "writers": writers,
            "writes_per_s": round(len(latencies) / seconds),
            "p50_ms": round(cut[49], 2),
            "p95_ms": round(cut[94], 2),
            "p99_ms": round(cut[98], 2),
            "max_ms": round(latencies[-1], 1),
            "rejected": sum(p[1] for p in parts),
            "errors": sum(p[2] for p in parts),
            "double_booked": double_booked(kind, target),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=8)
    args = parser.parse_args()
    rows = []
    for kind in ("legacy", "sqlite_normal", "sqlite_full", "postgres"):
        for writers, rate in ((32, 100), (1, None), (32, None)):
            rows.append(run(kind, writers, args.seconds, rate))
            print(rows[-1], flush=True)
    config = {"seconds": args.seconds, "cars": CARS, "hot_cars": HOT_CARS, "slots": SLOTS, "users": USERS}
    print(save("store", config, rows, packages=["psycopg"]))
