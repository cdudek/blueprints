import { test } from "@playwright/test";

test("sleeps", async ({ page }) => {
  await page.waitForTimeout(500);
});
