// Runs promptfoo on the claim agent with the project's Python, from any system,
// with promptfoo's telemetry and update checks off.
import { spawnSync } from "node:child_process";
import path from "node:path";

const VERSION = "0.127.0";
const root = process.cwd();
const python =
  process.platform === "win32"
    ? path.join(root, ".venv", "Scripts", "python.exe")
    : path.join(root, ".venv", "bin", "python");

const [command = "eval", ...rest] = process.argv.slice(2);
const args =
  command === "view"
    ? ["view", "--yes"]
    : ["eval", "-c", "evals/promptfoo/promptfooconfig.yaml", ...rest];

const result = spawnSync("npx", ["--yes", `promptfoo@${VERSION}`, ...args], {
  stdio: "inherit",
  shell: process.platform === "win32",
  env: {
    ...process.env,
    PROMPTFOO_PYTHON: python,
    PYTHONPATH: root,
    PROMPTFOO_DISABLE_TELEMETRY: "1",
    PROMPTFOO_DISABLE_UPDATE: "1",
  },
});
process.exit(result.status ?? 1);
