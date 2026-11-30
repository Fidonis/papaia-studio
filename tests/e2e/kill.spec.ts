/**
 * Kill switch (spec section 6.5): once the gateway reports `killed`, the app
 * receives the `killed` event exactly once, every further call fails with
 * `KilledError`, and the shell shows a plain-language notice that names no
 * resource.
 */
import { expect, test } from "@playwright/test";

import { killSwitch, openApp, shellState } from "./harness/helpers.ts";

test("a kill switch stops the app and shows a notice in the shell", async ({ page }) => {
  const frame = await openApp(page, { app: "harness/kill-demo" });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");

  await frame.getByRole("button", { name: "Load notes" }).click();
  await expect(frame.locator("#result")).toHaveText("ok: 1 notes");
  await expect(page.locator("#kill-notice")).toBeHidden();

  await killSwitch(page);
  await frame.getByRole("button", { name: "Load notes" }).click();
  await expect(frame.locator("#result")).toHaveText("error: killed (KilledError)");
  await expect(frame.locator("#killed-event")).toBeVisible();

  const notice = page.getByRole("alert");
  await expect(notice).toBeVisible();
  await expect(notice).toContainText("switched off");
  await expect(notice).not.toContainText("kill-demo");
  await expect(notice).not.toContainText("notes");

  // Further calls keep failing, but the event and the notice fire only once.
  await frame.getByRole("button", { name: "Load notes" }).click();
  await expect(frame.locator("#result")).toHaveText("error: killed (KilledError)");
  await expect(frame.locator("#killed-event")).toHaveAttribute("data-count", "1");
  expect((await shellState(page)).killedCount).toBe(1);
});

test("a template app locks its controls after a kill switch", async ({ page }) => {
  const frame = await openApp(page, { app: "templates/form-approval" });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");
  await expect(frame.getByRole("button", { name: "Submit request" })).toBeEnabled();

  await killSwitch(page);
  // Any call now hits the kill switch; changing the filter reloads the list.
  await frame.getByLabel("Show").selectOption("all");

  await expect(frame.locator("#killed")).toBeVisible();
  await expect(frame.locator("#killed")).toContainText("switched off");
  await expect(frame.getByRole("button", { name: "Submit request" })).toBeDisabled();
  await expect(frame.getByLabel("Title")).toBeDisabled();
  // Content already on screen stays readable.
  await expect(frame.getByRole("cell", { name: "Ergonomic chairs for meeting room B", exact: true })).toBeVisible();
});
