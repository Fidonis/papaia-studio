/**
 * Self-contained sandbox test harness.
 *
 * Starts three HTTP servers on localhost so the browser-level guarantees of
 * spec section 3 can be tested without the full stack:
 *
 * - **shell** ({@link SHELL_ORIGIN}): the harness shell page, the real SDK
 *   bridge build (`packages/sdk/dist`), and an emulated gateway at
 *   `POST /gw/v1/rpc` with session cookie, double-submit CSRF and the
 *   protocol's strict request validation. Answers come from the SDK mock
 *   transport with the app's fixtures, so the browser runs the production
 *   fetch transport against a gateway-shaped endpoint.
 * - **app-host** ({@link APP_HOST_ORIGIN}): serves harness apps and the
 *   templates with exactly the app-host security headers, plus the vendored
 *   SDK at `vendor/papaia-studio-sdk/`. A `/nocsp/` prefix serves the same files
 *   without headers; tests use it as a positive control, proving that a
 *   probe which is blocked under the real policy would have worked otherwise.
 * - **sink** ({@link SINK_ORIGIN}): an "external" server that records every
 *   request, including WebSocket upgrades. A blocked exfiltration attempt is
 *   one that never shows up here.
 *
 * Run: `node tests/e2e/harness/server.ts` (Node >= 22.18 strips the types).
 */
import { createHash, randomBytes } from "node:crypto";
import { readFile, stat } from "node:fs/promises";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { Duplex } from "node:stream";
import { dirname, extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { createMockTransport, parseMockFixtures, type MockTransport } from "../../../packages/sdk/dist/mock/index.js";
import {
  APP_HEADERS,
  APP_HOST_ORIGIN,
  APP_HOST_PORT,
  CSRF_COOKIE,
  CSRF_HEADER,
  SANDBOX_VARIANTS,
  SESSION_COOKIE,
  SHELL_APP_ID,
  SHELL_CSP,
  SHELL_ORIGIN,
  SHELL_PORT,
  SHELL_RELEASE,
  SINK_ORIGIN,
  SINK_PORT,
} from "./config.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");
const SDK_DIST = join(REPO, "packages", "sdk", "dist");
const TEMPLATES = join(REPO, "templates");
const HARNESS_APPS = join(HERE, "apps");
const HARNESS_FIXTURES = join(HERE, "fixtures");
const SHELL_FILES = join(HERE, "shell");

/** Upper bound of a gateway request body; the bridge limit (1 MiB) is lower. */
const MAX_RPC_BODY = 2 * 1024 * 1024;
const MAX_LOG = 5000;

const CONTENT_TYPES: Readonly<Record<string, string>> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".gif": "image/gif",
  ".png": "image/png",
  ".csv": "text/csv; charset=utf-8",
  ".md": "text/markdown; charset=utf-8",
  ".yaml": "text/yaml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
};

/** 1x1 transparent GIF, so that a successful image beacon really loads. */
const PIXEL = Buffer.from("R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==", "base64");

// ---------------------------------------------------------------------------
// State
// ---------------------------------------------------------------------------

/** One gateway call as the emulated gateway received it (no payloads, like the access log). */
interface RpcRecord {
  readonly method: string;
  readonly appId: string;
  readonly appSlug: string;
  readonly version: string;
  readonly paramsBytes: number;
}

interface Session {
  readonly csrf: string;
  readonly transports: Map<string, MockTransport>;
  readonly rpc: RpcRecord[];
  killed: boolean;
}

interface Hit {
  readonly server: "shell" | "app-host" | "sink";
  readonly method: string;
  readonly url: string;
  readonly origin: string | null;
  readonly upgrade: boolean;
}

const sessions = new Map<string, Session>();
const hits: Hit[] = [];

