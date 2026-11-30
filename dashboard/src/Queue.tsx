import { endpoints, type QueueEntry } from "./api";
import { label, money } from "./format";
import { StatusBadge } from "./StatusBadge";
import { useApi } from "./useApi";

export function Queue({ refresh = 0 }: Readonly<{ refresh?: number }>) {
  const claims = useApi(endpoints.queue, refresh);
  if (claims instanceof Error) return <p role="alert">{claims.message}</p>;
  if (!claims) return <p>Loading the queue</p>;
  return (
    <section className="panel">
      <h2>Claims queue</h2>
      <table>
        <thead>
          <tr>
            <th>Claim</th>
            <th>Type</th>
            <th>Summary</th>
            <th className="number">Claimed</th>
            <th>Status</th>
            <th>Decision</th>
          </tr>
        </thead>
        <tbody>
          {claims.map((claim) => (
            <tr key={claim.claim_id}>
              <td>
                <a className="mono" href={`#/claims/${claim.claim_id}`}>
                  {claim.claim_id}
                </a>
              </td>
              <td>{label(claim.claim_type)}</td>
              <td>{claim.summary}</td>
              <td className="number mono">{money(claim.amount_claimed)}</td>
              <td>
                <StatusBadge status={claim.status} />
              </td>
              <td className="nowrap">{decisionText(claim)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function decisionText({ decision, payout }: QueueEntry): string {
  if (!decision) return "";
  if (decision !== "approve" || payout === null) return label(decision);
  return `Approve ${money(payout)}`;
}
