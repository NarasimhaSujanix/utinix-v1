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

test("signed-out page has no serious axe violations", async ({ page }) => {
  await page.goto("/signed-out");
  await expect(page.getByRole("link", { name: "Sign in again" })).toBeVisible();
  expect(await seriousViolations(page)).toEqual([]);
});

test("sign-in page shows keyboard focus on the workspace field", async ({ page }) => {
  await page.goto("/sign-in");
  const field = page.getByRole("combobox", { name: "Workspace" });
  await expect(field).toBeVisible();
  await field.focus();
  const outline = await field.evaluate((el) => {
    const box = getComputedStyle(el.closest(".MuiInputBase-root") ?? el);
    return { style: box.outlineStyle, width: parseFloat(box.outlineWidth) };
  });
  expect(outline.style).not.toBe("none");
  expect(outline.width).toBeGreaterThanOrEqual(2);
});

test("sign-in page says when choosing a workspace fails", async ({ page }) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("combobox", { name: "Workspace" })).toBeVisible(); // the list has loaded
  // Fails in the page: the mock API's service worker would answer before a Playwright route does.
  await page.evaluate(() => {
    XMLHttpRequest.prototype.send = function (this: XMLHttpRequest) {
      this.dispatchEvent(new ProgressEvent("error"));
    };
  });
  await page.getByRole("button", { name: /continue with workspace sso/i }).click();
  await expect(page.getByRole("alert")).toHaveText("That did not work. Please try again.");
  await expect(page).toHaveURL(/\/sign-in$/);
});

for (const path of ["/", "/chats", "/settings"]) {
  test(`${path} has no serious axe violations`, async ({ page }) => {
    await signIn(page);
    await page.goto(path);
    await expect(page.getByRole("main")).toBeVisible();
    expect(await seriousViolations(page)).toEqual([]);
  });
}

// Utinix Files (out of phase; a mock build shows it): the list a chat upload lands in.
test("/files lists the user's files, with no serious axe violations, and removes one by keyboard", async ({ page }) => {
  await signIn(page);
  await page.goto("/files");
  const table = page.getByRole("table", { name: "Your files" });
  await expect(table).toBeVisible();
  for (const status of ["Ready", "Scanning", "Reading", "Failed"]) {
    await expect(table.getByText(status, { exact: true })).toBeVisible();
  }
  expect(await seriousViolations(page)).toEqual([]);

  const remove = page.getByRole("button", { name: "Remove Tariff order 2026.pdf" });
  await remove.focus();
  await page.keyboard.press("Enter");
  await expect(table.getByText("Tariff order 2026.pdf")).toHaveCount(0);
});
