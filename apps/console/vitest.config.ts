import { defineConfig, mergeConfig } from "vitest/config";

import viteConfig from "./vite.config.ts";

// jsdom (not happy-dom) because axe-core relies on DOM APIs happy-dom does not
// implement faithfully. <dialog> is polyfilled in test/setup.ts.
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: "jsdom",
      include: ["test/**/*.test.{ts,tsx}"],
      setupFiles: ["test/setup.ts"],
      restoreMocks: true,
      // Process the token stylesheet so that test/contrast.test.ts can read it with `?raw`.
      css: { include: [/tokens\.css/u] },
      unstubGlobals: true,
      coverage: {
        provider: "v8",
        include: ["src/**/*.{ts,tsx}"],
        exclude: ["src/main.tsx"],
        thresholds: { lines: 80, functions: 75, branches: 70, statements: 80 },
      },
    },
  }),
);
