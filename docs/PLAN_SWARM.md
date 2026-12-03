# Plan: a swarm of claim agents and a scoreboard

From the brief in `docs/SWARM.md`. The plans for the pilot, the harness and durable state are finished and stay as they are. (The durable plan's phases 7 and 8, the OpenAI Agents SDK on Temporal, are still not built and aren't part of this plan.)

SIDENOTE (from the brief): For consistency with the course, please read `labs/week2day4.ipynb` and build the dispatcher in the same style as the lab. Where the lab and this brief differ, follow the brief.

## The approach

Today a queue agent (a model) hands claims to the claim agent one at a time. The brief replaces it with a **dispatcher with no model**: a small LangGraph graph, written as the lab writes it.

```
START ─► list_claims ──Send(claim 1)──► work_claim ─► END
                     ├─Send(claim 2)──► work_claim ─┤
                     └─Send(claim n)──► work_claim ─┘     at most N at once (max_concurrency)
```

- **`Dispatch` state**: the run's id, its claims, and `results` with the `operator.add` reducer, as in the lab.
- **`list_claims`**: asks the backend for the claims to work, in code: every queue claim left in progress, then every waiting claim, oldest submitted first. For an evaluation, its copies.
- **`fan_out`**: one `Send("work_claim", ...)` per claim.
- **`work_claim`**: calls one function in the harness, `harness.work(claim_id, run_id)`, which carries on a claim in progress or starts a waiting one. That function is the only place the dispatcher touches the claim agent.

Each claim still runs the claim graph from the durable build on its own thread (`CLM-1001-attempt-1`), with its checkpoints, its pause for a sign-off and its recovery. The dispatcher saves nothing of its own: if it is stopped, the next dispatch finds the claims left in progress and carries them on.

**Why no model in the dispatcher:** choosing the next claim is a fixed rule (oldest first), so a model adds cost and time and can make mistakes, such as skipping a claim. Running N at once makes the run take about as long as its slowest claims, not the sum of them.

**Problems, put right in code:**

| What happens | What the dispatcher does |
|---|---|
| A rate limit or timeout (`ModelRateLimitError`, `ModelTimeoutError` from `langchain_core.exceptions`) | `harness.work` lets it through without settling the claim. The worker's `RetryPolicy(retry_on=...)` waits and runs it again, which carries the claim on from its last saved step, as the same attempt. |
| Still failing after the retries | The worker's `error_handler` records a note and leaves the claim in progress for the next dispatch. The dispatch carries on. |
| Any other error | As today: the attempt is counted and the claim goes back to waiting. The worker tries it once more in the same dispatch, on a fresh thread. A second failure leaves it for a handler. |

Retries are safe because the backend never decides or pays a claim twice (the durable build).

