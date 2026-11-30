// Console-specific ESLint config: the shared root rules plus React hooks and
// jsx-a11y (WCAG 2.1 AA is a requirement, so a11y lint findings are errors).
import jsxA11y from "eslint-plugin-jsx-a11y";
import reactHooks from "eslint-plugin-react-hooks";

import root from "../../eslint.config.js";

export default [
  ...root,
  {
    files: ["**/*.{ts,tsx}"],
    plugins: { "react-hooks": reactHooks, "jsx-a11y": jsxA11y },
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      ...jsxA11y.flatConfigs.strict.rules,
    },
  },
  {
    files: ["test/**/*.{ts,tsx}"],
    rules: {
      // Test doubles legitimately return promises without awaiting.
      "@typescript-eslint/require-await": "off",
    },
  },
];
