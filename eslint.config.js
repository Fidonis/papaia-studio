// Shared ESLint flat config for every npm workspace.
//
// Type-aware rules (`strictTypeChecked`) are enabled because the SDK and the shell
// bridge sit on a security boundary: unchecked `any` flowing out of a postMessage
// event is exactly the class of bug the type checker has to catch.
import js from "@eslint/js";
import globals from "globals";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: [
      "**/node_modules/**",
      "**/dist/**",
      "**/coverage/**",
      "**/playwright-report/**",
      "**/test-results/**",
      ".venv/**",
      "**/.venv/**",
      // Unpacked kit package of the design check (scripts/design-tools.sh).
      ".pk/**",
      // Kit assets copied from the vendored wheel (apps/console/scripts/kit-assets.mjs).
      "**/public/_kit/**",
      // Fonts and decoders of pdfjs-dist (apps/console/scripts/pdf-assets.mjs).
      "**/public/assets/**",
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.strictTypeChecked,
  ...tseslint.configs.stylisticTypeChecked,
  {
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: "module",
      globals: { ...globals.browser, ...globals.node },
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      "no-eval": "error",
      "no-implied-eval": "off",
      "@typescript-eslint/no-implied-eval": "error",
      "no-new-func": "error",
      "@typescript-eslint/consistent-type-imports": "error",
      "@typescript-eslint/explicit-module-boundary-types": "error",
    },
  },
  {
    // Plain JavaScript config files are not part of any tsconfig project.
    files: ["**/*.js", "**/*.mjs", "**/*.cjs"],
    ...tseslint.configs.disableTypeChecked,
  },
  {
    // k6 scripts run in the k6 runtime, not in Node or a browser: its globals are
    // injected by k6 and the entry points' signatures are fixed by k6.
    files: ["deploy/loadtest/k6/**/*.js"],
    languageOptions: {
      globals: { __ENV: "readonly", __VU: "readonly", __ITER: "readonly" },
    },
    rules: { "@typescript-eslint/explicit-module-boundary-types": "off" },
  },
);
