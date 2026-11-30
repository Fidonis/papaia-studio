/**
 * Inventory routes mounted through the feature-route convention (ADR-0020).
 * `/inventory` itself stays in App.tsx.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "inventory/:appId", lazy: async () => ({ Component: (await import("./AppDetailPage")).AppDetailPage }),
    handle: page("routes.app", {
      crumbs: [{ key: "inventory.title", href: "/inventory" }],
      object: { kind: "app", param: "appId", titleKey: "routes.appNamed" },
    }),
  },
];
