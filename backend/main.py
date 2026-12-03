"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from backend import db
from backend.payout import Benefit, Line, Payout, Rules


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Seed the database on startup if it doesn't exist yet, or upgrade it."""
    if not db.path().exists():
        db.seed()
    with db.connect() as conn:
        db.upgrade(conn)
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)

INSTRUCTIONS = Path(__file__).parent / "instructions"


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


@app.get("/api/summary", operation_id="get_queue_summary")
def get_queue_summary(conn: Db) -> dict[str, Any]:
    """Summarize the queue: statuses, decisions, money and the agent's runs."""
    statuses = dict.fromkeys(
        ("waiting", "in_progress", "awaiting_signoff", "decided", "needs_handler"), 0
    )
    for row in conn.execute("SELECT status, COUNT(*) AS n FROM claims GROUP BY status"):
        statuses[row["status"]] = row["n"]
    decisions = dict.fromkeys(("approve", "decline", "refer"), 0)
    for row in conn.execute(
        "SELECT decision, COUNT(*) AS n FROM decisions GROUP BY decision"
    ):
        decisions[row["decision"]] = row["n"]
    money = conn.execute(
        """SELECT
             COALESCE(SUM(CASE WHEN d.decision = 'approve' THEN d.payout END), 0)
               AS approved,
             COALESCE(SUM(d.paid_amount), 0) AS paid,
             COALESCE(SUM(CASE WHEN c.status = 'awaiting_signoff'
                          THEN d.payout END), 0) AS awaiting_signoff
           FROM decisions d JOIN claims c USING (claim_id)"""
    ).fetchone()
    runs = conn.execute(
        """SELECT implementation, COUNT(*) AS runs, SUM(seconds) AS seconds,
                  AVG(seconds) AS average_seconds, SUM(input_tokens) AS input_tokens,
                  SUM(output_tokens) AS output_tokens, SUM(cost) AS cost
           FROM runs GROUP BY implementation ORDER BY implementation"""
    ).fetchall()
    return {
        "statuses": statuses,
        "decisions": decisions,
        "money": dict(money),
        "runs": [dict(row) for row in runs],
    }


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, conn: Db) -> dict[str, Any]:
    """Get one claim in full, with its status, attempts, decision and runs."""
    claim = find(conn, "claims", "claim_id", claim_id)
    row = conn.execute(
        "SELECT status, attempts FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    runs = conn.execute(
        "SELECT * FROM runs WHERE claim_id = ? ORDER BY run_id", (claim_id,)
    ).fetchall()
    return {
        **claim,
        "status": row["status"],
        "attempts": row["attempts"],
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


Document = Literal["policy_wording", "claims_manual"]
DOCUMENT_NAMES: dict[str, str] = {
    "policy_wording": "Policy wording",
    "claims_manual": "Claims manual",
}
SEARCH_LINE = 200
MAX_ATTEMPTS = 2


def sections(conn: sqlite3.Connection, name: str) -> list[dict[str, str]]:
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
    rows = conn.execute("SELECT data FROM handlers ORDER BY handler_id").fetchall()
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


class Run(BaseModel):
    implementation: str
    model: str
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


def status_of(conn: sqlite3.Connection, claim_id: str) -> str:
    """Return a claim's status, or raise 404."""
    row = conn.execute(
        "SELECT status FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, f"{claim_id} not found")
    return row["status"]


def set_status(conn: sqlite3.Connection, claim_id: str, status: str) -> None:
    """Move a claim to a new status."""
    conn.execute("UPDATE claims SET status = ? WHERE claim_id = ?", (status, claim_id))


def approval_limit(conn: sqlite3.Connection) -> float:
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
    attempts = conn.execute(
        "UPDATE claims SET attempts = attempts + 1 WHERE claim_id = ?"
        " RETURNING attempts",
        (claim_id,),
    ).fetchone()["attempts"]
    status = "needs_handler" if attempts >= MAX_ATTEMPTS else "waiting"
    set_status(conn, claim_id, status)
    return {"status": status, "attempts": attempts}


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, conn: Db) -> list[dict[str, Any]]:
    """List the agent's steps on a claim, oldest first."""
    status_of(conn, claim_id)
    rows = conn.execute(
        "SELECT step_id, kind, text, seconds, input_tokens, output_tokens, cost,"
        " created_at FROM steps WHERE claim_id = ? ORDER BY step_id",
        (claim_id,),
    ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: str, step: Step, conn: Db) -> dict[str, str]:
    """Record one step of the agent's work: a model call, a tool call or a note."""
    status_of(conn, claim_id)
    conn.execute(
        "INSERT INTO steps (claim_id, kind, text, seconds, input_tokens,"
        " output_tokens, cost) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            claim_id,
            step.kind,
            step.text,
            step.seconds,
            step.input_tokens,
            step.output_tokens,
            step.cost,
        ),
    )
    return {"status": "recorded"}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision, conn: Db) -> dict[str, str]:
    """Record the decision on a claim: approve with a payout, decline or refer."""
    if status_of(conn, claim_id) not in ("waiting", "in_progress"):
        raise HTTPException(409, f"{claim_id} already has a decision")
    payout = round(decision.payout, 2) if decision.decision == "approve" else 0.0
    conn.execute(
        "INSERT INTO decisions (claim_id, decision, payout, reasons, policy_section)"
        " VALUES (?, ?, ?, ?, ?)",
        (
            claim_id,
            decision.decision,
            payout,
            decision.reasons,
            decision.policy_section,
        ),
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
    """Pay an approved claim its payout."""
    status_of(conn, claim_id)
    decision = decision_of(conn, claim_id)
    if decision is None or decision["decision"] != "approve":
        raise HTTPException(409, f"{claim_id} is not approved")
    if decision["paid_amount"] is not None:
        raise HTTPException(409, f"{claim_id} is already paid")
    if round(payment.amount, 2) != decision["payout"]:
        raise HTTPException(409, f"The amount must be the payout, {decision['payout']}")
    if decision["payout"] > approval_limit(conn) and not decision["signed_off_by"]:
        raise HTTPException(409, "This payout needs a handler's sign-off first")
    conn.execute(
        "UPDATE decisions SET paid_amount = payout WHERE claim_id = ?", (claim_id,)
    )
    return {"status": "paid", "amount": decision["payout"]}


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, signoff: SignOff, conn: Db) -> dict[str, Any]:
    """Sign off a payout over the approval limit and pay it."""
    if status_of(conn, claim_id) != "awaiting_signoff":
        raise HTTPException(409, f"{claim_id} is not waiting for sign-off")
    handler = find(conn, "handlers", "handler_id", signoff.handler_id)
    if not handler["can_approve_over_limit"]:
        raise HTTPException(403, f"{signoff.handler_id} cannot sign off this payout")
    conn.execute(
        "UPDATE decisions SET signed_off_by = ?, paid_amount = payout "
        "WHERE claim_id = ?",
        (signoff.handler_id, claim_id),
    )
    set_status(conn, claim_id, "decided")
    return {"status": "decided", "signed_off_by": signoff.handler_id}


