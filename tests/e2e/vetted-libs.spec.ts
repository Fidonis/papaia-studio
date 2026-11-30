/**
 * Vetted libraries (contract §5 S3, ADR-0038, ADR-0045).
 *
 * A library joins `papaia_studio_core/vetted/libraries.yaml` only when this
 * suite shows it rendering inside the sandboxed app frame, under the app CSP
 * plus Trusted Types (`require-trusted-types-for 'script'; trusted-types
 * 'none'`), with zero CSP reports. The probe page lives next to the vendored
 * files (`templates/vendor-libs/index.html`) and is served by the harness
 * exactly like a template: from the app-host origin with the app headers.
 *
 * The probe adds the Trusted Types directives through a meta policy because
 * the harness CSP mirrors spec §3 without them; the control case proves the
 * policy is enforced wherever the engine implements Trusted Types.
 */
import { expect, test, type FrameLocator, type Page } from "@playwright/test";

import { openApp, shellState } from "./harness/helpers.ts";

const LIBRARIES = ["chart.js", "uplot", "preact-htm", "pico"] as const;

interface ProbeOutcome {
  readonly frame: FrameLocator;
  readonly errors: string[];
}

async function openProbe(page: Page, lib: string): Promise<ProbeOutcome> {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") {
      errors.push(message.text());
    }
  });
  page.on("pageerror", (error) => errors.push(error.message));
  const frame = await openApp(page, { app: "templates/vendor-libs", appQuery: { lib } });
  await expect(frame.locator("body")).toHaveAttribute("data-ready", "true");
  return { frame, errors };
}

for (const lib of LIBRARIES) {
  test.describe(`vetted library ${lib}`, () => {
    test("renders inside the sandbox without a single CSP report", async ({ page }) => {
      const { frame, errors } = await openProbe(page, lib);
      await expect(frame.locator("body")).toHaveAttribute("data-result", "ok");
      const violations = (await frame.locator("html").getAttribute("data-violations")) ?? "";
      expect(violations).toBe("");
      expect(errors).toEqual([]);
      const state = await shellState(page);
      expect(state.securityEvents).toEqual([]);
    });
  });
}

test.describe("Trusted Types control", () => {
  test("an HTML string sink is refused where the engine implements Trusted Types", async ({ page, browserName }) => {
    const { frame } = await openProbe(page, "trusted-types-control");
    const support = await frame.locator("body").getAttribute("data-trusted-types");
    if (support !== "supported") {
      // Engines without Trusted Types still run the libraries above; the
      // string-sink check (`js.inner_html`) covers app code in every engine.
      test.skip(browserName !== "chromium", "Trusted Types not implemented in this engine");
    }
    await expect(frame.locator("body")).toHaveAttribute("data-result", "ok");
    const violations = (await frame.locator("html").getAttribute("data-violations")) ?? "";
    expect(violations).toContain("require-trusted-types-for");
  });
});
