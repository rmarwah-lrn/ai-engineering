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
import type { Claim } from "./api";
import {
  claim,
  fakeApi,
  handlers,
  history,
  policy,
  type Routes,
  steps,
} from "./fixtures";

const awaiting: Claim = {
  ...claim,
  status: "awaiting_signoff",
  decision: claim.decision && {
    ...claim.decision,
    signed_off_by: null,
    signed_off_at: null,
    paid_amount: null,
    paid_at: null,
  },
};

const signedOff: Claim = {
  ...claim,
  status: "in_progress",
  decision: claim.decision && {
    ...claim.decision,
    paid_amount: null,
    paid_at: null,
  },
};

function routesFor(current: Claim): Routes {
  return {
    "/claims/CLM-1001": current,
    "/claims/CLM-1001/steps": steps,
    "/policies/POL-2001": policy,
    "/customers/CUS-3001/history": history,
    "/handlers": handlers,
    "/instructions": {
      queue: "You run the queue.",
      claim: "You decide one claim.",
    },
  };
}

beforeEach(() => {
  window.location.hash = "#/claims/CLM-1001";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("shows a timeline of the agent's steps with time, tokens and cost", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi(routesFor(claim))));
  render(<App />);
  const timeline = within(
    (await screen.findByText("What the agent did")).closest("section") ??
      document.body,
  );
  const rows = timeline.getAllByRole("row").slice(1, -1);
  expect(rows.map((row) => row.querySelector(".kind")?.textContent)).toEqual([
    "Model",
    "Tool",
    "Model",
    "Note",
  ]);
  expect(rows[0].textContent).toContain("Asked for get_claim");
  expect(rows[0].textContent).toContain("1.52s");
  expect(rows[0].textContent).toContain("1,200 / 30");
  expect(rows[0].textContent).toContain("$0.0002");
  expect(rows[1].textContent).toContain("0.04s");
  expect(rows[1].querySelector("summary")?.textContent).toBe(
    "get_claim(CLM-1001)",
  );
  expect(rows[1].textContent).not.toContain("$");
  expect(rows[3].textContent).toBe("NoteFinished: Approved.");
  expect(timeline.getByText("2 model calls, 1 tool calls")).toBeDefined();
  expect(timeline.getByText("3.81s")).toBeDefined();
  expect(timeline.getByText("3,600 / 120")).toBeDefined();
  expect(timeline.getByText("$0.0006")).toBeDefined();
});

it("says when the agent has not started", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      fakeApi({
        ...routesFor({ ...claim, decision: null }),
        "/claims/CLM-1001/steps": [],
      }),
    ),
  );
  render(<App />);
  expect(
    await screen.findByText("The agent has not started on this claim."),
  ).toBeDefined();
});

it("shows each run's implementation, model, time, tokens and cost", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi(routesFor(claim))));
  render(<App />);
  expect(await screen.findByText("Agent runs")).toBeDefined();
  expect(screen.getByText("openai")).toBeDefined();
  expect(screen.getByText("openai/gpt-6-luna")).toBeDefined();
  expect(screen.getByText("9.6s")).toBeDefined();
  expect(screen.getByText("14,443 / 479")).toBeDefined();
  expect(screen.getByText("$0.0009")).toBeDefined();
});

it("signs off a payout, then follows the claim until the agent pays it", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes = routesFor(awaiting);
  const posts: [string, unknown][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(
      fakeApi(routes, (path, body) => {
        posts.push([path, body]);
        routes["/claims/CLM-1001"] = signedOff;
      }),
    ),
  );
  render(<App />);
  expect(
    await screen.findByText(/the agent picks the claim back up and pays it/),
  ).toBeDefined();
  const button = await screen.findByRole("button", {
    name: "Sign off $1,250.00",
  });
  expect(button.hasAttribute("disabled")).toBe(true);
  await screen.findByRole("option", { name: /Dana Whitfield/ });
  fireEvent.change(screen.getByLabelText("Handler"), {
    target: { value: "HND-01" },
  });
  fireEvent.click(button);
  expect(
    await screen.findByText(/Signed off by HND-01 on Nov 29, 2026/),
  ).toBeDefined();
  expect(screen.getByText("In progress")).toBeDefined();
  expect(posts).toEqual([
    ["/claims/CLM-1001/sign-off", { handler_id: "HND-01" }],
  ]);
  expect(screen.queryByText("Sign-off needed")).toBeNull();

  routes["/claims/CLM-1001"] = claim;
  await act(() => vi.advanceTimersByTimeAsync(2000));
  const paid = await screen.findByText(/after sign-off by HND-01 on/);
  expect(paid.textContent).toBe(
    "Paid $1,250.00 on Nov 29, 2026, 3:07 AM UTC after sign-off by HND-01 on Nov 29, 2026, 3:07 AM UTC",
  );
});

