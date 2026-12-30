/** "Prozesse": which apps use which workflows of papaia Flow (builders and administrators). */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "processes", lazy: async () => ({ Component: (await import("./ProcessesPage")).ProcessesPage }), handle: page("processes.overview.title") },
];
