/** Speech through the shell (ADR-0090): `media.listen` and `ui.speak`, seen from the app and the bridge. */
import { afterEach, describe, expect, it, vi } from "vitest";

import { SPEAK_WINDOW_MS, validateParams, type ListenOutcome, type ListenRequest } from "../src/bridge/index.js";
import { BridgeError, KilledError, MediaCancelledError, SPEECH_NOT_SET_UP_KEY, ScopeMissingError, ValidationError } from "../src/index.js";
import { createMockSpeech, parseMockFixtures } from "../src/mock/index.js";
import { flush, harness, type Harness } from "./helpers.js";

let h: Harness | undefined;

afterEach(() => {
  h?.close();
  h = undefined;
});

function listening(outcome: ListenOutcome) {
  return {
    listen: vi.fn<(request: ListenRequest, signal: AbortSignal) => Promise<ListenOutcome>>(() => Promise.resolve(outcome)),
    speak: vi.fn(() => true),
  };
}

const HEARD: ListenOutcome = { status: "heard", text: "open orders", language: "en" };

describe("media.listen", () => {
  it("returns only text and language and never touches the gateway transport", async () => {
    const extra = { ...HEARD, audio: "AAAA" };
    const host = listening(extra);
    h = harness({ host });
    await expect(h.client.media.listen({ language: "en", maxSeconds: 30 })).resolves.toEqual({ text: "open orders", language: "en" });
    expect(host.listen.mock.calls[0]?.[0]).toEqual({ language: "en", maxSeconds: 30 });
    expect(h.transport.calls).toHaveLength(0);
  });

  it("records at most 15 seconds by default and leaves the language to the shell", async () => {
    const host = listening(HEARD);
    h = harness({ host });
    await h.client.media.listen();
    expect(host.listen.mock.calls[0]?.[0]).toEqual({ maxSeconds: 15 });
  });

  it("rejects with MediaCancelledError when the person closes the dialog", async () => {
    h = harness({ host: listening({ status: "cancelled" }) });
    await expect(h.client.media.listen()).rejects.toBeInstanceOf(MediaCancelledError);
  });

  it("says that speech is not set up with its own message key", async () => {
    h = harness({ host: listening({ status: "not_set_up" }) });
    const error = (await h.client.media.listen().catch((e: unknown) => e)) as BridgeError;
    expect(error).toBeInstanceOf(BridgeError);
    expect([error.code, error.messageKey]).toEqual(["unsupported", SPEECH_NOT_SET_UP_KEY]);
  });

  it("answers a plain unsupported when the shell offers no dialog", async () => {
    h = harness();
    const error = (await h.client.media.listen().catch((e: unknown) => e)) as BridgeError;
    expect([error.code, error.messageKey]).toEqual(["unsupported", "error.unsupported"]);
  });

  it("maps refusals and does not let the host invent codes", async () => {
    h = harness({ host: listening({ status: "refused", code: "undeclared" }) });
    await expect(h.client.media.listen()).rejects.toBeInstanceOf(ScopeMissingError);
    h.close();
    h = harness({ host: listening({ status: "refused", code: "made_up" }) });
    await expect(h.client.media.listen()).rejects.toMatchObject({ code: "internal" });
  });

  it("a kill switch tells the shell and silences ui.speak", async () => {
    const onKilled = vi.fn();
    const host = listening(HEARD);
    h = harness({ host: { ...host, onKilled } });
    await h.client.media.listen();
    host.listen.mockResolvedValueOnce({ status: "refused", code: "killed" });
    await expect(h.client.media.listen()).rejects.toBeInstanceOf(KilledError);
    expect(onKilled).toHaveBeenCalledTimes(1);
    await expect(h.client.ui.speak("hello")).resolves.toEqual({ spoken: false });
    expect(host.speak).not.toHaveBeenCalled();
  });

  it("refuses durations and languages outside the contract before the shell sees them", async () => {
    const host = listening(HEARD);
    h = harness({ host });
    for (const maxSeconds of [0, 61, 1.5]) {
      await expect(h.client.media.listen({ maxSeconds })).rejects.toBeInstanceOf(ValidationError);
    }
    expect(host.listen).not.toHaveBeenCalled();
    expect(validateParams("media.listen", { language: "fr" }, 1024)).toBe(false);
    expect(validateParams("media.listen", {}, 1024)).toBe(true);
  });

  it("stops the recording when the app cancels", async () => {
    let aborted = false;
    h = harness({
      host: {
        listen: (_request, signal) =>
          new Promise<ListenOutcome>((resolve) => {
            signal.addEventListener("abort", () => {
              aborted = true;
              resolve({ status: "cancelled" });
            });
          }),
      },
    });
    const controller = new AbortController();
    const pending = h.client.media.listen({ signal: controller.signal }).catch((e: unknown) => e);
    await flush(30);
    controller.abort();
    expect(((await pending) as BridgeError).code).toBe("cancelled");
    await flush(30);
    expect(aborted).toBe(true);
  });
});

