/**
 * Route of "Suchen" (S-24 Nr. 3), mounted through the feature-route convention (ADR-0020).
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "search", lazy: async () => ({ Component: (await import("./SearchPage")).SearchPage }), handle: page("search.title") },
];
