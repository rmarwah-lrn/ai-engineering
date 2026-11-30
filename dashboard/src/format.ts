import type { Status } from "./api";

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

export function label(snakeCase: string): string {
  const words = snakeCase.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
