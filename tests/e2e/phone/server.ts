/**
 * Server of the phone suite (ADR-0105): the production build of the console in
 * the kit frame the gateway renders, a block app from the repository's template
 * on its own origin under the app policy, and the SDK's mock gateway for the
 * app's data. Documents, policy, web app manifests and symbols come from the
 * real Python code (`render.py`).
 *
 * Run: `node tests/e2e/phone/server.ts` after `npm run build -w @papaia-studio/console`.
 */
import { spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { dirname, extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { createMockTransport, type MockTransport, parseMockFixtures } from "../../../packages/sdk/dist/mock/index.js";
import { APP_HEADERS, SHELL_ORIGIN } from "../harness/config.ts";
import { DRIVERS, HIDDEN, ORDERS, PHONE_APP_ORIGIN, PHONE_APP_PORT, PHONE_ORIGIN, PHONE_PORT, SESSION, STOCK } from "./config.ts";
import { driverRows, labelScreens, orderRows, orderScreens } from "./screens.ts";

/** The builder's templates, as the console ships them (loaded like the e2e suite does). */
const { starterScreens } = (await import("@papaia-studio/blocks")) as unknown as { starterScreens: (kind: string, options: { locale: "de" | "en" }) => object };

type Lang = "de" | "en";

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const DIST = join(REPO, "apps", "console", "dist");
const TEMPLATE = join(REPO, "templates", "block-app");
const TYPES: Readonly<Record<string, string>> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".woff2": "font/woff2",
};

const APPS = [
  { ...ORDERS, name: "Aufträge für Fahrer", home_screen: { name: "Aufträge", icon: "truck", color: "teal" } },
  { ...STOCK, name: "Lagerbestand", home_screen: { icon: "boxes", color: "purple" } },
  { ...HIDDEN, name: "Geheimer Plan" },
  { ...DRIVERS, name: "Aufträge für Fahrer", home_screen: { icon: "truck", color: "navy" } },
];

interface Rendered {
  readonly documents: Readonly<Record<Lang, string>>;
  readonly headers: Readonly<Record<string, string>>;
  readonly icons: Readonly<Record<string, string>>;
  readonly apps: Readonly<Record<string, { readonly look: unknown; readonly manifest: unknown }>>;
}

function render(): Rendered {
  const python = process.env["PAPAIA_STUDIO_E2E_PYTHON"];
  const command = python ?? "uv";
  const args = python === undefined ? ["run", "--locked", "--all-packages", "python"] : [];
  const result = spawnSync(command, [...args, join(REPO, "tests", "e2e", "phone", "render.py")], {
    cwd: REPO,
    input: JSON.stringify({ origin: PHONE_ORIGIN, app_origin: PHONE_APP_ORIGIN, apps: APPS }),
    maxBuffer: 64 * 1024 * 1024,
    encoding: "utf8",
  });
  if (result.status !== 0) throw new Error(`render.py failed: ${result.stderr}${String(result.error ?? "")}`);
  return JSON.parse(result.stdout) as Rendered;
}

const rendered = render();
const transports = new Map<string, MockTransport>();

function transport(lang: Lang, slug: string = ORDERS.slug): MockTransport {
  const key = `${slug}/${lang}`;
  const existing = transports.get(key);
  if (existing !== undefined) return existing;
  const user = { display_name: "Erika Beispiel", locale: lang === "de" ? "de-DE" : "en-GB" };
  const created = createMockTransport(
    parseMockFixtures(
      slug === DRIVERS.slug
        ? {
            user,
            app: { slug: DRIVERS.slug, name: "Aufträge für Fahrer", version: "1", status: "reviewed", tables: { orders: ["read", "insert", "update", "assign"] } },
            store: { orders: driverRows(lang) },
            people: [
              { ref: "p-1", name: "Erika Beispiel" },
              { ref: "p-2", name: "Max Mustermann" },
            ],
          }
        : {
            user,
            app: { slug: ORDERS.slug, name: "Aufträge für Fahrer", version: "1", status: "reviewed" },
            store: { orders: orderRows(lang) },
            scopes: ["store:orders", "media:photo"],
          },
    ),
  );
  transports.set(key, created);
  return created;
}

function sessionOf(req: IncomingMessage): Lang | undefined {
  const value = new RegExp(`(?:^|;\\s*)${SESSION}=([a-z]+)`, "u").exec(req.headers.cookie ?? "")?.[1];
  return value === "de" || value === "en" ? value : undefined;
}

function send(res: ServerResponse, status: number, type: string, body: string | Buffer, headers: Readonly<Record<string, string>> = {}): void {
  res.writeHead(status, { "Cache-Control": "no-store", ...headers, "Content-Type": type });
  res.end(body);
}

function json(res: ServerResponse, status: number, body: unknown, type = "application/json"): void {
  send(res, status, type, JSON.stringify(body));
}

async function file(root: string, path: string): Promise<Buffer | undefined> {
  const target = normalize(join(root, decodeURIComponent(path)));
  if (!target.startsWith(root + sep)) return undefined;
  try {
    return await readFile(target);
  } catch {
    return undefined;
  }
}

/** The answers of the control plane this suite reads; what the person may not open does not exist. */
function appOf(ref: string): (typeof APPS)[number] | undefined {
  return APPS.find((app) => (app.id === ref || app.slug === ref) && app.id !== HIDDEN.id);
}

function launch(app: (typeof APPS)[number], lang: Lang): unknown {
  const granted = { granted: true, outcome: "granted", reason_code: "granted", message_key: "policy.granted", identity: null, with_data: false };
  return {
    app_id: app.id,
    slug: app.slug,
    name: app.name,
    owner: { display_name: "Erika Beispiel" },
    team: "Disposition",
    status: "reviewed",
    state: "released",
    release_id: "8d6f1c2e-0000-4000-8000-0000000000ff",
    release_number: 1,
    digest: "0".repeat(64),
    entry: "index.html",
    bundle_path: `/a/${app.slug === STOCK.slug ? "labels" : app.slug === DRIVERS.slug ? `starter-${lang}` : lang}/index.html`,
    bundle_url: null,
    frame_policy: { sandbox: "allow-scripts", allow: "", referrer_policy: "no-referrer", csp_connect_src: "'none'", network: "none" },
    granted_scopes: ["store:orders", "media:photo"],
    data_access: [{ ...granted, kind: "store", scope: "store:orders", access: "write", label: "orders", data_class: "internal" }],
    session_label_ceiling: "internal",
    killed: null,
    criticality: "low",
    frozen: false,
    llm_notice: false,
    link_policy: { allow_hosts: [], allow_unlisted: false },
    media_class: "internal",
    offline_tables: [],
    home_screen: rendered.apps[app.id]?.look,
    issued_at: "2026-12-01T00:00:00Z",
    expires_at: "2036-12-01T00:00:00Z",
    signature: "suite",
  };
}

async function body(req: IncomingMessage): Promise<Buffer> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  return Buffer.concat(chunks);
}

