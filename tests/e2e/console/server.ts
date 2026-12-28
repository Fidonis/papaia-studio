/**
 * Console smoke server: the production build of the console
 * (`apps/console/dist`) with a small fixed API, so accessibility and reflow
 * can be checked in real browsers without the Compose stack (ADR-0064).
 *
 * The API answers only what the audited pages read, with synthetic data;
 * anything else is a 404 problem document, which the console shows as an
 * error state (also audited). Nothing is written anywhere.
 *
 * Run: `node tests/e2e/console/server.ts` after `npm run build -w @papaia-studio/console`.
 */
import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { dirname, extname, join, normalize, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { CONSOLE_PORT } from "./config.ts";

const DIST = resolve(dirname(fileURLToPath(import.meta.url)), "../../../apps/console/dist");

const TYPES: Readonly<Record<string, string>> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".pfb": "application/octet-stream",
  ".ttf": "font/ttf",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".woff2": "font/woff2",
};

const APP = {
  id: "8d6f1c2e-0000-4000-8000-000000000001",
  slug: "purchase-requests",
  name: "Purchase requests",
  team: "purchasing",
  description: "Collect and approve purchase requests of the department.",
  tier: "G",
  data_classes: ["internal"],
  owner_name: "Erika Example",
  department: "Purchasing",
  status: "approved",
  updated_at: "2026-11-01T09:00:00Z",
  version: 3,
  template: "form-approval",
  data_sources: [],
};

/** Fixed answers by "METHOD path" (no query). */
const API: Readonly<Record<string, unknown>> = {
  "GET /config.json": { usercontentOrigin: "http://localhost:4731", defaultLocale: "de", gatewayBase: "/gw", apiBase: "/api/v1", csrfCookie: "ty_csrf" },
  "GET /gw/v1/session": {
    user: { display_name: "Erika Beispiel", locale: "de", roles: [], qualification: 2, department: "Einkauf" },
    csrf_token: "smoke-csrf",
  },
  "GET /api/v1/apps/catalog": { items: [APP], next_page_token: null },
  "GET /api/v1/catalog": { items: [APP], next_page_token: null },
  "GET /api/v1/catalog/facets": { departments: ["Purchasing"], templates: ["form-approval"], teams: ["purchasing"], data_sources: [] },
  "GET /api/v1/apps/catalog/facets": { departments: ["Purchasing"], templates: ["form-approval"], teams: ["purchasing"], data_sources: [] },
  "GET /api/v1/me/apps": { favourites: [{ id: APP.id, slug: APP.slug, name: APP.name, team: APP.team }], recent: [] },
  "GET /api/v1/me/problem-reports": [
    { id: "r1", app_name: APP.name, category: "not_working", status: "open", support_code: "TY-ABCDEFGH", created_at: "2026-11-01T10:00:00Z", resolved_at: null },
  ],
  "GET /api/v1/me": { sub: "u-smoke", tenant: "default", roles: [], groups: ["purchasing"], qualification: { level: "Q2", maintenance_level: "Q2", state: "valid" } },
  "GET /api/v1/builder/manifest-options": { teams: ["purchasing"] },
  "GET /api/v1/branding": { name: "papaia Studio", tagline: "Werk Nord", accent: "gold", accent_color: "#94691c", accent_text: "#ffffff", logo_url: null },
};

/**
 * State scenarios (STU-33, `console/states.spec.ts`): the cookie
 * `smoke_state` switches the catalog and the task list to empty answers or to
 * the failure of one situation, as the gateway reports it, with an echoed
 * correlation id.
 */
