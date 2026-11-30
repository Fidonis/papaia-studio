import { describe, expect, it, vi } from "vitest";

import { createApi } from "../src/api/endpoints";
import { ApiClient, ApiError, parseProblem, path, readCookie, toSearch } from "../src/api/http";
import { fakeFetch, json } from "./utils";

function client(routes: Record<string, unknown>, extra: { onUnauthorized?: () => void } = {}) {
  const { fetch, calls } = fakeFetch(routes);
  const api = new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "tok", fetch, newKey: () => "key-1", ...extra });
  return { api, calls };
}

describe("path and query helpers", () => {
  it("percent-encodes every interpolated segment", () => {
    expect(path`apps/${"a/../b?x=1"}/commits/${7}`).toBe("apps/a%2F..%2Fb%3Fx%3D1/commits/7");
  });

  it("skips empty and undefined query values", () => {
    expect(toSearch({ q: "a b", empty: "", none: undefined, n: 0, flag: false })).toBe("?q=a+b&n=0&flag=false");
    expect(toSearch(undefined)).toBe("");
    expect(toSearch({})).toBe("");
  });

  it("reads cookies by exact name", () => {
    expect(readCookie("ty_csrf", "a=1; ty_csrf=abc%3D; ty_csrf_other=x")).toBe("abc=");
    expect(readCookie("missing", "a=1")).toBeUndefined();
    expect(readCookie("bad", "bad=%E0%A4%A")).toBeUndefined();
  });
});

