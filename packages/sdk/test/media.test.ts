/**
 * Photo capture through the shell (contract S6, ADR-0042) and the offline
 * insert answer (contract C2), seen from the app and from the bridge.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CaptureOutcome, CaptureRequest, SecurityEvent } from "../src/bridge/index.js";
import { validateParams } from "../src/bridge/index.js";
import { BridgeError, KilledError, MediaCancelledError, ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockTransport } from "../src/mock/index.js";
import { flush, harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

const PHOTO = {
  attachmentId: "0b4c3a5e-6d7f-4a1b-9c2d-3e4f5a6b7c8d",
  width: 2048,
  height: 1536,
  bytes: 181_000,
};

function captureHost(outcome: CaptureOutcome | ((request: CaptureRequest, signal: AbortSignal) => Promise<CaptureOutcome>)) {
  const seen: CaptureRequest[] = [];
  return {
    seen,
    capturePhoto: vi.fn(async (request: CaptureRequest, signal: AbortSignal) => {
      seen.push(request);
      return typeof outcome === "function" ? outcome(request, signal) : outcome;
    }),
  };
}

describe("media.capturePhoto", () => {
  it("asks the shell and returns the stored attachment, never touching the gateway", async () => {
    const host = captureHost({ status: "captured", photo: PHOTO });
    h = harness({ host });
    await expect(h.client.media.capturePhoto({ maxEdge: 1024 })).resolves.toEqual({ ...PHOTO, mime: "image/jpeg" });
    expect(host.seen).toEqual([{ maxEdge: 1024 }]);
    expect(h.transport.calls).toHaveLength(0);
  });

  it("uses a longest edge of 2048 pixels by default", async () => {
    const host = captureHost({ status: "captured", photo: PHOTO });
    h = harness({ host });
    await h.client.media.capturePhoto();
    expect(host.seen).toEqual([{ maxEdge: 2048 }]);
  });

  it("rejects with MediaCancelledError when the person closes the dialog", async () => {
    h = harness({ host: captureHost({ status: "cancelled" }) });
    const error = await h.client.media.capturePhoto().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(MediaCancelledError);
    expect((error as MediaCancelledError).code).toBe("media_cancelled");
  });

  it("maps a missing media permission to ScopeMissingError", async () => {
    h = harness({ host: captureHost({ status: "refused", code: "undeclared" }) });
    await expect(h.client.media.capturePhoto()).rejects.toBeInstanceOf(ScopeMissingError);
  });

  it("maps a kill switch to KilledError and tells the shell once", async () => {
    const onKilled = vi.fn();
    const events: unknown[] = [];
    h = harness({ host: { ...captureHost({ status: "refused", code: "killed" }), onKilled } });
    h.client.on("killed", (data) => events.push(data));
    await expect(h.client.media.capturePhoto()).rejects.toBeInstanceOf(KilledError);
    await flush();
    expect(onKilled).toHaveBeenCalledTimes(1);
    expect(events).toHaveLength(1);
  });

  it("does not let the shell host invent error codes", async () => {
    h = harness({ host: captureHost({ status: "refused", code: "made_up_code" }) });
    const error = await h.client.media.capturePhoto().catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("internal");
  });

  it("answers unsupported when the shell offers no capture dialog", async () => {
    h = harness();
    const error = await h.client.media.capturePhoto().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(BridgeError);
    expect((error as BridgeError).code).toBe("unsupported");
  });

  it("refuses a longest edge outside 640..4096 before the shell sees it", async () => {
    const host = captureHost({ status: "captured", photo: PHOTO });
    const events: SecurityEvent[] = [];
    h = harness({ host: { ...host, onSecurityEvent: (e) => events.push(e) } });
    await expect(h.client.media.capturePhoto({ maxEdge: 100 })).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.media.capturePhoto({ maxEdge: 5000 })).rejects.toBeInstanceOf(ValidationError);
    expect(host.capturePhoto).not.toHaveBeenCalled();
    expect(events.map((e) => e.kind)).toEqual(["invalid_params", "invalid_params"]);
  });

  it("closes the dialog when the app cancels the request", async () => {
    let aborted = false;
    const host = captureHost(
      (_request, signal) =>
        new Promise<CaptureOutcome>((resolve) => {
          signal.addEventListener("abort", () => {
            aborted = true;
            resolve({ status: "cancelled" });
          });
        }),
    );
    h = harness({ host });
    const controller = new AbortController();
    const pending = h.client.media.capturePhoto({ signal: controller.signal }).catch((e: unknown) => e);
    await flush(30);
    controller.abort();
    const error = await pending;
    await flush(30);
    expect((error as BridgeError).code).toBe("cancelled");
    expect(aborted).toBe(true);
  });

  it("can be switched off per app like any shell method", async () => {
    const host = captureHost({ status: "captured", photo: PHOTO });
    h = harness({ host, bridge: { allowedMethods: ["user.me"] } });
    const error = await h.client.media.capturePhoto().catch((e: unknown) => e);
    expect((error as BridgeError).code).toBe("method_not_allowed");
    expect(host.capturePhoto).not.toHaveBeenCalled();
  });
});

describe("media.read", () => {
  it("returns the photo as a JPEG blob through the gateway", async () => {
    const transport = createMockTransport({ scopes: ["media:photo"] });
    const id = transport.addPhoto({ data: btoa("\xff\xd8\xff\xe0JFIF"), width: 4, height: 3 });
    h = harness({ transport });
    const blob = await h.client.media.read(id);
    expect(blob.type).toBe("image/jpeg");
    expect(new Uint8Array(await blob.arrayBuffer()).slice(0, 3)).toEqual(new Uint8Array([0xff, 0xd8, 0xff]));
    expect(transport.calls.map((c) => [c.method, c.params])).toEqual([["media.read", { attachment_id: id }]]);
  });

  it("needs the media permission", async () => {
    const transport = createMockTransport({ scopes: ["store:inspections"] });
    const id = transport.addPhoto({ data: btoa("x"), width: 1, height: 1 });
    h = harness({ transport });
    await expect(h.client.media.read(id)).rejects.toBeInstanceOf(ScopeMissingError);
  });

  it("refuses an id that is not an attachment id without a gateway call", async () => {
    h = harness();
    await expect(h.client.media.read("../../etc/passwd")).rejects.toBeInstanceOf(ValidationError);
    expect(h.transport.calls).toHaveLength(0);
  });
});

describe("store.insert answered by the shell's offline queue", () => {
  it("passes queued: true through to the app", async () => {
    const transport = {
      ...createMockTransport(),
      call: vi.fn(() => Promise.resolve({ ok: true as const, result: { ids: [], queued: true } })),
    };
    h = harness({ transport });
    await expect(h.client.store.insert("handovers", { area: "line-1" })).resolves.toEqual({ ids: [], queued: true });
  });

  it("does not report queued for an ordinary insert", async () => {
    h = harness({ fixtures: { store: { handovers: [] } } });
    const result = await h.client.store.insert("handovers", { area: "line-1" });
    expect(result).toEqual({ ids: ["mock-1"] });
    expect("queued" in result).toBe(false);
  });
});

describe("PDF form reports", () => {
  const form = {
    format: "pdf",
    layout: "form",
    title: "Inspection record",
    sections: [{ heading: "Details", fields: [{ label: "Object", value: "Press 4" }] }],
    attachments: [PHOTO.attachmentId],
  } as const;

  it("validates the form layout in the bridge", () => {
    expect(validateParams("export.create", form, 1024)).toBe(true);
    expect(validateParams("export.create", { ...form, attachments: ["not-an-id"] }, 1024)).toBe(false);
    expect(validateParams("export.create", { ...form, format: "csv" }, 1024)).toBe(false);
    expect(validateParams("export.create", { ...form, table: "inspections" }, 1024)).toBe(false);
    expect(validateParams("export.create", { ...form, sections: [{ heading: "", fields: [] }] }, 1024)).toBe(false);
    expect(validateParams("export.create", { ...form, layout: "poster" }, 1024)).toBe(false);
  });

  it("sends sections and photos to the gateway and hands the file to the shell", async () => {
    const download = vi.fn();
    const transport = {
      ...createMockTransport(),
      call: vi.fn(() =>
        Promise.resolve({
          ok: true as const,
          result: { filename: "inspection.pdf", format: "pdf", size: 1234, download_url: "/gw/v1/exports/x" },
        }),
      ),
    };
    h = harness({ transport, host: { download } });
    await expect(h.client.export.create(form)).resolves.toEqual({ filename: "inspection.pdf", format: "pdf", size: 1234 });
    const [call] = transport.call.mock.calls[0] as unknown as [{ params: unknown }];
    expect(call.params).toEqual(form);
    expect(download).toHaveBeenCalledTimes(1);
  });
});

describe("base64 decoding of photos", () => {
  it("matches the platform decoder and refuses malformed input", async () => {
    const { decodeBase64 } = await import("../src/client.js");
    for (const sample of ["", "f", "fo", "foo", "foob", "fooba", "foobar", "ÿØÿà"]) {
      const encoded = Buffer.from(sample, "latin1").toString("base64");
      expect(Array.from(decodeBase64(encoded))).toEqual(Array.from(Buffer.from(sample, "latin1")));
    }
    expect(() => decodeBase64("abc")).toThrow();
    expect(() => decodeBase64("ab!d")).toThrow();
  });
});
