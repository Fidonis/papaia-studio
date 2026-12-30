import { defineConfig, devices, type Project } from "@playwright/test";

import { CONSOLE_ORIGIN } from "./console/config.ts";
import { ORIGIN_MODE as EXFIL_ORIGIN_MODE, SHELL_API as EXFIL_SHELL_API, SHELL_ORIGIN as EXFIL_SHELL_ORIGIN } from "./exfil/config.ts";
import { SHELL_ORIGIN } from "./harness/config.ts";
import { PHONE_ORIGIN } from "./phone/config.ts";

/**
 * End-to-end suites.
 *
 * - **Harness suites** (`sandbox`, `bridge`, `kill`, `kiosk-idle`, `templates`, `vetted-libs`) run against
 *   the self-contained harness in `harness/` (shell origin, app-host origin
 *   with the exact app CSP, an external sink, and the real SDK build). They
 *   need nothing but Node and the browsers, and run on Chromium, Firefox and
 *   WebKit plus two mobile viewports, because the sandbox guarantees differ
 *   subtly between engines.
 * - **Unit project** (`*.unit.spec.ts`): Node-only checks of template logic
 *   (calculator expectation table, prompt sync); no browser is launched.
 * - **Console smoke** (`console/`): the production console build with a
 *   fixed API; axe in light and dark mode and 320 px reflow per route. Needs
 *   nothing but Node and Chromium (ADR-0064).
 * - **Phone suite** (`phone/`): the production console in the frame the
 *   gateway renders with a sandboxed block app (ADR-0105), in the projects
 *   `mobile-chromium` and `mobile-webkit`. Needs `uv`.
 * - **Exfiltration suite** (`exfil/`): malicious fixture apps served by the
 *   real Python app-host, framed like the console does, against attacker
 *   HTTP/TCP/UDP listeners; Chromium, Firefox and WebKit. Needs `uv`. With
 *   `PAPAIA_STUDIO_EXFIL_ORIGIN_MODE=two-origins` or `single-domain` the same
 *   suite runs under the local names of the app host's operating modes
 *   (Chromium and Firefox; WebKit on macOS does not resolve them reliably).
 * - **Full stack** (`full-stack.spec.ts`): the publish flow against a running
 *   deployment. Enabled only when `PAPAIA_STUDIO_E2E_BASE_URL` (or the short alias
 *   `E2E_BASE_URL`) is set.
 */
const fullStackUrl = process.env["PAPAIA_STUDIO_E2E_BASE_URL"] ?? process.env["E2E_BASE_URL"];
const ci = process.env["CI"] !== undefined;

const HARNESS_SPECS = /(sandbox|bridge|kill|kiosk-idle|templates|vetted-libs)\.spec\.ts$/u;

/**
 * Apps on phones (ADR-0105) run in the two mobile projects, next to the harness
 * suites; only Chromium tells whether it would install an app (`install.spec.ts`).
 */
const PHONE_SPECS = /phone\/(?:phone|drivers)\.spec\.ts$/u;
const INSTALL_SPECS = /phone\/install\.spec\.ts$/u;

const harnessProjects: Project[] = [
  { name: "chromium", use: { ...devices["Desktop Chrome"] } },
  { name: "firefox", use: { ...devices["Desktop Firefox"] } },
  { name: "webkit", use: { ...devices["Desktop Safari"] } },
  { name: "mobile-chromium", testMatch: [HARNESS_SPECS, PHONE_SPECS, INSTALL_SPECS], use: { ...devices["Pixel 7"] } },
  { name: "mobile-webkit", testMatch: [HARNESS_SPECS, PHONE_SPECS], use: { ...devices["iPhone 13"] } },
].map((project) => ({ testMatch: HARNESS_SPECS, ...project, use: { ...project.use, baseURL: SHELL_ORIGIN } }));

const EXFIL_SPECS = /exfil\/exfil\.spec\.ts$/u;

const EXFIL_SITE_SETUP = /exfil\/site\.setup\.ts$/u;

// Each browser first runs the site pre-run as a setup project; when the
// browser's site verdict does not match the operating mode, the suite in that
// browser is skipped instead of reported green ("nicht geprüft").
const exfilProjects: Project[] = [
  { name: "exfil-chromium", use: { ...devices["Desktop Chrome"] } },
  { name: "exfil-firefox", use: { ...devices["Desktop Firefox"] } },
  ...(EXFIL_ORIGIN_MODE === "loopback" ? [{ name: "exfil-webkit", use: { ...devices["Desktop Safari"] } }] : []),
].flatMap((project) => {
  const use = { ...project.use, baseURL: EXFIL_SHELL_ORIGIN };
  const setup = `${project.name}-site`;
  return [
    { name: setup, testMatch: EXFIL_SITE_SETUP, use },
    { name: project.name, testMatch: EXFIL_SPECS, use, dependencies: [setup] },
  ];
});

