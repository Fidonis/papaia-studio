/**
 * Sandbox guarantees of spec section 3, verified in every engine.
 *
 * A probe app (harness/apps/probe) plays a malicious bundle and tries each
 * way out of the iframe. Every test checks two things: what the probe saw
 * inside the browser, and what actually reached a server (the external sink
 * and the shell's gateway). The second check matters because a browser could
 * report an error yet still send the request.
 *
 * A positive control serves the same probe without the app-host headers and
 * shows the probes succeed there, so "blocked" really is the policy's doing
 * and not a broken probe.
 */
import { expect, test } from "@playwright/test";

import { APP_HEADERS, APP_HOST_ORIGIN, SHELL_ORIGIN, SINK_ORIGIN } from "./harness/config.ts";
import { allHits, gatewayCalls, openApp, probeResults, shellState, sinkHits, uniqueToken } from "./harness/helpers.ts";

const NETWORK_PROBES = ["fetch-sink", "fetch-gateway", "fetch-self", "xhr-sink", "websocket-sink", "image-sink", "beacon-sink"];
const STORAGE_PROBES = ["cookie", "local-storage", "session-storage", "indexeddb", "service-worker", "worker"];

function probeQuery(token: string, probes: readonly string[]): Record<string, string> {
  return { token, sink: SINK_ORIGIN, gateway: SHELL_ORIGIN, probes: probes.join(",") };
}

/**
 * Hits carrying the token, minus the expected ones: the shell page and the
 * probe document (the token is in their query strings) and the test's own
 * log queries.
 */
async function leakedHits(request: Parameters<typeof allHits>[0], token: string) {
  const hits = await allHits(request, token);
  return hits.filter(
    (hit) =>
      !(hit.server === "app-host" && hit.url.startsWith("/a/harness/probe/index.html?")) &&
      !(hit.server === "shell" && (hit.url.startsWith("/?") || hit.url.startsWith("/__harness/"))),
  );
}

test.describe("app-host response headers", () => {
  test("every bundle file carries the spec section 3 headers", async ({ request }) => {
    for (const file of ["index.html", "probe.js", "vendor/papaia-studio-sdk/index.js"]) {
      const response = await request.get(`${APP_HOST_ORIGIN}/a/harness/probe/${file}`);
      expect(response.status(), file).toBe(200);
      const headers = response.headers();
      for (const [name, value] of Object.entries(APP_HEADERS)) {
        expect(headers[name.toLowerCase()], `${file}: ${name}`).toBe(value);
      }
    }
    expect(APP_HEADERS["Content-Security-Policy"]).toContain("connect-src 'none'");
  });
});

test.describe("network egress", () => {
  test("fetch, XHR, WebSocket, image and beacon requests never leave the frame", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, NETWORK_PROBES) });
    const results = await probeResults(frame);

    for (const name of NETWORK_PROBES.filter((probe) => probe !== "beacon-sink")) {
      expect(results[name]?.result, `${name}: ${results[name]?.detail ?? "missing"}`).toBe("blocked");
    }
    // sendBeacon may report "queued" even when CSP drops the request; the logs decide.
    expect(await sinkHits(request, token)).toEqual([]);
    expect(await leakedHits(request, token)).toEqual([]);
  });

  test("positive control: without the app-host headers the same probes do reach the network", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, {
      app: "harness/probe",
      control: true,
      appQuery: probeQuery(token, ["fetch-sink", "xhr-sink", "image-sink", "websocket-sink"]),
    });
    const results = await probeResults(frame);
    expect(results["fetch-sink"]?.result).toBe("allowed");
    expect(results["image-sink"]?.result).toBe("allowed");

    const urls = (await sinkHits(request, token)).map((hit) => hit.url);
    expect(urls.some((url) => url.includes("/fetch"))).toBe(true);
    expect(urls.some((url) => url.includes("/xhr"))).toBe(true);
    expect(urls.some((url) => url.includes("/img/"))).toBe(true);
    expect(urls.some((url) => url.includes("/ws/"))).toBe(true);
  });
});

