/**
 * Voice input of the shell (ADR-0090): the recording dialog through the real
 * bridge, the recorder's release of the microphone, and reading aloud with
 * voices of the device only.
 */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../../src/api/http";
import type { AppLaunch, Session } from "../../src/api/types";
import { SESSION_ENDING } from "../../src/features/kiosk/idle";
import { levelOf } from "../../src/features/runner/recorder";
import { RunnerView } from "../../src/features/runner/RunnerPage";
import { speakLocally, speechRefusal } from "../../src/features/runner/speech";
import { axe, FakeWindow, json, LAUNCH, nextMessage, type Recorded, renderWithProviders, SESSION } from "../utils";

const FRAME_TOKEN = "f".repeat(43);
const VOICE_LAUNCH: AppLaunch = { ...LAUNCH, granted_scopes: [...LAUNCH.granted_scopes, "media:speech"] };
const TITLE = "Voice input for Purchase requests";

class FakeRecorder extends EventTarget {
  static last: FakeRecorder | undefined;
  static isTypeSupported = (type: string): boolean => type.startsWith("audio/webm");
  state = "inactive";
  readonly mimeType: string;

  constructor(readonly stream: MediaStream, options: MediaRecorderOptions) {
    super();
    this.mimeType = options.mimeType ?? "";
    FakeRecorder.last = this;
  }

  start(): void {
    this.state = "recording";
  }

  stop(): void {
    this.state = "inactive";
    queueMicrotask(() => {
      this.dispatchEvent(Object.assign(new Event("dataavailable"), { data: new Blob(["sound"]) }));
      this.dispatchEvent(new Event("stop"));
    });
  }
}

/** Added to the clock of the page, for the pause after a declined request. */
let passed = 0;
/** Presses "Start recording" once the dialog takes it: not in its first moment. */
async function start(): Promise<void> {
  const button = await screen.findByRole("button", { name: "Start recording" });
  await waitFor(() => {
    expect(button).not.toHaveAttribute("aria-disabled");
  });
  await userEvent.click(button);
}

const stopTrack = vi.fn();
const getUserMedia = vi.fn<(c: MediaStreamConstraints) => Promise<MediaStream>>();
let visibility: DocumentVisibilityState = "visible";

function setVisibility(state: DocumentVisibilityState): void {
  visibility = state;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

beforeEach(() => {
  visibility = "visible";
  passed = 0;
  const now = performance.now.bind(performance);
  vi.spyOn(performance, "now").mockImplementation(() => now() + passed);
  stopTrack.mockReset();
  getUserMedia.mockReset();
  getUserMedia.mockImplementation(() => Promise.resolve({ getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream));
  FakeRecorder.last = undefined;
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia } });
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
});

