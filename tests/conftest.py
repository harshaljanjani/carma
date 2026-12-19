import os
import uuid

import psycopg
import pytest

ADMIN_URL = os.getenv("TEST_DATABASE_URL", "postgresql://carma:carma@localhost:55432/carma")
NAME = f"carma_test_{uuid.uuid4().hex[:8]}"

os.environ["DATABASE_URL"] = ADMIN_URL.rsplit("/", 1)[0] + f"/{NAME}"
os.environ["CARMA_SECRET"] = "test-secret-test-secret-test-secret"
os.environ["CARMA_STAFF_KEY"] = "staff-key"
os.environ["GEMINI_API_KEY"] = ""
os.environ["LLM_API_BASE"] = ""


@pytest.fixture(scope="session")
def database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {NAME}")
    yield
    from assistant import db

    db.close()
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE {NAME} WITH (FORCE)")


@pytest.fixture
def client(database):
    from fastapi.testclient import TestClient

    from main import app

    return TestClient(app)
