/**
 * Custom block: hands an element and a narrow context to a hand-written
 * module of the bundle.
 *
 * The runtime does not load the module itself: a dynamic import with a computed
 * path is code loading from a string, which the check pipeline blocks
 * (`js.dynamic_import`). The page imports the modules statically and passes
 * them to `renderApp` as `modules` (see `bootBlockApp`), keyed by the path in
 * `app.screens.json`.
 *
 * The context only offers the sources and tables the block declares. That is
 * a guard rail for authors, not a security boundary: the gateway enforces the
 * manifest for every call, whoever makes it.
 */
import { Component, createRef, type ComponentChild } from "preact";

import type { CustomBlock as CustomBlockDef } from "../types.js";
import type { Row, StoreQueryOptions, Where } from "@papaia-studio/sdk";

import { html, type CustomBlockContext, type CustomBlockFunction, type CustomTableAccess, type Env } from "./env.js";

interface Props {
  readonly block: CustomBlockDef;
  readonly env: Env;
}

interface State {
  readonly error: "missing" | "failed" | undefined;
}

function undeclared(kind: string, name: string): Error {
  return new Error(`${kind} "${name}" is not declared for this block`);
}

export function resolveModule(env: Env, path: string): CustomBlockFunction | undefined {
  const entry = env.modules[path] ?? env.modules[`./${path}`];
  if (typeof entry === "function") return entry;
  if (typeof entry === "object" && typeof entry.default === "function") return entry.default;
  return undefined;
}

export function customContext(block: CustomBlockDef, env: Env): CustomBlockContext {
  const sources = new Set(block.sources ?? []);
  const tables = new Set(block.tables ?? []);
  const store = env.hub.client.store;
  return Object.freeze({
    blockId: block.id,
    locale: env.locale,
    editor: env.editor,
    rows: (source: string) => (sources.has(source) ? env.hub.rows(source) : Promise.reject(undeclared("source", source))),
    table: (name: string): CustomTableAccess => {
      if (!tables.has(name)) throw undeclared("table", name);
      const changed = <T>(result: T): T => {
        env.hub.changed(name);
        return result;
      };
      return Object.freeze({
        query: (options?: StoreQueryOptions) => store.query(name, options),
        insert: async (rows: Row | readonly Row[]) => changed(await store.insert(name, rows)),
        update: async (where: Where, set: Row) => changed(await store.update(name, where, set)),
        delete: async (where: Where) => changed(await store.delete(name, where)),
      });
    },
    announce: (message: string) => {
      env.announce(message);
    },
  });
}

export class Custom extends Component<Props, State> {
  override state: State = { error: undefined };
  private readonly host = createRef<HTMLDivElement>();
  private cleanup: (() => void) | undefined;
  private mounted = "";

  override componentDidMount(): void {
    this.mount();
  }

  override componentDidUpdate(): void {
    if (this.mounted !== this.key()) this.mount();
  }

  override componentWillUnmount(): void {
    this.unmount();
  }

  private key(): string {
    const { block } = this.props;
    return JSON.stringify([block.module, block.sources ?? [], block.tables ?? []]);
  }

  private unmount(): void {
    try {
      this.cleanup?.();
    } catch {
      // A failing cleanup must not break the rest of the app.
    }
    this.cleanup = undefined;
    const element = this.host.current;
    if (element !== null) element.replaceChildren();
  }

  private mount(): void {
    this.unmount();
    this.mounted = this.key();
    const { block, env } = this.props;
    const fn = resolveModule(env, block.module);
    const element = this.host.current;
    if (fn === undefined || element === null) {
      this.setState({ error: fn === undefined ? "missing" : undefined });
      return;
    }
    if (this.state.error !== undefined) this.setState({ error: undefined });
    const fail = (): void => {
      this.setState({ error: "failed" });
    };
    try {
      const result = fn(element, customContext(block, env));
      if (result instanceof Promise) {
        (result as Promise<unknown>).then((cleanup) => {
          if (typeof cleanup === "function") this.cleanup = cleanup as () => void;
        }, fail);
      } else if (typeof result === "function") {
        this.cleanup = result as () => void;
      }
    } catch {
      fail();
    }
  }

  override render(): ComponentChild {
    const { block, env } = this.props;
    return html`<div class="pb-custom">
      <div class="pb-custom-host" ref=${this.host}></div>
      ${this.state.error === undefined
        ? null
        : html`<p class="pb-state pb-state-error" role="alert">${this.state.error === "missing" ? env.t("custom.missing", { module: block.module }) : env.t("custom.failed")}</p>`}
    </div>`;
  }
}
