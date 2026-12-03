import { type SyntheticEvent, useEffect, useState } from "react";
import { type Evaluation, type EvaluationSet, endpoints, post } from "./api";
import { cost, duration, money, runLabels } from "./format";
import {
  hasMeasures,
  kappaText,
  maybePercent,
  percent,
  setName,
} from "./scores";
import { useApi } from "./useApi";

const MAX_AGENTS = 25;
const LIVE_MS = 2000;
const IDLE_MS = 5000;

function StartEvaluation({ onStarted }: Readonly<{ onStarted: () => void }>) {
  const [evaluationSet, setEvaluationSet] =
    useState<EvaluationSet>("evaluation");
  const [tiny, setTiny] = useState(true);
  const [n, setN] = useState(5);
  const [error, setError] = useState("");

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    setError("");
    post("/evaluations/start", { n, evaluation_set: evaluationSet, tiny })
      .then(onStarted)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "It didn't start");
      });
  }

  return (
    <section className="panel" aria-label="Start an evaluation">
      <h2>Start an evaluation</h2>
      <p className="muted">
        The claim agents work copies of a labelled set, which never show in the
        queue, and their answers are scored against our handlers' decisions.
      </p>
      <form className="run-start" onSubmit={submit}>
        <label htmlFor="evaluation-set">Set</label>
        <select
          id="evaluation-set"
          value={evaluationSet}
          onChange={(event) => {
            setEvaluationSet(event.target.value as EvaluationSet);
          }}
        >
          <option value="evaluation">Evaluation set: the queue's claims</option>
          <option value="held_out">Held-out set</option>
        </select>
        <label htmlFor="evaluation-size">Claims</label>
        <select
          id="evaluation-size"
          value={tiny ? "tiny" : "whole"}
          onChange={(event) => {
            setTiny(event.target.value === "tiny");
          }}
        >
          <option value="tiny">The five tiny claims</option>
          <option value="whole">The whole set</option>
        </select>
        <label htmlFor="evaluation-agents">Claim agents at once</label>
        <select
          id="evaluation-agents"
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
        <button type="submit">Start an evaluation</button>
        {error && <p role="alert">{error}</p>}
      </form>
    </section>
  );
}

function MeasureCells({ evaluation }: Readonly<{ evaluation: Evaluation }>) {
  const { measures } = evaluation;
  if (!hasMeasures(measures)) {
    return <td colSpan={10}>No claims worked yet</td>;
  }
  return (
    <>
      <td className="number mono">{percent(measures.decision_accuracy)}</td>
      <td className="number mono">{percent(measures.accuracy)}</td>
      <td className="number mono">{maybePercent(measures.precision)}</td>
      <td className="number mono">{maybePercent(measures.recall)}</td>
      <td className="number mono">{kappaText(measures.kappa)}</td>
      <td className="number mono">{money(measures.cost_of_mistakes)}</td>
      <td className="number mono">{percent(measures.straight_through)}</td>
      <td className="number mono">{cost(measures.cost_per_claim)}</td>
      <td className="number mono">{duration(measures.seconds_per_claim)}</td>
      <td className="number mono">
        {measures.run_seconds === null ? "—" : duration(measures.run_seconds)}
      </td>
    </>
  );
}

export function Scoreboard() {
  const [refresh, setRefresh] = useState(0);
  const evaluations = useApi(endpoints.evaluations, refresh);
  const live =
    Array.isArray(evaluations) &&
    evaluations.some((evaluation) => evaluation.status === "running");

  useEffect(() => {
    const timer = setInterval(
      () => {
        setRefresh((n) => n + 1);
      },
      live ? LIVE_MS : IDLE_MS,
    );
    return () => {
      clearInterval(timer);
    };
  }, [live]);

  return (
    <>
      <StartEvaluation
        onStarted={() => {
          setRefresh((n) => n + 1);
        }}
      />
      <section className="panel" aria-label="Scoreboard">
        <h2>Scoreboard</h2>
        {evaluations instanceof Error && (
          <p role="alert">{evaluations.message}</p>
        )}
        {Array.isArray(evaluations) && evaluations.length === 0 && (
          <p>No evaluations yet.</p>
        )}
        {Array.isArray(evaluations) && evaluations.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Evaluation</th>
                  <th className="number wrap">Decision accuracy</th>
                  <th className="number wrap">Accuracy</th>
                  <th className="number wrap">Precision</th>
                  <th className="number wrap">Recall</th>
                  <th className="number wrap">Kappa</th>
                  <th className="number wrap">Cost of mistakes</th>
                  <th className="number wrap">Straight through</th>
                  <th className="number wrap">Model cost per claim</th>
                  <th className="number wrap">Time per claim</th>
                  <th className="number wrap">Run time</th>
                </tr>
              </thead>
              <tbody>
                {evaluations.map((evaluation) => (
                  <tr key={evaluation.dispatch_id}>
                    <td>
                      <a
                        className="mono"
                        href={`#/scoreboard/${String(evaluation.dispatch_id)}`}
                      >
                        #{evaluation.dispatch_id}
                      </a>{" "}
                      {setName(evaluation)}{" "}
                      <span className={`badge run-${evaluation.status}`}>
                        {runLabels[evaluation.status]}
                      </span>
                      <div className="muted">
                        {evaluation.model}, reasoning{" "}
                        {evaluation.reasoning_effort} · {evaluation.n} at once
                      </div>
                    </td>
                    <MeasureCells evaluation={evaluation} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
