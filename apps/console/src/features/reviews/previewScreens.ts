/** What the review page renders as a preview, kept out of the canvas chunk. */
import type { ReviewPreview } from "../../api/types";
import type { Screens } from "../builder/simple/model";

/** Screens as the canvas takes them, or `undefined` for anything that is no block app. */
export function previewScreens(preview: ReviewPreview): Screens | undefined {
  if (preview.kind !== "blocks" || preview.screens == null) return undefined;
  const screens = preview.screens as { readonly screens?: unknown };
  if (!Array.isArray(screens.screens) || screens.screens.length === 0) return undefined;
  return preview.screens as unknown as Screens;
}
