/**
 * App-side end of the bridge: handshake, request/response correlation, timeouts,
 * cancellation and streaming chunks.
 *
 * The connection is transport-agnostic above the `MessagePort`: it knows nothing
 * about individual methods. `client.ts` builds the typed API on top of it.
 */
import { BridgeError, errorFromPayload, errorPayload, type PapaiaStudioError } from "./errors.js";
import {
  ACTIVITY_EVENTS,
  ACTIVITY_INTERVAL_MS,
  ERROR_CODES,
  NAMESPACE,
  SUPPORTED_PROTOCOLS,
  parseShellPortMessage,
  type ActivityMessage,
  type CancelMessage,
  type HelloMessage,
  type RequestMessage,
  type ShellEventName,
} from "./protocol.js";
import { VERSION } from "./version.js";

/** The channel the platform prelude opened before app code ran. */
interface PreludeConnection {
  readonly port: MessagePort;
  readonly protocol: number;
}

/**
 * Facts the platform prelude (served by the app-host as the first script of
 * every app document) publishes on `globalThis.papaiaStudioPlatform`.
 */
interface PlatformFacts {
  readonly shellOrigin?: unknown;
  readonly nonce?: unknown;
  readonly bundle?: unknown;
  readonly takeConnection?: unknown;
}

function platformFacts(): PlatformFacts | undefined {
  const facts = (globalThis as { papaiaStudioPlatform?: unknown }).papaiaStudioPlatform;
  return typeof facts === "object" && facts !== null ? (facts) : undefined;
}

/** Frame nonce from the prelude, or from the frame name the shell set (`ty:<nonce>`). */
function frameNonce(facts: PlatformFacts | undefined): string | undefined {
  if (typeof facts?.nonce === "string" && facts.nonce !== "") {
    return facts.nonce;
  }
  const name = (globalThis as { name?: unknown }).name;
  const match = typeof name === "string" ? /^ty:([A-Za-z0-9_-]{16,64})$/u.exec(name) : null;
  return match?.[1];
}

/** The subset of `Window` the client needs to reach the shell. */
export interface ParentLike {
  postMessage(message: unknown, targetOrigin: string, transfer?: Transferable[]): void;
}

/** The subset of `MessageChannel` the client needs. */
export interface ChannelLike {
  readonly port1: MessagePort;
  readonly port2: MessagePort;
}

/** Low-level connection settings. */
export interface ConnectionOptions {
  /**
   * Window that hosts the bridge. Defaults to `window.parent`. Injected in tests and
   * by hosts that nest apps more deeply.
   */
  readonly parent?: ParentLike;
  /** Factory for message channels. Defaults to `new MessageChannel()`. */
  readonly createChannel?: () => ChannelLike;
  /** How long to wait for the shell to accept the handshake. Default 10 s. */
  readonly handshakeTimeoutMs?: number;
  /**
   * Use the channel the platform prelude opened (default `true` when the
   * prelude is present and no `parent` is injected). The prelude binds the
   * handshake to the bundle and the frame nonce before app code runs.
   */
  readonly usePrelude?: boolean;
  /**
   * Where input counts as activity for the shell's idle timer (default: the
   * app's `window`). Only used on the SDK's own handshake: with the platform
   * prelude, the prelude reports activity itself. `null` switches it off.
   */
  readonly activityTarget?: ActivityTarget | null;
  /** Clock for the activity throttle (milliseconds); tests inject a fake. */
  readonly now?: () => number;
}

/** The subset of `EventTarget` the activity signal listens on. */
export interface ActivityTarget {
  addEventListener(type: string, listener: () => void, options?: AddEventListenerOptions): void;
}

/** Handler for events pushed by the shell. */
export type EventHandler = (data: unknown) => void;

interface Pending {
  readonly resolve: (value: unknown) => void;
  readonly reject: (error: PapaiaStudioError) => void;
  readonly onChunk: ((data: unknown) => void) | undefined;
}

