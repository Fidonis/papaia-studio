/**
 * Test harness that wires an in-app client to a shell bridge without real iframes.
 *
 * happy-dom cannot load iframe documents, so the harness models the two windows
 * explicitly: `appWindow` is the identity the bridge compares `event.source`
 * against, and `parent.postMessage` delivers a message event to the shell's
 * listener the way a browser would (asynchronously, with transferred ports).
 * Ports are real `MessageChannel` ports, so the port protocol runs unmodified.
 */
import { createBridge, type Bridge, type BridgeHost, type BridgeOptions, type MessageTarget } from "../src/bridge/index.js";
import { createClient, type ClientOptions, type ParentLike, type StudioClient } from "../src/index.js";
import { createMockTransport, type MockFixtures, type MockTransport } from "../src/mock/index.js";

type Listener = (event: MessageEvent) => void;

/** Minimal window stand-in that records listeners and dispatches fake message events. */
export class FakeWindow implements MessageTarget {
  readonly listeners = new Set<Listener>();

  addEventListener(_type: "message", listener: Listener): void {
    this.listeners.add(listener);
  }

  removeEventListener(_type: "message", listener: Listener): void {
    this.listeners.delete(listener);
  }

  /** Delivers a message event asynchronously, like `window.postMessage`. */
  deliver(init: { data: unknown; source: unknown; origin?: string; ports?: readonly MessagePort[] }): Promise<void> {
    const event = {
      data: structuredClone(init.data),
      source: init.source,
      origin: init.origin ?? "null",
      ports: init.ports ?? [],
    } as unknown as MessageEvent;
    return new Promise((resolve) => {
      setTimeout(() => {
        for (const l of this.listeners) {
          l(event);
        }
        resolve();
      }, 0);
    });
  }
}

/** Parent stand-in for the client that forwards into a {@link FakeWindow}. */
export function parentFor(shell: FakeWindow, source: unknown, origin = "null"): ParentLike {
  return {
    postMessage(message: unknown, _targetOrigin: string, transfer?: Transferable[]): void {
      void shell.deliver({ data: message, source, origin, ports: (transfer ?? []) as MessagePort[] });
    },
  };
}

export interface Harness {
  readonly client: StudioClient;
  readonly bridge: Bridge;
  readonly transport: MockTransport;
  readonly shell: FakeWindow;
  readonly appWindow: object;
  readonly host: BridgeHost;
  close(): void;
}

export const APP_CONTEXT = { appId: "app-123", appSlug: "purchase-requests", version: "rel-7" } as const;

/** Creates a connected client/bridge pair backed by the mock transport. */
export function harness(
  options: {
    fixtures?: MockFixtures;
    host?: BridgeHost;
    client?: ClientOptions;
    bridge?: Partial<BridgeOptions>;
    transport?: MockTransport;
  } = {},
): Harness {
  const shell = new FakeWindow();
  const appWindow = {};
  const transport = options.transport ?? createMockTransport(options.fixtures);
  const host = options.host ?? {};
  const bridge = createBridge({
    iframe: { contentWindow: appWindow },
    appContext: APP_CONTEXT,
    transport,
    host,
    window: shell,
    ...options.bridge,
  });
  const client = createClient({ parent: parentFor(shell, appWindow), handshakeTimeoutMs: 2000, ...options.client });
  return {
    client,
    bridge,
    transport,
    shell,
    appWindow,
    host,
    close() {
      client.close();
      bridge.dispose();
    },
  };
}

/** Collects messages arriving on a port. */
export function collect(port: MessagePort): unknown[] {
  const seen: unknown[] = [];
  port.addEventListener("message", (e) => {
    seen.push(e.data);
  });
  port.start();
  return seen;
}

/** Waits for pending timers and port deliveries. */
export async function flush(ms = 20): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, ms));
}
