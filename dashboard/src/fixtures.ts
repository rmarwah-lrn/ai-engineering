import type { Claim, Handler, History, Policy, QueueEntry, Step } from "./api";

export const queue: QueueEntry[] = [
  {
    claim_id: "CLM-1001",
    claim_type: "trip_delay",
    summary: "Flight home canceled",
    submitted_on: "2026-06-24",
    amount_claimed: 420,
    status: "decided",
    decision: "approve",
    payout: 420,
  },
  {
    claim_id: "CLM-1002",
    claim_type: "baggage",
    summary: "Bag lost on the way out",
    submitted_on: "2026-06-25",
    amount_claimed: 1250,
    status: "awaiting_signoff",
    decision: "approve",
    payout: 1250,
  },
  {
    claim_id: "CLM-1003",
    claim_type: "emergency_medical",
    summary: "Clinic visit",
    submitted_on: "2026-06-26",
    amount_claimed: 300,
    status: "waiting",
    decision: null,
    payout: null,
  },
  {
    claim_id: "CLM-1004",
    claim_type: "passport",
    summary: "Passport stolen",
    submitted_on: "2026-06-27",
    amount_claimed: 200,
    status: "in_progress",
    decision: null,
    payout: null,
  },
  {
    claim_id: "CLM-1005",
    claim_type: "medical",
    summary: "Clinic visit in Lisbon",
    submitted_on: "2026-06-28",
    amount_claimed: 310,
    status: "needs_handler",
    decision: null,
    payout: null,
  },
];

export const claim: Claim = {
  claim_id: "CLM-1001",
  policy_id: "POL-2001",
  customer_id: "CUS-3001",
  claim_type: "trip_delay",
  submitted_on: "2026-06-24",
  incident_date: "2026-06-18",
  incident_location: "Rome, Italy",
  summary: "Flight home canceled",
  story: "My flight home from Rome was canceled.",
  items: [
    { description: "Airport hotel", category: "accommodation", amount: 245 },
  ],
  amount_claimed: 420,
  documents: [
    { name: "Hotel receipt", type: "receipt", content: "Total paid: $245.00." },
  ],
  status: "decided",
  evaluation_id: null,
  decision: {
    decision: "approve",
    payout: 1250,
    reasons: "A covered delay beyond the waiting period.",
    policy_section: "Section 3, Trip Delay",
    signed_off_by: "HND-01",
    signed_off_at: "2026-11-29 03:07:00",
    paid_amount: 1250,
    paid_at: "2026-11-29T03:07:02.512000",
  },
  runs: [
    {
      run_id: 1,
      implementation: "openai",
      model: "openai/gpt-6-luna",
      seconds: 9.56,
      input_tokens: 14443,
      output_tokens: 479,
      cost: 0.000864,
      created_at: "2026-11-29 03:06:10",
    },
  ],
};

export const policy: Policy = {
  policy_id: "POL-2001",
  plan: "premium",
  add_ons: ["electronics_plus"],
  purchased_on: "2026-04-22",
  trip: {
    destination: "Rome, Italy",
    departs_on: "2026-06-10",
    returns_on: "2026-06-18",
    trip_cost: 3100,
  },
  travelers: ["Maya Patel"],
  plan_details: { name: "UnderCover Premium", deductible: 50 },
  add_on_details: [
    { add_on: "electronics_plus", name: "Electronics Plus", effect: "More." },
  ],
};

export const history: History = {
  customer_id: "CUS-3001",
  customer_since: "2023-04-11",
  previous_claims: [
    {
      claim_id: "CLM-0412",
      filed_on: "2024-08-19",
      claim_type: "baggage_delay",
      summary: "Checked bag arrived 30 hours late",
      outcome: "approved",
      amount_paid: 140,
    },
  ],
};

function step(
  step_id: number,
  kind: Step["kind"],
  text: string,
  seconds = 0,
  tokens: [number, number, number] = [0, 0, 0],
): Step {
  const [input_tokens, output_tokens, cost] = tokens;
  return {
    step_id,
    kind,
    text,
    seconds,
    input_tokens,
    output_tokens,
    cost,
    created_at: "",
  };
}

export const steps: Step[] = [
  step(1, "model", "Asked for get_claim", 1.52, [1200, 30, 0.0002]),
  step(2, "tool", "get_claim(CLM-1001) -> {...}", 0.04),
  step(3, "model", "Replied", 2.25, [2400, 90, 0.0004]),
  step(4, "note", "Finished: Approved."),
];

export const handlers: Handler[] = [
  {
    handler_id: "HND-01",
    name: "Dana Whitfield",
    role: "Senior Claims Handler",
  },
  { handler_id: "HND-02", name: "Marcus Oyelaran", role: "Claims Handler" },
];

export type Routes = Record<string, unknown>;

export function fakeApi(
  routes: Routes,
  onPost: (path: string, body: unknown) => void = () => undefined,
) {
  return async (input: string, init?: RequestInit) => {
    const path = input.replace(/^\/api/, "");
    await Promise.resolve();
    if (init?.method === "POST") {
      onPost(path, JSON.parse(init.body as string));
      return new Response("{}");
    }
    return path in routes
      ? new Response(JSON.stringify(routes[path]))
      : new Response("{}", { status: 404 });
  };
}
