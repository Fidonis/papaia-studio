/** "My data" (contract §5 S10) and "My reports" (ADR-0063), mounted through the feature-route convention (ADR-0020). */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "me/data", lazy: async () => ({ Component: (await import("./MyDataPage")).MyDataPage }), handle: page("myData.title") },
  { path: "me/reports", lazy: async () => ({ Component: (await import("./MyReportsPage")).MyReportsPage }), handle: page("myReports.title") },
];