const STATE_FAILURES: Readonly<Record<string, { readonly status: number; readonly body: Readonly<Record<string, unknown>> }>> = {
  "source-stopped": { status: 503, body: { code: "unavailable", module_code: "STUDIO-SOURCE-004" } },
  "right-missing": { status: 403, body: { code: "role_required" } },
  "data-stopped": { status: 503, body: { code: "unavailable", module_code: "STUDIO-DATA-001" } },
  "model-unavailable": { status: 503, body: { code: "llm_route_unavailable" } },
  "tool-changed": { status: 409, body: { code: "schema_drift" } },
  "kill-switch": { status: 423, body: { code: "killed", module_code: "STUDIO-HALT-001" } },
  maintenance: { status: 503, body: { code: "platform_halt", module_code: "STUDIO-HALT-002" } },
  "server-error": { status: 500, body: { detail: "Traceback (most recent call last): KeyError 'app_id'" } },
};
/** An administrator on the page "Approvals" (ADR-0109): names, a warning, a long label. */
const ruleEntry = (key: string, kind: string, name: string | null, problem: string | null = null, reachable = true): Readonly<Record<string, unknown>> => ({
  key, origin: "rule", because: null, reachable, only_one: false,
  alternatives: [{ kind, id: key, label: name === null ? null : { de: name, en: name }, problem }],
});
const ruleRow = (tier: string, choices: readonly string[], mode: string, entries: readonly unknown[], configured = false): Readonly<Record<string, unknown>> => ({
  tier, choices, configured, mode, days: mode === "live_first" ? 14 : null, on_overdue: mode === "live_first" ? "revert_private" : null, entries,
});
const PROFILE_ROWS = [
  ruleRow("T", ["none", "live_first", "before_use"], "before_use", [ruleEntry("team_reviewer", "role", null)]),
  ruleRow("H", ["live_first", "before_use"], "before_use", [ruleEntry("data_owner", "role", null)]),
];
const ADMIN_ANSWERS: Readonly<Record<string, unknown>> = {
  "GET /gw/v1/session": { user: { display_name: "Vera Beispiel", locale: "de", roles: ["platform_admin"], qualification: 2, department: "IT" }, csrf_token: "smoke-csrf" },
  "GET /api/v1/approval-rules": {
    version: 2, updated_at: "2026-12-01T09:00:00Z", updated_by_name: "Vera Beispiel", document: { tiers: {}, additional: [] }, four_eyes: "on", preset_name: "midsize",
    rows: [
      ruleRow("G", ["none"], "none", []),
      ruleRow("T", ["none", "live_first", "before_use"], "live_first", [ruleEntry("g-1", "group", "Qualitätssicherung und Produktfreigabe Werk Nord", "group_empty", false), ruleEntry("u-1", "person", "Dr. Maximiliane Musterfrau-Beispielhausen")], true),
      PROFILE_ROWS[1],
      ruleRow("K", ["before_use"], "before_use", [ruleEntry("data_owner", "role", null), ruleEntry("dpo", "role", null)]),
    ],
    profile_rows: PROFILE_ROWS,
    additional: [{ when: { kind: "connection", id: "warenwirtschaft" }, known: true, entry: ruleEntry("iso", "role", null) }],
    pending_change: null, pending_document: null,
    live_below: [{ app_id: APP.id, app_name: APP.name, app_slug: APP.slug, release_number: 3, tier: "T", needs: "before_use" }],
  },
  "GET /api/v1/approval-rules/options": {
    roles: ["data_owner", "dpo", "iso", "peer", "team_reviewer"], directory: "ok",
    groups: [{ id: "g-1", label: { de: "Qualitätssicherung und Produktfreigabe Werk Nord", en: "Quality assurance" } }],
    connections: [{ id: "warenwirtschaft", label: { de: "warenwirtschaft", en: "warenwirtschaft" } }], data_sources: [], targets: [], teams: [],
  },
};
export const STATE_CORRELATION_ID = "0193f2c4-7d1e-7a00-8000-00000000c0de";

function scenario(req: IncomingMessage): string | undefined {
  const match = /(?:^|;\s*)smoke_state=([a-z-]+)/u.exec(req.headers.cookie ?? "");
  return match?.[1];
}

/** The answer of a state scenario for this request, if it changes anything. */
function stateAnswer(state: string | undefined, key: string): { status: number; body: unknown } | undefined {
  if (state === undefined) return undefined;
  if (state === "empty-reader") {
    // A person who may not build (qualification 0) in an empty stack.
    if (key === "GET /gw/v1/session") {
      return { status: 200, body: { user: { display_name: "Anna Beispiel", locale: "de", roles: [], qualification: 0, department: "Einkauf" }, csrf_token: "smoke-csrf" } };
    }
    return stateAnswer("empty", key);
  }
  if (state === "admin") {
    return key in ADMIN_ANSWERS ? { status: 200, body: ADMIN_ANSWERS[key] } : undefined;
  }
  if (state === "empty") {
    if (key === "GET /api/v1/apps/catalog") return { status: 200, body: { items: [], next_page_token: null } };
    if (key === "GET /gw/v1/me/tasks") return { status: 200, body: { tasks: [], count: 0, overdue: 0, unavailable: [], hints: { de: [], en: [] } } };
    return undefined;
  }
  const failure = STATE_FAILURES[state];
  if (failure !== undefined && key === "GET /api/v1/apps/catalog") return failure;
  return undefined;
}

