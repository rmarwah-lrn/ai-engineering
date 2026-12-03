"""The agent's service, its entry point beside the app: uv run -m uvicorn
agent.service:app --port 8002. The backend calls it to start a dispatch, and after
each sign-off, when it picks that claim back up from where the graph stopped and
pays it. Only one dispatch or evaluation runs at a time."""

import logging
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field

from agent import api, checkpoints, dispatcher, harness, tracing

BUSY = "A dispatch or evaluation is already running. Wait for it to finish."
# npm run dev starts the backend beside the service, so wait for it a while.
BACKEND_WAIT_SECONDS = 60
logger = logging.getLogger("uvicorn.error")


def stop_running_runs() -> None:
    """Mark any run a stopped service left running as stopped, once the backend
    answers."""
    for _ in range(BACKEND_WAIT_SECONDS):
        try:
            api.send("/dispatches/stop-running")
            return
        except httpx.HTTPError:
            time.sleep(1)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Open the checkpointer at startup, so a sign-off is paid within seconds, and
    mark any run left running as stopped. No run can start before that's done."""
    checkpoints.saver()
    with running:
        stop_running_runs()
    yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)

# Where the claim agent's model comes from; tests put a stub here.
models = harness.Models()
# Held while a dispatch or evaluation runs.
running = threading.Lock()


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the agent's service is running."""
    return {"status": "ok"}


@app.post("/api/claims/{claim_id}/resume", operation_id="resume_claim")
def resume_claim(claim_id: str, background: BackgroundTasks) -> dict[str, str]:
    """Pick a signed-off claim back up and pay it, without waiting for the payment."""
    background.add_task(resume, claim_id)
    return {"status": "resuming"}


def resume(claim_id: str) -> None:
    """Carry on with a claim that is in progress after its sign-off."""
    print(harness.carry_on(claim_id, models.claim(claim_id)))
    tracing.flush()


class NewDispatch(BaseModel):
    n: int = Field(ge=1, le=dispatcher.MAX_AGENTS)


@app.post("/api/dispatches", operation_id="start_dispatch")
def start_dispatch(new: NewDispatch) -> dict[str, str]:
    """Start a dispatch with N claim agents at once, answering at once."""
    in_background(lambda: dispatcher.dispatch(new.n, models, print))
    return {"status": "starting"}


class NewEvaluation(BaseModel):
    n: int = Field(ge=1, le=dispatcher.MAX_AGENTS)
    evaluation_set: Literal["evaluation", "held_out"]
    tiny: bool


@app.post("/api/evaluations", operation_id="start_evaluation")
def start_evaluation(new: NewEvaluation) -> dict[str, str]:
    """Start an evaluation of a labelled set with N claim agents, answering at once."""
    in_background(
        lambda: dispatcher.evaluate(new.n, new.evaluation_set, new.tiny, models, print)
    )
    return {"status": "starting"}


def in_background(work: Callable[[], object]) -> None:
    """Run a dispatch or evaluation in a thread of its own, or refuse with a 409
    while one is running."""
    if not running.acquire(blocking=False):
        raise HTTPException(409, BUSY)

    def run() -> None:
        try:
            work()
        except Exception:  # the run is marked stopped; the log says why
            logger.exception("A dispatch or evaluation stopped")
        finally:
            tracing.flush()
            running.release()

    threading.Thread(target=run, daemon=True).start()
