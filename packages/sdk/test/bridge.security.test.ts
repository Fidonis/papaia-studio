/**
 * Security tests for the shell-side bridge. Each test drives the bridge with
 * hand-crafted messages, the way a hostile app (or a hostile third window) would.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  buildRpcBody,
  createBridge,
  isInnerPath,
  type Bridge,
  type GatewayCall,
  type SecurityEvent,
} from "../src/bridge/index.js";
import { createMockTransport, type MockTransport } from "../src/mock/index.js";
import { APP_CONTEXT, FakeWindow, collect, flush } from "./helpers.js";

const HELLO = { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test" };

interface Setup {
  shell: FakeWindow;
  appWindow: object;
  bridge: Bridge;
  transport: MockTransport;
  events: SecurityEvent[];
  ports: MessagePort[];
}

let setup: Setup | undefined;

afterEach(() => {
  setup?.bridge.dispose();
  setup?.ports.forEach((p) => {
    p.close();
  });
  setup = undefined;
});

function make(options: Partial<Parameters<typeof createBridge>[0]> = {}): Setup {
  const shell = new FakeWindow();
  const appWindow = {};
  const transport = createMockTransport({ views: { v: { result: "data" } } });
  const events: SecurityEvent[] = [];
  const bridge = createBridge({
    iframe: { contentWindow: appWindow },
    appContext: APP_CONTEXT,
    transport,
    window: shell,
    host: { onSecurityEvent: (e) => events.push(e), download: vi.fn(), copy: vi.fn() },
    ...options,
  });
  setup = { shell, appWindow, bridge, transport, events, ports: [] };
  return setup;
}

/** Performs a handshake and returns the app's end of the port plus received messages. */
async function connect(s: Setup, source: unknown = s.appWindow, origin = "null"): Promise<{ port: MessagePort; inbox: unknown[] }> {
  const channel = new MessageChannel();
  s.ports.push(channel.port1, channel.port2);
  const inbox = collect(channel.port1);
  await s.shell.deliver({ data: HELLO, source, origin, ports: [channel.port2] });
  await flush();
  return { port: channel.port1, inbox };
}

function request(id: string, method: string, params: Record<string, unknown>, extra: Record<string, unknown> = {}): unknown {
  return { ns: "papaia-studio", type: "request", id, method, params, ...extra };
}

describe("handshake security", () => {
  it("ignores messages from a source other than the iframe", async () => {
    const s = make();
    const { inbox } = await connect(s, {});
    expect(inbox).toEqual([]);
    expect(s.bridge.connected).toBe(false);
    expect(s.events).toEqual([{ kind: "foreign_source" }]);
    // The real app can still connect afterwards.
    const real = await connect(s);
    expect(real.inbox).toEqual([{ ns: "papaia-studio", type: "welcome", protocol: 1 }]);
  });

  it("ignores messages with a null source", async () => {
    const s = make({ iframe: { contentWindow: null } });
    const { inbox } = await connect(s, null);
    expect(inbox).toEqual([]);
  });

  it("rejects a handshake from a non-opaque origin (sandbox dropped)", async () => {
    const s = make();
    const { inbox } = await connect(s, s.appWindow, "https://usercontent.example-apps.com");
    expect(inbox).toEqual([]);
    expect(s.bridge.connected).toBe(false);
    expect(s.events).toEqual([{ kind: "foreign_origin" }]);
  });

  it("accepts only the first handshake and keeps using its port", async () => {
    const s = make();
    const first = await connect(s);
    const second = await connect(s);
    expect(first.inbox).toHaveLength(1);
    expect(second.inbox).toEqual([]);
    expect(s.events).toContainEqual({ kind: "duplicate_handshake" });

    second.port.postMessage(request("x", "data.view", { view: "v", params: {} }));
    first.port.postMessage(request("y", "data.view", { view: "v", params: {} }));
    await flush();
    expect(second.inbox).toEqual([]);
    expect(first.inbox).toContainEqual({ ns: "papaia-studio", type: "response", id: "y", ok: true, result: "data" });
    expect(s.transport.calls).toHaveLength(1);
  });

  it("refuses a handshake without exactly one port", async () => {
    const s = make();
    await s.shell.deliver({ data: HELLO, source: s.appWindow, ports: [] });
    expect(s.bridge.connected).toBe(false);
    expect(s.events).toEqual([{ kind: "malformed_message" }]);
  });

  it("rejects an unsupported protocol version", async () => {
    const s = make();
    const channel = new MessageChannel();
    s.ports.push(channel.port1);
    const inbox = collect(channel.port1);
    await s.shell.deliver({ data: { ...HELLO, protocols: [99] }, source: s.appWindow, ports: [channel.port2] });
    await flush();
    expect(inbox).toEqual([{ ns: "papaia-studio", type: "reject", reason: "unsupported_protocol", protocols: [1] }]);
    expect(s.bridge.connected).toBe(false);
  });

  it("ignores unrelated window traffic silently", async () => {
    const s = make();
    await s.shell.deliver({ data: { hello: "from an extension" }, source: {} });
    await s.shell.deliver({ data: "string", source: s.appWindow });
    expect(s.events).toEqual([]);
  });
});

