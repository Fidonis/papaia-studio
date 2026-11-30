/**
 * Shell-side information-flow guard for the two channels that leave the
 * gateway's view: external links (`ui.openLink`) and the clipboard
 * (`ui.copy`).
 *
 * Why the shell needs its own guard: the gateway labels every frame with the
 * classes of the data it served (ADR-0020) and checks every gateway sink
 * (store, LLM, export, egress). Links and the clipboard are handled by the
 * shell alone; without a check here an app could read HR data and hand it to
 * the user's clipboard or encode it in a link's path, query or host name.
 *
 * The shell does not see result labels, so it keeps a conservative upper
 * bound of the frame label instead (ADR-0031):
 *
 * - a frame starts at `public`: the sandboxed document has no storage and no
 *   network, so before its first gateway call it knows nothing;
 * - a deep link with inner state (path, query or fragment) may carry data an
 *   earlier frame wrote into the URL through `ui.navigate`, so it starts at
 *   the app's ceiling instead;
 * - every gateway call raises the bound to the app's ceiling: the highest
 *   class among the app's declared sources, and at least `internal`
 *   (`user.me` and the app's own store hold internal data). The gateway uses
 *   the same ceiling for an app's worst case (`app_ceiling_label`).
 *
 * The decisions themselves are pure functions so they are tested without a
 * browser.
 */
import type { LinkDecision, LinkPolicy } from "@papaia-studio/sdk/bridge";

import { type AppLaunch, DATA_CLASSES, type DataClass } from "../../api/types";

function rank(cls: DataClass): number {
  return DATA_CLASSES.indexOf(cls);
}

/** The higher of two classes. */
export function higherClass(a: DataClass, b: DataClass): DataClass {
  return rank(a) >= rank(b) ? a : b;
}

/**
 * The most sensitive class an app's frame can ever hold: the server's session
 * ceiling joined with every declared source (granted or not, so a grant
 * during the session cannot widen it unnoticed), and at least `internal`.
 */
export function appCeiling(launch: Pick<AppLaunch, "data_access" | "session_label_ceiling">): DataClass {
  return launch.data_access.reduce<DataClass>((max, item) => higherClass(max, item.data_class), higherClass("internal", launch.session_label_ceiling));
}

/** Bound before the first call: `public`, unless the deep link carries inner state. */
export function initialBound(innerPath: string, ceiling: DataClass): DataClass {
  return innerPath === "" || innerPath === "/" ? "public" : ceiling;
}

/** Bound after a gateway call (any method, answered or not: an error can carry information too). */
export function boundAfterCall(current: DataClass, ceiling: DataClass): DataClass {
  return higherClass(current, ceiling);
}

/** Why the shell refused or narrowed a request (shown to the user, never to the app). */
export type GuardReason = "label_host" | "label_wildcard" | "label_copy" | "no_gesture";

/** A link request after the shell's label check. */
export interface GuardedLink {
  readonly decision: LinkDecision;
  /** Set when the shell narrowed or refused what the tenant policy allowed. */
  readonly reason?: GuardReason;
}

/**
 * Narrows the tenant link decision by the frame bound.
 *
 * At `public` the tenant decision stands: the app has read nothing yet. Above
 * `public`:
 *
 * - only hosts listed *exactly* on the allowlist are opened, and only their
 *   origin: path, query and fragment are dropped because they can carry data;
 * - hosts matched by a wildcard (`*.example.com`) and unlisted hosts are
 *   refused, because the app chooses the host name and sub-domain labels can
 *   carry about 250 characters of data (they also leak through DNS).
 */
export function guardLink(decision: LinkDecision, policy: LinkPolicy, bound: DataClass): GuardedLink {
  if (decision.decision === "block" || bound === "public") {
    return { decision };
  }
  const exact = policy.allowHosts.some((pattern) => !pattern.startsWith("*.") && pattern.toLowerCase() === decision.host);
  if (!exact) {
    return {
      decision: { decision: "block", host: decision.host },
      reason: decision.decision === "allow" ? "label_wildcard" : "label_host",
    };
  }
  const origin = `${new URL(decision.url).origin}/`;
  if (origin === decision.url) {
    return { decision };
  }
  return { decision: { decision: "origin_only", url: origin, host: decision.host }, reason: "label_host" };
}

/** Highest class the clipboard may receive. Above it, `ui.copy` is refused. */
export const CLIPBOARD_MAX_CLASS: DataClass = "internal";

/**
 * Whether `ui.copy` may write to the clipboard.
 *
 * The clipboard leaves every platform control (any other program can read
 * it), so the frame bound must not exceed `internal`. A copy also needs a
 * transient user activation: the person just clicked or typed, so an app
 * cannot fill the clipboard in the background. In Chromium a click inside
 * the app frame activates the shell too; browsers without
 * `navigator.userActivation` are refused (fail closed).
 */
export function copyDecision(bound: DataClass, activation: { readonly isActive: boolean } | undefined): GuardReason | null {
  if (rank(bound) > rank(CLIPBOARD_MAX_CLASS)) return "label_copy";
  if (activation?.isActive !== true) return "no_gesture";
  return null;
}

/**
 * The bound of one mounted frame. A plain object rather than React state:
 * it changes on every gateway call and must never trigger a render, and the
 * bridge callbacks read it outside rendering.
 */
export class FlowBound {
  private level: DataClass;

  constructor(
    initial: DataClass,
    private readonly ceiling: DataClass,
  ) {
    this.level = initial;
  }

  /** The current upper bound of the frame label. */
  get current(): DataClass {
    return this.level;
  }

  /** Records a gateway call: the bound rises to the app's ceiling. */
  raise(): void {
    this.level = boundAfterCall(this.level, this.ceiling);
  }
}
