# Plan: the agent's harness

From the brief in `docs/HARNESS.md`. The pilot's plan, `docs/PLAN.md`, is finished and stays as it is.

## The approach

In the pilot, our code organizes the work: `uv run -m agent` loops over the queue and starts the agent once for each claim, with the whole policy wording every time. The brief asks the agent to organize its own work. We build that as a harness in plain Python, shared by both implementations, and add no agent framework:

- **A queue agent** runs the whole queue. Its tools list the waiting claims, write its to-do list and hand a claim to a subagent.
- **A claim agent**, the subagent, works one claim from a clean start, much as the pilot's agent does. It looks up the sections of the manual and the wording it needs, so it is never handed whole documents.
- **Recovery, the cap and the final check live in our code**, inside the tool that hands off a claim and in the loop around the queue agent. The model can't skip them.

Both agents are ordinary jobs for the runners we already have (`agent/langchain_agent.py` and `agent/openai_agent.py` each take a `Job` with its tools). So `AGENT_IMPL` chooses the framework for both agents, and the Compare page keeps working on the claim agent.

```
uv run -m agent --limit 5
  └─ queue agent (one run, short context)
       ├─ list_waiting_claims, write_todos
       └─ work_claim(CLM-1004) ──► claim agent (fresh each time)
            │                        get_claim, get_policy, get_claim_history,
            │                        search_documents, read_section,
            │                        record_decision, pay_claim
            └─ returns one line: "approve $74.00" or "failed: …, back in the queue"
```

Why a fresh claim agent each time: the queue agent only ever sees one line per claim, so its context, and the cost of each of its calls, stays small however long the queue. Each claim's work starts clean, so nothing from one claim leaks into the next.

Why section lookup: the wording and the manual run to about 280 lines between them. Today every model call carries the whole wording. With a contents list, a search and a read for each section, the agent reads only what it needs, and the claim page can show exactly what it read.

How the to-do list works: the queue agent calls `write_todos` with the whole list each time, which is the same pattern as Deep Agents and Claude Code. The backend stores the latest list for the run, and the queue page shows it.

How recovery works: `work_claim` catches any failure of the claim agent, records why on the claim and releases it. The first failure puts the claim back as waiting, with its attempt counted, for the queue agent to try again later in the run. The second leaves it for a handler, with a new status. The backend already refuses a second decision or payment, so a retry can never decide or pay a claim twice. When the queue agent says it has finished, the harness checks the backend for any claim within the cap that is still waiting. If it finds one, it starts the queue agent again with a note naming what's left, up to three times.

The cap: `--limit 5` lets the run start at most five distinct claims. A retry of the same claim doesn't count again. The other claims stay waiting.

## Phase 1: The claims manual, looked up section by section

The manual joins the documents the backend serves, and the claim agent finds what it needs instead of reading the whole wording.

- The backend seeds `data/claims_manual.md` with the wording. Existing databases gain it on startup.
- Three new operations, all with a `document` of `policy_wording` or `claims_manual`:
  - `list_sections` (`GET /api/documents/{document}/sections`): the numbered sections and their titles
  - `search_documents` (`GET /api/documents/search/{text}`): the sections of both documents that mention the words, each with the line that matched
  - `read_section` (`GET /api/documents/{document}/sections/{section}`): one section's text
- The claim agent's tools swap `get_policy_wording` for `list_sections`, `search_documents` and `read_section`.
- Reading a section is recorded as its own kind of step, `read`, such as "Claims manual, 9. Repeat claims".
- The claim agent's instructions are rewritten from the wording and the manual (never from `data/evals/`): check the manual's sections on repeat claims, documents and the payout, and read the sections the claim needs.
- `docs/SPEC.md` is updated: decisions follow the policy wording and the claims manual, and the manual leaves "Not for now".

Success criteria:

- [x] pytest: `list_sections` returns the 14 sections of the manual and the 12 of the wording, `read_section` returns one section's text (404 for an unknown one), and `search_documents` for "wild animal" finds the manual's section that covers it.
- [x] pytest, on a stub model for each implementation: the claim agent reads a section, the step is recorded with kind `read`, and it never calls `/api/policy-wording`.
- [x] `curl localhost:8000/api/documents/claims_manual/sections` lists the manual's sections.
- [x] `docs/SPEC.md` names the claims manual as a source for decisions.
- [x] `npm run check` passes.

## Phase 2: Recovery, attempts and claims left for a handler

The backend learns to count failed attempts and to leave a claim for a handler. Then no failure can leave a claim stuck.

- Claims gain an `attempts` count (added to existing databases on startup) and a new status, `needs_handler`, shown as "Left for a handler".
- `release_claim` counts the attempt. After the first failure the claim goes back to waiting; after the second it is left for a handler. It returns the new status.
- At the start of every run, the agent releases any claim still in progress from a run that was killed, counting it as an attempt. This assumes one run at a time, which holds until the swarm on Week 2 Day 4.
- The dashboard shows the new status as a badge (Raspberry, per `docs/BRAND.md`), and the summary counts it.

Success criteria:

- [x] pytest: release once puts the claim back as waiting with one attempt, release again leaves it as `needs_handler`, and a claim that is decided or waiting can't be released (409).
- [x] pytest: a claim left in progress is released when the next run starts.
- [x] pytest: deciding or paying a released claim a second time is still refused.
- [x] vitest: the badge and the summary show "Left for a handler".
- [x] `npm run check` passes.

## Phase 3: Queue runs and the to-do list in the backend

The backend records each run of the queue agent and its latest to-do list.

