/**
 * What the console leaves on a device when somebody signs out.
 *
 * The offline queue is emptied by its own provider (ADR-0057). This takes the
 * rest: every entry of the Cache Storage of the console origin (the service
 * worker's static files; no data, no answers of the platform, no app bundles
 * are ever in it) and the per-person place of the submit dialog. The service
 * worker is then asked to keep its offline page again, so that a phone without
 * a connection still says so in plain words.
 *
 * What stays: conveniences of the browser that hold no data of an app (theme,
 * columns of a table, whether the tour was seen); `docs/guides/offline.md`
 * lists them.
 */
import { writePreference } from "./storage";

/** Message to the service worker (`public/sw.js`): keep the offline page again. */
export const PRECACHE_MESSAGE = "papaia-studio:precache";

/** Keys of `lib/storage.ts` that belong to the person who was signed in. */
export const PERSONAL_PREFERENCES: readonly string[] = ["submit.resume"];

/** Empties the caches of the console origin; never throws, never waits for the network. */
export async function clearDeviceData(): Promise<void> {
  for (const key of PERSONAL_PREFERENCES) writePreference(key, undefined);
  try {
    if ("caches" in window) {
      const keys = await caches.keys();
      await Promise.all(keys.map((key) => caches.delete(key)));
    }
  } catch {
    // Storage that does not answer must not keep anybody signed in.
  }
  try {
    if ("serviceWorker" in navigator) navigator.serviceWorker.controller?.postMessage({ type: PRECACHE_MESSAGE });
  } catch {
    // Without a worker there is nothing to prime.
  }
}
