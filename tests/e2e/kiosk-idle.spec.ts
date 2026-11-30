/**
 * Kiosk idle timer and input inside the app frame (UI-02, ADR-0042).
 *
 * Events inside the sandboxed, opaque-origin frame never reach the shell
 * document. The app side reports that input happened (a bare `activity`
 * message on the bridge port, at most every five seconds) and the bridge
 * calls the shell's `onActivity`; the shell restarts its idle timer. The
 * sandbox stays as it is, and nothing reaches the gateway.
 */
import { expect, test } from "@playwright/test";

import { openApp, shellState } from "./harness/helpers.ts";

const IDLE_SECONDS = 8;

test("taps inside the app frame keep the shell's idle timer from expiring", async ({ page }) => {
  test.slow();
  const frame = await openApp(page, { app: "harness/idle-demo", idleSeconds: IDLE_SECONDS });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");
  await expect(page.locator("body")).toHaveAttribute("data-connected", "true");

  // Work inside the frame for two and a half idle periods, never touching the shell.
  const note = frame.getByLabel("Note");
  const started = Date.now();
  let taps = 0;
  while (Date.now() - started < IDLE_SECONDS * 2.5 * 1000) {
    await frame.getByRole("button", { name: "Tick item" }).click();
    await note.press("a");
    taps += 1;
    await page.waitForTimeout(700);
    expect((await shellState(page)).idleExpired).toBe(false);
  }
  await expect(frame.locator("#ticks")).toHaveText(String(taps));

  const state = await shellState(page);
  expect(state.idleExpired).toBe(false);
  // Throttled: at most one signal per five seconds from the app, never one per tap.
  expect(state.activityCount).toBeGreaterThanOrEqual(2);
  expect(state.activityCount).toBeLessThan(taps);
  // No security event: activity is part of the protocol, not an attack.
  expect(state.securityEvents).toEqual([]);

  // Without input, the timer runs out.
  await expect(page.locator("body")).toHaveAttribute("data-idle-expired", "true", { timeout: (IDLE_SECONDS + 7) * 1000 });
});

test("without input inside the frame the idle timer expires", async ({ page }) => {
  const frame = await openApp(page, { app: "harness/idle-demo", idleSeconds: IDLE_SECONDS });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");
  await expect(page.locator("body")).toHaveAttribute("data-idle-expired", "true", { timeout: (IDLE_SECONDS + 3) * 1000 });
  expect((await shellState(page)).activityCount).toBe(0);
});
