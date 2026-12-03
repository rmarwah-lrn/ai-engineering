import pytest
from fastapi.testclient import TestClient

from agent import api, service
from backend import db
from backend.main import app


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """Tests never call a model, Langfuse or Supabase: without their keys, a real
    model fails at once, nothing is traced and the database is SQLite."""
    for key in (
        "OPENROUTER_API_KEY",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "DATABASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:9")


@pytest.fixture
def requests_made(tmp_path, monkeypatch):
    """Point the agent at a freshly seeded backend and log the paths it calls."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("UNDERCOVER_CHECKPOINTS", str(tmp_path / "checkpoints.db"))
    monkeypatch.delenv("AGENT_IMPL", raising=False)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    db.seed()
    paths: list[str] = []

    def backend():
        client = TestClient(app)
        client.event_hooks["request"] = [lambda r: paths.append(r.url.path)]
        return client

    monkeypatch.setattr(api, "backend", backend)
    return paths


@pytest.fixture(params=["langchain", "openai"])
def implementation(request, requests_made, monkeypatch):
    """Run the test on each implementation."""
    monkeypatch.setenv("AGENT_IMPL", request.param)
    return request.param


class ServiceClient(TestClient):
    """The agent's service in-process, as the backend reaches it: each call is a
    request, not a start of the service, so its startup doesn't run."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def service_client():
    """A client for the agent's service, in place of the backend's."""
    return ServiceClient(service.app)
