/**
 * The console's route table, shared by the browser router, the tests and the
 * build step that writes `dist/routes.json` (UXB-P11). Every page carries its
 * header in `handle` (`page(...)`, see `lib/routeTable.ts`); the build fails
 * on a page without a title key.
 */
import { matchRoutes, type RouteObject } from "react-router";

import { NotFoundPage } from "./features/auth/Screens";
import { CatalogPage } from "./features/catalog/CatalogPage";
import { MetricsPage } from "./features/compliance/MetricsPage";
import { WorksCouncilPage } from "./features/compliance/WorksCouncilPage";
import { ManagerExplainerPage } from "./features/explainer/ManagerExplainerPage";
import { HomePage } from "./features/home/HomePage";
import { InboxPage } from "./features/inbox/InboxPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { KioskEnrolPage, KioskHomePage } from "./features/kiosk/KioskPages";
import { MyAppsPage } from "./features/myapps/MyAppsPage";
import { NewAppPage } from "./features/myapps/NewAppPage";
import { VersionsPage } from "./features/myapps/VersionsPage";
import { QualificationPage } from "./features/qualification/QualificationPage";
import { QuizPage } from "./features/qualification/QuizPage";
import { ReviewDetailPage } from "./features/reviews/ReviewDetailPage";
import { ReviewQueuePage } from "./features/reviews/ReviewQueuePage";
import { RunnerPage } from "./features/runner/RunnerPage";
import { TaskPage } from "./features/runner/TaskPage";
import { TourProvider } from "./features/tour/TourProvider";
import { AppLayout } from "./layout/AppLayout";
import { HaltSurface } from "./layout/PlatformHaltNotice";
import { RouteError } from "./layout/RouteError";
import { type CrumbDef, page } from "./lib/routeTable";

/*
 * Heavy or role-restricted screens load on demand: the editor (CodeMirror) is
 * the largest dependency, and most people never open administration or the
 * data protection and audit screens.
 */
const lazyBuilder: RouteObject["lazy"] = async () => ({ Component: (await import("./features/builder/BuilderPage")).BuilderPage });
const lazyAdmin: RouteObject["lazy"] = async () => ({ Component: (await import("./features/admin/AdminPage")).AdminPage });
const lazyPrivacy: RouteObject["lazy"] = async () => ({ Component: (await import("./features/compliance/PrivacyPage")).PrivacyPage });
const lazyAudit: RouteObject["lazy"] = async () => ({ Component: (await import("./features/compliance/AuditPage")).AuditPage });

/**
 * Feature areas can contribute routes without editing this file: a module
 * `src/features/<area>/routes.tsx` exporting `routes: RouteObject[]` is
 * mounted inside the shell layout (prefer `lazy` routes there, so the area's
 * code loads on demand). The sidebar shows a navigation item only when a
 * route for it exists, see `isAvailable`. ADR-0020 records the convention.
 */
const featureModules = import.meta.glob<{ readonly routes?: readonly RouteObject[] }>("./features/*/routes.tsx", { eager: true });
const featureRoutes: RouteObject[] = Object.keys(featureModules)
  .sort()
  .flatMap((key) => [...(featureModules[key]?.routes ?? [])]);

/** The living style guide is a development tool; production builds drop it. */
const devRoutes: RouteObject[] = import.meta.env.DEV
  ? [
      {
        path: "styleguide",
        lazy: async () => ({ Component: (await import("./components/styleguide/StyleguidePage")).StyleguidePage }),
        handle: page("routes.styleguide"),
      },
    ]
  : [];

/** Breadcrumbs several pages share. */
const MY_APPS: CrumbDef = { key: "myApps.title", href: "/apps" };
const APP_CRUMB: CrumbDef = { key: "routes.app", href: "/apps/:appId", named: true };

