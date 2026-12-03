"""The agent's view of UnderCover: the backend's API, with no agent framework."""

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from agent.usage import Step

BACKEND_URL = "http://localhost:8000"


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def call(method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
    """Call one backend operation, raising on a server error."""
    with backend() as client:
        response = client.request(method, f"/api{path}", json=body)
    if response.is_server_error:
        response.raise_for_status()
    return response


def fetch(path: str) -> Any:
    """Get a backend resource that must exist."""
    return call("GET", path).raise_for_status().json()


def send(path: str, body: dict[str, Any] | None = None) -> Any:
    """Post to a backend operation that must succeed."""
    return call("POST", path, body).raise_for_status().json()


def get_claim(claim_id: str) -> str:
    """Get a claim: the customer's story, the items claimed and the documents."""
    return call("GET", f"/claims/{claim_id}").text


def get_policy(policy_id: str) -> str:
    """Get a policy with its plan's limits and deductible, add-ons and trip."""
    return call("GET", f"/policies/{policy_id}").text


def get_claim_history(customer_id: str) -> str:
    """Get a customer's earlier claims."""
    return call("GET", f"/customers/{customer_id}/history").text


Document = Literal["policy_wording", "claims_manual"]


def list_sections(document: Document) -> str:
    """List the numbered sections of the policy wording or the claims manual."""
    return call("GET", f"/documents/{document}/sections").text


def search_documents(text: str) -> str:
    """Find the sections of the wording and the manual that mention some words."""
    return call("GET", f"/documents/search/{text}").text


def read_section(document: Document, section: str) -> str:
    """Read one section, by its number, of the policy wording or the claims manual."""
    return call("GET", f"/documents/{document}/sections/{section}").text


Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class PayoutLine(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        description="The total claimed for the line in US dollars, before any "
        "limits. For several items, the total for all of them"
    )
    quantity: int = Field(
        description="How many separate items the line holds, such as 3 for three "
        "shirts. A pair or a set is one item. 1 for an expense"
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "item: a belonging, or a pair or set that counts as one item. "
            "electronics: only a phone, tablet, laptop, camera or its lens, e-reader "
            "or smartwatch; any other device is an item. "
            "cash: cash that was lost or stolen. "
            "expense: any other cost with a receipt, such as a medical bill, a meal, "
            "a taxi, a fee or a prepaid trip cost. "
            "hotel: a hotel during a trip delay. "
            "meals_without_receipts: meals during a trip delay with no receipts."
        )
    )
    nights: int = Field(description="For a hotel, the number of nights; otherwise 0")
    hours: float = Field(
        description="For meals without receipts, the length of the delay in hours; "
        "otherwise 0"
    )


def calculate_payout(
    claim_id: str, benefit: Benefit, lines: list[PayoutLine], paid_by_others: float
) -> str:
    """Work out the payout on an approved claim with UnderCover's payout rules.

    Give the benefit the claim is paid under, the covered items and expenses, one
    for each line of the claim with any excluded ones left out, and anything a
    carrier, hotel or other party has paid or refunded for the same loss (0 if
    nothing). It returns the calculation, the payout and whether it needs a sign-off.
    """
    body = {
        "benefit": benefit,
        "lines": [PayoutLine.model_validate(line).model_dump() for line in lines],
        "paid_by_others": paid_by_others,
    }
    return call("POST", f"/claims/{claim_id}/payout", body).text


def record_decision(
    claim_id: str,
    decision: Literal["approve", "decline", "refer"],
    payout: float,
    reasons: str,
    policy_section: str,
) -> str:
    """Record the decision on a claim, once: approve with a payout, decline or refer.

    The payout is in US dollars and is 0 unless the claim is approved. The reasons
    are two or three sentences; the policy section names the part of the wording
    the decision rests on, such as "Section 3, Trip Delay".
    """
    body = {
        "decision": decision,
        "payout": payout,
        "reasons": reasons,
        "policy_section": policy_section,
    }
    return call("POST", f"/claims/{claim_id}/decision", body).text


TOOLS: list[Callable[..., str]] = [
    get_claim,
    get_policy,
    get_claim_history,
    list_sections,
    search_documents,
    read_section,
    calculate_payout,
    record_decision,
]


def read_claim(claim_id: str) -> dict[str, Any]:
    """Read a claim's status and decision."""
    return fetch(f"/claims/{claim_id}")


def pay(claim_id: str) -> str:
    """Pay an approved claim its payout. Paying is our code's step, not a tool."""
    payout = read_claim(claim_id)["decision"]["payout"]
    return call("POST", f"/claims/{claim_id}/payment", {"amount": payout}).text


def get_instructions(agent: Literal["queue", "claim"]) -> str:
    """Get the queue agent's or the claim agent's instructions from the backend."""
    return fetch("/instructions")[agent]


def waiting_claims() -> list[str]:
    """Return the ids of the waiting claims, in queue order."""
    return [c["claim_id"] for c in fetch("/claims") if c["status"] == "waiting"]


def start_claim(claim_id: str) -> None:
    """Mark a claim as in progress."""
    send(f"/claims/{claim_id}/start")


def release_claim(claim_id: str) -> str:
    """Count a failed run on a claim with no decision yet; return its status."""
    call("POST", f"/claims/{claim_id}/release")
    return fetch(f"/claims/{claim_id}")["status"]


def recover_stuck_claims() -> list[str]:
    """Release the claims a stopped run left in progress, counting an attempt."""
    stuck = [c["claim_id"] for c in fetch("/claims") if c["status"] == "in_progress"]
    for claim_id in stuck:
        note = Step("note", "Released: a run stopped while working on this claim")
        record_step(claim_id, asdict(note))
        release_claim(claim_id)
    return stuck


def record_step(claim_id: str, step: dict[str, Any]) -> None:
    """Record one step of the agent's work: a model call, a tool call or a note."""
    send(f"/claims/{claim_id}/steps", step)


def record_run(claim_id: str, run: dict[str, Any]) -> None:
    """Record a run's implementation, model, time, tokens and cost."""
    send(f"/claims/{claim_id}/runs", run)
