/**
 * Navigation model of the console: one source for the command palette and tests.
 *
 * The visible navigation is the frame's: the gateway draws it from its own
 * table (`papaia_studio_gateway.console_nav`, S-24 Nr. 3) and refuses the
 * address of every entry a person may not open. The former page "Personen"
 * is the manager's (PLT-77, see `lib/documentLinks.ts`).
 *
 * Each item's label is the i18n key of its page title, so the sidebar, the
 * command palette and the page heading always say the same thing (UX-12).
 * Items that open a tab of a page (data views, language models, quotas)
 * keep their own label; the page then names the tab in its heading.
 *
 * Items are grouped by task. Visibility follows the session's roles and the
 * IdP-asserted qualification level; this is a convenience only, the server
 * enforces the same rights on every call. Items whose page does not exist
 * in this build are hidden by `isAvailable` (see App.tsx), so the sidebar
 * never links to a dead end while feature areas are added.
 */
import type { AdminArea, UiProfile } from "../api/contract02";
import { ROLES } from "../api/types";
import { CAPABILITIES as CAP } from "../features/admin/permissions";
import type { IconName } from "../components/icons/lucide";
import type { MessageKey } from "../i18n";

export interface NavItem {
  readonly id: string;
  /** Path, optionally with a query (`/admin?tab=policy`). */
  readonly to: string;
  readonly label: MessageKey;
  readonly icon: IconName;
  /** Any of these roles unlocks the item; empty = everyone. */
  readonly roles: readonly string[];
  /** Minimum qualification level. */
  readonly minLevel?: number;
  /**
   * Qualification level that unlocks the item even without one of `roles`
   * (a Q4 team member may review for their team without holding a role).
   */
  readonly unlockLevel?: number;
  /** Extra search terms for the command palette. */
  readonly keywords?: readonly MessageKey[];
}

export interface NavSection {
  readonly id: string;
  readonly label: MessageKey;
  readonly items: readonly NavItem[];
}

