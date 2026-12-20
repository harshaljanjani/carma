import os

os.environ["CARMA_SECRET"] = "test-secret-test-secret-test-secret"
os.environ["CARMA_STAFF_KEY"] = "staff-key"
os.environ["LLM_PROVIDERS"] = ""

import pytest

from eval.sandbox import use_throwaway_database


@pytest.fixture(scope="session")
def database():
    use_throwaway_database()


@pytest.fixture
def client(database):
    from fastapi.testclient import TestClient

    from main import app

    return TestClient(app)
