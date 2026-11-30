import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Summary } from "./api";
import { fakeApi, queue } from "./fixtures";

const summary: Summary = {
  statuses: {
    waiting: 13,
    in_progress: 1,
    awaiting_signoff: 2,
    decided: 8,
    needs_handler: 1,
  },
  decisions: { approve: 7, decline: 2, refer: 1 },
  money: { approved: 6240, paid: 2850, awaiting_signoff: 3390 },
  runs: [
    {
      implementation: "langchain",
      runs: 8,
      seconds: 60,
      average_seconds: 7.5,
      input_tokens: 98000,
      output_tokens: 3200,
      cost: 0.0064,
    },
    {
      implementation: "openai",
      runs: 2,
      seconds: 13.8,
      average_seconds: 6.9,
      input_tokens: 25000,
      output_tokens: 900,
      cost: 0.0017,
    },
  ],
};

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function panel() {
  return within(screen.getByRole("region", { name: "Queue summary" }));
}

it("summarizes the queue above it", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/summary": summary, "/claims": queue })),
  );
  render(<App />);
  await screen.findByRole("region", { name: "Queue summary" });
  const tile = (label: string) =>
    panel().getByText(label).parentElement?.textContent;
  expect(tile("Waiting")).toBe("13Waiting");
  expect(tile("Left for a handler")).toBe("1Left for a handler");
  expect(tile("In progress")).toBe("1In progress");
  expect(tile("Decided")).toBe("8Decided");
  expect(tile("Approved")).toBe("7Approved");
  expect(tile("Declined")).toBe("2Declined");
  expect(tile("Referred")).toBe("1Referred");
  expect(tile("Total approved")).toBe("$6,240.00Total approved");
  expect(tile("Paid")).toBe("$2,850.00Paid");
  expect(panel().getByText("$3,390.00")).toBeDefined();
});

it("shows the agent's runs for each implementation", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/summary": summary })));
  render(<App />);
  await screen.findByRole("region", { name: "Queue summary" });
  const langchain = panel().getByRole("row", { name: /langchain/ });
  expect(langchain.textContent).toContain("60.0s");
  expect(langchain.textContent).toContain("7.5s");
  expect(langchain.textContent).toContain("98,000 / 3,200");
  expect(langchain.textContent).toContain("$0.0064");
  expect(langchain.textContent).toContain("$0.0008");
  expect(panel().getByRole("row", { name: /openai/ }).textContent).toContain(
    "6.9s",
  );
});

it("says when the agent has not run", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/summary": { ...summary, runs: [] } })),
  );
  render(<App />);
  expect(await screen.findByText("The agent has not run yet.")).toBeDefined();
});