/** Options for one request on the connection. */
export interface SendOptions {
  readonly timeoutMs: number;
  readonly signal: AbortSignal | undefined;
  readonly onChunk?: (data: unknown) => void;
}

/**
 * Delays between handshake attempts. A hello sent before the shell registered its
 * listener is lost silently, so the client offers fresh ports a few times. The
 * bridge accepts only the first hello that reaches it; the others go nowhere and
 * their ports are closed once a welcome arrives.
 */
const HANDSHAKE_RETRY_DELAYS_MS = [250, 500, 1000, 2000, 4000];

const DEFAULT_HANDSHAKE_TIMEOUT_MS = 10_000;

function defaultParent(): ParentLike | undefined {
  const w = (globalThis as { window?: Window }).window;
  if (w === undefined || w.parent === w) {
    return undefined;
  }
  return w.parent;
}

/** One logical connection from an app document to its shell bridge. */
export class Connection {
  readonly #options: ConnectionOptions;
  readonly #pending = new Map<string, Pending>();
  readonly #handlers = new Map<ShellEventName, Set<EventHandler>>();
  #ready: Promise<MessagePort> | undefined;
  #port: MessagePort | undefined;
  #nextId = 0;
  #closed = false;

  /** Negotiated protocol version once connected. */
  protocol: number | undefined;

  constructor(options: ConnectionOptions = {}) {
    this.#options = options;
  }

  /** Starts the handshake if it has not started yet and resolves when the port is live. */
  connect(): Promise<MessagePort> {
    this.#ready ??= this.#handshake();
    return this.#ready;
  }

  /** Subscribes to a shell event. Returns an unsubscribe function. */
  on(event: ShellEventName, handler: EventHandler): () => void {
    let set = this.#handlers.get(event);
    if (set === undefined) {
      set = new Set();
      this.#handlers.set(event, set);
    }
    set.add(handler);
    void this.connect().catch(() => undefined);
    return () => {
      set.delete(handler);
    };
  }

