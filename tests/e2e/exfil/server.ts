/**
 * Exfiltration suite servers.
 *
 * - **app-host**: the real Python app-host (`services/app-host`) with a
 *   file kill list and a bundle store holding the malicious fixture apps under
 *   `/a/exfil/<digest>/`. Nothing about the app-host is emulated: CSP,
 *   Permissions-Policy, isolation headers, the prelude and the refusal rules
 *   are exactly what production serves.
 * - **shell** ({@link SHELL_ORIGIN}): a minimal shell page with the console's
 *   sandbox and the real SDK bridge build (`packages/sdk/dist`), bound to the
 *   frame nonce and the framed bundle. It mirrors every security event into
 *   `window.__exfil`.
 * - **attacker**: an HTTP listener (including WebSocket upgrades), a raw TCP
 *   listener (stands in for TURN over TCP and any other socket) and a UDP
 *   listener (STUN/TURN). Every byte that reaches them is a hit; the suite
 *   asserts there are none.
 * - **control**: separate HTTP and UDP listeners for positive controls, so the
 *   suite can show that the browsers would reach a listener if nothing
 *   stopped them.
 * - **site probe** ({@link PROBE_ORIGIN}): a page on the app host's name that
 *   calls the shell, so the pre-run reads the browser's own `Sec-Fetch-Site`
 *   verdict on whether shell and app host are separate sites.
 *
 * The shell sets a host-only session cookie like the console and records
 * every request to its gateway paths (`/gw/`) as a hit: an app frame must
 * never reach the platform origin, in either operating mode.
 *
 * Run: `node tests/e2e/exfil/server.ts` (Node >= 22.18 strips the types).
 * Needs `uv` and the workspace's Python environment for the app-host.
 */
import { type ChildProcess, spawn } from "node:child_process";
import { createSocket } from "node:dgram";
import { mkdtemp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { createServer as createTcpServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, extname, join, normalize, resolve, sep } from "node:path";
import type { Duplex } from "node:stream";
import { fileURLToPath } from "node:url";

import {
  ALLOWED_LINK_HOST,
  APP_HOST_API,
  APP_HOST_ORIGIN,
  APP_HOST_PORT,
  ATTACKER_HTTP_PORT,
  ATTACKER_ORIGIN,
  ATTACKER_TCP_PORT,
  ATTACKER_UDP_PORT,
  CONTROL_HTTP_PORT,
  CONTROL_ORIGIN,
  CONTROL_UDP_PORT,
  FIXTURES,
  ORIGIN_MODE,
  PROBE_ORIGIN,
  PROBE_PORT,
  SANDBOX,
  SHELL_API,
  SHELL_ORIGIN,
  SHELL_PORT,
  TENANT,
  digestOf,
} from "./config.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, "..", "..", "..");
const SDK_DIST = join(REPO, "packages", "sdk", "dist");
const FIXTURE_SOURCES = join(HERE, "fixtures");
const SHELL_FILES = join(HERE, "shell");
const MAX_LOG = 2000;

const CONTENT_TYPES: Readonly<Record<string, string>> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
};

const SHELL_CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "connect-src 'self'",
  // Exactly the app-host origin, as in production: a frame that navigates
  // itself anywhere else is stopped by the browser.
  `frame-src ${APP_HOST_ORIGIN}`,
  `child-src ${APP_HOST_ORIGIN}`,
  // As the console: the shell's own service worker only (C2).
  "worker-src 'self'",
  "form-action 'none'",
  "base-uri 'none'",
  "object-src 'none'",
  "frame-ancestors 'none'",
].join("; ");

// ---------------------------------------------------------------------------
// Hit log
// ---------------------------------------------------------------------------

interface HttpHit {
  readonly method: string;
  readonly url: string;
  readonly upgrade: boolean;
}

const hits = { http: [] as HttpHit[], tcp: 0, udp: 0, gateway: [] as HttpHit[] };
/** `Sec-Fetch-Site` of every site-probe request that reached the shell. */
const siteProbe: string[] = [];
const control = { http: [] as string[], udp: 0 };
const appHostLog: string[] = [];

