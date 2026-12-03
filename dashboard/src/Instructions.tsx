import { endpoints } from "./api";
import { useApi } from "./useApi";

export function Instructions() {
  const instructions = useApi(endpoints.instructions);
  if (instructions instanceof Error)
    return <p role="alert">{instructions.message}</p>;
  if (!instructions) return <p>Loading the instructions</p>;
  return (
    <>
      <section className="panel" aria-label="Working a claim">
        <h2>Working a claim</h2>
        <p className="section-ref">
          Read only. The dispatcher hands each claim to a claim agent of its
          own, which works it with these instructions.
        </p>
        <pre className="instructions">{instructions.claim}</pre>
      </section>
    </>
  );
}