/** The gateway's manifest of an address (ADR-0115): no session, the address says everything. */
function addressedManifest(query: URLSearchParams): unknown {
  const app = APPS.find((known) => known.id === query.get("app"));
  const entry = app === undefined ? undefined : rendered.apps[app.id];
  const look = entry?.look as Readonly<Record<string, string>> | undefined;
  if (app === undefined || look === undefined || [...query.keys()].length !== 5) return undefined;
  const same = query.get("slug") === app.slug && ["name", "icon", "color"].every((key) => query.get(key) === look[key]);
  return same ? entry?.manifest : undefined;
}

async function api(req: IncomingMessage, res: ServerResponse, path: string): Promise<void> {
  const lang = sessionOf(req);
  if (path === "/gw/v1/home-screen-manifest") {
    const found = addressedManifest(new URL(req.url ?? "/", PHONE_ORIGIN).searchParams);
    if (found === undefined) send(res, 404, "text/plain", "not found");
    else json(res, 200, found, "application/manifest+json");
    return;
  }
  if (path === "/config.json") {
    json(res, 200, { usercontentOrigin: PHONE_APP_ORIGIN, defaultLocale: "de", gatewayBase: "/gw", apiBase: "/api/v1", csrfCookie: "ty_csrf" });
    return;
  }
  const icon = /^\/gw\/v1\/home-screen-icons\/([a-z0-9.-]+)$/u.exec(path)?.[1];
  if (icon !== undefined) {
    const picture = rendered.icons[icon];
    if (picture === undefined) send(res, 404, "text/plain", "not found");
    else send(res, 200, "image/png", Buffer.from(picture, "base64"));
    return;
  }
  if (lang === undefined) {
    json(res, 401, { status: 401, title: "Unauthorized", code: "unauthenticated" }, "application/problem+json");
    return;
  }
  if (path === "/gw/v1/session") {
    json(res, 200, { user: { display_name: "Erika Beispiel", locale: lang, roles: [], qualification: 1, department: "Disposition" }, csrf_token: "phone-csrf" });
    return;
  }
  const ref = /^\/api\/v1\/apps\/([^/]+)\/(launch|manifest\.webmanifest)$/u.exec(path);
  const app = ref === null ? undefined : appOf(ref[1] ?? "");
  if (app !== undefined && ref?.[2] === "launch") {
    json(res, 200, launch(app, lang));
    return;
  }
  if (app !== undefined) {
    json(res, 200, rendered.apps[app.id]?.manifest, "application/manifest+json");
    return;
  }
  if (path === "/api/v1/me/apps") {
    json(res, 200, { favourites: [], recent: [] });
    return;
  }
  if (path === "/gw/v1/frames") {
    json(res, 201, { frame: "f".repeat(43), expires_at: "2036-12-01T00:00:00Z", label: { class: "public", readers: [] } });
    return;
  }
  if (path === "/gw/v1/attachments" && req.method === "POST") {
    const bytes = (await body(req)).byteLength;
    json(res, 201, { id: "6f1c1f43-3c55-4b52-9d5c-2f1f6f9f6a10", width: 1024, height: 768, bytes });
    return;
  }
  if (path === "/gw/v1/rpc") {
    const call = JSON.parse((await body(req)).toString("utf8")) as { id: string; app_slug?: string; method: Parameters<MockTransport["call"]>[0]["method"]; params: Record<string, unknown> };
    const own = call.app_slug === DRIVERS.slug ? DRIVERS : ORDERS;
    json(res, 200, await transport(lang, own.slug).call({ id: call.id, method: call.method, params: call.params, app: { appId: own.id, appSlug: own.slug, version: "1" } }, new AbortController().signal));
    return;
  }
  json(res, 404, { type: "about:blank", title: "Not found", status: 404, code: "not_found" }, "application/problem+json");
}

