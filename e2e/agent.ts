import type { APIRequestContext } from "@playwright/test";
import { AGENT_URL } from "../playwright.config";

export interface Received {
  path: string;
  body: unknown;
}

// What the stand-in for the agent's service has been asked so far.
export async function received(request: APIRequestContext) {
  const response = await request.get(`${AGENT_URL}/received`);
  return (await response.json()) as Received[];
}
