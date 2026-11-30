/**
 * Outbound mail and workflows (contract S12, ADR-0043): `studio.egress.send`
 * passes channel, target and payload to the gateway; the bridge refuses
 * anything that is not a target name or a plain-text mail before the gateway
 * sees it. Apps never name recipients or URLs.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockTransport, type MockTransport } from "../src/mock/index.js";
import { ALL_METHODS } from "../src/protocol.js";
import { harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

describe("egress.send", () => {
  it("is a gateway method of protocol v1", () => {
    expect(ALL_METHODS).toContain("egress.send");
  });

  it("sends a mail to a named target", async () => {
    const transport = createMockTransport({ scopes: ["egress:mail/purchasing-approvals"] });
    h = harness({ transport });
    const mail = { subject: "New purchase request", text: "Request 2026-117\nis waiting." };
    await expect(h.client.egress.send("mail", "purchasing-approvals", mail)).resolves.toEqual({ delivered: true, recipients: 1 });
    expect(transport.calls.map((c) => [c.method, c.params])).toEqual([["egress.send", { channel: "mail", target: "purchasing-approvals", payload: mail }]]);
  });

  it("posts a JSON payload to a workflow target", async () => {
    const transport = createMockTransport({ scopes: ["egress:workflow/n8n-approval"] });
    h = harness({ transport });
    await expect(h.client.egress.send("workflow", "n8n-approval", { request: "2026-117", amount: 1250.5 })).resolves.toEqual({ delivered: true, status: 204 });
  });

  it("needs the declared target", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:mail/other"] }) });
    await expect(h.client.egress.send("mail", "purchasing-approvals", { subject: "s", text: "t" })).rejects.toBeInstanceOf(ScopeMissingError);
  });

  it("refuses addresses, URLs and HTML fields without a gateway call", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["egress:mail/a", "egress:workflow/a"] }) });
    const refused = [
      h.client.egress.send("mail", "someone@example.com", { subject: "s", text: "t" }),
      h.client.egress.send("workflow", "https://evil.example/hook", {}),
      h.client.egress.send("mail", "a", { subject: "s", text: "t", to: "x@evil.example" }),
      h.client.egress.send("mail", "a", { subject: "", text: "t" }),
      h.client.egress.send("mail", "a", { subject: "s", text: "bell\u0007" }),
    ];
    for (const result of refused) {
      await expect(result).rejects.toBeInstanceOf(ValidationError);
    }
    expect(h.transport.calls).toHaveLength(0);
  });

  it("attaches the app's own export: export.create with attach returns a typed id the shell does not download", async () => {
    const download = vi.fn();
    const transport = createMockTransport({ scopes: ["export:csv", "egress:mail/purchasing-approvals"] });
    h = harness({ transport, host: { download } });
    const file = await h.client.export.create({ format: "csv", rows: [{ request: "2026-117" }], filename: "open", attach: true });
    // `exportId` is typed as a string for `attach: true` (no optional chaining needed).
    const id: string = file.exportId;
    expect(id).toMatch(/^[A-Za-z0-9_-]{16,128}$/u);
    expect(file).not.toHaveProperty("download_url");
    expect(download).not.toHaveBeenCalled();
    // `attach` is a shell instruction and never reaches the gateway.
    expect(transport.calls[0]?.params).not.toHaveProperty("attach");
    const mail = { subject: "Open requests", text: "See the attached list.", attachments: [id] };
    await expect(h.client.egress.send("mail", "purchasing-approvals", mail)).resolves.toMatchObject({ delivered: true });
    expect(transport.calls[1]?.params).toEqual({ channel: "mail", target: "purchasing-approvals", payload: mail });
  });

  it("works without a download handler when the export is only attached", async () => {
    h = harness({ transport: createMockTransport({ scopes: ["export:csv"] }) });
    await expect(h.client.export.create({ format: "csv", rows: [], attach: true })).resolves.toMatchObject({ format: "csv" });
    await expect(h.client.export.create({ format: "csv", rows: [] })).rejects.toMatchObject({ code: "unsupported" });
  });

  it("returns no export id for an export handed to the person (the download used it up)", async () => {
    const download = vi.fn();
    h = harness({ transport: createMockTransport({ scopes: ["export:csv"] }), host: { download } });
    const file = await h.client.export.create({ format: "csv", rows: [{ a: 1 }] });
    expect(file).not.toHaveProperty("exportId");
    expect(download).toHaveBeenCalledOnce();
  });

  it("treats a gateway answer without a valid export id as a protocol error", async () => {
    const transport = {
      call: () => Promise.resolve({ ok: true as const, result: { filename: "a.csv", format: "csv", size: 1, download_url: "/gw/v1/exports/x", export_id: "<script>" } }),
    };
    h = harness({ transport: transport as unknown as MockTransport });
    await expect(h.client.export.create({ format: "csv", rows: [], attach: true })).rejects.toMatchObject({ code: "protocol_error" });
  });
});
