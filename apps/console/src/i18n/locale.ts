/** Supported user-interface locales. German is the default (spec §2). */
export const LOCALES = ["de", "en"] as const;

/** A supported locale. */
export type Locale = (typeof LOCALES)[number];

/** Type guard for {@link Locale}. */
export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

/** Maps a BCP 47 tag such as `de-AT` to a supported locale, if any. */
export function matchLocale(tag: string | null | undefined): Locale | undefined {
  if (tag === null || tag === undefined || tag === "") {
    return undefined;
  }
  const primary = tag.replace("_", "-").split("-", 1)[0]?.toLowerCase();
  return isLocale(primary) ? primary : undefined;
}

/**
 * The first supported locale among the browser's preferred languages, if any.
 * Used when neither the person's own choice nor the identity provider names a
 * language; the deployment default applies only after this.
 */
export function browserLocale(languages: readonly string[] | undefined = typeof navigator === "undefined" ? undefined : navigator.languages): Locale | undefined {
  for (const tag of languages ?? []) {
    const match = matchLocale(tag);
    if (match !== undefined) {
      return match;
    }
  }
  return undefined;
}
