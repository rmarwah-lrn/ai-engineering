import { endpoints, type Step } from "./api";
import { cost, label } from "./format";
import { useApi } from "./useApi";

function sum(steps: Step[], pick: (step: Step) => number): number {
  return steps.reduce((total, step) => total + pick(step), 0);
}

function tokens(input: number, output: number): string {
  if (input === 0 && output === 0) return "";
  return `${input.toLocaleString("en-US")} / ${output.toLocaleString("en-US")}`;
}

function StepText({ step }: Readonly<{ step: Step }>) {
  const split = step.text.indexOf(" -> ");
  if (step.kind !== "tool" || split < 0) return <>{step.text}</>;
  return (
    <details>
      <summary>{step.text.slice(0, split)}</summary>
      {step.text.slice(split + 4)}
    </details>
  );
}

export function Steps({
  claimId,
  refresh,
}: Readonly<{ claimId: string; refresh: number }>) {
  const steps = useApi(endpoints.steps(claimId), refresh);
  if (!steps || steps instanceof Error) return null;
  if (steps.length === 0) {
    return (
      <section className="panel">
        <h2>What the agent did</h2>
        <p>The agent has not started on this claim.</p>
      </section>
    );
  }
  const models = steps.filter((step) => step.kind === "model");
  const reads = steps.filter((step) => step.kind === "read");
  return (
    <>
      <section className="panel" aria-label="What the agent read">
        <h2>What the agent read</h2>
        {reads.length === 0 ? (
          <p>
            The agent has not read any sections of the wording or the manual.
          </p>
        ) : (
          <ol className="reads">
            {reads.map((read) => (
              <li key={read.step_id}>{read.text}</li>
            ))}
          </ol>
        )}
      </section>
      <section className="panel">
        <h2>What the agent did</h2>
        <table className="timeline">
          <thead>
            <tr>
              <th>Step</th>
              <th>What happened</th>
              <th className="number">Time</th>
              <th className="number">Tokens in / out</th>
              <th className="number">Cost</th>
            </tr>
          </thead>
          <tbody>
            {steps.map((step) => (
              <tr key={step.step_id}>
                <td>
                  <span className={`kind kind-${step.kind}`}>
                    {label(step.kind)}
                  </span>
                </td>
                <td className="mono step-text">
                  <StepText step={step} />
                </td>
                <td className="number mono">
                  {step.kind === "note" ? "" : `${step.seconds.toFixed(2)}s`}
                </td>
                <td className="number mono">
                  {tokens(step.input_tokens, step.output_tokens)}
                </td>
                <td className="number mono">
                  {step.kind === "model" ? cost(step.cost) : ""}
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th colSpan={2}>
                {models.length} model calls,{" "}
                {steps.filter((step) => step.kind === "tool").length} tool calls
              </th>
              <th className="number mono">
                {sum(steps, (s) => s.seconds).toFixed(2)}s
              </th>
              <th className="number mono">
                {tokens(
                  sum(models, (s) => s.input_tokens),
                  sum(models, (s) => s.output_tokens),
                )}
              </th>
              <th className="number mono">
                {cost(sum(models, (s) => s.cost))}
              </th>
            </tr>
          </tfoot>
        </table>
      </section>
    </>
  );
}
