"""The agent's service, its entry point beside the app: uv run -m uvicorn
agent.service:app --port 8002. The backend calls it after each sign-off, and it
picks that claim back up from where the graph stopped and pays it."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI

from agent import checkpoints, harness, tracing


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Open the checkpointer at startup, so a sign-off is paid within seconds."""
    checkpoints.saver()
    yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)

# Where the claim agent's model comes from; tests put a stub here.
models = harness.Models()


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
