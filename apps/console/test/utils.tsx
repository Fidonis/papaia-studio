/**
 * Test helpers: a routing fake for `fetch`, fixtures and a render function that
 * mounts components with the real providers (i18n, API, session, toasts).
 */
import { QueryClient } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";
import { configureAxe } from "vitest-axe";

import type { AppLaunch, Session } from "../src/api/types";
import { Providers, routes as appRoutes } from "../src/App";
import type { RuntimeConfig } from "../src/config";

export const CONFIG: RuntimeConfig = {
  usercontentOrigin: "https://usercontent.example-apps.test",
  appDomainMode: "two-origins",
  defaultLocale: "en",
  gatewayBase: "/gw",
  apiBase: "/api/v1",
  csrfCookie: "ty_csrf",
};

export const SESSION: Session = {
  user: { display_name: "Erika Example", locale: "en", roles: [], qualification: 2, department: "Purchasing" },
  csrf_token: "csrf-from-session",
};

export function sessionWith(roles: readonly string[], qualification: Session["user"]["qualification"] = 2): Session {
  return { ...SESSION, user: { ...SESSION.user, roles, qualification } };
}

const ACCESS_GRANTED = { granted: true, outcome: "granted", reason_code: "granted", message_key: "policy.granted", scope: null } as const;

export const LAUNCH: AppLaunch = {
  app_id: "app-123",
  slug: "purchase-requests",
  name: "Purchase requests",
  owner: { display_name: "Max Muster" },
  team: "Purchasing",
  status: "reviewed",
  state: "released",
  release_id: "rel-7",
  release_number: 7,
  bundle_path: "/a/default/sha256-abc/index.html",
  bundle_url: null,
  digest: "sha256-abc",
  entry: "index.html",
  data_access: [
    { ...ACCESS_GRANTED, kind: "store", access: "write", label: null, data_class: "personal", with_data: false },
    { ...ACCESS_GRANTED, kind: "tool", access: "read", label: "ERP", data_class: "internal", with_data: false },
  ],
  granted_scopes: ["store:write", "tool:erp/get_order:read"],
  session_label_ceiling: "personal",
  killed: null,
  criticality: "medium",
  frozen: false,
  llm_notice: false,
  frame_policy: {
    sandbox: "allow-scripts allow-forms",
    allow: "",
    network: "none",
    referrer_policy: "no-referrer",
    csp_connect_src: "'self'",
  },
  link_policy: { allow_hosts: [], allow_unlisted: false },
  home_screen: { name: "Purchases", icon: "inbox", color: "teal" },
  issued_at: "2026-11-14T08:00:00Z",
  expires_at: "2026-11-14T08:05:00Z",
  signature: "sig",
};

/** One recorded request. */
export interface Recorded {
  readonly method: string;
  readonly url: string;
  readonly headers: Readonly<Record<string, string>>;
  readonly body: unknown;
  readonly init: RequestInit;
}

type Handler = (req: Recorded) => Response | Promise<Response>;

/** JSON response helper. */
export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": status >= 400 ? "application/problem+json" : "application/json", ...headers },
  });
}

/**
 * A `fetch` fake routing on `"<METHOD> <path>"` (query ignored unless the key
 * contains `?`). Unknown routes answer 404 so tests fail loudly.
 */
export function fakeFetch(routes: Readonly<Record<string, unknown>>): { fetch: typeof fetch; calls: Recorded[] } {
  const calls: Recorded[] = [];
  const impl = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const method = (init.method ?? "GET").toUpperCase();
    const headers: Record<string, string> = {};
    new Headers(init.headers).forEach((value, key) => {
      headers[key.toLowerCase()] = value;
    });
    const body = typeof init.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    const recorded: Recorded = { method, url, headers, body, init };
    calls.push(recorded);
    const path = url.split("?")[0] ?? url;
    const handler = routes[`${method} ${url}`] ?? routes[`${method} ${path}`];
    if (handler === undefined) {
      return json({ title: "not found" }, 404);
    }
    if (typeof handler === "function") {
      return (handler as Handler)(recorded);
    }
    return handler instanceof Response ? handler.clone() : json(handler);
  });
  return { fetch: impl, calls };
}

export interface RenderOptions {
  readonly routes?: Readonly<Record<string, unknown>>;
  readonly session?: Session;
  /** Path to render at, and the route pattern the element is mounted on. */
  readonly path?: string;
  readonly pattern?: string;
}

export interface Rendered extends RenderResult {
  readonly calls: Recorded[];
  readonly fetch: typeof fetch;
}

