"""Dispatches and evaluations: runs of the claim agents, with their cost and time."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import db
from backend.db import Db

router = APIRouter()

MAX_AGENTS = 25


class NewRun(BaseModel):
    kind: Literal["dispatch", "evaluation"]
    n: int = Field(ge=1, le=MAX_AGENTS)
    model: str
    reasoning_effort: str
    evaluation_set: Literal["evaluation", "held_out"] | None
    tiny: bool


def find_run(conn: Any, dispatch_id: int) -> dict[str, Any]:
    """Return a run's record, or raise 404."""
    run = db.row(
        conn, "SELECT * FROM dispatches WHERE dispatch_id = :id", id=dispatch_id
    )
    if run is None:
        raise HTTPException(404, f"Run {dispatch_id} not found")
    return {**run, "tiny": bool(run["tiny"])}


def totals(conn: Any, dispatch_id: int) -> dict[str, Any]:
    """A run's model cost and tokens, from its model calls, and its claims' time,
    from each time the claim agent worked: failed attempts included, waits for a
    sign-off left out."""
    model = (
        db.row(
            conn,
            "SELECT COALESCE(SUM(cost), 0) AS cost,"
            " COALESCE(SUM(input_tokens), 0) AS input_tokens,"
            " COALESCE(SUM(output_tokens), 0) AS output_tokens"
            " FROM steps WHERE dispatch_id = :id AND kind = 'model'",
            id=dispatch_id,
        )
        or {}
    )
    work = (
        db.row(
            conn,
            "SELECT COALESCE(SUM(seconds), 0) AS claim_seconds FROM runs"
            " WHERE dispatch_id = :id",
            id=dispatch_id,
        )
        or {}
    )
    return {**model, **work}


@router.post("/api/dispatches", operation_id="create_dispatch")
def create_dispatch(new: NewRun, conn: Db) -> dict[str, int]:
    """Record the start of a dispatch or an evaluation."""
    row = (
        db.row(
            conn,
            "INSERT INTO dispatches (kind, n, model, reasoning_effort, evaluation_set,"
            " tiny) VALUES (:kind, :n, :model, :reasoning_effort, :evaluation_set,"
            " :tiny) RETURNING dispatch_id",
            **{**new.model_dump(), "tiny": int(new.tiny)},
        )
        or {}
    )
    return {"dispatch_id": row["dispatch_id"]}


@router.get("/api/dispatches/{dispatch_id}", operation_id="get_dispatch")
def get_dispatch(dispatch_id: int, conn: Db) -> dict[str, Any]:
    """Get a dispatch or an evaluation with its model cost and time."""
    return {**find_run(conn, dispatch_id), **totals(conn, dispatch_id)}


class RunClaims(BaseModel):
    claim_ids: list[str]


@router.post("/api/dispatches/{dispatch_id}/claims", operation_id="record_run_claims")
def record_run_claims(dispatch_id: int, claims: RunClaims, conn: Db) -> dict[str, str]:
    """Record the claims a dispatch or evaluation works, in the order it chose."""
    find_run(conn, dispatch_id)
    if claims.claim_ids:
        db.run(
            conn,
            "INSERT INTO dispatch_claims (dispatch_id, position, claim_id)"
            " VALUES (:dispatch_id, :position, :claim_id)",
            [
                {"dispatch_id": dispatch_id, "position": i, "claim_id": claim_id}
                for i, claim_id in enumerate(claims.claim_ids)
            ],
        )
    return {"status": "recorded"}


class RunEnd(BaseModel):
    status: Literal["finished", "stopped"]


@router.post("/api/dispatches/{dispatch_id}/finish", operation_id="finish_run")
def finish_run(dispatch_id: int, end: RunEnd, conn: Db) -> dict[str, str]:
    """Record that a dispatch or evaluation finished, or stopped partway."""
    find_run(conn, dispatch_id)
    db.run(
        conn,
        "UPDATE dispatches SET status = :status, finished_at = CURRENT_TIMESTAMP"
        " WHERE dispatch_id = :id",
        {"status": end.status, "id": dispatch_id},
    )
    return {"status": end.status}
