import { defineConfig, devices } from "@playwright/test";

/**
 * Seed of the suite demo overlay (`make suite-demo-seed`): demo.seed.ts only,
 * against a stack started with `make suite-demo-up`.
 */
export default defineConfig({
  testDir: ".",
  testMatch: /demo\.seed\.ts$/u,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: { ...devices["Desktop Chrome"], ignoreHTTPSErrors: true },
});
