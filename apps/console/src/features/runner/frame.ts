/**
 * Security-relevant helpers of the app runner. Pure functions, unit-tested.
 */
import { isInnerPath } from "@papaia-studio/sdk/bridge";

/**
 * The iframe sandbox (spec §3, ADR-0010). `allow-same-origin` is deliberately
 * absent: the app document gets an opaque origin with no cookies, no storage
 * and no service workers. `allow-popups`, `allow-top-navigation*` and
 * `allow-downloads` are absent too: an app cannot open a window, navigate the
 * shell or save a file; links go through `ui.openLink`, files through
 * `export.create`. `allow-forms` stays because without it browsers do not
 * even fire `submit` events; `form-action 'none'` in the app CSP stops every
 * actual submission.
 */
export const APP_SANDBOX = "allow-scripts allow-forms allow-modals";

/**
 * Permissions policy for the app iframe. An explicit `'none'` per feature is
 * stricter than an empty `allow` attribute: features whose default allowlist
 * is `*` would otherwise stay delegated. The app-host's Permissions-Policy
 * header denies the same features from the inside.
 */
export const APP_ALLOW = [
  "accelerometer",
  "attribution-reporting",
  "autoplay",
  "bluetooth",
  "browsing-topics",
  "camera",
  "clipboard-read",
  "clipboard-write",
  "compute-pressure",
  "deferred-fetch",
  "display-capture",
  "encrypted-media",
  "fullscreen",
  "gamepad",
  "geolocation",
  "gyroscope",
  "hid",
  "identity-credentials-get",
  "idle-detection",
  "local-fonts",
  "magnetometer",
  "microphone",
  "midi",
  "otp-credentials",
  "payment",
  "picture-in-picture",
  "publickey-credentials-create",
  "publickey-credentials-get",
  "screen-wake-lock",
  "serial",
  "storage-access",
  "usb",
  "web-share",
  "window-management",
  "xr-spatial-tracking",
]
  .map((feature) => `${feature} 'none'`)
  .join("; ");

/**
 * A fresh frame nonce (24 random bytes, base64url). The shell puts it into the
 * iframe's `name` (`ty:<nonce>`); the platform prelude sends it with the
 * handshake and every report, and the bridge refuses messages without it.
 */
export function frameNonce(random: (bytes: Uint8Array<ArrayBuffer>) => void = (b) => crypto.getRandomValues(b)): string {
  const bytes = new Uint8Array(24);
  random(bytes);
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/u, "");
}

const RELEASE_BUNDLE = /^\/a\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})\/([0-9a-f]{64})\//u;

/**
 * `<tenant>/<digest>` of a released bundle path, or `undefined` for other
 * paths (previews). The bridge then accepts only a handshake from the
 * platform prelude running in exactly this bundle.
 */
export function bundleOf(bundlePath: string): string | undefined {
  const match = RELEASE_BUNDLE.exec(bundlePath);
  return match === null ? undefined : `${String(match[1])}/${String(match[2])}`;
}

/** Raised when a bundle path from the server would leave the user-content origin. */
export class BundleUrlError extends Error {
  override readonly name = "BundleUrlError";
}

/** The app-host serves bundles below `/a/` only (security review 2026-12-30, L6). */
const BUNDLE_PATH = /^\/a\/[A-Za-z0-9._~/-]+$/u;

/**
 * Builds the iframe URL from the user-content origin, the content-addressed
 * bundle path and an optional inner path for deep links.
 *
 * The inner path travels in the fragment, which browsers never send to the
 * app-host, and the app reads it from `location.hash`. It is validated with the
 * same rules as `studio.ui.navigate` (PROTOCOL.md §4.4); an invalid inner
 * path is dropped rather than passed on.
 */
export function bundleUrl(usercontentOrigin: string, bundlePath: string, innerPath?: string): string {
  if (!BUNDLE_PATH.test(bundlePath) || bundlePath.split("/").some((s) => s === "." || s === "..")) {
    throw new BundleUrlError("bundle path is not a content-addressed app-host path");
  }
  const url = new URL(bundlePath, usercontentOrigin);
  if (url.origin !== usercontentOrigin) {
    throw new BundleUrlError("bundle URL leaves the user-content origin");
  }
  if (innerPath !== undefined && innerPath !== "" && innerPath !== "/" && isInnerPath(innerPath)) {
    url.hash = innerPath;
  }
  return url.toString();
}

/**
 * Accepts only download URLs on the shell origin under the gateway path, so
 * that a malformed export answer can never send the browser elsewhere.
 */
export function safeDownloadUrl(raw: string, shellOrigin: string, gatewayBase: string): string | undefined {
  let url: URL;
  try {
    url = new URL(raw, shellOrigin);
  } catch {
    return undefined;
  }
  if (url.origin !== shellOrigin || !url.pathname.startsWith(`${gatewayBase}/`)) {
    return undefined;
  }
  return url.toString();
}

/** Inner path (path + query + fragment after `/a/<slug>`) from router state. */
export function innerPathFrom(splat: string | undefined, search: string, hash: string): string {
  const path = `/${splat ?? ""}${search}${hash}`;
  return isInnerPath(path) ? path : "/";
}

/**
 * Marker of the display view in the runner's address (ADR-0089). It belongs to
 * the shell: the app never sees it in its inner path and cannot set it, because
 * an app that could switch the view would hide its own frame bar.
 */
const DISPLAY_MARKER = "view=display";

/** Whether the address asks for the display view, and the query without the marker. */
export function readView(search: string): { readonly display: boolean; readonly search: string } {
  const parts = search.replace(/^\?/u, "").split("&").filter((part) => part !== "");
  const rest = parts.filter((part) => part !== DISPLAY_MARKER);
  return { display: rest.length < parts.length, search: rest.length === 0 ? "" : `?${rest.join("&")}` };
}

/** `innerPath` with the marker of the display view, or without any. */
export function withView(innerPath: string, display: boolean): string {
  const [, path = "/", query = "", hash = ""] = /^([^?#]*)(\?[^#]*)?(#.*)?$/su.exec(innerPath) ?? [];
  const { search } = readView(query);
  if (!display) return `${path}${search}${hash}`;
  return `${path}${search === "" ? "?" : `${search}&`}${DISPLAY_MARKER}${hash}`;
}
