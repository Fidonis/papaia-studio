/**
 * What sets an app apart in the catalog besides its purpose: it only shows
 * data (ADR-0089), or it can be operated by voice (ADR-0090).
 *
 * The server says it for the current release (`features` of a catalog
 * entry). A server that does not send the field yet, or sends a value the
 * console does not know, leads to no badge, never to a guess.
 */
import type { ReactNode } from "react";

import type { CatalogApp } from "../../api/types";
import { Badge } from "../../components/Feedback";
import type { IconName } from "../../components/Icon";
import { useI18n } from "../../i18n";

export const APP_KINDS = ["display", "voice"] as const;
export type AppKind = (typeof APP_KINDS)[number];

const ICONS: Readonly<Record<AppKind, IconName>> = { display: "monitor", voice: "message-square" };

/** The kinds of an app the server names, in display order. */
export function appKinds(app: CatalogApp): readonly AppKind[] {
  const features = (app as Partial<CatalogApp>).features as unknown;
  return Array.isArray(features) ? APP_KINDS.filter((kind) => (features as unknown[]).includes(kind)) : [];
}

export function AppKindBadge({ kind }: { readonly kind: AppKind }): ReactNode {
  const { t } = useI18n();
  return (
    <Badge tone="info" icon={ICONS[kind]}>
      {t(`catalogKind.${kind}`)}
    </Badge>
  );
}
