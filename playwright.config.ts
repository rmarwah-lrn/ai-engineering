import { tmpdir } from "node:os";
import { join } from "node:path";
import { defineConfig } from "@playwright/test";

// The tests run their own backend and dashboard on their own ports, with a
// database seeded fresh for each run, so they never touch the development data.
export const BACKEND_URL = "http://127.0.0.1:8001";
// A stand-in for the agent's service, never the one `npm run dev` starts.
export const AGENT_URL = "http://127.0.0.1:8003";
const DASHBOARD_URL = "http://localhost:5174";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: DASHBOARD_URL },
  webServer: [
    {
      command:
        "uv run -m backend.seed && uv run -m uvicorn backend.main:app --port 8001",
      url: `${BACKEND_URL}/api/health`,
      env: {
        UNDERCOVER_DB: join(tmpdir(), "undercover-e2e.db"),
        UNDERCOVER_AGENT: AGENT_URL,
      },
      reuseExistingServer: false,
    },
    {
      command: "node e2e/agent-stand-in.js",
      url: `${AGENT_URL}/api/health`,
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --port 5174 --strictPort",
      url: DASHBOARD_URL,
      env: { BACKEND_URL },
      reuseExistingServer: false,
    },
  ],
});