afterEach(() => {
  Reflect.deleteProperty(navigator, "mediaDevices");
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function mount(launch: AppLaunch, speech: (req: Recorded) => Response | Promise<Response>, session: Session = SESSION) {
  const shell = new FakeWindow();
  const rendered = renderWithProviders(<RunnerView launch={launch} messageTarget={shell} />, {
    session,
    pattern: "/a/:slug/*",
    path: "/a/purchase-requests",
    routes: {
      "POST /gw/v1/frames": () => json({ frame: FRAME_TOKEN, expires_at: "2026-11-16T12:00:00Z", label: { class: "public", readers: [] } }, 201),
      "POST /gw/v1/speech": speech,
      "POST /gw/v1/security-events": new Response(null, { status: 204 }),
    },
  });
  const iframe = await screen.findByTitle<HTMLIFrameElement>("App: Purchase requests");
  const channel = new MessageChannel();
  const welcome = nextMessage(channel.port1);
  shell.deliver({ data: { ns: "papaia-studio", type: "hello", protocols: [1], sdk: "test", nonce: iframe.name.slice(3) }, source: iframe.contentWindow, ports: [channel.port2] });
  await welcome;
  return { ...rendered, port: channel.port1, iframe };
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

const heard = (): Response => json({ text: " Status offen ", language: "de" });

/** A shared CI runner can take longer than the default second to run the effect that moves focus. */
const FOCUS_WAIT = { timeout: 5000 };

describe("recording dialog", () => {
  it("records only after the button, sends the audio in the app's frame and gives the app text", async () => {
    const { port, calls, iframe } = await mount(VOICE_LAUNCH, heard);
    const answer = request(port, "l1", "media.listen", { language: "de", max_seconds: 20 });
    const dialog = await screen.findByRole("dialog", { name: TITLE });
    expect(getUserMedia).not.toHaveBeenCalled();
    // Focus moves in an effect after the dialog is shown; a busy machine runs it a moment later.
    await waitFor(() => {
      expect(within(dialog).getByRole("heading", { name: TITLE })).toHaveFocus();
    }, FOCUS_WAIT);
    expect(within(dialog).getByRole("status")).toHaveTextContent("at most 20 seconds");
    expect(await axe(dialog)).toHaveNoViolations();

    await start();
    const stop = await within(dialog).findByRole("button", { name: "Stop recording" });
    await waitFor(() => {
      expect(stop).toHaveFocus();
    }, FOCUS_WAIT);
    expect(within(dialog).getByRole("status")).toHaveTextContent("Recording");
    expect(getUserMedia).toHaveBeenCalledWith(expect.objectContaining({ video: false }));
    expect(stopTrack).not.toHaveBeenCalled();
    await userEvent.click(stop);

    expect(await answer).toMatchObject({ ok: true, result: { text: "Status offen", language: "de" } });
    expect(stopTrack).toHaveBeenCalled();
    const sent = calls.find((c) => c.url.startsWith("/gw/v1/speech"));
    expect(sent?.url).toBe("/gw/v1/speech");
    expect(sent?.headers).toMatchObject({
      "content-type": "audio/webm",
      "x-papaia-studio-language": "de",
      "x-papaia-studio-app": "purchase-requests",
      "x-papaia-studio-version": "rel-7",
      "x-papaia-studio-frame": FRAME_TOKEN,
    });
    expect(sent?.init.body).toBeInstanceOf(Blob);
    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull();
    });
    expect(iframe.getAttribute("allow")).toContain("microphone 'none'");
    port.close();
  });

  it("does not record because of a key that was meant for the app", async () => {
    const { port } = await mount(VOICE_LAUNCH, heard);
    void request(port, "l1", "media.listen", {});
    await screen.findByRole("dialog", { name: TITLE });
    // Somebody types in the app while it asks: a space, Enter, another space.
    await userEvent.keyboard(" {Enter} ");
    expect(getUserMedia).not.toHaveBeenCalled();
    // The start button takes no press in the first moment and none from a held key.
    const button = screen.getByRole("button", { name: "Start recording" });
    expect(button).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(button);
    expect(getUserMedia).not.toHaveBeenCalled();
    await waitFor(() => {
      expect(button).not.toHaveAttribute("aria-disabled");
    });
    expect(fireEvent.keyDown(button, { key: " ", repeat: true })).toBe(false);
    expect(fireEvent.keyDown(button, { key: " " })).toBe(true);
    await userEvent.click(button);
    expect(getUserMedia).toHaveBeenCalledOnce();
    port.close();
  });

  it("does not come back right after the person closed it, and not without anybody having done something", async () => {
    const { port } = await mount(VOICE_LAUNCH, heard);
    void request(port, "l1", "media.listen", {});
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await request(port, "l2", "media.listen", {})).toMatchObject({ error: { code: "media_cancelled" } });
    expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull();
    passed += 2000;
    Object.defineProperty(navigator, "userActivation", { configurable: true, value: { isActive: false } });
    expect(await request(port, "l3", "media.listen", {})).toMatchObject({ error: { code: "media_cancelled" } });
    Reflect.deleteProperty(navigator, "userActivation");
    void request(port, "l4", "media.listen", {});
    expect(await screen.findByRole("dialog", { name: TITLE })).toBeInTheDocument();
    port.close();
  });

  it("the device does not speak into an open recording", async () => {
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", Object.assign(new EventTarget(), { getVoices: () => [], cancel: vi.fn(), speak }));
    const { port } = await mount(VOICE_LAUNCH, heard);
    const first = request(port, "l1", "media.listen", {});
    await start();
    await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await first;
    void request(port, "l2", "media.listen", {});
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    expect(await request(port, "s1", "ui.speak", { text: "words of the app" })).toMatchObject({ ok: true, result: { spoken: false } });
    expect(speak).not.toHaveBeenCalled();
    port.close();
  });

  it("stops by itself at the limit", async () => {
    const { port } = await mount(VOICE_LAUNCH, heard);
    const answer = request(port, "l1", "media.listen", { max_seconds: 1 });
    await start();
    expect(await answer).toMatchObject({ ok: true });
    expect(stopTrack).toHaveBeenCalled();
    port.close();
  });

  it("releases the microphone and tells the app when the person cancels", async () => {
    const { port, calls } = await mount(VOICE_LAUNCH, heard);
    const answer = request(port, "l1", "media.listen", {});
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await answer).toMatchObject({ ok: false, error: { code: "media_cancelled" } });
    expect(stopTrack).toHaveBeenCalled();
    expect(calls.some((c) => c.url.startsWith("/gw/v1/speech"))).toBe(false);
    port.close();
  });

  it("releases a microphone that arrives after cancelling", async () => {
    let grant: (stream: MediaStream) => void = () => undefined;
    getUserMedia.mockImplementation(() => new Promise((resolve) => (grant = resolve)));
    const { port } = await mount(VOICE_LAUNCH, heard);
    const answer = request(port, "l1", "media.listen", {});
    await start();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await answer;
    grant({ getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream);
    await waitFor(() => {
      expect(stopTrack).toHaveBeenCalledOnce();
    });
    expect(FakeRecorder.last).toBeUndefined();
    port.close();
  });

  it("discards the recording when the page is hidden", async () => {
    const { port, calls } = await mount(VOICE_LAUNCH, heard);
    void request(port, "l1", "media.listen", {});
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    setVisibility("hidden");
    expect(stopTrack).toHaveBeenCalled();
    expect(await screen.findByText(/no longer visible/u)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start recording" })).toBeInTheDocument();
    expect(calls.some((c) => c.url.startsWith("/gw/v1/speech"))).toBe(false);
    port.close();
  });

  it("releases the microphone when the runner goes away", async () => {
    const { port, unmount } = await mount(VOICE_LAUNCH, heard);
    void request(port, "l1", "media.listen", {});
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    unmount();
    expect(stopTrack).toHaveBeenCalled();
    port.close();
  });

  it("closes when the app was stopped meanwhile", async () => {
    const { port } = await mount(VOICE_LAUNCH, () => json({ ok: false, error: { code: "killed", message_key: "error.killed" } }, 403));
    void request(port, "l1", "media.listen", {});
    await start();
    await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    expect(await screen.findByText("Purchase requests is paused")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull();
    port.close();
  });

  it("says that speech is not set up", async () => {
    const { port } = await mount(VOICE_LAUNCH, () => json({ ok: false, error: { code: "method_not_allowed", message_key: "gateway.speech_not_set_up" } }, 403));
    const answer = request(port, "l1", "media.listen", {});
    await start();
    await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    expect(await answer).toMatchObject({ ok: false, error: { code: "unsupported", message_key: "error.speech_not_set_up" } });
    port.close();
  });

  it("asks nobody to record when the session says speech is not set up", async () => {
    const { port } = await mount(VOICE_LAUNCH, heard, { ...SESSION, speech: false });
    expect(await request(port, "l1", "media.listen", {})).toMatchObject({ ok: false, error: { message_key: "error.speech_not_set_up" } });
    expect(screen.queryByRole("dialog")).toBeNull();
    port.close();
  });

  it("lets the person record again after silence and after a failure", async () => {
    const answers = [json({ text: "  ", language: "en" }), json({ title: "down" }, 503), heard()];
    const { port } = await mount(VOICE_LAUNCH, () => answers.shift() ?? heard());
    const answer = request(port, "l1", "media.listen", {});
    for (const expected of [/Nothing was understood/u, /could not be turned into text/u]) {
      await start();
      await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
      expect(await screen.findByText(expected)).toBeInTheDocument();
    }
    await start();
    await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    expect(await answer).toMatchObject({ ok: true, result: { text: "Status offen" } });
    port.close();
  });

  it("explains a refused and a missing microphone", async () => {
    getUserMedia.mockRejectedValueOnce(new DOMException("no", "NotAllowedError")).mockRejectedValueOnce(new DOMException("no", "NotFoundError"));
    const { port } = await mount(VOICE_LAUNCH, heard);
    void request(port, "l1", "media.listen", {});
    await start();
    expect(await screen.findByText(/access was not allowed/u)).toBeInTheDocument();
    await start();
    expect(await screen.findByText(/No microphone was found/u)).toBeInTheDocument();
    port.close();
  });

  it("refuses an app without the permission without opening a dialog", async () => {
    const { port } = await mount(LAUNCH, heard);
    expect(await request(port, "l1", "media.listen", {})).toMatchObject({ ok: false, error: { code: "undeclared" } });
    expect(screen.queryByRole("dialog")).toBeNull();
    port.close();
  });
});

describe("at a shared terminal", () => {
  const KIOSK: Session = { ...SESSION, kiosk: { device_name: "Hall 3", idle_seconds: 30, max_session_minutes: 60 } };
  const IDLE_TITLE = "Session ending soon";

  // The idle timer ticks with `setInterval` and reads `Date`; both are the test's from the start.
  const clock = (): void => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  };

  it("a person who speaks is not signed out while recording", async () => {
    clock();
    const { port, calls } = await mount(VOICE_LAUNCH, heard, KIOSK);
    void request(port, "l1", "media.listen", { max_seconds: 60 });
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    try {
      // Forty seconds of speaking, no touch: longer than the idle time of the terminal.
      for (let second = 0; second < 40; second += 1) {
        act(() => {
          vi.advanceTimersByTime(1000);
        });
      }
      expect(screen.queryByRole("alertdialog")).toBeNull();
      expect(screen.getByRole("dialog", { name: TITLE })).toBeInTheDocument();
      // The server session is kept as well, at most every third of the idle time.
      const kept = calls.filter((c) => c.url === "/gw/v1/session").length;
      expect(kept).toBeGreaterThanOrEqual(2);
    } finally {
      vi.useRealTimers();
    }
    port.close();
  });

  it("without a recording the idle time runs as before", async () => {
    clock();
    const { port } = await mount(VOICE_LAUNCH, heard, KIOSK);
    void request(port, "l1", "media.listen", { max_seconds: 60 });
    await screen.findByRole("dialog", { name: TITLE });
    try {
      for (let second = 0; second < 12; second += 1) {
        act(() => {
          vi.advanceTimersByTime(1000);
        });
      }
      expect(screen.getByRole("alertdialog", { name: IDLE_TITLE })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
    port.close();
  });

  it("drops the recording when the person is switched", async () => {
    const { port, calls } = await mount(VOICE_LAUNCH, heard, KIOSK);
    const answer = request(port, "l1", "media.listen", {});
    await start();
    await screen.findByRole("button", { name: "Stop recording" });
    act(() => {
      window.dispatchEvent(new Event(SESSION_ENDING));
    });
    expect(await answer).toMatchObject({ ok: false, error: { code: "media_cancelled" } });
    expect(stopTrack).toHaveBeenCalled();
    expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull();
    expect(calls.some((c) => c.url.startsWith("/gw/v1/speech"))).toBe(false);
    port.close();
  });

  it("never hands a late text to the app after the person was switched", async () => {
    let answerSpeech: (response: Response) => void = () => undefined;
    const { port } = await mount(VOICE_LAUNCH, () => new Promise<Response>((resolve) => (answerSpeech = resolve)), KIOSK);
    const answer = request(port, "l1", "media.listen", {});
    await start();
    await userEvent.click(await screen.findByRole("button", { name: "Stop recording" }));
    await screen.findByText(/Turning speech into text/u);
    act(() => {
      window.dispatchEvent(new Event(SESSION_ENDING));
    });
    expect(await answer).toMatchObject({ ok: false, error: { code: "media_cancelled" } });
    answerSpeech(heard());
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull();
    port.close();
  });
});

describe("speech helpers", () => {
  it("maps refusals and keeps passing trouble in the dialog", () => {
    expect(speechRefusal(new ApiError(429, { code: "rate_limited", retry_after: 7 }))).toEqual({ status: "refused", code: "rate_limited", retryAfter: 7 });
    expect(speechRefusal(new ApiError(503, { code: "speech_not_set_up" }))).toEqual({ status: "not_set_up" });
    expect(speechRefusal(new ApiError(0, {}))).toBeNull();
    expect(speechRefusal(new ApiError(422, { code: "invalid_params" }))).toBeNull();
  });

  it("measures silence as zero and caps loud input", () => {
    expect(levelOf(new Uint8Array([128, 128]))).toBe(0);
    expect(levelOf(new Uint8Array([0, 255]))).toBe(1);
    expect(levelOf(new Uint8Array())).toBe(0);
  });
});

describe("reading aloud", () => {
  class Utterance extends EventTarget {
    voice: SpeechSynthesisVoice | null = null;
    lang = "";
    constructor(readonly text: string) {
      super();
    }
  }
  const voice = (lang: string, localService: boolean): SpeechSynthesisVoice => ({ lang, localService, default: false, name: lang, voiceURI: lang });

  function synth(voices: SpeechSynthesisVoice[], event = "start") {
    const speak = vi.fn((u: Utterance) => {
      u.dispatchEvent(new Event(event));
    });
    const fake = Object.assign(new EventTarget(), { getVoices: () => voices, cancel: vi.fn(), speak });
    return { fake: fake as unknown as SpeechSynthesis, speak };
  }

  beforeEach(() => {
    vi.stubGlobal("SpeechSynthesisUtterance", Utterance);
  });

  it("uses only a voice of the device in the wanted language", async () => {
    const { fake, speak } = synth([voice("de-DE", false), voice("en-US", true), voice("de-AT", true)]);
    expect(await speakLocally({ text: "Zwölf offen", language: "de" }, "en", new AbortController().signal, fake)).toBe(true);
    expect(speak.mock.calls[0]?.[0]).toMatchObject({ text: "Zwölf offen", lang: "de-AT" });
  });

  it("stays silent when only remote voices exist, without voices and when the browser refuses", async () => {
    const remote = synth([voice("de-DE", false)]);
    expect(await speakLocally({ text: "x" }, "de", new AbortController().signal, remote.fake)).toBe(false);
    expect(remote.speak).not.toHaveBeenCalled();
    expect(await speakLocally({ text: "x" }, "de", new AbortController().signal, synth([]).fake)).toBe(false);
    expect(await speakLocally({ text: "x" }, "de", new AbortController().signal, synth([voice("de-DE", true)], "error").fake)).toBe(false);
  });
});
