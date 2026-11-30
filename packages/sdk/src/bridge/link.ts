/**
 * External links requested by apps (`ui.openLink`, ADR-0010).
 *
 * Apps cannot open windows: the sandbox has no `allow-popups` and the platform
 * prelude disables `window.open`. A link is therefore an explicit request to the
 * shell, and the shell decides with a tenant policy:
 *
 * - hosts on the allowlist open with their full URL after the user confirmed
 *   the target;
 * - other hosts are refused, unless the policy allows unlisted hosts, in which
 *   case only the bare origin (`https://host/`) is offered: path, query and
 *   fragment can all carry data the app read through the SDK;
 * - only `https` URLs without credentials are considered at all.
 *
 * Pure functions, shared by the bridge and the console's confirmation dialog.
 */

/** Tenant policy for external links. */
export interface LinkPolicy {
  /**
   * Allowed hosts: `example.com` matches exactly that host, `*.example.com`
   * matches every subdomain (but not `example.com` itself).
   */
  readonly allowHosts: readonly string[];
  /** Offer the bare origin of hosts that are not on the allowlist. Default `false`. */
  readonly allowUnlisted?: boolean;
}

/** The decision for one requested link. */
export type LinkDecision =
  | { readonly decision: "allow"; readonly url: string; readonly host: string }
  | { readonly decision: "origin_only"; readonly url: string; readonly host: string }
  | { readonly decision: "block"; readonly host: string | null };

/** Policy that refuses every external link (the default without tenant policy). */
export const DENY_ALL_LINKS: LinkPolicy = Object.freeze({ allowHosts: Object.freeze([]) });

const MAX_URL_LENGTH = 2048;
const HOST_PATTERN = /^(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$/u;

/** True for a well-formed allowlist entry (`host.example` or `*.host.example`). */
export function isHostPattern(value: unknown): value is string {
  return typeof value === "string" && value.length <= 253 && HOST_PATTERN.test(value);
}

function hostMatches(host: string, pattern: string): boolean {
  if (pattern.startsWith("*.")) {
    const suffix = pattern.slice(1); // ".example.com"
    return host.endsWith(suffix) && host.length > suffix.length;
  }
  return host === pattern;
}

/** Applies `policy` to a link requested by an app. */
export function evaluateLink(raw: string, policy: LinkPolicy): LinkDecision {
  if (raw.length > MAX_URL_LENGTH) {
    return { decision: "block", host: null };
  }
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return { decision: "block", host: null };
  }
  if (url.protocol !== "https:" || url.username !== "" || url.password !== "" || url.hostname === "") {
    return { decision: "block", host: null };
  }
  const host = url.hostname.toLowerCase();
  if (policy.allowHosts.some((pattern) => isHostPattern(pattern) && hostMatches(host, pattern.toLowerCase()))) {
    return { decision: "allow", url: url.href, host };
  }
  if (policy.allowUnlisted === true) {
    return { decision: "origin_only", url: `${url.origin}/`, host };
  }
  return { decision: "block", host };
}
