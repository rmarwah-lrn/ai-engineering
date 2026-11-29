# Status

The claims pilot from `docs/PLAN.md`, being built phase by phase.

## Built

- `backend/`: FastAPI on SQLite. The database is seeded from `data/` (never `data/evals/`) on first start, at `backend/undercover.db` or the path in `UNDERCOVER_DB`. Read operations for the queue, a claim, a policy with its plan, a customer's claim history, the policy wording and the handlers.
- `agent/`: still the hello-world skeleton.
- `dashboard/`: still the hello-world skeleton.

## Commands

- `npm run dev`: start the backend and the dashboard
- `npm run check`: run every check
- `uv run -m backend.seed`: rebuild the database from `data/`