export const NAVIGATION: readonly NavSection[] = [
  {
    id: "apps",
    label: "nav.sections.apps",
    items: [
      { id: "search", to: "/search", label: "search.title", icon: "search", roles: [] },
      { id: "catalog", to: "/catalog", label: "catalog.title", icon: "layout-grid", roles: [] },
      { id: "my-apps", to: "/apps", label: "myApps.title", icon: "app-window", roles: [], minLevel: 1 },
    ],
  },
  {
    id: "build",
    label: "nav.sections.build",
    items: [
      // One way in for everyone; drafts are a filter of "My apps", code and the command line live under "For developers".
      { id: "builder", to: "/build/new", label: "simple.build.title", icon: "hammer", roles: [], minLevel: 1, keywords: ["newApp.title", "catalog.buildNew"] },
      // Ready-made apps taken over as a private draft (ADR-0116).
      { id: "app-catalog", to: "/build/catalog", label: "appCatalog.title", icon: "package", roles: [], minLevel: 1 },
      // Which apps use which workflows of papaia Flow; builders see their own apps, administrators all.
      { id: "processes", to: "/processes", label: "processes.overview.title", icon: "network", roles: [], minLevel: 1 },
      { id: "developers", to: "/build/developers", label: "gallery.title", icon: "square-terminal", roles: [], minLevel: 1, keywords: ["device.title", "gallery.cliTitle"] },
    ],
  },
  {
    id: "review",
    label: "nav.sections.review",
    items: [
      // Second-person work of every kind (ADR-0066); Q4 champions review for their team.
      { id: "inbox", to: "/tasks", label: "inbox.title", icon: "inbox", roles: [ROLES.reviewer, ...CAP.tasksRead], unlockLevel: 4 },
      // Every approver role and compliance reader, the same set the server
      // lists reviews for; `reviewer` stays for realms that still map the
      // legacy role name.
      { id: "reviews", to: "/reviews", label: "reviews.title", icon: "git-pull-request", roles: [ROLES.reviewer, ...CAP.reviewsRead], unlockLevel: 4 },
    ],
  },
  {
    id: "learn",
    label: "nav.sections.learn",
    items: [
      { id: "qualification", to: "/qualification", label: "qualification.title", icon: "graduation-cap", roles: [] },
      { id: "manager-visibility", to: "/about/manager-visibility", label: "explainer.title", icon: "eye", roles: [] },
      { id: "why-not", to: "/help/why", label: "whyNot.title", icon: "circle-help", roles: [] },
    ],
  },
  {
    id: "admin",
    label: "nav.sections.admin",
    items: [
      { id: "admin-overview", to: "/admin/overview", label: "adminArea.overview.title", icon: "gauge", roles: CAP.adminRead },
      { id: "setup", to: "/admin/setup", label: "adminArea.setup.title", icon: "list-checks", roles: CAP.platformWrite },
      { id: "inventory", to: "/inventory", label: "inventory.title", icon: "boxes", roles: CAP.inventoryRead },
      // The simulator loads the RBAC overview first: the administration readers and the
      // helpdesk (tab "reach") open it, as the frame navigation lists it.
      { id: "access-simulator", to: "/admin/access", label: "adminArea.access.title", icon: "scan-eye", roles: [...CAP.simulateAccess, ...CAP.gatewayRead.filter((r) => (CAP.adminRead as readonly string[]).includes(r))] },
      // Read-only: which identity provider role or group leads to which right.
      { id: "role-mapping", to: "/admin/role-mapping", label: "adminArea.roleMapping.title", icon: "key-round", roles: CAP.adminRead, keywords: ["adminArea.roleMapping.searchRoles", "adminArea.roleMapping.searchIdp"] },
      { id: "connectors", to: "/admin/integrations/catalog", label: "adminArea.catalog.title", icon: "database", roles: CAP.catalogRead },
      { id: "connections", to: "/admin/integrations", label: "adminArea.sources.title", icon: "plug", roles: CAP.catalogRead },
      // Data owners approve loosened tool protection here (F2); catalog readers look.
      { id: "tool-changes", to: "/admin/tool-changes", label: "adminArea.toolChanges.title", icon: "shield-check", roles: CAP.toolChangesRead },
      { id: "views", to: "/admin/integrations/catalog?tab=views", label: "adminArea.catalog.tabs.views", icon: "table-2", roles: CAP.catalogRead },
      { id: "llm", to: "/admin/integrations/catalog?tab=llm", label: "adminArea.catalog.tabs.llm", icon: "cpu", roles: CAP.catalogRead },
      // Symbol `route` as in the frame navigation (S-24 Nr. 3).
      { id: "data-flows", to: "/admin/data-paths", label: "adminArea.flows.title", icon: "route", roles: CAP.adminRead },
      { id: "approvals", to: "/admin/approvals", label: "adminArea.approvalRules.title", icon: "clipboard-check", roles: CAP.policiesRead },
      { id: "policies", to: "/admin/policies", label: "adminArea.policies.title", icon: "scale", roles: CAP.policiesRead },
      { id: "catalog-sources", to: "/admin/catalog-sources", label: "adminArea.catalogSources.title", icon: "package", roles: CAP.platformWrite },
      { id: "clearances", to: "/admin/clearances", label: "adminArea.clearances.title", icon: "shield", roles: CAP.platformWrite },
      { id: "kill-switches", to: "/admin/emergency-stop", label: "adminArea.kill.title", icon: "power", roles: CAP.killRead },
      { id: "kiosk-devices", to: "/admin/kiosk-devices", label: "adminArea.kiosk.title", icon: "monitor", roles: CAP.platformWrite },
      { id: "quotas", to: "/admin/settings?tab=quotas", label: "adminArea.settings.tabs.quotas", icon: "sliders-horizontal", roles: CAP.platformWrite },
      { id: "security-events", to: "/admin/security-events", label: "adminArea.security.title", icon: "siren", roles: [...CAP.securityRead, ...CAP.gatewayRead] },
      { id: "audit", to: "/compliance/audit", label: "audit.title", icon: "scroll-text", roles: CAP.trailRead },
      { id: "settings", to: "/admin/settings", label: "adminArea.settings.title", icon: "settings", roles: CAP.platformWrite },
    ],
  },
  {
    id: "compliance",
    label: "nav.sections.compliance",
    items: [
      { id: "works-council", to: "/compliance/works-council", label: "worksCouncil.title", icon: "landmark", roles: CAP.worksCouncilRead },
      { id: "privacy", to: "/compliance/privacy", label: "privacy.title", icon: "fingerprint", roles: [...CAP.subjectsRead, ...CAP.vvtRead] },
      { id: "metrics", to: "/compliance/metrics", label: "metrics.title", icon: "chart-column", roles: CAP.reportsRead },
    ],
  },
];