describe("ApiClient", () => {
  it("sends GET same-origin without CSRF header or idempotency key and refuses redirects", async () => {
    const { api, calls } = client({ "GET /api/v1/apps": { items: [], next_page_token: null } });
    await api.get("apps", { query: { view: "catalog" } });
    const call = calls[0];
    expect(call?.url).toBe("/api/v1/apps?view=catalog");
    expect(call?.headers["x-papaia-studio-csrf"]).toBeUndefined();
    expect(call?.headers["idempotency-key"]).toBeUndefined();
    expect(call?.init).toMatchObject({ credentials: "same-origin", mode: "same-origin", redirect: "error", cache: "no-store" });
  });

  it("sends CSRF header and idempotency key on POST", async () => {
    const { api, calls } = client({ "POST /api/v1/reviews/r1:approve": { id: "r1" } });
    await api.post("reviews/r1:approve", { body: { reason: "ok" } });
    expect(calls[0]?.headers["x-papaia-studio-csrf"]).toBe("tok");
    expect(calls[0]?.headers["idempotency-key"]).toBe("key-1");
    expect(calls[0]?.headers["content-type"]).toBe("application/json");
    expect(calls[0]?.body).toEqual({ reason: "ok" });
  });

  it("sends the CSRF header but no idempotency key on PUT", async () => {
    const { api, calls } = client({ "PUT /api/v1/quotas/q1": { id: "q1" } });
    await api.put("quotas/q1", { body: { limit: 1 } });
    expect(calls[0]?.headers["x-papaia-studio-csrf"]).toBe("tok");
    expect(calls[0]?.headers["idempotency-key"]).toBeUndefined();
  });

  it("returns undefined for 204", async () => {
    const { api } = client({ "DELETE /api/v1/x": new Response(null, { status: 204 }) });
    await expect(api.delete("x")).resolves.toBeUndefined();
  });

  it("maps problem documents to ApiError with message key and support code", async () => {
    const { api } = client({
      "POST /api/v1/reviews/r1:approve": json(
        { title: "Forbidden", code: "separation_of_duties", message_key: "policy.separation_of_duties", support_code: "SC-1", detail: 5 },
        403,
      ),
    });
    const error = await api.post("reviews/r1:approve").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(403);
    expect(apiError.code).toBe("separation_of_duties");
    expect(apiError.messageKey).toBe("policy.separation_of_duties");
    expect(apiError.problem.support_code).toBe("SC-1");
    expect(apiError.problem.detail).toBeUndefined();
  });

  it.each([
    [401, "session_expired"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [413, "payload_too_large"],
    [422, "invalid"],
    [429, "rate_limited"],
    [400, "request"],
    [503, "server"],
  ])("derives code from status %i when the body is not a problem", async (status, code) => {
    const { api } = client({ "GET /api/v1/x": new Response("<html>", { status, headers: { "Content-Type": "text/html" } }) });
    const error = (await api.get("x").catch((e: unknown) => e)) as ApiError;
    expect(error.code).toBe(code);
  });

  it("calls onUnauthorized on 401", async () => {
    const onUnauthorized = vi.fn();
    const { api } = client({ "GET /api/v1/x": json({}, 401) }, { onUnauthorized });
    await expect(api.get("x")).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("maps network failures to status 0 but rethrows aborts", async () => {
    const failing = new ApiClient({
      baseUrl: "/b",
      csrfToken: () => undefined,
      fetch: vi.fn(async () => {
        throw new TypeError("network");
      }),
    });
    const error = (await failing.get("x").catch((e: unknown) => e)) as ApiError;
    expect(error.code).toBe("network");

    const controller = new AbortController();
    controller.abort();
    const abortError = new DOMException("aborted", "AbortError");
    const aborting = new ApiClient({
      baseUrl: "/b",
      csrfToken: () => undefined,
      fetch: vi.fn(async () => {
        throw abortError;
      }),
    });
    await expect(aborting.get("x", { signal: controller.signal })).rejects.toBe(abortError);
  });

  it("reports malformed JSON on success as protocol_error", async () => {
    const { api } = client({ "GET /api/v1/x": new Response("{", { status: 200, headers: { "Content-Type": "application/json" } }) });
    const error = (await api.get("x").catch((e: unknown) => e)) as ApiError;
    expect(error.code).toBe("protocol_error");
  });

  it("parseProblem keeps only short string fields", () => {
    expect(parseProblem({ code: "x", title: "a".repeat(2000), status: "nope", extra: "y" }, 400)).toEqual({ status: 400, code: "x" });
    expect(parseProblem("text", 500)).toEqual({ status: 500 });
  });

  it("parseProblem keeps the names of invalid fields but never the server's text", () => {
    const body = {
      code: "validation_failed",
      errors: [
        { loc: ["body", "note"], msg: "String should have at least 1 character", type: "string_too_short" },
        { loc: ["body", 3], msg: "x", type: "y" },
        { loc: ["body", "<script>"], msg: "x", type: "y" },
        "junk",
      ],
    };
    expect(parseProblem(body, 422)).toEqual({ status: 422, code: "validation_failed", invalid_fields: ["note"] });
  });
});

describe("endpoints", () => {
  it("builds the documented paths", async () => {
    const { fetch, calls } = fakeFetch({});
    const api = new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k" });
    const gw = new ApiClient({ baseUrl: "/gw", csrfToken: () => "t", fetch, newKey: () => "k" });
    const endpoints = createApi(api, gw);
    const attempts: Promise<unknown>[] = [
      endpoints.session(),
      endpoints.launch("my app"),
      endpoints.restoreCommit("a1", "c1", "n"),
      endpoints.approveSubjectRequest({ id: "s1" }),
      endpoints.killImpact({ level: "app", target: "a1" }),
      endpoints.builderChat({ app_id: "a", draft_id: "d", messages: [] }),
      endpoints.trail({ event_type: "app.published" }),
      endpoints.readFile("a1", "d1", "src/app.js"),
    ];
    await Promise.allSettled(attempts);
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /gw/v1/session",
      "GET /api/v1/apps/my%20app/launch",
      "POST /api/v1/apps/a1/commits/c1:restore",
      "POST /api/v1/subjects/requests/s1:approve",
      "POST /api/v1/killswitches:preview",
      "POST /gw/v1/builder/chat",
      "GET /api/v1/trail?event_type=app.published",
      "GET /api/v1/apps/a1/drafts/d1/files?path=src%2Fapp.js",
    ]);
    expect(endpoints.vvtExportUrl("csv")).toBe("/api/v1/exports/vvt?format=csv");
    expect(endpoints.inventoryExportUrl("json")).toBe("/api/v1/exports/inventory?format=json");
    expect(endpoints.trailExportUrl(41)).toBe("/api/v1/trail/export?after_seq=41");
    expect(endpoints.trailExportUrl()).toBe("/api/v1/trail/export");
  });
});
