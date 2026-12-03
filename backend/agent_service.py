"""The backend's calls to the agent's service, the only way the backend and the
dashboard reach the agent: UNDERCOVER_AGENT, or http://127.0.0.1:8002."""

import logging
import os
from typing import Any

import httpx
from fastapi import HTTPException

DEFAULT_AGENT = "http://127.0.0.1:8002"
AGENT_TIMEOUT = 5
NOT_RUNNING = (
    "The agent's service isn't running, so nothing was started. "
    "Start it with npm run dev."
)
logger = logging.getLogger("uvicorn.error")


def client() -> httpx.Client:
    """Return a client for the agent's service."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT), timeout=AGENT_TIMEOUT
    )


def resume(claim_id: str) -> None:
    """Ask the agent's service to pick a signed-off claim back up and pay it.

    The sign-off stands if the agent can't be reached: its next dispatch picks the
    claim up.
    """
    try:
        with client() as agent:
            agent.post(f"/api/claims/{claim_id}/resume").raise_for_status()
    except httpx.HTTPError as error:
        logger.warning("The agent's service didn't take %s: %s", claim_id, error)


def start(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Ask the agent's service to start a dispatch or an evaluation.

    It answers at once. A refusal, such as a run already going, is passed on, and
    a service that can't be reached is a 503.
    """
    try:
        with client() as agent:
            response = agent.post(path, json=body)
    except httpx.HTTPError as error:
        raise HTTPException(503, NOT_RUNNING) from error
    if response.is_error:
        raise HTTPException(response.status_code, response.json()["detail"])
    return response.json()
