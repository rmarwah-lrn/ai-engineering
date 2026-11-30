import { expect, test } from "@playwright/test";
import { BACKEND_URL } from "../playwright.config";

// The test plays the queue agent's part through the API, so it never calls a model.
function todos(first: string, second: string) {
  return {
    todos: [
      { claim_id: "CLM-1005", text: "Lost camera", status: first },
      { claim_id: "CLM-1006", text: "Missed connection", status: second },
    ],
  };
}

test("the queue page follows the agent's to-do list", async ({
  page,
  request,
}) => {
  const start = await request.post(`${BACKEND_URL}/api/queue-runs`, {
    data: { implementation: "langchain", model: "stub", cap: 2 },
  });
  const { run_id } = (await start.json()) as { run_id: number };
  const write = (body: object) =>
    request.post(`${BACKEND_URL}/api/queue-runs/${String(run_id)}/todos`, {
      data: body,
    });
  await write(todos("in_progress", "to_do"));

  await page.goto("/");
  const list = page.getByRole("region", { name: "The agent's to-do list" });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(list.getByRole("listitem").first()).toContainText("In progress");

  await write(todos("done", "in_progress"));
  await expect(list.getByRole("listitem").first()).toContainText("Done");
  await expect(list).toContainText("1 of 2 done");
});
