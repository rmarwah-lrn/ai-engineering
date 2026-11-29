"""The agent's view of UnderCover: the backend's API, with no agent framework."""

from typing import Any, Literal

import httpx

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


def get_policy_wording() -> str:
    """Get the policy wording, the contract that decisions follow."""
    return fetch("/policy-wording")["text"]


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


def pay_claim(claim_id: str, amount: float) -> str:
    """Pay an approved claim exactly its payout, in US dollars."""
    return call("POST", f"/claims/{claim_id}/payment", {"amount": amount}).text


TOOLS = [
    get_claim,
    get_policy,
    get_claim_history,
    get_policy_wording,
    record_decision,
    pay_claim,
]


def get_instructions() -> str:
    """Get the agent's instructions from the backend."""
    return fetch("/instructions")["text"]


def waiting_claims() -> list[str]:
    """Return the ids of the waiting claims, in queue order."""
    return [c["claim_id"] for c in fetch("/claims") if c["status"] == "waiting"]


def start_claim(claim_id: str) -> None:
    """Mark a claim as in progress."""
    send(f"/claims/{claim_id}/start")


def release_claim(claim_id: str) -> None:
    """Put a claim back in the queue after a failed run, if it has no decision."""
    call("POST", f"/claims/{claim_id}/release")


def record_step(claim_id: str, step: dict[str, Any]) -> None:
    """Record one step of the agent's work: a model call, a tool call or a note."""
    send(f"/claims/{claim_id}/steps", step)


def record_run(claim_id: str, run: dict[str, Any]) -> None:
    """Record a run's implementation, model, time, tokens and cost."""
    send(f"/claims/{claim_id}/runs", run)
