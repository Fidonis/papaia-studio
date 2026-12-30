/**
 * The app catalog (ADR-0116), mounted through the feature-route convention
 * (ADR-0020): ready-made apps a person takes over as a private draft.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "build/catalog", lazy: async () => ({ Component: (await import("./AppCatalogPage")).AppCatalogPage }), handle: page("appCatalog.title") },
];