describe("request security", () => {
  it("never trusts app-supplied app identity", async () => {
    const s = make();
    const { port } = await connect(s);
    port.postMessage(
      request("1", "data.view", { view: "v", params: { app_id: "evil" }, app_id: "evil" }, { app_id: "evil", version: "666", app: { appId: "evil" } }),
    );
    await flush();
    const [call] = s.transport.calls;
    if (call === undefined) {
      throw new Error("expected one upstream call");
    }
    expect(call.app).toEqual(APP_CONTEXT);
    const body = JSON.parse(buildRpcBody(call)) as Record<string, unknown>;
    expect(body["app_id"]).toBe(APP_CONTEXT.appId);
    expect(body["app_slug"]).toBe(APP_CONTEXT.appSlug);
    expect(body["version"]).toBe(APP_CONTEXT.version);
  });

  it("is immune to later mutation of the caller's app context", async () => {
    const context: { appId: string; appSlug: string; version: string } = { ...APP_CONTEXT };
    const s = make({ appContext: context });
    context.appId = "changed";
    const { port } = await connect(s);
    port.postMessage(request("1", "user.me", {}));
    await flush();
    expect(s.transport.calls[0]?.app.appId).toBe(APP_CONTEXT.appId);
  });

  it("rejects unknown methods", async () => {
    const s = make();
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "admin.killswitch", {}));
    port.postMessage(request("2", "__proto__", {}));
    await flush();
    expect(inbox).toContainEqual(expect.objectContaining({ id: "1", ok: false, error: expect.objectContaining({ code: "method_not_allowed" }) as unknown }));
    expect(inbox).toContainEqual(expect.objectContaining({ id: "2", ok: false }));
    expect(s.transport.calls).toHaveLength(0);
    expect(s.events).toContainEqual({ kind: "method_not_allowed" });
  });

  it("enforces a narrower method allowlist", async () => {
    const s = make({ allowedMethods: ["user.me"] });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "ui.copy", { text: "x" }));
    await flush();
    expect(inbox).toContainEqual(expect.objectContaining({ id: "1", error: expect.objectContaining({ code: "method_not_allowed" }) as unknown }));
    expect(s.events).toContainEqual({ kind: "method_not_allowed", method: "ui.copy" });
  });

  it("rejects oversized payloads before they reach the gateway", async () => {
    const s = make({ maxPayloadBytes: 1024 });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "data.call", { connector: "c", tool: "t", args: { blob: "x".repeat(2048) } }));
    port.postMessage(request("2", "ui.copy", { text: "ü".repeat(600) })); // 1200 bytes in UTF-8
    await flush();
    expect(inbox).toContainEqual(expect.objectContaining({ id: "1", error: expect.objectContaining({ code: "payload_too_large" }) as unknown }));
    expect(inbox).toContainEqual(expect.objectContaining({ id: "2", error: expect.objectContaining({ code: "payload_too_large" }) as unknown }));
    expect(s.transport.calls).toHaveLength(0);
  });

  it("rejects non-JSON params that structured clone would let through", async () => {
    const s = make();
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "data.call", { connector: "c", tool: "t", args: { when: new Date() } }));
    port.postMessage(request("2", "data.call", { connector: "c", tool: "t", args: { m: new Map() } }));
    port.postMessage(request("3", "data.call", { connector: "c", tool: "t", args: { n: 10n } }));
    port.postMessage(request("4", "data.call", { connector: "c", tool: "t", args: { n: Number.NaN } }));
    await flush();
    for (const id of ["1", "2", "3", "4"]) {
      expect(inbox).toContainEqual(expect.objectContaining({ id, error: expect.objectContaining({ code: "invalid_params" }) as unknown }));
    }
    expect(s.transport.calls).toHaveLength(0);
  });

  it("rejects malformed identifiers and filters", async () => {
    const s = make();
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "data.call", { connector: "../etc", tool: "t", args: {} }));
    port.postMessage(request("2", "store.query", { table: "t", where: { "a; drop": 1 } }));
    port.postMessage(request("3", "store.query", { table: "t", where: { a: { regex: ".*" } } }));
    port.postMessage(request("4", "export.create", { format: "csv", rows: [], table: "t" }));
    port.postMessage(request("5", "export.create", { format: "exe", rows: [] }));
    port.postMessage(request("6", "export.create", { format: "csv", rows: [], filename: "../x.csv" }));
    port.postMessage(request("6a", "export.create", { format: "csv", rows: [], attach: "yes" }));
    // The offline marker and the idempotency key are the shell's to set (C2).
    port.postMessage(request("7", "store.insert", { table: "t", rows: [{ a: 1 }], idempotency_key: "0b5c7a7e-1d2f-4c3b-9a8e-7f6d5c4b3a21" }));
    port.postMessage(request("8", "store.insert", { table: "t", rows: [{ a: 1 }], offline: { entry_id: "x", queued_at: "y" } }));
    await flush();
    expect(inbox.filter((m) => (m as { ok?: boolean }).ok === false)).toHaveLength(9);
    expect(s.transport.calls).toHaveLength(0);
  });

  it("drops a request that reuses an in-flight id", async () => {
    const transport = createMockTransport({ views: { v: { result: 1 } }, latencyMs: 50 });
    const s = make({ transport });
    const { port, inbox } = await connect(s);
    port.postMessage(request("same", "data.view", { view: "v", params: {} }));
    port.postMessage(request("same", "data.view", { view: "v", params: {} }));
    await flush(120);
    expect(inbox.filter((m) => (m as { type: string }).type === "response")).toHaveLength(1);
    expect(transport.calls).toHaveLength(1);
    expect(s.events).toContainEqual({ kind: "duplicate_id" });
  });

  it("limits concurrent requests", async () => {
    const transport = createMockTransport({ latencyMs: 50 });
    const s = make({ transport, maxInFlight: 2 });
    const { port, inbox } = await connect(s);
    for (const id of ["1", "2", "3"]) {
      port.postMessage(request(id, "user.me", {}));
    }
    await flush(120);
    expect(inbox).toContainEqual(
      expect.objectContaining({ id: "3", error: expect.objectContaining({ code: "rate_limited", retry_after: 1 }) as unknown }),
    );
    expect(transport.calls).toHaveLength(2);
  });

  it("ignores malformed port messages", async () => {
    const s = make();
    const { port, inbox } = await connect(s);
    port.postMessage({ ns: "papaia-studio", type: "request", id: "x".repeat(100), method: "user.me", params: {} });
    port.postMessage({ ns: "papaia-studio", type: "request", id: "1", method: "user.me", params: [] });
    port.postMessage("garbage");
    await flush();
    expect(inbox).toHaveLength(1); // only the welcome
    expect(s.events.filter((e) => e.kind === "malformed_message")).toHaveLength(3);
  });

  it("stops answering after dispose and aborts upstream calls", async () => {
    let upstream: AbortSignal | undefined;
    const transport = {
      calls: [],
      table: () => [],
      call(_c: GatewayCall, signal: AbortSignal) {
        upstream = signal;
        return new Promise<never>((_, reject) => {
          signal.addEventListener("abort", () => {
            reject(new Error("aborted"));
          });
        });
      },
    };
    const s = make({ transport });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "user.me", {}));
    await flush();
    s.bridge.dispose();
    s.bridge.dispose();
    await flush();
    expect(upstream?.aborted).toBe(true);
    expect(inbox).toHaveLength(1);
    expect(s.bridge.connected).toBe(false);
  });

  it("answers with timeout when the upstream call exceeds the transport limit", async () => {
    const transport = {
      calls: [],
      table: () => [],
      call(_c: GatewayCall, signal: AbortSignal) {
        return new Promise<never>((_, reject) => {
          signal.addEventListener("abort", () => {
            reject(new Error("aborted"));
          });
        });
      },
    };
    const s = make({ transport, transportTimeoutMs: 20 });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "user.me", {}));
    await flush(80);
    expect(inbox).toContainEqual(expect.objectContaining({ id: "1", error: expect.objectContaining({ code: "timeout" }) as unknown }));
  });

  it("does not leak the export download URL to the app", async () => {
    const s = make();
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "export.create", { format: "csv", rows: [{ a: 1 }] }));
    await flush();
    const response = inbox.find((m) => (m as { id?: string }).id === "1") as { result: Record<string, unknown> };
    expect(Object.keys(response.result).sort()).toEqual(["filename", "format", "size"]);
  });

  it("returns only the export id for an attachable export and never the download URL", async () => {
    const download = vi.fn();
    const s = make({ host: { download } });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "export.create", { format: "csv", rows: [{ a: 1 }], attach: true }));
    await flush();
    const response = inbox.find((m) => (m as { id?: string }).id === "1") as { result: Record<string, unknown> };
    expect(Object.keys(response.result).sort()).toEqual(["export_id", "filename", "format", "size"]);
    expect(download).not.toHaveBeenCalled();
    expect(s.transport.calls[0]?.params).not.toHaveProperty("attach");
  });

  it("answers internal for host handler failures without leaking details", async () => {
    const s = make({ host: { copy: () => Promise.reject(new Error("clipboard secret detail")) } });
    const { port, inbox } = await connect(s);
    port.postMessage(request("1", "ui.copy", { text: "x" }));
    await flush();
    expect(inbox).toContainEqual({ ns: "papaia-studio", type: "response", id: "1", ok: false, error: { code: "internal", message_key: "error.internal" } });
  });
});

describe("isInnerPath", () => {
  it.each([
    ["/", true],
    ["/orders/17", true],
    ["/orders?tab=a&b=c#x", true],
    ["/caf%C3%A9", true],
    ["", false],
    ["orders", false],
    ["//evil.example", false],
    ["/%2F%2Fevil", false], // decodes to a protocol-relative "//" prefix
    ["/a/./b", false],
    ["/a/%2e%2e/b", false],
    ["/%5Cevil", false],
    ["/%E0%A4%A", false],
    ["/a b", false],
    ["/" + "a".repeat(3000), false],
  ])("isInnerPath(%j) === %s", (path, expected) => {
    expect(isInnerPath(path)).toBe(expected);
  });
});
