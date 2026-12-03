import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type {
  Claim,
  Evaluation,
  EvaluationDetail,
  Measures,
  ScoredClaim,
} from "./api";
import { claim, fakeApi, history, policy } from "./fixtures";

const evaluation: Evaluation = {
  dispatch_id: 12,
  kind: "evaluation",
  n: 25,
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  evaluation_set: "held_out",
  tiny: true,
  status: "finished",
  started_at: "2026-12-03 09:00:00",
  finished_at: "2026-12-03 09:01:00",
  seconds: 60,
  cost: 0.05,
  input_tokens: 1000,
  output_tokens: 100,
  claim_seconds: 200,
  measures: {
    claims: 5,
    decision_accuracy: 0.8,
    accuracy: 0.6,
    precision: 0.75,
    recall: 1,
    kappa: 0.6875,
    confusion: {
      approve: { approve: 2, decline: 1, refer: 0 },
      decline: { approve: 0, decline: 1, refer: 0 },
      refer: { approve: 0, decline: 0, refer: 1 },
    },
    cost_of_mistakes: 1550,
    straight_through: 0.8,
    cost_per_claim: 0.01,
    seconds_per_claim: 40,
    run_seconds: 60,
  },
};

const running: Evaluation = {
  ...evaluation,
  dispatch_id: 13,
  status: "running",
  tiny: false,
  evaluation_set: "evaluation",
  finished_at: null,
  seconds: null,
  measures: {},
};

function scored(
  copy_of: string,
  expected: [ScoredClaim["expected_decision"], number],
  agent: [ScoredClaim["decision"], number | null],
  mistake_cost: number,
): ScoredClaim {
  const decision = agent[0];
  const decision_right = (decision ?? "refer") === expected[0];
  return {
    claim_id: `EV12-${copy_of}`,
    copy_of,
    status: "decided",
    decision,
    payout: agent[1],
    reasons: decision ? `Reasons for ${copy_of}` : null,
    expected_decision: expected[0],
    expected_payout: expected[1],
    scored_as: decision ?? "refer",
    decision_right,
    right: decision_right && mistake_cost === 0,
    mistake_cost,
    cost: 0.01,
    seconds: 40,
  };
}

const detail: EvaluationDetail = {
  ...evaluation,
  claims: [
    scored("CLM-1101", ["approve", 420], ["approve", 420], 0),
    scored("CLM-1102", ["approve", 500], ["approve", 450], 50),
    scored("CLM-1103", ["approve", 300], ["decline", 0], 1500),
    scored("CLM-1104", ["decline", 0], ["decline", 0], 0),
    scored("CLM-1105", ["refer", 0], [null, null], 0),
  ],
};

beforeEach(() => {
  window.location.hash = "#/scoreboard";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("lists the evaluations, newest first, with every measure", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/evaluations": [running, evaluation] })),
  );
  render(<App />);
  const board = within(
    await screen.findByRole("region", { name: "Scoreboard" }),
  );
  const rows = await board.findAllByRole("row");
  expect(rows.map((row) => row.textContent)).toEqual([
    "EvaluationDecision accuracyAccuracyPrecisionRecallKappaCost of mistakesStraight throughModel cost per claimTime per claimRun time",
    "#13 Evaluation set Runningopenai/gpt-6-luna, reasoning low · 25 at onceNo claims worked yet",
    "#12 Held-out set, tiny Finishedopenai/gpt-6-luna, reasoning low · 25 at once80%60%75%100%0.69$1,550.0080%$0.010040.0s1m 00s",
  ]);
  expect(board.getByRole("link", { name: "#12" }).getAttribute("href")).toBe(
    "#/scoreboard/12",
  );
});

it("says when there are no evaluations yet", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/evaluations": [] })));
  render(<App />);
  expect(await screen.findByText("No evaluations yet.")).toBeDefined();
});

