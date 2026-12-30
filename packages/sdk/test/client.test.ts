import { afterEach, describe, expect, it, vi } from "vitest";

import type { BridgeTransport, GatewayCall, RpcResponse } from "../src/bridge/index.js";
import {
  BridgeError,
  KilledError,
  QuotaError,
  RateLimitedError,
  ScopeMissingError,
  ValidationError,
  createClient,
  type ChatDelta,
} from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { FakeWindow, flush, harness, parentFor, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

describe("handshake", () => {
  it("connects lazily and maps user.me to camelCase", async () => {
    h = harness({ fixtures: { user: { display_name: "Ada Lovelace", locale: "de-DE" } } });
    expect(h.bridge.connected).toBe(false);
    await expect(h.client.user.me()).resolves.toEqual({ displayName: "Ada Lovelace", locale: "de-DE" });
    expect(h.bridge.connected).toBe(true);
  });

  it("fails with not_embedded when the document is not framed", async () => {
    // happy-dom's window is a top-level window: parent === window.
    const client = createClient();
    const error = await client.user.me().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(BridgeError);
    expect((error as BridgeError).code).toBe("not_embedded");
  });

  it("times out when no bridge answers", async () => {
    const shell = new FakeWindow(); // nobody listens
    const client = createClient({ parent: parentFor(shell, {}), handshakeTimeoutMs: 60 });
    const error = await client.app.info().catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("timeout");
  });

  it("retries the hello when the bridge starts late and adopts the accepted port", async () => {
    const shell = new FakeWindow();
    const appWindow = {};
    const client = createClient({ parent: parentFor(shell, appWindow), handshakeTimeoutMs: 3000 });
    const pending = client.user.me();
    await flush(50); // first hello is lost: no bridge yet
    const { createBridge } = await import("../src/bridge/index.js");
    const bridge = createBridge({
      iframe: { contentWindow: appWindow },
      appContext: { appId: "a", appSlug: "s", version: "v" },
      transport: createMockTransport(),
      window: shell,
    });
    await expect(pending).resolves.toEqual({ displayName: "Demo User", locale: "en" });
    client.close();
    bridge.dispose();
  });
});

describe("typed API", () => {
  it("forwards data.call and data.view with their arguments", async () => {
    h = harness({
      fixtures: {
        data: { "erp/get_order": { cases: [{ match: { id: 7 }, result: { id: 7, total: 12.5 } }] } },
        views: { "open-orders": { result: [{ id: 1 }] } },
      },
    });
    await expect(h.client.data.call("erp", "get_order", { id: 7 })).resolves.toEqual({ id: 7, total: 12.5 });
    await expect(h.client.data.view("open-orders", { region: "south" })).resolves.toEqual([{ id: 1 }]);
    expect(h.transport.calls.map((c) => c.method)).toEqual(["data.call", "data.view"]);
    expect(h.transport.calls[1]?.params).toEqual({ view: "open-orders", params: { region: "south" } });
  });

  it("runs store CRUD with filters, ordering and paging", async () => {
    h = harness({ fixtures: { store: { requests: [] } } });
    const { ids } = await h.client.store.insert("requests", [
      { title: "Chairs", amount: 300, status: "open" },
      { title: "Desk", amount: 900, status: "open" },
      { title: "Lamp", amount: 40, status: "done" },
    ]);
    expect(ids).toHaveLength(3);

    const page1 = await h.client.store.query("requests", {
      where: { status: "open" },
      orderBy: [{ column: "amount", direction: "desc" }],
      limit: 1,
    });
    expect(page1.rows.map((r) => r["title"])).toEqual(["Desk"]);
    expect(page1.nextPageToken).not.toBeNull();
    const page2 = await h.client.store.query("requests", {
      where: { status: "open" },
      orderBy: [{ column: "amount", direction: "desc" }],
      limit: 1,
      ...(page1.nextPageToken === null ? {} : { pageToken: page1.nextPageToken }),
    });
    expect(page2.rows.map((r) => r["title"])).toEqual(["Chairs"]);
    expect(page2.nextPageToken).toBeNull();

    await expect(h.client.store.update("requests", { amount: { gte: 300 } }, { status: "approved" })).resolves.toEqual({ count: 2 });
    await expect(h.client.store.delete("requests", { status: "done" })).resolves.toEqual({ count: 1 });
    expect(h.transport.table("requests").map((r) => r["status"])).toEqual(["approved", "approved"]);
  });

  it("refuses unfiltered update and delete", async () => {
    h = harness({ fixtures: { store: { requests: [{ id: "1" }] } } });
    await expect(h.client.store.update("requests", {}, { a: 1 })).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.store.delete("requests", {})).rejects.toBeInstanceOf(ValidationError);
    expect(h.transport.calls).toHaveLength(0);
  });

  it("maps llm.chat results", async () => {
    h = harness();
    const result = await h.client.llm.chat({
      model: "default",
      messages: [{ role: "user", content: "Summarise" }],
      temperature: 0.2,
      maxTokens: 100,
    });
    expect(result.message).toEqual({ role: "assistant", content: "Mock reply to: Summarise" });
    expect(result.finishReason).toBe("stop");
    expect(h.transport.calls[0]?.params["opts"]).toEqual({ temperature: 0.2, max_tokens: 100 });
  });

  it("streams llm output as an async iterator", async () => {
    h = harness();
    const stream = h.client.llm.stream({ model: "default", messages: [{ role: "user", content: "one two three" }] });
    const deltas: ChatDelta[] = [];
    for await (const d of stream) {
      deltas.push(d);
    }
    const final = await stream.final();
    expect(deltas.map((d) => d.delta).join("")).toBe(final.message.content);
    expect(deltas.length).toBeGreaterThan(1);
  });

  it("falls back to one chunk when the transport cannot stream", async () => {
    const mock = createMockTransport();
    const transport: BridgeTransport = { call: (c, s) => mock.call(c, s) };
    h = harness({ transport: Object.assign(transport, { calls: mock.calls, table: (name: string) => mock.table(name) }) });
    const stream = h.client.llm.stream({ model: "default", messages: [{ role: "user", content: "hi" }] });
    const deltas: string[] = [];
    for await (const d of stream) {
      deltas.push(d.delta);
    }
    expect(deltas).toEqual(["Mock reply to: hi"]);
  });

  it("cancels a stream when the consumer breaks early", async () => {
    let seenSignal: AbortSignal | undefined;
    const transport = {
      calls: [],
      table: () => [],
      call: () => Promise.reject(new Error("unused")),
      async stream(_c: GatewayCall, signal: AbortSignal, onChunk: (d: unknown) => void) {
        seenSignal = signal;
        onChunk({ delta: "first " });
        await new Promise((_, reject) => {
          signal.addEventListener("abort", () => {
            reject(new Error("aborted"));
          });
        });
        return { ok: true as const, result: null };
      },
    };
    h = harness({ transport });
    const stream = h.client.llm.stream({ model: "default", messages: [{ role: "user", content: "x" }] });
    for await (const d of stream) {
      expect(d.delta).toBe("first ");
      break;
    }
    await expect(stream.final()).rejects.toMatchObject({ code: "cancelled" });
    await flush();
    expect(seenSignal?.aborted).toBe(true);
  });

  it("delivers exports through the host and hides the download URL", async () => {
    const download = vi.fn();
    h = harness({ host: { download } });
    const result = await h.client.export.create({
      format: "csv",
      rows: [{ name: "=cmd()", amount: 3 }],
      filename: "report",
    });
    expect(result).toEqual({ filename: "report.csv", format: "csv", size: expect.any(Number) as number });
    expect(result).not.toHaveProperty("download_url");
    expect(download).toHaveBeenCalledOnce();
    const file = download.mock.calls[0]?.[0] as { url: string };
    expect(decodeURIComponent(file.url)).toContain("'=cmd()");
  });

  it("sends the layout of an import file with the export (ADR-0114)", async () => {
    h = harness({ host: { download: vi.fn() } });
    const csv = { delimiter: ";", decimal: ",", date_format: "dd.mm.yyyy", encoding: "cp1252", headers: ["Beleg"], types: { c1: "text" } } as const;
    await h.client.export.create({ format: "csv", rows: [{ c1: "LS-1" }], columns: ["c1"], csv });
    expect(JSON.stringify(h.transport.calls)).toContain('"encoding":"cp1252"');
  });

  it("returns unsupported for exports when the shell cannot deliver files", async () => {
    h = harness();
    await expect(h.client.export.create({ format: "csv", rows: [] })).rejects.toMatchObject({ code: "unsupported" });
    expect(h.transport.calls).toHaveLength(0);
  });

  it("maps app.info", async () => {
    h = harness({ fixtures: { app: { slug: "x", name: "X", version: "3", status: "reviewed" } } });
    await expect(h.client.app.info()).resolves.toEqual({ slug: "x", name: "X", version: "3", status: "reviewed" });
  });
});

