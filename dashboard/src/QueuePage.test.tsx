import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { fakeApi, queue } from "./fixtures";

beforeEach(() => {
  window.location.hash = "";
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("refreshes the queue while the page is open", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const fetch = vi.fn(fakeApi({ "/claims": queue }));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findAllByRole("row");
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(
    fetch.mock.calls.filter(([path]) => path === "/api/claims"),
  ).toHaveLength(2);
});