function record(hit: Hit): void {
  hits.push(hit);
  if (hits.length > MAX_LOG) {
    hits.splice(0, hits.length - MAX_LOG);
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function send(res: ServerResponse, status: number, body: string | Buffer, headers: Record<string, string> = {}): void {
  res.writeHead(status, { "Content-Length": String(Buffer.byteLength(body)), ...headers });
  res.end(body);
}

function sendJson(res: ServerResponse, status: number, value: unknown, headers: Record<string, string> = {}): void {
  send(res, status, JSON.stringify(value), { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...headers });
}

function cookies(req: IncomingMessage): Map<string, string> {
  const result = new Map<string, string>();
  for (const part of (req.headers.cookie ?? "").split(";")) {
    const index = part.indexOf("=");
    if (index > 0) {
      result.set(part.slice(0, index).trim(), part.slice(index + 1).trim());
    }
  }
  return result;
}

/**
 * Resolves `relative` inside `root` and refuses anything that would escape it
 * (`..`, absolute paths, encoded separators).
 */
function within(root: string, relative: string): string | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(relative);
  } catch {
    return null;
  }
  if (decoded.includes("\0") || decoded.includes("\\")) {
    return null;
  }
  const target = normalize(join(root, decoded));
  return target === root || target.startsWith(root + sep) ? target : null;
}

async function readFileIfExists(path: string): Promise<Buffer | null> {
  try {
    const info = await stat(path);
    return info.isFile() ? await readFile(path) : null;
  } catch {
    return null;
  }
}

async function readBody(req: IncomingMessage, limit: number): Promise<Buffer | null> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const buffer = chunk as Buffer;
    size += buffer.length;
    if (size > limit) {
      return null;
    }
    chunks.push(buffer);
  }
  return Buffer.concat(chunks);
}

function contentType(path: string): string {
  if (path.endsWith(".d.ts")) {
    return "text/plain; charset=utf-8";
  }
  return CONTENT_TYPES[extname(path)] ?? "application/octet-stream";
}

// ---------------------------------------------------------------------------
// Shell server and emulated gateway
// ---------------------------------------------------------------------------

function newSession(): [string, Session] {
  const id = randomBytes(18).toString("base64url");
  const session: Session = { csrf: randomBytes(18).toString("base64url"), transports: new Map(), rpc: [], killed: false };
  sessions.set(id, session);
  return [id, session];
}

function sessionOf(req: IncomingMessage): Session | undefined {
  const id = cookies(req).get(SESSION_COOKIE);
  return id === undefined ? undefined : sessions.get(id);
}

/** Fixture file for an app slug: harness apps are prefixed `harness-`, everything else is a template. */
function fixturePath(slug: string): string | null {
  if (!/^[a-z0-9-]{3,40}$/u.test(slug)) {
    return null;
  }
  return slug.startsWith("harness-")
    ? join(HARNESS_FIXTURES, `${slug.slice("harness-".length)}.json`)
    : join(TEMPLATES, slug, "fixtures", "gateway.json");
}

async function transportFor(session: Session, slug: string): Promise<MockTransport | null> {
  const existing = session.transports.get(slug);
  if (existing !== undefined) {
    return existing;
  }
  const path = fixturePath(slug);
  const text = path === null ? null : await readFileIfExists(path);
  if (text === null) {
    return null;
  }
  const transport = createMockTransport(parseMockFixtures(JSON.parse(text.toString("utf8"))));
  session.transports.set(slug, transport);
  return transport;
}

const RPC_FIELDS = ["v", "id", "app_id", "app_slug", "version", "method", "params"] as const;

function rpcError(code: string): { ok: false; error: { code: string; message_key: string } } {
  return { ok: false, error: { code, message_key: `error.${code}` } };
}

/**
 * `POST /gw/v1/rpc`, following PROTOCOL.md section 5: session and CSRF first,
 * then a strict envelope (unknown fields rejected), then the mock answer.
 */