const shellRoutes: RouteObject[] = [
  { index: true, element: <HomePage />, handle: page("home.title") },
  { path: "catalog", element: <CatalogPage />, handle: page("catalog.title") },
  { path: "apps", element: <MyAppsPage />, handle: page("myApps.title") },
  { path: "apps/new", element: <NewAppPage />, handle: page("newApp.title", { crumbs: [MY_APPS] }) },
  {
    path: "apps/:appId/versions",
    element: <VersionsPage />,
    handle: page("versions.title", { crumbs: [MY_APPS, APP_CRUMB], object: { kind: "app", param: "appId" } }),
  },
  {
    path: "build/:draftId",
    lazy: lazyBuilder,
    handle: page("routes.builder", {
      crumbs: [MY_APPS, { ...APP_CRUMB, href: "/apps/:draftId" }],
      object: { kind: "app", param: "draftId", titleKey: "routes.builderNamed" },
    }),
  },
  { path: "tasks", element: <InboxPage />, handle: page("inbox.title") },
  { path: "reviews", element: <ReviewQueuePage />, handle: page("reviews.title") },
  { path: "reviews/:reviewId", element: <ReviewDetailPage />, handle: page("routes.review", { crumbs: [{ key: "reviews.title", href: "/reviews" }] }) },
  { path: "inventory", element: <InventoryPage />, handle: page("inventory.title") },
  { path: "qualification", element: <QualificationPage />, handle: page("qualification.title") },
  { path: "qualification/quiz/:moduleId", element: <QuizPage />, handle: page("quiz.title", { crumbs: [{ key: "qualification.title", href: "/qualification" }] }) },
  { path: "admin", lazy: lazyAdmin, handle: page("admin.title") },
  { path: "compliance/works-council", element: <WorksCouncilPage />, handle: page("worksCouncil.title") },
  { path: "compliance/privacy", lazy: lazyPrivacy, handle: page("privacy.title") },
  { path: "compliance/audit", lazy: lazyAudit, handle: page("audit.title") },
  { path: "compliance/metrics", element: <MetricsPage />, handle: page("metrics.title") },
  { path: "about/manager-visibility", element: <ManagerExplainerPage />, handle: page("explainer.title") },
  ...featureRoutes,
  ...devRoutes,
  { path: "*", element: <NotFoundPage />, handle: page("routes.notFound") },
];

/** Whether the shell has a page for `path` (not the catch-all "not found"). */
export function isAvailable(path: string): boolean {
  const matches = matchRoutes([{ path: "/", children: shellRoutes }], path);
  const leaf = matches?.[matches.length - 1];
  return leaf !== undefined && leaf.route.path !== "*";
}

/** Route table, shared by the browser router, the tests and `dist/routes.json`. */
export const routes: RouteObject[] = [
  // Full-screen surfaces outside the shell; they show the platform halt notice
  // themselves, as the shell does (PLT-61-A1).
  {
    element: <HaltSurface />,
    // A page that fails to render shows a plain German or English page with a way back (SK-2).
    errorElement: <RouteError />,
    children: [
      // The runner has its own full-height layout with the frame bar. `/run/{app_id}`
      // is the catalog target `studio:app_run` (S-25); `/a/{slug}` the app's own link.
      { path: "/a/:slug/*", element: <RunnerPage />, handle: page("routes.runner") },
      { path: "/run/:appId/*", element: <RunnerPage />, handle: page("routes.runner") },
      // A Flow step served by a Studio app (target `studio:task`, S-18), in the runner layout.
      { path: "/tasks/:taskId", element: <TaskPage />, handle: page("routes.task") },
      // Kiosk start and enrolment pages are full screen, without the shell navigation (S9).
      { path: "/kiosk", element: <KioskHomePage />, handle: page("kiosk.welcome") },
      { path: "/kiosk/enrol", element: <KioskEnrolPage />, handle: page("kiosk.enrolTitle") },
    ],
  },
  // The guided tour spans every shell page (features/tour).
  {
    element: (
      <TourProvider isAvailable={isAvailable}>
        <AppLayout isAvailable={isAvailable} />
      </TourProvider>
    ),
    errorElement: <RouteError />,
    children: shellRoutes,
  },
];