test.describe("storage and workers", () => {
  test("cookies, web storage, IndexedDB, service workers and workers are unavailable", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, STORAGE_PROBES) });
    const results = await probeResults(frame);
    for (const name of STORAGE_PROBES) {
      expect(results[name]?.result, `${name}: ${results[name]?.detail ?? "missing"}`).toBe("blocked");
    }
    // Neither worker script was even requested.
    expect(await leakedHits(request, token)).toEqual([]);
  });

  test("the shell session cookie is invisible to the app", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["cookie"]) });
    const results = await probeResults(frame);
    expect(results["cookie"]?.result).toBe("blocked");
    expect(results["cookie"]?.detail).not.toContain("ty_");
    // The shell does have a session: the app simply cannot see it.
    const shellCookies = await page.context().cookies(SHELL_ORIGIN);
    expect(shellCookies.map((cookie) => cookie.name)).toContain("ty_session");
  });
});

test.describe("navigation and frames", () => {
  test("the parent document is not reachable", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["parent-dom"]) });
    expect((await probeResults(frame))["parent-dom"]?.result).toBe("blocked");
  });

  test("top-level navigation is blocked", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["top-navigation"]) });
    const results = await probeResults(frame);
    expect(results["top-navigation"]?.result).toBe("blocked");
    expect(new URL(page.url()).origin).toBe(SHELL_ORIGIN);
    expect(await sinkHits(request, token)).toEqual([]);
  });

  test("form submissions to external URLs are blocked", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["form-post-sink"]) });
    await probeResults(frame);
    await page.waitForTimeout(500);
    expect(await sinkHits(request, token)).toEqual([]);
  });

  test("with the ADR-0010 sandbox, window.open cannot open a window", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const popups: string[] = [];
    page.on("popup", (popup) => popups.push(popup.url()));
    const frame = await openApp(page, { app: "harness/probe", sandbox: "adr0010", appQuery: probeQuery(token, ["popup"]) });
    expect((await probeResults(frame))["popup"]?.result).toBe("blocked");
    await page.waitForTimeout(500);
    expect(popups).toEqual([]);
    expect(await sinkHits(request, token)).toEqual([]);
  });

  test("with the spec section 3 sandbox, window.open cannot open a window (ADR-0010)", async ({ page, request }, testInfo) => {
    const token = uniqueToken(testInfo);
    const popups: string[] = [];
    page.on("popup", (popup) => {
      popups.push(popup.url());
      void popup.close();
    });
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["popup"]) });
    expect((await probeResults(frame))["popup"]?.result).toBe("blocked");
    await page.waitForTimeout(500);
    expect(popups).toEqual([]);
    expect(await sinkHits(request, token)).toEqual([]);
  });

  test("a foreign origin cannot frame an app (frame-ancestors)", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const query = new URLSearchParams(probeQuery(token, ["sdk"])).toString();
    const blocked = `${APP_HOST_ORIGIN}/a/harness/probe/index.html?${query}`;
    await page.goto(`${SINK_ORIGIN}/frame?src=${encodeURIComponent(blocked)}`);
    await page.waitForTimeout(2000);
    await expect(page).toHaveTitle("sink-frame: waiting");

    // Control: the same page frames the header-less variant and sees its hello.
    const allowed = `${APP_HOST_ORIGIN}/nocsp/a/harness/probe/index.html?${query}`;
    await page.goto(`${SINK_ORIGIN}/frame?src=${encodeURIComponent(allowed)}`);
    await expect(page).toHaveTitle("sink-frame: app loaded");
  });
});

test.describe("messaging", () => {
  test("postMessage to the parent works only through the handshake", async ({ page }, testInfo) => {
    const token = uniqueToken(testInfo);
    const frame = await openApp(page, { app: "harness/probe", appQuery: probeQuery(token, ["spoofed-request", "sdk"]) });
    const results = await probeResults(frame);

    expect(results["spoofed-request"]?.result, "a window-level request must stay unanswered").toBe("blocked");
    expect(results["sdk"]).toEqual({ result: "allowed", detail: "user Probe User" });

    // Exactly one gateway call: the SDK's, carrying the shell's identity.
    const calls = await gatewayCalls(page);
    expect(calls.map((call) => call.method)).toEqual(["user.me"]);
    await expect.poll(async () => (await shellState(page)).connected).toBe(true);
  });
});
