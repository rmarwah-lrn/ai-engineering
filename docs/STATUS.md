# Status

The claims pilot from `docs/PLAN.md` is built: all eleven phases. The harness from `docs/PLAN_HARNESS.md` is under way: phases 1 and 2 of 6 are done.

## What's built

- `backend/`: FastAPI on SQLite. The database is seeded from `data/` (never `data/evals/`) on first start, at `backend/undercover.db` or the path in `UNDERCOVER_DB`. It serves the queue, each claim, a policy with its plan, a customer's claim history (no contact details), the policy wording and the claims manual section by section (a list of sections, a search over both documents and one section at a time), the handlers and the agent's instructions (`backend/instructions.md`). It summarizes the queue (`GET /api/summary`): claims by status, decisions, money approved, paid and waiting for sign-off, and the agent's runs for each implementation. It records dry runs of each implementation for comparison and lists the latest batch (`GET /api/comparisons`). It records the agent's steps (each a model call, tool call or note, with its time, and tokens and cost for model calls), decisions, failed attempts (a claim whose run fails goes back in the queue; after a second failure it is left for a handler), payments, sign-offs and run stats. A payout over $1,000 (from `data/company.json`) is refused until a handler signs off, whatever the agent does.
- `agent/`: the UnderCover Agent, in two implementations that share one set of tools. `agent/api.py` holds the tools over the backend's API, with no framework. The agent looks up the sections of the wording and the manual it needs rather than reading whole documents, and each section it reads is recorded as a step of its own. `agent/langchain_agent.py` runs them on LangChain's `create_agent` (the default), and `agent/openai_agent.py` on the OpenAI Agents SDK. Model calls retry with backoff when rate limited. If a run fails anyway, the agent records a step saying why and the attempt is counted: the claim goes back in the queue as waiting, or after a second failure it is left for a handler. `uv run -m agent` carries on with the next claim, and first releases any claim a stopped run left in progress. `agent/compare.py` dry-runs both implementations on the same claims: the agent reads each claim as if no one had worked it, and its decision and payment are only captured, so the queue is untouched. Each model call and tool call is recorded as a timed step, with the model call's tokens and cost, through each framework's hooks, and each run's implementation, model, time, tokens and cost are recorded with the claim.
- `dashboard/`: React on the brand in `docs/BRAND.md`, in light and dark mode. The queue, with a summary at the top (claims by status, decisions, money, and runs, time, tokens and cost for each implementation), and each claim's status (waiting, in progress, waiting for sign-off, decided or left for a handler) and decision. Each claim in full: the decision with its payout, reasons and policy section, the run stats, a timeline of the agent's steps (model and tool calls with time, tokens and cost, and totals; a tool's result opens on click), the story, items and documents, the policy and plan, the claim history. A claim page follows the agent live, polling every two seconds until the run's stats arrive. A claim waiting for sign-off has a panel where a handler signs off and pays it. The Compare page shows the latest comparison: each claim with the two implementations' decisions side by side (open one for its reasons and stats), whether they agree, and totals for each implementation. The Instructions page shows the agent's instructions, read only.
- `e2e/`: Playwright tests that start their own backend (port 8001, with a database seeded fresh each run) and dashboard (port 5174), so they never touch the development data. They play the agent's part through the API and never call a model.

## Commands

- `npm run dev`: start the backend (port 8000) and the dashboard (http://localhost:5173)
- `npm run check`: run every check
- `uv run -m backend.seed`: rebuild the database from `data/`, clearing every decision
- `uv run -m agent`: work every waiting claim in queue order (the backend must be running)
- `uv run -m agent CLM-1001`: work one claim
- `uv run -m agent.compare`: dry-run both implementations on every claim and show the result on the Compare page; `uv run -m agent.compare CLM-1001 CLM-1002` compares some

`MODEL_NAME` in `.env` chooses the model, such as `openrouter/free`; the default is `openai/gpt-6-luna` with low reasoning effort. `AGENT_IMPL` chooses the implementation: `langchain` (the default) or `openai`, such as `AGENT_IMPL=openai uv run -m agent CLM-1002` (in PowerShell, set `$env:AGENT_IMPL="openai"` first).

## Not built yet

Scoring the agent against the handlers' decisions in `data/evals/`, which comes with the evaluations on Week 2 Day 4.
