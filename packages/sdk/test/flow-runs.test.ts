/**
 * The person's own runs (`studio.flow.runs`), the decision of a run, field
 * errors and votes on a step that needs several (ADR-0092).
 */
import { afterEach, describe, expect, it } from "vitest";

import { validateParams } from "../src/bridge/index.js";
import { ScopeMissingError, ValidationError, type PapaiaStudioError } from "../src/index.js";
import { createMockTransport, type MockTransport } from "../src/mock/index.js";
import { GATEWAY_METHODS, parseRpcResponse, type RpcResponse } from "../src/protocol.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

/** A gateway that gives every call the same answer. */
function answering(response: RpcResponse | undefined): MockTransport {
  expect(response).toBeDefined();
  return { ...createMockTransport({}), call: () => Promise.resolve(response ?? { ok: true, result: null }) };
}

describe("studio.flow.runs", () => {
  it("lists the runs started from the target, newest first", async () => {
    const transport = createMockTransport({ scopes: ["egress:flow/leave-request"] });
    h = harness({ transport });
    await expect(h.client.flow.runs("leave-request")).resolves.toEqual([]);
    await h.client.flow.start("leave-request", { days: 3 });
    await h.client.flow.start("leave-request", { days: 1 });
    const runs = await h.client.flow.runs("leave-request");
    expect(runs.map((r) => [r.runId, r.status])).toEqual([
      ["2", "waiting"],
      ["1", "waiting"],
    ]);
    expect(runs.every((r) => !Number.isNaN(Date.parse(r.startedAt)) && !("decision" in r))).toBe(true);
    expect(transport.calls.at(-1)).toMatchObject({ method: "flow.runs", params: { target: "leave-request" } });
  });

  it("needs the declared target and takes nothing else", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:flow/other"] }) });
    await expect(h.client.flow.runs("leave-request")).rejects.toBeInstanceOf(ScopeMissingError);
    await expect(h.client.flow.runs("https://flow.example")).rejects.toBeInstanceOf(ValidationError);
    expect(GATEWAY_METHODS).toContain("flow.runs");
    expect(validateParams("flow.runs", { target: "a" }, 4096)).toBe(true);
    expect(validateParams("flow.runs", { target: "a", person: "ben" }, 4096)).toBe(false);
    expect(validateParams("flow.runs", {}, 4096)).toBe(false);
  });

  it("reads the decision and takes a status it does not know as unknown", async () => {
    const started_at = "2026-12-24T09:00:00+00:00";
    h = harness({
      transport: answering({
        ok: true,
        result: {
          items: [
            { run_id: "3", started_at, status: "rejected", decision: "rejected" },
            { run_id: "2", started_at, status: "archived", decision: "not a word!" },
          ],
        },
      }),
    });
    await expect(h.client.flow.runs("a")).resolves.toEqual([
      { runId: "3", startedAt: started_at, status: "rejected", decision: "rejected" },
      { runId: "2", startedAt: started_at, status: "unknown" },
    ]);
  });
});

describe("studio.flow.run", () => {
  it("names the decision of the run", async () => {
    h = harness({ transport: answering({ ok: true, result: { run_id: "1", state: "succeeded", status: "completed", decision: "deferred" } }) });
    await expect(h.client.flow.run("a", "1")).resolves.toEqual({ runId: "1", state: "succeeded", status: "completed", decision: "deferred" });
  });

  it("reads the notes of the run as plain text by name, bounded (ADR-0113)", async () => {
    const notes = { result: "Abgeschlossen.", Bad: "no", empty: "", count: 3, long: "x".repeat(1200) };
    h = harness({ transport: answering({ ok: true, result: { run_id: "1", state: "succeeded", status: "completed", notes } }) });
    await expect(h.client.flow.run("a", "1")).resolves.toEqual({ runId: "1", state: "succeeded", status: "completed", notes: { result: "Abgeschlossen.", long: "x".repeat(1000) } });
    h.close();
    h = harness({ transport: answering({ ok: true, result: { run_id: "1", state: "succeeded", status: "completed", notes: ["a"] } }) });
    expect(await h.client.flow.run("a", "1")).not.toHaveProperty("notes");
  });

  it("names the step a waiting run waits at, as one line of plain text (ADR-0123)", async () => {
    const waiting = { run_id: "1", state: "waiting", status: "waiting" };
    h = harness({ transport: answering({ ok: true, result: { ...waiting, waiting_step: { title: "Prüfen\n\u202edurch\u0000 Einkauf", kind: "form" } } }) });
    await expect(h.client.flow.run("a", "1")).resolves.toEqual({ runId: "1", state: "waiting", status: "waiting", waitingStep: { title: "Prüfen durch Einkauf", kind: "form" } });
    h.close();
    h = harness({ transport: answering({ ok: true, result: { ...waiting, waiting_step: { title: "x".repeat(200), kind: "later" } } }) });
    expect((await h.client.flow.run("a", "1")).waitingStep).toEqual({ title: "x".repeat(120), kind: "other" });
    h.close();
    // An older gateway, an empty title or a run that does not wait: no step.
    for (const result of [waiting, { ...waiting, waiting_step: { title: " ", kind: "form" } }, { run_id: "1", state: "succeeded", status: "completed", waiting_step: { title: "Prüfen", kind: "form" } }]) {
      h = harness({ transport: answering({ ok: true, result }) });
      expect(await h.client.flow.run("a", "1")).not.toHaveProperty("waitingStep");
      h.close();
    }
  });
});

describe("field errors", () => {
  it("reach the app with rule and bounds, malformed ones do not", async () => {
    const answer = parseRpcResponse({
      ok: false,
      error: {
        code: "invalid_params",
        message_key: "gateway.flow_input_invalid",
        fields: [{ field: "days", rule: "range", min: 1, max: 30, text: "Text of the source" }, { field: "", rule: "required" }, { field: "x", rule: "anything" }, "days"],
      },
    });
    h = harness({ transport: answering(answer) });
    const error = await h.client.flow.start("a", { days: 99 }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ValidationError);
    expect((error as PapaiaStudioError).fields).toEqual([
      { field: "days", rule: "range", min: 1, max: 30 },
      { field: "", rule: "required" },
    ]);
  });

  it("are absent when the platform names none", async () => {
    h = harness({ transport: answering({ ok: false, error: { code: "unavailable", message_key: "gateway.unavailable" } }) });
    const error = await h.client.flow.start("a").catch((e: unknown) => e);
    expect((error as PapaiaStudioError).fields).toBeUndefined();
  });
});

describe("studio.task.complete", () => {
  it("says that a vote counts while others still have to decide", async () => {
    h = harness({ transport: answering({ ok: true, result: { completed: false, task_id: "7", counted: true, votes: 1, quorum: 2 } }) });
    await expect(h.client.task.complete({ decision: "approve" })).resolves.toEqual({ completed: false, taskId: "7", counted: true, votes: 1, quorum: 2 });
  });
});
