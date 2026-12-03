# Plan: approvals that wait, and work that survives a restart

From the brief in `docs/DURABLE.md`. The plans for the pilot and the harness are finished and stay as they are.

SIDENOTE (from the brief): For consistency with the course, please read `labs/week2day3.ipynb` and build the solution in the same style as the lab. Where the lab and this brief differ, follow the brief.

## The approach

Today the claim agent is LangChain's `create_agent`, a graph LangChain builds for us: a model node and a tools node in a loop. The brief asks for that graph written by hand, as in the lab, with its own state, nodes and edges, so we can add what `create_agent` can't: a payment step, a pause for a handler, and a checkpoint after every step.

```
START ─► agent ──(tool calls)──► tools ─┐
           ▲                            │
           └────────────────────────────┘
           │ (no tool calls)
           ▼
        settle ──(approved, under the limit)──────────────► pay ─► END
           │──(waiting for sign-off)──► approval ─(signed)─► pay
           └──(declined, referred or no decision)──────────────► END
```

- **agent**: one model call with the claim tools, recorded as a step on the claim, as the callbacks do today.
- **tools**: runs the tools the model asked for and records each as a step (a section read stays a `read` step). A refusal from the backend, such as a second decision, goes back to the model as the tool's result, as today.
- **settle**: asks the backend where the claim stands after the agent's decision. The graph never applies the $1,000 limit itself; the backend says whether a claim needs a sign-off.
- **approval**: `interrupt()` until a handler signs off (Phase 5).
- **pay**: pays the approved payout through the backend. Paying is a step of the graph for every approval, so the claim agent loses its `pay_claim` tool.
- **At most 30 model calls:** the state counts them, and the 31st stops the run with an error, which counts a failed attempt as today.

The graph lives in a new module, `agent/claim_graph.py`. Its tools, its pay step and the function that records a step are passed in, so `agent/compare.py` can still dry-run it with captured decisions and payments. The queue agent stays on `create_agent` (the brief), and the harness from `docs/PLAN_HARNESS.md` hands each claim to the graph exactly as it hands it to `create_agent` today.

**Order of the work.** The brief asks for the payout rules and the tracing first. At the student's request, the graph comes first (Phase 1), then the payout rules and the tracing (Phase 2), before anything touches Supabase. Both orders keep every phase working on its own.

**The OpenAI Agents SDK implementation.** It has no checkpointer and no `interrupt()`. Until the Temporal phases at the end, it keeps running claims as today, without durability, and with the payment done by our code after the run in place of the `pay_claim` tool it loses, so the two implementations pay the same way. Phases 7 and 8 rebuild it on Temporal, which is the student's addition to the brief (see there).

## Phase 1: The claim agent as a LangGraph graph

The claim agent becomes a hand-written graph, with the same tools and the same behavior on the dashboard, and a payment step of its own.

