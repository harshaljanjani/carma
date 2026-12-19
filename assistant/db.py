from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
MIGRATION_LOCK = 720_401


@lru_cache(maxsize=1)
def _pool():
    pool = ConnectionPool(
        DATABASE_URL, min_size=1, max_size=10, timeout=10, kwargs={"row_factory": dict_row}, open=True
    )
    with pool.connection() as conn:
        _migrate(conn)
    return pool


def _migrate(conn):
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())"
    )
    applied = {row["name"] for row in conn.execute("SELECT name FROM migrations")}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name not in applied:
            conn.execute(path.read_text())
            conn.execute("INSERT INTO migrations (name) VALUES (%s)", (path.name,))


@contextmanager
def connect():
    with _pool().connection() as conn:
        yield conn


def close():
    if _pool.cache_info().currsize:
        _pool().close()
        _pool.cache_clear()
