import os

import pytest

from backend import db

# DeepEval sends no telemetry and reads no .env in the tests.
os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "1"
os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    """No model, Langfuse or Supabase, and a freshly seeded SQLite backend."""
    for key in (
        "OPENROUTER_API_KEY",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "DATABASE_URL",
        "MODEL_NAME",
        "AGENT_IMPL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("UNDERCOVER_CHECKPOINTS", str(tmp_path / "checkpoints.db"))
    monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:9")
    db.seed()