- `agent/claim_graph.py`: `ClaimState` (messages with `add_messages`, the claim id, the count of model calls, and the claim's status after the decision), the nodes and edges above, and `build(llm, tools, pay, on_step)` returning the compiled graph. No checkpointer yet; the thread id is passed as today.
- The agent node records a `model` step with its time, tokens and cost; the tools node records a `tool` or `read` step for each call, using the same `tool_step` and `model_call` as today, so the claim page's timeline and reading list don't change.
- The settle node reads the claim back from the backend. An approval that is `decided` goes to pay; `awaiting_signoff` ends the run for now, as today, and the dashboard's sign-off still pays (Phase 5 changes both).
- The pay node calls `POST /api/claims/{id}/payment` with the decision's payout and records it as a step.
- `pay_claim` leaves the claim agent's tools and `backend/instructions/claim.md` ("record your decision; the system pays an approval"). The OpenAI implementation pays the same way after its run.
- `agent/main.py` runs the graph for `AGENT_IMPL=langchain` (the default); the queue agent stays on `langchain_agent.run` with `create_agent`.
- `agent/compare.py` dry-runs the graph with its captured tools and a captured pay step.

Success criteria:

- [x] pytest, on a stub model: the graph works a claim through its tools, records a decision and pays an approval under the limit once, with the pay step recorded on the claim.
- [x] pytest: a decline and a referral end without a payment; an approval over the limit ends with the claim waiting for sign-off and no payment.
- [x] pytest: the 31st model call stops the run with an error, the claim goes back in the queue and the attempt is counted.
- [x] pytest: a refusal from the backend (a second decision) reaches the model as the tool's result, and the run carries on.
- [x] pytest: the claim agent has no `pay_claim` tool, and the OpenAI implementation still pays an approval under the limit once.
- [x] pytest: the harness tests from `docs/PLAN_HARNESS.md` pass unchanged on the graph, and `agent.compare` still leaves the queue untouched.
- [x] `uv run -m agent CLM-1001` on the real model decides the claim, and its claim page shows the same timeline and reading list as before. (Live on CLM-1012, a decline; the payment step is covered by the tests and the Phase 6 trial.)
- [x] `npm run check` passes.

## Phase 2: The payout rules and tracing in Langfuse

- The rules from `labs/week2day1_payout.py` move into the backend as `backend/payout.py`, with the approval limit from `data/company.json` rather than a constant.
- A new operation, `calculate_payout` (`POST /api/claims/{claim_id}/payout`): the benefit, the lines and anything paid by others in; the calculation, the payout and whether it needs a sign-off out. No optional inputs: the request names every field.
- The claim agent gets a `calculate_payout` tool over it, and its instructions say to use it for every approval.
- Langfuse: the graph and the queue agent run with Langfuse's LangChain callback, as in `labs/week2day1.ipynb`. Each claim's work goes in one session named after its thread, which holds the claim id, such as `CLM-1003-attempt-1` (a `/` in the name breaks Langfuse's session links), tagged with the claim id, so work that carries on after a pause (Phase 5) joins the same session. With no Langfuse keys in the environment, nothing is traced and nothing fails.

Success criteria:

- [x] pytest: the payout operation reproduces the lab's worked examples (a lost suitcase with per-item limits, a trip delay with meals without receipts, a payout over the limit flagged for sign-off), and rejects an unknown benefit with 422.
- [x] pytest, on a stub model: the claim agent calls `calculate_payout` before an approval, and the step is recorded.
- [x] pytest: with the Langfuse keys removed, the agent runs and traces nothing.
- [x] Live, on one claim: Langfuse's API shows one session for the claim, with the graph's model and tool calls in it. (CLM-1013: one trace, 41 observations, read through the v2 observations API, since Langfuse Cloud retired the v3 traces API on 2026-11-16.)
- [x] `npm run check` passes.

## Phase 3: Our records on Supabase

- `backend/db.py` moves to SQLAlchemy Core, so each query is written once for SQLite and Postgres. With `DATABASE_URL` in the environment the backend uses Supabase; without it, SQLite as today. The tests never set it.
- All our tables live in a schema of their own, `undercover`, set on the Postgres connection (`search_path`), so the queries are the same on SQLite.
- At most 4 connections per process (`pool_size` and `max_overflow`); the free plan allows 15 through the session pooler.
- `npm run dev` passes `.env` to the backend; `uv run -m backend.seed` reseeds whichever database is configured.

Success criteria:

- [x] pytest: every existing backend test passes on SQLite, unchanged, with no network.
- [x] `uv run -m backend.seed` with `DATABASE_URL` set seeds Supabase; the Supabase MCP server shows the tables in the `undercover` schema with 25 waiting claims. (`uv run --env-file .env -m backend.seed`. The Supabase MCP server isn't connected in this session, so I checked with read-only queries over `DATABASE_URL`: 11 tables in `undercover`, 25 waiting.)
- [x] With `npm run dev`, the dashboard shows the queue from Supabase, and `uv run -m agent CLM-1001` decides and pays it there.
- [x] `npm run check` passes with `.env` moved out of the way.

## Phase 4: Work survives a restart, and nothing happens twice

- The graph is compiled with LangGraph's Postgres checkpointer (`PostgresSaver`, synchronous, in the `undercover` schema, from the same pool limit) and run with `durability="sync"`. Without `DATABASE_URL`, the agent uses LangGraph's SQLite checkpointer on a local file, so the tests and local runs stay offline.
- A claim's thread id is named after its attempt, such as `CLM-1001-attempt-1`, so it stays the same across a restart and a fresh attempt gets a fresh thread (an old thread of the same name, from before a reseed, is cleared first). A run that finds a claim `in_progress` with a saved thread carries on from its last checkpoint (`invoke(None, ...)`), without counting an attempt. A claim that failed with an error is still released and starts afresh, with a new thread.
- A queue run that was stopped (`running` with no live process) is finished by the next run.
- The backend treats a repeat of the same decision, or of a payment already made, as done and returns the claim; a different decision on a decided claim is still refused (409).

Success criteria:

- [x] pytest: a claim stopped after its first steps (a stub model that raises a `KeyboardInterrupt` partway) carries on from its last checkpoint the next time, with the same thread, the attempts unchanged and one decision.
- [x] pytest: a claim that fails with an error starts afresh on a new thread, with its attempt counted.
- [x] pytest: the same decision twice returns the claim; a different one is refused; a second payment returns the claim and pays nothing more.
- [x] pytest: a queue run left `running` is finished by the next run.
- [x] Live: a run killed after a claim's first steps carries on with the same thread the next time, with the attempts unchanged and one decision. (In the Phase 6 trial.)
- [x] `npm run check` passes with `.env` moved out of the way.

## Phase 5: A sign-off picks the claim back up

- The settle node sends a claim that is waiting for sign-off to the approval node, which calls `interrupt()`. The graph's state, with everything the agent worked out, waits in the checkpointer.
- The sign-off (`POST /api/claims/{id}/sign-off`) records who signed off and when, sets the claim to `in_progress`, and no longer pays. The payment still refuses a payout over the limit without a sign-off, records when it was made and sets the claim to `decided`. A claim with a decision can't be released, so a failure after a sign-off leaves it in progress for the next run to pay.
- **The agent's service**, `agent/service.py`: a small FastAPI app on `UNDERCOVER_AGENT` or `http://127.0.0.1:8002`, with one operation that resumes a claim's thread with the sign-off (`Command(resume=...)`), in the background. `npm run dev` starts it beside the backend and the dashboard.
- After saving a sign-off, the backend calls the agent's service and doesn't wait for the payment. If the service can't be reached, the sign-off stands.
- `uv run -m agent` first resumes any claim that was signed off while the agent was away, then carries on.
- The dashboard's sign-off panel says the payment follows, and the claim shows in progress until it's paid, then the handler and the time.

Success criteria:

- [x] pytest, on a stub model: an approval over the limit pauses at the approval node with the claim waiting for sign-off and no payment; the resume pays it once, with the handler and the time recorded.
- [x] pytest: a sign-off with the service down is saved, and the next `uv run -m agent` resumes and pays the claim.
- [x] pytest: a payment over the limit without a sign-off is still refused, whatever the agent does.
- [x] e2e: a sign-off on the dashboard reaches a stand-in for the agent's service on port 8003, never the one `npm run dev` starts.
- [x] vitest: the sign-off panel and the in-progress state after a sign-off.
- [x] `npm run check` passes with `.env` moved out of the way.

## Phase 6: A live trial and the documents

- Reseed Supabase, then `uv run -m agent --limit 5` on the default model.
- Sign off a held claim on the dashboard through the Playwright MCP server.
- Kill a run partway and run again.
- Update `docs/SPEC.md` (its section on working the queue, not its Rules), `docs/TECH_STACK.md`, `docs/PROCESS.md` and `docs/STATUS.md`.

Success criteria:

- [x] After reseeding Supabase, the capped run works five claims; a claim over the limit waits for a sign-off. (CLM-1001 to 1005: four paid, CLM-1003 held at $3,750.)
- [x] Signed off on the dashboard, it shows as paid within five seconds, with the handler and the time. (The first sign-off took 7 s, so the agent's service now opens its checkpointer at startup and a claim read is two queries, not four; CLM-1011 was paid 3.8 s after its sign-off and shown within five.)
- [x] A run killed after a claim's first steps carries on with the same thread, the attempts unchanged and one decision. (CLM-1006, killed after five steps: carried on as `CLM-1006-attempt-1`, attempts 0, one decision; the stopped queue run was finished by the next.)
- [x] During the live run, the Supabase MCP server shows no more than 12 connections from the postgres user in `pg_stat_activity`. (6, my own probe included, read over `DATABASE_URL` since the MCP server isn't connected in this session.)
- [x] Through Langfuse's API, the held claim's session has traces from before and after the sign-off. (CLM-1008 and CLM-1011: the agent's work, then approval and pay.)
- [x] The four documents describe the product as it now is, and `npm run check` passes with `.env` moved out of the way.

## Beyond the brief: the OpenAI Agents SDK on Temporal

The student's addition. The brief's work is complete at Phase 6; these phases give the second implementation the same durability, so the two can still be compared. They add a framework (Temporal) and a process, which `docs/TECH_STACK.md` will record. Temporal keeps its own history in the dev server's local file, not in Supabase.

### Phase 7: The claim workflow on Temporal

- A Temporal workflow per claim, on the OpenAI Agents SDK through Temporal's integration for it: each model call and each tool call runs as an activity, and the payment is an activity after the decision. Workflow ids are the claim's thread id.
- The sign-off reaches the workflow as a signal, sent by the agent's service when `AGENT_IMPL=openai`.
- `npm run dev` starts a Temporal dev server and a worker beside the rest, on Windows too.

Success criteria:

- [ ] pytest, on a stub model, in Temporal's test environment: a claim is decided and paid once; an approval over the limit waits for the signal, then pays once.
- [ ] The same "nothing twice" tests as Phase 4 pass for the workflow.
- [ ] `npm run check` passes with `.env` moved out of the way (noting whether Temporal's test server needs a download on a fresh machine).

### Phase 8: Surviving a restart on Temporal, and a live trial

Success criteria:

- [ ] pytest: a worker stopped partway through a claim resumes on a new worker from its last finished activity, with one decision.
- [ ] Live: `AGENT_IMPL=openai uv run -m agent --limit 5` works five claims, a held claim is paid after its sign-off on the dashboard, and a killed worker carries on.
- [ ] `docs/TECH_STACK.md` and `docs/STATUS.md` describe Temporal and how to run it, and `npm run check` passes.
