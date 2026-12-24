// Accessibility smoke test (web/AGENTS.md): axe must report zero serious or critical violations
// on the chat app's P0 routes, in mock mode.
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, signIn, test } from "./fixtures";

const WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function seriousViolations(page: Page): Promise<string[]> {
  const { violations } = await new AxeBuilder({ page }).withTags(WCAG).analyze();
  return violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => `${v.id} (${v.impact ?? ""}): ${v.nodes.map((n) => n.html.slice(0, 160)).join(" | ")}`);
}

test("sign-in page has no serious axe violations", async ({ page }) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("button", { name: /continue with workspace sso/i })).toBeVisible();
  expect(await seriousViolations(page)).toEqual([]);
});

for (const path of ["/", "/chats", "/settings"]) {
  test(`${path} has no serious axe violations`, async ({ page }) => {
    await signIn(page);
    await page.goto(path);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await seriousViolations(page)).toEqual([]);
  });
}
