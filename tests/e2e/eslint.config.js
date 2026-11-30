// E2E-specific ESLint config: the shared root rules, plus relaxations for the
// harness's browser fixtures (plain JavaScript that plays shell and hostile
// apps; it is deliberately not type-checked because it imports modules the
// harness serves at runtime, such as the SDK build under /sdk/).
import root from "../../eslint.config.js";

export default [
  ...root,
  {
    // Exfiltration fixtures are hostile app code with server-side
    // placeholders (`__ATTACKER_ORIGIN__`); they are deliberately not linted.
    ignores: ["exfil/fixtures/**"],
  },
  {
    files: ["harness/apps/**/*.js", "harness/shell/**/*.js", "exfil/shell/**/*.js"],
    rules: {
      "@typescript-eslint/explicit-module-boundary-types": "off",
    },
  },
];
