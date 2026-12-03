"""The UnderCover backend."""

import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from backend import db, runs
from backend.payout import Benefit, Line, Payout, Rules


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed the database on startup if it doesn't exist yet, or upgrade it."""
    if not db.exists():
        db.seed()
    with db.connect() as conn:
        db.upgrade(conn)
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)
app.include_router(runs.router)

INSTRUCTIONS = Path(__file__).parent / "instructions"
DEFAULT_AGENT = "http://127.0.0.1:8002"
AGENT_TIMEOUT = 5
logger = logging.getLogger("uvicorn.error")


Db = db.Db


def document(conn: Connection, name: str) -> str:
    """Return one of the stored documents."""
    found = db.row(conn, "SELECT content FROM documents WHERE name = :name", name=name)
    return found["content"] if found else ""


def find(conn: Connection, table: str, key: str, value: str) -> Any:
    """Return one record's JSON data, or raise 404."""
    row = db.row(
        conn,
        f"SELECT data FROM {table} WHERE {key} = :value",  # noqa: S608
        value=value,
    )
    if row is None:
        raise HTTPException(404, f"{value} not found")
    return json.loads(row["data"])


def decision_of(conn: Connection, claim_id: str) -> dict[str, Any] | None:
    """Return the agent's decision on a claim, if it has made one."""
    return db.row(
        conn, "SELECT * FROM decisions WHERE claim_id = :claim_id", claim_id=claim_id
    )


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


def queue_entry(row: dict[str, Any]) -> dict[str, Any]:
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
    rows = db.rows(
        conn,
        """SELECT c.claim_id, c.status, c.data, d.decision, d.payout
           FROM claims c LEFT JOIN decisions d USING (claim_id)
           ORDER BY c.position""",
    )
    return [queue_entry(row) for row in rows]


@app.get("/api/summary", operation_id="get_queue_summary")
def get_queue_summary(conn: Db) -> dict[str, Any]:
    """Summarize the queue: statuses, decisions, money and the agent's runs."""
    statuses = dict.fromkeys(
        ("waiting", "in_progress", "awaiting_signoff", "decided", "needs_handler"), 0
    )
    for row in db.rows(
        conn, "SELECT status, COUNT(*) AS n FROM claims GROUP BY status"
    ):
        statuses[row["status"]] = row["n"]
    decisions = dict.fromkeys(("approve", "decline", "refer"), 0)
    for row in db.rows(
        conn, "SELECT decision, COUNT(*) AS n FROM decisions GROUP BY decision"
    ):
        decisions[row["decision"]] = row["n"]
    money = db.row(
        conn,
        """SELECT
             COALESCE(SUM(CASE WHEN d.decision = 'approve' THEN d.payout END), 0)
               AS approved,
             COALESCE(SUM(d.paid_amount), 0) AS paid,
             COALESCE(SUM(CASE WHEN c.status = 'awaiting_signoff'
                          THEN d.payout END), 0) AS awaiting_signoff
           FROM decisions d JOIN claims c USING (claim_id)""",
    )
    runs = db.rows(
        conn,
        """SELECT implementation, COUNT(*) AS runs, SUM(seconds) AS seconds,
                  AVG(seconds) AS average_seconds, SUM(input_tokens) AS input_tokens,
                  SUM(output_tokens) AS output_tokens, SUM(cost) AS cost
           FROM runs GROUP BY implementation ORDER BY implementation""",
    )
    return {
        "statuses": statuses,
        "decisions": decisions,
        "money": money,
        "runs": runs,
    }


