"""Evaluations: the claim agents on copies of a labelled set, scored against the
handlers' decisions with the measures from labs/week2day1.ipynb and
labs/week2day4.ipynb.

Only the scoring here reads the answer key, and only once the copies are worked.
"""

import json
from statistics import mean
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field
from sklearn.metrics import (
    cohen_kappa_score,
    confusion_matrix,
    precision_score,
    recall_score,
)

from backend import agent_service, db, langfuse_scores
from backend.db import Db
from backend.runs import MAX_AGENTS, find_run

router = APIRouter()

WRONGFUL_DECLINE = 1500
NEEDLESS_REFERRAL = 50
PAYOUT_TOLERANCE = 1
DECISIONS = ("approve", "decline", "refer")


class NewEvaluation(BaseModel):
    n: int = Field(ge=1, le=MAX_AGENTS)
    evaluation_set: Literal["evaluation", "held_out"]
    tiny: bool


@router.post("/api/evaluations/start", operation_id="start_evaluation")
def start_evaluation(new: NewEvaluation) -> dict[str, Any]:
    """Ask the agent's service to start an evaluation of a labelled set."""
    return agent_service.start("/api/evaluations", new.model_dump())


def originals(conn: Any, evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    """The claims of an evaluation's set, whole or its tiny ones, in order."""
    table = (
        "claims" if evaluation["evaluation_set"] == "evaluation" else "held_out_claims"
    )
    tiny = " AND k.tiny = 1" if evaluation["tiny"] else ""
    queue_only = " AND c.evaluation_id IS NULL" if table == "claims" else ""
    return db.rows(
        conn,
        f"SELECT c.claim_id, c.position, c.data FROM {table} c"  # noqa: S608
        " JOIN answer_key k ON k.claim_id = c.claim_id"
        f" AND k.evaluation_set = :evaluation_set{tiny}{queue_only}"
        " ORDER BY c.position",
        evaluation_set=evaluation["evaluation_set"],
    )


def copy_id(evaluation_id: int, claim_id: str) -> str:
    """A copy's new id, such as EV7-CLM-1001."""
    return f"EV{evaluation_id}-{claim_id}"


@router.post("/api/evaluations/{evaluation_id}/copies", operation_id="copy_claims")
def copy_claims(evaluation_id: int, conn: Db) -> dict[str, list[str]]:
    """Make an evaluation's own copies of its set's claims, waiting to be worked."""
    evaluation = find_run(conn, evaluation_id)
    if evaluation["kind"] != "evaluation":
        raise HTTPException(409, f"Run {evaluation_id} is not an evaluation")
    copies = []
    for original in originals(conn, evaluation):
        new_id = copy_id(evaluation_id, original["claim_id"])
        data = {**json.loads(original["data"]), "claim_id": new_id}
        copies.append(
            {
                "claim_id": new_id,
                "position": original["position"],
                "data": json.dumps(data),
                "evaluation_id": evaluation_id,
                "copy_of": original["claim_id"],
            }
        )
    if copies:
        db.run(
            conn,
            "INSERT INTO claims (claim_id, position, status, data, evaluation_id,"
            " copy_of) VALUES (:claim_id, :position, 'waiting', :data,"
            " :evaluation_id, :copy_of)",
            copies,
        )
    return {"claim_ids": [c["claim_id"] for c in copies]}


def mistake_cost(
    agent: str, payout: float, expected: str, expected_payout: float
) -> float:
    """What the agent's answer costs UnderCover, against the handler's decision."""
    if agent == expected:
        return abs(payout - expected_payout) if agent == "approve" else 0
    if agent == "decline":
        return WRONGFUL_DECLINE
    if agent == "approve":
        return payout
    return NEEDLESS_REFERRAL


def score(row: dict[str, Any]) -> dict[str, Any]:
    """One claim's answer beside the handler's. No decision counts as a referral."""
    agent = row["decision"] or "refer"
    payout = row["payout"] or 0.0
    decision_right = agent == row["expected_decision"]
    return {
        **row,
        "scored_as": agent,
        "decision_right": decision_right,
        "right": decision_right
        and abs(payout - row["expected_payout"]) <= PAYOUT_TOLERANCE,
        "mistake_cost": mistake_cost(
            agent, payout, row["expected_decision"], row["expected_payout"]
        ),
    }


def scored_claims(conn: Any, evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    """Each copy with the agent's answer, its cost and time, and the handler's."""
    rows = db.rows(
        conn,
        "SELECT c.claim_id, c.copy_of, c.status, d.decision, d.payout,"
        " d.reasons, d.paid_amount, k.decision AS expected_decision,"
        " k.payout AS expected_payout,"
        " (SELECT COALESCE(SUM(s.cost), 0) FROM steps s"
        "  WHERE s.claim_id = c.claim_id AND s.kind = 'model') AS cost,"
        " (SELECT COALESCE(SUM(r.seconds), 0) FROM runs r"
        "  WHERE r.claim_id = c.claim_id) AS seconds"
        " FROM claims c LEFT JOIN decisions d USING (claim_id)"
        " JOIN answer_key k ON k.claim_id = c.copy_of"
        " AND k.evaluation_set = :evaluation_set"
        " WHERE c.evaluation_id = :id ORDER BY c.position",
        id=evaluation["dispatch_id"],
        evaluation_set=evaluation["evaluation_set"],
    )
    return [score(row) for row in rows]


def answers(claims: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """The handlers' decisions and the agent's, claim by claim."""
    return [c["expected_decision"] for c in claims], [c["scored_as"] for c in claims]


def approvals(claims: list[dict[str, Any]]) -> tuple[list[bool], list[bool]]:
    """Whether the handler and the agent approved each claim: an approval is the
    positive, as in the labs."""
    handler, agent = answers(claims)
    return [d == "approve" for d in handler], [d == "approve" for d in agent]


def precision(claims: list[dict[str, Any]]) -> float | None:
    """Of the agent's approvals, the share the handler approved; None without any."""
    handler, agent = approvals(claims)
    return float(precision_score(handler, agent)) if any(agent) else None


def recall(claims: list[dict[str, Any]]) -> float | None:
    """Of the handler's approvals, the share the agent approved; None without any."""
    handler, agent = approvals(claims)
    return float(recall_score(handler, agent)) if any(handler) else None


def kappa(claims: list[dict[str, Any]]) -> float | None:
    """Cohen's kappa: how much more often the agent agrees than chance would give.
    It can't be worked out when both put every claim under the same decision."""
    handler, agent = answers(claims)
    if len(set(handler) | set(agent)) == 1:
        return None
    return float(cohen_kappa_score(handler, agent, labels=list(DECISIONS)))


def confusion(claims: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """How many claims of each handler's decision (rows) got each agent's (columns)."""
    matrix = confusion_matrix(*answers(claims), labels=list(DECISIONS))
    return {
        handler: {agent: int(matrix[i][j]) for j, agent in enumerate(DECISIONS)}
        for i, handler in enumerate(DECISIONS)
    }


def measures(claims: list[dict[str, Any]], run_seconds: float | None) -> dict[str, Any]:
    """The measures from our team's labs, for a whole evaluation."""
    if not claims:
        return {}
    return {
        "claims": len(claims),
        "decision_accuracy": mean(c["decision_right"] for c in claims),
        "accuracy": mean(c["right"] for c in claims),
        "precision": precision(claims),
        "recall": recall(claims),
        "kappa": kappa(claims),
        "confusion": confusion(claims),
        "cost_of_mistakes": sum(c["mistake_cost"] for c in claims),
        "straight_through": mean(c["scored_as"] != "refer" for c in claims),
        "cost_per_claim": mean(c["cost"] for c in claims),
        "seconds_per_claim": mean(c["seconds"] for c in claims),
        "run_seconds": run_seconds,
    }


def evaluation_with_measures(conn: Any, evaluation_id: int) -> dict[str, Any]:
    """An evaluation with its measures and its scored claims."""
    evaluation = find_run(conn, evaluation_id)
    if evaluation["kind"] != "evaluation":
        raise HTTPException(404, f"Evaluation {evaluation_id} not found")
    claims = scored_claims(conn, evaluation)
    return {
        **evaluation,
        "measures": measures(claims, evaluation["seconds"]),
        "claims": claims,
    }


@router.get("/api/evaluations", operation_id="list_evaluations")
def list_evaluations(conn: Db) -> list[dict[str, Any]]:
    """List the evaluations, newest first, each with its measures."""
    ids = db.rows(
        conn,
        "SELECT dispatch_id FROM dispatches WHERE kind = 'evaluation'"
        " ORDER BY dispatch_id DESC",
    )
    evaluations = [evaluation_with_measures(conn, row["dispatch_id"]) for row in ids]
    return [{k: v for k, v in e.items() if k != "claims"} for e in evaluations]


@router.get("/api/evaluations/{evaluation_id}", operation_id="get_evaluation")
def get_evaluation(evaluation_id: int, conn: Db) -> dict[str, Any]:
    """Get an evaluation with its measures, and each claim beside the handler's."""
    return evaluation_with_measures(conn, evaluation_id)


class RunEnd(BaseModel):
    status: Literal["finished", "stopped"]


@router.post("/api/dispatches/{dispatch_id}/finish", operation_id="finish_run")
def finish_run(
    dispatch_id: int, end: RunEnd, conn: Db, background: BackgroundTasks
) -> dict[str, str]:
    """Record that a dispatch or evaluation finished, or stopped partway."""
    run = find_run(conn, dispatch_id)
    db.run(
        conn,
        "UPDATE dispatches SET status = :status, finished_at = CURRENT_TIMESTAMP"
        " WHERE dispatch_id = :id",
        {"status": end.status, "id": dispatch_id},
    )
    if run["kind"] == "evaluation":
        conn.commit()  # the scores, sent after the response, need the finish saved
        background.add_task(send_scores, dispatch_id)
    return {"status": end.status}


def send_scores(evaluation_id: int) -> int:
    """Send an evaluation's scores to Langfuse, once its end is saved."""
    if not langfuse_scores.enabled():
        return 0
    with db.connect() as conn:
        evaluation = evaluation_with_measures(conn, evaluation_id)
        attempts = db.rows(
            conn,
            "SELECT claim_id, attempts FROM claims WHERE evaluation_id = :id",
            id=evaluation_id,
        )
    return langfuse_scores.send(
        evaluation, {r["claim_id"]: r["attempts"] for r in attempts}
    )
