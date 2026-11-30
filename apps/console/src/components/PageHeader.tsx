import { type ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useMatches } from "react-router";

import { useI18n } from "../i18n";
import { useBrandName } from "../lib/branding";
import { frameActions, frameBreadcrumbSlot, useFrameTitle } from "../lib/frameHeader";
import type { PageHandle } from "../lib/routeTable";
import { Breadcrumbs, type Crumb } from "./Breadcrumbs";

export interface PageHeaderProps {
  readonly title: string;
  readonly intro?: string;
  readonly actions?: ReactNode;
  readonly breadcrumbs?: readonly Crumb[];
  /** Small label above the title (area or object type). */
  readonly eyebrow?: string;
  /** Badges or metadata under the title. */
  readonly meta?: ReactNode;
  /** One word of `title` shown in the accent colour (start pages only). */
  readonly highlight?: string;
  /** Start-page heading: larger title and lead text, as the website's hero. */
  readonly hero?: boolean;
}

/** `title` with the first occurrence of `highlight` wrapped for the accent colour. */
export function titleContent(title: string, highlight: string | undefined): ReactNode {
  const at = highlight === undefined || highlight === "" ? -1 : title.indexOf(highlight);
  if (at < 0 || highlight === undefined) return title;
  return (
    <>
      {title.slice(0, at)}
      <em className="highlight">{highlight}</em>
      {title.slice(at + highlight.length)}
    </>
  );
}

function isHandle(value: unknown): value is PageHandle {
  return typeof value === "object" && value !== null && typeof (value as { title?: unknown }).title === "string";
}

/** The breadcrumb of the current route's table entry, with the route's parameters filled in. */
function useRouteCrumbs(): readonly Crumb[] {
  const { t } = useI18n();
  const matches = useMatches();
  const leaf = matches[matches.length - 1];
  const handle = leaf?.handle;
  if (leaf === undefined || !isHandle(handle)) return [];
  return (handle.crumbs ?? []).map((crumb) => ({
    label: t(crumb.key),
    to: crumb.href.replace(/:([A-Za-z][A-Za-z0-9]*)/gu, (_m, name: string) => encodeURIComponent(leaf.params[name] ?? "")),
  }));
}

/** The pages above this one in the frame's breadcrumb, with client-side links. */
function FrameBreadcrumb({ items }: { readonly items: readonly Crumb[] }): ReactNode {
  const { t } = useI18n();
  const [target] = useState(() => frameBreadcrumbSlot());
  if (target === null) return null;
  const links = items.filter((c): c is Crumb & { to: string } => c.to !== undefined);
  if (links.length === 0) return null;
  return createPortal(
    <nav className="pk-breadcrumb" aria-label={target.label ?? t("ui.breadcrumbs")}>
      <ol>
        {links.map((c, i) => (
          <li key={`${c.to}-${String(i)}`}>
            <Link to={c.to}>{c.label}</Link>
          </li>
        ))}
      </ol>
    </nav>,
    target.slot,
  );
}

/** The page's actions in the frame's `.pk-actions` beside the heading (UXB-P11 b). */
function FrameActions({ children }: { readonly children: ReactNode }): ReactNode {
  const [target] = useState(() => frameActions());
  return target === null ? null : createPortal(children, target);
}

/**
 * Page heading.
 *
 * Inside the kit frame the frame owns the one `h1`, the `<title>` and the
 * breadcrumb (UXB-P11): the title goes to `pkShell.update`, the breadcrumb
 * (the page's own, else the route table's) above the frame's heading and the
 * actions into `.pk-actions`; this component renders only eyebrow, intro and
 * meta. Outside the frame (the Vite dev entry) it renders the heading itself
 * and sets `document.title` (WCAG 2.4.2).
 */
export function PageHeader({ title, intro, actions, breadcrumbs, eyebrow, meta, highlight, hero = false }: PageHeaderProps): ReactNode {
  const brand = useBrandName();
  const framed = useFrameTitle(title);
  const routeCrumbs = useRouteCrumbs();
  useEffect(() => {
    if (!framed) document.title = title === "" ? brand : `${title} – ${brand}`;
  }, [framed, title, brand]);
  if (framed) {
    const text = eyebrow !== undefined || intro !== undefined || meta !== undefined;
    return (
      <>
        <FrameBreadcrumb items={breadcrumbs ?? routeCrumbs} />
        {actions === undefined ? null : <FrameActions>{actions}</FrameActions>}
        {text ? (
          <div className={hero ? "page-header page-header--hero" : "page-header"}>
            <div className="page-header__text">
              {eyebrow === undefined ? null : <p className="eyebrow page-header__eyebrow">{eyebrow}</p>}
              {intro === undefined ? null : <p className="page-header__intro">{intro}</p>}
              {meta === undefined ? null : <div className="page-header__meta">{meta}</div>}
            </div>
          </div>
        ) : null}
      </>
    );
  }
  return (
    <div className={hero ? "page-header page-header--hero" : "page-header"}>
      {breadcrumbs === undefined ? null : <Breadcrumbs items={breadcrumbs} />}
      <div className="page-header__row">
        <div className="page-header__text">
          {eyebrow === undefined ? null : <p className="eyebrow page-header__eyebrow">{eyebrow}</p>}
          <h1 className="page-header__title">{titleContent(title, highlight)}</h1>
          {intro === undefined ? null : <p className="page-header__intro">{intro}</p>}
          {meta === undefined ? null : <div className="page-header__meta">{meta}</div>}
        </div>
        {actions === undefined ? null : <div className="btn-row page-header__actions">{actions}</div>}
      </div>
    </div>
  );
}