@app.post("/api/claims/{claim_id}/runs", operation_id="record_run")
def record_run(claim_id: str, run: Run, conn: Db) -> dict[str, str]:
    """Record a run of the agent on a claim: its model, time, tokens and cost."""
    status_of(conn, claim_id)
    conn.execute(
        "INSERT INTO runs (claim_id, implementation, model, seconds, input_tokens,"
        " output_tokens, cost) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            claim_id,
            run.implementation,
            run.model,
            run.seconds,
            run.input_tokens,
            run.output_tokens,
            run.cost,
        ),
    )
    return {"status": "recorded"}


@app.post("/api/comparisons", operation_id="record_comparison")
def record_comparison(comparison: Comparison, conn: Db) -> dict[str, str]:
    """Record one dry run of an implementation on a claim, for comparison."""
    c = comparison
    status_of(conn, c.claim_id)
    conn.execute(
        "INSERT INTO comparisons (batch, claim_id, implementation, model, decision,"
        " payout, reasons, policy_section, seconds, input_tokens, output_tokens,"
        " cost, steps) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            c.batch,
            c.claim_id,
            c.implementation,
            c.model,
            c.decision,
            c.payout,
            c.reasons,
            c.policy_section,
            c.seconds,
            c.input_tokens,
            c.output_tokens,
            c.cost,
            json.dumps([step.model_dump() for step in c.steps]),
        ),
    )
    return {"status": "recorded"}


