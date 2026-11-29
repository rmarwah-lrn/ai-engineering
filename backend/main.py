"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException

from backend import db


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed the database on startup if it doesn't exist yet."""
    if not db.path().exists():
        db.seed()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


def connection() -> Iterator[sqlite3.Connection]:
    """Give each request its own database connection."""
    with db.connect() as conn:
        yield conn


Db = Annotated[sqlite3.Connection, Depends(connection)]


def document(conn: sqlite3.Connection, name: str) -> str:
    """Return one of the stored documents."""
    return conn.execute(
        "SELECT content FROM documents WHERE name = ?", (name,)
    ).fetchone()["content"]


def find(conn: sqlite3.Connection, table: str, key: str, value: str) -> Any:
    """Return one record's JSON data, or raise 404."""
    row = conn.execute(
        f"SELECT data FROM {table} WHERE {key} = ?",  # noqa: S608
        (value,),
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"{value} not found")
    return json.loads(row["data"])


def decision_of(conn: sqlite3.Connection, claim_id: str) -> dict[str, Any] | None:
    """Return the agent's decision on a claim, if it has made one."""
    row = conn.execute(
        "SELECT * FROM decisions WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    return None if row is None else dict(row)


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


def queue_entry(row: sqlite3.Row) -> dict[str, Any]:
    """Turn a claims row into its entry in the queue."""
    data = json.loads(row["data"])
    return {
        "claim_id": row["claim_id"],
        "claim_type": data["claim_type"],
        "summary": data["summary"],
        "submitted_on": data["submitted_on"],
        "amount_claimed": data["amount_claimed"],
        "status": row["status"],
        "decision": row["decision"],
        "payout": row["payout"],
    }


@app.get("/api/claims", operation_id="list_claims")
def list_claims(conn: Db) -> list[dict[str, Any]]:
    """List the claims queue in order, with each claim's status and decision."""
    rows = conn.execute(
        """SELECT c.claim_id, c.status, c.data, d.decision, d.payout
           FROM claims c LEFT JOIN decisions d USING (claim_id)
           ORDER BY c.position"""
    ).fetchall()
    return [queue_entry(row) for row in rows]


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get one claim in full, with its status, decision and runs."""
    claim = find(conn, "claims", "claim_id", claim_id)
    status = conn.execute(
        "SELECT status FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()["status"]
    runs = conn.execute(
        "SELECT * FROM runs WHERE claim_id = ? ORDER BY run_id", (claim_id,)
    ).fetchall()
    return {
        **claim,
        "status": status,
        "decision": decision_of(conn, claim_id),
        "runs": [dict(run) for run in runs],
    }


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str, conn: Db) -> dict[str, Any]:
    """Get a policy with its plan's limits and the details of its add-ons."""
    policy = find(conn, "policies", "policy_id", policy_id)
    plans = json.loads(document(conn, "plans"))
    plan = next(p for p in plans["plans"] if p["plan"] == policy["plan"])
    add_ons = [a for a in plans["add_ons"] if a["add_on"] in policy["add_ons"]]
    return {
        **policy,
        "plan_details": plan,
        "deductible_applies_to": plans["deductible_applies_to"],
        "add_on_details": add_ons,
    }


@app.get("/api/customers/{customer_id}/history", operation_id="get_claim_history")
def get_claim_history(customer_id: str, conn: Db) -> dict[str, Any]:
    """Get a customer's earlier claims, without their contact details."""
    customer = find(conn, "customers", "customer_id", customer_id)
    return {
        "customer_id": customer_id,
        "customer_since": customer["customer_since"],
        "previous_claims": customer["previous_claims"],
    }


@app.get("/api/policy-wording", operation_id="get_policy_wording")
def get_policy_wording(conn: Db) -> dict[str, str]:
    """Get the policy wording, the contract that decisions follow."""
    return {"text": document(conn, "policy_wording")}


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(conn: Db) -> list[dict[str, Any]]:
    """List the claims handlers who can sign off payouts."""
    rows = conn.execute("SELECT data FROM handlers ORDER BY handler_id").fetchall()
    return [
        {key: h[key] for key in ("handler_id", "name", "role")}
        for h in (json.loads(row["data"]) for row in rows)
    ]
