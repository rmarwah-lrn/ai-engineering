"""The agent's view of UnderCover: the backend's API, with no agent framework."""

from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

import httpx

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
