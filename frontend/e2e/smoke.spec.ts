import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("sign-in page renders the credential form", async ({ page }) => {
    await page.goto("/signin");

    await expect(page.getByRole("heading", { name: "The Prawn Hunter" })).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expect(page.getByLabel("Password")).toBeVisible();
});

test("sign-in page has no critical accessibility violations", async ({ page }) => {
    await page.goto("/signin");

    const results = await new AxeBuilder({ page }).analyze();
    const critical = results.violations.filter((violation) => violation.impact === "critical");

    expect(critical).toEqual([]);
});

test("about page renders the public hero", async ({ page }) => {
    await page.goto("/about");

    await expect(
        page.getByRole("heading", { name: /Exposed Telegram bots/ })
    ).toBeVisible();
});
