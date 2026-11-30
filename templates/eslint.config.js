// Template-specific ESLint config: the shared root rules, adapted to plain
// JavaScript apps that run in the sandboxed iframe.
//
// - The vendored SDK copy is generated (scripts/vendor-sdk.mjs) and linted in
//   packages/sdk, so it is ignored here. Vetted third-party libraries under
//   vendor-libs/<name>@<version>/ are upstream bytes pinned by hash (ADR-0045)
//   and are not ours to lint either.
// - Template code is JavaScript with JSDoc types; `tsc --checkJs` in strict
//   mode enforces those types, so the TypeScript-syntax rule that demands
//   explicit boundary annotations does not apply.
// - App code only has browser globals; Node globals are a mistake there.
import globals from "globals";

import root from "../eslint.config.js";

export default [
  { ignores: ["*/vendor/**", "vendor-libs/*@*/**", "vendor-libs/@*/**", "prompt-pack/examples/*/vendor/**"] },
  ...root,
  {
    files: ["**/*.js", "**/*.mjs"],
    rules: {
      "@typescript-eslint/explicit-module-boundary-types": "off",
    },
  },
  {
    files: ["*/*.js"],
    languageOptions: { globals: { ...globals.browser } },
    rules: {
      "no-restricted-globals": ["error", "localStorage", "sessionStorage", "indexedDB", "fetch", "XMLHttpRequest", "WebSocket"],
    },
  },
];
