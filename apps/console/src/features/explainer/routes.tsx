/**
 * Routes of the explainer area mounted through the feature-route convention
 * (ADR-0020): "why can't I ...?".
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "help/why", lazy: async () => ({ Component: (await import("./WhyNotPage")).WhyNotPage }), handle: page("whyNot.title") },
];
