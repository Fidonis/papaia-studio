import { defineConfig } from "vitest/config";

// happy-dom provides window, MessageEvent and friends. Its MessageChannel is
// Node's, which gives real asynchronous port semantics in tests.
export default defineConfig({
  test: {
    environment: "happy-dom",
    include: ["test/**/*.test.ts"],
    restoreMocks: true,
    coverage: {
      provider: "v8",
      include: ["src/**/*.ts"],
      thresholds: { lines: 85, functions: 85, branches: 75, statements: 85 },
    },
  },
});
