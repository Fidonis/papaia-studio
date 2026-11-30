/**
 * Steps of the guided tour and who sees them.
 *
 * The tour explains the platform along the main flow: find and run apps,
 * build one from a template, have it reviewed by a second person, publish it.
 * A general part is shown to everyone; role parts follow for builders,
 * reviewers, the works council and administrators.
 *
 * Who sees a step follows the navigation model (`layout/navigation.ts`): a
 * step that `requires` navigation items is shown only when the sidebar shows
 * all of them to this user (roles, qualification level, size profile, pages
 * in this build). So the tour never points at a menu entry the person does
 * not have. `roles` narrows a step further where a navigation item is open
 * to more roles than the step is meant for. Like the sidebar this is a
 * convenience only; the server enforces every right.
 *
 * People who only use apps (no builder, reviewer, works-council or
 * administration part) get the short tour: the steps marked `brief`, at most
 * four (ADR-0063). People who hold an approver role (the legacy `reviewer`
 * included) see the reviewer part right after the welcome, before the general
 * part: deciding is their main job here, and sixteen builder steps first would
 * bury it (F15).
 *
 * Steps are anchored on `data-tour="<name>"` attributes in the shell and the
 * feature pages. The first anchor that is on screen wins; when none is (the
 * page is not open, the sidebar is a drawer on small screens), the step is
 * shown as a centred card instead.
 */
import { CAPABILITIES } from "../admin/permissions";
import { readPreference, writePreference } from "../../lib/storage";

/** Bump to show a reworked tour once more to everyone who completed an older one. */
export const TOUR_VERSION = "2";

export type TourSection = "welcome" | "builder" | "reviewer" | "worksCouncil" | "admin";

export type TourStepId =
  | "welcome"
  | "catalog"
  | "runApp"
  | "gateway"
  | "myApps"
  | "whyNot"
  | "search"
  | "help"
  | "builderStart"
  | "builderWorkspace"
  | "builderChecks"
  | "builderAssistant"
  | "builderSubmit"
  | "inbox"
  | "reviewQueue"
  | "fourEyes"
  | "wcFeed"
  | "wcDigest"
  | "adminOverview"
  | "sizeProfile"
  | "killSwitch"
  | "done";

export interface TourStep {
  readonly id: TourStepId;
  readonly section: TourSection;
  /** `data-tour` anchors in order of preference; empty: a centred card. */
  readonly targets: readonly string[];
  /** Page to open for this step (path with optional query); absent: stay on the current page. */
  readonly route?: string;
  /** Navigation item ids (navigation.ts) that must all be visible to the user. */
  readonly requires?: readonly string[];
  /** Any of these roles is needed in addition (absent: no extra role). */
  readonly roles?: readonly string[];
  /** Part of the short tour for people who only use apps. */
  readonly brief?: true;
}

/** Upper bound of the short tour (ADR-0063). */
export const BRIEF_TOUR_MAX = 4;

const KILL_SWITCH_ROLES: readonly string[] = [...CAPABILITIES.platformWrite, ...CAPABILITIES.killWrite];

/** Every step in order. `tourSteps` picks those a user sees. */
export const TOUR_STEPS: readonly TourStep[] = [
  // Everyone.
  { id: "welcome", section: "welcome", targets: [], brief: true },
  { id: "catalog", section: "welcome", targets: ["catalog-search", "nav-catalog"], route: "/catalog", requires: ["catalog"], brief: true },
  { id: "runApp", section: "welcome", targets: ["app-actions", "catalog-results"], route: "/catalog", requires: ["catalog"], brief: true },
  { id: "gateway", section: "welcome", targets: [] },
  { id: "myApps", section: "welcome", targets: ["nav-my-apps"], route: "/apps", requires: ["my-apps"] },
  { id: "whyNot", section: "welcome", targets: ["nav-why-not"], route: "/help/why", requires: ["why-not"] },
  { id: "search", section: "welcome", targets: ["search"] },
  { id: "help", section: "welcome", targets: ["user-menu"] },
  // Builders (qualification level 1 and up).
  { id: "builderStart", section: "builder", targets: ["builder-describe", "nav-builder"], route: "/build/new", requires: ["builder"] },
  // The workspace needs an open draft; outside the editor these steps are centred cards.
  // Simple-mode anchors come first; the code workspace's anchors are the fallback.
  { id: "builderWorkspace", section: "builder", targets: ["simple-canvas", "builder-workspace"], requires: ["builder"] },
  { id: "builderChecks", section: "builder", targets: ["simple-traffic-light", "builder-side"], requires: ["builder"] },
  { id: "builderAssistant", section: "builder", targets: ["simple-assistant", "builder-side"], requires: ["builder"] },
  { id: "builderSubmit", section: "builder", targets: ["simple-share", "builder-submit"], requires: ["builder"] },
  // Reviewers.
  { id: "inbox", section: "reviewer", targets: ["nav-inbox"], route: "/tasks", requires: ["inbox"] },
  { id: "reviewQueue", section: "reviewer", targets: ["review-queue", "nav-reviews"], route: "/reviews", requires: ["reviews"] },
  { id: "fourEyes", section: "reviewer", targets: [], requires: ["reviews"] },
  // Works council.
  { id: "wcFeed", section: "worksCouncil", targets: ["wc-feed", "nav-works-council"], route: "/compliance/works-council", requires: ["works-council"] },
  { id: "wcDigest", section: "worksCouncil", targets: ["wc-digest"], route: "/compliance/works-council", requires: ["works-council"] },
  // Platform administration and kill switch.
  { id: "adminOverview", section: "admin", targets: ["nav-admin-overview"], route: "/admin/overview", requires: ["admin-overview"], roles: CAPABILITIES.platformWrite },
  { id: "sizeProfile", section: "admin", targets: ["nav-settings"], route: "/admin/settings?tab=profile", requires: ["settings"] },
  { id: "killSwitch", section: "admin", targets: ["nav-kill-switches"], route: "/admin/emergency-stop", requires: ["kill-switches"], roles: KILL_SWITCH_ROLES },
  // Everyone.
  { id: "done", section: "welcome", targets: [], brief: true },
];

