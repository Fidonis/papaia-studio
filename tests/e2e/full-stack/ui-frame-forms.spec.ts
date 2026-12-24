/**
 * The forms of the console frame (side bar, appearance) against the running
 * stack: they pass the console's web server and are answered by the gateway.
 * A refused form used to leave the person on a bare "405 Not Allowed" page.
 */
import { expect, test } from "@playwright/test";

import { requireStack, signIn, USERS } from "./stack.ts";

test.beforeAll(() => {
  requireStack();
});

for (const path of ["/", "/build/new"]) {
  test(`side bar and appearance lead back into the console from ${path}`, async ({ browser }) => {
    const page = await signIn(browser, USERS.authorQ2);
    for (const action of ["/_kit/sidebar", "/_kit/appearance"]) {
      await page.goto(path);
      const answered = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === action);
      await page.locator(`form[action="${action}"] button`).first().click();
      expect((await answered).status()).toBeLessThan(400);
      await expect(page.getByText("405 Not Allowed")).toHaveCount(0);
      await expect(page.locator("#main, #pk-main").first()).toBeVisible();
    }
    await page.context().close();
  });
}
