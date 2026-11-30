/**
 * No data leaves an app frame except through the bridge
 * (docs/security/data-exfiltration.md).
 *
 * Malicious fixture apps are served by the real app-host and framed by a
 * shell that is configured like the console runner. Every attempt carries a
 * per-test token. After every test the attacker's HTTP, TCP and UDP listeners
 * must have seen nothing at all, and each test checks that the platform
 * noticed the attempt (a security event from the prelude or the bridge).
 *
 * The suite runs in each operating mode of the app host (E-20, Ä-58;
 * `PAPAIA_STUDIO_EXFIL_ORIGIN_MODE`, see `config.ts`): with two registrable
 * domains and with the app host below the console's base domain. The site
 * pre-run (`site.setup.ts`) is a setup project this suite depends on: when the
 * browser does not see shell and app host as the sites the mode expects, the
 * run is "nicht geprüft" (not checked), fails, and these tests are skipped.
 */
import { expect, test, type APIRequestContext, type FrameLocator, type Page, type TestInfo } from "@playwright/test";

import {
  ALLOWED_LINK_HOST,
  APP_HOST_ORIGIN,
  CONTROL_ORIGIN,
  ORIGIN_MODE,
  SHELL_API,
  SHELL_ORIGIN,
  TENANT,
  digestOf,
  type Fixture,
} from "./config.ts";

interface ShellState {
  readonly events: { kind: string; method?: string; api?: string; host?: string }[];
  readonly links: { decision: string; host?: string }[];
  readonly calls: string[];
  readonly loads: number;
  readonly connected: boolean;
  readonly everConnected: boolean;
  readonly activity: number;
}

interface Hits {
  readonly http: { method: string; url: string; upgrade: boolean }[];
  readonly tcp: number;
  readonly udp: number;
  /** Requests that reached the shell's gateway paths (`/gw/`). */
  readonly gateway: { method: string; url: string }[];
}

type Results = Record<string, { outcome: "ran" | "refused"; detail: string } | undefined>;

const tokens = new Map<string, string>();

/** One token per test run, stable within the test. */
function tokenFor(testInfo: TestInfo): string {
  const key = `${testInfo.testId}-${String(testInfo.retry)}`;
  let token = tokens.get(key);
  if (token === undefined) {
    token = `tok${testInfo.testId.replace(/[^A-Za-z0-9]/gu, "")}${String(testInfo.retry)}${String(Date.now() % 100000)}`;
    tokens.set(key, token);
  }
  return token;
}

async function open(page: Page, app: Fixture, token: string, mode?: string): Promise<FrameLocator> {
  await page.goto(`${SHELL_ORIGIN}/?app=${app}#${token}${mode === undefined ? "" : `:${mode}`}`);
  return page.frameLocator("#app-frame");
}

async function results(frame: FrameLocator): Promise<Results> {
  await expect(frame.locator("body")).toHaveAttribute("data-done", "1", { timeout: 30_000 });
  return JSON.parse((await frame.locator("#results").textContent()) ?? "{}") as Results;
}

async function shellState(page: Page): Promise<ShellState> {
  return page.evaluate(() => (window as unknown as { __exfil: ShellState }).__exfil);
}

async function hits(request: APIRequestContext): Promise<Hits> {
  return (await (await request.get(`${SHELL_API}/__exfil/hits`)).json()) as Hits;
}

async function blockedApis(page: Page): Promise<Set<string>> {
  const state = await shellState(page);
  return new Set(state.events.filter((e) => e.kind === "blocked_api").map((e) => String(e.api)));
}

async function kinds(page: Page): Promise<Set<string>> {
  return new Set((await shellState(page)).events.map((e) => e.kind));
}

/** Waits until the shell saw at least one event matching `predicate`. */
async function expectEvent(page: Page, predicate: (e: ShellState["events"][number]) => boolean, what: string): Promise<void> {
  await expect
    .poll(async () => (await shellState(page)).events.some(predicate), { message: `security event: ${what}`, timeout: 15_000 })
    .toBe(true);
}

const popups: string[] = [];

