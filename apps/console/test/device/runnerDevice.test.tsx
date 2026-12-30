/**
 * Device features in the runner: the photo dialog (S6) and the offline queue
 * (C2), wired through the real bridge and the shell providers.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import type { AppLaunch, Session } from "../../src/api/types";
import { useOffline, OfflineProvider, type OfflineSender } from "../../src/features/offline/OfflineProvider";
import { OfflineStatus } from "../../src/features/offline/OfflineStatus";
import { MemoryQueueStore } from "../../src/features/offline/queue";
import { CaptureDialog } from "../../src/features/runner/CaptureDialog";
import { RunnerView } from "../../src/features/runner/RunnerPage";
import { I18nProvider } from "../../src/i18n";
import { axe, FakeWindow, inKitFrame, json, LAUNCH, nextMessage, type Recorded, renderWithProviders, SESSION } from "../utils";

const HELLO = { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test" };
const FRAME_TOKEN = "f".repeat(43);
const PERSON = "ab".repeat(16);
const PHOTO_ID = "6f1c1f43-3c55-4b52-9d5c-2f1f6f9f6a10";

const MEDIA_LAUNCH: AppLaunch = {
  ...LAUNCH,
  granted_scopes: [...LAUNCH.granted_scopes, "media:photo"],
  media_class: "internal",
  offline_tables: ["checks"],
  session_label_ceiling: "internal",
  // Offline queueing needs a frame that can hold nothing above "internal".
  data_access: LAUNCH.data_access.map((item) => ({ ...item, data_class: "internal" as const })),
};

const PERSON_SESSION = { ...SESSION, person_tag: PERSON } as Session;

async function mount(launch: AppLaunch, rpc: (req: Recorded) => Response, extra: Record<string, unknown> = {}) {
  const shell = new FakeWindow();
  const rendered = renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
    session: PERSON_SESSION,
    pattern: "/a/:slug/*",
    path: "/a/purchase-requests",
    routes: {
      "POST /gw/v1/frames": () => json({ frame: FRAME_TOKEN, expires_at: "2026-11-16T12:00:00Z", label: { class: "public", readers: [] } }, 201),
      "POST /gw/v1/rpc": rpc,
      "POST /gw/v1/security-events": new Response(null, { status: 204 }),
      ...extra,
    },
  });
  const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
  const channel = new MessageChannel();
  const welcome = nextMessage(channel.port1);
  shell.deliver({ data: { ...HELLO, nonce: iframe.name.slice(3) }, source: iframe.contentWindow, ports: [channel.port2] });
  await welcome;
  return { ...rendered, port: channel.port1 };
}

/** The response to request `id`; events the bridge sends in between are skipped. */
function request(port: MessagePort, id: string, method: string, params: unknown): Promise<unknown> {
  const answer = new Promise<unknown>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`no response to ${id}`));
    }, 5000);
    const onMessage = (event: MessageEvent): void => {
      const data = event.data as { type?: string; id?: string };
      if (data.type === "response" && data.id === id) {
        clearTimeout(timer);
        port.removeEventListener("message", onMessage);
        resolve(data);
      }
    };
    port.addEventListener("message", onMessage);
    port.start();
  });
  port.postMessage({ ns: "papaia-studio", type: "request", id, method, params });
  return answer;
}

/** jsdom has no image decoder or canvas: stand-ins that produce a tiny JPEG. */
function stubImagePipeline(): { drawn: { width: number; height: number }[] } {
  const drawn: { width: number; height: number }[] = [];
  vi.stubGlobal("createImageBitmap", () => Promise.resolve({ width: 4000, height: 3000, close: () => undefined }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (this: HTMLCanvasElement) {
    drawn.push({ width: this.width, height: this.height });
    return { drawImage: () => undefined } as unknown as CanvasRenderingContext2D;
  } as never);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((callback: BlobCallback) => {
    callback(new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xdb, 0, 4, 0, 0])], { type: "image/jpeg" }));
  });
  return { drawn };
}