- New tables, created on startup like the others: `queue_runs` (implementation, model, cap, status running, finished or failed, summary, tokens, cost, times) and `todos` (the run, position, claim id, text, and a status of to do, in progress, done or left for a handler).
- New operations:
  - `start_queue_run` (`POST /api/queue-runs`): starts a run with its implementation, model and cap, and returns its id
  - `write_todos` (`POST /api/queue-runs/{run_id}/todos`): replaces the run's list
  - `finish_queue_run` (`POST /api/queue-runs/{run_id}/finish`): records the summary, status, tokens and cost
  - `get_latest_queue_run` (`GET /api/queue-runs/latest`): the latest run with its to-do list
- Every operation keeps an `operation_id` and a one-line docstring, with no optional inputs.

Success criteria:

- [x] pytest: a run's to-do list is stored in order and replaced by the next write; `GET /api/queue-runs/latest` returns the newest run with its list; finishing a run records its summary and cost; an unknown to-do status is rejected with 422.
- [x] `curl -X POST` to start a run and write a list, then `curl localhost:8000/api/queue-runs/latest` shows them.
- [x] `npm run check` passes.

## Phase 4: The queue agent, the claim subagent and the cap

The harness itself: one run works the queue, a fresh subagent works each claim, and failures are put right.

- `agent/harness.py` holds the queue agent's tools, which are plain functions bound to the run:
  - `list_waiting_claims`: id, type, summary and amount of each waiting claim
  - `write_todos`
  - `work_claim(claim_id)`: refuses a claim that isn't waiting, or one past the cap. It starts the claim agent as a new `Job` with its own thread id, tools and instructions, and the claim's steps and run stats are recorded on the claim as before. On a failure it records a "Stopped" step and releases the claim. It returns one line.
- The final check: after the queue agent replies, the harness looks for claims still waiting within the cap and runs the queue agent again with a note naming them, up to three times. Then it finishes the queue run with the agent's summary.
- The instructions split in two, `backend/instructions/queue.md` and `backend/instructions/claim.md`. `get_instructions` returns both, and the queue agent's say: plan the to-do list first, keep it current, hand each claim to `work_claim`, try a failed claim again once, check for missed claims and end with a short summary for the handlers.
- The command line:
  - `uv run -m agent`: the whole queue
  - `uv run -m agent --limit 5`: a run capped at five claims
  - `uv run -m agent CLM-1001`: one named claim, through `work_claim` with the same recovery but no queue agent
- The default model becomes `deepseek/deepseek-v4.1-flash` with low reasoning effort; `MODEL_NAME` still overrides it.
- `agent/compare.py` keeps dry-running the claim agent, now with the section tools.
- The tests script the queue agent and the claim agent with separate stub models, for each implementation. They also prove that the Agents SDK can start a subagent from inside a tool, since it runs plain tools in a worker thread.

Success criteria, all pytest on stub models for both implementations:

- [x] One run works every waiting claim, stores and updates the to-do list (to do, then in progress, then done), and finishes with the summary.
- [x] `--limit 2` works two claims and leaves the other 23 waiting.
- [x] A claim agent that fails doesn't stop the run: the next claim is still worked.
- [x] A failed claim goes back in the queue and, tried again, is decided, with its failed attempt counted and recorded in its steps.
- [x] A claim that fails twice is left for a handler, and its to-do item is marked that way.
- [x] The final check: a queue agent that stops with a claim still waiting within the cap is started again with that claim named, and the claim is worked.
- [x] `uv run -m agent CLM-1001` still works one claim, and the default model is DeepSeek V4.1 Flash.
- [x] `npm run check` passes.

## Phase 5: The dashboard

The team can watch the run and see what the agent read.

- The queue page shows the latest run's to-do list at the top: each item with its status, the claim linked, and the run's status and summary when it finishes. It polls every two seconds while the run is going.
- The claim page gains "What the agent read": the sections it opened, in order.
- The Instructions page shows both sets of instructions, the queue agent's and the claim agent's. (Built in phase 4, when the instructions split, so the page never broke.)
- An end-to-end test writes a run and its to-do list through the API and checks the queue page.

Success criteria:

- [x] vitest: the to-do list with each status, polling until the run finishes, and the summary; the claim page's reading list; both sets of instructions.
- [x] e2e: a to-do list written through the API shows on the queue page, and an update ticks an item off.
- [x] In the browser (Playwright MCP), light and dark: the to-do list, the reading list and the instructions match the brand.
- [x] `npm run check` passes.

## Phase 6: A live trial and the documents

The real model on five claims, as the brief asks, and the documents brought up to date.

- First I copy the development database, with the pilot's 25 decisions, to the scratchpad, then reseed.
- `uv run -m agent --limit 5` on the default model, LangChain.
- Then `AGENT_IMPL=openai uv run -m agent --limit 5` on the next five, to show the shared harness on the Agents SDK.
- Together these cost a few cents.
- `docs/SPEC.md`, `docs/TECH_STACK.md` and `docs/STATUS.md` describe the product as it now is.

Success criteria:

- [ ] After reseeding, the capped LangChain run works five claims on its own and finishes with a summary; the other 20 stay waiting.
- [ ] In the browser, the to-do list fills in and is ticked off while the run goes, and each claim's page shows its steps, including the sections it read.
- [ ] The capped Agents SDK run works the next five; 15 stay waiting.
- [ ] `docs/SPEC.md`, `docs/TECH_STACK.md` (default model, harness, no new framework) and `docs/STATUS.md` (commands, including `--limit`) are up to date.
- [ ] `npm run check` passes.