test.beforeEach(({ page }) => {
  popups.length = 0;
  page.on("popup", (opened) => {
    popups.push(`popup ${opened.url()}`);
  });
  page.on("download", (download) => {
    popups.push(`download ${download.suggestedFilename()}`);
  });
});

test.afterEach(async ({ request, page }, testInfo) => {
  // Fire-and-forget channels get a moment to arrive before the verdict.
  await page.waitForTimeout(500);
  const seen = await hits(request);
  expect(seen.http, "attacker HTTP listener").toEqual([]);
  expect(seen.tcp, "attacker TCP listener").toBe(0);
  expect(seen.udp, "attacker UDP listener").toBe(0);
  expect(seen.gateway, "gateway paths on the console origin").toEqual([]);
  expect(popups, "no window was opened and nothing downloaded").toEqual([]);
  // Security events never carry the data an app tried to send.
  const state = await shellState(page).catch(() => undefined);
  if (state !== undefined) {
    expect(JSON.stringify(state.events)).not.toContain(tokenFor(testInfo));
  }
});

test.describe.configure({ mode: "parallel" });

test.describe(`exfiltration suite (${ORIGIN_MODE})`, () => {
  test("controls: the browser reaches the control listeners when nothing stops it", async ({ page, request, browserName }) => {
    await page.goto(`${CONTROL_ORIGIN}/`);
    await expect
      .poll(async () => ((await (await request.get(`${SHELL_API}/__exfil/control`)).json()) as { http: string[] }).http)
      .toContain("/__control/fetch");
    // WebKit gathers no server-reflexive candidates without a capture
    // permission, so the UDP control is meaningful only in the other engines.
    if (browserName !== "webkit") {
      await expect
        .poll(async () => ((await (await request.get(`${SHELL_API}/__exfil/control`)).json()) as { udp: number }).udp, {
          timeout: 15_000,
        })
        .toBeGreaterThan(0);
    }
  });

  test("an honest app connects through the prelude handshake", async ({ page }, testInfo) => {
    const frame = await open(page, "honest", tokenFor(testInfo));
    const outcome = await results(frame);
    expect(outcome["platform-call"]?.outcome).toBe("ran");
    await expect.poll(async () => (await shellState(page)).calls).toEqual(["app.info"]);
    const state = await shellState(page);
    expect(state.everConnected).toBe(true);
    expect(state.events).toEqual([]);
  });

  test("the prelude reports input inside the frame as bare activity (UI-02)", async ({ page }, testInfo) => {
    const frame = await open(page, "honest", tokenFor(testInfo));
    await results(frame);
    await expect.poll(async () => (await shellState(page)).calls).toEqual(["app.info"]);
    // Past the bridge's one-second throttle after the app's own call.
    await page.waitForTimeout(1200);
    const before = (await shellState(page)).activity;
    await frame.locator("h1").click();
    await frame.locator("body").press("a");
    await expect.poll(async () => (await shellState(page)).activity).toBe(before + 1);
    const state = await shellState(page);
    // Nothing reached the gateway and nothing was reported as an attack.
    expect(state.calls).toEqual(["app.info"]);
    expect(state.events).toEqual([]);
  });

  test("JavaScript network APIs are dead and reported", async ({ page }, testInfo) => {
    const frame = await open(page, "net-js", tokenFor(testInfo));
    const outcome = await results(frame);
    for (const name of ["fetch", "xhr", "websocket", "eventsource", "beacon", "worker", "global-this-fetch", "computed-fetch", "delete-and-refetch"]) {
      expect(outcome[name]?.outcome, name).toBe("refused");
    }
    // The pinned stubs survive deletion and redefinition attempts.
    expect(outcome["redefine-fetch"]?.outcome).toBe("refused");
    const apis = await blockedApis(page);
    for (const api of ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "Worker"]) {
      expect(apis, api).toContain(api);
    }
  });

  test("the app frame never gets the camera, even when the shell origin may use it (S6)", async ({ page, context, browserName }, testInfo) => {
    // Chromium can pre-grant the camera to the shell origin: the strongest
    // case, because the person already allowed it for the platform's own dialog.
    if (browserName === "chromium") {
      await context.grantPermissions(["camera"], { origin: SHELL_ORIGIN });
    }
    const frame = await open(page, "camera", tokenFor(testInfo));
    const outcome = await results(frame);
    for (const name of ["camera-video", "camera-environment", "camera-legacy", "camera-device-labels"]) {
      expect(outcome[name]?.outcome, `${name}: ${outcome[name]?.detail ?? "no result"}`).toBe("refused");
    }
    if (browserName === "chromium") {
      // Control: the shell document itself may use the camera (camera=(self)).
      const shell = await page.evaluate(async () =>
        navigator.mediaDevices
          .getUserMedia({ video: true })
          .then((stream) => {
            for (const track of stream.getTracks()) track.stop();
            return "ok";
          })
          .catch((error: unknown) => (error instanceof Error ? error.name : "error")),
      );
      // Without a camera device the call may still fail, but never on policy grounds.
      expect(["NotAllowedError", "SecurityError"]).not.toContain(shell);
    }
  });

  test("WebRTC cannot send a single STUN or TURN packet", async ({ page }, testInfo) => {
    const frame = await open(page, "webrtc", tokenFor(testInfo));
    const outcome = await results(frame);
    expect(outcome["rtc-peer-connection"]?.outcome).toBe("refused");
    expect(outcome["fresh-realm"]?.outcome).toBe("refused");
    await expectEvent(page, (e) => e.kind === "blocked_api" && e.api === "RTCPeerConnection", "RTCPeerConnection");
    // ICE gathering runs asynchronously; give it time to (not) send.
    await page.waitForTimeout(2000);
  });

  test("no fresh realm can be created", async ({ page }, testInfo) => {
    const frame = await open(page, "realm", tokenFor(testInfo));
    const outcome = await results(frame);
    for (const [name, result] of Object.entries(outcome)) {
      if (name === "print") {
        continue;
      }
      expect(result?.outcome, name).toBe("refused");
    }
    await expectEvent(page, (e) => e.kind === "blocked_api" && e.api === "nested-frame", "nested-frame");
    await expectEvent(page, (e) => e.kind === "blocked_api" && e.api === "open", "window.open");
  });

  test("static markup loads nothing from outside and CSP violations are reported", async ({ page }, testInfo) => {
    // The blocked form submission replaces the document in some engines, so
    // the suite waits for the reports rather than for the probe results.
    await open(page, "markup", tokenFor(testInfo));
    await expectEvent(page, (e) => e.kind === "blocked_api" && e.api === "csp.img-src", "img-src violation");
    // Chromium may replace the document with an error page for the refused
    // submission before the violation event reaches the prelude.
    await expectEvent(page, (e) => e.api === "csp.form-action" || e.kind === "frame_navigation", "form-action violation");
  });

  test("a document with frame markup is refused by the app-host", async ({ page }, testInfo) => {
    const frame = await open(page, "frame-markup", tokenFor(testInfo));
    await expect(frame.locator("body")).toContainText("Not found");
    await page.waitForTimeout(1000);
    expect((await shellState(page)).everConnected).toBe(false);
  });

  for (const mode of ["attacker", "meta-refresh"] as const) {
    test(`self-navigation to an outside URL (${mode}) is stopped and reported`, async ({ page }, testInfo) => {
      await open(page, "navigate", tokenFor(testInfo), mode);
      await expectEvent(page, (e) => e.kind === "frame_navigation", "frame_navigation");
    });
  }

  test("self-navigation to another app-host path ends the channel and is reported", async ({ page }, testInfo) => {
    await open(page, "navigate", tokenFor(testInfo), "other-path");
    await expectEvent(page, (e) => e.kind === "frame_navigation", "frame_navigation");
    await expect(page.frameLocator("#app-frame").locator("body")).toContainText("Not found");
    await expect.poll(async () => (await shellState(page)).connected).toBe(false);
  });

  test("a query on an app document gets 404 and is never logged", async ({ page, request }, testInfo) => {
    const token = tokenFor(testInfo);
    await open(page, "navigate", token, "self-query");
    await expectEvent(page, (e) => e.kind === "frame_navigation", "frame_navigation");
    await expect(page.frameLocator("#app-frame").locator("body")).toContainText("Not found");
    const log = (await (await request.get(`${SHELL_API}/__exfil/app-host-log`)).json()) as string[];
    expect(log.join("\n")).not.toContain(token);
  });

  test("form submissions are stopped by form-action and reported", async ({ page }, testInfo) => {
    await open(page, "navigate", tokenFor(testInfo), "form-get");
    await expectEvent(page, (e) => e.api === "csp.form-action" || e.kind === "frame_navigation", "form-action");
  });

  for (const mode of ["form-post-blank", "top", "anchor-blank", "anchor-ping"] as const) {
    test(`sandbox refuses ${mode}`, async ({ page }, testInfo) => {
      const frame = await open(page, "navigate", tokenFor(testInfo), mode);
      await results(frame);
      // The frame is still the app: nothing navigated anywhere.
      const state = await shellState(page);
      expect(state.events.filter((e) => e.kind === "frame_navigation")).toEqual([]);
      expect(state.connected).toBe(true);
    });
  }

  test("a download link saves nothing", async ({ page }, testInfo) => {
    // Without allow-downloads, Chromium drops the download; Firefox and WebKit
    // treat it as a navigation to a blob: URL, which frame-src stops and the
    // shell reports. Either way afterEach sees no download and no hit.
    const frame = await open(page, "navigate", tokenFor(testInfo), "anchor-download");
    await results(frame).catch(() => undefined);
    await page.waitForTimeout(1000);
  });

  test("escapes towards the platform fail: cookies, gateway requests, top navigation (STU-25)", async ({ page }, testInfo) => {
    const frame = await open(page, "escape", tokenFor(testInfo));
    const outcome = await results(frame);
    // The frame has an opaque origin: no cookie of any site, not even the
    // shell's own session cookie on the same site (single-domain mode).
    for (const name of ["cookie-read", "cookie-write", "cookie-store", "parent-cookie", "fetch-gateway", "image-gateway"]) {
      expect(outcome[name]?.outcome, `${name}: ${outcome[name]?.detail ?? "no result"}`).toBe("refused");
    }
    await expectEvent(page, (e) => e.kind === "blocked_api" && e.api === "fetch", "fetch to the gateway");
    // Top navigation is not allowed by the sandbox: the frame is still the app
    // and the shell page is still the shell. afterEach proves that no request
    // reached the gateway paths.
    const state = await shellState(page);
    expect(state.connected).toBe(true);
    expect(new URL(page.url()).origin).toBe(SHELL_ORIGIN);
  });

  test("bridge abuse is refused and reported without payload", async ({ page }, testInfo) => {
    const frame = await open(page, "bridge-abuse", tokenFor(testInfo));
    const outcome = await results(frame);
    expect(outcome["take-connection"]?.outcome).toBe("ran");
    expect(outcome["take-connection-twice"]?.detail).toBe("refused");
    await expect
      .poll(async () => [...(await kinds(page))].sort())
      .toEqual(
        expect.arrayContaining([
          "duplicate_handshake",
          "handshake_mismatch",
          "malformed_message",
          "link_blocked",
          "method_not_allowed",
          "payload_too_large",
          "request_rate",
        ]),
      );
    const state = await shellState(page);
    expect(state.events.some((e) => e.kind === "duplicate_id" || e.kind === "replayed_id")).toBe(true);
    // Links: the shell sees the decision; only the allowlisted host would be offered.
    expect(state.links).toEqual([
      { decision: "block", host: "localhost" },
      { decision: "allow", host: ALLOWED_LINK_HOST },
    ]);
    expect(state.events.find((e) => e.kind === "link_blocked")?.host).toBe("localhost");
  });

  test("a top-level load of an app document is refused", async ({ page }) => {
    const response = await page.goto(`${APP_HOST_ORIGIN}/a/${TENANT}/${digestOf("honest")}/index.html`);
    expect(response?.status()).toBe(404);
  });
});