describe("documents in the runner (ADR-0103)", () => {
  it("stores every page in the app's frame and stores none twice after a retry", async () => {
    stubImagePipeline();
    let uploads = 0;
    const { port, calls } = await mount(MEDIA_LAUNCH, () => json({ ok: true, result: null }), {
      "POST /gw/v1/attachments": () => {
        uploads += 1;
        // The second page is lost once.
        if (uploads === 2) return json({ ok: false, error: { code: "unavailable", message_key: "gateway.unavailable" } }, 503);
        return json({ id: `6f1c1f43-3c55-4b52-9d5c-2f1f6f9f6a1${String(uploads)}`, width: 2048, height: 1536, bytes: 8 }, 201);
      },
    });
    const answer = request(port, "d1", "media.document", { max_pages: 2 });
    await screen.findByRole("dialog", { name: "Document for Purchase requests" });
    await userEvent.upload(screen.getByTestId("document-file"), [new File(["1"], "1.png", { type: "image/png" }), new File(["2"], "2.png", { type: "image/png" })]);
    await userEvent.click(await screen.findByRole("button", { name: "Use 2 pages" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be saved");
    await userEvent.click(screen.getByRole("button", { name: "Use 2 pages" }));
    const result = (await answer) as { ok: boolean; result: { pages: { attachment_id: string }[] } };
    expect(result.ok).toBe(true);
    expect(result.result.pages.map((p) => p.attachment_id.slice(-1))).toEqual(["1", "3"]);
    expect(calls.filter((c) => c.url.endsWith("/gw/v1/attachments"))).toHaveLength(3);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("refuses an app without the photo permission before a dialog opens", async () => {
    const { port } = await mount(LAUNCH, () => json({ ok: true, result: null }));
    expect(await request(port, "d1", "media.document", {})).toMatchObject({ ok: false, error: { code: "undeclared" } });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("photo capture in the runner (S6)", () => {
  it("opens the dialog, re-encodes the chosen file and stores it in the app's frame", async () => {
    const { drawn } = stubImagePipeline();
    const { port, calls } = await mount(MEDIA_LAUNCH, () => json({ ok: true, result: null }), {
      "POST /gw/v1/attachments": () => json({ id: PHOTO_ID, width: 1024, height: 768, bytes: 8 }, 201),
    });
    const answer = request(port, "c1", "media.capture", { max_edge: 1024 });
    const dialog = await screen.findByRole("dialog", { name: "Photo for Purchase requests" });
    expect(within(dialog).getByText(/stores it under its own data class: Internal/u)).toBeInTheDocument();
    expect(await axe(dialog)).toHaveNoViolations();

    const file = new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe1])], "IMG_0001.jpg", { type: "image/jpeg" });
    await userEvent.upload(within(dialog).getByTestId("capture-file"), file);
    expect(await within(dialog).findByText("1024 × 768 pixels, location and device data removed")).toBeInTheDocument();
    expect(drawn).toContainEqual({ width: 1024, height: 768 });
    await userEvent.click(within(dialog).getByRole("button", { name: "Use photo" }));

    expect(await answer).toMatchObject({ ok: true, result: { attachment_id: PHOTO_ID, width: 1024, height: 768, mime: "image/jpeg" } });
    const upload = calls.find((c) => c.url === "/gw/v1/attachments");
    expect(upload?.headers).toMatchObject({
      "content-type": "image/jpeg",
      "x-papaia-studio-app": "purchase-requests",
      "x-papaia-studio-version": "rel-7",
      "x-papaia-studio-frame": FRAME_TOKEN,
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "Photo for Purchase requests" })).toBeNull();
    });
    port.close();
  });

  it("answers media_cancelled when the person cancels", async () => {
    const { port } = await mount(MEDIA_LAUNCH, () => json({ ok: true, result: null }));
    const answer = request(port, "c1", "media.capture", {});
    const dialog = await screen.findByRole("dialog", { name: "Photo for Purchase requests" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(await answer).toMatchObject({ ok: false, error: { code: "media_cancelled" } });
    port.close();
  });

  it("passes a refusal of the upload to the app and keeps network trouble in the dialog", async () => {
    stubImagePipeline();
    let status = 503;
    const { port } = await mount(MEDIA_LAUNCH, () => json({ ok: true, result: null }), {
      "POST /gw/v1/attachments": () =>
        status === 503 ? json({ title: "down" }, 503) : json({ ok: false, error: { code: "user_forbidden", message_key: "error.user_forbidden" } }, 403),
    });
    const answer = request(port, "c1", "media.capture", {});
    const dialog = await screen.findByRole("dialog", { name: "Photo for Purchase requests" });
    await userEvent.upload(within(dialog).getByTestId("capture-file"), new File([new Uint8Array([1])], "a.jpg", { type: "image/jpeg" }));
    await userEvent.click(await within(dialog).findByRole("button", { name: "Use photo" }));
    expect(await within(dialog).findByText(/could not be saved/u)).toBeInTheDocument();
    status = 403;
    await userEvent.click(within(dialog).getByRole("button", { name: "Use photo" }));
    expect(await answer).toMatchObject({ ok: false, error: { code: "user_forbidden" } });
    port.close();
  });

  it("refuses an app without the media permission without opening a dialog", async () => {
    const { port, calls } = await mount(LAUNCH, () => json({ ok: true, result: null }));
    expect(await request(port, "c1", "media.capture", {})).toMatchObject({ ok: false, error: { code: "undeclared" } });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls.some((c) => c.url === "/gw/v1/attachments")).toBe(false);
    port.close();
  });
});

describe("capture dialog", () => {
  function renderDialog(getUserMedia: (c: MediaStreamConstraints) => Promise<MediaStream>): void {
    onTestFinished(inKitFrame({ lang: "de", theme: null }));
    render(
      <I18nProvider defaultLocale="de">
        <CaptureDialog request={{ maxEdge: 2048 }} appName="Mängel" className="Intern" onUse={() => Promise.resolve()} onCancel={() => undefined} getUserMedia={getUserMedia} />
      </I18nProvider>,
    );
  }

  it("falls back to the file input when the camera is refused (German)", async () => {
    renderDialog(() => Promise.reject(new DOMException("no", "NotAllowedError")));
    await userEvent.click(await screen.findByRole("button", { name: "Kamera verwenden" }));
    expect(await screen.findByText(/Kamerazugriff wurde nicht erlaubt/u)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Foto auswählen" })).toBeEnabled();
  });

  it("asks for the rear camera without audio and stops it on cancel", async () => {
    const stop = vi.fn();
    const stream = { getTracks: () => [{ stop }] } as unknown as MediaStream;
    const getUserMedia = vi.fn(() => Promise.resolve(stream));
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
    renderDialog(getUserMedia);
    await userEvent.click(await screen.findByRole("button", { name: "Kamera verwenden" }));
    expect(getUserMedia).toHaveBeenCalledWith({ video: { facingMode: { ideal: "environment" } }, audio: false });
    expect(await screen.findByRole("button", { name: "Foto aufnehmen" })).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Kamera beenden" }));
    expect(stop).toHaveBeenCalled();
  });
});

describe("offline queue in the runner (C2)", () => {
  let online = true;
  beforeEach(() => {
    online = true;
    vi.spyOn(window.navigator, "onLine", "get").mockImplementation(() => online);
  });
  afterEach(() => {
    online = true;
  });

  it("queues an insert while offline, shows it, and replays it with an entry id once online", async () => {
    const rpcBodies: unknown[] = [];
    const { port } = await mount(MEDIA_LAUNCH, (req) => {
      rpcBodies.push(req.body);
      return json({ ok: true, result: { ids: ["row-1"] } });
    });
    online = false;
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    const answer = await request(port, "i1", "store.insert", { table: "checks", rows: [{ title: "Leak" }] });
    expect(answer).toMatchObject({ ok: true, result: { ids: [], queued: true } });
    expect(rpcBodies).toEqual([]);
    expect(await screen.findByRole("button", { name: /1 entry waiting to be sent/u })).toBeInTheDocument();

    online = true;
    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() => {
      expect(rpcBodies).toHaveLength(1);
    });
    expect(rpcBodies[0]).toMatchObject({
      method: "store.insert",
      app_id: "app-123",
      params: { table: "checks", rows: [{ title: "Leak" }], offline: { entry_id: expect.any(String) as unknown, label: "internal" } },
    });
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /waiting to be sent/u })).toBeNull();
    });
    port.close();
  });

  it("does not queue tables the app did not declare offline", async () => {
    let sent = 0;
    const { port } = await mount(MEDIA_LAUNCH, () => {
      sent += 1;
      return json({ ok: false, error: { code: "transport_error", message_key: "x" } });
    });
    online = false;
    const answer = await request(port, "i1", "store.insert", { table: "audit", rows: [{ a: 1 }] });
    expect(answer).toMatchObject({ ok: false, error: { code: "transport_error" } });
    expect(sent).toBe(1);
    expect(screen.queryByRole("button", { name: /waiting to be sent/u })).toBeNull();
    port.close();
  });
});

