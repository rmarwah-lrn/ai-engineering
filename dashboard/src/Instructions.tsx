import { endpoints } from "./api";
import { useApi } from "./useApi";

export function Instructions() {
  const instructions = useApi(endpoints.instructions);
  if (instructions instanceof Error)
    return <p role="alert">{instructions.message}</p>;
  if (!instructions) return <p>Loading the instructions</p>;
  return (
    <>
      <section className="panel" aria-label="Running the queue">
        <h2>Running the queue</h2>
        <p className="section-ref">
          Read only. The queue agent plans the run, keeps the to-do list and
          hands each claim to the claim agent.
        </p>
        <pre className="instructions">{instructions.queue}</pre>
      </section>
      <section className="panel" aria-label="Working a claim">
        <h2>Working a claim</h2>
        <p className="section-ref">
          Read only. The claim agent works one claim from a clean start.
        </p>
        <pre className="instructions">{instructions.claim}</pre>
      </section>
    </>
  );
}
