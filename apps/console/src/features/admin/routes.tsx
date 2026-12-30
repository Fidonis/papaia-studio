/**
 * Administration routes, mounted through the feature-route convention
 * (ADR-0020). Every page loads on demand: most people never open
 * administration. `/admin` itself stays in App.tsx and forwards old
 * `?tab=` links to these pages (see AdminPage).
 */
import type { RouteObject } from "react-router";

import { type CrumbDef, page } from "../../lib/routeTable";

import "./admin.css";

const ADMIN: CrumbDef = { key: "admin.title", href: "/admin" };

export const routes: RouteObject[] = [
  { path: "admin/setup", lazy: async () => ({ Component: (await import("./setup/SetupPage")).SetupPage }), handle: page("adminArea.setup.title", { crumbs: [ADMIN] }) },
  { path: "admin/overview", lazy: async () => ({ Component: (await import("./overview/OverviewPage")).OverviewPage }), handle: page("adminArea.overview.title", { crumbs: [ADMIN] }) },
  { path: "admin/access", lazy: async () => ({ Component: (await import("./access/AccessSimulatorPage")).AccessSimulatorPage }), handle: page("adminArea.access.title", { crumbs: [ADMIN] }) },
  { path: "admin/data-paths", lazy: async () => ({ Component: (await import("./dataflows/DataFlowsPage")).DataFlowsPage }), handle: page("adminArea.flows.title", { crumbs: [ADMIN] }) },
  { path: "admin/security-events", lazy: async () => ({ Component: (await import("./security/SecurityCenterPage")).SecurityCenterPage }), handle: page("adminArea.security.title", { crumbs: [ADMIN] }) },
  { path: "admin/emergency-stop", lazy: async () => ({ Component: (await import("./killswitch/KillSwitchesPage")).KillSwitchesPage }), handle: page("adminArea.kill.title", { crumbs: [ADMIN] }) },
  { path: "admin/tool-changes", lazy: async () => ({ Component: (await import("./catalog/ToolChangesPage")).ToolChangesPage }), handle: page("adminArea.toolChanges.title", { crumbs: [ADMIN] }) },
  { path: "admin/integrations/catalog", lazy: async () => ({ Component: (await import("./catalog/DataCatalogPage")).DataCatalogPage }), handle: page("adminArea.catalog.title", { crumbs: [ADMIN, { key: "adminArea.sources.title", href: "/admin/integrations" }] }) },
  { path: "admin/integrations", lazy: async () => ({ Component: (await import("./catalog/ConnectionsPage")).ConnectionsPage }), handle: page("adminArea.sources.title", { crumbs: [ADMIN] }) },
  { path: "admin/approvals", lazy: async () => ({ Component: (await import("./approvals/ApprovalsPage")).ApprovalsPage }), handle: page("adminArea.approvalRules.title", { crumbs: [ADMIN] }) },
  { path: "admin/catalog-sources", lazy: async () => ({ Component: (await import("./catalogSources/CatalogSourcesPage")).CatalogSourcesPage }), handle: page("adminArea.catalogSources.title", { crumbs: [ADMIN] }) },
  { path: "admin/clearances", lazy: async () => ({ Component: (await import("./clearances/ClearancesPage")).ClearancesPage }), handle: page("adminArea.clearances.title", { crumbs: [ADMIN] }) },
  { path: "admin/policies", lazy: async () => ({ Component: (await import("./policies/PoliciesPage")).PoliciesPage }), handle: page("adminArea.policies.title", { crumbs: [ADMIN] }) },
  { path: "admin/kiosk-devices", lazy: async () => ({ Component: (await import("./kiosk/KioskDevicesPage")).KioskDevicesPage }), handle: page("adminArea.kiosk.title", { crumbs: [ADMIN] }) },
  { path: "admin/role-mapping", lazy: async () => ({ Component: (await import("./roles/RoleMappingPage")).RoleMappingPage }), handle: page("adminArea.roleMapping.title", { crumbs: [ADMIN] }) },
  { path: "admin/settings", lazy: async () => ({ Component: (await import("./settings/SettingsPage")).SettingsPage }), handle: page("adminArea.settings.title", { crumbs: [ADMIN] }) },
];
