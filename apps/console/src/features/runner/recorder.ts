/**
 * Voice recording of the shell (ADR-0090): one recording at a time, from the
 * device's microphone into memory, never to storage and never to an app.
 *
 * The microphone belongs to one {@link Recording}. Whatever ends it (stop,
 * time limit, discard, an error of the recorder), every track is stopped before
 * the result is handed out, so the browser's recording indicator goes off.
 */

/** What the browser offers; tests inject fakes. */
export interface RecorderDeps {
  readonly getUserMedia: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  readonly createRecorder: (stream: MediaStream, options: MediaRecorderOptions) => MediaRecorder;
  readonly isTypeSupported: (type: string) => boolean;
  /** Reports the input level (0 to 1) until the returned function is called. */
  readonly watchLevel: (stream: MediaStream, onLevel: (level: number) => void) => () => void;
}

/** Why no recording came about. */
export type RecordFailure = "denied" | "missing" | "failed";

export class RecordError extends Error {
  override readonly name = "RecordError";

  constructor(readonly reason: RecordFailure) {
    super(reason);
  }
}

/** A running recording. */
export interface Recording {
  /** Resolves with the audio after `stop()` or the time limit, `null` after `discard()`. */
  readonly result: Promise<Blob | null>;
  readonly stop: () => void;
  readonly discard: () => void;
}

/** Containers the gateway accepts, best first (Safari records mp4 only). */
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
/** Enough for speech; a minute stays below 300 kB. */
const BITS_PER_SECOND = 32_000;
const LEVEL_INTERVAL_MS = 100;

/** The browser's microphone access, or `undefined` where it cannot record. */
export function browserRecorder(): RecorderDeps | undefined {
  if (typeof navigator === "undefined" || typeof MediaRecorder === "undefined") return undefined;
  const devices = navigator.mediaDevices as MediaDevices | undefined;
  if (devices === undefined || typeof devices.getUserMedia !== "function") return undefined;
  return {
    getUserMedia: (constraints) => devices.getUserMedia(constraints),
    createRecorder: (stream, options) => new MediaRecorder(stream, options),
    isTypeSupported: (type) => MediaRecorder.isTypeSupported(type),
    watchLevel,
  };
}

/** Root mean square of the waveform (bytes around 128), scaled so that normal speech fills the display. */
export function levelOf(samples: Uint8Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (const sample of samples) sum += ((sample - 128) / 128) ** 2;
  return Math.min(1, Math.sqrt(sum / samples.length) * 4);
}

function watchLevel(stream: MediaStream, onLevel: (level: number) => void): () => void {
  if (typeof AudioContext === "undefined") return () => undefined;
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  // About as long as the interval: a shorter window misses most of what is said between two looks.
  analyser.fftSize = 4096;
  // Not connected to the output: nobody hears themselves.
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Uint8Array(analyser.fftSize);
  const timer = setInterval(() => {
    analyser.getByteTimeDomainData(samples);
    onLevel(levelOf(samples));
  }, LEVEL_INTERVAL_MS);
  return () => {
    clearInterval(timer);
    void context.close().catch(() => undefined);
  };
}

function release(stream: MediaStream): void {
  for (const track of stream.getTracks()) track.stop();
}

function failureOf(error: unknown): RecordFailure {
  const name = error instanceof DOMException || error instanceof Error ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  return "failed";
}

export interface RecordOptions {
  readonly maxSeconds: number;
  readonly onLevel: (level: number) => void;
  /** Aborted when the person gave up while the browser still asked for the microphone. */
  readonly signal: AbortSignal;
}

/**
 * Asks for the microphone and starts recording. Rejects with
 * {@link RecordError}; resolves `null` when `signal` was aborted meanwhile
 * (the microphone is released again at once).
 */
export async function startRecording(deps: RecorderDeps, { maxSeconds, onLevel, signal }: RecordOptions): Promise<Recording | null> {
  let stream: MediaStream;
  try {
    stream = await deps.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true }, video: false });
  } catch (error) {
    if (signal.aborted) return null;
    throw new RecordError(failureOf(error));
  }
  if (signal.aborted) {
    release(stream);
    return null;
  }
  let recorder: MediaRecorder;
  let stopLevel: () => void = () => undefined;
  try {
    const mimeType = TYPES.find((type) => deps.isTypeSupported(type));
    recorder = deps.createRecorder(stream, { audioBitsPerSecond: BITS_PER_SECOND, ...(mimeType === undefined ? {} : { mimeType }) });
    recorder.start();
  } catch {
    release(stream);
    throw new RecordError("failed");
  }
  try {
    stopLevel = deps.watchLevel(stream, onLevel);
  } catch {
    // The level display is a convenience; the recording state stays visible without it.
  }

  let settle: (audio: Blob | null) => void = () => undefined;
  let fail: (error: RecordError) => void = () => undefined;
  const result = new Promise<Blob | null>((resolve, reject) => {
    settle = resolve;
    fail = reject;
  });
  const chunks: Blob[] = [];
  let over = false;
  let discarded = false;

  const free = (): void => {
    over = true;
    clearTimeout(limit);
    stopLevel();
    release(stream);
  };
  const stop = (): void => {
    if (over) return;
    free();
    // A track that ended by itself (device unplugged) stops the recorder too.
    if (recorder.state !== "inactive") recorder.stop();
  };
  const limit = setTimeout(stop, maxSeconds * 1000);

  recorder.addEventListener("dataavailable", (event) => {
    if (!discarded && event.data.size > 0) chunks.push(event.data);
  });
  recorder.addEventListener("stop", () => {
    if (!over) free();
    settle(discarded ? null : new Blob(chunks, { type: recorder.mimeType }));
    chunks.length = 0;
  });
  recorder.addEventListener("error", () => {
    if (!over) free();
    chunks.length = 0;
    if (discarded) settle(null);
    else fail(new RecordError("failed"));
  });

  return {
    result,
    stop,
    discard: () => {
      discarded = true;
      chunks.length = 0;
      stop();
      settle(null);
    },
  };
}
