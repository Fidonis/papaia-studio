/**
 * papaia Flow (ADR-0071): `studio.flow.start` and `studio.flow.signal` go out
 * as `egress.send` on the channel `flow`. The target fixes workflow and
 * signal; the app gets back only the run id and state, or how many runs woke.
 */
import { afterEach, describe, expect, it } from "vitest";

import { validateParams } from "../src/bridge/index.js";
import { ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

describe("studio.flow", () => {
  it("starts a run of a declared target and returns the run", async () => {
    const transport = createMockTransport({ scopes: ["egress:flow/leave-request"] });
    h = harness({ transport });
    await expect(h.client.flow.start("leave-request", { days: 3 })).resolves.toEqual({ delivered: true, runId: "1", state: "running" });
    expect(transport.calls.map((c) => [c.method, c.params])).toEqual([["egress.send", { channel: "flow", target: "leave-request", payload: { days: 3 } }]]);
  });

  it("signals with a correlation and returns how many runs woke", async () => {
    const transport = createMockTransport({ scopes: ["egress:flow/leave-approved"] });
    h = harness({ transport });
    await expect(h.client.flow.signal("leave-approved", "req-7", { note: "ok" })).resolves.toEqual({ delivered: true, woken: 1 });
    expect(transport.calls[0]?.params).toEqual({ channel: "flow", target: "leave-approved", payload: { correlation: "req-7", payload: { note: "ok" } } });
  });

  it("needs the declared target", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:flow/other"] }) });
    await expect(h.client.flow.start("leave-request")).rejects.toBeInstanceOf(ScopeMissingError);
  });

  it("refuses URLs, empty correlations and extra signal fields before the gateway", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:flow/a"] }) });
    for (const result of [h.client.flow.start("https://flow.example/api"), h.client.flow.signal("a", "")]) {
      await expect(result).rejects.toBeInstanceOf(ValidationError);
    }
    expect(h.transport.calls).toHaveLength(0);
    expect(validateParams("egress.send", { channel: "flow", target: "a", payload: { correlation: "c", signal: "other" } }, 4096)).toBe(false);
    expect(validateParams("egress.send", { channel: "flow", target: "a", payload: { correlation: "c", payload: [] } }, 4096)).toBe(false);
    expect(validateParams("egress.send", { channel: "flow", target: "a", payload: { anything: [1, 2] } }, 4096)).toBe(true);
  });
});
