import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.main import app


@pytest.fixture(autouse=True)
def sqlite_only(monkeypatch):
    """The tests run on SQLite and never reach Supabase."""
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    db.seed()
    with TestClient(app) as test_client:
        yield test_client
