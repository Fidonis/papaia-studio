/**
 * Guided tour: state, the welcome on the first visit, restart from the
 * command palette, and route changes between steps.
 *
 * Mounted around the shell layout (App.tsx), so it has the router and the
 * session and spans every shell page. The shell's user menu starts the tour
 * through `useTour`; this provider registers the command palette entry
 * itself.
 *
 * The tour never opens by itself (S-28 Nr. 1, STU-31-A5). On the first visit
 * the overview (`/`) shows the welcome block `pk-welcome` with "Führung
 * starten" and "Überspringen", once per user: either answer, and ending the
 * tour, mark it as done in browser storage. Deep links are not interrupted: a
 * page load that started on an app (`/a/...`) never offers the welcome, not
 * even when the person goes on to the overview afterwards (ADR-0063). Kiosk
 * sessions never see it, and `papaia-studio.tour.autostart = "off"` in
 * storage turns the welcome off (automated test runs).
 */
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";

import { uiProfileOf } from "../../api/contract02";
import { useSession } from "../../api/context";
import { useRead } from "../../api/queries";
import { useI18n } from "../../i18n";
import { type Command, useRegisterCommands } from "../../lib/commands";
import { hiddenItemIds, splitTarget, visibleNavigation } from "../../layout/navigation";
import { MOUNT_ID } from "../../lib/frame";
import { frameHeading } from "../../lib/frameHeader";
import { TourOverlay } from "./TourOverlay";
import { isAutoStartDisabled, isTourCompleted, markTourCompleted, noteShellVisited, type TourStep, tourSteps } from "./steps";

/**
 * Where focus goes when the tour or the welcome ends and nothing sensible had
 * focus before: the page's heading (inside the kit frame the frame's, UXB-P11),
 * else the kit frame's main region.
 */
function focusFallback(): HTMLElement | null {
  const main = document.getElementById(MOUNT_ID);
  const heading = main?.querySelector("h1") ?? frameHeading();
  const target = heading instanceof HTMLElement ? heading : main;
  if (target !== null && !target.hasAttribute("tabindex")) target.tabIndex = -1;
  return target;
}

export interface TourContextValue {
  /** Starts the tour from the first step. */
  readonly start: () => void;
  readonly active: boolean;
  /** Whether the overview offers the welcome now (first visit, see module comment). */
  readonly welcome: boolean;
  /** "Überspringen": the welcome goes away for good and focus moves to the page heading. */
  readonly skipWelcome: () => void;
}

const TourContext = createContext<TourContextValue | undefined>(undefined);

/** The tour controls, or `undefined` outside a `TourProvider` (then offer no entry). */
export function useTour(): TourContextValue | undefined {
  return useContext(TourContext);
}

export interface TourProviderProps {
  /** Whether this build has a page for `path` (see App.tsx); steps for missing pages are skipped. */
  readonly isAvailable?: (path: string) => boolean;
  readonly children: ReactNode;
}

/** Whether the router is already at `to` (path and every query parameter of `to`). */
function isAt(to: string, pathname: string, search: string): boolean {
  const { path, params } = splitTarget(to);
  const current = new URLSearchParams(search);
  return pathname === path && [...params.entries()].every(([k, v]) => current.get(k) === v);
}

function pathOf(l: { readonly pathname: string; readonly search: string; readonly hash: string }): string {
  return `${l.pathname}${l.search}${l.hash}`;
}

export function TourProvider({ isAvailable, children }: TourProviderProps): ReactNode {
  const { t } = useI18n();
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const me = useRead("me", []);
  const userId = me.data?.sub;

  const hidden = useMemo(() => hiddenItemIds(uiProfileOf(me.data)), [me.data]);
  const steps = useMemo<TourStep[]>(() => {
    const sections = visibleNavigation(session.user.roles, session.user.qualification, isAvailable, hidden);
    const visibleItems = new Set(sections.flatMap((s) => s.items.map((item) => item.id)));
    return tourSteps({ visibleItems, roles: session.user.roles });
  }, [session.user.roles, session.user.qualification, isAvailable, hidden]);

  const [index, setIndex] = useState<number | null>(null);
  /** Where the tour was started and what had focus, to return there afterwards. */
  const origin = useRef<{ readonly path: string; readonly focus: HTMLElement | null } | null>(null);
  // The current location for callbacks and effects that must not re-run on every navigation.
  const here = useRef(location);
  useEffect(() => {
    here.current = location;
  }, [location]);

  const start = useCallback(() => {
    origin.current ??= { path: pathOf(here.current), focus: document.activeElement instanceof HTMLElement ? document.activeElement : null };
    setIndex(0);
  }, []);

  // Answered in this page load (the stored mark covers later ones).
  const [welcomed, setWelcomed] = useState(false);

  const end = useCallback(() => {
    const from = origin.current;
    if (from === null) return; // already ended (Escape fires keydown and cancel)
    origin.current = null;
    if (userId !== undefined) markTourCompleted(userId);
    setWelcomed(true);
    setIndex(null);
    if (from.path !== pathOf(here.current)) void navigate(from.path);
    // Back to where the person was, once the overlay is gone; never to <body>.
    window.setTimeout(() => {
      const before = from.focus;
      const usable = before !== null && before.isConnected && before !== document.body;
      (usable ? before : focusFallback())?.focus();
    }, 0);
  }, [navigate, userId]);

  // The welcome on the first visit (see module comment).
  const [arrivedByApp] = useState(noteShellVisited);
  const kiosk = session.kiosk !== undefined && session.kiosk !== null;
  const welcome =
    !welcomed && index === null && userId !== undefined && !kiosk && !arrivedByApp && !isAutoStartDisabled() && !isTourCompleted(userId);
  const skipWelcome = useCallback(() => {
    if (userId !== undefined) markTourCompleted(userId);
    setWelcomed(true);
    // Once the block is gone, focus stays on the page instead of falling to <body>.
    window.setTimeout(() => focusFallback()?.focus(), 0);
  }, [userId]);

  // Open the page a step explains.
  const step = index === null ? undefined : steps[index];
  useEffect(() => {
    if (step?.route === undefined) return;
    if (!isAt(step.route, here.current.pathname, here.current.search)) void navigate(step.route);
  }, [step, navigate]);

  const commands = useMemo<Command[]>(
    () => [{ id: "tour-start", label: t("tour.start"), group: t("ui.command.groups.actions"), icon: "route", keywords: [t("tour.label")], run: start }],
    [t, start],
  );
  useRegisterCommands(commands);

  const value = useMemo<TourContextValue>(() => ({ start, active: index !== null, welcome, skipWelcome }), [start, index, welcome, skipWelcome]);

  return (
    <TourContext.Provider value={value}>
      {children}
      {index === null || steps.length === 0 ? null : (
        <TourOverlay
          steps={steps}
          index={Math.min(index, steps.length - 1)}
          onBack={() => {
            setIndex((i) => (i === null ? i : Math.max(0, i - 1)));
          }}
          onNext={() => {
            setIndex((i) => (i === null ? i : Math.min(steps.length - 1, i + 1)));
          }}
          onSkip={end}
          onFinish={end}
        />
      )}
    </TourContext.Provider>
  );
}
