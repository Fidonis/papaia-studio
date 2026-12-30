/**
 * The console inside the kit frame (ADR-0084).
 *
 * The gateway renders every console document with the kit's frame: brand,
 * module switcher, navigation, footer, page header, skip link and the main
 * region `main#pk-main` the console mounts into. This layout draws no header
 * and no sidebar of its own; it holds the console's notices, the page outlet,
 * the command palette (Ctrl+K lists the console's pages and "Meine Aufgaben"
 * with its open-task count) and the route announcements. The navigation is
 * the frame's, drawn by the gateway (S-24 Nr. 3); the kit's navigation rows
 * carry no count, so the count stays on the palette entry.
 *
 * Accessibility: on every route change focus moves to the page heading (the
 * frame's `h1`, whose text the page hands to `pkShell.update`; or the element
 * a `#fragment` names), and the new document title is announced
 * politely, so keyboard and screen reader users start at the new content
 * (WCAG 2.4.3).
 */
import { classes } from "@papaia/kit";
import { type ReactNode, type RefObject, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, Outlet, useLocation, useSearchParams } from "react-router";

import { useSession } from "../api/context";
import { CommandPalette } from "../components/CommandPalette";
import { useI18n } from "../i18n";
import { type Command, useRegisterCommands } from "../lib/commands";
import { BrandingProvider } from "../lib/branding";
import { frameHeading } from "../lib/frameHeader";
import { kioskOf, uiProfileOf } from "../api/contract02";
import { useRead } from "../api/queries";
import { ROLES } from "../api/types";
import { delegableRoles, DEPUTIES_PATH } from "../features/deputies/Deputies";
import { KIOSK_HOME } from "../features/kiosk/KioskIdle";
import { OfflineStatus } from "../features/offline/OfflineStatus";
import { AppDomainNotice } from "./AppDomainNotice";
import { HiddenInProfileNote } from "./HiddenInProfileNote";
import { PlatformHaltNotice } from "./PlatformHaltNotice";
import { hiddenItemIds, type NavItem, visibleNavigation } from "./navigation";

export { NAVIGATION, visibleNavigation } from "./navigation";

/** Refresh of the "Meine Aufgaben" count: a task done in another module leaves within 60 s (STU-22-A2). */
export const INBOX_REFRESH_MS = 30 * 1000;

/**
 * Open tasks of the caller, while the inbox is one of their pages: the
 * collector's count, the same number Flow and the personal area show (PLT-81).
 * The command palette shows it on the "Meine Aufgaben" entry.
 */
function useInboxCount(enabled: boolean): number {
  const options = { enabled, refetchInterval: INBOX_REFRESH_MS, refetchIntervalInBackground: false } as const;
  const tasks = useRead("myTasks", [], options);
  return enabled ? (tasks.data?.count ?? 0) : 0;
}

export interface AppLayoutProps {
  /** Whether this build has a page for `path`; hides commands to missing areas. */
  readonly isAvailable?: (path: string) => boolean;
}

/** The element a `#fragment` of the new page names, if it is inside `root`. */
function fragmentTarget(root: HTMLElement, hash: string): HTMLElement | null {
  if (hash.length <= 1) return null;
  let id: string;
  try {
    id = decodeURIComponent(hash.slice(1));
  } catch {
    return null;
  }
  const target = document.getElementById(id);
  return target !== null && root.contains(target) ? target : null;
}

/**
 * Moves focus to the new page and announces its title after client-side navigation.
 *
 * Focus goes to the element a `#fragment` names (a link such as "Name a
 * deputy" lands in that section), otherwise to the page heading. It is never
 * taken away from an element inside the new page that already has it: a
 * person who started typing before the timer fired keeps the field, its text
 * and an open list (UI-14).
 *
 * A `?mode=` change counts as a new page: switching the builder between the
 * simple and the code workspace replaces the whole page, and the button that
 * had focus is gone (WCAG 2.4.3). Other query changes (a search field typing
 * into the URL) never move focus.
 */
