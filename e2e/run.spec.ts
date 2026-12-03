import { expect, test } from "@playwright/test";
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