const CONSOLE_SPECS = /console\/[a-z0-9-]+\.spec\.ts$/u;

const DOCUMENT_SPEC = /console\/document\.spec\.ts$/u;

const consoleProjects: Project[] = [
  { name: "console-chromium", use: { ...devices["Desktop Chrome"] } },
  { name: "console-mobile-chromium", use: { ...devices["Pixel 7"] } },
  // PDFs are drawn by the browser itself: every engine has to show that it can (ADR-0103).
  { name: "console-firefox", testMatch: DOCUMENT_SPEC, use: { ...devices["Desktop Firefox"] } },
  { name: "console-mobile-webkit", testMatch: DOCUMENT_SPEC, use: { ...devices["iPhone 13"] } },
].map((project) => ({ testMatch: CONSOLE_SPECS, ...project, use: { ...project.use, baseURL: CONSOLE_ORIGIN, locale: "de-DE" } }));

const projects: Project[] = [...harnessProjects, ...exfilProjects, ...consoleProjects, { name: "unit", testMatch: /\.unit\.spec\.ts$/u }];

/*
 * Full-stack projects: the publish flow, RBAC and kill switch
 * (`full-stack.spec.ts`), accessibility (`a11y.spec.ts`) and the documentation
 * screenshots (`screenshots.spec.ts`, only with PAPAIA_STUDIO_E2E_SCREENSHOTS=1),
 * the release-0.2 flows (`release-02.spec.ts`), the user stories and the
 * console fixes of the third review round (`ui-*.spec.ts`), mail and webhooks
 * (`mail.spec.ts`, only with PAPAIA_STUDIO_E2E_MAIL=1 against `make mail-test-up`),
 * voice input (`speech.spec.ts`, only with PAPAIA_STUDIO_E2E_SPEECH=1 against
 * `make speech-test-up`),
 * each in Chromium, Firefox and WebKit. The local stack uses a private CA, so
 * certificate errors are ignored for these projects only.
 */
const FULL_STACK_SPECS = /full-stack\/(full-stack|a11y|screenshots|release-02|mail|speech|user-story-[a-z-]+|ui-[a-z-]+)\.spec\.ts$/u;
if (fullStackUrl !== undefined) {
  for (const [name, device] of [
    ["full-stack-chromium", devices["Desktop Chrome"]],
    ["full-stack-firefox", devices["Desktop Firefox"]],
    ["full-stack-webkit", devices["Desktop Safari"]],
  ] as const) {
    // Chromium gets a fake camera that is allowed without a prompt, so the
    // shell's photo dialog (S6) can be driven end to end; Firefox and WebKit
    // exercise the file-input fallback (ui-photo.spec.ts).
    const launchOptions = name === "full-stack-chromium" ? { launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] } } : {};
    projects.push({ name, testMatch: FULL_STACK_SPECS, use: { ...device, baseURL: fullStackUrl, ignoreHTTPSErrors: true, ...launchOptions } });
  }
}

export default defineConfig({
  testDir: ".",
  testIgnore: ["**/node_modules/**", "harness/**", "full-stack/fixtures/**"],
  fullyParallel: true,
  forbidOnly: ci,
  retries: ci ? 2 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    trace: "retain-on-failure",
  },
  projects,
  webServer: [
    {
      command: "node harness/server.ts",
      url: `${SHELL_ORIGIN}/__harness/health`,
      reuseExistingServer: !ci,
      stdout: "ignore",
      stderr: "pipe",
      timeout: 30_000,
    },
    {
      command: "npm run build --prefix ../../apps/console && node console/server.ts",
      url: `${CONSOLE_ORIGIN}/__console/health`,
      reuseExistingServer: !ci,
      stdout: "ignore",
      stderr: "pipe",
      timeout: 120_000,
    },
    {
      // The console server builds the console; this one starts once the build is there.
      command: "node phone/server.ts",
      url: `${PHONE_ORIGIN}/__phone/health`,
      reuseExistingServer: !ci,
      stdout: "ignore",
      stderr: "pipe",
      timeout: 120_000,
    },
    {
      command: "node exfil/server.ts",
      url: `${EXFIL_SHELL_API}/__exfil/health`,
      reuseExistingServer: !ci,
      stdout: "ignore",
      stderr: "pipe",
      timeout: 120_000,
    },
  ],
});
