# Status

The claims pilot from `docs/PLAN.md`, being built phase by phase.

## Built

- `backend/`: FastAPI on SQLite. The database is seeded from `data/` (never `data/evals/`) on first start, at `backend/undercover.db` or the path in `UNDERCOVER_DB`. Read operations for the queue, a claim, a policy with its plan, a customer's claim history, the policy wording and the handlers. Write operations to start a claim, record the agent's steps, record a decision, pay, sign off and record a run's stats. A payout over $1,000 (from `data/company.json`) is refused until a handler signs off. The agent's instructions are in `backend/instructions.md`, served read only.
- `agent/`: the UnderCover Agent, in two implementations. `agent/api.py` holds the tools over the backend's API with no framework; `agent/langchain_agent.py` runs them on `create_agent`, and `agent/openai_agent.py` runs the same tools on the OpenAI Agents SDK. Each tool call and the final reply are recorded as steps, and each run's implementation, model, time, tokens and cost are recorded with the claim.
- `dashboard/`: React on the brand in `docs/BRAND.md`, in light and dark mode. The queue with each claim's status and decision, and each claim in full: the decision with its payout, reasons and policy section, the story, items and documents, the policy and plan, and the claim history. A claim page follows the agent live, polling every two seconds until the run's stats arrive, and shows each run's implementation, model, time, tokens and cost. A claim waiting for sign-off has a panel where a handler signs off and pays it. The Instructions page shows the agent's instructions, read only.

## Commands

- `npm run dev`: start the backend and the dashboard
- `npm run check`: run every check
- `uv run -m backend.seed`: rebuild the database from `data/`
- `uv run -m agent`: work every waiting claim in queue order (the backend must be running)
- `uv run -m agent CLM-1001`: work one claim

`MODEL_NAME` in `.env` chooses the model, such as `openrouter/free`; the default is `openai/gpt-6-luna` with low reasoning effort. `AGENT_IMPL` chooses the implementation: `langchain` (the default) or `openai`, such as `AGENT_IMPL=openai uv run -m agent CLM-1002`.
