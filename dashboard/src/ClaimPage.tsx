import { useEffect, useState } from "react";
import { type Claim, endpoints } from "./api";
import { ClaimStory, HistoryPanel, PolicyPanel } from "./ClaimDetails";
import { DecisionPanel } from "./DecisionPanel";
import { Runs } from "./Runs";
import { SignOff } from "./SignOff";
import { StatusBadge } from "./StatusBadge";
import { Steps } from "./Steps";
import { useApi } from "./useApi";

const POLL_MS = 2000;

export function ClaimPage({ claimId }: Readonly<{ claimId: string }>) {
  const [refresh, setRefresh] = useState(0);
  const claim = useApi(endpoints.claim(claimId), refresh);
  // The agent records its run's stats last, so poll until they arrive, and while
  // a signed-off claim waits for the agent to pay it.
  const live =
    claim !== null &&
    !(claim instanceof Error) &&
    (claim.runs.length === 0 || claim.status === "in_progress");

  useEffect(() => {
    if (!live) return;
    const timer = setInterval(() => {
      setRefresh((n) => n + 1);
    }, POLL_MS);
    return () => {
      clearInterval(timer);
    };
  }, [live]);

  if (claim instanceof Error) return <p role="alert">{claim.message}</p>;
  if (!claim) return <p>Loading {claimId}</p>;
  return (
    <>
      <header className="claim-header">
        {claim.evaluation_id === null ? (
          <a href="#/">Back to the queue</a>
        ) : (
          <a href={`#/scoreboard/${String(claim.evaluation_id)}`}>
            Back to evaluation #{claim.evaluation_id}
          </a>
        )}
        <h2>
          <span className="mono">{claim.claim_id}</span> {claim.summary}
        </h2>
        <StatusBadge status={claim.status} />
      </header>
      <div className="columns">
        <div>
          {claim.evaluation_id === null ? (
            <SignOff
              claim={claim}
              onSignedOff={() => {
                setRefresh((n) => n + 1);
              }}
            />
          ) : (
            <section className="panel" aria-label="Evaluation copy">
              <p>
                A copy of {claim.claim_id.replace(/^EV\d+-/, "")} for evaluation
                #{claim.evaluation_id}. It never shows in the queue, and nobody
                signs it off: an approval held for sign-off counts as finished.
              </p>
            </section>
          )}
          <DecisionPanel claim={claim} />
          <Runs runs={claim.runs} />
          <Steps claimId={claimId} refresh={refresh} />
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
