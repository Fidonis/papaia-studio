import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import {
  BridgeError,
  KilledError,
  QuotaError,
  RateLimitedError,
  ScopeMissingError,
  PapaiaStudioError,
  VERSION,
  ValidationError,
  errorFromPayload,
  toChatResult,
} from "../src/index.js";
import { negotiateProtocol, parseAppPortMessage, parseRpcResponse, parseShellPortMessage } from "../src/protocol.js";

describe("errorFromPayload", () => {
  it.each([
    ["killed", KilledError],
    ["undeclared", ScopeMissingError],
    ["unapproved", ScopeMissingError],
    ["user_forbidden", ScopeMissingError],
    ["author_ceiling", ScopeMissingError],
    ["data_class", ScopeMissingError],
    ["constraint", ScopeMissingError],
    ["forbidden_or_not_found", ScopeMissingError],
    ["rate_limited", RateLimitedError],
    ["quota_exceeded", QuotaError],
    ["invalid_params", ValidationError],
    ["timeout", BridgeError],
    ["method_not_allowed", BridgeError],
    ["payload_too_large", BridgeError],
  ])("maps %s", (code, Ctor) => {
    const error = errorFromPayload({ code, message_key: `error.${code}`, retry_after: 2 });
    expect(error).toBeInstanceOf(Ctor);
    expect(error).toBeInstanceOf(PapaiaStudioError);
    expect(error.code).toBe(code);
    expect(error.messageKey).toBe(`error.${code}`);
    expect(error.retryAfter).toBe(2);
  });

  it("keeps unknown codes generic and ignores prototype keys", () => {
    for (const code of ["something_new", "toString", "__proto__", "schema_drift"]) {
      const error = errorFromPayload({ code, message_key: "k" });
      expect(error.constructor).toBe(PapaiaStudioError);
    }
  });
});

describe("guards", () => {
  it("rebuilds request envelopes from known fields only", () => {
    expect(parseAppPortMessage({ ns: "papaia-studio", type: "request", id: "1", method: "m", params: {}, app_id: "x" })).toEqual({
      ns: "papaia-studio",
      type: "request",
      id: "1",
      method: "m",
      params: {},
    });
    expect(parseAppPortMessage({ ns: "other", type: "request", id: "1", method: "m", params: {} })).toBeUndefined();
    expect(parseAppPortMessage({ ns: "papaia-studio", type: "cancel", id: "" })).toBeUndefined();
  });

  it("validates response envelopes", () => {
    expect(parseRpcResponse({ ok: true })).toEqual({ ok: true, result: undefined });
    expect(parseRpcResponse({ ok: false, error: { code: "x" } })).toBeUndefined();
    expect(parseRpcResponse({ ok: false, error: { code: "x", message_key: "k", retry_after: -1 } })).toBeUndefined();
    expect(parseRpcResponse({ ok: "yes" })).toBeUndefined();
  });

  it("validates shell messages", () => {
    expect(parseShellPortMessage({ ns: "papaia-studio", type: "welcome", protocol: 1 })).toBeDefined();
    expect(parseShellPortMessage({ ns: "papaia-studio", type: "welcome", protocol: "1" })).toBeUndefined();
    expect(parseShellPortMessage({ ns: "papaia-studio", type: "event", event: "unknown", data: 1 })).toBeUndefined();
    expect(parseShellPortMessage({ ns: "papaia-studio", type: "response", id: "1", ok: true, result: 2 })).toEqual({
      ns: "papaia-studio",
      type: "response",
      id: "1",
      ok: true,
      result: 2,
    });
  });

  it("negotiates the highest common version", () => {
    expect(negotiateProtocol([1, 2], [1])).toBe(1);
    expect(negotiateProtocol([2, 3], [1, 2])).toBe(2);
    expect(negotiateProtocol([3], [1, 2])).toBeUndefined();
  });
});

describe("toChatResult", () => {
  it("rejects malformed results", () => {
    expect(() => toChatResult({ message: { role: "robot", content: "x" }, model: "m" })).toThrow(BridgeError);
    expect(toChatResult({ message: { role: "assistant", content: "x" }, model: "m", finish_reason: "weird" }).finishReason).toBeNull();
  });
});

describe("package metadata", () => {
  it("keeps VERSION in sync with package.json", () => {
    const pkg = JSON.parse(readFileSync(join(import.meta.dirname, "..", "package.json"), "utf8")) as { version: string };
    expect(VERSION).toBe(pkg.version);
  });
});
