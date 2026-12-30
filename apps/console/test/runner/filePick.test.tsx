/**
 * `files.pick` through the real runner, app frame and bridge (ADR-0117): the
 * shell's dialog opens and the app gets the receipt, never `unsupported`.
 */
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { AppLaunch } from "../../src/api/types";
import { RunnerView } from "../../src/features/runner/RunnerPage";
import { FakeWindow, json, LAUNCH, nextMessage, renderWithProviders, SESSION } from "../utils";

const FRAME_TOKEN = "f".repeat(43);
const FILE_LAUNCH: AppLaunch = { ...LAUNCH, granted_scopes: [...LAUNCH.granted_scopes, "media:file"], file_class: "internal" };
const RECEIPT = { id: "a".repeat(32), name: "Beleg.pdf", bytes: 13, mime: "application/pdf", status: "clean" };

async function mount(launch: AppLaunch) {
  const shell = new FakeWindow();
  const rendered = renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
    session: SESSION,
    pattern: "/a/:slug/*",
    path: "/a/purchase-requests",
    routes: {
      "POST /gw/v1/frames": () => json({ frame: FRAME_TOKEN, expires_at: "2026-12-31T12:00:00Z", label: { class: "public", readers: [] } }, 201),
      "POST /gw/v1/files": () => json(RECEIPT, 201),
      "POST /gw/v1/security-events": new Response(null, { status: 204 }),
    },
  });
  const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
  const channel = new MessageChannel();
  const welcome = nextMessage(channel.port1);
  shell.deliver({ data: { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test", nonce: iframe.name.slice(3) }, source: iframe.contentWindow, ports: [channel.port2] });
  await welcome;
  return { ...rendered, port: channel.port1 };
}

function request(port: MessagePort, id: string, method: string, params: unknown): Promise<unknown> {
  return new Promise((resolve) => {
    port.addEventListener("message", (event: MessageEvent) => {
      const data = event.data as { type?: string; id?: string };
      if (data.type === "response" && data.id === id) resolve(data);
    });
    port.start();
    port.postMessage({ ns: "papaia-studio", type: "request", id, method, params });
  });
}

describe("files.pick in the runner", () => {
  it("opens the shell's dialog and hands the app the stored file", async () => {
    const { port, calls } = await mount(FILE_LAUNCH);
    const answer = request(port, "p1", "files.pick", {});
    await screen.findByRole("dialog", { name: "File for Purchase requests" });
    await userEvent.upload(screen.getByTestId("file-input"), new File(["%PDF-1.7 test"], "Beleg.pdf", { type: "application/pdf" }));
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(await answer).toMatchObject({
      type: "response",
      id: "p1",
      ok: true,
      result: { attachment_id: RECEIPT.id, name: "Beleg.pdf", bytes: 13, mime: "application/pdf", status: "clean" },
    });
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/gw/v1/files"))).toBe(true);
    port.close();
  });

  it("refuses an app whose launch grants no files as undeclared, not as unsupported", async () => {
    const { port } = await mount(LAUNCH);
    expect(await request(port, "p2", "files.pick", {})).toMatchObject({ ok: false, error: { code: "undeclared" } });
    port.close();
  });
});
