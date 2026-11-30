/**
 * Builder routes mounted through the feature-route convention (ADR-0020):
 * the start page for everyone ("What would you like to build?"), the
 * developer start page with the CLI and the code templates, and the old
 * drafts address (now a filter of "My apps"). The editor itself (`/build/:draftId`) is registered in App.tsx.
 */
import type { RouteObject } from "react-router";

import { page } from "../../lib/routeTable";

export const routes: RouteObject[] = [
  { path: "build/new", lazy: async () => ({ Component: (await import("./simple/SimpleStartPage")).SimpleStartPage }), handle: page("simple.start.title") },
  { path: "build/developers", lazy: async () => ({ Component: (await import("./BuilderHomePage")).BuilderHomePage }), handle: page("gallery.title", { crumbs: [{ key: "simple.start.title", href: "/build/new" }] }) },
  // Drafts are a filter of "My apps" now; old links and bookmarks still land there.
  { path: "drafts", lazy: async () => ({ Component: (await import("../myapps/MyAppsPage")).DraftsRedirect }), handle: page("myApps.title") },
];
