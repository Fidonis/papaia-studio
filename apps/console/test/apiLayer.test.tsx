/**
 * The typed API layer: path filling, the gateway error envelope, step-up,
 * error-to-message mapping and the cache policy of the query hooks.
 */
import { QueryClient } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { describeError, errorText } from "../src/api/errors";
import { ApiClient, ApiError, parseProblem } from "../src/api/http";
import { clearSessionData, invalidate, invalidatedBy, queryKey, shouldRetry, staleTimeOf, useRead, useWrite } from "../src/api/queries";
import { ControlPlane, fillPath } from "../src/api/schema";
import { createTranslator } from "../src/i18n";
import { fakeFetch, json, renderWithProviders } from "./utils";

const en = createTranslator("en");
const de = createTranslator("de");

describe("fillPath", () => {
  it("percent-encodes values so an id cannot add segments or actions", () => {
    expect(fillPath("/api/v1/apps/{app_id}/commits/{sha}:restore", { app_id: "a/../b", sha: "c:1" })).toBe(
      "/api/v1/apps/a%2F..%2Fb/commits/c%3A1:restore",
    );
  });

  it("refuses a missing or empty value instead of calling the wrong resource", () => {
    expect(() => fillPath("/api/v1/apps/{app_id}", {})).toThrow(TypeError);
    expect(() => fillPath("/api/v1/apps/{app_id}", { app_id: "" })).toThrow(/app_id/u);
  });
});

