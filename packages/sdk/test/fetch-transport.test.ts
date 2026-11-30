import { describe, expect, it, vi } from "vitest";

import { CSRF_HEADER, createFetchTransport, parseRetryAfter, type GatewayCall } from "../src/bridge/index.js";
import { APP_CONTEXT } from "./helpers.js";

const CALL: GatewayCall = { id: "r1", method: "user.me", params: {}, app: APP_CONTEXT };

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

describe("createFetchTransport", () => {
  it("posts the call with CSRF header, same-origin credentials and no redirects", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(json({ ok: true, result: { display_name: "A", locale: "en" } }));
    let token = "t1";
    const transport = createFetchTransport({ csrfToken: () => token, fetch: fetchMock });
    await expect(transport.call(CALL, new AbortController().signal)).resolves.toEqual({
      ok: true,
      result: { display_name: "A", locale: "en" },
    });
    token = "t2";
    await transport.call(CALL, new AbortController().signal);

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/gw/v1/rpc");
    expect(init?.method).toBe("POST");
    expect(init?.credentials).toBe("same-origin");
    expect(init?.redirect).toBe("error");
    expect((init?.headers as Record<string, string>)[CSRF_HEADER]).toBe("t1");
    expect((fetchMock.mock.calls[1]?.[1]?.headers as Record<string, string>)[CSRF_HEADER]).toBe("t2");
    expect(JSON.parse(init?.body as string)).toEqual({
      v: 1,
      id: "r1",
      app_id: "app-123",
      app_slug: "purchase-requests",
      version: "rel-7",
      method: "user.me",
      params: {},
    });
  });

  it("sends the frame token beside params and never falls back without one", async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(json({ ok: true, result: {} }));
    const frame = vi.fn(() => Promise.resolve("frame-token"));
    const transport = createFetchTransport({ csrfToken: "t", fetch: fetchMock, frame });
    await transport.call({ ...CALL, params: { frame: "app-chosen" } }, new AbortController().signal);
    const body = JSON.parse(fetchMock.mock.calls[0]?.[1]?.body as string) as Record<string, unknown>;
    expect(body["frame"]).toBe("frame-token");
    expect(body["params"]).toEqual({ frame: "app-chosen" });

    // A frame that could not be created blocks every call: no frame-less fallback.
    const failing = createFetchTransport({ csrfToken: "t", fetch: fetchMock, frame: () => Promise.reject(new Error("killed")) });
    const answer = await failing.call(CALL, new AbortController().signal);
    expect(answer).toMatchObject({ ok: false, error: { code: "unavailable" } });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("passes error envelopes through", async () => {
    const error = { code: "user_forbidden", message_key: "error.user_forbidden" };
    const transport = createFetchTransport({ csrfToken: "t", fetch: () => Promise.resolve(json({ ok: false, error }, 403)) });
    await expect(transport.call(CALL, new AbortController().signal)).resolves.toEqual({ ok: false, error });
  });

  it("maps HTTP status codes without an envelope", async () => {
    const cases: [Response, string, number | undefined][] = [
      [new Response("", { status: 401 }), "session_expired", undefined],
      [new Response("", { status: 403 }), "csrf_failed", undefined],
      [new Response("", { status: 413 }), "payload_too_large", undefined],
      [new Response("", { status: 503, headers: { "Retry-After": "2" } }), "unavailable", 2],
      [new Response("", { status: 503 }), "unavailable", undefined],
      [new Response("", { status: 429, headers: { "Retry-After": "7" } }), "rate_limited", 7],
      [new Response("", { status: 429 }), "rate_limited", 1],
      [new Response("<html>bad gateway</html>", { status: 502, headers: { "Content-Type": "text/html" } }), "transport_error", undefined],
      [new Response("not json", { status: 200, headers: { "Content-Type": "application/json" } }), "protocol_error", undefined],
      [json({ unexpected: true }), "protocol_error", undefined],
    ];
    for (const [response, code, retry] of cases) {
      const transport = createFetchTransport({ csrfToken: "t", fetch: () => Promise.resolve(response) });
      const result = await transport.call(CALL, new AbortController().signal);
      expect(result).toEqual({ ok: false, error: { code, message_key: `error.${code}`, ...(retry === undefined ? {} : { retry_after: retry }) } });
    }
  });

  it("adds Retry-After to a 429 envelope that lacks retry_after", async () => {
    const transport = createFetchTransport({
      csrfToken: "t",
      fetch: () => Promise.resolve(json({ ok: false, error: { code: "rate_limited", message_key: "k" } }, 429, { "Retry-After": "3" })),
    });
    await expect(transport.call(CALL, new AbortController().signal)).resolves.toEqual({
      ok: false,
      error: { code: "rate_limited", message_key: "k", retry_after: 3 },
    });
  });

  it("maps network failures to transport_error and rethrows aborts", async () => {
    const failing = createFetchTransport({ csrfToken: "t", fetch: () => Promise.reject(new TypeError("network")) });
    await expect(failing.call(CALL, new AbortController().signal)).resolves.toMatchObject({ ok: false, error: { code: "transport_error" } });

    const controller = new AbortController();
    controller.abort();
    const aborting = createFetchTransport({ csrfToken: "t", fetch: () => Promise.reject(new DOMException("aborted", "AbortError")) });
    await expect(aborting.call(CALL, controller.signal)).rejects.toThrow("aborted");
  });
});

describe("parseRetryAfter", () => {
  it("parses seconds and HTTP dates", () => {
    expect(parseRetryAfter("12")).toBe(12);
    expect(parseRetryAfter(null)).toBeUndefined();
    expect(parseRetryAfter("soon")).toBeUndefined();
    const now = Date.parse("2026-01-01T00:00:00Z");
    expect(parseRetryAfter("Thu, 01 Jan 2026 00:00:30 GMT", now)).toBe(30);
    expect(parseRetryAfter("Wed, 31 Dec 2025 00:00:00 GMT", now)).toBe(0);
  });
});
