import { endpoints, type Comparison } from "./api";
import { cost, label, money } from "./format";
import { useApi } from "./useApi";

interface Row {
  claimId: string;
  results: Map<string, Comparison>;
}

function rowsOf(comparisons: Comparison[]): Row[] {
  const rows = new Map<string, Row>();
  for (const c of comparisons) {
    const row = rows.get(c.claim_id) ?? {
      claimId: c.claim_id,
      results: new Map<string, Comparison>(),
    };
    row.results.set(c.implementation, c);
    rows.set(c.claim_id, row);
  }
  return [...rows.values()];
}

function agrees(row: Row, implementations: string[]): boolean {
  const verdicts = implementations.map((impl) => {
    const c = row.results.get(impl);
    return c ? `${c.decision}:${String(c.payout)}` : "missing";
  });
  return !verdicts.includes("missing") && new Set(verdicts).size === 1;
}

function verdict(c: Comparison): string {
  if (c.decision === "approve") return `Approve ${money(c.payout)}`;
  if (c.decision === "none") return "No decision";
  return label(c.decision);
}

function Verdict({ comparison }: Readonly<{ comparison?: Comparison }>) {
  if (!comparison) return <td>Not run</td>;
  const steps = comparison.steps;
  const models = steps.filter((s) => s.kind === "model").length;
  const tools = steps.filter((s) => s.kind === "tool").length;
  return (
    <td>
      <details>
        <summary>{verdict(comparison)}</summary>
        <p>{comparison.reasons}</p>
        <p className="muted">
          {comparison.policy_section} · {models} model calls, {tools} tool calls
          · {comparison.seconds.toFixed(1)}s · {cost(comparison.cost)}
        </p>
      </details>
    </td>
  );
}

function Totals({
  comparisons,
  implementations,
  agreed,
  claims,
}: Readonly<{
  comparisons: Comparison[];
  implementations: string[];
  agreed: number;
  claims: number;
}>) {
  return (
    <section className="panel" aria-label="Comparison totals">
      <h2>Head to head</h2>
      <p>
        The implementations agree on <strong>{agreed}</strong> of {claims}{" "}
        claims (same decision and payout), on {comparisons[0].model}.
      </p>
      <table>
        <thead>
          <tr>
            <th>Implementation</th>
            <th className="number">Approve</th>
            <th className="number">Decline</th>
            <th className="number">Refer</th>
            <th className="number">No decision</th>
            <th className="number">Total time</th>
            <th className="number">Tokens in / out</th>
            <th className="number">Cost</th>
          </tr>
        </thead>
        <tbody>
          {implementations.map((impl) => {
            const mine = comparisons.filter((c) => c.implementation === impl);
            const count = (d: Comparison["decision"]) =>
              mine.filter((c) => c.decision === d).length;
            const sum = (pick: (c: Comparison) => number) =>
              mine.reduce((total, c) => total + pick(c), 0);
            return (
              <tr key={impl}>
                <td>{impl}</td>
                <td className="number mono">{count("approve")}</td>
                <td className="number mono">{count("decline")}</td>
                <td className="number mono">{count("refer")}</td>
                <td className="number mono">{count("none")}</td>
                <td className="number mono">
                  {sum((c) => c.seconds).toFixed(1)}s
                </td>
                <td className="number mono">
                  {sum((c) => c.input_tokens).toLocaleString("en-US")} /{" "}
                  {sum((c) => c.output_tokens).toLocaleString("en-US")}
                </td>
                <td className="number mono">{cost(sum((c) => c.cost))}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

export function Compare() {
  const comparisons = useApi(endpoints.comparisons);
  if (!comparisons) return null;
  if (comparisons instanceof Error) {
    return <p role="alert">Could not load the comparison.</p>;
  }
  if (comparisons.length === 0) {
    return (
      <section className="panel">
        <h2>Head to head</h2>
        <p>
          No comparison yet. Run <code>uv run -m agent.compare</code> to dry-run
          both implementations on the queue.
        </p>
      </section>
    );
  }
  const implementations = [
    ...new Set(comparisons.map((c) => c.implementation)),
  ];
  const rows = rowsOf(comparisons);
  const agreed = rows.filter((row) => agrees(row, implementations)).length;
  return (
    <>
      <Totals
        comparisons={comparisons}
        implementations={implementations}
        agreed={agreed}
        claims={rows.length}
      />
      <section className="panel" aria-label="Side by side">
        <h2>Side by side</h2>
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              {implementations.map((impl) => (
                <th key={impl}>{impl}</th>
              ))}
              <th>Agree</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.claimId}>
                <td className="mono">
                  <a href={`#/claims/${row.claimId}`}>{row.claimId}</a>
                </td>
                {implementations.map((impl) => (
                  <Verdict key={impl} comparison={row.results.get(impl)} />
                ))}
                <td>
                  {agrees(row, implementations) ? (
                    <span className="badge status-decided">Agree</span>
                  ) : (
                    <span className="badge status-waiting">Differ</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