describe("ui.speak", () => {
  it("is a quiet no-op before the person spoke and later than 60 seconds after", async () => {
    let time = 1_000_000;
    const host = listening(HEARD);
    h = harness({ host, bridge: { now: () => time } });
    await expect(h.client.ui.speak("too early")).resolves.toEqual({ spoken: false });
    await h.client.media.listen();
    time += SPEAK_WINDOW_MS;
    await expect(h.client.ui.speak("in time", { language: "en" })).resolves.toEqual({ spoken: true });
    time += 1;
    await expect(h.client.ui.speak("too late")).resolves.toEqual({ spoken: false });
    expect(host.speak.mock.calls).toHaveLength(1);
    expect(host.speak).toHaveBeenCalledWith({ text: "in time", language: "en" }, expect.anything());
  });

  it("is a quiet no-op while another recording is open", async () => {
    let finish: ((outcome: ListenOutcome) => void) | undefined;
    const host = listening(HEARD);
    h = harness({ host });
    await h.client.media.listen();
    host.listen.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)));
    const second = h.client.media.listen();
    await flush();
    await expect(h.client.ui.speak("words of the app")).resolves.toEqual({ spoken: false });
    expect(host.speak).not.toHaveBeenCalled();
    finish?.(HEARD);
    await second;
    await expect(h.client.ui.speak("the answer")).resolves.toEqual({ spoken: true });
  });

  it("a cancelled recording opens no window", async () => {
    const host = listening({ status: "cancelled" });
    h = harness({ host });
    await h.client.media.listen().catch(() => undefined);
    await expect(h.client.ui.speak("hello")).resolves.toEqual({ spoken: false });
  });

  it("is a quiet no-op when the shell has no voice", async () => {
    h = harness({ host: { listen: () => Promise.resolve(HEARD) } });
    await h.client.media.listen();
    await expect(h.client.ui.speak("hello")).resolves.toEqual({ spoken: false });
  });

  it("takes 1 to 500 characters", async () => {
    h = harness({ host: listening(HEARD) });
    await expect(h.client.ui.speak("")).rejects.toBeInstanceOf(ValidationError);
    await expect(h.client.ui.speak("x".repeat(501))).rejects.toBeInstanceOf(ValidationError);
    expect(validateParams("ui.speak", { text: "x".repeat(500) }, 1024)).toBe(true);
  });
});

describe("mock speech", () => {
  it("answers in order, repeats the last entry and records what was read aloud", async () => {
    const speech = createMockSpeech({ speech: [{ cancelled: true }, { text: "Seite Aufträge", language: "de" }] });
    h = harness({ host: speech });
    await expect(h.client.media.listen()).rejects.toBeInstanceOf(MediaCancelledError);
    await expect(h.client.media.listen()).resolves.toEqual({ text: "Seite Aufträge", language: "de" });
    await expect(h.client.media.listen()).resolves.toEqual({ text: "Seite Aufträge", language: "de" });
    await expect(h.client.ui.speak("12")).resolves.toEqual({ spoken: true });
    expect(speech.spoken).toEqual([{ text: "12" }]);
  });

  it("is not set up without fixtures, needs the scope and can fail", async () => {
    const signal = new AbortController().signal;
    const ask = (fixtures: Parameters<typeof createMockSpeech>[0]) => createMockSpeech(fixtures).listen({ maxSeconds: 5 }, signal);
    await expect(ask(undefined)).resolves.toEqual({ status: "not_set_up" });
    await expect(ask({ speech: [{ text: "a" }], scopes: ["media:photo"] })).resolves.toEqual({ status: "refused", code: "undeclared" });
    await expect(ask({ speech: [{ text: "a" }], scopes: ["media:speech"] })).resolves.toEqual({ status: "heard", text: "a", language: "en" });
    await expect(ask({ speech: [{ error: "rate_limited" }] })).resolves.toEqual({ status: "refused", code: "rate_limited" });
  });

  it("validates speech fixtures", () => {
    expect(parseMockFixtures({ speech: [{ text: "a" }, { cancelled: true }, { error: "killed" }] }).speech).toHaveLength(3);
    expect(() => parseMockFixtures({ speech: [{ words: "a" }] })).toThrow("$.speech");
    expect(() => parseMockFixtures({ speech: "a" })).toThrow("$.speech");
  });
});
