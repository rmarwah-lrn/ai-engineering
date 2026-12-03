import { type SyntheticEvent, useState } from "react";
import { type Claim, endpoints, post } from "./api";
import { money } from "./format";
import { useApi } from "./useApi";

export function SignOff({
  claim,
  onSignedOff,
}: Readonly<{ claim: Claim; onSignedOff: () => void }>) {
  const handlers = useApi(endpoints.handlers);
  const [handlerId, setHandlerId] = useState("");
  const [error, setError] = useState("");

  if (claim.status !== "awaiting_signoff" || !claim.decision) return null;
  const payout = claim.decision.payout;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    post(`/claims/${claim.claim_id}/sign-off`, { handler_id: handlerId })
      .then(onSignedOff)
      .catch((reason: unknown) => {
        setError(reason instanceof Error ? reason.message : "Sign-off failed");
      });
  }

  return (
    <section className="panel signoff">
      <h2>Sign-off needed</h2>
      <p>
        The payout of <span className="mono">{money(payout)}</span> is over the
        $1,000.00 approval limit. Once a handler signs off, the agent picks the
        claim back up and pays it.
      </p>
      <form onSubmit={submit}>
        <label htmlFor="handler">Handler</label>
        <select
          id="handler"
          value={handlerId}
          onChange={(event) => {
            setHandlerId(event.target.value);
          }}
        >
          <option value="">Choose a handler</option>
          {Array.isArray(handlers) &&
            handlers.map((handler) => (
              <option key={handler.handler_id} value={handler.handler_id}>
                {handler.name}, {handler.role}
              </option>
            ))}
        </select>
        <button type="submit" disabled={!handlerId}>
          Sign off {money(payout)}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
