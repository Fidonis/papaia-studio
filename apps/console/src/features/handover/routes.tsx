/**
 * Handover from papaia Data (S-15): the landing page of `draft_url`. Data's
 * way back and links name the builder at `/build/{draft_id}` (target
 * `studio:draft`, S-25), which is the builder's own route now.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "handover/:handoverId", lazy: async () => ({ Component: (await import("./HandoverPage")).HandoverPage }), handle: page("handover.title") },
];
