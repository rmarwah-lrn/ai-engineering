"""Dispatches and evaluations: runs of the claim agents, with their cost and time."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import agent_service, db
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


def moment(value: datetime | str) -> datetime:
    """A time from the database: Postgres gives a datetime, SQLite a string."""
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def run_seconds(run: dict[str, Any]) -> float | None:
    """How long a run took from start to finish, or None while it runs."""
    if run["finished_at"] is None:
        return None
    return (moment(run["finished_at"]) - moment(run["started_at"])).total_seconds()


def find_run(conn: Any, dispatch_id: int) -> dict[str, Any]:
    """Return a run's record, or raise 404."""
    run = db.row(
        conn, "SELECT * FROM dispatches WHERE dispatch_id = :id", id=dispatch_id
    )
    if run is None:
        raise HTTPException(404, f"Run {dispatch_id} not found")
    return {**run, "tiny": bool(run["tiny"]), "seconds": run_seconds(run)}


def run_claims(conn: Any, dispatch_id: int) -> list[dict[str, Any]]:
    """A run's claims in the order it chose them, with where each stands now."""
    return db.rows(
        conn,
        "SELECT r.claim_id, c.status, c.attempts, d.decision, d.payout,"
        " d.paid_amount FROM dispatch_claims r"
        " JOIN claims c USING (claim_id)"
        " LEFT JOIN decisions d USING (claim_id)"
        " WHERE r.dispatch_id = :id ORDER BY r.position",
        id=dispatch_id,
    )


def summary(claims: list[dict[str, Any]]) -> dict[str, Any]:
    """What a dispatch did, built from our records with no model."""
    decided = [c for c in claims if c["decision"]]
    return {
        "decisions": {
            kind: sum(c["decision"] == kind for c in decided)
            for kind in ("approve", "decline", "refer")
        },
        "awaiting_signoff": [
            {"claim_id": c["claim_id"], "payout": c["payout"]}
            for c in claims
            if c["status"] == "awaiting_signoff"
        ],
        "needs_handler": [
            c["claim_id"] for c in claims if c["status"] == "needs_handler"
        ],
        "in_progress": [c["claim_id"] for c in claims if c["status"] == "in_progress"],
    }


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


def full_run(conn: Any, dispatch_id: int) -> dict[str, Any]:
    """A run with its claims, its cost and time, and its summary once it's over."""
    run = find_run(conn, dispatch_id)
    claims = run_claims(conn, dispatch_id)
    over = run["status"] != "running"
    return {
        **run,
        **totals(conn, dispatch_id),
        "claims": claims,
        "summary": summary(claims) if over else None,
    }


class Start(BaseModel):
    n: int = Field(ge=1, le=MAX_AGENTS)


@router.post("/api/dispatches/start", operation_id="start_dispatch")
def start_dispatch(start: Start) -> dict[str, Any]:
    """Ask the agent's service to start a dispatch with N claim agents at once."""
    return agent_service.start("/api/dispatches", start.model_dump())


@router.get("/api/dispatches/latest", operation_id="get_latest_dispatch")
def get_latest_dispatch(conn: Db) -> dict[str, Any] | None:
    """Get the latest dispatch with its claims, or null before the first."""
    latest = db.row(
        conn,
        "SELECT dispatch_id FROM dispatches WHERE kind = 'dispatch'"
        " ORDER BY dispatch_id DESC LIMIT 1",
    )
    return full_run(conn, latest["dispatch_id"]) if latest else None


@router.post("/api/dispatches/stop-running", operation_id="stop_running_runs")
def stop_running_runs(conn: Db) -> dict[str, int]:
    """Mark every dispatch or evaluation still running as stopped, at startup."""
    stopped = db.rows(
        conn,
        "UPDATE dispatches SET status = 'stopped', finished_at = CURRENT_TIMESTAMP"
        " WHERE status = 'running' RETURNING dispatch_id",
    )
    return {"stopped": len(stopped)}


@router.get("/api/dispatches/{dispatch_id}", operation_id="get_dispatch")
def get_dispatch(dispatch_id: int, conn: Db) -> dict[str, Any]:
    """Get a dispatch or an evaluation with its claims, cost, time and summary."""
    return full_run(conn, dispatch_id)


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
