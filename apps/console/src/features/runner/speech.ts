/**
 * Speech in the runner (ADR-0090): sends a recording to the gateway and reads
 * a text aloud with a voice of the device.
 */
import type { ListenOutcome, SpeakRequest } from "@papaia-studio/sdk/bridge";

import { APP_HEADER, FRAME_HEADER, VERSION_HEADER } from "../../api/endpoints";
import type { Session } from "../../api/gateway";
import { type ApiClient, ApiError } from "../../api/http";

/** Scope an app needs to listen. */
export const SPEECH_SCOPE = "media:speech";

/** Spoken language of a recording (gateway `routes_devices._speech`): `de` or `en`. */
export const LANGUAGE_HEADER = "X-Papaia-Studio-Language";

/**
 * Whether the platform can recognise speech. The session answer says so with
 * `speech`; only a clear `false` counts, an older gateway decides itself.
 */
export function speechSetUp(session: Pick<Session, "speech">): boolean {
  return session.speech !== false;
}

export interface SpeechTarget {
  readonly appSlug: string;
  readonly releaseId: string;
  readonly frame: string;
}

/**
 * Turns a recording into text (`POST /gw/v1/speech`). Like the photo upload:
 * app, release and frame travel in headers, so the frame token stays out of
 * proxy logs. The answer is checked, because it goes to the app as text.
 */
export async function transcribe(
  gateway: Pick<ApiClient, "post">, audio: Blob, language: string, target: SpeechTarget, signal: AbortSignal,
): Promise<{ readonly text: string; readonly language: string }> {
  const answer = await gateway.post<unknown>("v1/speech", {
    // Without the codecs parameter: the gateway looks at the content anyway.
    raw: { data: audio, type: audio.type.split(";")[0] ?? audio.type },
    headers: { [LANGUAGE_HEADER]: language, [APP_HEADER]: target.appSlug, [VERSION_HEADER]: target.releaseId, [FRAME_HEADER]: target.frame },
    signal,
  });
  const { text, language: heard } = (answer ?? {}) as { readonly text?: unknown; readonly language?: unknown };
  if (typeof text !== "string") throw new ApiError(502, { status: 502, code: "protocol_error" });
  return { text: text.trim(), language: typeof heard === "string" && heard !== "" ? heard : language };
}

/** Message key and code of "no speech recognition set up". */
const NOT_SET_UP = "speech_not_set_up";

/**
 * The app's answer to a refused recognition, or `null` when the person can try
 * again in the dialog: network trouble, a server error, a recording the
 * platform could not read.
 */
export function speechRefusal(error: unknown): ListenOutcome | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code === NOT_SET_UP || error.code === "unsupported" || error.messageKey?.endsWith(`.${NOT_SET_UP}`) === true) {
    return { status: "not_set_up" };
  }
  if (error.status === 0 || error.status >= 500 || error.code === "invalid_params" || error.code === "payload_too_large") return null;
  const retryAfter = error.problem.retry_after;
  return { status: "refused", code: error.code, ...(typeof retryAfter === "number" ? { retryAfter } : {}) };
}

/** How long to wait for the browser's list of voices, and for a voice to start. */
const VOICES_TIMEOUT_MS = 500;
const START_TIMEOUT_MS = 3000;

function voicesOf(synth: SpeechSynthesis): Promise<readonly SpeechSynthesisVoice[]> {
  const now = synth.getVoices();
  if (now.length > 0) return Promise.resolve(now);
  // Some browsers load the list after the first call.
  return new Promise((resolve) => {
    const done = (): void => {
      clearTimeout(timer);
      synth.removeEventListener("voiceschanged", done);
      resolve(synth.getVoices());
    };
    const timer = setTimeout(done, VOICES_TIMEOUT_MS);
    synth.addEventListener("voiceschanged", done);
  });
}

function browserSpeech(): SpeechSynthesis | undefined {
  return (globalThis as { readonly speechSynthesis?: SpeechSynthesis }).speechSynthesis;
}

/** Ends whatever is being read aloud. */
export function stopSpeaking(synth: SpeechSynthesis | undefined = browserSpeech()): void {
  synth?.cancel();
}

/**
 * Reads `text` aloud, only with a voice installed on the device
 * (`localService`): other voices send the text to a service of the browser's
 * vendor. Resolves `false` when there is none or the browser does not start.
 */
export async function speakLocally(
  { text, language }: SpeakRequest, fallbackLanguage: string, signal: AbortSignal, synth: SpeechSynthesis | undefined = browserSpeech(),
): Promise<boolean> {
  if (synth === undefined || typeof SpeechSynthesisUtterance === "undefined") return false;
  const wanted = language ?? fallbackLanguage;
  const voices = await voicesOf(synth);
  const matching = voices.filter((v) => v.localService && v.lang.toLowerCase().split(/[-_]/u)[0] === wanted);
  const voice = matching.find((v) => v.default) ?? matching[0];
  if (voice === undefined || signal.aborted) return false;
  // One text at a time: a new one replaces the old one.
  synth.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.voice = voice;
  utterance.lang = voice.lang;
  return new Promise<boolean>((resolve) => {
    const finish = (spoken: boolean): void => {
      clearTimeout(timer);
      signal.removeEventListener("abort", onAbort);
      resolve(spoken);
    };
    const onAbort = (): void => {
      synth.cancel();
      finish(false);
    };
    const timer = setTimeout(onAbort, START_TIMEOUT_MS);
    signal.addEventListener("abort", onAbort, { once: true });
    utterance.addEventListener("start", () => {
      finish(true);
    });
    utterance.addEventListener("error", () => {
      finish(false);
    });
    synth.speak(utterance);
  });
}
