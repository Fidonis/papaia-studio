import { defineConfig } from "@playwright/test";

/**
 * Rights-proof suite (M2): the real papaia MCP servers behind the standalone
 * stack with the rights-proof overlay (deploy/compose/rights-proof/). API
 * level only, one worker: the steps share one IdP and change group
 * membership, so they must not run in parallel.
 *
 *   PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1 npx playwright test -c rights-proof/playwright.config.ts
 */
export default defineConfig({
  testDir: ".",
  testMatch: /rights-proof\.spec\.ts$/u,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // The refresh endurance step alone runs twelve minutes.
  timeout: 20 * 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: { ignoreHTTPSErrors: true },
});