describe("ui", () => {
  it("routes ui calls to the host", async () => {
    const host = { copy: vi.fn(), notify: vi.fn(), setTitle: vi.fn(), navigate: vi.fn() };
    h = harness({ host });
    await h.client.ui.copy("hello\nworld");
    await h.client.ui.notify("Saved");
    await h.client.ui.notify({ message: "Careful", level: "warning" });
    await h.client.ui.setTitle("  Orders  ");
    await h.client.ui.navigate("/orders/17?tab=items#top");
    expect(host.copy).toHaveBeenCalledWith("hello\nworld");
    expect(host.notify).toHaveBeenNthCalledWith(1, { message: "Saved", level: "info" });
    expect(host.notify).toHaveBeenNthCalledWith(2, { message: "Careful", level: "warning" });
    expect(host.setTitle).toHaveBeenCalledWith("Orders");
    expect(host.navigate).toHaveBeenCalledWith("/orders/17?tab=items#top");
    expect(h.transport.calls).toHaveLength(0);
  });

  it.each(["https://evil.example/", "//evil.example", "orders", "/a/../../admin", "/%2e%2e/x", "/a\\b", "/%0aheader"])(
    "rejects navigate(%j)",
    async (path) => {
      const navigate = vi.fn();
      h = harness({ host: { navigate } });
      await expect(h.client.ui.navigate(path)).rejects.toBeInstanceOf(ValidationError);
      expect(navigate).not.toHaveBeenCalled();
      h.close();
      h = undefined;
    },
  );

  it("reports unsupported when the host lacks a handler", async () => {
    h = harness();
    await expect(h.client.ui.copy("x")).rejects.toMatchObject({ code: "unsupported" });
  });
});