**Running many at once:**
- LangGraph's `PostgresSaver` holds a lock around every read and write, so each claim run gets a saver of its own on the process's shared connection pool. One shared saver would make 25 agents take turns.
- Each process keeps to at most 4 Supabase connections (backend 4, agent's service 4, a command-line run 4: 12 at most). Claim agents wait for a free connection instead of failing: the pools get a longer wait time.

**Who starts a run.** The dashboard asks the backend, the backend asks the agent's service through `backend/agent_service.py` (passing N and, for an evaluation, the set), and the service answers at once. It refuses with a 409 while a run is going, then creates the run through the backend and works it in a background thread. When the service starts, it marks any run still `running` as stopped. The claim agent gets no tool for starting runs.

**Evaluations** use the same dispatcher and claim agent on **copies** of claims, so the queue is never touched:
- **The copies:** each gets a new id, such as `EV3-CLM-1001`, written into its record too. Copies never show in the queue, a dispatch never carries them on, and they can't be signed off. An approval held for sign-off counts as finished, and its saved progress is cleared.
- **The answer key:** seeding stores the handlers' decisions in tables of their own, which no claim operation reads. Only the backend's scoring reads them, after the agent has finished.

**What goes:** the queue agent, `backend/instructions/queue.md`, the to-do list (`write_todos`, the `todos` and `queue_runs` tables, the queue page's to-do panel and `e2e/harness.spec.ts`), and `uv run -m agent` without a claim id. `uv run -m agent CLM-1001` still works one claim.

### `data/evals/`

So far no build has opened it. The brief allows it for this change (seeding the answer key and the held-out claims, Phase 4). I'll open those files only in Phase 4, only to read their layout (the field names) so the seeding can load them. I won't print the handlers' decisions in the conversation, and the agent's code never reads them. The student agreed to this (2026-12-03).

### Where the brief and our build differ

The brief was written against Ed's build. Following its intent, as the student agreed:
- It mentions `npm run seed`. We have `uv run -m backend.seed` (with `--env-file .env` for Supabase). I'll add `npm run seed` as a script that runs it with `.env`.
- It mentions the queue agent's "middleware". In our build the claim graph's nodes do that job, and the queue agent has none to remove.
- It mentions `e2e/run.spec.ts`. Ours is `e2e/harness.spec.ts`, which goes, and a new `e2e/run.spec.ts` replaces it.
- It mentions rules 10 and 13 of `docs/CODE_STANDARDS.md`. Ours has six rules. I'll add the rules these changes need: the agent's five parts (tools, claim graph, harness, service, dispatcher), and that only the backend reads the answer key.
- It mentions the five-claim cap in `docs/PROCESS.md`. Ours doesn't name it; I'll write the live-run rule there (one reseed, then the runs the brief lists).

## Phase 1: GPT-6 Luna, and the cost and time of every claim

Every run's model cost and time become its own, failed attempts included.

- The default model becomes `openai/gpt-6-luna` with low reasoning effort. With `MODEL_NAME` set, no reasoning effort is set, and a run records it as `none`.
- New table `dispatches`: kind (`dispatch` or `evaluation`), N, model, reasoning effort, status (`running`, `finished` or `stopped`), times, and for an evaluation its set and whether it was the tiny one. The `queue_runs` and `todos` tables go in Phase 2.
- Each model step records its tokens and cost as OpenRouter reports them (as today), now with the run it happened in, or none.
- Each invocation of the claim graph (a fresh start, a carry-on, or the resume after a sign-off) records its time, tokens and cost with its run, **failures included**. The wait for a sign-off falls between two invocations, so a claim's time leaves it out.
- `GET /api/dispatches/{id}` returns a run's totals: model cost and the sum of its claims' time.
- Langfuse: each claim's trace gets the tag of its run, such as `dispatch-7`, in `langfuse_tags`.

Success criteria:

- [x] pytest: the default model is `openai/gpt-6-luna` with low reasoning effort; with `MODEL_NAME` set the run records `none`.
- [x] pytest, on a stub model: a claim's model steps and its run record tokens and cost with their run; a failed attempt's cost is recorded too.
- [x] pytest: a claim held for sign-off and resumed records two invocations, and its time leaves out the wait (the stub's clock moves an hour between them).
- [x] pytest: the claim's trace metadata carries its run's tag.
- [x] `npm run check` passes.

Notes: a failed attempt now records its run too, with the tokens and cost of the model calls it made before failing (one older test that expected no run was updated). The resume after a sign-off isn't part of a dispatch, so it records its run with no run id, as the brief says. Tags are `dispatch-<id>` for dispatches and evaluations alike, since both are rows in the `dispatches` table.

## Phase 2: The dispatcher in place of the queue agent

- `agent/dispatcher.py`, in the lab's style: `Dispatch` state, `list_claims`, `fan_out` with `Send`, `work_claim` with `RetryPolicy(retry_on=(ModelRateLimitError, ModelTimeoutError))` and an `error_handler`, and `max_concurrency=N`.
- `harness.work(claim_id, run_id)`: carries on a claim in progress or starts a waiting one, tries a failed claim once more, lets rate limits and timeouts through without settling the claim, and returns a short result.
- A saver for each claim run on a shared pool; pools wait instead of failing.
- A dispatch skips a claim the service is already resuming after a sign-off.
- The queue agent, its instructions and the to-do list go (backend operations, tables, dashboard panel, e2e test). The instructions page shows the claim agent's instructions only.

Success criteria, all pytest on stub models:

- [x] A dispatch at N=3 works every waiting claim, oldest submitted first, and never more than 3 at once (the stubs record when each claim starts and ends).
- [x] Claims left in progress are carried on first, as the same attempts.
- [x] A claim that hits a rate limit carries on from its last step as the same attempt, with one decision.
- [x] A claim still hitting rate limits after its retries stays in progress with a note, and the dispatch finishes the others.
- [x] A claim that fails with another error goes back and is tried once more in the same dispatch; failing twice, it is left for a handler.
- [x] Two claim runs at once each get their own saver.
- [x] `uv run -m agent CLM-1001` still works one claim; `uv run -m agent` with no claim id says to start a dispatch from the dashboard.
- [x] `npm run check` passes.

Notes:
- LangGraph 1.2.12 calls a node's `error_handler` when the node runs alone, but when several `Send`s run at once the error still stops the whole graph (checked on a toy graph). So each claim's retries run in a one-node worker graph that carries the `RetryPolicy` and the `error_handler`, which the dispatcher's `work_claim` node invokes. The dispatcher itself is the lab's graph.
- `harness.work(claim_id, dispatch_id, models)` takes the source of the claim agent's model too, so tests can give it a stub.
- The retries wait 20 then 40 seconds: `ChatOpenAI` has already retried a rate limit ten times before the dispatcher sees it. `RETRYABLE` also holds the OpenAI SDK's rate-limit and timeout errors, for `AGENT_IMPL=openai`; that implementation saves no progress, so its retry is released and starts afresh, counting an attempt.
- The order is by `submitted_on`, which isn't the queue's order (CLM-1003 was submitted before CLM-1002).
- Pools now wait up to five minutes for a connection, and the checkpointer's pool holds up to 4 (it was 2).
- The queue page shows the summary and the queue until phase 3 adds the run panel.

## Phase 3: Starting a dispatch from the dashboard

- The agent's service: `POST /api/dispatches` (N) answers at once, refuses with 409 while a dispatch or evaluation is running, creates the run through the backend and works it in a background thread. On startup it marks any running run as stopped.
- The backend: `backend/agent_service.py` calls the service. `POST /api/dispatches/start` passes N on, and says the service isn't running when it can't be reached (503). The backend writes nothing the service needs before the call.
- The summary, built from our records with no model: approved, declined and referred, each payout waiting for a sign-off, each claim left for a handler or still in progress, and the run's model cost and time.
- The queue page's run panel: a choice of N (1 to 25, 3 to start), a Start button, the dispatch's claims and where each stands (polling while it runs), then the summary. A refused or unreachable start is shown.
- `npm run dev` stays as it is: the service is already started beside the backend and dashboard.

Success criteria:

- [x] pytest: a second start while one is running is refused with 409; a start with the service down is reported as 503 and changes nothing.
- [x] pytest: the summary matches the records (a stub dispatch with an approval, a decline, a referral, a held payout and a claim left for a handler).
- [x] pytest: a run left running when the service starts is marked stopped.
- [x] vitest: the run panel's choice of N, the start, the claims' progress, the summary and the refusal.
- [x] e2e: starting a dispatch on the dashboard reaches the stand-in for the agent's service on port 8003 with N.
- [x] In the browser (Playwright MCP), light and dark: the run panel matches the brand.
- [x] `npm run check` passes.

Notes:
- The backend's calls to the agent's service moved into `backend/agent_service.py`: the sign-off's resume and the start. A refusal from the service (409) is passed on with its reason, and a service that can't be reached is a 503 that says to start it with `npm run dev`.
- The service holds a lock while a run goes, and runs it in a thread of its own. At startup it waits up to a minute for the backend, then marks any run left running as stopped; no run can start until that's done. A dispatch that fails partway is marked stopped and the reason is logged.
- The run panel shows the dispatch's claims in the order chosen, with their status and decision; the time from start to finish and the agents' working time; and the summary from our records once it's over. The dashboard now shows the backend's reason when it refuses a post.
- The tests reach the service in-process through a client that doesn't run its startup on every call; a real `httpx.Client` never does.
- Checked in the browser on a local SQLite backend with a sample dispatch, light and dark.

## Phase 4: Evaluations

- Seeding stores the held-out claims (with their policies and customers, out of the queue) and the handlers' decisions for both sets in tables of their own. Seeding on Supabase drops the old to-do tables too.
- `POST /api/evaluations/start` (N, the set, whole or tiny) goes to the agent's service, which creates the evaluation and its copies through the backend and works them through the same dispatcher.
- Copies: new ids written into their records; never in the queue, the summary or a dispatch; a sign-off is refused; a held approval counts as finished and its saved thread is deleted.
- The backend scores an evaluation from its own records: `decision_accuracy`, `accuracy` (payout within a dollar), the cost of mistakes ($1,500 a wrongful decline, the payout of a wrongful approval, $50 a needless referral, the difference on a wrong amount), the straight-through rate, model cost per claim, time per claim and the time of the whole run. A claim with no decision counts as a referral.
- An evaluation that stopped partway shows as stopped.

Success criteria:

- [x] pytest: an evaluation on stub models leaves the queue page's counts and every queue claim as they were.
- [x] pytest: its held claims count as finished and their saved progress is cleared.
- [x] pytest: the measures match ones worked out by hand for a small scripted set (a right approval, a wrong amount, a wrongful decline, a needless referral, an undecided claim).
- [x] pytest: `get_claim` on a copy holds nothing from the handlers' decisions, and a sign-off on a copy is refused.
- [x] pytest: each evaluation records its set, N, the model and the reasoning effort, and each claim's decision, payout, reason, cost and time.
- [x] `npm run check` passes.

Notes:
- I opened `data/evals/` only for its layout (file names, field names, counts). The held-out claims use our existing policies and customers, and each set has five `tiny` claims. Nothing from the handlers' decisions was printed.
- Seeding stores the held-out claims in `held_out_claims` and only what scoring needs from the handlers' decisions (decision, payout, tiny) in `answer_key`. Only `backend/evaluations.py` reads `answer_key`: making the copies reads which claims are tiny, and scoring reads the answers once the copies are worked.
- A copy is a row in `claims` with a new id, such as `EV7-CLM-1001` (written into its data too), its `evaluation_id` and the id it copies. The queue, its summary and the dispatcher leave copies out, and a sign-off on a copy is refused with 409. `get_claim` on a copy says which evaluation it belongs to, for the dashboard.
- An approval within the limit is paid on the copy, as the claim agent does today; it's a copy, so no money moves. A held approval counts as finished and its thread is deleted once the claims are worked.
- An evaluation is a row in `dispatches` with kind `evaluation`, so its cost, time and Langfuse tag work as a dispatch's do. The dispatcher's `list_claims` asks the backend for the copies when the run is an evaluation.
- The test for copies holding nothing of the answers checks each handler's reason and calculation as a flag, so a failure never prints them.

## Phase 5: The Scoreboard page

- A new page, Scoreboard, in the nav: a form to start an evaluation (set, whole or tiny, N), and the evaluations, newest first, with every measure.
- Each evaluation opens to its claims: the handler's decision and payout beside the agent's, the misses marked, each claim linked to its page. A copy's page has no sign-off form.

Success criteria:

- [x] vitest: the list with its measures, an evaluation's claims with the misses marked, the start form, and no sign-off form on a copy.
- [x] e2e: starting an evaluation reaches the stand-in with N and the set; an evaluation played out through the API shows on the scoreboard with its measures.
- [x] In the browser (Playwright MCP), light and dark: the scoreboard matches the brand.
- [x] `npm run check` passes.

Notes:
- The Scoreboard lists each evaluation with its set, model, N and status in the first column, then the seven measures. It follows a running evaluation every two seconds. Each evaluation opens at `#/scoreboard/<id>`: its measures, then each claim with the handler's answer beside the agent's (the agent's reasons open on click), marked Right, Wrong amount or Miss, and linked to the copy's page.
- A copy's page says which evaluation it belongs to, links back to it and has no sign-off form.
- Slip: while checking the evaluation page in the browser I took a screenshot of a played-out evaluation on the real answer key, which showed the handlers' answers for the held-out tiny claims in our conversation. The product's agent is unaffected. From here, claim-level checks use the tests' scripted answers only, and the live check looks at the list of measures only.

## Phase 6: The live trial and the documents

One `npm run seed`, `npm run dev` on the default model, checked through the Playwright MCP server, and only these runs. On GPT-6 Luna they cost more than our DeepSeek trials; I'll report the actual cost.

1. A dispatch at N=3, stopped partway with `kill -9` on every process listening on port 8002 (`lsof -ti tcp:8002`), then `npm run dev` again.
2. A dispatch at N=25: it carries on the claims left in progress, then works the rest at once.
3. A sign-off on a held claim.
4. An evaluation of the evaluation set at N=25, and one of the held-out set's tiny claims at N=5.

Success criteria:

- [x] The N=25 dispatch carries on the stopped claims as the same attempts and works the rest 25 at once (their start times show it); the run takes well under the sum of its claims' times.
- [x] Claims worked from the start take about as long each as at N=3; if not, I report where the time goes, keeping to 4 connections.
- [x] No claim fails for want of a database connection, and Supabase shows no more than 12 connections from the postgres user in `pg_stat_activity` during the dispatch.
- [x] Held claims wait, and a sign-off still pays within five seconds.
- [x] Both evaluations appear on the scoreboard with every measure, and the queue page's counts are the same before and after them.
- [x] Through Langfuse's API, the N=25 dispatch's claims are found together by its tag.
- [x] `docs/SPEC.md` (working the queue and what the team needs to see, not its Rules), `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md` and `docs/STATUS.md` describe the product as it now is, and `npm run check` passes with `.env` moved out of the way.

Notes from the live trial (3 December 2026, GPT-6 Luna at low effort, one reseed):
- Dispatch 1 (N=3) was stopped with `kill -9` after 41 seconds, with 4 claims settled and CLM-1010 and CLM-1015 mid-work (7 and 5 saved checkpoints on `-attempt-1`). `npm run dev` stopped with it; on restart the service marked dispatch 1 stopped.
- Dispatch 2 (N=25) carried on CLM-1010 and CLM-1015 first, on their first attempts (no `-attempt-2` thread), and all 21 claims made their first step within 20 seconds. It took 6m 27s against 1h 27m of claim time added up. Held approvals waited; CLM-1003's sign-off was paid 3.6 seconds later.
- Time per claim did not match N=3 (34 to 41 seconds there, 69 to 320 at N=25). The time is in the model: OpenRouter limits a new account to 20 calls a minute on GPT-6 Luna, so the average model call went from 1.3 seconds to about 20, with 19 rate-limit pauses retried from their last step. Tool calls went from about 9 to 25 seconds a claim, waiting for the 4 connections. CLM-1002 was still limited after its retries and stayed in progress for the next dispatch, as designed.
- Connections from the postgres user peaked at 11; no claim failed for want of one.
- Evaluation 3 (the evaluation set, N=25): decision accuracy 68%, accuracy 64%, mistakes $598, straight through 60%, $0.0009 a claim, 3m 55s a claim, 6m 19s in all; 5 copies were left in progress by the rate limit and score as referrals. Evaluation 4 (held-out tiny, N=5): 100%, 100%, $0, 80%, $0.0011 a claim, 1m 02s a claim, 1m 17s. The queue's counts were the same before and after.
- Langfuse's API found dispatch 2's 21 claims, as 36 traces in 21 sessions, by the tag `dispatch-2`.
- Found and fixed: EV3-CLM-1012's agent wrote a decline in its reply without recording it, so it was put back to waiting with an attempt counted and the dispatch left it there. The harness now tries such a claim once more in the same dispatch, as SPEC says, with a test; it was not run live again.
- The trial cost $0.057 on OpenRouter: $0.0056, $0.0229, $0.0228 and $0.0055 for the four runs.