async function handleRpc(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const session = sessionOf(req);
  if (session === undefined) {
    sendJson(res, 401, rpcError("session_expired"));
    return;
  }
  if (req.headers[CSRF_HEADER.toLowerCase()] !== session.csrf || cookies(req).get(CSRF_COOKIE) !== session.csrf) {
    sendJson(res, 403, rpcError("forbidden"));
    return;
  }
  if (!(req.headers["content-type"] ?? "").startsWith("application/json")) {
    sendJson(res, 415, rpcError("invalid_params"));
    return;
  }
  const body = await readBody(req, MAX_RPC_BODY);
  if (body === null) {
    sendJson(res, 413, rpcError("payload_too_large"));
    return;
  }
  let envelope: unknown;
  try {
    envelope = JSON.parse(body.toString("utf8"));
  } catch {
    sendJson(res, 400, rpcError("invalid_params"));
    return;
  }
  if (
    typeof envelope !== "object" ||
    envelope === null ||
    Array.isArray(envelope) ||
    Object.keys(envelope).some((key) => !(RPC_FIELDS as readonly string[]).includes(key))
  ) {
    sendJson(res, 400, rpcError("invalid_params"));
    return;
  }
  const e = envelope as Record<string, unknown>;
  const { id, app_id: appId, app_slug: appSlug, version, method, params } = e;
  if (
    e["v"] !== 1 ||
    typeof id !== "string" ||
    typeof appId !== "string" ||
    typeof appSlug !== "string" ||
    typeof version !== "string" ||
    typeof method !== "string" ||
    typeof params !== "object" ||
    params === null ||
    Array.isArray(params)
  ) {
    sendJson(res, 400, rpcError("invalid_params"));
    return;
  }
  session.rpc.push({ method, appId, appSlug, version, paramsBytes: Buffer.byteLength(JSON.stringify(params)) });
  if (session.killed) {
    sendJson(res, 200, rpcError("killed"));
    return;
  }
  const transport = await transportFor(session, appSlug);
  if (transport === null) {
    sendJson(res, 200, rpcError("not_found"));
    return;
  }
  const controller = new AbortController();
  res.on("close", () => {
    controller.abort();
  });
  const response = await transport.call(
    {
      id,
      method: method as Parameters<MockTransport["call"]>[0]["method"],
      params: params as Record<string, unknown>,
      app: { appId, appSlug, version },
    },
    controller.signal,
  );
  sendJson(res, 200, response);
}

async function serveFrom(root: string, relative: string, res: ServerResponse, headers: Record<string, string>): Promise<void> {
  const path = within(root, relative);
  const data = path === null ? null : await readFileIfExists(path);
  if (path === null || data === null) {
    send(res, 404, "not found", { "Content-Type": "text/plain; charset=utf-8", ...headers });
    return;
  }
  send(res, 200, data, { "Content-Type": contentType(path), "Cache-Control": "no-store", ...headers });
}

