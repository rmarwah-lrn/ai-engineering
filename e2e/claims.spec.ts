import { type APIRequestContext, expect, test } from "@playwright/test";
import { AGENT_URL, BACKEND_URL } from "../playwright.config";

// The tests play the agent's part through the API, so they never call a model.
async function decide(
  request: APIRequestContext,
  claimId: string,
  payout: number,
) {
  const response = await request.post(
    `${BACKEND_URL}/api/claims/${claimId}/decision`,
    {
      data: {
        decision: "approve",
        payout,
        reasons: "The delay is covered and the receipts support the costs.",
        policy_section: "Section 3, Trip Delay",
      },
    },
  );
  expect(response.ok()).toBe(true);
}

test("the queue shows every claim", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.getByRole("row")).toHaveCount(26);
});

test("a decided claim shows its decision and reasons", async ({
  page,
  request,
}) => {
  await decide(request, "CLM-1001", 420);
  await page.goto("/#/claims/CLM-1001");
  await expect(page.getByText("Decided", { exact: true })).toBeVisible();
  await expect(page.locator(".decision")).toHaveText("Approve $420.00");
  await expect(
    page.getByText("The delay is covered and the receipts support the costs."),
  ).toBeVisible();
  await expect(page.getByText("Section 3, Trip Delay")).toBeVisible();
});

test("a sign-off on the dashboard reaches the agent, which pays the claim", async ({
  page,
  request,
}) => {
  await decide(request, "CLM-1002", 1250);
  const refused = await request.post(
    `${BACKEND_URL}/api/claims/CLM-1002/payment`,
    { data: { amount: 1250 } },
  );
  expect(refused.status()).toBe(409);

  await page.goto("/#/claims/CLM-1002");
  await expect(page.getByText("Waiting for sign-off")).toBeVisible();
  await page.getByLabel("Handler").selectOption("HND-02");
  await page.getByRole("button", { name: "Sign off $1,250.00" }).click();
  await expect(page.getByText("In progress", { exact: true })).toBeVisible();
  await expect(page.getByText(/Signed off by HND-02 on/)).toBeVisible();
  // The backend calls the agent after it answers the sign-off.
  await expect
    .poll(async () => {
      const received = await request.get(`${AGENT_URL}/received`);
      return (await received.json()) as string[];
    })
    .toContain("/api/claims/CLM-1002/resume");

  // Play the agent's part: it pays the claim once it is signed off.
  const payment = await request.post(
    `${BACKEND_URL}/api/claims/CLM-1002/payment`,
    { data: { amount: 1250 } },
  );
  expect(payment.ok()).toBe(true);
  await expect(page.getByText("Decided", { exact: true })).toBeVisible({
    timeout: 5000,
  });
  await expect(
    page.getByText(/Paid \$1,250\.00 on .* after sign-off by HND-02 on/),
  ).toBeVisible();
});

test("a run's stats show on the claim", async ({ page, request }) => {
  const response = await request.post(
    `${BACKEND_URL}/api/claims/CLM-1003/runs`,
    {
      data: {
        implementation: "openai",
        model: "openrouter/free",
        reasoning_effort: "none",
        dispatch_id: null,
        seconds: 7.25,
        input_tokens: 12870,
        output_tokens: 466,
        cost: 0.00085,
      },
    },
  );
  expect(response.ok()).toBe(true);
  await page.goto("/#/claims/CLM-1003");
  const run = page.getByRole("row", { name: /openrouter\/free/ });
  await expect(run).toContainText("openai");
  await expect(run).toContainText("7.3s");
  await expect(run).toContainText("12,870 / 466");
  await expect(run).toContainText("$0.0009");
});

test("the instructions page shows the agent's instructions", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Instructions" }).click();
  await expect(
    page.getByRole("region", { name: "Running the queue" }),
  ).toContainText("work_claim");
  await expect(
    page.getByRole("region", { name: "Working a claim" }),
  ).toContainText("read_section");
  await expect(page.getByRole("textbox")).toHaveCount(0);
});
