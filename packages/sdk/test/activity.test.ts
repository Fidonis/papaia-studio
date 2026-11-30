/**
 * Activity signal for the shell's idle timer (kiosk sessions, UI-02): input
 * inside the sandboxed frame never reaches the shell document, so the app side
 * reports that input happened and the bridge tells its host. The signal never
 * reaches the gateway, uses no request token and carries no data.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { createBridge, type Bridge, type SecurityEvent } from "../src/bridge/index.js";
import { createMockTransport, type MockTransport } from "../src/mock/index.js";
import { ACTIVITY_INTERVAL_MS, parseAppPortMessage } from "../src/protocol.js";
import { APP_CONTEXT, FakeWindow, collect, flush, harness, type Harness } from "./helpers.js";

const HELLO = { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test" };

let cleanup: (() => void) | undefined;

afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

interface Setup {
  bridge: Bridge;
  transport: MockTransport;
  events: SecurityEvent[];
  onActivity: ReturnType<typeof vi.fn>;
  port: MessagePort;
  inbox: unknown[];
  clock: { now: number };
}

async function connected(options: { rate?: { perSecond: number; burst: number } } = {}): Promise<Setup> {
  const shell = new FakeWindow();
  const appWindow = {};
  const transport = createMockTransport({ views: { v: { result: "data" } } });
  const events: SecurityEvent[] = [];
  const onActivity = vi.fn();
  const clock = { now: 1_000_000 };
  const bridge = createBridge({
    iframe: { contentWindow: appWindow },
    appContext: APP_CONTEXT,
    transport,
    window: shell,
    host: { onSecurityEvent: (e) => events.push(e), onActivity },
    now: () => clock.now,
    ...(options.rate === undefined ? {} : { rateLimit: options.rate }),
  });
  const channel = new MessageChannel();
  const inbox = collect(channel.port1);
  await shell.deliver({ data: HELLO, source: appWindow, origin: "null", ports: [channel.port2] });
  await flush();
  cleanup = () => {
    bridge.dispose();
    channel.port1.close();
    channel.port2.close();
  };
  return { bridge, transport, events, onActivity, port: channel.port1, inbox, clock };
}

describe("activity messages on the wire", () => {
  it("parses a bare activity message and drops every other field", () => {
    expect(parseAppPortMessage({ ns: "papaia-studio", type: "activity", detail: "key a", id: "r1" })).toEqual({
      ns: "papaia-studio",
      type: "activity",
    });
    expect(parseAppPortMessage({ ns: "other", type: "activity" })).toBeUndefined();
  });
});

describe("bridge activity", () => {
  it("calls onActivity for an activity signal, never the gateway, and answers nothing", async () => {
    const s = await connected();
    s.port.postMessage({ ns: "papaia-studio", type: "activity" });
    await flush();
    expect(s.onActivity).toHaveBeenCalledTimes(1);
    expect(s.transport.calls).toHaveLength(0);
    expect(s.inbox).toHaveLength(1); // only the welcome
    expect(s.events).toEqual([]);
  });

  it("throttles onActivity to once per second", async () => {
    const s = await connected();
    for (let i = 0; i < 10; i += 1) {
      s.port.postMessage({ ns: "papaia-studio", type: "activity" });
    }
    await flush();
    expect(s.onActivity).toHaveBeenCalledTimes(1);
    s.clock.now += 1000;
    s.port.postMessage({ ns: "papaia-studio", type: "activity" });
    await flush();
    expect(s.onActivity).toHaveBeenCalledTimes(2);
  });

  it("counts every valid request as activity", async () => {
    const s = await connected();
    s.port.postMessage({ ns: "papaia-studio", type: "request", id: "r1", method: "user.me", params: {} });
    await flush();
    expect(s.onActivity).toHaveBeenCalledTimes(1);
    expect(s.transport.calls).toHaveLength(1);
  });

  it("does not count malformed messages", async () => {
    const s = await connected();
    s.port.postMessage("garbage");
    s.port.postMessage({ ns: "papaia-studio", type: "activity!" });
    await flush();
    expect(s.onActivity).not.toHaveBeenCalled();
    expect(s.events.filter((e) => e.kind === "malformed_message")).toHaveLength(2);
  });

  it("uses no request token: a flood of activity does not rate-limit real calls", async () => {
    const s = await connected({ rate: { perSecond: 1, burst: 1 } });
    for (let i = 0; i < 50; i += 1) {
      s.port.postMessage({ ns: "papaia-studio", type: "activity" });
    }
    s.port.postMessage({ ns: "papaia-studio", type: "request", id: "r1", method: "user.me", params: {} });
    await flush();
    expect(s.transport.calls).toHaveLength(1);
    expect(s.events.filter((e) => e.kind === "request_rate")).toHaveLength(0);
  });

  it("keeps working when the host's onActivity throws", async () => {
    const s = await connected();
    s.onActivity.mockImplementation(() => {
      throw new Error("host broke");
    });
    s.port.postMessage({ ns: "papaia-studio", type: "activity" });
    s.port.postMessage({ ns: "papaia-studio", type: "request", id: "r1", method: "user.me", params: {} });
    await flush();
    expect(s.inbox.some((m) => (m as { type?: string }).type === "response")).toBe(true);
  });
});

describe("client activity signal", () => {
  let h: Harness | undefined;
  afterEach(() => {
    h?.close();
    h = undefined;
  });

  /** An event target the test fires input events on. */
  function inputTarget(): { target: EventTarget; fire: (type: string) => void } {
    const target = new EventTarget();
    return {
      target,
      fire: (type) => {
        target.dispatchEvent(new Event(type));
      },
    };
  }

  it("reports input in the frame, throttled, after the handshake", async () => {
    const onActivity = vi.fn();
    const input = inputTarget();
    const clock = { now: 5_000_000 };
    h = harness({ host: { onActivity }, client: { activityTarget: input.target, now: () => clock.now } });
    await h.client.user.me().catch(() => undefined);
    // Past the bridge's own one-second throttle, so only the client's shows.
    await flush(1100);
    onActivity.mockClear();
    input.fire("pointerdown");
    input.fire("keydown");
    input.fire("touchstart");
    await flush();
    expect(onActivity).toHaveBeenCalledTimes(1);
    const before = h.transport.calls.length;
    await flush(1100);
    input.fire("wheel");
    await flush();
    expect(onActivity).toHaveBeenCalledTimes(1); // throttled on the app side
    clock.now += ACTIVITY_INTERVAL_MS;
    input.fire("wheel");
    await flush();
    expect(onActivity).toHaveBeenCalledTimes(2);
    expect(h.transport.calls).toHaveLength(before); // never reaches the gateway
  });

  it("can be switched off", async () => {
    const onActivity = vi.fn();
    h = harness({ host: { onActivity }, client: { activityTarget: null } });
    await h.client.user.me().catch(() => undefined);
    await flush(1100);
    onActivity.mockClear();
    window.dispatchEvent(new Event("pointerdown"));
    await flush();
    expect(onActivity).not.toHaveBeenCalled();
  });
});
