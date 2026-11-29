import { endpoints } from "./api";
import { useApi } from "./useApi";

export function Steps({
  claimId,
  refresh,
}: Readonly<{ claimId: string; refresh: number }>) {
  const steps = useApi(endpoints.steps(claimId), refresh);
  if (!steps || steps instanceof Error) return null;
  return (
    <section className="panel">
      <h2>What the agent did</h2>
      {steps.length === 0 ? (
        <p>The agent has not started on this claim.</p>
      ) : (
        <ol className="steps">
          {steps.map((step) => (
            <li key={step.step_id} className="mono">
              {step.text}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
