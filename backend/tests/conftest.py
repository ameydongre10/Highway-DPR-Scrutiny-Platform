"""Pytest fixtures providing isolated per-test SQLite DB and FastAPI TestClient."""

import os
from pathlib import Path
import tempfile

import pytest

# Configure isolated test environment BEFORE importing app modules
_TMP_DIR = Path(tempfile.mkdtemp(prefix="dpr_sentinel_test_"))
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR / 'test.db'}"
os.environ["LOCAL_STORAGE_DIR"] = str(_TMP_DIR / "blobs")
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["ENABLE_DEMO_SEED"] = "true"
os.environ["ENABLE_PUBLIC_DEMO_CREDENTIALS"] = "true"
os.environ["JWT_SECRET_KEY"] = "TEST_ONLY_SECRET_KEY_64_CHARACTERS_LONG_FOR_UNIT_TESTS_1234567890"
os.environ["RULES_DIR"] = str(Path(__file__).resolve().parents[2] / "rules")

from fastapi.testclient import TestClient  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.benchmarks.seed import seed_benchmarks_and_users  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_benchmarks_and_users(db, force_reseed_benchmarks=False)
    finally:
        db.close()
    with TestClient(app) as c:
        yield c


def auth_headers(client: TestClient, username: str, password: str = "Sentinel@2026!") -> dict:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
