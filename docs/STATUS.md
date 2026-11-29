# Status

The claims pilot from `docs/PLAN.md`, being built phase by phase.

## Built

- `backend/`: FastAPI on SQLite. The database is seeded from `data/` (never `data/evals/`) on first start, at `backend/undercover.db` or the path in `UNDERCOVER_DB`. Read operations for the queue, a claim, a policy with its plan, a customer's claim history, the policy wording and the handlers. Write operations to start a claim, record the agent's steps, record a decision, pay, sign off and record a run's stats. A payout over $1,000 (from `data/company.json`) is refused until a handler signs off. The agent's instructions are in `backend/instructions.md`, served read only.
- `agent/`: still the hello-world skeleton.
- `dashboard/`: still the hello-world skeleton.

## Commands

- `npm run dev`: start the backend and the dashboard
- `npm run check`: run every check
- `uv run -m backend.seed`: rebuild the database from `data/`