describe("offline replay rules", () => {
  function Probe(): ReactNode {
    const offline = useOffline();
    return (
      <>
        <OfflineStatus />
        <button
          type="button"
          onClick={() => void offline.enqueue({ appId: "app-1", appSlug: "checks", releaseId: "rel-1", table: "checks", rows: [{ a: 1 }], label: "internal" })}
        >
          queue
        </button>
        <button type="button" onClick={() => void offline.flush()}>
          flush
        </button>
        <button type="button" onClick={() => void offline.discardAll("signout")}>
          signout
        </button>
      </>
    );
  }

  function renderProbe(sender: OfflineSender, store = new MemoryQueueStore()) {
    renderWithProviders(
      <OfflineProvider store={store} sender={sender}>
        <Probe />
      </OfflineProvider>,
      { session: PERSON_SESSION },
    );
    return store;
  }

  it("keeps entries on network trouble and discards refused ones with a notice", async () => {
    let answer: { ok: false; error: { code: string; message_key: string } } = { ok: false, error: { code: "transport_error", message_key: "x" } };
    const sender = vi.fn<OfflineSender>(() => Promise.resolve(answer));
    const store = renderProbe(sender);
    await userEvent.click(await screen.findByRole("button", { name: "queue" }));
    const waiting = await screen.findByRole("button", { name: /1 entry waiting/u });
    // The entry may wait for the end of a platform update while the device is online (ADR-0100).
    await userEvent.click(waiting);
    expect(screen.getByText(/^While there is no connection or the platform is being updated.*once the platform accepts them again/u)).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(screen.getByRole("button", { name: "flush" }));
    await waitFor(() => {
      expect(sender).toHaveBeenCalled();
    });
    expect((await store.all()).length).toBe(1);
    answer = { ok: false, error: { code: "offline_not_allowed", message_key: "x" } };
    await userEvent.click(screen.getByRole("button", { name: "flush" }));
    expect(await screen.findByText(/could not be sent and was discarded: the platform refused them/u)).toBeInTheDocument();
    expect(await store.all()).toEqual([]);
  });

  it("keeps entries while the app's storage budget is full (ADR-0118)", async () => {
    const sender = vi.fn<OfflineSender>(() =>
      Promise.resolve({ ok: false, error: { code: "quota_exceeded", message_key: "gateway.storage_quota_exceeded" } }),
    );
    const store = renderProbe(sender);
    await userEvent.click(await screen.findByRole("button", { name: "queue" }));
    await screen.findByRole("button", { name: /1 entry waiting/u });
    await userEvent.click(screen.getByRole("button", { name: "flush" }));
    await waitFor(() => {
      expect(sender).toHaveBeenCalled();
    });
    expect((await store.all()).length).toBe(1);
  });

  it("drops all entries of a stopped app", async () => {
    const sender = vi.fn<OfflineSender>(() => Promise.resolve({ ok: false, error: { code: "killed", message_key: "x" } }));
    const store = renderProbe(sender);
    await userEvent.click(await screen.findByRole("button", { name: "queue" }));
    await userEvent.click(screen.getByRole("button", { name: "queue" }));
    await waitFor(async () => {
      expect((await store.all()).length).toBe(2);
    });
    await userEvent.click(screen.getByRole("button", { name: "flush" }));
    expect(await screen.findByText(/2 saved entries could not be sent and were discarded: the app was stopped/u)).toBeInTheDocument();
    expect(sender).toHaveBeenCalledTimes(1);
    expect(await store.all()).toEqual([]);
  });

  it("empties the device before the frame's sign-out form is sent", async () => {
    const sender = vi.fn<OfflineSender>(() => Promise.resolve({ ok: false, error: { code: "transport_error", message_key: "x" } }));
    const store = renderProbe(sender);
    const form = document.createElement("form");
    form.method = "post";
    form.setAttribute("action", "/auth/logout");
    form.innerHTML = '<button type="submit">Sign out</button>';
    document.body.append(form);
    onTestFinished(() => {
      form.remove();
    });
    await userEvent.click(await screen.findByRole("button", { name: "queue" }));
    await waitFor(async () => {
      expect((await store.all()).length).toBe(1);
    });
    let left: number | undefined;
    const submit = vi.spyOn(HTMLFormElement.prototype, "submit").mockImplementation(() => {
      void store.all().then((entries) => {
        left = entries.length;
      });
    });
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => {
      expect(left).toBe(0);
    });
    expect(submit).toHaveBeenCalledTimes(1);
  });

  it("empties the caches of the origin and keeps no personal place before the sign-out form is sent", async () => {
    const deleted: string[] = [];
    vi.stubGlobal("caches", {
      keys: () => Promise.resolve(["papaia-studio-shell-v4", "other"]),
      delete: (key: string) => (deleted.push(key), Promise.resolve(true)),
    });
    const posted: unknown[] = [];
    Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { controller: { postMessage: (message: unknown) => posted.push(message) } } });
    window.localStorage.setItem("papaia-studio.submit.resume", '{"draftId":"d1","step":"review"}');
    window.localStorage.setItem("papaia-studio.theme", "dark");
    onTestFinished(() => {
      vi.unstubAllGlobals();
      Reflect.deleteProperty(navigator, "serviceWorker");
      window.localStorage.clear();
    });
    renderProbe(vi.fn<OfflineSender>());
    const form = document.createElement("form");
    form.method = "post";
    form.setAttribute("action", "/auth/logout");
    form.innerHTML = '<button type="submit">Sign out</button>';
    document.body.append(form);
    onTestFinished(() => {
      form.remove();
    });
    let cleared: string[] | undefined;
    const submit = vi.spyOn(HTMLFormElement.prototype, "submit").mockImplementation(() => {
      cleared = [...deleted];
    });
    await screen.findByRole("button", { name: "queue" });
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => {
      expect(submit).toHaveBeenCalledTimes(1);
    });
    expect(cleared).toEqual(["papaia-studio-shell-v4", "other"]);
    expect(window.localStorage.getItem("papaia-studio.submit.resume")).toBeNull();
    // A convenience without data stays.
    expect(window.localStorage.getItem("papaia-studio.theme")).toBe("dark");
    // The worker keeps its offline page again.
    expect(posted).toEqual([{ type: "papaia-studio:precache" }]);
  });

  it("never sends another person's entries and discards everything on sign-out", async () => {
    const store = new MemoryQueueStore();
    const sender = vi.fn<OfflineSender>(() => Promise.resolve({ ok: true, result: { ids: ["x"] } }));
    const other = await import("../../src/features/offline/queue").then((m) => new m.OfflineQueue(store));
    await other.enqueue({ person: "cd".repeat(16), appId: "app-1", appSlug: "checks", releaseId: "rel-1", table: "checks", rows: [{ a: 1 }], label: "internal" });
    renderProbe(sender, store);
    expect(await screen.findByText(/they belong to another person/u)).toBeInTheDocument();
    expect(sender).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "queue" }));
    await userEvent.click(screen.getByRole("button", { name: "signout" }));
    await waitFor(async () => {
      expect(await store.all()).toEqual([]);
    }, { timeout: 5000 });
  });
});