DECISION_COLUMNS = (
    "claim_id",
    "decision",
    "payout",
    "reasons",
    "policy_section",
    "signed_off_by",
    "signed_off_at",
    "paid_amount",
    "paid_at",
)


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get one claim in full, with its status, attempts, decision and runs."""
    # One query for the claim and its decision: each is a round trip to Supabase.
    row = db.row(
        conn,
        "SELECT c.data, c.status, c.attempts, d.* FROM claims c"
        " LEFT JOIN decisions d USING (claim_id) WHERE c.claim_id = :claim_id",
        claim_id=claim_id,
    )
    if row is None:
        raise HTTPException(404, f"{claim_id} not found")
    runs = db.rows(
        conn,
        "SELECT * FROM runs WHERE claim_id = :claim_id ORDER BY run_id",
        claim_id=claim_id,
    )
    decision = {key: row[key] for key in DECISION_COLUMNS}
    return {
        **json.loads(row["data"]),
        "status": row["status"],
        "attempts": row["attempts"],
        "decision": decision if row["decision"] else None,
        "runs": runs,
    }


def claim_record(conn: Connection, claim_id: str) -> dict[str, Any]:
    """A claim's status, attempts and decision: what a repeated step returns."""
    row = (
        db.row(
            conn,
            "SELECT status, attempts FROM claims WHERE claim_id = :claim_id",
            claim_id=claim_id,
        )
        or {}
    )
    return {"claim_id": claim_id, **row, "decision": decision_of(conn, claim_id)}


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


Document = Literal["policy_wording", "claims_manual"]
DOCUMENT_NAMES: dict[str, str] = {
    "policy_wording": "Policy wording",
    "claims_manual": "Claims manual",
}
SEARCH_LINE = 200
MAX_ATTEMPTS = 2


def sections(conn: Connection, name: str) -> list[dict[str, str]]:
    """Split a document into its numbered sections, such as "## 9. Repeat claims"."""
    found = []
    for part in document(conn, name).split("\n## ")[1:]:
        heading, _, text = part.partition("\n")
        number, _, title = heading.partition(". ")
        found.append({"section": number, "title": title, "text": text.strip()})
    return found


@app.get("/api/documents/search/{text}", operation_id="search_documents")
def search_documents(text: str, conn: Db) -> list[dict[str, str]]:
    """Find the sections of the wording and the manual whose lines hold every word."""
    words = text.lower().split()
    hits = []
    for name in DOCUMENT_NAMES:
        for section in sections(conn, name):
            for line in section["text"].splitlines():
                if all(word in line.lower() for word in words):
                    hits.append(
                        {
                            "document": name,
                            "section": section["section"],
                            "title": section["title"],
                            "line": line.strip()[:SEARCH_LINE],
                        }
                    )
    return hits


@app.get("/api/documents/{document}/sections", operation_id="list_sections")
def list_sections(document: Document, conn: Db) -> list[dict[str, str]]:
    """List the numbered sections of the policy wording or the claims manual."""
    return [
        {"section": s["section"], "title": s["title"]} for s in sections(conn, document)
    ]


@app.get("/api/documents/{document}/sections/{section}", operation_id="read_section")
def read_section(document: Document, section: str, conn: Db) -> dict[str, str]:
    """Read one section of the policy wording or the claims manual."""
    for s in sections(conn, document):
        if s["section"] == section:
            return {"document": document, **s}
    raise HTTPException(404, f"Section {section} not found")


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(conn: Db) -> list[dict[str, Any]]:
    """List the claims handlers who can sign off payouts."""
    rows = db.rows(conn, "SELECT data FROM handlers ORDER BY handler_id")
    return [
        {key: h[key] for key in ("handler_id", "name", "role")}
        for h in (json.loads(row["data"]) for row in rows)
    ]


class Step(BaseModel):
    kind: Literal["model", "tool", "read", "note"]
    text: str
    seconds: float
    input_tokens: int
    output_tokens: int
    cost: float


class Decision(BaseModel):
    decision: Literal["approve", "decline", "refer"]
    payout: float
    reasons: str
    policy_section: str


class PayoutRequest(BaseModel):
    benefit: Benefit
    lines: list[Line]
    paid_by_others: float


class Payment(BaseModel):
    amount: float


class SignOff(BaseModel):
    handler_id: str


class RecordedStep(Step):
    dispatch_id: int | None


class Run(BaseModel):
    implementation: str
    model: str
    reasoning_effort: str
    dispatch_id: int | None
    seconds: float
    input_tokens: int
    output_tokens: int
    cost: float


class Comparison(BaseModel):
    batch: str
    claim_id: str
    implementation: str
    model: str
    decision: Literal["approve", "decline", "refer", "none"]
    payout: float
    reasons: str
    policy_section: str
    seconds: float
    input_tokens: int
    output_tokens: int
    cost: float
    steps: list[Step]