async function shell(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const { pathname } = new URL(req.url ?? "/", PHONE_ORIGIN);
  if (pathname === "/__phone/health") {
    send(res, 200, "text/plain", "ok");
    return;
  }
  if (pathname === "/config.json" || pathname.startsWith("/gw/") || pathname.startsWith("/api/")) {
    await api(req, res, pathname);
    return;
  }
  const asset = extname(pathname) === "" ? undefined : await file(DIST, pathname);
  if (asset !== undefined && pathname !== "/index.html") {
    send(res, 200, TYPES[extname(pathname)] ?? "application/octet-stream", asset);
    return;
  }
  if (!(req.headers.accept ?? "").includes("text/html")) {
    send(res, 404, "text/plain", "not found");
    return;
  }
  send(res, 200, "text/html; charset=utf-8", rendered.documents[sessionOf(req) ?? "de"], rendered.headers);
}

/** The app host: `/a/<language>/<file>` is the block app template with the suite's screens, `/a/labels/` the one with long titles. */
async function appHost(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const [, , lang = "", ...rest] = new URL(req.url ?? "/", PHONE_APP_ORIGIN).pathname.split("/");
  const path = rest.join("/");
  const headers = { ...APP_HEADERS, "Content-Security-Policy": (APP_HEADERS["Content-Security-Policy"] ?? "").replace(SHELL_ORIGIN, PHONE_ORIGIN) };
  if (path === "app.screens.js") {
    const starter = lang.startsWith("starter-") ? starterScreens("orders", { locale: lang.endsWith("en") ? "en" : "de" }) : undefined;
    send(res, 200, "text/javascript; charset=utf-8", `export default ${JSON.stringify(starter ?? (lang === "labels" ? labelScreens() : orderScreens(lang === "en" ? "en" : "de")))};\n`, headers);
    return;
  }
  const found = await file(TEMPLATE, path);
  if (found === undefined) send(res, 404, "text/plain", "not found", headers);
  // The builder writes the language of the author into the page.
  else if (path === "index.html") send(res, 200, TYPES[".html"] ?? "text/html", found.toString("utf8").replace('lang="de"', `lang="${lang.endsWith("en") ? "en" : "de"}"`), headers);
  else send(res, 200, TYPES[extname(path)] ?? "application/octet-stream", found, headers);
}

for (const [handler, port, host] of [[shell, PHONE_PORT, "localhost"], [appHost, PHONE_APP_PORT, "127.0.0.1"]] as const) {
  createServer((req, res) => {
    handler(req, res).catch((error: unknown) => {
      send(res, 500, "text/plain", String(error));
    });
  }).listen(port, host);
}