/**
 * Navigation items each administration area of a size profile hides (contract
 * §4 M9). The access simulator and kill switches are deliberately absent: no
 * profile may hide them (they are not in `AdminArea` either). Hiding is only
 * a simplification of the menu; the pages stay reachable by URL and the
 * server enforces everything as before.
 */
export const AREA_ITEMS: Readonly<Record<AdminArea, readonly string[]>> = {
  "data-flows": ["data-flows"],
  quotas: ["quotas"],
  "security-events": ["security-events"],
  "llm-models": ["llm"],
  policies: ["policies"],
};

/**
 * Ids of navigation items the profile hides. The works-council feed is hidden
 * when the profile has no works council, but only once no item still holds a
 * release or waits for a decision (UI-10): those keep running their period.
 * The audit page is hidden when the platform reads audit centrally (GV-01).
 */
export function hiddenItemIds(profile: UiProfile | null): ReadonlySet<string> {
  if (profile === null) return new Set();
  const ids = profile.hidden_areas.flatMap((area) => AREA_ITEMS[area]);
  if (!profile.works_council_features && (profile.works_council_pending ?? 0) === 0) ids.push("works-council");
  // In the papaia stack the audit page is the Manager's (papaia-audit); the server answers 404 here.
  if (profile.module_audit_view === false) ids.push("audit");
  return new Set(ids);
}

/** The navigation item a profile hides for `pathname`, if any (for the "hidden in this profile" note). */
export function hiddenItemFor(pathname: string, search: URLSearchParams, hidden: ReadonlySet<string>): NavItem | undefined {
  const items = NAVIGATION.flatMap((section) => section.items);
  return items.find((item) => hidden.has(item.id) && isItemActive(item, pathname, search, items.filter((i) => hidden.has(i.id))));
}

/** Splits `to` into path and query parameters. */
export function splitTarget(to: string): { readonly path: string; readonly params: URLSearchParams } {
  const [path = "/", query = ""] = to.split("?", 2);
  return { path, params: new URLSearchParams(query) };
}

/**
 * Navigation visible to a user. The server enforces the same roles on every call.
 * `isAvailable` hides items whose page this build does not contain.
 */
export function visibleNavigation(
  roles: readonly string[],
  level: number,
  isAvailable: (path: string) => boolean = () => true,
  hidden: ReadonlySet<string> = new Set(),
): NavSection[] {
  return NAVIGATION.map((section) => ({
    ...section,
    items: section.items.filter(
      (item) =>
        (item.roles.length === 0 || item.roles.some((r) => roles.includes(r)) || (item.unlockLevel !== undefined && level >= item.unlockLevel)) &&
        level >= (item.minLevel ?? 0) &&
        !hidden.has(item.id) &&
        isAvailable(splitTarget(item.to).path),
    ),
  })).filter((section) => section.items.length > 0);
}

/**
 * Whether `item` is the current page. Items with a query (admin tabs) match
 * on path and their parameters; plain items match their path and sub-paths,
 * except that a more specific visible item wins (`/build/developers` over `/build/new`).
 */
export function isItemActive(item: NavItem, pathname: string, search: URLSearchParams, all: readonly NavItem[]): boolean {
  const { path, params } = splitTarget(item.to);
  if ([...params.keys()].length > 0) {
    return pathname === path && [...params.entries()].every(([k, v]) => search.get(k) === v);
  }
  if (pathname !== path && !pathname.startsWith(`${path}/`)) return false;
  return !all.some((other) => {
    if (other === item) return false;
    const o = splitTarget(other.to);
    return o.path.length > path.length && [...o.params.keys()].length === 0 && (pathname === o.path || pathname.startsWith(`${o.path}/`));
  });
}
