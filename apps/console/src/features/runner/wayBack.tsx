/**
 * The way back out of an app (frame bar, "cannot be opened" and stop notice).
 *
 * Three cases, in this order:
 *
 * 1. Another module opened the app: the gateway resolved the reference in the
 *    address against the platform catalog and wrote title and address into
 *    `<meta name="papaia-way-back">`. The page takes them from there only,
 *    never from the address bar, and accepts only `https:`.
 * 2. The person came from Studio's overview or task list (router state).
 * 3. Otherwise the app catalog.
 *
 * The meta element belongs to the document, not to the page shown: it counts
 * only while the console is still on the address the document was loaded for.
 * It is read once when the app opens, because the app's own navigation changes
 * the address.
 */
import { createContext, type ReactNode, useContext, useState } from "react";
import { type Location, useLocation } from "react-router";

import type { IconName } from "../../components/Icon";
import { LinkButton } from "../../components/Button";
import { Icon } from "../../components/Icon";
import type { Translator } from "../../i18n";
import { useI18n } from "../../i18n";
import { WAY_BACK_META } from "../../lib/frame";
import { useKiosk } from "../kiosk/KioskIdle";

export type StudioPlace = "overview" | "tasks" | "catalog";

export type WayBack =
  | { readonly kind: "module"; readonly title: string; readonly url: string }
  | { readonly kind: "studio"; readonly place: StudioPlace };

const CATALOG: WayBack = { kind: "studio", place: "catalog" };
const PATHS: Readonly<Record<StudioPlace, string>> = { overview: "/", tasks: "/tasks", catalog: "/catalog" };
const MAX_TITLE = 120;

/** Router state of a link into an app, so the app knows where the person came from. */
export function cameFrom(place: Exclude<StudioPlace, "catalog">): { readonly wayBack: StudioPlace } {
  return { wayBack: place };
}

/** The module that opened the document, or `undefined` for a missing or refused reference. */
export function moduleWayBack(doc: Document = document): WayBack | undefined {
  const content = doc.querySelector<HTMLMetaElement>(`meta[name="${WAY_BACK_META}"]`)?.content;
  if (content === undefined || content === "") return undefined;
  try {
    const parsed: unknown = JSON.parse(content);
    if (typeof parsed !== "object" || parsed === null) return undefined;
    const { title, url } = parsed as { title?: unknown; url?: unknown };
    if (typeof title !== "string" || typeof url !== "string" || title.trim() === "") return undefined;
    const target = new URL(url);
    if (target.protocol !== "https:" || target.username !== "" || target.password !== "") return undefined;
    return { kind: "module", title: title.trim().slice(0, MAX_TITLE), url: target.href };
  } catch {
    return undefined;
  }
}

/** Whether the console is still on the address the document was loaded for. */
export function isFirstAddress(location: Pick<Location, "key">): boolean {
  return location.key === "default";
}

function stateOf(location: Pick<Location, "state">): WayBack | undefined {
  const state: unknown = location.state;
  const place = typeof state === "object" && state !== null ? (state as { wayBack?: unknown }).wayBack : undefined;
  return place === "overview" || place === "tasks" ? { kind: "studio", place } : undefined;
}

const WayBackContext = createContext<WayBack>(CATALOG);

export function useWayBack(): WayBack {
  return useContext(WayBackContext);
}

/** Remembers the way back for one opened app; key it by the app. */
export function WayBackProvider({ fallback = "catalog", children }: { readonly fallback?: StudioPlace; readonly children: ReactNode }): ReactNode {
  const location = useLocation();
  const kiosk = useKiosk();
  const [back] = useState<WayBack>(() => {
    // A shared device stays in Studio.
    const module = kiosk === null && isFirstAddress(location) ? moduleWayBack() : undefined;
    return module ?? stateOf(location) ?? { kind: "studio", place: fallback };
  });
  return <WayBackContext.Provider value={back}>{children}</WayBackContext.Provider>;
}

export function wayBackLabel(tr: Translator, back: WayBack): string {
  if (back.kind === "module") return tr.t("frameUi.backTo", { title: back.title });
  if (back.place === "overview") return tr.t("frameUi.backToOverview");
  return tr.t(back.place === "tasks" ? "runner.task.backToTasks" : "runner.backToCatalog");
}

export function wayBackPath(back: Extract<WayBack, { kind: "studio" }>): string {
  return PATHS[back.place];
}

/** `search` without the reference of the module that opened the app: it is for the shell, not for the app. */
export function withoutOrigin(search: string): string {
  const rest = search.replace(/^\?/u, "").split("&").filter((part) => part !== "" && part !== "from" && !part.startsWith("from="));
  return rest.length === 0 ? "" : `?${rest.join("&")}`;
}

/** The way back as a button (notices). */
export function WayBackButton({ icon }: { readonly icon?: IconName }): ReactNode {
  const tr = useI18n();
  const back = useWayBack();
  const label = wayBackLabel(tr, back);
  if (back.kind === "module") {
    return (
      <a href={back.url} className="btn btn--primary">
        <Icon name="chevron-left" />
        {label}
      </a>
    );
  }
  return (
    <LinkButton to={wayBackPath(back)} variant="primary" {...(icon === undefined || back.place !== "catalog" ? {} : { icon })}>
      {label}
    </LinkButton>
  );
}
