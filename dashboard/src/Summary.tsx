import { endpoints, type Status, type Summary as SummaryData } from "./api";
import { cost, money, statusLabels } from "./format";
import { useApi } from "./useApi";

const statuses: Status[] = [
  "waiting",
  "in_progress",
  "awaiting_signoff",
  "decided",
  "needs_handler",
];

function Tile({
  label,
  value,
  className = "",
}: Readonly<{ label: string; value: string; className?: string }>) {
  return (
    <div className={`tile ${className}`}>
      <span className="tile-value mono">{value}</span>
      <span className="tile-label">{label}</span>
    </div>
  );
}

function RunTable({ runs }: Readonly<{ runs: SummaryData["runs"] }>) {
  if (runs.length === 0) return <p>The agent has not run yet.</p>;
  return (
    <table>
      <thead>
        <tr>
          <th>Implementation</th>
          <th className="number">Runs</th>
          <th className="number">Total time</th>
          <th className="number">Average time</th>
          <th className="number">Tokens in / out</th>
          <th className="number">Cost</th>
          <th className="number">Cost per claim</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.implementation}>
            <td>{r.implementation}</td>
            <td className="number mono">{r.runs}</td>
            <td className="number mono">{r.seconds.toFixed(1)}s</td>
            <td className="number mono">{r.average_seconds.toFixed(1)}s</td>
            <td className="number mono">
              {r.input_tokens.toLocaleString("en-US")} /{" "}
              {r.output_tokens.toLocaleString("en-US")}
            </td>
            <td className="number mono">{cost(r.cost)}</td>
            <td className="number mono">{cost(r.cost / r.runs)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Summary({ refresh = 0 }: Readonly<{ refresh?: number }>) {
  const summary = useApi(endpoints.summary, refresh);
  if (!summary || summary instanceof Error) return null;
  return (
    <section className="panel summary" aria-label="Queue summary">
      <h2>Summary</h2>
      <div className="tiles">
        {statuses.map((status) => (
          <Tile
            key={status}
            label={statusLabels[status]}
            value={String(summary.statuses[status])}
            className={`status-${status}`}
          />
        ))}
      </div>
      <div className="tiles">
        <Tile label="Approved" value={String(summary.decisions.approve)} />
        <Tile label="Declined" value={String(summary.decisions.decline)} />
        <Tile label="Referred" value={String(summary.decisions.refer)} />
        <Tile label="Total approved" value={money(summary.money.approved)} />
        <Tile label="Paid" value={money(summary.money.paid)} />
        <Tile
          label="Waiting for sign-off"
          value={money(summary.money.awaiting_signoff)}
        />
      </div>
      <h3>Agent runs</h3>
      <RunTable runs={summary.runs} />
    </section>
  );
}