  /** Sends one request and resolves with the gateway or shell result. */
  async send(method: string, params: Record<string, unknown>, options: SendOptions): Promise<unknown> {
    if (options.signal?.aborted === true) {
      throw new BridgeError(errorPayload(ERROR_CODES.cancelled));
    }
    const port = await this.connect();
    if (this.#closed) {
      throw new BridgeError(errorPayload(ERROR_CODES.cancelled));
    }
    this.#nextId += 1;
    const id = `r${String(this.#nextId)}`;
    const message: RequestMessage = { ns: NAMESPACE, type: "request", id, method, params };

    return new Promise<unknown>((resolve, reject) => {
      const abort = (): void => {
        this.#cancel(port, id, ERROR_CODES.cancelled);
      };
      const cleanup = (): void => {
        clearTimeout(timer);
        options.signal?.removeEventListener("abort", abort);
      };
      this.#pending.set(id, {
        resolve: (value) => {
          cleanup();
          resolve(value);
        },
        reject: (error) => {
          cleanup();
          reject(error);
        },
        onChunk: options.onChunk,
      });
      const timer = setTimeout(() => {
        this.#cancel(port, id, ERROR_CODES.timeout);
      }, options.timeoutMs);
      options.signal?.addEventListener("abort", abort, { once: true });
      try {
        port.postMessage(message);
      } catch (cause) {
        // Structured clone refused the params (functions, DOM nodes, ...).
        this.#settleError(id, errorPayload(ERROR_CODES.invalidParams), cause);
      }
    });
  }

  /** Closes the port and rejects everything in flight. Idempotent. */
  close(): void {
    if (this.#closed) {
      return;
    }
    this.#closed = true;
    for (const id of [...this.#pending.keys()]) {
      this.#settleError(id, errorPayload(ERROR_CODES.cancelled));
    }
    this.#port?.close();
  }

  /**
   * Input inside the sandboxed frame never reaches the shell document, so the
   * shell's idle timer (kiosk sessions) would expire while the person works.
   * Report that input happened, never what it was, at most once per
   * {@link ACTIVITY_INTERVAL_MS}.
   */
  #reportActivity(port: MessagePort): void {
    const fallback = (globalThis as { window?: ActivityTarget }).window;
    const target = this.#options.activityTarget === undefined ? fallback : this.#options.activityTarget;
    if (target === null || target === undefined || typeof target.addEventListener !== "function") {
      return;
    }
    const now = this.#options.now ?? ((): number => Date.now());
    let last = Number.NEGATIVE_INFINITY;
    const onInput = (): void => {
      const current = now();
      if (this.#closed || current - last < ACTIVITY_INTERVAL_MS) {
        return;
      }
      last = current;
      const message: ActivityMessage = { ns: NAMESPACE, type: "activity" };
      try {
        port.postMessage(message);
      } catch {
        // The port is gone; nothing left to tell the shell.
      }
    };
    for (const name of ACTIVITY_EVENTS) {
      target.addEventListener(name, onInput, { capture: true, passive: true });
    }
  }

  #cancel(port: MessagePort, id: string, code: string): void {
    if (!this.#pending.has(id)) {
      return;
    }
    const cancel: CancelMessage = { ns: NAMESPACE, type: "cancel", id };
    try {
      port.postMessage(cancel);
    } catch {
      // The port is gone; nothing left to tell the shell.
    }
    this.#settleError(id, errorPayload(code));
  }

  #settleError(id: string, payload: ReturnType<typeof errorPayload>, cause?: unknown): void {
    const pending = this.#pending.get(id);
    if (pending === undefined) {
      return;
    }
    this.#pending.delete(id);
    pending.reject(errorFromPayload(payload, cause === undefined ? undefined : { cause }));
  }

  #onShellMessage(data: unknown): void {
    const message = parseShellPortMessage(data);
    if (message === undefined) {
      return;
    }
    switch (message.type) {
      case "response": {
        const pending = this.#pending.get(message.id);
        if (pending === undefined) {
          return;
        }
        this.#pending.delete(message.id);
        if (message.ok) {
          pending.resolve(message.result);
        } else {
          pending.reject(errorFromPayload(message.error));
        }
        return;
      }
      case "chunk":
        this.#pending.get(message.id)?.onChunk?.(message.data);
        return;
      case "event":
        for (const handler of this.#handlers.get(message.event) ?? []) {
          try {
            handler(message.data);
          } catch {
            // A faulty app handler must not break message dispatch for others.
          }
        }
        return;
      default:
        // Late welcome/reject messages after the handshake carry no meaning.
        return;
    }
  }

  #handshake(): Promise<MessagePort> {
    const facts = platformFacts();
    const preludeAllowed = this.#options.usePrelude ?? this.#options.parent === undefined;
    if (
      preludeAllowed &&
      typeof facts?.takeConnection === "function" &&
      typeof facts.bundle === "string" &&
      facts.bundle !== ""
    ) {
      return this.#adoptPreludeConnection(facts.takeConnection as (onMessage: (data: unknown) => void) => Promise<PreludeConnection> | null);
    }
    return this.#ownHandshake(facts);
  }

  #adoptPreludeConnection(
    take: (onMessage: (data: unknown) => void) => Promise<PreludeConnection> | null,
  ): Promise<MessagePort> {
    const timeoutMs = this.#options.handshakeTimeoutMs ?? DEFAULT_HANDSHAKE_TIMEOUT_MS;
    const taken = take((data) => {
      this.#onShellMessage(data);
    });
    if (taken === null) {
      // Someone else (app code) already took the platform channel.
      return Promise.reject(new BridgeError(errorPayload(ERROR_CODES.protocolError)));
    }
    return new Promise<MessagePort>((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(new BridgeError(errorPayload(ERROR_CODES.timeout)));
      }, timeoutMs);
      taken.then(
        (live) => {
          clearTimeout(timer);
          if (!SUPPORTED_PROTOCOLS.includes(live.protocol)) {
            reject(new BridgeError(errorPayload(ERROR_CODES.protocolError)));
            return;
          }
          this.protocol = live.protocol;
          this.#port = live.port;
          resolve(live.port);
        },
        (cause: unknown) => {
          clearTimeout(timer);
          reject(new BridgeError(errorPayload(ERROR_CODES.notEmbedded), { cause }));
        },
      );
    });
  }

  #ownHandshake(facts: PlatformFacts | undefined): Promise<MessagePort> {
    const parent = this.#options.parent ?? defaultParent();
    if (parent === undefined) {
      return Promise.reject(new BridgeError(errorPayload(ERROR_CODES.notEmbedded)));
    }
    const createChannel = this.#options.createChannel ?? ((): ChannelLike => new MessageChannel());
    const targetOrigin = typeof facts?.shellOrigin === "string" && facts.shellOrigin !== "" ? facts.shellOrigin : "*";
    const nonce = frameNonce(facts);
    const timeoutMs = this.#options.handshakeTimeoutMs ?? DEFAULT_HANDSHAKE_TIMEOUT_MS;

    return new Promise<MessagePort>((resolve, reject) => {
      const offered: MessagePort[] = [];
      const timers: ReturnType<typeof setTimeout>[] = [];
      let settled = false;

      const finish = (winner: MessagePort | undefined, error?: PapaiaStudioError): void => {
        if (settled) {
          return;
        }
        settled = true;
        timers.forEach((t) => {
          clearTimeout(t);
        });
        for (const port of offered) {
          if (port !== winner) {
            port.close();
          }
        }
        if (winner === undefined) {
          reject(error ?? new BridgeError(errorPayload(ERROR_CODES.timeout)));
          return;
        }
        this.#port = winner;
        winner.addEventListener("message", (ev) => {
          this.#onShellMessage(ev.data);
        });
        this.#reportActivity(winner);
        resolve(winner);
      };

      const attempt = (): void => {
        if (settled) {
          return;
        }
        const channel = createChannel();
        const port = channel.port1;
        offered.push(port);
        const onHandshakeReply = (event: MessageEvent): void => {
          const message = parseShellPortMessage(event.data);
          if (message?.type === "welcome" && SUPPORTED_PROTOCOLS.includes(message.protocol)) {
            port.removeEventListener("message", onHandshakeReply);
            this.protocol = message.protocol;
            finish(port);
          } else if (message?.type === "reject" || message?.type === "welcome") {
            port.removeEventListener("message", onHandshakeReply);
            finish(undefined, new BridgeError(errorPayload(ERROR_CODES.protocolError)));
          }
        };
        port.addEventListener("message", onHandshakeReply);
        port.start();
        const hello: HelloMessage = {
          ns: NAMESPACE,
          type: "hello",
          protocols: SUPPORTED_PROTOCOLS,
          sdk: VERSION,
          ...(nonce === undefined ? {} : { nonce }),
        };
        try {
          // The prelude tells the app where the shell lives; only without it (unit
          // tests, foreign runners) the target falls back to "*". Even then the
          // message carries nothing but a fresh port, and the app-host CSP
          // (`frame-ancestors`) pins who can be the parent.
          parent.postMessage(hello, targetOrigin, [channel.port2]);
        } catch (cause) {
          finish(undefined, new BridgeError(errorPayload(ERROR_CODES.notEmbedded), { cause }));
        }
      };

      attempt();
      let elapsed = 0;
      for (const delay of HANDSHAKE_RETRY_DELAYS_MS) {
        elapsed += delay;
        if (elapsed >= timeoutMs) {
          break;
        }
        timers.push(setTimeout(attempt, elapsed));
      }
      timers.push(
        setTimeout(() => {
          finish(undefined);
        }, timeoutMs),
      );
    });
  }
}