it("starts an evaluation on a set, whole or tiny, with N agents", async () => {
  const posts: [string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(
      fakeApi({ "/evaluations": [] }, (path, body) => posts.push([path, body])),
    ),
  );
  render(<App />);
  await screen.findByText("No evaluations yet.");
  fireEvent.change(screen.getByLabelText("Set"), {
    target: { value: "held_out" },
  });
  fireEvent.change(screen.getByLabelText("Claims"), {
    target: { value: "whole" },
  });
  fireEvent.change(screen.getByLabelText("Claim agents at once"), {
    target: { value: "25" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start an evaluation" }));
  await vi.waitFor(() => {
    expect(posts).toEqual([
      [
        "/evaluations/start",
        { n: 25, evaluation_set: "held_out", tiny: false },
      ],
    ]);
  });
});

it("says why an evaluation didn't start", async () => {
  const routes = fakeApi({ "/evaluations": [] });
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(
            new Response(
              JSON.stringify({ detail: "A dispatch is already running." }),
              { status: 409 },
            ),
          )
        : routes(input),
    ),
  );
  render(<App />);
  await screen.findByText("No evaluations yet.");
  fireEvent.click(screen.getByRole("button", { name: "Start an evaluation" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "A dispatch is already running.",
  );
});

it("opens an evaluation to its claims, with the misses marked", async () => {
  window.location.hash = "#/scoreboard/12";
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/evaluations/12": detail })));
  render(<App />);
  const claims = within(await screen.findByRole("region", { name: "Claims" }));
  const rows = claims.getAllByRole("row").slice(1);
  expect(rows.map((row) => row.textContent)).toEqual([
    "CLM-1101Approve $420.00Approve $420.00Reasons for CLM-1101Right$0.00$0.010040.0s",
    "CLM-1102Approve $500.00Approve $450.00Reasons for CLM-1102Wrong amount$50.00$0.010040.0s",
    "CLM-1103Approve $300.00DeclineReasons for CLM-1103Miss$1,500.00$0.010040.0s",
    "CLM-1104DeclineDeclineReasons for CLM-1104Right$0.00$0.010040.0s",
    "CLM-1105ReferNo decisionRight$0.00$0.010040.0s",
  ]);
  expect(rows.map((row) => row.className)).toEqual([
    "",
    "miss",
    "miss",
    "",
    "",
  ]);
  expect(
    claims.getByRole("link", { name: "CLM-1103" }).getAttribute("href"),
  ).toBe("#/claims/EV12-CLM-1103");
  expect(claims.getByText("2 of 5 not right")).toBeDefined();
  const measures = within(screen.getByRole("region", { name: "Measures" }));
  expect(measures.getByText("$1,550.00")).toBeDefined();
  expect(measures.getByText(/60% \(the right decision/)).toBeDefined();
  expect(measures.getByText(/75% of the agent's approvals/)).toBeDefined();
  expect(measures.getByText(/0\.69 \(agreement beyond chance/)).toBeDefined();
  const matrix = within(
    screen.getByRole("region", { name: "Confusion matrix" }),
  );
  expect(matrix.getAllByRole("row").map((row) => row.textContent)).toEqual([
    "Handler ↓ · Agent →ApproveDeclineRefer",
    "Approve210",
    "Decline010",
    "Refer001",
  ]);
});

it("shows an evaluation's copy with no sign-off form", async () => {
  window.location.hash = "#/claims/EV12-CLM-1101";
  const copy: Claim = {
    ...claim,
    claim_id: "EV12-CLM-1101",
    status: "awaiting_signoff",
    evaluation_id: 12,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(
      fakeApi({
        "/claims/EV12-CLM-1101": copy,
        "/claims/EV12-CLM-1101/steps": [],
        "/policies/POL-2001": policy,
        "/customers/CUS-3001/history": history,
        "/handlers": [],
      }),
    ),
  );
  render(<App />);
  expect(
    await screen.findByText(/A copy of CLM-1101 for evaluation #12/),
  ).toBeDefined();
  expect(screen.queryByLabelText("Handler")).toBeNull();
  expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
  expect(
    screen
      .getByRole("link", { name: "Back to evaluation #12" })
      .getAttribute("href"),
  ).toBe("#/scoreboard/12");
});

it("shows a dash for a measure that can't be worked out", async () => {
  const noApprovals: Evaluation = {
    ...evaluation,
    measures: {
      ...(evaluation.measures as Measures),
      precision: null,
      recall: null,
      kappa: null,
    },
  };
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/evaluations": [noApprovals] })));
  render(<App />);
  const board = within(
    await screen.findByRole("region", { name: "Scoreboard" }),
  );
  const row = (await board.findAllByRole("row"))[1];
  expect(row.textContent).toContain("80%60%–––$1,550.00");
});
