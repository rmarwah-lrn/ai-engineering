import type { Claim, History, Policy } from "./api";
import { label, money } from "./format";

export function ClaimStory({ claim }: Readonly<{ claim: Claim }>) {
  return (
    <section className="panel">
      <h2>The claim</h2>
      <dl className="facts">
        <dt>Type</dt>
        <dd>{label(claim.claim_type)}</dd>
        <dt>Incident</dt>
        <dd>
          {claim.incident_date}, {claim.incident_location}
        </dd>
        <dt>Submitted</dt>
        <dd>{claim.submitted_on}</dd>
        <dt>Claimed</dt>
        <dd className="mono">{money(claim.amount_claimed)}</dd>
      </dl>
      <blockquote className="story">{claim.story}</blockquote>
      <h3>Items</h3>
      <table>
        <tbody>
          {claim.items.map((item) => (
            <tr key={item.description}>
              <td>{item.description}</td>
              <td>{label(item.category)}</td>
              <td className="number mono">{money(item.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>Documents</h3>
      {claim.documents.map((document) => (
        <details key={document.name}>
          <summary>{document.name}</summary>
          <p>{document.content}</p>
        </details>
      ))}
    </section>
  );
}

export function PolicyPanel({ policy }: Readonly<{ policy: Policy }>) {
  return (
    <section className="panel">
      <h2>Policy</h2>
      <dl className="facts">
        <dt>Policy</dt>
        <dd className="mono">{policy.policy_id}</dd>
        <dt>Plan</dt>
        <dd>{policy.plan_details.name}</dd>
        <dt>Deductible</dt>
        <dd className="mono">{money(policy.plan_details.deductible)}</dd>
        <dt>Add-ons</dt>
        <dd>{policy.add_on_details.map((a) => a.name).join(", ") || "None"}</dd>
        <dt>Trip</dt>
        <dd>
          {policy.trip.destination}, {policy.trip.departs_on} to{" "}
          {policy.trip.returns_on}
        </dd>
        <dt>Trip cost</dt>
        <dd className="mono">{money(policy.trip.trip_cost)}</dd>
        <dt>Travelers</dt>
        <dd>{policy.travelers.join(", ")}</dd>
        <dt>Bought</dt>
        <dd>{policy.purchased_on}</dd>
      </dl>
    </section>
  );
}

export function HistoryPanel({ history }: Readonly<{ history: History }>) {
  return (
    <section className="panel">
      <h2>Claim history</h2>
      {history.previous_claims.length === 0 ? (
        <p>No earlier claims.</p>
      ) : (
        <ul className="plain">
          {history.previous_claims.map((c) => (
            <li key={c.claim_id}>
              <span className="mono">{c.claim_id}</span> {c.filed_on}:{" "}
              {c.summary}. {label(c.outcome)}, {money(c.amount_paid)}.
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
