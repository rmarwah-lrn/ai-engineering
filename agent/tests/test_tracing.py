from langchain_core.callbacks import BaseCallbackHandler

from agent import main, tracing
from agent.tests.stubs import stub


class Sessions(BaseCallbackHandler):
    """Stands in for Langfuse's callback and keeps the metadata it is given."""

    def __init__(self):
        self.metadata = []

    def on_chain_start(self, serialized, inputs, *, metadata=None, **kwargs):
        self.metadata.append(metadata or {})


def test_without_the_keys_nothing_is_traced(requests_made):
    assert not tracing.enabled()
    assert tracing.callbacks() == []
    tracing.flush()
    assert main.run("CLM-1001", stub("langchain", 420.0)) == "Approved, $420.00."


def test_the_keys_turn_tracing_on(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    assert tracing.enabled()


def test_each_claim_has_a_session_named_after_its_thread(requests_made, monkeypatch):
    sessions = Sessions()
    monkeypatch.setattr(tracing, "callbacks", lambda: [sessions])
    main.run("CLM-1001", stub("langchain", 420.0))
    assert {m.get("langfuse_session_id") for m in sessions.metadata} == {
        "CLM-1001-attempt-1"
    }
    assert sessions.metadata[0]["langfuse_tags"] == ["CLM-1001"]
