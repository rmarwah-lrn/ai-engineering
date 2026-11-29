import type { Run } from "./api";
import { cost } from "./format";

export function Runs({ runs }: Readonly<{ runs: Run[] }>) {
  if (runs.length === 0) return null;
  return (
    <section className="panel">
      <h2>Agent runs</h2>
      <table>
        <thead>
          <tr>
            <th>Implementation</th>
            <th>Model</th>
            <th className="number">Time</th>
            <th className="number">Tokens in / out</th>
            <th className="number">Cost</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.run_id}>
              <td>{run.implementation}</td>
              <td className="mono">{run.model}</td>
              <td className="number mono">{run.seconds.toFixed(1)}s</td>
              <td className="number mono">
                {run.input_tokens.toLocaleString("en-US")} /{" "}
                {run.output_tokens.toLocaleString("en-US")}
              </td>
              <td className="number mono">{cost(run.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
