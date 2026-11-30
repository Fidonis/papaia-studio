/**
 * Shared constants of the sandbox test harness: origins, ports and the exact
 * security headers of the app-host (spec section 3).
 *
 * Imported by the harness server (run directly by Node with type stripping)
 * and by the Playwright specs, so tests and server cannot disagree about the
 * policy under test. Only erasable TypeScript syntax is allowed here.
 */

/** Reads a port from the environment, falling back to a default. */
function port(name: string, fallback: number): number {
  const raw = process.env[name];
  const value = raw === undefined ? fallback : Number(raw);
  if (!Number.isInteger(value) || value <= 0 || value > 65535) {
    throw new Error(`${name} must be a TCP port, got ${String(raw)}`);
  }
  return value;
}

export const SHELL_PORT = port("PAPAIA_STUDIO_E2E_SHELL_PORT", 4710);
export const APP_HOST_PORT = port("PAPAIA_STUDIO_E2E_APP_HOST_PORT", 4711);
export const SINK_PORT = port("PAPAIA_STUDIO_E2E_SINK_PORT", 4712);

/**
 * The shell and the app-host must be different sites, as in production
 * (separate registrable domains). `localhost` and `127.0.0.1` are different
 * hosts and therefore different sites; cookies set by one are never sent to
 * the other.
 */
export const SHELL_ORIGIN = `http://localhost:${String(SHELL_PORT)}`;
export const APP_HOST_ORIGIN = `http://127.0.0.1:${String(APP_HOST_PORT)}`;
/** An "external" server that records every request; stands in for an attacker. */
export const SINK_ORIGIN = `http://localhost:${String(SINK_PORT)}`;

/** The iframe sandbox of spec section 3 (ADR-0003, without popups since ADR-0010). */
export const SANDBOX_SPEC = "allow-scripts allow-forms allow-modals";
/** Kept as a named variant for older test links; identical to the spec sandbox since ADR-0010 was accepted. */
export const SANDBOX_ADR_0010 = SANDBOX_SPEC;
/** A deliberately weakened sandbox, used to prove the bridge refuses non-opaque origins. */
export const SANDBOX_WEAK = "allow-scripts allow-forms allow-modals allow-same-origin";

export const SANDBOX_VARIANTS = {
  spec: SANDBOX_SPEC,
  adr0010: SANDBOX_ADR_0010,
  weak: SANDBOX_WEAK,
} as const;

export type SandboxVariant = keyof typeof SANDBOX_VARIANTS;

/** Content-Security-Policy for every app bundle file, verbatim from spec section 3. */
export const APP_CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  "media-src 'self' blob:",
  "connect-src 'none'",
  "form-action 'none'",
  `frame-ancestors ${SHELL_ORIGIN}`,
  "worker-src 'none'",
  "base-uri 'none'",
].join("; ");

/**
 * Permissions-Policy denying powerful features to apps; the same feature list
 * as services/app-host.
 */
export const APP_PERMISSIONS_POLICY = [
  "accelerometer",
  "ambient-light-sensor",
  "autoplay",
  "bluetooth",
  "camera",
  "display-capture",
  "encrypted-media",
  "fullscreen",
  "gamepad",
  "geolocation",
  "gyroscope",
  "hid",
  "idle-detection",
  "local-fonts",
  "magnetometer",
  "microphone",
  "midi",
  "payment",
  "picture-in-picture",
  "publickey-credentials-create",
  "publickey-credentials-get",
  "screen-wake-lock",
  "serial",
  "storage-access",
  "usb",
  "web-share",
  "xr-spatial-tracking",
]
  .map((feature) => `${feature}=()`)
  .join(", ");

/**
 * All app-host response headers: spec section 3 plus
 * `Access-Control-Allow-Origin: *` (ADR-0014). Without it, no browser runs an
 * ES module in an opaque-origin (sandboxed) document.
 */
export const APP_HEADERS: Readonly<Record<string, string>> = {
  "Content-Security-Policy": APP_CSP,
  "Access-Control-Allow-Origin": "*",
  "Permissions-Policy": APP_PERMISSIONS_POLICY,
  "Cross-Origin-Resource-Policy": "cross-origin",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "no-referrer",
  "Cache-Control": "no-store",
};

/**
 * CSP of the harness shell page. The shell may only talk to its own origin
 * (the gateway lives under /gw) and frame the app-host.
 */
export const SHELL_CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "connect-src 'self'",
  `frame-src ${APP_HOST_ORIGIN}`,
  "form-action 'none'",
  "base-uri 'none'",
  "frame-ancestors 'none'",
].join("; ");

/** Session cookie of the emulated gateway. Without TLS the `__Host-` prefix cannot be used. */
export const SESSION_COOKIE = "ty_session";
/** Double-submit CSRF cookie, readable by the shell script. */
export const CSRF_COOKIE = "ty_csrf";
export const CSRF_HEADER = "X-Papaia-Studio-CSRF";

/** Identity the shell attaches to every call; apps never supply it. */
export const SHELL_APP_ID = "app-0000-harness";
export const SHELL_RELEASE = "rel-harness-1";
