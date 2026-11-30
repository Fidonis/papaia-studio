/**
 * Shell-side flow guard (ADR-0031): links and the clipboard follow the frame
 * bound, so an app cannot move data it read out through the shell.
 */
import { evaluateLink, type LinkPolicy } from "@papaia-studio/sdk/bridge";
import { describe, expect, it } from "vitest";

import { appCeiling, boundAfterCall, copyDecision, guardLink, higherClass, initialBound } from "../src/features/runner/flowGuard";
import { LAUNCH } from "./utils";

const POLICY: LinkPolicy = { allowHosts: ["docs.example.com", "*.wiki.example.com"], allowUnlisted: true };

function guarded(url: string, bound: Parameters<typeof guardLink>[2]) {
  return guardLink(evaluateLink(url, POLICY), POLICY, bound);
}

describe("frame bound", () => {
  it("takes the highest declared class and never less than internal", () => {
    expect(appCeiling(LAUNCH)).toBe("personal");
    expect(appCeiling({ data_access: [], session_label_ceiling: "public" })).toBe("internal");
    expect(appCeiling({ data_access: [], session_label_ceiling: "special" })).toBe("special");
    expect(higherClass("confidential", "personal")).toBe("confidential");
  });

  it("starts at public and rises to the ceiling with the first call", () => {
    expect(initialBound("", "personal")).toBe("public");
    expect(initialBound("/", "personal")).toBe("public");
    expect(boundAfterCall("public", "personal")).toBe("personal");
    expect(boundAfterCall("special", "personal")).toBe("special");
  });

  it("treats deep-link state as possibly carrying data", () => {
    expect(initialBound("/orders/17", "employee")).toBe("employee");
    expect(initialBound("/?q=x", "employee")).toBe("employee");
    expect(initialBound("/#state", "employee")).toBe("employee");
  });
});

describe("guardLink", () => {
  it("keeps the tenant decision while the frame has read nothing", () => {
    expect(guarded("https://docs.example.com/a?b=c", "public")).toEqual({ decision: { decision: "allow", url: "https://docs.example.com/a?b=c", host: "docs.example.com" } });
    expect(guarded("https://x.wiki.example.com/p", "public").decision.decision).toBe("allow");
    expect(guarded("https://other.example/p", "public").decision).toEqual({ decision: "origin_only", url: "https://other.example/", host: "other.example" });
  });

  it("drops path, query and fragment of exactly allowlisted hosts once data was read", () => {
    expect(guarded("https://docs.example.com/hr/4711?salary=5000#x", "internal")).toEqual({
      decision: { decision: "origin_only", url: "https://docs.example.com/", host: "docs.example.com" },
      reason: "label_host",
    });
    expect(guarded("https://docs.example.com/", "confidential")).toEqual({ decision: { decision: "allow", url: "https://docs.example.com/", host: "docs.example.com" } });
  });

  it("refuses wildcard hosts, whose sub-domain labels can carry data", () => {
    expect(guarded("https://c2FsYXJ5OjUwMDA.wiki.example.com/", "internal")).toEqual({
      decision: { decision: "block", host: "c2fsyxj5ojuwmda.wiki.example.com" },
      reason: "label_wildcard",
    });
  });

  it("refuses unlisted hosts even in origin-only mode", () => {
    expect(guarded("https://ZW1wbG95ZWU.attacker.example/", "personal")).toEqual({
      decision: { decision: "block", host: "zw1wbg95zwu.attacker.example" },
      reason: "label_host",
    });
  });

  it("leaves blocked links blocked", () => {
    expect(guarded("http://docs.example.com/", "public").decision.decision).toBe("block");
    expect(guarded("javascript:alert(1)", "personal")).toEqual({ decision: { decision: "block", host: null } });
  });
});

describe("copyDecision", () => {
  it("allows a copy right after a gesture up to internal", () => {
    expect(copyDecision("public", { isActive: true })).toBeNull();
    expect(copyDecision("internal", { isActive: true })).toBeNull();
  });

  it("refuses above internal, even with a gesture", () => {
    expect(copyDecision("partner_contact", { isActive: true })).toBe("label_copy");
    expect(copyDecision("employee", { isActive: true })).toBe("label_copy");
  });

  it("refuses without a transient user activation (fail closed when unknown)", () => {
    expect(copyDecision("public", { isActive: false })).toBe("no_gesture");
    expect(copyDecision("public", undefined)).toBe("no_gesture");
  });
});
