/**
 * Plain-language labels for where a connector came from and who decides about
 * its data (ADR-0070). Pure functions so that the wording is testable without
 * rendering a page.
 */

/** A parsed `ConnectorOut.origin`; `null` when the entry was registered by hand. */
export interface PlatformOrigin {
  /** Name of the add-on, or `core:<profile>` for a source the core itself offers. */
  readonly addon: string;
  readonly id: string;
  readonly version: string | null;
}

const ORIGIN = /^platform:((?:core:)?[a-z0-9][a-z0-9_-]{0,63})\/([a-z0-9][a-z0-9._-]{0,127})(?:@([A-Za-z0-9._+-]{1,40}))?$/;

export function parseOrigin(origin: string | null | undefined): PlatformOrigin | null {
  if (typeof origin !== "string") return null;
  const match = ORIGIN.exec(origin);
  if (match === null) return null;
  const [, addon = "", id = "", version] = match;
  return { addon, id, version: version ?? null };
}

/** A parsed `ConnectorOut.data_owner`. */
export type DataOwner = { readonly kind: "person" | "group"; readonly name: string } | null;

export function parseDataOwner(owner: string | null | undefined): DataOwner {
  if (typeof owner !== "string") return null;
  const separator = owner.indexOf(":");
  if (separator <= 0) return null;
  const kind = owner.slice(0, separator);
  const name = owner.slice(separator + 1);
  if ((kind !== "person" && kind !== "group") || name === "") return null;
  return { kind, name };
}
