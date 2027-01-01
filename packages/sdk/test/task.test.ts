/**
 * Flow steps served by a Studio app (S-18) and the state of the person's own
 * runs (S-17): `studio.flow.run`, `studio.task.context` and
 * `studio.task.complete`. The gateway binds the frame to one task; the bridge
 * accepts no other shape than the ones below.
 */
import { afterEach, describe, expect, it } from "vitest";

import { validateParams } from "../src/bridge/index.js";
import { GATEWAY_METHODS } from "../src/protocol.js";
import { ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

describe("studio.flow.run", () => {
  it("reads the state of a run of a declared start target", async () => {
    const transport = createMockTransport({ scopes: ["egress:flow/leave-request"] });
    h = harness({ transport });
    await expect(h.client.flow.run("leave-request", "1")).resolves.toEqual({ runId: "1", state: "waiting", status: "waiting", waitingStep: { title: "Freigabe", kind: "approval" } });
    expect(transport.calls.map((c) => [c.method, c.params])).toEqual([["flow.run", { target: "leave-request", run_id: "1" }]]);
  });

  it("needs the declared target and a plain run id", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:flow/other"] }) });
    await expect(h.client.flow.run("leave-request", "1")).rejects.toBeInstanceOf(ScopeMissingError);
    await expect(h.client.flow.run("other", "../1")).rejects.toBeInstanceOf(ValidationError);
    // Flow's run ids are integers; dot segments would address another route.
    for (const runId of [".", "..", "1.", "r-1", "1".repeat(19)]) {
      await expect(h.client.flow.run("other", runId)).rejects.toBeInstanceOf(ValidationError);
    }
  });
});

describe("studio.task", () => {
  it("are gateway methods of protocol v1", () => {
    expect(GATEWAY_METHODS).toEqual(expect.arrayContaining(["flow.run", "task.context", "task.complete"]));
  });

  it("reads the task context and completes the step", async () => {
    const transport = createMockTransport({});
    h = harness({ transport });
    const context = await h.client.task.context();
    expect(context).toMatchObject({ taskId: "1", kind: "approval", outcomes: ["approve", "reject"], state: "open" });
    expect(Object.isFrozen(context.input)).toBe(true);
    await expect(h.client.task.complete({ decision: "approve", fields: { note: "ok" } })).resolves.toEqual({ completed: true, taskId: "1" });
    expect(transport.calls.map((c) => [c.method, c.params])).toEqual([
      ["task.context", {}],
      ["task.complete", { decision: "approve", fields: { note: "ok" } }],
    ]);
  });

  it("refuses other shapes before the gateway", async () => {
    h = harness({ transport: createMockTransport({}) });
    await expect(h.client.task.complete({})).rejects.toBeInstanceOf(ValidationError);
    expect(h.transport.calls).toHaveLength(0);
    expect(validateParams("task.context", {}, 4096)).toBe(true);
    expect(validateParams("task.context", { task_id: "7" }, 4096)).toBe(true);
    expect(validateParams("task.context", { task_id: "7; x" }, 4096)).toBe(false);
    expect(validateParams("task.context", { other: 1 }, 4096)).toBe(false);
    expect(validateParams("task.complete", { decision: "approve" }, 4096)).toBe(true);
    expect(validateParams("task.complete", { fields: { a: 1 } }, 4096)).toBe(true);
    expect(validateParams("task.complete", { decision: "x".repeat(65) }, 4096)).toBe(false);
    expect(validateParams("task.complete", { decision: "approve", fields: [] }, 4096)).toBe(false);
    expect(validateParams("task.complete", { decision: "approve", signal: "x" }, 4096)).toBe(false);
    expect(validateParams("flow.run", { target: "a", run_id: "42" }, 4096)).toBe(true);
    expect(validateParams("flow.run", { target: "https://x", run_id: "42" }, 4096)).toBe(false);
    expect(validateParams("flow.run", { target: "a", run_id: ".." }, 4096)).toBe(false);
    expect(validateParams("flow.run", { target: "a", run_id: "." }, 4096)).toBe(false);
  });
});
