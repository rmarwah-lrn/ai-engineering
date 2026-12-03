import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { claim, fakeApi, history, policy, queue } from "./fixtures";

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function serve(routes: Record<string, unknown>) {
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
}

it("shows the queue with each claim's status", async () => {
  serve({ "/claims": queue });
  render(<App />);
  const rows = await screen.findAllByRole("row");
  expect(rows).toHaveLength(queue.length + 1);
  expect(screen.getByText("Decided")).toBeDefined();
  expect(screen.getByText("Waiting for sign-off")).toBeDefined();
  expect(screen.getByText("Waiting")).toBeDefined();
  expect(screen.getByText("In progress")).toBeDefined();
  expect(screen.getByText("Left for a handler").className).toContain(
    "status-needs_handler",
  );
  expect(screen.getByText("Approve $1,250.00")).toBeDefined();
  expect(within(rows[1]).getByText("Trip delay")).toBeDefined();
  expect(
    screen.getByRole("link", { name: "CLM-1001" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1001");
});

it("says when the queue cannot load", async () => {
  serve({ "/dispatches/latest": null });
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toContain("404");
});

it("shows a claim in full with its decision", async () => {
  window.location.hash = "#/claims/CLM-1001";
  serve({
    "/claims/CLM-1001": claim,
    "/policies/POL-2001": policy,
    "/customers/CUS-3001/history": history,
  });
  render(<App />);
  expect(
    await screen.findByText("My flight home from Rome was canceled."),
  ).toBeDefined();
  expect(screen.getByText("Approve")).toBeDefined();
  expect(screen.getAllByText("$1,250.00").length).toBeGreaterThan(0);
  expect(
    screen.getByText("A covered delay beyond the waiting period."),
  ).toBeDefined();
  expect(screen.getByText("Section 3, Trip Delay")).toBeDefined();
  expect(screen.getByText(/after sign-off by HND-01/)).toBeDefined();
  expect(screen.getByText("Hotel receipt")).toBeDefined();
  expect(await screen.findByText("UnderCover Premium")).toBeDefined();
  expect(screen.getByText("Electronics Plus")).toBeDefined();
  expect(
    await screen.findByText(/Checked bag arrived 30 hours late/),
  ).toBeDefined();
});

it("shows a claim the agent has not decided", async () => {
  window.location.hash = "#/claims/CLM-1001";
  serve({
    "/claims/CLM-1001": {
      ...claim,
      status: "waiting",
      decision: null,
      runs: [],
    },
    "/policies/POL-2001": { ...policy, add_on_details: [] },
    "/customers/CUS-3001/history": { ...history, previous_claims: [] },
  });
  render(<App />);
  expect(
    await screen.findByText("The agent has not decided this claim yet."),
  ).toBeDefined();
  expect(await screen.findByText("None")).toBeDefined();
  expect(await screen.findByText("No earlier claims.")).toBeDefined();
});

it("says when a claim cannot load", async () => {
  window.location.hash = "#/claims/CLM-9999";
  serve({});
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toContain("404");
});

it("follows the address as it changes", async () => {
  serve({ "/claims": queue, "/claims/CLM-1001": claim });
  render(<App />);
  await screen.findAllByRole("row");
  window.location.hash = "#/claims/CLM-1001";
  window.dispatchEvent(new HashChangeEvent("hashchange"));
  expect(
    await screen.findByText("My flight home from Rome was canceled."),
  ).toBeDefined();
});
