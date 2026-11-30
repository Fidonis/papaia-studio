/**
 * Shell bridge security (PROTOCOL.md sections 2.1, 3.1, 4.5, 8), exercised
 * with the production bridge build in every engine.
 *
 * The attacker app (harness/apps/attacker) speaks the wire protocol by hand,
 * so it can send what the SDK never would: forged identity fields, oversized
 * or non-JSON params, unknown methods, extra handshakes and floods.
 */
import { expect, test, type FrameLocator, type Page } from "@playwright/test";

import { SHELL_APP_ID, SHELL_ORIGIN, SHELL_RELEASE, SINK_ORIGIN } from "./harness/config.ts";
import { gatewayCalls, openApp, probeResults, shellState, uniqueToken } from "./harness/helpers.ts";

async function runAttack(page: Page, scenario: string): Promise<{ frame: FrameLocator; result: string }> {
  const frame = await openApp(page, { app: "harness/attacker", appQuery: { scenario } });
  await expect(frame.locator("body")).toHaveAttribute("data-done", "true", { timeout: 30_000 });
  const result = (await frame.locator(`[data-scenario="${scenario}"]`).getAttribute("data-result")) ?? "";
  return { frame, result };
}

async function securityEventKinds(page: Page): Promise<string[]> {
  return (await shellState(page)).securityEvents.map((event) => event.kind);
}

test.describe("identity", () => {
  test("identity fields sent by the app are discarded; the shell's own are used", async ({ page }) => {
    const { result } = await runAttack(page, "spoof-identity");
    expect(result).toBe("ok");
    const calls = await gatewayCalls(page);
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatchObject({
      method: "user.me",
      appId: SHELL_APP_ID,
      appSlug: "harness-attacker",
      version: SHELL_RELEASE,
    });
  });
});

test.describe("handshake", () => {
  test("a foreign frame on the shell page cannot obtain a port", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, {
      app: "harness/probe",
      foreign: true,
      appQuery: { token, sink: SINK_ORIGIN, gateway: SHELL_ORIGIN, probes: "sdk" },
    });
    const foreign = page.frameLocator("#foreign-frame");
    await expect(foreign.locator('[data-scenario="foreign-hello"]')).toHaveAttribute("data-result", "ignored", { timeout: 15_000 });
    // The real app still connects.
    expect((await probeResults(frame))["sdk"]?.result).toBe("allowed");
    expect(await securityEventKinds(page)).toContain("foreign_source");
  });

  test("a frame without the opaque origin (weakened sandbox) is refused", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, {
      app: "harness/probe",
      sandbox: "weak",
      appQuery: { token, sink: SINK_ORIGIN, gateway: SHELL_ORIGIN, probes: "sdk" },
    });
    const results = await probeResults(frame);
    expect(results["sdk"]?.result).toBe("blocked");
    expect(await securityEventKinds(page)).toContain("foreign_origin");
    expect(await gatewayCalls(page)).toEqual([]);
  });

  test("a second hello after the handshake gets no port", async ({ page }) => {
    const { result } = await runAttack(page, "second-hello");
    expect(result).toBe("ignored");
    expect(await securityEventKinds(page)).toContain("duplicate_handshake");
  });

  test("requests posted at window level after the handshake are ignored", async ({ page }) => {
    const { result } = await runAttack(page, "window-request");
    expect(result).toBe("ignored");
    expect(await gatewayCalls(page)).toEqual([]);
  });
});

test.describe("request validation", () => {
  test("params above the payload limit are refused before the gateway", async ({ page }) => {
    const { result } = await runAttack(page, "oversized");
    expect(result).toBe("error:payload_too_large");
    expect(await gatewayCalls(page)).toEqual([]);
    expect(await securityEventKinds(page)).toContain("payload_too_large");
  });

  test("methods outside the protocol are refused", async ({ page }) => {
    const { result } = await runAttack(page, "unknown-method");
    expect(result).toBe("error:method_not_allowed");
    expect(await gatewayCalls(page)).toEqual([]);
    expect(await securityEventKinds(page)).toContain("method_not_allowed");
  });

  test("params that are not plain JSON data are refused", async ({ page }) => {
    const { result } = await runAttack(page, "non-json-params");
    expect(result).toBe("error:invalid_params");
    expect(await gatewayCalls(page)).toEqual([]);
  });

  test("more than 32 concurrent requests are rate limited at the bridge", async ({ page }) => {
    const { result } = await runAttack(page, "flood");
    expect(result).toBe("ok=32 rate_limited=8");
    expect((await gatewayCalls(page)).length).toBe(32);
  });
});
