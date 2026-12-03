import { useEffect, useState } from "react";
import {
  type DecisionKind,
  type Measures,
  type ScoredClaim,
  endpoints,
} from "./api";
import { cost, duration, label, money, runLabels } from "./format";
import {
  hasMeasures,
  kappaText,
  maybePercent,
  percent,
  setName,
} from "./scores";
import { useApi } from "./useApi";

const LIVE_MS = 2000;

function answer(decision: DecisionKind | null, payout: number | null): string {
  if (decision === null) return "No decision";
  if (decision === "approve") return `Approve ${money(payout ?? 0)}`;
  return label(decision);
}

function verdict(claim: ScoredClaim): [string, string] {
  if (claim.right) return ["Right", "status-decided"];
  if (claim.decision_right) return ["Wrong amount", "status-in_progress"];
  return ["Miss", "status-needs_handler"];
}

const DECISIONS: DecisionKind[] = ["approve", "decline", "refer"];

function Confusion({ confusion }: Readonly<Pick<Measures, "confusion">>) {
  return (
    <section className="panel" aria-label="Confusion matrix">
      <h2>Confusion matrix</h2>
      <p className="muted">
        Each row is the handler's decision and each column the agent's; the
        diagonal is right. No decision counts as a referral.
      </p>
      <table className="confusion">
        <thead>
          <tr>
            <th>Handler ↓ · Agent →</th>
            {DECISIONS.map((agent) => (
              <th key={agent} className="number">
                {label(agent)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {DECISIONS.map((handler) => (
            <tr key={handler}>
              <th scope="row">{label(handler)}</th>
              {DECISIONS.map((agent) => (
                <td
                  key={agent}
                  className={
                    agent === handler ? "number mono diagonal" : "number mono"
                  }
                >
                  {confusion[handler][agent]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function ClaimRow({ claim }: Readonly<{ claim: ScoredClaim }>) {
  const [text, badge] = verdict(claim);
  return (
    <tr className={claim.right ? undefined : "miss"}>
      <td className="mono">
        <a href={`#/claims/${claim.claim_id}`}>{claim.copy_of}</a>
      </td>
      <td>{answer(claim.expected_decision, claim.expected_payout)}</td>
      <td>
        {claim.reasons ? (
          <details>
            <summary>{answer(claim.decision, claim.payout)}</summary>
            <p>{claim.reasons}</p>
          </details>
        ) : (
          answer(claim.decision, claim.payout)
        )}
      </td>
      <td>
        <span className={`badge ${badge}`}>{text}</span>
      </td>
      <td className="number mono">{money(claim.mistake_cost)}</td>
      <td className="number mono">{cost(claim.cost)}</td>
      <td className="number mono">{duration(claim.seconds)}</td>
    </tr>
  );
}

export function EvaluationPage({
  evaluationId,
}: Readonly<{ evaluationId: string }>) {
  const [refresh, setRefresh] = useState(0);
  const evaluation = useApi(endpoints.evaluation(evaluationId), refresh);
  const live =
    evaluation !== null &&
    !(evaluation instanceof Error) &&
    evaluation.status === "running";

  useEffect(() => {
    if (!live) return undefined;
    const timer = setInterval(() => {
      setRefresh((n) => n + 1);
    }, LIVE_MS);
    return () => {
      clearInterval(timer);
    };
  }, [live]);

  if (evaluation instanceof Error) {
    return <p role="alert">{evaluation.message}</p>;
  }
  if (!evaluation) return <p>Loading evaluation {evaluationId}</p>;
  const { measures } = evaluation;
  const misses = evaluation.claims.filter((claim) => !claim.right).length;
  return (
    <>
      <header className="claim-header">
        <a href="#/scoreboard">Back to the scoreboard</a>
        <h2>
          Evaluation <span className="mono">#{evaluation.dispatch_id}</span>,{" "}
          {setName(evaluation)}
        </h2>
        <span className={`badge run-${evaluation.status}`}>
          {runLabels[evaluation.status]}
        </span>
      </header>
      <section className="panel" aria-label="Measures">
        <h2>Measures</h2>
        <p className="muted">
          {evaluation.model}, reasoning {evaluation.reasoning_effort} ·{" "}
          {evaluation.n} claim agents at once
        </p>
        {hasMeasures(measures) ? (
          <dl className="run-summary">
            <dt>Decision accuracy</dt>
            <dd>{percent(measures.decision_accuracy)}</dd>
            <dt>Accuracy</dt>
            <dd>
              {percent(measures.accuracy)} (the right decision, and the payout
              within a dollar)
            </dd>
            <dt>Precision</dt>
            <dd>
              {maybePercent(measures.precision)} of the agent's approvals were
              the handler's
            </dd>
            <dt>Recall</dt>
            <dd>
              {maybePercent(measures.recall)} of the handler's approvals were
              the agent's
            </dd>
            <dt>Kappa</dt>
            <dd>
              {kappaText(measures.kappa)} (agreement beyond chance: 1 is
              perfect, 0 no better than chance)
            </dd>
            <dt>Cost of mistakes</dt>
            <dd>{money(measures.cost_of_mistakes)}</dd>
            <dt>Straight through</dt>
            <dd>{percent(measures.straight_through)} not referred</dd>
            <dt>Model cost per claim</dt>
            <dd>{cost(measures.cost_per_claim)}</dd>
            <dt>Time per claim</dt>
            <dd>{duration(measures.seconds_per_claim)}</dd>
            <dt>Run time</dt>
            <dd>
              {measures.run_seconds === null
                ? "still running"
                : duration(measures.run_seconds)}
            </dd>
          </dl>
        ) : (
          <p>No claims worked yet.</p>
        )}
      </section>
      {hasMeasures(measures) && <Confusion confusion={measures.confusion} />}
      <section className="panel" aria-label="Claims">
        <h2>
          Claims{" "}
          <span className="muted">
            {misses} of {evaluation.claims.length} not right
          </span>
        </h2>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Claim</th>
                <th>Handler</th>
                <th>Agent</th>
                <th>Result</th>
                <th className="number">Mistake cost</th>
                <th className="number">Model cost</th>
                <th className="number">Time</th>
              </tr>
            </thead>
            <tbody>
              {evaluation.claims.map((claim) => (
                <ClaimRow key={claim.claim_id} claim={claim} />
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
