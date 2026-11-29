import { expect, test } from "@playwright/test";
import { BACKEND_URL } from "../playwright.config";

// The test records dry runs through the API, so it never calls a model.
function comparison(implementation: string, decision: string, payout: number) {
  return {
    batch: "e2e",
    claim_id: "CLM-1004",
    implementation,
    model: "stub",
    decision,
    payout,
    reasons: `${implementation} weighed the receipts.`,
    policy_section: "Section 5, Baggage",
    seconds: 4,
    input_tokens: 900,
    output_tokens: 40,
    cost: 0.0004,
    steps: [
      {
        kind: "model",
        text: "Replied",
        seconds: 4,
        input_tokens: 900,
        output_tokens: 40,
        cost: 0.0004,
      },
    ],
  };
}

test("recorded comparisons show side by side", async ({ page, request }) => {
  for (const body of [
    comparison("langchain", "approve", 310),
    comparison("openai", "refer", 0),
  ]) {
    const response = await request.post(`${BACKEND_URL}/api/comparisons`, {
      data: body,
    });
    expect(response.ok()).toBe(true);
  }
  await page.goto("/");
  await page.getByRole("link", { name: "Compare" }).click();
  await expect(page.getByText(/implementations agree on/)).toHaveText(
    /agree on 0 of 1 claims/,
  );
  const row = page.getByRole("row", { name: /CLM-1004/ });
  await expect(row).toContainText("Approve $310.00");
  await expect(row).toContainText("Refer");
  await expect(row).toContainText("Differ");
  await row.getByText("Refer", { exact: true }).click();
  await expect(page.getByText("openai weighed the receipts.")).toBeVisible();
});
