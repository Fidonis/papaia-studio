/**
 * Runtime configuration of the console.
 *
 * The same image runs in every deployment, so origin-dependent settings are
 * not baked into the bundle. nginx serves `/config.json` from environment
 * variables (see `nginx/`); this module loads and validates it.
 *
 * Validation fails closed: a missing or suspicious user-content origin means no
 * app is ever framed, because framing app code from the shell's own origin
 * would give it the shell's cookies and the session.
 */
import { isLocale, type Locale } from "./i18n/locale";

/**
 * Operating mode of the app host (E-20): on a second domain (recommended) or
 * below the console's base domain (allowed, with a permanent notice).
 */
export type AppDomainMode = "two-origins" | "single-domain";

/** Validated runtime configuration. */
export interface RuntimeConfig {
  /** Origin of the app-host, e.g. `https://usercontent.example-apps.com`. */
  readonly usercontentOrigin: string;
  /** Derived from the shell and app origins; `single-domain` shows the notice of S-08 Nr. 7. */
  readonly appDomainMode: AppDomainMode;
  /** Locale used before the user picks one. */
  readonly defaultLocale: Locale;
  /** Gateway base path on the shell origin. */
  readonly gatewayBase: string;
  /** Control-plane API base path, reached through the gateway. */
  readonly apiBase: string;
  /** Name of the readable double-submit CSRF cookie set by the gateway. */
  readonly csrfCookie: string;
}

/** Raised when `/config.json` is missing or invalid. */
export class ConfigError extends Error {
  override readonly name = "ConfigError";
}

const DEFAULTS = {
  gatewayBase: "/gw",
  apiBase: "/api/v1",
  csrfCookie: "__Host-ty_csrf",
  defaultLocale: "de",
} as const;

const SAFE_PATH = /^\/[A-Za-z0-9/_-]{0,128}$/u;
const SAFE_COOKIE = /^[A-Za-z0-9_-]{1,64}$/u;

function isLoopback(hostname: string): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
}

/**
 * Validates a user-content origin.
 *
 * Requirements: an absolute `https` origin (plain `http` only for loopback
 * development hosts), no path, query, fragment or credentials, and a different
 * origin than the shell. A different registrable domain cannot be checked
 * reliably in the browser; it is an installation requirement (RUN-01).
 */
export function parseUsercontentOrigin(value: unknown, shellOrigin: string): string {
  if (typeof value !== "string" || value === "") {
    throw new ConfigError("usercontentOrigin is required");
  }
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new ConfigError("usercontentOrigin is not a URL");
  }
  const secure = url.protocol === "https:" || (url.protocol === "http:" && isLoopback(url.hostname));
  if (!secure) {
    throw new ConfigError("usercontentOrigin must use https");
  }
  if (url.username !== "" || url.password !== "" || url.search !== "" || url.hash !== "" || url.pathname !== "/") {
    throw new ConfigError("usercontentOrigin must be a bare origin");
  }
  if (value.replace(/\/$/u, "") !== url.origin) {
    throw new ConfigError("usercontentOrigin must be a bare origin");
  }
  if (url.origin === shellOrigin) {
    throw new ConfigError("usercontentOrigin must differ from the shell origin");
  }
  return url.origin;
}

/** The host without its first label (`studio.example.com` -> `example.com`). */
function parentDomain(host: string): string {
  const dot = host.indexOf(".");
  return dot < 0 ? host : host.slice(dot + 1);
}

/**
 * Single domain when the app host lies below the shell host's base domain,
 * the same rule as `origin_mode` in `papaia_studio_core.app_origin` (the
 * gateway and `doctor studio_app_domain` use that one).
 *
 * A base of one label is a top-level domain (`localhost`, `internal`): by the
 * default rule of the public suffix list two names below it are separate
 * sites (`studio.localhost` and `studio-apps.localhost`). Only an app host
 * below the shell host itself shares the site then.
 */
export function appDomainMode(shellOrigin: string, usercontentOrigin: string): AppDomainMode {
  let shell: string;
  let apps: string;
  try {
    shell = new URL(shellOrigin).hostname.toLowerCase();
    apps = new URL(usercontentOrigin).hostname.toLowerCase();
  } catch {
    return "two-origins";
  }
  const base = parentDomain(shell);
  const site = base.includes(".") ? base : shell;
  if (base !== shell && (apps === site || apps.endsWith(`.${site}`))) return "single-domain";
  return "two-origins";
}

function optionalPath(value: unknown, fallback: string, field: string): string {
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== "string" || !SAFE_PATH.test(value) || value.includes("//")) {
    throw new ConfigError(`${field} must be an absolute path on the shell origin`);
  }
  return value.replace(/\/$/u, "");
}

/** Validates a parsed `/config.json` document. */
export function parseRuntimeConfig(raw: unknown, shellOrigin: string): RuntimeConfig {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
    throw new ConfigError("config.json must contain an object");
  }
  const record = raw as Record<string, unknown>;
  const locale = record["defaultLocale"] ?? DEFAULTS.defaultLocale;
  if (!isLocale(locale)) {
    throw new ConfigError("defaultLocale must be one of the supported locales");
  }
  const csrfCookie = record["csrfCookie"] ?? DEFAULTS.csrfCookie;
  if (typeof csrfCookie !== "string" || !SAFE_COOKIE.test(csrfCookie)) {
    throw new ConfigError("csrfCookie is not a valid cookie name");
  }
  const usercontentOrigin = parseUsercontentOrigin(record["usercontentOrigin"], shellOrigin);
  return {
    usercontentOrigin,
    appDomainMode: appDomainMode(shellOrigin, usercontentOrigin),
    defaultLocale: locale,
    gatewayBase: optionalPath(record["gatewayBase"], DEFAULTS.gatewayBase, "gatewayBase"),
    apiBase: optionalPath(record["apiBase"], DEFAULTS.apiBase, "apiBase"),
    csrfCookie,
  };
}

/** Fetches and validates `/config.json`. */
export async function loadRuntimeConfig(
  doFetch: typeof fetch = globalThis.fetch.bind(globalThis),
  shellOrigin: string = window.location.origin,
): Promise<RuntimeConfig> {
  const response = await doFetch("/config.json", {
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
  });
  if (!response.ok) {
    throw new ConfigError(`config.json answered ${String(response.status)}`);
  }
  return parseRuntimeConfig((await response.json()) as unknown, shellOrigin);
}