describe("errors", () => {
  it("maps policy denials to typed errors", async () => {
    h = harness({
      fixtures: {
        scopes: ["view:allowed"],
        views: { allowed: { result: 1 }, quota: { error: { code: "quota_exceeded", message_key: "error.quota" } } },
      },
    });
    await expect(h.client.data.view("allowed")).resolves.toBe(1);
    const denied = await h.client.data.view("secret").catch((e: unknown) => e);
    expect(denied).toBeInstanceOf(ScopeMissingError);
    expect((denied as ScopeMissingError).code).toBe("undeclared");
  });

  it("maps quota errors", async () => {
    h = harness({ fixtures: { views: { q: { error: { code: "quota_exceeded", message_key: "error.quota" } } } } });
    await expect(h.client.data.view("q")).rejects.toBeInstanceOf(QuotaError);
  });

  it("raises KilledError, emits the killed event and notifies the host once", async () => {
    const onKilled = vi.fn();
    h = harness({ host: { onKilled }, fixtures: { views: { v: { error: { code: "killed", message_key: "error.killed" } } } } });
    const events: unknown[] = [];
    h.client.on("killed", (d) => events.push(d));
    await expect(h.client.data.view("v")).rejects.toBeInstanceOf(KilledError);
    await expect(h.client.data.view("v")).rejects.toBeInstanceOf(KilledError);
    await flush();
    expect(onKilled).toHaveBeenCalledOnce();
    expect(events).toEqual([null]);
  });

  it("exposes retryAfter and does not retry by default", async () => {
    h = harness({ fixtures: { views: { v: { error: { code: "rate_limited", message_key: "error.rate", retry_after: 0 } } } } });
    const error = await h.client.data.view("v").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(RateLimitedError);
    expect((error as RateLimitedError).retryAfter).toBe(0);
    expect(h.transport.calls).toHaveLength(1);
  });

  it("retries rate-limited calls when configured", async () => {
    let attempts = 0;
    const transport = {
      calls: [],
      table: () => [],
      call(): Promise<RpcResponse> {
        attempts += 1;
        return Promise.resolve(
          attempts < 3
            ? { ok: false, error: { code: "rate_limited", message_key: "error.rate", retry_after: 0.01 } }
            : { ok: true, result: "ok" },
        );
      },
    };
    h = harness({ transport, client: { retry: { maxRetries: 2, maxDelayMs: 50 } } });
    await expect(h.client.data.call("c", "t")).resolves.toBe("ok");
    expect(attempts).toBe(3);
  });

  it("does not retry when the requested wait exceeds maxDelayMs", async () => {
    let attempts = 0;
    const transport = {
      calls: [],
      table: () => [],
      call(): Promise<RpcResponse> {
        attempts += 1;
        return Promise.resolve({ ok: false, error: { code: "rate_limited", message_key: "error.rate", retry_after: 60 } });
      },
    };
    h = harness({ transport, client: { retry: { maxRetries: 5, maxDelayMs: 1000 } } });
    await expect(h.client.data.call("c", "t")).rejects.toMatchObject({ retryAfter: 60 });
    expect(attempts).toBe(1);
  });

  it("times out, sends cancel and aborts the upstream call", async () => {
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
    h = harness({ transport });
    const error = await h.client.user.me({ timeoutMs: 30 }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(BridgeError);
    expect((error as BridgeError).code).toBe("timeout");
    await flush();
    expect(upstream?.aborted).toBe(true);
  });

  it("supports AbortSignal cancellation", async () => {
    h = harness({ fixtures: { latencyMs: 200 } });
    const controller = new AbortController();
    const pending = h.client.user.me({ signal: controller.signal });
    setTimeout(() => {
      controller.abort();
    }, 20);
    await expect(pending).rejects.toMatchObject({ code: "cancelled" });
    const pre = new AbortController();
    pre.abort();
    await expect(h.client.user.me({ signal: pre.signal })).rejects.toMatchObject({ code: "cancelled" });
  });

  it("rejects params that cannot be cloned", async () => {
    h = harness();
    await expect(h.client.data.call("c", "t", { f: (() => 1) as never })).rejects.toBeInstanceOf(ValidationError);
  });

  it("rejects in-flight calls on close", async () => {
    h = harness({ fixtures: { latencyMs: 500 } });
    await h.client.app.info({ timeoutMs: 2000 }).catch(() => undefined);
    const pending = h.client.user.me();
    await flush();
    h.client.close();
    await expect(pending).rejects.toMatchObject({ code: "cancelled" });
  });
});

describe("events", () => {
  it("delivers shell navigate events to subscribers and supports unsubscribe", async () => {
    h = harness();
    const seen: unknown[] = [];
    const off = h.client.on("navigate", (d) => seen.push(d));
    await h.client.user.me();
    h.bridge.emit("navigate", "/orders");
    await flush();
    off();
    h.bridge.emit("navigate", "/ignored");
    await flush();
    expect(seen).toEqual(["/orders"]);
  });
});
