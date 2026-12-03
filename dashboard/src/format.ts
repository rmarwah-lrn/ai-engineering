import type { RunStatus, Status } from "./api";

const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const smallDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 4,
});

export function money(amount: number): string {
  return dollars.format(amount);
}

export function cost(amount: number): string {
  return smallDollars.format(amount);
}

export const statusLabels: Record<Status, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  awaiting_signoff: "Waiting for sign-off",
  decided: "Decided",
  needs_handler: "Left for a handler",
};

export const runLabels: Record<RunStatus, string> = {
  running: "Running",
  finished: "Finished",
  stopped: "Stopped",
};

export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return `${String(minutes)}m ${String(rest).padStart(2, "0")}s`;
}

export function label(snakeCase: string): string {
  const words = snakeCase.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const times = new Intl.DateTimeFormat("en-US", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "UTC",
});

// The backend keeps times in UTC, as "2026-12-03 20:08:21" or
// "2026-12-03T20:08:21.311299".
export function when(timestamp: string): string {
  const utc = new Date(timestamp.replace(" ", "T") + "Z");
  return `${times.format(utc)} UTC`;
}