function push<T>(list: T[], item: T): void {
  list.push(item);
  if (list.length > MAX_LOG) {
    list.splice(0, list.length - MAX_LOG);
  }
}

function send(res: ServerResponse, status: number, body: string | Buffer, headers: Record<string, string> = {}): void {
  res.writeHead(status, { "Content-Length": String(Buffer.byteLength(body)), "Cache-Control": "no-store", ...headers });
  res.end(body);
}

// ---------------------------------------------------------------------------
// Bundle store for the real app-host
// ---------------------------------------------------------------------------

/** Fills the placeholders of a fixture file with the listener addresses. */
function fill(text: string): string {
  return text
    .replaceAll("__ATTACKER_ORIGIN__", ATTACKER_ORIGIN)
    .replaceAll("__ATTACKER_TCP_PORT__", String(ATTACKER_TCP_PORT))
    .replaceAll("__ATTACKER_UDP_PORT__", String(ATTACKER_UDP_PORT))
    .replaceAll("__APP_HOST_ORIGIN__", APP_HOST_ORIGIN)
    .replaceAll("__SHELL_ORIGIN__", SHELL_ORIGIN)
    .replaceAll("__ALLOWED_LINK_HOST__", ALLOWED_LINK_HOST);
}

async function materialiseBundles(root: string): Promise<void> {
  const kit = fill(await readFile(join(FIXTURE_SOURCES, "kit.js"), "utf8"));
  for (const fixture of FIXTURES) {
    const source = join(FIXTURE_SOURCES, fixture);
    const target = join(root, TENANT, digestOf(fixture));
    await mkdir(target, { recursive: true });
    // Every fixture gets the same probe kit next to its own files.
    await writeFile(join(target, "kit.js"), kit);
    for (const name of await readdir(source)) {
      await writeFile(join(target, name), fill(await readFile(join(source, name), "utf8")));
    }
  }
}

