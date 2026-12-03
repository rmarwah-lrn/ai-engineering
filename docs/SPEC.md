# The claims pilot

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The pilot

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the sections of the policy wording and the claims manual the claim needs
- approve, decline or refer the claim
- work out the payout when it approves, with a tool that applies our payout rules
- explain the decision in two or three sentences, along with the relevant section of the policy
- pay an approved claim once its decision is recorded

When it approves a payout over the limit, the agent stops and waits for a handler, keeping everything it has worked out. As soon as a handler signs off on the dashboard, the agent picks the claim up from where it stopped and pays it; between the sign-off and the payment the claim shows as in progress, and the payment records who signed off and when. If the agent isn't running at that moment, it picks the claim up the next time it runs.

A handler starts a dispatch from the dashboard, choosing how many claim agents work at once, from 1 to 25. A dispatch works every claim left in progress and every waiting claim, oldest submitted first, with no model choosing the order. Only one dispatch or evaluation runs at a time.

If the agent is stopped partway through a claim, by a crash or a restart, it carries on from where it got to on the next dispatch, without counting a new attempt. A claim that hits a rate limit or a timeout waits and carries on from where it got to; one still hitting them stays in progress for the next dispatch. A claim whose run fails with any other error, or ends without a decision, goes back in the queue and the same dispatch tries it once more; after a second failure it is left for a handler. One bad claim never stops a dispatch, and no claim is ever decided or paid twice.

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the team needs to see

- The queue, with where each claim stands: waiting, in progress, waiting for sign-off or decided.
- Each claim in full, with the agent's decision and its reasons.
- What the agent is doing on a claim while it works, step by step.
- The agent's instructions, read only.
- Each dispatch: its claims and where each stands, then a summary from our records of what was approved, declined and referred, each payout waiting for a sign-off, and each claim left for a handler or still in progress, with the dispatch's model cost and time.
- The cost and time of every claim: the tokens and cost of each model call, and the time the agent spent working on it, leaving out any wait for a sign-off.
- A scoreboard of evaluations: the agent on copies of our two labelled sets, scored against our handlers' decisions for accuracy, precision, recall and kappa, with a confusion matrix, the cost of its mistakes, the straight-through rate, and model cost and time per claim.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- Decisions follow the policy wording, which always comes first, and the claims manual, which covers what the wording leaves open, such as repeat claims, losses to wild animals and meals without receipts.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` and our handlers' decisions on both labelled sets are for scoring the agent; they stay out of the queue, and the agent never sees the decisions.

## Not for now

- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.