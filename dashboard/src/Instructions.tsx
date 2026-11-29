import { endpoints } from "./api";
import { useApi } from "./useApi";

export function Instructions() {
  const instructions = useApi(endpoints.instructions);
  if (instructions instanceof Error)
    return <p role="alert">{instructions.message}</p>;
  if (!instructions) return <p>Loading the instructions</p>;
  return (
    <section className="panel">
      <h2>The agent's instructions</h2>
      <p className="section-ref">
        Read only. These are the instructions the UnderCover Agent works from.
      </p>
      <pre className="instructions">{instructions.text}</pre>
    </section>
  );
}
