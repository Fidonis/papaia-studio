/** "Security & data protection" of one app, mounted through the feature-route convention (ADR-0020). */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  {
    path: "apps/:appId/security",
    lazy: async () => ({
      Component: (await import("./SecuritySheetPage")).SecuritySheetPage,
    }),
    handle: page("securitySheet.title"),
  },
];
