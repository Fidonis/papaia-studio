/**
 * The runner wires the SDK bridge correctly: sandbox attributes, bridge before
 * load, app identity from the launch answer (never from the app), CSRF header,
 * kill switch, session expiry and security event reporting.
 */
import { act, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { RunnerView } from "../src/features/runner/RunnerPage";
import { APP_SANDBOX } from "../src/features/runner/frame";
import { CONFIG, FakeWindow, json, LAUNCH, nextMessage, type Recorded, renderWithProviders, SESSION } from "./utils";

const HELLO = { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test" };

const FRAME_TOKEN = "f".repeat(43);

/** The frame nonce the runner put into the iframe name (`ty:<nonce>`). */
function nonceOf(iframe: HTMLIFrameElement): string {
  expect(iframe.name).toMatch(/^ty:[A-Za-z0-9_-]{32}$/u);
  return iframe.name.slice(3);
}

async function mountRunner(rpc: (req: Recorded) => Response, extraRoutes: Record<string, unknown> = {}, session = SESSION) {
  const shell = new FakeWindow();
  let srcWhenListening: string | null | undefined;
  shell.onAdd = () => {
    srcWhenListening = document.querySelector("iframe")?.getAttribute("src");
  };
  const rendered = renderWithProviders(<RunnerView launch={LAUNCH} messageTarget={shell} />, {
    session,
    pattern: "/a/:slug/*",
    path: "/a/purchase-requests/orders/17?tab=2",
    routes: { "POST /gw/v1/frames": () => json({ frame: FRAME_TOKEN, expires_at: "2026-11-14T12:00:00Z", label: { class: "public", readers: [] } }, 201), "POST /gw/v1/rpc": rpc, "POST /gw/v1/security-events": new Response(null, { status: 204 }), ...extraRoutes },
  });
  const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
  const channel = new MessageChannel();
  const welcome = nextMessage(channel.port1);
  shell.deliver({ data: { ...HELLO, nonce: nonceOf(iframe) }, source: iframe.contentWindow, ports: [channel.port2] });
  expect(await welcome).toMatchObject({ ns: "papaia-studio", type: "welcome", protocol: 1 });
  return { ...rendered, iframe, port: channel.port1, shell, srcWhenListening: () => srcWhenListening };
}

function request(port: MessagePort, id: string, method: string, params: unknown, extra: Record<string, unknown> = {}): Promise<unknown> {
  const answer = nextMessage(port);
  port.postMessage({ ns: "papaia-studio", type: "request", id, method, params, ...extra });
  return answer;
}

describe("runner bridge wiring", () => {
  it("creates a sandboxed iframe on the user-content origin after the bridge listens", async () => {
    const { iframe, srcWhenListening, port } = await mountRunner(() => json({ ok: true, result: null }));
    expect(iframe.getAttribute("sandbox")).toBe(APP_SANDBOX);
    expect(iframe.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(iframe.getAttribute("allow")).toContain("camera 'none'");
    expect(iframe.getAttribute("src")).toBe(`${CONFIG.usercontentOrigin}${LAUNCH.bundle_path ?? ""}#/orders/17?tab=2`);
    // The bridge was listening before the iframe got its src.
    expect(srcWhenListening()).toBeNull();
    port.close();
  });

  it("forwards calls to the gateway with shell identity and CSRF, ignoring identity fields from the app", async () => {
    document.cookie = "ty_csrf=cookie-token";
    const { port, calls } = await mountRunner(() => json({ ok: true, result: { rows: [], next_page_token: null } }));
    const answer = await request(port, "r1", "store.query", { table: "requests" }, { app_id: "evil", version: "evil" });
    expect(answer).toMatchObject({ type: "response", id: "r1", ok: true, result: { rows: [] } });
    const rpc = calls.find((c) => c.url === "/gw/v1/rpc");
    expect(rpc?.headers["x-papaia-studio-csrf"]).toBe("cookie-token");
    expect(rpc?.init).toMatchObject({ credentials: "same-origin", mode: "same-origin", redirect: "error" });
    expect(rpc?.body).toMatchObject({ v: 1, id: "r1", app_id: "app-123", app_slug: "purchase-requests", version: "rel-7", method: "store.query" });
    // Every call carries the frame of this iframe, created once (ADR-0030).
    expect(rpc?.body).toMatchObject({ frame: FRAME_TOKEN });
    await request(port, "r2", "app.info", {});
    expect(calls.filter((c) => c.url === "/gw/v1/frames")).toHaveLength(1);
    expect(calls.find((c) => c.url === "/gw/v1/frames")?.body).toEqual({ app_slug: "purchase-requests", version: "rel-7" });
    port.close();
  });

  it("falls back to the session CSRF token when no cookie is readable", async () => {
    const { port, calls } = await mountRunner(() => json({ ok: true, result: null }));
    await request(port, "r1", "app.info", {});
    expect(calls.find((c) => c.url === "/gw/v1/rpc")?.headers["x-papaia-studio-csrf"]).toBe("csrf-from-session");
    port.close();
  });

  it("shows the kill notice when the gateway reports a kill switch", async () => {
    const { port } = await mountRunner(() => json({ ok: false, error: { code: "killed", message_key: "error.killed" } }));
    const events: unknown[] = [];
    port.addEventListener("message", (e: MessageEvent) => events.push(e.data));
    await request(port, "r1", "data.call", { connector: "erp", tool: "get_order", args: {} });
    expect(await screen.findByRole("heading", { name: "Purchase requests is paused" })).toBeInTheDocument();
    expect(screen.queryByTitle("App: Purchase requests")).toBeNull();
    port.close();
  });

  it("offers Flow's page for the delegation in a new tab until a start goes through", async () => {
    let granted = false;
    const refusal = { code: "downstream_denied", message_key: "gateway.flow_delegation_required", reason_codes: ["flow_delegation_required"] };
    const { port, container } = await mountRunner(() => json(granted ? { ok: true, result: { delivered: true, run_id: "42" } } : { ok: false, error: refusal }), {
      "GET /gw/v1/flow/delegation": { url: "https://flow.example.com/delegation" },
    });
    const send = (id: string): Promise<unknown> => request(port, id, "egress.send", { channel: "flow", target: "leave", payload: {} });
    expect(await send("r1")).toMatchObject({ ok: false });
    const link = await screen.findByRole("link", { name: "Grant the delegation" });
    expect(link).toHaveAttribute("href", "https://flow.example.com/delegation");
    // This tab holds the entries: it is never left.
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(container.querySelector("iframe")).not.toBeNull();
    granted = true;
    await send("r2");
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Grant the delegation" })).toBeNull();
    });
    port.close();
  });

  it("shows no way to the delegation the platform does not list", async () => {
    const refusal = { code: "downstream_denied", message_key: "gateway.flow_delegation_required" };
    const { port, calls } = await mountRunner(() => json({ ok: false, error: refusal }), { "GET /gw/v1/flow/delegation": { url: null } });
    await request(port, "r1", "egress.send", { channel: "flow", target: "leave", payload: {} });
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/gw/v1/flow/delegation")).toBe(true);
    });
    expect(screen.queryByRole("link", { name: "Grant the delegation" })).toBeNull();
    port.close();
  });

  it("switches the console to sign-in when the session expired", async () => {
    const { port } = await mountRunner(() => json({ title: "expired" }, 401));
    const answer = await request(port, "r1", "user.me", {});
    expect(answer).toMatchObject({ ok: false, error: { code: "session_expired" } });
    expect(await screen.findByText(/Your session has expired/u)).toBeInTheDocument();
    port.close();
  });

  it("writes into a connection only after the shell's dialog, then shows the receipt with undo", async () => {
    const token = "c".repeat(60);
    const undoToken = "u".repeat(60);
    const rpc = (req: Recorded): Response => {
      const body = req.body as { confirm?: string; params: { tool: string } };
      if (body.confirm === undefined) {
        return json({
          ok: false,
          error: {
            code: "confirmation_required",
            message_key: "gateway.confirmation_required",
            confirmation: { connection: "paperless", function: "Set tag", object: "D7", class: "reversible", affects: [], token, expires_in: 60 },
          },
        });
      }
      return json({
        ok: true,
        result: { tagged: true },
        receipt: { executed_at: "2026-11-23T10:05:00+00:00", id: "dec-42", ...(body.confirm === token ? { undo: { tool: "remove_tag", token: undoToken, expires_in: 15 } } : {}) },
      });
    };
    const { port, calls } = await mountRunner(rpc);
    const answer = request(port, "w1", "data.call", { connector: "paperless", tool: "set_tag", args: { document_id: "D7" } });
    const dialog = await screen.findByRole("dialog", { name: "Confirm change in paperless" });
    // Nothing reached the source while the dialog is open: one call, without a token.
    expect(calls.filter((c) => c.url === "/gw/v1/rpc").map((c) => (c.body as { confirm?: string }).confirm)).toEqual([undefined]);
    expect(dialog).toHaveTextContent("D7");
    act(() => {
      screen.getByRole("button", { name: "Carry out" }).click();
    });
    expect(await answer).toEqual({ ns: "papaia-studio", type: "response", id: "w1", ok: true, result: { tagged: true } });
    expect(await screen.findByText(/Reference: dec-42/u)).toBeInTheDocument();
    act(() => {
      screen.getByRole("button", { name: "Undo" }).click();
    });
    expect(await screen.findByText("Undone.")).toBeInTheDocument();
    const sent = calls.filter((c) => c.url === "/gw/v1/rpc").map((c) => c.body as { confirm?: string; params: { tool: string } });
    expect(sent.map((b) => [b.params.tool, b.confirm])).toEqual([
      ["set_tag", undefined],
      ["set_tag", token],
      ["remove_tag", undoToken],
    ]);
    port.close();
  });

  it("sends no write when the person cancels the dialog", async () => {
    const rpc = (): Response =>
      json({
        ok: false,
        error: {
          code: "confirmation_required",
          message_key: "gateway.confirmation_required",
          confirmation: { connection: "paperless", function: "Delete document", object: "D7", class: "final", affects: [], token: "c".repeat(60), expires_in: 60 },
        },
      });
    const { port, calls } = await mountRunner(rpc);
    const answer = request(port, "w2", "data.call", { connector: "paperless", tool: "delete_document", args: { document_id: "D7" } });
    await screen.findByRole("dialog", { name: "Delete “D7”?" });
    act(() => {
      screen.getByRole("button", { name: "Cancel" }).click();
    });
    expect(await answer).toMatchObject({ ok: false, error: { code: "confirmation_required" } });
    expect(calls.filter((c) => c.url === "/gw/v1/rpc")).toHaveLength(1);
    port.close();
  });

  it("shows app notifications prefixed with the app name", async () => {
    const { port } = await mountRunner(() => json({ ok: true, result: null }));
    await request(port, "n1", "ui.notify", { message: "Saved", level: "success" });
    expect(await screen.findByText("Purchase requests: Saved")).toBeInTheDocument();
    port.close();
  });

  it("reports refused methods as security events without payload", async () => {
    const { port, calls } = await mountRunner(() => json({ ok: true, result: null }));
    const answer = await request(port, "x1", "fs.readSecrets", { secret: "do-not-log" });
    expect(answer).toMatchObject({ ok: false, error: { code: "method_not_allowed" } });
    await waitFor(() => {
      expect(calls.some((c) => c.url === "/gw/v1/security-events")).toBe(true);
    });
    const event = calls.find((c) => c.url === "/gw/v1/security-events");
    expect(event?.body).toEqual({ kind: "method_not_allowed", method: null, app_slug: "purchase-requests", version: "rel-7" });
    expect(JSON.stringify(event?.body)).not.toContain("do-not-log");
    port.close();
  });

  it("ignores a hello from a window that is not the app iframe", async () => {
    const shell = new FakeWindow();
    renderWithProviders(<RunnerView launch={LAUNCH} messageTarget={shell} />, {
      pattern: "/a/:slug/*",
      path: "/a/purchase-requests",
      routes: { "POST /gw/v1/security-events": new Response(null, { status: 204 }) },
    });
    await screen.findByTitle("App: Purchase requests");
    const channel = new MessageChannel();
    shell.deliver({ data: HELLO, source: {}, ports: [channel.port2] });
    await expect(nextMessage(channel.port1, 100)).rejects.toThrow("no message");
    channel.port1.close();
  });

  it("refuses a bundle path outside the app-host layout", async () => {
    renderWithProviders(<RunnerView launch={{ ...LAUNCH, bundle_path: "//evil.test/x" }} messageTarget={new FakeWindow()} />, {
      pattern: "/a/:slug/*",
      path: "/a/purchase-requests",
    });
    expect(await screen.findByText("The app files could not be loaded safely. Please report the problem.")).toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("refuses a hello without the frame nonce and keeps the handshake for the real one", async () => {
    const shell = new FakeWindow();
    const { calls } = renderWithProviders(<RunnerView launch={LAUNCH} messageTarget={shell} />, {
      pattern: "/a/:slug/*",
      path: "/a/purchase-requests",
      routes: { "POST /gw/v1/security-events": new Response(null, { status: 204 }) },
    });
    const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
    const forged = new MessageChannel();
    shell.deliver({ data: HELLO, source: iframe.contentWindow, ports: [forged.port2] });
    await expect(nextMessage(forged.port1, 100)).rejects.toThrow("no message");
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/gw/v1/security-events")?.body).toMatchObject({ kind: "handshake_mismatch" });
    });
    const real = new MessageChannel();
    const welcome = nextMessage(real.port1);
    shell.deliver({ data: { ...HELLO, nonce: nonceOf(iframe) }, source: iframe.contentWindow, ports: [real.port2] });
    expect(await welcome).toMatchObject({ type: "welcome" });
    forged.port1.close();
    real.port1.close();
  });

  it("binds the handshake to the released bundle", async () => {
    const digest = "c".repeat(64);
    const launch = { ...LAUNCH, bundle_path: `/a/default/${digest}/index.html` };
    const shell = new FakeWindow();
    renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
      pattern: "/a/:slug/*",
      path: "/a/purchase-requests",
      routes: { "POST /gw/v1/security-events": new Response(null, { status: 204 }) },
    });
    const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
    const nonce = nonceOf(iframe);
    const elsewhere = new MessageChannel();
    shell.deliver({ data: { ...HELLO, nonce, bundle: `default/${"d".repeat(64)}` }, source: iframe.contentWindow, ports: [elsewhere.port2] });
    await expect(nextMessage(elsewhere.port1, 100)).rejects.toThrow("no message");
    const real = new MessageChannel();
    const welcome = nextMessage(real.port1);
    shell.deliver({ data: { ...HELLO, nonce, bundle: `default/${digest}` }, source: iframe.contentWindow, ports: [real.port2] });
    expect(await welcome).toMatchObject({ type: "welcome" });
    elsewhere.port1.close();
    real.port1.close();
  });

  it("forwards prelude reports of blocked APIs to the security event log", async () => {
    const { iframe, shell, calls, port } = await mountRunner(() => json({ ok: true, result: null }));
    shell.deliver({
      data: { ns: "papaia-studio", type: "report", kind: "blocked_api", api: "RTCPeerConnection", nonce: nonceOf(iframe) },
      source: iframe.contentWindow,
    });
    await waitFor(() => {
      expect(calls.find((c) => c.url === "/gw/v1/security-events")?.body).toEqual({
        kind: "blocked_api",
        method: null,
        app_slug: "purchase-requests",
        version: "rel-7",
        api: "RTCPeerConnection",
      });
    });
    port.close();
  });

  it("asks before opening an allowlisted link and never opens a blocked one", async () => {
    const opened: unknown[] = [];
    const spy = vi.spyOn(window, "open").mockImplementation((...args: unknown[]) => {
      opened.push(args);
      return null;
    });
    try {
      const shell = new FakeWindow();
      const launch = { ...LAUNCH, link_policy: { allow_hosts: ["docs.example.com", "not a host"], allow_unlisted: false } };
      const { calls } = renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
        pattern: "/a/:slug/*",
        path: "/a/purchase-requests",
        routes: { "POST /gw/v1/security-events": new Response(null, { status: 204 }) },
      });
      const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
      const channel = new MessageChannel();
      const welcome = nextMessage(channel.port1);
      shell.deliver({ data: { ...HELLO, nonce: nonceOf(iframe) }, source: iframe.contentWindow, ports: [channel.port2] });
      await welcome;
      const port = channel.port1;

      const blocked = request(port, "l1", "ui.openLink", { url: "https://exfil.example/?d=secret" });
      expect(await screen.findByRole("heading", { name: "Link not allowed" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Open in new tab" })).toBeNull();
      screen.getByRole("button", { name: "Close" }).click();
      expect(await blocked).toMatchObject({ ok: true, result: { opened: false } });

      const allowed = request(port, "l2", "ui.openLink", { url: "https://docs.example.com/manual?p=2", reason: "Manual" });
      expect(await screen.findByRole("heading", { name: "Open external link?" })).toBeInTheDocument();
      expect(screen.getByText("https://docs.example.com/manual?p=2")).toBeInTheDocument();
      expect(screen.getByText("Manual")).toBeInTheDocument();
      screen.getByRole("button", { name: "Open in new tab" }).click();
      expect(await allowed).toMatchObject({ ok: true, result: { opened: true } });
      expect(opened).toEqual([["https://docs.example.com/manual?p=2", "_blank", "noopener,noreferrer"]]);
      await waitFor(() => {
        const kinds = calls.filter((c) => c.url === "/gw/v1/security-events").map((c) => c.body as { kind: string; host?: string });
        expect(kinds).toEqual([
          expect.objectContaining({ kind: "link_blocked", host: "exfil.example" }),
          expect.objectContaining({ kind: "link_opened", host: "docs.example.com" }),
        ]);
      });
      port.close();
    } finally {
      spy.mockRestore();
    }
  });

  it("narrows links and refuses the clipboard once the app has read data (ADR-0031)", async () => {
    const opened: unknown[] = [];
    const spy = vi.spyOn(window, "open").mockImplementation((...args: unknown[]) => {
      opened.push(args);
      return null;
    });
    const writes: string[] = [];
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: (text: string) => { writes.push(text); return Promise.resolve(); } } });
    Object.defineProperty(navigator, "userActivation", { configurable: true, value: { isActive: true } });
    try {
      const shell = new FakeWindow();
      const launch = { ...LAUNCH, link_policy: { allow_hosts: ["docs.example.com", "*.wiki.example.com"], allow_unlisted: true } };
      const { calls } = renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
        pattern: "/a/:slug/*",
        path: "/a/purchase-requests",
        routes: {
          "POST /gw/v1/frames": () => json({ frame: FRAME_TOKEN, expires_at: "2026-11-14T12:00:00Z", label: { class: "public", readers: [] } }, 201),
          "POST /gw/v1/rpc": () => json({ ok: true, result: { rows: [{ salary: 5000 }], next_page_token: null } }),
          "POST /gw/v1/security-events": new Response(null, { status: 204 }),
        },
      });
      const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
      const channel = new MessageChannel();
      const welcome = nextMessage(channel.port1);
      shell.deliver({ data: { ...HELLO, nonce: nonceOf(iframe) }, source: iframe.contentWindow, ports: [channel.port2] });
      await welcome;
      const port = channel.port1;

      // Before any data call the app knows nothing: copying after a click works.
      expect(await request(port, "c1", "ui.copy", { text: "hello" })).toMatchObject({ ok: true });
      expect(writes).toEqual(["hello"]);

      expect(await request(port, "d1", "data.call", { connector: "erp", tool: "get_order", args: {} })).toMatchObject({ ok: true });

      // The app's ceiling is "personal": the clipboard is closed now.
      expect(await request(port, "c2", "ui.copy", { text: "salary 5000" })).toMatchObject({ ok: false });
      expect(writes).toEqual(["hello"]);

      // An allowlisted host opens only at its origin.
      const narrowed = request(port, "l1", "ui.openLink", { url: "https://docs.example.com/x?salary=5000" });
      expect(await screen.findByText("https://docs.example.com/x?salary=5000")).toBeInTheDocument();
      (await screen.findByRole("button", { name: "Open in new tab" })).click();
      expect(await narrowed).toMatchObject({ ok: true, result: { opened: true } });
      expect(opened).toEqual([["https://docs.example.com/", "_blank", "noopener,noreferrer"]]);

      // Wildcard hosts would carry data in the sub-domain: refused.
      const wildcard = request(port, "l2", "ui.openLink", { url: "https://c2FsYXJ5.wiki.example.com/" });
      expect(await screen.findByRole("heading", { name: "Link not allowed" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Open in new tab" })).toBeNull();
      screen.getByRole("button", { name: "Close" }).click();
      expect(await wildcard).toMatchObject({ ok: true, result: { opened: false } });
      expect(opened).toHaveLength(1);
      await waitFor(() => {
        const events = calls.filter((c) => c.url === "/gw/v1/security-events").map((c) => c.body as { kind: string; host?: string });
        expect(events).toContainEqual(expect.objectContaining({ kind: "link_blocked", host: "c2fsyxj5.wiki.example.com" }));
      });
      port.close();
    } finally {
      spy.mockRestore();
      Reflect.deleteProperty(navigator, "userActivation");
      Reflect.deleteProperty(navigator, "clipboard");
    }
  });

  it("reports a frame navigation that the shell's frame-src stopped", async () => {
    const { calls, port } = await mountRunner(() => json({ ok: true, result: null }));
    const violation = new Event("securitypolicyviolation") as Event & { effectiveDirective: string };
    Object.defineProperty(violation, "effectiveDirective", { value: "frame-src" });
    document.dispatchEvent(violation);
    const other = new Event("securitypolicyviolation");
    Object.defineProperty(other, "effectiveDirective", { value: "img-src" });
    document.dispatchEvent(other);
    await waitFor(() => {
      expect(calls.filter((c) => c.url === "/gw/v1/security-events").map((c) => (c.body as { kind: string }).kind)).toEqual(["frame_navigation"]);
    });
    port.close();
  });

  it("keeps a kiosk session alive while the person works inside the frame (UI-02)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setInterval", "clearInterval", "Date"] });
    try {
      const kiosk = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 30, max_session_minutes: 60 } };
      const { port } = await mountRunner(() => json({ ok: true, result: null }), {}, kiosk);
      const second = async (): Promise<void> => {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(1000);
        });
      };
      // 45 seconds of taps inside the frame: the prelude sends an activity signal every 5 seconds.
      for (let s = 0; s < 45; s += 1) {
        if (s % 5 === 0) port.postMessage({ ns: "papaia-studio", type: "activity" });
        await second();
        expect(screen.queryByRole("alertdialog")).toBeNull();
      }
      // Nothing more from the frame: the warning comes after the idle period less 20 seconds.
      for (let s = 0; s < 15 && screen.queryByRole("alertdialog") === null; s += 1) await second();
      expect(await screen.findByRole("alertdialog", { name: "Session ending soon" })).toBeInTheDocument();
      port.close();
    } finally {
      vi.useRealTimers();
    }
  });

  it("answers nothing to an activity signal and forwards nothing to the gateway", async () => {
    const { port, calls } = await mountRunner(() => json({ ok: true, result: null }));
    const seen: unknown[] = [];
    port.addEventListener("message", (e: MessageEvent) => seen.push(e.data));
    port.postMessage({ ns: "papaia-studio", type: "activity", detail: "keydown a" });
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(seen).toEqual([]);
    expect(calls.filter((c) => c.url === "/gw/v1/rpc" || c.url === "/gw/v1/security-events")).toEqual([]);
    port.close();
  });
});
