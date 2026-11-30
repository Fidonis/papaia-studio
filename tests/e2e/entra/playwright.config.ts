import { defineConfig } from "@playwright/test";

/**
 * Entra ID suite (S7) against the standalone stack with the mock Entra
 * overlay (deploy/compose/docker-compose.entra-mock.yml). API level, one
 * worker, Chromium only: the subject of the test is the gateway's handling of
 * Entra tokens, not the browser.
 *
 *   PAPAIA_STUDIO_E2E_ENTRA=1 npx playwright test -c entra/playwright.config.ts
 */
export default defineConfig({
  testDir: ".",
  testMatch: /entra\.spec\.ts$/u,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 120_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: { ignoreHTTPSErrors: true },
});
