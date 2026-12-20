import atexit
import os
import uuid

import psycopg

from assistant import db

ADMIN_URL = os.getenv("TEST_DATABASE_URL", "postgresql://carma:carma@localhost:55432/carma")


def use_throwaway_database():
    name = f"carma_sandbox_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {name}")
    db.close()
    db.DATABASE_URL = ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"

    def drop():
        db.close()
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(f"DROP DATABASE {name} WITH (FORCE)")

    atexit.register(drop)
