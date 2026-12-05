"""promptfoo's provider: the real claim agent on one claim of the evaluation set,
in a scratch backend of its own, with the model the provider's config names.

Each call seeds a fresh SQLite database in a temporary folder and serves the
backend in-process, so it never touches Supabase or the queue. The claim agent
works an evaluation copy, and the scratch backend scores it; the output holds the
agent's answer and the verdict, never the handler's answer.
"""

import os
import tempfile
from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from agent import api, main
from backend import db
from backend.main import app

# The keys this provider must not use: everything stays on the scratch backend.
KEPT_OUT = ("DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "MODEL_NAME")


def openrouter(model: str, reasoning_effort: str | None) -> Callable[[str], Any]:
    """A claim agent's model on OpenRouter, the same for every claim."""
    llm = ChatOpenAI(
        model=model,
        base_url=main.OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=reasoning_effort,
        max_retries=main.MAX_RETRIES,
    )
    return lambda claim_id: llm


def in_process() -> TestClient:
    """The backend, served in this process."""
    return TestClient(app)


def work(
    position: int, config: dict[str, Any], model_for: Callable[[str], Any]
) -> dict[str, Any]:
    """Work the evaluation set's claim at this position, from 1, and score it."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        os.environ["UNDERCOVER_DB"] = os.path.join(scratch, "undercover.db")
        os.environ["UNDERCOVER_CHECKPOINTS"] = os.path.join(scratch, "checkpoints.db")
        for key in KEPT_OUT:
            os.environ.pop(key, None)
        db.seed()
        api.backend = in_process
        evaluation_id = api.call(
            "POST",
            "/dispatches",
            {
                "kind": "evaluation",
                "n": 1,
                "model": config["model"],
                "reasoning_effort": config.get("reasoning_effort") or "none",
                "evaluation_set": "evaluation",
                "tiny": config.get("tiny", True),
            },
        ).json()["dispatch_id"]
        copies = api.call("POST", f"/evaluations/{evaluation_id}/copies").json()
        claim_id = copies["claim_ids"][position - 1]
        main.run(claim_id, model_for(claim_id), evaluation_id)
        scored = next(
            c
            for c in api.fetch(f"/evaluations/{evaluation_id}")["claims"]
            if c["claim_id"] == claim_id
        )
    verdict = {
        "claim": scored["copy_of"],
        "decision": scored["decision"],
        "payout": scored["payout"],
        "decision_right": scored["decision_right"],
        "right": scored["right"],
        "mistake_cost": scored["mistake_cost"],
    }
    return {"output": verdict, "cost": scored["cost"]}


def call_api(
    prompt: str, options: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    """promptfoo's entry point: one test case on one provider."""
    config = options["config"]
    model = openrouter(config["model"], config.get("reasoning_effort"))
    return work(int(context["vars"]["position"]), config, model)
