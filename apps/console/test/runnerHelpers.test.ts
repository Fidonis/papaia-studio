import { describe, expect, it } from "vitest";

import type { DataAccessItem } from "../src/api/types";
import { describeScope, summarizeDataAccess } from "../src/features/runner/dataAccess";
import { APP_ALLOW, APP_SANDBOX, BundleUrlError, bundleOf, bundleUrl, frameNonce, innerPathFrom, safeDownloadUrl } from "../src/features/runner/frame";
import { linkPolicyOf } from "../src/features/runner/RunnerPage";
import { LAUNCH } from "./utils";

describe("frame binding helpers", () => {
  it("creates distinct base64url nonces of 32 characters", () => {
    const a = frameNonce();
    expect(a).toMatch(/^[A-Za-z0-9_-]{32}$/u);
    expect(frameNonce()).not.toBe(a);
  });

  it("extracts tenant and digest from released bundle paths only", () => {
    const digest = "e".repeat(64);
    expect(bundleOf(`/a/acme/${digest}/index.html`)).toBe(`acme/${digest}`);
    expect(bundleOf("/p/acme/draft-1/index.html")).toBeUndefined();
    expect(bundleOf(`/a/acme/${digest.toUpperCase()}/index.html`)).toBeUndefined();
  });

  it("denies every powerful feature explicitly", () => {
    for (const feature of ["camera", "microphone", "clipboard-write", "display-capture", "payment", "attribution-reporting"]) {
      expect(APP_ALLOW).toContain(`${feature} 'none'`);
    }
  });

  it("reads the link policy fail-closed", () => {
    expect(linkPolicyOf(LAUNCH)).toEqual({ allowHosts: [], allowUnlisted: false });
    expect(linkPolicyOf({ ...LAUNCH, link_policy: { allow_hosts: ["docs.example.com", "*", "x/y"], allow_unlisted: true } })).toEqual({
      allowHosts: ["docs.example.com"],
      allowUnlisted: true,
    });
  });
});

const ORIGIN = "https://usercontent.example-apps.test";

describe("APP_SANDBOX", () => {
  it("never grants allow-same-origin", () => {
    expect(APP_SANDBOX.split(" ")).not.toContain("allow-same-origin");
    // ADR-0010: no popups, no top navigation, no downloads.
    expect(APP_SANDBOX).toBe("allow-scripts allow-forms allow-modals");
  });
});

describe("bundleUrl", () => {
  it("joins origin and content-addressed path", () => {
    expect(bundleUrl(ORIGIN, "/a/default/sha256-abc/index.html")).toBe(`${ORIGIN}/a/default/sha256-abc/index.html`);
    // The app-host serves nothing below /p/ (security review 2026-12-30, L6).
    expect(() => bundleUrl(ORIGIN, "/p/default/draft-1/index.html")).toThrow(BundleUrlError);
  });

  it("puts a valid inner path into the fragment only", () => {
    expect(bundleUrl(ORIGIN, "/a/t/d/index.html", "/orders/17?tab=2")).toBe(`${ORIGIN}/a/t/d/index.html#/orders/17?tab=2`);
    expect(bundleUrl(ORIGIN, "/a/t/d/index.html", "/")).toBe(`${ORIGIN}/a/t/d/index.html`);
    expect(bundleUrl(ORIGIN, "/a/t/d/index.html", "//evil.test")).toBe(`${ORIGIN}/a/t/d/index.html`);
    expect(bundleUrl(ORIGIN, "/a/t/d/index.html", "/../x")).toBe(`${ORIGIN}/a/t/d/index.html`);
  });

  it.each([
    "//evil.test/a/x/index.html",
    "https://evil.test/a/x/index.html",
    "/a/../../etc/passwd",
    "/a/./x",
    "/a/x/index.html?y=1",
    "/a/x/index.html#y",
    "/other/x",
    "/a/x\\y",
    "",
  ])("rejects %j", (path) => {
    expect(() => bundleUrl(ORIGIN, path)).toThrow(BundleUrlError);
  });
});

describe("safeDownloadUrl", () => {
  const shell = "https://tools.example.test";
  it("accepts same-origin gateway paths", () => {
    expect(safeDownloadUrl("/gw/v1/exports/x.csv", shell, "/gw")).toBe(`${shell}/gw/v1/exports/x.csv`);
  });
  it.each(["https://evil.test/gw/x", "//evil.test/gw/x", "/api/x", "/gwx/y", "javascript:alert(1)"])("rejects %j", (url) => {
    expect(safeDownloadUrl(url, shell, "/gw")).toBeUndefined();
  });
});

describe("innerPathFrom", () => {
  it("rebuilds the inner path from router state", () => {
    expect(innerPathFrom("orders/17", "?a=1", "#x")).toBe("/orders/17?a=1#x");
    expect(innerPathFrom(undefined, "", "")).toBe("/");
    expect(innerPathFrom("a/%2e%2e/b", "", "")).toBe("/");
  });
});

describe("summarizeDataAccess", () => {
  const item = (over: Partial<DataAccessItem>): DataAccessItem => ({
    kind: "tool",
    access: "read",
    label: "ERP",
    data_class: "internal",
    with_data: false,
    granted: true,
    outcome: "granted",
    reason_code: "granted",
    message_key: "policy.granted",
    scope: null,
    ...over,
  });

  it("returns no highest class for apps without data access", () => {
    expect(summarizeDataAccess([], "x")).toEqual({ highest: null, lines: [] });
  });

  it("sorts by sensitivity and finds the highest class", () => {
    const summary = summarizeDataAccess(
      [item({ data_class: "internal" }), item({ kind: "llm", with_data: true, data_class: "employee" }), item({ kind: "store", data_class: "personal" })],
      "fallback",
    );
    expect(summary.highest).toBe("employee");
    expect(summary.lines.map((l) => l.key)).toEqual(["runner.access.llmWithData", "runner.access.store", "runner.access.toolRead"]);
  });

  it("tells the microphone from the camera, and names a function readably", () => {
    const lines = summarizeDataAccess([item({ kind: "media", label: "speech" }), item({ kind: "media", label: "photo" }), item({ label: "demo/list_invoices" })], "x").lines;
    expect(lines.map((l) => l.key)).toEqual(["runner.access.speech", "runner.access.media", "runner.access.toolRead"]);
    expect(lines[2]?.params).toEqual({ label: "list invoices (demo)" });
    expect(describeScope("media:speech").key).toBe("runner.access.speech");
    expect(describeScope("media:photo").key).toBe("runner.access.media");
  });

  it("maps every kind and uses the fallback label when the server withheld it", () => {
    const keys = summarizeDataAccess(
      [
        item({ access: "write" }),
        item({ access: "delete" }),
        item({ kind: "view", label: null }),
        item({ kind: "llm" }),
        item({ kind: "export", label: "xlsx" }),
        item({ kind: "egress", label: "workflow" }),
      ],
      "a connected system",
    ).lines;
    expect(keys.map((l) => l.key)).toEqual([
      "runner.access.toolWrite",
      "runner.access.toolDelete",
      "runner.access.view",
      "runner.access.llm",
      "runner.access.export",
      "runner.access.egress",
    ]);
    expect(keys[2]?.params).toEqual({ label: "a connected system" });
    expect(keys[4]?.params).toEqual({ label: "XLSX" });
  });
});