class QueueRun(BaseModel):
    implementation: str
    model: str
    cap: int = Field(ge=1)


class Todo(BaseModel):
    claim_id: str
    text: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


class Todos(BaseModel):
    todos: list[Todo]


class QueueRunEnd(BaseModel):
    status: Literal["finished", "failed"]
    summary: str
    input_tokens: int
    output_tokens: int
    cost: float


def status_of(conn: Connection, claim_id: str) -> str:
    """Return a claim's status, or raise 404."""
    row = db.row(
        conn, "SELECT status FROM claims WHERE claim_id = :claim_id", claim_id=claim_id
    )
    if row is None:
        raise HTTPException(404, f"{claim_id} not found")
    return row["status"]


def set_status(conn: Connection, claim_id: str, status: str) -> None:
    """Move a claim to a new status."""
    db.run(
        conn,
        "UPDATE claims SET status = :status WHERE claim_id = :claim_id",
        {"status": status, "claim_id": claim_id},
    )


def approval_limit(conn: Connection) -> float:
    """Return the payout above which a handler must sign off."""
    return json.loads(document(conn, "company"))["payout_approval_limit"]


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions() -> dict[str, str]:
    """Get the instructions for the queue agent and for the claim agent."""
    return {
        agent: (INSTRUCTIONS / f"{agent}.md").read_text(encoding="utf-8")
        for agent in ("queue", "claim")
    }


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, conn: Db) -> dict[str, str]:
    """Start work on a waiting claim."""
    if status_of(conn, claim_id) != "waiting":
        raise HTTPException(409, f"{claim_id} is not waiting")
    set_status(conn, claim_id, "in_progress")
    return {"status": "in_progress"}


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Count a failed attempt: back in the queue, or left for a handler after two."""
    if status_of(conn, claim_id) != "in_progress":
        raise HTTPException(409, f"{claim_id} is not in progress")
    if decision_of(conn, claim_id):
        raise HTTPException(409, f"{claim_id} is decided and waits to be paid")
    attempts = (
        db.row(
            conn,
            "UPDATE claims SET attempts = attempts + 1 WHERE claim_id = :claim_id"
            " RETURNING attempts",
            claim_id=claim_id,
        )
        or {}
    )["attempts"]
    status = "needs_handler" if attempts >= MAX_ATTEMPTS else "waiting"
    set_status(conn, claim_id, status)
    return {"status": status, "attempts": attempts}


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, conn: Db) -> list[dict[str, Any]]:
    """List the agent's steps on a claim, oldest first."""
    status_of(conn, claim_id)
    return db.rows(
        conn,
        "SELECT step_id, kind, text, seconds, input_tokens, output_tokens, cost,"
        " dispatch_id, created_at FROM steps WHERE claim_id = :claim_id"
        " ORDER BY step_id",
        claim_id=claim_id,
    )


@app.post("/api/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: str, step: RecordedStep, conn: Db) -> dict[str, str]:
    """Record one step of the agent's work, with the dispatch it happened in."""
    status_of(conn, claim_id)
    db.run(
        conn,
        "INSERT INTO steps (claim_id, kind, text, seconds, input_tokens,"
        " output_tokens, cost, dispatch_id) VALUES (:claim_id, :kind, :text,"
        " :seconds, :input_tokens, :output_tokens, :cost, :dispatch_id)",
        {"claim_id": claim_id, **step.model_dump()},
    )
    return {"status": "recorded"}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, Any]:
    """Record the decision on a claim once; the same decision again is done already."""
    status = status_of(conn, claim_id)
    payout = round(decision.payout, 2) if decision.decision == "approve" else 0.0
    if status not in ("waiting", "in_progress"):
        recorded = decision_of(conn, claim_id)
        if recorded and (recorded["decision"], recorded["payout"]) == (
            decision.decision,
            payout,
        ):
            return claim_record(conn, claim_id)
        raise HTTPException(409, f"{claim_id} already has a decision")
    db.run(
        conn,
        "INSERT INTO decisions (claim_id, decision, payout, reasons, policy_section)"
        " VALUES (:claim_id, :decision, :payout, :reasons, :policy_section)",
        {"claim_id": claim_id, **decision.model_dump(), "payout": payout},
    )
    if payout > approval_limit(conn):
        set_status(conn, claim_id, "awaiting_signoff")
        return {
            "status": "awaiting_signoff",
            "message": "The payout is over the approval limit, so payment waits "
            "for a handler's sign-off.",
        }
    set_status(conn, claim_id, "decided")
    return {"status": "decided"}


