import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import type { QueueRun, Todo } from "./api";
import { fakeApi, queue } from "./fixtures";

function todo(claim_id: string, status: Todo["status"]): Todo {
  return { claim_id, text: `Decide ${claim_id}`, status };
}

const running: QueueRun = {
  run_id: 7,
  implementation: "langchain",
  model: "deepseek/deepseek-v4.1-flash",
  cap: 4,
  status: "running",
  summary: "",
  input_tokens: 0,
  output_tokens: 0,
  cost: 0,
  started_at: "2026-11-30 09:00:00",
  finished_at: null,
  todos: [
    todo("CLM-1001", "done"),
    todo("CLM-1002", "in_progress"),
    todo("CLM-1003", "to_do"),
    todo("CLM-1004", "left_for_handler"),
  ],
};

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function list() {
  return within(screen.getByRole("region", { name: "The agent's to-do list" }));
}

it("shows the run's to-do list with each item's status", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/queue-runs/latest": running, "/claims": queue })),
  );
  render(<App />);
  await screen.findByText("Decide CLM-1001");
  const items = list().getAllByRole("listitem");
  expect(items.map((item) => item.textContent)).toEqual([
    "DoneCLM-1001Decide CLM-1001",
    "In progressCLM-1002Decide CLM-1002",
    "To doCLM-1003Decide CLM-1003",
    "Left for a handlerCLM-1004Decide CLM-1004",
  ]);
  expect(
    list().getByRole("link", { name: "CLM-1002" }).getAttribute("href"),
  ).toBe("#/claims/CLM-1002");
  expect(list().getByText("Running")).toBeDefined();
  expect(list().getByText(/up to 4 claims · 1 of 4 done/)).toBeDefined();
});

it("follows the run until it finishes, then shows the summary", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "/queue-runs/latest": running,
    "/claims": queue,
  };
  const fetch = vi.fn(fakeApi(routes));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Running");
  routes["/queue-runs/latest"] = {
    ...running,
    status: "finished",
    summary: "Three claims decided, one left for a handler.",
    cost: 0.0012,
    todos: running.todos.map((t) =>
      t.status === "left_for_handler" ? t : { ...t, status: "done" },
    ),
  };
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(await screen.findByText("Finished")).toBeDefined();
  expect(
    list().getByText("Three claims decided, one left for a handler."),
  ).toBeDefined();
  expect(list().getByText(/3 of 4 done · queue agent \$0\.0012/)).toBeDefined();
  // The queue and the summary refresh with the run.
  expect(
    fetch.mock.calls.filter(([path]) => path === "/api/claims"),
  ).toHaveLength(2);
  // Once it has finished, the page looks for a new run less often.
  const calls = fetch.mock.calls.length;
  await act(() => vi.advanceTimersByTimeAsync(4000));
  expect(fetch.mock.calls).toHaveLength(calls);
});

it("says how to start a run when there has been none", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/queue-runs/latest": null, "/claims": queue })),
  );
  render(<App />);
  await screen.findAllByRole("row");
  expect(list().getByText(/has not run the queue yet/)).toBeDefined();
});

it("says when the agent is still planning", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(fakeApi({ "/queue-runs/latest": { ...running, todos: [] } })),
  );
  render(<App />);
  expect(
    await screen.findByText("The agent is planning its work."),
  ).toBeDefined();
});

it("notices a run that starts after the page opened", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const routes: Record<string, unknown> = {
    "/queue-runs/latest": null,
    "/claims": queue,
  };
  vi.stubGlobal("fetch", vi.fn(fakeApi(routes)));
  render(<App />);
  await screen.findByText(/has not run the queue yet/);
  routes["/queue-runs/latest"] = running;
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(await screen.findByText("Running")).toBeDefined();
});