export interface TourAudience {
  /** Ids of the navigation items the user sees (after roles, level, profile and build). */
  readonly visibleItems: ReadonlySet<string>;
  readonly roles: readonly string[];
}

/** Roles that decide reviews (the legacy name `reviewer` included). */
const APPROVER_ROLES: readonly string[] = ["reviewer", "team_reviewer", "data_owner", "iso", "dpo", "works_council"];

/** The steps `audience` sees, in tour order (see the module comment for the short tour and the order). */
export function tourSteps(audience: TourAudience, steps: readonly TourStep[] = TOUR_STEPS): TourStep[] {
  const allowed = steps.filter(
    (step) =>
      (step.requires ?? []).every((id) => audience.visibleItems.has(id)) &&
      (step.roles === undefined || step.roles.some((role) => audience.roles.includes(role))),
  );
  if (allowed.every((step) => step.section === "welcome")) {
    return allowed.filter((step) => step.brief === true).slice(0, BRIEF_TOUR_MAX);
  }
  if (!audience.roles.some((role) => APPROVER_ROLES.includes(role))) return allowed;
  const reviewer = allowed.filter((step) => step.section === "reviewer");
  const rest = allowed.filter((step) => step.section !== "reviewer");
  const welcome = rest.findIndex((step) => step.id === "welcome");
  return [...rest.slice(0, welcome + 1), ...reviewer, ...rest.slice(welcome + 1)];
}

/*
 * Completion is a per-viewer convenience kept in browser storage, keyed by
 * the user's subject so that two people sharing a browser each see the tour
 * once. `readPreference`/`writePreference` swallow storage errors (private
 * windows, policy): the tour then simply starts again next time.
 */
const completedKey = (userId: string): string => `tour.completed.${userId}`;

/** Storage key that turns the automatic start off for this browser (automated test runs). */
export const AUTOSTART_KEY = "tour.autostart";

export function isTourCompleted(userId: string): boolean {
  return readPreference(completedKey(userId)) === TOUR_VERSION;
}

export function markTourCompleted(userId: string): void {
  writePreference(completedKey(userId), TOUR_VERSION);
}

export function isAutoStartDisabled(): boolean {
  return readPreference(AUTOSTART_KEY) === "off";
}

/*
 * Arrival by app link (ADR-0063). The runner (`/a/...`) lives outside the
 * shell and the tour provider, so it notes here that the page load began
 * with an app; the provider then never starts the tour by itself during this
 * page load, also when the person goes on to the catalog. Module state, so it
 * lasts exactly one page load.
 */
let shellVisited = false;
let arrivedByAppLink = false;

/** Called by the runner when it mounts. */
export function noteAppOpened(): void {
  if (!shellVisited) arrivedByAppLink = true;
}

/** Called by the tour provider when it mounts; returns whether the page load began with an app. */
export function noteShellVisited(): boolean {
  shellVisited = true;
  return arrivedByAppLink;
}

/** Forgets the arrival (tests only: module state outlives a rendered tree). */
export function resetArrival(): void {
  shellVisited = false;
  arrivedByAppLink = false;
}
