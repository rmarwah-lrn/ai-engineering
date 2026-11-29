# Plan: the claims pilot

The pilot from `docs/SPEC.md`: a backend that holds the claims queue, the UnderCover Agent that decides claims through the backend's API, and a dashboard where the handlers watch the queue, read decisions, follow the agent step by step and sign off large payouts.

## Approach

- **The backend owns all state and every rule.** It seeds a SQLite database from `data/` and is the only thing that touches it. The $1,000 sign-off rule lives in the payment operation, so it holds whatever the agent does.
- **The agent reaches everything through the API.** Its tools wrap backend operations one-to-one, and it fetches its instructions from the backend. It has no file access, so it can't see `data/evals/`.
- **The backend never reads `data/evals/`.** The seeder names the files it loads, and a test checks that no evals data reaches the database.
- **Statuses** are `waiting`, `in_progress`, `awaiting_signoff` and `decided`. The seed data's `open` maps to `waiting`. A referred claim is `decided` with the decision `refer`.
- **Steps** are the agent's progress log: each tool call it makes and its final reply, posted to the backend as they happen and polled by the dashboard.
- **Two agent implementations.** Beyond the spec, at the student's request: alongside LangChain's `create_agent` (the spec's choice and the default), a second implementation on the OpenAI Agents SDK, also on OpenRouter, as a lighter-weight comparison. Both share one framework-free module for the tools and the instructions, so only the loop differs. `AGENT_IMPL` chooses between them (`langchain` by default, or `openai`), the way `MODEL_NAME` chooses the model. Later briefs build on the LangChain agent; the OpenAI one is a pilot baseline. Durable execution with Temporal waits for Week 2 Day 3.
- **Run stats.** Beyond the spec, at the student's request: each time the agent works a claim, it records the implementation, the model, the time taken, the tokens and the cost, which OpenRouter reports on every response. The claim page shows them, and the command line prints a total when it finishes. Correctness against `data/evals/` is not part of this; it comes with the evaluations on Week 2 Day 4.
- **Standard library first.** `sqlite3` rather than an ORM, and plain React state rather than a router or a data-fetching library. The only new dependency is `openai-agents`.

## The API

Every operation has an `operation_id`, a one-line docstring and no optional inputs.

| Method and path | `operation_id` | Used by |
|---|---|---|
| `GET /api/health` | `health` | dashboard |
| `GET /api/claims` | `list_claims` | dashboard, agent CLI |
| `GET /api/claims/{claim_id}` | `get_claim` | dashboard, agent |
| `GET /api/policies/{policy_id}` | `get_policy` | dashboard, agent |
| `GET /api/customers/{customer_id}/history` | `get_claim_history` | dashboard, agent |
| `GET /api/policy-wording` | `get_policy_wording` | agent |
| `GET /api/instructions` | `get_instructions` | dashboard, agent |
| `GET /api/handlers` | `list_handlers` | dashboard |
| `POST /api/claims/{claim_id}/start` | `start_claim` | agent |
| `GET /api/claims/{claim_id}/steps` | `list_steps` | dashboard |
| `POST /api/claims/{claim_id}/steps` | `record_step` | agent |
| `POST /api/claims/{claim_id}/decision` | `record_decision` | agent |
| `POST /api/claims/{claim_id}/payment` | `pay_claim` | agent |
| `POST /api/claims/{claim_id}/runs` | `record_run` | agent |
| `POST /api/claims/{claim_id}/sign-off` | `sign_off` | dashboard |

- `get_policy` returns the policy with its plan's limits and the add-ons' details, so the agent has the numbers it needs in one call.
- `get_claim_history` returns only the customer's earlier claims, not their contact details, so the agent sees no more personal data than the decision needs.
- `record_decision` takes the decision (`approve`, `decline` or `refer`), the payout, the reasons and the policy section. An approval over $1,000 moves the claim to `awaiting_signoff`; anything else moves it to `decided`.
- `pay_claim` takes the amount. It refuses (409) unless the claim is approved and the amount matches the payout, and for a payout over $1,000 unless a handler has signed off.
- `sign_off` takes a handler id, records the sign-off, pays the approved payout and moves the claim to `decided`.
- `record_run` takes the implementation, the model, the seconds taken, the input and output tokens and the cost in dollars. `get_claim` returns the claim's runs.

## Phase 1: Backend data and read operations

Build the SQLite schema and a seeder that loads `claims.json`, `policies.json`, `customers.json`, `plans.json`, `handlers.json`, `company.json` and `policy_wording.md`. The backend seeds the database on startup if it doesn't exist; `uv run -m backend.seed` rebuilds it. The path comes from `UNDERCOVER_DB`, by default `backend/undercover.db` (already ignored by git). Add the read operations: `list_claims`, `get_claim`, `get_policy`, `get_claim_history`, `get_policy_wording` and `list_handlers`.

- [x] `uv run -m backend.seed` creates the database with 25 claims, all `waiting`.
- [x] `GET /api/claims` returns 25 claims in queue order, CLM-1001 first, each with its id, type, summary, amount claimed and status.
- [x] `GET /api/claims/CLM-1001` returns the story, the three items and the four documents.
- [x] `GET /api/policies/POL-2001` returns the Premium plan with its $50.00 deductible and its limits.
- [x] `GET /api/customers/CUS-3001/history` returns CLM-0412 and no email, phone or address.
- [x] `GET /api/claims/CLM-9999` returns 404.
- [x] A test checks that nothing from `data/evals/` is in the database.
- [x] Every route has an `operation_id` and a one-line docstring, checked by a test over the OpenAPI schema.
- [x] `npm run check:python` passes.

## Phase 2: Decisions, payments and sign-off

Add the instructions and the write operations: `get_instructions`, `start_claim`, `record_step`, `list_steps`, `record_decision`, `pay_claim`, `sign_off` and `record_run`. The instructions live in `backend/instructions.md`: decide from the policy wording alone, work out the payout from the plan's limits and deductibles, and give the reasons in two or three sentences with the policy section.

- [x] `POST /api/claims/CLM-1001/start` moves the claim to `in_progress`.
- [x] Two steps posted to CLM-1001 come back from `GET /api/claims/CLM-1001/steps` in order.
- [x] Recording an approval of $420.00 moves the claim to `decided`, and `pay_claim` with $420.00 succeeds.
- [x] Recording an approval of $1,250.00 moves the claim to `awaiting_signoff`, and `pay_claim` with $1,250.00 returns 409.
- [x] After `sign_off` by HND-01 that claim is `decided`, paid $1,250.00, with the handler's id recorded.
- [x] `pay_claim` returns 409 for a declined claim, a referred claim and an amount that differs from the payout.
- [x] `record_decision` rejects a decision other than approve, decline or refer (422).
- [x] `GET /api/instructions` returns the text of `backend/instructions.md`.
- [x] A run recorded on CLM-1001 with its implementation, model, seconds, tokens and cost comes back in `GET /api/claims/CLM-1001`.
- [x] `npm run check:python` passes.

## Phase 3: The UnderCover Agent on LangChain

Replace the hello-world agent. `agent/api.py` holds the framework-free part: the tools as plain functions over `get_claim`, `get_policy`, `get_claim_history`, `get_policy_wording`, `record_decision` and `pay_claim`, fetching the instructions, and recording steps and runs. `agent/langchain_agent.py` wraps those tools for `create_agent`. `run(claim_id, thread_id)` in `agent/main.py` fetches the instructions from the backend, calls `start_claim`, and runs the implementation named in `AGENT_IMPL`, with a callback that posts each tool call and the final reply to `record_step`. When the claim is done, `run` adds up the tokens and cost from every model response, times the whole run, and calls `record_run`. `agent/__main__.py` adds the command line: `uv run -m agent` works every waiting claim in queue order, and `uv run -m agent CLM-1001` works one. Both print each claim's decision, time and cost, and the totals.

- [x] Unit tests with a stub model, against the real backend app through `TestClient`, walk a claim from `waiting` to `decided` with its steps recorded.
- [x] A stub-model test where the agent approves $1,250.00 and then calls `pay_claim` leaves the claim `awaiting_signoff` and unpaid.
- [x] A test checks that the agent's tools only call `/api/` routes.
- [x] A stub-model test with scripted token usage records a run with the summed tokens and cost and the model's name.
- [x] `uv run -m agent CLM-1001` against the running backend and the real model decides the claim, with a decision, a payout, reasons and a policy section shown by `GET /api/claims/CLM-1001`, and prints its time and a cost above $0.00.
- [x] `npm run check:python` passes.

## Phase 4: The UnderCover Agent on the OpenAI Agents SDK

Add `openai-agents` with `uv add`. `agent/openai_agent.py` runs the same tools from `agent/api.py` as an OpenAI Agents SDK `Agent`, on OpenRouter through an OpenAI-compatible client, with the model from `MODEL_NAME`. Run hooks post each tool call and the final reply to `record_step`, and the token usage feeds the same run stats. The SDK's tracing to OpenAI is turned off, since the key is OpenRouter's. `AGENT_IMPL=openai` selects it. Add it to `docs/TECH_STACK.md` as the comparison implementation.

- [x] The Phase 3 stub-model tests run against both implementations and pass: waiting to decided with steps, the blocked $1,250.00 payment, and the recorded run.
- [x] `AGENT_IMPL=openai uv run -m agent CLM-1002` against the running backend and the real model decides the claim, and `GET /api/claims/CLM-1002` shows a run with the implementation `openai`.
- [x] An unknown `AGENT_IMPL` stops with a message naming the two choices.
- [x] `npm run check:python` passes.

## Phase 5: Dashboard, the queue and a claim

Build the brand from `docs/BRAND.md`: Instrument Sans, Instrument Serif and JetBrains Mono from Google Fonts, the colors, light and dark modes, rounded panels with no outline. The queue page lists every claim with its status shown in color: waiting in Coral, in progress in Marigold, waiting for sign-off in Cerulean, decided in Sea Green. Selecting a claim opens it in full: the story, the items, the documents, the policy and plan, the claim history, and the agent's decision with its payout, reasons and policy section.

- [x] vitest tests cover the queue, the status labels, a claim with a decision and a claim without one.
- [x] Money shows as US dollars, such as $1,250.00.
- [x] In the browser, with the Playwright MCP server, the queue shows 25 claims and CLM-1001 opens in full.
- [x] The page looks right in both light and dark mode.
- [x] `npm run check:ts` passes.

## Phase 6: Dashboard, live steps, sign-off and instructions

The claim page polls the steps every two seconds while the claim is `in_progress`, and shows them in order. A claim `awaiting_signoff` shows a sign-off panel: choose a handler and sign off, and the claim moves to `decided` and shows as paid. A separate page shows the agent's instructions, read only. The claim page shows each run's implementation, model, time taken, tokens and cost.

- [x] vitest tests cover the steps list, the sign-off panel, the run stats and the instructions page.
- [x] In the browser, steps appear on a claim while `uv run -m agent` works it.
- [x] In the browser, a claim waiting for sign-off can be signed off and then shows as paid.
- [x] The instructions page shows the text of `backend/instructions.md`, with no way to edit it.
- [x] `npm run check:ts` passes.

## Phase 7: End-to-end tests and handover

Playwright starts its own backend and dashboard on separate ports with a throwaway database, so the tests never touch the development data and never call a model. They play the agent's part through the API.

- [x] e2e: the queue shows 25 claims.
- [x] e2e: a claim given an approval through the API shows its decision, payout, reasons and policy section.
- [x] e2e: a claim approved at $1,250.00 shows as waiting for sign-off, and signing off moves it to decided and paid.
- [x] e2e: the instructions page shows the instructions.
- [x] e2e: a run recorded through the API shows its implementation, model, time, tokens and cost on the claim page.
- [x] `docs/STATUS.md` describes what's built and lists every command: `npm run dev`, `npm run check`, `uv run -m backend.seed`, `uv run -m agent`, `uv run -m agent CLM-1001`, and how `AGENT_IMPL` and `MODEL_NAME` choose the implementation and the model.
- [x] `npm run check` passes.

## Phase 8: Recovering from a failed run

Added after the pilot, at the student's request. The first full run of the queue stopped on OpenRouter's limit for new accounts (20 requests a minute for the model) and left CLM-1011 stuck `in_progress`. The model calls now retry with backoff when they are rate limited: up to 10 retries in both implementations, which spans about a minute. When a run fails anyway, the agent records a step saying why, and the backend's new `release_claim` operation (`POST /api/claims/{claim_id}/release`) moves the claim back to `waiting` so it can be worked again. `uv run -m agent` then carries on with the next claim, and its totals say how many failed.

- [x] `release_claim` moves an `in_progress` claim back to `waiting` and keeps its steps; it returns 409 for a claim that is waiting, decided or waiting for sign-off.
- [x] Both implementations retry a rate-limited model call up to 10 times, checked by a test of each model's settings.
- [x] A stub-model test where the model fails partway through, for each implementation, leaves the claim `waiting` with a step saying why.
- [x] A command-line test where one claim fails and the next succeeds prints both and reports one failure in the totals.
- [x] CLM-1011 is released through the API, and `uv run -m agent` works the rest of the queue against the real model.
- [x] `npm run check` passes.

## Phase 9: A timeline of each run

Added at the student's request, for observability inside a run. Every step gets a kind (`model`, `tool` or `note`), its duration, and, for a model call, its tokens and cost. Both implementations record each model call as a step (what it asked for: which tools, or the final reply) as well as each tool call, timed from the framework's start and end hooks. `record_step` takes all of these. The database gains the new step columns on startup, keeping the existing development data. The claim page shows the steps as a timeline: kind, what happened, time, tokens and cost, with the run's totals.

- [x] `record_step` stores and `list_steps` returns each step's kind, seconds, tokens and cost.
- [x] Starting the backend on a database from before this phase adds the columns and keeps its claims, decisions and steps.
- [x] Stub-model tests for both implementations record model steps with the scripted tokens and cost, and tool steps with a duration, in order.
- [x] vitest covers the timeline: model and tool steps, their time, tokens and cost.
- [x] In the browser, a claim worked by the real agent shows its timeline.
- [x] `npm run check` passes.

## Phase 10: The queue summary

A summary at the top of the queue page, from a new `get_queue_summary` operation (`GET /api/summary`): the claims in each status, the decisions (approve, decline, refer), the total approved, paid and waiting for sign-off, and the agent's runs for each implementation: runs, total and average time, tokens and cost.

- [x] `GET /api/summary` on a fresh database shows 25 waiting claims and no runs; after a decision, a payment and a run it shows them.
- [x] vitest covers the summary panel.
- [x] In the browser, the summary on the development data matches the queue below it.
- [x] `npm run check` passes.

## Phase 11: Head-to-head comparison of the two implementations

`uv run -m agent.compare` runs both implementations on every claim in the queue, or `uv run -m agent.compare CLM-1001 CLM-1002` on some, as dry runs. In a dry run the agent reads the claim through the API as usual, but `record_decision` and `pay_claim` only capture what the agent decided and change nothing, so the queue, its decisions and its payments are untouched. Each dry run is recorded with the new `record_comparison` operation (`POST /api/comparisons`): the implementation, model, decision, payout, reasons, policy section, time, tokens, cost and timeline. `list_comparisons` (`GET /api/comparisons`) returns the latest batch. A Compare page in the dashboard shows each claim with the two implementations side by side, whether they agree, and totals for each: decisions, agreement, time, tokens and cost. Scoring against the handlers' decisions stays for Week 2 Day 4.

- [x] A stub-model test runs a comparison of one claim with both implementations and leaves the claim's status, decision, payments, steps and runs unchanged.
- [x] The comparison records both implementations' decisions, payouts, stats and timelines, and `GET /api/comparisons` returns the latest batch only.
- [x] vitest covers the Compare page: side by side, agreement, totals.
- [x] e2e: comparisons recorded through the API show on the Compare page.
- [x] `uv run -m agent.compare` against the real model compares the whole queue, and the Compare page shows it.
- [x] `npm run check` passes.
