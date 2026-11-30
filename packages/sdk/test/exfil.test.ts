/**
 * Bridge hardening against data exfiltration (docs/security/data-exfiltration.md):
 * handshake binding to nonce and bundle, prelude reports, replay protection, rate
 * limits, and the governed external-link path (ADR-0010).
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import {
  BLOCKED_APIS,
  createBridge,
  evaluateLink,
  isHostPattern,
  type Bridge,
  type BridgeHost,
  type LinkRequest,
  type SecurityEvent,
} from "../src/bridge/index.js";
import { createClient } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { APP_CONTEXT, FakeWindow, collect, flush, parentFor } from "./helpers.js";

const NONCE = "n0nce-n0nce-n0nce-1234";
const BUNDLE = `acme/${"a".repeat(64)}`;
const HELLO = { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "prelude-1", nonce: NONCE, bundle: BUNDLE };

interface Setup {
  shell: FakeWindow;
  appWindow: object;
  bridge: Bridge;
  events: SecurityEvent[];
  ports: MessagePort[];
  clock: { t: number };
}

let setup: Setup | undefined;

afterEach(() => {
  setup?.bridge.dispose();
  setup?.ports.forEach((p) => {
    p.close();
  });
  setup = undefined;
});

function make(options: Partial<Parameters<typeof createBridge>[0]> = {}, host: BridgeHost = {}, bind = true): Setup {
  const shell = new FakeWindow();
  const appWindow = {};
  const events: SecurityEvent[] = [];
  const clock = { t: 1_000_000 };
  const bridge = createBridge({
    iframe: { contentWindow: appWindow },
    appContext: APP_CONTEXT,
    transport: createMockTransport({ views: { v: { result: "data" } } }),
    window: shell,
    host: { onSecurityEvent: (e) => events.push(e), ...host },
    ...(bind ? { nonce: NONCE, expectedBundle: BUNDLE } : {}),
    now: () => clock.t,
    ...options,
  });
  setup = { shell, appWindow, bridge, events, ports: [], clock };
  return setup;
}

async function hello(s: Setup, data: unknown = HELLO): Promise<{ port: MessagePort; inbox: unknown[] }> {
  const channel = new MessageChannel();
  s.ports.push(channel.port1, channel.port2);
  const inbox = collect(channel.port1);
  await s.shell.deliver({ data, source: s.appWindow, ports: [channel.port2] });
  await flush();
  return { port: channel.port1, inbox };
}

function request(id: string, method: string, params: Record<string, unknown>): unknown {
  return { ns: "papaia-studio", type: "request", id, method, params };
}

const WELCOME = { ns: "papaia-studio", type: "welcome", protocol: 1 };

describe("handshake binding", () => {
  it("accepts the prelude hello with matching nonce and bundle", async () => {
    const s = make();
    const { inbox } = await hello(s);
    expect(inbox).toEqual([WELCOME]);
    expect(s.events).toEqual([]);
  });

  it.each([
    ["missing nonce", { ...HELLO, nonce: undefined }],
    ["wrong nonce", { ...HELLO, nonce: "x".repeat(20) }],
    ["missing bundle", { ...HELLO, bundle: undefined }],
    ["other bundle (frame navigated elsewhere)", { ...HELLO, bundle: `acme/${"b".repeat(64)}` }],
  ])("refuses a hello with %s without using up the handshake", async (_name, data) => {
    const s = make();
    const forged = await hello(s, data);
    expect(forged.inbox).toEqual([]);
    expect(s.events).toEqual([{ kind: "handshake_mismatch" }]);
    // The genuine prelude hello still succeeds afterwards.
    const real = await hello(s);
    expect(real.inbox).toEqual([WELCOME]);
  });

  it("refuses every hello after the first accepted one", async () => {
    const s = make();
    await hello(s);
    const second = await hello(s);
    expect(second.inbox).toEqual([]);
    expect(s.events).toEqual([{ kind: "duplicate_handshake" }]);
  });
});

describe("prelude reports", () => {
  const report = (api: string, nonce = NONCE): unknown => ({ ns: "papaia-studio", type: "report", kind: "blocked_api", api, nonce });

  it("turns a report into a payload-free blocked_api event", async () => {
    const s = make();
    await s.shell.deliver({ data: report("RTCPeerConnection"), source: s.appWindow });
    expect(s.events).toEqual([{ kind: "blocked_api", api: "RTCPeerConnection" }]);
  });

  it.each([
    ["an API outside the vocabulary", report("https://exfil.example/?d=secret")],
    ["a wrong nonce", report("fetch", "y".repeat(20))],
    ["extra payload in the api", report("fetch secret")],
  ])("drops a report with %s", async (_name, data) => {
    const s = make();
    await s.shell.deliver({ data, source: s.appWindow });
    expect(s.events).toEqual([{ kind: "malformed_message" }]);
  });

  it("ignores reports from other sources and caps the count", async () => {
    const s = make();
    await s.shell.deliver({ data: report("fetch"), source: {} });
    expect(s.events).toEqual([{ kind: "foreign_source" }]);
    for (let i = 0; i < 80; i += 1) {
      await s.shell.deliver({ data: report("fetch"), source: s.appWindow });
    }
    expect(s.events.filter((e) => e.kind === "blocked_api")).toHaveLength(64);
  });

  it("has the same vocabulary as the platform prelude", () => {
    const prelude = readFileSync(
      join(process.cwd(), "..", "core", "src", "papaia_studio_core", "checks", "prelude.js"),
      "utf8",
    );
    const literals = new Set([...prelude.matchAll(/(?:report|blocked|stub)\("([^"]+)"\)/gu)].map((m) => m[1]));
    const globals = /var GLOBALS = \[(.*?)\];/su.exec(prelude)?.[1] ?? "";
    for (const name of globals.matchAll(/"([^"]+)"/gu)) {
      literals.add(name[1]);
    }
    const directives = /var CSP_DIRECTIVES = \[(.*?)\];/su.exec(prelude)?.[1] ?? "";
    for (const name of directives.matchAll(/"([^"]+)"/gu)) {
      literals.add(`csp.${String(name[1])}`);
    }
    expect([...literals].sort()).toEqual([...BLOCKED_APIS].sort());
  });
});

describe("replay and rate limits", () => {
  it("never answers a request id twice", async () => {
    const s = make();
    const { port, inbox } = await hello(s);
    port.postMessage(request("r1", "data.view", { view: "v", params: {} }));
    await flush();
    port.postMessage(request("r1", "data.view", { view: "v", params: {} }));
    await flush();
    expect(inbox.filter((m) => (m as { type: string }).type === "response")).toHaveLength(1);
    expect(s.events).toEqual([{ kind: "replayed_id" }]);
  });

  it("forgets ids beyond the replay window", async () => {
    const s = make({ replayWindow: 2 });
    const { port, inbox } = await hello(s);
    for (const id of ["a", "b", "c", "a"]) {
      port.postMessage(request(id, "data.view", { view: "v", params: {} }));
      await flush();
    }
    expect(inbox.filter((m) => (m as { type: string }).type === "response")).toHaveLength(4);
  });

  it("rate limits bursts per frame and refills over time", async () => {
    const s = make({ rateLimit: { perSecond: 2, burst: 3 } });
    const { port, inbox } = await hello(s);
    for (let i = 0; i < 5; i += 1) {
      port.postMessage(request(`r${String(i)}`, "data.view", { view: "v", params: {} }));
    }
    await flush(50);
    const responses = inbox.filter((m) => (m as { type: string }).type === "response") as { ok: boolean; error?: { code: string } }[];
    expect(responses.filter((r) => r.ok)).toHaveLength(3);
    expect(responses.filter((r) => r.error?.code === "rate_limited")).toHaveLength(2);
    expect(s.events.filter((e) => e.kind === "request_rate")).toHaveLength(2);
    s.clock.t += 1000; // two new tokens
    port.postMessage(request("later", "data.view", { view: "v", params: {} }));
    await flush();
    expect(inbox.at(-1)).toMatchObject({ id: "later", ok: true });
  });
});

describe("external links (ADR-0010)", () => {
  it("evaluates links against the allowlist", () => {
    const policy = { allowHosts: ["docs.example.com", "*.supplier.example"] };
    expect(evaluateLink("https://docs.example.com/a?b=c#d", policy)).toEqual({
      decision: "allow",
      url: "https://docs.example.com/a?b=c#d",
      host: "docs.example.com",
    });
    expect(evaluateLink("https://shop.supplier.example/x", policy).decision).toBe("allow");
    expect(evaluateLink("https://supplier.example/x", policy).decision).toBe("block");
    expect(evaluateLink("https://docs.example.com.evil.example/", policy).decision).toBe("block");
    expect(evaluateLink("https://evil.example/?d=secret", policy)).toEqual({ decision: "block", host: "evil.example" });
    expect(evaluateLink("https://evil.example/secret/path?d=1", { ...policy, allowUnlisted: true })).toEqual({
      decision: "origin_only",
      url: "https://evil.example/",
      host: "evil.example",
    });
    for (const bad of ["http://docs.example.com/", "javascript:alert(1)", "https://u:p@docs.example.com/", "data:text/html,x", "not a url"]) {
      expect(evaluateLink(bad, policy).decision).toBe("block");
    }
    expect(evaluateLink(`https://docs.example.com/${"x".repeat(2100)}`, policy).decision).toBe("block");
  });

  it("validates allowlist entries", () => {
    expect(isHostPattern("docs.example.com")).toBe(true);
    expect(isHostPattern("*.example.com")).toBe(true);
    for (const bad of ["*", "*.com.", "https://x.example", "x.example/path", "ex ample.com", "*example.com"]) {
      expect(isHostPattern(bad)).toBe(false);
    }
  });

  async function openLink(policy: { allowHosts: string[]; allowUnlisted?: boolean }, url: string, userOpens: boolean): Promise<{ result: unknown; requests: LinkRequest[]; events: SecurityEvent[] }> {
    const requests: LinkRequest[] = [];
    const s = make({ linkPolicy: policy }, {
      openLink: (r) => {
        requests.push(r);
        return userOpens;
      },
    }, false);
    const client = createClient({ parent: parentFor(s.shell, s.appWindow), handshakeTimeoutMs: 2000 });
    try {
      const result = await client.ui.openLink(url, { reason: "Supplier portal" });
      return { result, requests, events: s.events };
    } finally {
      client.close();
    }
  }

  it("opens allowlisted links only after the shell confirmed, and logs the host", async () => {
    const { result, requests, events } = await openLink({ allowHosts: ["docs.example.com"] }, "https://docs.example.com/manual?p=2", true);
    expect(result).toBe(true);
    expect(requests).toEqual([
      {
        decision: { decision: "allow", url: "https://docs.example.com/manual?p=2", host: "docs.example.com" },
        requested: "https://docs.example.com/manual?p=2",
        reason: "Supplier portal",
      },
    ]);
    expect(events).toEqual([{ kind: "link_opened", method: "ui.openLink", host: "docs.example.com" }]);
  });

  it("refuses unlisted hosts even when the shell host would open them", async () => {
    const { result, events } = await openLink({ allowHosts: [] }, "https://exfil.example/?d=secret", true);
    expect(result).toBe(false);
    expect(events).toEqual([{ kind: "link_blocked", method: "ui.openLink", host: "exfil.example" }]);
  });

  it("reports false when the user declines", async () => {
    const { result, events } = await openLink({ allowHosts: ["docs.example.com"] }, "https://docs.example.com/", false);
    expect(result).toBe(false);
    expect(events).toEqual([]);
  });

  it("fails with unsupported when the shell offers no link service", async () => {
    const s = make({}, {}, false);
    const client = createClient({ parent: parentFor(s.shell, s.appWindow), handshakeTimeoutMs: 2000 });
    await expect(client.ui.openLink("https://docs.example.com/")).rejects.toMatchObject({ code: "unsupported" });
    client.close();
  });
});

describe("client side of the prelude", () => {
  afterEach(() => {
    delete (globalThis as { papaiaStudioPlatform?: unknown }).papaiaStudioPlatform;
  });

  it("adopts the prelude's channel and replays early shell messages", async () => {
    const s = make({}, {}, false);
    const channel = new MessageChannel();
    s.ports.push(channel.port1, channel.port2);
    const take = vi.fn((onMessage: (data: unknown) => void) => {
      // Like the prelude: it owns the port listener and forwards to the SDK; one
      // event arrived before the SDK attached and is replayed first.
      onMessage({ ns: "papaia-studio", type: "event", event: "navigate", data: "/early" });
      channel.port1.addEventListener("message", (event) => {
        onMessage(event.data);
      });
      channel.port1.start();
      return Promise.resolve({ port: channel.port1, protocol: 1 });
    });
    (globalThis as { papaiaStudioPlatform?: unknown }).papaiaStudioPlatform = Object.freeze({
      shellOrigin: "https://tools.example.com",
      nonce: NONCE,
      bundle: BUNDLE,
      takeConnection: take,
    });
    const navigations: unknown[] = [];
    const client = createClient({ handshakeTimeoutMs: 2000 });
    client.on("navigate", (d) => navigations.push(d));
    // Wire the shell end of the channel to the bridge as the prelude would have.
    await s.shell.deliver({ data: HELLO, source: s.appWindow, ports: [channel.port2] });
    await flush();
    await expect(client.user.me()).resolves.toBeDefined();
    expect(take).toHaveBeenCalledTimes(1);
    expect(navigations).toEqual(["/early"]);
    client.close();
  });

  it("posts its own hello to the shell origin, never to '*', when the prelude names it", async () => {
    (globalThis as { papaiaStudioPlatform?: unknown }).papaiaStudioPlatform = Object.freeze({ shellOrigin: "https://tools.example.com", nonce: NONCE, bundle: "" });
    const targets: string[] = [];
    const hellos: unknown[] = [];
    const client = createClient({
      usePrelude: false,
      parent: {
        postMessage(message: unknown, targetOrigin: string) {
          targets.push(targetOrigin);
          hellos.push(message);
        },
      },
      handshakeTimeoutMs: 50,
    });
    await expect(client.user.me()).rejects.toBeDefined();
    expect(new Set(targets)).toEqual(new Set(["https://tools.example.com"]));
    expect(hellos[0]).toMatchObject({ type: "hello", nonce: NONCE });
    client.close();
  });
});

describe("frame self-navigation", () => {
  it("reports a second document load after the handshake and closes the channel", async () => {
    const frame = new EventTarget();
    const appWindow = {};
    const s = make({
      iframe: Object.assign(frame, { contentWindow: appWindow }),
    });
    s.appWindow = appWindow;
    const { port, inbox } = await hello(s);
    expect(inbox).toEqual([WELCOME]);
    frame.dispatchEvent(new Event("load"));
    expect(s.events).toEqual([]);
    expect(s.bridge.connected).toBe(true);
    frame.dispatchEvent(new Event("load"));
    expect(s.events).toEqual([{ kind: "frame_navigation" }]);
    expect(s.bridge.connected).toBe(false);
    // The navigated document cannot get a new channel either.
    const again = await hello(s);
    expect(again.inbox).toEqual([]);
    port.postMessage(request("r1", "app.info", {}));
    await flush();
    expect(inbox).toEqual([WELCOME]);
  });

  it("treats the prelude's navigation report as a self-navigation", async () => {
    const s = make();
    const { inbox } = await hello(s);
    expect(inbox).toEqual([WELCOME]);
    const report = { ns: "papaia-studio", type: "report", kind: "blocked_api", api: "navigation", nonce: NONCE };
    await s.shell.deliver({ data: report, source: s.appWindow });
    await s.shell.deliver({ data: report, source: s.appWindow });
    expect(s.events).toEqual([{ kind: "frame_navigation" }]);
    expect(s.bridge.connected).toBe(false);
  });

  it("accepts a navigation report whose source window is already gone, but only with the nonce", async () => {
    const s = make();
    await hello(s);
    const report = { ns: "papaia-studio", type: "report", kind: "blocked_api", api: "navigation" };
    await s.shell.deliver({ data: { ...report, nonce: "wrong-nonce-wrong-nonce" }, source: null });
    expect(s.bridge.connected).toBe(true);
    expect(s.events).toEqual([{ kind: "foreign_source" }]);
    await s.shell.deliver({ data: { ...report, nonce: NONCE }, source: null });
    expect(s.bridge.connected).toBe(false);
    expect(s.events).toEqual([{ kind: "foreign_source" }, { kind: "frame_navigation" }]);
  });

  it("ignores loads before the handshake", async () => {
    const frame = new EventTarget();
    const appWindow = {};
    const s = make({ iframe: Object.assign(frame, { contentWindow: appWindow }) });
    s.appWindow = appWindow;
    frame.dispatchEvent(new Event("load"));
    frame.dispatchEvent(new Event("load"));
    const { inbox } = await hello(s);
    expect(inbox).toEqual([WELCOME]);
    expect(s.events).toEqual([]);
  });
});
