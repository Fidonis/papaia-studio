/**
 * Auth-area routes mounted through the feature-route convention (ADR-0020):
 * CLI and builder sign-ins.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [{ path: "device", lazy: async () => ({ Component: (await import("./DevicePage")).DevicePage }), handle: page("device.title") }];
