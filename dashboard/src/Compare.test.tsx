import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { Comparison } from "./api";
import { fakeApi } from "./fixtures";

function comparison(
  claim_id: string,
  implementation: string,
  decision: Comparison["decision"],
  payout: number,
): Comparison {
  return {
    comparison_id: 0,
    batch: "b1",
    claim_id,
    implementation,
    model: "openai/gpt-6-luna",
    decision,
    payout,
    reasons: `${implementation} reasons for ${claim_id}`,
    policy_section: "Section 3, Trip Delay",
    seconds: 5,
    input_tokens: 1000,
    output_tokens: 50,
    cost: 0.0005,
    steps: [
      {
        kind: "model",
        text: "Asked for get_claim",
        seconds: 1,
        input_tokens: 1000,
        output_tokens: 50,
        cost: 0.0005,
      },
      {
        kind: "tool",
        text: "get_claim(...) -> {}",
        seconds: 0,
        input_tokens: 0,
        output_tokens: 0,
        cost: 0,
      },
    ],
    created_at: "",
  };
}

const comparisons = [
  comparison("CLM-1001", "langchain", "approve", 420),
  comparison("CLM-1001", "openai", "approve", 420),
  comparison("CLM-1002", "langchain", "approve", 580),
  comparison("CLM-1002", "openai", "refer", 0),
  comparison("CLM-1003", "langchain", "decline", 0),
  comparison("CLM-1003", "openai", "none", 0),
];

beforeEach(() => {
  window.location.hash = "#/compare";
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows each claim with the implementations side by side", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/comparisons": comparisons })));
  render(<App />);
  const table = within(
    await screen.findByRole("region", { name: "Side by side" }),
  );
  const row = (claim: string) =>
    [
      ...(table.getByRole("link", { name: claim }).closest("tr")?.children ??
        []),
    ].map(
      (cell) =>
        cell.querySelector("summary, .badge")?.textContent ?? cell.textContent,
    );
  expect(table.getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
    "Claim",
    "langchain",
    "openai",
    "Agree",
  ]);
  expect(row("CLM-1001")).toEqual([
    "CLM-1001",
    "Approve $420.00",
    "Approve $420.00",
    "Agree",
  ]);
  expect(row("CLM-1002")).toEqual([
    "CLM-1002",
    "Approve $580.00",
    "Refer",
    "Differ",
  ]);
  expect(row("CLM-1003")).toEqual([
    "CLM-1003",
    "Decline",
    "No decision",
    "Differ",
  ]);
  expect(table.getByText("openai reasons for CLM-1002")).toBeDefined();
  expect(table.getAllByText(/1 model calls, 1 tool calls/)).toHaveLength(6);
});

it("totals each implementation and the agreement", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/comparisons": comparisons })));
  render(<App />);
  const totals = within(
    await screen.findByRole("region", { name: "Comparison totals" }),
  );
  expect(totals.getByText(/implementations agree on/).textContent).toContain(
    "agree on 1 of 3 claims",
  );
  const cells = (impl: string) =>
    [...totals.getByRole("row", { name: new RegExp(impl) }).children].map(
      (cell) => cell.textContent,
    );
  expect(cells("langchain")).toEqual([
    "langchain",
    "2",
    "1",
    "0",
    "0",
    "15.0s",
    "3,000 / 150",
    "$0.0015",
  ]);
  expect(cells("openai")).toEqual([
    "openai",
    "1",
    "0",
    "1",
    "1",
    "15.0s",
    "3,000 / 150",
    "$0.0015",
  ]);
});

it("says how to run a comparison when there is none", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({ "/comparisons": [] })));
  render(<App />);
  expect(await screen.findByText(/No comparison yet/)).toBeDefined();
});

it("says when the comparison can't be loaded", async () => {
  vi.stubGlobal("fetch", vi.fn(fakeApi({})));
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Could not load the comparison.",
  );
});
