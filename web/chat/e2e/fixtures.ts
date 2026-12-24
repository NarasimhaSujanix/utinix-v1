import { expect, test as base, type Page } from "@playwright/test";

/**
 * The app as an on-premises install sees it: only its own origin answers. Requests to any other
 * host are aborted, so the checks never depend on the internet (an icon CDN, a font host).
 */
export const test = base.extend({
  page: async ({ page, baseURL }, provide) => {
    const own = new URL(baseURL ?? "http://127.0.0.1").origin;
    await page.route(
      (url) => url.origin !== own,
      (route) => route.abort("blockedbyclient"),
    );
    await provide(page);
  },
});

export { expect };

/** Sign in through the mock sign-in page and wait for the signed-in shell. */
export async function signIn(page: Page): Promise<void> {
  await page.goto("/sign-in");
  await page.getByRole("button", { name: /continue with workspace sso/i }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("main")).toBeVisible();
}
