import { defineConfig, devices } from "@playwright/test";

/**
 * Suite tests: Studio beside the other modules (`make suite-test-up`, ADR-0091
 * to ADR-0100). One worker: two files stop and start a module in the platform
 * catalog and lock the platform for an update, which every other test would see.
 *
 *   PAPAIA_STUDIO_E2E_BASE_URL=https://papaia-studio.localhost npx playwright test -c suite/playwright.config.ts
 */
export default defineConfig({
  testDir: ".",
  testMatch: /\.spec\.ts$/u,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: { ...devices["Desktop Chrome"], ignoreHTTPSErrors: true, trace: "retain-on-failure" },
});
