import { type SyntheticEvent, useState } from "react";
import type { Dispatch, RunClaim, RunSummary } from "./api";
import { post } from "./api";
import { cost, duration, label, money, runLabels } from "./format";
import { StatusBadge } from "./StatusBadge";

const MAX_AGENTS = 25;
const START_WITH = 3;

const SETTLED = new Set(["decided", "awaiting_signoff", "needs_handler"]);

function ClaimLine({ claim }: Readonly<{ claim: RunClaim }>) {
  return (
    <li>
      <StatusBadge status={claim.status} />
      <a className="mono" href={`#/claims/${claim.claim_id}`}>
        {claim.claim_id}
      </a>
      {claim.decision && (
        <span>
          {label(claim.decision)}
          {claim.decision === "approve" && claim.payout !== null
            ? ` ${money(claim.payout)}`
            : ""}
        </span>
      )}
    </li>
  );
}

function claimList(ids: string[]): string {
  return ids.length === 0 ? "none" : ids.join(", ");
}

function Summary({ summary }: Readonly<{ summary: RunSummary }>) {
  const { approve, decline, refer } = summary.decisions;
  const waiting = summary.awaiting_signoff.map(
    (claim) => `${claim.claim_id} ${money(claim.payout)}`,
  );
  return (
    <dl className="run-summary" aria-label="What the dispatch did">
      <dt>Decisions</dt>
      <dd>
        {approve} approved, {decline} declined, {refer} referred
      </dd>
      <dt>Waiting for sign-off</dt>
      <dd>{claimList(waiting)}</dd>
      <dt>Left for a handler</dt>
      <dd>{claimList(summary.needs_handler)}</dd>
      <dt>Still in progress</dt>
      <dd>{claimList(summary.in_progress)}</dd>
    </dl>
  );
}

function StartForm({ onStarted }: Readonly<{ onStarted: () => void }>) {
  const [n, setN] = useState(START_WITH);
  const [error, setError] = useState("");

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    setError("");
    post("/dispatches/start", { n })
      .then(onStarted)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "It didn't start");
      });
  }

  return (
    <form className="run-start" onSubmit={submit}>
      <label htmlFor="agents">Claim agents at once</label>
      <select
        id="agents"
        value={n}
        onChange={(event) => {
          setN(Number(event.target.value));
        }}
      >
        {Array.from({ length: MAX_AGENTS }, (_, i) => i + 1).map((value) => (
          <option key={value} value={value}>
            {value}
          </option>
        ))}
      </select>
      <button type="submit">Start a dispatch</button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function RunPanel({
  run,
  onStarted,
}: Readonly<{ run: Dispatch | null; onStarted: () => void }>) {
  return (
    <section className="panel" aria-label="Dispatch">
      <h2>
        Dispatch
        {run && (
          <span className={`badge run-${run.status}`}>
            {runLabels[run.status]}
          </span>
        )}
      </h2>
      <StartForm onStarted={onStarted} />
      {run ? (
        <>
          <p className="muted">
            Dispatch {run.dispatch_id} · {run.model}, reasoning{" "}
            {run.reasoning_effort} · {run.n} at once ·{" "}
            {run.claims.filter((c) => SETTLED.has(c.status)).length} of{" "}
            {run.claims.length} settled · model cost {cost(run.cost)} ·{" "}
            {run.seconds === null ? "running" : duration(run.seconds)}, the
            agents working {duration(run.claim_seconds)} in all
          </p>
          {run.claims.length === 0 ? (
            <p>
              {run.status === "running"
                ? "The dispatcher is choosing the claims."
                : "There were no claims to work."}
            </p>
          ) : (
            <ol className="run-claims">
              {run.claims.map((claim) => (
                <ClaimLine key={claim.claim_id} claim={claim} />
              ))}
            </ol>
          )}
          {run.summary && <Summary summary={run.summary} />}
        </>
      ) : (
        <p>
          No dispatch yet. A dispatch works every claim left in progress and
          every waiting claim, oldest submitted first.
        </p>
      )}
    </section>
  );
}
