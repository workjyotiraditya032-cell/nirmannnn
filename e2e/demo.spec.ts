import { expect, test } from "@playwright/test";

test("baseline run reaches result screen", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByText("Synthetic hazard intensity — not flood depth.")
  ).toBeVisible();

  await page.getByRole("button", { name: "Load Demo District" }).click();
  await page.getByRole("button", { name: "Run Flood Scenario" }).click();

  await expect(page.getByText("Simulation completed")).toBeVisible({ timeout: 20000 });
  await expect(page.getByText("Weighted Service Loss")).toBeVisible();
});
