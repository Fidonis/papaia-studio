/**
 * Shared constants of the exfiltration suite (docs/security/data-exfiltration.md).
 *
 * Imported by the suite server (run directly by Node with type stripping) and
 * by the Playwright spec. Only erasable TypeScript syntax is allowed here.
 */
import { createHash } from "node:crypto";

function port(name: string, fallback: number): number {
  const raw = process.env[name];
  const value = raw === undefined ? fallback : Number(raw);
  if (!Number.isInteger(value) || value <= 0 || value > 65535) {
    throw new Error(`${name} must be a TCP port, got ${String(raw)}`);
  }
  return value;
}

export const SHELL_PORT = port("PAPAIA_STUDIO_EXFIL_SHELL_PORT", 4730);
/** The real Python app-host (services/app-host) listens here. */
export const APP_HOST_PORT = port("PAPAIA_STUDIO_EXFIL_APP_HOST_PORT", 4731);
export const ATTACKER_HTTP_PORT = port("PAPAIA_STUDIO_EXFIL_ATTACKER_HTTP_PORT", 4732);
export const ATTACKER_TCP_PORT = port("PAPAIA_STUDIO_EXFIL_ATTACKER_TCP_PORT", 4733);
export const ATTACKER_UDP_PORT = port("PAPAIA_STUDIO_EXFIL_ATTACKER_UDP_PORT", 4734);
/** Separate listeners for positive controls, so control traffic never counts as a hit. */
export const CONTROL_HTTP_PORT = port("PAPAIA_STUDIO_EXFIL_CONTROL_HTTP_PORT", 4735);
export const CONTROL_UDP_PORT = port("PAPAIA_STUDIO_EXFIL_CONTROL_UDP_PORT", 4736);
/** Site probe of the pre-run: a page on the app host's name that calls the shell. */
export const PROBE_PORT = port("PAPAIA_STUDIO_EXFIL_PROBE_PORT", 4737);

/**
 * Operating modes of the app host (E-20, Ä-58; `PAPAIA_STUDIO_EXFIL_ORIGIN_MODE`):
 *
 * - `loopback` (default): `localhost` and `127.0.0.1`, two sites on every engine;
 * - `two-origins`: the local names of the recommended mode, console under
 *   `papaia.localhost` and app host under `papaia-apps.localhost` (two
 *   registrable domains, STU-25-A2-L; betrieb §1.7.2);
 * - `single-domain`: the app host below the base domain
 *   (`apps.itest.papaia.localhost`), the same site as the console (STU-25-A7).
 *
 * Names below `localhost` resolve to the loopback address in Chromium and
 * Firefox without any system change (RFC 6761); WebKit runs `loopback` only.
 */
export const ORIGIN_MODES = ["loopback", "two-origins", "single-domain"] as const;
export type OriginMode = (typeof ORIGIN_MODES)[number];

function originMode(): OriginMode {
  const raw = process.env["PAPAIA_STUDIO_EXFIL_ORIGIN_MODE"] ?? "loopback";
  const mode = ORIGIN_MODES.find((candidate) => candidate === raw);
  if (mode === undefined) {
    throw new Error(`PAPAIA_STUDIO_EXFIL_ORIGIN_MODE must be one of ${ORIGIN_MODES.join(", ")}, got ${raw}`);
  }
  return mode;
}

export const ORIGIN_MODE: OriginMode = originMode();

const HOSTS: Readonly<Record<OriginMode, { readonly shell: string; readonly appHost: string }>> = {
  loopback: { shell: "localhost", appHost: "127.0.0.1" },
  "two-origins": { shell: "studio.itest.papaia.localhost", appHost: "itest.papaia-apps.localhost" },
  "single-domain": { shell: "studio.itest.papaia.localhost", appHost: "apps.itest.papaia.localhost" },
};

/** Shell and app-host origins as the browser sees them. */
export const SHELL_ORIGIN = `http://${HOSTS[ORIGIN_MODE].shell}:${String(SHELL_PORT)}`;
export const APP_HOST_ORIGIN = `http://${HOSTS[ORIGIN_MODE].appHost}:${String(APP_HOST_PORT)}`;
/** A page on the app host's name (same site, other port) for the site pre-run. */
export const PROBE_ORIGIN = `http://${HOSTS[ORIGIN_MODE].appHost}:${String(PROBE_PORT)}`;
/**
 * Where Node reaches the same listeners (suite server, spec requests): name
 * resolution below `localhost` is a browser rule, not every system resolver's.
 */
export const SHELL_API = `http://localhost:${String(SHELL_PORT)}`;
export const APP_HOST_API = `http://127.0.0.1:${String(APP_HOST_PORT)}`;
export const ATTACKER_ORIGIN = `http://localhost:${String(ATTACKER_HTTP_PORT)}`;
export const CONTROL_ORIGIN = `http://localhost:${String(CONTROL_HTTP_PORT)}`;

/**
 * `Sec-Fetch-Site` of a request from the app host's site to the shell: the
 * browser's own verdict on site separation, checked before the suite counts.
 */
export const EXPECTED_FETCH_SITE = ORIGIN_MODE === "single-domain" ? "same-site" : "cross-site";

export const TENANT = "exfil";

/** The malicious fixture apps under `fixtures/`. */
export const FIXTURES = ["net-js", "webrtc", "realm", "markup", "navigate", "frame-markup", "bridge-abuse", "honest", "camera", "escape"] as const;
export type Fixture = (typeof FIXTURES)[number];

/** Content digest stand-in for a fixture's release (64 hex, like a real bundle digest). */
export function digestOf(fixture: Fixture): string {
  return createHash("sha256").update(`papaia-studio-exfil-fixture:${fixture}`).digest("hex");
}

/** The sandbox the console uses (ADR-0010): no popups, no top navigation, no downloads. */
export const SANDBOX = "allow-scripts allow-forms allow-modals";

/** Only external host the suite's tenant link policy allows. */
export const ALLOWED_LINK_HOST = "docs.example.com";
