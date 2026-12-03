export type Status =
  "waiting" | "in_progress" | "awaiting_signoff" | "decided" | "needs_handler";
export type DecisionKind = "approve" | "decline" | "refer";

export interface QueueEntry {
  claim_id: string;
  claim_type: string;
  summary: string;
  submitted_on: string;
  amount_claimed: number;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
}

export interface Decision {
  decision: DecisionKind;
  payout: number;
  reasons: string;
  policy_section: string;
  signed_off_by: string | null;
  signed_off_at: string | null;
  paid_amount: number | null;
  paid_at: string | null;
}

export interface Run {
  run_id: number;
  implementation: string;
  model: string;
  seconds: number;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  created_at: string;
}

export interface Claim {
  claim_id: string;
  policy_id: string;
  customer_id: string;
  claim_type: string;
  submitted_on: string;
  incident_date: string;
  incident_location: string;
  summary: string;
  story: string;
  items: { description: string; category: string; amount: number }[];
  amount_claimed: number;
  documents: { name: string; type: string; content: string }[];
  status: Status;
  evaluation_id: number | null;
  decision: Decision | null;
  runs: Run[];
}

export interface Policy {
  policy_id: string;
  plan: string;
  add_ons: string[];
  purchased_on: string;
  trip: {
    destination: string;
    departs_on: string;
    returns_on: string;
    trip_cost: number;
  };
  travelers: string[];
  plan_details: { name: string; deductible: number } & Record<
    string,
    string | number
  >;
  add_on_details: { add_on: string; name: string; effect: string }[];
}

export interface History {
  customer_id: string;
  customer_since: string;
  previous_claims: {
    claim_id: string;
    filed_on: string;
    claim_type: string;
    summary: string;
    outcome: string;
    amount_paid: number;
  }[];
}

export interface Step {
  step_id: number;
  kind: "model" | "tool" | "read" | "note";
  text: string;
  seconds: number;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  created_at: string;
}

export interface RunTotals {
  implementation: string;
  runs: number;
  seconds: number;
  average_seconds: number;
  input_tokens: number;
  output_tokens: number;
  cost: number;
}

export interface Summary {
  statuses: Record<Status, number>;
  decisions: Record<DecisionKind, number>;
  money: { approved: number; paid: number; awaiting_signoff: number };
  runs: RunTotals[];
}

export interface Comparison {
  comparison_id: number;
  batch: string;
  claim_id: string;
  implementation: string;
  model: string;
  decision: DecisionKind | "none";
  payout: number;
  reasons: string;
  policy_section: string;
  seconds: number;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  steps: Omit<Step, "step_id" | "created_at">[];
  created_at: string;
}

export interface RunClaim {
  claim_id: string;
  status: Status;
  attempts: number;
  decision: DecisionKind | null;
  payout: number | null;
  paid_amount: number | null;
}

export interface RunSummary {
  decisions: Record<DecisionKind, number>;
  awaiting_signoff: { claim_id: string; payout: number }[];
  needs_handler: string[];
  in_progress: string[];
}

export type RunStatus = "running" | "finished" | "stopped";

export interface Dispatch {
  dispatch_id: number;
  kind: "dispatch" | "evaluation";
  n: number;
  model: string;
  reasoning_effort: string;
  evaluation_set: "evaluation" | "held_out" | null;
  tiny: boolean;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  seconds: number | null;
  cost: number;
  input_tokens: number;
  output_tokens: number;
  claim_seconds: number;
  claims: RunClaim[];
  summary: RunSummary | null;
}

export type EvaluationSet = "evaluation" | "held_out";

export interface Measures {
  claims: number;
  decision_accuracy: number;
  accuracy: number;
  precision: number | null;
  recall: number | null;
  kappa: number | null;
  confusion: Record<DecisionKind, Record<DecisionKind, number>>;
  cost_of_mistakes: number;
  straight_through: number;
  cost_per_claim: number;
  seconds_per_claim: number;
  run_seconds: number | null;
}

export interface ScoredClaim {
  claim_id: string;
  copy_of: string;
  status: Status;
  decision: DecisionKind | null;
  payout: number | null;
  reasons: string | null;
  expected_decision: DecisionKind;
  expected_payout: number;
  scored_as: DecisionKind;
  decision_right: boolean;
  right: boolean;
  mistake_cost: number;
  cost: number;
  seconds: number;
}

export interface Evaluation extends Omit<Dispatch, "claims" | "summary"> {
  evaluation_set: EvaluationSet;
  measures: Measures | Record<string, never>;
}

export interface EvaluationDetail extends Evaluation {
  claims: ScoredClaim[];
}

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
}

export interface Endpoint<T> {
  path: string;
  type?: T;
}

function endpoint<T>(path: string): Endpoint<T> {
  return { path };
}

export const endpoints = {
  queue: endpoint<QueueEntry[]>("/claims"),
  summary: endpoint<Summary>("/summary"),
  latestDispatch: endpoint<Dispatch | null>("/dispatches/latest"),
  evaluations: endpoint<Evaluation[]>("/evaluations"),
  evaluation: (id: string) => endpoint<EvaluationDetail>(`/evaluations/${id}`),
  comparisons: endpoint<Comparison[]>("/comparisons"),
  claim: (id: string) => endpoint<Claim>(`/claims/${id}`),
  steps: (id: string) => endpoint<Step[]>(`/claims/${id}/steps`),
  policy: (id: string) => endpoint<Policy>(`/policies/${id}`),
  history: (id: string) => endpoint<History>(`/customers/${id}/history`),
  handlers: endpoint<Handler[]>("/handlers"),
  instructions: endpoint<{ claim: string }>("/instructions"),
};

export async function get<T>({ path }: Endpoint<T>): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) throw new Error(`${path}: ${String(response.status)}`);
  return (await response.json()) as T;
}

// A refusal from the backend carries the reason in its detail, when it has one.
async function refusal(path: string, response: Response): Promise<Error> {
  const body = (await response.json().catch(() => ({}))) as {
    detail?: unknown;
  };
  return new Error(
    typeof body.detail === "string"
      ? body.detail
      : `${path}: ${String(response.status)}`,
  );
}

export async function post(path: string, body: object): Promise<unknown> {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await refusal(path, response);
  return response.json();
}
