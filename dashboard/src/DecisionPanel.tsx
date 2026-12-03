import type { Claim } from "./api";
import { label, money, when } from "./format";

export function DecisionPanel({ claim }: Readonly<{ claim: Claim }>) {
  const decision = claim.decision;
  if (!decision) {
    return (
      <section className="panel">
        <h2>Decision</h2>
        <p>The agent has not decided this claim yet.</p>
      </section>
    );
  }
  return (
    <section className="panel">
      <h2>Decision</h2>
      <p className={`decision decision-${decision.decision}`}>
        {label(decision.decision)}
        {decision.decision === "approve" && (
          <span className="mono"> {money(decision.payout)}</span>
        )}
      </p>
      <p>{decision.reasons}</p>
      <p className="section-ref">{decision.policy_section}</p>
      {decision.signed_off_by && decision.paid_amount === null && (
        <p>
          Signed off by {decision.signed_off_by}
          {decision.signed_off_at && ` on ${when(decision.signed_off_at)}`}. The
          agent is picking the claim back up to pay it.
        </p>
      )}
      {decision.paid_amount !== null && (
        <p>
          Paid <span className="mono">{money(decision.paid_amount)}</span>
          {decision.paid_at && ` on ${when(decision.paid_at)}`}
          {decision.signed_off_by &&
            ` after sign-off by ${decision.signed_off_by}`}
          {decision.signed_off_at && ` on ${when(decision.signed_off_at)}`}
        </p>
      )}
    </section>
  );
}
