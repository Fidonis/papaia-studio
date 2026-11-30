/**
 * One information-flow frame per mounted app iframe (ADR-0020, ADR-0030).
 *
 * The gateway labels each frame with everything its app has read. A frame
 * starts at the lowest label, so a *second* frame for the same iframe
 * document would let an app that already holds HR data in memory continue
 * with a clean label. The source below therefore creates exactly one frame,
 * lazily on the first call, and memoises the promise *including a failure*:
 * when the frame cannot be created, every call of that iframe fails and the
 * person reloads the app (which mounts a new iframe and a new source).
 */
import { useState } from "react";

import type { Api } from "../../api/endpoints";

/** Returns the memoised frame token of one iframe document. */
export function frameSource(api: Pick<Api, "createFrame">, appSlug: string, releaseId: string, taskId?: string): () => Promise<string> {
  let token: Promise<string> | undefined;
  return () => {
    token ??= (taskId === undefined ? api.createFrame(appSlug, releaseId) : api.createFrame(appSlug, releaseId, taskId)).then((frame) => frame.frame);
    return token;
  };
}

interface FrameState {
  readonly key: string;
  readonly source: () => Promise<string>;
}

/**
 * The frame source of the iframe that shows `appSlug@releaseId`.
 *
 * It changes only when the release changes (the iframe is keyed by release
 * and remounts then); re-renders with a new `api` object keep the source, so
 * a living iframe document never gets a second, clean frame.
 */
export function useFrameSource(api: Pick<Api, "createFrame">, appSlug: string, releaseId: string, taskId?: string): () => Promise<string> {
  const key = `${appSlug}@${releaseId}#${taskId ?? ""}`;
  const [state, setState] = useState<FrameState>(() => ({ key, source: frameSource(api, appSlug, releaseId, taskId) }));
  if (state.key !== key) {
    const next = { key, source: frameSource(api, appSlug, releaseId, taskId) };
    setState(next);
    return next.source;
  }
  return state.source;
}
