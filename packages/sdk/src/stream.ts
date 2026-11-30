/**
 * Async-iterator view over a streaming chat completion.
 *
 * Chunks arrive as port messages before the final response. They are buffered, so
 * a consumer that starts iterating late still sees every delta. Breaking out of a
 * `for await` loop cancels the underlying request.
 */
import type { ChatDelta, ChatResult } from "./types.js";

/** Starts the request; `push` delivers deltas, `signal` aborts the request. */
export type StreamStarter = (push: (delta: ChatDelta) => void, signal: AbortSignal) => Promise<ChatResult>;

/** A running streaming chat completion. */
export class ChatStream implements AsyncIterable<ChatDelta> {
  readonly #buffer: ChatDelta[] = [];
  readonly #controller = new AbortController();
  readonly #result: Promise<ChatResult>;
  #done = false;
  #error: Error | undefined;
  #wake: (() => void) | undefined;
  #iterating = false;

  constructor(start: StreamStarter) {
    this.#result = start((delta) => {
      this.#buffer.push(delta);
      this.#notify();
    }, this.#controller.signal);
    // Observing the result here also marks the promise as handled, so a consumer
    // that only iterates never triggers an unhandled-rejection report.
    this.#result.then(
      () => {
        this.#done = true;
        this.#notify();
      },
      (error: unknown) => {
        this.#done = true;
        this.#error = error instanceof Error ? error : new Error(String(error));
        this.#notify();
      },
    );
  }

  /** Resolves with the complete result once the stream has ended. */
  final(): Promise<ChatResult> {
    return this.#result;
  }

  /** Cancels the request. The iterator and `final()` reject with `cancelled`. */
  cancel(): void {
    this.#controller.abort();
  }

  [Symbol.asyncIterator](): AsyncIterator<ChatDelta> {
    if (this.#iterating) {
      throw new TypeError("A ChatStream can only be iterated once.");
    }
    this.#iterating = true;
    return {
      next: async (): Promise<IteratorResult<ChatDelta>> => {
        for (;;) {
          const delta = this.#buffer.shift();
          if (delta !== undefined) {
            return { value: delta, done: false };
          }
          if (this.#done) {
            if (this.#error !== undefined) {
              throw this.#error;
            }
            return { value: undefined, done: true };
          }
          await new Promise<void>((resolve) => {
            this.#wake = resolve;
          });
        }
      },
      return: (): Promise<IteratorResult<ChatDelta>> => {
        if (!this.#done) {
          this.cancel();
        }
        return Promise.resolve({ value: undefined, done: true });
      },
    };
  }

  #notify(): void {
    const wake = this.#wake;
    this.#wake = undefined;
    wake?.();
  }
}
