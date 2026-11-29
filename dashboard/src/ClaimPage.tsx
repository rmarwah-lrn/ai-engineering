import { type Claim, endpoints } from "./api";
import { ClaimStory, HistoryPanel, PolicyPanel } from "./ClaimDetails";
import { DecisionPanel } from "./DecisionPanel";
import { StatusBadge } from "./StatusBadge";
import { useApi } from "./useApi";

export function ClaimPage({ claimId }: Readonly<{ claimId: string }>) {
  const claim = useApi(endpoints.claim(claimId));
  if (claim instanceof Error) return <p role="alert">{claim.message}</p>;
  if (!claim) return <p>Loading {claimId}</p>;
  return (
    <>
      <header className="claim-header">
        <a href="#/">Back to the queue</a>
        <h2>
          <span className="mono">{claim.claim_id}</span> {claim.summary}
        </h2>
        <StatusBadge status={claim.status} />
      </header>
      <div className="columns">
        <div>
          <DecisionPanel claim={claim} />
          <ClaimStory claim={claim} />
        </div>
        <div>
          <PolicyAndHistory claim={claim} />
        </div>
      </div>
    </>
  );
}

function PolicyAndHistory({ claim }: Readonly<{ claim: Claim }>) {
  const policy = useApi(endpoints.policy(claim.policy_id));
  const history = useApi(endpoints.history(claim.customer_id));
  return (
    <>
      {policy && !(policy instanceof Error) && <PolicyPanel policy={policy} />}
      {history && !(history instanceof Error) && (
        <HistoryPanel history={history} />
      )}
    </>
  );
}