@app.post("/api/claims/{claim_id}/payout", operation_id="calculate_payout")
def calculate_payout(claim_id: str, request: PayoutRequest, conn: Db) -> Payout:
    """Work out the payout on an approved claim with our payout rules."""
    claim = find(conn, "claims", "claim_id", claim_id)
    policy = find(conn, "policies", "policy_id", claim["policy_id"])
    rules = Rules(json.loads(document(conn, "plans")), approval_limit(conn))
    return rules.work_out(
        policy, request.benefit, request.lines, request.paid_by_others
    )


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment, conn: Db) -> dict[str, Any]:
    """Pay an approved claim its payout once; paying again is done already."""
    status_of(conn, claim_id)
    decision = decision_of(conn, claim_id)
    if decision is None or decision["decision"] != "approve":
        raise HTTPException(409, f"{claim_id} is not approved")
    if round(payment.amount, 2) != decision["payout"]:
        raise HTTPException(409, f"The amount must be the payout, {decision['payout']}")
    if decision["paid_amount"] is not None:
        return claim_record(conn, claim_id)
    if decision["payout"] > approval_limit(conn) and not decision["signed_off_by"]:
        raise HTTPException(409, "This payout needs a handler's sign-off first")
    db.run(
        conn,
        "UPDATE decisions SET paid_amount = payout, paid_at = CURRENT_TIMESTAMP"
        " WHERE claim_id = :claim_id",
        {"claim_id": claim_id},
    )
    set_status(conn, claim_id, "decided")
    return {"status": "paid", "amount": decision["payout"]}


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str, signoff: SignOff, conn: Db, background: BackgroundTasks
) -> dict[str, Any]:
    """Sign off a payout over the approval limit, for the agent to pay."""
    if status_of(conn, claim_id) != "awaiting_signoff":
        raise HTTPException(409, f"{claim_id} is not waiting for sign-off")
    handler = find(conn, "handlers", "handler_id", signoff.handler_id)
    if not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{signoff.handler_id} cannot sign off this payout")
    db.run(
        conn,
        "UPDATE decisions SET signed_off_by = :handler_id,"
        " signed_off_at = CURRENT_TIMESTAMP WHERE claim_id = :claim_id",
        {"handler_id": signoff.handler_id, "claim_id": claim_id},
    )
    set_status(conn, claim_id, "in_progress")
    # The sign-off reaches the agent only once it is saved.
    conn.commit()
    background.add_task(notify_agent, claim_id)
    return {"status": "in_progress", "signed_off_by": signoff.handler_id}


