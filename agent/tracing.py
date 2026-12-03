"""Tracing in Langfuse, as in labs/week2day1.ipynb, when its keys are in the
environment. Without them nothing is traced and nothing fails."""

import os
from typing import Any

from langfuse import get_client
from langfuse.langchain import CallbackHandler


def enabled() -> bool:
    """Whether the Langfuse keys are in the environment."""
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def callbacks() -> list[Any]:
    """Langfuse's LangChain callback, or nothing without the keys."""
    return [CallbackHandler()] if enabled() else []


def session(name: str, *tags: str) -> dict[str, Any]:
    """Put a run's traces in one Langfuse session, with tags to find it by."""
    return {"langfuse_session_id": name, "langfuse_tags": list(tags)}


def run_tag(dispatch_id: int) -> str:
    """The tag that finds every claim of a dispatch or evaluation together."""
    return f"dispatch-{dispatch_id}"


def claim_session(
    claim_id: str, thread_id: str, dispatch_id: int | None
) -> dict[str, Any]:
    """One session for each claim's thread, such as CLM-1003-attempt-1, so work
    after a pause joins it, tagged with the claim and with its run, if any."""
    tags = [claim_id] if dispatch_id is None else [claim_id, run_tag(dispatch_id)]
    return session(thread_id, *tags)


def flush() -> None:
    """Send what's traced before the process ends."""
    if enabled():
        get_client().flush()