function useRouteFocus(main: RefObject<HTMLElement | null>): string {
  const location = useLocation();
  const mode = new URLSearchParams(location.search).get("mode") ?? "";
  const first = useRef(true);
  const [announcement, setAnnouncement] = useState("");
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return undefined;
    }
    // Let the page render (and set its title) first.
    const timer = window.setTimeout(() => {
      setAnnouncement(document.title);
      const root = main.current;
      if (root === null) return;
      const active = document.activeElement;
      if (active instanceof HTMLElement && active !== root && root.contains(active)) return;
      // Inside the kit frame the page's heading is the frame's (UXB-P11).
      const target = fragmentTarget(root, location.hash) ?? root.querySelector("h1") ?? frameHeading();
      if (target instanceof HTMLElement) {
        if (!target.hasAttribute("tabindex")) target.tabIndex = -1;
        target.focus({ preventScroll: location.hash.length > 1 });
      } else {
        root.focus();
      }
    }, 60);
    return () => {
      window.clearTimeout(timer);
    };
  }, [location.pathname, location.hash, mode, main]);
  return announcement;
}

export function AppLayout(props: AppLayoutProps = {}): ReactNode {
  const session = useSession();
  // A shared terminal has no console pages: its start page lists the device's
  // apps (S9). The gateway sends such addresses there too; this covers a link
  // followed inside the page.
  if (kioskOf(session) !== null) return <Navigate to={KIOSK_HOME} replace />;
  return (
    <BrandingProvider>
      <Console {...props} />
    </BrandingProvider>
  );
}

function Console({ isAvailable }: AppLayoutProps): ReactNode {
  const location = useLocation();
  const [search] = useSearchParams();
  const { t } = useI18n();
  const session = useSession();
  const content = useRef<HTMLDivElement>(null);
  const announcement = useRouteFocus(content);

  // The size profile (M9) may hide some administration areas; `/me` says
  // which. Before the answer arrives nothing is hidden.
  const me = useRead("me", []);
  const hidden = useMemo(() => hiddenItemIds(uiProfileOf(me.data)), [me.data]);
  const sections = useMemo(
    () =>
      visibleNavigation(
        session.user.reviewer === true ? [...session.user.roles, ROLES.reviewer] : session.user.roles,
        session.user.qualification,
        isAvailable,
        hidden,
      ),
    [session.user.roles, session.user.reviewer, session.user.qualification, isAvailable, hidden],
  );

  const inboxCount = useInboxCount(sections.some((s) => s.items.some((i) => i.id === "inbox")));

  const commands = useMemo<Command[]>(() => {
    const navigation = sections.flatMap((s) =>
      s.items.map(
        (item: NavItem): Command => ({
          id: `nav-${item.id}`,
          label: t(item.label),
          group: t(s.label),
          icon: item.icon,
          to: item.to,
          keywords: (item.keywords ?? []).map((k) => t(k)),
          ...(item.id === "inbox" && inboxCount > 0
            ? { count: { value: inboxCount, label: t("inbox.badge", { count: inboxCount }) } }
            : {}),
        }),
      ),
    );
    // The former user menu's own pages; language, appearance and sign-out are
    // the frame's account menu, the tour registers its own command.
    const group = t("header.userMenu");
    const personal: Command[] = [
      { id: "account-my-data", label: t("myData.menu"), group, icon: "fingerprint", to: "/me/data" },
      ...(delegableRoles(session.user.roles).length > 0
        ? [{ id: "account-deputies", label: t("deputies.menu"), group, icon: "users" as const, to: DEPUTIES_PATH }]
        : []),
    ];
    return [...navigation, ...personal];
  }, [sections, t, session.user.roles, inboxCount]);
  useRegisterCommands(commands);

  return (
    <>
      {/* Single-domain mode only: permanent, not dismissible (S-08 Nr. 7). */}
      <AppDomainNotice />
      <div ref={content} tabIndex={-1} className="main" data-testid="console-content">
        <div className="main__inner">
          <OfflineStatus />
          <PlatformHaltNotice />
          <HiddenInProfileNote pathname={location.pathname} search={search} hidden={hidden} />
          <Outlet />
        </div>
      </div>
      <CommandPalette />
      <p className={classes.srOnly} aria-live="polite" aria-atomic="true">
        {announcement}
      </p>
    </>
  );
}