/** Renders `element` inside the console providers and a memory router. */
export function renderWithProviders(element: ReactNode, options: RenderOptions = {}): Rendered {
  const { fetch, calls } = fakeFetch({ "GET /gw/v1/session": options.session ?? SESSION, ...options.routes });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: options.pattern ?? "/", element },
      { path: "*", element: <p>other route</p> },
    ],
    { initialEntries: [options.path ?? "/"] },
  );
  const result = render(
    <Providers config={CONFIG} queryClient={queryClient} fetch={fetch}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { ...result, calls, fetch };
}

type Listener = (event: MessageEvent) => void;

/** Window stand-in for the bridge: records listeners and delivers fake message events. */
export class FakeWindow {
  readonly listeners = new Set<Listener>();
  onAdd: (() => void) | undefined;

  addEventListener(_type: "message", listener: Listener): void {
    this.listeners.add(listener);
    this.onAdd?.();
  }

  removeEventListener(_type: "message", listener: Listener): void {
    this.listeners.delete(listener);
  }

  deliver(init: { data: unknown; source: unknown; origin?: string; ports?: readonly MessagePort[] }): void {
    const event = { data: init.data, source: init.source, origin: init.origin ?? "null", ports: init.ports ?? [] } as unknown as MessageEvent;
    for (const listener of this.listeners) listener(event);
  }
}

/** Next message on a port, with a timeout. */
export function nextMessage(port: MessagePort, timeoutMs = 2000): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error("no message"));
    }, timeoutMs);
    port.addEventListener(
      "message",
      (event: MessageEvent) => {
        clearTimeout(timer);
        resolve(event.data);
      },
      { once: true },
    );
    port.start();
  });
}

/**
 * axe with colour contrast disabled: jsdom cannot render, so contrast is
 * verified on the design tokens in contrast.test.ts instead.
 */
export const axe = configureAxe({ rules: { "color-contrast": { enabled: false } } });

/** Renders the full route table of the console at `path`. */
export function renderApp(path: string, options: { routes?: Readonly<Record<string, unknown>>; session?: Session; config?: RuntimeConfig } = {}): Rendered {
  const { fetch, calls } = fakeFetch({ "GET /gw/v1/session": options.session ?? SESSION, ...options.routes });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const router = createMemoryRouter(appRoutes, { initialEntries: [path] });
  // As in production: the console is the content of the kit frame's main region (ADR-0084).
  const main = document.createElement("main");
  main.id = "pk-main";
  main.tabIndex = -1;
  document.body.append(main);
  const result = render(
    <Providers config={options.config ?? CONFIG} queryClient={queryClient} fetch={fetch}>
      <RouterProvider router={router} />
    </Providers>,
    { container: main },
  );
  return { ...result, calls, fetch };
}

/** Narrows a possibly missing element, failing the test with a clear message. */
export function present<T>(value: T | null | undefined, what = "element"): T {
  if (value === null || value === undefined) throw new Error(`${what} not found`);
  return value;
}

/** What the gateway's kit frame says about the page (ADR-0084). */
export interface KitFrame {
  readonly lang: "de" | "en";
  readonly theme: "light" | "dark" | null;
  /** The `papaia-studio-profile` meta; omitted: none (an older gateway). */
  readonly profile?: "papaia" | "standalone";
  readonly brand?: { readonly name: string; readonly suffix: string | null; readonly logo: string | null };
}

/**
 * Puts the document into the state the gateway's first byte leaves it in:
 * `<html lang data-theme>`, the frame's brand and the profile meta. Returns
 * the function that restores the plain test document.
 */
export function inKitFrame(frame: KitFrame): () => void {
  const root = document.documentElement;
  const shell = document.createElement("div");
  shell.className = "pk-shell";
  if (frame.brand !== undefined) {
    const brand = document.createElement("div");
    brand.className = "pk-brand";
    if (frame.brand.logo !== null) {
      const logo = document.createElement("img");
      logo.className = "pk-brand-logo";
      logo.setAttribute("src", frame.brand.logo);
      brand.append(logo);
    }
    const name = document.createElement("span");
    name.className = "pk-brand-name";
    name.textContent = frame.brand.name;
    brand.append(name);
    if (frame.brand.suffix !== null) {
      const suffix = document.createElement("span");
      suffix.className = "pk-brand-suffix";
      suffix.textContent = frame.brand.suffix;
      brand.append(suffix);
    }
    shell.append(brand);
  }
  document.body.append(shell);
  const meta = document.createElement("meta");
  if (frame.profile !== undefined) {
    meta.name = "papaia-studio-profile";
    meta.content = frame.profile;
    document.head.append(meta);
  }
  const before = root.lang;
  root.lang = frame.lang;
  if (frame.theme === null) root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", frame.theme);
  return () => {
    shell.remove();
    meta.remove();
    root.lang = before;
    root.removeAttribute("data-theme");
  };
}
