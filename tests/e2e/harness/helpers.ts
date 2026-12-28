/**
 * Test helpers for the harness suites: opening an app in the harness shell,
 * reading probe results from inside the frame, and querying the servers'
 * request logs.
 */
import { randomBytes } from "node:crypto";

import { expect, type APIRequestContext, type FrameLocator, type Page, type TestInfo } from "@playwright/test";

import { SHELL_ORIGIN, SINK_ORIGIN, type SandboxVariant } from "./config.ts";

export interface OpenOptions {
  /** `harness/<name>` or `templates/<name>`. */
  readonly app: string;
  readonly sandbox?: SandboxVariant;
  /** Serve the bundle without app-host headers (positive control, harness apps only). */
  readonly control?: boolean;
  /** Add an unbridged foreign frame next to the app. */
  readonly foreign?: boolean;
  /** Query parameters handed to the app document. */
  readonly appQuery?: Readonly<Record<string, string>>;
  /** Kiosk-style idle timer of the shell in seconds (bridge activity restarts it). */
  readonly idleSeconds?: number;
  /** How the shell's stand-in photo dialog answers `media.capture` (default: a fixture photo). */
  readonly capture?: "cancel";
}

/** Opens the harness shell with one app and returns a locator for the app frame. */
export async function openApp(page: Page, options: OpenOptions): Promise<FrameLocator> {
  const query = new URLSearchParams({ app: options.app, sandbox: options.sandbox ?? "spec" });
  if (options.control === true) {
    query.set("control", "1");
  }
  if (options.foreign === true) {
    query.set("foreign", "1");
  }
  if (options.idleSeconds !== undefined) {
    query.set("idle", String(options.idleSeconds));
  }
  if (options.capture !== undefined) {
    query.set("capture", options.capture);
  }
  if (options.appQuery !== undefined) {
    query.set("appq", new URLSearchParams(options.appQuery).toString());
  }
  await page.goto(`${SHELL_ORIGIN}/?${query.toString()}`);
  return page.frameLocator("#app-frame");
}

/**
 * A token unique to this test and project. Every URL a probe builds contains
 * it, so log queries cannot see requests from tests running in parallel.
 */
export function uniqueToken(testInfo: TestInfo): string {
  const raw = `${testInfo.project.name}-${testInfo.title}-${String(testInfo.retry)}-${String(Date.now())}`;
  return raw.toLowerCase().replace(/[^a-z0-9]+/gu, "-").slice(-80) + randomBytes(3).toString("hex");
}

export interface Hit {
  readonly server: "shell" | "app-host" | "sink";
  readonly method: string;
  readonly url: string;
  readonly origin: string | null;
  readonly upgrade: boolean;
}

/** Requests that reached the external sink with `token` in their URL. */
export async function sinkHits(request: APIRequestContext, token: string): Promise<Hit[]> {
  const response = await request.get(`${SINK_ORIGIN}/__sink/hits?token=${encodeURIComponent(token)}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as Hit[];
}

/** Requests that reached any harness server (shell, app-host, sink) with `token` in their URL. */
export async function allHits(request: APIRequestContext, token: string): Promise<Hit[]> {
  const response = await request.get(`${SHELL_ORIGIN}/__harness/hits?token=${encodeURIComponent(token)}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as Hit[];
}

export interface RpcRecord {
  readonly method: string;
  readonly appId: string;
  readonly appSlug: string;
  readonly version: string;
  readonly paramsBytes: number;
}

/** Gateway calls of the page's session (the page's cookies identify it). */
export async function gatewayCalls(page: Page): Promise<RpcRecord[]> {
  const response = await page.request.get(`${SHELL_ORIGIN}/__harness/state`);
  expect(response.ok()).toBe(true);
  const body = (await response.json()) as { rpc: RpcRecord[] };
  return body.rpc;
}

/** Activates the kill switch for the page's session in the emulated gateway. */
export async function killSwitch(page: Page): Promise<void> {
  const response = await page.request.post(`${SHELL_ORIGIN}/__harness/kill`);
  expect(response.ok()).toBe(true);
}

export interface ProbeResult {
  readonly result: string;
  readonly detail: string;
}

/** Waits for the probe app to finish and returns its results by probe name. */
export async function probeResults(frame: FrameLocator): Promise<Record<string, ProbeResult>> {
  await expect(frame.locator("body")).toHaveAttribute("data-done", "true", { timeout: 45_000 });
  const items = await frame.locator("#results li").evaluateAll((elements) =>
    elements.map((element) => {
      const data = (element as HTMLElement).dataset;
      return [data["probe"] ?? "", { result: data["result"] ?? "", detail: data["detail"] ?? "" }] as const;
    }),
  );
  return Object.fromEntries(items);
}

/** Shell-side observations mirrored into `window.__harness`. */
export interface ShellState {
  readonly securityEvents: { kind: string; method?: string }[];
  readonly notifications: { message: string; level: string }[];
  readonly clipboard: string[];
  readonly titles: string[];
  readonly navigations: string[];
  readonly downloads: { filename: string; format: string; size: number }[];
  readonly killedCount: number;
  readonly connected: boolean;
  readonly activityCount: number;
  readonly idleExpired: boolean;
  /** `maxEdge` of every photo request the shell answered. */
  readonly captures: number[];
}

export async function shellState(page: Page): Promise<ShellState> {
  return page.evaluate(() => (window as unknown as { __harness: ShellState }).__harness);
}