def agent() -> httpx.Client:
    """Return a client for the agent's service."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT), timeout=AGENT_TIMEOUT
    )


def notify_agent(claim_id: str) -> None:
    """Ask the agent's service to pick a signed-off claim back up and pay it.

    The sign-off stands if the agent can't be reached: its next run picks the
    claim up.
    """
    try:
        with agent() as client:
            client.post(f"/api/claims/{claim_id}/resume").raise_for_status()
    except httpx.HTTPError as error:
        logger.warning("The agent's service didn't take %s: %s", claim_id, error)


@app.post("/api/claims/{claim_id}/runs", operation_id="record_run")
def record_run(claim_id: str, run: Run, conn: Db) -> dict[str, str]:
    """Record one run of the agent on a claim: its model, time, tokens and cost."""
    status_of(conn, claim_id)
    db.run(
        conn,
        "INSERT INTO runs (claim_id, implementation, model, reasoning_effort,"
        " dispatch_id, seconds, input_tokens, output_tokens, cost) VALUES"
        " (:claim_id, :implementation, :model, :reasoning_effort, :dispatch_id,"
        " :seconds, :input_tokens, :output_tokens, :cost)",
        {"claim_id": claim_id, **run.model_dump()},
    )
    return {"status": "recorded"}


@app.post("/api/comparisons", operation_id="record_comparison")
def record_comparison(comparison: Comparison, conn: Db) -> dict[str, str]:
    """Record one dry run of an implementation on a claim, for comparison."""
    c = comparison
    status_of(conn, c.claim_id)
    db.run(
        conn,
        "INSERT INTO comparisons (batch, claim_id, implementation, model, decision,"
        " payout, reasons, policy_section, seconds, input_tokens, output_tokens,"
        " cost, steps) VALUES (:batch, :claim_id, :implementation, :model,"
        " :decision, :payout, :reasons, :policy_section, :seconds, :input_tokens,"
        " :output_tokens, :cost, :steps)",
        {
            **c.model_dump(),
            "steps": json.dumps([step.model_dump() for step in c.steps]),
        },
    )
    return {"status": "recorded"}


@app.get("/api/comparisons", operation_id="list_comparisons")
def list_comparisons(conn: Db) -> list[dict[str, Any]]:
    """List the latest batch of comparisons, in queue order."""
    rows = db.rows(
        conn,
        """SELECT k.* FROM comparisons k JOIN claims c USING (claim_id)
           WHERE k.batch = (SELECT batch FROM comparisons
                            ORDER BY comparison_id DESC LIMIT 1)
           ORDER BY c.position, k.implementation""",
    )
    return [{**row, "steps": json.loads(row["steps"])} for row in rows]


def queue_run_exists(conn: Connection, run_id: int) -> None:
    """Raise 404 for an unknown queue run."""
    if db.row(conn, "SELECT 1 FROM queue_runs WHERE run_id = :id", id=run_id):
        return
    raise HTTPException(404, f"Queue run {run_id} not found")


@app.post("/api/queue-runs", operation_id="start_queue_run")
def start_queue_run(run: QueueRun, conn: Db) -> dict[str, int]:
    """Start a run of the queue agent, capped at a number of claims."""
    row = (
        db.row(
            conn,
            "INSERT INTO queue_runs (implementation, model, cap)"
            " VALUES (:implementation, :model, :cap) RETURNING run_id",
            **run.model_dump(),
        )
        or {}
    )
    return {"run_id": row["run_id"]}


@app.post("/api/queue-runs/{run_id}/todos", operation_id="write_todos")
def write_todos(run_id: int, todos: Todos, conn: Db) -> dict[str, str]:
    """Replace a queue run's to-do list with the agent's latest one."""
    queue_run_exists(conn, run_id)
    db.run(conn, "DELETE FROM todos WHERE run_id = :run_id", {"run_id": run_id})
    if todos.todos:
        db.run(
            conn,
            "INSERT INTO todos (run_id, position, claim_id, text, status)"
            " VALUES (:run_id, :position, :claim_id, :text, :status)",
            [
                {"run_id": run_id, "position": i, **todo.model_dump()}
                for i, todo in enumerate(todos.todos)
            ],
        )
    return {"status": "recorded"}


@app.post("/api/queue-runs/{run_id}/finish", operation_id="finish_queue_run")
def finish_queue_run(run_id: int, end: QueueRunEnd, conn: Db) -> dict[str, str]:
    """Record how a queue run ended: its summary for the handlers and its cost."""
    queue_run_exists(conn, run_id)
    db.run(
        conn,
        "UPDATE queue_runs SET status = :status, summary = :summary,"
        " input_tokens = :input_tokens, output_tokens = :output_tokens, cost = :cost,"
        " finished_at = CURRENT_TIMESTAMP WHERE run_id = :run_id",
        {"run_id": run_id, **end.model_dump()},
    )
    return {"status": end.status}


@app.get("/api/queue-runs/latest", operation_id="get_latest_queue_run")
def get_latest_queue_run(conn: Db) -> dict[str, Any] | None:
    """Get the latest queue run with its to-do list, or null before the first."""
    run = db.row(conn, "SELECT * FROM queue_runs ORDER BY run_id DESC LIMIT 1")
    if run is None:
        return None
    todos = db.rows(
        conn,
        "SELECT claim_id, text, status FROM todos WHERE run_id = :run_id"
        " ORDER BY position",
        run_id=run["run_id"],
    )
    return {**run, "todos": todos}
