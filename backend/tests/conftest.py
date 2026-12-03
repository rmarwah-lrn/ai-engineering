import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.main import app

# Nothing listens on the discard port.
UNREACHABLE = "http://127.0.0.1:9"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """The tests run on SQLite and never reach Supabase, Langfuse or a running
    agent, even when the agent's tests have loaded .env."""
    for key in ("DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("UNDERCOVER_AGENT", UNREACHABLE)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    db.seed()
    with TestClient(app) as test_client:
        yield test_client