it("says when a sign-off fails", async () => {
  const routes = routesFor(awaiting);
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(new Response("{}", { status: 409 }))
        : fakeApi(routes)(input),
    ),
  );
  render(<App />);
  await screen.findByRole("option", { name: /Dana Whitfield/ });
  fireEvent.change(screen.getByLabelText("Handler"), {
    target: { value: "HND-01" },
  });
  fireEvent.click(screen.getByRole("button", { name: /Sign off/ }));
  expect((await screen.findByRole("alert")).textContent).toContain("409");
});

it("polls a claim while the agent works on it", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes = routesFor({
    ...claim,
    status: "in_progress",
    decision: null,
    runs: [],
  });
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  expect(await screen.findByText("In progress")).toBeDefined();
  routes["/claims/CLM-1001"] = claim;
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(await screen.findByText("Decided")).toBeDefined();
});

it("keeps polling after the decision until the run's stats arrive", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes = routesFor({ ...claim, runs: [] });
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  expect(await screen.findByText("Decided")).toBeDefined();
  expect(screen.queryByText("Agent runs")).toBeNull();
  routes["/claims/CLM-1001"] = claim;
  routes["/claims/CLM-1001/steps"] = [
    ...steps,
    { ...steps[1], step_id: 5, text: "pay_claim(...) -> paid" },
  ];
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(await screen.findByText("Agent runs")).toBeDefined();
  expect(screen.getByText("pay_claim(...)")).toBeDefined();
});

it("never shows the last claim's policy on the next claim", async () => {
  const routes = routesFor(claim);
  vi.stubGlobal(
    "fetch",
    vi.fn((input: string) =>
      input === "/api/policies/POL-2002"
        ? new Promise<Response>(() => undefined)
        : fakeApi(routes)(input),
    ),
  );
  routes["/claims/CLM-1002"] = {
    ...claim,
    claim_id: "CLM-1002",
    policy_id: "POL-2002",
    summary: "Another claim",
  };
  render(<App />);
  expect(await screen.findByText("UnderCover Premium")).toBeDefined();
  window.location.hash = "#/claims/CLM-1002";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  expect(await screen.findByText("Another claim")).toBeDefined();
  expect(screen.queryByText("UnderCover Premium")).toBeNull();
});

it("shows both agents' instructions, read only", async () => {
  window.location.hash = "#/instructions";
  vi.stubGlobal("fetch", vi.fn(fakeApi(routesFor(claim))));
  render(<App />);
  const queue = await screen.findByRole("region", {
    name: "Running the queue",
  });
  expect(within(queue).getByText("You run the queue.")).toBeDefined();
  const claimPanel = screen.getByRole("region", { name: "Working a claim" });
  expect(within(claimPanel).getByText("You decide one claim.")).toBeDefined();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says when the instructions cannot load", async () => {
  window.location.hash = "#/instructions";
  vi.stubGlobal("fetch", vi.fn(fakeApi({})));
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toContain("404");
});

it("lists the sections the agent read", async () => {
  const routes = routesFor(claim);
  routes["/claims/CLM-1001/steps"] = [
    ...steps,
    {
      ...steps[3],
      step_id: 6,
      kind: "read",
      text: "Policy wording, 3. Trip Delay",
    },
    {
      ...steps[3],
      step_id: 7,
      kind: "read",
      text: "Claims manual, 9. Repeat claims",
    },
  ];
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  const panel = within(
    await screen.findByRole("region", { name: "What the agent read" }),
  );
  expect(panel.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "Policy wording, 3. Trip Delay",
    "Claims manual, 9. Repeat claims",
  ]);
});
