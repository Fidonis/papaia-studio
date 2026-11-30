/**
 * Browser storage for per-viewer conveniences only (theme, locale, sidebar
 * state, table columns). Storage can be unavailable (private windows, policy,
 * sandboxing) and every access may throw, so reads fall back to `undefined`
 * and writes are best effort. Nothing security relevant or shared is stored
 * here: the server is the source of truth for everything else.
 */
const PREFIX = "papaia-studio.";

export function readPreference(key: string): string | undefined {
  try {
    return window.localStorage.getItem(PREFIX + key) ?? undefined;
  } catch {
    return undefined;
  }
}

export function writePreference(key: string, value: string | undefined): void {
  try {
    if (value === undefined) window.localStorage.removeItem(PREFIX + key);
    else window.localStorage.setItem(PREFIX + key, value);
  } catch {
    // Not persisting a convenience setting is acceptable.
  }
}