@app.get("/api/comparisons", operation_id="list_comparisons")
def list_comparisons(conn: Db) -> list[dict[str, Any]]:
    """List the latest batch of comparisons, in queue order."""
    rows = conn.execute(
        """SELECT k.* FROM comparisons k JOIN claims c USING (claim_id)
           WHERE k.batch = (SELECT batch FROM comparisons
                            ORDER BY comparison_id DESC LIMIT 1)
           ORDER BY c.position, k.implementation"""
    ).fetchall()
    return [{**dict(row), "steps": json.loads(row["steps"])} for row in rows]


def queue_run_exists(conn: sqlite3.Connection, run_id: int) -> None:
    """Raise 404 for an unknown queue run."""
    if conn.execute("SELECT 1 FROM queue_runs WHERE run_id = ?", (run_id,)).fetchone():
        return
    raise HTTPException(404, f"Queue run {run_id} not found")


@app.post("/api/queue-runs", operation_id="start_queue_run")
def start_queue_run(run: QueueRun, conn: Db) -> dict[str, int]:
    """Start a run of the queue agent, capped at a number of claims."""
    row = conn.execute(
        "INSERT INTO queue_runs (implementation, model, cap) VALUES (?, ?, ?)"
        " RETURNING run_id",
        (run.implementation, run.model, run.cap),
    ).fetchone()
    return {"run_id": row["run_id"]}


@app.post("/api/queue-runs/{run_id}/todos", operation_id="write_todos")
def write_todos(run_id: int, todos: Todos, conn: Db) -> dict[str, str]:
    """Replace a queue run's to-do list with the agent's latest one."""
    queue_run_exists(conn, run_id)
    conn.execute("DELETE FROM todos WHERE run_id = ?", (run_id,))
    conn.executemany(
        "INSERT INTO todos VALUES (?, ?, ?, ?, ?)",
        [
            (run_id, i, todo.claim_id, todo.text, todo.status)
            for i, todo in enumerate(todos.todos)
        ],
    )
    return {"status": "recorded"}


@app.post("/api/queue-runs/{run_id}/finish", operation_id="finish_queue_run")
def finish_queue_run(run_id: int, end: QueueRunEnd, conn: Db) -> dict[str, str]:
    """Record how a queue run ended: its summary for the handlers and its cost."""
    queue_run_exists(conn, run_id)
    conn.execute(
        "UPDATE queue_runs SET status = ?, summary = ?, input_tokens = ?,"
        " output_tokens = ?, cost = ?, finished_at = CURRENT_TIMESTAMP"
        " WHERE run_id = ?",
        (
            end.status,
            end.summary,
            end.input_tokens,
            end.output_tokens,
            end.cost,
            run_id,
        ),
    )
    return {"status": end.status}


@app.get("/api/queue-runs/latest", operation_id="get_latest_queue_run")
def get_latest_queue_run(conn: Db) -> dict[str, Any] | None:
    """Get the latest queue run with its to-do list, or null before the first."""
    run = conn.execute(
        "SELECT * FROM queue_runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    if run is None:
        return None
    todos = conn.execute(
        "SELECT claim_id, text, status FROM todos WHERE run_id = ? ORDER BY position",
        (run["run_id"],),
    ).fetchall()
    return {**dict(run), "todos": [dict(todo) for todo in todos]}
