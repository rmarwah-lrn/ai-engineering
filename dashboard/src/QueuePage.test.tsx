import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Dispatch, RunClaim } from "./api";
import { fakeApi, queue } from "./fixtures";

function runClaim(
  claim_id: string,
  status: RunClaim["status"],
  decision: RunClaim["decision"] = null,
  payout: number | null = null,
): RunClaim {
  return {
    claim_id,
    status,
    attempts: 0,
    decision,
    payout,
    paid_amount: null,
  };
}

const running: Dispatch = {
  dispatch_id: 7,
  kind: "dispatch",
  n: 3,
  model: "openai/gpt-6-luna",
  reasoning_effort: "low",
  evaluation_set: null,
  tiny: false,
  status: "running",
  started_at: "2026-12-03 09:00:00",
  finished_at: null,
  seconds: null,
  cost: 0.0123,
  input_tokens: 9000,
  output_tokens: 400,
  claim_seconds: 42,
  claims: [
    runClaim("CLM-1001", "decided", "approve", 420),
    runClaim("CLM-1003", "in_progress"),
    runClaim("CLM-1002", "waiting"),
  ],
  summary: null,
};

const finished: Dispatch = {
  ...running,
  status: "finished",
  finished_at: "2026-12-03 09:01:30",
  seconds: 90,
  claim_seconds: 150,
  claims: [
    runClaim("CLM-1001", "decided", "approve", 420),
    runClaim("CLM-1003", "awaiting_signoff", "approve", 3750),
    runClaim("CLM-1002", "needs_handler"),
  ],
  summary: {
    decisions: { approve: 2, decline: 0, refer: 0 },
    awaiting_signoff: [{ claim_id: "CLM-1003", payout: 3750 }],
    needs_handler: ["CLM-1002"],
    in_progress: [],
  },
};

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function panel() {
  return within(screen.getByRole("region", { name: "Dispatch" }));
}

it("shows the dispatch's claims and where each stands", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/dispatches/latest": running, "/claims": queue })),
  );
  render(<App />);
  await screen.findByText("Running");
  const items = panel().getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "DecidedCLM-1001Approve $420.00",
    "In progressCLM-1003",
    "WaitingCLM-1002",
  ]);
  expect(
    panel().getByRole("link", { name: "CLM-1003" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1003");
  expect(
    panel().getByText(/3 at once · 1 of 3 settled · model cost \$0\.0123/),
  ).toBeDefined();
  expect(panel().queryByLabelText("What the dispatch did")).toBeNull();
});

it("follows the dispatch until it finishes, then shows the summary", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "/dispatches/latest": running,
    "/claims": queue,
  };
  const fetch = vi.fn(fakeApi(routes));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Running");
  routes["/dispatches/latest"] = finished;
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(await screen.findByText("Finished")).toBeDefined();
  const summary = within(panel().getByLabelText("What the dispatch did"));
  expect(summary.getByText("2 approved, 0 declined, 0 referred")).toBeDefined();
  expect(summary.getByText("CLM-1003 $3,750.00")).toBeDefined();
  expect(summary.getByText("CLM-1002")).toBeDefined();
  expect(summary.getByText("none")).toBeDefined();
  expect(
    panel().getByText(
      /model cost \$0\.0123 · 1m 30s, the agents working 2m 30s/,
    ),
  ).toBeDefined();
  // The queue and its summary refresh with the dispatch.
  expect(
    fetch.mock.calls.filter(([path]) => path === "/api/claims"),
  ).toHaveLength(2);
  // Once it has finished, the page looks for a new dispatch less often.
  const calls = fetch.mock.calls.length;
  await act(() => vi.advanceTimersByTimeAsync(4000));
  expect(fetch.mock.calls).toHaveLength(calls);
});

it("starts a dispatch with the number of claim agents chosen", async () => {
  const posts: [string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(
      fakeApi({ "/dispatches/latest": null, "/claims": queue }, (path, body) =>
        posts.push([path, body]),
      ),
    ),
  );
  render(<App />);
  await screen.findByText(/No dispatch yet/);
  const agents = panel().getByLabelText("Claim agents at once");
  expect((agents as HTMLSelectElement).value).toBe("3");
  expect(within(agents).getAllByRole("option")).toHaveLength(25);
  fireEvent.change(agents, { target: { value: "25" } });
  fireEvent.click(panel().getByRole("button", { name: "Start a dispatch" }));
  await vi.waitFor(() => {
    expect(posts).toEqual([["/dispatches/start", { n: 25 }]]);
  });
});

it("says why a start was refused", async () => {
  const routes = fakeApi({ "/dispatches/latest": finished, "/claims": queue });
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(
            new Response(
              JSON.stringify({ detail: "The agent's service isn't running." }),
              { status: 503 },
            ),
          )
        : routes(input),
    ),
  );
  render(<App />);
  await screen.findByText("Finished");
  fireEvent.click(panel().getByRole("button", { name: "Start a dispatch" }));
  expect((await panel().findByRole("alert")).textContent).toBe(
    "The agent's service isn't running.",
  );
});

it("says when the dispatcher is still choosing, or had nothing to do", async () => {
  const routes: Record<string, unknown> = {
    "/dispatches/latest": { ...running, claims: [] },
    "/claims": queue,
  };
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  expect(
    await screen.findByText("The dispatcher is choosing the claims."),
  ).toBeDefined();
  cleanup();
  routes["/dispatches/latest"] = { ...finished, claims: [] };
  render(<App />);
  expect(
    await screen.findByText("There were no claims to work."),
  ).toBeDefined();
});

it("notices a dispatch that starts after the page opened", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "/dispatches/latest": null,
    "/claims": queue,
  };
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  await screen.findByText(/No dispatch yet/);
  routes["/dispatches/latest"] = running;
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(await screen.findByText("Running")).toBeDefined();
});
