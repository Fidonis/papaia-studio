/**
 * Routes of the "my apps" area that are mounted through the feature-route
 * convention (ADR-0020): the management page of one app.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "apps/:appId", lazy: async () => ({ Component: (await import("./AppManagePage")).AppManagePage }),
    handle: page("routes.app", {
      crumbs: [{ key: "myApps.title", href: "/apps" }],
      object: { kind: "app", param: "appId", titleKey: "routes.appNamed" },
    }),
  },
];