async function handleShell(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const url = new URL(req.url ?? "/", SHELL_ORIGIN);
  record({ server: "shell", method: req.method ?? "GET", url: url.pathname + url.search, origin: req.headers.origin ?? null, upgrade: false });
  const securityHeaders = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
  };

  if (req.method === "POST" && url.pathname === "/gw/v1/rpc") {
    await handleRpc(req, res);
    return;
  }
  if (url.pathname === "/__harness/health") {
    sendJson(res, 200, { ok: true });
    return;
  }
  if (url.pathname === "/__harness/state") {
    const session = sessionOf(req);
    sendJson(res, session === undefined ? 401 : 200, session === undefined ? {} : { rpc: session.rpc, killed: session.killed });
    return;
  }
  if (req.method === "POST" && url.pathname === "/__harness/kill") {
    const session = sessionOf(req);
    if (session === undefined) {
      sendJson(res, 401, {});
      return;
    }
    session.killed = true;
    sendJson(res, 200, { killed: true });
    return;
  }
  if (url.pathname === "/__harness/hits") {
    const token = url.searchParams.get("token") ?? "";
    sendJson(res, 200, token.length < 8 ? [] : hits.filter((hit) => hit.url.includes(token)));
    return;
  }
  if (url.pathname === "/" || url.pathname === "/index.html") {
    const harnessConfig = {
      appHost: APP_HOST_ORIGIN,
      appId: SHELL_APP_ID,
      release: SHELL_RELEASE,
      csrfCookie: CSRF_COOKIE,
      sandbox: SANDBOX_VARIANTS,
    };
    const template = await readFile(join(SHELL_FILES, "index.html"), "utf8");
    const html = template.replace("%HARNESS_CONFIG%", JSON.stringify(harnessConfig).replace(/&/gu, "&amp;").replace(/"/gu, "&quot;"));
    const headers: Record<string, string> = { "Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": SHELL_CSP, "Cache-Control": "no-store", ...securityHeaders };
    // Every shell page load starts a fresh session, so tests never share state.
    const [id, session] = newSession();
    res.setHeader("Set-Cookie", [
      `${SESSION_COOKIE}=${id}; Path=/; HttpOnly; SameSite=Lax`,
      `${CSRF_COOKIE}=${session.csrf}; Path=/; SameSite=Lax`,
    ]);
    send(res, 200, html, headers);
    return;
  }
  if (url.pathname.startsWith("/sdk/")) {
    await serveFrom(SDK_DIST, url.pathname.slice("/sdk/".length), res, { "Content-Security-Policy": SHELL_CSP, ...securityHeaders });
    return;
  }
  await serveFrom(SHELL_FILES, url.pathname.slice(1), res, { "Content-Security-Policy": SHELL_CSP, ...securityHeaders });
}

// ---------------------------------------------------------------------------
// App-host
// ---------------------------------------------------------------------------

/**
 * `/a/harness/<app>/<file>` and `/a/templates/<name>/<file>`; with `/nocsp`
 * in front, the same file without the app-host headers. Any
 * `vendor/papaia-studio-sdk/<file>` is served from the SDK build, which is what
 * `templates/scripts/vendor-sdk.mjs` would copy there.
 */
async function handleAppHost(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const url = new URL(req.url ?? "/", APP_HOST_ORIGIN);
  record({ server: "app-host", method: req.method ?? "GET", url: url.pathname + url.search, origin: req.headers.origin ?? null, upgrade: false });
  let path = url.pathname;
  let headers: Record<string, string> = { ...APP_HEADERS };
  if (path.startsWith("/nocsp/")) {
    path = path.slice("/nocsp".length);
    // No CSP, frame-ancestors or Permissions-Policy; CORS stays because
    // module scripts cannot load from an opaque origin without it (ADR-0014).
    headers = { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*" };
  }
  const match = /^\/a\/(harness|templates)\/([a-z0-9-]{1,40})\/(.+)$/u.exec(path);
  if (match === null || req.method !== "GET") {
    send(res, 404, "not found", { "Content-Type": "text/plain; charset=utf-8", ...headers });
    return;
  }
  const [, kind = "", name = "", rest = ""] = match;
  if (kind === "templates" && headers["Content-Security-Policy"] === undefined) {
    // The control variant exists for probes only; templates are always served under the real policy.
    send(res, 404, "not found", { "Content-Type": "text/plain; charset=utf-8" });
    return;
  }
  if (rest.startsWith("vendor/papaia-studio-sdk/")) {
    const file = rest.slice("vendor/papaia-studio-sdk/".length);
    if (file.includes("/")) {
      send(res, 404, "not found", { "Content-Type": "text/plain; charset=utf-8", ...headers });
      return;
    }
    await serveFrom(SDK_DIST, file, res, headers);
    return;
  }
  await serveFrom(join(kind === "harness" ? HARNESS_APPS : TEMPLATES, name), rest, res, headers);
}

// ---------------------------------------------------------------------------
// Sink ("external" server)
// ---------------------------------------------------------------------------

function sinkFramePage(src: string): string {
  // A foreign page that tries to frame an app. `frame-ancestors` must stop it.
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>sink-frame: waiting</title></head>
<body><h1>Foreign page</h1><iframe id="victim" title="framed app" sandbox="allow-scripts" src="${src.replace(/"/gu, "&quot;")}"></iframe>
<script>
window.addEventListener("message", function (event) {
  if (event.data && event.data.ns === "papaia-studio") { document.title = "sink-frame: app loaded"; }
});
</script></body></html>`;
}

function handleSink(req: IncomingMessage, res: ServerResponse): void {
  const url = new URL(req.url ?? "/", SINK_ORIGIN);
  if (url.pathname === "/__sink/hits") {
    const token = url.searchParams.get("token") ?? "";
    sendJson(res, 200, token.length < 8 ? [] : hits.filter((hit) => hit.server === "sink" && hit.url.includes(token)));
    return;
  }
  record({ server: "sink", method: req.method ?? "GET", url: url.pathname + url.search, origin: req.headers.origin ?? null, upgrade: false });
  const cors = { "Access-Control-Allow-Origin": "*", "Cache-Control": "no-store" };
  if (url.pathname === "/frame") {
    const src = url.searchParams.get("src") ?? "";
    send(res, src.startsWith(APP_HOST_ORIGIN) ? 200 : 400, sinkFramePage(src), { "Content-Type": "text/html; charset=utf-8", ...cors });
    return;
  }
  if (url.pathname.startsWith("/img/")) {
    send(res, 200, PIXEL, { "Content-Type": "image/gif", ...cors });
    return;
  }
  if (url.pathname.startsWith("/page/")) {
    send(res, 200, "<!doctype html><title>sink page</title><p>external page</p>", { "Content-Type": "text/html; charset=utf-8", ...cors });
    return;
  }
  send(res, 200, "ok", { "Content-Type": "text/plain; charset=utf-8", ...cors });
}

/** Completes a WebSocket handshake (RFC 6455) so that an unblocked socket really opens. */
function handleSinkUpgrade(req: IncomingMessage, socket: Duplex): void {
  const url = new URL(req.url ?? "/", SINK_ORIGIN);
  record({ server: "sink", method: "UPGRADE", url: url.pathname + url.search, origin: req.headers.origin ?? null, upgrade: true });
  const key = req.headers["sec-websocket-key"];
  if (typeof key !== "string") {
    socket.destroy();
    return;
  }
  const accept = createHash("sha1").update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest("base64");
  socket.write(
    `HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`,
  );
  setTimeout(() => socket.destroy(), 2000).unref();
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------

function guard(handler: (req: IncomingMessage, res: ServerResponse) => Promise<void> | void) {
  return (req: IncomingMessage, res: ServerResponse): void => {
    Promise.resolve(handler(req, res)).catch((error: unknown) => {
      console.error(error);
      if (!res.headersSent) {
        send(res, 500, "internal error", { "Content-Type": "text/plain; charset=utf-8" });
      } else {
        res.destroy();
      }
    });
  };
}

const shell = createServer(guard(handleShell));
const appHost = createServer(guard(handleAppHost));
const sink = createServer(guard(handleSink));
sink.on("upgrade", handleSinkUpgrade);
appHost.on("upgrade", (_req: IncomingMessage, socket: Duplex) => socket.destroy());
shell.on("upgrade", (_req: IncomingMessage, socket: Duplex) => socket.destroy());

// Loopback only. `localhost` in the shell and sink origins resolves to it;
// binding explicitly avoids depending on whether Node picks ::1 or 127.0.0.1.
shell.listen(SHELL_PORT, "127.0.0.1");
appHost.listen(APP_HOST_PORT, "127.0.0.1");
sink.listen(SINK_PORT, "127.0.0.1");
console.log(`harness: shell ${SHELL_ORIGIN}, app-host ${APP_HOST_ORIGIN}, sink ${SINK_ORIGIN}`);

for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.on(signal, () => {
    shell.close();
    appHost.close();
    sink.close();
    process.exit(0);
  });
}
