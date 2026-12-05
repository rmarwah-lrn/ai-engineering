"""promptfoo's provider works one claim on a scratch backend, with a stub model."""

import os

from agent import api
from agent.tests.stubs import stub
from backend import db
from evals.promptfoo import provider


def test_the_provider_works_one_claim_and_returns_its_verdict(monkeypatch):
    # The provider points the agent at its own scratch backend; put it back after.
    monkeypatch.setattr(api, "backend", api.backend)
    ours = db.path()
    queue_before = ours.read_bytes()
    result = provider.work(
        2, {"model": "m"}, lambda claim_id: stub("langchain", 420.0, claim_id=claim_id)
    )
    output = result["output"]
    assert set(output) == {
        "claim",
        "decision",
        "payout",
        "decision_right",
        "right",
        "mistake_cost",
    }
    assert output["claim"].startswith("CLM-10")
    assert (output["decision"], output["payout"]) == ("approve", 420.0)
    assert isinstance(output["decision_right"], bool)
    assert result["cost"] > 0
    # The test's own database was left alone.
    assert ours.read_bytes() == queue_before


def test_the_provider_keeps_out_supabase_and_langfuse(monkeypatch):
    monkeypatch.setattr(api, "backend", api.backend)
    monkeypatch.setenv("DATABASE_URL", "postgresql://never-used")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "never-used")
    provider.work(1, {"model": "m"}, lambda c: stub("langchain", 100.0, claim_id=c))
    assert "DATABASE_URL" not in os.environ
    assert "LANGFUSE_SECRET_KEY" not in os.environ
