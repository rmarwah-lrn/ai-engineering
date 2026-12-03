# Tech stack

- `backend/`: FastAPI on SQLAlchemy Core, so each query is written once for both databases: Postgres on Supabase when `DATABASE_URL` is in its environment (the session pooler, with every table in the `undercover` schema and at most 4 connections), SQLite otherwise, as in the tests. Every API operation has an `operation_id`, a one-line docstring and no optional inputs. Paying a claim is a separate operation that takes the amount. The payout rules (`backend/payout.py`) take the approval limit from `data/company.json`. A repeat of a decision or payment already recorded returns the claim. After a sign-off the backend calls the agent's service, without waiting for the payment.
- `agent/`: four parts.
  - The claim agent is a hand-written LangGraph graph (`agent/claim_graph.py`): an agent node and a tools node in a loop, then settle, an approval node that waits with `interrupt()` when the backend says a payout needs a sign-off, and a pay node. The nodes record every step on the claim, return refusals to the model and stop at 30 model calls. Progress is saved after every step with LangGraph's synchronous Postgres checkpointer in the same Supabase schema (`durability="sync"`), or its SQLite checkpointer on a local file without `DATABASE_URL`. Each attempt at a claim has its own thread, such as `CLM-1001-attempt-1`.
  - The queue agent stays on LangChain's `create_agent`, with a harness of our own in plain Python (`agent/harness.py`): it lists the waiting claims, keeps a to-do list and hands each claim to a fresh claim agent. Our code enforces the run's cap, counts failed attempts, checks for missed claims, carries on with claims a stopped run or a sign-off left in progress, and finishes a queue run that was stopped.
  - The tools (`agent/api.py`) reach claims, documents, the payout rules and the instructions only through the backend's API. The claim agent has no tool to pay.
  - The agent's service (`agent/service.py`), a small FastAPI app on `UNDERCOVER_AGENT` or `http://127.0.0.1:8002`, picks a claim back up after its sign-off.
  
  The agents use `deepseek/deepseek-v4.1-flash` with low reasoning effort by default, or the model in `MODEL_NAME`, such as `openrouter/free`. A second implementation on the OpenAI Agents SDK runs both agents with the same tools for comparison (`AGENT_IMPL=openai`); it has no checkpointer, so our code pays its approvals after its run, and a sign-off is paid directly. Every claim the graph works and every queue run are traced in Langfuse with its LangChain callback, one session per claim's thread, when the Langfuse keys are in `.env`.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The agent never sees `data/evals/`, which holds the answer key.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. `.env` holds `OPENROUTER_API_KEY`, `DATABASE_URL` and the Langfuse keys; the tests need none of them.