/**
 * The policy of the production console (`apps/console/nginx`), for specs that
 * depend on it: they set the cookie `smoke_csp`. Inline styles stay allowed,
 * because the nonce of a request exists only behind nginx.
 */
const CSP = /Content-Security-Policy "([^"]+)"/u
  .exec(readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../../../apps/console/nginx/security-headers.conf.template"), "utf8"))?.[1]
  ?.replaceAll("${PAPAIA_STUDIO_USERCONTENT_URL}", "http://localhost:4731")
  .replace("'nonce-$request_id'", "'unsafe-inline'");

/** Pages served from a static file of the build at another path. */
const ALIASES: Readonly<Record<string, string>> = { "/_kit/specimen": "/_kit/specimen.html" };

const unknown = new Set<string>();

function send(res: ServerResponse, status: number, type: string, body: string | Buffer): void {
  res.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store" });
  res.end(body);
}

async function staticFile(path: string): Promise<Buffer | undefined> {
  const file = normalize(join(DIST, path));
  if (file !== DIST && !file.startsWith(DIST + sep)) return undefined;
  try {
    return await readFile(file);
  } catch {
    return undefined;
  }
}

async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
  const url = new URL(req.url ?? "/", "http://localhost");
  const key = `${req.method ?? "GET"} ${url.pathname}`;
  if (url.pathname === "/__console/health") {
    send(res, 200, "text/plain", "ok");
    return;
  }
  // `hang`: the catalog read never answers (pattern 7: slow sentence, then the abort).
  if (scenario(req) === "hang" && key === "GET /api/v1/apps/catalog") {
    req.on("close", () => res.destroy());
    return;
  }
  const changed = stateAnswer(scenario(req), key);
  if (changed !== undefined) {
    const type = changed.status >= 400 ? "application/problem+json" : "application/json";
    res.writeHead(changed.status, { "Content-Type": type, "Cache-Control": "no-store", "X-Papaia-Correlation-Id": STATE_CORRELATION_ID });
    res.end(JSON.stringify(changed.body));
    return;
  }
  if (key in API) {
    send(res, 200, "application/json", JSON.stringify(API[key]));
    return;
  }
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/gw/")) {
    if (!unknown.has(key)) {
      unknown.add(key);
      process.stderr.write(`console smoke: no fixture for ${key}\n`);
    }
    send(res, 404, "application/problem+json", JSON.stringify({ type: "about:blank", title: "Not found", status: 404, code: "not_found" }));
    return;
  }
  // `/` is the overview (S-25): the entry document, served as HTML.
  const path = url.pathname === "/" ? "/index.html" : (ALIASES[url.pathname] ?? url.pathname);
  const body = await staticFile(path);
  if (/(?:^|;\s*)smoke_csp=1/u.test(req.headers.cookie ?? "")) {
    if (CSP === undefined || CSP.includes("$")) throw new Error("the policy of the console was not understood");
    // Scripts and workers carry it too, as from nginx.
    res.setHeader("Content-Security-Policy", CSP);
  }
  if (body !== undefined) {
    send(res, 200, TYPES[extname(path)] ?? "application/octet-stream", body);
    return;
  }
  // Client routes render the entry document.
  const index = await staticFile("/index.html");
  if (index === undefined) {
    send(res, 500, "text/plain", "apps/console/dist is missing: run npm run build -w @papaia-studio/console first");
    return;
  }
  send(res, 200, TYPES[".html"] ?? "text/html", index);
}

createServer((req, res) => {
  handle(req, res).catch((error: unknown) => {
    send(res, 500, "text/plain", String(error));
  });
}).listen(CONSOLE_PORT, "127.0.0.1");
