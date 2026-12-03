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

export type TodoStatus = "to_do" | "in_progress" | "done" | "left_for_handler";

export interface Todo {
  claim_id: string;
  text: string;
  status: TodoStatus;
}

export interface QueueRun {
  run_id: number;
  implementation: string;
  model: string;
  cap: number;
  status: "running" | "finished" | "failed";
  summary: string;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  started_at: string;
  finished_at: string | null;
  todos: Todo[];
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
  latestRun: endpoint<QueueRun | null>("/queue-runs/latest"),
  comparisons: endpoint<Comparison[]>("/comparisons"),
  claim: (id: string) => endpoint<Claim>(`/claims/${id}`),
  steps: (id: string) => endpoint<Step[]>(`/claims/${id}/steps`),
  policy: (id: string) => endpoint<Policy>(`/policies/${id}`),
  history: (id: string) => endpoint<History>(`/customers/${id}/history`),
  handlers: endpoint<Handler[]>("/handlers"),
  instructions: endpoint<{ queue: string; claim: string }>("/instructions"),
};

export async function get<T>({ path }: Endpoint<T>): Promise<T> {
  const response = await fetch(`/api${path}`);
  if (!response.ok) throw new Error(`${path}: ${String(response.status)}`);
  return (await response.json()) as T;
}

export async function post(path: string, body: object): Promise<unknown> {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${path}: ${String(response.status)}`);
  return response.json();
}