describe("ControlPlane", () => {
  it("sends typed calls through the client and builds download URLs", async () => {
    const { fetch, calls } = fakeFetch({ "GET /api/v1/apps/app-1": { id: "app-1" } });
    const cp = new ControlPlane(new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k" }));
    await cp.call("get", "/api/v1/apps/{app_id}", { path: { app_id: "app-1" } });
    expect(calls[0]?.url).toBe("/api/v1/apps/app-1");
    expect(cp.url("/api/v1/exports/vvt", { query: { format: "csv" } })).toBe("/api/v1/exports/vvt?format=csv");
  });
});

describe("gateway error envelope and step-up", () => {
  it("turns an ok:false envelope that arrived with HTTP 200 into an ApiError", async () => {
    const { fetch } = fakeFetch({
      "POST /gw/v1/frames": { ok: false, error: { code: "rate_limited", message_key: "gateway.rate_limited", reason_codes: ["rate_limited"], decision_id: "d-9" } },
    });
    const gw = new ApiClient({ baseUrl: "/gw", csrfToken: () => "t", fetch, newKey: () => "k" });
    const error = await gw.post("v1/frames", { body: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(429);
    expect((error as ApiError).problem.decision_id).toBe("d-9");
  });

  it("does not expire the session on a step-up request", async () => {
    const onUnauthorized = vi.fn();
    const { fetch } = fakeFetch({
      "POST /api/v1/killswitches": json({ code: "step_up_required", step_up_url: "/gw/v1/auth/login?step_up=1" }, 401),
    });
    const api = new ApiClient({ baseUrl: "/api/v1", csrfToken: () => "t", fetch, newKey: () => "k", onUnauthorized });
    const error = (await api.post("killswitches", { body: {} }).catch((e: unknown) => e)) as ApiError;
    expect(error.stepUpRequired).toBe(true);
    expect(onUnauthorized).not.toHaveBeenCalled();
    expect(describeError(en, error).stepUpUrl).toBe("/gw/v1/auth/login?step_up=1");
  });

  it("drops off-origin step-up URLs and malformed reason codes", () => {
    const problem = parseProblem({ code: "step_up_required", step_up_url: "//evil.test/x", reason_codes: ["ok_code", "<script>", 3, "Upper"] }, 401);
    expect(problem.step_up_url).toBeUndefined();
    expect(problem.reason_codes).toEqual(["ok_code"]);
    expect(describeError(en, new ApiError(401, problem)).stepUpUrl).toBe("/gw/v1/auth/login?step_up=1");
  });

  it("caps the number of reason codes", () => {
    const many = Array.from({ length: 40 }, (_, i) => `code_${String(i)}`);
    expect(parseProblem({ reason_codes: many }, 403).reason_codes).toHaveLength(16);
  });
});

describe("describeError", () => {
  it("prefers the core message for the server's message key", () => {
    const error = new ApiError(403, { status: 403, code: "csrf", message_key: "gateway.csrf_failed" });
    expect(errorText(en, error)).toBe("The request could not be verified. Please reload the page.");
  });

  it("falls back to the console text for a control-plane code, in both languages", () => {
    const error = new ApiError(409, { status: 409, code: "four_eyes_required" });
    expect(errorText(en, error)).toMatch(/second person/u);
    expect(errorText(de, error)).not.toBe(errorText(en, error));
  });

  it("uses a reason code when neither key nor code is known", () => {
    const error = new ApiError(403, { status: 403, code: "denied", reason_codes: ["killed"] });
    expect(errorText(en, error)).toBe(en.core("policy.killed"));
  });

  it("falls back to the status and never shows server detail", () => {
    const error = new ApiError(500, { status: 500, detail: "Traceback: secret internals" });
    const text = errorText(en, error);
    expect(text).not.toContain("Traceback");
    expect(describeError(en, error).retryable).toBe(true);
    for (const status of [0, 401, 403, 404, 409, 413, 422, 400, 429, 418]) {
      expect(errorText(en, new ApiError(status, { status }))).not.toBe("");
    }
  });

  it("describes the support and decision ids and non-API errors", () => {
    const error = new ApiError(403, { status: 403, support_code: "S-1", decision_id: "d-1" });
    expect(describeError(en, error)).toMatchObject({ supportCode: "S-1", decisionId: "d-1", retryable: false });
    expect(describeError(en, new Error("boom"))).toMatchObject({ code: "client", text: en.t("errors.generic") });
  });
});

describe("query policy", () => {
  it("keys reads by name and arguments, ignoring trailing undefined", () => {
    expect(queryKey("myApps")).toEqual(["myApps"]);
    expect(queryKey("reviews", "open", undefined)).toEqual(["reviews", "open"]);
  });

  it("revalidates decision-relevant state on every mount", () => {
    expect(staleTimeOf("killSwitches")).toBe(0);
    expect(staleTimeOf("reviews")).toBe(0);
    expect(staleTimeOf("catalogFacets")).toBeGreaterThan(0);
  });

  it("names what a write makes stale", () => {
    expect(invalidatedBy("approveReview")).toContain("reviews");
    expect(invalidatedBy("createKillSwitch")).toContain("launch");
  });

  it("never retries a refusal and retries transport faults twice", () => {
    expect(shouldRetry(0, new ApiError(403, { status: 403 }))).toBe(false);
    expect(shouldRetry(0, new ApiError(503, { status: 503 }))).toBe(true);
    expect(shouldRetry(2, new Error("x"))).toBe(false);
  });

  it("invalidates by key prefix and clears everything at session end", async () => {
    const client = new QueryClient();
    client.setQueryData(["reviews", "open"], { items: [] });
    client.setQueryData(["catalog"], { items: [] });
    await invalidate(client, "claimReview");
    expect(client.getQueryState(["reviews", "open"])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["catalog"])?.isInvalidated).toBe(false);
    clearSessionData(client);
    expect(client.getQueryData(["catalog"])).toBeUndefined();
  });
});

function ClaimProbe(): ReactNode {
  const read = useRead("reviews", ["open"]);
  const write = useWrite("claimReview");
  return (
    <>
      <p>{read.isSuccess ? "loaded" : "loading"}</p>
      <button
        type="button"
        onClick={() => {
          write.mutate(["rv-1", "iso"]);
        }}
      >
        claim
      </button>
      <p>{write.isSuccess ? "claimed" : "idle"}</p>
    </>
  );
}

describe("useRead and useWrite", () => {
  it("reads through the shared cache and refreshes affected reads after a write", async () => {
    const { calls } = renderWithProviders(<ClaimProbe />, {
      routes: {
        "GET /api/v1/reviews": { items: [], next_page_token: null },
        "POST /api/v1/reviews/rv-1:claim": { id: "rv-1" },
      },
    });
    expect(await screen.findByText("loaded")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "claim" }));
    expect(await screen.findByText("claimed")).toBeInTheDocument();
    await waitFor(() => {
      expect(calls.filter((c) => c.method === "GET" && c.url.startsWith("/api/v1/reviews?")).length).toBe(2);
    });
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ role: "iso" });
  });
});
