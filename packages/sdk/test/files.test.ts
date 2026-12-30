/**
 * Files picked in the shell (ADR-0117), seen from the app and from the bridge.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PickFileOutcome, PickFileRequest, SecurityEvent } from "../src/bridge/index.js";
import { validateParams } from "../src/bridge/index.js";
import type { BridgeError} from "../src/index.js";
import { KilledError, MediaCancelledError, ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { flush, harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const FILE = {
  attachmentId: "0b4c3a5e-6d7f-4a1b-9c2d-3e4f5a6b7c8d",
  name: "Lieferschein März.pdf",
  bytes: 48_213,
  mime: "application/pdf",
  status: "clean" as const,
};

function pickHost(outcome: PickFileOutcome) {
  const seen: PickFileRequest[] = [];
  return {
    seen,
    pickFile: vi.fn((request: PickFileRequest) => {
      seen.push(request);
      return Promise.resolve(outcome);
    }),
  };
}

describe("files.pick", () => {
  it("asks the shell and returns the stored file, never touching the gateway", async () => {
    const host = pickHost({ status: "picked", file: FILE });
    h = harness({ host });
    await expect(h.client.files.pick({ accept: ["pdf", "office"] })).resolves.toEqual(FILE);
    expect(host.seen).toEqual([{ accept: ["pdf", "office"] }]);
    expect(h.transport.calls).toHaveLength(0);
  });

  it("offers every kind by default", async () => {
    const host = pickHost({ status: "picked", file: FILE });
    h = harness({ host });
    await h.client.files.pick();
    expect(host.seen).toEqual([{ accept: [] }]);
  });

  it("rejects with MediaCancelledError when the person closes the dialog", async () => {
    h = harness({ host: pickHost({ status: "cancelled" }) });
    await expect(h.client.files.pick()).rejects.toBeInstanceOf(MediaCancelledError);
  });

  it("maps a missing permission to ScopeMissingError and a kill switch to KilledError", async () => {
    h = harness({ host: pickHost({ status: "refused", code: "undeclared" }) });
    await expect(h.client.files.pick()).rejects.toBeInstanceOf(ScopeMissingError);
    h.close();
    const onKilled = vi.fn();
    h = harness({ host: { ...pickHost({ status: "refused", code: "killed" }), onKilled } });
    await expect(h.client.files.pick()).rejects.toBeInstanceOf(KilledError);
    await flush();
    expect(onKilled).toHaveBeenCalledTimes(1);
  });

  it("passes the gateway's reason for a refused file, and nothing the host invents", async () => {
    h = harness({ host: pickHost({ status: "refused", code: "invalid_params", messageKey: "gateway.file_unsafe" }) });
    const refused = await h.client.files.pick().catch((e: unknown) => e);
    expect(refused).toBeInstanceOf(ValidationError);
    expect((refused as ValidationError).messageKey).toBe("gateway.file_unsafe");
    h.close();
    h = harness({ host: pickHost({ status: "refused", code: "invalid_params", messageKey: "<b>hello</b>" }) });
    const plain = await h.client.files.pick().catch((e: unknown) => e);
    expect((plain as ValidationError).messageKey).toBe("error.invalid_params");
    h.close();
    h = harness({ host: pickHost({ status: "refused", code: "made_up", messageKey: "gateway.file_unsafe" }) });
    const made = await h.client.files.pick().catch((e: unknown) => e);
    expect((made as BridgeError).code).toBe("internal");
    expect((made as BridgeError).messageKey).toBe("error.internal");
  });

  it("answers unsupported when the shell offers no file dialog", async () => {
    h = harness();
    const error = await h.client.files.pick().catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("unsupported");
  });

  it("refuses unknown or repeated kinds before the shell sees them", async () => {
    const host = pickHost({ status: "picked", file: FILE });
    const events: SecurityEvent[] = [];
    h = harness({ host: { ...host, onSecurityEvent: (e) => events.push(e) } });
    await expect(h.client.files.pick({ accept: ["svg" as "pdf"] })).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.files.pick({ accept: ["pdf", "pdf"] })).rejects.toBeInstanceOf(ValidationError);
    expect(host.pickFile).not.toHaveBeenCalled();
    expect(events.map((e) => e.kind)).toEqual(["invalid_params", "invalid_params"]);
  });

  it("refuses a malformed answer of the shell", async () => {
    h = harness({ host: pickHost({ status: "picked", file: { ...FILE, status: "unknown" as "clean" } }) });
    const error = await h.client.files.pick().catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("protocol_error");
  });
});

describe("files.info and files.open", () => {
  it("reads name, size, type and status through the gateway", async () => {
    const transport = createMockTransport({ scopes: ["media:file"] });
    const id = transport.addFile({ name: "plan.xlsx", bytes: 9000, mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
    h = harness({ transport });
    await expect(h.client.files.info(id)).resolves.toEqual({
      attachmentId: id,
      name: "plan.xlsx",
      bytes: 9000,
      mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      status: "clean",
    });
  });

  it("needs the file permission", async () => {
    const transport = createMockTransport({ scopes: ["media:photo"] });
    const id = transport.addFile({ name: "a.pdf", bytes: 1, mime: "application/pdf" });
    h = harness({ transport });
    await expect(h.client.files.info(id)).rejects.toBeInstanceOf(ScopeMissingError);
  });

  it("hands the file to the shell's download and keeps the URL from the app", async () => {
    const download = vi.fn();
    const transport = createMockTransport({ scopes: ["media:file"] });
    const id = transport.addFile({ name: "a.pdf", bytes: 10, mime: "application/pdf" });
    h = harness({ transport, host: { download } });
    const opened = await h.client.files.open(id);
    expect(opened).toEqual({ name: "a.pdf", bytes: 10, mime: "application/pdf" });
    expect(JSON.stringify(opened)).not.toContain("/gw/");
    expect(download).toHaveBeenCalledWith({ url: `/gw/v1/exports/mock-file-${id}`, filename: "a.pdf", format: "file", size: 10 });
  });

  it("does not open a file that is not clean", async () => {
    const transport = createMockTransport({ scopes: ["media:file"] });
    const id = transport.addFile({ name: "a.pdf", bytes: 10, mime: "application/pdf", status: "pending" });
    h = harness({ transport, host: { download: vi.fn() } });
    await expect(h.client.files.open(id)).rejects.toMatchObject({ code: "conflict" });
  });

  it("answers unsupported without a download hook and refuses a malformed answer", async () => {
    const transport = createMockTransport();
    const id = transport.addFile({ name: "a.pdf", bytes: 10, mime: "application/pdf" });
    h = harness({ transport });
    await expect(h.client.files.open(id)).rejects.toMatchObject({ code: "unsupported" });
    expect(transport.calls).toHaveLength(0);
    h.close();
    const bad = { ...createMockTransport(), call: vi.fn(() => Promise.resolve({ ok: true as const, result: { filename: "a.pdf" } })) };
    h = harness({ transport: bad, host: { download: vi.fn() } });
    await expect(h.client.files.open(FILE.attachmentId)).rejects.toMatchObject({ code: "protocol_error" });
  });

  it("validates attachment ids in the bridge", () => {
    expect(validateParams("files.info", { attachment_id: FILE.attachmentId }, 1024)).toBe(true);
    expect(validateParams("files.open", { attachment_id: "../x" }, 1024)).toBe(false);
    expect(validateParams("files.pick", { accept: ["image", "text"] }, 1024)).toBe(true);
    expect(validateParams("files.pick", { accept: "pdf" }, 1024)).toBe(false);
  });
});