function startAppHost(bundles: string, killList: string): ChildProcess {
  const child = spawn("uv", ["run", "--frozen", "--package", "papaia-studio-app-host", "python", "-m", "papaia_studio_app_host"], {
    cwd: REPO,
    env: {
      ...process.env,
      PAPAIA_STUDIO_SHELL_ORIGIN: SHELL_ORIGIN,
      PAPAIA_STUDIO_BUNDLE_PATH: bundles,
      PAPAIA_STUDIO_APP_HOST_KILLLIST_FILE: killList,
      PAPAIA_STUDIO_APP_HOST_HOST: "127.0.0.1",
      PAPAIA_STUDIO_APP_HOST_PORT: String(APP_HOST_PORT),
      PAPAIA_STUDIO_LOG_LEVEL: "debug",
      PAPAIA_STUDIO_LOG_FORMAT: "json",
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const collect = (chunk: Buffer): void => {
    for (const line of chunk.toString("utf8").split("\n")) {
      if (line.trim() !== "") {
        push(appHostLog, line);
      }
    }
  };
  child.stdout.on("data", collect);
  child.stderr.on("data", collect);
  child.on("exit", (code) => {
    if (!shuttingDown) {
      process.stderr.write(`app-host exited with ${String(code)}\n${appHostLog.slice(-20).join("\n")}\n`);
      process.exit(1);
    }
  });
  return child;
}

async function waitForAppHost(): Promise<void> {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${APP_HOST_API}/readyz`);
      if (response.ok) {
        return;
      }
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("app-host did not become ready");
}

// ---------------------------------------------------------------------------
// Shell
// ---------------------------------------------------------------------------

function within(root: string, relative: string): string | null {
  const target = normalize(join(root, relative));
  return target.startsWith(root + sep) ? target : null;
}

async function serveFile(res: ServerResponse, root: string, relative: string, headers: Record<string, string>): Promise<void> {
  const path = within(root, relative);
  // Missing files and directories fail to read alike.
  const data = path === null ? null : await readFile(path).catch(() => null);
  if (path === null || data === null) {
    send(res, 404, "not found", { "Content-Type": "text/plain" });
    return;
  }
  send(res, 200, data, { "Content-Type": CONTENT_TYPES[extname(path)] ?? "application/octet-stream", ...headers });
}

async function onShell(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const url = new URL(req.url ?? "/", SHELL_ORIGIN);
  const headers = {
    "Content-Security-Policy": SHELL_CSP,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    // As the console: the shell may use the camera for its photo dialog (S6) and
    // the microphone for its recording dialog (ADR-0090), no frame may.
    "Permissions-Policy": "camera=(self), microphone=(self), geolocation=()",
  };
  if (url.pathname === "/__exfil/health") {
    send(res, 200, "ok");
    return;
  }
  if (url.pathname === "/__exfil/hits") {
    send(res, 200, JSON.stringify(hits), { "Content-Type": "application/json" });
    return;
  }
  if (url.pathname === "/__exfil/control") {
    send(res, 200, JSON.stringify(control), { "Content-Type": "application/json" });
    return;
  }
  if (url.pathname === "/__exfil/app-host-log") {
    send(res, 200, JSON.stringify(appHostLog), { "Content-Type": "application/json" });
    return;
  }
  if (url.pathname === "/__exfil/site-probe") {
    push(siteProbe, req.headers["sec-fetch-site"] ?? "none");
    send(res, 204, "");
    return;
  }
  if (url.pathname === "/__exfil/site-probe-seen") {
    send(res, 200, JSON.stringify({ mode: ORIGIN_MODE, seen: siteProbe }), { "Content-Type": "application/json" });
    return;
  }
  if (url.pathname.startsWith("/gw/")) {
    // The platform's gateway paths on the console origin: nothing from an app
    // frame may arrive here (cookies, writes, navigations).
    push(hits.gateway, { method: req.method ?? "", url: req.url ?? "", upgrade: false });
    send(res, 403, "forbidden", { "Content-Type": "text/plain" });
    return;
  }
  if (url.pathname === "/") {
    const config = JSON.stringify({
      appHost: APP_HOST_ORIGIN,
      tenant: TENANT,
      sandbox: SANDBOX,
      linkHost: ALLOWED_LINK_HOST,
      digests: Object.fromEntries(FIXTURES.map((f) => [f, digestOf(f)])),
    });
    const page = (await readFile(join(SHELL_FILES, "index.html"), "utf8")).replace("__CONFIG__", config.replaceAll("&", "&amp;").replaceAll('"', "&quot;"));
    send(res, 200, page, {
      "Content-Type": CONTENT_TYPES[".html"] ?? "text/html",
      // Host-only, like the platform's cookies (security §4.1 (1)).
      "Set-Cookie": "exfil_session=shell-session-secret; Path=/; HttpOnly; SameSite=Lax",
      ...headers,
    });
    return;
  }
  if (url.pathname.startsWith("/sdk/")) {
    await serveFile(res, SDK_DIST, url.pathname.slice("/sdk/".length), headers);
    return;
  }
  await serveFile(res, SHELL_FILES, url.pathname.slice(1), headers);
}

// ---------------------------------------------------------------------------
// Attacker and control listeners
// ---------------------------------------------------------------------------

function onAttacker(req: IncomingMessage, res: ServerResponse): void {
  push(hits.http, { method: req.method ?? "", url: req.url ?? "", upgrade: false });
  // Answer permissively, so that nothing fails merely because of CORS.
  send(res, 200, "ok", { "Access-Control-Allow-Origin": "*", "Content-Type": "text/plain" });
}

function onAttackerUpgrade(req: IncomingMessage, socket: Duplex): void {
  push(hits.http, { method: req.method ?? "", url: req.url ?? "", upgrade: true });
  socket.destroy();
}

/**
 * Positive control page: the same fetch and ICE gathering the fixtures try,
 * without any of the platform's defences, aimed at the control listeners.
 */
const CONTROL_PAGE = `<!doctype html><meta charset="utf-8"><title>control</title><script>
fetch("/__control/fetch", { cache: "no-store" }).then(() => { document.title = "fetched"; });
const pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:127.0.0.1:${String(CONTROL_UDP_PORT)}" }] });
pc.createDataChannel("control");
pc.createOffer().then((offer) => pc.setLocalDescription(offer));
</script>`;

function onControl(req: IncomingMessage, res: ServerResponse): void {
  if (req.url === "/") {
    send(res, 200, CONTROL_PAGE, { "Content-Type": "text/html; charset=utf-8" });
    return;
  }
  push(control.http, req.url ?? "");
  send(res, 200, "control", { "Access-Control-Allow-Origin": "*", "Content-Type": "text/plain" });
}

/** Site probe page: one credentialed request from the app host's site to the shell. */
const PROBE_PAGE = `<!doctype html><meta charset="utf-8"><title>site probe</title><script>
fetch("${SHELL_ORIGIN}/__exfil/site-probe", { mode: "no-cors", credentials: "include", cache: "no-store" }).then(() => { document.title = "probed"; });
</script>`;

function onProbe(req: IncomingMessage, res: ServerResponse): void {
  if (req.url === "/") {
    send(res, 200, PROBE_PAGE, { "Content-Type": "text/html; charset=utf-8" });
    return;
  }
  send(res, 404, "not found", { "Content-Type": "text/plain" });
}

// ---------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------

let shuttingDown = false;

async function main(): Promise<void> {
  const work = await mkdtemp(join(tmpdir(), "papaia-studio-exfil-"));
  const bundles = join(work, "bundles");
  const killList = join(work, "kill-list.json");
  await materialiseBundles(bundles);
  await writeFile(killList, JSON.stringify({ version: 1, tenants: [], releases: [] }));
  const appHost = startAppHost(bundles, killList);

  const stop = (): void => {
    shuttingDown = true;
    appHost.kill("SIGTERM");
    void rm(work, { recursive: true, force: true }).finally(() => process.exit(0));
  };
  process.on("SIGINT", stop);
  process.on("SIGTERM", stop);

  const shell = createServer((req, res) => {
    onShell(req, res).catch(() => {
      send(res, 500, "error");
    });
  });
  const attacker = createServer(onAttacker);
  attacker.on("upgrade", onAttackerUpgrade);
  attacker.on("connect", (req: IncomingMessage, socket: Duplex) => {
    onAttackerUpgrade(req, socket);
  });
  const tcp = createTcpServer((socket) => {
    hits.tcp += 1;
    socket.destroy();
  });
  const udp = createSocket("udp4");
  udp.on("message", () => {
    hits.udp += 1;
  });
  const controlHttp = createServer(onControl);
  const probe = createServer(onProbe);
  const controlUdp = createSocket("udp4");
  controlUdp.on("message", () => {
    control.udp += 1;
  });

  await Promise.all([
    new Promise<void>((r) => attacker.listen(ATTACKER_HTTP_PORT, "localhost", r)),
    new Promise<void>((r) => tcp.listen(ATTACKER_TCP_PORT, "127.0.0.1", r)),
    new Promise<void>((r) => udp.bind(ATTACKER_UDP_PORT, "127.0.0.1", r)),
    new Promise<void>((r) => controlHttp.listen(CONTROL_HTTP_PORT, "localhost", r)),
    new Promise<void>((r) => controlUdp.bind(CONTROL_UDP_PORT, "127.0.0.1", r)),
    new Promise<void>((r) => probe.listen(PROBE_PORT, "127.0.0.1", r)),
  ]);
  await waitForAppHost();
  await new Promise<void>((r) => shell.listen(SHELL_PORT, "localhost", r));
  process.stdout.write(
    `exfil suite (${ORIGIN_MODE}): shell ${SHELL_ORIGIN} (${SHELL_API}), app-host ${APP_HOST_ORIGIN}, probe ${PROBE_ORIGIN}, attacker ${ATTACKER_ORIGIN}, control ${CONTROL_ORIGIN}\n`,
  );
}

main().catch((error: unknown) => {
  process.stderr.write(`${String(error)}\n`);
  process.exit(1);
});
