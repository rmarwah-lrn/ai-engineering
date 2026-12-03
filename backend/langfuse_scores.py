"""An evaluation's scores in Langfuse, as the labs record them, when its keys are
in the environment. Without them nothing is sent and nothing fails.

Each copy's session, such as EV7-CLM-1001-attempt-1, gets its own scores, and an
evaluation trace tagged with its run, such as dispatch-7, gets the measures. Only
scores are sent, never the handlers' decisions, and each score has a fixed id, so
sending again replaces it.

`backend.evaluations` sends them when an evaluation ends; send earlier ones with
`uv run --env-file .env -m backend.send_scores 3 4`.
"""

import os
from typing import Any

from langfuse import get_client, propagate_attributes

MEASURES = (
    "decision_accuracy",
    "accuracy",
    "precision",
    "recall",
    "kappa",
    "cost_of_mistakes",
    "straight_through",
    "cost_per_claim",
    "seconds_per_claim",
    "run_seconds",
)


def enabled() -> bool:
    """Whether the Langfuse keys are in the environment."""
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


def session_of(claim: dict[str, Any]) -> str:
    """The thread of a copy's last attempt, which is its Langfuse session."""
    tried = (
        claim["attempts"]
        if claim["status"] == "needs_handler"
        else claim["attempts"] + 1
    )
    return f"{claim['claim_id']}-attempt-{max(tried, 1)}"


def send_claim(client: Any, claim: dict[str, Any]) -> None:
    """Score one copy's session: right, the right decision, and its mistake cost."""
    session = session_of(claim)
    for name, value, kind in (
        ("right", float(claim["right"]), "BOOLEAN"),
        ("decision_right", float(claim["decision_right"]), "BOOLEAN"),
        ("mistake_cost", float(claim["mistake_cost"]), "NUMERIC"),
    ):
        client.create_score(
            name=name,
            value=value,
            data_type=kind,
            session_id=session,
            score_id=f"{session}-{name}",
        )


def send_measures(client: Any, evaluation: dict[str, Any]) -> None:
    """An evaluation trace, tagged with its run, scored with the measures."""
    name = f"evaluation-{evaluation['dispatch_id']}"
    trace_id = client.create_trace_id(seed=name)
    about = {
        k: str(evaluation[k])
        for k in ("evaluation_set", "tiny", "n", "model", "reasoning_effort", "status")
    }
    tags = [f"dispatch-{evaluation['dispatch_id']}", "evaluation"]
    with (
        propagate_attributes(trace_name=name, tags=tags, metadata=about),
        client.start_as_current_observation(
            trace_context={"trace_id": trace_id},
            name=name,
            as_type="evaluator",
            input=about,
        ),
    ):
        pass
    measures = evaluation["measures"]
    for measure in MEASURES:
        if measures.get(measure) is not None:
            client.create_score(
                name=measure,
                value=float(measures[measure]),
                data_type="NUMERIC",
                trace_id=trace_id,
                score_id=f"{name}-{measure}",
            )


def send(evaluation: dict[str, Any], attempts: dict[str, int]) -> int:
    """Send an evaluation's scores; return how many claims were scored."""
    if not evaluation["measures"]:
        return 0
    client = get_client()
    for claim in evaluation["claims"]:
        send_claim(client, {**claim, "attempts": attempts[claim["claim_id"]]})
    send_measures(client, evaluation)
    client.flush()
    return len(evaluation["claims"])
