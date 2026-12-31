/**
 * Trust and problems of app catalogs in plain words (ADR-0120), shared by the
 * page "Fertige Apps" and the administration of the catalogs.
 */

/** Problem codes the console explains; any other code reads as the general one. */
export const PROBLEMS = [
  "catalog_not_fetched",
  "catalog_no_publisher_key",
  "catalog_signature_missing",
  "catalog_signature_invalid",
  "catalog_signature_unknown_key",
  "catalog_signature_key_expired",
  "catalog_hash_mismatch",
  "catalog_bundle_missing",
  "catalog_bundle_refused",
  "catalog_rollback",
  "catalog_id_reserved",
  "catalog_too_large",
  "catalog_invalid",
  "catalog_file_invalid",
  "catalog_address_refused",
  "catalog_unreachable",
  "catalog_fetch_timeout",
  "catalog_fetch_redirect",
  "catalog_fetch_status",
  "catalog_license_refused",
  "catalog_license_key_missing",
] as const;

export type ProblemCode = (typeof PROBLEMS)[number];

/** The i18n key that explains a problem code. */
export function problemKey(code: string | null | undefined): `appCatalog.problems.${ProblemCode | "other"}` {
  const known = (PROBLEMS as readonly string[]).includes(code ?? "");
  return `appCatalog.problems.${known ? (code as ProblemCode) : "other"}`;
}

/** A vendor contact as a link target: a mail address or an https page, nothing else. */
export function contactHref(contact: string | null | undefined): string | null {
  if (contact == null) return null;
  if (/^https:\/\/[^\s<>"]+$/u.test(contact)) return contact;
  if (/^[^@\s<>]+@[A-Za-z0-9.-]+$/u.test(contact)) return `mailto:${contact}`;
  return null;
}
