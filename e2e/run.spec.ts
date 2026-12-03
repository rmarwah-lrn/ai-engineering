import { expect, test } from "@playwright/test";
import { BACKEND_URL } from "../playwright.config";
import { received } from "./agent";

test("starting a dispatch on the dashboard reaches the agent with N", async ({
  page,
  request,
}) => {
  await page.goto("/");
  const panel = page.getByRole("region", { name: "Dispatch" });
  await expect(panel.getByLabel("Claim agents at once")).toHaveValue("3");
  await panel.getByLabel("Claim agents at once").selectOption("7");
  await panel.getByRole("button", { name: "Start a dispatch" }).click();
  await expect
    .poll(async () => received(request))
    .toContainEqual({ path: "/api/dispatches", body: { n: 7 } });
  await expect(panel.getByRole("alert")).toHaveCount(0);
});

test("starting an evaluation reaches the agent with N and the set", async ({
  page,
  request,
}) => {
  await page.goto("/#/scoreboard");
  await page.getByLabel("Set").selectOption("held_out");
  await page.getByLabel("Claims").selectOption("tiny");
  await page.getByLabel("Claim agents at once").selectOption("5");
  await page.getByRole("button", { name: "Start an evaluation" }).click();
  await expect
    .poll(async () => received(request))
    .toContainEqual({
      path: "/api/evaluations",
      body: { n: 5, evaluation_set: "held_out", tiny: true },
    });
});

test("the scoreboard shows an evaluation played out through the API", async ({
  page,
  request,
}) => {
  // Play the agent's part: record the evaluation, make its copies, decide them.
  const created = await request.post(`${BACKEND_URL}/api/dispatches`, {
    data: {
      kind: "evaluation",
      n: 5,
      model: "openrouter/free",
      reasoning_effort: "none",
      evaluation_set: "held_out",
      tiny: true,
    },
  });
  const { dispatch_id: id } = (await created.json()) as { dispatch_id: number };
  const copies = await request.post(
    `${BACKEND_URL}/api/evaluations/${String(id)}/copies`,
  );
  const { claim_ids: claimIds } = (await copies.json()) as {
    claim_ids: string[];
  };
  expect(claimIds).toHaveLength(5);
  for (const claimId of claimIds) {
    await request.post(`${BACKEND_URL}/api/claims/${claimId}/start`);
    await request.post(`${BACKEND_URL}/api/claims/${claimId}/decision`, {
      data: {
        decision: "refer",
        payout: 0,
        reasons: "Played out by the test.",
        policy_section: "None",
      },
    });
  }
  await request.post(`${BACKEND_URL}/api/dispatches/${String(id)}/finish`, {
    data: { status: "finished" },
  });

  await page.goto("/#/scoreboard");
  const row = page.getByRole("row", { name: new RegExp(`#${String(id)}`) });
  await expect(row).toContainText("Held-out set, tiny");
  await expect(row).toContainText("openrouter/free, reasoning none");
  await expect(row).toContainText("Finished");
  // Every claim referred: none goes straight through.
  await expect(row).toContainText("0%");
  await row.getByRole("link").click();
  const claims = page.getByRole("region", { name: "Claims" });
  await expect(claims.getByRole("row")).toHaveCount(6);
  await expect(claims).toContainText("Played out by the test.");
  // The queue never shows the copies.
  await page.goto("/");
  await expect(page.getByText(claimIds[0])).toHaveCount(0);
});
